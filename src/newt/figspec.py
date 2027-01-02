"""A figure, as Single Plot designs it and the Figure Canvas lays it out: a plain dict (the
spec) and the numbers it plots (a snapshot of DataPad columns), drawn with matplotlib so it
saves as PDF/SVG with every line and label its own object.

spec = {"kind": "xy" | "bar", "series": [{"x", "y", "by_group", "style", "average", "color",
"label"}], "title", "xlabel", "ylabel", "xlim", "ylim", "xlog", "ylog", "font", "lw", "ms",
"grid", "legend", "despine", "zero", "fit", "w_mm", "h_mm"}, and how it looks (LOOK_DEFAULTS, by
section in SECTIONS; a figure from before they existed draws as it did): "family", "font_legend",
"bold", "axw", "marker", "fill", "edge", "edge_w", "cap", "err_style", "box", "nticks", "palette",
"legend_frame" (fill and edge: every marker's and patch's inside and outline, see paint); and its
color bar, a bar of the groups' colors as a key (COLORBARS): "colorbar" (where), "colorbar_labels"
(COLORBAR_LABELS), "colorbar_text" (your own labels, commas between), "colorbar_title"

data = {"rows": [trial, …], "groups": [name, …], "colors": {group: "#hex"}, "cols": {name:
[values]}, "units": {name: unit}}; a figure of a chart also says what its colors stand for,
"key": [[group, "#hex"], …] (see color_key)

Labels are written plainly; a word with an underscore gets a true subscript (I_B → I with a
subscript B), so students never see the underscore on a figure.
"""
from __future__ import annotations

import copy
import functools
import re
import threading
import warnings

import numpy as np

from . import fitting
from .chartstyle import LINE_PT, MARK_PT

PALETTE = ["#1f5fbf", "#d1495b", "#2a9d8f", "#e9a03b", "#6a4c93", "#8a8a8a", "#3d348b", "#00798c"]
STYLES = {"markers": "Markers", "line": "Line", "both": "Line and markers"}
AVERAGES = {"": "Every trial", "sem": "Mean ± SEM at each x", "sd": "Mean ± SD at each x", "mean": "Mean at each x"}
LEGENDS = ["best", "upper left", "upper right", "lower left", "lower right", "outside", "custom", "off"]   # custom: dragged
LEGEND_NAMES = {"best": "Automatic", "upper left": "Upper left", "upper right": "Upper right",
                "lower left": "Lower left", "lower right": "Lower right", "outside": "Outside, right",
                "custom": "Custom (dragged)", "off": "None"}        # as each is shown
# the color bar: a bar of the groups' colors, first group to last, with labels along it
COLORBARS = {"off": "None", "right": "Right of the plot", "upper left": "Inside, upper left",
             "upper right": "Inside, upper right", "lower left": "Inside, lower left",
             "lower right": "Inside, lower right"}
