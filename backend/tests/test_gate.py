"""Tests for the evidence-based accept rule."""
import json
import math
from pathlib import Path

import pytest

from app.router.gate import (
    REPAIR_LIMIT,
    UNCHECKED_LIMIT,
    Calibration,
    decide,
    evidence_class,
    should_skip,
    wilson_lower,
)
from app.schemas import ModelAnswer, ModelSolution, Variable
from app.verifiers import Report
from app.verifiers.checks import Check


# ---- Wilson lower bound ----

def test_wilson_lower_zero_sample_is_zero():
    assert wilson_lower(0, 0) == 0.0


def test_wilson_lower_perfect_sample_is_under_one():
    # Even 100/100 doesn't reach 1.0 at a 95% one-sided bound.
    bound = wilson_lower(100, 100)
    assert 0.95 < bound < 1.0


def test_wilson_lower_grows_with_sample_size():
    # Same observed rate, more evidence -> tighter (higher) lower bound.
    assert wilson_lower(50, 50) < wilson_lower(500, 500)


def test_wilson_lower_matches_known_value():
    # 9/10 at z=1.645 (95% one-sided) sits around 0.65 by Wilson's formula.
    assert math.isclose(wilson_lower(9, 10), 0.6523, abs_tol=0.001)
    # 100/100 at the same confidence is around 0.974, not 1.
    assert math.isclose(wilson_lower(100, 100), 0.9737, abs_tol=0.001)


# ---- Evidence class derivation ----

def _solution(**over):
    return ModelSolution(answers=[ModelAnswer(
        name=over.get("name", "x"),
        expression="a/b", value=5.0, unit="m/s",
        variables=[Variable(name="a", value=10, unit="m"),
                   Variable(name="b", value=2, unit="s")])])


def _report(*checks):
    return Report(checks=[Check(**c) for c in checks])


def test_fail_class_on_any_failed_check():
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "fail"},
    )
    assert evidence_class(r) == "fail"


def test_verified_class_when_dim_and_recompute_pass():
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    assert evidence_class(r) == "verified"


def test_numeric_only_when_recompute_passes_but_dimension_skipped():
    # Manual unit conversion: pint won't check units, arithmetic verified.
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "not_applicable"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    assert evidence_class(r) == "numeric_only"


def test_unchecked_when_nothing_was_verified():
    # Both checks skipped.
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "not_applicable"},
        {"name": "recompute", "answer": "x", "status": "not_applicable"},
    )
    assert evidence_class(r) == "unchecked"


def test_weakest_answer_sets_the_class():
    # One answer verified, another only numeric_only -> solution is numeric_only.
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
        {"name": "dimensions", "answer": "y", "status": "not_applicable"},
        {"name": "recompute", "answer": "y", "status": "pass"},
    )
    assert evidence_class(r) == "numeric_only"


def test_fail_overrides_everything_else():
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
        {"name": "dimensions", "answer": "y", "status": "fail"},
        {"name": "recompute", "answer": "y", "status": "pass"},
    )
    assert evidence_class(r) == "fail"


def test_no_dim_or_recompute_checks_is_unchecked():
    r = _report({"name": "format", "answer": "all", "status": "pass"})
    assert evidence_class(r) == "unchecked"


# ---- Calibration lookup, best achievable, round-trip ----

def test_calibration_lower_bound_and_best_achievable():
    cal = Calibration(counts={
        ("small", "verified"): (90, 91),
        ("small", "numeric_only"): (25, 25),
        ("small", "unchecked"): (0, 0),
        ("large", "verified"): (111, 111),
    })
    # Non-zero sample lower bounds are strictly below the observed rate.
    assert cal.lower_bound("small", "verified") < 90 / 91
    # Empty sample -> 0.
    assert cal.lower_bound("small", "unchecked") == 0.0
    # Missing key -> 0.
    assert cal.lower_bound("second", "verified") == 0.0
    # Best achievable picks the strongest class with evidence behind it.
    best = cal.best_achievable("small")
    assert best == max(cal.lower_bound("small", c)
                       for c in ("verified", "numeric_only", "unchecked"))


def test_calibration_round_trips_through_json(tmp_path):
    cal = Calibration(counts={
        ("small", "verified"): (90, 91),
        ("small", "numeric_only"): (25, 25),
        ("large", "verified"): (111, 111),
    })
    path = tmp_path / "calibration.json"
    path.write_text(cal.to_json(), encoding="utf-8")
    loaded = Calibration.from_json(path)
    assert loaded.counts == cal.counts
    # JSON is human-readable with a known shape.
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["small:verified"] == {"correct": 90, "total": 91}


# ---- should_skip ----

def test_should_skip_when_no_class_reaches_target():
    cal = Calibration(counts={("small", "verified"): (80, 100)})
    # 80/100 Wilson lower bound ~ 0.72.
    assert should_skip("small", 0.95, cal) is True
    assert should_skip("small", 0.70, cal) is False


