import asyncio

import pytest
from fastapi.testclient import TestClient

from app import router
from app.llm import ModelUnavailable, NotConfigured, QuotaExhausted
from app.main import app, get_client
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


def test_repair_depends_on_target():
    fake = Fake(small=SLIP)
    response = run(fake, target=0.85)
    assert response.status == "likely" and response.answers[0].value == 15
    assert response.route[-1].node == "calculator_repair"
    strict = Fake(small=SLIP, large=GOOD)
    assert run(strict, target=0.9).status == "checked"  # the default escalates
    assert strict.calls == ["small", "large"]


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
