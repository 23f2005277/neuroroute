"""Independent checks on a model's solution. They never see the answer key.

Each check returns pass, fail or not_applicable. "not_applicable" is never
treated as a pass.
"""
import math
import re
from typing import Literal

from pydantic import BaseModel

from ..schemas import AnswerField, ModelAnswer, ModelSolution
from ..scoring import convert
from .safe_expr import ExpressionError, evaluate, quantity, variable_names

Status = Literal["pass", "fail", "not_applicable"]
TOLERANCE = 0.01
NON_NEGATIVE = ("speed", "distance", "height", "range", "period", "volume",
                "resistance", "mass")


class Check(BaseModel):
    name: str
    answer: str
    status: Status
    detail: str = ""


class Report(BaseModel):
    checks: list[Check]
    # Set only when the formula has the right dimensions but the model's
    # arithmetic disagrees with it.
    corrected: ModelSolution | None = None

    @property
    def verdict(self) -> Status:
        statuses = {c.status for c in self.checks}
        if "fail" in statuses:
            return "fail"
        return "pass" if statuses == {"pass"} else "not_applicable"


def verify(question: str, solution: ModelSolution | None,
           fields: list[AnswerField]) -> Report:
    if solution is None:
        return Report(checks=[Check(name="format", answer="all", status="fail",
                                    detail="no usable answer")])
    checks: list[Check] = []
    names = [a.name for a in solution.answers]
    wanted = {f.name: f.unit for f in fields}
    complete = bool(names) and len(names) == len(set(names)) and (
        not wanted or set(names) == set(wanted))
    problem = "" if complete else f"got answers {names}"
    for a in solution.answers:
        listed = [v.name for v in a.variables]
        repeated = sorted({n for n in listed if listed.count(n) > 1})
        if repeated:  # one value would silently replace the other
            problem = f"{a.name} defines {', '.join(repeated)} more than once"
    checks.append(Check(name="format", answer="all",
                        status="fail" if problem else "pass", detail=problem))

    repaired, earlier = [], {}
    changed = unsafe = False
    for answer in solution.answers:
        dimension, recompute, fixed, computed = _check_formula(
            answer, wanted.get(answer.name), earlier,
            _asks_magnitude(question, answer.name))
        bounds = _check_bounds(question, answer, answer)
        after = _check_bounds(question, answer, fixed)
        if after is not None and after.status == "fail" and fixed is not answer:
            unsafe = True
        checks += [c for c in (dimension, recompute, bounds) if c is not None]
        changed = changed or fixed is not answer
        repaired.append(fixed)
        if computed is not None:
            earlier[answer.name] = computed
    # A repair is offered only if every failed check is solved by replacing the
    # number with the recomputed value, and the new value is itself in bounds.
    failures = [c for c in checks if c.status == "fail"]
    fixable = {new.name for old, new in zip(solution.answers, repaired) if new is not old}
    safe = changed and complete and not unsafe and all(
        c.name in ("recompute", "bounds") and c.answer in fixable for c in failures)
    corrected = ModelSolution(answers=repaired) if safe else None
    return Report(checks=checks, corrected=corrected)


def _asks_magnitude(question: str, name: str) -> bool:
    words = re.escape(name.lower().replace("_", " "))
    return re.search(rf"magnitude of (the )?{words}", question.lower()) is not None


def _check_formula(answer: ModelAnswer, expected: str | None, earlier: dict,
                   magnitude: bool = False):
    def result(name, status, detail=""):
        return Check(name=name, answer=answer.name, status=status, detail=detail)

    skipped = "not_applicable"
    # If the formula converts degrees itself (x*pi/180), pass angles in as plain
    # numbers so they are not converted twice. Such formulas are never repaired.
    manual_angles = re.search(r"\b180(\.0*)?\b", answer.expression) is not None
    try:
        # Later formulas may refer to earlier answers by name.
        variables = {**earlier, **{
            v.name: quantity(v.value, "dimensionless" if manual_angles
                             and v.unit in ("degree", "degrees", "deg", "°") else v.unit)
            for v in answer.variables}}
        computed = evaluate(answer.expression, variables)
    except ExpressionError as exc:
        return (result("dimensions", skipped, str(exc)),
                result("recompute", skipped, str(exc)), answer, None)

    if not variable_names(answer.expression):
        # Numbers typed into the formula carry no units, so only the arithmetic
        # can be checked, and a mismatch is reported but never repaired.
        dimension = result("dimensions", skipped, "formula has no variables")
        value = computed.to("dimensionless").magnitude if computed.dimensionless else None
        if value is None:
            return dimension, result("recompute", skipped), answer, None
        agrees = math.isclose(value, answer.value, rel_tol=TOLERANCE, abs_tol=1e-9)
        recompute = result("recompute", "pass" if agrees else "fail",
                           "" if agrees else
                           f"model said {answer.value:g}, formula gives {value:g}")
        return dimension, recompute, answer, None

    wanted_unit = expected or answer.unit
    try:
        target = quantity(1, wanted_unit)
        right = (computed.dimensionality == target.dimensionality
                 and convert(1, answer.unit, wanted_unit) is not None)
        note = "" if expected else "checked against the model's own unit"
        dimension = result("dimensions", "pass" if right else "fail",
                           note if right else
                           f"formula gives {computed.units}, answer unit "
                           f"{answer.unit}, expected {wanted_unit}")
    except ExpressionError as exc:
        dimension = result("dimensions", skipped, str(exc))
    try:
        target = quantity(1, answer.unit).units
        value = computed.to(target).magnitude
    except Exception:  # incompatible or unsupported unit
        return (dimension, result("recompute", "fail", "formula and answer units differ"),
                answer, computed)
    if magnitude:  # the question asks for a size, so ignore the formula's sign
        value = abs(value)
    if math.isclose(value, answer.value, rel_tol=TOLERANCE, abs_tol=1e-9):
        return dimension, result("recompute", "pass"), answer, computed
    recompute = result("recompute", "fail",
                       f"model said {answer.value:g}, formula gives {value:g}")
    repairable = dimension.status == "pass" and not manual_angles
    fixed = answer.model_copy(update={"value": value}) if repairable else answer
    return dimension, recompute, fixed, computed


def _check_bounds(question: str, original: ModelAnswer,
                  answer: ModelAnswer) -> Check | None:
    words = answer.name.lower().replace("_", " ")
    magnitude = _asks_magnitude(question, answer.name)
    if not magnitude and not any(w in words.split() for w in NON_NEGATIVE):
        return None  # no rule for this quantity, so no check is reported
    if answer.value < 0:
        status, detail = "fail", "this quantity cannot be negative"
    else:
        status, detail = "pass", ""
    return Check(name="bounds", answer=original.name, status=status, detail=detail)
