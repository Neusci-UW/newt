"""The figure's own look that Single Plot sets (figspec.LOOK_DEFAULTS, kept in a chart's
look["fig"]) on a quick chart's pyqtgraph plots, so the chart on screen shows what its figure
prints: the axis lines' width, about how many numbers along each axis, the x numbers turned, the
markers' fill and outline, bold labels, the legend's text size and frame, and the color bar.
Sizes come in px (chartstyle.fig_px). Each is set only when it changed: no restyle otherwise."""
from __future__ import annotations

import math

import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui

from . import chartstyle as CS

_NO_PEN = QtCore.Qt.PenStyle.NoPen
_NO_BRUSH = QtCore.Qt.BrushStyle.NoBrush
_TURNED = (QtCore.Qt.AlignmentFlag.AlignRight.value | QtCore.Qt.AlignmentFlag.AlignVCenter.value
           | QtCore.Qt.TextFlag.TextDontClip.value)       # a turned number: it ends at its tick


def _own(ax, name: str) -> bool:
    """The axis draws as pyqtgraph's own (not a class with its own ticks or drawing)."""
    return getattr(type(ax), name) is getattr(pg.AxisItem, name)


# --- the axis lines and their numbers ---------------------------------------------------------

GRID_PT = 0.4                                     # a grid line on the figure (figspec: ax.grid), in pt


def axis_pen(ax, px: float, bare: bool, grid_px: float = 1.0) -> None:
    """Axis width on the axis line and its ticks; bare (Frame: None): no line, the ticks and the
    numbers stay. With the grid on, pyqtgraph's ticks are the grid lines: they keep the grid's width."""
    cur = pg.mkPen(ax.pen())
    if cur.style() != _NO_PEN:
        ax._line_pen = cur                        # its own color, from its theme
    line = pg.mkPen(getattr(ax, "_line_pen", cur))
    if not getattr(ax, "_own_text_pen", False):   # the numbers keep their pen when the line goes
        ax.setTextPen(pg.mkPen(ax.textPen()))
        ax._own_text_pen = True
    tick_w = round(grid_px, 2) if ax.grid is not False else round(px, 2) if bare else None
    if getattr(ax, "_tick_w", 0) != tick_w or (tick_w is not None and ax._tickPen is None):
        ax._tick_w = tick_w
        if tick_w is None:                        # the ticks follow the line again
            ax._tickPen = None
            ax.picture = None
            ax.update()
        else:
            tp = pg.mkPen(line)
            tp.setWidthF(tick_w)
            ax.setTickPen(tp)
    if bare:
        if cur.style() != _NO_PEN:
            ax.setPen(pg.mkPen(None))
            ax.setTextPen(ax.textPen())           # (setPen gave the label the pen's color: its own back)
        return
    if cur.style() != _NO_PEN and abs(cur.widthF() - px) < 0.01:
        return
    line.setWidthF(px)
    ax.setPen(line)
    ax.setTextPen(ax.textPen())


def _tick_spacing(self, lo, hi, size):
    """About _nticks numbers along the axis; none set (or a log axis): as its class spaces them."""
    n = getattr(self, "_nticks", 0)
    step = CS.nice_step(lo, hi, n) if n > 1 and not self.logMode else 0.0
    return [(step, 0.0)] if step else type(self).tickSpacing(self, lo, hi, size)


