"""The DataPad's workings, without Qt, in the style of LabChart's DataPad: a table whose
rows are stretches of the recording and whose columns are measurements of them.

Rows (Pad.rows_mode):
- trial: one row per trial (the whole trial);
- segment: one row per Complex Stimulus segment of each trial, every one, or just one letter;
- pulse: one row per pulse of a pulse train, from the train's settings;
- manual: rows added by hand, a stretch of a trial each ("Add to DataPad").

A column (Column) is one recipe:
- measure: a measurement (datapad.py) of a channel, over the row's own stretch (over="row")
  or over its own window (over="window"): segments by name (A, B, B–D), narrowed to their
  first or last so many ms or start + a to b ms, or a stretch of time. A window by segment
  finds the same segment in every trial, even when its timing changes from trial to trial;
- duration: a segment's length, read from the stimulus that was sent (level, its level, is in
  older tables only: the stimulus as sent is a channel now, SENT, measured like any other);
- info: the trial's number, group, place in the group, the row's start;
- formula: one line of the other columns, worked on whole columns at once (dV / I_B * 1000);
- python: a short Python function body, run for each row (or once, for the whole column).

Every column has the name formulas use (an identifier: Vrest, I_B) and, if you like, a
name to show (V rest). Text written in the fx bar is read back by parse_recipe:
``mean(Vm, B, last 50 ms)``, ``max(Vm, row)``, ``slope(Im, 100-200 ms)``, ``level(B)``,
``duration(B)`` (``length(B)``, as it was once written, too), else a formula (``= dV / I_B``).

Measurement columns are cached, so changing one column works out only it and the formulas.
"""
from __future__ import annotations

import ast
import hashlib
import json
import keyword
import math
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from types import SimpleNamespace

import numpy as np

from . import analysis as A
from . import datapad as D
from . import fitting
from . import stim as stimmod
from . import stimmeasures as SM
from .units import symbols

KINDS = {"measure": "Measure a channel", "level": "Stimulus level", "duration": "Segment duration",
         "info": "Trial info", "formula": "Formula", "python": "Python"}
SENT = "Stimulus sent"             # the channel made from what each trial saved it sent (sent_trace)
INFO = {"trial": ("Trial", ""), "group": ("Group", ""), "n_in_group": ("Trial in group", ""),
        "start": ("Row start", "ms"),
        # the breadboard the trial was recorded from (its first part of that kind): nothing to type
        "resistor": ("Board resistor", "Ω"), "capacitor": ("Board capacitor", "F")}
ROWS = {"trial": "Each trial", "segment": "Each segment", "pulse": "Each pulse", "cycle": "Each cycle",
        "bin": "Each time bin", "spike": "Each spike", "manual": "By hand"}
SEG_ROWS = ("segment", "pulse", "cycle", "bin", "spike")     # the row kinds a segment letter narrows
MAX_ROWS = 20_000                                            # more rows than this and the table drags
SPAN = "#span"                     # time-bin rows' "segment": a stretch of trial time dragged on the preview
# the measurements, grouped as LabChart's column setup groups them
# what a derivative column can measure of the derivative (the Derivative menu, for its 1st and 2nd)
DERIV_KEYS = ("mean", "max", "min", "p2p", "tmax", "tmin")
DERIV_NAMES = {1: "1st derivative", 2: "2nd derivative"}
GROUPS = (("Statistics", ("mean", "max", "min", "p2p", "amp", "start", "end", "sd", "rms", "area", "absarea")),
          ("Timing", ("tmax", "tmin", "when")),
          ("Spikes", ("spikes", "rate")),
          ("Frequency", ("freq",)))


def _nan_stat(f):
    def g(x):
        x = np.asarray(x, float)
        x = x[np.isfinite(x)]
        return f(x) if x.size else float("nan")
    return g


FUNCS = {
    "abs": np.abs, "sqrt": np.sqrt, "log": np.log, "log10": np.log10, "exp": np.exp,
    "sin": np.sin, "cos": np.cos, "atan2": np.arctan2, "round": np.round,
    "mean": _nan_stat(np.mean), "median": _nan_stat(np.median),
    "sd": _nan_stat(lambda x: x.std(ddof=1) if x.size > 1 else float("nan")),
    "sem": _nan_stat(lambda x: x.std(ddof=1) / math.sqrt(x.size) if x.size > 1 else float("nan")),
    "min": _nan_stat(np.min), "max": _nan_stat(np.max), "sum": _nan_stat(np.sum),
    "norm": lambda x: np.asarray(x, float) / np.nanmax(np.abs(np.asarray(x, float))),
    "first": lambda x: np.asarray(x, float)[0],
    "cumsum": lambda x: np.nancumsum(np.asarray(x, float)),
    "pi": math.pi,
}
FUNC_HELP = {
    "abs": "abs(x): size without sign", "sqrt": "sqrt(x): square root", "log": "log(x): natural log",
    "log10": "log10(x): log base 10", "exp": "exp(x): e to the x", "mean": "mean(x): the column's average",
    "median": "median(x)", "sd": "sd(x): the column's standard deviation", "sem": "sem(x): standard error",
    "min": "min(x): the column's smallest", "max": "max(x): the column's largest",
    "norm": "norm(x): divided by the largest (largest becomes 1)", "first": "first(x): the first row's value",
    "cumsum": "cumsum(x): running total", "round": "round(x)",
    "prev": "prev(x): the row above's value, when that row is the same trial (blank on a trial's first row)",
    "atan2": "atan2(y, x): the angle of the point (x, y), in radians (−pi to pi)",
}


# What a formula is made of: names (columns, and the functions above), numbers, arithmetic,
# comparisons, calls of a name, and [ ] to pick rows. Nothing else is evaluated.
_FORMULA_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call,
                  ast.keyword, ast.Name, ast.Load, ast.Constant, ast.Subscript, ast.Slice, ast.Tuple, ast.List,
                  ast.operator, ast.unaryop, ast.boolop, ast.cmpop)


def formula_code(expr: str, name: str = "formula"):
    """A formula compiled, once it's seen to be arithmetic and nothing more. A formula is
    evaluated as soon as its file is opened, whoever wrote it, so it can't reach the rest of
    Python: no dot after a name (attributes are the way out: x.__class__, x.tofile), no name
    starting __, nothing called but a name, no lambda or comprehension, and (where it's
    evaluated) no builtins but FUNCS. ValueError says which, in the column."""
    tree = ast.parse(expr or "nan", f"<{name}>", "eval")
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            raise ValueError(f"A formula can't have a dot after a name (.{node.attr}): use a function, "
                             "like mean(x). A Python column can do more.")
        if not isinstance(node, _FORMULA_NODES):
            raise ValueError("A formula is arithmetic on columns: numbers, + - * /, comparisons and the "
                             "functions listed. A Python column can do more.")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError(f"A formula can't use {node.id}: names starting __ are Python's own.")
        if isinstance(node, ast.Call) and not isinstance(node.func, (ast.Name, ast.Attribute)):   # (a dot says so itself)
            raise ValueError("A formula calls a function by its name, like mean(x).")
    return compile(tree, f"<{name}>", "eval")


def spellings(name: str) -> set[str]:
    """The other ways a formula's box may write `name`: it turns tau into τ (units.symbols), and a u
    after a bracket or slash into µ. As Python reads them, which folds look-alike letters (µ, μ)."""
    return {unicodedata.normalize("NFKC", s) for s in (symbols(name), symbols("(" + name)[1:])} - {name}


def formula_names(names: dict) -> dict:
    """What a formula can name: `names`, by each one's other spellings too (τ for a column tau, π for
    pi). A name as it is comes first; a spelling two of them share is left out, not guessed."""
    own = {unicodedata.normalize("NFKC", n): v for n, v in names.items()}
    more: dict[str, list] = {}
    for n in own:
        for s in spellings(n):
            more.setdefault(s, []).append(n)
    return {**{s: own[ns[0]] for s, ns in more.items() if len(ns) == 1}, **own}


# A Python column is a program with the run of the computer. One that came with a file isn't
# run until you've said so (Pad.code_held; padpage asks, once for that code).
CODE_HELD = ("Not run: this Python column came with a file, and a Python column can do anything on this "
             "computer. Double-click the column to read its code and choose.")


def code_digests(columns) -> list[str]:
    """What tells each Python column's code from any other: asked about once, not again."""
    return [hashlib.sha256(f"{c.scope}\n{c.expr}".encode()).hexdigest() for c in columns if c.kind == "python"]


# ------------------------------------------------------------------------------- windows
def _ms(x: float, figures: int = 4) -> str:
    """A time in ms as a window's label writes it: to so many figures, and never in scientific
    notation, which parse_selection can't read back (12345 ms, in a trial past 10 s, not 1.234e+04)."""
    s = f"{x:.{figures}g}"
    return s if "e" not in s else f"{x:.0f}"


@dataclass
class Selection:
    first: str = ""            # a segment's letter; "" for a stretch of time
    last: str = ""             # the last segment of a run (same as first for one)
    mode: str = "all"          # all | first | last | range | phase (degrees ph0–ph1 of every cycle) | point
    a_ms: float = 50.0         # first/last: how long; range: from the start + a_ms …
    b_ms: float = 100.0        # … to the start + b_ms
    t0: float = 0.0            # time window, s from the trial's start
    t1: float = 0.0
    ph0: float = 0.0           # phase: from this many degrees of each cycle …
    ph1: float = 360.0         # … to this many (the same: a point, at that phase)

    @staticmethod
    def time(t0: float, t1: float) -> "Selection":
        return Selection("", "", "all", t0=min(t0, t1), t1=max(t0, t1))

    @staticmethod
    def phase(first: str, last: str, ph0: float, ph1: float) -> "Selection":
        """Part of every cycle of a periodic segment (B, 0–90°), measured cycle by cycle and averaged."""
        return Selection(first, last or first, "phase", ph0=min(ph0, ph1), ph1=max(ph0, ph1))

    def is_phase(self) -> bool:
        return not self.is_time() and self.mode == "phase"

    @staticmethod
    def point(t: float) -> "Selection":
        """One moment: what the trace is at t (s)."""
        return Selection("", "", "point", t0=t, t1=t)

    def is_point(self) -> bool:
        return self.is_time() and self.mode == "point"

    @staticmethod
    def seg(first: str, last: str | None = None) -> "Selection":
        return Selection(first, last or first)

    def is_time(self) -> bool:
        return not self.first

    def is_unset(self) -> bool:
        """Nowhere yet: a new column's window, until its segments are ticked or it's set on the preview."""
        return self.is_time() and not self.is_point() and self.t1 <= self.t0

    def letters(self, order: list[str]) -> list[str]:
        if self.is_time() or self.first not in order or self.last not in order:
            return []
        a, b = sorted((order.index(self.first), order.index(self.last)))
        return order[a:b + 1]

    def label(self) -> str:
        if self.is_unset():
            return "?"
        if self.is_point():
            return f"at {_ms(self.t0 * 1000)} ms"
        if self.is_time():
            return f"{_ms(self.t0 * 1000)}-{_ms(self.t1 * 1000)} ms"
        s = self.first if self.first == self.last else f"{self.first}-{self.last}"
        if self.mode == "first":
            s += f", first {_ms(self.a_ms, 6)} ms"
        elif self.mode == "last":
            s += f", last {_ms(self.a_ms, 6)} ms"
        elif self.mode == "range":
            s += f", +{_ms(self.a_ms, 6)} to +{_ms(self.b_ms, 6)} ms"
        elif self.mode == "phase":
            s += f", at {self.ph0:.4g}°" if self.ph0 == self.ph1 else f", {self.ph0:.4g}-{self.ph1:.4g}°"
        return s

    def window(self, segs: dict[str, tuple[float, float]], order: list[str]) -> tuple[float, float] | None:
        if self.is_point():
            return (self.t0, self.t0)
        if self.is_time():
            return (self.t0, self.t1) if self.t1 > self.t0 else None
        got = self.letters(order)          # phase: the whole of its segments (the cycles are inside)
        if not got:
            return None
        a, b = segs[got[0]][0], segs[got[-1]][1]
        if self.mode == "first":
            b = min(b, a + self.a_ms / 1000)
        elif self.mode == "last":
            a = max(a, b - self.a_ms / 1000)
        elif self.mode == "range":
            a, b = a + self.a_ms / 1000, min(b, a + self.b_ms / 1000)
        return (a, b) if b > a else None

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict | None) -> "Selection":
        d = d or {}
        return Selection(**{k: d[k] for k in Selection.__dataclass_fields__ if k in d})


