"""How much could a learned "skip the small model" router save?

Works from the text logs of `smoke` and `verify` (save them with `| tee`), so it
needs no API calls and no quota:

    python -m scripts.routing_study --small results/calib-small.txt \
        --large results/calib-large.txt --split calibration

Cost is counted in small-model-token equivalents. Both models list the same
per-token price ratio (large = 2x small for input and output), so
cost = small_tokens + 2 * large_tokens whatever the input/output split.

The router must learn from what it can see at run time: the verifier's verdict,
not the answer key. So the learning target is "did the small model's answer pass
verification", never "was it correct".
"""
import argparse
import math
import re
import statistics
from collections import Counter, defaultdict

from scripts.smoke import load, questions

RUN = re.compile(r"^(Q\d+)\s+(OK|WRONG)\s+(.*?)\s+\[(\d+) tokens, (\d+) ms(?:, cached)?\]")
CHECK = re.compile(r"^(Q\d+)\s+model (?:right|WRONG)\s+checks: (\w+)")
PRICE_RATIO = 2.0


def read_log(path):
    runs, verdicts = {}, {}
    for line in open(path, encoding="utf-8"):
        if m := RUN.match(line):
            qid, ok, text, tokens, ms = m.groups()
            runs[qid] = dict(ok=ok == "OK", tokens=int(tokens), ms=int(ms),
                             usable=text not in ("invalid_output_rejected", "truncated"))
        elif m := CHECK.match(line):
            verdicts[m.group(1)] = m.group(2)
    for qid in runs:
        runs[qid]["verdict"] = verdicts.get(qid, "pass")
    return runs


def mask(text):
    return re.sub(r"-?\d+(\.\d+)?", "#", text.lower())


def words(text):
    return Counter(re.findall(r"[a-z#/^]+", mask(text)))


def cosine(a, b):
    dot = sum(a[w] * b[w] for w in a if w in b)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def generic_features(q):
    t = q["question"]
    return [min(len(re.findall(r"\d+(?:\.\d+)?", t)) / 10, 1.5),
            len(t.split()) / 50,
            len(q["answer_fields"]) / 2,
            1.0 if re.search(r"km/h|\bg\b|cm\^3|kN", t) else 0.0,
            1.0 if q["domain"] == "math" else 0.0]


def fit_logistic(rows, labels, steps=400, lr=0.5):
    w = [0.0] * (len(rows[0]) + 1)
    for _ in range(steps):
        grad = [0.0] * len(w)
        for x, y in zip(rows, labels):
            z = w[0] + sum(wi * xi for wi, xi in zip(w[1:], x))
            p = 1 / (1 + math.exp(-max(min(z, 30), -30)))
            grad[0] += p - y
            for i, xi in enumerate(x):
                grad[i + 1] += (p - y) * xi
        w = [wi - lr * g / len(rows) for wi, g in zip(w, grad)]
    return w


def predict(w, x):
    z = w[0] + sum(wi * xi for wi, xi in zip(w[1:], x))
    return 1 / (1 + math.exp(-max(min(z, 30), -30)))


def outcome(r, skip_small):
    """Return (correct, cost, latency_ms, escalated) for one question."""
    s, l = r["small"], r["large"]
    s_cost, l_cost = s["tokens"], PRICE_RATIO * l["tokens"]
    if skip_small:
        if l["usable"]:
            return l["ok"], l_cost, l["ms"], False
        return s["ok"], l_cost + s_cost, l["ms"] + s["ms"], True
    if s["verdict"] == "pass":
        return s["ok"], s_cost, s["ms"], False
    if l["usable"]:
        return l["ok"], s_cost + l_cost, s["ms"] + l["ms"], True
    return s["ok"], s_cost + l_cost, s["ms"] + l["ms"], True


def wilson_lower(k, n, z=1.645):
    if n == 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - margin) / d


def gated(r, accept_small):
    s, l = r["small"], r["large"]
    if accept_small:
        return s["ok"], s["tokens"], s["ms"], False
    cost = s["tokens"] + PRICE_RATIO * l["tokens"]
    ms = s["ms"] + l["ms"]
    return (l["ok"] if l["usable"] else s["ok"]), cost, ms, True


