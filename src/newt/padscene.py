"""What a DataPad chart draws, worked out once as a plain dict (a scene), from the DataPad's
numbers and the chart's choices. Two things draw a scene: the chart on screen (padplot.js,
uPlot in a web view) and its figure (figspec, matplotlib). No Qt here.

A scene, every list optional:

  kind      "scatter" | "groups" | "histogram"
  empty     why nothing is drawn (a prompt to choose, or why no point made it): then only this
  title, xlabel, ylabel     plain text; a word with an underscore gets a true subscript (V_max)
  aspect    the plot box's shape (height / width) unless chart focus picks one; None: it fills
  grid      "both" or "y"
  xcat      the x axis names categories: its ticks are xticks / xticks_text (no zoom across)
  rects     [{x0, x1, y0, y1 (lists), color, alpha, radius, gap}]   bars: a group's mean, a bin
  polys     [{x, y, color, alpha, edge, width}]                     a violin, a box
  curves    [{x, y, color, alpha, width_px, dash}]   lines; NaN breaks one (error bars, whiskers)
  marks     [{x, y, colors, alpha, symbols, size, edges, filled, ring, ids, tips}]   points
  legend    [{key, name, marker, color, filled, edge} | {key, name, patch} | {key, name, line, dash}]
  points    [{name, x, y}]  what a fit can go through
  hits      [[trial, column]]  a row's dot (ids ["row", k]) is its trial

Colors are hex, or "ink" (the text color: error bars, whiskers) and "surface" (the plot's own
background: a dot's ring); the screen and the figure each say what those are.
ids name what a click on a point is: ["row", k, trial], ["hollow", k, trial] (a row left out,
k in the chart's removed list), ["typed", k] (k in its typed list), or None.
"""
from __future__ import annotations

import math

import numpy as np

ROW_ORDER = "#row"                 # Scatter's X: the rows in order, 1, 2, 3…
# A row's Trial, Series and Stimulus as a Scatter's X (the DataPad's own keys for them): Trial a
# number, Series and Stimulus words, set out in the Trials list's order with their names as ticks
TRIAL_KEY, SERIES_KEY, STIM_KEY = "\x00trial", "\x00series", "\x00stim"
INFO_KEYS = {TRIAL_KEY: "Trial", SERIES_KEY: "Series", STIM_KEY: "Stimulus"}
NO_GROUP = "Not in a group"
MAX_BINS = 2000                    # a histogram of more bins than this is a bin width typed too small
GREY = "#969696"
# Each Y column's color on a Scatter: a palette checked for color-blind readers, in this order
# (its first three tell apart for everyone, on white and on black). padplot.js has each one's
# step for a dark plot.
SEP = "\x1f"                      # between a column and a series in a legend entry's id

SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
SHOWS = {"bars": "Bars", "box": "Box", "violin": "Violin", "dots": "Dots"}
ERRORS = {"sem": "± SEM", "sd": "± SD", "ci95": "± 95% CI", "": "None"}
_SUBS = str.maketrans("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")


# -- text ------------------------------------------------------------------------------------
def plain_name(name: str) -> str:
    """A name for plain text (an axis's tick labels): I_x → Iₓ where Unicode has the
    subscript, else the two run together (I_B → IB), never with the _."""
    base, _, sub = name.partition("_")
    if not sub:
        return base
    small = sub.translate(_SUBS)
    return base + (small if all(c != o for c, o in zip(small, sub)) else sub)


def with_unit(text: str, unit: str) -> str:
    return f"{text} ({unit})" if unit else text


def why_empty(snap: dict, cols: list[str], shown: dict, log: bool = False) -> str:
    """Why a chart of these columns has no points: said where the plot would be, never a bare
    empty plot."""
    if not snap["rows"]:
        return "No points: no rows are ticked in the DataPad"
    for c in cols:
        if not np.isfinite(np.asarray(snap["cols"].get(c, []), float)).any():
            return f"No points: {shown.get(c, c)} is blank in every row. Pick it in the DataPad to see why"
    if log:
        return "No points: a log scale leaves out rows at zero or below"
    return "No points: no row has a number in every column chosen"


def prompt(text: str, kind: str) -> dict:
    return {"kind": kind, "empty": text}


# -- numbers ---------------------------------------------------------------------------------
def spread_of(v: np.ndarray, kind: str) -> float:
    """The error bar's half-height round a mean: SEM, SD, the 95% confidence interval (t), or 0."""
    n = len(v)
    if n < 2 or not kind:
        return 0.0
    sd = float(np.std(v, ddof=1))
    if kind == "sd":
        return sd
    sem = sd / math.sqrt(n)
    if kind == "ci95":
        from scipy import stats
        return float(stats.t.ppf(0.975, n - 1)) * sem
    return sem


def bandwidth(v: np.ndarray) -> float:
    """Silverman's rule: how wide each point's bump is in a smoothed distribution."""
    n = len(v)
    sd = float(np.std(v, ddof=1)) if n > 1 else 0.0
    q1, q3 = np.percentile(v, [25, 75])
    s = min(sd, (q3 - q1) / 1.34) or sd
    if s <= 0:
        s = abs(float(np.mean(v))) * 0.05 or 1.0
    return 0.9 * s * n ** -0.2


def density(v: np.ndarray, at: np.ndarray, bw: float | None = None) -> np.ndarray:
    """A Gaussian kernel density of the values v, at these places (not normalized)."""
    bw = bw or bandwidth(v)
    z = (at[:, None] - v[None, :]) / bw
    return np.exp(-0.5 * z * z).sum(axis=1)


def _corput(n: int) -> np.ndarray:
    """0, ½, ¼, ¾, … : spread evenly, the same every time (base-2 van der Corput)."""
    out = np.zeros(n)
    for i in range(n):
        k, f, x = i + 1, 0.5, 0.0
        while k:
            x += f * (k & 1)
            k >>= 1
            f *= 0.5
        out[i] = x
    return out


