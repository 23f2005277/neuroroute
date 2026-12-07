"""Evaluate the real evidence gate from cached runs. No API calls, no quota.

Usage (from the backend folder):
    python -m scripts.gate_study
    python -m scripts.gate_study --split calibration --targets 0.8 0.85 0.88 0.9 0.95

For each reliability target this replays the router's decision with the real
`decide()` and `should_skip()`. Each problem type is judged with a calibration
table built only from the OTHER problem types, so no type vouches for itself.

Cost is small_tokens + 2 * large_tokens (same convention as routing_study).

Not modelled (be honest about these in the write-up):
  * The large answer is always taken. In the live router, a large answer whose
    evidence class cannot reach the target falls through to the second model.
  * If large returns nothing usable, the small answer is used (as in
    routing_study), which can flatter the result.
"""
import argparse
import json
import statistics
from collections import defaultdict

from app.config import ROOT
from app.router.gate import Calibration, decide, evidence_class, should_skip
from app.schemas import AnswerField
from app.scoring import score
from app.verifiers import verify

PRICE_RATIO = 2.0
DEFAULT_TARGETS = (0.80, 0.85, 0.88, 0.90, 0.95, 0.99)


def build_rows(client, keys, qs):
    """One row per question that has both a small and a large cached result."""
    rows = []
    for q in qs:
        fields = [AnswerField(**f) for f in q["answer_fields"]]
        small = client.cached("small", q["question"], fields)
        large = client.cached("large", q["question"], fields)
        if small is None or large is None:
            continue
        key = keys[q["id"]]

        def ok(sol):
            return bool(sol is not None and score(sol, key))

        report = verify(q["question"], small.solution, fields)
        rows.append(dict(
            id=q["id"], family=key["concept"], has_units=bool(fields),
            s_sol=small.solution, s_report=report, s_cls=evidence_class(report),
            s_ok=ok(small.solution), s_tokens=small.total_tokens, s_ms=small.latency_ms,
            l_sol=large.solution, l_ok=ok(large.solution),
            l_tokens=large.total_tokens, l_ms=large.latency_ms,
            l_cls=evidence_class(verify(q["question"], large.solution, fields))))
    return rows


def calibration_from(rows):
    """(model, class) -> (correct, total). Fail is never an accept candidate."""
    counts = defaultdict(lambda: [0, 0])
    for r in rows:
        for model, cls, ok in (("small", r["s_cls"], r["s_ok"]),
                               ("large", r["l_cls"], r["l_ok"])):
            if cls == "fail":
                continue
            counts[(model, cls)][1] += 1
            counts[(model, cls)][0] += ok
    return Calibration(counts={k: tuple(v) for k, v in counts.items()})


def run_policy(rows, target, use_calibration=True, fixed=None):
    """Replay the router for every row. Returns summary numbers.

    fixed: a calibration table used for every row as it is. This is how the unseen
    set is run: the frozen table, never one built from the rows being tested."""
    by_family = {} if fixed is not None else {
        f: calibration_from([r for r in rows if r["family"] != f])
        for f in {r["family"] for r in rows}}
    correct = cost = ms = escalated = skipped = accepted_wrong = 0
    costs, times = [], []
    for r in rows:
        cal = (fixed if fixed is not None else by_family[r["family"]]) if use_calibration else None
        if cal is not None and should_skip("small", target, cal):
            skipped += 1
            took_small, answer_ok = False, None
            c, t = PRICE_RATIO * r["l_tokens"], r["l_ms"]
        else:
            out = decide(r["s_report"], r["s_sol"], target, r["has_units"],
                         model="small", calibration=cal) if r["s_sol"] else None
            if out is not None:
                correct += r["s_ok"]
                accepted_wrong += not r["s_ok"]
                costs.append(r["s_tokens"])
                times.append(r["s_ms"])
                continue
            took_small = True
            c = r["s_tokens"] + PRICE_RATIO * r["l_tokens"]
            t = r["s_ms"] + r["l_ms"]
        escalated += took_small
        costs.append(c)
        times.append(t)
        # Large answer is taken; if unusable, fall back to the small answer.
        correct += r["l_ok"] if r["l_sol"] is not None else r["s_ok"]
    return dict(correct=correct, n=len(rows), cost=statistics.mean(costs),
                ms=statistics.mean(times),
                accepted_small=len(rows) - escalated - skipped,
                escalated=escalated, skipped=skipped, accepted_wrong=accepted_wrong)


