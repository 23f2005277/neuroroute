from app.config import MODELS, Settings
from app.llm import GroqClient
from app.llm.store import Store
from app.schemas import AnswerField, LLMResult
from scripts.export_demo_cache import example_questions, rows_for

EXAMPLES_JS = '''// c
export default [
  { "label": "A", "question": "Q?", "fields": [ { "name": "x", "unit": "m" }, ], },
]'''


def test_example_questions_parses_the_js_file():
    qs = example_questions(EXAMPLES_JS)
    assert qs == [{"label": "A", "question": "Q?", "fields": [{"name": "x", "unit": "m"}]}]


def test_seed_only_fills_missing_keys(tmp_path):
    store = Store(tmp_path / "t.db")
    store.put("a", "live")
    assert store.seed([("a", "seed"), ("b", "seed")]) == 1
    assert store.get("a") == "live" and store.get("b") == "seed"


def test_exported_row_is_found_by_the_live_cache_lookup(tmp_path):
    src = GroqClient(Settings(db_path=tmp_path / "src.db"))
    fields = [AnswerField(name="x", unit="m")]
    payload = src._payload(MODELS["small"], "Q?", fields)
    result = LLMResult(model="m", error="invalid_output_rejected",
                       completion_tokens=5).model_dump_json()
    src.store.put(src.cache_key(payload), result)
    rows, missing = rows_for(src, example_questions(EXAMPLES_JS), models=("small",))
    assert len(rows) == 1 and not missing

    fresh = GroqClient(Settings(db_path=tmp_path / "fresh.db"))
    fresh.store.seed([(r["key"], r["result"]) for r in rows])
    hit = fresh.cached("small", "Q?", fields)
    assert hit is not None and hit.cached
