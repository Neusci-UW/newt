"""The DataPad tab: a table first, in the style of LabChart's DataPad.

Beside the preview, a panel: Plot, the Recipe menu, Sort by, Filter, Export (+ Column sits over the table). The channels the
preview shows are picked in the Channels tab (its DataPad preview rows). A column is added with
+, the table's last column name;
its settings window (its ▾) has its fx line: its recipe, written out and editable
(``mean(Vm, B, last 50 ms)``, ``= dV / I_B * 1000``).

Under it, the preview: the row's trial, stimulus over response (pyqtgraph, so it zooms
with the wheel and stays quick), the Complex Stimulus segments in a lettered strip under
it, and the picked column's window shaded, with its value in orange. It only shows: a
column's window changes while its settings are open: click a segment, or drag.
Fold it to just the letter strip.

Then the table: a row per trial (the trials ticked in the Trials list are measured; one
unticked there shows struck through): its Trial, its Series (the Record page's Series name)
and its Stimulus (its group in the Trials list, without that name), then a column per recipe;
click a header to pick its column (its ▾ opens the column's editor), click a cell to preview
its row. A sentence over it says what its rows are: each trial, each group, or each trial and
its group, a group being each Stimulus in each Series, each Series, or every row at once, shown
as a mean or median ± a spread, and how many groups that makes.
"""
from __future__ import annotations

import copy
import csv
import json
import zipfile
import re
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import datapad as D
from . import fitting as FIT
from . import padmodel as P
from . import padscene as PS
from . import style
from . import plotpicker as PK
from .helpview import guide_button, guide_label
from .panelkit import Card
from .simplestimpage import DIM
from .unitbox import WrapEdit, symbol_field



# ------------------------------------------------------------------------------- the trials
class PageSource(P.Source):
    """The Analysis page's trials, as the DataPad reads them."""

    def __init__(self, page):
        self.page = page

    def trials(self) -> list[int]:
        pg_ = self.page
        seen, out = set(), []
        for _, trials in pg_.shown:
            for i in trials:
                if i not in seen and 0 <= i < len(pg_.trials) and pg_.trials[i] is not None:
                    seen.add(i)
                    out.append(i)
        out += [i for i, b in enumerate(pg_.trials) if b is not None and i not in seen]
        return out

    def trace(self, i, channel):
        y = self.page.trace(i, channel) if channel else None
        if y is None:
            return None
        if hasattr(self.page, "_less_baseline"):  # the baseline, when it's subtracted, is off here too
            y = self.page._less_baseline(i, channel, y)
        k = self.page.shown_k(channel) if hasattr(self.page, "shown_k") else 1.0
        return np.asarray(y, float) * k, float(self.page.trials[i]["sample_rate"])

    def unit(self, channel):
        """The channel's own unit, as set up when it was recorded (mV, pA…), or the stimulus's
        units for the channel that recorded it. No prefix of the DataPad's own: set the channel's
        unit and scale in its setup to measure it in mV."""
        if channel and hasattr(self.page, "converts") and self.page.converts(channel):
            return self.page.main.cfg.stim_units or "V"
        return self.page.unit_of(channel) if channel else ""

    def segments(self, i):
        page = self.page
        if not (0 <= i < len(page.trials)) or page.trials[i] is None:
            return []
        ch = page.stim_channel.currentData() or ""         # each stimulus is lined up on it

        def work():
            got = P.sent_segments(page.trials[i].get("stimuli"), page.send_onsets(i))
            if got or not ch:
                return got
            y = page.trace(i, ch)                          # none saved: read them off the stimulus channel
            return P.found_segments(y, float(page.trials[i]["sample_rate"])) if y is not None else []
        return page.main.store.memo(page._paths[i], ("pad segments", ch, "found"), work)

    def timing(self, i) -> str:
        """What to say under trial i when its segment times are only close (P.timing_notice;
        "" when they're exact)."""
        page = self.page
        if not (0 <= i < len(page.trials)) or page.trials[i] is None:
            return ""
        ch = page.stim_channel.currentData() or ""
        return page.main.store.memo(
            page._paths[i], ("pad timing", ch),
            lambda: P.timing_notice(page.trials[i].get("stimuli"), page.send_onsets(i), ch))

    def spikes(self, i, units=None):
        """Spike times (s) the spike sorter found in trial i: of the units ticked in the Spikes
        panel (units None), all of them ([-1]) or the ones listed (0-based)."""
        ev = self.page.events
        if ev is None:
            return None
        m = ev.trial == i
        if units is None:
            m &= np.isin(ev.unit, list(self.page.spikes.shown_units()))
        elif units != [-1]:
            m &= np.isin(ev.unit, units)
        return ev.t[m]

    def spike_channel(self):
        return self.page.spikes.channel.currentText()

    def groups(self) -> list[tuple[str, list[int]]]:
        """The groups, [(name, trials)]: the Trials list's own. Each is one stimulus of one series,
        named for both (10 kΩ 1 µF · Step 5 V): see series and stimulus."""
        return self.page.shown

    def series(self, i) -> str:
        """Trial i's Series: the Series name on the Record page when it was recorded (P.NO_SERIES: none)."""
        return self.series_name(i) or P.NO_SERIES

    def stimulus(self, i) -> str:
        """Trial i's Stimulus: its group in the Trials list, said without its series' name (Step 5 V)."""
        name, lead = self.group(i)[0], self.series_name(i)
        return name[len(lead) + 3:] if lead and name.startswith(lead + " · ") else name

    def series_name(self, i) -> str:
        """Trial i's Series name, "" for none (trialfile.series_name)."""
        b = self.page.trials[i] if 0 <= i < len(self.page.trials) else None
        return (b or {}).get("series", "")

    def group(self, i):
        for name, trials in self.groups():
            if i in trials:
                return name, trials.index(i) + 1
        return "", 1

    def group_number(self, i) -> int:
        """Trial i's group, numbered in the groups' order (1 the first); 0 for none."""
        return next((g + 1 for g, (_, trials) in enumerate(self.groups()) if i in trials), 0)

    def board_value(self, i, kind) -> float:
        """The value of trial i's breadboard part of this kind (its first), NaN if it has none."""
        b = self.page.trials[i] if 0 <= i < len(self.page.trials) else None
        return next((float(p["value"]) for p in (b or {}).get("board", ()) if p.get("kind") == kind), np.nan)

    def stim_units(self):
        cfg = self.page.main.cfg
        return cfg.stim_units, cfg.stim_scale

    def duration(self, i):
        b = self.page.trials[i]
        return float(b["duration_s"]) if b is not None else 0.0



def recipe_of(path) -> dict:
    """The DataPad recipe in a file: a .newt session's (saved with its analysis; one saved before
    recipes were, its DataPad's columns), or an exported .newtpad recipe file."""
    path = Path(path)
    if path.suffix.lower() == ".newtpad":
        return json.loads(path.read_text())
    from . import analysisfile, newtfile
    with zipfile.ZipFile(path) as z:
        name = newtfile.FILES + analysisfile.FILE
        if name not in z.namelist():
            raise ValueError("it has no DataPad saved in it")
        saved = json.loads(z.read(name))
    if isinstance(saved.get("recipe"), dict):
        return saved["recipe"]
    pad = dict(saved.get("pad") or {})
    if not pad.get("columns"):
        raise ValueError("its DataPad has no columns")
    pad.pop("manual", None)
    return pad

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
            any_trials = any(b is not None for b in self.preview.view.page.trials)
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

    XMODES = (("trial", "Trial time"), ("time", "Stimulus time"), ("phase", "Stimulus phase"))
    SIDE_WIDTH = 300                              # the DataPad's controls beside the plots: two buttons across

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
        head.addWidget(guide_button(self, view.page.main.open_guide, "recipes.html#idea", "How the DataPad thinks"))
        # the channels: set for you (the stimulus plot the stimulus channel, the response the first
        # other one, or the picked column's) and shown in the Channels tab, which puts them in its
        # rows (see AnalysisPage). The x axis: the trial time, hidden; the code reads it
        self.stim_ch = QtWidgets.QComboBox(self)
        self.resp_ch = QtWidgets.QComboBox(self)
        self.xmode = QtWidgets.QComboBox(self)
        for key, lab in self.XMODES:
            self.xmode.addItem(lab, key)
        self.stim_ch.setToolTip("The channel the DataPad preview draws as the stimulus (its smaller plot)")
        self.resp_ch.setToolTip("The channel the DataPad preview draws as the response (its larger plot). Picking "
                                "a column moves it to the channel that column measures; a channel picked here "
                                "stays until another column is picked")
        self.xmode.setToolTip("What the preview's time axis counts from")
        for w in (self.stim_ch, self.resp_ch, self.xmode):
            w.hide()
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
            # hidden (set_empty), a plot keeps its place: with both out of the layout the chart's
            # frame shrank to nothing and came back at its smallest, in the top-left corner,
            # until the next resize
            sp = p.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            p.setSizePolicy(sp)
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
        self.side = QtWidgets.QWidget()                  # the DataPad's controls: PadView fills side_lay
        self.side_lay = QtWidgets.QGridLayout(self.side)
        self.side_lay.setContentsMargins(4, 0, 4, 2)
        self.side_lay.setSpacing(5)
        self.chips = QtWidgets.QWidget()                 # the selection's values (show_chips): PadView puts it under the buttons
        self.chips_lay = QtWidgets.QVBoxLayout(self.chips)
        self.chips_lay.setContentsMargins(0, 6, 0, 0)
        self.chips_lay.setSpacing(5)
        side_scroll = QtWidgets.QScrollArea()            # too short a band scrolls it; it never heightens the page
        side_scroll.setWidget(self.side)
        side_scroll.setWidgetResizable(True)
        side_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        side_scroll.setFixedWidth(self.SIDE_WIDTH)
        side_scroll.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Ignored)
        side_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        body.addWidget(side_scroll)
        lay.addLayout(body, 1)
        self._curves = {"stim": [], "resp": []}
        self._avg_cache: dict = {}      # (source, trials, channel) → (x, mean): a set averaged once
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
            f" QToolButton#fitAll:hover {{ color: {t['picked']}; border-color: {t['focus']}; }}")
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
        self.setting.setStyleSheet(f"QLabel#setting {{ background: {t['selection']}; color: {t['picked']};"
                                   f" border: 1px solid {t['focus']}; border-radius: 4px; padding: 2px 8px; }}")
        self.info.setStyleSheet(f"color: {t['subtle']}")
        self.chips.setStyleSheet(f"QLabel#selChip {{ background: {t['selection']}; color: {t['ink']};"
                                 f" border: 1px solid {t['focus']}; border-radius: 10px; padding: 2px 9px; }}")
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

    def _pieces(self, y: np.ndarray, fs: float, xf: tuple | None = None) -> list[tuple[np.ndarray, np.ndarray, bool]]:
        """The trace as (x, y, bold) pieces for the x axis (xf, else the preview's): the trial;
        the selection; or each cycle (faint) and their mean (bold)."""
        xf = self.xf if xf is None else xf
        t = np.arange(len(y)) / fs
        kind = xf[0]
        if kind == "trial":
            return [(t, y, True)]
        if kind == "time":
            _, a, b = xf
            k0, k1 = max(0, int(round(a * fs))), min(len(y), int(round(b * fs)))
            return [(t[k0:k1] - a, y[k0:k1], True)]
        _, starts, period, _a, _b = xf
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

    def set_empty(self, on: bool) -> None:
        """No trials yet: a blank chart, no axes or fit button."""
        for w in (self.p_stim, self.p_resp, self.btn_all):
            w.setVisible(not on)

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

    def show_trial(self, i: int, others: list[tuple[int, tuple]]) -> None:
        """Draw trial i on the x axis chosen, all of it, over the other highlighted trials (each
        (trial, its x axis); a cycle mean only, in phase). Only when the trials, channels or axis change."""
        self.fit_all()
        src = self.view.src
        t = self.colors
        faint = QtGui.QColor(t["wave"])
        faint.setAlpha(45)
        mid = QtGui.QColor(t["wave"])
        mid.setAlpha(110)
        for key, plot, ch in (("stim", self.p_stim, self.stim_ch.currentText()),
                              ("resp", self.p_resp, self.resp_ch.currentText())):
            pieces = []
            for o, oxf in others:
                g = src.trace(o, ch)
                if g is not None:
                    pieces += [(x, y, None) for x, y, bold in self._pieces(*g, oxf) if bold]
            got = src.trace(i, ch)
            pieces += self._pieces(*got) if got is not None else []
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
                x, y, bold = pieces[k]                  # bold None: another highlighted trial
                c.setPen(pg.mkPen(t["wave"], width=2) if bold else pg.mkPen(mid if bold is None else faint, width=1))
                c.setZValue(10 if bold else 5 if bold is None else 1)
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
        trial's start, in trial time; the trials themselves aren't drawn."""
        self.show_averages([(trials, title)], title)

    def show_averages(self, sets: list[tuple[list[int], str]], title: str) -> None:
        """Each set's average of its trials, sample by sample from each trial's start, in trial
        time: the first bold, the others thinner, all in the trace color (no color per group).
        Only averages: a trial drawn under its average reads as noise in it."""
        trials = sets[0][0] if sets else []
        self.fit_all()
        src = self.view.src
        t = self.colors
        self.xf = ("trial",)
        mid = QtGui.QColor(t["wave"])
        mid.setAlpha(150)
        for key, plot, ch in (("stim", self.p_stim, self.stim_ch.currentText()),
                              ("resp", self.p_resp, self.resp_ch.currentText())):
            pieces = []                                   # (x, y, True: bold, None: another average)
            for n_set, (members, _t) in enumerate(sets):
                ck = (id(getattr(src, 'page', src)), id(getattr(getattr(src, 'page', None), 'trials', None)), tuple(members), ch)
                if ck not in self._avg_cache:
                    got = [g for g in (src.trace(i, ch) for i in members) if g is not None]
                    if not got:
                        self._avg_cache[ck] = None
                    else:
                        fs = got[0][1]
                        n = max(len(y) for y, _ in got)
                        Y = np.full((len(got), n), np.nan)
                        for r, (y, _) in enumerate(got):
                            Y[r, :len(y)] = y
                        with np.errstate(all="ignore"):
                            self._avg_cache[ck] = (np.arange(n) / fs, np.nanmean(Y, axis=0))
                        if len(self._avg_cache) > 256:
                            self._avg_cache.pop(next(iter(self._avg_cache)))
                hit = self._avg_cache[ck]
                if hit is None:
                    continue
                x, mean = hit
                pieces.append((x, mean, True if n_set == 0 else None))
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
                # whole-pixel pens only: a 1.5 px pen made Qt stroke each dense trace for seconds
                c.setPen(pg.mkPen(t["wave"], width=2) if bold else pg.mkPen(mid, width=1))
                c.setZValue(10 if bold else 5)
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
        self.show_chips([])
        self.show_baseline(None)
        self.info.setText(note)

    def show_chips(self, chips: list[str]) -> None:
        """The selection's values as chips under the panel's buttons: side by side while they fit."""
        lay = self.chips_lay
        while (it := lay.takeAt(0)) is not None:
            if it.widget() is not None:
                it.widget().deleteLater()
        room, row, used = self.SIDE_WIDTH - 8, None, 0
        for html in chips:
            lab = QtWidgets.QLabel(html, objectName="selChip")
            lab.setTextFormat(QtCore.Qt.TextFormat.RichText)
            w = lab.sizeHint().width()
            if row is None or used + 5 + w > room:
                row = QtWidgets.QHBoxLayout()
                row.setSpacing(5)
                row.addStretch(1)
                box = QtWidgets.QWidget()
                box.setLayout(row)
                row.setContentsMargins(0, 0, 0, 0)
                lay.addWidget(box)
                used = -5
            row.insertWidget(row.count() - 1, lab)
            used += 5 + w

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

    def clear_drag(self) -> None:
        self._drag.setRegion(None)


PLOT_BLUE, PLOT_BLUE_HOVER, PLOT_BLUE_DOWN = style.START, "#1752b5", "#14469a"   # as the Record page's Start


class _SideBtn(QtWidgets.QPushButton):
    """One of the side panel's buttons: its label on the left, and a ▾ on the right edge when
    it drops a menu or panel. Its menu drops from a click, not setMenu: a button with a menu
    is drawn without its left padding, out of line with the others."""

    def __init__(self, text: str, drops: bool = True):
        super().__init__(text)
        self.setProperty("drops", drops)

    def drop_menu(self, menu: QtWidgets.QMenu) -> None:
        self.clicked.connect(lambda: menu.exec(self.mapToGlobal(QtCore.QPoint(0, self.height() + 2))))

    def paintEvent(self, ev) -> None:
        super().paintEvent(ev)
        if self.property("drops"):
            p = QtGui.QPainter(self)
            p.setPen(self.palette().color(QtGui.QPalette.ColorRole.ButtonText))
            p.drawText(self.rect().adjusted(0, 0, -9, 0),
                       QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, "▾")


class _Pop(QtWidgets.QFrame):
    """A small panel dropped under a side-panel button (Rows, Sort by, Filter); a click
    elsewhere or Esc closes it."""

    def __init__(self, parent: QtWidgets.QWidget):
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        self.setObjectName("padPop")
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(8, 8, 8, 8)
        self.lay.setSpacing(5)

    def drop(self, under: QtWidgets.QWidget) -> None:
        self.adjustSize()
        at = under.mapToGlobal(QtCore.QPoint(0, under.height() + 2))
        room = (under.screen() or QtGui.QGuiApplication.primaryScreen()).availableGeometry()
        at.setX(max(room.left(), min(at.x(), room.right() - self.width())))
        if at.y() + self.height() > room.bottom():
            at.setY(under.mapToGlobal(QtCore.QPoint(0, 0)).y() - self.height() - 2)
        self.move(at)
        self.show()

    def wheelEvent(self, ev: QtGui.QWheelEvent) -> None:
        """While it is open, Qt sends it every wheel turn and drops any sent on to another window:
        one outside it moves the scroll bar of what is under the pointer (the table, the page),
        so they scroll with the panel still open."""
        if self.rect().contains(ev.position().toPoint()):
            return super().wheelEvent(ev)
        ev.accept()
        d = ev.angleDelta()
        across = abs(d.x()) > abs(d.y())
        w = QtWidgets.QApplication.widgetAt(ev.globalPosition().toPoint())
        while w is not None and w is not self:
            if isinstance(w, QtWidgets.QAbstractScrollArea):
                bar = w.horizontalScrollBar() if across else w.verticalScrollBar()
                step = (d.x() if across else d.y()) or (ev.pixelDelta().x() if across else ev.pixelDelta().y())
                if bar.isVisible() and bar.maximum() > bar.minimum() and not (
                        (step > 0 and bar.value() == bar.minimum()) or (step < 0 and bar.value() == bar.maximum())):
                    bar.event(QtGui.QWheelEvent(QtCore.QPointF(), ev.globalPosition(), ev.pixelDelta(), d,
                                                ev.buttons(), ev.modifiers(), ev.phase(), ev.inverted()))
                    return              # event() called straight: past QApplication's popup check
            w = w.parentWidget()

    def keyPressEvent(self, ev: QtGui.QKeyEvent) -> None:
        if ev.key() == QtCore.Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(ev)


# ------------------------------------------------------------------------------- what a column measures
MEASURE_KINDS = ("measure", "level", "duration", "info")


def measure_tree() -> list[tuple[str, list[tuple[str, str, str, str]]]]:
    """The measurements, grouped: [(group, [(kind, key, label, tip)])], for the nested menus."""
    out = [(group, [("measure", k, D.MEASUREMENTS[k][0], D.MEASUREMENTS[k][2]) for k in keys])
           for group, keys in P.GROUPS]
    # the stimulus's level isn't here: the stimulus is a channel (P.SENT, or the one that recorded it), so
    # its level is a measurement of that channel, like any other
    # (no Row start: a row is a whole trial here, so it is always 0. An older table's column of it still works)
    out.append(("Trial", [("info", k, lab, "") for k, (lab, _) in P.INFO.items() if k != "start"]
                + [("duration", "", "Duration of a segment", "How long it lasts (ms), from the stimulus that was sent")]))
    return out


def split_deriv(key: str) -> tuple[int, str]:
    """A Derivative menu key ("d1:max") as (1, "max"); any other as (0, key)."""
    if key[:1] == "d" and key[2:3] == ":" and key[1:2] in "12":
        return int(key[1]), key[3:]
    return 0, key


def measure_label(c: P.Column) -> str:
    """Where a column sits in the tree: "Statistics › Mean", "Derivative › 1st derivative › Max"."""
    if c.kind == "measure" and c.deriv in P.DERIV_NAMES and c.key in D.MEASUREMENTS:
        return f"Derivative › {P.DERIV_NAMES[c.deriv]} › {D.MEASUREMENTS[c.key][0]}"
    if c.kind == "level":                             # an older table's: read from the stimulus's settings
        return "Stimulus level (from its settings)"
    for group, items in measure_tree():
        for kind, key, label, _ in items:
            if kind == c.kind and (key == c.key or kind in ("level", "duration")):
                return f"{group} › {label}"
    if c.kind == "info" and c.key in P.INFO:          # one the menu no longer offers (Row start)
        return f"Trial › {P.INFO[c.key][0]}"
    if c.kind == "measure" and c.key == "fit":
        return "Fit"
    if c.kind == "measure" and c.key in D.MEASUREMENTS:     # one the menu no longer offers (Slope): still measured
        return D.MEASUREMENTS[c.key][0]
    return "Choose…"


FIT_TIP = ("Fit a curve through each row's window of a channel, with the models of Single Plot's Fit "
           "(a line, a polynomial, an exponential, a Boltzmann, a power or a log law), and give one of its "
           "numbers: a parameter, its SE or p, R² or r")


def fit_name(gives: str) -> str:
    """A Fit column's formula name, from what it gives: tau, slope, x_half, SE_tau, p_k, R2, r."""
    what, _, p = gives.rpartition(":")
    p = {"τ": "tau", "x½": "x_half", "r2": "R2"}.get(p, p)
    return f"{'SE' if what == 'se' else what}_{p}" if what else p


