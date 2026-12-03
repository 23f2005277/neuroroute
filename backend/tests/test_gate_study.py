from app.schemas import ModelAnswer, ModelSolution, Variable
from app.verifiers import Report
from app.verifiers.checks import Check
from app.router.gate import Calibration
from scripts.gate_study import calibration_from, run_policy

SOL = ModelSolution(answers=[ModelAnswer(
    name="x", expression="a/b", value=5.0, unit="m/s",
    variables=[Variable(name="a", value=10, unit="m"),
               Variable(name="b", value=2, unit="s")])])


def report(dim, rec):
    return Report(checks=[Check(name="format", answer="all", status="pass"),
                          Check(name="dimensions", answer="x", status=dim),
                          Check(name="recompute", answer="x", status=rec)])


def row(family, cls, s_ok=True, l_ok=True):
    dim, rec = {"verified": ("pass", "pass"), "numeric_only": ("not_applicable", "pass"),
                "unchecked": ("not_applicable", "not_applicable")}[cls]
    return dict(id=family, family=family, has_units=True, s_sol=SOL,
                s_report=report(dim, rec), s_cls=cls, s_ok=s_ok, s_tokens=100, s_ms=10,
                l_sol=SOL, l_ok=l_ok, l_tokens=200, l_ms=20, l_cls="verified")


def rows(n_types=5, per_type=20):
    return [row(f"t{i}", "verified") for i in range(n_types) for _ in range(per_type)]


def test_calibration_skips_fail_and_counts_by_class():
    data = [row("a", "verified"), row("a", "verified", s_ok=False),
            row("b", "numeric_only")]
    data.append({**row("c", "verified"), "s_cls": "fail"})
    cal = calibration_from(data)
    assert cal.counts[("small", "verified")] == (1, 2)
    assert cal.counts[("small", "numeric_only")] == (1, 1)
    assert ("small", "fail") not in cal.counts


def test_strong_evidence_accepts_small_everywhere():
    s = run_policy(rows(), target=0.9)
    assert s["accepted_small"] == s["n"] and s["escalated"] == 0 and s["correct"] == s["n"]
    assert s["cost"] == 100  # small tokens only


def test_unreachable_target_skips_small_and_pays_only_large():
    s = run_policy(rows(), target=0.99)
    assert s["skipped"] == s["n"] and s["accepted_small"] == 0
    assert s["cost"] == 400  # 2 * large tokens, no wasted small call


def test_old_thresholds_escalate_unchecked_at_default_target():
    data = rows(2, 10) + [row("u", "unchecked") for _ in range(5)]
    s = run_policy(data, target=0.9, use_calibration=False)
    assert s["escalated"] == 5


def test_wrong_accepted_answers_are_counted():
    data = rows(3, 20) + [row("w", "verified", s_ok=False)]
    s = run_policy(data, target=0.9)
    assert s["accepted_wrong"] == 1 and s["correct"] == s["n"] - 1


def test_fixed_table_is_used_as_given_not_rebuilt_from_the_rows():
    # The rows alone would earn trust (all verified and right), but the frozen
    # table says small is right only half the time, so every row escalates.
    weak = Calibration(counts={("small", "verified"): (5, 10), ("small", "numeric_only"): (5, 10)})
    s = run_policy(rows(), target=0.9, fixed=weak)
    assert s["accepted_small"] == 0
    strong = Calibration(counts={("small", "verified"): (100, 100)})
    assert run_policy(rows(), target=0.9, fixed=strong)["accepted_small"] == s["n"]
