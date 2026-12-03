import asyncio

from app.llm import ModelUnavailable
from app.schemas import LLMResult, ModelSolution
from scripts.outage_sim import SCENARIOS, run_scenario


def solution(value):
    return ModelSolution(answers=[{
        "name": "speed", "expression": "d/t", "value": value, "unit": "m/s",
        "variables": [{"name": "d", "value": 180, "unit": "m"},
                      {"name": "t", "value": 12, "unit": "s"}]}])


class Base:
    """Recorded answers: small is right on q1 and has an arithmetic slip on q2."""
    replies = {("small", "q1"): 15, ("large", "q1"): 15, ("small", "q2"): 16, ("large", "q2"): 15}

    def cached(self, key, question, fields):
        value = self.replies.get((key, question))
        return None if value is None else LLMResult(model=key, solution=solution(value),
                                                    prompt_tokens=10, completion_tokens=5)


QS = [{"id": q, "question": q, "answer_fields": [{"name": "speed", "unit": "m/s"}]}
      for q in ("q1", "q2")]
KEYS = {q: {"answers": [{"name": "speed", "value": 15, "unit": "m/s"}], "rel_tolerance": 0.01}
        for q in ("q1", "q2")}


def run(spec):
    return asyncio.run(run_scenario(spec, Base(), QS, KEYS, None, 0.9))


def test_normal_runs_answer_everything_correctly():
    s = run({})
    assert (s["answered"], s["correct"], s["checked"], s["wrong_sure"]) == (2, 2, 2, 0)
    assert s["large_called"] == 1  # only the slipped answer escalates


def test_small_down_is_covered_by_large():
    s = run({"small": "down"})
    assert (s["answered"], s["correct"], s["large_called"]) == (2, 2, 2)


def test_large_down_flags_the_unverified_answer_instead_of_failing():
    s = run({"large": "down"})
    assert s["answered"] == 2 and s["checked"] == 1 and s["unverified"] == 1
    assert s["wrong_flag"] == 1 and s["wrong_sure"] == 0  # warned, never confidently wrong


def test_everything_down_reports_no_answer():
    s = run({"small": "down", "large": "down"})
    assert s["unanswered"] == 2 and s["answered"] == 0


def test_quota_runs_out_midway():
    s = run({"large": ("quota", 0)})
    assert s["answered"] == 2 and s["unverified"] == 1


def test_every_scenario_in_the_list_runs():
    for _, spec in SCENARIOS:
        s = run(spec)
        assert s["answered"] + s["unanswered"] == 2
