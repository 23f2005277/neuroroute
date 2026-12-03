"""Re-run cached replies that were cut off at the output cap (e.g. Q98).

The retry uses a larger cap (Settings.retry_max_completion_tokens) and stores the
result under the ORIGINAL cache key, so every other cached answer stays valid.
Dry run by default (no API calls):
    python -m scripts.retry_truncated --model large --split calibration
Make the calls:
    python -m scripts.retry_truncated --model large --split calibration --apply

Each retry costs one request and roughly the new cap in tokens, so check the
daily quota first (the dry run prints the 24-hour token count).
"""
import argparse
import asyncio

from app.config import MODELS
from app.llm import GroqClient, LLMError
from app.schemas import AnswerField
from scripts.smoke import questions


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=MODELS, default="large")
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all", "unseen"),
                        default="calibration")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    client = GroqClient()
    todo = []
    for q in questions(args.split):
        fields = [AnswerField(**f) for f in q["answer_fields"]]
        hit = client.cached(args.model, q["question"], fields)
        if hit is not None and hit.error == "truncated" and not hit.retried:
            todo.append((q, fields))
    used = client.quota(args.model)["tokens_last_24h"]
    print(f"{len(todo)} truncated {args.model} replies: {', '.join(q['id'] for q, _ in todo) or 'none'}")
    print(f"Tokens used by {args.model} in the last 24 hours: {used} (daily limit 200000)")
    if not args.apply or not todo:
        if todo:
            print("Dry run. Add --apply to retry them.")
        return
    for q, fields in todo:
        try:
            result = await client.retry_truncated(args.model, q["question"], fields)
        except LLMError as exc:
            print(f"{q['id']}  stopped: {exc}. Nothing was changed for this question.")
            return
        state = ("now has an answer" if result and result.solution
                 else f"still unusable ({result.error if result else 'skipped'})")
        print(f"{q['id']}  {state}")


if __name__ == "__main__":
    asyncio.run(main())