def fit_menu(parent: QtWidgets.QWidget, pick) -> QtWidgets.QMenu:
    """Fit ▸ a model (Single Plot's) ▸ what the column shows: a parameter, its SE or p, R² or r.
    pick(model, degree, gives) gets the one chosen. A polynomial is a parabola here (degree 2)."""
    menu = QtWidgets.QMenu("Fit", parent)
    menu.setToolTipsVisible(True)
    menu.menuAction().setToolTip(FIT_TIP)
    for model, label in FIT.MODELS.items():
        degree = 2 if model == "poly" else 1
        sub = menu.addMenu(label)
        sub.setToolTipsVisible(True)
        last = None
        for key, text in D.fit_choices(model, degree).items():
            part = key.split(":")[0] if ":" in key else "fit" if key in ("r2", "r") else "param"
            if last is not None and part != last:
                sub.addSeparator()             # the parameters, their SEs, their p-values, then R² and r
            last = part
            sub.addAction(text, lambda m=model, d=degree, k=key: pick(m, d, k))
    return menu


def measure_menu(parent: QtWidgets.QWidget, pick, guide=None, fit: bool = True) -> QtWidgets.QMenu:
    """A menu with a submenu for each group; pick(kind, key) gets the one chosen. guide: what
    opens a guide's section (MainWindow.open_guide), for the entry that explains them. fit: Fit
    at its end (+ Column has Fit beside Measure instead)."""
    menu = QtWidgets.QMenu(parent)
    menu.setToolTipsVisible(True)
    for group, items in measure_tree():
        sub = menu.addMenu(group)
        sub.setToolTipsVisible(True)
        for kind, key, label, tip in items:
            a = sub.addAction(label, lambda kind=kind, key=key: pick(kind, key))
            a.setToolTip(tip)
        if group == "Timing":                         # then the trace's rate of change, and its rate of change
            der = menu.addMenu("Derivative")
            der.setToolTipsVisible(True)
            for n, name in P.DERIV_NAMES.items():
                sub2 = der.addMenu(name)
                sub2.setToolTipsVisible(True)
                for k in P.DERIV_KEYS:
                    a = sub2.addAction(D.MEASUREMENTS[k][0], lambda k=k, n=n: pick("measure", f"d{n}:{k}"))
                    a.setToolTip(f"{D.MEASUREMENTS[k][2]}, of the trace's {name} ("
                                 + ("its rate of change, per ms" if n == 1 else "how fast its rate of change changes, per ms²")
                                 + "). Set Smoothing in its settings: each derivative makes noise bigger")
    if fit:
        menu.addAction("Fit", lambda: pick("measure", "fit")).setToolTip(FIT_TIP)
    if guide is not None:
        menu.addSeparator()
        menu.addAction("Guide: The measurements", lambda: guide("recipes.html#measures"))
    return menu


# ------------------------------------------------------------------------------- the column editor
class _Rows:
    """A white card of settings in the column editor. Every card has the same margins, one width for its
    names and one height for its boxes, so boxes line up from card to card; a name stays level with the
    first line of what's beside it. title: one that folds (panelkit.Card), its heading the fold."""

    NAMES, TALL = 96, 28                              # px: the names' column, a box's height

    def __init__(self, title: str = "", open_: bool = True):
        if title:
            self.card = Card(title, open_)
            self.form = self.card.form
            self.form.setContentsMargins(14, 2, 14, 12)
        else:
            self.card = QtWidgets.QFrame(objectName="psCard")
            self.card.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)
            self.form = QtWidgets.QFormLayout(self.card)
            self.form.setContentsMargins(14, 12, 14, 12)
        self.form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        self.form.setHorizontalSpacing(8)
        self.form.setVerticalSpacing(8)

    def addRow(self, name, w: QtWidgets.QWidget | None = None) -> None:
        if w is None:                                 # right across
            self.form.addRow(name)
            return
        lab = name if isinstance(name, QtWidgets.QLabel) else QtWidgets.QLabel(name)
        lab.setFixedSize(self.NAMES, self.TALL)
        kinds = (QtWidgets.QLineEdit, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox, QtWidgets.QPushButton)
        boxes = [w] if isinstance(w, kinds) else [b for k in kinds for b in w.findChildren(k)
                                                  if not isinstance(b.parent(), kinds)]
        for b in boxes:
            b.setFixedHeight(self.TALL)
        self.form.addRow(lab, w)


