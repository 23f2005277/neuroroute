"""Compare always-small, always-large and adaptive routing.

By default only saved answers are used (no API calls). Add --live to fetch
missing ones.

    python -m scripts.evaluate
"""
import argparse
import asyncio
import statistics

from app import router
from app.config import MODELS
from app.llm import GroqClient, LLMError, ModelUnavailable
from app.schemas import AnswerField, ModelSolution, SolveRequest
from app.scoring import score
from scripts.smoke import load, questions


class Replay:
    def __init__(self, client):
        self.client = client

    async def solve(self, key, question, fields):
        result = self.client.cached(key, question, fields)
        if result is None:
            raise ModelUnavailable(f"{key}: no saved answer")
        return result


async def run(policy, question, fields, client, target):
    """Return (solution, tokens, cost, latency, escalated, status)."""
    if policy == "adaptive":
        request = SolveRequest(question=question, answer_fields=fields,
                               reliability_target=target)
        response = await router.solve(request, client)
        calls = sum(s.node.endswith("_solver") for s in response.route)
        t = response.totals
        return (ModelSolution(answers=response.answers), t.tokens, t.est_cost_usd,
                t.latency_ms, calls > 1, response.status)
    r = await client.solve(policy, question, fields)
    cost = MODELS[policy].estimated_cost(r.prompt_tokens, r.completion_tokens)
    return r.solution, r.total_tokens, cost, r.latency_ms, False, "-"


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--target", type=float, default=0.9)
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all"), default="all")
    args = parser.parse_args()
    client = GroqClient()
    if not args.live:
        client = Replay(client)

    keys = {k["id"]: k for k in load("answers.jsonl")}
    results = {p: {} for p in ("small", "large", "adaptive")}
    for q in questions(args.split):
        fields = [AnswerField(**f) for f in q["answer_fields"]]
        for policy in results:
            try:
                out = await run(policy, q["question"], fields, client, args.target)
            except (LLMError, router.NoModelAvailable) as exc:
                print(f"{q['id']} {policy}: skipped ({exc})")
                continue
            results[policy][q["id"]] = (score(out[0], keys[q["id"]]), *out[1:])

    # Compare every policy on exactly the same questions.
    shared = sorted(set.intersection(*(set(r) for r in results.values())))
    if not shared:
        print("No question has answers for every policy. Run scripts.smoke first.")
        return
    total = len(questions(args.split))
    print(f"\n{len(shared)} of {total} questions (split: {args.split}), "
          f"reliability target {args.target}")
    print(f"{'policy':10}{'correct':>9}{'tokens':>9}{'est. USD':>11}"
          f"{'median ms':>11}{'escalated':>11}")
    for policy, rows in results.items():
        data = [rows[i] for i in shared]
        print(f"{policy:10}{sum(d[0] for d in data):>6}/{len(data):<2}"
              f"{sum(d[1] for d in data):>9}{sum(d[2] for d in data):>11.5f}"
              f"{statistics.median(d[3] for d in data):>11.0f}"
              f"{sum(d[4] for d in data):>11}")
    data = results["adaptive"]
    for status in ("checked", "likely", "unverified"):
        ids = [i for i in shared if data[i][5] == status]
        wrong = [i for i in ids if not data[i][0]]
        print(f"adaptive '{status}': {len(ids)} answers, wrong: {wrong or 'none'}")


if __name__ == "__main__":
    asyncio.run(main())