def sina(v: np.ndarray, center: float, half: float) -> np.ndarray:
    """Where each value's dot goes across: spread round `center` by how many values lie near
    it (a crowd spreads wide, a stray stays on the line), never at random, so a redraw and the
    figure put each dot in the same place."""
    n = len(v)
    if n == 0:
        return np.empty(0)
    if n < 3 or np.ptp(v) == 0:
        u = (_corput(n) * 2 - 1) if n > 1 else np.zeros(1)
        return center + 0.5 * half * u
    d = density(v, v)
    d = d / d.max()
    u = np.empty(n)
    u[np.argsort(v, kind="stable")] = _corput(n) * 2 - 1     # neighbors in value go to different sides
    return center + half * d * u


def box_stats(v: np.ndarray) -> dict:
    """Quartiles, whiskers (the furthest values within 1.5 × IQR) and what lies beyond them."""
    q1, med, q3 = (float(x) for x in np.percentile(v, [25, 50, 75]))
    iqr = q3 - q1
    inside = v[(v >= q1 - 1.5 * iqr) & (v <= q3 + 1.5 * iqr)]
    lo, hi = (float(inside.min()), float(inside.max())) if len(inside) else (q1, q3)
    out = v[(v < lo) | (v > hi)]
    return {"q1": q1, "med": med, "q3": q3, "lo": lo, "hi": hi, "out": out}


# -- pieces ----------------------------------------------------------------------------------
def _marks(size: float, **kw) -> dict:
    m = {"x": [], "y": [], "colors": [], "alpha": [], "symbols": [], "edges": [], "filled": [], "ids": [],
         "tips": [], "size": float(size), "ring": True}
    m.update(kw)
    return m


def _add(m: dict, x, y, color: str, *, alpha: float = 1.0, symbol: str = "o", edge: str = "",
         filled: bool = True, id_=None, tip: str = "") -> None:
    m["x"].append(float(x))
    m["y"].append(float(y))
    m["colors"].append(color)
    m["alpha"].append(float(alpha))
    m["symbols"].append(symbol)
    m["edges"].append(edge)
    m["filled"].append(bool(filled))
    m["ids"].append(id_)
    m["tips"].append(tip)


def _bars_err(xs, ys, es, cap: float) -> tuple[list, list]:
    """Error bars as one NaN-broken line: each a stem with a cap at both ends."""
    bx, by = [], []
    for x, y, e in zip(xs, ys, es):
        if not (np.isfinite(e) and e > 0):
            continue
        lo, hi = y - e, y + e
        bx += [x, x, np.nan, x - cap, x + cap, np.nan, x - cap, x + cap, np.nan]
        by += [lo, hi, np.nan, lo, lo, np.nan, hi, hi, np.nan]
    return bx, by


def _curve(x, y, color: str, width: float, alpha: float = 1.0, dash: bool = False) -> dict:
    return {"x": [None if not np.isfinite(v) else float(v) for v in np.asarray(x, float)],
            "y": [None if not np.isfinite(v) else float(v) for v in np.asarray(y, float)],
            "color": color, "alpha": float(alpha), "width_px": float(width), "dash": bool(dash)}


def _num(v: float, unit: str = "") -> str:
    return f"{v:.4g}{(' ' + unit) if unit else ''}"


def _mark_of(look: dict, key: str, default: str = "o") -> str:
    """The marker a legend entry's swatch was clicked to (kept by its name), else `default`."""
    marks = look.get("legend_marks") or {}
    from .padmodel import html_name
    return marks.get(key) or marks.get(html_name(key)) or default


# -- Scatter ---------------------------------------------------------------------------------
# -- a second Y axis -------------------------------------------------------------------------
# Columns of two units on one chart (charts merged): the first unit up the left axis, the second
# up a right one. What's drawn in the second unit is mapped onto the left axis (left = a·v + b),
# so everything draws on one scale; the scene's y2 says how to number the right axis from it:
#   y2   {label, a, b}   a right-axis value v is drawn at a·v + b
def twin_split(cols: list[str], units: dict, ylog: bool = False) -> tuple[list[str], list[str]]:
    """(the columns up the left axis, those up the right): all left unless they have exactly
    two units (and Y isn't on a log scale)."""
    order = list(dict.fromkeys(units.get(c, "") for c in cols))
    if len(order) != 2 or ylog:
        return list(cols), []
    return [c for c in cols if units.get(c, "") == order[0]], [c for c in cols if units.get(c, "") == order[1]]


def _twin_map(left: list, right: list, zero: bool) -> tuple[float, float]:
    """(a, b): the right values' span laid over the left's (zero: through 0, as bars stand on it)."""
    L = np.asarray([v for v in left if v is not None], float)
    R = np.asarray([v for v in right if v is not None], float)
    L, R = L[np.isfinite(L)], R[np.isfinite(R)]
    if not L.size or not R.size:
        return 1.0, 0.0
    if zero:
        lm, rm = float(np.max(np.abs(L))), float(np.max(np.abs(R)))
        return (lm / rm if lm > 0 and rm > 0 else 1.0), 0.0
    l0, l1, r0, r1 = float(L.min()), float(L.max()), float(R.min()), float(R.max())
    a = (l1 - l0) / (r1 - r0) if l1 > l0 and r1 > r0 else 1.0
    return a, (l0 + l1) / 2 - a * (r0 + r1) / 2


def _drawn_so_far(S: dict, marks: list[dict]) -> dict:
    return {k: len(S.get(k) or []) for k in ("rects", "polys", "curves", "notes")} | \
           {"marks": [len(m["y"]) for m in marks]}


def _onto_left(S: dict, since: dict, marks: list[dict], a: float, b: float) -> None:
    """What was drawn since `since` (a right-axis column's), moved onto the left axis's scale."""
    f = lambda vs: [float(a * v + b) if v is not None else None for v in vs]    # (NaN stays NaN)
    for r in (S.get("rects") or [])[since["rects"]:]:
        r["y0"], r["y1"] = f(r["y0"]), f(r["y1"])
    for k in ("polys", "curves"):
        for p in (S.get(k) or [])[since[k]:]:
            p["y"] = f(p["y"])
    for n in (S.get("notes") or [])[since["notes"]:]:
        n["y"] = float(a * n["y"] + b)
    for m, n0 in zip(marks, since["marks"]):
        m["y"][n0:] = f(m["y"][n0:])


