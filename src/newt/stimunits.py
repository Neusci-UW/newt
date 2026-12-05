"""The stimulus shown as a current: a formula in V (the stimulator's output, in volts) and R
(a resistance), worked out by Ohm's law into so many units per volt, which is what the app
keeps ([stimulator] units and scale; levels are still sent and saved in volts). Plain
Python, for the Qt dialog (stimunitsdialog.py) and, later, the HTML front end.
"""
from __future__ import annotations

import ast
import math
import operator
import re

CURRENT = (("A", 1.0), ("mA", 1e-3), ("µA", 1e-6), ("nA", 1e-9), ("pA", 1e-12))
DEFAULT_FORMULA = "V / R"
_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6,
           "G": 1e9}
# a number with an SI prefix after it, not the start of a word: 10k, 1.5 M, 100n (1e6 is a number)
_SI = re.compile(r"(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)\s*([pnuµμmkKMG])(?![A-Za-z_])")
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow}


def _tree(formula: str) -> ast.AST:
    t = (formula.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**")
         .replace("Ω", "").replace(",", ""))
    t = _SI.sub(lambda m: f"({m.group(1)}*{_PREFIX[m.group(2)]!r})", t)
    if not t.strip():
        raise ValueError("Type a formula, like V / R")
    try:
        return ast.parse(t, mode="eval").body
    except SyntaxError:
        raise ValueError("That isn't a formula Newt can read: use V, R, numbers, + − × ÷ and brackets") from None


def _eval(node: ast.AST, v: float, r: float) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in ("V", "R"):
        return v if node.id == "V" else r
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        x = _eval(node.operand, v, r)
        return -x if isinstance(node.op, ast.USub) else x
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left, v, r), _eval(node.right, v, r))
    if isinstance(node, ast.Name):
        raise ValueError(f"{node.id!r} isn't known here: a formula uses V (the output, in volts) and R")
    raise ValueError("Only V, R, numbers, + − × ÷ and brackets")


def uses_r(formula: str) -> bool:
    try:
        return any(isinstance(n, ast.Name) and n.id == "R" for n in ast.walk(_tree(formula)))
    except ValueError:
        return False


def amps_per_volt(formula: str, r: float) -> float:
    """What the formula gives for 1 V, in A, checked to be a straight line through 0 (so many
    A per volt, more volts more current). Raises ValueError, saying why, for a student."""
    tree = _tree(formula)
    if uses_r(formula) and not r > 0:
        raise ValueError("R must be a resistance above 0, like 1M or 10 kΩ")
    try:
        at = {v: _eval(tree, v, r) for v in (0.0, 1.0, 2.0, -3.0)}
    except ZeroDivisionError:
        raise ValueError("It divides by 0") from None
    except (OverflowError, TypeError):
        raise ValueError("It can't be worked out") from None
    if not all(isinstance(x, float) and math.isfinite(x) for x in at.values()):
        raise ValueError("It can't be worked out")
    a = at[1.0]
    tol = 1e-9 * abs(a)
    if a == 0 or abs(at[0.0]) > tol or abs(at[2.0] - 2 * a) > 2 * tol or abs(at[-3.0] + 3 * a) > 3 * tol:
        raise ValueError("Not a straight line through 0: it must be so many units per volt, like V / R")
    if a < 0:
        raise ValueError("It comes out negative: more volts must give more current")
    return a


def scale_for(formula: str, r: float, unit: str) -> float:
    """Units per volt for the stimulus shown in `unit` (one of CURRENT). Raises ValueError."""
    return amps_per_volt(formula, r) / dict(CURRENT)[unit]


def good_unit(perv_amps: float) -> str:
    """The unit that shows 1 V's current as a number of a sensible size (1 MΩ: µA)."""
    for unit, k in CURRENT:
        if perv_amps >= k:
            return unit
    return CURRENT[-1][0]