COLORBAR_LABELS = {"auto": "Automatic", "ends": "First and last", "own": "Custom", "none": "None"}
FAMILIES = ["Arial", "Helvetica", "Times New Roman", "Courier New"]
MIN_MARK_PT = 1.0                 # the smallest a chart's marks (a raster's dots) print, across, in pt
MARKERS = {"circle": "o", "square": "s", "triangle": "^", "diamond": "D", "open": "o", "none": None}
# the markers' inside and outline (fill, edge, edge_w), and the shapes' (bars, histograms, violins,
# and the washed ones: bands, boxes, overlapping histograms) (shape_fill, shape_edge, shape_edge_w)
FILLS = {"solid": "Solid", "light": "Light", "none": "None"}      # solid: a marker as drawn, a bar opaque
EDGES = {"none": "None", "same": "Its color", "dark": "Black"}     # none: as each is drawn
LIGHT = 0.35                      # a Light fill: this much of the drawn opacity
PALETTES = {"": None,                                         # the groups' own colors
            "safe": ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#F0E442", "#000000"],
            "gray": ["#111111", "#6e6e6e", "#a8a8a8", "#3c3c3c", "#8c8c8c", "#cfcfcf"],
            "viridis": ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"],
            "bold": ["#d62728", "#1f77b4", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf"]}
# how a figure looks, beyond its sizes: what each key is when a figure doesn't say (as before them).
# A chart on screen draws these too (chartstyle.fig_px: padplot.js, livefig), all but cap, err_style
# and palette: only a figure's own series and bars have them, and Single Plot shows them only there
LOOK_DEFAULTS = {"family": "Arial", "font_legend": 0.0, "bold": "none", "axw": 0.8, "marker": "circle",
                 "fill": "solid", "edge": "none", "edge_w": 0.75,
                 "shape_fill": "solid", "shape_edge": "none", "shape_edge_w": 0.75, "cap": 0.0, "err_style": "bars", "nticks": 0, "xrot": 0, "palette": "", "legend_frame": False, "legend_ms": 0.0,
                 "smooth": 0, "smooth_unit": "points", "smooth_method": "mean", "colorbar": "off", "colorbar_labels": "auto", "colorbar_text": "",
                 "colorbar_title": ""}
# the look by section, as Single Plot shows it; a section can be the same on every Canvas figure
SECTIONS = {"text": ("family", "font", "font_ticks", "font_title", "font_legend", "bold"),
            "lines": ("lw", "axw", "ms", "marker", "fill", "edge", "edge_w", "shape_fill", "shape_edge", "shape_edge_w", "cap", "err_style", "smooth", "smooth_unit", "smooth_method"),
            "axes": ("box", "despine", "ticks", "tick_len", "tick_pad", "nticks", "xrot", "grid", "zero"),
            "colors": ("palette",),
            "legend": ("legend", "legend_frame", "legend_ms")}
# a whole look at once: text and lines in pt, size in mm
PRESETS = {"Paper": {"font": 8.0, "font_ticks": 7.0, "font_title": 9.0, "font_legend": 7.0, "lw": 0.75, "axw": 0.6,
                     "ms": 3.5, "cap": 2.0, "tick_len": 3.0, "w_mm": 85.0, "h_mm": 64.0},
           "Poster": {"font": 18.0, "font_ticks": 16.0, "font_title": 22.0, "font_legend": 16.0, "lw": 2.0,
                      "axw": 1.5, "ms": 8.0, "cap": 5.0, "tick_len": 6.0, "w_mm": 160.0, "h_mm": 120.0},
           "Slide": {"font": 14.0, "font_ticks": 12.0, "font_title": 16.0, "font_legend": 12.0, "lw": 1.5, "axw": 1.2,
                     "ms": 6.0, "cap": 4.0, "tick_len": 5.0, "w_mm": 150.0, "h_mm": 95.0},
           "Notebook": {"font": 10.0, "font_ticks": 9.0, "font_title": 11.0, "font_legend": 9.0, "lw": 1.0,
                        "axw": 0.8, "ms": 4.5, "cap": 3.0, "tick_len": 3.5, "w_mm": 120.0, "h_mm": 80.0}}


def look_of(spec: dict, sections=tuple(SECTIONS)) -> dict:
    """The figure's look in these sections (all: everything but its size and what it shows)."""
    out = {}
    for sec in sections:
        for k in SECTIONS[sec]:
            if k in spec:
                out[k] = copy.deepcopy(spec[k])
            elif k in LOOK_DEFAULTS:
                out[k] = LOOK_DEFAULTS[k]
    return out


SMOOTH_METHODS = (("Moving average", "mean"), ("Gaussian", "gauss"), ("Median", "median"))
_TO_S = {"s": 1.0, "ms": 1e-3, "µs": 1e-6, "us": 1e-6, "min": 60.0}


def smooth_points(spec: dict, x, xlabel: str = "") -> int:
    """How many points Smoothing spans on a line with these x: its points as typed, or its time
    (ms) over the spacing of x, read in the unit its x label gives (s when it names none)."""
    v = float(spec.get("smooth") or 0)
    if spec.get("smooth_unit") != "ms":
        return int(round(v))
    x = np.asarray(x, float)
    dx = np.diff(x[np.isfinite(x)])
    dx = np.median(np.abs(dx[dx != 0])) if dx.size else 0
    if not v or not dx:
        return 0
    m = re.search(r"\(([^()]*)\)\s*$", xlabel or "")
    per = _TO_S.get(m.group(1).strip() if m else "s", 1.0)
    return int(round(v / 1000 / (dx * per)))


def smoothed(y, n: int, method: str = "mean") -> np.ndarray:
    """A line smoothed over n neighbouring points, centred on each point, the ends over what there
    is: their mean, a Gaussian-weighted mean (the window ±2 SD) or their median; missing points
    are left out. Under 3: the line as it is."""
    y = np.asarray(y, float)
    n = min(int(n or 0), y.size)
    if n < 3 or y.size < 3:
        return y
    ok = np.isfinite(y)
    if method == "median":
        h = n // 2
        pad = np.concatenate([np.full(h, np.nan), np.where(ok, y, np.nan), np.full(n - 1 - h, np.nan)])
        win = np.lib.stride_tricks.sliding_window_view(pad, n)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            out = np.nanmedian(win, axis=1)
        out[~ok] = np.nan
        return out
    if method == "gauss":
        t = np.arange(n) - (n - 1) / 2
        k = np.exp(-0.5 * (t / (n / 4)) ** 2)
    else:
        k = np.ones(n)
    total = np.convolve(np.where(ok, y, 0.0), k, mode="same")
    count = np.convolve(ok.astype(float), k, mode="same")
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(count > 0, total / np.maximum(count, 1e-12), np.nan)
    out[~ok] = np.nan                                     # a gap stays a gap
    return out


def _box(spec: dict) -> str:
    """"open" (no top or right line), "closed" or "none" (no lines, the ticks stay)."""
    return spec.get("box") or ("open" if spec.get("despine", True) else "closed")


def paint(spec: dict, color, alpha: float = 1.0, edge=None, width: float = 0.0, shape: bool = False,
          wash: bool = False):
    """A marker's or (shape) a bar's, band's, box's or violin's inside and outline, as the figure's
    Fill and Outline say (the markers' or the shapes'): (face, edge, width in pt). `alpha` is the
    opacity it's drawn at; `edge` and `width` its own outline, kept while Outline is None. A shape
    on Solid is opaque, on Light LIGHT; a washed one (wash: a band, a box) keeps its own opacity,
    times LIGHT on Light. An Open circle marker is Fill None. Never both none: then the outline is
    its color."""
    from matplotlib.colors import to_rgba
    pre = "shape_" if shape else ""
    fill, line = spec.get(pre + "fill") or "solid", spec.get(pre + "edge") or "none"
    if not shape and spec.get("marker") == "open":
        fill = "none"
    if shape and not wash:
        alpha = 1.0
    face = "none" if fill == "none" else to_rgba(color, alpha * (LIGHT if fill == "light" else 1.0))
    if line == "none" and fill == "none":
        line = "same"
    if line == "none":
        return face, (edge if edge and width else "none"), (width if edge else 0.0)
    w = float(spec.get(pre + "edge_w") or LOOK_DEFAULTS[pre + "edge_w"])
    return face, to_rgba("#111111" if line == "dark" else color, max(alpha, 0.6) if fill == "none" else 1.0), w


def _marker_kw(spec: dict, color, ms: float, lw: float, alpha: float = 1.0) -> dict:
    """matplotlib's marker keywords for the figure's point shape, filled and outlined (paint)."""
    face, edge, w = paint(spec, color, alpha)
    return {"marker": MARKERS.get(spec.get("marker", "circle"), "o"), "markersize": ms, "markerfacecolor": face,
            "markeredgecolor": edge, "markeredgewidth": w}


def _series_color(spec: dict, given: str, group_color, k: int) -> str:
    """A series' color: its own, else the palette's (when one is picked), else its group's."""
    pal = PALETTES.get(spec.get("palette") or "")
    if given:
        return given
    if pal:
        return pal[k % len(pal)]
    return group_color or PALETTE[k % len(PALETTE)]


FITS = {"": "None", **fitting.MODELS}
FIT_LOOK = {"fit_color": "#c62828", "fit_width": 1.5,    # the fitted curve: its color, width (pt), line
            "fit_style": "dash", "fit_show": [], "fit_where": "tl", "fit_pos": [],   # what's written beside it, where
            "fit_span": "plot", "fit_digits": 4}      # drawn across the whole plot, or just the fitted points; sig. figures
FIT_SPANS = {"plot": "Full axis range", "data": "Fitted range"}
FIT_STYLES = {"dash": "Dashed", "solid": "Solid", "dot": "Dotted"}
FIT_SHOW = {"eq": "Equation", "coef": "Parameters", "p": "p-values", "r2": "R²", "r": "r"}
FIT_WHERE = {"tl": "Upper left", "tr": "Upper right", "bl": "Lower left", "br": "Lower right",
             "custom": "Custom"}   # custom: dragged, fit_pos [x, y] of its top left as shares of the plot
_MPL_STYLE = {"dash": "--", "solid": "-", "dot": ":"}


def fit_R(f) -> float:
    """R: for a straight line, the correlation coefficient (its sign the slope's); for any
    other model, √R² (how well the curve follows the points)."""
    r = float(np.sqrt(max(f.r2, 0.0)))
    if f.model in ("line", "poly") and len(f.params) == 2:
        r *= 1.0 if f.params[1] >= 0 else -1.0
    return r


def fit_R_name(f) -> str:
    """How it's written: r (Pearson's correlation coefficient) for a straight line, R for any other model."""
    return "r" if f.model in ("line", "poly") and len(f.params) == 2 else "R"


def fit_digits(spec: dict) -> int:
    """How many significant figures the fit's equation and coefficients are written to (Fit tab)."""
    try:
        return min(10, max(1, int(spec.get("fit_digits") or FIT_LOOK["fit_digits"])))
    except (TypeError, ValueError):
        return FIT_LOOK["fit_digits"]


def fit_text(spec: dict, f) -> list[str]:
    """What's written by the fitted curve, line by line, as chosen (Fit tab): the function,
    each coefficient ± its standard error, R², R."""
    show = set(spec.get("fit_show") or [])
    sig = fit_digits(spec)
    out = [f.equation_sig(sig)] if "eq" in show else []
    if "coef" in show:
        out += [f"{n} = {v:.{sig}g} ± {e:.2g}" for n, v, e in f.table()]
    if "p" in show:                                   # is each coefficient different from 0?
        from .stats import p_text
        out += [f"{n}: {p_text(p)}" for (n, _, _), p in zip(f.table(), f.pvalues())]
    if "r2" in show:
        out.append(f"R² = {f.r2:.4f}")
    if "r" in show:
        out.append(f"{fit_R_name(f)} = {fit_R(f):.4f}")
    return out


def new_spec(x: str = "", y: str = "", kind: str = "xy") -> dict:
    return {"kind": kind, "series": [new_series(x, y)] if y else [], "title": "", "xlabel": "", "ylabel": "",
            "xlim": [None, None], "ylim": [None, None], "xlog": False, "ylog": False,
            "font": 9.0, "font_ticks": 0.0, "font_title": 0.0, "ticks": "out", "tick_len": 3.5, "tick_pad": 3.5,
            "lw": LINE_PT, "ms": MARK_PT, "grid": False, "legend": "best", "despine": True,
            "zero": False, "fit": "", "fit_degree": 1, "fit_line": 0, "fit_vs": -1, "fit_line_name": "", "fit_vs_name": "",
            "fit_x": [None, None],
            **{k: list(v) if isinstance(v, list) else v for k, v in FIT_LOOK.items()},
            "w_mm": 80.0, "h_mm": 60.0, "points": True}


def new_series(x: str, y: str) -> dict:
    return {"x": x, "y": y, "by_group": True, "style": "markers", "average": "", "color": "", "label": ""}


def clone(spec: dict) -> dict:
    return copy.deepcopy(spec)


_SUB = re.compile(r"(?<![\w$\\])([^\W\d_]+)_(\w+)")


def mathify(text: str) -> str:
    """Plain label text → matplotlib text with true subscripts: "I_B (pA)" → "$\\mathregular{I_{B}}$ (pA)"."""
    if not text or "$" in text:
        return text or ""
    return _SUB.sub(lambda m: f"$\\mathregular{{{m.group(1)}_{{{m.group(2)}}}}}$", text)


def default_label(col: str, data: dict) -> str:
    u = (data.get("units") or {}).get(col, "")
    return f"{col} ({u})" if u else col


def columns_used(spec: dict) -> list[str]:
    out = []
    for s in spec.get("series", []):
        out += [c for c in (s.get("x"), s.get("y")) if c]
    return list(dict.fromkeys(out))


def _xy(data: dict, s: dict):
    cols = data.get("cols") or {}
    y = np.asarray(cols.get(s["y"], []), float)
    x = np.asarray(cols.get(s["x"], []), float) if s.get("x") else np.arange(1, len(y) + 1, dtype=float)
    n = min(len(x), len(y))
    return x[:n], y[:n]


def _groups(data: dict, n: int, by_group: bool):
    groups = list(data.get("groups") or [])[:n]
    if not by_group or len(groups) < n:
        return [("", np.ones(n, bool))]
    names = list(dict.fromkeys(groups))
    g = np.array(groups, object)
    return [(name, g == name) for name in names]


def _average(x, y, how: str):
    ux = np.unique(x[np.isfinite(x)])
    m, e = [], []
    for v in ux:
        yy = y[(x == v) & np.isfinite(y)]
        m.append(yy.mean() if yy.size else np.nan)
        if how == "sd":
            e.append(yy.std(ddof=1) if yy.size > 1 else np.nan)
        elif how == "sem":
            e.append(yy.std(ddof=1) / np.sqrt(yy.size) if yy.size > 1 else np.nan)
        else:
            e.append(np.nan)
    return ux, np.array(m), np.array(e)


_HAVE_FONTS: set[str] = set()


def _families(family: str) -> list[str]:
    """The font asked for, then the ones to fall back on, leaving out any this computer
    doesn't have: matplotlib looks for every name on the list each time it draws text, and
    says so in the console (and looks all over again) for each one it can't find."""
    if not _HAVE_FONTS:
        from matplotlib import font_manager
        _HAVE_FONTS.update(f.name for f in font_manager.fontManager.ttflist)
    names = dict.fromkeys((family, "Arial", "Liberation Sans", "DejaVu Sans"))
    return [n for n in names if n in _HAVE_FONTS] or ["DejaVu Sans"]


DRAW = threading.RLock()            # matplotlib's settings (rc_context) and its text are the whole program's: one
#                                     figure drawn at a time (Single Plot draws its picture off the GUI thread)


def draw(fig, spec: dict, data: dict, ax=None, letter: str = "", rect=None, frame=None) -> None:
    """Draw the figure into a matplotlib Figure (a new axes filling it), into `ax`, or into
    new axes at `rect` ([left, bottom, width, height] as fractions of the Figure: a page of
    several figures; `frame` is then the whole figure's box, the same way, which its legend
    stays inside). Axes take their text sizes and tick marks from the settings in force
    when they're made, so `rect` is the way to put a figure on a page: axes made by the
    caller (`ax`) keep matplotlib's own sizes, not this figure's."""
    import matplotlib as mpl
    spec, data, k = _scaled(spec, data)
    font = float(spec.get("font", 9.0))
    ticks_pt = float(spec.get("font_ticks") or font * 0.9)
    title_pt = float(spec.get("font_title") or font * 1.1)
    legend_pt = float(spec.get("font_legend") or font * 0.85)
    pad = float(spec["tick_pad"]) if spec.get("tick_pad") is not None else 3.5 * k   # tick end to its number, pt
    way = spec.get("ticks", "out")                    # tick marks outside, inside or across the axis
    axw = float(spec.get("axw", LOOK_DEFAULTS["axw"]))
    bold = spec.get("bold", "none")
    family = spec.get("family") or LOOK_DEFAULTS["family"]
    pad_pt = 1.08 * float(mpl.rcParams["font.size"])  # the edge tight_layout leaves, by whoever lays this out after
    # path.simplify off: on a dense min/max trace it drops whole stretches, leaving white columns
    with mpl.rc_context({"path.simplify": False,
                         "font.size": font, "axes.labelsize": font, "axes.titlesize": title_pt,
                         "axes.titleweight": "bold" if bold in ("title", "labels") else "normal",
                         "axes.labelweight": "bold" if bold == "labels" else "normal",
                         "xtick.labelsize": ticks_pt, "ytick.labelsize": ticks_pt,
                         "xtick.direction": way, "ytick.direction": way,
                         "xtick.major.size": float(spec.get("tick_len", 3.5)),
                         "ytick.major.size": float(spec.get("tick_len", 3.5)),
                         "xtick.major.width": axw, "ytick.major.width": axw,
                         "xtick.major.pad": pad, "ytick.major.pad": pad, "axes.labelpad": 4.0 * k,
                         "axes.titlepad": 6.0 * k, "axes.linewidth": axw,
                         "legend.fontsize": legend_pt,
                         "font.family": _families(family),                # the face, by name
                         # (a generic "sans-serif" is looked up when drawn, after this context)
                         "mathtext.default": "regular", "svg.fonttype": "none", "pdf.fonttype": 42}):
        if ax is None and rect is not None:
            ax = fig.add_axes(rect)
        elif ax is None:
            fig.clear()
            ax = fig.add_subplot(111)
        _draw(ax, spec, data, frame, pad_pt)
        if letter:
            ax.text(-0.18, 1.06, letter, transform=ax.transAxes, fontsize=font * 1.4,
                    fontweight="bold", va="bottom", ha="left")


TEXT_KEYS = ("font", "font_ticks", "font_title")


def _base_px(data: dict | None) -> float:
    """The width a chart drew its plain lines on screen (the most common): Lines is theirs."""
    widths = [float(c["width_px"]) for c in (data or {}).get("curves", []) if c.get("width_px")]
    if not widths:
        return 1.0
    import statistics
    return float(statistics.median(widths)) or 1.0


def on_page(spec: dict, data: dict | None = None) -> dict:
    """The figure with its text, lines and tick marks in pt on the page, whatever size it's
    drawn: made from a live chart they scaled with its width (see _scaled); on the Figure Canvas
    they stay put, so the same size prints the same on every figure and resizing one doesn't
    change them. Lines (lw) is then what a plain line prints at; lines the chart drew thicker
    keep their ratio to it. Converted once, at the size it has now (so it looks the same),
    and marked on_page."""
    if spec.get("on_page"):
        return spec
    spec = dict(spec)
    w0, w = spec.get("w0_mm"), spec.get("w_mm")
    k = float(w) / float(w0) if w0 and w else 1.0
    for key in TEXT_KEYS + ("tick_len", "tick_pad"):
        if spec.get(key):
            spec[key] = round(float(spec[key]) * k, 2)
    lw = float(spec.get("lw", LINE_PT) or LINE_PT)
    if data and data.get("curves") and any(c.get("width_px") for c in data["curves"]):
        # as its lines are drawn on screen, at the size it has on the page
        lw = _base_px(data) * float(data.get("pt_px", 0.35)) * lw / float(data.get("lw0", lw) or lw) * k
    spec["lw"] = round(lw, 2)                     # (no lines to measure, a scatter: Line width as it's set)
    spec["on_page"] = True
    return spec


def lay_out(fig, spec: dict) -> None:
    """The plot placed in its figure: tightly round its text, then at least `pad_mm` (left,
    right, top, bottom) from each edge, so figures given the same pads and size (the Figure
    Canvas's Same plot size) have their plots the same size, in the same place."""
    fig.tight_layout()
    pad = spec.get("pad_mm")
    if not pad or len(pad) != 4 or not fig.axes:
        return
    W, H = (float(v) * 25.4 for v in fig.get_size_inches())
    sp = fig.subplotpars
    left, right, top, bottom = (float(v) for v in pad)
    box = dict(left=max(sp.left, left / W), right=min(sp.right, 1 - right / W),
               top=min(sp.top, 1 - top / H), bottom=max(sp.bottom, bottom / H))
    if box["left"] < box["right"] and box["bottom"] < box["top"]:
        fig.subplots_adjust(**box)


READABLE_PT = 8.0                 # a figure sent to the page: its labels print no smaller (unless you set a size)


def arriving(spec: dict, data: dict, w_mm: float, own_text: bool = False) -> dict:
    """A chart's figure as it arrives on the page: `w_mm` wide in the same shape, its text in
    pt on the page (on_page) and its labels at least READABLE_PT. A chart fills the screen, so
    scaled down as a picture its text would print at 3 or 4 pt. own_text: you set the chart's
    text size, so it keeps the pt you set."""
    spec = dict(on_page(spec, data))                  # at the width it was made for: text you set stays as set
    w = float(spec.get("w_mm") or w_mm)
    spec["h_mm"] = round(float(spec.get("h_mm") or 0.75 * w) * float(w_mm) / w, 1)
    spec["w_mm"] = float(w_mm)
    if not own_text and float(spec.get("font") or 0) < READABLE_PT:
        spec = with_text(spec, READABLE_PT)
    return spec


def sent_figure(spec: dict, data: dict, look: dict | None, w_mm: float, h_mm: float | None = None) -> dict:
    """A chart's figure (from_chart) as the Figure Canvas keeps it, sent new or again into a
    figure's place: `w_mm` wide (`h_mm` tall, else in the chart's shape), as arriving, keeping
    the text size set in the chart's look (`look`)."""
    look = look or {}
    own = {**look, **(look.get("fig") or {})}
    spec = arriving(spec, data, float(w_mm), own_text=bool(own.get("font")))
    if h_mm:
        spec["h_mm"] = float(h_mm)
    return spec


def with_text(spec: dict, pt: float) -> dict:
    """The figure with its labels at `pt` on the page (on_page), its numbers and title
    keeping their size against the labels (or Auto)."""
    spec = on_page(spec)
    old = float(spec.get("font") or 9.0)
    spec = dict(spec, font=float(pt))
    for key in ("font_ticks", "font_title"):
        if spec.get(key):
            spec[key] = round(float(spec[key]) * float(pt) / old, 2)
    return spec


def _scaled(spec: dict, data: dict) -> tuple[dict, dict, float]:
    """A figure made from a live chart is designed at the chart's size on screen (w0_mm), so
    its text, lines and markers keep the chart's proportions; drawn at another size (w_mm),
    all of them scale with it, as a picture would. On the page (on_page), only markers do:
    text, lines and ticks stay the pt they're set to."""
    w0 = spec.get("w0_mm")
    if not w0 or not spec.get("w_mm"):
        return spec, data, 1.0
    k = float(spec["w_mm"]) / float(w0)
    if abs(k - 1.0) < 1e-6:
        return spec, data, 1.0
    spec = dict(spec)
    for key in (("ms",) if spec.get("on_page") else TEXT_KEYS + ("font_legend", "tick_len", "tick_pad", "lw", "ms")):
        if spec.get(key):
            spec[key] = float(spec[key]) * k
    data = dict(data)
    if data.get("pt_px"):
        data["pt_px"] = float(data["pt_px"]) * k
    if data.get("lw0"):
        data["lw0"] = float(data["lw0"]) * k
    return spec, data, (1.0 if spec.get("on_page") else k)     # axes, ticks and gaps: pt on the page


def _draw(ax, spec: dict, data: dict, frame=None, pad_pt: float = 10.8) -> None:
    lw, ms = float(spec.get("lw", LINE_PT)), float(spec.get("ms", MARK_PT))
    colors = data.get("colors") or {}
    k = 0
    series = spec.get("series", [])
    if spec.get("kind") == "image":
        _image(ax, data)
        return
    if spec.get("kind") == "bar":
        _bars(ax, spec, data, lw, ms)
    elif spec.get("kind") == "curves":
        _shapes(ax, spec, data)
        _curves(ax, spec, data, lw)
        _marks_and_lines(ax, spec, data, lw)
        if data.get("ymin0") and not spec.get("ylog") and not any(v is not None for v in spec.get("ylim") or []):
            ax.set_ylim(bottom=0)                     # a histogram's counts start at 0
    else:                                             # Y against X: each series
        alpha = float(data.get("alpha") or 1.0)       # the Groups' Opacity, on every line and point
        for s in series:
            x, y = _xy(data, s)
            for gname, m in _groups(data, len(y), s.get("by_group", True)):
                color = _series_color(spec, s.get("color"), colors.get(gname), k)
                k += 1
                label = s.get("label") or (gname if gname and len(series) == 1 else
                                           (f"{s['y']} · {gname}" if gname else s["y"]))
                xs, ys = x[m], y[m]
                if s.get("average"):
                    xs, ys, es = _average(xs, ys, s["average"])
                    how = spec.get("err_style", "bars")
                    if s["average"] in ("sem", "sd") and how == "band":
                        face, edge, w = paint(spec, color, 0.2, shape=True, wash=True)
                        ax.fill_between(xs, ys - es, ys + es, facecolor=face, edgecolor=edge, linewidth=w, zorder=1)
                    elif s["average"] in ("sem", "sd") and how != "none":
                        ax.errorbar(xs, ys, yerr=es, fmt="none", ecolor=color, elinewidth=lw * 0.8, alpha=alpha,
                                    capsize=float(spec.get("cap") or ms * 0.6))
                else:
                    order = np.argsort(xs, kind="stable") if s.get("style") != "markers" else slice(None)
                    xs, ys = xs[order], ys[order]
                st = s.get("style", "markers")
                n = smooth_points(spec, xs, spec.get("xlabel") or data.get("xlabel") or "")
                if n >= 3 and st in ("line", "both"):    # the line smoothed; the points stay where they are
                    ax.plot(xs, smoothed(ys, n, spec.get("smooth_method", "mean")), linestyle="-", linewidth=lw, color=color, alpha=alpha,
                            label=mathify(label))
                    if st == "both":
                        ax.plot(xs, ys, linestyle="none", color=color, alpha=alpha,
                                **_marker_kw(spec, color, ms, lw))
                else:
                    kw = _marker_kw(spec, color, ms, lw) if st in ("markers", "both") else {"marker": None}
                    ax.plot(xs, ys, linestyle="-" if st in ("line", "both") else "none", linewidth=lw,
                            color=color, alpha=alpha, label=mathify(label), **kw)
    if spec.get("xlog") and spec.get("kind") != "bar":
        ax.set_xscale("log")
    if spec.get("fit") and spec.get("kind") != "bar":     # after what it fits: the curve doesn't move the axes
        got = do_fit(spec, data)
        if got is not None:
            _, f, x = got
            xl, yl = ax.get_xlim(), ax.get_ylim()
            lim = [v for v in (spec.get("xlim") or [None, None])]
            lo, hi = (lim[0] if lim[0] is not None else xl[0], lim[1] if lim[1] is not None else xl[1]) \
                if spec.get("fit_span", "plot") == "plot" else (np.nanmin(x), np.nanmax(x))
            xs = np.geomspace(lo, hi, 300) if spec.get("xlog") and lo > 0 else np.linspace(lo, hi, 300)
            color = spec.get("fit_color") or FIT_LOOK["fit_color"]
            ax.plot(xs, f.predict(xs), _MPL_STYLE.get(spec.get("fit_style"), "--"), color=color,
                    linewidth=float(spec.get("fit_width", FIT_LOOK["fit_width"])), zorder=8, label="fit")
            ax.set_xlim(xl)                           # the curve doesn't move the axes
            ax.set_ylim(yl)
            text = fit_text(spec, f)
            if text:
                where, pos = spec.get("fit_where", "tl"), list(spec.get("fit_pos") or [])
                if where == "custom" and len(pos) == 2:
                    xy, where = (pos[0], 1 - pos[1]), "tl"
                else:
                    where = "tl" if where == "custom" else where
                    xy = (0.97 if "r" in where else 0.03, 0.03 if "b" in where else 0.97)
                ax.text(*xy, "\n".join(text),
                        transform=ax.transAxes, ha="right" if "r" in where else "left",
                        va="bottom" if "b" in where else "top", color=color, zorder=9,
                        fontsize=float(spec.get("font", 9) or 9) * 0.9,
                        bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.8, "pad": 2})
    if spec.get("ylog"):
        ax.set_yscale("log")
    if spec.get("zero"):
        ax.axhline(0, color="0.6", linewidth=0.6, zorder=0)
        if spec.get("kind") != "bar":
            ax.axvline(0, color="0.6", linewidth=0.6, zorder=0)
    first = series[0] if series else {}
    if spec.get("kind") == "curves":
        first = {}
    xl = spec.get("xlabel") or data.get("xlabel") or ("" if data.get("own_labels") else    # (a DataPad chart's: none is none)
                                default_label(first.get("x"), data) if first.get("x") else
                                ("" if spec.get("kind") == "bar" else "Trial"))
    yl = spec.get("ylabel") or data.get("ylabel") or (default_label(first.get("y"), data) if first.get("y") else "")
    ax.set_xlabel(mathify(xl))
    ax.set_ylabel(mathify(yl))
    if spec.get("title"):
        ax.set_title(mathify(spec["title"]))
    for lim, setter in ((spec.get("xlim"), ax.set_xlim), (spec.get("ylim"), ax.set_ylim)):
        if lim and any(v is not None for v in lim):
            setter(*[v if v is not None else None for v in lim])
    for key, axis_, log in (("xticks", ax.xaxis, spec.get("xlog")), ("yticks", ax.yaxis, spec.get("ylog"))):
        if data.get(key) and data.get(key + "_text") and not log:     # its named ticks, each with its name
            axis_.set_ticks(data[key], data[key + "_text"])
            continue
        if data.get(key) and not log:                     # a live chart's own tick numbers
            lo_, hi_ = sorted((ax.get_xlim() if key == "xticks" else ax.get_ylim()))
            vals = [v for v in data[key] if lo_ - 1e-9 * abs(hi_ - lo_) <= v <= hi_ + 1e-9 * abs(hi_ - lo_)]
            if len(vals) >= 2:
                axis_.set_ticks(_ticks_that_fit(ax, vals, key == "xticks"))
    if spec.get("nticks"):                                # about this many numbers along each axis
        for axis_, log in ((ax.xaxis, spec.get("xlog")), (ax.yaxis, spec.get("ylog"))):
            if not log and not (spec.get("kind") == "bar" and axis_ is ax.xaxis):
                axis_.set_major_locator(_about_ticks(int(spec["nticks"])))
    rot = float(spec.get("xrot") or 0)
    if rot:                                               # the x tick labels turned, each ending at its tick
        ax.xaxis.set_tick_params(labelrotation=rot)
        for lab in ax.get_xticklabels():
            lab.set_horizontalalignment("center" if rot >= 90 else "right")
            lab.set_rotation_mode("default" if rot >= 90 else "anchor")
    grid = spec.get("grid")
    if grid:                                              # True (as before): both ways
        ax.grid(True, axis="y" if grid == "y" else "both", linewidth=0.4, alpha=0.5)
    box = _box(spec)
    for side, sp in ax.spines.items():
        sp.set_visible(box == "closed" or (box == "open" and side in ("left", "bottom")))
        sp.set_linewidth(float(spec.get("axw", LOOK_DEFAULTS["axw"])))
    if data.get("scalebar") is not None:
        _scale_bar(ax, spec, data)
    _color_bar(ax, spec, data)
    _twin_axis(ax, spec, data)
    _legend(ax, spec, frame, pad_pt, data.get("legend"), _mark_pt(data))


def _about_ticks(n: int):
    """A matplotlib locator for Number of ticks: the numbers chartstyle.nice_ticks puts across the
    axis as it's shown, the same ones the chart on screen has."""
    from matplotlib.ticker import Locator
    from .chartstyle import nice_ticks

    class About(Locator):
        def __call__(self):
            return self.tick_values(*self.axis.get_view_interval())

        def tick_values(self, vmin, vmax):
            return np.array(nice_ticks(vmin, vmax, n) or sorted((vmin, vmax)))
    return About()


def _twin_axis(ax, spec: dict, data: dict) -> None:
    """A DataPad chart's second unit up the right (data["y2"]: {label, a, b, ticks}): what's
    drawn in it sits on the left axis's scale at a·v + b, so the right axis is that scale undone."""
    y2 = data.get("y2")
    if not y2 or spec.get("ylog") or not y2.get("a"):
        return
    a, b = float(y2["a"]), float(y2.get("b") or 0.0)
    lo, hi = ax.get_ylim()
    ax2 = ax.twinx()
    ax2.set_ylim((lo - b) / a, (hi - b) / a)
    ax2.set_ylabel(mathify(y2.get("label") or ""))
    lo2, hi2 = sorted(ax2.get_ylim())
    vals = [v for v in y2.get("ticks") or [] if lo2 - 1e-9 * (hi2 - lo2) <= v <= hi2 + 1e-9 * (hi2 - lo2)]
    if len(vals) >= 2:                                   # the live chart's own numbers
        ax2.yaxis.set_ticks(vals)
    box = _box(spec)
    for side, sp in ax2.spines.items():
        sp.set_visible(side == "right" or box == "closed")
        sp.set_linewidth(float(spec.get("axw", LOOK_DEFAULTS["axw"])))
    ax.spines["right"].set_visible(False)              # (the twin draws it)


def _legend_handles(entries: list[dict], spec: dict, mark_pt: float | None = None) -> list:
    """A chart's own legend entries (padscene.legend_entries) as matplotlib handles: a marker, a line or a patch.
    mark_pt: the plot's points' diameter as drawn, which its markers match on Auto."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    ms = float(spec.get("legend_ms") or mark_pt or legend_ms(spec))
    lw = float(spec.get("lw") or LINE_PT)
    out = []
    for e in entries:
        if e.get("patch"):
            face, edge, w = paint(spec, e["patch"])
            out.append(Patch(facecolor=face, edgecolor=edge, linewidth=w))
        elif e.get("line"):
            out.append(Line2D([], [], color=e["line"], linewidth=lw, linestyle="--" if e.get("dash") else "-",
                              marker=_SYMBOLS.get(e["marker"], "o") if e.get("marker") else None, markersize=ms))
        else:
            filled = e.get("filled", True)
            own = (_ink(e.get("edge") or e.get("color") or "#333333"), 0.8 if (e.get("edge") or not filled) else 0)
            face, edge, w = paint(spec, _ink(e.get("color")), 1.0, *own)
            out.append(Line2D([], [], linestyle="none", marker=_SYMBOLS.get(e.get("marker") or "o", "o"),
                              markersize=ms, markerfacecolor=face if filled else "none",
                              markeredgecolor=edge, markeredgewidth=w))
    return out


def legend_ms(spec: dict) -> float:
    """A legend marker's diameter, in pt: Legend's Marker size, or on Auto the plot's markers'."""
    return float(spec.get("legend_ms") or spec.get("ms") or MARK_PT)


def _legend(ax, spec: dict, frame=None, pad_pt: float = 10.8, entries: list | None = None,
            mark_pt: float | None = None) -> None:
    """The legend. One that fits in the figure's height is drawn as it always was. A longer one
    stays in the figure (`frame`, see draw; or all of the Figure), `pad_pt` from its edge, where
    the layout doesn't move for it: in columns when they all fit across the plot (three quarters
    of it; outside, 0.4 of the figure), and when they don't, one column of the first entries
    with a last line saying how many more there are."""
    leg = spec.get("legend", "best")
    if entries is not None:                               # the chart's own legend, as it was arranged there
        handles, labels = _legend_handles(entries, spec, mark_pt), [mathify(e.get("name", "")) for e in entries]
        if leg == "off" or not labels:
            return
        if leg == "best":                                 # Automatic: beside the plot, as the chart shows it
            leg = "outside"
    else:
        handles, labels = ax.get_legend_handles_labels()
        if leg == "off" or len(labels) < 2:
            return
    kw = {"frameon": bool(spec.get("legend_frame")), "loc": leg}
    if entries is None and spec.get("legend_ms"):         # the figure's own series: their markers scaled to it
        kw["markerscale"] = legend_ms(spec) / float(spec.get("ms") or MARK_PT)
    if leg == "outside":
        kw.update(loc="upper left", bbox_to_anchor=(1.02, 1))
    elif leg == "custom":                                 # dragged on the chart: its top-left corner there
        pos = [v for v in (spec.get("legend_pos") or []) if v is not None]
        fx, fy = (float(pos[0]), float(pos[1])) if len(pos) == 2 else (0.03, 0.03)
        kw.update(loc="upper left", bbox_to_anchor=(fx, 1.0 - fy), borderaxespad=0.0)
    cols = max(1, min(3, int(spec.get("legend_cols") or 1)))
    if cols > 1:                                          # spread into columns on the chart
        ax.legend(handles, labels, ncols=cols, **kw)
        return
    import matplotlib as mpl
    fig = ax.figure
    em = float(mpl.rcParams["legend.fontsize"]) * fig.dpi / 72.0      # px; a row is about 1.5 of it tall

    def rows_in(px: float) -> int:
        return max(1, int((px / em - 0.5) / 1.5))

    n = len(labels)
    if n > rows_in(0.6 * ax.bbox.height) and frame is None and ax.get_subplotspec() is not None:
        # Filling its Figure, the plot sits where the layout puts it under the title and over the
        # axis text: laid out now to know (and again by whoever draws, as it always was).
        fig.tight_layout(pad=pad_pt / float(mpl.rcParams["font.size"]))
    x0, y0, w, h = frame or (0.0, 0.0, 1.0, 1.0)
    pad = pad_pt * fig.dpi / 72.0
    bottom, top = y0 * fig.bbox.height + pad, (y0 + h) * fig.bbox.height - pad
    mid = (ax.bbox.y0 + ax.bbox.y1) / 2
    hang, stand, about = ax.bbox.y1 - bottom, top - ax.bbox.y0, 2 * min(mid - bottom, top - mid)
    tall = (hang if leg == "outside" or leg.startswith("upper") else stand if leg.startswith("lower")
            else min(hang, stand, about))                 # "best" may put it at the top, the bottom or between
    rows = rows_in(tall - 0.5 * em)                       # it sits half a letter in from the plot's edge
    if n <= rows:
        ax.legend(handles, labels, **kw)
        return
    from matplotlib.cbook import is_math_text
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import text_to_path
    prop = FontProperties(size=em)                        # widths in px, for sizes in px
    text_w = max(text_to_path.get_text_width_height_descent(t, prop, is_math_text(t))[0] for t in labels)
    cols = -(-n // rows)
    room = 0.4 * w * fig.bbox.width if leg == "outside" else 0.75 * ax.bbox.width
    if cols * (text_w + 4.8 * em) - 1.2 * em <= room:     # a column: the sample, its gap, the text, the gap to the next
        ax.legend(handles, labels, ncols=cols, **kw)
        return
    from matplotlib.lines import Line2D
    keep = max(1, rows - 1)                               # too many to show: the first ones, and how many more
    ax.legend(handles[:keep] + [Line2D([], [], linestyle="none")],
              labels[:keep] + [f"and {n - keep} more"], **kw)


def _ticks_that_fit(ax, vals: list, along_x: bool) -> list:
    """A chart's tick numbers, thinned until they have room at this figure's size: the chart
    chose them for its size on screen, and a figure that's smaller, or whose text was made
    bigger, would print them over each other. Every 2nd, 5th, 10th… is kept, the round ones
    (40, 60, 80, not 30, 50, 70)."""
    import matplotlib as mpl
    vals = sorted(float(v) for v in vals)
    if len(vals) < 3:
        return vals
    try:
        pt = float(mpl.rcParams["xtick.labelsize" if along_x else "ytick.labelsize"])
        box = ax.get_position()
        fw, fh = ax.figure.get_size_inches()
        lo, hi = sorted(ax.get_xlim() if along_x else ax.get_ylim())
    except (TypeError, ValueError):
        return vals
    length = (box.width * fw if along_x else box.height * fh) * 72.0      # the axis, in pt
    step = float(np.median(np.diff(vals)))
    if not (hi > lo and length > 0 and step > 0):
        return vals
    # what a number needs: across, its widest text and a gap; up the axis, a line of text
    need = (max(len(f"{v:g}") for v in vals) * 0.6 + 0.8) * pt if along_x else 1.3 * pt
    room = length * step / (hi - lo)                                      # pt from one tick to the next
    if room >= need:
        return vals
    k = next((k for k in (2, 5, 10, 20, 50, 100) if room * k >= need), 100)
    keep = [v for v in vals if abs(v / (step * k) - round(v / (step * k))) < 1e-6]
    if len(keep) < 2:
        keep = vals[::k]
    return keep if len(keep) >= 2 else [vals[0], vals[-1]]


def color_key(spec: dict, data: dict) -> list[tuple[str, str]]:
    """What a figure's colors stand for, in order: [(group, "#hex")]. A chart's figure says
    (data["key"]); else its lines' colors, each once, with the names they have; a figure of
    DataPad columns: its groups, in the colors they're drawn in."""
    if data.get("key"):
        return [(str(n), str(c)) for n, c in data["key"]]
    out: dict[str, str] = {}
    if spec.get("kind") == "curves":
        for c in [*data.get("errorbars", []), *data.get("curves", [])]:
            if c.get("color") and (c["color"] not in out or not out[c["color"]]):
                out[c["color"]] = c.get("name", "")
        return [(n, c) for c, n in out.items()]
    colors = data.get("colors") or {}
    for s in spec.get("series", [])[:1]:
        _, y = _xy(data, s)
        return [(g, _series_color(spec, s.get("color"), colors.get(g), k))
                for k, (g, _) in enumerate(_groups(data, len(y), spec.get("kind") == "bar" or s.get("by_group", True)))
                if g]
    return []