RIGHT = " (right)"                 # after the name of what's drawn against the right axis


def scatter_scene(snap: dict, *, x: str, ys: list[str], shown: dict, look: dict, size: float,
                  typed: list[dict] = (), removed: list[dict] = (), series: list | None = None,
                  series_colors: dict | None = None, skip=()) -> dict:
    """Y columns against X (or the row order), a point per row. Rows left out from here stay as
    hollow circles; points typed in by hand are ◆s. series (each row's series, Color by series):
    each series its own color and legend line (id: column SEP series), any in skip left out."""
    rows = snap["rows"]
    xv = np.arange(1, len(rows) + 1, dtype=float) if x == ROW_ORDER \
        else np.asarray(snap["cols"].get(x, [np.nan] * len(rows)), float)
    xname = "row" if x == ROW_ORDER else INFO_KEYS.get(x) or shown.get(x, x)
    words = (snap.get("words") or {}).get(x)         # Series or Stimulus: each row's name, xv its place
    yname = ", ".join(shown.get(c, c) for c in ys)
    xl = with_unit(xname, "" if x == ROW_ORDER else snap["units"].get(x, ""))
    xlog, ylog = bool(look.get("xlog")), bool(look.get("ylog"))
    left, right = twin_split(ys, snap["units"], ylog)
    units = {snap["units"].get(c, "") for c in left}
    yl = with_unit(", ".join(shown.get(c, c) for c in left), units.pop() if len(units) == 1 else "")
    S = {"kind": "scatter", "title": f"{yname} against {xname}", "xlabel": xl, "ylabel": yl, "aspect": 1.0,
         "grid": "both", "rects": [], "polys": [], "curves": [], "legend": [], "points": [], "hits": [], "ids": []}
    a, b = 1.0, 0.0
    if right:
        col = lambda cs: [v for c in cs for v in snap["cols"].get(c, [])]
        a, b = _twin_map(col(left), col(right), False)
        S["y2"] = {"label": with_unit(", ".join(shown.get(c, c) for c in right), snap["units"].get(right[0], "")),
                   "a": a, "b": b}
    up = lambda c, v: a * v + b if c in right else v              # a value where it's drawn
    if words is not None:
        xlog = False                                 # names have no log scale
        at = {}
        for v, w in zip(xv, words):
            if np.isfinite(v):
                at.setdefault(float(v), w or "none")
        S.update(xcat=True, xticks=sorted(at), xticks_text=[at[v] for v in sorted(at)])
    dots = _marks(size)
    hollow = _marks(size, ring=False)
    hand = _marks(size + 3)
    color_of = {c: SERIES[k % len(SERIES)] for k, c in enumerate(ys)}
    xu = "" if x == ROW_ORDER else snap["units"].get(x, "")
    ser = [str(v or "none") for v in series] if series is not None and len(series) == len(rows) else None
    order = list(dict.fromkeys(ser)) if ser else [None]
    for k, c in enumerate(ys):
        y = np.asarray(snap["cols"].get(c, [np.nan] * len(rows)), float)
        mine = [t for t in typed if t.get("xcol") == x and t["col"] == c]
        yu = snap["units"].get(c, "")
        for j, s in enumerate(order):
            eid = c if s is None else f"{c}{SEP}{s}"
            if s is not None and eid in skip:
                continue
            color = color_of[c]
            if s is not None:                         # each series its own color (one Y: the Colors tab's)
                color = SERIES[(k * len(order) + j) % len(SERIES)]
                if len(ys) == 1 and (series_colors or {}).get(s):
                    color = series_colors[s]
            name = shown.get(c, c) if s is None else s if len(ys) == 1 else f"{shown.get(c, c)} · {s}"
            mark = _mark_of(look, name)
            since = _drawn_so_far(S, [dots])
            keep = np.isfinite(xv) & np.isfinite(y)
            if s is not None:
                keep &= np.array([v == s for v in ser])
            if xlog:
                keep &= xv > 0
            if ylog:
                keep &= y > 0
            idx = np.flatnonzero(keep)
            hand_in = mine if j == 0 else []          # (typed points go with the column's first entry)
            if look.get("connect") and len(idx) > 1:  # a line through them, left to right
                o = idx[np.argsort(xv[idx], kind="stable")]
                S["curves"].append(_curve(xv[o], y[o], color, 1.5))
            if c not in right:                        # (a fit draws against the left axis)
                S["points"].append({"name": plain_name(name),
                                    "x": [float(v) for v in xv[idx]] + [t["x"] for t in hand_in],
                                    "y": [float(v) for v in y[idx]] + [t["y"] for t in hand_in]})
            for i in idx:
                S["hits"].append([rows[i], c])
                _add(dots, xv[i], y[i], color, symbol=mark, id_=["row", len(S["hits"]) - 1, rows[i]],
                     tip=f"Trial {rows[i]}\n" + (f"{s}\n" if s is not None else "") + f"{shown.get(c, c)} {_num(y[i], yu)}\n{xname} "
                         + (words[i] if words is not None else _num(xv[i], xu)))
            if c in right:
                _onto_left(S, since, [dots], a, b)
            S["legend"].append({"key": name, "name": name + (RIGHT if c in right else ""), "marker": mark,
                                "color": color, "filled": True, "id": eid})
            S["ids"].append(eid)
    for k, e in enumerate(removed):
        if e.get("xcol") == x and e["col"] in ys:
            _add(hollow, e["x"], up(e["col"], e["y"]), "", edge=color_of[e["col"]], filled=False,
                 id_=["hollow", k, e["trial"] + 1], tip=f"Trial {e['trial'] + 1}, left out")
    ink_mark = _mark_of(look, "typed in", "d")
    for k, t in enumerate(typed):
        if t.get("xcol") == x and t["col"] in ys:
            _add(hand, t["x"], up(t["col"], t["y"]), color_of[t["col"]], symbol=ink_mark, edge="ink", id_=["typed", k],
                 tip="Typed in by hand")
    if hand["x"]:
        S["legend"].append({"key": "typed in", "name": "typed in", "marker": ink_mark, "color": "", "filled": False,
                            "edge": "ink"})
    S["marks"] = [m for m in (hollow, dots, hand) if m["x"]]
    if not dots["x"] and not hand["x"]:
        S["empty"] = why_empty(snap, [c for c in [x] + ys if c != ROW_ORDER], {**shown, **INFO_KEYS}, xlog or ylog)
    return S