def _draw_turned(self, p, axisSpec, tickSpecs, textSpecs):
    """pyqtgraph's own drawing, the numbers turned by _xrot (each ending at its tick)."""
    rot = getattr(self, "_xrot", 0.0)
    if not rot or not textSpecs:
        return pg.AxisItem.drawPicture(self, p, axisSpec, tickSpecs, textSpecs)
    pg.AxisItem.drawPicture(self, p, axisSpec, tickSpecs, [])
    p.save()
    if self.style.get("tickFont") is not None:
        p.setFont(self.style["tickFont"])
    p.setPen(self.textPen())
    fm = p.fontMetrics()                          # the painter's own (it draws into a picture)
    h, a = float(fm.height()), math.radians(rot)
    need = 0.0
    for rect, _, text in textSpecs:               # each as wide as pyqtgraph measured it, never clipped
        w = max(float(fm.horizontalAdvance(text)), rect.width())
        p.save()
        p.translate(rect.center().x(), rect.top() + h * 0.5 * math.cos(a))
        p.rotate(-rot)
        p.drawText(QtCore.QRectF(-w, -h / 2, w, h), _TURNED, text)
        p.restore()
        need = max(need, w * math.sin(a) + h * math.cos(a))
    p.restore()
    room = need + abs(float(self.style.get("tickLength", 5))) + float(self.style["tickTextOffset"][1]) + 2
    if self.label.isVisible():                    # (a height of its own leaves the label's out)
        room += self.label.boundingRect().height() * 0.8
    if abs(room - (self.fixedHeight or 0)) > 2:   # room below for them (set after painting, not in it)
        QtCore.QTimer.singleShot(0, lambda: self.setHeight(int(math.ceil(room))))


def axis_numbers(ax, nticks: int, xrot: float) -> None:
    """Numbers (about nticks along the axis, 0: as it likes) and the x numbers turned (degrees)."""
    changed = False
    if (nticks or getattr(ax, "_nticks", 0)) and getattr(ax, "_nticks", 0) != nticks:
        ax.tickSpacing = _tick_spacing.__get__(ax)
        ax._nticks = nticks
        changed = True
    if ax.orientation == "bottom" and _own(ax, "drawPicture") and (xrot or getattr(ax, "_xrot", 0)) \
            and getattr(ax, "_xrot", 0) != xrot:
        ax.drawPicture = _draw_turned.__get__(ax)
        if not xrot:
            ax.setHeight(None)                    # its own height again
        ax._xrot = xrot
        changed = True
    if changed:
        ax.picture = None
        ax.update()


def label_bold(ax, bold: bool) -> None:
    """The axis label bold (Bold: All) or not."""
    want = "bold" if bold else "normal"
    if ax.labelStyle.get("font-weight", "normal") == want:
        return
    ax.labelStyle = {**ax.labelStyle, "font-weight": want}
    if ax.label.isVisible():
        ax.label.setHtml(ax.labelString())
        ax._adjustSize()


# --- the markers --------------------------------------------------------------------------------

def _paint_one(brush, pen, fill: str, edge: str, ew: float, ink: QtGui.QColor):
    from .figspec import LIGHT
    b = pg.mkBrush(brush) if brush is not None else None
    if b is not None and b.style() != _NO_BRUSH:
        c = QtGui.QColor(b.color())
    else:
        c = QtGui.QColor(pg.mkPen(pen).color() if pen is not None else ink)
    if fill == "light":
        lc = QtGui.QColor(c)
        lc.setAlphaF(c.alphaF() * LIGHT)
        b = QtGui.QBrush(lc)
    elif fill == "none":
        b = QtGui.QBrush(_NO_BRUSH)
    if edge != "none":
        ec = QtGui.QColor(ink if edge == "dark" else c)
        ec.setAlpha(255)
        pen = pg.mkPen(ec, width=ew)
    return b, pen