def short_names(names: list[str]) -> list[str]:
    """The names without the words they all start and end with: "Pulse of 6 V, 1000 ms" and
    "Pulse of 100 mV, 1000 ms" are "6 V" and "100 mV". As they are when that leaves one empty."""
    words = [n.split() for n in names]
    if len(words) < 2:
        return list(names)
    a = 0
    while all(len(w) > a and w[a] == words[0][a] for w in words):
        a += 1
    b = 0
    while all(len(w) - a > b and w[-1 - b] == words[0][-1 - b] for w in words):
        b += 1
    out = [" ".join(w[a:len(w) - b]).strip(" ,;:") for w in words]
    return out if all(out) else list(names)


def key_labels(spec: dict, names: list[str], room: int) -> list[tuple[float, str]]:
    """The color bar's labels: [(place along the groups, 0 the first to len(names) - 1 the last,
    text)]. Automatic: the groups' names (short_names), as many as there's room for, spread
    evenly; your own (colorbar_text, commas between): one for each group when there are as many,
    else spread evenly from the first group to the last (two: the ends)."""
    n, how = len(names), spec.get("colorbar_labels") or "auto"
    if how == "none" or not n:
        return []
    if how == "own":
        own = [t.strip() for t in re.split(r"[,\n]", spec.get("colorbar_text") or "") if t.strip()]
        at = np.linspace(0, n - 1, len(own)) if len(own) > 1 else [(n - 1) / 2]
        return [(float(p), t) for p, t in zip(at, own)]
    short = short_names(names)
    if how == "ends":
        return [(0.0, short[0]), (float(n - 1), short[-1])] if n > 1 else [(0.0, short[0])]
    idx = sorted({int(round(v)) for v in np.linspace(0, n - 1, min(n, max(2, room)))})
    return [(float(i), short[i]) for i in idx if short[i]]


