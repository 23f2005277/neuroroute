import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import vision
from app.config import Settings
from app.llm import GroqClient, ModelUnavailable, NotConfigured, QuotaExhausted

IMAGE = "data:image/png;base64,iVBORw0KGgo="
REPLY = {"question": "A car goes 180 m in 12 s. Find its speed.",
         "answer_fields": [{"name": " speed ", "unit": "m/s"}, {"name": "", "unit": "kg"}],
         "unreadable": False}


def ok(content):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 2100, "completion_tokens": 60}})


def make(tmp_path, responses, key="test-key"):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return responses.pop(0)

    client = GroqClient(Settings(api_key=key, db_path=tmp_path / "t.db"),
                        transport=httpx.MockTransport(handler))
    return client, calls


def run(client, image=IMAGE):
    return asyncio.run(vision.extract(client, image))


def test_reads_question_and_cleans_fields(tmp_path):
    client, calls = make(tmp_path, [ok(json.dumps(REPLY))])
    result = run(client)
    assert result.question.startswith("A car goes 180 m")
    # Blank rows are dropped and names are trimmed.
    assert [(f.name, f.unit) for f in result.answer_fields] == [("speed", "m/s")]
    assert result.tokens == 2160 and not result.unreadable
    # The image goes to the vision model as an image_url part, and nothing is solved.
    content = calls[0]["messages"][0]["content"]
    assert content[1] == {"type": "image_url", "image_url": {"url": IMAGE}}
    assert calls[0]["model"] == "qwen/qwen3.8-27b"
    assert client.quota("second")["tokens_last_24h"] == 2160


def test_tolerates_code_fence(tmp_path):
    client, _ = make(tmp_path, [ok("```json\n" + json.dumps(REPLY) + "\n```")])
    assert run(client).question


def test_empty_question_is_marked_unreadable(tmp_path):
    client, _ = make(tmp_path, [ok(json.dumps({"question": "", "answer_fields": [],
                                               "unreadable": False}))])
    assert run(client).unreadable


def test_non_json_reply_is_an_error(tmp_path):
    client, _ = make(tmp_path, [ok("I cannot read this.")])
    with pytest.raises(ModelUnavailable):
        run(client)


@pytest.mark.parametrize("bad", ["", "hello", "data:text/html;base64,AAAA",
                                 "data:image/gif;base64,AAAA", "https://example.com/a.png",
                                 "data:image/png;base64,AA AA"])
def test_rejects_other_inputs_without_calling_the_api(tmp_path, bad):
    client, calls = make(tmp_path, [])
    with pytest.raises(vision.BadImage):
        run(client, bad)
    assert calls == []


def test_missing_key(tmp_path):
    client, calls = make(tmp_path, [], key="")
    with pytest.raises(NotConfigured):
        run(client)
    assert calls == []


def test_rate_limit_and_rejected_key(tmp_path):
    client, _ = make(tmp_path, [httpx.Response(429, headers={"retry-after": "7"})])
    with pytest.raises(QuotaExhausted) as info:
        run(client)
    assert info.value.retry_after == 7
    client, _ = make(tmp_path, [httpx.Response(401)])
    with pytest.raises(NotConfigured):
        run(client)


def test_endpoint_maps_errors_to_http_codes(tmp_path):
    from app import main

    def call(responses, image=IMAGE, key="test-key"):
        client, _ = make(tmp_path, responses, key=key)
        main.app.dependency_overrides[main.get_client] = lambda: client
        try:
            return TestClient(main.app).post("/extract", json={"image": image})
        finally:
            main.app.dependency_overrides.clear()

    good = call([ok(json.dumps(REPLY))])
    assert good.status_code == 200 and good.json()["answer_fields"][0]["name"] == "speed"
    assert call([], image="nope").status_code == 400
    assert call([httpx.Response(429)]).status_code == 503
    assert call([ok("no json")]).status_code == 503
    assert call([], key="").status_code == 503


def test_numeric_flag_defaults_true_and_passes_false_through(tmp_path):
    client, _ = make(tmp_path, [ok(json.dumps(REPLY))])
    assert run(client).numeric is True
    mc = {**REPLY, "numeric": False}
    client, _ = make(tmp_path, [ok(json.dumps(mc))])
    assert run(client).numeric is False