class _SegBuilder:
    """seg("B") in a Python column: .first(ms), .last(ms), .range(a, b) narrow it."""

    def __init__(self, first: str, last: str | None = None):
        self.sel = Selection.seg(first, last)

    def first(self, ms: float) -> Selection:
        return Selection(self.sel.first, self.sel.last, "first", float(ms))

    def last(self, ms: float) -> Selection:
        return Selection(self.sel.first, self.sel.last, "last", float(ms))

    def range(self, a: float, b: float) -> Selection:
        return Selection(self.sel.first, self.sel.last, "range", float(a), float(b))


# ------------------------------------------------------------------------------- columns
@dataclass
class Column:
    name: str                  # what formulas call it: an identifier (Vrest, I_B)
    kind: str = "measure"
    key: str = "mean"          # measure: datapad key; info: INFO key
    channel: str = ""
    sel: Selection = field(default_factory=Selection)
    expr: str = ""             # formula, or the python body
    scope: str = "row"         # python: row | column
    unit: str = ""             # the unit shown; blank: worked out where it can be
    over: str = "window"       # measure: "window" (its own) or "row" (the row's stretch)
    title: str = ""            # the name shown, if not the formula name
    title_auto: bool = True    # the title follows what it measures (Mean Voltage) until you name it
    units: list | None = None  # spike measurements: None = the units ticked in Spikes, [-1] = all, [k] = unit k
    digits: int = 4            # how its numbers show: this many significant figures …
    places: bool = False       # … or, with places, this many decimal places
    deriv: int = 0             # measure: of the trace (0), or of its 1st or 2nd derivative (per ms, per ms²)
    smooth_ms: float = 0.0     # … the trace smoothed over this long first (a moving average; 0: not smoothed)
    fit: str = "exp"           # measure "fit": the model (fitting.MODELS), as Single Plot's Fit
    fit_degree: int = 1        # … a polynomial's degree
    fit_get: str = "τ"         # … what it gives: a number of the fit ("τ"), its SE ("se:τ"), p ("p:τ"), "r2", "r"
    fit_x: str = ""            # … against: "" = time (ms), else another channel; with fit_y, a column
    fit_y: str = ""            # … "" = the channel's samples in each row; else a column's values, all rows at once

    def fits_columns(self) -> bool:
        """A Fit through the table's own columns (a point per row): one number for them all, and no window."""
        return self.kind == "measure" and self.key == "fit" and bool(self.fit_y)

    def fmt(self, v: float) -> str:
        if self.kind == "measure" and self.key == "spikes" and not self.places \
                and v is not None and np.isfinite(v) and float(v).is_integer():
            return str(int(v))                 # a count: 8, not 8.000 (a group's mean keeps its figures)
        return fmt(v, self.digits, self.places)

    def shown(self) -> str:
        return self.title or self.name

    def recipe(self) -> str:
        """The column as the fx bar writes it (parse_recipe reads it back)."""
        if self.kind == "measure":
            where = 'row' if self.over == 'row' else self.sel.label()
            if self.key in D.SPIKE_KEYS:
                who = "" if self.units is None else ", all units" if self.units == [-1] else \
                    f", unit {', '.join(str(u + 1) for u in self.units)}"
                return f"{self.key}({where}{who})"
            if self.key == "when":
                return f"when({self.channel}, {where}, value={self.expr})"
            if self.key == "fit":
                deg = f", degree={self.fit_degree}" if self.fit == "poly" else ""
                against = f", x={self.fit_x}" if self.fit_x else ""
                what = f"y={self.fit_y}{against}" if self.fit_y else f"{self.channel}, {where}{against}"
                return f"fit({what}, model={self.fit}{deg}, gives={self.fit_get})"
            return f"{self.key}({self.channel}, {where})"
        if self.kind == "level":
            return f"level({self.sel.first or '?'})"
        if self.kind == "duration":
            return f"duration({self.sel.label()})"
        if self.kind == "info":
            return f"info({self.key})"
        if self.kind == "formula":
            return "= " + self.expr
        return "python: " + (self.expr.strip().splitlines() or [""])[-1]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["sel"] = self.sel.to_dict()
        return d

    @staticmethod
    def from_dict(d: dict) -> "Column":
        d = dict(d)
        d["sel"] = Selection.from_dict(d.get("sel"))
        if "title_auto" not in d:                 # saved before titles followed: a title given was yours
            d["title_auto"] = not d.get("title")
        if d.get("kind") == "measure" and d.get("key") == "tau":   # the fitted τ is gone: find when, value to give
            d["key"], d["expr"] = "when", ""
        if d.get("kind") == "measure" and d.get("key") == "value":   # Value is gone: at a moment, the mean
            d["key"] = "mean" if d["sel"].is_point() or d.get("over", "window") != "window" else "start"
        return Column(**{k: d[k] for k in Column.__dataclass_fields__ if k in d})


NAME_RE = re.compile(r"^[^\W\d]\w*$")
_SEL_RE = re.compile(r"^(?:(?P<a>\d*[A-Z]{1,2})(?:\s*[-–]\s*(?P<b>\d*[A-Z]{1,2}))?"
                     r"(?:\s*,\s*(?P<m>first|last)\s+(?P<ms>[\d.]+)\s*ms"
                     r"|\s*,\s*\+(?P<ra>[\d.]+)\s*to\s*\+(?P<rb>[\d.]+)\s*ms"
                     r"|\s*,\s*(?P<p0>[\d.]+)\s*[-–]\s*(?P<p1>[\d.]+)\s*°"
                     r"|\s*,\s*at\s+(?P<pat>[\d.]+)\s*°)?"
                     r"|(?P<t0>[\d.]+)\s*[-–]\s*(?P<t1>[\d.]+)\s*ms"
                     r"|at\s+(?P<at>[\d.]+)\s*ms)$")


def parse_selection(text: str) -> Selection:
    m = _SEL_RE.match(text.strip())
    if not m:
        raise ValueError(f"Can't read “{text}”: try B, B-D, B, last 50 ms, B, +5 to +25 ms, 100-200 ms or at 120 ms")
    if m["at"] is not None:
        return Selection.point(float(m["at"]) / 1000)
    if m["t0"] is not None:
        return Selection.time(float(m["t0"]) / 1000, float(m["t1"]) / 1000)
    s = Selection.seg(m["a"], m["b"])
    if m["m"]:
        s.mode, s.a_ms = m["m"], float(m["ms"])
    elif m["ra"]:
        s.mode, s.a_ms, s.b_ms = "range", float(m["ra"]), float(m["rb"])
    elif m["p0"]:
        s = Selection.phase(s.first, s.last, float(m["p0"]), float(m["p1"]))
    elif m["pat"]:
        s = Selection.phase(s.first, s.last, float(m["pat"]), float(m["pat"]))
    return s


# the fx bar's argument names, and other names students may reach for
_ARG = {"channel": "channel", "ch": "channel", "of": "channel",
        "window": "window", "over": "window", "where": "window", "in": "window", "segment": "window",
        "seg": "window", "part": "part", "units": "units", "unit": "units", "which": "which", "value": "value",
        "model": "model", "gives": "gives", "degree": "degree", "x": "x", "y": "y"}


def _args(body: str) -> tuple[list[str], dict[str, str]]:
    """Split "Vm, B, part=last 50 ms" into positional and named arguments. Commas inside
    quotes or brackets stay; quotes round a value come off."""
    parts, depth, cur, quote = [], 0, "", ""
    for ch in body:
        if quote:
            cur += ch
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote, cur = ch, cur + ch
        elif ch in "([":
            depth, cur = depth + 1, cur + ch
        elif ch in ")]":
            depth, cur = depth - 1, cur + ch
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    pos, named = [], {}
    for p in (x.strip() for x in parts):
        m = re.match(r"^(\w+)\s*=\s*(.*)$", p)
        if m and not re.match(r"^\d", m[1]):
            key = _ARG.get(m[1].lower())
            if key is None:
                raise ValueError(f"Unknown argument {m[1]}=: use channel=, window=, part=, units=, value=, "
                             "model=, degree=, gives=, x= or y=")
            if key in named:
                raise ValueError(f"{m[1]}= is given twice")
            named[key] = m[2].strip().strip("\"'")
        else:
            if named:
                raise ValueError("Positional arguments go before named ones: mean(Vm, B, part=last 50 ms)")
            pos.append(p.strip("\"'"))
    return pos, named


def _bind(fn: str, pos: list[str], named: dict[str, str], order: tuple[str, ...]) -> dict[str, str]:
    """Positional arguments in `order`, then the named ones; each given once."""
    if len(pos) > len(order):
        raise ValueError(f"{fn} takes at most {len(order)} arguments ({', '.join(order)})")
    got = dict(zip(order, pos))
    for k, v in named.items():
        if k not in order:
            raise ValueError(f"{fn} has no {k}=; it takes {', '.join(order)}")
        if k in got:
            raise ValueError(f"{k} is given twice (by place and by name)")
        got[k] = v
    return got


def _where(out: Column, window: str, part: str | None) -> None:
    if window == "row":
        if part:
            raise ValueError("part= needs segments: mean(Vm, B, part=last 50 ms)")
        out.over = "row"
        return
    out.over, out.sel = "window", parse_selection(window + (f", {part}" if part else ""))


def _units(text: str | None) -> list | None:
    if not text or text in ("ticked", "shown"):
        return None
    if text.startswith("all"):
        return [-1]
    got = [int(x) - 1 for x in re.findall(r"\d+", text)]
    if not got:
        raise ValueError(f"Can't read units “{text}”: try units=2, units=all or units=ticked")
    return got


