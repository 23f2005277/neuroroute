import asyncio

import pytest
from fastapi.testclient import TestClient

from app import router
from app.llm import ModelUnavailable, NotConfigured, QuotaExhausted
from app.main import app, get_client
from app.router.gate import Calibration
from app.schemas import LLMResult, ModelSolution, SolveRequest


def answer(value, expression="d/t", unit="m/s"):
    return ModelSolution(answers=[{
        "name": "speed", "expression": expression, "value": value, "unit": unit,
        "variables": [{"name": "d", "value": 180, "unit": "m"},
                      {"name": "t", "value": 12, "unit": "s"}]}])


GOOD = answer(15)
SLIP = answer(16)              # right formula, wrong arithmetic
BAD = answer(2160, "d*t")      # wrong dimensions
BAD2 = answer(99, "d*t")


class Fake:
    def __init__(self, **replies):
        self.replies, self.calls = replies, []

    async def solve(self, key, question, fields):
        self.calls.append(key)
        reply = self.replies.get(key, ModelUnavailable("down"))
        if isinstance(reply, Exception):
            raise reply
        return LLMResult(model=key, solution=reply, prompt_tokens=10,
                         completion_tokens=5)


def run(fake, target=0.9, units=True):
    fields = [{"name": "speed", "unit": "m/s"}] if units else []
    request = SolveRequest(question="180 m in 12 s?", answer_fields=fields,
                           reliability_target=target)
    return asyncio.run(router.solve(request, fake))


def test_passing_small_answer_stops():
    fake = Fake(small=GOOD)
    response = run(fake)
    assert response.status == "checked" and fake.calls == ["small"]
    assert response.totals.tokens == 15 and response.totals.est_cost_usd > 0


def test_failed_check_escalates():
    fake = Fake(small=BAD, large=GOOD)
    assert run(fake).status == "checked" and fake.calls == ["small", "large"]


def test_repair_is_off_so_arithmetic_slips_escalate():
    # Repair made calibration results worse (126 -> 122 correct), so it is off.
    for target in (0.6, 0.85, 0.9):
        fake = Fake(small=SLIP, large=GOOD)
        response = run(fake, target=target)
        assert response.status == "checked" and fake.calls == ["small", "large"]
        assert all(step.node != "calculator_repair" for step in response.route)


def test_without_units_status_is_only_likely():
    assert run(Fake(small=GOOD), units=False).status == "likely"


@pytest.mark.parametrize("error", [QuotaExhausted("m", 900), ModelUnavailable("x")])
def test_failover(error):
    fake = Fake(small=error, large=GOOD)
    response = run(fake)
    assert response.status == "checked" and response.route[0].result == "error"


def test_everything_failing_is_unverified_after_three_calls():
    fake = Fake(small=BAD, large=BAD2, second=BAD)
    response = run(fake)
    assert response.status == "unverified" and len(fake.calls) == 3


def test_agreement_does_not_override_failed_checks():
    assert run(Fake(small=BAD, large=BAD, second=BAD)).status == "unverified"


def test_agreement_on_uncheckable_answers_is_likely():
    vague = answer(15, "mystery")
    assert run(Fake(small=vague, large=vague)).status == "likely"


def test_no_model_available():
    with pytest.raises(router.NoModelAvailable):
        run(Fake())


def test_api():
    app.dependency_overrides[get_client] = lambda: Fake(small=GOOD)
    web = TestClient(app)
    assert web.get("/health").json() == {"status": "ok"}
    body = {"question": "q", "answer_fields": [{"name": "speed", "unit": "m/s"}]}
    assert web.post("/solve", json=body).json()["status"] == "checked"
    assert web.post("/solve", json={"question": ""}).status_code == 422
    app.dependency_overrides[get_client] = lambda: Fake(small=NotConfigured("no key"))
    assert web.post("/solve", json=body).status_code == 503
    app.dependency_overrides.clear()


# ---- Calibration-driven routing ----

def _run_with(fake, calibration, target=0.9):
    fields = [{"name": "speed", "unit": "m/s"}]
    request = SolveRequest(question="180 m in 12 s?", answer_fields=fields,
                           reliability_target=target)
    return asyncio.run(router.solve(request, fake, calibration=calibration))


def test_calibration_skips_small_when_target_exceeds_best_bound():
    # small's strongest class tops out at a Wilson lower bound ~0.73;
    # at target 0.95 it can't reach it, so the router jumps straight to large,
    # whose verified bound (~0.974) clears 0.95.
    cal = Calibration(counts={
        ("small", "verified"): (80, 100),
        ("large", "verified"): (100, 100),
    })
    fake = Fake(small=GOOD, large=GOOD)
    response = _run_with(fake, cal, target=0.95)
    assert fake.calls == ["large"]
    assert response.status == "checked"
    assert any(step.node == "gate" and "skipping small" in step.detail
               for step in response.route)


def test_calibration_lets_small_through_when_target_is_reachable():
    cal = Calibration(counts={
        ("small", "verified"): (100, 100),
        ("large", "verified"): (100, 100),
    })
    fake = Fake(small=GOOD, large=GOOD)
    response = _run_with(fake, cal, target=0.9)
    assert fake.calls == ["small"]
    assert response.status == "checked"


def test_calibration_rejects_small_pass_when_bound_too_weak():
    # Only 5/10 verified -> LB ~0.27, under 0.9. Another class carries enough
    # evidence that should_skip is false, so small is still called first.
    cal = Calibration(counts={
        ("small", "verified"): (5, 10),
        ("small", "numeric_only"): (100, 100),  # LB ~0.974, keeps small in play
        ("large", "verified"): (100, 100),
    })
    fake = Fake(small=GOOD, large=GOOD)
    response = _run_with(fake, cal, target=0.9)
    # Small was called, its verified answer was rejected on the bound,
    # and the router escalated to large.
    assert fake.calls == ["small", "large"]
    assert response.status == "checked"
