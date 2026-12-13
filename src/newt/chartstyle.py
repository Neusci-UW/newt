"""A chart's look: one record, kept on the chart (chart.look) and saved with it, that both the
live chart (pyqtgraph, on screen) and its figure (matplotlib, on the Figure Canvas and in saved
files) are drawn from. Every setting is stored once, here; the two drawings only read it.

Units are converted in this file and nowhere else:
  thick      line thickness, × the chart's own pens (1.0: as drawn). On a figure: 1.2 pt × thick.
  x, y       axis ranges in the chart's own units (s, V); None: that edge is auto.
  font…      text sizes in pt; None: the chart's own (on a figure, 9 pt and Auto).
  tick_len   tick marks in pt; on screen 1 pt = 1.33 px.
  ms         marker size in pt; None: as the chart draws them. On screen 1 pt = 2.25 px of diameter.
  title, xlabel, ylabel   "" : the chart's own.
  fig        the figure's own look the chart doesn't draw on screen (figspec.LOOK_DEFAULTS:
             font, bold, axis lines, point shape, error bars, box, tick count, grid, palette…),
             kept here so the chart's figure has it.
"""
from __future__ import annotations

import math

LOOK = {"thick": 1.0, "grid": True, "x": [None, None], "y": [None, None],
        "texts": {},                       # text you edited or deleted on it: key -> text ("" deleted)
        "title": "", "xlabel": "", "ylabel": "", "xlog": False, "ylog": False,
        "font": None, "font_ticks": None, "font_title": None, "ticks": "out", "tick_len": 3.5, "tick_pad": 3.5,
        "ms": None, "despine": True, "zero": False, "legend": "best",
        "connect": False,                  # a scatter's points joined by a line, in x order
        # the legend arranged on the chart (padplot.js): [x, y] of a dragged one as shares of the
        # plot, its entries' order, those taken off, their markers ({entry: symbol}) and its columns
        "legend_pos": [], "legend_order": [], "legend_hidden": [], "legend_marks": {}, "legend_cols": 1,
        "w_mm": None, "h_mm": None,
        "aspect": None,                    # height / width of the plot; None: it fills its room        # None: the chart's shape on screen
        "fit": "", "fit_degree": 1, "fit_line": 0, "fit_vs": -1, "fit_line_name": "", "fit_vs_name": "", "fit_x": [None, None],
        "fit_color": "#c62828", "fit_width": 1.5, "fit_style": "dash", "fit_show": [], "fit_where": "tl", "fit_pos": [],
        "fit_span": "plot", "fit_digits": 4,
        "fig": {}}

LINE_PT = 0.5          # a figure line, in pt, at thick 1.0 (the default line width)
MARK_PT = 3.5          # a figure marker's diameter, in pt, when you set none: what the DataPad's 8 px dots are (MARK_PX)
FONT_PT = 9.0          # a figure's label size when the chart's own is kept
PT_PX = 1.33           # screen px per pt (tick marks)
MARK_PX = 2.25         # screen px of marker diameter per pt


def new_look() -> dict:
    return restore({})


def restore(saved: dict) -> dict:
    """A full look from a saved one (older saves lack the newer keys)."""
    out = {}
    for k, v in LOOK.items():
        got = saved.get(k, v)
        out[k] = list(got) if isinstance(v, list) else dict(got) if isinstance(v, dict) else got
    return out


def line_pt(look: dict) -> float:
    return round(LINE_PT * float(look.get("thick", 1.0)), 2)


def thick_of(pt: float) -> float:
    return float(pt) / LINE_PT


FAMILY = "Arial"       # every chart's text, on screen and on its figure: on Windows and macOS both,
                       # and the same width per pt at any size (the macOS system font narrows when big)
FIG_MM = 120.0        # a figure's width on the Canvas unless you set one (the Canvas sets it: two side by side)
PRINT_FONT_PT = 8.0   # a figure's labels when you set none (no smaller is sent to the Canvas: figspec.READABLE_PT)


def fig_mm(look: dict) -> float:
    """How wide its figure is on the Canvas, in mm: the width you set, else where one arrives."""
    return float(look.get("w_mm") or (look.get("fig") or {}).get("w_mm") or FIG_MM)