def paint_points(pi, fill: str, edge: str, ew: float, ink: QtGui.QColor) -> None:
    """Fill (solid | light | none) and Outline (none | same | dark, ew px) on every marker the
    plot draws, as the figure paints them (figspec.paint): solid and none keep each as drawn."""
    if fill == "none" and edge == "none":
        edge = "same"                             # a marker with neither would vanish
    key = (fill, edge, round(ew, 2))
    plain = fill == "solid" and edge == "none"
    for it in pi.items:
        if isinstance(it, pg.PlotDataItem):
            if it.opts.get("symbol") is None:
                continue
            raw = getattr(it, "_paint_raw", None)
            if raw is None or it.opts.get("symbolBrush") is not getattr(it, "_paint_b", None):
                if plain:
                    continue                      # as drawn, and never painted since
                raw = it._paint_raw = (it.opts.get("symbolBrush"), it.opts.get("symbolPen"))
                it._paint_key = None
            if getattr(it, "_paint_key", None) == key:
                continue
            b, pn = raw if plain else _paint_one(raw[0], raw[1], fill, edge, ew, ink)
            it.setSymbolBrush(b)
            it.setSymbolPen(pn)
            it._paint_b, it._paint_key = it.opts.get("symbolBrush"), key
        elif isinstance(it, pg.ScatterPlotItem) and len(it.data):
            raw = getattr(it, "_paint_raw", None)
            if raw is None or raw[0] is not it.data:      # new points since: these are as drawn
                if plain:
                    continue
                d = it.data
                raw = it._paint_raw = (d, [b if b is not None else it.opts["brush"] for b in d["brush"]],
                                       [p_ if p_ is not None else it.opts["pen"] for p_ in d["pen"]])
                it._paint_key = None
            if getattr(it, "_paint_key", None) == key:
                continue
            if plain:
                brushes, pens = raw[1], raw[2]
            else:
                memo, brushes, pens = {}, [], []
                for b, p_ in zip(raw[1], raw[2]):
                    k = (id(b), id(p_))
                    if k not in memo:
                        memo[k] = _paint_one(b, p_, fill, edge, ew, ink)
                    brushes.append(memo[k][0])
                    pens.append(memo[k][1])
            it.setBrush(brushes, update=False)
            it.setPen(pens)
            it._paint_key = key


# --- the legend ---------------------------------------------------------------------------------

def legend_frame(pi, frame: bool, ink: QtGui.QColor, bg: QtGui.QColor) -> None:
    """A box round the legend (Legend: Frame), or as the chart drew it."""
    leg = getattr(pi, "legend", None)
    if leg is None or getattr(leg, "_framed", False) == frame:
        return
    if not hasattr(leg, "_as_drawn"):
        leg._as_drawn = (leg.opts.get("pen"), leg.opts.get("brush"))
    if frame:
        leg.setPen(pg.mkPen(ink, width=1))
        leg.setBrush(pg.mkBrush(bg))
    else:
        leg.setPen(leg._as_drawn[0])
        leg.setBrush(leg._as_drawn[1])
    leg._framed = frame


# --- the color bar ------------------------------------------------------------------------------