def scatter_groups_scene(got: list[tuple], *, spec: dict, x: str, ys: list[str], err: str, shown: dict,
                         units: dict, look: dict, size: float, series: list | None = None, skip=(),
                         series_colors: dict | None = None) -> dict:
    """One point per group of Combine by (as it was when chosen): each Y column's mean (or
    median) there, against X's (X being what it combines by: its own value in the group), with
    err, that Y column's own SD (or MAD) in the group above and below it (never another
    column's: it says how its own point varies): a shaded band along a series' line, error bars
    on points with no line. got: pad_view.combined_rows(spec).
    series: each group's series (the DataPad's Group ▾ Series), when set: a color, its own points
    and a key entry for each, its groups joined by a line in X's order.
    skip: the entries (ids: column SEP series) left out of this chart, split off to another."""
    from . import padmodel as P
    by = spec.get("by")
    center = P.CENTERS.get(spec.get("center"), "mean")
    spread = P.SPREADS.get(spec.get("spread"), "SD")

    def of(c: str, k: int = 0) -> np.ndarray:         # a column's center (k 0) or spread (k 1) in each group
        return np.array([st.get(c, (np.nan, np.nan, 0))[k] for _g, _n, st in got], float)

    def value(g) -> float:
        try:
            return float(g)
        except (TypeError, ValueError):
            return np.nan
    xv = np.arange(1, len(got) + 1, dtype=float) if x in (ROW_ORDER, SERIES_KEY, STIM_KEY) else of(x)
    if x == by:                                       # (a group named by words has no center: its name, if a number)
        named = np.array([value(g) for g, _n, _s in got])
        xv = np.where(np.isfinite(xv), xv, named)
    xname = "group" if x == ROW_ORDER else INFO_KEYS[x] if x in INFO_KEYS \
        else shown.get(x, x) if x == by else f"{shown.get(x, x)} {center}"
    yname = ", ".join(f"{shown.get(c, c)} {center}" for c in ys)
    left, right = twin_split(ys, units, bool(look.get("ylog")))
    yu = {units.get(c, "") for c in left}
    what = {"group": "group", "series": "series"}.get(by) or ("row" if by == P.ALL_ROWS else shown.get(by, by))
    S = {"kind": "scatter", "aspect": 1.0, "grid": "both",
         "title": f"{yname} against {xname}, each {what}" + (f" ± {spread}" if err else ""),
         "xlabel": with_unit(xname, "" if x == ROW_ORDER else units.get(x, "")),
         "ylabel": with_unit(", ".join(f"{shown.get(c, c)} {center}" for c in left), yu.pop() if len(yu) == 1 else ""),
         "rects": [], "polys": [], "curves": [], "legend": [], "points": [], "hits": [], "ids": []}
    xlog, ylog = bool(look.get("xlog")), bool(look.get("ylog"))
    a, b = 1.0, 0.0
    if right:
        def span(cs):                                 # each center, and ± its spread
            out = []
            for c in cs:
                m, e = of(c), (of(c, 1) if err else np.zeros(len(got)))
                e = np.where(np.isfinite(e), e, 0.0)
                out += list(m - e) + list(m + e)
            return out
        a, b = _twin_map(span(left), span(right), False)
        S["y2"] = {"label": with_unit(", ".join(f"{shown.get(c, c)} {center}" for c in right),
                                      units.get(right[0], "")), "a": a, "b": b}
    if x in (SERIES_KEY, STIM_KEY):                   # each group in its place, named under it
        xlog = False
        S.update(xcat=True, xticks=[float(v) for v in xv], xticks_text=[str(g) for g, _n, _s in got])
    dots = _marks(size + 1)
    span = float(np.nanmax(xv) - np.nanmin(xv)) if np.isfinite(xv).any() else 0.0
    cap = 0.015 * span if span > 0 else 0.1
    ser = list(series) if series and any(series) else None
    order = list(dict.fromkeys(ser)) if ser else [None]
    for k, c in enumerate(ys):
        y = of(c)
        e = of(c, 1) if err else None                 # its own spread in each group
        for j, s in enumerate(order):
            eid = f"{c}{SEP}{'' if s is None else s}"
            if eid in skip:
                continue
            color = SERIES[(k * len(order) + j) % len(SERIES)]
            if s is not None and len(ys) == 1 and (series_colors or {}).get(s):
                color = series_colors[s]                  # one Y: each series in its color (the Colors tab's)
            name = f"{shown.get(c, c)} {center}" + (f" · {s}" if s is not None and len(ys) > 1 else "")
            name = s if s is not None and len(ys) == 1 else name
            mark = _mark_of(look, name)
            keep = np.isfinite(xv) & np.isfinite(y)
            if s is not None:
                keep &= np.array([v == s for v in ser])
            if xlog:
                keep &= xv > 0
            if ylog:
                keep &= y > 0
            idx = np.flatnonzero(keep)
            since = _drawn_so_far(S, [dots])
            if c not in right:                        # (a fit draws against the left axis)
                S["points"].append({"name": plain_name(name), "x": [float(v) for v in xv[idx]],
                                    "y": [float(v) for v in y[idx]]})
            for i in idx:
                g = got[i][0]
                head = f"{what} {g}\n" if by != "group" else "" if x in (ROW_ORDER, SERIES_KEY, STIM_KEY) \
                    else f"{xname} {_num(xv[i], units.get(x, ''))}\n"     # (a group's number means nothing: its X does)
                tip = (f"{s}\n" if s is not None else "") + head + f"{shown.get(c, c)} {center} {_num(y[i], units.get(c, ''))}"
                if e is not None and np.isfinite(e[i]):
                    tip += f" ± {_num(e[i])} ({spread})"
                _add(dots, xv[i], y[i], color, symbol=mark, tip=tip)
            S["legend"].append({"key": name, "name": name + (RIGHT if c in right else ""), "marker": mark,
                                "color": color, "filled": True, "id": eid})
            S["ids"].append(eid)
            if s is not None and idx.size > 1:            # a series' groups joined, in X's order
                o = idx[np.argsort(xv[idx])]
                S["curves"].append(_curve(list(xv[o]), list(y[o]), color, 1.2))
            if e is not None and s is not None and idx.size > 1:     # a series' line: its spread a band along it
                o = idx[np.argsort(xv[idx])]
                ee = np.where(np.isfinite(e[o]), e[o], 0.0)
                lo = np.maximum(y[o] - ee, y[o] * 1e-3) if ylog else y[o] - ee
                S["polys"].append({"x": [float(v) for v in np.r_[xv[o], xv[o][::-1]]],
                                   "y": [float(v) for v in np.r_[y[o] + ee, lo[::-1]]],
                                   "color": color, "alpha": 0.2, "edge": "", "width": 0, "wash": True})
            elif e is not None:
                bx, by_ = _bars_err(xv[idx], y[idx], e[idx], cap)
                if bx:
                    S["curves"].append(_curve(bx, by_, color, 1.5))
            if c in right:
                _onto_left(S, since, [dots], a, b)
    S["marks"] = [dots] if dots["x"] else []
    if not got:
        S["empty"] = "No points: no rows are ticked, or the filter leaves none"
    elif x == TRIAL_KEY:
        S["empty"] = "No points: a group holds many trials. For Trial across, set Rows to each trial"
    elif not dots["x"]:
        S["empty"] = "No points: no group has a number in every column chosen"
    return S