def _color_bar(ax, spec: dict, data: dict) -> None:
    """The color bar: the groups' colors as a bar (a trial each, first group to last) with labels,
    right of the plot (first group on top) or inside it in a corner (first group on the left)."""
    where = spec.get("colorbar") or "off"
    key = color_key(spec, data)
    if where not in COLORBARS or where == "off" or len(key) < 2:
        return
    import matplotlib as mpl
    n = len(key)
    pt = float(mpl.rcParams["legend.fontsize"])
    axw = float(spec.get("axw", LOOK_DEFAULTS["axw"]))
    upright = where == "right"
    if upright:
        cax = ax.inset_axes([1.04, 0.0, 0.05, 1.0])
    else:
        w, h = 0.36, 0.045
        cax = ax.inset_axes([0.05 if "left" in where else 0.95 - w, 0.86 if "upper" in where else 0.14, w, h])
    for i, (_, c) in enumerate(key):                   # a trial each: every one its own object in a PDF
        (cax.axhspan if upright else cax.axvspan)(i, i + 1, color=c, linewidth=0)
    labels = key_labels(spec, [name for name, _ in key], 16 if upright else 4)
    at, text = [p + 0.5 for p, _ in labels], [mathify(t) for _, t in labels]
    if upright:
        cax.set_ylim(n, 0)
        cax.set_xticks([])
        cax.yaxis.tick_right()
        cax.set_yticks(at, text)
    else:
        cax.set_xlim(0, n)
        cax.set_yticks([])
        cax.set_xticks(at, text)
    cax.tick_params(labelsize=pt, length=2, width=axw, pad=2)
    cax.set_facecolor("none")
    for sp in cax.spines.values():
        sp.set_linewidth(axw)
    if spec.get("colorbar_title"):
        cax.set_title(mathify(spec["colorbar_title"]), fontsize=pt, pad=3, fontweight="normal",
                      loc="left" if upright else "center")


