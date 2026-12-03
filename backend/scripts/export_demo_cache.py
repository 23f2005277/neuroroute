"""Save cached answers for the example questions to data/demo_cache.jsonl.

Usage (from the backend folder):
    python -m scripts.export_demo_cache

The deployed backend loads this file at startup, so the example questions answer
instantly with no Groq quota. The rows are real model replies from your own runs,
stored under the same cache key the live router uses. No API calls are made.
Only the small and large models are exported; questions without a cached reply
are skipped and listed.
"""
import json
import re

from app.config import MODELS, ROOT
from app.llm import GroqClient
from app.schemas import AnswerField

EXAMPLES = ROOT / "frontend" / "src" / "examples.js"
OUT = ROOT / "data" / "demo_cache.jsonl"


def example_questions(text: str) -> list[dict]:
    """The {question, fields} entries of frontend/src/examples.js."""
    body = text[text.index("["): text.rindex("]") + 1]
    return json.loads(re.sub(r",(\s*[\]}])", r"\1", body))


def rows_for(client, questions, models=("small", "large")):
    rows, missing = [], []
    for q in questions:
        fields = [AnswerField(**f) for f in q["fields"]]
        for model in models:
            payload = client._payload(MODELS[model], q["question"].strip(), fields)
            key = client.cache_key(payload)
            result = client.store.get(key)
            if result is None:
                missing.append((model, q["label"]))
            else:
                rows.append({"key": key, "result": result})
    return rows, missing


def main():
    client = GroqClient()
    rows, missing = rows_for(client, example_questions(EXAMPLES.read_text(encoding="utf-8")))
    OUT.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    print(f"wrote {len(rows)} cached replies to {OUT}")
    for model, label in missing:
        print(f"  no cached {model} reply for: {label}")


if __name__ == "__main__":
    main()
