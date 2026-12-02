"""Build the per-(model, evidence class) calibration table from cached runs.

Reads the SQLite cache that `smoke` wrote on earlier runs and the answer key.
Makes NO API calls, so it's free to run.

Usage (from the backend folder):
    python -m scripts.build_calibration
    python -m scripts.build_calibration --split calibration --out data/calibration.json
    python -m scripts.build_calibration --models small large

The output is loaded by the FastAPI app at startup; with it in place, the
router's accept rule switches from hard-coded thresholds to a Wilson lower
bound on the measured accuracy of each (model, evidence class) pair.
"""
import argparse
from collections import defaultdict
from pathlib import Path

from app.config import MODELS, ROOT
from app.llm import GroqClient
from app.router.gate import Calibration, evidence_class
from app.schemas import AnswerField
from app.scoring import score
from app.verifiers import verify
from scripts.smoke import load, questions


def build(models, split):
    client = GroqClient()
    keys = {k["id"]: k for k in load("answers.jsonl")}
    counts: dict = defaultdict(lambda: [0, 0])  # (model, class) -> [k, n]
    seen: dict = defaultdict(int)
    missing: dict = defaultdict(int)
    for model in models:
        for q in questions(split):
            fields = [AnswerField(**f) for f in q["answer_fields"]]
            result = client.cached(model, q["question"], fields)
            if result is None:
                missing[model] += 1
                continue
            seen[model] += 1
            report = verify(q["question"], result.solution, fields)
            cls = evidence_class(report)
            if cls == "fail":
                # Fail is never an accept candidate, so it doesn't enter the
                # calibration table. The gate rejects it outright.
                continue
            right = score(result.solution, keys[q["id"]])
            counts[(model, cls)][1] += 1
            if right:
                counts[(model, cls)][0] += 1
    return seen, missing, {k: tuple(v) for k, v in counts.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all"),
                        default="calibration")
    parser.add_argument("--models", nargs="+", default=["small", "large"],
                        choices=list(MODELS))
    parser.add_argument("--out", default=str(ROOT / "data" / "calibration.json"))
    args = parser.parse_args()

    seen, missing, counts = build(args.models, args.split)
    if not counts:
        raise SystemExit(
            "No cached results found. Run `python -m scripts.smoke --model small "
            f"--split {args.split}` first, then re-run this script.")

    cal = Calibration(counts=counts)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(cal.to_json(), encoding="utf-8")

    print(f"Wrote {out} from split={args.split}")
    for model in args.models:
        print(f"\n{model}: {seen[model]} cached, {missing[model]} missing from cache")
        for cls in ("verified", "numeric_only", "unchecked"):
            k, n = cal.sample(model, cls)
            lb = cal.lower_bound(model, cls)
            print(f"  {cls:14s} {k:3d}/{n:<3d}  Wilson lower bound {lb:.3f}")
        best = cal.best_achievable(model)
        print(f"  best achievable (strongest class): {best:.3f}")


if __name__ == "__main__":
    main()
