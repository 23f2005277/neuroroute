import asyncio
import json

import httpx

from app.config import Settings
from app.llm import GroqClient
from scripts.qwen_probe import VARIANTS, probe
from tests.test_client import ok

QS = [{"id": "Q1", "question": "180 m in 12 s?", "answer_fields": [{"name": "speed", "unit": "m/s"}]}]
KEYS = {"Q1": {"answers": [{"name": "speed", "value": 15, "unit": "m/s"}], "rel_tolerance": 0.01}}


def test_each_variant_changes_the_request_and_nothing_is_cached(tmp_path):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return ok()

    client = GroqClient(Settings(api_key="k", db_path=tmp_path / "t.db"),
                        transport=httpx.MockTransport(handler))
    rows = asyncio.run(probe(client, QS, KEYS, pause=0))
    assert len(rows) == len(VARIANTS) and all(r["usable"] == 1 for r in rows)
    assert len({json.dumps(p, sort_keys=True) for p in seen}) == len(VARIANTS)
    assert "reasoning_effort" not in seen[1]
    assert seen[2]["reasoning_effort"] == "low"
    assert seen[4]["response_format"]["json_schema"]["strict"] is False
    assert seen[5]["response_format"] == {"type": "json_object"}
    assert client.store._run("SELECT COUNT(*) FROM cache")[0][0] == 0   # answers are not cached
    assert client.store.tokens_last_24h("qwen/qwen3.8-27b") > 0        # but the usage is logged