class ColorKey(pg.GraphicsWidget):
    """The color bar: the groups' colors as a bar, a block each, with labels and a title: right
    of the plot (first group on top) or inside it in a corner (first group on the left), as
    figspec._color_bar draws it on the figure."""

    def __init__(self, pi):
        super().__init__()
        self.pi, self.vb = pi, pi.vb
        self.setParentItem(pi)                    # not the view: it clips what's on it to the plot
        self.setZValue(50)
        self.where, self.colors, self.labels, self.title = "off", [], [], ""
        self.font, self.ink, self.axw = QtGui.QFont(), QtGui.QColor("#333"), 1.0
        self._margins = None
        self.vb.geometryChanged.connect(self._place)

    def set(self, where: str, colors: list[str], labels: list, title: str, font: QtGui.QFont,
            ink: QtGui.QColor, axw: float) -> None:
        self.where, self.colors, self.labels, self.title = where, colors, labels, title
        self.font, self.ink, self.axw = font, ink, axw
        self.setVisible(where != "off" and len(colors) >= 2)
        self._place()
        self.update()

    def _room(self, want: float) -> None:
        """Room right of the plot for an upright bar (0: the plot's own margins again)."""
        lay = self.pi.layout
        if self._margins is None:
            self._margins = lay.getContentsMargins()
        l_, t, r, b = self._margins
        lay.setContentsMargins(l_, t, r + want, b)

    def _place(self) -> None:
        if not self.isVisible():
            if self._margins is not None:
                self._room(0)
            return
        vr = self.vb.geometry()                   # the plot, where it is on the chart
        fm = QtGui.QFontMetricsF(self.font)
        h = fm.height()
        th = h + 3 if self.title else 0.0
        if self.where == "right":
            lw = max((fm.horizontalAdvance(t) for _, t in self.labels), default=0.0)
            w = max(10 + 4 + lw, fm.horizontalAdvance(self.title) if self.title else 0.0)
            self._bar = QtCore.QRectF(0, th, 10, max(10.0, vr.height() - th))
            self.resize(w + 2, vr.height())
            self.setPos(vr.right() + 8, vr.top())
            self._room(w + 12)
        else:
            bw, bh = vr.width() * 0.36, max(6.0, vr.height() * 0.045)
            self._bar = QtCore.QRectF(0, th, bw, bh)
            self.resize(bw + 1, th + bh + 2 + h)
            x = vr.width() * (0.05 if "left" in self.where else 0.59)
            y = vr.height() * (1 - (0.905 if "upper" in self.where else 0.185)) - th
            self.setPos(vr.left() + x, vr.top() + y)
            if self._margins is not None:
                self._room(0)

    def paint(self, p, *args):
        if not self.colors:
            return
        n, bar, up = len(self.colors), self._bar, self.where == "right"
        p.setFont(self.font)
        fm = QtGui.QFontMetricsF(self.font)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        for i, c in enumerate(self.colors):                # a block each
            p.setBrush(pg.mkBrush(c))
            if up:
                p.drawRect(QtCore.QRectF(bar.left(), bar.top() + bar.height() * i / n, bar.width(), bar.height() / n))
            else:
                p.drawRect(QtCore.QRectF(bar.left() + bar.width() * i / n, bar.top(), bar.width() / n, bar.height()))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.setPen(pg.mkPen(self.ink, width=self.axw))
        p.drawRect(bar)
        p.setPen(pg.mkPen(self.ink))
        h = fm.height()
        for at, text in self.labels:                       # at each block's middle
            f = (at + 0.5) / n
            w = fm.horizontalAdvance(text)
            if up:
                p.drawText(QtCore.QRectF(bar.right() + 4, bar.top() + bar.height() * f - h / 2, w + 2, h),
                           text, QtGui.QTextOption(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter))
            else:
                p.drawText(QtCore.QRectF(bar.left() + bar.width() * f - w / 2 - 1, bar.bottom() + 2, w + 2, h),
                           text, QtGui.QTextOption(QtCore.Qt.AlignmentFlag.AlignHCenter))
        if self.title:
            w = fm.horizontalAdvance(self.title)
            x = bar.left() if up else bar.left() + (bar.width() - w) / 2
            p.drawText(QtCore.QRectF(x, 0, w + 2, h), self.title, QtGui.QTextOption(QtCore.Qt.AlignmentFlag.AlignLeft))


def color_bar(pi, fig: dict, key: list, font: QtGui.QFont, ink: QtGui.QColor, axw: float) -> None:
    """Color bar (Single Plot) on the chart's main plot: key [[group, "#hex"]] as figspec's."""
    from . import figspec as F
    where = fig.get("colorbar") or "off"
    ck = getattr(pi, "_color_key", None)
    if ck is None:
        if where == "off" or len(key) < 2:
            return
        ck = pi._color_key = ColorKey(pi)
    names = [str(n) for n, _ in key]
    labels = [(p_, t.replace("$", "")) for p_, t in F.key_labels(fig, names, 16 if where == "right" else 4)]
    ck.set(where if where in F.COLORBARS else "off", [str(c) for _, c in key], labels,
           str(fig.get("colorbar_title") or ""), font, ink, axw)
