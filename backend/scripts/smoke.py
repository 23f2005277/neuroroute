"""Send a few development questions to one model and score the answers.

Usage (from the backend folder):
    python -m scripts.smoke --model small --split test
"""
import argparse
import asyncio
import json

from app.config import MODELS, ROOT
from app.llm import GroqClient, LLMError
from app.schemas import AnswerField
from app.scoring import score


def questions(split: str) -> list[dict]:
    rows = load("questions.jsonl")
    return rows if split == "all" else [q for q in rows if q.get("split") == split]


def load(name: str) -> list[dict]:
    text = (ROOT / "data" / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=MODELS, default="small")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all"), default="all")
    args = parser.parse_args()

    client = GroqClient()
    keys = {k["id"]: k for k in load("answers.jsonl")}
    done = correct = tokens = 0
    for q in questions(args.split)[: args.limit]:
        fields = [AnswerField(**f) for f in q["answer_fields"]]
        try:
            result = await client.solve(args.model, q["question"], fields)
        except LLMError as exc:
            print(f"{q['id']}  stopped: {exc}")
            break
        ok = score(result.solution, keys[q["id"]])
        done, correct, tokens = done + 1, correct + ok, tokens + result.total_tokens
        shown = (", ".join(f"{a.value:g} {a.unit}" for a in result.solution.answers)
                 if result.solution else result.error)
        print(f"{q['id']}  {'OK   ' if ok else 'WRONG'}  {shown}  "
              f"[{result.total_tokens} tokens, {result.latency_ms} ms"
              f"{', cached' if result.cached else ''}]")
    if done:
        print(f"\n{correct}/{done} correct, average {tokens / done:.0f} tokens")
        print("Quota:", client.quota(args.model))


if __name__ == "__main__":
    asyncio.run(main())