def _bars(ax, spec, data, lw, ms):
    colors = data.get("colors") or {}
    series = spec.get("series", [])
    names = []
    width = 0.8 / max(1, len(series))
    for j, s in enumerate(series):
        _, y = _xy(data, s)
        groups = _groups(data, len(y), True)
        names = [g or "All" for g, _ in groups]
        for k, (g, m) in enumerate(groups):
            yy = y[m]
            yy = yy[np.isfinite(yy)]
            mean = yy.mean() if yy.size else np.nan
            how = s.get("average") or "sem"
            err = (yy.std(ddof=1) / (np.sqrt(yy.size) if how == "sem" else 1)) if yy.size > 1 else np.nan
            color = _series_color(spec, s.get("color"), colors.get(g), k)
            xpos = k + (j - (len(series) - 1) / 2) * width
            face, edge, w = paint(spec, color, 1.0, shape=True)
            ax.bar(xpos, mean, width * 0.9, color=face, edgecolor=edge, linewidth=w,
                   label=mathify(s.get("label") or s["y"]) if k == 0 and len(series) > 1 else None)
            if how in ("sem", "sd") and spec.get("err_style", "bars") != "none":
                ax.errorbar(xpos, mean, yerr=err, fmt="none", ecolor="0.15", elinewidth=lw * 0.8,
                            capsize=float(spec.get("cap") or ms * 0.8))
            if spec.get("points", True) and yy.size and spec.get("marker", "circle") != "none":
                jitter = (np.random.default_rng(k).random(yy.size) - 0.5) * width * 0.4
                ax.plot(xpos + jitter, yy, linestyle="none", color="0.15",
                        **_marker_kw(spec, "0.15", ms * 0.6, lw))
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels([mathify(n) for n in names])


INK, SURFACE = "#262626", "#ffffff"           # a DataPad chart's "ink" and "surface" (padscene) on paper


def _ink(c, default: str = "#888888") -> str:
    return {"ink": INK, "surface": SURFACE}.get(c, c) or default


def _shapes(ax, spec, data):
    """A DataPad chart's bars (a group's mean, a histogram's bins), boxes and violins (padscene)."""
    from matplotlib.patches import Polygon, Rectangle
    pt_px = float(data.get("pt_px", 0.75))
    for r in data.get("rects", []):
        gap = float(r.get("gap") or 0)
        face, edge, w = paint(spec, _ink(r.get("color")), float(r.get("alpha", 1.0)), SURFACE, gap * pt_px * 0.5,
                              shape=True, wash=bool(r.get("wash")))
        for x0, x1, y0, y1 in zip(r["x0"], r["x1"], r["y0"], r["y1"]):
            if None in (x0, x1, y0, y1):
                continue
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=face, zorder=2,
                                   edgecolor=edge, linewidth=w))
    for g in data.get("polys", []):
        xy = np.column_stack([np.asarray(g["x"], float), np.asarray(g["y"], float)])
        face, edge, w = paint(spec, _ink(g.get("color")), float(g.get("alpha", 1.0)),
                              _ink(g.get("edge"), "") if g.get("edge") else None, float(g.get("width") or 0) * pt_px,
                              shape=True, wash=bool(g.get("wash")))
        ax.add_patch(Polygon(xy, closed=True, facecolor=face, edgecolor=edge, linewidth=w, zorder=3))
    for n in data.get("notes", []):                   # words on the plot: a test's p over its bracket
        ax.annotate(n["text"], (n["x"], n["y"]), xytext=(0, 2), textcoords="offset points", ha="center",
                    va="bottom", color=_ink(n.get("color", "ink")), fontsize=float(spec.get("font_ticks") or float(spec.get("font") or 9) * 0.9), zorder=5)
    if data.get("rects") or data.get("polys"):
        ax.autoscale_view()


def _curves(ax, spec, data, lw):
    """A chart's lines, as they were when it was made a figure (and the shaded bands
    around its averages)."""
    for f in data.get("fills", []):
        face, edge, w = paint(spec, f.get("color") or "#888888", float(f.get("alpha", 0.2)), shape=True, wash=True)
        ax.fill_between(np.asarray(f["x"], float), np.asarray(f["lo"], float), np.asarray(f["hi"], float),
                        facecolor=face, edgecolor=edge, linewidth=w, zorder=1)
    for k, c in enumerate(data.get("curves", [])):
        x, y = np.asarray(c["x"], float), np.asarray(c["y"], float)
        st = "o" if c.get("points") else None
        if "width_px" in c and spec.get("on_page"):   # Lines is a plain line's; thicker ones keep their ratio
            width = lw * float(c["width_px"]) / _base_px(data)
        elif "width_px" in c:                     # as on screen; Lines (lw) scales from what it was then
            width = c["width_px"] * float(data.get("pt_px", 0.35)) * lw / float(data.get("lw0", lw) or lw)
        else:                                     # an older figure
            width = lw * c.get("width", 1.0)
        if not c.get("points"):
            y = smoothed(y, smooth_points(spec, x, spec.get("xlabel") or data.get("xlabel") or ""),
                         spec.get("smooth_method", "mean"))       # Smooth lines (Off: as drawn)
        color = _ink(c.get("color"), "") or PALETTE[k % len(PALETTE)]
        face, edge, w = paint(spec, color) if st else ("none", "none", 0)
        ax.plot(x, y, color=color, linewidth=width,
                alpha=float(c.get("alpha", 1.0)), marker=st, markersize=float(spec.get("ms", 4)),
                linestyle="none" if c.get("points") else "-", markerfacecolor=face, markeredgecolor=edge,
                markeredgewidth=w, label=mathify(c.get("name", "")) or None)


def _scale_bar(ax, spec, data) -> None:
    """The chart's scale bar in place of its axes: an L just outside the plot's bottom left
    corner, a round length of each unit, labelled."""
    sb = data["scalebar"]
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.grid(False)
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
    xl = sb["dx"] / (x1 - x0) if sb.get("dx") and x1 > x0 else 0.0
    yl = sb["dy"] / (y1 - y0) if sb.get("dy") and y1 > y0 else 0.0
    gx, gy = sb.get("gap", (0.0, 0.0))                   # where it was dragged to on the chart
    c0, c1 = -0.02 + gx, -0.03 + gy
    width = 2.5 * float(data.get("pt_px", 0.75))
    size = float(spec.get("font", 9.0)) * 0.85
    kw = dict(transform=ax.transAxes, clip_on=False, color="black", linewidth=width, solid_capstyle="butt")
    if xl:
        ax.plot([c0, c0 + xl], [c1, c1], **kw)
        ax.text(c0 + xl / 2, c1 - 0.015, sb.get("x_text", ""), transform=ax.transAxes, ha="center", va="top",
                fontsize=size, fontweight="bold")
    if yl:
        ax.plot([c0, c0], [c1, c1 + yl], **kw)
        ax.text(c0 - 0.015, c1 + yl / 2, sb.get("y_text", ""), transform=ax.transAxes, ha="right", va="center",
                rotation=90, fontsize=size, fontweight="bold")


def _mark_pt(data: dict, m: dict | None = None) -> float | None:
    """The diameter a chart's points (`m`, else its first ones) are drawn at, in pt. None: it has none."""
    m = m or next(iter(data.get("marks") or []), None)
    if m is None:
        return None
    size = float(m.get("size", 7.0)) * float(data.get("pt_px", 0.75))   # screen pixels to points
    return max(size, MIN_MARK_PT)                     # a raster's dots, shrunk with the chart: still there in print


def _marks_and_lines(ax, spec, data, lw):
    """A chart's spike markers (each its unit's color and shape) and levels across (the threshold)."""
    for b in data.get("bands", []):                   # bars a fixed width on the page, as the raster's group colors
        from matplotlib.transforms import ScaledTranslation
        w = float(b.get("w_px", 6.0)) * float(data.get("pt_px", 0.75))     # screen pixels to points
        tr = ax.transData + ScaledTranslation(w / 2 / 72, 0, ax.figure.dpi_scale_trans)
        for x0, y0, h, c in zip(b["x0"], b["y0"], b["h"], b["colors"]):
            ax.plot([x0, x0], [y0, y0 + h], color=c, linewidth=w, solid_capstyle="butt", transform=tr, zorder=5)
    for m in data.get("marks", []):
        sym = np.asarray(m.get("symbols", []), object)
        x, y = np.asarray(m["x"], float), np.asarray(m["y"], float)
        cols, alphas = m.get("colors", []), m.get("alpha", [])
        size = _mark_pt(data, m)
        for s_ in (set(sym.tolist()) if len(sym) else {"o"}):
            k = np.flatnonzero(sym == s_) if len(sym) else np.arange(len(x))
            from matplotlib.colors import to_rgba
            rgba = [to_rgba(_ink(cols[i], "#d9822b") if i < len(cols) else "#d9822b", alphas[i] if i < len(alphas) else 1.0)
                    for i in k]
            filled = m.get("filled") or []
            edges = m.get("edges") or []
            if (spec.get("fill") or "solid") != "solid" or (spec.get("edge") or "none") != "none" \
                    or spec.get("marker") == "open":        # the figure's Fill and Line, on every point
                got = [paint(spec, c[:3], c[3]) for c in rgba]
                got = [(g[0] if (filled[i] if i < len(filled) else True) else "none",) + g[1:]
                       for g, i in zip(got, k)]           # a row left out stays hollow
                ax.scatter(x[k], y[k], s=size ** 2, c=[g[0] for g in got], edgecolors=[g[1] for g in got],
                           marker=_SYMBOLS.get(s_, "o"), linewidths=[g[2] for g in got], zorder=5)
                continue
            if not filled and not edges:
                ax.scatter(x[k], y[k], s=size ** 2, c=rgba, marker=_SYMBOLS.get(s_, "o"), linewidths=0, zorder=5)
                continue
            # a DataPad chart's points (padscene): filled, with a thin ring of the paper round each so
            # crowded ones stay apart, or hollow (a row left out), or edged in ink (a point typed in)
            face = [rgba[j] if (filled[i] if i < len(filled) else True) else "none" for j, i in enumerate(k)]
            edge = [_ink(edges[i]) if i < len(edges) and edges[i] else (SURFACE if m.get("ring", True) else "none")
                    for i in k]
            width = [0.9 * float(data.get("pt_px", 0.75)) * (1.5 if i < len(filled) and not filled[i] else 1.0)
                     for i in k]
            ax.scatter(x[k], y[k], s=size ** 2, c=face, edgecolors=edge, marker=_SYMBOLS.get(s_, "o"),
                       linewidths=width, zorder=5)
    for e in data.get("errorbars", []):              # a group's average, ± its spread both ways (the HTML
        size = float(e.get("size", 12.0)) * float(data.get("pt_px", 0.75))   # front end's measure charts)
        ex = [float(v) for v in e["ex"]] if any(e.get("ex") or []) else None
        ey = [float(v) for v in e["ey"]] if any(e.get("ey") or []) else None
        # the bars and their caps, then the points over them: drawn as one, the points' edge width
        # (none) was the caps' too, so no cap ever showed
        color = e.get("color") or "#333333"
        ax.errorbar(e["x"], e["y"], xerr=ex, yerr=ey, fmt="none", ecolor=color, elinewidth=lw * 0.8,
                    capsize=float(spec.get("cap") or size * 0.4), capthick=lw * 0.8, zorder=6)
        ax.plot(e["x"], e["y"], linestyle="none", color=color, zorder=6,
                **{**_marker_kw(spec, color, size, lw), "marker": "o"}, label=mathify(e.get("name", "")) or None)
    lo, hi = spec.get("ylim") or [None, None]
    if lo is not None and hi is not None and lo > hi:     # an axis drawn top down (a raster's)
        lo, hi = hi, lo
    if lo is None or hi is None:                      # automatic: a level off the traces doesn't stretch the axis
        d0, d1 = ax.get_ylim()
        pad = 0.05 * (d1 - d0)
        lo = d0 - pad if lo is None else lo
        hi = d1 + pad if hi is None else hi
    for ln in data.get("lines", []):
        if (lo is not None and ln["y"] < lo) or (hi is not None and ln["y"] > hi):
            continue                                  # off the plot: no line, and no label out in the margin
        ax.axhline(ln["y"], color=ln.get("color") or "#c62828", linewidth=lw * 0.8,
                   linestyle="--" if ln.get("dash") else "-", zorder=4)
        if ln.get("label"):
            ax.annotate(ln["label"], xy=(1, ln["y"]), xycoords=("axes fraction", "data"), ha="right",
                        va="bottom", color=ln.get("color") or "#c62828", fontsize=float(spec.get("font", 9)) * 0.85,
                        annotation_clip=True)


