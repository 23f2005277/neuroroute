import asyncio
import json

import httpx

from app.llm.salvage import salvage
from tests.test_client import make, run


def body(generated: str) -> str:
    return json.dumps({"error": {"message": "x", "type": "invalid_request_error",
                                 "code": "json_validate_failed",
                                 "failed_generation": generated}})


def answer(extra=',"value":"15"', value="15", variables=None):
    variables = variables or ('[{"name":"d","unit":"m","value":180},'
                              '{"name":"t","unit":"s","value":12}]')
    return ('{"answers":[{"name":"speed","unit":"m/s","expression":"d/t",'
            f'"variables":{variables},"value":{value}{extra}}}]}}')


def test_duplicate_value_key_keeps_the_first_number():
    solution = salvage(body(answer()))
    assert solution is not None and solution.answers[0].value == 15


def test_trailing_zero_strings_still_agree():
    assert salvage(body(answer(',"value":"15.0000"', "15"))) is not None


def test_conflicting_duplicates_are_not_salvaged():
    assert salvage(body(answer(',"value":"16"'))) is None


def test_non_numeric_duplicate_is_not_salvaged():
    assert salvage(body(answer(',"value":"about 15"'))) is None


def test_other_schema_problems_stay_rejected():
    assert salvage(body('{"answers":[{"name":"speed"}]}')) is None


def test_truncated_or_unreadable_bodies_stay_rejected():
    assert salvage(body(answer())[:60]) is None
    assert salvage("json_validate_failed") is None
    assert salvage(json.dumps({"error": {}})) is None


def test_client_recovers_a_rejected_reply(tmp_path):
    client, calls, _ = make(tmp_path, [httpx.Response(400, text=body(answer()))])
    first, second = run(client), run(client)
    assert first.solution.answers[0].value == 15 and first.salvaged and first.error is None
    assert second.cached and second.salvaged and len(calls) == 1