def report(rows, targets, fixed, label):
    n = len(rows)
    # Cost is relative to always-large on THESE rows, so a group's always-large is 100%.
    base = PRICE_RATIO * statistics.mean(r["l_tokens"] for r in rows)
    print(f"{label}: {n} questions")
    print(f"  always small  {sum(r['s_ok'] for r in rows)}/{n} correct, "
          f"{100 * statistics.mean(r['s_tokens'] for r in rows) / base:.0f}% cost")
    print(f"  always large  {sum(r['l_ok'] for r in rows)}/{n} correct, "
          f"{100 * statistics.mean(r['l_tokens'] for r in rows) * PRICE_RATIO / base:.0f}% cost")
    for target in targets:
        s = run_policy(rows, target, fixed=fixed)
        print(f"  evidence gate @ {target:.2f}  {s['correct']:3d}/{s['n']:<3d} "
              f"{100 * s['cost'] / base:4.0f}% cost  small accepted {s['accepted_small']:3d}  "
              f"escalated {s['escalated']:3d}  skipped {s['skipped']:3d}  wrong accepted {s['accepted_wrong']}")


def main():
    from app.llm import GroqClient
    from scripts.smoke import answer_keys, questions

    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all", "unseen"),
                        default="calibration")
    parser.add_argument("--targets", nargs="+", type=float, default=list(DEFAULT_TARGETS))
    args = parser.parse_args()

    keys = answer_keys()
    rows = build_rows(GroqClient(), keys, questions(args.split))
    if not rows:
        raise SystemExit("No questions have both a small and a large cached result. "
                         "Run scripts.smoke for both models first.")
    n = len(rows)
    base = PRICE_RATIO * statistics.mean(r["l_tokens"] for r in rows)

    if args.split == "unseen":
        # The frozen table, exactly as it was. Never rebuilt from these questions.
        fixed = Calibration.from_json(ROOT / "data" / "calibration.json")
        groups = json.loads((ROOT / "data" / "unseen_groups.json").read_text())
        print("UNSEEN SET, frozen calibration table from data/calibration.json\n"
              "Results are reported as they come. Nothing may be changed because of them.\n")
        report(rows, args.targets, fixed, "all")
        for name in ("new_topic", "topic_seen_before"):
            ids = set(groups[name])
            print()
            report([r for r in rows if r["id"] in ids], args.targets, fixed,
                   f"{name} (grouping fixed before the run)")
        print("\nCost is relative to always-large on the same rows. Group sizes are small: "
              "read differences of one or two questions as noise.")
        return

    print(f"{n} questions, {len({r['family'] for r in rows})} problem types "
          f"(split={args.split})\n")
    print(f"always small  {sum(r['s_ok'] for r in rows)}/{n} correct, "
          f"{100 * statistics.mean(r['s_tokens'] for r in rows) / base:.0f}% cost")
    print(f"always large  {sum(r['l_ok'] for r in rows)}/{n} correct, 100% cost\n")

    head = (f"{'policy':26s} {'correct':>9s} {'cost*':>6s} {'ms':>6s} "
            f"{'small ok':>9s} {'escal.':>7s} {'skipped':>8s} {'wrong acc.':>10s}")
    print(head)

    def show(name, s):
        print(f"{name:26s} {s['correct']:3d}/{s['n']:<4d} {100 * s['cost'] / base:5.0f}% "
              f"{s['ms']:6.0f} {s['accepted_small']:9d} {s['escalated']:7d} "
              f"{s['skipped']:8d} {s['accepted_wrong']:10d}")

    for target in (0.85, 0.90):
        show(f"old thresholds @ {target:.2f}", run_policy(rows, target, use_calibration=False))
    print()
    for target in args.targets:
        show(f"evidence gate @ {target:.2f}", run_policy(rows, target))
    print("\n* cost relative to always-large. 'wrong acc.' = wrong small answers accepted.")
    print("Not modelled: large falling through to the second model; large's own "
          "evidence is not gated here.")


if __name__ == "__main__":
    main()