def parse_recipe(text: str, c: Column, channels: list[str]) -> Column:
    """The fx bar's text as a column (a copy of c, changed). Raises ValueError, saying why.
    Arguments go by place or by name, as in Python:
    mean(Vm, B, last 50 ms) = mean(channel=Vm, window=B, part=last 50 ms) = mean(Vm, window=B-D)."""
    out = Column.from_dict(c.to_dict())
    t = text.strip()
    if t.startswith("python:"):
        return out                                 # Python is edited in its own box
    m = re.match(r"^(\w+)\s*\((.*)\)$", t)
    if m is None or t.startswith("="):            # = …: a formula of the columns, mean(dV) included
        out.kind, out.expr = "formula", t.lstrip("=").strip()
        return out
    fn = "duration" if m[1] == "length" else m[1]         # (a segment's duration was once written length(B))
    if fn in D.MEASUREMENTS or fn in ("level", "duration", "info"):
        pos, named = _args(m[2])
        if fn in FUNCS and len(pos) == 1 and not named and pos[0] not in channels:
            out.kind, out.expr = "formula", t     # mean(dV): the column's mean, not a measurement
            return out
        # an old-style part after the window, written without part= ("B, last 50 ms")
        if len(pos) >= 2 and re.match(r"^(first|last)\s|^\+|^(at\s+)?[\d.]+\s*([-–]\s*[\d.]+\s*)?°", pos[-1]) \
                and "part" not in named:
            named["part"] = pos.pop()
    if fn in D.SPIKE_KEYS:                         # spikes(B), rate(row, units=2): from the spike sorter
        if pos and pos[0] in channels:
            pos = pos[1:]                          # the channel is the spike sorter's anyway
        named.pop("channel", None)
        if pos and re.match(r"^(units?\b|all units)", pos[-1]):
            named.setdefault("units", re.sub(r"^units?\s*", "", pos.pop()))
        got = _bind(fn, pos, named, ("window", "part", "units"))
        if "window" not in got:
            raise ValueError(f"{fn} needs where: {fn}(B), {fn}(row) or {fn}(window=B-D)")
        out.kind, out.key, out.units = "measure", fn, _units(got.get("units"))
        _where(out, got["window"], got.get("part"))
        return out
    if fn in D.MEASUREMENTS:
        got = _bind(fn, pos, named, ("channel", "window", "value") if fn == "when" else
                    ("channel", "window", "model", "gives", "degree", "part", "x", "y") if fn == "fit" else ("channel", "window", "part"))
        columns = fn == "fit" and bool(got.get("y"))   # fit(y=dV, x=I_B): through the table's columns
        if columns and not got.get("x"):
            raise ValueError("A fit through columns needs both: fit(y=dV, x=I_B, model=line, gives=slope)")
        if columns and ("channel" in got or "window" in got or "part" in got):
            raise ValueError("A fit through columns takes no channel or window: fit(y=dV, x=I_B)")
        if not columns and ("channel" not in got or "window" not in got):
            ex = channels[0] if channels else "Vm"
            raise ValueError(f"{fn} needs a channel and where: {fn}({ex}, B) or {fn}(channel={ex}, window=B)")
        x = "" if got.get("x", "").lower() == "time" and "time" not in channels else got.get("x", "")
        for ch in () if columns else (got["channel"], x) if x else (got["channel"],):
            if ch not in channels:
                raise ValueError(f"No channel called {ch}; the channels are {', '.join(channels)}")
        out.kind, out.key, out.channel = "measure", fn, got.get("channel", out.channel)
        if fn == "when":
            out.expr = got.get("value", "").strip()
        if fn == "fit":
            model = got.get("model", out.fit).strip()
            if model not in fitting.MODELS:
                raise ValueError(f"fit's model is one of {', '.join(fitting.MODELS)}")
            try:
                degree = int(got.get("degree", out.fit_degree))
            except ValueError:
                raise ValueError("fit's degree is a whole number: degree=2") from None
            gives = got.get("gives", out.fit_get).strip()
            if gives not in D.fit_gives(model, degree):
                raise ValueError(f"fit({model}) gives one of {', '.join(D.fit_gives(model, degree))}")
            out.fit, out.fit_degree, out.fit_get = model, degree, gives
            out.fit_x, out.fit_y = x, got.get("y", "")
            if columns:
                return out
        _where(out, got["window"], got.get("part"))
        return out
    if fn == "level":
        got = _bind(fn, pos, named, ("window",))
        if "window" not in got:
            raise ValueError("level needs a segment: level(B) or level(window=B)")
        out.kind, out.sel = "level", Selection.seg(got["window"])
        return out
    if fn == "duration":
        got = _bind(fn, pos, named, ("window", "part"))
        if "window" not in got:
            raise ValueError("duration needs where: duration(B) or duration(window=B, part=first 20 ms)")
        out.kind = "duration"
        out.sel = parse_selection(got["window"] + (f", {got['part']}" if got.get("part") else ""))
        return out
    if fn == "info":
        got = _bind(fn, pos, named, ("which",))
        if got.get("which") not in INFO:
            raise ValueError(f"info takes one of {', '.join(INFO)}")
        out.kind, out.key = "info", got["which"]
        return out
    out.kind, out.expr = "formula", t.lstrip("=").strip()
    return out


def check_name(name: str, taken: list[str]) -> str:
    if not NAME_RE.match(name or ""):
        return "Formula names start with a letter and have only letters, digits and _ (I_B, dV, R2)."
    if keyword.iskeyword(name) or name in FUNCS or name in D.MEASUREMENTS or \
            name in ("row", "col", "trace", "seg", "time", "np", "level", "length", "duration", "info", "prev"):
        return f"“{name}” is taken by NEWT; try another."
    if name in taken:
        return f"There's already a column called {name}."
    return ""


def free_name(base: str, taken: list[str]) -> str:
    base = re.sub(r"\W", "_", base) or "c"
    if not NAME_RE.match(base):
        base = "c" + base
    if base not in taken and not check_name(base, []):
        return base
    k = 2
    while f"{base}{k}" in taken:
        k += 1
    return f"{base}{k}"


WORDS = {"value": "", "mean": "Mean", "max": "Max", "min": "Min", "p2p": "Peak-to-Peak", "amp": "Peak Amplitude of",
         "start": "Starting", "end": "Ending", "sd": "SD of", "rms": "RMS", "area": "Sum of",
         "absarea": "Absolute Sum of", "slope": "Slope of", "rise": "Max Rise of", "fall": "Max Fall of",
         "tmax": "Time of Max", "tmin": "Time of Min", "freq": "Dominant Frequency of"}


def quantity(channel: str, unit: str) -> str:
    """What a channel records, in words, from its unit: Voltage, Current, else its name."""
    u = (unit or "").strip()
    if u.endswith("V") and len(u) <= 2:
        return "Voltage"
    if u.endswith("A") and len(u) <= 2:
        return "Current"
    return channel


def auto_title(c: Column, unit: str) -> str:
    """A plain-words name for what a column measures: Mean Voltage, Total Spikes, Stimulus Level.
    `unit` is the unit of its channel. Formulas and Python keep their formula name."""
    if c.kind == "measure":
        if c.key == "spikes":
            return "Total Spikes"
        if c.key == "rate":
            return "Spike Rate"
        if c.key == "when":
            return f"Time to {c.expr}" if c.expr else "Time to Value"
        q = quantity(c.channel, unit)
        if c.deriv:                                       # Max dV/dt, Mean d²V/dt²
            sym = (q[0] if q in ("Voltage", "Current") else "y").replace("C", "I")
            q = f"d{sym}/dt" if c.deriv == 1 else f"d²{sym}/dt²"
        if c.key in ("value", "mean") and c.over == "window" and c.sel.is_point():
            return f"{q} {c.sel.label()}"             # a moment's mean is its value: V at 5 ms
        if c.key == "value":
            return q
        if c.key == "fit":
            if c.fit_y or c.fit_x:                        # two variables: both named
                q = f"{c.fit_y or c.channel} against {c.fit_x or '…'}"
            return f"{D.fit_gives(c.fit, c.fit_degree).get(c.fit_get, c.fit_get)} of {q} " \
                   f"({fitting.MODELS.get(c.fit, c.fit).lower()} fit)"
        return f"{WORDS.get(c.key, D.MEASUREMENTS[c.key][0])} {q}".strip()
    if c.kind == "level":
        return "Stimulus Level"
    if c.kind == "duration":
        return "Segment Duration"
    if c.kind == "info":
        return {"trial": "Trial", "group": "Group", "n_in_group": "Trial in Group",
                "start": "Row Start"}.get(c.key, c.key)
    return ""


def html_name(name: str) -> str:
    """A name with what follows its first _ as a true subscript: I_B → I<sub>B</sub>."""
    base, _, sub = name.partition("_")
    return f"{base}<sub>{sub}</sub>" if sub else base


def rename_in(expr: str, old: str, new: str) -> str:
    """A formula (or Python) with the name `old` written `new`."""
    return re.sub(rf"(?<![\w.]){re.escape(old)}(?!\w)", new, expr)


def retitle(columns: list[Column], src: "Source") -> None:
    """Columns not named by hand take a name from what they measure; two the same get
    where they measure added (Mean Voltage (B))."""
    used: dict[str, int] = {}
    for c in columns:
        if not c.title_auto:
            continue
        ch = src.spike_channel() if c.kind == "measure" and c.key in D.SPIKE_KEYS else c.channel
        t = auto_title(c, src.unit(ch) if ch else "")
        if t and c.kind in ("measure", "duration", "level") and not (c.kind == "measure" and c.over == "row") \
                and not c.sel.is_point() and not c.fits_columns():
            same = [o for o in columns if o is not c and o.title_auto and o.kind == c.kind
                    and auto_title(o, src.unit(o.channel) if o.channel else "") == t]
            if same:
                t += f" ({c.sel.label()})"
        if t and t in used:                   # (none at all, a Formula's: it shows its Variable name)
            used[t] += 1
            t += f" {used[t]}"
        else:
            used[t] = 1
        c.title = t


MEASURE_DIGITS = 2                # a new measurement shows this many significant figures


def new_column(kind: str, key: str, taken: list[str], sel: Selection, over: str, channel: str = "",
               unit: str = "", spike_channel: str = "", stim_unit: str = "") -> Column:
    """A column added from the + Column menu, named for what it measures (V, n, I_B, t_B…).
    sel: where it measures; channel and unit: the response channel's."""
    if kind == "measure":
        key = key or "mean"
        spiky = key in D.SPIKE_KEYS
        base = ("rate" if key == "rate" else "n") if spiky else "t" if key == "when" else "tau" if key == "fit" else \
            ("V" if unit in ("V", "mV") else "y")
        return Column(free_name(base, taken), "measure", key, spike_channel if spiky else channel, sel, over=over,
                      digits=MEASURE_DIGITS)
    if kind == "level":
        base = "I" if stim_unit.endswith("A") else "L"
        return Column(free_name(f"{base}_{sel.first or 'A'}", taken), "level", sel=Selection.seg(sel.first or "A"))
    if kind == "duration":
        return Column(free_name(f"t_{sel.first or 'x'}", taken), "duration", sel=sel)
    if kind == "info":
        key = key or "trial"
        return Column(free_name({"start": "t_start", "resistor": "R_board", "capacitor": "C_board"}.get(key, key), taken),
                      "info", key)
    if kind == "python":
        return Column(free_name("p", taken), "python")
    return Column(free_name("f", taken), "formula")


