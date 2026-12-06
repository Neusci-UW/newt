"""The DataPad tab: a table first, in the style of LabChart's DataPad.

Under the preview, the fx bar: the picked column's recipe, written out and editable in place
(``mean(Vm, B, last 50 ms)``, ``= dV / I_B * 1000``), what makes a row (each trial, each
segment, each pulse, or by hand), + Column, Plot and the Recipe menu.

Under it, the preview: the row's trial, stimulus over response (pyqtgraph, so it zooms
with the wheel and stays quick), the Complex Stimulus segments in a lettered strip under
it, and the picked column's window shaded, with its value in orange. It only shows: a
column's window changes from its editor, or with Set window (then click a segment, or drag).
Fold it to just the letter strip. With rows by hand, drag across it and Add to DataPad.

Then the table: a row per trial (or segment, pulse…) with a tick to leave it out, a column
per recipe; click a header to pick its column (its ▾ opens the column's editor), click a
cell to preview its row. Mean ± SEM rows of all rows, each group or each value of a column
(by I_B: the points of an I–V curve).
"""
from __future__ import annotations

import copy
import csv
import json
import re
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import datapad as D
from . import padmodel as P
from . import style
from .simplestim import DIM
from .unitbox import symbol_field



# ------------------------------------------------------------------------------- the trials
class PageSource(P.Source):
    """The Analysis page's trials, as the DataPad reads them."""

    def __init__(self, page):
        self.page = page

    def trials(self) -> list[int]:
        pg_ = self.page
        seen, out = set(), []
        for _, blocks in pg_.shown:
            for i in blocks:
                if i not in seen and 0 <= i < len(pg_.blocks) and pg_.blocks[i] is not None:
                    seen.add(i)
                    out.append(i)
        out += [i for i, b in enumerate(pg_.blocks) if b is not None and i not in seen]
        return out

    def trace(self, i, channel):
        y = self.page.trace(i, channel) if channel else None
        if y is None:
            return None
        if hasattr(self.page, "_less_baseline"):  # the baseline, when it's subtracted, is off here too
            y = self.page._less_baseline(i, channel, y)
        k = self.page.shown_k(channel) if hasattr(self.page, "shown_k") else 1.0
        return np.asarray(y, float) * k, float(self.page.blocks[i]["sample_rate"])

    def unit(self, channel):
        """The channel's own unit, as set up when it was recorded (mV, pA…), or the stimulus's
        units for the channel that recorded it. No prefix of the DataPad's own: set the channel's
        unit and scale in its setup to measure it in mV."""
        if channel and hasattr(self.page, "converts") and self.page.converts(channel):
            return self.page.main.cfg.stim_units or "V"
        return self.page.unit_of(channel) if channel else ""

    def segments(self, i):
        page = self.page
        if not (0 <= i < len(page.blocks)) or page.blocks[i] is None:
            return []
        ch = page.stim_channel.currentData() or ""         # each stimulus is lined up on it

        def work():
            got = P.sent_segments(page.blocks[i].get("stimuli"), page.send_onsets(i))
            if got or not ch:
                return got
            y = page.trace(i, ch)                          # none saved: read them off the stimulus channel
            return P.found_segments(y, float(page.blocks[i]["sample_rate"])) if y is not None else []
        return page.main.store.memo(page._paths[i], ("pad segments", ch, "found"), work)

    def timing(self, i) -> str:
        """What to say under trial i when its segment times are only close (P.timing_notice;
        "" when they're exact)."""
        page = self.page
        if not (0 <= i < len(page.blocks)) or page.blocks[i] is None:
            return ""
        ch = page.stim_channel.currentData() or ""
        return page.main.store.memo(
            page._paths[i], ("pad timing", ch),
            lambda: P.timing_notice(page.blocks[i].get("stimuli"), page.send_onsets(i), ch))

    def spikes(self, i, units=None):
        """Spike times (s) the spike sorter found in trial i: of the units ticked in the Spikes
        panel (units None), all of them ([-1]) or the ones listed (0-based)."""
        ev = self.page.events
        if ev is None:
            return None
        m = ev.block == i
        if units is None:
            m &= np.isin(ev.unit, list(self.page.raw.shown_units()))
        elif units != [-1]:
            m &= np.isin(ev.unit, units)
        return ev.t[m]

    def spike_channel(self):
        return self.page.raw.channel.currentText()

    def group(self, i):
        for name, blocks in self.page.shown:
            if i in blocks:
                return name, blocks.index(i) + 1
        return "", 1

    def stim_units(self):
        cfg = self.page.main.cfg
        return cfg.stim_units, cfg.stim_scale

    def duration(self, i):
        b = self.page.blocks[i]
        return float(b["duration_s"]) if b is not None else 0.0


# ------------------------------------------------------------------------------- the preview
class _View(pg.ViewBox):
    """A left drag picks a stretch of time; the wheel and the right button zoom as usual."""

    def __init__(self, preview: "Preview"):
        super().__init__()
        self.preview = preview

    def _refresh_limits(self) -> None:
        """Zooming out or panning stops at the data's ends in time (both plots' data)."""
        from .plotzoom import WheelViewBox
        lo, hi = np.inf, -np.inf
        for p in (getattr(self.preview, "p_stim", None), getattr(self.preview, "p_resp", None)):
            b = WheelViewBox._data_limits(p.getViewBox(), 0) if p is not None else None
            if b is not None:
                lo, hi = min(lo, b[0]), max(hi, b[1])
        self.state["limits"]["xLimits"] = [lo, hi] if hi > lo else [None, None]

    def setRange(self, *a, **kw):
        self._refresh_limits()
        super().setRange(*a, **kw)

    def updateViewRange(self, forceX=False, forceY=False):
        self._refresh_limits()
        super().updateViewRange(forceX, forceY)

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return super().mouseDragEvent(ev, axis)
        ev.accept()
        x0 = self.mapSceneToView(ev.buttonDownScenePos()).x()
        x1 = self.mapSceneToView(ev.scenePos()).x()
        self.preview.dragged(x0, x1, ev.isFinish())

    def mouseClickEvent(self, ev):
        if ev.button() == QtCore.Qt.MouseButton.LeftButton:
            self.preview.clicked_at(self.mapSceneToView(ev.scenePos()).x(),
                                    bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier))
            ev.accept()
        else:
            super().mouseClickEvent(ev)


