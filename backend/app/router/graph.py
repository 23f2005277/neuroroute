"""Rule-based routing, version 1: small, then large, then a second opinion.

Each stage runs only if the previous answer was not accepted. A model that is
rate limited or unreachable is skipped.
"""
import time
import uuid

from ..config import MODELS
from ..llm import LLMError, NotConfigured
from ..schemas import RouteStep, SolveRequest, SolveResponse, Totals
from ..verifiers import verify
from .gate import Calibration, agree, decide, should_skip

ORDER = ("small", "large", "second")

# Set at startup by main.py (or by tests) when a calibration file is available.
# None means fall back to the hard-coded thresholds in gate.decide.
CALIBRATION: Calibration | None = None


class NoModelAvailable(Exception):
    def __init__(self, route: list[RouteStep]):
        super().__init__("no model could answer")
        self.route = route


async def solve(request: SolveRequest, client,
                calibration: Calibration | None = None) -> SolveResponse:
    route: list[RouteStep] = []
    candidates = []  # (solution, verdict) of answers that were not accepted
    accepted = None
    cal = calibration if calibration is not None else CALIBRATION

    # If the small model can't reach the target on any evidence class, don't
    # pay for it only to escalate. The gate still runs on large and second as
    # usual; the shortcut only applies before small.
    skipped: set[str] = set()
    if cal is not None and should_skip("small", request.reliability_target, cal):
        skipped.add("small")
        route.append(RouteStep(
            node="gate", result="ok",
            detail=f"skipping small: evidence can't reach target "
                   f"{request.reliability_target:g}"))

    for key in ORDER:
        if key in skipped:
            continue
        try:
            result = await client.solve(key, request.question, request.answer_fields)
        except NotConfigured:
            raise
        except LLMError as exc:
            route.append(RouteStep(node=f"{key}_solver", result="error", detail=str(exc)))
            continue
        route.append(RouteStep(
            node=f"{key}_solver", result="error" if result.error else "ok",
            tokens=result.total_tokens, latency_ms=result.latency_ms,
            cached=result.cached,
            detail=result.error or (f"{result.model} (recovered from a duplicated value key)"
                                    if result.salvaged else result.model),
            est_cost_usd=MODELS[key].estimated_cost(result.prompt_tokens,
                                                    result.completion_tokens)))
        if result.solution is None:
            continue

        start = time.perf_counter()
        report = verify(request.question, result.solution, request.answer_fields)
        elapsed = round((time.perf_counter() - start) * 1000)
        for i, check in enumerate(report.checks):
            route.append(RouteStep(
                node=check.name, result=check.status, latency_ms=elapsed if i == 0 else 0,
                detail=f"{check.answer}: {check.detail}".rstrip(": ")))

        # A second opinion that matches an earlier answer settles it.
        match = next((s for s, _ in candidates if agree(s, result.solution)), None)
        if report.verdict == "pass" or key != "second":
            accepted = decide(report, result.solution, request.reliability_target,
                              bool(request.answer_fields), model=key, calibration=cal)
        if accepted is None and match and report.verdict != "fail":
            accepted = (result.solution, "likely")
        if accepted:
            if accepted[0] is report.corrected:
                route.append(RouteStep(
                    node="calculator_repair", result="ok",
                    detail="; ".join(f"{c.answer}: {c.detail}" for c in report.checks
                                     if c.name == "recompute" and c.status == "fail")))
            break
        candidates.append((result.solution, report.verdict))

    if accepted is None:
        if not candidates:
            raise NoModelAvailable(route)
        # Prefer answers that did not fail a check, then the latest large-model one.
        usable = [c for c in candidates if c[1] != "fail"] or candidates[:2]
        accepted = (usable[-1][0], "unverified")

    solution, status = accepted
    return SolveResponse(
        run_id=uuid.uuid4().hex[:12], answers=solution.answers, status=status,
        route=route,
        totals=Totals(tokens=sum(s.tokens for s in route),
                      latency_ms=sum(s.latency_ms for s in route),
                      est_cost_usd=round(sum(s.est_cost_usd for s in route), 8)))
