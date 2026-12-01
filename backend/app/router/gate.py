"""Decide whether an answer is good enough or the router should escalate."""
import math

from ..schemas import ModelSolution
from ..scoring import convert
from ..verifiers import Report

REPAIR_LIMIT = 0.9      # above this target, a repaired answer needs a second look
UNCHECKED_LIMIT = 0.9   # below this target, an uncheckable answer is accepted


def decide(report: Report, solution: ModelSolution,
           target: float, has_units: bool):
    """Return (answer, status) to stop here, or None to escalate."""
    if report.verdict == "pass":
        # Without a requested unit the dimension check is weaker.
        return solution, "checked" if has_units else "likely"
    if report.corrected and target <= REPAIR_LIMIT:
        return report.corrected, "likely"
    if report.verdict == "not_applicable" and target < UNCHECKED_LIMIT:
        return solution, "unverified"
    return None


def agree(a: ModelSolution, b: ModelSolution) -> bool:
    other = {x.name: x for x in b.answers}
    if not a.answers or {x.name for x in a.answers} != set(other):
        return False
    for x in a.answers:
        value = convert(other[x.name].value, other[x.name].unit, x.unit)
        if value is None or not math.isclose(value, x.value, rel_tol=0.01, abs_tol=1e-9):
            return False
    return True