def summarise(name, rows, decide):
    out = [outcome(r, decide(r)) for r in rows]
    n = len(out)
    return (name, sum(o[0] for o in out), n, statistics.mean(o[1] for o in out),
            statistics.mean(o[2] for o in out), sum(o[3] for o in out))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--small", required=True)
    parser.add_argument("--large", required=True)
    parser.add_argument("--split", default="calibration")
    args = parser.parse_args()

    small, large = read_log(args.small), read_log(args.large)
    for label, path, runs in (("small", args.small, small), ("large", args.large, large)):
        if not runs:
            raise SystemExit(f"No result lines found in the {label} log ({path}). "
                             f"Expected lines like 'Q46  OK  1.25 m/s^2 ... [819 tokens, 602 ms]'. "
                             f"Check it with: head -5 {path}")
    keys = {k["id"]: k for k in load("answers.jsonl")}
    rows = []
    for q in questions(args.split):
        if q["id"] in small and q["id"] in large:
            rows.append(dict(q=q, small=small[q["id"]], large=large[q["id"]],
                             family=keys[q["id"]]["concept"], bow=words(q["question"])))
    n = len(rows)
    if not n:
        raise SystemExit(f"Logs have {len(small)} small and {len(large)} large results, but none match "
                         f"the '{args.split}' split. Try --split all.")
    print(f"{n} questions, {len({r['family'] for r in rows})} problem types\n")

    print("Per problem type: small correct / small passes verification / large correct")
    by = defaultdict(list)
    for r in rows:
        by[r["family"]].append(r)
    for fam, rs in sorted(by.items()):
        print(f"  {fam:36s} {sum(r['small']['ok'] for r in rs):2d}/{len(rs):2d}  "
              f"{sum(r['small']['verdict'] == 'pass' for r in rs):2d}/{len(rs):2d}  "
              f"{sum(r['large']['ok'] for r in rs):2d}/{len(rs):2d}")

    esc = [r for r in rows if r["small"]["verdict"] != "pass"]
    print(f"\nAdaptive escalates {len(esc)}/{n} questions. Of those, small was already "
          f"right on {sum(r['small']['ok'] for r in esc)} (unnecessary escalations).")

    avg_s = statistics.mean(r["small"]["tokens"] for r in rows)
    avg_l = statistics.mean(r["large"]["tokens"] for r in rows)
    threshold = avg_s / (PRICE_RATIO * avg_l)
    print(f"Break-even: starting with small pays only if P(small passes) > {threshold:.2f}")

    # Run-time learning targets (verifier pass), two honest tests.
    def knn_loo(i, k=5):
        sims = sorted(((cosine(rows[i]["bow"], r["bow"]), j) for j, r in enumerate(rows) if j != i),
                      reverse=True)[:k]
        return sum(rows[j]["small"]["verdict"] == "pass" for _, j in sims) / k

    def lofo_logistic(i):
        fam = rows[i]["family"]
        train = [r for r in rows if r["family"] != fam]
        w = fit_logistic([generic_features(r["q"]) for r in train],
                         [1 if r["small"]["verdict"] == "pass" else 0 for r in train])
        return predict(w, generic_features(rows[i]["q"]))

    seen = [knn_loo(i) for i in range(n)]
    unseen = [lofo_logistic(i) for i in range(n)]
    index = {id(r): i for i, r in enumerate(rows)}

    policies = [
        ("always small", lambda r: False, True),
        ("always large", lambda r: True, False),
    ]
    results = []
    results.append(summarise("always small (no verifier)", rows, lambda r: False))
    s_only = sum(r["small"]["ok"] for r in rows)
    results[0] = ("always small", s_only, n, statistics.mean(r["small"]["tokens"] for r in rows),
                  statistics.mean(r["small"]["ms"] for r in rows), 0)
    results.append(("always large", sum(r["large"]["ok"] for r in rows), n,
                    PRICE_RATIO * avg_l, statistics.mean(r["large"]["ms"] for r in rows), 0))
    results.append(summarise("adaptive (start small, verify)", rows, lambda r: False))
    results.append(summarise("pre-router, SEEN types (kNN)", rows,
                             lambda r: seen[index[id(r)]] < threshold))
    results.append(summarise("pre-router, NEW type (generic)", rows,
                             lambda r: unseen[index[id(r)]] < threshold))
    results.append(summarise("oracle pre-router (upper bound)", rows,
                             lambda r: r["small"]["verdict"] != "pass"))

    print(f"\n{'policy':36s} {'correct':>9s} {'cost*':>7s} {'ms':>6s} {'escal.':>7s}")
    base = results[1][3]
    for name, ok, total, cost, ms, e in results:
        print(f"{name:36s} {ok:3d}/{total:<4d} {100 * cost / base:6.0f}% {ms:6.0f} {e:7d}")
    print("* cost relative to always-large (small-token equivalents)")

    ideal = [gated(r, r["small"]["ok"]) for r in rows]
    print(f"\nIf the verifier were perfect (escalate only when small is wrong): "
          f"{sum(o[0] for o in ideal)}/{n} correct, "
          f"{100 * statistics.mean(o[1] for o in ideal) / base:.0f}% of always-large cost")

    # Reliability dial: accept the small answer when the evidence for its verdict
    # class (pass / not_applicable / fail) is strong enough. The evidence table is
    # built from the OTHER problem types, so each type is judged as if it were new.
    print("\nReliability dial, leave-one-problem-type-out (95% one-sided Wilson bound)")
    print(f"{'target':>7s} {'correct':>9s} {'cost*':>7s} {'ms':>6s} {'accepted small':>15s}")
    for target in (0.80, 0.85, 0.90, 0.95, 0.99):
        outs = []
        for r in rows:
            others = [x for x in rows if x["family"] != r["family"]]
            same = [x for x in others if x["small"]["verdict"] == r["small"]["verdict"]]
            lb = wilson_lower(sum(x["small"]["ok"] for x in same), len(same))
            outs.append(gated(r, lb >= target and r["small"]["usable"]))
        print(f"{target:7.2f} {sum(o[0] for o in outs):3d}/{n:<4d} "
              f"{100 * statistics.mean(o[1] for o in outs) / base:6.0f}% "
              f"{statistics.mean(o[2] for o in outs):6.0f} {n - sum(o[3] for o in outs):15d}")
    cls = Counter((r["small"]["verdict"], r["small"]["ok"]) for r in rows)
    print("\nSmall-model evidence (verdict, correct): " +
          ", ".join(f"{v}/{'right' if ok else 'wrong'}={c}" for (v, ok), c in sorted(cls.items())))


if __name__ == "__main__":
    main()