# -- Groups ----------------------------------------------------------------------------------
def without_groups(snap: dict, skip) -> dict:
    """The snapshot without the rows of these groups (split off to another chart)."""
    skip = set(skip or ())
    if not skip:
        return snap
    keep = [i for i, g in enumerate(snap["groups"]) if g not in skip]
    return {**snap, "rows": [snap["rows"][i] for i in keep], "groups": [snap["groups"][i] for i in keep],
            "cols": {k: [v[i] for i in keep] for k, v in snap["cols"].items()}}


def group_order(snap: dict) -> list[str]:
    """The groups in the Trials list's order, then the rows in no group."""
    groups = snap["groups"]
    return [g for g in snap["colors"] if g in groups] + ([""] if "" in groups else [])


def group_color(snap: dict, g: str, order: list[str]) -> str:
    """A group's color; the rows in no group are grey beside groups, and the palette's first
    color when they are all there is."""
    return snap["colors"].get(g) or (SERIES[0] if order == [""] else GREY)


def groups_scene(snap: dict, *, cols: list[str], show: str, error: str, each: bool, shown: dict, look: dict,
                 size: float, typed: list[dict] = (), removed: list[dict] = (), test: str = "",
                 kernel: float | None = None) -> dict:
    """Each group's values of each column, side by side: as a bar (the mean, ± the error bar),
    a box (the quartiles), a violin (the smoothed distribution) or the dots alone. Beside a box,
    violin or the dots, the mean ± the error bar (none when Error bars is None, but the dots'
    mean). Each row's dot over it, unless that's turned off. kernel: a violin's kernel width, in
    the column's unit (None: Silverman's rule, for each group's values)."""
    rows, groups = snap["rows"], snap["groups"]
    if show == "violin":                                # a violin shows the spread alone: no mean, no error bar
        error = ""
    order = group_order(snap)
    G = max(1, len(order))
    left, right = twin_split(cols, snap["units"], bool(look.get("ylog")))
    units = {snap["units"].get(c, "") for c in left}
    yname = ", ".join(shown.get(c, c) for c in cols)
    S = {"kind": "groups", "title": yname if len(order) <= 1 else f"{yname} by group", "xlabel": "", "aspect": None, "grid": "y", "xcat": True,
         "ylabel": with_unit(", ".join(shown.get(c, c) for c in left), units.pop() if len(units) == 1 else ""),
         "rects": [], "polys": [], "curves": [], "legend": [], "hits": [], "xticks": [], "xticks_text": []}
    a, b = 1.0, 0.0
    if right:
        col = lambda cs: [v for c in cs for v in snap["cols"].get(c, [])] + [t["y"] for t in typed if t["col"] in cs]
        a, b = _twin_map(col(left), col(right), show == "bars")          # bars stand on 0, on both axes
        S["y2"] = {"label": with_unit(", ".join(shown.get(c, c) for c in right), snap["units"].get(right[0], "")),
                   "a": a, "b": b}
    dots = _marks(size)
    hollow = _marks(size, ring=False)
    hand = _marks(size + 3)
    ink_mark = _mark_of(look, "typed in", "d")
    rows_shown = each or show == "dots"
    drew = False
    for j, c in enumerate(cols):
        y = np.asarray(snap["cols"].get(c, [np.nan] * len(rows)), float)
        cu = snap["units"].get(c, "")
        name = shown.get(c, c)
        since = _drawn_so_far(S, [hollow, dots, hand])
        for k, g in enumerate(order):
            at = float(j * (G + 1) + k)
            color = group_color(snap, g, order)
            idx = [i for i in range(len(rows)) if groups[i] == g and np.isfinite(y[i])]
            mine = [(n, t) for n, t in enumerate(typed) if t["col"] == c and t.get("group") == g]
            if len(cols) == 1:
                S["xticks"].append(at)
                S["xticks_text"].append(g or NO_GROUP)
            for n, e in enumerate(removed):
                if e["col"] == c and e.get("group") == g:
                    _add(hollow, at, e["y"], "", edge=color, filled=False, id_=["hollow", n, e["trial"] + 1],
                         tip=f"Trial {e['trial'] + 1}, left out")
            if not idx and not mine:
                continue
            drew = True
            vals = np.concatenate([y[idx], [t["y"] for _, t in mine]])      # typed values count too
            gname = g or NO_GROUP
            if show == "box" and len(vals) >= 1:
                _box(S, at, vals, color)
                st = box_stats(vals)
                outl = set(np.flatnonzero((vals < st["lo"]) | (vals > st["hi"])).tolist())
            else:
                outl = set()
            half = {"bars": 0.26, "box": 0.18, "violin": 0.0, "dots": 0.3}.get(show, 0.26)
            if show == "violin":                      # a half violin just right of the dots
                _violin(S, at + 0.04, vals, color, 0.30, bw=kernel if kernel and kernel > 0 else None)
                half = 0.12
            if show in ("bars", "dots") or (error and show == "box"):
                mean = float(np.mean(vals))
                e = spread_of(vals, error)
                if show == "bars":
                    lo_, hi_ = (0.0, mean) if mean >= 0 else (mean, 0.0)
                    S["rects"].append({"x0": [at - 0.35], "x1": [at + 0.35], "y0": [lo_], "y1": [hi_], "color": color,
                                       "alpha": 0.22, "radius": 4, "gap": 0, "cap_px": 64})
                    S["curves"].append(_curve([at - 0.35, at + 0.35], [mean, mean], color, 2.0))
                    if e > 0:
                        bx, by_ = _bars_err([at], [mean], [e], 0.12)
                        S["curves"].append(_curve(bx, by_, "ink", 1.5))       # dark: seen over a solid bar
                else:                                   # mean and error bar just right of the dots, box or violin
                    x0 = at + {"dots": 0.24, "box": 0.31}[show]
                    ink = color if show == "dots" else "ink"    # beside dots: in the dots' own color
                    S["curves"].append(_curve([x0, x0 + 0.16], [mean, mean], ink, 2.0))
                    if e > 0:
                        bx, by_ = _bars_err([x0 + 0.08], [mean], [e], 0.06)
                        S["curves"].append(_curve(bx, by_, ink, 1.5))
            mid = {"dots": at - 0.08, "violin": at - 0.12}.get(show, at)
            if show == "dots":
                half = 0.22
            if show == "violin":                      # Gaussian x jitter, seeded so a redraw keeps each dot put
                jit = np.random.default_rng(k * 7919 + j).normal(0, half / 2.5, len(vals))
                spread_x = mid + np.clip(jit, -half, half)
            else:
                spread_x = sina(vals, mid, half) if half > 0 else np.full(len(vals), at)
            for m, (n, t) in enumerate(mine):
                _add(hand, spread_x[len(idx) + m], t["y"], color, symbol=ink_mark, edge="ink", id_=["typed", n],
                     tip=f"{gname}: typed in by hand\n{name} {_num(t['y'], cu)}")
            for m, i in enumerate(idx):
                if not rows_shown and m not in outl:
                    continue
                S["hits"].append([rows[i], c])
                tip = f"Trial {rows[i]} · {gname}\n{name} {_num(y[i], cu)}"
                if m in outl and not rows_shown:        # past the whiskers: an open circle
                    _add(dots, at, y[i], "", edge=color, filled=False, id_=["row", len(S["hits"]) - 1, rows[i]],
                         tip=tip)
                else:
                    _add(dots, spread_x[m], y[i], color, alpha=0.9, symbol=_mark_of(look, gname),
                         id_=["row", len(S["hits"]) - 1, rows[i]], tip=tip)
        if c in right:
            _onto_left(S, since, [hollow, dots, hand], a, b)
        if len(cols) > 1:
            S["xticks"].append(j * (G + 1) + (G - 1) / 2)
            S["xticks_text"].append(plain_name(name) + (RIGHT if c in right else ""))
    if len(cols) > 1:
        S["legend"] = [{"key": g or NO_GROUP, "name": g or NO_GROUP, "patch": group_color(snap, g, order), "id": g}
                       for g in order]
    S["ids"] = list(order)
    if len(cols) == 1:                                  # no legend: the groups are picked by their names on X
        S["xpick"] = list(order)
    if hand["x"]:
        S["legend"].append({"key": "typed in", "name": "typed in", "marker": ink_mark, "color": "", "filled": False,
                            "edge": "ink"})
    S["marks"] = [m for m in (hollow, dots, hand) if m["x"]]
    if not drew:
        S["empty"] = why_empty(snap, cols, shown)
    elif test:
        _test_brackets(S, snap, cols, order, test, error, shown, right, a, b)
    return S


