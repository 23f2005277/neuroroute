"""Recover cached model replies that were rejected only for a duplicated "value" key.

No API calls, no tokens. Dry run by default:
    python -m scripts.salvage_cache
Write the changes (a backup copy of the database is made first):
    python -m scripts.salvage_cache --apply

Token counts for rejected replies were never recorded (Groq's 400 response has no
usage), so recovered rows count 0 tokens, as they did before.
"""
import argparse
import shutil

from app.config import Settings
from app.llm.salvage import salvage
from app.llm.store import Store
from app.schemas import LLMResult


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    settings = Settings()
    store = Store(settings.db_path)
    rows = store._run("SELECT key, result FROM cache WHERE result LIKE '%invalid_output_rejected%'")
    recovered, left = [], 0
    for key, text in rows:
        result = LLMResult.model_validate_json(text)
        solution = salvage(result.raw)
        if solution is None:
            left += 1
            continue
        recovered.append((key, result.model_copy(update={
            "solution": solution, "error": None, "salvaged": True})))
    print(f"{len(rows)} rejected replies: {len(recovered)} recoverable, {left} left as rejected")
    if not args.apply:
        print("Dry run. Add --apply to write (a backup is made first).")
        return
    if recovered:
        backup = settings.db_path.with_suffix(".db.bak")
        shutil.copy(settings.db_path, backup)
        for key, result in recovered:
            store.put(key, result.model_dump_json())
        print(f"Updated {len(recovered)} rows. Backup: {backup}")


if __name__ == "__main__":
    main()