class SegStrip(QtWidgets.QWidget):
    """The segments under the traces, lettered, lined up with the plot's time axis."""

    clicked = QtCore.Signal(str, bool)

    def __init__(self, preview: "Preview"):
        super().__init__()
        self.preview = preview
        self.setFixedHeight(38)
        self.setMouseTracking(True)
        self.segs: list = []
        self.picked: set[str] = set()
        self.hover = ""

    def _x(self, t: float) -> float:
        vb = self.preview.p_resp.getViewBox()
        pt = vb.mapViewToScene(QtCore.QPointF(self.preview.x_of(t), 0))
        glw = self.preview.glw
        return glw.mapFromScene(pt).x() + glw.x() - self.x()      # glw and the strip are siblings, side by side

    def _at(self, x: float) -> str:
        return next((s[0] for s in self.segs if self._x(s[1]) <= x <= self._x(s[2])), "")

    def mouseMoveEvent(self, ev):
        h = self._at(ev.position().x())
        if h != self.hover:
            self.hover = h
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if h else QtCore.Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, ev):
        self.hover = ""
        self.update()

    def mousePressEvent(self, ev):
        got = self._at(ev.position().x())
        if got:
            self.clicked.emit(got, bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier))

    def paintEvent(self, ev):
        c = self.preview.colors
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        bold = QtGui.QFont(self.font())
        bold.setBold(True)
        h = self.height()
        left, right = 0, self.width()
        if not self.segs:
            p.setPen(QtGui.QColor(c["text"]))
            any_trials = any(b is not None for b in self.preview.view.page.blocks)
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter,
                       "No segments in this trial (none saved, and the stimulus channel never jumps or repeats): "
                       "windows are stretches of time" if any_trials else
                       "No trials yet: a trial's stimulus segments show here")
            p.end()
            return
        for letter, t0, t1, part in self.segs:
            x0, x1 = max(left, self._x(t0)), min(right, self._x(t1))
            if x1 <= x0:
                continue
            r = QtCore.QRectF(x0, 2, x1 - x0, h - 4)
            on = letter in self.picked
            if on or letter == self.hover:
                col = QtGui.QColor(c["sel"])
                if not on:
                    col.setAlpha(col.alpha() // 2)
                p.fillRect(r, col)
            pen = QtGui.QPen(QtGui.QColor(c["wave"] if on else c["line"]), 1)
            if not on:
                pen.setStyle(QtCore.Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawRect(r)
            p.setPen(QtGui.QColor(c["wave"] if on else c["ink"]))
            p.setFont(bold)
            text = letter
            if x1 - x0 > 110:
                text += f"  ·  {str(part.get('kind', '')).capitalize()} {(t1 - t0) * 1000:.4g} ms"
            elif x1 - x0 > 60:
                text += f" · {(t1 - t0) * 1000:.4g} ms"
            p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter,
                       p.fontMetrics().elidedText(text, QtCore.Qt.TextElideMode.ElideRight, int(x1 - x0) - 4))
        p.end()


class _Band(QtWidgets.QGraphicsObject):
    """A shaded stretch of the x axis with a line at each edge, drawn once over the stacked
    plots: unbroken from the top of the top plot to the bottom of the bottom one. It only
    paints (the mouse goes to the plots under it), and follows the x range and the layout."""

    def __init__(self, top: pg.ViewBox, bottom: pg.ViewBox, z: float = 10):
        super().__init__()
        self.top, self.bottom = top, bottom
        self.region: tuple[float, float] | None = None
        self.brush, self.pen = QtGui.QBrush(), QtGui.QPen(QtCore.Qt.PenStyle.NoPen)
        self.setZValue(z)
        self.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
        self.hide()
        bottom.sigRangeChanged.connect(self._moved)
        for vb in (top, bottom):
            vb.sigResized.connect(self._moved)

    def _moved(self, *_):
        if self.region is not None:
            self.prepareGeometryChange()
            self.update()

    def set_look(self, brush, pen) -> None:
        self.brush, self.pen = QtGui.QBrush(brush), QtGui.QPen(pen)
        self.pen.setCosmetic(True)
        self.update()

    def setRegion(self, region: tuple[float, float] | None) -> None:
        if region == self.region:
            return
        self.prepareGeometryChange()
        self.region = None if region is None else (float(region[0]), float(region[1]))
        self.setVisible(region is not None)
        self.update()

    def getRegion(self) -> tuple[float, float] | None:
        return self.region

    def _span(self):
        """The plots' box in the scene, and the two edges' x in it (None: no size yet)."""
        if self.region is None:
            return None
        box = self.top.sceneBoundingRect() | self.bottom.sceneBoundingRect()
        x0, x1 = self.bottom.viewRange()[0]
        if x1 == x0 or box.width() <= 0:
            return None
        k = box.width() / (x1 - x0)
        a, b = sorted(box.left() + (v - x0) * k for v in self.region)
        return box, a, b

    def boundingRect(self) -> QtCore.QRectF:
        got = self._span()
        if got is None:
            return QtCore.QRectF()
        box, a, b = got
        a, b = max(a, box.left()), min(b, box.right())
        if b < a:
            return QtCore.QRectF()
        return QtCore.QRectF(a - 1, box.top(), b - a + 2, box.height())

    def paint(self, p, *_):
        got = self._span()
        if got is None:
            return
        box, a, b = got
        lo, hi = max(a, box.left()), min(b, box.right())
        if hi < lo:
            return
        p.fillRect(QtCore.QRectF(lo, box.top(), hi - lo, box.height()), self.brush)
        p.setPen(self.pen)
        for x in (a, b):
            if box.left() <= x <= box.right():
                p.drawLine(QtCore.QPointF(x, box.top()), QtCore.QPointF(x, box.bottom()))


class Preview(QtWidgets.QWidget):
    """The row's trial, stimulus over response, with its segments and the picked window."""

    segment_clicked = QtCore.Signal(str, bool)
    point_clicked = QtCore.Signal(float)        # a click on the trace: one moment, s
    time_dragged = QtCore.Signal(float, float)
    phase_clicked = QtCore.Signal(float)        # in phase view: degrees
    phase_dragged = QtCore.Signal(float, float)
    xmode_changed = QtCore.Signal()

    XMODES = (("trial", "Trial time"), ("time", "Stimulus time"), ("phase", "Stimulus phase"))
    QUICK_WIDTH = 300                             # the quick measurements beside the plots: two chips across

    def __init__(self, view: "PadView"):
        super().__init__()
        self.view = view
        self.colors = {}
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(6)
        self.btn_fold = QtWidgets.QToolButton(text="▾")
        self.btn_fold.setAutoRaise(True)
        self.btn_fold.setCheckable(True)
        self.btn_fold.setToolTip("Fold the preview to its segment strip, to give the table room")
        head.addWidget(self.btn_fold)
        head.addWidget(QtWidgets.QLabel("<b>Preview</b>"))
        self.info = QtWidgets.QLabel()
        self.info.setMinimumWidth(0)
        self.info.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        head.addWidget(self.info, 1)
        self.setting = QtWidgets.QLabel()
        self.setting.setObjectName("setting")
        self.setting.hide()
        head.addWidget(self.setting)
        self.btn_add = QtWidgets.QPushButton("Add to DataPad")
        self.btn_add.setToolTip("Add the stretch you dragged as a row (⌘D)")
        self.btn_add.setShortcut(QtGui.QKeySequence("Ctrl+D"))
        head.addWidget(self.btn_add)
        self.stim_ch = QtWidgets.QComboBox()
        self.stim_ch.setToolTip("The stimulus channel: the smaller plot")
        self.resp_ch = QtWidgets.QComboBox()
        self.resp_ch.setToolTip("The response channel: the larger plot, where you measure")
        for w in (self.stim_ch, self.resp_ch):
            # as wide as its longest channel name: at a fixed 4 characters "Channel 1" lost its number
            w.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
            head.addWidget(w)
        self.xmode = QtWidgets.QComboBox()
        for key, lab in self.XMODES:
            self.xmode.addItem(lab, key)
        self.xmode.setToolTip("The x axis. Trial time: the whole trial. Stimulus time: just the selection, "
                              "from its start. Stimulus phase: every cycle of the selected segment laid over "
                              "each other, 0–360° (sine, square, triangle, pulse trains)")
        head.addWidget(self.xmode)
        lay.addLayout(head)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setMinimumHeight(140)
        # no height of its own to ask for: the page's scroll area lays the page out as tall as its
        # parts ask to be, and a plot asking for its default 480 pushed the table off the window
        self.glw.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Ignored)
        self.p_stim = self.glw.addPlot(row=0, col=0, viewBox=_View(self))
        self.p_resp = self.glw.addPlot(row=1, col=0, viewBox=_View(self))
        self.glw.ci.layout.setRowStretchFactor(0, 1)
        self.glw.ci.layout.setRowStretchFactor(1, 3)
        self.glw.ci.layout.setSpacing(2)
        self.p_resp.setXLink(self.p_stim)
        # the whole trial again: a small button on the response plot's bottom-right corner
        self.btn_all = QtWidgets.QToolButton(self.glw, text="⤢")
        self.btn_all.setObjectName("fitAll")
        self.btn_all.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_all.setToolTip("Show the whole trial (the wheel zooms, the right button drags)")
        self.btn_all.setFixedSize(22, 22)
        self.p_stim.hideAxis("bottom")
        for p in (self.p_stim, self.p_resp):
            p.setClipToView(True)
            p.setDownsampling(auto=True, mode="peak")
            p.hideButtons()
            p.setMenuEnabled(False)
            p.getAxis("left").setWidth(56)
            p.getAxis("left").enableAutoSIPrefix(False)   # the channel's own unit, as the table gives it
            p.getViewBox().setMouseEnabled(x=True, y=False)
        self._x_label("time", "s")
        # the plots over their segment strip, and the quick measurements beside them: under the
        # plots they took the height the traces need
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(6)
        plots = QtWidgets.QVBoxLayout()
        plots.setSpacing(2)
        plots.addWidget(self.glw, 1)
        self.strip = SegStrip(self)
        plots.addWidget(self.strip)
        self.timing = QtWidgets.QLabel()             # segment times that are only close: said here
        self.timing.setObjectName("timing")
        self.timing.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.timing.setWordWrap(True)
        self.timing.hide()
        plots.addWidget(self.timing)
        body.addLayout(plots, 1)
        self.quick = QuickRow()
        self.quick_scroll = QtWidgets.QScrollArea()      # a long list scrolls; it never widens or heightens the page
        self.quick_scroll.setWidget(self.quick)
        self.quick_scroll.setWidgetResizable(True)
        self.quick_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.quick_scroll.setFixedWidth(self.QUICK_WIDTH)
        self.quick_scroll.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Ignored)
        self.quick_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        body.addWidget(self.quick_scroll)
        lay.addLayout(body, 1)
        self._curves = {"stim": [], "resp": []}
        self._bands: list = []
        vbs = self.p_stim.getViewBox(), self.p_resp.getViewBox()
        # the baseline, the picked window and the dragged stretch: one band each, over both plots
        self._base_band, self._win, self._drag = _Band(*vbs, z=9), _Band(*vbs, z=10), _Band(*vbs, z=11)
        for band in (self._base_band, self._win, self._drag):
            self.glw.scene().addItem(band)
        self.value = pg.TextItem(anchor=(0.5, 0))
        self.value.setZValue(20)
        self.p_resp.addItem(self.value, ignoreBounds=True)
        self.p_resp.getViewBox().sigRangeChanged.connect(lambda *_: (self.strip.update(), self._place_value()))
        self.p_resp.getViewBox().sigResized.connect(lambda *_: (self.strip.update(), self._place_fit_all()))
        self.strip.clicked.connect(self.segment_clicked.emit)
        self.btn_fold.toggled.connect(self.set_folded)
        self.btn_all.clicked.connect(self.fit_all)
        self._wpos = None
        self.xf: tuple = ("trial",)              # how trial time maps onto the x axis (show_trial)
        self.xmode.currentIndexChanged.connect(lambda *_: self.xmode_changed.emit())
        self.spikes = pg.ScatterPlotItem(symbol="o", size=7, pen=None)    # the spikes found, a point on each
        self.spikes.setZValue(15)
        self.p_resp.addItem(self.spikes)          # in the plot's range: marks under downward spikes show too
        self.apply_theme(style.LIGHT)

    def _place_fit_all(self) -> None:
        """Keep the whole-trial button in the response plot's bottom-right corner, inside the axes."""
        r = self.glw.mapFromScene(self.p_resp.getViewBox().sceneBoundingRect()).boundingRect()
        b = self.btn_all
        b.move(r.right() - b.width() - 3, r.bottom() - b.height() - 3)
        b.raise_()

    def apply_theme(self, mode: str) -> None:
        t = style.tokens(mode)
        self.btn_all.setStyleSheet(
            f"QToolButton#fitAll {{ background: {t['panel']}; color: {t['subtle']}; border: 1px solid {t['line']};"
            f" border-radius: 4px; padding: 0; }}"
            f" QToolButton#fitAll:hover {{ color: {t['focus']}; border-color: {t['focus']}; }}")
        sel = QtGui.QColor(t["focus"])
        sel.setAlpha(26)
        self.colors = dict(wave=t["focus"], dim=DIM[mode], text=t["subtle"], ink=t["ink"], line=t["line"], sel=sel,
                           panel=t["panel"], axis=t["subtle"])
        self.glw.setBackground(t["panel"])
        for p in (self.p_stim, self.p_resp):
            for ax in ("left", "bottom"):
                a = p.getAxis(ax)
                a.setPen(pg.mkPen(t["line"]))
                a.setTextPen(pg.mkPen(t["subtle"]))
        self.value.setColor(QtGui.QColor(DIM[mode]))
        self.setting.setStyleSheet(f"QLabel#setting {{ background: {t['selection']}; color: {t['focus']};"
                                   f" border: 1px solid {t['focus']}; border-radius: 4px; padding: 2px 8px; }}")
        self.info.setStyleSheet(f"color: {t['subtle']}")
        ground, self._notice_ink = style.NOTICE[mode if mode in style.NOTICE else style.LIGHT]
        self.timing.setStyleSheet(f"QLabel#timing {{ background: {ground}; color: {t['ink']};"
                                  f" border-radius: 6px; padding: 4px 8px; }}")
        self.strip.update()

    def _show_timing(self, i: int | None) -> None:
        """Under the plots: what to know when trial i's segment times are only close."""
        says = getattr(self.view.src, "timing", None)
        text = says(i) if says is not None and i is not None else ""
        ink = getattr(self, "_notice_ink", "")
        self.timing.setText(text.replace("<b>", f"<b style='color:{ink}'>") if ink else text)
        self.timing.setVisible(bool(text))

    def set_folded(self, on: bool) -> None:
        self.btn_fold.setText("▸" if on else "▾")
        self.glw.setVisible(not on)
        self.quick_scroll.setVisible(not on)
        # folded, what is left sits at the top of the band (the panels beside it keep the band tall)
        self.layout().setAlignment(QtCore.Qt.AlignmentFlag.AlignTop if on else QtCore.Qt.AlignmentFlag(0))
        self.view.folded_changed(on)

    # -- drawing ----------------------------------------------------------------------------
    # -- the x axis: trial time, stimulus time (from the selection's start), or phase ------------
    def x_of(self, t: float) -> float:
        """Where trial time t sits on the x axis (trial and stimulus time)."""
        return t - self.xf[1] if self.xf[0] == "time" else t

    def t_of(self, x: float) -> float:
        return x + self.xf[1] if self.xf[0] == "time" else x

    def _pieces(self, y: np.ndarray, fs: float) -> list[tuple[np.ndarray, np.ndarray, bool]]:
        """The trace as (x, y, bold) pieces for the x axis: the trial; the selection; or each
        cycle (faint) and their mean (bold)."""
        t = np.arange(len(y)) / fs
        kind = self.xf[0]
        if kind == "trial":
            return [(t, y, True)]
        if kind == "time":
            _, a, b = self.xf
            k0, k1 = max(0, int(round(a * fs))), min(len(y), int(round(b * fs)))
            return [(t[k0:k1] - a, y[k0:k1], True)]
        _, starts, period, _a, _b = self.xf
        n = max(2, int(round(period * fs)))
        out, rows = [], []
        for s0 in starts:
            k0 = int(round(s0 * fs))
            if k0 + n > len(y):
                break
            seg = y[k0:k0 + n]
            rows.append(seg)
            out.append((np.arange(n) / n * 360.0, seg, False))
        if rows:
            out.append((np.arange(n) / n * 360.0, np.nanmean(np.vstack(rows), axis=0), True))
        return out

    def _x_label(self, text: str, unit: str | None = None) -> None:
        for p in (self.p_stim, self.p_resp):          # on both: either can be the lower plot
            p.getAxis("bottom").setLabel(text, unit)

    def fit_all(self) -> None:
        """Both plots out to the whole recording, in time and in voltage."""
        for p in (self.p_stim, self.p_resp):
            vb = p.getViewBox()
            vb.enableAutoRange()                       # before new data, too: a zoomed view clips what it's given
            vb.updateAutoRange()                       # already on: fit again, now the traces are showing

    def order_plots(self) -> None:
        """The two plots in their channels' own order (the stimulus isn't put on top); the
        response keeps the larger one."""
        stim_first = self.stim_ch.currentIndex() <= self.resp_ch.currentIndex()
        top, low = (self.p_stim, self.p_resp) if stim_first else (self.p_resp, self.p_stim)
        if self.glw.getItem(0, 0) is top:
            return
        ci = self.glw.ci
        ci.removeItem(self.p_stim)
        ci.removeItem(self.p_resp)
        ci.addItem(top, row=0, col=0)
        ci.addItem(low, row=1, col=0)
        ci.layout.setRowStretchFactor(0, 1 if stim_first else 3)
        ci.layout.setRowStretchFactor(1, 3 if stim_first else 1)
        top.hideAxis("bottom")
        low.showAxis("bottom")

    def show_trial(self, i: int, others: list[int]) -> None:
        """Draw trial i on the x axis chosen, all of it. Only when the trial, channels or axis change."""
        self.fit_all()
        src = self.view.src
        t = self.colors
        faint = QtGui.QColor(t["wave"])
        faint.setAlpha(45)
        for key, plot, ch in (("stim", self.p_stim, self.stim_ch.currentText()),
                              ("resp", self.p_resp, self.resp_ch.currentText())):
            got = src.trace(i, ch)
            pieces = self._pieces(*got) if got is not None else []
            curves = self._curves[key]
            while len(curves) < len(pieces):
                c = pg.PlotDataItem()
                c.setDownsampling(auto=True, method="peak")
                c.setClipToView(True)
                plot.addItem(c)
                curves.append(c)
            for k, c in enumerate(curves):
                if k >= len(pieces):
                    c.setData([], [])
                    c.hide()
                    continue
                x, y, bold = pieces[k]
                c.setPen(pg.mkPen(t["wave"], width=2) if bold else pg.mkPen(faint, width=1))
                c.setZValue(10 if bold else 1)
                c.setData(x, y)
                c.show()
            plot.getAxis("left").setLabel(ch, src.unit(ch))
        phase = self.xf[0] == "phase"
        if phase:
            self._x_label("phase (°)")
        else:
            self._x_label("time" + (" from the selection's start" if self.xf[0] == "time" else ""), "s")
        segs = src.segments(i)
        for p, b in self._bands:
            p.removeItem(b)
        self._bands = []
        edge = QtGui.QColor(t["line"])
        lines = (90.0, 180.0, 270.0) if phase else [self.x_of(t0) for _, t0, _t1, _p in segs[1:]]
        for x in lines:
            for p in (self.p_stim, self.p_resp):
                ln = pg.InfiniteLine(x, pen=pg.mkPen(edge, width=1, style=QtCore.Qt.PenStyle.DashLine))
                ln.setZValue(-5)
                p.addItem(ln, ignoreBounds=True)
                self._bands.append((p, ln))
        self.strip.segs = segs
        self._show_timing(i)
        self.strip.setVisible(not phase)
        self.strip.update()
        self.fit_all()

    def show_average(self, trials: list[int], title: str) -> None:
        """The average of these trials, stimulus and response, sample by sample from each
        trial's start (bold), over the trials themselves (faint), in trial time."""
        self.fit_all()
        src = self.view.src
        t = self.colors
        faint = QtGui.QColor(t["wave"])
        faint.setAlpha(45)
        self.xf = ("trial",)
        for key, plot, ch in (("stim", self.p_stim, self.stim_ch.currentText()),
                              ("resp", self.p_resp, self.resp_ch.currentText())):
            got = [g for g in (src.trace(i, ch) for i in trials) if g is not None]
            pieces = []
            if got:
                fs = got[0][1]
                n = max(len(y) for y, _ in got)
                Y = np.full((len(got), n), np.nan)
                for r, (y, _) in enumerate(got):
                    Y[r, :len(y)] = y
                x = np.arange(n) / fs
                pieces = [(x[:len(y)], y, False) for y, _ in got] if len(got) > 1 else []
                with np.errstate(all="ignore"):
                    pieces.append((x, np.nanmean(Y, axis=0), True))
            curves = self._curves[key]
            while len(curves) < len(pieces):
                c = pg.PlotDataItem()
                c.setDownsampling(auto=True, method="peak")
                c.setClipToView(True)
                plot.addItem(c)
                curves.append(c)
            for k, c in enumerate(curves):
                if k >= len(pieces):
                    c.setData([], [])
                    c.hide()
                    continue
                x, y, bold = pieces[k]
                c.setPen(pg.mkPen(t["wave"], width=2) if bold else pg.mkPen(faint, width=1))
                c.setZValue(10 if bold else 1)
                c.setData(x, y)
                c.show()
            plot.getAxis("left").setLabel(ch, src.unit(ch))
        self._x_label("time", "s")
        for p, b in self._bands:
            p.removeItem(b)
        self._bands = []
        self.strip.segs = src.segments(trials[0]) if trials else []
        self._show_timing(trials[0] if trials else None)
        self.strip.setVisible(True)
        self.strip.update()
        self.show_spikes(np.array([]), np.array([]), [])
        self.show_window(set(), None, "")
        self.info.setText(title)
        self.fit_all()

    def show_blank(self, note: str) -> None:
        """Nothing drawn (an unticked trial): empty plots, and the note why."""
        for curves in self._curves.values():
            for c in curves:
                c.setData([], [])
                c.hide()
        for p, b in self._bands:
            p.removeItem(b)
        self._bands = []
        self.strip.segs = []
        self.strip.update()
        self._show_timing(None)
        self.show_spikes(np.array([]), np.array([]), [])
        self.show_window(set(), None, "")
        self.show_baseline(None)
        self.quick.show_values("", [])
        self.info.setText(note)

    def show_baseline(self, region: tuple[float, float] | None) -> None:
        """The baseline window, shaded grey with a "baseline" tag, when it's subtracted."""
        for p, r in getattr(self, "_base", []):
            p.removeItem(r)
        self._base = []
        self._base_band.setRegion(None)
        if region is None:
            return
        col = QtGui.QColor(self.colors["text"])
        col.setAlpha(40)
        self._base_band.set_look(col, pg.mkPen(self.colors["text"], width=1, style=QtCore.Qt.PenStyle.DotLine))
        self._base_band.setRegion(region)
        tag = pg.TextItem("baseline", color=self.colors["text"], anchor=(0, 1))
        tag.setPos(region[0], self.p_resp.getViewBox().viewRange()[1][0])
        self.p_resp.addItem(tag, ignoreBounds=True)
        self._base.append((self.p_resp, tag))

    def show_spikes(self, t: np.ndarray, y: np.ndarray, brushes: list, side=None) -> None:
        """A marker at each spike the spike sorter found, in its unit's color: just above it
        (side +1, ▼) or below it (-1, ▲), the way the spikes were found."""
        if not len(t):
            self.spikes.setData([], [])
            return
        symbols = "o" if side is None else ["t" if s > 0 else "t1" for s in side]
        self.spikes.setData(t, y, brush=brushes, symbol=symbols, size=9)

    def show_window(self, letters: set[str], w: tuple[float, float] | None, value_html: str) -> None:
        """Shade the picked column's window in this row; its value in orange above it."""
        self.strip.picked = letters
        self.strip.update()
        shown = w is not None and np.isfinite(w[1])
        if shown:
            col = QtGui.QColor(self.colors["wave"])
            col.setAlpha(38)
            self._win.set_look(col, pg.mkPen(self.colors["wave"], width=1))
        self._win.setRegion(tuple(w) if shown else None)
        self._wpos = w
        self.value.setHtml(f"<span style='font-weight:600; font-size:11pt; color:{self.colors['dim']}'>{value_html}</span>"
                           if value_html else "")
        self._place_value()

    def _place_value(self) -> None:
        vb = self.p_resp.getViewBox()
        (x0, x1), (y0, y1) = vb.viewRange()
        w = self._wpos
        x = (max(w[0], x0) + min(w[1], x1)) / 2 if w is not None and np.isfinite(w[1]) else (x0 + x1) / 2
        self.value.setPos(x, y1)

    # -- the mouse --------------------------------------------------------------------------
    def clicked_at(self, x: float, shift: bool) -> None:
        """A click on the trace is a point (in phase view, a phase); segments are picked on the
        strip under it."""
        if self.xf[0] == "phase":
            self.phase_clicked.emit(min(360.0, max(0.0, x)))
        else:
            self.point_clicked.emit(max(0.0, self.t_of(x)))

    def dragged(self, x0: float, x1: float, done: bool) -> None:
        a, b = sorted((x0, x1))
        if self._drag.getRegion() is None:
            col = QtGui.QColor(self.colors["dim"])
            col.setAlpha(50)
            self._drag.set_look(col, pg.mkPen(self.colors["dim"], width=1))
        self._drag.setRegion((a, b))
        if done:
            if self.xf[0] == "phase":
                self.phase_dragged.emit(max(0.0, a), min(360.0, b))
            else:
                self.time_dragged.emit(self.t_of(a), self.t_of(b))

    def drag_region(self) -> tuple[float, float] | None:
        """The dragged stretch in trial time (none in phase view)."""
        if self._drag.getRegion() is None or self.xf[0] == "phase":
            return None
        a, b = self._drag.getRegion()
        return self.t_of(a), self.t_of(b)

    def clear_drag(self) -> None:
        self._drag.setRegion(None)