def _test_brackets(S: dict, snap: dict, cols: list[str], order: list[str], test: str, error: str,
                   shown: dict, right=(), a: float = 1.0, b: float = 0.0) -> None:
    """A significance test of each column's groups (stats.py): a bracket over the groups it
    compares, its p above it, and the whole result said in words (S["test"]). Two groups: the
    test chosen; three or more: one test of them all at once (ANOVA, or Kruskal–Wallis for a
    rank test). Typed-in values aren't in it: only the rows measured."""
    from . import stats as ST
    rows, groups = snap["rows"], snap["groups"]
    G = max(1, len(order))
    S["notes"], S["test"] = [], []
    for j, c in enumerate(cols):
        y = np.asarray(snap["cols"].get(c, [np.nan] * len(rows)), float)
        vals = [y[[i for i in range(len(rows)) if groups[i] == g and np.isfinite(y[i])]] for g in order]
        name = plain_name(shown.get(c, c))
        try:
            if len(order) == 2:
                t = test if test in ST.UNPAIRED else ("mwu" if test == "kruskal" else "welch")
                r = ST.compare(t, vals[0], vals[1])
                df = f"({r.df:.3g})" if r.df is not None else ""
                said = (f"{name}: {ST.TESTS[t][0]}, {r.stat_name}{df} = {r.stat:.3g}, {ST.p_text(r.p)}; "
                        f"n = {r.n[0]}, {r.n[1]}")
                if r.ci is not None:
                    said += f"; difference {r.diff:.3g} (95% CI {r.ci[0]:.3g} to {r.ci[1]:.3g})"
            elif len(order) >= 3:
                t = "kruskal" if test in ("mwu", "kruskal") else "anova"
                r = ST.compare_many(t, vals)
                df = "(" + ", ".join(f"{d:.3g}" for d in r.df) + ")"
                said = f"{name}: {ST.TESTS[t][0]}, {r.stat_name}{df} = {r.stat:.3g}, {ST.p_text(r.p)}"
            else:
                S["test"].append(f"{name}: a test needs two groups or more")
                continue
        except ValueError as e:
            S["test"].append(f"{name}: {e}")
            continue
        S["test"].append(said)
        # the bracket: over the tallest thing drawn in the column's groups, its ends down a little
        tops = [float(np.max(v)) for v in vals if v.size]
        tops += [float(np.mean(v) + spread_of(v, error)) for v in vals if v.size]
        lows = [float(np.min(v)) for v in vals if v.size] + [0.0]
        top, span = max(tops), max(tops) - min(lows) or 1.0
        h, leg = top + 0.08 * span, 0.03 * span
        x0, x1 = float(j * (G + 1)), float(j * (G + 1) + G - 1)
        since = _drawn_so_far(S, [])
        S["curves"].append(_curve([x0, x0, x1, x1], [h - leg, h, h, h - leg], "ink", 1.2))
        S["notes"].append({"x": (x0 + x1) / 2, "y": h, "text": ST.p_text(r.p), "color": "ink"})
        if c in right:                                # (over a right-axis column's groups: on its scale)
            _onto_left(S, since, [], a, b)