def _image(ax, data):
    """An image put on the Figure Canvas (kept as PNG bytes, base64)."""
    import base64
    import io as _io
    from matplotlib import image as mimg
    arr = mimg.imread(_io.BytesIO(base64.b64decode(data.get("png", ""))), format="png")
    ax.imshow(arr, interpolation="lanczos")
    ax.set_axis_off()


def _decimate(x: np.ndarray, y: np.ndarray, n: int = 4000) -> tuple[np.ndarray, np.ndarray]:
    """At most about 2n points, by largest-triangle-three-buckets: the samples cut into 2n
    stretches, and from each the one sample that makes the biggest triangle with the averages
    of the stretches on either side, so the line looks like the recording and spikes keep their
    height. (Plain LTTB uses the point already picked on the left, one stretch at a time; the
    left stretch's average lets every stretch be worked out at once: a loop took 50 ms a trace.)"""
    m = 2 * n
    if len(x) <= m:
        return x, y
    x, y = np.asarray(x, float), np.asarray(y, float)
    edges = np.linspace(0, len(x), m + 1).astype(int)
    starts, widths = edges[:-1], np.diff(edges)       # (more than m samples: every stretch has some)
    k = np.arange(int(widths.max()))
    got = np.zeros(m, bool)
    # each stretch's average point; nothing there (all gap) leaves it NaN
    mx, my = np.full(m, np.nan), np.full(m, np.nan)
    for s in range(0, m, 256):                        # in batches, to stay small in memory
        a, w = starts[s:s + 256], widths[s:s + 256]
        idx = np.minimum(a[:, None] + k, len(y) - 1)
        inside = k < w[:, None]
        ok = inside & np.isfinite(y[idx])
        cnt = ok.sum(axis=1)
        got[s:s + 256] = cnt > 0
        with np.errstate(invalid="ignore", divide="ignore"):
            mx[s:s + 256] = np.where(ok, x[idx], 0).sum(axis=1) / cnt
            my[s:s + 256] = np.where(ok, y[idx], 0).sum(axis=1) / cnt
    # the neighbours: the stretch's own average where one is missing (an end, or a gap)
    ax_, ay_ = np.r_[mx[:1], mx[:-1]], np.r_[my[:1], my[:-1]]
    cx_, cy_ = np.r_[mx[1:], mx[-1:]], np.r_[my[1:], my[-1:]]
    bad = ~np.isfinite(ax_)
    ax_[bad], ay_[bad] = mx[bad], my[bad]
    bad = ~np.isfinite(cx_)
    cx_[bad], cy_[bad] = mx[bad], my[bad]
    at = starts.copy()
    for s in range(0, m, 256):
        sl = slice(s, s + 256)
        a, w = starts[sl], widths[sl]
        idx = np.minimum(a[:, None] + k, len(y) - 1)
        bx, by = x[idx], y[idx]
        area = np.abs((ax_[sl, None] - cx_[sl, None]) * (by - ay_[sl, None])
                      - (ax_[sl, None] - bx) * (cy_[sl, None] - ay_[sl, None]))
        area = np.where((k < w[:, None]) & np.isfinite(by), area, -np.inf)
        at[sl] = a + np.argmax(np.nan_to_num(area, nan=-np.inf, posinf=-np.inf), axis=1)
    at[0], at[-1] = (0 if np.isfinite(y[0]) else at[0]), (len(y) - 1 if np.isfinite(y[-1]) else at[-1])
    ys = y[at]
    ys[~got] = np.nan                                 # a stretch of nothing: a gap in the line
    return x[at], ys