def px_per_pt(look: dict, wpx: float) -> float:
    """Screen px (logical) per pt of its figure, a chart wpx wide previewing it (Single Plot):
    everything in pt on the figure is drawn that much bigger, so the screen shows the print."""
    return wpx * 25.4 / (72.0 * fig_mm(look)) if wpx >= 50 else 1.0


def fonts(look: dict, scale: float = 1.0, preview: bool = False) -> tuple[float | None, float | None, float | None]:
    """(labels, numbers, title) in pt on the figure, × scale; None where the chart keeps its own
    (previewing its print: PRINT_FONT_PT)."""
    lab = look.get("font") or (PRINT_FONT_PT if preview else None)
    tick = look.get("font_ticks") or (lab * 0.9 if lab else None)
    title = look.get("font_title") or (lab * 1.1 if lab else None)
    return tuple(v * scale if v else None for v in (lab, tick, title))


def screen_scale(look: dict, wpx: float, dpi: float) -> float:
    """Text sizes are pt on the figure (FIG_MM wide, or the size you set); the chart on screen
    is wider, so its text is that much bigger, keeping the same proportions."""
    if wpx < 50 or not dpi:
        return 1.0
    return (wpx / dpi * 25.4) / fig_mm(look)


def tick_px(look: dict) -> int:
    """pyqtgraph's tickLength: + points in, − points out."""
    px = float(look.get("tick_len", 3.5)) * PT_PX
    return int(round(px if look.get("ticks") == "in" else -px))


def tick_pad_px(look: dict) -> int:
    """The gap between a tick mark's end and its number, in px (pyqtgraph's tickTextOffset)."""
    return int(round(float(look.get("tick_pad", 3.5)) * PT_PX))


def print_ms(look: dict) -> float:
    """A marker's diameter on the figure, in pt (figspec's own when you set none)."""
    return float(look.get("ms") or MARK_PT)


def marker_px(look: dict) -> float | None:
    ms = look.get("ms")
    return float(ms) * MARK_PX if ms else None


def legend_px(look: dict, px_pt: float | None = None) -> float | None:
    """A legend marker's diameter on screen, in px: Legend's Marker size (fig legend_ms), or on
    Auto the plot's markers' (preview: px_pt px per pt). None: as the chart draws its markers."""
    lms = float((look.get("fig") or {}).get("legend_ms") or 0)
    if px_pt:
        return (lms or print_ms(look)) * px_pt
    return lms * MARK_PX if lms else marker_px(look)


def screen_px(look: dict, wpx: float, dpi: float, preview: bool = False, base: float = 1.0) -> dict:
    """Its sizes on screen for a chart drawn in a web page (padplot.js), in CSS px: text (None
    where the page keeps its own), tick marks, markers and the line thickness. A pt here is what
    Qt makes of one on this screen (dpi: the widget's logical dpi), so text matches the charts
    beside it."""
    k = (dpi or 96.0) / 72.0
    lab, tick, title = fonts(look, screen_scale(look, wpx, dpi), preview)
    leg = (look.get("fig") or {}).get("font_legend")
    return {"lab": lab * k if lab else None, "tick": tick * k if tick else None,
            "title": title * k if title else None,
            "legend": float(leg) * screen_scale(look, wpx, dpi) * k if leg else None,
            "tick_len": float(look.get("tick_len", 3.5)) * PT_PX,
            "tick_pad": float(look.get("tick_pad", 3.5)) * PT_PX,
            "ms": print_ms(look) * px_per_pt(look, wpx) if preview else marker_px(look),
            "lms": legend_px(look, px_per_pt(look, wpx) if preview else None),
            "lw": line_pt(look) * px_per_pt(look, wpx) / (base or 1.0) if preview else float(look.get("thick", 1.0)),
            **fig_px(look, px_per_pt(look, wpx) if preview else PT_PX)}


def fig_px(look: dict, px_pt: float) -> dict:
    """The figure's own keys Single Plot sets (figspec.LOOK_DEFAULTS) that a chart on screen
    draws too, its sizes in px (px_pt: px per pt): the markers' fill (solid | light | none) and
    outline (edge: none | same | dark, edge_w), the bars' and shapes' (shape_fill, shape_edge, shape_edge_w), the axis lines' width (axw), about how many
    numbers along each axis (nticks, 0: as it likes) and the x numbers' turn (xrot, degrees)."""
    from .figspec import LOOK_DEFAULTS as D
    fig = {**D, **(look.get("fig") or {})}
    return {"fill": fig["fill"] or "solid", "edge": fig["edge"] or "none",
            "edge_w": float(fig["edge_w"] or D["edge_w"]) * px_pt,
            "shape_fill": fig["shape_fill"] or "solid", "shape_edge": fig["shape_edge"] or "none",
            "shape_edge_w": float(fig["shape_edge_w"] or D["shape_edge_w"]) * px_pt,
            "axw": float(fig["axw"] or D["axw"]) * px_pt,
            "nticks": int(fig["nticks"] or 0), "xrot": float(fig["xrot"] or 0)}