def _box(S: dict, at: float, v: np.ndarray, color: str) -> None:
    st = box_stats(v)
    w = 0.25
    S["polys"].append({"x": [at - w, at + w, at + w, at - w], "y": [st["q1"], st["q1"], st["q3"], st["q3"]],
                       "color": color, "alpha": 0.2, "edge": color, "width": 1.5, "wash": True})
    S["curves"].append(_curve([at - w, at + w], [st["med"], st["med"]], color, 2.5))
    cap = 0.1
    S["curves"].append(_curve([at, at, np.nan, at, at, np.nan, at - cap, at + cap, np.nan, at - cap, at + cap],
                              [st["q3"], st["hi"], np.nan, st["q1"], st["lo"], np.nan, st["hi"], st["hi"], np.nan,
                               st["lo"], st["lo"]], "ink", 1.5))


def _violin(S: dict, at: float, v: np.ndarray, color: str, wide: float = 0.3,
            bw: float | None = None) -> None:
    """A half violin: flat at `at`, bulging right (its widest `wide`), smoothed with a Gaussian
    kernel bw wide (None: Silverman's rule). Its shape alone; the rows' dots sit to its left."""
    if len(v) < 3 or np.ptp(v) == 0:
        return                                           # too few to smooth: the dots alone
    bw = bw or bandwidth(v)
    grid = np.linspace(float(v.min()) - 2 * bw, float(v.max()) + 2 * bw, 128)   # 2 kernels past: the tips taper
    d = density(v, grid, bw)
    w = wide * d / d.max()
    S["polys"].append({"x": list(at + w) + [at] * len(grid), "y": list(grid) + list(grid[::-1]),
                       "color": color, "alpha": 0.2, "edge": "", "width": 0})
    S["curves"].append(_curve(list(at + w), list(grid), color, 1.5))      # the curved side alone outlined


# -- Histogram -------------------------------------------------------------------------------
# a histogram's Y: how many rows fall in each bin, or what share of its group's rows (as a % or 0 to 1)
HIST_STATS = {"count": "count", "percent": "percent (%)", "fraction": "probability"}


def auto_width(x: np.ndarray) -> float:
    """numpy's "auto" bin width (the smaller of Freedman–Diaconis and Sturges; Sturges when it
    would make more bins than values, as a few far-off values do), rounded up to 1, 2, 2.5 or 5
    times a power of ten, so the edges read as round numbers."""
    n, span = len(x), float(x.max() - x.min())
    if span <= 0:
        return 1.0 if x[0] == 0 else 10.0 ** np.floor(np.log10(abs(float(x[0])))) / 10
    sturges = span / (np.log2(n) + 1)
    iqr = float(np.subtract(*np.percentile(x, [75, 25])))
    fd = 2 * iqr * n ** (-1 / 3)
    w = min(fd, sturges) if fd > 0 else sturges
    if span / w > n:
        w = sturges
    k = 10.0 ** np.floor(np.log10(w))
    return k * next(m for m in (1, 2, 2.5, 5, 10) if m * k >= w * (1 - 1e-9))


def hist_edges(x: np.ndarray, bins: tuple):
    """The bin edges for these values (finite), and how the title says them; or what's wrong
    (a str). bins: ("auto", None), ("count", how many), ("width", w): edges at whole multiples
    of w, or ("edges", [the edges typed])."""
    mode, v = bins
    if mode == "edges":
        e = np.unique(np.asarray([u for u in v or [] if np.isfinite(u)], float))
        if len(e) < 2:
            return "Type two edges or more, in the column's unit (e.g. 0, 5, 10)"
        return e, f"{len(e) - 1} bin{'s' if len(e) > 2 else ''}"
    if mode == "count":
        n = int(round(v))
        if not 1 <= n <= MAX_BINS:
            return f"Type a number of bins from 1 to {MAX_BINS:,}"
        return np.histogram_bin_edges(x, n), f"{n} equal bin{'s' if n > 1 else ''}"
    width = auto_width(x) if mode == "auto" else float(v)
    lo = float(np.floor(x.min() / width) * width)
    n = int(np.floor((x.max() - lo) / width)) + 1
    if n > MAX_BINS:
        return f"That width makes {n:,} bins: type a wider one (up to {MAX_BINS:,} bins are drawn)"
    return lo + width * np.arange(n + 1), None


