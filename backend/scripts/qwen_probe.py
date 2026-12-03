"""Find which request settings make the second model (Qwen) return usable JSON.

Tries several variants on a few development questions and prints, for each, how many
replies were usable and correct, plus a sample of any rejection. Nothing is saved to
the cache, and the unseen set can't be used here.

    python -m scripts.qwen_probe --limit 5

Costs a few thousand Qwen tokens per variant.
"""
import argparse
import asyncio
import copy

from app.config import MODELS
from app.llm import GroqClient, LLMError
from app.schemas import AnswerField
from app.scoring import score
from scripts.smoke import answer_keys, questions

REASONING = ("reasoning_effort", "reasoning_format")


def without_reasoning(p):
    return {k: v for k, v in p.items() if k not in REASONING}


def with_reasoning(effort):
    return lambda p: {**without_reasoning(p), "reasoning_effort": effort,
                      "reasoning_format": "hidden"}


def best_effort(p):
    p = copy.deepcopy(p)
    p["response_format"]["json_schema"]["strict"] = False
    return p


def json_object_mode(p):
    return {**p, "response_format": {"type": "json_object"}}


VARIANTS = (
    ("current settings (reasoning none, hidden)", lambda p: p),
    ("no reasoning settings", without_reasoning),
    ("reasoning low, hidden", with_reasoning("low")),
    ("reasoning medium, hidden", with_reasoning("medium")),
    ("schema not strict (best effort)", best_effort),
    ("JSON object mode, no schema", json_object_mode),
)


async def probe(client, qs, keys, variants=VARIANTS, pause=1.0):
    rows = []
    for name, change in variants:
        usable = right = tokens = 0
        sample = ""
        for q in qs:
            fields = [AnswerField(**f) for f in q["answer_fields"]]
            payload = change(client._payload(MODELS["second"], q["question"], fields))
            try:
                result = await client._request(payload)
            except LLMError as exc:
                sample = sample or str(exc)[:200]
                continue
            tokens += result.total_tokens
            if result.solution is not None:
                usable += 1
                right += bool(score(result.solution, keys[q["id"]]))
            else:
                sample = sample or f"{result.error}: {result.raw[-160:]}"
            await asyncio.sleep(pause)
        rows.append(dict(name=name, usable=usable, right=right, n=len(qs),
                         tokens=tokens, sample=sample))
    return rows


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--variants", default="",
                        help="comma-separated words; keep variants whose name contains any "
                             "(e.g. 'low,not strict')")
    parser.add_argument("--pause", type=float, default=1.0)
    args = parser.parse_args()
    qs = questions(args.split)[: args.limit]
    words = [w.strip().lower() for w in args.variants.split(",") if w.strip()]
    chosen = tuple(v for v in VARIANTS if not words or any(w in v[0].lower() for w in words))
    for r in await probe(GroqClient(), qs, answer_keys(), chosen, args.pause):
        print(f"{r['name']:44s} usable {r['usable']}/{r['n']}  correct {r['right']}/{r['n']}  "
              f"tokens {r['tokens']}")
        if r["sample"]:
            print(f"    e.g. {r['sample']}")


if __name__ == "__main__":
    asyncio.run(main())
