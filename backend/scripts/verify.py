"""Run the checks on saved answers. Makes no API calls.

Usage (from the backend folder):
    python -m scripts.verify --model small
"""
import argparse

from app.config import MODELS
from app.llm import GroqClient
from app.schemas import AnswerField
from app.scoring import score
from app.verifiers import verify
from scripts.smoke import load, questions


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=MODELS, default="small")
    parser.add_argument("--split", choices=("dev", "test", "calibration", "all"), default="all")
    args = parser.parse_args()

    client = GroqClient()
    keys = {k["id"]: k for k in load("answers.jsonl")}
    total = before = after = flagged_wrong = passed_wrong = flagged_right = 0
    verdicts = {"pass": 0, "fail": 0, "not_applicable": 0}
    for q in questions(args.split):
        fields = [AnswerField(**f) for f in q["answer_fields"]]
        result = client.cached(args.model, q["question"], fields)
        if result is None:
            continue
        key = keys[q["id"]]
        report = verify(q["question"], result.solution, fields)
        right = score(result.solution, key)
        fixed_right = score(report.corrected or result.solution, key)
        total, before, after = total + 1, before + right, after + fixed_right
        verdicts[report.verdict] += 1
        flagged_wrong += (not right) and report.verdict == "fail"
        passed_wrong += (not right) and report.verdict == "pass"
        flagged_right += right and report.verdict == "fail"
        if right and report.verdict == "pass":
            continue
        print(f"{q['id']}  model {'right' if right else 'WRONG'}  checks: {report.verdict}")
        for check in report.checks:
            if check.status != "pass":
                print(f"     {check.name} [{check.answer}] {check.status}: {check.detail}")
        if result.solution:
            for a in result.solution.answers:
                print(f"     formula [{a.name}]: {a.expression}  with "
                      + ", ".join(f"{v.name}={v.value:g} {v.unit}" for v in a.variables))
        if report.corrected:
            print(f"     corrected answer is {'right' if fixed_right else 'WRONG'}")
    if not total:
        print("No saved answers. Run scripts.smoke first.")
        return
    print(f"\n{total} saved answers from the {args.model} model")
    print(f"Verdicts: {verdicts}")
    print(f"Wrong answers flagged: {flagged_wrong}, wrong answers passed: {passed_wrong}, "
          f"right answers flagged: {flagged_right}")
    print(f"Correct before repair: {before}/{total}, after repair: {after}/{total}")


if __name__ == "__main__":
    main()
