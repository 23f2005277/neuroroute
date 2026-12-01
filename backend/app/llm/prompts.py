"""Prompts. Bump PROMPT_VERSION whenever the wording changes."""
from ..schemas import AnswerField

PROMPT_VERSION = "v2"

SYSTEM = """You solve numerical physics and mathematics questions.
Return one entry in "answers" for each requested quantity, using its exact name.
For each entry:
- "variables": every input taken from the question and every physical constant,
  each with a short letter name (such as v, m, theta), numeric value and unit.
- "expression": only the right-hand side of a formula, written with those
  variable names. Do not type input values or constants as numbers in it.
  Only mathematical factors such as 2 or 0.5, and pi, may appear as numbers.
  Allowed: + - * / **, parentheses, sqrt, abs, sin, cos, tan, asin, acos,
  atan, exp, log. No equals sign.
- Angles: give the variable the unit "degree" and write sin(theta). Never
  convert with pi/180.
- Temperature differences use the unit "delta_degC"; absolute temperatures "K".
- "value": the numeric result of the expression, expressed in "unit".
- "unit": the requested unit, in plain text such as m/s^2, ohm or dimensionless.
Do not round values to fewer than 5 significant figures."""


def build_messages(question: str, fields: list[AnswerField]) -> list[dict]:
    user = f"Question: {question}"
    if fields:
        wanted = "\n".join(f'- name "{f.name}", unit "{f.unit}"' for f in fields)
        user += f"\nRequested answers:\n{wanted}"
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": user}]
