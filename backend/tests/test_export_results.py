from scripts.export_results import calibration_table, summarize
from app.router.gate import Calibration
from tests.test_gate_study import rows


def test_summarize_shapes_and_cost_baseline():
    s = summarize(rows(), [0.9, 0.99], label="x")
    assert s["n"] == 100
    assert s["always_large"] == dict(correct=100, cost=100.0)
    assert [g["target"] for g in s["gate"]] == [0.9, 0.99]
    assert all(g["small_accepted"] + g["escalated"] + g["skipped"] == 100 for g in s["gate"])


def test_calibration_table_has_lower_bound():
    t = calibration_table(Calibration(counts={("small", "verified"): (90, 91)}))
    assert t == [dict(model="small", evidence="verified", correct=90, n=91,
                      lower_bound=t[0]["lower_bound"])]
    assert 0.9 < t[0]["lower_bound"] < 0.99
