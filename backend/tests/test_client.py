import asyncio
import json

import httpx
import pytest

from app.config import Settings
from app.llm import GroqClient, NotConfigured, QuotaExhausted, ModelUnavailable
from app.llm.client import solution_schema
from app.schemas import ModelSolution
from app.scoring import convert, safe_unit, score

SOLUTION = {"answers": [{"name": "speed", "expression": "d/t", "value": 15,
                         "unit": "m/s", "variables": [
                             {"name": "d", "value": 180, "unit": "m"},
                             {"name": "t", "value": 12, "unit": "s"}]}]}


def ok(content=json.dumps(SOLUTION), finish="stop"):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50}},
        headers={"x-ratelimit-remaining-requests": "999"})


def make(tmp_path, responses, key="test-key"):
    calls, sleeps = [], []

    def handler(request):
        calls.append(json.loads(request.content))
        return responses.pop(0)

    async def sleep(seconds):
        sleeps.append(seconds)

    client = GroqClient(Settings(api_key=key, db_path=tmp_path / "t.db"),
                        transport=httpx.MockTransport(handler), sleep=sleep)
    return client, calls, sleeps


def run(client, model="small"):
    return asyncio.run(client.solve(model, "180 m in 12 s?"))


def test_success_then_cache(tmp_path):
    client, calls, _ = make(tmp_path, [ok()])
    first, second = run(client), run(client)
    assert first.solution.answers[0].value == 15
    assert not first.cached and second.cached and len(calls) == 1
    assert second.latency_ms == first.latency_ms
    assert client.quota("small")["tokens_last_24h"] == 150
    assert client.quota("small")["remaining_requests"] == "999"


def test_models_do_not_share_cache(tmp_path):
    client, calls, _ = make(tmp_path, [ok(), ok()])
    run(client, "small")
    run(client, "large")
    assert [c["model"] for c in calls] == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]


def test_short_rate_limit_waits_and_retries(tmp_path):
    client, _, sleeps = make(tmp_path, [
        httpx.Response(429, headers={"retry-after": "3"}), ok()])
    assert run(client).solution and sleeps == [3.0]


def test_long_rate_limit_is_reported(tmp_path):
    client, _, sleeps = make(tmp_path, [
        httpx.Response(429, headers={"retry-after": "3600"})])
    with pytest.raises(QuotaExhausted):
        run(client)
    assert sleeps == []


def test_server_errors_give_up(tmp_path):
    client, calls, _ = make(tmp_path, [httpx.Response(503) for _ in range(4)])
    with pytest.raises(ModelUnavailable):
        run(client)
    assert len(calls) == 4


@pytest.mark.parametrize("response,error", [
    (ok("not json"), "invalid_output"),
    (httpx.Response(400, text="json_validate_failed"), "invalid_output_rejected")])
def test_bad_output_is_a_result_not_a_crash(tmp_path, response, error):
    client, _, _ = make(tmp_path, [response])
    assert run(client).error == error


def test_still_truncated_after_the_retry_is_reported(tmp_path):
    client, calls, _ = make(tmp_path, [ok("{", "length"), ok("{", "length")])
    result = run(client)
    assert result.error == "truncated" and result.retried and len(calls) == 2


def test_truncated_reply_is_retried_with_a_bigger_cap(tmp_path):
    client, calls, _ = make(tmp_path, [ok("{", "length"), ok()])
    first, second = run(client), run(client)
    assert [c["max_completion_tokens"] for c in calls] == [2048, 4096]
    assert first.solution.answers[0].value == 15 and first.retried and first.error is None
    assert first.prompt_tokens == 200 and first.completion_tokens == 100  # both tries
    assert second.cached and second.retried and len(calls) == 2  # one cache entry


def test_retry_cached_truncated_rows_only(tmp_path):
    client, calls, _ = make(tmp_path, [ok("{", "length"), ok("{", "length"), ok()])
    run(client)                                   # truncated twice, cached as truncated
    client.settings = Settings(api_key="test-key", db_path=tmp_path / "t.db")
    assert asyncio.run(client.retry_truncated("small", "180 m in 12 s?")) is None  # already retried
    fresh, calls2, _ = make(tmp_path, [ok("{", "length")])
    fresh.settings = Settings(api_key="test-key", db_path=tmp_path / "t.db",
                              retry_max_completion_tokens=0)
    run(fresh, "large")                           # retry disabled: cached as truncated
    result = asyncio.run(
        make(tmp_path, [ok()])[0].retry_truncated("large", "180 m in 12 s?"))
    assert result is not None and result.solution is not None and result.retried


def test_key_problems(tmp_path):
    client, calls, _ = make(tmp_path, [], key="")
    with pytest.raises(NotConfigured):
        run(client)
    assert calls == []
    client, _, _ = make(tmp_path, [httpx.Response(401)])
    with pytest.raises(NotConfigured):
        run(client)


def test_schema_meets_strict_rules():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
    walk(solution_schema())


def test_scoring_handles_units():
    key = {"rel_tolerance": 0.01,
           "answers": [{"name": "speed", "value": 15, "unit": "m/s"}]}
    solution = ModelSolution.model_validate(SOLUTION)
    assert score(solution, key)
    solution.answers[0].value, solution.answers[0].unit = 54, "km/h"
    assert score(solution, key)
    solution.answers[0].unit = "kg"
    assert not score(solution, key)
    assert convert(1, "m**999999", "m") is None
    assert convert(2, "m/s²", "m/s^2") == 2
    assert convert(6, "Ω", "ohm") == 6


@pytest.mark.parametrize("unit", ["m**999999", "m^9^9", "9**99**99", "(m^9)^9", "m^(9)"])
def test_dangerous_units_are_rejected(unit):
    assert convert(1, unit, "m") is None


@pytest.mark.parametrize("unit", ["m/s^2", "m/s**2", "m s^-1", "J/(mol*K)", "µF", "m³", "1/s"])
def test_normal_units_are_accepted(unit):
    assert safe_unit(unit)


def test_schema_limits_answer_names(tmp_path):
    from app.schemas import AnswerField
    client, calls, _ = make(tmp_path, [ok()])
    asyncio.run(client.solve("small", "q", [AnswerField(name="speed", unit="m/s")]))
    schema = calls[0]["response_format"]["json_schema"]["schema"]
    assert schema["$defs"]["ModelAnswer"]["properties"]["name"]["enum"] == ["speed"]


def test_rupees_are_a_known_unit():
    assert convert(5832, "INR", "INR") == 5832


def test_rejected_output_is_cached(tmp_path):
    client, calls, _ = make(tmp_path, [httpx.Response(400, text="json_validate_failed")])
    run(client)
    assert run(client).cached and len(calls) == 1