def _stepped(it, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """A curve the chart draws in steps (a rate, a histogram: the bins' edges, one more x than
    y) as the corners it draws, so a plain line through them looks the same."""
    opts = getattr(it, "opts", None) or {}
    x, y = np.asarray(x, float), np.asarray(y, float)
    if opts.get("stepMode") in ("center", True) and len(x) == len(y) + 1 and len(y):
        return np.repeat(x, 2)[1:-1], np.repeat(y, 2)
    return x, y


def _marker_px(it, d) -> float:
    """A scatter's marker size in screen pixels (each point's, else the item's own)."""
    sizes = np.asarray(d["size"], float) if len(d["size"]) else np.empty(0)
    sizes = sizes[sizes > 0]
    if sizes.size:
        return float(np.median(sizes))
    return float(it.opts.get("size", 7) or 7)


def paper_font(spec: dict) -> float:
    """The label size in pt as it prints, at the figure's width."""
    f = float(spec.get("font", 9.0))
    if spec.get("w0_mm") and spec.get("w_mm") and not spec.get("on_page"):
        f *= float(spec["w_mm"]) / float(spec["w0_mm"])
    return f


def _pt(css, default: float, dpi: float = 72.0) -> float:
    """A CSS font size ('9pt', '12px') in pt: a pixel is 72/dpi pt (1 on a Mac, 0.75 at
    Windows' 96 dpi)."""
    if not css:
        return float(default)
    m = re.match(r"\s*([\d.]+)\s*(pt|px)?", str(css))
    if not m:
        return float(default)
    return float(m.group(1)) * (72.0 / dpi if m.group(2) == "px" and dpi > 0 else 1.0)


def from_chart(chart, max_points: int = 4000, view: bool = True, plot: int | None = None) -> tuple[dict, dict]:
    """(spec, data): a chart's main plot as a figure, looking as it does: every line
    (each trial of a group too) in its color, opacity and width; the axes in the units shown
    (mV, ms…), over the same range; its grid. `plot`: that one of its stacked plots instead (a
    channel, its dV/dt…), under its own title, each to be a figure of its own."""
    own = getattr(chart, "scene_figure", None)
    if callable(own):                                 # a chart drawn in a web page (padcharts): from its scene
        return own(view=view)
    import pyqtgraph as pg
    plots = chart.plots()
    if not plots:
        raise ValueError("this chart has nothing to make a figure of")
    pis = [p.getPlotItem() if hasattr(p, "getPlotItem") else p for p in plots]
    main = pis[chart.main_plot()] if hasattr(chart, "main_plot") else pis[0]   # the spike channel, else the first
    item = pis[plot] if plot is not None and 0 <= plot < len(pis) else main
    from . import chartstyle as _CS
    _pw = plots[pis.index(item)]
    s_px = _CS.px_per_pt(getattr(chart, "look", None) or {},       # screen px per pt of its figure
                         float(_pw.width()) if hasattr(_pw, "width") and callable(_pw.width) else 0.0)
    left = item.getAxis("left")
    bottom = next((p.getAxis("bottom") for p in reversed(pis) if (p.getAxis("bottom").labelText or "").strip()),
                  item.getAxis("bottom"))             # stacked charts label time on the last plot only

    def scale(ax) -> float:                           # the SI prefix the axis shows (×1000 for mV)
        k = getattr(ax, "autoSIPrefixScale", 1.0) if getattr(ax, "autoSIPrefix", False) else 1.0
        return float(k or 1.0) * float(getattr(ax, "scale", 1.0) or 1.0)
    kx, ky = scale(bottom), scale(left)
    prefixes = {}
    if not view:
        # drawn off screen, its axes never chose their units: choose them as pyqtgraph would, from
        # the size of the numbers (V → mV for millivolts, s stays s); the range is the data's
        def biggest(axis: int) -> float:
            m = 0.0
            for it in item.items:
                if not isinstance(it, pg.PlotDataItem) or not it.isVisible():
                    continue
                if hasattr(it, "_Y"):
                    X, Y = it.getOriginalDataset()
                    v = (X if axis == 0 else Y)
                elif getattr(it, "_full", None) is not None:
                    v = it._full[axis]
                else:
                    got = it.getData()
                    v = got[axis] if got[axis] is not None else np.empty(0)
                v = np.asarray(v, float)
                if v.size and np.isfinite(v).any():
                    m = max(m, float(np.nanmax(np.abs(v))))
            return m
        for ax_, k_, axis in ((bottom, "x", 0), (left, "y", 1)):
            if (ax_.labelUnits or "").strip():
                sc, pre = pg.siScale(biggest(axis) or 1.0)
                prefixes[k_] = pre
                if k_ == "x":
                    kx = sc
                else:
                    ky = sc
            else:
                prefixes[k_] = ""
                if k_ == "x":
                    kx = 1.0
                else:
                    ky = 1.0
    curves, marks, lines, bands, fills = [], [], [], [], []
    for it in item.items:
        if isinstance(it, pg.FillBetweenItem) and it.isVisible():
            edges = getattr(it, "curves", None) or ()     # a shaded band (an average's ± SD): its two edges
            got = []
            for c in edges[:2]:
                xy = c.getOriginalDataset() if hasattr(c, "getOriginalDataset") else c.getData()
                got.append((np.asarray(xy[0], float), np.asarray(xy[1], float)) if xy[0] is not None else None)
            got = [_stepped(c, *g) if g is not None else None for c, g in zip(edges[:2], got)]
            if len(got) == 2 and all(g is not None and len(g[0]) for g in got) and len(got[0][0]) == len(got[1][0]):
                (x, y1), (_, y2) = got
                step = max(1, int(np.ceil(len(x) / (2 * max_points))))      # the same points of each edge
                c = it.brush().color()
                fills.append({"x": [float(v) for v in x[::step] * kx], "lo": [float(v) for v in y2[::step] * ky],
                              "hi": [float(v) for v in y1[::step] * ky], "color": c.name(),
                              "alpha": round(c.alphaF(), 3), "z": float(it.zValue())})
            continue
        if isinstance(it, pg.BarGraphItem) and it.isVisible() and len(it.opts.get("x0") or []):
            o = it.opts                                   # the raster's group colors: each bar its row, a fixed width
            px = item.getViewBox().viewPixelSize()[0] or 1.0
            n = len(o["x0"])
            bands.append({"x0": [float(v) * kx for v in o["x0"]], "y0": [float(v) * ky for v in o["y0"]],
                          "h": [float(o["height"]) * ky] * n, "w_px": float(o["width"]) / px,
                          "colors": [pg.mkBrush(b).color().name() for b in (o.get("brushes") or [])]})
            continue
        if isinstance(it, pg.ScatterPlotItem) and it.isVisible() and len(it.data):
            d = it.data                                   # spike markers: each point its color and shape
            cols = [pg.mkBrush(b).color() for b in d["brush"]]
            marks.append({"x": [float(v) * kx for v in d["x"]], "y": [float(v) * ky for v in d["y"]],
                          "colors": [c.name() for c in cols], "alpha": [round(c.alphaF(), 3) for c in cols],
                          "symbols": [str(sym) for sym in d["symbol"]],
                          "size": _marker_px(it, d)})
            continue
        if isinstance(it, pg.InfiniteLine) and it.isVisible() and it.angle % 180 == 0:
            pen = it.pen                                  # a level across, as the spike threshold
            lines.append({"y": float(it.value()) * ky, "color": pen.color().name(),
                          "dash": pen.style() != QtCore_SolidLine(), "label": ""})
            continue
        if not isinstance(it, pg.PlotDataItem) or not it.isVisible():
            continue
        pen = it.opts.get("pen")
        p = pg.mkPen(pen) if pen is not None else None
        color = p.color() if p is not None else None
        sym = it.opts.get("symbol") is not None and (p is None or p.style() == QtCore_NoPen())
        if p is not None and p.style() == QtCore_NoPen() and it.opts.get("symbol") is None:
            continue                                      # drawn as nothing: a shaded band's edge
        if color is None or not color.alpha() or (p is not None and p.style() == QtCore_NoPen()):
            brush = it.opts.get("symbolBrush")
            color = pg.mkBrush(brush).color() if brush is not None else color
        width = (p.widthF() or 1.0) if p is not None else 1.0
        if getattr(it, "_pt_width", None) and p is not None:
            width = float(it._pt_width) * s_px            # as Single Plot previews it, wherever the chart is now
        groups = [getattr(it, "_fit_group", "")]           # which group each line is of (a fit by group)
        raw = getattr(it, "_smooth_raw", None)        # smoothed on screen: its own samples (the figure smooths them)
        if hasattr(it, "_Y"):                          # many trials as one item: each its own line
            X, Y = raw[:2] if raw is not None else it.getOriginalDataset()
            rows = [(X, row) for row in np.atleast_2d(Y)]
            groups = list(getattr(it, "_row_groups", None) or [""] * len(rows))
        elif raw is not None:
            rows = [raw[:2]]
        elif getattr(it, "_full", None) is not None:
            rows = [it._full]
        else:
            x, y = it.getData()
            rows = [(x, y)] if x is not None and y is not None else []
        level, fill = it.opts.get("fillLevel"), it.opts.get("fillBrush")
        for r_, (x, y) in enumerate(rows):
            x, y = _stepped(it, np.asarray(x, float), np.asarray(y, float))
            if not len(x) or len(x) != len(y):
                continue
            if level is not None and fill is not None and len(x) <= 2 * max_points:
                fc = pg.mkBrush(fill).color()             # filled down to a level: a histogram's bars
                if fc.alpha():
                    fills.append({"x": [float(v) for v in x * kx], "lo": [float(level) * ky] * len(x),
                                  "hi": [float(v) for v in np.nan_to_num(y) * ky], "color": fc.name(),
                                  "alpha": round(fc.alphaF(), 3), "z": float(it.zValue())})
            x, y = _decimate(x, y, max_points)
            curves.append({"x": np.asarray(x * kx, float).tolist(), "y": np.asarray(y * ky, float).tolist(),
                           "color": color.name() if color is not None else "",
                           "alpha": round(color.alphaF(), 3) if color is not None else 1.0,
                           "name": it.name() or "", "width_px": round(width, 3), "points": bool(sym),
                           "z": float(it.zValue()),
                           "group": groups[r_] if r_ < len(groups) else "",
                           "average": bool(getattr(it, "_fit_average", False))})
    curves.sort(key=lambda c: c["z"])

    def label(ax) -> str:
        text = (ax.labelText or "").strip()
        units = (ax.labelUnits or "").strip()
        if not view:
            prefix = prefixes.get("x" if ax is bottom else "y", "") if units else ""
        else:
            prefix = (getattr(ax, "labelUnitPrefix", "") or "") if units else ""
        return f"{text} ({prefix}{units})" if units else text
    (x0, x1), (y0, y1) = item.getViewBox().viewRange()
    spec = new_spec(kind="curves")
    # no title by default: the chart's own (its channel, Ch2) only if you typed it on the chart;
    # a title set in its look (Single Plot) is added below. And the shape it has on screen.
    own = (item.titleLabel.text or "").strip() if getattr(item, "titleLabel", None) is not None else ""
    typed = any(k.endswith(":title") and v for k, v in (getattr(chart, "look", None) or {}).get("texts", {}).items())
    spec["title"] = re.sub("<[^>]+>", "", own) if own and (typed or plot is not None) else ""
    pw = plots[pis.index(item)]                       # the whole plot on screen, axes and labels too
    wpx, hpx = (pw.width(), pw.height()) if hasattr(pw, "width") and callable(pw.width) else \
        (item.sceneBoundingRect().width(), item.sceneBoundingRect().height())
    dpi = float(pw.logicalDpiX()) if hasattr(pw, "logicalDpiX") else 96.0
    w_fig = _CS.fig_mm(getattr(chart, "look", None) or {})     # the width it previews at in Single Plot
    if wpx > 50 and hpx > 50:
        spec["w0_mm"] = wpx / dpi * 25.4                 # drawn at its size on screen…
        spec["w_mm"] = w_fig                              # …shown at this width, everything scaled with it
        spec["h_mm"] = round(w_fig * hpx / wpx, 1)
    # its text as the chart draws it (a size you set in its look wins, below)
    from pyqtgraph.Qt import QtGui as _G
    app_pt = _G.QFont().pointSizeF() or 9.0
    tick_font = left.style.get("tickFont")
    spec["font_ticks"] = float(tick_font.pointSizeF()) if tick_font is not None and tick_font.pointSizeF() > 0 \
        else float(tick_font.pixelSize()) * 72.0 / dpi if tick_font is not None and tick_font.pixelSize() > 0 else app_pt
    css = getattr(left, "labelStyle", {}) or {}
    spec["font"] = _pt(css.get("font-size"), app_pt, dpi)
    title = getattr(item, "titleLabel", None)
    spec["font_title"] = _pt(title.opts.get("size") if title is not None else None, app_pt, dpi)
    if view:
        spec["xlim"], spec["ylim"] = [x0 * kx, x1 * kx], [y0 * ky, y1 * ky]     # the same view as the chart
        if item.getViewBox().yInverted():                 # a raster's first trial is at the top: here too
            spec["ylim"].reverse()
    spec["grid"] = bool(item.ctrl.xGridCheck.isChecked() or item.ctrl.yGridCheck.isChecked()) \
        if hasattr(item, "ctrl") else False
    spec["lw"] = 1.2
    look = getattr(chart, "look", None)
    if look is not None:                                  # its look: the same record the chart draws from
        from . import chartstyle
        keys = chartstyle.figure_keys(look, kx, ky)
        if item is not main:                              # the look's title, y label and y range are the main plot's
            for key in ("title", "ylabel", "ylim"):
                keys.pop(key, None)
        if spec.get("w0_mm"):                             # text sizes you set are pt on the figure at its width
            w_fig = float(keys.get("w_mm") or spec["w_mm"])
            for key in ("font", "font_ticks", "font_title"):
                if key in keys:
                    keys[key] = keys[key] * float(spec["w0_mm"]) / w_fig
        spec.update(keys)
        if wpx > 50 and hpx > 50:
            spec["h_mm"] = round(float(spec["w_mm"]) * hpx / wpx, 1)
    # lines and markers keep their size against the plot: a screen pixel of a plot wpx wide is
    # w_mm / wpx of the figure (fonts stay in pt, to be read on paper)
    pt_px = 72.0 / dpi if wpx > 50 else 0.35            # at the design size: a screen pixel in pt
    if not spec.get("w0_mm"):
        spec["w0_mm"] = None
    for ln in lines:                                      # its label, if the chart wrote one (threshold 340 mV)
        for it in item.items:
            if isinstance(it, pg.InfiniteLine) and abs(float(it.value()) * ky - ln["y"]) < 1e-12:
                lab = next((c for c in it.childItems() if isinstance(c, pg.InfLineLabel)), None)
                if lab is not None and lab.isVisible():
                    ln["label"] = lab.toPlainText()
    data_ticks = {}
    bar = getattr(item, "_scale_bar", None)
    if bar is not None or not left.isVisible():           # axes swapped for a scale bar: the figure too
        data_ticks["scalebar"] = {"dx": float(getattr(bar, "dx", 0.0)) * kx, "dy": float(getattr(bar, "dy", 0.0)) * ky,
                                  "x_text": getattr(bar, "x_text", ""), "y_text": getattr(bar, "y_text", ""),
                                  "font_px": float(getattr(bar, "font_px", 11.0))}
        gx, gy = getattr(bar, "gap", (0.0, 0.0))          # dragged from its corner: as a share of the plot
        vw, vh = item.vb.width(), item.vb.height()
        if vw > 0 and vh > 0:
            data_ticks["scalebar"]["gap"] = (float(gx) / vw, -float(gy) / vh)
    for key, ax_, k_, length in (("xticks", bottom, kx, bottom.width()), ("yticks", left, ky, left.height())):
        if "scalebar" in data_ticks:
            break
        custom = getattr(ax_, "_tickLevels", None)       # ticks of its own, named (groups, 90°)
        if custom and custom[0]:
            data_ticks[key] = [round(float(v) * k_, 12) for v, _ in custom[0]]
            data_ticks[key + "_text"] = [str(s) for _, s in custom[0]]
            continue
        try:                                              # the numbers the chart labels its axes with
            lo_, hi_ = ax_.range
            levels = ax_.tickValues(lo_, hi_, length)
            vals = list(levels[0][1]) if levels else []
            if len(levels) > 1 and levels[1][1]:          # the finer level too, only if its numbers fit
                fine = sorted(vals + list(levels[1][1]))  # (as pyqtgraph labels it, at the tick font's size)
                from pyqtgraph.Qt import QtGui
                fm = QtGui.QFontMetricsF(ax_.style.get("tickFont") or QtGui.QFont())
                if key == "xticks":
                    texts = ax_.tickStrings(fine, 1.0, levels[1][0])
                    need = max((fm.horizontalAdvance(s) for s in texts), default=0.0) + fm.height() * 0.5
                else:
                    need = fm.height() * 1.5
                if length / max(1, len(fine)) >= max(40.0, need):
                    vals = fine
            data_ticks[key] = [round(float(v) * k_, 12) for v in vals]
        except Exception:
            pass
    data = {"curves": curves, "fills": fills, "marks": marks, "bands": bands, **data_ticks, "lines": lines, "xlabel": label(bottom), "ylabel": label(left),
            "chart": getattr(chart, "name", ""), "kx": kx, "ky": ky, "plot": pis.index(item),
            "pt_px": pt_px, "lw0": float(spec.get("lw", LINE_PT))}
    key = _chart_key(chart)
    if key:
        data["key"] = key                              # what its colors stand for (the color bar)
    sets = getattr(chart, "fit_sets", None)            # a chart of points: its series and groups, to fit
    if callable(sets):
        data["points"] = [{"name": n, "x": [float(v) * kx for v in x], "y": [float(v) * ky for v in y]}
                          for n, x, y in sets()]
    return spec, data


def _chart_key(chart) -> list[list[str]]:
    """The groups an Analysis chart's trials are in, in order, each with its color: [[name,
    "#hex"]]. [] for a chart that isn't of the session's groups."""
    page = getattr(chart, "page", None)
    try:
        gs = sorted({g for g in map(page.group_of, chart.trials()) if g is not None})
        return [[str(page.groups[g][0]), str(page.group_color(g))] for g in gs]
    except Exception:
        return []


def QtCore_NoPen():
    from pyqtgraph.Qt import QtCore
    return QtCore.Qt.PenStyle.NoPen


def QtCore_SolidLine():
    from pyqtgraph.Qt import QtCore
    return QtCore.Qt.PenStyle.SolidLine


# pyqtgraph's marker shapes as matplotlib's (t: ▼, t1: ▲ …)
_SYMBOLS = {"o": "o", "t": "v", "t1": "^", "t2": ">", "t3": "<", "s": "s", "d": "D", "+": "+", "x": "x",
            "star": "*", "p": "p", "h": "h", "|": "|", "_": "_"}


def image_spec(png: bytes, w_px: int, h_px: int, width_mm: float = 80.0) -> tuple[dict, dict]:
    import base64
    spec = new_spec(kind="image")
    spec["w_mm"], spec["h_mm"] = width_mm, width_mm * h_px / max(1, w_px)
    return spec, {"png": base64.b64encode(png).decode()}


def _fit_sources(spec: dict, data: dict) -> list[tuple[str, object]]:
    """What a fit can go through: [(name, f)], f() giving that line's (x, y). The numbers are
    read only for the line asked for: a chart of 250 trials has 250 lines, and reading them all
    for their names alone took 0.1 s at every change of the figure's look."""
    def xy(d):
        return lambda: (np.asarray(d["x"], float), np.asarray(d["y"], float))
    if spec.get("kind") == "curves" and "points" in data:     # a chart of points names what can be fitted
        return [(p["name"], xy(p)) for p in data["points"]]
    if spec.get("kind") == "curves" and any(c.get("group") for c in data.get("curves", [])):
        return _group_sources(data["curves"])         # a chart of trials by group: a fit through a group
    if spec.get("kind") == "curves":
        curves = data.get("curves", [])
        widths = [float(c.get("width_px", c.get("width", 1)) or 1) for c in curves]
        bold = [k for k, w in enumerate(widths) if w >= max(widths)] if len(set(widths)) > 1 else []
        order = bold + [k for k in range(len(curves)) if k not in bold]      # the averages (drawn thicker) first
        return [(f"{curves[k].get('name') or ('bold line' if k in bold else 'line')} {n + 1}", xy(curves[k]))
                for n, k in enumerate(order)]
    out = []
    for s in spec.get("series", []):
        x, y = _xy(data, s)
        groups = _groups(data, len(y), s.get("by_group", True))
        if len(groups) > 1:                           # every point together first: an I–V line, say
            xs, ys = (_average(x, y, s["average"])[:2] if s.get("average") else (x, y))
            out.append((f"{s['y']} · all points" + (f" against {s['x']}" if s.get("x") else ""),
                        lambda xs=xs, ys=ys: (xs, ys)))
        for gname, m in groups:
            xs, ys = x[m], y[m]
            if s.get("average"):
                xs, ys, _ = _average(xs, ys, s["average"])
            out.append((f"{s['y']}" + (f" · {gname}" if gname else "") + (f" against {s['x']}" if s.get("x") else ""),
                        lambda xs=xs, ys=ys: (xs, ys)))
    return out


def _group_sources(curves: list[dict]) -> list[tuple[str, object]]:
    """Each group, in the order drawn: its average (if drawn), then all its trials together."""
    order: dict[str, dict] = {}
    for c in curves:
        g = c.get("group") or "Not in a group"
        d = order.setdefault(g, {"average": None, "trials": []})
        if c.get("average"):
            d["average"] = c
        else:
            d["trials"].append(c)

    def pooled(cs):
        return lambda: (np.concatenate([np.asarray(c["x"], float) for c in cs]),
                        np.concatenate([np.asarray(c["y"], float) for c in cs]))
    out = []
    for g, d in order.items():
        if d["average"] is not None:
            a = d["average"]
            out.append((f"{g} · average", lambda a=a: (np.asarray(a["x"], float), np.asarray(a["y"], float))))
        if d["trials"]:
            n = len(d["trials"])
            out.append((f"{g} · all {n} trials" if n > 1 else f"{g} · its trial", pooled(d["trials"])))
    return out


def fit_names(spec: dict, data: dict) -> list[str]:
    """The lines or series a fit can go through, by name (each group of a series split by
    group; a chart's every line, its averages first)."""
    return [name for name, _ in _fit_sources(spec, data)]


def fit_picks(spec: dict, names: list[str]) -> tuple[int, int]:
    """(the fitted line, the one compared with it or -1) among `names`: by name when saved with
    one (fit_line_name, fit_vs_name), so a fit stays with its series when the groups are
    reordered; else by place (fit_line, fit_vs)."""
    k, vs = int(spec.get("fit_line", 0)), int(spec.get("fit_vs", -1))
    if spec.get("fit_line_name") in names:
        k = names.index(spec["fit_line_name"])
    if spec.get("fit_vs_name") in names:
        vs = names.index(spec["fit_vs_name"])
    elif spec.get("fit_vs_name"):
        vs = -1                                    # compared with a series no longer here
    return k, vs


def do_fit(spec: dict, data: dict):
    """(name, Fit, x used) for the figure's fit settings, or None (nothing to fit; it says why
    in a ValueError when asked through fit_report)."""
    try:
        return _fit_now(spec, data)
    except ValueError:
        return None


@functools.lru_cache(maxsize=32)
def _fit_kept(model: str, degree: int, x: bytes, y: bytes):
    """The fit through these points, kept: one change of the figure asks for it more than once
    (its result shown, its curve drawn), and a change of look asks for the same one again."""
    return fitting.fit(model, np.frombuffer(x), np.frombuffer(y), degree)


def _fit_now(spec: dict, data: dict):
    lines = _fit_sources(spec, data) if spec.get("fit") else []
    if not lines:
        return None
    k = min(max(0, fit_picks(spec, [n for n, _ in lines])[0]), len(lines) - 1)
    name, (x, y) = lines[k][0], lines[k][1]()
    lo, hi = (list(spec.get("fit_x") or []) + [None, None])[:2]
    m = np.isfinite(x) & np.isfinite(y)
    if lo is not None:
        m &= x >= lo
    if hi is not None:
        m &= x <= hi
    if m.sum() < 3:
        raise ValueError("Fewer than 3 points in that x range")
    f = _fit_kept(spec["fit"], int(spec.get("fit_degree", 1)), np.asarray(x[m], float).tobytes(),
                  np.asarray(y[m], float).tobytes())
    return name, f, x[m]


def _in_range(spec: dict, x, y):
    """A line's points inside the fit's x range."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    lo, hi = (list(spec.get("fit_x") or []) + [None, None])[:2]
    m = np.isfinite(x) & np.isfinite(y)
    if lo is not None:
        m &= x >= lo
    if hi is not None:
        m &= x <= hi
    return x[m], y[m]


def curves_test(spec: dict, data: dict):
    """(the other line's name, stats.CurvesResult) when the Fit tab compares the fitted line
    with another (fit_vs), else None. Raises ValueError with a reason when it can't."""
    if not spec.get("fit"):
        return None
    lines = _fit_sources(spec, data)
    k, vs = fit_picks(spec, [n for n, _ in lines])
    if vs < 0 or vs == k:
        return None
    if vs >= len(lines) or k >= len(lines):
        return None
    from .stats import same_curve
    pair = [_in_range(spec, *lines[i][1]()) for i in (k, vs)]
    return lines[vs][0], same_curve(spec["fit"], pair, int(spec.get("fit_degree", 1)))


def _curves_html(spec: dict, data: dict) -> str:
    """The F test's result for the Fit tab, or "" when there's none to run."""
    import html
    from .stats import p_text
    grey = "color:#888"
    try:
        got = curves_test(spec, data)
    except ValueError as e:
        return f"<p style='color:#c62828; margin-top:8px'>Compare: {html.escape(str(e))}</p>"
    if got is None:
        return ""
    other, r = got
    return (f"<p style='margin-top:8px'><b>Against {html.escape(other)}</b><br>"
            f"<span style='{grey}'>Extra-sum-of-squares F test: one shared curve, or one each?</span><br>"
            f"F({r.df[0]}, {r.df[1]}) = {r.F:.3g}, {p_text(r.p)}"
            f" &nbsp;&nbsp; <span style='{grey}'>RSS</span>&nbsp;{r.rss[0]:.4g} shared, {r.rss[1]:.4g} separate"
            f" &nbsp;&nbsp; <span style='{grey}'>n</span>&nbsp;{r.n[0]}, {r.n[1]}</p>")


def _pm(v: float, e: float) -> tuple[str, str]:
    """A value and its standard error, the value rounded to the error's second figure:
    9.8818 ± 0.0118 → ("9.882", "0.012")."""
    if not (np.isfinite(e) and e > 0) or not np.isfinite(v):
        return f"{v:.4g}", "–"
    d = 1 - int(np.floor(np.log10(e)))              # decimals that keep two figures of the error
    if not -6 <= d <= 7:                             # too big or too small for plain decimals
        return f"{v:.3g}", f"{e:.2g}"
    return (f"{round(v, d):.{max(d, 0)}f}", f"{round(e, d):.{max(d, 0)}f}")


def fit_report(spec: dict, data: dict) -> str:
    """The fit's result as rich text: the equation, a table of each parameter with its standard
    error and p, then R, R² and n."""
    try:
        got = _fit_now(spec, data)
    except ValueError as e:
        return f"<span style='color:#c62828'>{e}</span>"
    if got is None:
        return "Pick a model to fit."
    name, f, _ = got
    import html
    from .stats import p_text
    from .chartstyle import html_sub
    grey, cell = "color:#888", "padding:1px 10px 1px 0"
    head = (f"<tr style='{grey}; font-size:small'><td style='{cell}'></td>"
            f"<td align=right style='{cell}'>value</td><td align=right style='{cell}'>± SE</td>"
            f"<td align=right style='{cell}'>p</td></tr>")
    rows = ""
    for (n, v, e), p in zip(f.table(), f.pvalues()):
        val, err = _pm(v, e)
        pt = p_text(p).removeprefix("p = ").removeprefix("p ")
        rows += (f"<tr><td style='{cell}'>{html.escape(n)}</td>"
                 f"<td align=right style='{cell}'><b>{val}</b></td>"
                 f"<td align=right style='{cell}; {grey}'>{err}</td>"
                 f"<td align=right style='{cell}; {grey}'>{html.escape(pt)}</td></tr>")
    stat = lambda k, v: f"<span style='{grey}'>{k}</span>&nbsp;{v}"
    fit_line = " &nbsp;&nbsp; ".join([stat("R²", f"{f.r2:.3f}"), stat(fit_R_name(f), f"{fit_R(f):.3f}"),
                                      stat("n", f.n)])
    axes = [f"{a} = {html_sub(html.escape(str(spec.get(k) or data.get(k))))}"      # a label you typed, else the chart's
            for a, k in (("x", "xlabel"), ("y", "ylabel")) if spec.get(k) or data.get(k)]
    # a slope is in y's unit per x's: say which those are
    notes = ["SE is each value's standard error; p tests it against 0."]
    if axes:
        notes.append(f"Units are the axes': {'; '.join(axes)}.")
    return (f"<b>{name}</b><div style='margin:8px 0 4px 0'>{f.html_sig(fit_digits(spec)) or html.escape(f.equation_sig(fit_digits(spec)))}</div>"
            f"<table cellspacing=0 style='margin-top:6px; margin-bottom:6px'>{head}{rows}</table>"
            f"{fit_line}{_curves_html(spec, data)}"
            f"<p style='{grey}; font-size:small; margin-top:6px'>{'<br>'.join(notes)}</p>")
