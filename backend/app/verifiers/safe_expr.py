"""Evaluate a model-written formula with units, without eval().

The formula is parsed into a syntax tree and only the node types below are
allowed. Anything else (attributes, indexing, other functions) is rejected.
"""
import ast
import math
import operator

from ..scoring import normalise_unit, safe_unit, units

MAX_LENGTH = 200
MAX_NODES = 60
MAX_EXPONENT = 10

OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub,
             ast.Mult: operator.mul, ast.Div: operator.truediv}
TRIG = {"sin": math.sin, "cos": math.cos, "tan": math.tan}
INVERSE_TRIG = {"asin": math.asin, "acos": math.acos, "atan": math.atan}
PLAIN = {"exp": math.exp, "log": math.log}


class ExpressionError(Exception):
    """The formula cannot be evaluated safely."""


def quantity(value: float, unit: str):
    unit = normalise_unit(unit).strip() or "dimensionless"
    if not safe_unit(unit):
        raise ExpressionError(f"unsupported unit: {unit!r}")
    try:
        return units.Quantity(float(value), units.parse_units(unit))
    except Exception as exc:  # pint raises many types for malformed units
        raise ExpressionError(f"unsupported unit: {unit!r}") from exc


def evaluate(expression: str, variables: dict):
    """Return a pint quantity, or raise ExpressionError."""
    if len(expression) > MAX_LENGTH:
        raise ExpressionError("formula is too long")
    try:
        tree = ast.parse(expression.replace("^", "**").strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ExpressionError("formula does not parse") from exc
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES * 2:
        raise ExpressionError("formula is too complex")
    try:
        result = _walk(tree.body, variables)
        if isinstance(result.magnitude, complex) or not math.isfinite(result.magnitude):
            raise ExpressionError("result is not a finite real number")
        return result
    except ExpressionError:
        raise
    except Exception as exc:  # overflow, divide by zero, incompatible units
        raise ExpressionError(f"{type(exc).__name__}: {exc}") from exc


def variable_names(expression: str) -> set[str]:
    try:
        tree = ast.parse(expression.replace("^", "**").strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        return set()
    calls = {n.func.id for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    return names - calls - {"pi", "degree", "deg"}


def _number(q) -> float:
    if not q.dimensionless:
        raise ExpressionError("expected a dimensionless value")
    return q.to("dimensionless").magnitude


def _walk(node, variables):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return units.Quantity(float(node.value))
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id == "pi":
            return units.Quantity(math.pi)
        if node.id in ("degree", "deg"):  # written as 30*degree
            return units.Quantity(1.0, "degree")
        raise ExpressionError(f"unknown name: {node.id}")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _walk(node.operand, variables)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left, right = _walk(node.left, variables), _walk(node.right, variables)
        if type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](left, right)
        if isinstance(node.op, ast.Pow):
            power = _number(right)
            if abs(power) > MAX_EXPONENT:
                raise ExpressionError("exponent is too large")
            return left ** power
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and len(node.args) == 1 and not node.keywords):
        name, arg = node.func.id, _walk(node.args[0], variables)
        if name == "abs":
            return abs(arg)
        if name == "sqrt":
            return arg ** 0.5
        if name in TRIG:
            _number(arg)  # angles are dimensionless; degrees convert to radians
            return units.Quantity(TRIG[name](arg.to("radian").magnitude))
        if name in INVERSE_TRIG:
            return units.Quantity(INVERSE_TRIG[name](_number(arg)), "radian")
        if name in PLAIN:
            return units.Quantity(PLAIN[name](_number(arg)))
    raise ExpressionError("formula uses something that is not allowed")