def quick_column(key: str, channel: str, unit: str, q: Selection, taken: list[str]) -> Column:
    """A column of one of the quick values (a measurement of what was clicked or dragged on
    the preview), measured over the same place in every trial."""
    base = {"spikes": "n", "slope": "slope", "area": "area", "p2p": "pp"}.get(key, "V" if unit in ("V", "mV") else "y")
    where = (q.first if q.first == q.last else f"{q.first}{q.last}") if not q.is_time() else ""
    name = free_name(f"{base}_{where}" if where else base, taken)
    return Column(name, "measure", key, channel, Selection.from_dict(q.to_dict()), over="window", digits=MEASURE_DIGITS)


def window_to_segment(c: Column, letter: str, extend: bool, segs: list) -> None:
    """Column c measures over segment `letter` (extend: from its first segment to it, B–D), all
    of it, as highlighted (a phase picked in phase view stays); a point's value becomes the mean."""
    if c.kind == "level":
        c.sel = Selection.seg(letter)
    elif extend and not c.sel.is_time():
        order = [x[0] for x in segs]
        a, b = c.sel.first, letter
        if a in order and b in order and order.index(b) < order.index(a):
            a, b = b, a                       # B–D, however you clicked them
        c.sel = Selection(a, b)
    else:
        old = c.sel
        c.sel = Selection(letter, letter, "phase" if old.is_phase() else "all", old.a_ms, old.b_ms,
                          ph0=old.ph0, ph1=old.ph1)
        if c.sel.is_phase() and not cycles(c.sel, segs):
            c.sel.mode = "all"                # this segment doesn't repeat: all of it
    if c.sel.first != c.sel.last and c.sel.mode == "range":
        c.sel.mode = "all"
    if c.kind == "measure":
        c.over = "window"
        if c.key == "value":                  # a point's value, now over a stretch: its mean
            c.key = "mean"


def window_to_point(c: Column, t: float) -> bool:
    """A measurement column becomes the value at moment t (s) in every trial. False: c isn't one."""
    if c.kind != "measure":
        return False
    c.sel, c.over = Selection.point(t), "window"
    if c.key in D.SPIKE_KEYS or c.key not in ("mean", "start", "end"):
        c.key = "mean"                        # over one moment: its value
    return True


def window_to_time(c: Column, t0: float, t1: float) -> bool:
    """Column c measures over t0 to t1 (s). False: it can't (a level, or no stretch)."""
    if c.kind == "level" or t1 - t0 <= 1e-4:
        return False
    c.sel = Selection.time(t0, t1)
    if c.kind == "measure":
        c.over = "window"
        if c.key == "value":
            c.key = "mean"
    return True


# ------------------------------------------------------------------------------- the trials
class Source:
    """What the table reads from the trials (padpage.PageSource; tests give a fake)."""

    def trials(self) -> list[int]: ...
    def trace(self, i: int, channel: str) -> tuple[np.ndarray, float] | None: ...      # (y, fs)
    def unit(self, channel: str) -> str: ...
    def segments(self, i: int) -> list[tuple[str, float, float, dict]]: ...            # (letter, t0, t1, part)
    def spikes(self, i: int, units: list | None = None) -> np.ndarray | None: ...   # s; None: none found yet
    def spike_channel(self) -> str: ...
    def group(self, i: int) -> tuple[str, int]: ...
    def stim_units(self) -> tuple[str, float]: ...
    def duration(self, i: int) -> float: ...


def sent_segments(stimuli: list[dict] | None,
                  onsets: list[float | None] | None = None) -> list[tuple[str, float, float, dict]]:
    """The segments of every stimulus sent in a trial: [(name, start, end, part)], s from the
    trial's start. A Simple Stimulus (or any older shape) is the Complex Stimulus it makes:
    a baseline for its delay, then its shape. The first stimulus's segments are A, B, …; when
    more were sent (Repeat, Complex Stimulus), the second's are 2A, 2B, …, the third's 3A … `onsets`:
    where each one really started (s), lined up with the recording, None to go by its note.
    [] when nothing was sent."""
    out, n_sent = [], 0
    for k, sent in enumerate(stimuli or ()):
        st = sent.get("settings")
        if not st:
            continue
        try:
            s = stimmod.to_segments(stimmod.Stimulus.from_dict(st))
            rate = float(sent["rate"])
        except (ValueError, KeyError, TypeError):
            continue
        n_sent += 1
        prefix = "" if n_sent == 1 else str(n_sent)
        onset = onsets[k] if onsets is not None and k < len(onsets) else None
        start = float(sent.get("t", 0.0)) if onset is None else onset
        t0, at = s.delay_ms, stimmod.samples(s.delay_ms, rate)
        for j, p in enumerate(s.parts):
            try:
                n = len(stimmod._part_wave(p, rate, t0))
            except (ValueError, OSError):
                n = stimmod.span(t0, stimmod._part_ms(p), rate)
            out.append((prefix + stimmod.letter(j), start + at / rate, start + (at + n) / rate, p))
            at += n
            t0 += n * 1000.0 / rate if p.get("kind") == "file" else stimmod._part_ms(p)
    return out


def timing(stimuli: list[dict] | None, onsets: list[float | None] | None = None) -> tuple[str, object]:
    """How well a trial's segment times (sent_segments) are known, from how each stimulus's
    time was found (its note's "timed", see Recorder.add_stimulus): ("", None) exact, each
    found on the stimulus channel (onsets) or noted exactly, or nothing sent; ("matched",
    channel) lined up on another channel's response; ("sent", within s or None) only when it
    was sent, as is a note from before notes said how. The worst of them."""
    worst: tuple[str, object] = ("", None)
    for k, sent in enumerate(stimuli or ()):
        if not sent.get("settings") or (onsets is not None and k < len(onsets) and onsets[k] is not None):
            continue
        how = sent.get("timed", "sent")
        if how == "matched" and not worst[0]:
            worst = ("matched", str(sent.get("on", "")))
        elif how not in ("exact", "matched"):
            try:
                within = float(sent["within"])
            except (KeyError, TypeError, ValueError):
                within = None
            if worst[0] != "sent" or (within is not None and (worst[1] is None or within > worst[1])):
                worst = ("sent", within)
    return worst


def timing_notice(stimuli: list[dict] | None, onsets: list[float | None] | None = None, picked: str = "") -> str:
    """What the DataPad says under a trial whose segment times are only close (rich text; ""
    when they're exact). `picked`: the stimulus channel picked, "" for none."""
    how, more = timing(stimuli, onsets)
    if not how:
        return ""
    n = sum(1 for s in stimuli or () if s.get("settings"))
    which = "the stimulus" if n == 1 else "each stimulus"
    if how == "matched":
        text = (f"<b>Segment times are matched to {more or 'another channel'}’s response:</b> "
                f"{which} can sit a few ms late.")
    else:
        ms = None if more is None else max(1, round(float(more) * 1000))
        text = (f"<b>Segment times are from when {which} was sent:</b> "
                + (f"good to about {ms} ms." if ms else "they can be tens of ms off."))
    return text + (f" The stimulus wasn’t found on {picked}." if picked else
                   " For exact times, record the stimulus on a channel and pick it as the Stimulus channel.")


def sent_trace(stimuli: list[dict] | None, onsets: list[float | None] | None, n: int, fs: float,
               per_volt: float = 1.0) -> np.ndarray | None:
    """What was sent during a trial, as a channel of its own (SENT): n samples at fs, in the
    stimulus's units (per_volt of them a volt at the output), 0 where nothing was being sent.
    Each stimulus starts where its segments do: where it was found (onsets), else at its note.
    None when the trial saved no stimulus that can be made again."""
    y, some = np.zeros(max(0, int(n))), False
    for k, sent in enumerate(stimuli or ()):
        try:
            rate = float(sent["rate"])
            wave = np.asarray(stimmod.Stimulus.from_dict(sent["settings"]).waveform(rate), float)
        except (ValueError, KeyError, TypeError, OSError):
            continue
        some = True
        onset = onsets[k] if onsets is not None and k < len(onsets) else None
        a = int(round((float(sent.get("t", 0.0)) if onset is None else onset) * fs))
        lo, hi = max(0, a), min(len(y), a + int(round(len(wave) * fs / rate)))
        if hi > lo and len(wave):
            at = np.minimum(((np.arange(lo, hi) - a) * (rate / fs)).astype(int), len(wave) - 1)
            y[lo:hi] += wave[at] * per_volt
    return y if some else None


def found_segments(y, fs: float, min_ms: float = 1.0) -> list[tuple[str, float, float, dict]]:
    """Segments read off a stimulus channel, for a trial that didn't save what it sent (one
    imported from LabChart, say): its steps (_found_steps), or, when it never jumps, the
    stretches where it repeats, a sine say (_found_cycles): [(A, start, end, part), (B, …)…]
    in s, as sent_segments. [] if it does neither."""
    y = np.nan_to_num(np.asarray(y, float))
    return _found_steps(y, fs, min_ms) or _found_cycles(y, fs)


def _found_cycles(y: np.ndarray, fs: float) -> list[tuple[str, float, float, dict]]:
    """Each stretch of a stimulus channel that repeats (a recorded sine or triangle), as a
    segment of whole cycles: it starts where a cycle does (rising through the middle level,
    analysis.cycle_bounds) and its part says how often it repeats ("freq", from the cycles'
    mean length), so Each cycle rows and Phase windows work as on a sine that was sent. A whole
    period before the first cycle found or after the last, swinging as far both ways, is a
    cycle too: the first and last of a burst that starts and ends at the middle."""
    cb = A.cycle_bounds(y)
    if not len(cb):
        return []
    lo, hi = np.nanpercentile(y, [2, 98])                   # as cycle_bounds: how far a cycle swings
    mid, swing = (hi + lo) / 2, (hi - lo) / 4

    def cycle(a: float, b: float) -> bool:
        if a < -1 or b > y.size:                            # all of it recorded (to a sample: edges fall between two)
            return False
        part = y[max(0, int(np.ceil(a))):int(np.floor(b)) + 1]
        return bool(part.size and part.max() > mid + swing and part.min() < mid - swing)

    out = []
    breaks = np.flatnonzero(cb[1:, 0] != cb[:-1, 1]) + 1    # cycles in a row share their edge
    for run in np.split(cb, breaks):
        a, b, n = float(run[0, 0]), float(run[-1, 1]), len(run)
        period = (b - a) / n
        while cycle(a - period, a):
            a, n = a - period, n + 1
        while cycle(b, b + period):
            b, n = b + period, n + 1
        a, b = max(a, 0.0), min(b, y.size - 1.0)
        part = {"kind": "cycles", "freq": fs * n / (b - a), "dur": (b - a) / fs * 1000, "found": True}
        out.append((stimmod.letter(len(out)), a / fs, b / fs, part))
    return out


