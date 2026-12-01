import pytest

from app.schemas import AnswerField, ModelSolution
from app.verifiers import verify
from app.verifiers.safe_expr import ExpressionError, evaluate, quantity


def solution(expression, value, unit, variables, name="speed"):
    return ModelSolution(answers=[{
        "name": name, "expression": expression, "value": value, "unit": unit,
        "variables": [{"name": n, "value": v, "unit": u} for n, v, u in variables]}])


DROP = [("g", 9.81, "m/s^2"), ("h", 5, "m"), ("m", 2, "kg")]
SPEED = [AnswerField(name="speed", unit="m/s")]


def status(report, name):
    return [c.status for c in report.checks if c.name == name][0]


def test_correct_solution_passes():
    report = verify("", solution("sqrt(2*g*h)", 9.9045, "m/s", DROP), SPEED)
    assert report.verdict == "pass" and report.corrected is None


def test_wrong_dimensions_fail_and_are_not_repaired():
    report = verify("", solution("sqrt(2*g*h*m)", 9.9, "m/s", DROP), SPEED)
    assert status(report, "dimensions") == "fail" and report.corrected is None


def test_known_blind_spot_missing_factor_passes():
    report = verify("", solution("sqrt(g*h)", 7.0036, "m/s", DROP), SPEED)
    assert report.verdict == "pass"


def test_arithmetic_slip_is_repaired():
    sol = solution("v**2*sin(2*a)/g", 63.27, "m",
                   [("v", 25, "m/s"), ("a", 37, "degree"), ("g", 9.8, "m/s^2")], "range")
    report = verify("", sol, [AnswerField(name="range", unit="m")])
    assert status(report, "recompute") == "fail"
    assert report.corrected.answers[0].value == pytest.approx(61.305, abs=1e-3)
    assert sol.answers[0].value == 63.27  # original is left untouched


def test_negative_magnitude_fails():
    sol = solution("-v/u", -0.5, "dimensionless",
                   [("v", 15, "cm"), ("u", 30, "cm")], "magnification")
    report = verify("Find the magnitude of magnification.", sol,
                    [AnswerField(name="magnification", unit="dimensionless")])
    assert status(report, "bounds") == "fail"


def test_unit_conversion_and_earlier_answers():
    sol = ModelSolution(answers=[
        {"name": "image_distance", "expression": "1/(1/f - 1/u)", "value": 15, "unit": "cm",
         "variables": [{"name": "f", "value": 10, "unit": "cm"},
                       {"name": "u", "value": 30, "unit": "cm"}]},
        {"name": "magnification", "expression": "image_distance/u", "value": 0.5,
         "unit": "dimensionless", "variables": [{"name": "u", "value": 30, "unit": "cm"}]}])
    fields = [AnswerField(name="image_distance", unit="cm"),
              AnswerField(name="magnification", unit="dimensionless")]
    report = verify("", sol, fields)
    assert report.corrected is None
    assert all(c.status != "fail" for c in report.checks)


def test_missing_answer_fails_format():
    report = verify("", solution("sqrt(2*g*h)", 9.9, "m/s", DROP),
                    SPEED + [AnswerField(name="time", unit="s")])
    assert status(report, "format") == "fail"


def test_constant_only_formula_does_not_pass():
    report = verify("", solution("15", 15, "m/s", []), SPEED)
    assert report.verdict != "pass"


@pytest.mark.parametrize("bad", [
    "__import__('os').system('ls')", "().__class__", "x.real", "[1][0]",
    "open('f')", "9**9**9", "x**1000", "1/0", "sqrt(-1)", "exp(100000)",
    "lambda: 1", "sin(x, x)", "(" * 500, "unknown + 1"])
def test_unsafe_formulas_are_rejected(bad):
    with pytest.raises(ExpressionError):
        evaluate(bad, {"x": quantity(2, "dimensionless")})


WORK = [("F", 40, "N"), ("d", 5, "m"), ("theta", 60, "degree")]
WORK_FIELD = [AnswerField(name="work", unit="J")]


def test_manual_degree_conversion_is_not_applied_twice():
    report = verify("", solution("F*d*cos(theta*pi/180)", 100, "J", WORK, "work"), WORK_FIELD)
    assert report.verdict == "pass" and report.corrected is None


def test_manual_degree_formula_is_never_repaired():
    report = verify("", solution("F*d*cos(theta*pi/180)", 120, "J", WORK, "work"), WORK_FIELD)
    assert report.verdict == "fail" and report.corrected is None


def test_degree_written_in_formula():
    assert evaluate("sin(30*degree)", {}).magnitude == pytest.approx(0.5)


def test_literal_formula_slip_is_flagged_not_repaired():
    sol = solution("(25**2 * sin(2*37*pi/180))/9.8", 63.27, "m", [], "range")
    report = verify("", sol, [AnswerField(name="range", unit="m")])
    assert status(report, "recompute") == "fail" and report.corrected is None


def test_abs_is_allowed():
    assert evaluate("abs(-x)", {"x": quantity(2, "m")}).magnitude == 2


def test_signed_formula_matches_magnitude_answer():
    sol = solution("-v/u", 0.5, "dimensionless",
                   [("v", 15, "cm"), ("u", 30, "cm")], "magnification")
    report = verify("Find the magnitude of magnification.", sol,
                    [AnswerField(name="magnification", unit="dimensionless")])
    assert report.verdict == "pass" and report.corrected is None


def test_repair_is_withheld_when_another_check_fails():
    sol = ModelSolution(answers=[
        solution("1/f - 1/u", 15, "cm", [("f", 10, "cm"), ("u", 30, "cm")],
                 "image_distance").answers[0],
        solution("v*t", 7, "m", [("v", 2, "m/s"), ("t", 3, "s")], "distance").answers[0]])
    fields = [AnswerField(name="image_distance", unit="cm"),
              AnswerField(name="distance", unit="m")]
    assert verify("", sol, fields).corrected is None


@pytest.mark.parametrize("unit", ["J/(kg·°C)", "J/(kg degree C)", "J/(kg*degC)",
                                  "J/(kg*degrees Celsius)"])
def test_celsius_spellings(unit):
    variables = {"m": quantity(0.25, "kg"), "c": quantity(385, unit),
                 "dT": quantity(50, "delta_degC")}
    assert evaluate("m*c*dT", variables).to("J").magnitude == pytest.approx(4812.5)


def test_repair_that_breaks_bounds_is_withheld():
    sol = solution("d1 - d2", 5, "m", [("d1", 10, "m"), ("d2", 15, "m")], "distance")
    assert verify("", sol, [AnswerField(name="distance", unit="m")]).corrected is None


def test_repeated_variable_names_fail_and_are_not_repaired():
    sol = solution("x**3/3", 9, "dimensionless",
                   [("x", 3, "dimensionless"), ("x", 0, "dimensionless")], "integral")
    report = verify("", sol, [AnswerField(name="integral", unit="dimensionless")])
    assert status(report, "format") == "fail" and report.corrected is None


def test_blank_unit_means_dimensionless():
    assert evaluate("2*r", {"r": quantity(7, "")}).magnitude == 14
