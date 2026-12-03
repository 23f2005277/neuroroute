"""Decide whether an answer is good enough or the router should escalate.

Two paths:
  * Without a calibration table (the fallback): use the hard-coded thresholds
    REPAIR_LIMIT and UNCHECKED_LIMIT. This is the behaviour the router had
    before the evidence-based gate existed.
  * With a calibration table: split the verifier's output into four evidence
    classes per answer, pool to a solution-level class by taking the weakest
    one, and accept when a 95% one-sided Wilson lower bound on the observed
    accuracy of that class meets the reliability target.

The evidence classes come from what the verifier actually checked, not just
its verdict:
  * verified    - dimensions AND recompute both passed (for every answer)
  * numeric_only - recompute passed, dimensions skipped (model did its own
                   unit conversion, so pint can't check units)
  * unchecked   - no fail, but no evidence either (e.g. formula is just a
                   number, or an unsupported unit)
  * fail        - at least one check failed
"""
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ..schemas import ModelSolution
from ..scoring import convert
from ..verifiers import Report

# Calculator repair is OFF at every target (the minimum target is 0.5). On the
# calibration set it turned 126 correct into 122 (4 wrong answers accepted).
# Raise this above 0.5 to switch it back on below that target.
REPAIR_LIMIT = 0.0
UNCHECKED_LIMIT = 0.9   # below this target, an uncheckable answer is accepted

EvidenceClass = Literal["verified", "numeric_only", "unchecked", "fail"]

# Higher is stronger evidence. The weakest answer sets the solution's class.
_STRENGTH = {"verified": 3, "numeric_only": 2, "unchecked": 1, "fail": 0}


def wilson_lower(k: int, n: int, z: float = 1.645) -> float:
    """95% one-sided Wilson lower bound by default (z=1.645).

    k successes out of n. Returns 0 when n is 0.
    """
    if n == 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / d)


def evidence_class(report: Report) -> EvidenceClass:
    """Classify a verifier report into one of the four evidence classes.

    The solution-level class is the weakest class across its answers (so one
    unchecked answer in an otherwise verified solution drags the whole
    solution to unchecked). A single failed check anywhere makes it fail.
    """
    # Format failure means we don't have a usable solution to grade at all.
    if any(c.status == "fail" for c in report.checks):
        return "fail"

    # Bucket dimension and recompute checks by the answer they belong to.
    by_answer: dict[str, dict[str, str]] = defaultdict(dict)
    for c in report.checks:
        if c.name in ("dimensions", "recompute"):
            by_answer[c.answer][c.name] = c.status

    if not by_answer:
        return "unchecked"

    weakest: EvidenceClass = "verified"
    for checks in by_answer.values():
        dim_pass = checks.get("dimensions") == "pass"
        rec_pass = checks.get("recompute") == "pass"
        if dim_pass and rec_pass:
            cls: EvidenceClass = "verified"
        elif rec_pass:
            cls = "numeric_only"
        else:
            cls = "unchecked"
        if _STRENGTH[cls] < _STRENGTH[weakest]:
            weakest = cls
    return weakest


@dataclass(frozen=True)
class Calibration:
    """Per-(model, evidence class) accuracy, measured on labelled runs.

    `counts[(model, cls)] = (k, n)` where n is the number of labelled answers
    the model produced in that class and k is the number that were right.
    """
    counts: dict = field(default_factory=dict)
    z: float = 1.645

    def lower_bound(self, model: str, cls: EvidenceClass) -> float:
        k, n = self.counts.get((model, cls), (0, 0))
        return wilson_lower(k, n, self.z)

    def best_achievable(self, model: str) -> float:
        """The strongest acceptable-class lower bound this model can show."""
        classes: tuple[EvidenceClass, ...] = ("verified", "numeric_only", "unchecked")
        return max(self.lower_bound(model, c) for c in classes)

    def sample(self, model: str, cls: EvidenceClass) -> tuple[int, int]:
        return self.counts.get((model, cls), (0, 0))

    @classmethod
    def from_json(cls, path: Path | str) -> "Calibration":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        counts: dict = {}
        for key, row in data.items():
            if ":" not in key:
                continue
            model, label = key.split(":", 1)
            counts[(model, label)] = (int(row["correct"]), int(row["total"]))
        return cls(counts=counts)

    def to_json(self) -> str:
        out = {}
        for (model, label), (k, n) in sorted(self.counts.items()):
            out[f"{model}:{label}"] = {"correct": k, "total": n}
        return json.dumps(out, indent=2) + "\n"


def should_skip(model: str, target: float, calibration: Calibration | None) -> bool:
    """True if no evidence class for this model can reach the target.

    Useful at the start of the route: if small's best achievable lower bound
    is under the user's target even on its strongest evidence class, calling
    it just burns tokens before escalating to large.
    """
    if calibration is None:
        return False
    return calibration.best_achievable(model) < target


def decide(report: Report, solution: ModelSolution, target: float,
           has_units: bool, *, model: str = "small",
           calibration: Calibration | None = None):
    """Return (answer, status) to stop here, or None to escalate.

    With a calibration table the accept decision comes from a Wilson lower
    bound on the measured accuracy of this model-and-evidence-class.
    Without one, fall back to the hard-coded thresholds so existing
    deployments and tests keep working.
    """
    cls = evidence_class(report)

    # Repair is orthogonal to the main gate: it's only offered on failures,
    # and the handoff says to keep it off at >= 0.9. Preserve that.
    if cls == "fail":
        if report.corrected is not None and target < REPAIR_LIMIT:
            return report.corrected, "likely"
        return None

    if calibration is None:
        return _fallback_decide(cls, solution, target, has_units)

    lb = calibration.lower_bound(model, cls)
    if lb < target:
        return None
    if cls == "verified":
        return solution, "checked" if has_units else "likely"
    if cls == "numeric_only":
        return solution, "likely"
    return solution, "unverified"


def _fallback_decide(cls: EvidenceClass, solution: ModelSolution,
                     target: float, has_units: bool):
    """Behaviour when no calibration file is loaded (matches v1 of the gate).

    numeric_only and unchecked both fall under the old UNCHECKED_LIMIT rule,
    since the hard-coded thresholds did not distinguish them.
    """
    if cls == "verified":
        return solution, "checked" if has_units else "likely"
    # numeric_only and unchecked: the old gate treated both as "not applicable".
    if target < UNCHECKED_LIMIT:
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