def _found_steps(y: np.ndarray, fs: float, min_ms: float = 1.0) -> list[tuple[str, float, float, dict]]:
    """The trace cut wherever it jumps (by more than a third of its biggest swing from rest),
    each stretch a base where it sits at rest, else a step at its level. Jumps within min_ms
    are one edge; neighbours at the same level are one segment. [] if it never jumps."""
    rest = SM.rest_level(y)
    if rest is None or y.size < 3:
        return []
    swing = float(np.max(np.abs(y - rest)))
    if not swing > 0:
        return []
    jumps = np.flatnonzero(np.abs(np.diff(y)) > swing / 3) + 1
    near = max(1, int(round(min_ms / 1000 * fs)))
    cuts: list[int] = []
    for j in jumps:                                     # an edge over a few samples: one cut, where it ends
        if cuts and j - cuts[-1] <= near:
            cuts[-1] = int(j)
        else:
            cuts.append(int(j))
    if not cuts:
        return []
    edges = [0] + cuts + [y.size]
    stretches = []                                      # (start, end, level), same-level neighbours joined
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        level = float(np.median(y[a:b]))
        if stretches and abs(level - stretches[-1][2]) < 0.05 * swing:
            a0, _, _ = stretches[-1]
            stretches[-1] = (a0, b, float(np.median(y[a0:b])))
        else:
            stretches.append((a, b, level))
    if len(stretches) < 2:
        return []
    out = []
    for k, (a, b, level) in enumerate(stretches):
        at_rest = abs(level - rest) < 0.05 * swing
        part = {"kind": "base" if at_rest else "step", "level": 0.0 if at_rest else round(level, 6),
                "dur": (b - a) / fs * 1000, "found": True}
        out.append((stimmod.letter(k), a / fs, b / fs, part))
    return out


def send_onsets(stimuli: list[dict] | None, y, fs: float) -> list[float | None]:
    """Where each stimulus sent during a trial really started (s), found on the stimulus
    channel y: its note can be up to analysis.SEARCH_S off. None for one not found there, or
    for all of them with no stimulus channel (y None: their notes are used)."""
    stimuli = stimuli or []
    if y is None:
        return [None] * len(stimuli)
    notes = [float(s.get("t", 0.0)) for s in stimuli]
    out = []
    for k, s in enumerate(stimuli):
        try:
            stimulus = stimmod.Stimulus.from_dict(s["settings"])
            sent = A.Sent(notes[k], stimulus.waveform(s["rate"]), s["rate"])
        except (ValueError, KeyError, TypeError, OSError):
            out.append(None)
            continue
        out.append(A.sent_onset(np.asarray(y, float), fs, sent, notes[k + 1] if k + 1 < len(notes) else None))
    return out


def trial_segments(stimuli: list[dict] | None, onsets, y, fs: float) -> list[tuple[str, float, float, dict]]:
    """A trial's segments: those of the stimuli it saved it sent (sent_segments), else, with
    none saved, read off its stimulus channel y (found_segments; None: no channel)."""
    got = sent_segments(stimuli, onsets)
    if got or y is None:
        return got
    return found_segments(y, fs)


_SENT_KEY = re.compile(r"^(\d+)([A-Z]+)$")


def send_of(name: str) -> tuple[int, str]:
    """(which stimulus sent, the segment's letter) a segment's name stands for: B is the first
    stimulus's B, 3B the third's."""
    m = _SENT_KEY.match(name)
    return (int(m[1]), m[2]) if m else (1, name)


def send_at(segs: list, t: float | None) -> int:
    """Which stimulus sent a row starting at t (s) belongs to: the last one started by then
    (the first, for a whole trial)."""
    out = 1
    if t is None:
        return out
    for name, t0, _t1, _p in segs:
        n = send_of(name)[0]
        if n > out and t0 <= t + 1e-9:
            out = n
    return out


def scoped(segs: list, send: int) -> list:
    """The segments as a row of stimulus `send` sees them: a plain letter (B) is that
    stimulus's own segment, a numbered one (3B) the one it names."""
    if send <= 1:
        return segs
    own = [(send_of(s[0])[1], *s[1:]) for s in segs if send_of(s[0])[0] == send]
    return own + [s for s in segs if send_of(s[0])[0] != 1]


def row_segments(segs: list, r: "Row") -> list:
    """The segments as row r sees them (see scoped)."""
    return scoped(segs, send_at(segs, r.t0))


@dataclass(frozen=True)
class Row:
    trial: int
    t0: float | None = None          # the row's stretch, s; None: the whole trial
    t1: float | None = None
    label: str = ""                  # B, B·3 (the third pulse), …

    def key(self) -> tuple:
        return (self.trial, self.t0, self.t1, self.label)


def pulses(letter: str, t0: float, t1: float, part: dict) -> list[Row]:
    """The pulses of a pulse (or train) segment, each from its start to the next one's."""
    if part.get("kind") != "pulse":
        return []
    n = max(1, int(part.get("count", 1)))
    every = float(part.get("interval", 0.0)) / 1000 if n > 1 else (t1 - t0)
    out = []
    for k in range(n):
        a = t0 + k * every
        b = min(t1, a + every) if k < n - 1 else t1
        if b > a:
            out.append(Row(-1, a, b, f"{letter}·{k + 1}" if n > 1 else letter))
    return out


class Trace(np.ndarray):
    """A stretch of a channel in a Python column: the samples, with .t (ms) and .fs."""

    def __new__(cls, y, t, fs):
        obj = np.asarray(y, float).view(cls)
        obj.t, obj.fs = np.asarray(t, float), fs
        return obj

    def __array_finalize__(self, obj):
        self.t = getattr(obj, "t", None)
        self.fs = getattr(obj, "fs", None)


def prev_in_trial(x, rows: list[Row]) -> np.ndarray:
    """A formula's prev(x): each row's value of x on the row above, when that row is the same
    trial; NaN on a trial's first row, so an interval never runs from one trial into the next."""
    x = np.broadcast_to(np.asarray(x, float), (len(rows),))
    out = np.full(len(rows), np.nan)
    if len(rows) > 1:
        trial = np.fromiter((r.trial for r in rows), int, len(rows))
        same = trial[1:] == trial[:-1]
        out[1:][same] = x[:-1][same]
    return out


def fit_exp(y, t=None) -> SimpleNamespace:
    """An exponential through a Trace (or y against t, ms): .tau (ms), .A, .C, .r2."""
    t = getattr(y, "t", None) if t is None else t
    if t is None:
        raise ValueError("fit_exp needs times: give it a trace, or y and t")
    y, t = np.asarray(y, float), np.asarray(t, float)
    f = fitting.fit("exp", t - t[0], y)
    A, tau, C = f.params
    return SimpleNamespace(A=float(A), tau=float(tau), C=float(C), r2=f.r2)


def fit_line(x, y) -> SimpleNamespace:
    f = fitting.fit("poly", np.asarray(x, float), np.asarray(y, float), 1)
    return SimpleNamespace(intercept=float(f.params[0]), slope=float(f.params[1]), r2=f.r2)


# ------------------------------------------------------------------------------- the table
class Table:
    """The worked-out table: rows, and each column's values, unit and error."""

    def __init__(self, rows: list[Row]):
        self.rows = rows
        self.values: dict[str, np.ndarray] = {}
        self.text: dict[str, list[str]] = {}
        self.units: dict[str, str] = {}
        self.errors: dict[str, str] = {}
        self.windows: dict[str, list] = {}      # measure columns: the stretch each row measured
        self.skipped: list[bool] = [False] * len(rows)   # rows of unticked trials: listed, not measured

    def column(self, name: str) -> np.ndarray:
        return self.values.get(name, np.full(len(self.rows), np.nan))

    def trials(self) -> list[int]:
        return [r.trial for r in self.rows]

    def without(self, trials: set[int]) -> "Table":
        """The table without the rows of these trials (the unticked ones)."""
        return self.take([k for k, r in enumerate(self.rows) if r.trial not in trials])

    def take(self, keep: list[int]) -> "Table":
        """These rows, in this order (the unticked left out, or the rows sorted): the same
        values, just fewer or in another order."""
        out = Table([self.rows[k] for k in keep])
        idx = np.asarray(keep, dtype=int)
        out.values = {n: v[idx] for n, v in self.values.items()}
        out.text = {n: [v[k] for k in keep] for n, v in self.text.items()}
        out.units = dict(self.units)
        out.errors = dict(self.errors)
        out.windows = {n: [v[k] for k in keep] for n, v in self.windows.items() if len(v) == len(self.rows)}
        out.skipped = [self.skipped[k] for k in keep] if len(self.skipped) == len(self.rows) else [False] * len(keep)
        return out


class _Traces:
    """A Source that reads each trial's trace once while a table is worked out: a table of
    spike or time-bin rows asked for the same trace for every cell, and reading it (the file's
    date checked, the samples copied) took a third of the time. Only the last few are kept."""

    def __init__(self, src: "Source"):
        self._src, self._kept = src, {}

    def trace(self, i: int, channel: str):
        key = (i, channel)
        if key not in self._kept:
            if len(self._kept) >= 4:
                self._kept.pop(next(iter(self._kept)))
            self._kept[key] = self._src.trace(i, channel)
        return self._kept[key]

    def __getattr__(self, name):
        return getattr(self._src, name)