def histogram_scene(snap: dict, *, col: str, bins: tuple, stat: str, shown: dict, look: dict) -> dict:
    """How many rows (stat "count"), or what share of each group's rows ("percent", "fraction":
    probability), fall in each bin of one column, group by group. bins: as hist_edges takes."""
    x = np.asarray(snap["cols"].get(col, []), float)
    ok = np.isfinite(x)
    name, unit = INFO_KEYS.get(col) or shown.get(col, col), snap["units"].get(col, "")
    if not ok.any():
        return prompt(why_empty(snap, [col], {**shown, **INFO_KEYS}), "histogram")
    words = (snap.get("words") or {}).get(col)
    if words is not None:                            # Series, Stimulus: a bar for each name, not bins
        return _names_histogram(snap, x, ok, words, name, stat)
    got = hist_edges(x[ok], bins)
    if isinstance(got, str):
        return prompt(got, "histogram")
    edges, said = got
    u = f" {unit}" if unit else ""
    title = f"{name} in {said}" if said else f"{name} in bins of {float(edges[1] - edges[0]):g}{u}"
    out = int(((x[ok] < edges[0]) | (x[ok] > edges[-1])).sum())
    if out:
        title += f" ({out} row{'s' if out > 1 else ''} outside the edges)"
    groups = snap["groups"]
    order = group_order(snap)
    S = {"kind": "histogram", "title": title,
         "xlabel": with_unit(name, unit), "ylabel": HIST_STATS.get(stat, "count"), "aspect": None,
         "grid": "y", "rects": [], "polys": [], "curves": [], "legend": [], "marks": [], "ymin0": True, "ids": []}
    several = len([g for g in order if any(gg == g for gg in groups)]) > 1
    for g in order:
        v = x[ok & np.array([gg == g for gg in groups], bool)]
        if not len(v):
            continue
        counts = np.histogram(v, edges)[0].astype(float)
        total = counts.sum()                          # (0: every value of the group outside the edges)
        h = counts * ({"percent": 100.0, "fraction": 1.0}[stat] / total) if stat in ("percent", "fraction") and total \
            else counts
        color = group_color(snap, g, order)
        S["ids"].append(g)
        S["rects"].append({"x0": [float(a) for a in edges[:-1]], "x1": [float(b) for b in edges[1:]],
                           "y0": [0.0] * len(h), "y1": [float(c) for c in h], "color": color,
                           "alpha": 0.35 if several else 0.85, "wash": several, "radius": 2, "gap": 2,
                           "tips": [f"{g or NO_GROUP}\n{_num(a)} to {_num(b, unit)}\n"
                                    + ({"percent": f"{c:.3g}% of its rows", "fraction": f"{c:.3g} of its rows"}
                                       .get(stat) or f"{int(round(c))} row{'s' if round(c) != 1 else ''}")
                                    for a, b, c in zip(edges[:-1], edges[1:], h)]})
        if several:
            sx = np.repeat(edges, 2)[1:-1]
            sy = np.repeat(h, 2)
            S["curves"].append(_curve(np.concatenate([[edges[0]], sx, [edges[-1]]]),
                                      np.concatenate([[0.0], sy, [0.0]]), color, 2.0))
            S["legend"].append({"key": g or NO_GROUP, "name": g or NO_GROUP, "patch": color, "id": g})
    return S


def _names_histogram(snap: dict, x: np.ndarray, ok: np.ndarray, words: list, name: str, stat: str) -> dict:
    """How many rows (or what share of each group's) have each name of Series or Stimulus: a bar
    for each name, in the Trials list's order, the groups' bars side by side."""
    at: dict[float, str] = {}
    for v, w in zip(x, words):
        if np.isfinite(v):
            at.setdefault(float(v), w or "none")
    places = sorted(at)
    groups = snap["groups"]
    order = [g for g in group_order(snap) if any(gg == g for gg in groups)]
    S = {"kind": "histogram", "title": f"Rows of each {name}", "xlabel": name,
         "ylabel": HIST_STATS.get(stat, "count"), "aspect": None, "grid": "y", "xcat": True,
         "xticks": [float(p) for p in places], "xticks_text": [at[p] for p in places],
         "rects": [], "polys": [], "curves": [], "legend": [], "marks": [], "ymin0": True, "ids": []}
    several = len(order) > 1
    w = 0.8 / max(len(order), 1)
    for k, g in enumerate(order):
        v = x[ok & np.array([gg == g for gg in groups], bool)]
        if not len(v):
            continue
        counts = np.array([(v == p).sum() for p in places], float)
        total = counts.sum()
        h = counts * ({"percent": 100.0, "fraction": 1.0}[stat] / total) if stat in ("percent", "fraction") and total \
            else counts
        color = group_color(snap, g, order)
        left = [p - 0.4 + k * w for p in places]
        S["ids"].append(g)
        S["rects"].append({"x0": left, "x1": [a + w for a in left], "y0": [0.0] * len(h),
                           "y1": [float(c) for c in h], "color": color, "alpha": 0.85, "radius": 2, "gap": 2,
                           "tips": [f"{g or NO_GROUP}\n{at[p]}\n"
                                    + ({"percent": f"{c:.3g}% of its rows", "fraction": f"{c:.3g} of its rows"}
                                       .get(stat) or f"{int(round(c))} row{'s' if round(c) != 1 else ''}")
                                    for p, c in zip(places, h)]})
        if several:
            S["legend"].append({"key": g or NO_GROUP, "name": g or NO_GROUP, "patch": color, "id": g})
    return S


# -- the legend ------------------------------------------------------------------------------
def legend_entries(scene: dict, look: dict) -> list[dict]:
    """The legend as arranged on the chart: the look's order, without the entries taken off,
    each under the name it was given (a double-click renamed it). The chart draws this list and
    its figure shows it."""
    texts = look.get("texts") or {}
    hidden = set(look.get("legend_hidden") or [])
    rank = {k: i for i, k in enumerate(look.get("legend_order") or [])}
    out = []
    for e in sorted(scene.get("legend") or [], key=lambda e: rank.get(e["key"], len(rank))):
        typed = texts.get(f"0:legend:{e['key']}")
        if e["key"] in hidden or typed == "":
            continue
        out.append({**e, "name": typed if typed else e["name"]})
    return out
