"""Compare model answers with the answer key. Never used while solving."""
import math
import re

import pint

from .schemas import ModelSolution

units = pint.UnitRegistry()
units.define("INR = [currency]")  # rupees, for finance questions
# Unit strings come from a model, so limit what reaches the parser:
# no numbers except single-digit exponents, and no stacked exponents.
SAFE_UNIT = re.compile(r"^[A-Za-zΩμµ°²³ ·()/*^0-9_-]{1,40}$")
STACKED = re.compile(r"(\*\*|\^)\s*-?\d[\s)]*(\*\*|\^)")
EXPONENT = re.compile(r"(\*\*|\^)\s*-?[1-9](?!\d)")


def safe_unit(text: str) -> bool:
    if not SAFE_UNIT.match(text) or STACKED.search(text):
        return False
    rest = EXPONENT.sub("", text).removeprefix("1/")
    return not re.search(r"[0-9^]|\*\*", rest)


CELSIUS = re.compile(r"(°\s*C|\bdeg(ree)?s?[ _]?C(elsius)?)\b")


def normalise_unit(text: str) -> str:
    """Write every spelling of degrees Celsius the way Pint expects."""
    return CELSIUS.sub("degC", text)


def convert(value: float, from_unit: str, to_unit: str) -> float | None:
    from_unit, to_unit = normalise_unit(from_unit), normalise_unit(to_unit)
    if not safe_unit(from_unit):
        return None
    try:
        return units.Quantity(value, units.parse_units(from_unit)).to(
            units.parse_units(to_unit)).magnitude
    except Exception:  # pint raises many types for malformed units
        return None


def score(solution: ModelSolution | None, key: dict) -> bool:
    """True only if every expected quantity is present and within tolerance."""
    if solution is None:
        return False
    given = {a.name: a for a in solution.answers}
    expected = key["answers"]
    for item in expected:
        answer = given.get(item["name"])
        if answer is None and len(expected) == len(solution.answers) == 1:
            answer = solution.answers[0]
        if answer is None:
            return False
        value = convert(answer.value, answer.unit, item["unit"])
        if value is None or not math.isclose(
                value, item["value"], rel_tol=key["rel_tolerance"]):
            return False
    return True
