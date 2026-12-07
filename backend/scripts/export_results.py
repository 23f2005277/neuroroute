"""Write frontend/public/results.json for the Evaluation page. No API calls, no quota.

Usage (from the backend folder):
    python -m scripts.export_results

Replays the router from cached answers, exactly as gate_study does:
  * development: the 140 calibration questions, each problem type judged by a
    table built from the OTHER types.
  * unseen: the 30 held-out questions, judged by the FROZEN calibration table
    (data/calibration.json). The unseen split is refused if the rules changed.
Nothing here changes any rule. It only reads and summarises.
"""
import argparse
import json
import statistics
import subprocess
from datetime import datetime, timezone

from app.config import ROOT
from app.router.gate import Calibration
from scripts.gate_study import DEFAULT_TARGETS, PRICE_RATIO, build_rows, run_policy

OUT = ROOT / "frontend" / "public" / "results.json"
LIMITS = [
    "Calibration uses 10 templated problem types; the development numbers are not a "
    "guarantee for other kinds of question.",
    "The 95% bound treats the 140 calibration questions as independent, but they are "
    "10 problem types with about 15 variations each. Counted by problem type the bound is "
    "much lower (small model, fully checked answers: 0.95 by question, 0.62 by problem "
    "type; backend/results/cluster-check-calibration.txt). The target is a routing "
    "setting, not a guarantee for new kinds of question.",
    "Reliability above about 95% cannot be certified from this much data: the best "
    "bound is 0.952 for the small model and 0.976 for the large one.",
    "On the unseen set, 21 small answers were accepted with 0 errors. That supports a "
    "lower bound near 0.89, not 1.0.",
    "The unseen questions were drafted with AI help and only 11 of 30 are new topics.",
    "Rejected or recovered replies are counted as 0 tokens, so the small model's cost "
    "is understated by roughly 2 points.",
    "The study does not model the large model falling through to the second model.",
    "One wrong answer was accepted in development (Q66): a verifier blind spot.",
]


def policy_rows(rows, targets, base, fixed):
    out = []
    for target in targets:
        s = run_policy(rows, target, fixed=fixed)
        out.append(dict(target=target, correct=s["correct"], n=s["n"],
                        cost=round(100 * s["cost"] / base, 1),
                        small_accepted=s["accepted_small"], escalated=s["escalated"],
                        skipped=s["skipped"], wrong_accepted=s["accepted_wrong"]))
    return out


def summarize(rows, targets, fixed=None, label="", note=""):
    n = len(rows)
    base = PRICE_RATIO * statistics.mean(r["l_tokens"] for r in rows)
    return dict(
        label=label, note=note, n=n,
        always_small=dict(correct=sum(r["s_ok"] for r in rows),
                          cost=round(100 * statistics.mean(r["s_tokens"] for r in rows) / base, 1)),
        always_large=dict(correct=sum(r["l_ok"] for r in rows), cost=100.0),
        gate=policy_rows(rows, targets, base, fixed))


def calibration_table(cal):
    from app.router.gate import wilson_lower
    return [dict(model=m, evidence=c, correct=k, n=n, lower_bound=round(wilson_lower(k, n), 3))
            for (m, c), (k, n) in sorted(cal.counts.items())]


def commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=ROOT, text=True).strip()
    except Exception:
        return None


def main():
    from app.llm import GroqClient
    from scripts.smoke import answer_keys, questions

    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", nargs="+", type=float, default=list(DEFAULT_TARGETS))
    args = parser.parse_args()
    keys, client = answer_keys(), GroqClient()

    dev = build_rows(client, keys, questions("calibration"))
    unseen = build_rows(client, keys, questions("unseen"))
    frozen = Calibration.from_json(ROOT / "data" / "calibration.json")
    groups = json.loads((ROOT / "data" / "unseen_groups.json").read_text())

    sets = [summarize(dev, args.targets, label="Development (140 questions)",
                      note="Each problem type is judged by a table built from the other types.")]
    unseen_set = summarize(unseen, args.targets, fixed=frozen, label="Unseen (30 questions)",
                           note="Run once with the frozen rules and calibration table.")
    unseen_set["groups"] = [
        summarize([r for r in unseen if r["id"] in set(groups[g])], args.targets, fixed=frozen,
                  label=title)
        for g, title in (("new_topic", "New topics"), ("topic_seen_before", "Topics seen before"))]
    sets.append(unseen_set)

    data = dict(generated=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                commit=commit(), price_ratio=PRICE_RATIO, default_target=0.90,
                calibration=calibration_table(frozen), sets=sets, limits=LIMITS)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
