"""How much does the clustering of the calibration set weaken the Wilson bound?

The gate treats every calibration question as an independent trial. They are not: the
set is 10 templated problem types (families) with about 15 variations each, so one
family's quirk (a unit the verifier cannot parse, say) repeats in all its variations.
The Wilson bound on 91 questions is therefore a statement about THESE families, not
about a new kind of question.

This script does not change any rule. It reads the cache (no API calls) and shows, for
each (model, evidence class), the gate's own question-level bound next to bounds that
respect the clustering:

  question-level  the gate's Wilson bound, n = questions (what the gate uses)
  family-level    Wilson bound with n = families: how many families had no wrong answer
                  in this class. This is stricter on purpose. It is the honest answer to
                  "if I draw a NEW family, how often will it be clean?"
  bootstrap       5th percentile of accuracy when whole families are resampled
                  (degenerate when almost nothing is wrong, so read it with the others)

Usage (from the backend folder):
    python -m scripts.cluster_check | tee results/cluster-check-calibration.txt
"""
import argparse
import random
import statistics
from collections import defaultdict

from app.router.gate import wilson_lower
from scripts.gate_study import build_rows
from scripts.smoke import answer_keys, questions

CLASSES = ("verified", "numeric_only", "unchecked")


def tally(rows):
    """(model, class) -> {family: [right, total]}. Fail is never an accept candidate."""
    out = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in rows:
        for model, cls, ok in (("small", r["s_cls"], r["s_ok"]),
                               ("large", r["l_cls"], r["l_ok"])):
            if cls == "fail":
                continue
            cell = out[(model, cls)][r["family"]]
            cell[0] += ok
            cell[1] += 1
    return out


def bootstrap_lower(families, draws=5000, seed=0):
    """5th percentile of pooled accuracy when families are resampled with replacement."""
    rng = random.Random(seed)
    cells = list(families.values())
    stats = []
    for _ in range(draws):
        pick = [rng.choice(cells) for _ in cells]
        total = sum(n for _, n in pick)
        stats.append(sum(k for k, _ in pick) / total)
    stats.sort()
    return stats[int(0.05 * draws)]


def summarise(families):
    k = sum(c[0] for c in families.values())
    n = sum(c[1] for c in families.values())
    m = len(families)
    clean = sum(1 for c in families.values() if c[0] == c[1])
    return dict(k=k, n=n, m=m, clean=clean,
                question=wilson_lower(k, n), family=wilson_lower(clean, m),
                worst=min(c[0] / c[1] for c in families.values()),
                boot=bootstrap_lower(families))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all"),
                        default="calibration")
    args = parser.parse_args()
    from app.llm import GroqClient
    rows = build_rows(GroqClient(), answer_keys(), questions(args.split))
    if not rows:
        raise SystemExit("No cached small and large results for this split.")
    fams = len({r["family"] for r in rows})
    print(f"{len(rows)} questions in {fams} problem types (split={args.split})\n")
    print(f"{'model':6s} {'evidence':13s} {'right':>8s} {'families':>9s} {'clean fam.':>10s} "
          f"{'question LB':>11s} {'family LB':>9s} {'bootstrap':>9s} {'worst fam.':>10s}")
    for (model, cls), families in sorted(tally(rows).items()):
        if cls not in CLASSES:
            continue
        s = summarise(families)
        print(f"{model:6s} {cls:13s} {s['k']:3d}/{s['n']:<4d} {s['m']:9d} "
              f"{s['clean']:>5d}/{s['m']:<4d} {s['question']:11.3f} {s['family']:9.3f} "
              f"{s['boot']:9.3f} {s['worst']:10.2f}")
    sizes = [len([r for r in rows if r["family"] == f]) for f in {r["family"] for r in rows}]
    print(f"\nQuestions per family: min {min(sizes)}, median {statistics.median(sizes):g}, "
          f"max {max(sizes)}.")
    print("question LB = what the gate uses (treats questions as independent).")
    print("family LB   = Wilson bound on the share of problem types with no wrong answer in "
          "that class; the question-level bound overstates reliability for NEW problem types.")


if __name__ == "__main__":
    main()