class Pad:
    """The DataPad's rows, columns and how to work them out."""

    def __init__(self):
        self.columns: list[Column] = []
        self.rows_mode = "trial"
        self.rows_seg = ""                       # segment rows: one letter, or "" for every segment
        self.rows_bin = 0.0                      # time-bin rows: the bin's width, ms (0: not chosen yet)
        self.rows_span: list[float] | None = None    # time-bin rows over a dragged stretch (rows_seg SPAN): [t0, t1], s
        self.rows_note = ""                      # why the rows are missing or cut short (set by rows())
        self.manual: list[dict] = []             # by-hand rows: {"trial", "t0", "t1"}
        # How the table's rows show (the sentence over it). Every trial has a Series (the Record page's
        # Series name) and a Stimulus (its group in the Trials list); show: "trials" (a row each), "means" (a row
        # for each group: its center ± spread) or "both" (each group's trials, then its mean). by (GROUP_BY):
        # "group" (each Stimulus in each Series), "series" (a series' stimuli pooled) or ALL_ROWS (every row at once)
        self.combine: dict = {"show": "trials", "by": "group", "center": "mean", "spread": "sd"}
        self.version = 0                         # bumped when the recordings change (gain, fit, baseline)
        self.spike_version = 0                   # bumped when the spikes found, or the units ticked, change
        self.code_held = False                   # Python columns that came with a file wait for a yes (CODE_HELD)
        self._skip: set[int] = set()
        self._cache: dict[str, tuple] = {}
        # one measured cell: (version, trial, channel, measure, window) -> its value, so ticking a
        # trial, or putting the rows in another order, measures only what wasn't measured yet
        self._cells: dict[tuple, float] = {}

    def names(self) -> list[str]:
        return [c.name for c in self.columns]

    def get(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)

    def data_changed(self) -> None:
        self.version += 1
        self._cells.clear()

    def spikes_changed(self) -> None:
        """Only the spikes changed: the spike columns are counted again (and spike rows, being
        other rows, are measured); what was measured from the traces themselves is kept."""
        self.spike_version += 1

    def rename(self, c: Column, new: str) -> None:
        """Give column c the formula name `new`, in the formulas and Python that use it too."""
        old = c.name
        c.name = new
        for other in self.columns:
            if other.kind in ("formula", "python") or (other.kind == "measure" and other.key == "when"):
                other.expr = rename_in(other.expr, old, new)
                if other.kind != "python":           # a formula may have it as τ, its name being tau
                    for s in spellings(old) - {new, *self.names()}:
                        other.expr = rename_in(other.expr, s, new)
            if other.fits_columns():
                other.fit_x, other.fit_y = (new if n == old else n for n in (other.fit_x, other.fit_y))
        self._cache.pop(old, None)

    # -- the recipe -----------------------------------------------------------------------
    def state(self) -> dict:
        return {"columns": [c.to_dict() for c in self.columns], "rows": self.rows_mode,
                "rows_seg": self.rows_seg, "rows_bin": self.rows_bin, "rows_span": self.rows_span,
                "manual": list(self.manual), "combine": dict(self.combine)}

    def restore(self, state: dict | None) -> None:
        state = state or {}
        self.columns = []
        for d in state.get("columns", []):
            try:
                self.columns.append(Column.from_dict(d))
            except TypeError:
                continue
        self.rows_mode = state.get("rows", "trial") if state.get("rows") in ROWS else "trial"
        self.rows_seg = state.get("rows_seg", "")
        try:
            self.rows_bin = max(0.0, float(state.get("rows_bin") or 0.0))
        except (TypeError, ValueError):
            self.rows_bin = 0.0
        try:
            a, b = (float(v) for v in state.get("rows_span") or ())
            self.rows_span = [a, b] if b > a else None
        except (TypeError, ValueError):
            self.rows_span = None
        self.manual = list(state.get("manual", []))
        cb = state.get("combine") or {}
        by, show = cb.get("by"), cb.get("show")
        if show not in SHOWS:                    # (from before: by None was a row per trial, else combined)
            show = "trials" if by is None or by not in GROUP_BY else "means"
        self.combine = {"show": show, "by": by if by in GROUP_BY else "group",
                        "center": "median" if cb.get("center") == "median" else "mean",
                        "spread": cb.get("spread") if cb.get("spread") in SPREADS else "sd"}
        self._cache.clear()
        self._cells.clear()

    # -- rows ---------------------------------------------------------------------------
    def rows(self, src: Source) -> list[Row]:
        """The rows. A cycle is one period of a repeating segment, a time bin one width of the
        chosen segment (or the whole trial), whole ones only; a spike is a moment (t0 = t1)."""
        trials = list(src.trials())
        self.rows_note = ""
        if self.rows_mode == "manual":
            ok = set(trials)
            return [Row(int(m["trial"]), float(m["t0"]), float(m["t1"]), f"{k + 1}")
                    for k, m in enumerate(self.manual) if int(m["trial"]) in ok]
        if self.rows_mode == "trial":
            return [Row(i) for i in trials]
        mode, out = self.rows_mode, []
        width = self.rows_bin / 1000
        if mode == "bin" and not width > 0:
            self.rows_note = "Each time bin needs a width: type one (ms) beside Rows"
            return out
        seg = self.rows_seg if mode == "bin" or self.rows_seg != SPAN else ""      # (a stretch is the bins' alone)
        if seg == SPAN and not self.rows_span:
            self.rows_note = "Drag across the preview: the time bins cover that stretch of every trial"
            return out
        found = False                                # spike rows: has the spike sorter found any yet?
        for i in trials:
            spans = [s for s in src.segments(i) if not seg or send_of(s[0])[1] == seg]   # B: B of every stimulus sent
            if seg == SPAN:                                                       # the dragged stretch
                spans = [("", self.rows_span[0], min(self.rows_span[1], src.duration(i)), {})]
            elif mode in ("bin", "spike") and not seg:                            # the whole trial
                spans = [("", 0.0, float("inf") if mode == "spike" else src.duration(i), {})]
            st = src.spikes(i) if mode == "spike" else None
            found = found or st is not None
            st = np.sort(np.asarray(st, float)) if st is not None else None
            for letter, t0, t1, part in spans:
                tag, room = (f"{letter}·" if letter else ""), MAX_ROWS - len(out)
                if mode == "segment":
                    out.append(Row(i, t0, t1, letter))
                elif mode == "pulse":
                    out += [Row(i, r.t0, r.t1, r.label) for r in pulses(letter, t0, t1, part)]
                elif mode in ("cycle", "bin"):
                    step = cycle_period(part) if mode == "cycle" else width
                    n = int(np.floor((t1 - t0) / step + 1e-6)) if step else 0     # whole ones only
                    out += [Row(i, t0 + k * step, t0 + (k + 1) * step, f"{tag}{k + 1}")
                            for k in range(max(0, min(n, room)))]
                elif mode == "spike" and st is not None:
                    mine = st[(st >= t0) & (st < t1)][:max(0, room)]
                    out += [Row(i, float(t), float(t), f"{tag}{k + 1}") for k, t in enumerate(mine)]
            if mode in ("cycle", "bin", "spike") and len(out) >= MAX_ROWS:
                self.rows_note = (f"Only the first {MAX_ROWS:,} rows are shown: pick one segment"
                                  + (" or a wider bin" if mode == "bin" else ""))
                break
        if mode == "spike" and trials and not found:
            self.rows_note = "No spikes found yet: find them in the Spikes panel (the rail on the left)"
        elif mode == "cycle" and trials and not out:
            self.rows_note = "Nothing here repeats: Each cycle needs a sine, square, triangle or pulse train"
        return out

    # -- working it out ---------------------------------------------------------------------
    def compute(self, src: Source, skip: set[int] | None = None) -> Table:
        """The table. Rows of the trials in `skip` (unticked) are listed but not measured."""
        rows = self.rows(src)
        src = _Traces(src)
        tab = Table(rows)
        self._skip = skip = set(skip or ())
        tab.skipped = [r.trial in skip for r in rows]
        sig = json.dumps([r.key() for r in rows]) + f"|{self.version}|{sorted(skip)}"
        segs = {}
        for r in rows:
            if r.trial not in segs:
                segs[r.trial] = src.segments(r.trial)
        # where each stimulus was found on the stimulus channel moves its segments
        sig += json.dumps([[(s[0], round(s[1], 6), round(s[2], 6)) for s in segs[i]] for i in sorted(segs)])
        live = set()
        for c in self.columns:
            key = json.dumps(c.to_dict(), sort_keys=True) + sig
            if c.kind == "measure" and c.key in D.SPIKE_KEYS:
                key += f"|spikes {self.spike_version}"
            cached = self._cache.get(c.name)
            live.add(c.name)
            try:
                if c.kind in ("measure", "level", "duration", "info") and cached and cached[0] == key \
                        and c.key != "when" and not c.fits_columns():   # these can follow other columns: always worked out
                    _, values, text, unit, wins = cached
                    tab.values[c.name] = values
                    if text is not None:
                        tab.text[c.name] = text
                    tab.units[c.name] = unit
                    if wins is not None:
                        tab.windows[c.name] = wins
                else:
                    self._compute(c, src, tab, segs)
                    self._cache[c.name] = (key, tab.values[c.name], tab.text.get(c.name),
                                           tab.units.get(c.name, ""), tab.windows.get(c.name))
            except Exception as e:                  # a student's formula: the column says why
                tab.values[c.name] = np.full(len(rows), np.nan)
                tab.errors[c.name] = _why(e)
                self._cache.pop(c.name, None)
            if c.unit:
                tab.units[c.name] = c.unit
            tab.units.setdefault(c.name, "")
        for k in set(self._cache) - live:
            self._cache.pop(k)
        return tab

    def _window(self, c: Column, r: Row, segs: list) -> tuple[float, float] | None:
        if c.over == "row":
            return (r.t0, r.t1) if r.t0 is not None else (0.0, float("inf"))
        return c.sel.window({s[0]: (s[1], s[2]) for s in segs}, [s[0] for s in segs])

    def _compute(self, c: Column, src: Source, tab: Table, segs: dict) -> None:
        rows, out = tab.rows, np.full(len(tab.rows), np.nan)
        if c.fits_columns():
            out[:] = self._fit_columns(c, tab)
            if self._skip:
                out[[r.trial in self._skip for r in rows]] = np.nan
            tab.values[c.name] = out
            return
        if c.kind == "measure" and c.deriv and c.key not in D.SPIKE_KEYS:
            src = DerivSource(src, c.deriv, c.smooth_ms)     # the same measures, of the derivative
        if c.kind == "measure":
            wins = []
            spiky = c.key in D.SPIKE_KEYS
            channel = src.spike_channel() if spiky else c.channel
            found = False
            used = 0
            sts: dict = {}                           # each trial's spikes, asked for once
            vals = self._when_values(c, tab) if c.key == "when" else np.full(len(rows), np.nan)
            when = c.key == "when"
            fit = (c.fit, c.fit_degree, c.fit_get, c.fit_x) if c.key == "fit" else None
            for k, r in enumerate(rows):
                w = self._window(c, r, row_segments(segs[r.trial], r))
                wins.append(w)
                if r.trial in self._skip:
                    continue
                used += 1
                if spiky and r.trial not in sts:
                    sts[r.trial] = src.spikes(r.trial, c.units)
                st = sts.get(r.trial)
                found = found or st is not None
                v = float(vals[k]) if when and np.isfinite(vals[k]) else fit   # (NaN: never a cache hit)
                if c.over == "window" and c.sel.is_phase():
                    out[k] = measure_phase(src, r.trial, channel, c.key, c.sel, row_segments(segs[r.trial], r), st, v)
                elif st is not None:                 # (spikes can be found again: not kept)
                    out[k] = measure_window(src, r.trial, channel, c.key, w, st)
                else:
                    cell = (self.version, r.trial, channel, c.key, w, v, c.deriv, c.smooth_ms)
                    if cell not in self._cells:
                        if len(self._cells) > 500_000:
                            self._cells.clear()
                        self._cells[cell] = measure_window(src, r.trial, channel, c.key, w, st, v)
                    out[k] = self._cells[cell]
            if spiky and used and not found:
                raise ValueError("No spikes found yet: find them in the Spikes panel (the rail on the left)")
            missing = sum(w is None for w, r in zip(wins, rows) if r.trial not in self._skip)
            if used and missing == used:
                raise ValueError(_no_window(c))
            if used and not spiky and not np.isfinite(out).any() and not any(
                    src.trace(r.trial, channel) is not None for r in rows if r.trial not in self._skip):
                raise ValueError(f"These trials have no channel named {channel}. Pick the channel again in "
                                 "this column's ▾." if channel else "No channel is picked: pick one in this column's ▾.")
            if fit and c.fit_x and used and not any(
                    src.trace(r.trial, c.fit_x) is not None for r in rows if r.trial not in self._skip):
                raise ValueError(f"These trials have no channel named {c.fit_x}. Pick X again in this column's ▾.")
            if missing:
                tab.errors[c.name] = f"{missing} row(s) have no {c.sel.label()}: " + _no_window(c)
            tab.windows[c.name] = wins
            tab.units[c.name] = (D.fit_unit(c.fit, c.fit_degree, c.fit_get, src.unit(channel),
                                            src.unit(c.fit_x) if c.fit_x else "ms") if c.key == "fit"
                                 else deriv_unit(D.unit_of(c.key, src.unit(channel)), c)) if channel else ""
        elif c.kind in ("level", "duration"):
            units, per_v = src.stim_units()
            for k, r in enumerate(rows):
                if r.trial in self._skip:
                    continue
                sg = row_segments(segs[r.trial], r)
                order = [s[0] for s in sg]
                got = c.sel.letters(order) if c.kind == "level" else None
                if c.kind == "level":
                    if got:
                        part = next(s[3] for s in sg if s[0] == got[0])
                        out[k] = float(part.get("level", 0.0)) * per_v
                else:
                    w = c.sel.window({s[0]: (s[1], s[2]) for s in sg}, order)
                    out[k] = (w[1] - w[0]) * 1000 if w else np.nan
            tab.units[c.name] = units if c.kind == "level" else "ms"
        elif c.kind == "info":
            if c.key == "group":
                tab.text[c.name] = [src.group(r.trial)[0] for r in rows]
            for k, r in enumerate(rows):
                if r.trial in self._skip:
                    continue
                if c.key == "trial":
                    out[k] = r.trial + 1
                elif c.key == "n_in_group":
                    out[k] = src.group(r.trial)[1]
                elif c.key == "start":
                    out[k] = (r.t0 or 0.0) * 1000
                elif c.key in ("resistor", "capacitor"):
                    part = getattr(src, "board_value", lambda i, kind: np.nan)
                    out[k] = part(r.trial, c.key)
            tab.units[c.name] = INFO.get(c.key, ("", ""))[1]
        elif c.kind == "formula":
            env = dict(FUNCS)
            env["prev"] = lambda x: prev_in_trial(x, rows)
            env.update(tab.values)
            v = eval(formula_code(c.expr, c.name), {"__builtins__": {}, "nan": np.nan}, formula_names(env))
            out = np.broadcast_to(np.asarray(v, float), (len(rows),)).copy()
        elif c.kind == "python":
            if self.code_held:
                raise ValueError(CODE_HELD)
            out = self._python(c, src, tab, segs)
        if self._skip:                             # unticked trials aren't analyzed
            out[[r.trial in self._skip for r in rows]] = np.nan
        tab.values[c.name] = out

    def _fit_columns(self, c: Column, tab: Table) -> float:
        """One number of the curve through two columns' values, a point per row (unticked trials left out)."""
        for n in (c.fit_y, c.fit_x):
            if not n:
                raise ValueError("Pick X, the column to fit against, in this column's ▾")
            if n not in tab.values or n in tab.text:
                raise ValueError(f"No column of numbers called {n} to the left of this one: a fit uses the "
                                 "columns to its left")
        tab.units[c.name] = D.fit_unit(c.fit, c.fit_degree, c.fit_get, tab.units.get(c.fit_y, ""),
                                       tab.units.get(c.fit_x, ""))
        x, y = np.asarray(tab.values[c.fit_x], float), np.asarray(tab.values[c.fit_y], float)
        try:
            fitting.fit(c.fit, x, y, int(c.fit_degree))          # (why it can't be fitted, said on the column)
        except (RuntimeError, TypeError, np.linalg.LinAlgError):
            raise ValueError("This curve doesn't fit these points") from None
        return D.fit_value(x, y, c.fit, c.fit_degree, c.fit_get)

    def _when_values(self, c: Column, tab: Table) -> np.ndarray:
        """Time to reach value's value in each row: a number, or a formula of the columns to its left."""
        if not c.expr.strip():
            raise ValueError("Type in Formula the level the trace has to reach, in the channel's unit: a number, "
                             "or a formula using the columns to the left of this one")
        rows = tab.rows
        env = dict(FUNCS)
        env["prev"] = lambda x: prev_in_trial(x, rows)
        env.update(tab.values)
        v = eval(formula_code(c.expr, c.name), {"__builtins__": {}, "nan": np.nan}, formula_names(env))
        return np.broadcast_to(np.asarray(v, float), (len(rows),)).copy()

    def _python(self, c: Column, src: Source, tab: Table, segs: dict) -> np.ndarray:
        rows = tab.rows
        fn = _function(c)
        cols = dict(tab.values)
        if c.scope == "column":
            got = fn(SimpleNamespace(**cols), None, None, None, None, None)
            return np.broadcast_to(np.asarray(got, float), (len(rows),)).copy()
        out = np.full(len(rows), np.nan)
        errs = []
        live = 0
        for k, r in enumerate(rows):
            i = r.trial
            if i in self._skip:
                continue
            live += 1
            row = SimpleNamespace(**{n: float(v[k]) for n, v in cols.items()}, trial=i + 1,
                                  t0=(r.t0 or 0.0) * 1000, t1=(r.t1 * 1000 if r.t1 is not None else None))
            seen = row_segments(segs[i], r)
            order = [s[0] for s in seen]
            spans = {s[0]: (s[1], s[2]) for s in seen}

            def pick(sel, _r=r, _o=order, _s=spans):
                sel = sel.sel if isinstance(sel, _SegBuilder) else sel
                if sel is None:
                    return (_r.t0, _r.t1) if _r.t0 is not None else None
                return sel.window(_s, _o)

            def trace(channel: str, sel=None, _i=i, _pick=pick):
                got = src.trace(_i, channel)
                if got is None:
                    raise ValueError(f"trial {_i + 1} has no channel {channel}")
                y, fs = got
                t = np.arange(len(y)) / fs
                w = _pick(sel)
                if w is not None:
                    sl = D.window(t, w[0], w[1] - 0.5 / fs)
                    y, t = y[sl], t[sl]
                return Trace(np.array(y, float), t * 1000, fs)     # its own copy: a column may change it

            def spikes(sel=None, _i=i, _pick=pick):
                st = src.spikes(_i)
                st = np.array([]) if st is None else np.asarray(st, float)
                w = _pick(sel)
                if w is not None:
                    st = st[(st >= w[0]) & (st <= w[1])]
                return st * 1000

            try:
                out[k] = float(fn(row, trace, spikes, i + 1, None, None))
            except Exception as e:
                errs.append(f"row {k + 1}: {_why(e)}")
        if errs and len(errs) == live:
            raise RuntimeError(errs[0])
        if errs:
            tab.errors[c.name] = f"{len(errs)} row(s) failed. " + errs[0]
        return out


