"""Replay the router against simulated model outages. No API calls, no quota.

Each model's recorded answers (from the cache) are served unless the scenario says the
model is down, out of quota, or flaky. This tests the routing and fallback logic, not
real network behaviour: latencies are the recorded ones, and a model with no recorded
answer for a question (the second model, unless you ran it) counts as unavailable.

    python -m scripts.outage_sim
    python -m scripts.outage_sim --split calibration --target 0.95

What to read in the table:
  answered     the router returned an answer (otherwise it reported no model available)
  wrong+sure   wrong answers labelled checked or likely. This is the number that matters.
  wrong+flag   wrong answers labelled unverified, so the user was warned
"""
import argparse
import asyncio
import random
from collections import Counter

from app.config import ROOT
from app.llm import GroqClient, ModelUnavailable, QuotaExhausted
from app.router import NoModelAvailable, solve
from app.router.gate import Calibration
from app.schemas import AnswerField, ModelSolution, SolveRequest
from app.scoring import score

SCENARIOS = (
    ("normal", {}),
    ("small down", {"small": "down"}),
    ("large down", {"large": "down"}),
    ("large quota ends after 20 calls", {"large": ("quota", 20)}),
    ("small and large down", {"small": "down", "large": "down"}),
    ("30% random failures", {"small": ("flaky", 0.3), "large": ("flaky", 0.3)}),
)


class ReplayClient:
    def __init__(self, base, spec, seed=0):
        self.base, self.spec = base, spec
        self.calls, self.rng = Counter(), random.Random(seed)

    async def solve(self, key, question, fields):
        self.calls[key] += 1
        rule = self.spec.get(key)
        if rule == "down":
            raise ModelUnavailable(f"{key}: simulated outage")
        if isinstance(rule, tuple) and rule[0] == "quota" and self.calls[key] > rule[1]:
            raise QuotaExhausted(key, 3600)
        if isinstance(rule, tuple) and rule[0] == "flaky" and self.rng.random() < rule[1]:
            raise ModelUnavailable(f"{key}: simulated failure")
        hit = self.base.cached(key, question, fields)
        if hit is None:
            raise ModelUnavailable(f"{key}: no recorded reply")
        return hit


async def run_scenario(spec, base, qs, keys, calibration, target):
    client = ReplayClient(base, spec)
    stats = Counter()
    for q in qs:
        request = SolveRequest(question=q["question"], answer_fields=q["answer_fields"],
                               reliability_target=target)
        try:
            response = await solve(request, client, calibration=calibration)
        except NoModelAvailable:
            stats["unanswered"] += 1
            continue
        stats["answered"] += 1
        stats[response.status] += 1
        stats["large_called"] += any(s.node == "large_solver" for s in response.route)
        stats["tokens"] += response.totals.tokens
        right = score(ModelSolution(answers=response.answers), keys[q["id"]])
        stats["correct"] += right
        if not right:
            stats["wrong_sure" if response.status in ("checked", "likely") else "wrong_flag"] += 1
    return stats


def table(rows):
    print(f"{'scenario':34s} {'answered':>9s} {'correct':>8s} {'checked':>8s} {'likely':>7s} "
          f"{'unverif.':>8s} {'wrong+sure':>10s} {'wrong+flag':>10s} {'large used':>10s}")
    for name, s in rows:
        n = s["answered"] + s["unanswered"]
        print(f"{name:34s} {s['answered']:4d}/{n:<4d} {s['correct']:8d} {s['checked']:8d} "
              f"{s['likely']:7d} {s['unverified']:8d} {s['wrong_sure']:10d} "
              f"{s['wrong_flag']:10d} {s['large_called']:10d}")


async def main() -> None:
    from scripts.smoke import answer_keys, questions

    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all"),
                        default="calibration")
    parser.add_argument("--target", type=float, default=0.9)
    args = parser.parse_args()

    base, keys = GroqClient(), answer_keys()
    calibration = Calibration.from_json(ROOT / "data" / "calibration.json")
    qs = [q for q in questions(args.split)
          if base.cached("small", q["question"], [AnswerField(**f) for f in q["answer_fields"]])]
    if not qs:
        raise SystemExit("No recorded small-model answers for this split.")
    print(f"{len(qs)} questions, target {args.target}, frozen calibration table\n")
    table([(name, await run_scenario(spec, base, qs, keys, calibration, args.target))
           for name, spec in SCENARIOS])
    print("\nRecorded answers are replayed, so this shows routing and fallback behaviour, "
          "not real network timing. On the calibration split the table is in-sample.")


if __name__ == "__main__":
    asyncio.run(main())