def _side_by_side(*widgets, stretch: tuple = ()) -> QtWidgets.QWidget:
    """Boxes (or words, as labels) in one row of a card."""
    box = QtWidgets.QWidget()
    h = QtWidgets.QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    for k, w in enumerate(widgets):
        w = QtWidgets.QLabel(w) if isinstance(w, str) else w
        h.addWidget(w, stretch[k] if stretch else 0)
    return box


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
        self.setMinimumWidth(440)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QtWidgets.QWidget()
        self.scroll.setWidget(inner)
        outer.addWidget(self.scroll)
        self.foot = QtWidgets.QHBoxLayout()               # outside the scroll, so always in view
        self.foot.setContentsMargins(12, 12, 12, 12)
        self.foot.setSpacing(8)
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
        self.lay.setContentsMargins(12, 12, 12, 0)
        self.lay.setSpacing(10)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self.view.column_edited)
        self._refit_soon = QtCore.QTimer(self, singleShot=True, interval=0)      # (once, however many boxes grew)
        self._refit_soon.timeout.connect(lambda: self.isVisible() and self.place(self.pos()))
        self.build()

    @property
    def c(self) -> P.Column:
        return self.view.pad.columns[self.k]

    def hideEvent(self, e) -> None:
        self.view.cue(None)
        super().hideEvent(e)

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
        w = max(self.minimumWidth(), min(inner.sizeHint().width(), 560))
        for lay in reversed(inner.findChildren(QtWidgets.QLayout)):     # a box that just grew: counted now, inside out
            lay.activate()
        tall = inner.sizeHint().height()                  # (each box has its lines' height already)
        foot = self.foot.sizeHint().height()
        most = int(room.height() * 0.8)
        h = min(tall + foot, most)
        self.scroll.setVerticalScrollBarPolicy(                # only when it's too tall for the screen
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded if tall + foot > most else QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.resize(w, h)
        at = at if at is not None else self.pos()
        x = max(room.left() + 8, min(at.x(), room.right() - w - 8))
        y = max(room.top() + bar, min(at.y(), room.bottom() - h - 8))
        self.move(x, y)

    def build(self) -> None:
        _clear(self.lay)
        c = self.c
        self.view.cue(c)                          # the preview says a click or drag there sets this column
        # the column written out (fx), at the bottom: change it and press Enter; the settings above follow
        self.fx = symbol_field(WrapEdit())        # (wraps: a recipe can be long)
        self.fx.grew.connect(self._refit)
        self.fx.setToolTip("This column, written out; change it and press Enter.\n"
                           "mean(Vm, B)  ·  max(Vm, B, first 20 ms)  ·  mean(Vm, row)\n"
                           "by name too: mean(channel=Vm, window=B-D, part=last 50 ms)  ·  spikes(window=B, units=2)\n"
                           "duration(B)  ·  = dV / I_B * 1000")
        self.fx.returnPressed.connect(self._fx_entered)
        top = _Rows()                             # what it's called, and its unit
        title = symbol_field(QtWidgets.QLineEdit(c.title))     # tau typed shows as τ, Ohm as Ω
        title.setPlaceholderText(c.name)
        title.setToolTip("The name shown on the table and figures; _ makes a subscript (V_rest)")
        name = symbol_field(QtWidgets.QLineEdit(c.name))
        name.setToolTip("What formulas call it: letters, digits and _")
        name.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        unit = self.unit = symbol_field(QtWidgets.QLineEdit(c.unit), unit=True)
        unit.setToolTip("In gray: the unit NEWT works out. Type one to use it instead; clear it to go back")
        top.addRow("Name", title)
        top.addRow("Variable name", name)
        top.addRow("Unit", unit)
        self.why = QtWidgets.QLabel(objectName="fxError")   # what the header's ⚠ is about, while there is one
        self.why.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.why.setWordWrap(True)
        self.why.hide()
        self.show_fx()
        body = _Rows()                            # then what it measures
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
                name.setText(c.name)
                return
            self.view.rename(c, new)
        name.editingFinished.connect(renamed)
        if c.kind in MEASURE_KINDS:                    # what it measures: a menu of groups that open
            fn = QtWidgets.QPushButton("  " + measure_label(c))      # (spaces: Qt drops a menu button's left padding)
            fn.setToolTip("What to measure: open a group to see its measurements")
            fn.setObjectName("fieldMenu")             # looks like the boxes under it
            fn.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
            fn.setMenu(measure_menu(fn, self._measure_chosen, self._guide))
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
                body.addRow("Channel", QtWidgets.QLabel(f"spikes found on <b>{self.view.src.spike_channel()}</b>"))
                body.addRow("Units", who)
                if ev is None:
                    body.addRow("", QtWidgets.QLabel("No spikes found yet: find them in the Spikes panel"))
            elif c.key != "fit":                      # (a Fit's channel is its Y)
                body.addRow("Channel", ch)
            if c.key == "when":                       # the value it times the trace to
                val = symbol_field(WrapEdit(c.expr))
                val.grew.connect(self._refit)
                val.setPlaceholderText("0.63 * V_max")
                val.setToolTip("The value to find, in the channel's unit: a number, or a formula of the "
                               "columns to its left. The time is counted from the window's start.")
                val.changed.connect(lambda t: (setattr(c, "expr", t.strip()), self._timer.start()))
                body.addRow("Formula", val)
                body.addRow("", self._inserts(val))
            if c.key == "fit":                        # the model and what it gives, as Single Plot's Fit has them
                self._fit_rows(body)
            if c.deriv:                               # a derivative's smoothing, first: noise grows with each one
                sm = QtWidgets.QDoubleSpinBox(decimals=2, minimum=0.0, maximum=1000.0, singleStep=0.1, suffix=" ms")
                sm.setSpecialValueText("None")
                sm.setKeyboardTracking(False)
                sm.setValue(c.smooth_ms)
                sm.setToolTip("Average the trace over this long before taking its derivative (a moving "
                              "average). Each derivative makes noise bigger: a little smoothing keeps the "
                              "rise of a spike from drowning in it; too much flattens fast changes.")
                sm.valueChanged.connect(lambda v: self._set(smooth_ms=float(v)))
                body.addRow("Smoothing", sm)
            if not c.fits_columns():                  # (columns: a point per row, no window)
                self._window_report(body, whole=True)
        elif c.kind == "level":
            self._window_report(body, single=True)
        elif c.kind == "duration":
            self._window_report(body)
        elif c.kind == "formula":
            e = symbol_field(WrapEdit(c.expr))
            e.grew.connect(self._refit)
            e.changed.connect(lambda t: (setattr(c, "expr", t.strip()), self._timer.start()))
            body.addRow("Formula", e)
            body.addRow("", self._inserts(e))
        elif c.kind == "python":
            code = QtWidgets.QPlainTextEdit(c.expr)
            code.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
            code.setMinimumSize(360, 170)
            code.setPlaceholderText("# runs for each row (a trial): row.<name> is a column's value in it;\n"
                                    "# trace(channel) is the whole trial, trace(channel, seg(\"B\").last(50))\n"
                                    "# a window of it (samples, with .t in ms); spikes() their times.\n"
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
        more = _Rows("Format and fx", getattr(self.view, "_more_open", False))     # folded until you open it
        if c.kind != "info" or c.key != "group":        # how its numbers show
            digits = QtWidgets.QSpinBox(minimum=0 if c.places else 1, maximum=12, value=c.digits)
            digits.setKeyboardTracking(False)
            how = QtWidgets.QComboBox()
            how.addItem("significant figures", False)
            how.addItem("decimal places", True)
            how.setCurrentIndex(1 if c.places else 0)
            how.setToolTip("How the column's numbers show in the table and in its groups' rows. The numbers "
                           "themselves keep every figure, and Export's Copy table and Save as CSV write them in full")
            digits.valueChanged.connect(lambda v: self._set(digits=int(v)))
            how.currentIndexChanged.connect(lambda *_: self._set(places=bool(how.currentData()), rebuild=True))
            more.addRow("Format", _side_by_side(digits, how, stretch=(0, 1)))
        more.addRow(guide_label("<i><b>fx</b></i>", self._guide, "recipes.html#syntax", "Writing a recipe"), self.fx)

        def folded(on: bool) -> None:
            self.view._more_open = on             # the next column's settings open the same way
            self._refit()
        more.card.fold.toggled.connect(folded)
        self.lay.addWidget(top.card)
        if body.form.rowCount():
            self.lay.addWidget(body.card)
        else:
            body.card.deleteLater()
        self.lay.addWidget(self.why)
        self.lay.addWidget(more.card)
        self.lay.addStretch(1)
        self._refit()

    def _refit(self) -> None:
        """Something in it grew or shrank: the window fits it again, where you put it."""
        self._refit_soon.start()

    def _fit_rows(self, body: QtWidgets.QFormLayout) -> None:
        """Y and X, the two variables fitted; Model (fitting.MODELS: Single Plot's) and its equation, Degree
        for a polynomial, and Gives: which of its numbers the column holds. Y a channel: its samples in each
        row's window, against time (ms from the trial's start) or another channel's at the same moments. Y a
        column: its values against another column's, a point per row, one number for them all."""
        c = self.c
        chans = self.view.page.names()
        cols = [n for n in self.view.pad.names()[:self.k] if n not in self.view.tab.text]

        def pick_of(items: list, now, tip: str, chosen) -> QtWidgets.QComboBox:
            """A box of (label, value) items (None: a line between); chosen(value) gets the one picked."""
            box = QtWidgets.QComboBox()
            box.setPlaceholderText("Choose…")
            for it in items:
                box.insertSeparator(box.count()) if it is None else box.addItem(it[0])
            box.setCurrentIndex(next((j for j, it in enumerate(items) if it is not None and it[1] == now), -1))
            box.setToolTip(tip)
            box.currentIndexChanged.connect(lambda j: j >= 0 and items[j] is not None and chosen(items[j][1]))
            return box

        def set_y(v: tuple) -> None:
            is_col, n = v
            keep = is_col == bool(c.fit_y)            # channel to column, or back: X is chosen again
            self._set(rebuild=True, fit_x=c.fit_x if keep else "", **({"fit_y": n} if is_col else {"fit_y": "", "channel": n}))
        y_items = [(n, (False, n)) for n in chans] + ([None] if cols else []) + [(f"{n} (column)", (True, n)) for n in cols]
        x_items = [(n, n) for n in cols] if c.fit_y else [("Time", ""), None] + [(n, n) for n in chans]
        y_box = pick_of(y_items, (True, c.fit_y) if c.fit_y else (False, c.channel),
                                 "What runs up. A channel: each row's window is fitted, a number for each row.\n"
                                 "A column to the left of this one: a point per row, one number for the whole table",
                                 set_y)
        x_box = pick_of(x_items, c.fit_x or (None if c.fit_y else ""),
                                 "What runs across: another column" if c.fit_y else
                                 "What runs across: time (ms, from the trial's start), or another channel at the same moments",
                                 lambda v: self._set(rebuild=True, fit_x=v))
        body.addRow("Y", y_box)
        body.addRow("X", x_box)
        model = QtWidgets.QComboBox()
        for k, lab in FIT.MODELS.items():
            model.addItem(lab, k)
        model.setCurrentIndex(max(0, model.findData(c.fit)))
        model.setToolTip("The curve fitted through Y against X. The same models as Single Plot's Fit")
        deg = QtWidgets.QSpinBox(minimum=0, maximum=9, value=int(c.fit_degree))
        deg.setKeyboardTracking(False)
        deg.setToolTip("A polynomial's degree: 2, a parabola")
        eq = QtWidgets.QLabel(FIT.MODEL_HTML.get(c.fit, ""))      # right under Model
        eq.setTextFormat(QtCore.Qt.TextFormat.RichText)
        eq.setToolTip("The model's equation")
        model_row = QtWidgets.QWidget()               # the equation close under its model
        ml = QtWidgets.QVBoxLayout(model_row)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(4)
        ml.addWidget(model)
        eq.setContentsMargins(9, 0, 0, 0)
        ml.addWidget(eq)
        gives = QtWidgets.QComboBox()
        for k, lab in D.fit_choices(c.fit, c.fit_degree).items():
            gives.addItem(lab, k)
        gives.setCurrentIndex(max(0, gives.findData(c.fit_get)))
        gives.setToolTip("Which number of each row's fit the column holds: a parameter, its standard error, its "
                         "p-value (is it different from 0?), R² (how much of the variance the curve explains), "
                         "or r (for a line: the correlation, signed as the slope) or R (√R²)")

        def refit(**ch) -> None:
            m, d = ch.get("fit", c.fit), ch.get("fit_degree", c.fit_degree)
            ok = D.fit_gives(m, d)
            if c.fit_get not in ok:                   # a number this model hasn't: its first (an exponential: τ)
                ch["fit_get"] = "τ" if m == "exp" else next(iter(ok))
            self._set(rebuild=True, **ch)
        model.currentIndexChanged.connect(lambda *_: refit(fit=model.currentData()))
        deg.valueChanged.connect(lambda v: refit(fit_degree=int(v)))
        gives.currentIndexChanged.connect(lambda *_: self._set(fit_get=gives.currentData()))
        body.addRow(guide_label("Model", self._guide, "plots.html#fits", "How each model works"), model_row)
        if c.fit == "poly":
            body.addRow("Degree", deg)
        body.addRow("Gives", gives)

    def _inserts(self, target) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(6)
        put = (lambda s: target.insert(s)) if isinstance(target, WrapEdit) else \
            (lambda s: target.insertPlainText(s))
        for j, n in enumerate(self.view.pad.names()[:self.k]):
            b = QtWidgets.QToolButton(text=n, objectName="chip")
            b.setToolTip(f"Put {n} in")
            b.clicked.connect(lambda _=False, n=n: (put(n), target.setFocus()))
            g.addWidget(b, j // 4, j % 4)
        g.setColumnStretch(4, 1)                  # kept together at the left, under their box
        fn = QtWidgets.QToolButton(text="Functions ▾", objectName="chip")
        fn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QtWidgets.QMenu(fn)
        for key, tip in P.FUNC_HELP.items():
            if key == "prev":                     # the row above in the same trial: a row is a whole trial here
                continue
            m.addAction(tip, lambda key=key: (put(key + "("), target.setFocus()))
        m.addSeparator()
        if isinstance(target, WrapEdit):
            m.addAction("Guide: Formulas", lambda: self._guide("recipes.html#formulas"))
        else:
            m.addAction("Guide: Python columns", lambda: self._guide("recipes.html#python"))
        fn.setMenu(m)
        g.addWidget(fn, 99, 0, 1, 4, QtCore.Qt.AlignmentFlag.AlignLeft)
        return w

    def _window_report(self, body: QtWidgets.QFormLayout, single: bool = False, whole: bool = False) -> None:
        """Where the column measures, as highlighted on the preview: said here, set there. While
        these settings are open, a click on a segment or a drag across the trace sets it."""
        c = self.c
        sel = c.sel
        if whole and c.over == "row":
            say = "<b>The whole trial</b>"
        elif sel.is_unset():
            say = "<b>Not chosen yet</b>"
        elif sel.is_point():
            say = f"<b>The moment {sel.label()}</b>"
        elif sel.is_time():
            say = f"<b>{sel.label()}</b> of each trial"
        else:
            say = f"<b>Segment{'s' if sel.first != sel.last else ''} {sel.label()}</b>"
        how = "Click a segment under the preview" if single else "Click a segment, or drag across the preview"
        lab = QtWidgets.QLabel(f"{say}<br><span style='color: gray'>{how}</span>")
        lab.setContentsMargins(9, 5, 0, 0)            # level with its name, and with the boxes' text
        lab.setToolTip("" if single else "Shift-click a second segment for a run of them (B–D)")
        body.addRow("Segment" if single else "Window", lab)

    def _measure_chosen(self, kind: str, key: str) -> None:
        """Picked from the Measure menu: a measurement (of the trace, or of a derivative), a stimulus
        value or trial info."""
        c = self.c
        if kind == "measure":
            n, key = split_deriv(key)
            if n != c.deriv:
                c.deriv = n
                if not n:
                    c.smooth_ms = 0.0
                QtCore.QTimer.singleShot(0, self.build)    # its Smoothing box comes or goes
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
        base_of = lambda k: ("rate" if k == "rate" else "n") if k in D.SPIKE_KEYS else "t" if k == "when" else "tau" if k == "fit" else "V"
        was = c.key
        c.key = key
        if base_of(key) != base_of(was) and not c.title and re.fullmatch(r"(V|y|n|rate|t|tau)\d*", c.name):
            new = P.free_name(base_of(key), [n for n in self.view.pad.names() if n != c.name])
            self.view.rename(c, new)               # a default name follows what it measures
        else:
            self.view.column_edited()
        self.build()

    def show_fx(self) -> None:
        """The fx line: the column as it is now (not while you're typing in it); and its unit."""
        c = self.c
        self.unit.setPlaceholderText(self.view.tab.units.get(c.name) or "none")
        why = self.view.tab.errors.get(c.name, "")
        if why != self.why.property("why"):
            self.why.setProperty("why", why)
            self.why.setText(f"⚠ {why}" if why else "")
            self.why.setVisible(bool(why))
            self._refit()
        if not self.fx.hasFocus():
            self.fx.setText(c.recipe())
            self.fx.setCursorPosition(0)              # a long one shows from its start
        self.fx.setReadOnly(c.kind == "python")       # Python: its code, below

    def _guide(self, page: str) -> None:
        """Open a guide's section in the drawer beside the window."""
        self.view.page.main.open_guide(page)

    def _fx_entered(self) -> None:
        c = self.c
        if c.kind == "python":
            return
        try:
            new = P.parse_recipe(self.fx.text(), c, self.view.page.names())
        except ValueError:
            return
        self.view.pad.columns[self.k] = new
        self.fx.clearFocus()
        self.view.column_edited()
        self.build()                                 # its settings, as the line now has them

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
class _Header(QtWidgets.QHeaderView):
    """Names with true subscripts and units; the picked column tinted, and the columns clicked
    for Plot marked X and Y; ▾ opens its editor; right-click for its menu."""

    menu_clicked = QtCore.Signal(int)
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

    def sectionSizeFromContents(self, idx):
        return QtCore.QSize(int(self._doc(idx).idealWidth()) + (44 if idx >= self.view.first_col else 12), 28)

    def viewportEvent(self, ev) -> bool:
        """Hovering a column's title with a ⚠ says what is wrong with it."""
        if ev.type() == QtCore.QEvent.Type.ToolTip:
            k = self.logicalIndexAt(ev.pos()) - self.view.first_col
            cols = self.view.pad.columns
            QtWidgets.QToolTip.showText(
                ev.globalPos(), self.view.tab.errors.get(cols[k].name, "") if 0 <= k < len(cols) else "", self)
            return True
        return super().viewportEvent(ev)

    def mousePressEvent(self, ev):
        idx = self.logicalIndexAt(ev.position().toPoint())
        right = self.sectionViewportPosition(idx) + self.sectionSize(idx)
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
        painter.save()
        xy = self.view.pad.columns[k].name in self.view.plot_xy if k >= 0 else False
        if k >= 0 and (k == self.view.picked or xy):
            col = QtGui.QColor(tok["focus"])
            col.setAlpha(34)
            painter.fillRect(rect, col)
        if xy:                                    # Plot's X or Y, in the room kept at the left
            f = QtGui.QFont(self.font())
            f.setBold(True)
            painter.setFont(f)
            painter.setPen(QtGui.QColor(tok["focus"]))
            painter.drawText(QtCore.QRectF(rect.left() + 3, rect.top(), 14, rect.height()),
                             QtCore.Qt.AlignmentFlag.AlignCenter,
                             "XY"[self.view.plot_xy.index(self.view.pad.columns[k].name)])
            painter.setFont(self.font())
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


class _HtmlHeader(QtWidgets.QHeaderView):
    """The combined view's column titles, with true subscripts: html(idx) gives each; mark(idx)
    "X" or "Y" for the columns clicked for Plot (in room kept at the left); drops(idx) True
    for those with a ▾, which opens the column's editor."""

    menu_clicked = QtCore.Signal(int)

    def __init__(self, html, mark=lambda idx: "", drops=lambda idx: False,
                 arrow_color=lambda: "#888888"):
        super().__init__(QtCore.Qt.Orientation.Horizontal)
        self.html = html
        self.mark = mark
        self.drops = drops
        self.arrow_color = arrow_color
        self.setMinimumHeight(28)

    def _doc(self, idx) -> QtGui.QTextDocument:
        doc = QtGui.QTextDocument()
        doc.setDefaultFont(self.font())
        doc.setDocumentMargin(0)
        doc.setHtml(self.html(idx))
        return doc

    def sectionSizeFromContents(self, idx):
        return QtCore.QSize(int(self._doc(idx).idealWidth()) + (44 if self.drops(idx) else 30), 28)

    def mousePressEvent(self, ev):
        idx = self.logicalIndexAt(ev.position().toPoint())
        right = self.sectionViewportPosition(idx) + self.sectionSize(idx)
        if idx >= 0 and self.drops(idx) and ev.position().x() > right - 20:
            self.menu_clicked.emit(idx)
            return
        super().mousePressEvent(ev)

    def paintSection(self, painter, rect, idx):
        painter.save()
        super().paintSection(painter, rect, -1)
        painter.restore()
        painter.save()
        doc = self._doc(idx)
        drops = self.drops(idx)
        x = rect.right() - doc.idealWidth() - (22 if drops else 6) if drops or idx >= 2 else rect.left() + 20
        painter.translate(x, rect.top() + (rect.height() - doc.size().height()) / 2)
        doc.drawContents(painter)
        painter.restore()
        if drops:
            painter.save()
            painter.setPen(QtGui.QColor(self.arrow_color()))
            painter.drawText(QtCore.QRectF(rect.right() - 18, rect.top(), 14, rect.height()),
                             QtCore.Qt.AlignmentFlag.AlignCenter, "▾")
            painter.restore()
        m = self.mark(idx)
        if m:
            painter.save()
            f = QtGui.QFont(self.font())
            f.setBold(True)
            painter.setFont(f)
            painter.setPen(self.palette().color(QtGui.QPalette.ColorRole.Highlight))
            painter.drawText(QtCore.QRectF(rect.left() + 3, rect.top(), 14, rect.height()),
                             QtCore.Qt.AlignmentFlag.AlignCenter, m)
            painter.restore()


class PadView(QtWidgets.QWidget):
    """The DataPad tab's middle (see the module's notes)."""

    columns_changed = QtCore.Signal()
    table_changed = QtCore.Signal()
    HINT = ("click a segment or drag a stretch above, then + Column adds one measured there · "
            "a column's ▾ changes it")
    went_stale = QtCore.Signal()            # its trials or groups changed; it works the table out when next shown

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.src = PageSource(page)
        self.pad = P.Pad()
        self.tab = P.Table([])                  # the rows as shown: _base filtered and sorted (_shown_table)
        self._base = self.tab                   # the table as worked out, rows in the order they're made
        self.sort_by: list[tuple[str, bool]] = []      # (column, descending), then the next for ties
        self.filters: list[list[str]] = []      # [column, test, value]: only the rows that pass show
        self.filter_join = "and"                # "and": rows that pass every test; "or": any of them
        self._filter_timer = QtCore.QTimer(self, singleShot=True, interval=250)   # a value typed: then filter
        self._filter_timer.timeout.connect(self._filters_edited)
        self.picked = -1
        self.plot_xy = ["", ""]                 # the columns clicked for Plot: X, then Y ("": not yet)
        self.cur_row = -1                       # the table row the preview shows
        self.sel_rows: set[int] = set()         # the table rows selected (⌘ / Shift-click), cur_row among them
        self._anchor = -1                       # where a Shift-click's range starts
        self.quick_sel: P.Selection | None = None   # where the preview was last clicked or dragged: the next column's window
        self._quick_on = False                  # the preview shades quick_sel (just clicked), not the picked column's window
        self.view_sel: P.Selection | None = None    # what stimulus time and phase show: segments, or a stretch
        self._stale = True
        self._shown = None                      # what the preview last drew
        self.first_col = 3                      # Trial, Series, Stimulus, then the columns
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(6)

        # what + Column adds: a measurement, a formula or Python
        self.btn_col = _SideBtn("+ Column")
        self.btn_col.setToolTip("Add a column: something measured in each trial, a curve fitted in each trial, "
                                "a formula of other columns, or Python")
        self.col_menu = QtWidgets.QMenu(self)
        meas = measure_menu(self.col_menu, lambda kind, key: self.add_column(kind, key), self.page.main.open_guide,
                            fit=False)
        meas.setTitle("Measure")
        self.col_menu.addMenu(meas)
        self.col_menu.addMenu(fit_menu(self.col_menu, lambda m, d, g: self.add_column("measure", "fit", (m, d, g))))
        self.col_menu.addAction("Formula", lambda: self.add_column("formula"))
        self.col_menu.addAction("Python", lambda: self.add_column("python"))
        self.btn_col.drop_menu(self.col_menu)
        self.btn_plot = _SideBtn("Plot", drops=False)
        self.btn_plot.setToolTip("Plot columns in a live chart: a Scatter (Y against X), group by group as bars, "
                                 "boxes, violins or dots (Groups), or how one column's values are spread in bins "
                                 "(Histogram). Click a column's name for X, then another's for Y, and they're "
                                 "filled in")
        self.btn_recipe = _SideBtn("Recipe")
        self.btn_recipe.setToolTip("A recipe is how this DataPad is made: its columns, and the charts drawn "
                                   "from them. Save yours to use again on other trials")
        self.recipe_menu = QtWidgets.QMenu(self.btn_recipe)
        self.recipe_menu.setToolTipsVisible(True)
        self.recipe_menu.aboutToShow.connect(self._fill_recipe_menu)     # My recipes: as they are now
        self._fill_recipe_menu()
        self.btn_recipe.drop_menu(self.recipe_menu)
        self.btn_sort = _SideBtn("Sort by")
        self.btn_sort.setToolTip("Sort the rows by a column, then by others for ties. Only how they're shown")
        self.sort_pop = _Pop(self)
        self.btn_sort.clicked.connect(self._open_sort)
        self.btn_filter = _SideBtn("Filter")
        self.btn_filter.setToolTip("Show only the rows that match. Nothing is deleted: clear it to see them all")
        self.filter_pop = _Pop(self)
        self.btn_filter.clicked.connect(self._open_filter)

        # -- preview, table --------------------------------------------------
        self.split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.preview = Preview(self)
        self.split.addWidget(self.preview)        # the top band (the page's panels are a column beside all this)
        bottom = QtWidgets.QWidget()
        tv = QtWidgets.QVBoxLayout(bottom)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(3)
        tv.addSpacing(4)
        trow = QtWidgets.QHBoxLayout()
        trow.setSpacing(5)
        trow.addWidget(QtWidgets.QLabel("<b>Table</b>"))
        trow.addSpacing(8)
        # the sentence over the table: what its rows are, and what makes a group (said here, nowhere else)
        self.rows_show = QtWidgets.QComboBox()
        for k, text in P.SHOWS.items():
            self.rows_show.addItem(text, k)
        self.rows_show.setToolTip("What each row of the table is: a trial, a group (its mean or median ± its "
                                  "spread), or each group's trials with that under them. Charts made from "
                                  "the table plot what it shows")
        self.rows_by = QtWidgets.QComboBox()
        for k, text in P.GROUP_BY.items():
            self.rows_by.addItem(text, k)
        self.rows_by.setToolTip("What a group is. Each Stimulus in each Series: one step size of one circuit. "
                                "Each Series: every trial of a series together, its stimuli pooled. All rows: "
                                "one group of everything shown")
        self.rows_center = QtWidgets.QComboBox()
        self.rows_center.addItem("mean", "mean")
        self.rows_center.addItem("median", "median")
        self.rows_center.setToolTip("The center of each group's rows. Mean: their average. Median: the middle "
                                    "value, which one stray trial can't pull away.")
        self.rows_spread = QtWidgets.QComboBox()
        for k, text in (("sd", "SD"), ("sem", "SEM"), ("ci95", "95% CI"), ("mad", "MAD")):
            self.rows_spread.addItem(text, k)
            self.rows_spread.setItemData(self.rows_spread.count() - 1, self.SPREAD_TIPS[k],
                                         QtCore.Qt.ItemDataRole.ToolTipRole)
        self.rows_spread.setToolTip("The spread beside each center. SD: how much the rows vary. SEM: how well the "
                                    "mean is known. 95% CI: mean ± this holds the true mean 95 times in 100. MAD: "
                                    "with a median")
        self._rows_words = {k: QtWidgets.QLabel(t) for k, t in (("rows", "Rows:"), ("by", "· a group is"),
                                                                ("of", "· shown as"), ("pm", "±"))}
        for k, box in (("rows", self.rows_show), ("by", self.rows_by), ("of", self.rows_center),
                       ("pm", self.rows_spread)):
            box.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
            box.activated.connect(lambda _i, key={"rows": "show", "by": "by", "of": "center", "pm": "spread"}[k],
                                  box=box: self._rows_set(key, box.currentData()))
            trow.addWidget(self._rows_words[k])
            trow.addWidget(box)
        self.rows_count = QtWidgets.QLabel()     # what the choices make: "→ 6 groups, 4–5 trials each"
        self.rows_count.setToolTip("How many groups the table shows now, and how many trials each holds")
        trow.addWidget(self.rows_count)
        trow.addWidget(guide_button(self, lambda page: self.page.main.open_guide(page), "recipes.html#rows",
                                    "Rows, series and groups"))
        trow.addStretch(1)
        self.btn_col.setObjectName("padBtn")       # right above the table, where its columns are added
        trow.addWidget(self.btn_col)
        self.table_hint = QtWidgets.QLabel(self.HINT)
        self.table_hint.setMinimumWidth(0)
        self.table_hint.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.btn_export = _SideBtn("Export")
        self.btn_export.setToolTip("The table as it shows (its groups' rows while they show), with every figure of "
                                   "each number: to paste in a spreadsheet, or as a CSV file")
        export_menu = QtWidgets.QMenu(self.btn_export)
        export_menu.addAction("Copy table", self.copy_table)
        export_menu.addAction("Save as CSV…", self.export_csv)
        self.btn_export.drop_menu(export_menu)
        tv.addLayout(trow)
        tv.addWidget(self.table_hint)
        # the side panel, right of the preview's plots: one family of buttons
        side = self.preview.side_lay
        grid = ((self.btn_plot,), (self.btn_sort, self.btn_filter), (self.btn_recipe, self.btn_export))
        for r, ws in enumerate(grid):
            for j, w in enumerate(ws):
                w.setObjectName("padBtn")
                w.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
                side.addWidget(w, r, j, 1, 2 // len(ws))
        self.btn_plot.setObjectName("padPlot")             # the panel's main action: big, solid blue as Start is
        self.btn_plot.setIcon(QtGui.QIcon(str(style.ICON_DIR / "plot.svg")))
        self.btn_plot.setIconSize(QtCore.QSize(22, 22))
        side.addWidget(self.preview.chips, len(grid), 0, 1, 2)
        side.setRowStretch(len(grid) + 1, 1)
        self.table = QtWidgets.QTableWidget()
        self.header = _Header(self)
        self.table.setHorizontalHeader(self.header)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)   # a row clicked: ↑ ↓ step its rows (eventFilter)
        self.table.setAttribute(QtCore.Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.table.setWordWrap(False)
        # Combine by's view: a row for each value, each column's center and spread, trials in each
        self.combined = QtWidgets.QTableWidget()
        self.combined.setHorizontalHeader(_HtmlHeader(
            self._combined_html, self._combined_mark, self._comb_drops,
            lambda: style.tokens(self.page._mode)["subtle"]))
        self.combined.verticalHeader().hide()
        self.combined.verticalHeader().setDefaultSectionSize(22)
        self.combined.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.combined.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        # many rows (Shift: a range, ⌘: one more or less, Shift ↑ ↓): each one's average in the preview
        self.combined.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.combined.setWordWrap(False)
        self.combined.cellClicked.connect(self._combined_clicked)
        self.combined.horizontalHeader().setSectionsClickable(True)
        self.combined.horizontalHeader().sectionClicked.connect(self._comb_header_clicked)
        self.combined.horizontalHeader().menu_clicked.connect(self._comb_edit)
        # a Shift-drag or Shift ↑ ↓ fires many changes: draw once they settle
        self._comb_sel_timer = QtCore.QTimer(self, singleShot=True, interval=30)
        self._comb_sel_timer.timeout.connect(self._show_comb_rows)
        self.combined.selectionModel().selectionChanged.connect(lambda *_: self._comb_sel_timer.start())
        self._comb_keys: list = []              # each combined row's value (its group, or the column's value)
        self._comb_short: list[str] = []        # ...said short: group 2, I_B = 50
        self._comb_cols: list[str] = []         # the column under each pair of combined columns
        self._comb_col = -1                     # the combined column clicked last
        self._comb_heads: list[str] = []
        self._comb_plain: list[str] = []
        self._comb_rows: list[tuple[str, list[int]]] = []
        self._comb_lead = 1                     # the combined view's columns before the DataPad's (Trials, Series…)
        self.tables = QtWidgets.QStackedWidget()
        self.tables.addWidget(self.table)
        self.tables.addWidget(self.combined)
        tv.addWidget(self.tables, 1)
        self.split.addWidget(bottom)
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 3)
        self._split_placed = False               # the divider is put in place the first time the page shows
        self.split.splitterMoved.connect(self._split_moved)
        outer.addWidget(self.split, 1)

        self.btn_plot.clicked.connect(self.plot_dialog)
        self.header.sectionClicked.connect(self._header_clicked)
        self.header.sectionDoubleClicked.connect(lambda i: self.edit_column(i - self.first_col)
                                                 if i >= self.first_col else None)
        self.header.menu_clicked.connect(lambda i: self.edit_column(i - self.first_col))
        self.header.context_clicked.connect(self._header_menu)
        self.table.cellClicked.connect(self._cell_clicked)
        self._sel_draw_timer = QtCore.QTimer(self, singleShot=True, interval=30)
        self._sel_draw_timer.timeout.connect(self._draw_selection)
        self.table.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.preview.segment_clicked.connect(self._segment_clicked)
        self.preview.point_clicked.connect(self._point_clicked)
        self.preview.phase_clicked.connect(self._phase_clicked)
        self.preview.phase_dragged.connect(self._phase_dragged)
        self.preview.time_dragged.connect(self._time_dragged)
        for w in (self.preview.stim_ch, self.preview.resp_ch):
            w.currentIndexChanged.connect(lambda *_: self.draw_preview(force=True))
        self._code_seen: set[str] | None = None # Python columns' code run here before (see hold_code)
        self._code_asking = False
        esc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), self)
        esc.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)   # anywhere in the DataPad
        esc.activated.connect(self.cancel)
        for w in (self.preview.glw, self.preview.glw.viewport(), self.preview.strip, self.table,
                  self.table.viewport(), self.header, self.combined):
            w.installEventFilter(self)            # Esc where the shortcut doesn't reach (the plots take keys)
        self._timer = QtCore.QTimer(self, singleShot=True, interval=40)
        self._timer.timeout.connect(self._when_ready)
        self._mode = style.LIGHT
        self.apply_theme(style.LIGHT)
        self._fill_rows_bar()
        if self.page.main.settings.value("analysis/pad_folded", "false") == "true":
            self.preview.btn_fold.setChecked(True)

    # -- looks ------------------------------------------------------------------------------
    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QLabel#fxError {{ color: {t['error']}; }}"
                           # the side panel's buttons: one look, the same height, border and ▾
                           f"QPushButton#padBtn, QComboBox#padBtn {{ min-height: 24px; max-height: 24px;"
                           f" padding: 1px 8px; border: 1px solid {t['field_border']}; border-radius: 6px;"
                           f" background: {t['field']}; color: {t['ink']}; text-align: left; }}"
                           f"QPushButton#padBtn:hover, QComboBox#padBtn:hover {{ border-color: {t['focus']}; }}"
                           f"QPushButton#padBtn[on=\"true\"] {{ border-color: {t['focus']}; color: {t['picked']}; }}"
                           f"QPushButton#padBtn[drops=\"true\"] {{ padding-right: 22px; }}"   # room for its ▾
                           f"QPushButton#padPlot {{ min-height: 64px; max-height: 64px; font-size: 17px;"
                           f" font-weight: 600; border: 0; border-radius: 8px; background: {PLOT_BLUE};"
                           f" color: #ffffff; text-align: center; }}"
                           f"QPushButton#padPlot:hover {{ background: {PLOT_BLUE_HOVER}; }}"
                           f"QPushButton#padPlot:pressed {{ background: {PLOT_BLUE_DOWN}; }}"
                           f"QPushButton#padBtn::menu-indicator {{ image: none; width: 0; }}"
                           f"QComboBox#padBtn::drop-down {{ border: 0; width: 0; }}"
                           f"QComboBox#padBtn::down-arrow {{ image: none; }}"
                           f"QFrame#padPop {{ background: {t['panel']}; border: 1px solid {t['field_border']}; }}"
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
            self.split.setSizes([want, max(120, sum(sizes) - want)])
        elif not on:
            self._place_split()
        self.page.main.settings.setValue("analysis/pad_folded", "true" if on else "false")

    # -- the divider between the top band (the preview) and the table --------------------------
    BAND_SHARE = 0.45                           # the band's share of the height, until you drag the divider

    def _place_split(self) -> None:
        """Give the top band its share of the height: the one you last dragged it to, or BAND_SHARE."""
        sizes = self.split.sizes()
        room = sum(sizes)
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
        self.split.setSizes([top, room - top])

    def _split_moved(self, *_) -> None:
        sizes = self.split.sizes()
        room = sum(sizes)
        if room > 0 and not self.preview.btn_fold.isChecked():
            self.page.main.settings.setValue("analysis/pad_band", round(sizes[0] / room, 3))

    # -- keeping up -------------------------------------------------------------------------
    def excluded(self) -> set[int]:
        return self.page.hidden_trials()

    def resp_channel(self) -> str:
        return self.preview.resp_ch.currentText()

    def trials_changed(self) -> None:
        names = self.page.names()
        stim = self.page.stim_channel.currentData() or ""
        for box, want in ((self.preview.stim_ch, stim or (P.SENT if P.SENT in names else names[0] if names else "")),
                          (self.preview.resp_ch, next((n for n in names if n != stim), names[0] if names else ""))):
            keep = box.currentText()
            if box is self.preview.resp_ch and keep == stim:
                keep = ""       # left on what is now the stimulus: the response moves off it
            box.blockSignals(True)
            box.clear()
            box.addItems(names)
            box.setCurrentIndex(max(0, box.findText(keep if keep in names else want)))
            box.blockSignals(False)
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
        finder = getattr(self.page, "spikes", None)
        if finder is not None and finder.search_pending():
            self._timer.start()
            return
        self._recompute()

    def current_changed(self) -> None:
        i = self.page.index()
        if not (0 <= self.cur_row < len(self.tab.rows)) or self.tab.rows[self.cur_row].trial != i:
            self.cur_row = next((k for k, r in enumerate(self.tab.rows) if r.trial == i), -1)
            self.sel_rows = {self.cur_row} if self.cur_row >= 0 else set()   # looked at from elsewhere
            self._anchor = self.cur_row
        if self.isVisible():
            self.draw_preview()
            self.preview.fit_all()                     # a trial clicked again: the whole of it again too
            self._mark_row()

    def highlight_changed(self) -> None:
        """Other trials highlighted in the Trials list: the preview draws them under the row's."""
        if self.isVisible():
            self.draw_preview()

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
        excl = self.excluded()
        self._base = self.pad.compute(self.src, skip=excl)
        if excl:                                       # unticked trials: no rows at all
            self._base = self._base.without(excl)
        self.tab = self._shown_table(self._base)
        i = self.page.index()
        if not (0 <= self.cur_row < len(self.tab.rows)) or self.tab.rows[self.cur_row].trial != i:
            self.cur_row = next((k for k, r in enumerate(self.tab.rows) if r.trial == i), 0 if self.tab.rows else -1)
        n = len(self.tab.rows)
        self.sel_rows = {k for k in self.sel_rows if k < n}
        if 0 <= self.cur_row < n and self.cur_row not in self.sel_rows:
            self.sel_rows, self._anchor = {self.cur_row}, self.cur_row
        self._fill_rows_bar()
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

    def _follow_channel(self) -> None:
        """The response plot shows the channel the picked column measures (a spike column: the
        one its spikes were found on), so the shaded window lies over the trace it was measured
        from. A column of the stimulus channel (its plot is above) or of no channel leaves it."""
        c = self.current()
        if c is None or c.kind != "measure":
            return
        ch = self.src.spike_channel() if c.key in D.SPIKE_KEYS else c.channel
        box = self.preview.resp_ch
        k = box.findText(ch) if ch else -1
        if k < 0 or (self.picked, ch) == getattr(self, "_followed", None):
            return                                     # a channel picked by hand stays until another column is
        self._followed = (self.picked, ch)
        if k == box.currentIndex() or ch == self.preview.stim_ch.currentText():
            return
        box.blockSignals(True)                         # (drawn by whoever asked: no draw of its own)
        box.setCurrentIndex(k)
        box.blockSignals(False)

    def draw_preview(self, force: bool = False) -> None:
        self.preview._avg_cache.clear()           # (any other redraw: the trials, baseline or scale may have changed)
        self._follow_channel()
        self.preview.order_plots()
        self.preview.set_empty(not any(b is not None for b in self.page.trials))
        k = self.cur_row - len(self.tab.rows)
        rows = getattr(self, "_sum_rows", [])
        avg = self.page.average_shown()               # a group's Average highlighted in the Trials list
        if avg is not None or (0 <= k < len(rows) and rows[k][1]):    # or a summary row picked: its average
            title, trials = (f"{avg[0]} · average of {len(avg[1])}", avg[1]) if avg is not None else rows[k]
            key = ("avg", tuple(trials), self.preview.stim_ch.currentText(), self.preview.resp_ch.currentText())
            if force or key != self._shown:
                self._shown = key
                self.preview.show_average(trials, title)
            return
        i = self.preview_trial()
        if not (0 <= i < len(self.page.trials)) or self.page.trials[i] is None:
            return
        if i in self.excluded():                       # unticked: its row is listed, but it isn't measured or drawn
            if force or self._shown != ("off", i):
                self._shown = ("off", i)
                self.preview.show_blank(f"trial {i + 1} is unticked: tick it in the Trials list to measure it")
            return
        loaded = self.page.trials                      # under it, the other trials highlighted in the Trials list
        others = [(o, self._xform(o)) for o in self.page.highlighted()
                  if o != i and 0 <= o < len(loaded) and loaded[o] is not None and o not in self.excluded()]
        xf = self._xform(i)                            # last: its note is the one shown
        key = (i, self.preview.stim_ch.currentText(), self.preview.resp_ch.currentText(), repr(xf), repr(others))
        if force or key != self._shown:                # the traces only when they change: picking stays quick
            self._shown = key
            self.preview.xf = xf
            self.preview.show_trial(i, others)
            self._preview_spikes(i)
        self._preview_window()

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
        if self.isVisible() and self.page.average_shown() is None:     # (an average marks no spikes)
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
        m = (ev.trial == i) & np.isin(ev.unit, list(self.page.spikes.shown_units()))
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
        side = self.page.spikes.marker_side(ev.amplitude[m])
        lift = 0.10 * float(np.nanmax(y) - np.nanmin(y) or 1.0)      # well clear of the AP
        self.preview.show_spikes(x[keep], (y[k] + side * lift)[keep], self.page.spikes.brushes(units[keep]),
                                 side[keep])

    def _preview_window(self) -> None:
        c = self.current()
        i = self.preview_trial()
        if i in self.excluded():                       # an unticked trial: the preview stays blank
            self.preview.show_chips([])
            return
        k = self.cur_row
        row = self.tab.rows[k] if 0 <= k < len(self.tab.rows) else None
        segs = self.src.segments(i)
        order = [s[0] for s in segs]
        send = P.send_at(segs, row.t0) if row is not None and row.trial == i else 1
        seen = P.scoped(segs, send)                   # the column's B is B of the row's own stimulus
        seen_order = [s[0] for s in seen]
        letters, w, value = set(), None, ""
        quick = self._quick_on and self.quick_sel is not None     # just clicked or dragged: that shows, not the column's
        if c is not None and not quick:
            if c.kind in ("measure", "level", "duration") and not (c.kind == "measure" and c.over == "row") \
                    and not c.fits_columns():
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
        label = f"trial {i + 1}" + (f" · row {row.label}" if row is not None and row.label else "")
        if quick:
            label += f" · {self.quick_sel.label()} · <i>+ adds a column measured here</i>"
        elif c is not None:
            label += f" · {P.html_name(c.shown())}: {c.recipe()}"
        self.preview.info.setText(label)
        if self.quick_sel is None and c is not None and c.kind in ("measure", "duration") and \
                not (c.kind == "measure" and c.over == "row") and not c.fits_columns() and not c.sel.is_unset():
            self.quick_sel = P.Selection.from_dict(c.sel.to_dict())
        if c is None or not letters:                  # nothing of a column's: show the quick row's own
            q = self.quick_sel
            if q is not None and not q.is_time():
                letters = set(q.letters(order))
            if q is not None and w is None:
                w = q.window({s[0]: (s[1], s[2]) for s in segs}, order)
        self.preview.show_window(letters, self._region(w, c), value)
        self._show_chips(i, w)
        bw = self.page.baseline_window(i) if hasattr(self.page, "baseline_window") else None
        self.preview.show_baseline(None if bw is None or self.preview.xf[0] == "phase"
                                   else (self.preview.x_of(bw[0]), self.preview.x_of(bw[1])))
        notes = [n for n in (getattr(self, "_x_note", ""), self.pad.rows_note) if n]
        if notes:
            self.preview.info.setText(label + "".join(f" · <i>{n}</i>" for n in notes))

    def _show_chips(self, i: int, w: tuple[float, float] | None) -> None:
        """The shaded selection's values beside the preview: its time on the x axis, then for each
        channel the preview draws (in its plots' order) the mean over it (at one moment, its value there)."""
        pv = self.preview
        chans = [pv.stim_ch.currentText(), pv.resp_ch.currentText()]
        if pv.resp_ch.currentIndex() < pv.stim_ch.currentIndex():
            chans.reverse()
        chans = [ch for n, ch in enumerate(chans) if ch and ch not in chans[:n]]
        if w is None or not np.isfinite(w[1]) or not chans:
            return pv.show_chips([])
        point = w[1] <= w[0]
        vals = []
        for ch in chans:
            got = self.src.trace(i, ch)
            if got is None or not len(got[0]):
                continue
            y, fs = got
            k0 = min(max(int(round(w[0] * fs)), 0), len(y) - 1)
            k1 = min(max(int(round(w[1] * fs)), k0), len(y) - 1)
            v = float(y[k0]) if point else float(np.mean(y[k0:k1 + 1]))
            name = P.html_name(ch) if point else f"{P.html_name(ch)} avg"
            vals.append(f"{name}:&nbsp; {P.fmt(v)} {self.src.unit(ch) or ''}".strip())
        if not vals:
            return pv.show_chips([])
        x0, x1 = pv.x_of(w[0]), pv.x_of(w[1])
        when = f"t:&nbsp; {x0:.3f} s" if point else f"t:&nbsp; {x0:.3f}–{x1:.3f} s"
        pv.show_chips([when] + vals)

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
            if c.key in D.SPIKE_KEYS or c.key not in ("mean", "start", "end"):
                c.key = "mean"
            self._window_set()
            self.column_edited()
        else:
            self._quick_on = c is None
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
            self._window_set()
            self.column_edited()
        else:
            self._quick_on = c is None
            self._preview_window()

    def _target(self) -> P.Column | None:
        """The column a click or drag on the preview sets: the one whose settings are open, and no
        other. A column that is only picked is shown, not changed: a click meant to look at the
        trace can't change what it measures."""
        ed = getattr(self, "_editor", None)
        c = ed.c if ed is not None and ed.isVisible() and 0 <= ed.k < len(self.pad.columns) else None
        return c if c is not None and c.kind in ("measure", "level", "duration") and not c.fits_columns() else None      # (a fit through columns: no window)

    def _segment_clicked(self, letter: str, shift: bool) -> None:
        """Click a segment: the preview shades it, and the next column added measures over it
        (shift-click: a run of them). A column whose window is being set measures over it."""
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
            self._window_set()
            self.set_segment(c, letter, shift)
        else:
            self._quick_on = True
            self._preview_window()

    def _point_clicked(self, t: float) -> None:
        """Click on the trace: that moment is marked, and the next column added is the value there.
        A measurement whose window is being set becomes the value at that moment in every trial."""
        fs = float(self.page.trials[self.preview_trial()]["sample_rate"]) if self.page.trials else 1000.0
        t = round(t * fs) / fs                     # on a sample
        self.quick_sel = P.Selection.point(t)
        c = self._target()
        if c is not None and P.window_to_point(c, t):
            self._window_set()
            self.column_edited()
        else:
            self._quick_on = c is None
            self._preview_window()

    def _time_dragged(self, t0: float, t1: float) -> None:
        """Drag on the preview: that stretch is shaded, and the next column added measures over it.
        A column whose window is being set measures over it."""
        if t1 - t0 > 1e-4:
            self.quick_sel = P.Selection.time(t0, t1)
            if self.preview.xf[0] == "trial":         # what stimulus time then shows
                self.view_sel = P.Selection.time(t0, t1)
        c = self._target()
        if c is not None and P.window_to_time(c, t0, t1):
            self.column_edited()
        elif c is None and t1 - t0 > 1e-4:
            self._quick_on = True
        self.preview.clear_drag()
        self._window_set()
        self._preview_window()

    def cue(self, c: P.Column | None) -> None:
        """Over the preview, while column c's settings are open: a click or drag there sets its window."""
        if c is None or c.kind not in ("measure", "level", "duration") or c.fits_columns():
            self.preview.setting.hide()
            return
        point = ", or click the trace for its value at one moment" if c.kind == "measure" else ""
        how = "click a segment" if c.kind == "level" else f"click a segment (shift-click for a run) or drag a stretch{point}"
        self.preview.setting.setText(f"Setting {c.shown()}'s window: {how}")
        self.preview.setting.show()
        if self.preview.btn_fold.isChecked() and c.kind != "level":
            self.preview.btn_fold.setChecked(False)

    def _window_set(self) -> None:
        """A click or drag just set the open column's window: its settings say so."""
        ed = getattr(self, "_editor", None)
        if ed is not None and ed.isVisible():
            QtCore.QTimer.singleShot(0, lambda: ed.isVisible() and ed.build())

    def eventFilter(self, obj, ev) -> bool:
        E, K = QtCore.QEvent.Type, QtCore.Qt.Key
        t = ev.type()
        if t == E.KeyPress and ev.key() == K.Key_Escape:
            self.cancel()
            return True
        # ↑ ↓ (Shift: extend) while the table has focus (a row clicked) step its rows; elsewhere
        # they stay the window's
        M = QtCore.Qt.KeyboardModifier
        if (obj is self.table or obj is self.combined) and t in (E.ShortcutOverride, E.KeyPress) \
                and ev.key() in (K.Key_Up, K.Key_Down) \
                and ev.modifiers() & ~M.KeypadModifier in (M.NoModifier, M.ShiftModifier):
            if t == E.ShortcutOverride:
                ev.accept()                       # the key comes here, not to the window's ↑ ↓ shortcut
                return True
            if obj is self.combined:
                return False                      # its own ↑ ↓ (Shift: extend); selectionChanged draws
            self.step_row(-1 if ev.key() == K.Key_Up else 1, bool(ev.modifiers() & M.ShiftModifier))
            return True
        return super().eventFilter(obj, ev)

    def step_row(self, d: int, extend: bool = False) -> None:
        """↑ / ↓ in the table: the row above or below, just as if it were clicked (Shift:
        Shift-clicked, the selection grows or shrinks)."""
        n = self.table.rowCount()
        if not n:
            return
        if extend:                                # Shift: data rows only, not the summary rows under them
            n = min(n, len(self.tab.rows))
        r = min(max(self.cur_row + d if self.cur_row >= 0 else 0, 0), n - 1)
        if r == self.cur_row:
            return
        self._row_clicked(r, 0, extend=extend)   # the Trial column: the column picked stays picked
        self.table.setCurrentCell(r, max(self.table.currentColumn(), 0))   # its focus frame comes along
        it = self.table.item(r, 0)
        if it is not None:
            self.table.scrollToItem(it)

    def cancel(self) -> None:
        """Esc: drop the stretch dragged on the preview."""
        self.preview.clear_drag()

    def set_segment(self, c: P.Column, letter: str, extend: bool) -> None:
        P.window_to_segment(c, letter, extend, self.src.segments(self.preview_trial()))
        self.column_edited()

    # -- columns ----------------------------------------------------------------------------
    def add_column(self, kind: str, key: str = "", fit: tuple | None = None) -> None:
        """fit: (model, degree, gives) for a Fit column, as picked from + Column ▸ Fit."""
        if kind == "python" and self.pad.code_held and not self.ask_code():
            return                               # the file's Python columns aren't to run: a new one wouldn't either
        names = self.pad.names()
        c0 = self.current()
        segs = self.src.segments(self.preview_trial())
        default = P.Selection()                  # nowhere yet: where to measure is the student's to choose
        q = self.quick_sel
        if q is not None and (not q.is_time() or q.is_point() or q.t1 > q.t0):
            sel = P.Selection.from_dict(q.to_dict())   # where you last clicked or dragged
        elif c0 is not None and c0.kind in ("measure", "duration") and not c0.sel.is_time():
            sel = P.Selection.from_dict(c0.sel.to_dict())
        else:
            sel = default
        resp = self.resp_channel()
        # trials without Complex Stimulus segments: the whole trial at first, unless a stretch was dragged
        over = "window" if segs or (sel is not default and sel.is_time()) else "row"
        n, key = split_deriv(key) if kind == "measure" else (0, key)
        c = P.new_column(kind, key, names, sel, over, resp, self.src.unit(resp), self.src.spike_channel(),
                         self.src.stim_units()[0])
        c.deriv = n
        if fit is not None:
            c.fit, c.fit_degree, c.fit_get = fit
            c.name = P.free_name(fit_name(fit[2]), names)
        self.pad.columns.append(c)
        self.picked = len(self.pad.columns) - 1
        self._quick_on = False
        self.columns_changed.emit()
        self._recompute()
        QtCore.QTimer.singleShot(0, lambda: self.edit_column(self.picked, new=True))

    def add_fit(self, fit: str, fit_degree: int, channel: str = "", fit_x: str = "", fit_y: str = "",
                span: tuple[float, float] | None = None) -> None:
        """A Fit column pushed from Single Plot's Fit: the same model through the same X and Y. span: its
        X range as a window (s from each trial's start); without one, the whole trial. Its settings open."""
        ok = D.fit_gives(fit, fit_degree)
        gives = {"exp": "τ", "line": "slope", "boltzmann": "x½"}.get(fit, next(iter(ok)))
        c = P.Column(P.free_name(fit_name(gives), self.pad.names()), "measure", "fit",
                     channel or self.resp_channel(), P.Selection.time(*span) if span else P.Selection(),
                     over="window" if span or fit_y else "row", digits=P.MEASURE_DIGITS,
                     fit=fit, fit_degree=fit_degree, fit_get=gives, fit_x=fit_x, fit_y=fit_y)
        self.pad.columns.append(c)
        self.picked = len(self.pad.columns) - 1
        self._quick_on = False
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
        head, idx = self.header, k + self.first_col
        if self.tables.currentWidget() is self.combined:      # grouped: under its name there
            head, name = self.combined.horizontalHeader(), self.pad.columns[k].name
            idx = self._comb_lead + 2 * self._comb_cols.index(name) if name in self._comb_cols else 0
        x = head.sectionViewportPosition(idx)
        at = head.mapToGlobal(QtCore.QPoint(max(0, x), head.height()))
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
        self._comb_col = -1
        self._quick_on = False                    # its own window shows again
        c = self.current()
        if follow and c is not None and c.kind in ("measure", "duration", "level") and c.over == "window":
            self.view_sel = None                  # stimulus time and phase follow the picked column
        self.header.viewport().update()
        self._tint()
        self.draw_preview()
        self._show_fx()

    def _header_clicked(self, idx: int) -> None:
        """Pick a column (its settings window shows it) and fill Plot's X, then Y: the first number
        column clicked is X, the next Y. One clicked again is unpicked; with both filled,
        another clicked becomes Y and X stays. Nothing is plotted until Plot is asked for."""
        if not self.first_col <= idx < self.first_col + len(self.pad.columns):
            return
        k = idx - self.first_col
        self._fill_xy(self.pad.columns[k].name)
        self.pick(k)

    def series_of(self, groups: list) -> list[str]:
        """Each of these Combine by Group keys (group numbers) as its series: the series of its trials."""
        gs = self.src.groups()
        return [self.src.series(gs[g - 1][1][0]) if isinstance(g, int) and 0 < g <= len(gs) and gs[g - 1][1] else ""
                for g in groups]

    def _fill_xy(self, name: str) -> None:
        """A column's name clicked (in the table or Combine by's view): X, then Y, for Plot."""
        xy = self.plot_xy
        xy[:] = self._plot_names()                # a column removed since leaves its place empty
        if name in xy:
            xy[xy.index(name)] = ""
        elif name not in self.tab.text:           # words can't be plotted against
            xy[0 if not xy[0] else 1] = name
        self.header.viewport().update()
        self.combined.horizontalHeader().viewport().update()

    def _plot_names(self) -> tuple[str, str]:
        """Plot's X and Y as clicked, each "" if not clicked or no longer a number column."""
        names = {c.name for c in self.pad.columns if c.name not in self.tab.text}
        return tuple(n if n in names else "" for n in self.plot_xy)

    def _table_menu(self, pos: QtCore.QPoint) -> None:
        """Right-click a cell: its column's menu, as on its name."""
        self._header_menu(self.table.columnAt(pos.x()), self.table.viewport().mapToGlobal(pos))

    def _header_menu(self, idx: int, at: QtCore.QPoint) -> None:
        """Right-click a column's name or a cell: plot (the columns clicked), sort the rows by
        it, and for a column of the DataPad's own, edit, move or remove it."""
        k = idx - self.first_col
        key = {0: self.SORT_TRIAL, 1: self.SORT_SERIES, 2: self.SORT_STIM}.get(idx) or \
            (self.pad.columns[k].name if 0 <= k < len(self.pad.columns) else None)
        menu = QtWidgets.QMenu(self)
        if 0 <= k < len(self.pad.columns):
            menu.addAction("Edit column…", lambda: self.edit_column(k))
        menu.addAction("Plot", self.plot_dialog)
        menu.addSeparator()
        if key:
            menu.addAction("Sort ascending", lambda: self.sort_rows([(key, False)]))
            menu.addAction("Sort descending", lambda: self.sort_rows([(key, True)]))
        if self.sort_by:
            menu.addAction("Unsort (the order they're made)", lambda: self.sort_rows([]))
        if 0 <= k < len(self.pad.columns):
            menu.addSeparator()
            menu.addAction("Move left", lambda: self.move_column(k, -1)).setEnabled(k > 0)
            menu.addAction("Move right", lambda: self.move_column(k, 1)).setEnabled(k < len(self.pad.columns) - 1)
            menu.addAction("Remove column", lambda: self.remove_column(k))
        menu.exec(at)

    # -- sorting: only how the rows are shown ----------------------------------------------
    SORT_TRIAL, SORT_SERIES, SORT_STIM = "\x00trial", "\x00series", "\x00stim"   # Trial, Series, Stimulus

    TESTS = ("=", "≠", ">", "≥", "<", "≤", "contains")

    def _sort_choices(self) -> list[tuple[str, str]]:
        """What the rows can be sorted or filtered by: (key, name shown)."""
        return [(self.SORT_TRIAL, "Trial"), (self.SORT_SERIES, "Series"), (self.SORT_STIM, "Stimulus")] + [
            (c.name, c.shown()) for c in self.pad.columns]

    def _key_values(self, base: P.Table, key: str):
        """A key's value in each row of base: numbers (an array) or words (a list); None if it's gone."""
        if key == self.SORT_TRIAL:
            return np.array([r.trial + 1 for r in base.rows], float)      # as the Trial column shows it
        if key == self.SORT_SERIES:
            return [self.src.series(r.trial) for r in base.rows]
        if key == self.SORT_STIM:
            return [self.src.stimulus(r.trial) for r in base.rows]
        if key in base.text:
            return base.text[key]
        if key in base.values:
            return np.asarray(base.values[key], float)
        return None

    def _sort_values(self, base: P.Table, key: str):
        """What a key sorts by: as _key_values, but Series and Stimulus in the Trials list's order
        (Step −5 V before Step 1 V, as they were sent), not A to Z."""
        if key not in (self.SORT_SERIES, self.SORT_STIM):
            return self._key_values(base, key)
        rank: dict[str, int] = {}
        for _name, trials in self.src.groups():
            for i in trials:
                rank.setdefault(self.src.series(i), len(rank))
        if key == self.SORT_SERIES:
            return np.array([rank.get(self.src.series(r.trial), np.nan) for r in base.rows], float)
        return np.array([self.src.group_number(r.trial) or np.nan for r in base.rows], float)

    def _passes(self, base: P.Table, key: str, test: str, value: str) -> np.ndarray | None:
        """Which rows of base pass one filter (None: not filled in yet, so it filters nothing).
        Numbers: = and ≠ to the figures typed (= 12.5 takes 12.46); words: case ignored."""
        v = self._key_values(base, key)
        value = value.strip()
        if v is None or not value:
            return None
        if isinstance(v, np.ndarray):
            try:
                x = float(value.replace("−", "-"))
            except ValueError:
                return np.zeros(len(base.rows), bool) if test != "≠" else np.ones(len(base.rows), bool)
            frac = value.lower().split("e")[0].partition(".")[2]
            near = np.abs(v - x) <= 0.5 * 10.0 ** -len(frac) if frac else np.abs(v - x) <= 0.5
            with np.errstate(invalid="ignore"):
                if test == "contains":
                    got = np.array([value in P.fmt(a) for a in v], bool)
                else:
                    got = {"=": near, "≠": ~near, ">": v > x, "≥": v >= x, "<": v < x, "≤": v <= x}[test]
            return got if test == "≠" else got & np.isfinite(v)
        words, want = [w.lower() for w in v], value.lower()
        return np.array([{"=": w == want, "≠": w != want, "contains": want in w, ">": w > want, "≥": w >= want,
                          "<": w < want, "≤": w <= want}[test] for w in words], bool)

    def _shown_table(self, base: P.Table) -> P.Table:
        """base's rows that pass the filters (every test, or with Or any), in the order sort_by asks for: numbers small to
        large or back, words A to Z or back, blanks last either way, ties in the order of the
        next key, then as made. The same rows and values: only fewer, or in another order."""
        if not (self.sort_by or self.filters) or not base.rows:
            return base
        tests = [g for g in (self._passes(base, *f) for f in self.filters) if g is not None]
        keep = np.ones(len(base.rows), bool)
        if tests:                                         # (none filled in yet: every row)
            keep = np.logical_or.reduce(tests) if self.filter_join == "or" else np.logical_and.reduce(tests)
        idx = np.flatnonzero(keep)
        for key, desc in reversed(self.sort_by):          # the last key first: each sort keeps ties' order
            v = self._sort_values(base, key)
            if v is None:
                continue
            if isinstance(v, np.ndarray):
                sub = v[idx]
                idx = idx[np.argsort(-sub if desc else sub, kind="stable")]    # NaN (no value) sorts last
            else:
                full = sorted((k for k in idx if v[k]), key=lambda k: v[k].lower(), reverse=desc)
                idx = np.array(full + [k for k in idx if not v[k]], dtype=int)
        return base.take(idx.tolist())

    def sort_rows(self, keys: list[tuple[str, bool]]) -> None:
        """Sort the rows shown by these columns (Trial and Group too), each after the one before
        for ties; [] in the order they're made. Right-click and Sort by both come here."""
        self.sort_by = list(keys)
        self._reshow()

    def _reshow(self) -> None:
        """The rows shown again, from the table as worked out (nothing is worked out again or
        changed): the selection, ↑ ↓ and the plots follow the rows as shown."""
        rows = self.tab.rows
        at = lambda k: rows[k].key() if 0 <= k < len(rows) else None
        cur, anchor, sel = at(self.cur_row), at(self._anchor), [at(k) for k in self.sel_rows]
        self.tab = self._shown_table(self._base)
        pos = {r.key(): k for k, r in enumerate(self.tab.rows)}
        if cur is not None:
            self.cur_row = pos.get(cur, -1)           # filtered out: no row picked
        self._anchor = pos.get(anchor, -1)
        self.sel_rows = {pos[s] for s in sel if s in pos}
        self.fill_table()
        self._show_status()
        self.table_changed.emit()

    def _show_status(self) -> None:
        """The Sort by and Filter buttons and the line over the table: how the rows are shown."""
        names = dict(self._sort_choices())
        on = [f for f in self.filters if self._key_values(self._base, f[0]) is not None and f[2].strip()]
        keys = [(k, d) for k, d in self.sort_by if self._key_values(self._base, k) is not None]
        for b, n, word in ((self.btn_sort, len(keys), "Sort by"), (self.btn_filter, len(on), "Filter")):
            b.setText(f"{word} ({n})" if n else word)
            b.setProperty("on", "true" if n else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        said = []
        if keys:
            said.append("sorted by " + ", then ".join(f"{names.get(k, k)} {'↓' if d else '↑'}" for k, d in keys))
        if on:
            said.append(f"showing {len(self.tab.rows)} of {len(self._base.rows)} rows: "
                        + f" {self.filter_join} ".join(f"{names.get(k, k)} {t} {v.strip()}" for k, t, v in on))
        comb = self.tables.currentWidget() is self.combined
        self.table_hint.setText(" · ".join(said) if said else self.HINT)
        self.table_hint.setVisible(bool(said) or not comb)

    # -- the Sort by and Filter panels ------------------------------------------------------
    def _key_box(self, key: str) -> QtWidgets.QComboBox:
        box = QtWidgets.QComboBox()
        for k, name in self._sort_choices():
            box.addItem(name, k)
        box.setPlaceholderText("Column")
        box.setCurrentIndex(box.findData(key) if key else -1)
        return box

    def _open_sort(self) -> None:
        """Sort by: a row for each key (its column, ascending or descending, ✕), + Then by, Unsort."""
        lay = self.sort_pop.lay
        _clear(lay)
        keys = [(k, d) for k, d in self.sort_by if self._key_values(self._base, k) is not None]
        for n, (key, desc) in enumerate(keys):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel("Sort by" if n == 0 else "then"))
            box = self._key_box(key)
            way = QtWidgets.QPushButton("↓ Descending" if desc else "↑ Ascending")
            way.setToolTip("Ascending: smallest first (A to Z). Descending: largest first")
            way.setObjectName("padBtn")
            drop = QtWidgets.QToolButton(text="✕")
            drop.setAutoRaise(True)
            drop.setToolTip("Stop sorting by this")
            box.currentIndexChanged.connect(lambda _i, n=n, box=box: self._sort_edit(n, key=box.currentData()))
            way.clicked.connect(lambda _=False, n=n, way=way: self._sort_flip(n, way))
            drop.clicked.connect(lambda _=False, n=n: self._sort_edit(n, drop=True))
            for w in (box, way, drop):
                row.addWidget(w)
            lay.addLayout(row)
        foot = QtWidgets.QHBoxLayout()
        more = QtWidgets.QPushButton("+ Then by" if keys else "+ Sort by")
        unsort = QtWidgets.QPushButton("Unsort")
        unsort.setToolTip("The rows in the order they're made")
        for b in (more, unsort):
            b.setObjectName("padBtn")
            foot.addWidget(b)
        foot.addWidget(guide_button(self.sort_pop, lambda page: self._pop_guide(self.sort_pop, page),
                                    "recipes.html#rows", "Sorting, filtering and combining rows"))
        unused = [k for k, _ in self._sort_choices() if k not in {k for k, _ in keys}]
        more.setEnabled(bool(unused))
        more.clicked.connect(lambda: self._sort_then(keys + [(unused[0], False)]))
        unsort.clicked.connect(lambda: self._sort_then([]))
        lay.addLayout(foot)
        if not self.sort_pop.isVisible():
            self.sort_pop.drop(self.btn_sort)
        else:
            self.sort_pop.adjustSize()

    def _pop_guide(self, pop: QtWidgets.QWidget, page: str) -> None:
        """A panel's ?: the panel closes (it would sit over the window, taking the next click) and the guide opens."""
        pop.hide()
        self.page.main.open_guide(page)

    def _sort_then(self, keys: list[tuple[str, bool]]) -> None:
        """+ Then by or Unsort: sorted so, then the panel's rows again (not from inside a click on one)."""
        self.sort_rows(keys)
        QtCore.QTimer.singleShot(0, self._open_sort)

    def _sort_flip(self, n: int, way: QtWidgets.QPushButton) -> None:
        down = not way.text().startswith("↓")
        way.setText("↓ Descending" if down else "↑ Ascending")
        self._sort_edit(n, desc=down)

    def _sort_edit(self, n: int, key: str | None = None, desc: bool | None = None, drop: bool = False) -> None:
        keys = [(k, d) for k, d in self.sort_by if self._key_values(self._base, k) is not None]
        if not 0 <= n < len(keys):
            return
        if drop:
            del keys[n]
            self._sort_then(keys)
            return
        keys[n] = (key if key is not None else keys[n][0], desc if desc is not None else keys[n][1])
        self.sort_rows(keys)

    def _open_filter(self) -> None:
        """Filter: a row for each test (column, test, value, ✕), joined by and or or (one word for
        them all, so no question of which goes first), + And (or + Or), Clear all."""
        lay = self.filter_pop.lay
        _clear(lay)
        if not self.filters:
            self.filters.append(["", "=", ""])           # one to fill in
        for n, f in enumerate(self.filters):
            row = QtWidgets.QHBoxLayout()
            if n == 0:
                row.addWidget(QtWidgets.QLabel("Show"))
            else:
                join = QtWidgets.QComboBox()
                join.addItems(["and", "or"])
                join.setCurrentText(self.filter_join)
                join.setToolTip("and: the rows that pass every test. or: the rows that pass any of them. "
                                "The same for every test")
                join.currentTextChanged.connect(self._filter_join_set)
                row.addWidget(join)
            box = self._key_box(f[0])
            test = QtWidgets.QComboBox()
            test.addItems(self.TESTS)
            test.setCurrentText(f[1])
            value = QtWidgets.QLineEdit(f[2])
            value.setPlaceholderText("value")
            value.setFixedWidth(70)
            drop = QtWidgets.QToolButton(text="✕")
            drop.setAutoRaise(True)
            drop.setToolTip("Take this test away")
            box.currentIndexChanged.connect(lambda _i, f=f, box=box: self._filter_set(f, 0, box.currentData() or ""))
            test.currentTextChanged.connect(lambda t, f=f: self._filter_set(f, 1, t))
            value.textChanged.connect(lambda t, f=f: self._filter_set(f, 2, t, later=True))
            drop.clicked.connect(lambda _=False, n=n: self._filter_drop(n))
            for w in (box, test, value, drop):
                row.addWidget(w)
            lay.addLayout(row)
        foot = QtWidgets.QHBoxLayout()
        more = QtWidgets.QPushButton(f"+ {self.filter_join.capitalize()}")
        clear = QtWidgets.QPushButton("Clear all")
        for b in (more, clear):
            b.setObjectName("padBtn")
            foot.addWidget(b)
        foot.addWidget(guide_button(self.filter_pop, lambda page: self._pop_guide(self.filter_pop, page),
                                    "recipes.html#rows", "Sorting, filtering and combining rows"))
        more.clicked.connect(self._filter_more)
        clear.clicked.connect(lambda: self._filter_drop(None))
        lay.addLayout(foot)
        if not self.filter_pop.isVisible():
            self.filter_pop.drop(self.btn_filter)
        else:
            self.filter_pop.adjustSize()

    def _filter_set(self, f: list[str], i: int, v: str, later: bool = False) -> None:
        """One part of a test changed: filter now, or (a value being typed) once typing pauses."""
        f[i] = v
        if later:
            self._filter_timer.start()
        else:
            self._filters_edited()

    def _filter_join_set(self, join: str) -> None:
        """and ↔ or, for every test: filter now, then the panel again (each row's word follows)."""
        self.filter_join = join
        self._filters_edited()
        QtCore.QTimer.singleShot(0, self._open_filter)

    def _filters_edited(self) -> None:
        self._filter_timer.stop()
        self._reshow()

    def _filter_more(self) -> None:
        self.filters.append(["", "=", ""])
        QtCore.QTimer.singleShot(0, self._open_filter)

    def _filter_drop(self, n: int | None) -> None:
        """Take a test away (None: all of them)."""
        if n is None:
            self.filters, self.filter_join = [], "and"
        elif 0 <= n < len(self.filters):
            del self.filters[n]
        self._reshow()
        QtCore.QTimer.singleShot(0, self._open_filter)    # its row goes (not from inside its own click)

    def _open_chart(self, kind: str, *chosen) -> None:
        """A new Scatter, Groups or Histogram chart (padcharts.py) of the columns chosen here, big in chart focus."""
        chart = self.page.chart_list.add(kind)
        if chart is None:
            return
        chart.choose(*chosen)
        self.page.single_plot.focus(chart)

    def rename(self, c: P.Column, new: str) -> None:
        old = c.name
        self.pad.rename(c, new)
        self.plot_xy = [new if n == old else n for n in self.plot_xy]
        chart_list = getattr(self.page, "chart_list", None)
        for chart in (chart_list.charts() if chart_list is not None else []):   # charts keep plotting it, under its new name
            if hasattr(chart, "column_renamed"):
                chart.column_renamed(old, new)
        self.column_edited()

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
        """The DataPad was loaded with a session or a recipe: show it. A row is a trial (one by
        segment, pulse, time bin or hand, from an older file, is made by trial here)."""
        p = self.pad
        p.rows_mode, p.rows_seg, p.rows_bin, p.rows_span, p.manual = "trial", "", 0.0, None, []
        self.picked = 0 if self.pad.columns else -1
        self.data_changed()

    # -- the fx line ------------------------------------------------------------------------
    def _show_fx(self) -> None:
        """The open column settings window's fx line: its column as it is now."""
        ed = getattr(self, "_editor", None)
        if ed is not None and ed.isVisible() and 0 <= ed.k < len(self.pad.columns):
            ed.show_fx()

    # -- the table --------------------------------------------------------------------------
    def header_html(self, idx: int) -> str:
        fixed = {0: "<b>Trial</b>", 1: "<b>Series</b>", 2: "<b>Stimulus</b>"}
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
        self._sum_rows = []                      # (no summary rows: groups have their own view)
        t = self.table
        t.blockSignals(True)
        t.setUpdatesEnabled(False)
        t.clearSpans()
        t.clearContents()
        t.setColumnCount(len(cols) + self.first_col)
        t.setRowCount(len(tab.rows))
        tok = style.tokens(self.page._mode)
        dim = QtGui.QColor(tok["disabled_ink"])
        right = QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        Item = QtWidgets.QTableWidgetItem
        for r, row in enumerate(tab.rows):
            out = row.trial in excl
            name, k = self.src.group(row.trial)
            ti = Item(str(row.trial + 1))
            ti.setToolTip("Left out: tick it in the Trials list to measure it" if out else
                          f"{name}, trial {k} of the group" if name else "")
            t.setItem(r, 0, ti)
            si = Item(self.src.series(row.trial))
            si.setToolTip("The Series name on the Record page when it was recorded")
            t.setItem(r, 1, si)
            gi = Item(self.src.stimulus(row.trial))
            gi.setToolTip(f"Its group in the Trials list: {name}" if name else "")
            t.setItem(r, 2, gi)
            for j, c in enumerate(cols):
                if out:
                    text = ""                          # not analyzed: ticked in the Trials list, it's measured
                else:
                    text = tab.text[c.name][r] if c.name in tab.text else (c.fmt(tab.column(c.name)[r]) or "—")
                it = Item(text)
                it.setTextAlignment(right)
                if c.name in tab.errors:
                    it.setToolTip(tab.errors[c.name])
                t.setItem(r, j + self.first_col, it)
            if out:
                for j in range(len(cols) + self.first_col):
                    it = t.item(r, j)
                    f = it.font()
                    f.setStrikeOut(True)
                    it.setFont(f)
                    it.setForeground(dim)
        t.resizeColumnsToContents()
        t.setUpdatesEnabled(True)
        t.blockSignals(False)
        self._tint()
        self.header.viewport().update()
        self._mark_row()
        self._fill_combined()

    def _shown_name(self, name: str) -> str:
        c = self.pad.get(name)
        return c.shown() if c else name

    SPREAD_TIPS = {"sd": "How much the rows vary",
                   "sem": "How well the mean is known: SD ÷ √n. It goes with a mean, not a median",
                   "ci95": "Mean ± this holds the true mean 95 times in 100 (t × SEM). It goes with a mean, not a median",
                   "mad": "The median distance from the median. It goes with a median"}

    def _fill_rows_bar(self) -> None:
        """The sentence over the table, as the DataPad has it: what a group is and how it's summed up
        only while groups show."""
        cb = self.pad.combine
        for box, key in ((self.rows_show, "show"), (self.rows_by, "by"), (self.rows_center, "center"),
                         (self.rows_spread, "spread")):
            box.blockSignals(True)
            box.setCurrentIndex(max(0, box.findData(cb[key])))
            box.blockSignals(False)
        grouped = cb["show"] != "trials"
        for k in ("by", "of", "pm"):
            self._rows_words[k].setVisible(grouped)
        for box in (self.rows_by, self.rows_center, self.rows_spread):
            box.setVisible(grouped)

    def _rows_set(self, key: str, value) -> None:
        """A choice in the sentence over the table: the table (and charts made from it now) follow."""
        if value is None or self.pad.combine.get(key) == value:
            return
        self.pad.combine[key] = value
        self._fill_rows_bar()
        self.fill_table()
        self.columns_changed.emit()              # (saved with the DataPad)

    def _combined_html(self, idx: int) -> str:
        return self._comb_heads[idx] if 0 <= idx < len(self._comb_heads) else ""

    def _fill_combined(self) -> None:
        """The table as groups, in place of a row per trial, while the sentence says so: each
        group's center ± spread (each group), or each group's trials with that under them (each
        trial and its group). First what makes the group (Series, Stimulus) and its
        trials, then each column's center and spread."""
        cb = self.pad.combine
        show, by = cb["show"], cb["by"]
        on = show != "trials"
        self.tables.setCurrentWidget(self.combined if on else self.table)
        self._show_status()
        self.rows_count.setVisible(on)
        if not on:
            return
        both = show == "both"
        inc = self._included_table()
        keys = self._combine_keys(inc, by)
        rows = P.combine(inc, keys, cb["center"], cb["spread"])
        self.rows_count.setText(self._count_said([n for _g, n, _s in rows]))
        cols = [c for c in self.pad.columns if c.name in inc.values]
        self._comb_cols = [c.name for c in cols]
        lead = ["Trial" if both else "Trials"] + (["Series"] if by in ("group", "series") else []) \
            + (["Stimulus"] if by == "group" else [])
        self._comb_lead = len(lead)
        tok = style.tokens(self.page._mode)
        sub = tok["subtle"]
        tag = lambda word: f" <span style='color:{sub}'>{word}</span>"
        centre, spread = P.CENTERS[cb["center"]], P.SPREADS[cb["spread"]]
        heads = [f"<b>{h}</b>" for h in lead]
        plain = list(lead)
        for c in cols:
            u = inc.units.get(c.name, "")
            name = P.html_name(c.shown())
            if both:                              # a trial's value, or its group's center, under one name
                heads += [f"<b>{name}</b>{tag(u)}", f"<b>±</b>{tag(spread)}"]
            else:
                heads += [f"<b>{name}</b>{tag(centre + (' ' + u if u else ''))}",
                          f"<b>{name}</b>{tag(spread + (' ' + u if u else ''))}"]
            plain += [f"{c.shown()} {w}" + (f" ({u})" if u else "") for w in (("", spread) if both else (centre, spread))]
        self._comb_heads = heads
        self._comb_plain = [h.replace("  ", " ") for h in plain]
        t = self.combined
        sm = t.selectionModel()
        was = {self._comb_keys[i.row()] for i in sm.selectedRows() if i.row() < len(self._comb_keys)}
        here = self._comb_keys[t.currentRow()] if 0 <= t.currentRow() < len(self._comb_keys) else None
        t.setUpdatesEnabled(False)
        sm.blockSignals(True)                     # the rows picked come back below, without drawing again
        t.clear()
        t.setColumnCount(len(heads))
        right = QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        Item = QtWidgets.QTableWidgetItem
        band = QtGui.QColor(tok["focus"])
        band.setAlpha(26)
        self._comb_rows, self._comb_keys, self._comb_short = [], [], []
        out: list[tuple] = []                     # (cells, summary?, key, (title, trials), short)

        def made_of(first: int) -> list[str]:     # what makes the group: its Series, Stimulus (as lead says)
            return ([self.src.series(first)] if by in ("group", "series") else []) + \
                ([self.src.stimulus(first)] if by == "group" else [])
        for g, n_trials, stats in rows:
            mine = [k for k, key in enumerate(keys) if key == g]
            trials = list(dict.fromkeys(inc.rows[k].trial for k in mine))
            if not trials:
                continue
            what = " · ".join(made_of(trials[0])) or P.ALL_ROWS_NAME.lower()
            if both:
                for k in mine:
                    r = inc.rows[k]
                    cells = [(f"{r.trial + 1}" + (f" {r.label}" if r.label else ""), None)] + \
                        [(x, None) for x in made_of(r.trial)]
                    for c in cols:
                        v = float(np.asarray(inc.values[c.name])[k])
                        cells += [(c.fmt(v) if np.isfinite(v) else "", v if np.isfinite(v) else None), ("", None)]
                    out.append((cells, False, ("trial", k), (f"Trial {r.trial + 1}", [r.trial]), f"trial {r.trial + 1}"))
            cells = [(f"{P.CENTERS[cb['center']]} of {n_trials}" if both else str(n_trials), None)] + \
                [(x, None) for x in made_of(trials[0])]
            for c in cols:
                mid, sp, k = stats.get(c.name, (np.nan, np.nan, 0))
                for v in (mid, sp):
                    ok = bool(k) and np.isfinite(v)
                    cells.append((c.fmt(v) if ok else "", float(v) if ok else None))
            out.append((cells, True, g, (f"Average of {what} · {len(trials)} trial{'' if len(trials) == 1 else 's'}",
                                         trials), what))
        t.setRowCount(len(out))
        for r, (cells, summary, key, row, short) in enumerate(out):
            for j, (text, v) in enumerate(cells):
                it = Item(text)
                if v is not None:
                    it.setData(QtCore.Qt.ItemDataRole.UserRole, v)       # in full, for Copy and Export
                if j == 0 or j >= self._comb_lead:
                    it.setTextAlignment(right)
                if summary and both:                  # a group's mean, under its trials
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                    it.setBackground(band)
                t.setItem(r, j, it)
            self._comb_rows.append(row)
            self._comb_keys.append(key)
            self._comb_short.append(short)
        Flag = QtCore.QItemSelectionModel.SelectionFlag
        for r, g in enumerate(self._comb_keys):
            if g in was:
                sm.select(t.model().index(r, 0), Flag.Select | Flag.Rows)
            if g == here:
                sm.setCurrentIndex(t.model().index(r, 0), Flag.NoUpdate)
        sm.blockSignals(False)
        t.horizontalHeader().viewport().update()
        t.resizeColumnsToContents()
        t.setUpdatesEnabled(True)
        if 0 <= self._comb_col < len(heads):         # the column clicked stays picked
            self._comb_pick(self._comb_col)

    def _combined_clicked(self, _r: int, col: int) -> None:
        """A combined cell: its column is picked; the preview, the rows picked (again,
        if it showed a trial since)."""
        self._comb_pick(col)
        self._show_comb_rows()

    def _show_comb_rows(self) -> None:
        """The combined rows picked: each one's average in the preview, the one clicked last
        bold."""
        t = self.combined
        rows = sorted({i.row() for i in t.selectionModel().selectedRows()})
        rows = [r for r in rows if r < len(self._comb_rows) and self._comb_rows[r][1]]
        if not rows:
            return
        cur = t.currentRow() if t.currentRow() in rows else rows[-1]
        order = [cur] + [r for r in rows if r != cur]
        self._follow_channel()
        sets = [(self._comb_rows[r][1], self._comb_rows[r][0]) for r in order]
        key = ("avg", tuple(tuple(s[0]) for s in sets), self.preview.stim_ch.currentText(),
               self.preview.resp_ch.currentText())
        if key == self._shown:                    # a click that picked the same rows: drawn already
            return
        self._shown = key
        title = sets[0][1] if len(sets) == 1 else (
            f"Averages of {len(sets)} rows · bold: {self._comb_short[cur]} · then "
            + ", ".join(self._comb_short[r] for r in order[1:]))
        self.preview.show_averages(sets, title)

    def _combined_mark(self, idx: int) -> str:
        """X or Y on a combined column whose column was clicked for Plot."""
        name = self._comb_name(idx)
        if not name or (idx - self._comb_lead) % 2:      # (a spread column: a Scatter of the groups shows it)
            return ""
        return "XY"[self.plot_xy.index(name)] if name in self.plot_xy else ""

    def _combine_keys(self, inc: P.Table, by: str) -> list:
        """Which group each row of inc counts in: its Trials list group's number (Series, then
        Stimulus), its Series, or the one group of every row."""
        if by == "group":
            return [self.src.group_number(r.trial) or "" for r in inc.rows]
        if by == "series":
            return [self.src.series(r.trial) for r in inc.rows]
        return ["all" for _ in inc.rows]

    def combine_spec(self) -> str:
        """The groups as the table shows them now, written down for a chart to keep ("": a row per
        trial). Each trial and its group: a chart plots the groups."""
        cb = self.pad.combine
        if cb["show"] == "trials" or cb["by"] not in P.GROUP_BY:
            return ""
        return json.dumps({"by": cb["by"], "center": cb["center"], "spread": cb["spread"]}, sort_keys=True)

    def combine_label(self, spec: str) -> str:
        """A combine_spec said in words: Each Stimulus in each Series · mean."""
        sp = json.loads(spec)
        by = sp.get("by")
        center = P.CENTERS.get(sp.get('center'), 'mean')
        said = P.GROUP_BY.get(by, by)
        return f"{said[:1].upper()}{said[1:]} · {center}"

    @staticmethod
    def _count_said(sizes: list[int]) -> str:
        """What the sentence's choices make, said after it: → 6 groups, 4–5 trials each."""
        if not sizes:
            return "→ no groups"
        lo, hi = min(sizes), max(sizes)
        each = f"{lo}" if lo == hi else f"{lo}–{hi}"
        trials = "trial" if hi == 1 else "trials"
        if len(sizes) == 1:
            return f"→ 1 group, {each} {trials}"
        return f"→ {len(sizes)} groups, {each} {trials} each"

    def combined_rows(self, spec: dict) -> list[tuple]:
        """The groups' rows for a chart that keeps its own grouping (by, center, spread), of the
        rows shown (ticked and filtered): (group, trials, {column: (center, spread, n)})."""
        by = spec.get("by")
        if by not in P.GROUP_BY:
            return []
        inc = self._included_table()
        return P.combine(inc, self._combine_keys(inc, by), spec.get("center", "mean"), spec.get("spread", "sd"))

    def _comb_name(self, col: int) -> str:
        """The DataPad column under a grouped column ("" for Trials, Series and Stimulus)."""
        k = col - self._comb_lead
        return self._comb_cols[k // 2] if 0 <= k and k // 2 < len(self._comb_cols) else ""

    def _comb_drops(self, col: int) -> bool:
        """Whether a grouped column has a ▾: once per DataPad column, on its center (not its spread)."""
        return bool(self._comb_name(col)) and not (col - self._comb_lead) % 2

    def _comb_edit(self, col: int) -> None:
        """A grouped column's ▾: the editor of the DataPad column under it."""
        name = self._comb_name(col)
        k = next((i for i, c in enumerate(self.pad.columns) if c.name == name), -1)
        if k >= 0:
            self.edit_column(k)

    def _comb_header_clicked(self, col: int) -> None:
        """A combined column's name: the fx bar tells it, and its column fills Plot's X, then Y."""
        name = self._comb_name(col)
        if name and not (col - self._comb_lead) % 2:      # (a spread column isn't plotted on its own)
            self._fill_xy(name)
        self._comb_pick(col)

    def _comb_pick(self, col: int) -> None:
        """A combined column clicked (its name or a cell): the column under it is the one picked."""
        if self.pad.combine["show"] == "trials":
            return
        self._comb_col = col
        name = self._comb_name(col)
        k = next((i for i, c in enumerate(self.pad.columns) if c.name == name), -1) if name else -1
        if k >= 0 and k != self.picked:
            self.picked = k
            self.header.viewport().update()
            self._show_fx()

    def _tint(self) -> None:
        tok = style.tokens(self.page._mode)
        col = QtGui.QColor(tok["focus"])
        col.setAlpha(20)
        cur = QtGui.QColor(tok["focus"])
        cur.setAlpha(45)
        self.table.blockSignals(True)
        for r in range(len(self.tab.rows)):
            for j in range(self.table.columnCount()):
                it = self.table.item(r, j)
                if it is None:
                    continue
                k = j - self.first_col
                on_col, on_row = k >= 0 and k == self.picked, r == self.cur_row or r in self.sel_rows
                it.setBackground(cur if on_col and on_row else col if (on_col or on_row) else QtGui.QBrush())
        self.table.blockSignals(False)

    def _mark_row(self) -> None:
        self._tint()
        if 0 <= self.cur_row < self.table.rowCount() and self.table.item(self.cur_row, 0) is not None:
            self.table.scrollToItem(self.table.item(self.cur_row, 0))

    def _cell_clicked(self, r: int, col: int) -> None:
        M = QtCore.Qt.KeyboardModifier
        mods = QtWidgets.QApplication.keyboardModifiers()
        self._row_clicked(r, col, bool(mods & M.ShiftModifier), bool(mods & M.ControlModifier))

    def _row_clicked(self, r: int, col: int, extend: bool = False, toggle: bool = False) -> None:
        if r >= len(self.tab.rows):                 # a summary row: its trials' average in the preview
            k = r - len(self.tab.rows)
            rows = getattr(self, "_sum_rows", [])
            if k < len(rows) and rows[k][1]:
                self.page.leave_average()
                self.cur_row = r
                self.sel_rows, self._anchor = set(), -1
                self._shown = None
                self._sel_draw_timer.stop()             # (a trial row's draw still waiting: this one wins)
                self.draw_preview()
            return
        if self.first_col <= col < self.first_col + len(self.pad.columns):
            self.picked = col - self.first_col
            self._comb_col = -1
            self._quick_on = False
            self.header.viewport().update()
            self._show_fx()
        self.select_rows(r, extend, toggle)

    def select_rows(self, r: int, extend: bool = False, toggle: bool = False) -> None:
        """Row r clicked: just it; with Shift (extend), the rows from the one clicked before to
        r; with ⌘ (toggle, Ctrl elsewhere), r added or taken out. The preview and the plots look
        at r's trial (the row clicked last); the Trials list highlights every selected row's
        trial, which the preview draws under it."""
        rows = self.tab.rows
        many_before = len(self.sel_rows) > 1
        if extend:
            a = next((k for k in (self._anchor, self.cur_row) if 0 <= k < len(rows)), r)
            span = set(range(min(a, r), max(a, r) + 1))
            self.sel_rows = self.sel_rows | span if toggle else span
        elif toggle:
            self._anchor = r
            if r in self.sel_rows and len(self.sel_rows) > 1:
                self.sel_rows.discard(r)                  # the row looked at stays, or the nearest left
                r = self.cur_row if self.cur_row in self.sel_rows else min(self.sel_rows, key=lambda k: abs(k - r))
            else:
                self.sel_rows.add(r)
        else:
            self.sel_rows, self._anchor = {r}, r
        self.cur_row = r
        self._many_before = getattr(self, "_many_before", False) or many_before
        self._tint()
        self._sel_draw_timer.start()                 # held Shift ↓: draw once the keys stop

    def _draw_selection(self) -> None:
        """The rows select_rows picked, drawn: the preview, and the Trials list's highlight."""
        rows, r = self.tab.rows, self.cur_row
        many_before, self._many_before = getattr(self, "_many_before", False), False
        if not 0 <= r < len(rows):
            return
        trial = rows[r].trial
        self.page.leave_average()
        if len(self.sel_rows) > 1 or many_before:
            self.page.highlight_trials(sorted({rows[k].trial for k in self.sel_rows if k < len(rows)}), trial)
        elif trial != self.page.index():
            self.page.current.setValue(trial + 1)    # draws the preview (current_changed)
        else:
            self.draw_preview()

    def _included_table(self) -> P.Table:
        return self.tab.without(self.excluded())

    # -- recipes ----------------------------------------------------------------------------
    PAD_CHARTS = ("Scatter", "Groups", "Bars", "Histogram")    # ("Bars": a recipe saved with the old chart)
    recipes_saved = 0                                          # recipes saved this run (the quest watches)

    def _fill_recipe_menu(self) -> None:
        m = self.recipe_menu
        m.clear()
        m.setToolTipsVisible(True)
        save = m.addAction("Save recipe…", self.save_recipe)
        save.setToolTip("Keep this DataPad's columns (their names and settings) and its charts as a recipe "
                        "of your own, to make again on any session's trials")
        save.setEnabled(bool(self.pad.columns))
        mine = self.my_recipes()
        use = m.addMenu("My recipes")            # (a submenu: a Mac menu shows no section titles)
        use.setToolTipsVisible(True)
        use.setEnabled(bool(mine))
        for name in sorted(mine, key=str.casefold):
            a = use.addAction(name, lambda n=name: self.use_my_recipe(n))
            a.setToolTip(f"Make the columns and charts of {name} here, measured on the trials open now")
        if mine:
            use.addSeparator()
            gone = use.addMenu("Delete a recipe")
            for name in sorted(mine, key=str.casefold):
                gone.addAction(name, lambda n=name: self.delete_my_recipe(n))
        m.addSeparator()
        m.addAction("Open recipe…", self.apply_recipe).setToolTip(
            "Make this DataPad's columns and charts from a recipe file, or from another session's .newt file "
            "(its recipe is saved with it), measured on the trials open now")
        exp = m.addAction("Export recipe…", self.export_recipe)
        exp.setToolTip("Write this DataPad's recipe to a file (.newtpad) to share: no trials, just the columns "
                       "and charts")
        exp.setEnabled(bool(self.pad.columns))
        for text, fn in ((None, None), ("Clear columns", self.clear_columns), (None, None),
                         ("Guide: Saving and sharing recipes",
                          lambda: self.page.main.open_guide("recipes.html#saving"))):
            m.addSeparator() if text is None else m.addAction(text, fn)

    # Your recipes: kept in Newt's settings by name, so any session can use them
    def my_recipes(self) -> dict:
        try:
            d = json.loads(self.page.main.settings.value("pad_recipes", "") or "{}")
        except (TypeError, ValueError):
            return {}
        return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}

    def _keep_recipes(self, d: dict) -> None:
        self.page.main.settings.setValue("pad_recipes", json.dumps(d))

    def save_recipe(self) -> None:
        if not self.pad.columns:
            return
        from .units import symbols
        mine = self.my_recipes()
        name, ok = QtWidgets.QInputDialog.getText(self, "Save recipe", "Name this recipe:")
        name = symbols(name.strip(), unit=True) if ok else ""
        if not name:
            return
        if name in mine and QtWidgets.QMessageBox.question(
                self, "Save recipe", f"Replace your recipe {name}?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        mine[name] = self.recipe_state()
        self._keep_recipes(mine)
        type(self).recipes_saved += 1

    def export_recipe(self) -> None:
        if not self.pad.columns:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export recipe", "recipe.newtpad",
                                                        "Newt recipe (*.newtpad)")
        if not path:
            return
        if not path.endswith(".newtpad"):
            path += ".newtpad"
        try:
            Path(path).write_text(json.dumps(self.recipe_state(), indent=1))
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "DataPad", f"Couldn't write {Path(path).name}: {e}")

    def use_my_recipe(self, name: str) -> None:
        state = self.my_recipes().get(name)
        if state is None:
            return
        if self.pad.columns and QtWidgets.QMessageBox.question(
                self, "DataPad", f"Replace this DataPad's columns with your recipe {name}?") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.apply_recipe_state(copy.deepcopy(state))

    def delete_my_recipe(self, name: str) -> None:
        if QtWidgets.QMessageBox.question(self, "DataPad", f"Delete your recipe {name}?") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        mine = self.my_recipes()
        mine.pop(name, None)
        self._keep_recipes(mine)

    def _pad_charts(self) -> list:
        """The DataPad's charts among those made."""
        chart_list = getattr(self.page, "chart_list", None)
        return [c for c in (chart_list.charts() if chart_list is not None else []) if c.kind in self.PAD_CHARTS]

    def recipe_state(self) -> dict:
        """The recipe: the columns, and the settings of the charts drawn from them. Not a chart's
        points typed in or left out: those belong to these trials."""
        st = self.pad.state()
        st.pop("manual", None)
        st["charts"] = [{"kind": c.kind, "name": c.name, "fields": s["fields"], "look": s["look"]}
                        for c, s in ((c, c.state()) for c in self._pad_charts())]
        return st

    def apply_recipe_state(self, state: dict) -> None:
        """Make the recipe here: its columns, then its charts (one already open with
        the same settings isn't opened twice), the first of them big in chart focus."""
        charts = state.get("charts") or []
        state = {k: v for k, v in state.items() if k != "charts"}
        try:
            self.pad.restore(state)
        finally:
            self.hold_code()                     # a recipe file's Python columns wait for a yes
        self.restored()
        self.columns_changed.emit()
        chart_list = getattr(self.page, "chart_list", None)
        if chart_list is None:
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
            taken = {c.name for c in chart_list.charts()}
            new = chart_list.add(ch["kind"])
            if new is None:
                continue
            name = ch.get("name") if ch.get("name") and ch.get("name") not in taken else new.name
            new.restore({"name": name, "fields": fields, "look": ch.get("look") or {}})
            have.append((ch["kind"], fields))
            first = first or new
        if first is not None:
            self.page.single_plot.focus(first)

    def undo_state(self) -> dict:
        """The columns and the rows as set, for Undo. A column's automatic title is left out: it
        follows what the column measures, filled in when the table is worked out."""
        st = self.pad.state()
        st["columns"] = [{**c, "title": ""} if c.get("title_auto") else c for c in st["columns"]]
        return st

    def undo_put(self, st: dict) -> None:
        """The columns and the rows as `st` (an undo_state) has them. Values already worked out
        are kept: each knows the settings it came from, so only changed columns are measured again."""
        keep = dict(self.pad._cache)
        self.pad.restore(copy.deepcopy(st))
        self.pad._cache.update(keep)
        self.picked = min(self.picked, len(self.pad.columns) - 1)
        self.column_edited()
        if not self.isVisible():
            self.fresh()

    def apply_recipe(self) -> None:
        """A recipe from a file: an exported .newtpad, or the DataPad saved in a session's .newt."""
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open a recipe", "",
                                                        "Recipes and sessions (*.newtpad *.newt *.argus);;"
                                                        "Newt recipe (*.newtpad);;Newt session (*.newt *.argus)")
        if not path:
            return
        try:
            state = recipe_of(path)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
            QtWidgets.QMessageBox.warning(self, "DataPad", f"Couldn't read a recipe from {Path(path).name}: {e}")
            return
        if not isinstance(state, dict):
            QtWidgets.QMessageBox.warning(self, "DataPad", "That file isn't a DataPad recipe.")
            return
        if self.pad.columns and QtWidgets.QMessageBox.question(
                self, "DataPad", f"Replace this DataPad's columns with the recipe {Path(path).stem}?") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.apply_recipe_state(state)

    def _out_rows(self) -> list[list[str]]:
        """What Copy and Export give: the combined view while it shows, else the table. Numbers
        in full (P.full), not to the figures shown."""
        t = self.combined
        if self.tables.currentWidget() is t:
            def cell(r: int, c: int) -> str:
                it = t.item(r, c)
                v = it.data(QtCore.Qt.ItemDataRole.UserRole) if it is not None else None
                return P.full(v) if v is not None else it.text() if it is not None else ""
            return [self._comb_plain] + [[cell(r, c) for c in range(t.columnCount())] for r in range(t.rowCount())]
        return P.to_csv(self.tab, self.pad.columns, self.src)

    def copy_table(self) -> None:
        rows = self._out_rows()
        QtWidgets.QApplication.clipboard().setText("\n".join("\t".join(r) for r in rows))

    def export_csv(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export the table", "datapad.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", newline="") as f:
                csv.writer(f).writerows(self._out_rows())

    # -- plotting ---------------------------------------------------------------------------
    def _series_colors(self, names: list[str]) -> dict[str, str]:
        """Each series' (or a column's word's) color, as the Colors tab colors groups: its own
        color if one was given that name, else along the Groups setting, else the palette."""
        from . import colors as C
        looks = getattr(self.page, "_looks", None)
        if not looks:
            return {n: PS.SERIES[i % len(PS.SERIES)] for i, n in enumerate(names)}
        series = set(self.page.series_order()) if hasattr(self.page, "series_order") else set()
        return {n: self.page.series_color(n) if n in series else C.group_map_color(i, names, looks)
                for i, n in enumerate(names)}

    def snapshot(self, cols: list[str], spec: str = "") -> dict:
        """The numbers a figure plots: these columns of the ticked rows, their groups and the
        groups' colors and opacity. spec (a combine_spec): the rows grouped as the table groups
        them, by Series or all in one, not by Stimulus within each Series (the Trials list's groups)."""
        tab = self._included_table()
        by = json.loads(spec).get("by") if spec else None
        if by in ("series", P.ALL_ROWS, "key"):
            words = self._key_values(tab, json.loads(spec).get("key", "")) if by == "key" else None
            keys = ([P.ALL_ROWS_NAME] * len(tab.rows) if by == P.ALL_ROWS or (by == "key" and not isinstance(words, list))
                    else [str(w) for w in words] if by == "key"       # a column's words: Series, Stimulus or typed
                    else [self.src.series(r.trial) for r in tab.rows])
            groups, colors = keys, self._series_colors(list(dict.fromkeys(keys)))
        else:
            groups = [self.src.group(r.trial)[0] for r in tab.rows]
            names = [n for n, _ in self.src.groups()]
            at = {n: g for g, (n, _) in enumerate(self.page.shown)}     # the Trials list's own groups, its colors
            colors = ({n: self.page.group_color(at[n]) for n in names} if all(n in at for n in names)
                      else {n: PS.SERIES[g % len(PS.SERIES)] for g, n in enumerate(names)})
            # (Color by Series in the Colors tab: page.group_color gives each group its series' color)
        out = {"rows": [r.trial + 1 for r in tab.rows], "groups": groups, "colors": colors,
               "alpha": self.page.trial_opacity() or 1.0,       # the Groups' Opacity (Auto: solid)
               "cols": {c: [float(v) for v in tab.column(c)] for c in cols if c in tab.values},
               "units": {c: tab.units.get(c, "") for c in cols}, "words": {}}
        for c in cols:                                # Trial, Series, Stimulus: places, and the names
            if c in PS.INFO_KEYS:                     # (Series, Stimulus) in the Trials list's order
                out["cols"][c] = [float(v) for v in self._sort_values(tab, c)]
                if c != PS.TRIAL_KEY:
                    out["words"][c] = [str(w) for w in self._key_values(tab, c)]
        return out

    def plot_dialog(self) -> None:
        names = [c.name for c in self.pad.columns if c.name not in self.tab.text]
        if not names:
            QtWidgets.QMessageBox.information(self, "Plot", "Nothing to plot yet. Add a column of numbers "
                                              "first: + Column, then Measure.")
            return
        t = style.tokens(getattr(self, "_mode", style.LIGHT))
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Plot")
        v = QtWidgets.QVBoxLayout(dlg)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(12)
        # the kind, as a tile with its picture; then, for Groups, how to show them (nothing chosen for you)
        kind = PK.Tiles([PK.KindTile("xy", "Scatter", "Y against X", t),
                         PK.KindTile("bar", "Groups", "do conditions differ?", t),
                         PK.KindTile("hist", "Histogram", "how values spread", t)])
        v.addWidget(kind)
        show = PK.Tiles([PK.ShowTile(k, n, t) for k, n in PS.SHOWS.items()])
        v.addWidget(show)
        f = style.settings_form()
        v.addLayout(f)
        x = QtWidgets.QComboBox()
        x.addItem("Row order", "")
        names = list(PS.INFO_KEYS) + names          # each row's Trial, Series, Stimulus, then the columns
        for n in names:
            x.addItem(PS.INFO_KEYS.get(n) or self._shown_name(n), n)
        x.setPlaceholderText("Choose…")
        x.setCurrentIndex(-1)
        ys = PK.Chips([(n, PS.INFO_KEYS.get(n) or self._shown_name(n)) for n in names], t)
        px, py = self._plot_names()                 # ...by clicking columns' names: X, then Y
        if px:
            x.setCurrentIndex(x.findData(px))
        if py:
            ys.tick(py)
        if px and py:
            kind.set_current("xy")
        hist_y = QtWidgets.QComboBox()              # a histogram's Y: what each bar's height is
        hist_y.addItem("Count (rows in each bin)", "count")
        hist_y.addItem("Percent (of the rows)", "percent")
        hist_y.addItem("Probability (share of the rows, 0 to 1)", "fraction")
        hist_y.setPlaceholderText("Choose…")
        hist_y.setCurrentIndex(-1)
        f.addRow("X", x)
        f.addRow("Y", ys)
        f.addRow("Y", hist_y)
        # a chart plots the rows as the table groups them: Combine by's groups (made there, not here)
        spec = self.combine_spec()
        if spec:
            spread = P.SPREADS.get(json.loads(spec)["spread"], "SD")
            said = QtWidgets.QLabel(f"The table shows groups: {self.combine_label(spec)} ± {spread}. A Scatter "
                                    "plots a point for each, a Groups chart a bar, box or violin for each. For a "
                                    "point per trial, set Rows to each trial first.")
            said.setWordWrap(True)
            v.addWidget(said)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        ok = bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        ok.setText("Plot")
        ok.setStyleSheet(f"QPushButton {{ background: {PK.TEAL}; color: #ffffff; border: 0; border-radius: 6px;"
                         f" padding: 5px 16px; }} QPushButton:disabled {{ background: {t['disabled']};"
                         f" color: {t['disabled_ink']}; }}")
        todo = QtWidgets.QLabel()                   # what is still to choose (never what to choose)
        todo.setObjectName("fxError")

        def ready(*_) -> None:
            """Open only once the kind, the Y columns and (for Y against X) the X are chosen."""
            k = kind.current()
            hist = k == "hist"                       # a histogram counts X's values: its Y is how
            show.setVisible(k == "bar")              # many fall in each bin (count, percent, probability)
            f.setRowVisible(x, k != "bar")
            f.setRowVisible(ys, not hist)
            f.setRowVisible(hist_y, hist)
            left = (["Kind"] if k is None else []) \
                + (["Show as"] if k == "bar" and show.current() is None else []) \
                + (["X"] if k not in ("bar", None) and x.currentIndex() < 0 else []) \
                + (["X (a column: a histogram can't count the row order)"]
                   if hist and x.currentIndex() >= 0 and not x.currentData() else []) \
                + ([] if ys.ticked() or hist else ["Y (one or more)"]) \
                + (["Y"] if hist and hist_y.currentIndex() < 0 else [])
            todo.setText("Still to choose: " + ", ".join(left) if left else "")
            ok.setEnabled(not left)
            dlg.adjustSize()

        kind.changed.connect(ready)
        show.changed.connect(ready)
        x.currentIndexChanged.connect(ready)
        ys.changed.connect(ready)
        hist_y.currentIndexChanged.connect(ready)
        ready()
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(todo)
        v.addWidget(bb)
        if not dlg.exec():
            return
        if kind.current() == "hist":
            self._open_chart("Histogram", x.currentData(), hist_y.currentData())   # bins: Auto, then its settings
            return
        picked = ys.ticked()
        if not picked:
            return
        if kind.current() == "bar":
            self._open_chart("Groups", picked, show.current() or "", spec)
        else:
            self._open_chart("Scatter", x.currentData(), picked, spec)


_rename = P.rename_in