def cycle_period(part: dict) -> float | None:
    """How long one cycle of a segment lasts (s): a sine's, triangle's or square's 1/freq (and
    that of cycles found on the stimulus channel, _found_cycles), a pulse train's interval.
    None for segments that don't repeat."""
    kind = part.get("kind")
    if kind in ("sine", "triangle", "square", "cycles") and float(part.get("freq", 0) or 0) > 0:
        return 1.0 / float(part["freq"])
    if kind == "pulse" and int(part.get("count", 1)) > 1 and float(part.get("interval", 0) or 0) > 0:
        return float(part["interval"]) / 1000
    return None


def cycles(sel: Selection, segs: list) -> tuple[list[float], float] | None:
    """(the start of every whole cycle, the period) of the segment(s) `sel` names, or None."""
    order = [s[0] for s in segs]
    got = sel.letters(order)
    if not got:
        return None
    first = next(s for s in segs if s[0] == got[0])
    period = cycle_period(first[3])
    if period is None:
        return None
    a, b = first[1], next(s for s in segs if s[0] == got[-1])[2]
    n = int(np.floor((b - a) / period + 1e-6))
    return [a + k * period for k in range(n)], period


def measure_phase(src: Source, i: int, channel: str, key: str, sel: Selection, segs: list,
                  spike_times=None, value=None) -> float:
    """A measurement of the same part of every cycle (degrees ph0–ph1), averaged over the cycles.
    A time (of the maximum, of the minimum) is counted from its own cycle's start: averaged
    from the trial's start it would mean nothing."""
    got = cycles(sel, segs)
    if got is None:
        return float("nan")
    starts, period = got
    vals = []
    for s0 in starts:
        a, b = s0 + sel.ph0 / 360 * period, s0 + sel.ph1 / 360 * period
        v = measure_window(src, i, channel, key, (a, b), spike_times, value)
        vals.append(v - s0 * 1000 if key in D.TIME_KEYS else v)
    vals = np.asarray(vals, float)
    return float(np.nanmean(vals)) if np.isfinite(vals).any() else float("nan")


def measure_sel(src: Source, i: int, channel: str, key: str, sel: Selection, segs: list,
                spike_times=None, value=None) -> float:
    """A measurement over a selection in trial i: a window, a point or a phase of every cycle."""
    if sel.is_phase():
        return measure_phase(src, i, channel, key, sel, segs, spike_times, value)
    w = sel.window({s[0]: (s[1], s[2]) for s in segs}, [s[0] for s in segs])
    return measure_window(src, i, channel, key, w, spike_times, value)