def nice_step(lo: float, hi: float, n: int) -> float:
    """Number of ticks, on every chart and its figure: the round step (1, 2, 2.5 or 5 × 10ᵏ)
    whose numbers from lo to hi come closest to n of them (a tie: the fewer). 0.0: no span."""
    lo, hi = sorted((float(lo), float(hi)))
    span = hi - lo
    if n < 2 or not (span > 0 and math.isfinite(span)):
        return 0.0
    p = 10.0 ** math.floor(math.log10(span / n))
    best = None
    for m in (0.5, 1.0, 2.0, 2.5, 5.0, 10.0, 20.0, 25.0, 50.0):
        step = m * p
        count = math.floor(hi / step + 1e-9) - math.ceil(lo / step - 1e-9) + 1
        key = (abs(count - n), -step)
        if best is None or key < best[0]:
            best = (key, step)
    return best[1]


def nice_ticks(lo: float, hi: float, n: int) -> list[float]:
    """The numbers nice_step puts from lo to hi ([] when there's no span)."""
    lo, hi = sorted((float(lo), float(hi)))
    step = nice_step(lo, hi, n)
    if not step:
        return []
    return [i * step for i in range(math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9) + 1)]


def figure_keys(look: dict, kx: float = 1.0, ky: float = 1.0) -> dict:
    """The look as figure-spec keys (figspec). kx, ky: the axes' unit scale (1000 for mV), so
    ranges come out in the units the figure shows. Ranges left auto are left out (the figure
    keeps the chart's view); so are labels left blank and a size left to the chart's shape."""
    lab, tick, title = fonts(look)
    out = {"lw": line_pt(look), "grid": bool(look.get("grid")), "xlog": bool(look.get("xlog")),
           "ylog": bool(look.get("ylog")), "ticks": look.get("ticks", "out"),
           "tick_len": float(look.get("tick_len", 3.5)), "tick_pad": float(look.get("tick_pad", 3.5)), "despine": bool(look.get("despine", True)),
           "zero": bool(look.get("zero")), "legend": look.get("legend", "best"), "connect": bool(look.get("connect")),
           "legend_pos": list(look.get("legend_pos") or []), "legend_cols": int(look.get("legend_cols") or 1)}
    for key, v in (("font", lab), ("font_ticks", tick), ("font_title", title)):
        if v:                              # set here; else the figure keeps the chart's own
            out[key] = float(v)
    if look.get("ms"):
        out["ms"] = float(look["ms"])
    for k in ("title", "xlabel", "ylabel"):
        if look.get(k):
            out[k] = look[k]
    for key, axis, k_ in (("xlim", "x", kx), ("ylim", "y", ky)):
        lo, hi = (list(look.get(axis) or []) + [None, None])[:2]
        if lo is not None and hi is not None:
            out[key] = [lo * k_, hi * k_]
    if look.get("w_mm"):                   # its width; the height comes from the plot's shape
        out["w_mm"] = float(look["w_mm"])
    for k in ("fit", "fit_degree", "fit_line", "fit_vs", "fit_line_name", "fit_vs_name", "fit_color", "fit_width", "fit_style", "fit_where", "fit_span", "fit_digits"):
        out[k] = look.get(k, LOOK[k])
    out["fit_pos"] = list(look.get("fit_pos") or [])
    out["fit_show"] = list(look.get("fit_show") or [])
    out["fit_x"] = list(look.get("fit_x") or [None, None])
    out.update(look.get("fig") or {})      # the figure's own look (the box, the grid's way, fonts…)
    return out


def html_sub(text: str) -> str:
    """Plain label text with true subscripts for the live chart: V_m → V<sub>m</sub>."""
    import re
    return re.sub(r"(?<![\w])([^\W\d_]+)_(\w+)", r"\1<sub>\2</sub>", text or "")