class QuickRow(QtWidgets.QWidget):
    """Beside the preview's plots: the common measurements of what you clicked or dragged, on
    the trial shown, for every channel, straight away, two across under each channel's name.
    Click one to make it a column (measured in every trial)."""

    picked = QtCore.Signal(str, str)             # a measurement's key, its channel

    KEYS = ("value", "mean", "max", "min", "p2p", "slope", "area", "spikes")
    SHORT = {"value": "Value", "mean": "Mean", "max": "Max", "min": "Min", "p2p": "Peak-to-peak", "slope": "Slope",
             "area": "Area", "spikes": "Spikes"}

    def __init__(self):
        super().__init__()
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        self.lay = QtWidgets.QGridLayout()
        self.lay.setHorizontalSpacing(4)
        self.lay.setVerticalSpacing(3)
        self.lay.setColumnStretch(2, 1)             # the chips keep their own width, at the left
        outer.addLayout(self.lay)
        outer.addStretch(1)
        self.where = QtWidgets.QLabel()
        self.where.setObjectName("quickWhere")
        self.where.setWordWrap(True)
        self.lay.addWidget(self.where, 0, 0, 1, 3)
        self._rows: list = []
        self.show_values("", [])

    def show_values(self, where_html: str, channels: list[tuple[str, dict[str, str]]]) -> None:
        """channels: [(name, {key: "−54.2 mV"})], a line each; blank where: nothing picked yet."""
        for w in self._rows:
            self.lay.removeWidget(w)
            w.hide()
            w.deleteLater()
        self._rows = []
        self.where.setText(f"<b>{where_html}</b>" if where_html else
                           "Click the trace for the value there, a segment below for all of it, "
                           "or drag across a stretch")
        r = 1
        for ch, values in channels:                   # each channel's name, then its chips two across
            lab = QtWidgets.QLabel(f"{ch}:")
            lab.setObjectName("quickWhere")
            self.lay.addWidget(lab, r, 0, 1, 3)
            self._rows.append(lab)
            r += 1
            n = 0
            for key in self.KEYS:
                text = values.get(key)
                if text is None:
                    continue
                b = QtWidgets.QToolButton()
                b.setObjectName("quickValue")
                b.setAutoRaise(True)
                b.setText(f"{self.SHORT[key]} {text}")
                b.setToolTip(f"Add a column: {D.MEASUREMENTS[key][0].lower()} of {ch} over {where_html} "
                             "in every trial")
                b.clicked.connect(lambda _=False, key=key, ch=ch: self.picked.emit(key, ch))
                self.lay.addWidget(b, r + n // 2, n % 2)
                self._rows.append(b)
                n += 1
            if n == 0:                                # nothing picked yet: a placeholder the chips' height
                b = QtWidgets.QToolButton()
                b.setObjectName("quickValue")
                b.setEnabled(False)
                b.setText("—")
                self.lay.addWidget(b, r, 0)
                self._rows.append(b)
                n = 1
            r += (n + 1) // 2


# ------------------------------------------------------------------------------- what a column measures
WHAT = {"measure": "Measure", "formula": "Formula", "python": "Python"}
MEASURE_KINDS = ("measure", "level", "duration", "info")


def measure_tree() -> list[tuple[str, list[tuple[str, str, str, str]]]]:
    """The measurements, grouped: [(group, [(kind, key, label, tip)])], for the nested menus."""
    out = [(group, [("measure", k, D.MEASUREMENTS[k][0], D.MEASUREMENTS[k][2]) for k in keys])
           for group, keys in P.GROUPS]
    # the stimulus's level isn't here: the stimulus is a channel (P.SENT, or the one that recorded it), so
    # its level is a measurement of that channel, like any other
    out.append(("Trial", [("info", k, lab, "") for k, (lab, _) in P.INFO.items()]
                + [("duration", "", "Length of a segment", "How long it lasts, from the stimulus that was sent")]))
    return out


def measure_label(c: P.Column) -> str:
    """Where a column sits in the tree: "Amplitude › Mean"."""
    if c.kind == "level":                             # an older table's: read from the stimulus's settings
        return "Stimulus level (from its settings)"
    for group, items in measure_tree():
        for kind, key, label, _ in items:
            if kind == c.kind and (key == c.key or kind in ("level", "duration")):
                return f"{group} › {label}"
    return "Choose…"


def measure_menu(parent: QtWidgets.QWidget, pick) -> QtWidgets.QMenu:
    """A menu with a submenu for each group; pick(kind, key) gets the one chosen."""
    menu = QtWidgets.QMenu(parent)
    menu.setToolTipsVisible(True)
    for group, items in measure_tree():
        sub = menu.addMenu(group)
        sub.setToolTipsVisible(True)
        for kind, key, label, tip in items:
            a = sub.addAction(label, lambda kind=kind, key=key: pick(kind, key))
            a.setToolTip(tip)
    return menu


# ------------------------------------------------------------------------------- the column editor
class ColumnEditor(QtWidgets.QDialog):
    """A column's settings, in a small window of their own beside the table (move it by its
    title bar; it stays on screen and scrolls when long). Changes apply as you make them; Done
    keeps them, Cancel (or Esc) puts the column back as it was, or takes out a column just added."""

    def __init__(self, view: "PadView", k: int, new: bool = False):
        super().__init__(view.window(), QtCore.Qt.WindowType.Tool)
        self.view, self.k, self.new = view, k, new
        self.before = copy.deepcopy(view.pad.columns[k])
        self.setObjectName("colEditor")
        self.retitle()
        self.setMinimumWidth(340)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QtWidgets.QWidget()
        self.scroll.setWidget(inner)
        outer.addWidget(self.scroll)
        self.foot = QtWidgets.QHBoxLayout()               # outside the scroll, so always in view
        self.foot.setContentsMargins(12, 6, 12, 10)
        self.foot.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.setToolTip("Take this column out" if new else "Put the column back as it was")
        cancel.clicked.connect(self._cancel)
        self.foot.addWidget(cancel)
        done = QtWidgets.QPushButton("Done")
        done.setAutoDefault(False)                        # Return in a field doesn't close the window
        done.setToolTip("Close the column settings; changes are already applied")
        done.clicked.connect(self._done)
        self.foot.addWidget(done)
        outer.addLayout(self.foot)
        self.lay = QtWidgets.QVBoxLayout(inner)
        self.lay.setContentsMargins(12, 10, 12, 12)
        self.lay.setSpacing(6)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self.view.column_edited)
        self.build()

    @property
    def c(self) -> P.Column:
        return self.view.pad.columns[self.k]

    def _done(self) -> None:
        if self._timer.isActive():                        # a formula still waiting to apply
            self._timer.stop()
            self.view.column_edited()
        self.close()

    def _cancel(self) -> None:
        self._timer.stop()
        self.close()
        if not 0 <= self.k < len(self.view.pad.columns):
            return
        if self.new:
            self.view.remove_column(self.k)
            return
        c = self.c
        if c.name != self.before.name:
            self.view.rename(c, self.before.name)         # formulas and charts that use it follow it back
        vars(c).update(vars(self.before))
        self.view.column_edited()

    def keyPressEvent(self, e: QtGui.QKeyEvent) -> None:
        if e.key() == QtCore.Qt.Key.Key_Escape:
            self._cancel()
        else:
            super().keyPressEvent(e)

    def retitle(self) -> None:
        self.setWindowTitle(f"Column {self.k + 1} settings")

    def place(self, at: QtCore.QPoint | None = None) -> None:
        """Size to the settings (scrolling past most of the screen's height) and keep the whole
        window, title bar included, on the screen the DataPad is on."""
        win = self.view.window()
        screen = win.screen() or QtGui.QGuiApplication.primaryScreen()
        room = screen.availableGeometry()
        inner = self.scroll.widget()
        inner.adjustSize()
        bar = 30                                          # the title bar, roughly, before it's shown
        w = max(self.minimumWidth(), inner.sizeHint().width() + 24)
        h = min(inner.sizeHint().height() + self.foot.sizeHint().height() + 4, int(room.height() * 0.8))
        self.resize(w, h)
        at = at if at is not None else self.pos()
        x = max(room.left() + 8, min(at.x(), room.right() - w - 8))
        y = max(room.top() + bar, min(at.y(), room.bottom() - h - 8))
        self.move(x, y)

    def build(self) -> None:
        _clear(self.lay)
        c = self.c
        f = QtWidgets.QFormLayout()
        f.setHorizontalSpacing(8)
        title = symbol_field(QtWidgets.QLineEdit(c.title))     # tau typed shows as τ, Ohm as Ω
        title.setPlaceholderText(c.name)
        title.setToolTip("The name shown on the table and figures; _ makes a subscript (V_rest)")
        name = symbol_field(QtWidgets.QLineEdit(c.name))
        name.setToolTip("What formulas call it: letters, digits and _")
        name.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        unit = symbol_field(QtWidgets.QLineEdit(c.unit))
        unit.setPlaceholderText("automatic")
        kind = QtWidgets.QComboBox()
        for key, lab in WHAT.items():
            kind.addItem(lab, key)
        kind.setCurrentIndex(max(0, kind.findData("measure" if c.kind in MEASURE_KINDS else c.kind)))
        f.addRow("Name", title)
        f.addRow("Variable name", name)
        f.addRow("Unit", unit)
        f.addRow("What", kind)
        self.lay.addLayout(f)
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #c62828")
        def titled():
            t = title.text().strip()
            if t != c.title:                      # typed: yours from now on (cleared: automatic again)
                self._set(title=t, title_auto=not t, rebuild=not t)
        title.editingFinished.connect(titled)
        unit.editingFinished.connect(lambda: self._set(unit=unit.text().strip()))

        def renamed():
            new = name.text().strip()
            if new == c.name:
                return
            why = P.check_name(new, [n for n in self.view.pad.names() if n != c.name])
            if why:
                self.error.setText(why)
                name.setText(c.name)
                return
            self.view.rename(c, new)
        name.editingFinished.connect(renamed)
        kind.currentIndexChanged.connect(lambda *_: self._kind(kind.currentData()))
        body = QtWidgets.QFormLayout()
        if c.kind in MEASURE_KINDS:                    # what it measures: a menu of groups that open
            fn = QtWidgets.QPushButton(measure_label(c))
            fn.setToolTip("What to measure: open a group to see its measurements")
            fn.setStyleSheet("text-align: left; padding: 4px 8px")
            fn.setMenu(measure_menu(fn, self._measure_chosen))
            body.addRow("Measure", fn)
        if c.kind == "measure":
            ch = QtWidgets.QComboBox()
            ch.addItems(self.view.page.names())
            ch.setCurrentIndex(max(0, ch.findText(c.channel)))
            ch.currentIndexChanged.connect(lambda *_: self._set(channel=ch.currentText()))
            if c.key in D.SPIKE_KEYS:                 # what the spike sorter found, on its channel
                who = QtWidgets.QComboBox()
                who.addItem("Units ticked in Spikes", None)
                who.addItem("All units", [-1])
                ev = self.view.page.events
                for u in range(ev.n_units if ev is not None else 0):
                    who.addItem(f"Unit {u + 1}", [u])
                who.setCurrentIndex(max(0, who.findData(c.units)))
                who.setToolTip("Which spikes: the units ticked in the Spikes panel (they follow your ticks), "
                               "every unit, or one")
                who.currentIndexChanged.connect(lambda *_: self._set(units=who.currentData()))
                body.addRow("Of", QtWidgets.QLabel(f"spikes found on <b>{self.view.src.spike_channel()}</b>"))
                body.addRow("Units", who)
                if ev is None:
                    body.addRow("", QtWidgets.QLabel("No spikes found yet: find them in the Spikes panel"))
            else:
                body.addRow("Of", ch)
            if c.key == "when":                       # the value it times the trace to
                val = symbol_field(QtWidgets.QLineEdit(c.expr))
                val.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
                val.setPlaceholderText("0.63 * V_max")
                val.setToolTip("The value to find, in the channel's unit: a number, or a formula of the "
                               "columns to its left. The time is counted from the window's start.")
                val.textChanged.connect(lambda t: (setattr(c, "expr", t.strip()), self._timer.start()))
                body.addRow("Value", val)
                body.addRow("", self._inserts(val))
            over = QtWidgets.QComboBox()
            over.addItem("Its own window", "window")
            over.addItem("The row (whole trial, segment, pulse…)", "row")
            over.setCurrentIndex(max(0, over.findData(c.over)))
            over.setToolTip("Measure the stretch the row stands for, or a window of its own in the row's trial")
            over.currentIndexChanged.connect(lambda *_: self._set(over=over.currentData(), rebuild=True))
            body.addRow("Over", over)
            if c.over == "window":
                self._window_rows(body, with_part=True)
        elif c.kind == "level":
            self._window_rows(body, with_part=False, single=True)
        elif c.kind == "duration":
            self._window_rows(body, with_part=True)
        elif c.kind == "formula":
            e = symbol_field(QtWidgets.QLineEdit(c.expr))
            e.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
            e.setPlaceholderText("dV / I_B * 1000")
            e.textChanged.connect(lambda t: (setattr(c, "expr", t.strip()), self._timer.start()))
            body.addRow("=", e)
            body.addRow("", self._inserts(e))
        elif c.kind == "python":
            code = QtWidgets.QPlainTextEdit(c.expr)
            code.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
            code.setMinimumSize(360, 170)
            code.setPlaceholderText("# runs for each row: row.<name> is a column's value in it;\n"
                                    "# trace(channel) is the row's stretch, trace(channel, seg(\"B\").last(50))\n"
                                    "# a window of its own (samples, with .t in ms); spikes() their times.\n"
                                    "v = trace(\"Vm\", seg(\"B\").first(80))\nreturn fit_exp(v).tau")
            scope = QtWidgets.QComboBox()
            scope.addItem("For each row", "row")
            scope.addItem("Once, whole column (col.<name>)", "column")
            scope.setCurrentIndex(max(0, scope.findData(c.scope)))
            code.textChanged.connect(lambda: (setattr(c, "expr", code.toPlainText()), self._timer.start()))
            scope.currentIndexChanged.connect(lambda *_: self._set(scope=scope.currentData()))
            body.addRow("Runs", scope)
            body.addRow(code)
            body.addRow("", self._inserts(code))
        if c.kind != "info" or c.key != "group":        # how its numbers show
            fmt_row = QtWidgets.QWidget()
            fl = QtWidgets.QHBoxLayout(fmt_row)
            fl.setContentsMargins(0, 0, 0, 0)
            digits = QtWidgets.QSpinBox(minimum=0 if c.places else 1, maximum=12, value=c.digits)
            digits.setKeyboardTracking(False)
            how = QtWidgets.QComboBox()
            how.addItem("significant figures", False)
            how.addItem("decimal places", True)
            how.setCurrentIndex(1 if c.places else 0)
            how.setToolTip("How the column's numbers show in the table, its summary rows and the CSV. "
                           "The numbers themselves keep full precision")
            digits.valueChanged.connect(lambda v: self._set(digits=int(v)))
            how.currentIndexChanged.connect(lambda *_: self._set(places=bool(how.currentData()), rebuild=True))
            fl.addWidget(digits)
            fl.addWidget(how, 1)
            body.addRow("Format", fmt_row)
        self.lay.addLayout(body)
        self.lay.addWidget(self.error)
        err = self.view.tab.errors.get(c.name)
        if err:
            self.error.setText(err)
        if self.isVisible():                      # grew or shrank: fit again, where you put it
            QtCore.QTimer.singleShot(0, lambda: self.place(self.pos()))

    def _inserts(self, target) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(3)
        put = (lambda s: target.insert(s)) if isinstance(target, QtWidgets.QLineEdit) else \
            (lambda s: target.insertPlainText(s))
        for j, n in enumerate(self.view.pad.names()[:self.k]):
            b = QtWidgets.QToolButton(text=n)
            b.setToolTip(f"Put {n} in")
            b.clicked.connect(lambda _=False, n=n: (put(n), target.setFocus()))
            g.addWidget(b, j // 4, j % 4)
        fn = QtWidgets.QToolButton(text="Functions ▾")
        fn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QtWidgets.QMenu(fn)
        for key, tip in P.FUNC_HELP.items():
            m.addAction(tip, lambda key=key: (put(key + "("), target.setFocus()))
        fn.setMenu(m)
        g.addWidget(fn, 99, 0, 1, 4)
        return w

    def _window_rows(self, body: QtWidgets.QFormLayout, with_part: bool, single: bool = False) -> None:
        c = self.c
        segs = self.view.src.segments(self.view.preview_trial())
        many = any(P.send_of(s[0])[0] > 1 for s in segs)
        order = [s[0] for s in segs if P.send_of(s[0])[0] == 1]    # B: each row's own stimulus's B
        picked = set(c.sel.letters(order))
        w = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(3)
        for n, letter in enumerate(order):
            b = QtWidgets.QPushButton(letter)
            b.setCheckable(True)
            b.setChecked(letter in picked)
            b.setMinimumWidth(34)
            b.setToolTip(letter + (" of the stimulus each row is in" if many else "")
                         + ("" if single else "; shift-click for a run of segments"))
            b.clicked.connect(lambda _=False, L=letter: self._segment(L, single))
            g.addWidget(b, n // 6, n % 6)
        if c.sel.is_time():
            g.addWidget(QtWidgets.QLabel(f"<b>{c.sel.label()}</b> (a stretch of time)"), 9, 0, 1, 6)
        elif not order:
            g.addWidget(QtWidgets.QLabel("This trial has no segments: use Set window and drag"), 9, 0, 1, 6)
        elif not picked:                          # a later stimulus's segment, clicked on the strip (3B)
            g.addWidget(QtWidgets.QLabel(f"<b>{c.sel.label()}</b> (in every row)"), 9, 0, 1, 6)
        body.addRow("Segments", w)
        if with_part and not c.sel.is_time():
            part = QtWidgets.QWidget()
            pl = QtWidgets.QHBoxLayout(part)
            pl.setContentsMargins(0, 0, 0, 0)
            mode = QtWidgets.QComboBox()
            for key, text in (("all", "Whole"), ("first", "First"), ("last", "Last"), ("range", "Start +")):
                mode.addItem(text, key)
            mode.setCurrentIndex(max(0, mode.findData(c.sel.mode)))
            a = QtWidgets.QDoubleSpinBox(decimals=1, minimum=0, maximum=1e6, value=c.sel.a_ms, suffix=" ms")
            to = QtWidgets.QLabel("to +")
            b = QtWidgets.QDoubleSpinBox(decimals=1, minimum=0, maximum=1e6, value=c.sel.b_ms, suffix=" ms")
            for x in (a, b):
                x.setKeyboardTracking(False)

            def show():
                m = mode.currentData()
                a.setVisible(m != "all")
                to.setVisible(m == "range")
                b.setVisible(m == "range")

            def edited(*_):
                show()
                s = P.Selection.from_dict(c.sel.to_dict())
                s.mode, s.a_ms, s.b_ms = mode.currentData(), a.value(), b.value()
                self._set(sel=s)
            mode.currentIndexChanged.connect(edited)
            a.valueChanged.connect(edited)
            b.valueChanged.connect(edited)
            for x in (mode, a, to, b):
                pl.addWidget(x)
            pl.addStretch(1)
            show()
            body.addRow("Part", part)
        if not single:
            go = QtWidgets.QPushButton("Set window on the preview…")
            go.setToolTip("Then click a segment (shift-click for a run) or drag a stretch of time on the preview")
            go.clicked.connect(lambda: (self.close(), self.view.start_setting(self.c)))
            body.addRow("", go)

    def _measure_chosen(self, kind: str, key: str) -> None:
        """Picked from the Measure menu: a measurement, a stimulus value or trial info."""
        c = self.c
        if kind != c.kind:
            if kind == "measure" and key:
                c.key = key
            if kind == "info":
                c.key = key or "trial"
            self._kind(kind)
            if kind != "measure":
                return
        if kind == "info":
            self._set(key=key, rebuild=True)
            return
        self._measure_picked(key)

    def _measure_picked(self, key: str) -> None:
        c = self.c
        base_of = lambda k: ("rate" if k == "rate" else "n") if k in D.SPIKE_KEYS else "t" if k == "when" else "V"
        was = c.key
        c.key = key
        if base_of(key) != base_of(was) and not c.title and re.fullmatch(r"(V|y|n|rate|t)\d*", c.name):
            new = P.free_name(base_of(key), [n for n in self.view.pad.names() if n != c.name])
            self.view.rename(c, new)               # a default name follows what it measures
        else:
            self.view.column_edited()
        self.build()

    def _segment(self, letter: str, single: bool) -> None:
        shift = bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.view.set_segment(self.c, letter, shift and not single)
        self.build()

    def _set(self, rebuild: bool = False, **changes) -> None:
        for k, v in changes.items():
            setattr(self.c, k, v)
        self.view.column_edited()
        if rebuild:
            self.build()

    def _kind(self, kind: str) -> None:
        c = self.c
        c.kind = kind
        if kind == "measure" and not c.channel:
            c.channel = self.view.preview.resp_ch.currentText()
        if kind in ("measure", "level", "duration") and c.sel.is_time() and c.sel.t1 <= c.sel.t0:
            segs = self.view.src.segments(self.view.preview_trial())
            c.sel = P.Selection.seg(segs[1][0] if len(segs) > 1 else (segs[0][0] if segs else "A"))
        if kind == "info" and c.key not in P.INFO:
            c.key = "trial"
        if kind == "measure" and c.key not in D.MEASUREMENTS:
            c.key = "mean"
        if kind == "measure" and c.digits == P.Column.digits and not c.places:
            c.digits = P.MEASURE_DIGITS          # still the default figures: a measurement's default
        self.view.column_edited()
        self.build()


def _clear(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        if it.widget() is not None:
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout() is not None:
            _clear(it.layout())


# ------------------------------------------------------------------------------- the table
def _name_action(menu: QtWidgets.QMenu, html: str, fn, tip: str = "") -> None:
    """A menu item whose name has true subscripts (I<sub>B</sub>), which a QAction's text can't."""
    lab = QtWidgets.QLabel(html)
    lab.setTextFormat(QtCore.Qt.TextFormat.RichText)
    lab.setContentsMargins(20, 3, 20, 3)
    lab.setStyleSheet("QLabel:hover { background: palette(highlight); color: palette(highlighted-text); }")
    lab.setToolTip(tip)
    act = QtWidgets.QWidgetAction(menu)
    act.setDefaultWidget(lab)

    def released(_ev) -> None:
        top = menu
        while isinstance(top.parent(), QtWidgets.QMenu):
            top = top.parent()
        top.close()
        QtCore.QTimer.singleShot(0, fn)

    lab.mouseReleaseEvent = released
    menu.addAction(act)


class _Header(QtWidgets.QHeaderView):
    """Names with true subscripts and units; the picked column tinted (and a ⌘-clicked one, the
    X of a scatter); ▾ opens its editor; right-click for its menu."""

    menu_clicked = QtCore.Signal(int)
    plus_clicked = QtCore.Signal(QtCore.QPoint)   # the last column, "+": add a column
    context_clicked = QtCore.Signal(int, QtCore.QPoint)   # right-click on a column

    def __init__(self, view: "PadView"):
        super().__init__(QtCore.Qt.Orientation.Horizontal)
        self.view = view
        self.setSectionsClickable(True)
        self.setMinimumHeight(28)

    def _doc(self, idx) -> QtGui.QTextDocument:
        doc = QtGui.QTextDocument()
        doc.setDefaultFont(self.font())
        doc.setDocumentMargin(0)
        doc.setHtml(self.view.header_html(idx))
        return doc

    def _is_plus(self, idx: int) -> bool:
        return idx == self.view.first_col + len(self.view.pad.columns)

    def sectionSizeFromContents(self, idx):
        if self._is_plus(idx):
            return QtCore.QSize(34, 28)
        return QtCore.QSize(int(self._doc(idx).idealWidth()) + (30 if idx >= self.view.first_col else 12), 28)

    def mousePressEvent(self, ev):
        idx = self.logicalIndexAt(ev.position().toPoint())
        right = self.sectionViewportPosition(idx) + self.sectionSize(idx)
        if self._is_plus(idx):
            self.plus_clicked.emit(self.mapToGlobal(QtCore.QPoint(self.sectionViewportPosition(idx), self.height())))
            return
        if idx >= self.view.first_col and ev.position().x() > right - 20:
            self.menu_clicked.emit(idx)
            return
        super().mousePressEvent(ev)

    def contextMenuEvent(self, ev):
        idx = self.logicalIndexAt(ev.pos())
        if self.view.first_col <= idx < self.view.first_col + len(self.view.pad.columns):
            self.context_clicked.emit(idx, ev.globalPos())

    def paintSection(self, painter, rect, idx):
        painter.save()
        super().paintSection(painter, rect, -1)
        painter.restore()
        k = idx - self.view.first_col
        tok = style.tokens(self.view.page._mode)
        if self._is_plus(idx):                    # "+": add a column
            painter.save()
            f = QtGui.QFont(self.font())
            f.setBold(True)
            f.setPointSizeF(f.pointSizeF() * 1.3)
            painter.setFont(f)
            painter.setPen(QtGui.QColor(tok["focus"]))
            painter.drawText(QtCore.QRectF(rect), QtCore.Qt.AlignmentFlag.AlignCenter, "+")
            painter.restore()
            return
        painter.save()
        if k >= 0 and (k == self.view.picked or self.view.pad.columns[k].name == self.view.scatter_x):
            col = QtGui.QColor(tok["focus"])
            col.setAlpha(34)
            painter.fillRect(rect, col)
        doc = self._doc(idx)
        dw = doc.idealWidth()
        x = rect.right() - dw - 22 if k >= 0 else rect.left() + 6
        painter.translate(x, rect.top() + (rect.height() - doc.size().height()) / 2)
        doc.drawContents(painter)
        painter.restore()
        if k >= 0:
            painter.save()
            painter.setPen(QtGui.QColor(tok["subtle"]))
            painter.drawText(QtCore.QRectF(rect.right() - 18, rect.top(), 14, rect.height()),
                             QtCore.Qt.AlignmentFlag.AlignCenter, "▾")
            painter.restore()


class PadView(QtWidgets.QWidget):
    """The DataPad tab's middle (see the module's notes)."""

    columns_changed = QtCore.Signal()
    table_changed = QtCore.Signal()
    went_stale = QtCore.Signal()            # its trials or groups changed; it works the table out when next shown

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.src = PageSource(page)
        self.pad = P.Pad()
        self.tab = P.Table([])
        self.picked = -1
        self.scatter_x = ""                     # a column ⌘-clicked before the picked one: Scatter's X
        self.cur_row = -1                       # the table row the preview shows
        self.setting = ""                       # a column whose window is being set on the preview
        self.quick_sel: P.Selection | None = None   # what the quick measure row measures
        self.view_sel: P.Selection | None = None    # what stimulus time and phase show: segments, or a stretch
        self._stale = True
        self._shown = None                      # what the preview last drew
        self.first_col = 3                      # ☑, Trial, Row, then the columns
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(6)

        # -- the fx bar ------------------------------------------------------------------
        bar = QtWidgets.QFrame()
        bar.setObjectName("fxBar")
        bl = QtWidgets.QHBoxLayout(bar)
        bl.setContentsMargins(6, 3, 6, 3)
        bl.setSpacing(6)
        self.fx_name = QtWidgets.QLabel()
        self.fx_name.setMinimumWidth(40)
        fx = QtWidgets.QLabel("<i><b>fx</b></i>")
        fx.setObjectName("fx")
        self.fx = symbol_field(QtWidgets.QLineEdit())
        self.fx.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        self.fx.setPlaceholderText("Pick a column, or + Column")
        self.fx.setToolTip("The picked column, written out; change it and press Enter.\n"
                           "mean(Vm, B)  ·  max(Vm, B, first 20 ms)  ·  slope(Vm, 100-200 ms)  ·  mean(Vm, row)\n"
                           "by name too: mean(channel=Vm, window=B-D, part=last 50 ms)  ·  spikes(window=B, units=2)\n"
                           "length(B)  ·  = dV / I_B * 1000")
        self.fx.setMinimumWidth(120)
        self.fx_error = QtWidgets.QLabel()
        self.fx_error.setObjectName("fxError")
        self.fx_error.setMinimumWidth(0)
        self.fx_error.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        bl.addWidget(self.fx_name)
        bl.addWidget(fx)
        bl.addWidget(self.fx, 3)
        bl.addWidget(self.fx_error, 1)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(bar, 1)
        top.addWidget(QtWidgets.QLabel("Rows"))
        self.rows = QtWidgets.QComboBox()
        for key, lab in P.ROWS.items():
            self.rows.addItem(lab, key)
        self.rows.setToolTip("What makes a row: each trial; each segment of each trial (or just one letter); "
                             "each pulse of a train; each cycle of a sine, square, triangle or train; each "
                             "time bin of a width you choose (of the whole trial, a segment, or a stretch you "
                             "drag on the preview); each spike the spike sorter found (a moment: "
                             "Row start is its time); or stretches you add by hand (drag on the preview, "
                             "then Add to DataPad)")
        self.rows_seg = QtWidgets.QComboBox()
        self.rows_seg.setToolTip("Which segment's rows: every one, or one letter")
        self.rows_bin = QtWidgets.QLineEdit()
        self.rows_bin.setPlaceholderText("width (ms)")
        self.rows_bin.setFixedWidth(90)
        self.rows_bin.setValidator(QtGui.QDoubleValidator(0.0, 1e6, 4, self.rows_bin))
        self.rows_bin.setToolTip("How wide each time bin is, in ms. Only whole bins make rows.")
        top.addWidget(self.rows)
        top.addWidget(self.rows_seg)
        top.addWidget(self.rows_bin)
        self.btn_col = QtWidgets.QPushButton("+ Column")
        self.btn_col.setObjectName("addColumn")
        menu = QtWidgets.QMenu(self.btn_col)
        meas = measure_menu(menu, lambda kind, key: self.add_column(kind, key))
        meas.setTitle("Measure")
        menu.addMenu(meas)
        menu.addAction("Formula", lambda: self.add_column("formula"))
        menu.addAction("Python", lambda: self.add_column("python"))
        self.btn_col.setMenu(menu)
        self.btn_plot = QtWidgets.QPushButton("Plot…")
        self.btn_plot.setToolTip("Plot columns in a live chart: Y against X (Scatter), group by group as bars, "
                                 "boxes, violins or dots (Groups), or how one column's values are spread in bins "
                                 "(Histogram)")
        self.btn_scatter = QtWidgets.QPushButton("Scatter")
        self.btn_scatter.hide()                 # shown once two columns are picked (click, then ⌘-click)
        self.btn_recipe = QtWidgets.QToolButton(text="Recipe ▾")
        self.btn_recipe.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_recipe.setToolTip("A recipe is how this DataPad is made: what a row is, its columns, and the "
                                   "charts drawn from them. Save yours to use again on other trials")
        self.recipe_menu = QtWidgets.QMenu(self.btn_recipe)
        self.recipe_menu.setToolTipsVisible(True)
        self.recipe_menu.aboutToShow.connect(self._fill_recipe_menu)     # My recipes: as they are now
        self._fill_recipe_menu()
        self.btn_recipe.setMenu(self.recipe_menu)
        for w in (self.btn_col, self.btn_plot, self.btn_scatter, self.btn_recipe):
            top.addWidget(w)

        # -- preview, quick charts, table --------------------------------------------------
        self.split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.preview = Preview(self)
        self.split.addWidget(self.preview)        # the top band (the page's panels are a column beside all this)
        self.quick = QtWidgets.QWidget()
        self.quick_lay = QtWidgets.QVBoxLayout(self.quick)
        self.quick_lay.setContentsMargins(0, 0, 0, 0)
        self.split.addWidget(self.quick)
        bottom = QtWidgets.QWidget()
        tv = QtWidgets.QVBoxLayout(bottom)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(3)
        tv.addSpacing(4)
        tv.addLayout(top)                         # the fx bar sits under the preview, over the table
        trow = QtWidgets.QHBoxLayout()
        trow.addWidget(QtWidgets.QLabel("<b>Table</b>"))
        self.table_hint = QtWidgets.QLabel("click a header to pick its column, then the trace (a point), a segment "
                                           "or a drag above to measure there · its ▾ changes it · untick to leave a trial out")
        self.table_hint.setMinimumWidth(0)
        self.table_hint.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        trow.addWidget(self.table_hint, 1)
        trow.addWidget(QtWidgets.QLabel("Mean ± SEM by"))
        self.summary = QtWidgets.QComboBox()
        self.summary.setToolTip("Rows under the table: each column's mean ± SEM (n in the tooltip), of all rows, "
                                "each group, or each value of a column (by I_B: an I–V curve's points)")
        trow.addWidget(self.summary)
        self.btn_compare = QtWidgets.QPushButton("Compare…")
        self.btn_compare.setToolTip("A significance test: a column between two groups of rows (t-test, "
                                    "Mann–Whitney U) or three or more (ANOVA, Kruskal–Wallis), two columns "
                                    "row by row (paired t-test, Wilcoxon) or as a trend (Pearson's r, "
                                    "Spearman's ρ), or counts of rows in categories (chi-square, Fisher's exact)")
        self.tests_run: set[str] = set()          # the tests Compare… has worked out, this session
        trow.addWidget(self.btn_compare)
        tv.addLayout(trow)
        self.table = QtWidgets.QTableWidget()
        self.header = _Header(self)
        self.table.setHorizontalHeader(self.header)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.table.setWordWrap(False)
        tv.addWidget(self.table, 1)
        self.split.addWidget(bottom)
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 2)
        self.split.setStretchFactor(2, 3)
        self._split_placed = False               # the divider is put in place the first time the page shows
        self.split.splitterMoved.connect(self._split_moved)
        outer.addWidget(self.split, 1)

        self.fx.returnPressed.connect(self._fx_entered)
        self.rows.currentIndexChanged.connect(self._rows_picked)
        self.rows_seg.currentIndexChanged.connect(self._rows_picked)
        self.rows_bin.editingFinished.connect(self._rows_picked)
        self.btn_plot.clicked.connect(self.plot_dialog)
        self.btn_compare.clicked.connect(self.compare_dialog)
        self.btn_scatter.clicked.connect(lambda: self.scatter(*self._scatter_pair()) if self._scatter_pair() else None)
        self.summary.currentIndexChanged.connect(lambda *_: self.fill_table())
        self.header.sectionClicked.connect(self._header_clicked)
        self.header.sectionDoubleClicked.connect(lambda i: self.edit_column(i - self.first_col)
                                                 if i >= self.first_col else None)
        self.header.menu_clicked.connect(lambda i: self.edit_column(i - self.first_col))
        self.header.plus_clicked.connect(lambda at: self.btn_col.menu().exec(at))
        self.header.context_clicked.connect(self._header_menu)
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.itemChanged.connect(self._ticked)
        self.preview.segment_clicked.connect(self._segment_clicked)
        self.preview.point_clicked.connect(self._point_clicked)
        self.preview.phase_clicked.connect(self._phase_clicked)
        self.preview.phase_dragged.connect(self._phase_dragged)
        self.preview.xmode.setCurrentIndex(max(0, self.preview.xmode.findData(
            self.page.main.settings.value("analysis/pad_xmode", "trial"))))
        self.preview.xmode_changed.connect(self._xmode_picked)
        self.preview.time_dragged.connect(self._time_dragged)
        self.preview.btn_add.clicked.connect(self.add_manual_row)
        self.preview.quick.picked.connect(self.add_quick_column)
        for w in (self.preview.stim_ch, self.preview.resp_ch):
            w.currentIndexChanged.connect(lambda *_: self.draw_preview(force=True))
        self._resp_by_hand = ""                 # the stimulus channel, when you picked it as the response yourself
        self._code_seen: set[str] | None = None # Python columns' code run here before (see hold_code)
        self._code_asking = False
        self.preview.resp_ch.textActivated.connect(self._resp_picked)
        esc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), self)
        esc.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)   # anywhere in the DataPad
        esc.activated.connect(self.cancel)
        for w in (self.preview.glw, self.preview.glw.viewport(), self.preview.strip, self.table,
                  self.table.viewport(), self.header):
            w.installEventFilter(self)            # Esc where the shortcut doesn't reach (the plots take keys)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=40)
        self._timer.timeout.connect(self._when_ready)
        self._mode = style.LIGHT
        self.apply_theme(style.LIGHT)
        self._fill_rows_controls()
        self._fill_summary_choices()
        if self.page.main.settings.value("analysis/pad_folded", "false") == "true":
            self.preview.btn_fold.setChecked(True)

    # -- looks ------------------------------------------------------------------------------
    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QFrame#fxBar {{ border: 1px solid {t['field_border']}; border-radius: 6px;"
                           f" background: {t['field']}; }}"
                           f"QFrame#fxBar QLineEdit {{ border: 0; background: transparent; }}"
                           f"QLabel#fx {{ color: {t['focus']}; }}"
                           f"QLabel#fxError {{ color: {t['error']}; }}"
                           f"QPushButton#addColumn {{ color: {t['focus']}; font-weight: 600; border: 1px solid"
                           f" {t['focus']}; background: {t['selection']}; padding: 4px 12px; }}"
                           f"QToolButton#quickValue {{ border: 1px solid {t['field_border']}; border-radius: 10px;"
                           f" padding: 2px 9px; color: {t['ink']}; }}"
                           f"QToolButton#quickValue:hover {{ border-color: {t['focus']}; color: {t['focus']};"
                           f" background: {t['selection']}; }}"
                           f"QLabel#quickWhere {{ color: {t['subtle']}; }}"
                           f"QFrame#colEditor {{ background: {t['panel']}; border: 1px solid {t['field_border']};"
                           f" border-radius: 8px; }}")
        self.table_hint.setStyleSheet(f"color: {t['subtle']}")
        self.preview.apply_theme(mode)
        self._shown = None
        self.header.viewport().update()

    def folded_changed(self, on: bool) -> None:
        sizes = self.split.sizes()
        if on and sum(sizes):
            want = self.preview.sizeHint().height()
            self.split.setSizes([want, sizes[1], max(120, sum(sizes) - want - sizes[1])])
        elif not on:
            self._place_split()
        self.page.main.settings.setValue("analysis/pad_folded", "true" if on else "false")

    # -- the divider between the top band (the preview) and the table --------------------------
    BAND_SHARE = 0.45                           # the band's share of the height, until you drag the divider

    def _place_split(self) -> None:
        """Give the top band its share of the height: the one you last dragged it to, or BAND_SHARE."""
        sizes = self.split.sizes()
        room = sizes[0] + sizes[2]
        if room <= 0:
            self._split_placed = False           # not laid out yet: the next show tries again
            return
        if self.preview.btn_fold.isChecked():
            return
        try:
            share = float(self.page.main.settings.value("analysis/pad_band", self.BAND_SHARE))
        except (TypeError, ValueError):
            share = self.BAND_SHARE
        top = int(room * min(0.8, max(0.15, share)))
        self.split.setSizes([top, sizes[1], room - top])

    def _split_moved(self, *_) -> None:
        sizes = self.split.sizes()
        room = sizes[0] + sizes[2]
        if room > 0 and not self.preview.btn_fold.isChecked():
            self.page.main.settings.setValue("analysis/pad_band", round(sizes[0] / room, 3))

    # -- the quick charts -------------------------------------------------------------------
    def hold_quick(self, toolbar: QtWidgets.QWidget, canvas: QtWidgets.QWidget) -> None:
        self.quick_lay.addWidget(toolbar)
        self.quick_lay.addWidget(canvas, 1)

    def set_quick(self, on: bool) -> None:
        self.quick.setVisible(on)

    # -- keeping up -------------------------------------------------------------------------
    def excluded(self) -> set[int]:
        return self.page.hidden_blocks()

    def resp_channel(self) -> str:
        return self.preview.resp_ch.currentText()

    def _resp_picked(self, name: str) -> None:
        """The response channel picked by hand: remembered when it's the stimulus channel, so
        trials_changed leaves it there (it moves the response off the stimulus otherwise)."""
        self._resp_by_hand = name if name == (self.page.stim_channel.currentData() or "") else ""

    def trials_changed(self) -> None:
        names = self.page.names()
        stim = self.page.stim_channel.currentData() or ""
        for box, want in ((self.preview.stim_ch, stim or (P.SENT if P.SENT in names else names[0] if names else "")),
                          (self.preview.resp_ch, next((n for n in names if n != stim), names[0] if names else ""))):
            keep = box.currentText()
            if box is self.preview.resp_ch and keep == stim and keep != self._resp_by_hand:
                keep = ""       # left on what is now the stimulus (kept from before, or the stimulus channel
                                # was picked since): the response is the stimulus only when you chose that
            box.blockSignals(True)
            box.clear()
            box.addItems(names)
            box.setCurrentIndex(max(0, box.findText(keep if keep in names else want)))
            box.blockSignals(False)
        self._fill_rows_controls()
        self.data_changed()

    def data_changed(self) -> None:
        """The recordings, gains, fits or spikes changed: measure again."""
        self.pad.data_changed()
        self._shown = None
        self.refresh()

    def spikes_changed(self) -> None:
        """The spikes found, or the units ticked, changed: the spike columns and rows again."""
        self.pad.spikes_changed()
        self._shown = None
        self.refresh()

    def _when_ready(self) -> None:
        """The table, once a spike search that's about to start has finished: worked out before
        it, it would be worked out again straight after, with the spikes."""
        finder = getattr(self.page, "raw", None)
        if finder is not None and finder.search_pending():
            self._timer.start()
            return
        self._recompute()

    def current_changed(self) -> None:
        i = self.page.index()
        if not (0 <= self.cur_row < len(self.tab.rows)) or self.tab.rows[self.cur_row].trial != i:
            self.cur_row = next((k for k, r in enumerate(self.tab.rows) if r.trial == i), -1)
        if self.isVisible():
            self.draw_preview()
            self.preview.fit_all()                     # a trial clicked again: the whole of it again too
            self._mark_row()

    def refresh(self) -> None:
        self._stale = True
        self.went_stale.emit()
        if self.isVisible():
            self._timer.start()

    def fresh(self) -> None:
        """Work the table out now if it's waiting to be (the DataPad hidden, a chart of it showing)."""
        if self._stale:
            self._timer.stop()
            self._recompute()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._split_placed:
            self._split_placed = True
            QtCore.QTimer.singleShot(0, self._place_split)
        if self._stale:
            self._timer.start()

    def _retitle(self) -> None:
        """Columns not named by hand take a name from what they measure (padmodel.retitle)."""
        P.retitle(self.pad.columns, self.src)

    # -- Python columns that came with a file -----------------------------------------------
    CODE_OK = "analysis/pad_code_ok"            # code you wrote or said yes to, by its digest: not asked about again

    def _code_ok(self) -> set[str]:
        if self._code_seen is None:
            try:
                got = json.loads(self.page.main.settings.value(self.CODE_OK, "[]") or "[]")
            except (TypeError, ValueError):
                got = []
            self._code_seen = {d for d in got if isinstance(d, str)} if isinstance(got, list) else set()
        return self._code_seen

    def _remember_code(self) -> None:
        """The Python columns here are yours, or you said yes to them: they run without asking next time."""
        seen = self._code_ok()
        new = [d for d in P.code_digests(self.pad.columns) if d not in seen]
        if new:
            seen.update(new)
            try:
                kept = json.loads(self.page.main.settings.value(self.CODE_OK, "[]") or "[]")
            except (TypeError, ValueError):
                kept = []
            kept = [d for d in kept if isinstance(d, str)] if isinstance(kept, list) else []
            self.page.main.settings.setValue(self.CODE_OK, json.dumps((kept + new)[-500:]))

    def hold_code(self) -> None:
        """The columns just came from a file (a session's saved analysis, a recipe): any Python
        column whose code hasn't run here before waits (Pad.code_held), and you're asked, once the
        file is open. Code written here, or said yes to before, runs as it always did."""
        seen = self._code_ok()
        self.pad.code_held = any(d not in seen for d in P.code_digests(self.pad.columns))
        if self.pad.code_held and not self._code_asking:
            self._code_asking = True
            QtCore.QTimer.singleShot(0, self.ask_code)

    def ask_code(self) -> bool:
        """Whether to run the Python columns that came with a file, asked in so many words, the
        code there to read (Show Details). Yes is remembered for that code; no leaves them not
        run, and opening one asks again. True if they run."""
        self._code_asking = False
        cols = [c for c in self.pad.columns if c.kind == "python"]
        if not self.pad.code_held or not cols:
            self.pad.code_held = False
            return True
        B = QtWidgets.QMessageBox
        box = B(self.window())
        box.setIcon(B.Icon.Warning)
        box.setWindowTitle("Python columns")
        names = ", ".join(c.shown() for c in cols)
        box.setText(f"What you opened has {'a Python column' if len(cols) == 1 else f'{len(cols)} Python columns'} "
                    f"in its DataPad: {names}. Run {'it' if len(cols) == 1 else 'them'}?")
        box.setInformativeText(
            "A Python column is a small program. It runs on this computer as you: it can read, change or "
            "delete your files, and use the network. It came with the file and hasn't been run here.\n\n"
            "Run it only if you trust who made the file. Show Details has the code. Don't run leaves the "
            "column empty, and the rest of the DataPad works as usual: double-click the column to be asked again.")
        box.setDetailedText("\n\n".join(f"# {c.shown()} (runs for each {'row' if c.scope == 'row' else 'column'})\n"
                                         f"{c.expr}" for c in cols))
        run = box.addButton("Run", B.ButtonRole.AcceptRole)
        no = box.addButton("Don't run", B.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        if box.clickedButton() is not run:
            return False
        self.pad.code_held = False
        self._remember_code()
        self.data_changed()
        return True

    def _recompute(self) -> None:
        self._stale = False
        self._retitle()
        if not self.pad.code_held:
            self._remember_code()
        self.tab = self.pad.compute(self.src, skip=self.excluded())
        i = self.page.index()
        if not (0 <= self.cur_row < len(self.tab.rows)) or self.tab.rows[self.cur_row].trial != i:
            self.cur_row = next((k for k, r in enumerate(self.tab.rows) if r.trial == i), 0 if self.tab.rows else -1)
        self._fill_summary_choices()
        self.fill_table()
        self.draw_preview()
        self._show_fx()
        self.table_changed.emit()

    # -- the preview ------------------------------------------------------------------------
    def current(self) -> P.Column | None:
        return self.pad.columns[self.picked] if 0 <= self.picked < len(self.pad.columns) else None

    def preview_trial(self) -> int:
        if 0 <= self.cur_row < len(self.tab.rows):
            return self.tab.rows[self.cur_row].trial
        return self.page.index()

    def draw_preview(self, force: bool = False) -> None:
        self.preview.order_plots()
        k = self.cur_row - len(self.tab.rows)
        rows = getattr(self, "_sum_rows", [])
        if 0 <= k < len(rows) and rows[k][1]:         # a summary row picked: its average
            title, trials = rows[k]
            key = ("avg", tuple(trials), self.preview.stim_ch.currentText(), self.preview.resp_ch.currentText())
            if force or key != self._shown:
                self._shown = key
                self.preview.show_average(trials, title)
            return
        i = self.preview_trial()
        if not (0 <= i < len(self.page.blocks)) or self.page.blocks[i] is None:
            return
        if i in self.excluded():                       # unticked: its row is listed, but it isn't measured or drawn
            if force or self._shown != ("off", i):
                self._shown = ("off", i)
                self.preview.show_blank(f"trial {i + 1} is unticked: tick it in the Trials list to measure it")
            return
        others: list[int] = []                         # just the row's trial
        xf = self._xform(i)
        key = (i, self.preview.stim_ch.currentText(), self.preview.resp_ch.currentText(), repr(xf))
        if force or key != self._shown:                # the traces only when they change: picking stays quick
            self._shown = key
            self.preview.xf = xf
            self.preview.show_trial(i, others)
            self._preview_spikes(i)
        self._preview_window()

    def _xmode_picked(self) -> None:
        self.page.main.settings.setValue("analysis/pad_xmode", self.preview.xmode.currentData())
        self.draw_preview(force=True)

    def _view_base(self) -> P.Selection | None:
        """What stimulus time and phase show: the segments (or stretch) last clicked or dragged
        in trial time, else the picked column's."""
        if self.view_sel is not None:
            return self.view_sel
        c = self.current()
        if c is not None and c.kind in ("measure", "duration", "level") and c.over == "window" \
                and not c.sel.is_point():
            return P.Selection.seg(c.sel.first, c.sel.last) if not c.sel.is_time() else c.sel
        return None

    def _xform(self, i: int) -> tuple:
        """The x axis for trial i: ("trial",), ("time", a, b) or ("phase", starts, period, a, b)."""
        mode = self.preview.xmode.currentData()
        self._x_note = ""
        if mode == "trial":
            return ("trial",)
        base = self._view_base()
        segs = self.src.segments(i)
        w = base.window({s[0]: (s[1], s[2]) for s in segs}, [s[0] for s in segs]) if base is not None else None
        if w is None or w[1] <= w[0]:
            self._x_note = "click a segment or drag a stretch in Trial time first"
            return ("trial",)
        if mode == "time":
            return ("time", w[0], w[1])
        got = P.cycles(base, segs) if not base.is_time() else None
        if not got or not got[0]:
            self._x_note = (f"{base.label()} doesn't repeat: phase needs a sine, square, triangle or pulse train"
                            if not base.is_time() else "phase needs a segment: click one in Trial time")
            return ("time", w[0], w[1])
        starts, period = got
        return ("phase", tuple(round(x, 9) for x in starts), period, w[0], w[1])

    def spikes_restyled(self) -> None:
        """Unit colors or opacity changed: just the points again."""
        if self.isVisible():
            self._preview_spikes(self.preview_trial())

    def _preview_spikes(self, i: int) -> None:
        """Mark the ticked units' spikes on the response, when it's the channel they were found on."""
        if i in self.excluded():                       # an unticked trial isn't drawn
            return
        ev = self.page.events
        ch = self.preview.resp_ch.currentText()
        if ev is None or ch != self.src.spike_channel():
            self.preview.show_spikes(np.array([]), np.array([]), [])
            return
        m = (ev.block == i) & np.isin(ev.unit, list(self.page.raw.shown_units()))
        got = self.src.trace(i, ch)
        if got is None or not m.any():
            self.preview.show_spikes(np.array([]), np.array([]), [])
            return
        y, fs = got
        t = ev.t[m]
        units = ev.unit[m]
        k = np.clip((t * fs).round().astype(int), 0, len(y) - 1)
        xf = self.preview.xf
        if xf[0] == "time":
            keep = (t >= xf[1]) & (t < xf[2])
            x = t - xf[1]
        elif xf[0] == "phase":
            keep = (t >= xf[3]) & (t < xf[3] + len(xf[1]) * xf[2])
            x = ((t - xf[3]) % xf[2]) / xf[2] * 360
        else:
            keep, x = np.ones(len(t), bool), t
        side = self.page.raw.marker_side(ev.amplitude[m])
        lift = 0.10 * float(np.nanmax(y) - np.nanmin(y) or 1.0)      # well clear of the AP
        self.preview.show_spikes(x[keep], (y[k] + side * lift)[keep], self.page.raw.brushes(units[keep]),
                                 side[keep])

    def _preview_window(self) -> None:
        c = self.current()
        i = self.preview_trial()
        if i in self.excluded():                       # an unticked trial: the preview stays blank
            return
        k = self.cur_row
        row = self.tab.rows[k] if 0 <= k < len(self.tab.rows) else None
        segs = self.src.segments(i)
        order = [s[0] for s in segs]
        send = P.send_at(segs, row.t0) if row is not None and row.trial == i else 1
        seen = P.scoped(segs, send)                   # the column's B is B of the row's own stimulus
        seen_order = [s[0] for s in seen]
        letters, w, value = set(), None, ""
        if c is not None:
            if c.kind in ("measure", "level", "duration") and not (c.kind == "measure" and c.over == "row"):
                letters = {L if send == 1 or P.send_of(L)[0] > 1 else f"{send}{L}"
                           for L in c.sel.letters(seen_order)}
            wins = self.tab.windows.get(c.name)
            if wins is not None and row is not None and k < len(wins):
                w = wins[k]
            elif c.kind in ("level", "duration"):
                w = c.sel.window({s[0]: (s[1], s[2]) for s in seen}, seen_order)
            if row is not None and c.name in self.tab.values:
                text = self.tab.text[c.name][k] if c.name in self.tab.text else (c.fmt(self.tab.values[c.name][k]) or "—")
                value = f"{P.html_name(c.shown())} = {text} {self.tab.units.get(c.name, '')}".strip()
        if row is not None and row.t0 is not None and not letters and (
                self.pad.rows_mode in ("segment", "pulse") or
                (self.pad.rows_mode in P.SEG_ROWS and "·" in row.label)):      # a row in a segment: that segment
            letters = {row.label.split("·")[0]}
        label = f"trial {i + 1}" + (f" · row {row.label}" if row is not None and row.label else "")
        if c is not None:
            label += f" · {P.html_name(c.shown())}: {c.recipe()}"
        self.preview.info.setText(label)
        if self.quick_sel is None and c is not None and c.kind in ("measure", "duration") and \
                not (c.kind == "measure" and c.over == "row"):
            self.quick_sel = P.Selection.from_dict(c.sel.to_dict())
        if c is None or not letters:                  # nothing of a column's: show the quick row's own
            q = self.quick_sel
            if q is not None and not q.is_time():
                letters = set(q.letters(order))
            if q is not None and w is None:
                w = q.window({s[0]: (s[1], s[2]) for s in segs}, order)
        self.preview.show_window(letters, self._region(w, c), value)
        bw = self.page.baseline_window(i) if hasattr(self.page, "baseline_window") else None
        self.preview.show_baseline(None if bw is None or self.preview.xf[0] == "phase"
                                   else (self.preview.x_of(bw[0]), self.preview.x_of(bw[1])))
        notes = [n for n in (getattr(self, "_x_note", ""), self.pad.rows_note) if n]
        if notes:
            self.preview.info.setText(label + "".join(f" · <i>{n}</i>" for n in notes))
        self._show_quick()
        self.preview.btn_add.setVisible(self.pad.rows_mode == "manual")
        if hasattr(self.page, "_only_boxes"):
            self.page.selection_for_charts()       # quick charts on just the selection follow it

    def _region(self, w, c) -> tuple[float, float] | None:
        """The shaded window on the x axis shown."""
        xf = self.preview.xf
        if xf[0] == "phase":
            for sel in ((c.sel if c is not None and c.kind == "measure" else None), self.quick_sel):
                if sel is not None and sel.is_phase():
                    return (sel.ph0, sel.ph1)
            return None
        if w is None:
            return None
        return (self.preview.x_of(w[0]), self.preview.x_of(w[1]))

    def _phase_clicked(self, deg: float) -> None:
        """Click in phase view: the value at that phase, every cycle, averaged."""
        base = self._view_base()
        if base is None or base.is_time():
            return
        q = self.quick_sel = P.Selection.phase(base.first, base.last, deg, deg)
        c = self._target()
        if c is not None and c.kind == "measure":
            c.sel, c.over = P.Selection.from_dict(q.to_dict()), "window"
            if c.key in D.SPIKE_KEYS or c.key not in ("value", "start", "end"):
                c.key = "value"
            self.column_edited()
        else:
            self._preview_window()

    def _phase_dragged(self, d0: float, d1: float) -> None:
        """Drag in phase view: that part of every cycle."""
        base = self._view_base()
        self.preview.clear_drag()
        if base is None or base.is_time() or d1 - d0 < 0.5:
            return
        q = self.quick_sel = P.Selection.phase(base.first, base.last, d0, d1)
        c = self._target()
        if c is not None and c.kind == "measure":
            c.sel, c.over = P.Selection.from_dict(q.to_dict()), "window"
            if c.key == "value":
                c.key = "mean"
            self.column_edited()
        else:
            self._preview_window()

    def _target(self) -> P.Column | None:
        """The column a click or drag on the preview sets: the one being set, else the picked
        one, if it measures over a window."""
        c = self.pad.get(self.setting) if self.setting else self.current()
        return c if c is not None and c.kind in ("measure", "level", "duration") else None

    def _segment_clicked(self, letter: str, shift: bool) -> None:
        """Click a segment: measure it in the quick row, and the picked column measures over it
        (shift-click: a run of them)."""
        q = self.quick_sel
        if shift and q is not None and not q.is_time():
            order = [x[0] for x in self.src.segments(self.preview_trial())]
            a, b = q.first, letter
            if a in order and b in order and order.index(b) < order.index(a):
                a, b = b, a
            self.quick_sel = P.Selection(a, b)
        else:
            self.quick_sel = P.Selection.seg(letter)
        self.view_sel = P.Selection.seg(self.quick_sel.first, self.quick_sel.last)
        c = self._target()
        if c is not None:
            self.set_segment(c, letter, shift)
            self.stop_setting()
        else:
            self._preview_window()

    def _point_clicked(self, t: float) -> None:
        """Click on the trace: the value there, in the quick row, and the picked measurement
        becomes the value at that moment in every trial."""
        fs = float(self.page.blocks[self.preview_trial()]["sample_rate"]) if self.page.blocks else 1000.0
        t = round(t * fs) / fs                     # on a sample
        self.quick_sel = P.Selection.point(t)
        c = self._target()
        if c is not None and P.window_to_point(c, t):
            self.column_edited()
        else:
            self._preview_window()

    def _time_dragged(self, t0: float, t1: float) -> None:
        """Drag on the preview: the picked column measures over that stretch of time (with rows by
        hand, the stretch waits for Add to DataPad instead; with time bins over a stretch, it is
        the stretch they cover)."""
        if t1 - t0 > 1e-4:
            self.quick_sel = P.Selection.time(t0, t1)
            if self.preview.xf[0] == "trial":         # what stimulus time then shows
                self.view_sel = P.Selection.time(t0, t1)
        if self.pad.rows_mode == "manual" and not self.setting:
            self._show_quick()
            return
        if self.pad.rows_mode == "bin" and self.pad.rows_seg == P.SPAN and not self.setting and t1 - t0 > 1e-4:
            fs = self._preview_rate()                 # the bins cover this stretch, from a sample on
            self.pad.rows_span = [round(t0 * fs) / fs, round(t1 * fs) / fs] if fs else [t0, t1]
            self.preview.clear_drag()
            self._fill_rows_controls()
            self.columns_changed.emit()
            self.refresh()
            return
        c = self._target()
        if c is not None and P.window_to_time(c, t0, t1):
            self.column_edited()
        self.preview.clear_drag()
        self.stop_setting()
        self._preview_window()

    def start_setting(self, c: P.Column) -> None:
        self.setting = c.name
        self.preview.setting.setText(f"Setting {c.shown()}'s window: click a segment (shift-click for a run) "
                                     "or drag a stretch · Esc stops")
        self.preview.setting.show()
        if self.preview.btn_fold.isChecked():
            self.preview.btn_fold.setChecked(False)
        self.setFocus()

    def stop_setting(self) -> None:
        self.setting = ""
        self.preview.setting.hide()

    def eventFilter(self, obj, ev) -> bool:
        if ev.type() == QtCore.QEvent.Type.KeyPress and ev.key() == QtCore.Qt.Key.Key_Escape:
            self.cancel()
            return True
        return super().eventFilter(obj, ev)

    def cancel(self) -> None:
        """Esc: drop the stretch dragged on the preview, stop setting a window, and undo a
        half-typed fx bar."""
        self.stop_setting()
        self.preview.clear_drag()
        if self.fx.hasFocus():
            self.fx.clearFocus()
            self._show_fx()

    def set_segment(self, c: P.Column, letter: str, extend: bool) -> None:
        P.window_to_segment(c, letter, extend, self.src.segments(self.preview_trial()))
        self.column_edited()

    # -- rows -------------------------------------------------------------------------------
    def _fill_rows_controls(self) -> None:
        for w in (self.rows, self.rows_seg):
            w.blockSignals(True)
        self.rows.setCurrentIndex(max(0, self.rows.findData(self.pad.rows_mode)))
        letters = []
        for i in self.src.trials():
            for s in self.src.segments(i):
                L = P.send_of(s[0])[1]            # B stands for B of every stimulus sent
                if L not in letters:
                    letters.append(L)
        self.rows_seg.clear()
        self.rows_seg.addItem({"pulse": "every train", "cycle": "every repeating segment", "bin": "whole trial",
                               "spike": "whole trial"}.get(self.pad.rows_mode, "every segment"), "")
        for L in letters:
            self.rows_seg.addItem(L, L)
        if self.pad.rows_mode == "bin":             # bins can cover a stretch dragged on the preview, too
            span = self.pad.rows_span
            self.rows_seg.addItem(f"stretch {span[0] * 1000:.6g}–{span[1] * 1000:.6g} ms (drag to move it)" if span
                                  else "a stretch you drag on the preview", P.SPAN)
        self.rows_seg.setCurrentIndex(max(0, self.rows_seg.findData(self.pad.rows_seg)))
        self.rows_seg.setVisible(self.pad.rows_mode in P.SEG_ROWS)
        self.rows_bin.blockSignals(True)
        self.rows_bin.setText(f"{self.pad.rows_bin:g}" if self.pad.rows_bin > 0 else "")
        self.rows_bin.setVisible(self.pad.rows_mode == "bin")
        fs = self._preview_rate() if self.pad.rows_mode == "bin" else None
        self.rows_bin.setToolTip("How wide each time bin is, in ms. Only whole bins make rows."
                                 + (f" One sample of this recording lasts {1000 / fs:g} ms." if fs else ""))
        self.rows_bin.blockSignals(False)
        for w in (self.rows, self.rows_seg):
            w.blockSignals(False)

    def _preview_rate(self) -> float | None:
        """The sample rate (Hz) of the trial in the preview, on the response channel shown."""
        try:
            got = self.src.trace(self.preview_trial(), self.preview.resp_ch.currentText())
        except Exception:
            return None
        return float(got[1]) if got is not None and got[1] else None

    def _rows_picked(self, *_) -> None:
        self.pad.rows_mode = self.rows.currentData()
        self.pad.rows_seg = self.rows_seg.currentData() or ""
        if self.pad.rows_seg == P.SPAN and self.pad.rows_mode != "bin":
            self.pad.rows_seg = ""                    # a dragged stretch is the time bins' alone
        try:
            self.pad.rows_bin = max(0.0, float(self.rows_bin.text().replace(",", ".") or 0.0))
        except ValueError:
            self.pad.rows_bin = 0.0
        self._fill_rows_controls()
        self.columns_changed.emit()
        self.refresh()

    def _show_quick(self) -> None:
        """The quick row: the common measurements of what was last clicked or dragged, here,
        on every channel."""
        q = self.quick_sel
        i = self.preview_trial()
        if i in self.excluded():                       # an unticked trial isn't measured
            self.preview.quick.show_values("", [])
            return
        if not (0 <= i < len(self.page.blocks)) or self.page.blocks[i] is None:
            self.preview.quick.show_values("", [])
            return
        empty = [(ch, {}) for ch in self.page.names() if self.page.has(i, ch)]
        if q is None:
            self.preview.quick.show_values("", empty)
            return
        segs = self.src.segments(i)
        w = q.window({s[0]: (s[1], s[2]) for s in segs}, [s[0] for s in segs])
        if w is None:
            self.preview.quick.show_values(f"{q.label()} (not in this trial)", empty)
            return
        point = q.is_point() or (q.is_phase() and q.ph0 == q.ph1)
        keys = ("value",) if point else [k for k in QuickRow.KEYS if k != "value"]
        lines = []
        for ch in self.page.names():
            if not self.page.has(i, ch):
                continue
            u = self.src.unit(ch)
            out = {}
            for key in keys:
                if key in D.SPIKE_KEYS:
                    st = self.src.spikes(i)
                    if st is None or ch != self.src.spike_channel():
                        continue                  # spikes only where the spike sorter looked
                    v = P.measure_sel(self.src, i, ch, key, q, segs, st)
                else:
                    v = P.measure_sel(self.src, i, ch, key, q, segs)
                shown = str(int(v)) if key == "spikes" and np.isfinite(v) and float(v).is_integer() else P.fmt(v, 3)
                out[key] = f"{shown} {D.unit_of(key, u)}".strip() if np.isfinite(v) else "—"
            lines.append((ch, out))
        self.preview.quick.show_values(q.label(), lines)

    def add_quick_column(self, key: str, ch: str = "") -> None:
        """A quick-row value clicked: a column of it, measured over the same place in every trial."""
        q = self.quick_sel
        if q is None:
            return
        ch = ch or (self.src.spike_channel() if key in D.SPIKE_KEYS else self.resp_channel())
        c = P.quick_column(key, ch, self.src.unit(ch), q, self.pad.names())
        self.pad.columns.append(c)
        self.picked = len(self.pad.columns) - 1
        self.column_edited()

    def add_manual_row(self) -> None:
        got = self.preview.drag_region()
        if got is None:
            self.preview.info.setText("Drag across the preview first, then Add to DataPad")
            return
        self.pad.manual.append({"trial": self.preview_trial(), "t0": float(got[0]), "t1": float(got[1])})
        self.preview.clear_drag()
        self.columns_changed.emit()
        self.refresh()

    def clear_manual(self) -> None:
        self.pad.manual = []
        self.columns_changed.emit()
        self.refresh()

    # -- columns ----------------------------------------------------------------------------
    def add_column(self, kind: str, key: str = "") -> None:
        if kind == "python" and self.pad.code_held and not self.ask_code():
            return                               # the file's Python columns aren't to run: a new one wouldn't either
        names = self.pad.names()
        c0 = self.current()
        segs = self.src.segments(self.preview_trial())
        default = P.Selection.seg(segs[1][0] if len(segs) > 1 else (segs[0][0] if segs else "A"))
        q = self.quick_sel
        if q is not None and (not q.is_time() or q.is_point() or q.t1 > q.t0):
            sel = P.Selection.from_dict(q.to_dict())   # where you last clicked or dragged
        elif c0 is not None and c0.kind in ("measure", "duration") and not c0.sel.is_time():
            sel = P.Selection.from_dict(c0.sel.to_dict())
        else:
            sel = default
        resp = self.resp_channel()
        # trials without Complex Stimulus segments: measure the whole row (the trial) at first
        over = "row" if self.pad.rows_mode != "trial" or not segs else "window"
        c = P.new_column(kind, key, names, sel, over, resp, self.src.unit(resp), self.src.spike_channel(),
                         self.src.stim_units()[0])
        self.pad.columns.append(c)
        self.picked = len(self.pad.columns) - 1
        self.columns_changed.emit()
        self._recompute()
        QtCore.QTimer.singleShot(0, lambda: self.edit_column(self.picked, new=True))

    def edit_column(self, k: int, new: bool = False) -> None:
        if not 0 <= k < len(self.pad.columns):
            return
        self.pick(k, follow=False)
        if self.pad.code_held and self.pad.columns[k].kind == "python":
            self.ask_code()                      # yes or no, its editor opens: the code is yours to read and change
        old = getattr(self, "_editor", None)
        if old is not None:                      # one at a time: it moves to the column asked for
            old.close()
            old.deleteLater()
        ed = self._editor = ColumnEditor(self, k, new)
        idx = k + self.first_col
        x = self.header.sectionViewportPosition(idx)
        at = self.header.mapToGlobal(QtCore.QPoint(max(0, x), self.header.height()))
        top = self.window().geometry().top() + 40        # high in the program window, not under the table's header
        ed.place(QtCore.QPoint(at.x(), min(at.y(), top)))
        ed.show()
        ed.raise_()
        ed.activateWindow()

    def column_edited(self) -> None:
        self.columns_changed.emit()
        self._recompute()

    def pick(self, k: int, follow: bool = True) -> None:
        self.picked = k
        self.scatter_x = ""
        c = self.current()
        if follow and c is not None and c.kind in ("measure", "duration", "level") and c.over == "window":
            self.view_sel = None                  # stimulus time and phase follow the picked column
        self.header.viewport().update()
        self._tint()
        self.draw_preview()
        self._show_fx()

    def _header_clicked(self, idx: int) -> None:
        """Pick a column. ⌘-click a second (Ctrl elsewhere): the one picked before is X, this
        one Y, for Scatter."""
        if self.first_col <= idx < self.first_col + len(self.pad.columns):
            before = self.current()
            add = bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
            self.pick(idx - self.first_col)
            if add and before is not None and before is not self.current():
                self.scatter_x = before.name
                self.header.viewport().update()
                self._show_scatter()

    def _scatter_pair(self) -> tuple[str, str] | None:
        """(X, Y) for Scatter: the ⌘-clicked pair, if both are still number columns."""
        c = self.current()
        names = [k.name for k in self.pad.columns if k.name not in self.tab.text]
        if c is None or not self.scatter_x or self.scatter_x == c.name \
                or self.scatter_x not in names or c.name not in names:
            return None
        return self.scatter_x, c.name

    def _show_scatter(self) -> None:
        pair = self._scatter_pair()
        self.btn_scatter.setVisible(pair is not None)
        if pair:
            x, y = (P.html_name(self._shown_name(n)) for n in pair)
            self.btn_scatter.setToolTip(f"{y} against {x}, one point per row, in a Scatter chart")

    def _header_menu(self, idx: int, at: QtCore.QPoint) -> None:
        """Right-click a column: edit, plot, move or remove it, or scatter it against another."""
        k = idx - self.first_col
        c = self.pad.columns[k]
        menu = QtWidgets.QMenu(self)
        menu.addAction("Edit column…", lambda: self.edit_column(k))
        menu.addAction("Plot…", lambda: (self.pick(k), self.plot_dialog()))
        menu.addSeparator()
        menu.addAction("Move left", lambda: self.move_column(k, -1)).setEnabled(k > 0)
        menu.addAction("Move right", lambda: self.move_column(k, 1)).setEnabled(k < len(self.pad.columns) - 1)
        menu.addAction("Remove column", lambda: self.remove_column(k))
        menu.addSeparator()
        others = [o.name for o in self.pad.columns if o.name not in self.tab.text and o.name != c.name]
        if c.name not in self.tab.text and others:
            sub = menu.addMenu("Scatter against")
            sub.setToolTipsVisible(True)
            for n in others:
                _name_action(sub, P.html_name(self._shown_name(n)), lambda n=n: self.scatter(n, c.name),
                             f"{P.html_name(c.shown())} up, {P.html_name(self._shown_name(n))} across")
        menu.exec(at)

    def scatter(self, x: str, y: str) -> None:
        """Y against X, one point per row: a Scatter chart (live, on the whiteboard) of these
        columns, opened big in chart focus. Make a figure there turns it into a figure."""
        self._open_chart("Scatter", x, [y])

    def _open_chart(self, kind: str, *chosen) -> None:
        """A new Scatter, Groups or Histogram chart (padcharts.py) of the columns chosen here, big in chart focus."""
        chart = self.page.canvas.add(kind)
        if chart is None:
            return
        chart.choose(*chosen)
        self.page.single_plot.focus(chart)

    def rename(self, c: P.Column, new: str) -> None:
        old = c.name
        self.pad.rename(c, new)
        canvas = getattr(self.page, "canvas", None)
        for chart in (canvas.every() if canvas is not None else []):   # charts keep plotting it, under its new name
            if hasattr(chart, "column_renamed"):
                chart.column_renamed(old, new)
        self.column_edited()
        if canvas is not None:
            canvas.changed()                         # the layout remembers the new name

    def move_column(self, k: int, d: int) -> bool:
        cols = self.pad.columns
        if not 0 <= k + d < len(cols):
            return False
        cols[k], cols[k + d] = cols[k + d], cols[k]
        self.picked = k + d
        ed = getattr(self, "_editor", None)
        if ed is not None and ed.k in (k, k + d):        # its settings window follows it
            ed.k = k + d if ed.k == k else k
            ed.retitle()
        self.column_edited()
        return True

    def remove_column(self, k: int) -> None:
        if 0 <= k < len(self.pad.columns):
            ed = getattr(self, "_editor", None)
            if ed is not None:
                if ed.k == k:
                    ed.k = -1                            # its settings window goes with it
                    ed.close()
                elif ed.k > k:
                    ed.k -= 1
                    ed.retitle()
            self.pad.columns.pop(k)
            self.picked = min(self.picked, len(self.pad.columns) - 1)
            self.column_edited()

    def clear_columns(self) -> None:
        if self.pad.columns and QtWidgets.QMessageBox.question(
                self, "Clear the DataPad", "Take every column out?") == QtWidgets.QMessageBox.StandardButton.Yes:
            self.pad.columns = []
            self.picked = -1
            self.column_edited()

    def restored(self) -> None:
        """The DataPad was loaded with a session: show it."""
        self.picked = 0 if self.pad.columns else -1
        self._fill_rows_controls()
        self.data_changed()

    # -- the fx bar -------------------------------------------------------------------------
    def _show_fx(self) -> None:
        c = self.current()
        self.fx_name.setText(f"<b>{P.html_name(c.shown())}</b>" if c else "")
        if not self.fx.hasFocus():
            self.fx.setText(c.recipe() if c else "")
        self.fx.setReadOnly(c is None or c.kind == "python")
        self.fx_error.setText(self.tab.errors.get(c.name, "") if c else "")
        self._show_scatter()
        self.fx_error.setToolTip(self.fx_error.text())

    def _fx_entered(self) -> None:
        c = self.current()
        if c is None:
            return
        if c.kind == "python":
            self.edit_column(self.picked)
            return
        try:
            new = P.parse_recipe(self.fx.text(), c, self.page.names())
        except ValueError as e:
            self.fx_error.setText(str(e))
            return
        self.pad.columns[self.picked] = new
        self.fx.clearFocus()
        self.column_edited()

    # -- the table --------------------------------------------------------------------------
    def header_html(self, idx: int) -> str:
        fixed = {0: "", 1: "<b>Trial</b>", 2: "<b>Row</b>"}
        if idx in fixed:
            return fixed[idx]
        k = idx - self.first_col
        if not 0 <= k < len(self.pad.columns):
            return ""
        c = self.pad.columns[k]
        u = self.tab.units.get(c.name, "")
        err = c.name in self.tab.errors
        sub = style.tokens(self.page._mode)["subtle"]
        return (f"<b>{'⚠ ' if err else ''}{P.html_name(c.shown())}</b>"
                + (f" <span style='color:{sub}'>{u}</span>" if u else ""))

    def fill_table(self) -> None:
        cols, tab = self.pad.columns, self.tab
        excl = self.excluded()
        by = self.summary.currentData()
        inc = self._included_table()
        sums = P.summarize(inc, self.src, by) if by is not None and cols else []
        self._sum_rows = self._summary_trials(inc, by, sums)
        t = self.table
        t.blockSignals(True)
        t.setUpdatesEnabled(False)
        t.clearSpans()
        t.clearContents()
        t.setColumnCount(len(cols) + self.first_col + 1)       # the last: "+", to add a column
        t.setRowCount(len(tab.rows) + len(sums))
        tok = style.tokens(self.page._mode)
        dim = QtGui.QColor(tok["disabled_ink"])
        right = QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        Item = QtWidgets.QTableWidgetItem
        seen = set()
        for r, row in enumerate(tab.rows):
            out = row.trial in excl
            tick = Item()
            if row.trial not in seen:              # one tick per trial (on its first row)
                tick.setFlags(QtCore.Qt.ItemFlag.ItemIsUserCheckable | QtCore.Qt.ItemFlag.ItemIsEnabled)
                tick.setCheckState(QtCore.Qt.CheckState.Unchecked if out else QtCore.Qt.CheckState.Checked)
                tick.setToolTip("Untick to leave this trial out of the summary rows and plots")
            else:
                tick.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
            seen.add(row.trial)
            tick.setData(QtCore.Qt.ItemDataRole.UserRole, row.trial)
            t.setItem(r, 0, tick)
            name, k = self.src.group(row.trial)
            ti = Item(str(row.trial + 1))
            ti.setToolTip(f"{name}, trial {k} of the group" if name else "")
            t.setItem(r, 1, ti)
            t.setItem(r, 2, Item(row.label))
            for j, c in enumerate(cols):
                if out:
                    text = ""                          # not analyzed: tick it to measure it
                else:
                    text = tab.text[c.name][r] if c.name in tab.text else (c.fmt(tab.column(c.name)[r]) or "—")
                it = Item(text)
                it.setTextAlignment(right)
                if c.name in tab.errors:
                    it.setToolTip(tab.errors[c.name])
                t.setItem(r, j + self.first_col, it)
            if out:
                for j in range(1, len(cols) + self.first_col):
                    it = t.item(r, j)
                    f = it.font()
                    f.setStrikeOut(True)
                    it.setFont(f)
                    it.setForeground(dim)
        r0 = len(tab.rows)
        sub = QtGui.QColor(tok["subtle"])
        band = QtGui.QColor(tok["ground"])
        for k, (g, stats) in enumerate(sums):
            label = "all rows" if by == "all" else (g or "(no group)") if by == "group" else f"{self._shown_name(by)} = {g}"
            lab = Item(label)
            lab.setForeground(sub)
            t.setItem(r0 + k, 1, lab)
            t.setSpan(r0 + k, 1, 1, 2)
            for j, c in enumerate(cols):
                m, s, n = stats.get(c.name, (np.nan, np.nan, 0))
                text = (c.fmt(m) + (f" ± {c.fmt(s)}" if np.isfinite(s) and s > 0 else "")) if n else ""
                cell = Item(text)
                cell.setToolTip(f"mean ± SEM, n = {n}")
                cell.setForeground(sub)
                cell.setTextAlignment(right)
                t.setItem(r0 + k, j + self.first_col, cell)
            for j in range(len(cols) + self.first_col):
                if t.item(r0 + k, j) is None:
                    t.setItem(r0 + k, j, Item())
                t.item(r0 + k, j).setBackground(band)
        t.setColumnHidden(2, self.pad.rows_mode == "trial")
        t.resizeColumnsToContents()
        t.setColumnWidth(0, 26)
        t.setUpdatesEnabled(True)
        t.blockSignals(False)
        self._tint()
        self.header.viewport().update()
        self._mark_row()

    def _summary_trials(self, tab: P.Table, by, sums: list) -> list[tuple[str, list[int]]]:
        """Each summary row's (title, trials), keyed as P.summarize keys them."""
        keys = P.summary_keys(tab, self.src, by)
        out = []
        for g, _ in sums:
            trials = list(dict.fromkeys(r.trial for r, k in zip(tab.rows, keys) if k == g))
            title = ("Average of all rows" if by == "all" else f"Average of {g or '(no group)'}" if by == "group"
                     else f"Average where {self._shown_name(by)} = {g}")
            out.append((f"{title} · {len(trials)} trial{'' if len(trials) == 1 else 's'}", trials))
        return out

    def _shown_name(self, name: str) -> str:
        c = self.pad.get(name)
        return c.shown() if c else name

    def _fill_summary_choices(self) -> None:
        keep = self.summary.currentData() if self.summary.count() else "all"
        self.summary.blockSignals(True)
        self.summary.clear()
        self.summary.addItem("nothing", None)
        self.summary.addItem("all rows", "all")
        self.summary.addItem("group", "group")
        for c in self.pad.columns:
            self.summary.addItem(c.shown(), c.name)
        i = self.summary.findData(keep)
        self.summary.setCurrentIndex(i if i >= 0 else 1)
        self.summary.blockSignals(False)

    def _tint(self) -> None:
        tok = style.tokens(self.page._mode)
        col = QtGui.QColor(tok["focus"])
        col.setAlpha(20)
        cur = QtGui.QColor(tok["focus"])
        cur.setAlpha(45)
        self.table.blockSignals(True)
        for r in range(len(self.tab.rows)):
            for j in range(1, self.table.columnCount()):
                it = self.table.item(r, j)
                if it is None:
                    continue
                k = j - self.first_col
                on_col, on_row = k >= 0 and k == self.picked, r == self.cur_row
                it.setBackground(cur if on_col and on_row else col if (on_col or on_row) else QtGui.QBrush())
        self.table.blockSignals(False)

    def _mark_row(self) -> None:
        self._tint()
        if 0 <= self.cur_row < self.table.rowCount() and self.table.item(self.cur_row, 1) is not None:
            self.table.scrollToItem(self.table.item(self.cur_row, 1))

    def _cell_clicked(self, r: int, col: int) -> None:
        if r >= len(self.tab.rows):                 # a summary row: its trials' average in the preview
            k = r - len(self.tab.rows)
            rows = getattr(self, "_sum_rows", [])
            if k < len(rows) and rows[k][1]:
                self.cur_row = r
                self._shown = None
                self.draw_preview()
            return
        if col == 0:
            return
        self.cur_row = r
        if self.first_col <= col < self.first_col + len(self.pad.columns):
            if self.picked != col - self.first_col:
                self.scatter_x = ""
            self.picked = col - self.first_col
            self.header.viewport().update()
            self._show_fx()
        trial = self.tab.rows[r].trial
        if trial != self.page.index():
            self.page.current.setValue(trial + 1)    # draws the preview (current_changed)
        else:
            self.draw_preview()
        self._tint()

    def _ticked(self, item: QtWidgets.QTableWidgetItem) -> None:
        if item.column() != 0 or not item.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable:
            return
        trial = item.data(QtCore.Qt.ItemDataRole.UserRole)
        hidden = item.checkState() != QtCore.Qt.CheckState.Checked
        if trial is not None and (trial in self.excluded()) != hidden:
            self.page.set_hidden(("block", int(trial)), hidden)     # the Trials list follows

    def _included_table(self) -> P.Table:
        return self.tab.without(self.excluded())

    # -- recipes ----------------------------------------------------------------------------
    RECIPES = "analysis/pad_recipes"            # My recipes, {name: recipe}: kept with the app's settings
    PAD_CHARTS = ("Scatter", "Groups", "Bars", "Histogram")    # ("Bars": a recipe saved with the old chart)

    def _fill_recipe_menu(self) -> None:
        m = self.recipe_menu
        m.clear()
        m.addAction("Save to My recipes…", self.save_my_recipe).setToolTip(
            "Keep how this DataPad is made (rows, columns and its charts) under a name")
        mine = sorted(self.my_recipes(), key=str.lower)
        sub = m.addMenu("My recipes")
        sub.setToolTipsVisible(True)
        if not mine:
            sub.addAction("None yet: Save to My recipes… keeps one").setEnabled(False)
        for name in mine:
            sub.addAction(name, lambda n=name: self.apply_my_recipe(n)).setToolTip(
                "Make this DataPad's rows, columns and charts again, from the trials open now")
        if mine:
            sub.addSeparator()
            gone = sub.addMenu("Delete")
            for name in mine:
                gone.addAction(name, lambda n=name: self.delete_my_recipe(n))
        m.addSeparator()
        m.addAction("Save recipe to a file…", self.save_recipe).setToolTip("A file to hand to someone else")
        m.addAction("Apply a recipe file…", self.apply_recipe)
        for text, fn in ((None, None), ("Copy table", self.copy_table), ("Export CSV…", self.export_csv), (None, None),
                         ("Clear rows added by hand", self.clear_manual), ("Clear columns", self.clear_columns)):
            m.addSeparator() if text is None else m.addAction(text, fn)

    def my_recipes(self) -> dict:
        try:
            got = json.loads(self.page.main.settings.value(self.RECIPES, "{}") or "{}")
        except (TypeError, ValueError):
            got = {}
        return got if isinstance(got, dict) else {}

    def _pad_charts(self) -> list:
        """The DataPad's charts on the board showing."""
        canvas = getattr(self.page, "canvas", None)
        return [c for c in (canvas.here() if canvas is not None else []) if c.kind in self.PAD_CHARTS]

    def recipe_state(self) -> dict:
        """The recipe: what a row is, the columns, and the settings of the charts drawn from them.
        Not the rows added by hand, nor a chart's points typed in or left out: those belong to
        these trials."""
        st = self.pad.state()
        st.pop("manual", None)
        st["charts"] = [{"kind": c.kind, "name": c.name, "fields": s["fields"], "look": s["look"]}
                        for c, s in ((c, c.state()) for c in self._pad_charts())]
        return st

    def apply_recipe_state(self, state: dict) -> None:
        """Make the recipe here: its rows and columns, then its charts (one already open with
        the same settings isn't opened twice), the first of them big in chart focus."""
        charts = state.get("charts") or []
        state = {k: v for k, v in state.items() if k != "charts"}
        state["manual"] = self.pad.manual
        try:
            self.pad.restore(state)
        finally:
            self.hold_code()                     # a recipe file's Python columns wait for a yes
        self.restored()
        self.columns_changed.emit()
        canvas = getattr(self.page, "canvas", None)
        if canvas is None:
            return
        have = [(c.kind, c.state()["fields"]) for c in self._pad_charts()]
        first = None
        for ch in charts:
            if not isinstance(ch, dict) or ch.get("kind") not in self.PAD_CHARTS:
                continue
            if ch["kind"] == "Bars":                 # the old Bars chart: Groups, shown as bars
                ch = {**ch, "kind": "Groups", "fields": {"show": "bars", **(ch.get("fields") or {})}}
            fields = ch.get("fields") if isinstance(ch.get("fields"), dict) else {}
            if (ch["kind"], fields) in have:
                first = first or next(c for c in self._pad_charts() if (c.kind, c.state()["fields"]) == (ch["kind"], fields))
                continue
            taken = {c.name for c in canvas.here()}
            new = canvas.add(ch["kind"])
            if new is None:
                continue
            name = ch.get("name") if ch.get("name") and ch.get("name") not in taken else new.name
            new.restore({"name": name, "fields": fields, "look": ch.get("look") or {}})
            have.append((ch["kind"], fields))
            first = first or new
        if first is not None:
            canvas.changed()
            self.page.single_plot.focus(first)

    def save_my_recipe(self) -> None:
        if not self.pad.columns:
            QtWidgets.QMessageBox.information(self, "My recipes", "Nothing to save yet: add a column first.")
            return
        name, ok = QtWidgets.QInputDialog.getText(self, "Save to My recipes", "Name of the recipe:")
        name = name.strip()
        if not ok or not name:
            return
        mine = self.my_recipes()
        if name in mine and QtWidgets.QMessageBox.question(
                self, "My recipes", f"There's already a recipe called {name}. Replace it?") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        mine[name] = self.recipe_state()
        self.page.main.settings.setValue(self.RECIPES, json.dumps(mine))

    def apply_my_recipe(self, name: str) -> None:
        state = self.my_recipes().get(name)
        if not isinstance(state, dict):
            return
        if self.pad.columns and QtWidgets.QMessageBox.question(
                self, "My recipes", f"Replace this DataPad's rows and columns with the recipe {name}?") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.apply_recipe_state(state)

    def delete_my_recipe(self, name: str) -> None:
        mine = self.my_recipes()
        if name in mine and QtWidgets.QMessageBox.question(
                self, "My recipes", f"Delete the recipe {name}? This can't be undone.") \
                == QtWidgets.QMessageBox.StandardButton.Yes:
            mine.pop(name)
            self.page.main.settings.setValue(self.RECIPES, json.dumps(mine))

    def save_recipe(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the recipe", "recipe.newtpad",
                                                        "DataPad recipe (*.newtpad)")
        if path:
            Path(path).write_text(json.dumps(self.recipe_state(), indent=1))

    def apply_recipe(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Apply a recipe", "", "DataPad recipe (*.newtpad)")
        if not path:
            return
        try:
            state = json.loads(Path(path).read_text())
        except (OSError, ValueError) as e:
            QtWidgets.QMessageBox.warning(self, "DataPad", f"Couldn't read the recipe: {e}")
            return
        if not isinstance(state, dict):
            QtWidgets.QMessageBox.warning(self, "DataPad", "That file isn't a DataPad recipe.")
            return
        self.apply_recipe_state(state)

    def copy_table(self) -> None:
        rows = P.to_csv(self.tab, self.pad.columns)
        QtWidgets.QApplication.clipboard().setText("\n".join("\t".join(r) for r in rows))

    def export_csv(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export the table", "datapad.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", newline="") as f:
                csv.writer(f).writerows(P.to_csv(self.tab, self.pad.columns))

    # -- plotting ---------------------------------------------------------------------------
    def snapshot(self, cols: list[str]) -> dict:
        """The numbers a figure plots: these columns of the ticked rows, their groups and the
        groups' colors and opacity."""
        tab = self._included_table()
        groups = [self.src.group(r.trial)[0] for r in tab.rows]
        names = [n for n, _ in self.page.shown]
        colors = {n: self.page.group_color(g) for g, n in enumerate(names)}
        return {"rows": [r.trial + 1 for r in tab.rows], "groups": groups, "colors": colors,
                "alpha": self.page.trial_opacity() or 1.0,       # the Groups' Opacity (Auto: solid)
                "cols": {c: [float(v) for v in tab.column(c)] for c in cols if c in tab.values},
                "units": {c: tab.units.get(c, "") for c in cols}}

    def plot_dialog(self) -> None:
        names = [c.name for c in self.pad.columns if c.name not in self.tab.text]
        if not names:
            QtWidgets.QMessageBox.information(self, "Plot", "Nothing to plot yet. Add a column of numbers "
                                              "first: + Column, then Measure.")
            return
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Plot")
        f = QtWidgets.QFormLayout(dlg)
        kind = QtWidgets.QComboBox()
        kind.addItem("Y against X", "xy")
        kind.addItem("Groups (bars, boxes, violins or dots)", "bar")
        kind.addItem("Histogram (rows in each bin of X)", "hist")
        x = QtWidgets.QComboBox()
        x.addItem("Row order", "")
        for n in names:
            x.addItem(self._shown_name(n), n)
        ys = QtWidgets.QListWidget()
        for n in names:
            it = QtWidgets.QListWidgetItem(self._shown_name(n))
            it.setData(QtCore.Qt.ItemDataRole.UserRole, n)
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Unchecked)
            ys.addItem(it)
        for box in (kind, x):                       # nothing chosen for you: you choose what to plot
            box.setPlaceholderText("Choose…")
            box.setCurrentIndex(-1)
        ys.setMaximumHeight(160)
        f.addRow("Kind", kind)
        f.addRow("X", x)
        f.addRow("Y", ys)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        ok = bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        ok.setText("Open chart")
        todo = QtWidgets.QLabel()                   # what is still to choose (never what to choose)
        todo.setObjectName("fxError")

        def ready(*_) -> None:
            """Open only once the kind, the Y columns and (for Y against X) the X are chosen."""
            hist = kind.currentData() == "hist"       # a histogram counts X's values: it has no Y
            x.setEnabled(kind.currentData() != "bar")
            ys.setEnabled(not hist)
            ticked = any(ys.item(k).checkState() == QtCore.Qt.CheckState.Checked for k in range(ys.count()))
            left = (["Kind"] if kind.currentIndex() < 0 else []) \
                + (["X"] if kind.currentData() != "bar" and x.currentIndex() < 0 else []) \
                + (["X (a column: a histogram can't count the row order)"]
                   if hist and x.currentIndex() >= 0 and not x.currentData() else []) \
                + ([] if ticked or hist else ["Y (tick one or more)"])
            todo.setText("Still to choose: " + ", ".join(left) if left else "")
            ok.setEnabled(not left)

        kind.currentIndexChanged.connect(ready)
        x.currentIndexChanged.connect(ready)
        ys.itemChanged.connect(ready)
        ready()
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(todo)
        f.addRow(bb)
        if not dlg.exec():
            return
        if kind.currentData() == "hist":
            self._open_chart("Histogram", x.currentData())   # its bin width is typed in the chart's settings
            return
        picked = [ys.item(k).data(QtCore.Qt.ItemDataRole.UserRole) for k in range(ys.count())
                  if ys.item(k).checkState() == QtCore.Qt.CheckState.Checked]
        if not picked:
            return
        if kind.currentData() == "bar":
            self._open_chart("Groups", picked)     # how to show them is chosen in its settings
        else:
            self._open_chart("Scatter", x.currentData(), picked)

    def compare_dialog(self) -> None:
        """Compare…: a significance test (stats.py) of a column between two groups of rows or
        across three or more, of two columns over the same rows (paired, or as a trend), or of
        how many rows fall in each category. Nothing is chosen for you, and the result says
        what was found, not what to make of it."""
        import html
        from . import stats as ST
        tab = self._included_table()
        names = [c.name for c in self.pad.columns if c.name in tab.values]
        if not names:
            QtWidgets.QMessageBox.information(self, "Compare", "Nothing to compare yet. Add a column of numbers "
                                              "first: + Column, then Measure.")
            return
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Compare")
        f = QtWidgets.QFormLayout(dlg)
        what, col, by, ga, gb, col2, by2, test = (QtWidgets.QComboBox() for _ in range(8))
        groups = QtWidgets.QListWidget()            # three or more groups: the ones ticked
        groups.setMaximumHeight(110)
        tests = {"groups": ST.UNPAIRED, "many": ST.MANY, "paired": ST.PAIRED, "trend": ST.TREND, "counts": ST.COUNTS}
        for key, label in (("groups", "Two groups of rows"), ("many", "Three or more groups of rows"),
                           ("paired", "Two columns, row by row (paired)"), ("trend", "Two columns, as a trend"),
                           ("counts", "Counts of rows in categories")):
            what.addItem(label, key)
        for box in (col, col2):
            for n in names:
                box.addItem(self._shown_name(n), n)
        for box in (by, by2):
            box.addItem("Group", "group")
            for c in self.pad.columns:
                box.addItem(f"Each value of {c.shown()}", c.name)
        for box in (what, col, by, ga, gb, col2, by2, test):      # nothing chosen for you
            box.setPlaceholderText("Choose…")
            box.setCurrentIndex(-1)
        out = QtWidgets.QLabel()
        out.setTextFormat(QtCore.Qt.TextFormat.RichText)
        out.setWordWrap(True)
        out.setMinimumWidth(420)
        out.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        todo = QtWidgets.QLabel()                   # what is still to choose (never what to choose)
        todo.setObjectName("fxError")
        todo.setWordWrap(True)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        copy = bb.addButton("Copy result", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        plain: list[str] = []
        # each row of the form, and the kinds of comparison it belongs to
        rows = (("Column", col, ("groups", "many", "paired", "trend")), ("Split by", by, ("groups", "many", "counts")),
                ("Group A", ga, ("groups",)), ("Group B", gb, ("groups",)), ("Groups", groups, ("many",)),
                ("With column", col2, ("paired", "trend")), ("And by", by2, ("counts",)))
        f.addRow("Compare", what)
        for label, w, _when in rows:
            f.addRow(label, w)
        f.addRow("Test", test)
        role = QtCore.Qt.ItemDataRole.UserRole

        def used(design) -> list:
            return [(label, w) for label, w, when in rows if design in when or (design is None and w is col)]

        def show_rows() -> None:
            on = [w for _label, w in used(what.currentData())]
            for _label, w, _when in rows:
                w.setVisible(w in on)
                f.labelForField(w).setVisible(w in on)

        def fill_tests(*_) -> None:
            test.blockSignals(True)
            test.clear()
            for k in tests.get(what.currentData(), ()):
                test.addItem(ST.TESTS[k][0], k)
                test.setItemData(test.count() - 1, ST.TESTS[k][1], QtCore.Qt.ItemDataRole.ToolTipRole)
            test.setCurrentIndex(-1)
            test.blockSignals(False)
            show_rows()
            run()

        def fill_groups(*_) -> None:
            keys = P.summary_keys(tab, self.src, by.currentData()) if by.currentIndex() >= 0 else []
            for box in (ga, gb):
                box.blockSignals(True)
                box.clear()
                for g in dict.fromkeys(keys):
                    box.addItem(g or "(no group)", g)
                box.setCurrentIndex(-1)
                box.blockSignals(False)
            groups.blockSignals(True)
            groups.clear()
            for g in dict.fromkeys(keys):
                it = QtWidgets.QListWidgetItem(g or "(no group)")
                it.setData(role, g)
                it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(QtCore.Qt.CheckState.Unchecked)
                groups.addItem(it)
            groups.blockSignals(False)
            run()

        def split(box) -> tuple[str, list[str]]:
            """A Split by box's name, and each row's category (a number column's blank is "")."""
            k = box.currentData()
            return ("Group" if k == "group" else self._shown_name(k)), P.summary_keys(tab, self.src, k)

        def count_table(rn, cn, obs, expected=None) -> str:
            """The counts as a table (and, with expected, what each would be if the two splits
            had nothing to do with each other); the same goes in the copied text."""
            cell = "<td align='right' style='padding:2px 10px'>"
            head = "".join(f"{cell}{html.escape(c)}</td>" for c in cn)
            body = [f"<tr><td></td>{head}</tr>"]
            plain.append("\t".join([""] + cn))
            for i, name in enumerate(rn):
                cells = [f"{int(obs[i, j])}" + (f" ({expected[i, j]:.1f})" if expected is not None else "")
                         for j in range(len(cn))]
                plain.append("\t".join([name] + cells))
                body.append(f"<tr><td style='padding:2px 10px 2px 0'>{html.escape(name)}</td>"
                            + "".join(f"{cell}{c}</td>" for c in cells) + "</tr>")
            return "<table cellspacing='0'>" + "".join(body) + "</table>"

        def run(*_) -> None:
            design = what.currentData()
            ticked = [groups.item(i) for i in range(groups.count())
                      if groups.item(i).checkState() == QtCore.Qt.CheckState.Checked]
            left = []
            for label, w in [("Compare", what)] + used(design) + ([("Test", test)] if design else []):
                if w is groups:
                    if len(ticked) < 3:
                        left.append("Groups (tick 3 or more)")
                elif w.currentIndex() < 0:
                    left.append(label)
            out.setText("")
            plain.clear()
            copy.setEnabled(False)
            if left:
                todo.setText("Still to choose: " + ", ".join(left))
                return
            name, assumes = ST.TESTS[test.currentData()]
            unit = "" if design == "counts" else tab.units.get(col.currentData(), "")
            u = f" {unit}" if unit else ""
            table, lines = "", []                   # the counts' table; the lines under the title
            try:
                if design in ("groups", "many"):
                    v, keys = tab.values[col.currentData()], P.summary_keys(tab, self.src, by.currentData())
                    pick = lambda g: v[np.array([k == g for k in keys], bool)]
                    title = col.currentText()
                    if design == "many":
                        sides = tuple(it.text() for it in ticked)
                        r = ST.compare_many(test.currentData(), [pick(it.data(role)) for it in ticked])
                    else:
                        if ga.currentData() == gb.currentData():
                            raise ValueError("Group A and Group B are the same group")
                        sides = (ga.currentText(), gb.currentText())
                        r = ST.compare(test.currentData(), pick(ga.currentData()), pick(gb.currentData()))
                elif design in ("paired", "trend"):
                    if col.currentData() == col2.currentData():
                        raise ValueError("The two columns are the same column")
                    a, b = tab.values[col.currentData()], tab.values[col2.currentData()]
                    if design == "paired":
                        sides, title = (col.currentText(), col2.currentText()), "row by row"
                        r = ST.compare(test.currentData(), a, b)
                    else:
                        title = f"{col.currentText()} and {col2.currentText()}"
                        r = ST.trend(test.currentData(), a, b)
                else:
                    if by.currentData() == by2.currentData():
                        raise ValueError("The two splits are the same split")
                    (n1, k1), (n2, k2) = split(by), split(by2)
                    blank = lambda box, k: k == "" and box.currentData() != "group"     # nothing measured
                    lab = lambda box, n, k: (k or "(no group)") if box.currentData() == "group" else f"{n} = {k}"
                    pairs = [(lab(by, n1, a), lab(by2, n2, b)) for a, b in zip(k1, k2)
                             if not blank(by, a) and not blank(by2, b)]
                    rn, cn, obs = ST.crosstab([a for a, _ in pairs], [b for _, b in pairs])
                    title = f"{n1} by {n2}"
                    try:
                        r = ST.counts(test.currentData(), obs)
                    except ValueError:                  # the counts are still worth seeing
                        if obs.size:
                            table = count_table(rn, cn, obs)
                            out.setText(f"<b>{html.escape(title)}</b>{table}")
                            plain.clear()
                        raise
                    table = count_table(rn, cn, obs, r.expected if r.test == "chi2" else None)
            except ValueError as e:
                todo.setText(str(e))
                return
            todo.setText("")
            self.tests_run.add(r.test)
            head, table_rows = f"{name}: {title}", list(plain)
            if design in ("groups", "paired", "many"):
                for k, (side, m, n) in enumerate(zip(sides, r.centre, r.n)):
                    lines.append(f"{side}: mean ± SEM = {P.fmt(m)} ± {P.fmt(r.sem[k])}{u}, n = {n}" if r.sem
                                 else f"{side}: median = {P.fmt(m)}{u}, n = {n}")
            if design == "many":
                lines.append(f"{r.stat_name} = {P.fmt(r.stat)}, df = {' and '.join(f'{d:.3g}' for d in r.df)}, "
                             f"{ST.p_text(r.p)}")
            elif design == "trend":
                lines.append(f"{r.stat_name} = {r.stat:.3f}, n = {r.n}, {ST.p_text(r.p)} (two-sided)")
            elif design == "counts":
                if r.test == "chi2":
                    lines.append("In brackets: the count expected if the two had nothing to do with each other")
                    lines.append(f"{r.stat_name} = {P.fmt(r.stat)}, df = {r.df}, {ST.p_text(r.p)}")
                    if r.expected.min() < 5:
                        lines.append(f"The smallest expected count is {r.expected.min():.2g}: under 5, the "
                                     "chi-square test's p is not reliable")
                else:
                    lines.append(f"{ST.p_text(r.p)} (two-sided)")
            else:
                paired = r.test in ST.PAIRED
                if r.ci:
                    lines.append(f"{'Mean of the differences' if paired else 'Difference of the means'}: "
                                 f"{P.fmt(r.diff)}{u} (95% confidence interval {P.fmt(r.ci[0])} to {P.fmt(r.ci[1])})")
                else:
                    lines.append(f"{'Median of the differences' if paired else 'Difference of the medians'}: "
                                 f"{P.fmt(r.diff)}{u}")
                lines.append(f"{r.stat_name} = {P.fmt(r.stat)}" + (f", df = {r.df:.3g}" if r.df is not None else "")
                             + f", {ST.p_text(r.p)} (two-sided)")
                if r.floor:                             # 3 against 3 can never give less than 0.1
                    size = f"{r.n[0]} pairs" if paired else f"n = {r.n[0]} and {r.n[1]}"
                    lines.append(f"With {size}, the smallest p this test can give is {r.floor:.2g}")
            plain[:] = [head] + table_rows + lines
            body = "<br>".join(html.escape(x) for x in lines)
            out.setText(f"<b>{html.escape(head)}</b>{table or '<br>'}{body}<br>"
                        f"<span style='color:#777'>{assumes}</span>")
            copy.setEnabled(True)

        what.currentIndexChanged.connect(fill_tests)
        by.currentIndexChanged.connect(fill_groups)
        for box in (col, ga, gb, col2, by2, test):
            box.currentIndexChanged.connect(run)
        groups.itemChanged.connect(run)
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText("\n".join(plain)))
        bb.rejected.connect(dlg.reject)
        f.addRow(out)
        f.addRow(todo)
        f.addRow(bb)
        fill_tests()
        dlg.exec()


_rename = P.rename_in