def derivative(y: np.ndarray, fs: float, order: int, smooth_ms: float = 0.0) -> np.ndarray:
    """y's 1st or 2nd derivative, per ms (per ms²), after a moving average smoothing_ms long (0: none).
    Noise grows with each derivative: smoothing first keeps a spike's rise from drowning in it."""
    y = np.asarray(y, float)
    n = int(round(smooth_ms * fs / 1000))
    if n > 1 and len(y) > n:
        k = np.ones(n) / n
        pad = np.pad(y, (n // 2, n - 1 - n // 2), mode="reflect", reflect_type="odd")   # mirrored: the ends keep their slope
        y = np.convolve(pad, k, mode="valid")
    dt = 1000.0 / fs                                                    # ms per sample
    for _ in range(max(1, min(2, order))):
        y = np.gradient(y, dt) if len(y) > 1 else np.full_like(y, np.nan)
    return y


def deriv_unit(unit: str, c: Column) -> str:
    """A derivative column's unit: the trace's per ms (per ms²); a time stays in ms."""
    if not c.deriv or c.key in D.TIME_KEYS or not unit:
        return unit
    return f"{unit}/ms" if c.deriv == 1 else f"{unit}/ms²"


class DerivSource:
    """A Source whose traces are the 1st or 2nd derivative of the real one's (each worked out once
    per trial and channel); the rest as the real one."""

    def __init__(self, src, order: int, smooth_ms: float):
        self._src, self._order, self._smooth = src, order, smooth_ms
        self._made: dict = {}

    def __getattr__(self, name):
        return getattr(self._src, name)

    def trace(self, i: int, channel: str):
        key = (i, channel)
        if key not in self._made:
            got = self._src.trace(i, channel)
            self._made[key] = None if got is None else (derivative(got[0], got[1], self._order, self._smooth), got[1])
        return self._made[key]


def measure_window(src: Source, i: int, channel: str, key: str, w, spike_times=None, value=None) -> float:
    if w is None:
        return float("nan")
    got = src.trace(i, channel)
    if got is None:
        return float("nan")
    y, fs = got
    if w[1] == w[0]:                               # a point: the sample there
        k = int(round(w[0] * fs))
        return float(y[k]) if 0 <= k < len(y) and key not in D.SPIKE_KEYS and key != "when" else float("nan")
    n = len(y)
    if not n:
        return float("nan")
    # half-open: the next segment's first sample isn't in it. A sample a rounding error before
    # the start is in it (or a bin one sample wide, its edge worked out as start + k × width,
    # could miss its only sample)
    i0 = _sample(w[0] - 1e-9, fs, n, "left")
    i1 = max(i0, _sample(min(w[1], (n - 1) / fs + 1 / fs) - 0.5 / fs, fs, n, "right"))
    if i1 - i0 < 1:
        return float("nan")
    if key == "fit" and value and len(value) > 3:
        *how, against = value
        if against:                                # y against another channel's samples at the same times
            other = src.trace(i, against)
            if other is None:
                return float("nan")
            x, fx = np.asarray(other[0], float), other[1]
            t = np.arange(i0, i1) / fs
            x = x[i0:i1] if fx == fs and len(x) == n else \
                np.interp(t, np.arange(len(x)) / fx, x, left=np.nan, right=np.nan) if len(x) else np.full(len(t), np.nan)
            return D.fit_value(x, y[i0:i1], *how)
        value = tuple(how)
    return D.measure(key, np.arange(i0, i1) / fs, y[i0:i1], fs, spike_times, value)


def _sample(x: float, fs: float, n: int, side: str) -> int:
    """np.searchsorted(np.arange(n) / fs, x, side) without making all n times: a table of
    thousands of spike or time-bin rows measures each cell in the time its own samples take."""
    if not np.isfinite(x):
        return 0 if x < 0 else n
    k0 = int(min(max(math.floor(x * fs) - 2, 0), n))
    return k0 + int(np.searchsorted(np.arange(k0, min(n, k0 + 5)) / fs, x, side))


_ENV = {"np": np, "seg": lambda a, b=None: _SegBuilder(a, b),
        "time": lambda a_ms, b_ms: Selection.time(a_ms / 1000, b_ms / 1000),
        "fit_exp": fit_exp, "fit_line": fit_line, "nan": float("nan"), **FUNCS}


def _function(c: Column):
    body = c.expr.strip() or "return nan"
    if "return" not in body:
        lines = body.splitlines()
        lines[-1] = "return " + lines[-1]
        body = "\n".join(lines)
    args = "col, _1, _2, _3, _4, _5" if c.scope == "column" else "row, trace, spikes, trial, _4, _5"
    src = f"def _column({args}):\n" + "\n".join("    " + ln for ln in body.splitlines())
    env = dict(_ENV)

    def measure(key, y):
        t = np.asarray(getattr(y, "t", np.arange(len(y))), float) / 1000
        return D.measure(key, t, np.asarray(y, float), getattr(y, "fs", 1.0) or 1.0)
    env["measure"] = measure
    exec(compile(src, f"<{c.name}>", "exec"), env)
    return env["_column"]


def _no_window(c: Column) -> str:
    if c.sel.is_unset():
        return ("Nowhere to measure yet. In this column's ▾, click its segments, or press Set window on the "
                "preview and click or drag there.")
    if c.sel.is_time():
        return "The window is past the end of the trial. Set it again on the preview."
    return (f"Segment {c.sel.first} isn't in these trials (they weren't sent from Complex Stimulus). "
            "Measure over the row (the whole trial), or set a stretch of time on the preview.")


def _why(e: Exception) -> str:
    if isinstance(e, NameError):
        msg = str(e).replace("name ", "")
        return msg[:1].upper() + msg[1:] + " (check the column names)"
    if isinstance(e, SyntaxError):
        return f"Can't read line {e.lineno}: {e.msg}"
    if isinstance(e, ValueError):               # NEWT's own messages say what to do
        return str(e)
    return f"{type(e).__name__}: {e}"


ALL_ROWS = "(all)"               # every row at once: one combined row (never a column's name)
ALL_ROWS_NAME = "All rows"
NO_SERIES = "(no name)"          # the Series of a trial recorded with no Series name
# the sentence over the table: what its rows are, and what a group is
# ("Rows: each group · a group is each Stimulus in each Series · shown as mean ± SD")
SHOWS = {"trials": "each trial", "means": "each group", "both": "each trial and its group"}
GROUP_BY = {"group": "each Stimulus in each Series", "series": "each Series (stimuli pooled)",
            ALL_ROWS: "all rows (one group)"}


# ------------------------------------------------------------------------------- summaries
def summary_keys(tab: Table, src: Source, by: str) -> list[str]:
    """Which summary row each row counts in (see summarize)."""
    if by == "group":
        return [src.group(r.trial)[0] for r in tab.rows]
    if by == "series" and hasattr(src, "series"):
        return [src.series(r.trial) for r in tab.rows]
    if by in tab.values:
        return [fmt(v) for v in tab.values[by]]
    if by in tab.text:
        return list(tab.text[by])
    return ["all" for _ in tab.rows]


def summarize(tab: Table, src: Source, by: str) -> list[tuple[str, dict[str, tuple[float, float, int]]]]:
    """Mean, SEM and n of every number column, for all rows ("all"), each group ("group") or
    each value of a column (its name: "I_B" gives the I–V points)."""
    keys = summary_keys(tab, src, by)
    names = list(dict.fromkeys(keys))
    if by in tab.values:
        names.sort(key=lambda k: float(k) if k else math.inf)
    out = []
    for g in names:
        m = np.array([k == g for k in keys])
        stats = {}
        for c, v in tab.values.items():
            x = v[m]
            x = x[np.isfinite(x)]
            n = int(x.size)
            sem = float(x.std(ddof=1) / math.sqrt(n)) if n > 1 else np.nan
            if n > 1 and abs(sem) <= 1e-9 * max(1e-300, abs(float(x.mean()))):
                sem = 0.0
            stats[c] = (float(x.mean()) if n else np.nan, sem, n)
        out.append((g, stats))
    return out


CENTERS = {"mean": "mean", "median": "median"}
SPREADS = {"sd": "SD", "sem": "SEM", "ci95": "95% CI", "mad": "MAD"}


def combine(tab: Table, keys: list, center: str = "mean", spread: str = "sd") -> list[tuple]:
    """Combine by: for each value of `keys` (one per row; numbers in order, smallest first, else
    as they first come; blank last), (value, how many trials, {column: (center, spread, n)}): the
    mean or median of each number column's rows there, and their spread: the SD, the standard
    error of the mean (SD ÷ √n), the half-width of the mean's 95% confidence interval (t × SEM,
    as the Groups chart draws it), or the median absolute deviation (the median of each row's
    distance from the median)."""
    def num(k):
        try:
            return float(k)
        except (TypeError, ValueError):
            return None
    names = list(dict.fromkeys(keys))
    filled = [k for k in names if k not in ("", None)]
    if filled and all(num(k) is not None for k in filled):
        names.sort(key=lambda k: math.inf if num(k) is None else num(k))
    else:
        names.sort(key=lambda k: k in ("", None))
    out = []
    for g in names:
        m = np.array([k == g for k in keys], bool)
        trials = len({r.trial for r, keep in zip(tab.rows, m) if keep})
        stats = {}
        for c, v in tab.values.items():
            x = np.asarray(v)[m]
            x = x[np.isfinite(x)]
            n = int(x.size)
            if not n:
                stats[c] = (np.nan, np.nan, 0)
                continue
            mid = float(np.median(x)) if center == "median" else float(x.mean())
            if spread == "mad":
                sp = float(np.median(np.abs(x - np.median(x))))
            else:
                sp = float(x.std(ddof=1)) if n > 1 else np.nan
                if spread in ("sem", "ci95") and n > 1:
                    sp /= math.sqrt(n)
                    if spread == "ci95":
                        from scipy.stats import t as student_t     # (not "stats": that is this group's)
                        sp *= float(student_t.ppf(0.975, n - 1))
            stats[c] = (mid, sp, n)
        out.append((g, trials, stats))
    return out


def fmt(v: float, digits: int = 4, places: bool = False) -> str:
    """A number for the table: `digits` significant figures (written out in full, so 0.0500
    keeps its zeros), or with places, `digits` decimal places. Very big or small numbers
    go in scientific notation."""
    if v is None or not np.isfinite(v):
        return ""
    digits = max(0 if places else 1, int(digits))
    if places:
        return f"{v:.{digits}f}"
    a = abs(v)
    if a and (a >= 1e6 or a < 1e-4):
        return f"{v:.{digits - 1}e}"
    if a == 0:
        return "0" if digits == 1 else "0." + "0" * (digits - 1)
    exp = int(np.floor(np.log10(a)))
    dec = digits - 1 - exp                 # negative: round to tens, hundreds… (108 to 2 → 110)
    r = round(v, dec)
    if r and np.floor(np.log10(abs(r))) > exp:     # 9.99 to 2 rounds up to 10: one place fewer
        dec -= 1
        r = round(v, dec)
    return f"{r:.{max(0, dec)}f}"


def to_csv(tab: Table, cols: list[Column], src: Source | None = None) -> list[list[str]]:
    """The table as rows of text, for Copy and Export: each number in full (full), whatever its
    column's Format shows. Row (which segment, pulse or bin of its trial a row is) is a column
    only when some row has one: a table with a row per trial has none."""
    labelled = any(r.label for r in tab.rows)
    head = ["Trial", "Series", "Stimulus"] + (["Row"] if labelled else []) + [
        f"{c.shown()} ({tab.units.get(c.name, '')})" if tab.units.get(c.name) else c.shown() for c in cols]
    out = [head]
    series, stimulus = getattr(src, "series", None), getattr(src, "stimulus", None)   # (Qt's PageSource)
    for k, r in enumerate(tab.rows):
        line = [str(r.trial + 1), series(r.trial) if series else "",
                stimulus(r.trial) if stimulus else (src.group(r.trial)[0] or "") if src is not None else ""] \
            + ([r.label] if labelled else [])
        for c in cols:
            line.append(tab.text[c.name][k] if c.name in tab.text else full(tab.column(c.name)[k]))
        out.append(line)
    return out


def full(v) -> str:
    """A number as an export writes it: every figure that means anything (10), not the few its
    column shows. What is worked out from an exported table mustn't start from rounded numbers."""
    return "" if v is None or not np.isfinite(v) else f"{float(v):.10g}"
