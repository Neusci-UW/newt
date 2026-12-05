"""The stimulus shown in other units (Setup ▸ Stimulus units): a formula in V (the stimulator's
output, in volts) and named variables (Gain G, Resistance R and any the student adds), worked
out into so many units per volt, which is what the app keeps ([stimulator] units and scale;
levels are still sent and saved in volts). Plain Python, for the Qt dialog (stimunitsdialog.py)
and, later, the HTML front end.

Units are read so that a gain and Ohm's law both come out right: V is volts and Ω is ohms, so a
formula with an Ω in it (typed, or in a variable's unit) gives a current, and one without gives a
voltage. When the chosen unit is of that kind the answer is converted (V / R with R = 1 MΩ, in
µA: 1 µA per volt); otherwise it is taken in the chosen unit as it is (V × 10 in µA: 10 µA per
volt, an isolator; V × 3 in mm: 3 mm).
"""
from __future__ import annotations

import ast
import math
import operator
import re

VOLTAGE = (("V", 1.0), ("mV", 1e-3), ("µV", 1e-6))
CURRENT = (("A", 1.0), ("mA", 1e-3), ("µA", 1e-6), ("nA", 1e-9), ("pA", 1e-12))
SUGGESTED = [u for u, _ in VOLTAGE + CURRENT]
OHMS = (("Ω", 1.0), ("kΩ", 1e3), ("MΩ", 1e6))
DEFAULT_FORMULA = "V / R"


def default_vars(r: float = 1e6) -> list[dict]:
    """Gain (G) and Resistance (R), which are always there: [{name, sym, value, unit}], a value
    in its unit ("" for none, or one of OHMS)."""
    return [{"name": "Gain", "sym": "G", "value": 1.0, "unit": ""}, {"name": "Resistance", "sym": "R", **ohms(r)}]


def ohms(r: float) -> dict:
    """A resistance as {value, unit} with a tidy prefix: 1e6 → 1 MΩ."""
    unit, k = next(((u, k) for u, k in reversed(OHMS) if r >= k), OHMS[0])
    return {"value": float(f"{r / k:.6g}"), "unit": unit}


_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6,
           "G": 1e9}
# a number with an SI prefix after it, not the start of a word: 10k, 1.5 M, 100n (1e6 is a number)
_SI = re.compile(r"(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)\s*([pnuµμmkKMG])(?![A-Za-z_])")
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow}
SYMBOL = re.compile(r"[A-Za-z][A-Za-z0-9_]*$")


class Unknown(ValueError):
    """The formula uses a symbol that isn't a variable yet (`sym`)."""

    def __init__(self, sym: str):
        super().__init__(f"{sym} isn’t a variable yet")
        self.sym = sym


def _tree(formula: str) -> ast.AST:
    t = (formula.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**")
         .replace("Ω", "").replace(",", ""))
    t = _SI.sub(lambda m: f"({m.group(1)}*{_PREFIX[m.group(2)]!r})", t)
    if not t.strip():
        raise ValueError("Type a formula, like G × V / R")
    try:
        return ast.parse(t, mode="eval").body
    except SyntaxError:
        raise ValueError("That isn’t a formula Newt can read: use V, the symbols, numbers, + − × ÷ and brackets") \
            from None


def _eval(node: ast.AST, env: dict[str, float]) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise Unknown(node.id)
        return env[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        x = _eval(node.operand, env)
        return -x if isinstance(node.op, ast.USub) else x
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    raise ValueError("Only V, the symbols, numbers, + − × ÷ and brackets")


def symbols(formula: str) -> list[str]:
    """The names the formula uses other than V, in order; [] while it can't be read."""
    try:
        out = []
        for n in ast.walk(_tree(formula)):
            if isinstance(n, ast.Name) and n.id != "V" and n.id not in out:
                out.append(n.id)
        return out
    except ValueError:
        return []


def number(text: str) -> float:
    """A typed value: 10, 1.5, 10k, 2e-3. Raises ValueError."""
    try:
        return _eval(_tree(text), {})
    except (ValueError, ZeroDivisionError, OverflowError):
        raise ValueError(f"{text.strip() or 'Nothing'} isn’t a number") from None


def bad_symbols(variables: list[dict]) -> str:
    """Why the variables' symbols can't be used, or "": each a name for the formula (a letter
    first), not V, and no two the same."""
    seen = {"V"}
    for x in variables:
        s, name = x["sym"], x.get("name") or "a custom variable"
        if not SYMBOL.match(s):
            return f"Give {name} a symbol that starts with a letter, like K"
        if s in seen:
            return ("V is the stimulator’s output: give " + name + " another symbol") if s == "V" \
                else f"Two variables share the symbol {s}"
        seen.add(s)
    return ""


def unit_factor(unit: str, family) -> float | None:
    """How many of the family's base unit one `unit` is (uA reads as µA), or None."""
    return dict(family).get(unit.replace("u", "µ", 1) if unit[:1] == "u" else unit)


def per_volt(formula: str, variables: list[dict], unit: str) -> float:
    """So many `unit` per volt at the output: what the formula gives for 1 V, checked to be a
    straight line through 0 that rises, then read in `unit` (see the module's note). `variables`
    are [{name, sym, value, unit}]. Raises ValueError (Unknown for a symbol that isn't one),
    saying why, for a student."""
    unit = unit.strip()
    bad = bad_symbols(variables)
    if bad:
        raise ValueError(bad)
    tree = _tree(formula)
    used = symbols(formula)
    env, ohmic = {}, "Ω" in formula
    for x in variables:
        k = dict(OHMS).get(x.get("unit") or "", 1.0)
        env[x["sym"]] = float(x["value"]) * k
        if x["sym"] in used and x.get("unit"):
            ohmic = True
            if not env[x["sym"]] > 0:
                raise ValueError(f"{x.get('name') or x['sym']} ({x['sym']}) must be a resistance above 0, like 1 MΩ")
    if not unit:
        raise ValueError("Type the units, like µA")
    try:
        at = {v: _eval(tree, {**env, "V": v}) for v in (0.0, 1.0, 2.0, -3.0)}
    except ZeroDivisionError:
        raise ValueError("It divides by 0") from None
    except (OverflowError, TypeError):
        raise ValueError("It can’t be worked out") from None
    if not all(isinstance(x, float) and math.isfinite(x) for x in at.values()):
        raise ValueError("It can’t be worked out")
    a = at[1.0]
    tol = 1e-9 * abs(a)
    if a == 0 or abs(at[0.0]) > tol or abs(at[2.0] - 2 * a) > 2 * tol or abs(at[-3.0] + 3 * a) > 3 * tol:
        raise ValueError("Not a straight line through 0: it must be so many units per volt, like G × V")
    if a < 0:
        raise ValueError("It comes out negative: more volts must give more, not less")
    k = unit_factor(unit, CURRENT if ohmic else VOLTAGE)
    return a / k if k else a