def test_should_skip_is_false_without_calibration():
    assert should_skip("small", 0.99, None) is False


# ---- decide: fallback path (no calibration) matches the old gate ----

def _ok_solution():
    return _solution()


def test_fallback_verified_with_units_is_checked():
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    sol, status = decide(r, _ok_solution(), target=0.9, has_units=True)
    assert status == "checked"
    assert sol is _ok_solution().model_copy() or sol.answers == _ok_solution().answers


def test_fallback_verified_without_units_is_likely():
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    _, status = decide(r, _ok_solution(), target=0.9, has_units=False)
    assert status == "likely"


def test_fallback_unchecked_escalates_at_or_above_limit():
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "not_applicable"},
        {"name": "recompute", "answer": "x", "status": "not_applicable"},
    )
    assert decide(r, _ok_solution(), target=UNCHECKED_LIMIT, has_units=True) is None
    out = decide(r, _ok_solution(), target=UNCHECKED_LIMIT - 0.01, has_units=True)
    assert out is not None and out[1] == "unverified"


def test_fallback_numeric_only_escalates_at_or_above_limit():
    # Regression: this once returned (solution, None) at target >= 0.9, which the
    # router treated as an accept and which is not a valid response status.
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "not_applicable"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    assert decide(r, _ok_solution(), target=0.9, has_units=True) is None
    assert decide(r, _ok_solution(), target=0.95, has_units=True) is None
    out = decide(r, _ok_solution(), target=0.85, has_units=True)
    assert out is not None and out[1] == "unverified"


def test_fallback_fail_with_repair_below_repair_limit():
    corrected = _solution()
    checks = [Check(name="format", answer="all", status="pass"),
              Check(name="dimensions", answer="x", status="pass"),
              Check(name="recompute", answer="x", status="fail")]
    r = Report(checks=checks, corrected=corrected)
    out = decide(r, _ok_solution(), target=REPAIR_LIMIT - 0.01, has_units=True)
    assert out is not None and out[0] is corrected and out[1] == "likely"
    assert decide(r, _ok_solution(), target=REPAIR_LIMIT, has_units=True) is None


# ---- decide: with calibration, uses the Wilson lower bound ----

def test_decide_accepts_when_lower_bound_meets_target():
    # 100/100 verified -> lower bound ~0.964, enough for 0.9.
    cal = Calibration(counts={("small", "verified"): (100, 100)})
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    out = decide(r, _ok_solution(), target=0.9, has_units=True,
                 model="small", calibration=cal)
    assert out is not None and out[1] == "checked"


def test_decide_rejects_when_lower_bound_misses_target():
    # 100/100 verified bound is ~0.964, so target 0.99 misses it.
    cal = Calibration(counts={("small", "verified"): (100, 100)})
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "pass"},
        {"name": "recompute", "answer": "x", "status": "pass"},
    )
    assert decide(r, _ok_solution(), target=0.99, has_units=True,
                  model="small", calibration=cal) is None


def test_decide_rejects_on_unknown_class_with_calibration():
    # No evidence for small+unchecked -> lower bound 0 -> reject at any target.
    cal = Calibration(counts={("small", "verified"): (100, 100)})
    r = _report(
        {"name": "format", "answer": "all", "status": "pass"},
        {"name": "dimensions", "answer": "x", "status": "not_applicable"},
        {"name": "recompute", "answer": "x", "status": "not_applicable"},
    )
    assert decide(r, _ok_solution(), target=0.5, has_units=True,
                  model="small", calibration=cal) is None


def test_decide_status_tracks_class_under_calibration():
    cal = Calibration(counts={
        ("small", "verified"): (100, 100),
        ("small", "numeric_only"): (100, 100),
        ("small", "unchecked"): (100, 100),
    })
    base = _ok_solution()
    pairs = [
        ("verified", "pass", "checked"),
        ("numeric_only", "not_applicable", "likely"),
        ("unchecked", "not_applicable", "unverified"),
    ]
    for cls, dim_status, expected_status in pairs:
        recompute_status = "pass" if cls != "unchecked" else "not_applicable"
        r = _report(
            {"name": "format", "answer": "all", "status": "pass"},
            {"name": "dimensions", "answer": "x", "status": dim_status},
            {"name": "recompute", "answer": "x", "status": recompute_status},
        )
        out = decide(r, base, target=0.8, has_units=True,
                     model="small", calibration=cal)
        assert out is not None, f"expected accept for {cls}"
        assert out[1] == expected_status, f"{cls} -> {out[1]}, expected {expected_status}"


@pytest.mark.parametrize("target,expected_skip", [(0.99, True), (0.5, False)])
def test_should_skip_small_is_target_dependent(target, expected_skip):
    cal = Calibration(counts={
        ("small", "verified"): (80, 100),  # LB ~ 0.72
        ("small", "numeric_only"): (10, 20),  # LB ~ 0.31
        ("small", "unchecked"): (5, 20),  # LB ~ 0.12
    })
    assert should_skip("small", target, cal) is expected_skip
