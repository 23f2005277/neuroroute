import json
import math

import pytest

from app.config import ROOT
from app.scoring import convert, score
from app.schemas import ModelSolution
from scripts import freeze
from scripts.smoke import answer_keys, questions

DATA = ROOT / "data"


def rows(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line]


R = 8.314
# Each value is computed here a second way, so a typo in the key shows up.
EXPECTED = {
    "U01": [135000, 13500], "U02": [160000, 20000], "U03": [108000, 18000],
    "U04": [1430 / 300 * 1000], "U05": [1100 / 280 * 1000], "U06": [1050 / 400 * 1000],
    "U07": [500 * 340 / 320], "U08": [800 * 340 / 365], "U09": [600 * 330 / 300],
    "U10": [5000 * 1.05 ** 3, math.log(2) / math.log(1.05)],
    "U11": [12000 * 1.08 ** 4, math.log(2) / math.log(1.08)],
    "U12": [7500 * 1.04 ** 5, math.log(2) / math.log(1.04)],
    "U13": [14, 375], "U14": [15, 200], "U15": [18, 500],
    "U16": [sum(7 + 3 * i for i in range(20))], "U17": [sum(3 * 2 ** i for i in range(8))],
    "U18": [sum(160 / 2 ** i for i in range(6))],
    "U19": [2 * math.pi / 25, 25 * 0.060], "U20": [2 * math.pi / 5, 5 * 0.12],
    "U21": [2 * math.pi / 20, 20 * 0.05],
    "U22": [7 * math.pi / 3, 49 * math.pi / 6], "U23": [10 * math.pi, 60 * math.pi],
    "U24": [12, 30],
    "U25": [2 * R * 300.15 / 150], "U26": [0.75 * R * 400.15 / 200], "U27": [1.25 * R * 310.15 / 95],
    "U28": [220e-6 * 12, 0.5 * 220e-6 * 144], "U29": [47e-6 * 9, 0.5 * 47e-6 * 81],
    "U30": [1.5e-3 * 24, 0.5 * 1.5e-3 * 576],
}


def test_key_values_match_independent_calculation():
    for key in rows("unseen_answers.jsonl"):
        got = [a["value"] for a in key["answers"]]
        assert got == pytest.approx(EXPECTED[key["id"]], rel=1e-6), key["id"]


def test_questions_and_key_line_up_and_score_themselves():
    questions_, keys = rows("unseen_questions.jsonl"), rows("unseen_answers.jsonl")
    assert [q["id"] for q in questions_] == [k["id"] for k in keys] == [f"U{i:02d}" for i in range(1, 31)]
    for q, k in zip(questions_, keys):
        assert q["split"] == "unseen"
        assert [(f["name"], f["unit"]) for f in q["answer_fields"]] == \
               [(a["name"], a["unit"]) for a in k["answers"]]
        solution = ModelSolution.model_validate({"answers": [
            {**a, "expression": "1", "variables": []} for a in k["answers"]]})
        assert score(solution, k), k["id"]
        assert all(convert(1.0, a["unit"], a["unit"]) is not None for a in k["answers"])


def test_groups_cover_every_question_once():
    groups = json.loads((DATA / "unseen_groups.json").read_text())
    ids = groups["new_topic"] + groups["topic_seen_before"]
    assert sorted(ids) == [f"U{i:02d}" for i in range(1, 31)]


def test_unseen_questions_are_not_in_the_all_split():
    assert not any(q["id"].startswith("U") for q in questions("all"))
    assert not any(q["id"].startswith("U") for q in rows("questions.jsonl"))
    assert "U01" in answer_keys() and "Q01" in answer_keys()


def test_unseen_set_is_refused_when_rules_changed_or_not_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(freeze, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="needs a freeze"):
        freeze.require_frozen()
    (tmp_path / "rule.py").write_text("one")
    (tmp_path / freeze.MANIFEST).write_text(json.dumps(
        {"frozen_at": "t", "files": freeze.digest(tmp_path, ("rule.py",))}))
    freeze.require_frozen()  # unchanged: allowed
    (tmp_path / "rule.py").write_text("two")
    with pytest.raises(SystemExit, match="rules changed"):
        freeze.require_frozen()
