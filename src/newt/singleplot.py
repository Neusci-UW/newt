"""Single Plot: one chart, big, with its settings beside it.

Quick charts ▾ opens a new quick chart here; Active charts ▾ opens one already made. On the
right: what the chart shows (Chart), its look (Figure: labels, where the axes start and end,
log scales, text, line and point sizes, the legend, the box, grid lines) and a fitted curve
(Fit). Labels are written plainly; I_B comes out with a true subscript.

Above the chart, its tools say what a plain drag on it does: Select (move the legend or the
fit's numbers; a click on a title, label or legend entry types over it), Pan (move the data)
or Zoom box; Reset view goes back to the whole of the data.

Send to Canvas puts the chart on the Figure Canvas as a figure, to lay out with others (a stacked
chart has a Send button for each of its plots). A figure there is changed here: double-click it
(or Open its chart) and its chart opens here; Send to Canvas puts it back in its place.
"""
from __future__ import annotations

import json
import re

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import chartstyle as CS
from . import figspec as F
from . import fitting as FIT
from .helpview import guide_label
from . import panelkit as PK
from .viewkit import scroll_column
from .unitbox import symbol_field
from .owned import own

# the Marker row's shapes as a DataPad chart's legend marks (padplot.js MARKS)
PAD_MARKS = {"circle": "o", "square": "s", "triangle": "t1", "diamond": "d"}


def _opt_float(text: str):
    try:
        return float(text)
    except ValueError:
        return None


class _SeriesRow(QtWidgets.QFrame):
    changed = QtCore.Signal()
    remove = QtCore.Signal(object)

    def __init__(self, s: dict, names: list[str]):
        super().__init__()
        self.s = s
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        f = QtWidgets.QFormLayout(self)
        f.setContentsMargins(6, 4, 6, 4)
        self.y = QtWidgets.QComboBox()
        self.x = QtWidgets.QComboBox()
        self.x.addItem("Trial order", "")
        for n in names:
            self.y.addItem(n, n)
            self.x.addItem(n, n)
        self.y.setCurrentIndex(max(0, self.y.findData(s.get("y"))))
        self.x.setCurrentIndex(max(0, self.x.findData(s.get("x", ""))))
        self.style = QtWidgets.QComboBox()
        for k, lab in F.STYLES.items():
            self.style.addItem(lab, k)
        self.style.setCurrentIndex(max(0, self.style.findData(s.get("style"))))
        self.avg = QtWidgets.QComboBox()
        for k, lab in F.AVERAGES.items():
            self.avg.addItem(lab, k)
        self.avg.setCurrentIndex(max(0, self.avg.findData(s.get("average", ""))))
        self.avg.setToolTip("Every trial its own point, or the trials with the same x averaged (an I–V curve "
                            "from repeated steps), with error bars")
        self.groups = QtWidgets.QCheckBox("Split into groups")
        self.groups.setChecked(bool(s.get("by_group", True)))
        self.label = QtWidgets.QLineEdit(s.get("label", ""))
        self.label.setPlaceholderText("legend: automatic")
        self.color = QtWidgets.QPushButton()
        self.color.setToolTip("The series' color; blank uses the groups' colors")
        self._show_color()
        rm = QtWidgets.QToolButton(text="✕")
        rm.setToolTip("Take this series off")
        rm.clicked.connect(lambda: self.remove.emit(self))
        head = QtWidgets.QHBoxLayout()
        head.addWidget(self.y, 1)
        head.addWidget(rm)
        f.addRow("Y", head)
        f.addRow("X", self.x)
        f.addRow("Plot as", self.style)
        f.addRow("Trials", self.avg)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.groups)
        row.addWidget(self.color)
        f.addRow("", row)
        f.addRow("Legend", self.label)
        for w in (self.y, self.x, self.style, self.avg):
            w.currentIndexChanged.connect(self._edited)
        self.groups.toggled.connect(self._edited)
        self.label.editingFinished.connect(self._edited)
        self.color.clicked.connect(self._pick_color)

    def _show_color(self) -> None:
        c = self.s.get("color")
        self.color.setText("Color" if not c else "")
        self.color.setStyleSheet(f"background:{c}" if c else "")

    def _pick_color(self) -> None:
        m = QtWidgets.QMenu(self)
        m.setToolTipsVisible(True)
        m.addAction("Default color", lambda: self._set_color("")).setToolTip("Each group in its own color")
        for c in F.PALETTE:
            m.addAction(QtGui.QIcon(_swatch(c)), c, lambda c=c: self._set_color(c))
        m.addAction("Other color…", self._other_color)
        m.exec(QtGui.QCursor.pos())

    def _set_color(self, c: str) -> None:
        self.s["color"] = c
        self._show_color()
        self.changed.emit()

    def _other_color(self) -> None:
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.s.get("color") or "#1f5fbf"), self)
        if c.isValid():
            self._set_color(c.name())

    def _edited(self, *_):
        self.s.update(y=self.y.currentData(), x=self.x.currentData(), style=self.style.currentData(),
                      average=self.avg.currentData(), by_group=self.groups.isChecked(), label=self.label.text())
        self.changed.emit()


def _remove_fit_text(chart) -> None:
    t = getattr(chart, "_sp_fit_text", None)
    if t is not None:
        try:
            vb = t.parentItem()
            if vb is not None and hasattr(vb, "sigResized"):
                vb.sigResized.disconnect(t._place)
            if t.scene() is not None:
                t.scene().removeItem(t)
        except (RuntimeError, TypeError):
            pass
        chart._sp_fit_text = None


def _put_fit_text(chart, vb, html: str, color: str, where: str, mode: str, pos=None) -> None:
    """The fit's text (Fit tab: Write) in a corner of the live chart's plot, staying there as
    you zoom and pan."""
    from . import style as st, theme
    back = QtGui.QColor(theme.THEMES[theme.DARK if mode == st.DARK else theme.LIGHT].background)
    back.setAlpha(215)                            # the plot's own background, so it reads in either theme
    pos = list(pos or []) if where == "custom" else []
    right, bottom = ("r" in where, "b" in where) if len(pos) != 2 else (False, False)
    t = pg.TextItem(html=f"<span style='color:{color}'>{html}</span>", anchor=(1 if right else 0, 1 if bottom else 0),
                    fill=pg.mkBrush(back))
    t.setParentItem(vb)
    t.setZValue(40)

    def place(*_):
        r = vb.boundingRect()
        if len(pos) == 2:                         # dragged: its top left, as shares of the plot
            t.setPos(r.left() + pos[0] * r.width(), r.top() + pos[1] * r.height())
            return
        t.setPos(r.right() - 6 if right else r.left() + 6, r.bottom() - 6 if bottom else r.top() + 6)
    t._place = place
    vb.sigResized.connect(place)
    place()
    chart._sp_fit_text = t


def _swatch(c: str) -> QtGui.QPixmap:
    p = QtGui.QPixmap(12, 12)
    p.fill(QtGui.QColor(c))
    return p


class SinglePlotPage(QtWidgets.QWidget):
    """A chart, big, and its settings beside it (or, for the Figure Canvas, the settings alone)."""

    _copied_look: dict | None = None             # Copy look's, for Paste look here or beside the Canvas

    def __init__(self, page):
        super().__init__()
        self.page = page                         # the Analysis page: its DataPad is the data
        self.spec: dict | None = None
        self.data: dict = {}
        self._replacing: list = []               # Canvas figures the live chart was opened from: sent again, replaced
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        self.focus_chart = None                  # a chart from the list, open here
        self.mode = QtWidgets.QStackedWidget()
        lay.addWidget(self.mode, 1)
        fig_page = QtWidgets.QWidget()
        fig_lay = QtWidgets.QHBoxLayout(fig_page)
        fig_lay.setContentsMargins(0, 0, 0, 0)
        self.mode.addWidget(fig_page)
        focus_page = QtWidgets.QWidget()
        fl = QtWidgets.QHBoxLayout(focus_page)
        fl.setContentsMargins(0, 0, 0, 0)
        fcol = QtWidgets.QVBoxLayout()
        fbar = QtWidgets.QHBoxLayout()
        self.focus_title = QtWidgets.QLabel()
        self.focus_title.setMinimumWidth(0)          # long names shrink, never widen the window
        self.focus_title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        fbar.addWidget(self._quick_button())
        fbar.addWidget(self._active_button())
        self.btn_clear = QtWidgets.QPushButton("Clear charts")
        self.btn_clear.setToolTip("Close every chart you've made (it asks first). The trials and the DataPad stay")
        self.btn_clear.clicked.connect(self._clear_charts)
        fbar.addWidget(self.btn_clear)
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_refresh.setToolTip("Draw this chart again from the trials and groups as they are now")
        self.btn_refresh.clicked.connect(self._refresh)
        fbar.addWidget(self.btn_refresh)
        self._fbar = fbar
        fbar.addWidget(self.focus_title, 1)
        fcol.addLayout(fbar)
        self.focus_holder = QtWidgets.QVBoxLayout()
        self.tool = "select"                      # what a plain drag on the chart does (TOOLS)
        self.tool_bar = self._tool_bar()
        self.focus_holder.addWidget(self.tool_bar)
        self.chart_box = _AspectBox()                 # the chart, at the shape you chose
        self._preview_sizer = _Resized(self._preview_resized)   # resized: its print preview scaled again
        own(self, self._preview_sizer)
        self.focus_holder.addWidget(self.chart_box, 1)
        fcol.addLayout(self.focus_holder, 1)
        fl.addLayout(fcol, 1)
        self.focus_side = QtWidgets.QVBoxLayout()
        fl.addLayout(self.focus_side)
        self.mode.addWidget(focus_page)
        # Send to Canvas: one button for each of the chart's stacked plots (each channel, its dV/dt…)
        self._canvas_btns = QtWidgets.QHBoxLayout()
        self._canvas_btns.setSpacing(4)
        self._canvas_names: list[str] = []
        fbar.addLayout(self._canvas_btns)
        left = QtWidgets.QVBoxLayout()
        bar = QtWidgets.QHBoxLayout()
        bar.addWidget(self._quick_button())
        bar.addWidget(self._active_button())
        clear = QtWidgets.QPushButton("Clear charts")     # here too: charts can be open with none shown
        clear.setToolTip(self.btn_clear.toolTip())
        clear.clicked.connect(self._clear_charts)
        bar.addWidget(clear)
        bar.addStretch(1)
        left.addLayout(bar)
        self._canvas_soon = QtCore.QTimer(self, singleShot=True, interval=300)   # a live edit: the Canvas figures
        self._canvas_soon.timeout.connect(self._canvas_follow)                    # opened from it, if it's in sight
        # The live chart's lines are read off it (figspec.from_chart) only when it has drawn again or
        # its view moved, and once however many times it says so in a row: reading 250 trials takes a moment
        self._live_stale = True
        self._live_soon = QtCore.QTimer(self, singleShot=True, interval=0)
        self._live_soon.timeout.connect(self._apply_live)
        # each zoom, pan and resize of the chart's view is a step of Analysis's undo (on_view_step)
        self._view_now, self._undoing = None, False
        self.on_view_step = None                     # f(before, after): (chart id, view) each
        self.chart_box.on_scale = self._view_changed
        self.chart_box.on_close = self._close_chart
        self._ranges_soon = QtCore.QTimer(self, singleShot=True, interval=200)    # the Figure tab's ranges, after a drag
        self._ranges_soon.timeout.connect(lambda: self.focus_chart is not None and self.show_spec(
            self._live_spec(self.focus_chart), live=True))
        self.empty = QtWidgets.QLabel("No chart yet. Pick one from Quick charts above or open an active chart.")
        self.empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.empty, 1)
        fig_lay.addLayout(left, 1)

        # -- beside the chart: tabs of cards (panelkit), each section folding. Data: what's plotted, its
        # labels and ranges (a live chart's own settings below them, put there by focus); Style: how it
        # looks; Colors (the page adds it); Fit
        self._cards: dict[str, PK.Card] = {}
        self._na: set[str] = set()                         # cards this figure has no use for (hidden)

        def card(title: str, lay, open_: bool = True) -> QtWidgets.QFormLayout:
            c = PK.Card(title, open_)
            lay.addWidget(c)
            self._cards[title] = c
            if title in SECTION_KEYS:
                c.on_reset = lambda t=title: self._reset_section(t)
            return c.form

        self.data_page = QtWidgets.QWidget(objectName="psPage")
        dl = self._data_lay = QtWidgets.QVBoxLayout(self.data_page)
        dl.setContentsMargins(10, 8, 10, 10)
        dl.setSpacing(8)
        self.data_cards = QtWidgets.QWidget()
        dc = QtWidgets.QVBoxLayout(self.data_cards)
        dc.setContentsMargins(0, 0, 0, 0)
        dc.setSpacing(8)
        f = card("Plotted", dc)
        self.kind = PK.Segmented([("Y against X", "xy"), ("Bars by group", "bar")],
                                 "Points or lines of Y against X, or a bar for each group")
        f.addRow(self.kind)
        self.series_box = QtWidgets.QVBoxLayout()
        f.addRow(self.series_box)
        self.btn_add = QtWidgets.QPushButton("+ Series")
        f.addRow(self.btn_add)
        self.from_chart = QtWidgets.QLabel(objectName="psCaption")
        self.from_chart.setWordWrap(True)
        f.addRow(self.from_chart)
        f = card("Labels", dc)
        self.t_title = symbol_field(QtWidgets.QLineEdit())     # Ohm as Ω, u prefix as µ, tau as τ
        self.t_x = symbol_field(QtWidgets.QLineEdit())
        self.t_y = symbol_field(QtWidgets.QLineEdit())
        for w, tip in ((self.t_x, "x axis label; blank: the column's name and unit"),
                       (self.t_y, "y axis label; blank: the column's name and unit"),
                       (self.t_title, "Above the plot; blank: the name it is given")):
            w.setPlaceholderText("automatic")
            w.setToolTip(tip + ". I_B gives I with a subscript B")
        f.addRow("Title", self.t_title)
        f.addRow("X label", self.t_x)
        f.addRow("Y label", self.t_y)
        f = self._axis_form = card("Ranges", dc)
        self.x0, self.x1, self.y0, self.y1 = (QtWidgets.QLineEdit() for _ in range(4))
        for w in (self.x0, self.x1, self.y0, self.y1):
            w.setPlaceholderText("auto")
        for w, end in ((self.x0, "x axis starts"), (self.x1, "x axis ends"),
                       (self.y0, "y axis starts"), (self.y1, "y axis ends")):
            w.setToolTip(f"Where the {end}; blank: set from the data")
        self.xlog = QtWidgets.QCheckBox("log")
        self.ylog = QtWidgets.QCheckBox("log")
        for w in (self.xlog, self.ylog):
            w.setToolTip("A logarithmic scale (base 10)")
        self._xrange_row = _row(self.x0, QtWidgets.QLabel("to"), self.x1, self.xlog)
        f.addRow("X", self._xrange_row)
        f.addRow("Y", _row(self.y0, QtWidgets.QLabel("to"), self.y1, self.ylog))
        self.smooth_method = QtWidgets.QComboBox()
        for label, key in F.SMOOTH_METHODS:
            self.smooth_method.addItem(label, key)
        self.smooth_method.setToolTip("Moving average: each point the mean of its neighbours. Gaussian: the same, "
                                      "nearer neighbours counting more. Median: their middle value, which "
                                      "ignores lone spikes")
        self.smooth = QtWidgets.QDoubleSpinBox(minimum=0, maximum=201, singleStep=2, decimals=0)
        self.smooth.setSpecialValueText("Off")
        self.smooth.setToolTip("How far to smooth the lines: this many points in all, or this long "
                               "(points on their own stay put). Off: as measured")
        self.smooth_unit = QtWidgets.QComboBox()
        self.smooth_unit.addItem("points", "points")
        self.smooth_unit.addItem("ms", "ms")
        self.smooth_unit.setToolTip("Count the window in points, or as a time (from the x axis's spacing)")
        self.smooth_unit.currentIndexChanged.connect(self._smooth_unit_changed)
        sc = card("Smoothing", dc)
        sc.addRow("Method", self.smooth_method)
        sc.addRow("Window", _row(self.smooth, self.smooth_unit))
        dl.addWidget(self.data_cards)
        dl.addStretch(1)                                    # (a live chart's settings go in above it)

        self.side = QtWidgets.QWidget(objectName="psPage")
        sl = QtWidgets.QVBoxLayout(self.side)
        sl.setContentsMargins(10, 8, 10, 12)
        sl.setSpacing(8)
        self.find = QtWidgets.QLineEdit(objectName="psFind")
        self.find.setPlaceholderText("Find a setting (tick, legend, width…)")
        self.find.setClearButtonEnabled(True)
        self.find.setToolTip("Show only the sections that mention this")
        self.find.textChanged.connect(self._find_setting)
        sl.addWidget(self.find)
        # your own styles: saved from a figure, put on another in one pick (kept with Newt's settings);
        # saving, copying, pasting and deleting under ⋯
        pre = QtWidgets.QHBoxLayout()
        pre.setSpacing(4)
        pre.setContentsMargins(0, 0, 0, 0)
        self.preset_box = QtWidgets.QWidget()             # (the quest points at it)
        self.preset_box.setLayout(pre)
        self.my_styles = QtWidgets.QComboBox()
        self.my_styles.setToolTip("Your saved styles: pick one to give this figure its text, lines, markers, "
                                  "ticks and size, all at once")
        self.my_styles.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.btn_style_menu = QtWidgets.QToolButton(text="⋯")
        self.btn_style_menu.setToolTip("Save this figure's style under a name, copy it, paste one copied, or "
                                       "delete the style picked")
        self.btn_style_menu.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(self.btn_style_menu)
        self.btn_save_style = menu.addAction("Save style…")
        self.btn_save_style.setToolTip("Keep this figure's style and size under a name of yours, to use on "
                                       "other figures")
        self.btn_copy_look = menu.addAction("Copy style")
        self.btn_copy_look.setToolTip("Keep this figure's style (not its size) to paste on another")
        self.btn_paste_look = menu.addAction("Paste style")
        self.btn_paste_look.setToolTip("Give this figure the style you copied; its size stays")
        self.btn_paste_look.setEnabled(self._copied_look is not None)
        menu.addSeparator()
        self.btn_del_style = menu.addAction("Delete the style picked")
        menu.setToolTipsVisible(True)
        self.btn_style_menu.setMenu(menu)
        pre.addWidget(self.my_styles, 1)
        pre.addWidget(self.btn_style_menu)
        sl.addWidget(self.preset_box)
        self._fill_styles()
        self.my_styles.activated.connect(self._use_style)
        self.btn_save_style.triggered.connect(lambda *_: self._save_style())
        self.btn_del_style.triggered.connect(lambda *_: self._delete_style())
        self.btn_copy_look.triggered.connect(lambda *_: self._copy_look())
        self.btn_paste_look.triggered.connect(lambda *_: self._copied_look and self._apply_look(self._copied_look))

        def spin(lo, hi, step, decimals=1, unit=" pt", auto=False, tip=""):
            w = QtWidgets.QDoubleSpinBox(decimals=decimals, minimum=lo, maximum=hi, singleStep=step, suffix=unit)
            if auto:
                w.setSpecialValueText("Auto")
            w.setToolTip(tip)
            return w

        def combo(items, tip=""):
            w = QtWidgets.QComboBox()
            for label, key in items:
                w.addItem(label, key)
            w.setToolTip(tip)
            return w
        self.family = combo([(f, f) for f in F.FAMILIES], "The figure's typeface (every axis label, tick label and title)")
        self.font = spin(5, 96, 0.5, tip="The axis labels' size (and, on Auto, the others follow it)")
        self.font_ticks = spin(0, 96, 0.5, auto=True, tip="The tick labels (the numbers along the axes); Auto: a little smaller "
                                                          "than the labels")
        self.font_title = spin(0, 120, 0.5, auto=True, tip="The title; Auto: a little bigger than the labels")
        self.font_legend = spin(0, 72, 0.5, auto=True, tip="The legend; Auto: a little smaller than the labels")
        self.bold = PK.Segmented([("None", "none"), ("Title", "title"), ("All", "labels")],
                                 "What's bold: nothing, the title, or the labels and the title")
        self.lw = spin(0.1, 24, 0.1, decimals=2, tip="How thick the lines print (on the Canvas: a plain line's "
                                                     "width; lines drawn thicker keep their ratio to it)")
        self.axw = spin(0.1, 6, 0.05, decimals=2, tip="How thick the axis lines and tick marks print")
        self.ms = spin(0.5, 60, 0.5, tip="The markers' size (their diameter)")
        self.marker = PK.Segmented([("●", "circle"), ("○", "open"), ("■", "square"), ("▲", "triangle"),
                                    ("◆", "diamond"), ("–", "none")], "The markers' shape")
        for i, name in enumerate(("Filled circle", "Open circle", "Square", "Triangle", "Diamond", "No markers")):
            self.marker.setItemToolTip(i, name)
        self.fill = PK.Segmented([(lab, k) for k, lab in F.FILLS.items()],
                                 "The inside of every marker: as drawn, lighter, or hollow")
        self.edge = PK.Segmented([(lab, k) for k, lab in F.EDGES.items()],
                                 "An outline round every marker: none, in its own color, or black")
        self.edge_w = spin(0.1, 6, 0.05, decimals=2, tip="How thick the markers' outlines print")
        self.shape_fill = PK.Segmented([(lab, k) for k, lab in F.FILLS.items()],
                                       "The inside of every bar, violin and histogram bin: solid, lighter, or "
                                       "hollow (bands and boxes stay see-through: Light makes them lighter still)")
        self.shape_edge = PK.Segmented([(lab, k) for k, lab in F.EDGES.items()],
                                       "An outline round every bar, band, box, violin and histogram bin: none, in "
                                       "its own color, or black")
        self.shape_edge_w = spin(0.1, 6, 0.05, decimals=2, tip="How thick the bars' and shapes' outlines print")
        self.join_pts = PK.Segmented([("Off", "off"), ("Joined", "on")],
                                     "A line through each column's points, left to right")
        self.cap = spin(0, 20, 0.5, auto=True, tip="How wide the ends of the error bars are; Auto: from the "
                                                   "points' size")
        self.err_style = PK.Segmented([("Bars", "bars"), ("Band", "band"), ("None", "none")],
                                      "How the spread (± SEM or ± SD, set for each series) is drawn")
        self.box = PK.Segmented([("Open", "open"), ("Closed", "closed"), ("None", "none")],
                                "The lines around the plot. Open: no top or right line; None: the ticks only")
        self.ticks = PK.Segmented([("Out", "out"), ("In", "in"), ("Both", "inout")],
                                  "Which way the tick marks point from the axis")
        self.tick_len = spin(0, 40, 0.5, tip="How long the tick marks are (0: none)")
        self.tick_pad = spin(0, 40, 0.5, tip="The gap between the end of each tick mark and its number")
        self.tick_pad.setValue(3.5)
        self.nticks = QtWidgets.QSpinBox(minimum=0, maximum=12)
        self.nticks.setSpecialValueText("Auto")
        self.nticks.setToolTip("About how many ticks, with their labels, along each axis; Auto: as many as fit")
        self.xrot = PK.Segmented([("0°", 0), ("30°", 30), ("45°", 45), ("90°", 90)],
                                 "How far the x axis's tick labels are turned, for long names that run into each other")
        self.grid = PK.Segmented([("None", "none"), ("Horizontal", "y"), ("Both", "xy")], "Grid lines")
        self.zero = QtWidgets.QCheckBox("Zero lines (x = 0 and y = 0)")
        self.zero.setToolTip("A line across the chart at y = 0 and one up it at x = 0")
        self.points = QtWidgets.QCheckBox("Show individual data points")
        self.points.setToolTip("Each trial's value as a marker over its group's bar")
        self.palette = combo([("Group colors", ""), ("Colorblind-safe", "safe"), ("Grayscale", "gray"),
                              ("Viridis", "viridis"), ("Bold", "bold")],
                             "The series' colors, unless you gave one its own (Series, in Data)")
        self.legend = combo([(F.LEGEND_NAMES[k], k) for k in F.LEGENDS],
                            "Where the legend sits. Automatic: clear of the data; Custom: where you dragged it")
        self.legend_frame = QtWidgets.QCheckBox("Frame")
        self.legend_frame.setToolTip("A box around the legend")
        self.legend_ms = spin(0, 60, 0.5, auto=True, tip="The legend's markers (their diameter); Auto: the same "
                                                         "size as the plot's markers, following Marker size")
        # the color bar: a bar of the groups' colors as a key (F.COLORBARS), and the colors themselves,
        # which are the session's Groups setting (the Trials pane's: one record, changed from either)
        self.cbar = combo([(lab, k) for k, lab in F.COLORBARS.items()],
                          "A bar of the groups' colors, first group to last, as a key: beside the plot or "
                          "inside it. For many groups, where a legend would cover the plot")
        self.cbar_labels = combo([(lab, k) for k, lab in F.COLORBAR_LABELS.items()],
                                 "Automatic: the groups' names, without the words they share (6 V, 5 V, …), as "
                                 "many as fit; First and last: only the ends; Custom: what you type below")
        self.cbar_text = symbol_field(QtWidgets.QLineEdit())
        self.cbar_text.setPlaceholderText("0.1 V, 1 V, 6 V")
        self.cbar_text.setToolTip("Your own labels, commas between: as many as there are groups for one each, "
                                  "else spread evenly from the first group to the last (two: the ends)")
        self.cbar_title = symbol_field(QtWidgets.QLineEdit())
        self.cbar_title.setPlaceholderText("none")
        self.cbar_title.setToolTip("Above the color bar, e.g. Pulse amplitude; blank: none")
        self.fit = QtWidgets.QComboBox()
        for k, lab in F.FITS.items():
            self.fit.addItem(lab, k)
        self.shape = QtWidgets.QComboBox()
        for lab, a_ in SHAPES:
            self.shape.addItem(lab, a_)
        self.shape.setToolTip("The chart's aspect ratio (width : height), on screen and on the Canvas. On a Canvas "
                              "figure: its height, from its width")
        self.w_mm = spin(20, 400, 1, decimals=0, unit=" mm")
        self.h_mm = spin(20, 400, 1, decimals=0, unit=" mm")
        self.w_mm.setToolTip("The figure's width on the page")
        self.h_mm.setToolTip("The figure's height on the page. A live chart's follows its width and Shape")
        t = card("Text", sl)
        t.addRow("Font", self.family)
        t.addRow(PK.grid(PK.cell("Axis labels", self.font), PK.cell("Tick labels", self.font_ticks),
                         PK.cell("Title", self.font_title), PK.cell("Legend", self.font_legend)))
        t.addRow("Bold", self.bold)
        ln = card("Lines", sl)
        self._cap_cell = PK.cell("Error bar caps", self.cap)
        ln.addRow(PK.grid(PK.cell("Line width", self.lw), self._cap_cell))
        ln.addRow("Join points", self.join_pts)
        ln.addRow("Error bars", self.err_style)
        mk = card("Markers", sl)
        mk.addRow("Shape", self.marker)
        mk.addRow("Size", self.ms)
        mk.addRow("Fill", self.fill)
        mk.addRow("Outline", self.edge)
        mk.addRow("Outline width", self.edge_w)
        sh = card("Bars and shapes", sl)
        sh.addRow("Fill", self.shape_fill)
        sh.addRow("Outline", self.shape_edge)
        sh.addRow("Outline width", self.shape_edge_w)
        self._marks_form, self._shapes_form = mk, sh
        ax_ = card("Ticks and frame", sl)
        ax_.addRow("Frame", self.box)
        ax_.addRow("Ticks", self.ticks)
        ax_.addRow(PK.grid(PK.cell("Axis width", self.axw), PK.cell("Tick length", self.tick_len), PK.cell("Tick label gap", self.tick_pad),
                           PK.cell("Number of ticks", self.nticks)))
        ax_.addRow("X tick labels", self.xrot)
        ax_.addRow("Grid", self.grid)
        ax_.addRow(self.zero)
        ax_.addRow(self.points)
        self._lines_form, self._axes_form = ln, ax_
        co = card("Figure colors", sl)                    # (add_colors_tab moves it to the Colors tab: colors' one place)
        co.addRow("Colors from", self.palette)
        lg = card("Legend", sl, open_=False)
        lg.addRow("Position", self.legend)
        lg.addRow("Marker size", self.legend_ms)
        lg.addRow(self.legend_frame)
        self.btn_legend_back = QtWidgets.QPushButton("Reset legend")
        self.btn_legend_back.setToolTip("The legend as the chart draws it: its place, order, entries, names, "
                                        "markers and one column (drag it, its entries and its corner on the chart)")
        self.btn_legend_back.clicked.connect(self._legend_back)
        lg.addRow(self.btn_legend_back)
        self._legend_form = lg
        cm = card("Color bar", sl, open_=False)
        cm.addRow("Position", self.cbar)
        cm.addRow("Labels", self.cbar_labels)
        cm.addRow("Custom labels", self.cbar_text)
        cm.addRow("Title", self.cbar_title)
        sz = card("Size", sl, open_=False)
        sz.addRow("Aspect ratio", self.shape)
        sz.addRow(PK.grid(PK.cell("Width", self.w_mm), PK.cell("Height", self.h_mm)))
        sl.addStretch(1)
        scroll = self.fig_scroll = scroll_column(self.side)
        # on the right, the tabs
        self.right = QtWidgets.QTabWidget()
        self.right.setMinimumWidth(320)
        self.right.setMaximumWidth(380)
        self.right.addTab(self.data_page, "Data")       # (not scrolled: a live chart's settings below scroll)
        self.right.addTab(scroll, "Style")
        self._fit_page = self._fit_tab()
        self.right.addTab(self._fit_page, "Fit")
        fig_lay.addWidget(self.right)
        self.right.hide()                                 # shown beside a chart (focus), or a Canvas figure
        self._fig_lay = fig_lay

        for w in (self.t_title, self.t_x, self.t_y, self.x0, self.x1, self.y0, self.y1, self.cbar_text,
                  self.cbar_title):
            w.editingFinished.connect(self._edited)
        for w in (self.cbar, self.cbar_labels):
            w.currentIndexChanged.connect(self._edited)
        self.cbar_labels.currentIndexChanged.connect(
            lambda *_: self.cbar_text.setEnabled(self.cbar_labels.currentData() == "own"))
        self.ticks.currentIndexChanged.connect(self._edited)
        self.xrot.currentIndexChanged.connect(self._edited)
        self.edge.currentIndexChanged.connect(self._outline_row)
        self.shape_edge.currentIndexChanged.connect(self._outline_row)
        for w in (self.font, self.font_ticks, self.font_title, self.font_legend, self.legend_ms, self.tick_len, self.tick_pad, self.lw, self.axw,
                  self.ms, self.cap, self.nticks, self.smooth, self.w_mm, self.h_mm, self.edge_w, self.shape_edge_w):
            w.valueChanged.connect(self._edited)
        for w in (self.smooth_unit, self.smooth_method):
            w.currentIndexChanged.connect(self._edited)
        for w in (self.legend, self.kind, self.shape, self.family, self.bold, self.marker, self.fill, self.edge, self.shape_fill, self.shape_edge, self.join_pts, self.err_style, self.box,
                  self.grid, self.palette):
            w.currentIndexChanged.connect(self._edited)
        self.fit.currentIndexChanged.connect(self._fit_edited)
        for w in (self.xlog, self.ylog, self.zero, self.points, self.legend_frame):
            w.toggled.connect(self._edited)
        self.btn_add.clicked.connect(self._add_series)
        self._loading = False
        self.show_spec(None)

    # -- the figure -------------------------------------------------------------------------
    def show_spec(self, spec: dict | None, live: bool = False) -> None:
        self.spec = spec
        self.side.setEnabled(spec is not None)
        self.data_cards.setEnabled(spec is not None)
        if spec is None:
            return
        self._loading = True
        s = spec
        self.kind.setCurrentIndex(max(0, self.kind.findData(s["kind"])))
        self.t_title.setText(s["title"])
        self.t_x.setText(s["xlabel"])
        self.t_y.setText(s["ylabel"])
        for w, v in ((self.x0, s["xlim"][0]), (self.x1, s["xlim"][1]), (self.y0, s["ylim"][0]),
                     (self.y1, s["ylim"][1])):
            w.setText("" if v is None else f"{v:g}")
        self.xlog.setChecked(s["xlog"])
        self.ylog.setChecked(s["ylog"])
        self._show_look({**F.LOOK_DEFAULTS, **s, "box": F._box(s)})
        self.shape.setItemText(0, SHAPES[0][0] if live else "Free")
        if live:
            self._show_shape(s.get("aspect"))
        else:                                         # a Canvas figure: the shape it has
            self._show_shape(s["h_mm"] / s["w_mm"] if s.get("w_mm") else None, 0.01)
        self.fit.setCurrentIndex(max(0, self.fit.findData(s["fit"])))
        self.fit_degree.setValue(int(s.get("fit_degree", 1)))
        self._show_fit_model(s.get("fit"))
        fx = (list(s.get("fit_x") or []) + [None, None])[:2]
        self.fit_x0.setText("" if fx[0] is None else f"{fx[0]:g}")
        self.fit_x1.setText("" if fx[1] is None else f"{fx[1]:g}")
        self.fit_color.setIcon(QtGui.QIcon(_swatch(s.get("fit_color") or F.FIT_LOOK["fit_color"])))
        self.fit_width.setValue(float(s.get("fit_width", F.FIT_LOOK["fit_width"])))
        self.fit_style.setCurrentIndex(max(0, self.fit_style.findData(s.get("fit_style", "dash"))))
        self.fit_where.setCurrentIndex(max(0, self.fit_where.findData(s.get("fit_where", "tl"))))
        self.fit_span.setCurrentIndex(max(0, self.fit_span.findData(s.get("fit_span", "plot"))))
        self.fit_digits.blockSignals(True)
        self.fit_digits.setValue(F.fit_digits(s))
        self.fit_digits.blockSignals(False)
        for k, b in self.fit_show.items():
            b.blockSignals(True)
            b.setChecked(k in (s.get("fit_show") or []))
            b.blockSignals(False)
        self.points.setChecked(s.get("points", True))
        self.w_mm.setValue(s["w_mm"])
        self.h_mm.setValue(s["h_mm"])
        self.h_mm.setEnabled(not live)                 # a live chart's height follows its Shape
        self._fill_series()
        self._shown = self._ui_values()              # what the boxes show now: edits are measured from this
        drawn = s["kind"] == "curves"
        # only what this figure can use: a chart's figure draws its own points, error bars and colors
        own = s["kind"] in ("xy", "bar")
        self._only_what_applies(s, live, own)
        self._legend_form.setRowVisible(self.btn_legend_back, live and hasattr(self.focus_chart, "legend_put_back"))
        self.btn_paste_look.setEnabled(self._copied_look is not None)
        for w in (self.kind, self.btn_add):
            w.setVisible(not drawn)
        self.from_chart.setVisible(drawn)
        self.from_chart.setText("The lines of a quick chart, as they were when you made the figure. "
                                "Make it again from the chart to update it." if drawn and not live else "")
        self._loading = False
        self._mark_changed()
        self.data_changed()

    def _only_what_applies(self, s: dict, live: bool, own: bool) -> None:
        """The Figure and Fit tabs show only what this kind of figure draws: a DataPad chart's
        (Scatter, Groups, Histogram), a quick chart's lines, or a Canvas figure of Y against X or bars."""
        pad = getattr(self.focus_chart, "kind", "") if live else ""
        pad = pad if pad in ("Scatter", "Groups", "Histogram") else ""
        bar, xy = s["kind"] == "bar", s["kind"] == "xy"
        cats = bar or pad == "Groups"                          # x is groups: no range, no log
        L, M = self._lines_form, self._marks_form
        M.setRowVisible(self.marker, own or pad in ("Scatter", "Groups"))
        for i in (1, 5):                                       # open, none: a figure's own points only
            self.marker.setItemVisible(i, own)
        L.setRowVisible(self.join_pts, pad == "Scatter")
        L.setRowVisible(self.err_style, own)
        self._cap_cell.setVisible(own or bool(self.data.get("errorbars")))
        # a quick chart of lines alone has no markers to size, fill or outline: their card goes;
        # bars and shapes, only where there are some (a bar figure, Groups, Histogram, bands)
        d = self.data or {}
        points = (own and s["kind"] != "bar") or pad in ("Scatter", "Groups") or bool(d.get("marks") or d.get("errorbars")) \
            or any(c.get("points") for c in d.get("curves") or []) or (bar and self.points.isChecked())
        shapes = bar or xy or pad in ("Groups", "Histogram") or bool(d.get("fills") or d.get("bands")
                                                                    or d.get("rects") or d.get("polys"))
        self._outline_row()
        self._axis_form.setRowVisible(self._xrange_row, not cats)
        self._axes_form.setRowVisible(self.zero, pad not in ("Groups", "Histogram"))
        self._axes_form.setRowVisible(self.points, bar)
        self._na = {title for title, on in (("Markers", points), ("Bars and shapes", shapes), ("Figure colors", own), ("Color bar", own or len(self.data.get("key") or []) > 1),
                                            ("Plotted", not live),
                                            ("Smoothing", xy or (s["kind"] == "curves" and not pad))) if not on}
        self._find_setting()
        self.right.setTabVisible(self.right.indexOf(self._fit_page),
                                 not bar and pad not in ("Groups", "Histogram"))

    def _outline_row(self, *_) -> None:
        """Outline width shows only with an outline to set it for."""
        self._marks_form.setRowVisible(self.edge_w, self.edge.currentData() != "none")
        self._shapes_form.setRowVisible(self.shape_edge_w, self.shape_edge.currentData() != "none")

    def _fill_series(self) -> None:
        while self.series_box.count():
            w = self.series_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        names = self.page.pad_view.pad.names()
        for s in self.spec["series"]:
            row = _SeriesRow(s, names)
            row.changed.connect(self.data_changed)
            row.remove.connect(self._remove_series)
            self.series_box.addWidget(row)

    def _add_series(self) -> None:
        names = self.page.pad_view.pad.names()
        if not names:
            return
        last = self.spec["series"][-1] if self.spec["series"] else {"x": "", "y": names[0]}
        self.spec["series"].append(F.new_series(last["x"], last["y"]))
        self._fill_series()
        self.data_changed()

    def _remove_series(self, row) -> None:
        self.spec["series"].remove(row.s)
        self._fill_series()
        self.data_changed()

    def _edited(self, *_):
        if self._loading or self.spec is None:
            return
        s = self.spec
        if s.get("kind") not in ("curves", "image"):      # (a chart stays a chart)
            s["kind"] = self.kind.currentData()
        ui = self._ui_values()
        shown, self._shown = getattr(self, "_shown", {}), ui
        # only what you changed: the boxes round what they show (a size to whole mm, text to 0.1 pt),
        # so the rest of the figure stays as it is
        changed = {k: v for k, v in ui.items() if shown.get(k) != v}
        if self._live():
            s.update(changed)
            self._to_look(changed)
            if self._replacing:
                self._canvas_soon.start()
        else:
            s.update(self._shaped(changed))
            self.draw()
        self._mark_changed()

    # -- the cards: what's changed in each, Reset, Find a setting -----------------------------
    def _defaults(self) -> dict:
        d = {**F.LOOK_DEFAULTS, **F.new_spec()}
        d["box"] = F._box(d)
        return d

    def _mark_changed(self) -> None:
        """A dot on each card with a setting that isn't as a new figure starts."""
        if self.spec is None:
            return
        ui, d = self._ui_values(), self._defaults()
        for title, keys in SECTION_KEYS.items():
            c = self._cards.get(title)
            if c is not None:
                c.set_changed(any(_norm(ui.get(k)) != _norm(d.get(k)) for k in keys if k in ui))

    def _reset_section(self, title: str) -> None:
        """One card's settings as a new figure starts (Reset, on its title)."""
        if self.spec is None:
            return
        d = self._defaults()
        self._loading = True
        try:
            if title == "Labels":
                for w in (self.t_title, self.t_x, self.t_y):
                    w.clear()
            elif title == "Ranges":
                for w in (self.x0, self.x1, self.y0, self.y1):
                    w.clear()
                self.xlog.setChecked(False)
                self.ylog.setChecked(False)
            else:
                self._show_look({k: d[k] for k in SECTION_KEYS[title] if k in d})
        finally:
            self._loading = False
        self._edited()

    def _find_setting(self, *_) -> None:
        """Only the cards that mention what's typed in Find a setting (and only those this figure uses)."""
        q = self.find.text().strip().lower() if hasattr(self, "find") else ""
        for title, c in self._cards.items():
            hit = not q or q in c.words() or not self.side.isAncestorOf(c)    # (Find is the Style tab's)
            c.setVisible(title not in self._na and hit)
            if q and hit and not c.fold.isChecked():
                c.set_open(True)

    def _show_shape(self, aspect, near: float = 1e-3) -> None:
        """Shape shows this height / width (none of them: its first, Fill the window or Free)."""
        i = next((i for i, (_, v) in enumerate(SHAPES)
                  if v is not None and aspect is not None and abs(v - aspect) < near), 0)
        self.shape.blockSignals(True)
        self.shape.setCurrentIndex(i)
        self.shape.blockSignals(False)

    def _shaped(self, changed: dict) -> dict:
        """A Canvas figure's Shape: picked, its height follows from its width (and keeps to it when
        the width changes); a height of your own is a shape of its own, and Shape says which."""
        a = self.shape.currentData()
        if a and ("aspect" in changed or ("w_mm" in changed and "h_mm" not in changed)):
            self.h_mm.blockSignals(True)
            self.h_mm.setValue(round(self.w_mm.value() * a))
            self.h_mm.blockSignals(False)
            changed["h_mm"] = self._shown["h_mm"] = self.h_mm.value()
        elif "w_mm" in changed or "h_mm" in changed:
            self._show_shape(self.h_mm.value() / self.w_mm.value(), 0.01)
        self._shown["aspect"] = self.shape.currentData()
        changed.pop("aspect", None)                   # (its size says its shape)
        return changed

    def _ui_values(self) -> dict:
        return dict(title=self.t_title.text(), xlabel=self.t_x.text(),
                    ylabel=self.t_y.text(), xlim=[_opt_float(self.x0.text()), _opt_float(self.x1.text())],
                    ylim=[_opt_float(self.y0.text()), _opt_float(self.y1.text())], xlog=self.xlog.isChecked(),
                    ylog=self.ylog.isChecked(), aspect=self.shape.currentData(), points=self.points.isChecked(),
                    **self._look_values(),
                    w_mm=self.w_mm.value(), h_mm=self.h_mm.value())

    def _smooth_unit_changed(self, *_, keep: bool = False) -> None:
        """The amount box in points (whole, to 201) or ms (to 0.1, to 10 s); a new unit starts off."""
        ms = self.smooth_unit.currentData() == "ms"
        self.smooth.blockSignals(True)
        v = self.smooth.value()
        self.smooth.setDecimals(1 if ms else 0)
        self.smooth.setRange(0, 10000 if ms else 201)
        self.smooth.setSingleStep(0.5 if ms else 2)
        self.smooth.setValue(v if keep else 0)
        self.smooth.blockSignals(False)

    def _look_values(self) -> dict:
        """The Look boxes as figure-spec keys."""
        box, grid = self.box.currentData(), self.grid.currentData()
        return dict(family=self.family.currentData(), font=self.font.value(), font_ticks=self.font_ticks.value(),
                    font_title=self.font_title.value(), font_legend=self.font_legend.value(),
                    bold=self.bold.currentData(), lw=self.lw.value(), axw=self.axw.value(), ms=self.ms.value(),
                    marker=self.marker.currentData(), fill=self.fill.currentData(), edge=self.edge.currentData(),
                    edge_w=self.edge_w.value(), shape_fill=self.shape_fill.currentData(),
                    shape_edge=self.shape_edge.currentData(), shape_edge_w=self.shape_edge_w.value(), cap=self.cap.value(), err_style=self.err_style.currentData(),
                    smooth=self.smooth.value(), smooth_unit=self.smooth_unit.currentData(),
                    smooth_method=self.smooth_method.currentData(), connect=self.join_pts.currentData() == "on",
                    box=box, despine=box != "closed", ticks=self.ticks.currentData(), tick_len=self.tick_len.value(), tick_pad=self.tick_pad.value(),
                    nticks=self.nticks.value(), xrot=self.xrot.currentData(), grid={"none": False, "y": "y", "xy": True}[grid],
                    zero=self.zero.isChecked(), palette=self.palette.currentData(),
                    legend=self.legend.currentData(), legend_frame=self.legend_frame.isChecked(),
                    legend_ms=self.legend_ms.value(),
                    colorbar=self.cbar.currentData(), colorbar_labels=self.cbar_labels.currentData(),
                    colorbar_text=self.cbar_text.text(), colorbar_title=self.cbar_title.text())

    def add_colors_tab(self, rows: list, below=None) -> None:
        """The groups' colors, a tab of their own beside Style, in its cards: `rows` [(label, box)]
        (the Groups setting and its colors, Trials, Opacity), then `below` (each group's own, or
        each series' when the chart here draws a line per series)."""
        w = QtWidgets.QWidget(objectName="psPage")
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(10, 8, 10, 12)
        v.setSpacing(8)
        if "Figure colors" in self._cards:                # a figure of DataPad columns: where its colors come from
            v.addWidget(self._cards["Figure colors"])
        c = PK.Card("Colors")
        v.addWidget(c)
        for label, box in rows:
            c.form.addRow(label, box) if label else c.form.addRow(box)
        if below is not None:
            each = PK.Card("Each group")
            v.addWidget(each)
            each.form.addRow(below)
            if hasattr(below, "on_title"):
                below.on_title = lambda t: each.fold.setText(t.upper())
        v.addStretch(1)
        self.colors_scroll = scroll_column(w)
        self.right.insertTab(self.right.indexOf(self.fig_scroll) + 1, self.colors_scroll, "Colors")

    def _show_look(self, v: dict) -> None:
        """Put a look in the boxes: a figure's, a preset or a copied look. What it doesn't say stays."""
        for k, w in (("font", self.font), ("font_ticks", self.font_ticks), ("font_title", self.font_title),
                     ("font_legend", self.font_legend), ("legend_ms", self.legend_ms), ("lw", self.lw), ("axw", self.axw), ("ms", self.ms),
                     ("cap", self.cap), ("edge_w", self.edge_w), ("shape_edge_w", self.shape_edge_w), ("tick_len", self.tick_len), ("tick_pad", self.tick_pad), ("nticks", self.nticks), ("smooth", self.smooth),
                     ("w_mm", self.w_mm),
                     ("h_mm", self.h_mm)):
            if v.get(k) is not None:
                w.setValue(int(v[k]) if k == "nticks" else float(v[k]))
        if "connect" in v:
            self.join_pts.setCurrentIndex(1 if v["connect"] else 0)
        for k, w in (("smooth_unit", self.smooth_unit), ("smooth_method", self.smooth_method)):
            if v.get(k) is not None and w.findData(v[k]) >= 0:
                w.blockSignals(True)
                w.setCurrentIndex(w.findData(v[k]))
                w.blockSignals(False)
        self._smooth_unit_changed(keep=True)             # its range in that unit, then its amount
        if v.get("smooth") is not None:
            self.smooth.setValue(float(v["smooth"]))
        for k, w in (("family", self.family), ("bold", self.bold), ("marker", self.marker), ("fill", self.fill), ("edge", self.edge),
                     ("shape_fill", self.shape_fill), ("shape_edge", self.shape_edge), ("err_style", self.err_style), ("box", self.box), ("ticks", self.ticks), ("xrot", self.xrot), ("palette", self.palette)):
            if k in v:
                w.setCurrentIndex(max(0, w.findData(v[k])))
        if "grid" in v:
            g = v["grid"]
            self.grid.setCurrentIndex(self.grid.findData("y" if g == "y" else "xy" if g else "none"))
        if "zero" in v:
            self.zero.setChecked(bool(v["zero"]))
        if "legend" in v:
            self.legend.setCurrentIndex(max(0, self.legend.findData(v["legend"])))
        if "legend_frame" in v:
            self.legend_frame.setChecked(bool(v["legend_frame"]))
        for k, w in (("colorbar", self.cbar), ("colorbar_labels", self.cbar_labels)):
            if k in v:
                w.setCurrentIndex(max(0, w.findData(v[k])))
        for k, w in (("colorbar_text", self.cbar_text), ("colorbar_title", self.cbar_title)):
            if k in v:
                w.setText(str(v[k] or ""))
        self.cbar_text.setEnabled(self.cbar_labels.currentData() == "own")
        if hasattr(self, "_marks_form"):
            self._outline_row()

    def _apply_look(self, look: dict) -> None:
        """A preset, or a copied look, on this figure: one redraw for all of it."""
        if self.spec is None:
            return
        self._loading = True
        try:
            self._show_look(look)
        finally:
            self._loading = False
        self._edited()

    # -- your own styles ------------------------------------------------------------------------
    styles_saved = 0                             # how many saved this session (the quest waits for one)

    def _styles(self) -> dict:
        try:
            d = json.loads(self.page.main.settings.value("figure_styles", "") or "{}")
        except (ValueError, TypeError):
            d = {}
        return d if isinstance(d, dict) else {}

    def _editors(self) -> list:
        """Every style list to keep the same: this one and the Figure tab's."""
        out = [self, getattr(self.page, "single_plot", None)]
        return [e for e in dict.fromkeys(out) if e is not None and hasattr(e, "my_styles")]

    def _fill_styles(self) -> None:
        names = sorted(self._styles(), key=str.lower)
        self.my_styles.blockSignals(True)
        self.my_styles.clear()
        self.my_styles.addItem("My styles…" if names else "No saved styles yet", "")
        for n in names:
            self.my_styles.addItem(n, n)
        self.my_styles.blockSignals(False)
        self.my_styles.setEnabled(bool(names))
        self.btn_del_style.setEnabled(bool(names))

    def _use_style(self, _=0) -> None:
        name = self.my_styles.currentData()
        look = self._styles().get(name) if name else None
        if look:
            self._apply_look(look)

    def _save_style(self) -> None:
        if self.spec is None:
            return
        name, ok = QtWidgets.QInputDialog.getText(self, "Save style", "Name this style (Notebook, Poster…):")
        from .units import symbols
        name = symbols(name.strip())                     # Ohm as Ω, a u prefix as µ, as everywhere
        if not ok or not name:
            return
        styles = self._styles()
        if name in styles and QtWidgets.QMessageBox.question(
                self, "Save style", f"Replace your style {name}?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        styles[name] = {**F.look_of(self._look_values()), "w_mm": self.w_mm.value(), "h_mm": self.h_mm.value()}
        self.page.main.settings.setValue("figure_styles", json.dumps(styles))
        SinglePlotPage.styles_saved += 1
        for ed in self._editors():
            ed._fill_styles()
            ed.my_styles.setCurrentIndex(max(0, ed.my_styles.findData(name)))

    def _delete_style(self) -> None:
        name = self.my_styles.currentData()
        if not name or QtWidgets.QMessageBox.question(
                self, "Delete style", f"Delete your style {name}?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        styles = self._styles()
        styles.pop(name, None)
        self.page.main.settings.setValue("figure_styles", json.dumps(styles))
        for ed in self._editors():
            ed._fill_styles()

    def _copy_look(self) -> None:
        if self.spec is not None:
            SinglePlotPage._copied_look = F.look_of(self._look_values())
            for ed in self._editors():                # to paste in either
                ed.btn_paste_look.setEnabled(True)

    def _live(self) -> bool:
        return self.focus_chart is not None and self.mode.currentIndex() == 1

    def data_changed(self) -> None:
        """The DataPad changed (or what's plotted): read the columns again and draw."""
        if self.spec is None:
            return
        if self._live():                          # the live chart: its look, and the lines a fit can use
            self._apply_live()
            self._show_fit()

    def draw(self) -> None:
        if self._live():
            self._apply_live()

    # -- the live chart: its look is chart.look (chartstyle), the same record its figure reads --
    _LOOK_KEYS = {"title", "xlabel", "ylabel", "xlog", "ylog", "font", "font_ticks", "font_title", "ticks",
                  "tick_len", "tick_pad", "ms", "despine", "grid", "zero", "legend", "connect", "fit", "fit_degree", "fit_line", "fit_vs", "fit_line_name", "fit_vs_name", "fit_x",
                  *F.FIT_LOOK}

    def _to_look(self, changed: dict) -> None:
        """Settings changed in the Figure or Fit tab, into the chart's look (its one record)."""
        chart = self.focus_chart
        if chart is None or not changed:
            return
        L = chart.look
        kx, ky = float(self.data.get("kx", 1.0) or 1.0), float(self.data.get("ky", 1.0) or 1.0)
        again = False                             # its own grid, labels or view to draw again (as set_look):
        for k, v in changed.items():              # the trials read and averaged once more, so only then
            before = L.get(k)
            if k == "title":                      # the title is the chart's name: blank keeps the name
                if str(v or "").strip():
                    chart.rename(str(v))
                    self.focus_title.setText(f"<b>{chart.name}</b> · its settings are on the right")
                continue
            if k == "lw":
                L["thick"] = CS.thick_of(v)
            elif k in ("xlim", "ylim"):
                lo, hi = (list(v or []) + [None, None])[:2]
                kk = kx if k == "xlim" else ky
                was = L.get(k[0])
                L[k[0]] = [lo / kk, hi / kk] if lo is not None and hi is not None and hi > lo else [None, None]
                again |= L[k[0]] == [None, None] and list(was or [None, None]) != [None, None]
            elif k == "w_mm":                     # its width on the Canvas; the height follows the shape
                L["w_mm"] = v
            elif k == "aspect":
                L["aspect"] = v
                self.chart_box.set_aspect(v)
            elif k in ("font_ticks", "font_title", "ms"):
                L[k] = v or None
            elif k == "grid":                     # on screen: on or off; the figure: which way too
                again |= bool(v) and not L.get("grid")
                L["grid"] = bool(v)
                L.setdefault("fig", {})["grid"] = v
            elif k == "box":
                L["despine"] = v != "closed"          # None: apply_look hides the axis lines too
                L.setdefault("fig", {})["box"] = v
            elif k == "marker" and v in PAD_MARKS:    # every legend entry's marker, as clicking its swatch
                marks = L.setdefault("legend_marks", {})
                scene = getattr(chart, "scene", None) or {}
                for e in scene.get("legend") or []:
                    if e.get("key") and e["key"] != "typed in":
                        marks[e["key"]] = PAD_MARKS[v]
                if scene.get("kind") == "groups":     # Groups: each group's row dots, legend or not
                    from .padscene import NO_GROUP
                    for g in scene.get("ids") or []:
                        marks[g or NO_GROUP] = PAD_MARKS[v]
                again = True
            elif k in F.LOOK_DEFAULTS:            # the figure's own; the chart on screen draws it too (CS.fig_px)
                L.setdefault("fig", {})[k] = v
            elif k in self._LOOK_KEYS:
                L[k] = list(v) if isinstance(v, list) else v
                again |= (k in ("title", "xlabel", "ylabel") and bool(before) and not v) or k == "connect"
        if not again and all(k == "fit" or k.startswith("fit_") for k in changed):
            self._apply_live()                    # only the fit: its curve redrawn, not every trace restyled
            return
        if again:
            chart.refresh()                       # its own labels, view and grid, drawn again under the look
        chart.apply_look()
        if not again and not {"xlog", "ylog", "connect"} & set(changed):
            self._live_stale = False              # a look alone: its lines are as they were, not read again
        if "aspect" in changed or "w_mm" in changed:     # the chart's own text, in pt on the figure, changed
            QtCore.QTimer.singleShot(150, lambda: self.focus_chart is chart and self.show_spec(self._live_spec(chart),
                                                                                                 live=True))

    def legend_moved(self) -> None:
        """The legend was dragged on the chart open here: Position says where it is now."""
        chart = self.focus_chart
        if chart is None:
            return
        where = chart.look.get("legend", "best")
        self.legend.blockSignals(True)
        self.legend.setCurrentIndex(max(0, self.legend.findData(where)))
        self.legend.blockSignals(False)
        if self.spec is not None:
            self.spec["legend"] = where
        shown = getattr(self, "_shown", None)
        if isinstance(shown, dict):
            shown["legend"] = where

    def _legend_back(self) -> None:
        back = getattr(self.focus_chart, "legend_put_back", None)
        if back is not None:
            back()
            self.legend_moved()

    def _live_spec(self, chart) -> dict:
        """What the Figure tab shows for a live chart: its look, ranges left auto shown blank."""
        spec, self.data = F.from_chart(chart)
        self._live_stale = False
        L = chart.look
        kx, ky = float(self.data.get("kx", 1.0) or 1.0), float(self.data.get("ky", 1.0) or 1.0)
        spec.update(title=L.get("title", ""), xlabel=L.get("xlabel", ""), ylabel=L.get("ylabel", ""))
        if spec.get("w0_mm"):                     # text sizes shown as pt on the figure, at its width
            k = float(spec["w_mm"]) / float(spec["w0_mm"])
            for key in ("font", "font_ticks", "font_title"):
                if spec.get(key):
                    spec[key] = round(float(spec[key]) * k * 2) / 2
        spec["aspect"] = L.get("aspect")
        marks = {m for k, m in (L.get("legend_marks") or {}).items() if k != "typed in"}
        spec["marker"] = next((n for n, m in PAD_MARKS.items() if {m} == (marks or {"o"})), spec.get("marker"))
        for key, axis, k_ in (("xlim", "x", kx), ("ylim", "y", ky)):
            lo, hi = (list(L.get(axis) or []) + [None, None])[:2]
            spec[key] = [lo * k_, hi * k_] if lo is not None and hi is not None else [None, None]
        return spec

    def _apply_live(self) -> None:
        """After the chart put its look on: the lines as drawn now (for fitting), and the fitted curve."""
        chart, s = self.focus_chart, self.spec
        if chart is not None and s is not None and getattr(chart, "web", False):
            self._grab(chart, True)               # a chart drawn in a web page: its fit drawn by the page
            self._fill_canvas_buttons()
            if self._live_stale or not self.data:
                try:
                    self.data = F.from_chart(chart)[1]
                    self._live_stale = False
                except Exception:
                    pass
            self._web_fit()
            self._show_fit()
            return
        if chart is None or s is None or not chart.plots():
            return
        self._grab(chart, True)                   # (its plots may be new ones)
        self._fill_canvas_buttons()
        if self._live_stale or not self.data:     # (not again for a look that left its lines as they were)
            try:
                self.data = F.from_chart(chart)[1]
                self._live_stale = False
            except Exception:
                pass
        kx, ky = float(self.data.get("kx", 1.0) or 1.0), float(self.data.get("ky", 1.0) or 1.0)
        pis = [p.getPlotItem() if hasattr(p, "getPlotItem") else p for p in chart.plots()]
        main = pis[min(int(self.data.get("plot", 0)), len(pis) - 1)]
        old = getattr(chart, "_sp_fit_item", None)
        if old is not None:
            try:
                vb = old.getViewBox()
                if vb is not None:
                    if getattr(old, "_follow", None) is not None:
                        vb.sigXRangeChanged.disconnect(old._follow)
                    vb.removeItem(old)
            except (RuntimeError, AttributeError, TypeError):
                pass
            chart._sp_fit_item = None
        _remove_fit_text(chart)
        got = F.do_fit(s, self.data) if s.get("fit") else None
        if got is not None:
            _, f, xu = got
            xs = np.linspace(float(np.nanmin(xu)), float(np.nanmax(xu)), 300)
            color = s.get("fit_color") or F.FIT_LOOK["fit_color"]
            style = {"dash": QtCore.Qt.PenStyle.DashLine, "dot": QtCore.Qt.PenStyle.DotLine}.get(
                s.get("fit_style"), QtCore.Qt.PenStyle.SolidLine)
            item = pg.PlotDataItem(xs / kx, f.predict(xs) / ky,
                                   pen=pg.mkPen(color, width=float(s.get("fit_width", 1.5)) * chart.px_per_pt(),
                                                style=style))           # its pt on the figure, as it prints
            item.setZValue(30)
            item._follow, item._own_width = None, True
            if s.get("fit_span", "plot") == "plot":       # across the whole plot, as you zoom and pan too
                xlog = bool(s.get("xlog"))

                def follow(*_, item=item, vb=main.vb, f=f):
                    lo, hi = vb.viewRange()[0]
                    if xlog:                              # the view's x is log10 of the data's
                        xx = np.logspace(lo, hi, 300) * kx
                    else:
                        xx = np.linspace(lo, hi, 300) * kx
                    with np.errstate(all="ignore"):
                        item.setData(xx / kx, f.predict(xx) / ky)
                item._follow = follow
                main.addItem(item, ignoreBounds=True)     # the curve doesn't move the view
                follow()
                main.vb.sigXRangeChanged.connect(follow)
            else:
                main.addItem(item)
            chart._sp_fit_item = item
            text = F.fit_text(s, f)
            if text:
                _put_fit_text(chart, main.vb, "<br>".join(text), color, s.get("fit_where", "tl"), self.page._mode,
                              s.get("fit_pos"))
        self._show_fit()                          # what it can fit through may have changed (its groups, say)

    def _web_fit(self) -> None:
        """The fitted curve on a chart drawn in a web page (padcharts): across the plot as it's
        shown now, or over the fitted points, and what the fit says beside it."""
        chart, s = self.focus_chart, self.spec
        if chart is None or s is None or not getattr(chart, "web", False):
            return
        got = F.do_fit(s, self.data) if s.get("fit") else None
        if got is None:
            chart.show_fit(None)
            return
        _, f, xu = got
        view = chart.view_range()
        lo, hi = (view[0], view[1]) if s.get("fit_span", "plot") == "plot" and view else \
            (float(np.nanmin(xu)), float(np.nanmax(xu)))
        xs = np.geomspace(lo, hi, 300) if s.get("xlog") and lo > 0 and hi > 0 else np.linspace(lo, hi, 300)
        with np.errstate(all="ignore"):
            ys = np.asarray(f.predict(xs), float)
        text = F.fit_text(s, f)
        chart.show_fit({"x": [float(v) for v in xs], "y": [float(v) if np.isfinite(v) else None for v in ys],
                        "color": s.get("fit_color") or F.FIT_LOOK["fit_color"],
                        "width_px": float(s.get("fit_width", 1.5)) * chart.px_per_pt(),   # as it prints
                        "dash": s.get("fit_style", "dash") != "solid",
                        "html": "<br>".join(text) if text else "", "where": s.get("fit_where", "tl"),
                        "pos": list(s.get("fit_pos") or [])})

    def _web_moved(self, by_hand: bool) -> None:
        """A web chart's view moved: a step to undo, a range typed in the Figure tab follows a move
        by hand, and a fit across the whole plot is drawn across it again."""
        self._view_changed()
        if by_hand:
            self._moved()
        if self.spec is not None and self.spec.get("fit") and self.spec.get("fit_span", "plot") == "plot":
            self._web_fit()

    def _text_typed(self, key: str, value: str) -> bool:
        """A piece of the chart's text typed over, on the chart. Its title and its axis labels are
        the Figure tab's: set there, as if typed there. (Any other text: the chart keeps it.)"""
        chart = self.focus_chart
        if chart is None or self.spec is None:
            return False
        i, _, what = key.partition(":")
        n = max(1, len(chart.plots()))
        k = {"title": "title", "left": "ylabel"}.get(what) if i == str(chart.main_plot()) else None
        if what == "bottom" and i == str(n - 1):
            k = "xlabel"
        if k is None:
            return False
        self.spec[k] = value
        self._to_look({k: value})
        self._ranges_soon.start()                 # (the Figure tab shows it)
        return True

    def _tool_bar(self) -> QtWidgets.QWidget:
        """Select, Pan and Zoom box: what a plain drag on the chart does; Reset view beside them."""
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(0)
        self.tool_btns = {}
        group = QtWidgets.QButtonGroup(w)
        group.setExclusive(True)
        for key, label, tip in TOOLS:
            b = QtWidgets.QToolButton(text=label, checkable=True)
            b.setToolTip(tip)
            b.setChecked(key == self.tool)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            group.addButton(b)
            row.addWidget(b)
            self.tool_btns[key] = b
        row.addSpacing(10)
        home = QtWidgets.QToolButton(text="Reset view")
        home.setToolTip("Back to the whole of the data, or the ranges set in the Data tab (as a double-click on the plot)")
        home.clicked.connect(self._reset_view)
        row.addWidget(home)
        row.addStretch(1)
        return w

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        for k, b in self.tool_btns.items():
            b.setChecked(k == tool)
        if self.focus_chart is not None:
            self._grab(self.focus_chart, True)

    def _reset_view(self) -> None:
        chart = self.focus_chart
        if chart is None:
            return
        if getattr(chart, "web", False):
            chart.plotview.auto_range()
            return
        for p in chart.plots():
            (p.getPlotItem() if hasattr(p, "getPlotItem") else p).vb.autoRange()
        chart.apply_look()                        # a range set in the Figure tab stays

    def fit_moved(self, where: str, pos=None) -> None:
        """The fit's numbers were dragged on the chart: Position says Custom, kept where dropped."""
        if self.spec is not None:
            self.spec["fit_pos"] = [float(v) for v in (pos or [])][:2] if where == "custom" else []
        i = self.fit_where.findData(where)
        if i >= 0 and i != self.fit_where.currentIndex():
            self.fit_where.setCurrentIndex(i)            # (drawn there again, and kept, as if picked)
        elif i >= 0:
            self._fit_edited()                           # still Custom: the new place is kept

    def _grab(self, chart, on: bool) -> None:
        """While a chart is here, a plain drag on its plot grabs and moves it (not marking
        time or measuring, as a drag does elsewhere), and a click on a piece of its text types over it."""
        ed = getattr(chart, "_texts", None)
        if ed is not None and ed.direct != on:
            ed.direct, ed.on_edit = on, (self._text_typed if on else None)
            if not on:
                ed.close_box()
        if getattr(chart, "web", False):          # drawn in a web page: it pans and takes typing itself
            chart.set_grab(on, self.tool)
            if getattr(chart, "_sp_hooked", False) != on:
                chart._sp_hooked = on
                try:
                    (chart.view_moved.connect if on else chart.view_moved.disconnect)(self._web_moved)
                except (TypeError, RuntimeError):
                    pass
            return
        for p in chart.plots():
            vb = (p.getPlotItem() if hasattr(p, "getPlotItem") else p).vb
            if not hasattr(type(vb), "drag_pans"):
                continue
            vb.drag_pans, vb.drag_zooms = on and self.tool == "pan", on and self.tool == "zoom"
            if getattr(vb, "_sp_hooked", False) != on:
                vb._sp_hooked = on
                for sig, f in ((vb.sigRangeChangedManually, self._moved), (vb.sigRangeChanged, self._view_changed)):
                    try:
                        (sig.connect if on else sig.disconnect)(f)
                    except (TypeError, RuntimeError):
                        pass

    def _view(self) -> tuple | None:
        """What Undo keeps: the chart's ranges, and how big it is."""
        chart = self.focus_chart
        v = chart.view_range() if chart is not None else None
        if v is None:
            return None
        return (*v, self.chart_box.scale)

    def _view_changed(self, *_) -> None:
        """The view changed (zoomed, panned, made bigger or smaller): the one before it is a step
        to go back to. A run of changes (a drag, a spin of the wheel) is one step."""
        units = self._axis_units()                # (the axes' units, mV or V, follow the view): read the
        if units is None or units != getattr(self, "_units_now", None):    # lines again only when those changed, not every pan
            self._units_now = units
            self._live_stale = True
        if self._undoing or self.focus_chart is None:
            return
        now = self._view()
        if now is None or now == self._view_now:
            return
        L = self.focus_chart.look
        fixed = any(v is not None for v in list(L.get("x") or []) + list(L.get("y") or []))
        if self._view_now is not None and self.on_view_step is not None and not fixed:   # (fixed: the look keeps it)
            self.on_view_step((self.focus_chart.id, self._view_now), (self.focus_chart.id, now))
        self._view_now = now

    def _axis_units(self):
        """The SI scale each of the open chart's axes shows now (×1000 for mV); None for a web chart."""
        chart = self.focus_chart
        if chart is None or getattr(chart, "web", False):
            return None
        out = []
        for p in chart.plots():
            pi = p.getPlotItem() if hasattr(p, "getPlotItem") else p
            for side in ("left", "bottom"):
                ax = pi.getAxis(side)
                out.append((getattr(ax, "autoSIPrefixScale", 1.0), getattr(ax, "scale", 1.0)))
        return tuple(out)

    def put_view(self, step: tuple) -> None:
        """A chart's view as it was (Undo): (chart id, view). The chart is brought here first."""
        cid, v = step
        chart = next((c for c in self.page.chart_list.charts() if c.id == cid), None)
        if chart is None:
            return
        if chart is not self.focus_chart:
            self.focus(chart)
        self._undoing = True
        try:
            chart.set_view_range(v[0], v[1], v[2], v[3])
            self.chart_box.set_scale(v[4])
        finally:
            self._undoing = False
        self._view_now = self._view()
        self._moved()

    def _moved(self, *_) -> None:
        """The chart's view moved by hand: a range typed in the Figure tab follows it (else the next
        change of its look would put the old range back)."""
        chart = self.focus_chart
        v = chart.view_range() if chart is not None else None
        if v is None:
            return
        L = chart.look
        if not any(v is not None for v in list(L.get("x") or []) + list(L.get("y") or [])):
            return
        x0, x1, y0, y1 = v
        if any(v is not None for v in L.get("x") or []):
            L["x"] = [x0, x1]
        if any(v is not None for v in L.get("y") or []):
            L["y"] = [y0, y1]
        self._ranges_soon.start()

    # -- fitting -------------------------------------------------------------------------------
    def _fit_tab(self) -> QtWidgets.QWidget:
        """Fit a curve through one line of the figure, over an x range: its result first (the
        equation, each parameter ± standard error, R²), then how it's drawn and written on the
        plot, and comparing it with another line, each folded away."""
        w = QtWidgets.QWidget(objectName="psPage")
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(10, 8, 10, 12)
        v.setSpacing(8)

        def card(title: str, open_: bool = True) -> QtWidgets.QFormLayout:
            c = PK.Card(title, open_)
            v.addWidget(c)
            self._cards["Fit · " + title] = c
            return c.form
        f = card("Fit")
        self.fit_line = QtWidgets.QComboBox()
        self.fit_line.setToolTip("Which line (or series, or group) to fit")
        self.fit.setToolTip("The curve to fit. A straight line (slope and intercept), a polynomial, exponential decay or rise "
                            "(time constants), Boltzmann (activation curves), power and log laws")
        self.fit_degree = QtWidgets.QSpinBox(minimum=0, maximum=9, value=1)
        self.fit_degree.setToolTip("The polynomial's degree: 2 a parabola, 3 a cubic…")
        self.fit_x0, self.fit_x1 = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        for e, end in ((self.fit_x0, "smallest"), (self.fit_x1, "largest")):
            e.setPlaceholderText("all")
            e.setToolTip(f"The {end} x the fit uses; blank: no limit")
        use = PK.link_button("Use the x-axis range", "Fit just what the figure's x axis shows")
        self.fit_eq = QtWidgets.QLabel(wordWrap=True)
        self.fit_eq.setToolTip("The model's equation; the link opens the Plots guide's Fitting curves")
        self.fit_eq.linkActivated.connect(self._fit_guide)
        f.addRow("Model", self.fit)
        f.addRow("", self.fit_eq)
        f.addRow("Degree", self.fit_degree)
        f.addRow("Series", self.fit_line)
        f.addRow("X range", _row(self.fit_x0, QtWidgets.QLabel("to"), self.fit_x1))
        f.addRow("", use)
        # the result, right under what it's of
        self.fit_result = QtWidgets.QLabel("Pick a model to fit.", objectName="psResult")
        self.fit_result.setWordWrap(True)
        self.fit_result.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.fit_result)
        copy = PK.link_button("Copy the results", "The equation, the table and R², as text")
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(
            QtGui.QTextDocumentFragment.fromHtml(self.fit_result.text()).toPlainText()))
        v.addWidget(copy, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        self.fit_push = QtWidgets.QPushButton("Push fit to DataPad column")
        self.fit_push.clicked.connect(self._push_fit)
        v.addWidget(self.fit_push)
        self.fit_push_why = QtWidgets.QLabel(wordWrap=True)      # why this fit can't be a column, if it can't
        v.addWidget(self.fit_push_why)
        # how the fitted curve looks, and what's written beside it
        f = card("On the plot", open_=False)
        self.fit_color = QtWidgets.QPushButton("Color…")
        self.fit_color.setToolTip("The fitted curve's color (and its text's)")
        self.fit_color.clicked.connect(self._pick_fit_color)
        self.fit_width = QtWidgets.QDoubleSpinBox(decimals=2, minimum=0.25, maximum=6, singleStep=0.25, suffix=" pt")
        self.fit_width.setToolTip("How thick the fitted curve is")
        self.fit_style = PK.Segmented([(lab, k) for k, lab in F.FIT_STYLES.items()], "The fitted curve's line")
        f.addRow("Line", _row(self.fit_color, self.fit_width))
        f.addRow("", self.fit_style)
        self.fit_span = PK.Segmented([("Full axis", "plot"), ("Fitted range", "data")],
                                     "Draw the fitted curve over the full axis range (extrapolated past the data), or "
                                     "only over the range fitted, between the first and last points it went through")
        f.addRow("Draw over", self.fit_span)
        short = {"eq": "Equation", "coef": "Values", "p": "p", "r2": "R²", "r": "r"}
        self.fit_show = {k: PK.toggle(short.get(k, lab), lab) for k, lab in F.FIT_SHOW.items()}
        for b in self.fit_show.values():
            b.toggled.connect(self._fit_edited)
        self.fit_show["r"].setToolTip("For a straight line, Pearson's correlation coefficient r (signed like the "
                                      "slope); for other curves, R = √R²")
        self.fit_show["coef"].setToolTip("Each parameter ± its standard error (SE)")
        self.fit_show["p"].setToolTip("Each parameter's p-value against 0")
        f.addRow("Write", PK.toggles_row(list(self.fit_show.values())))
        self.fit_where = QtWidgets.QComboBox()
        for k, lab in F.FIT_WHERE.items():
            self.fit_where.addItem(lab, k)
        self.fit_where.setToolTip("Which corner of the plot the text goes in; Custom: where you dragged it")
        f.addRow("Position", self.fit_where)
        self.fit_digits = QtWidgets.QSpinBox(minimum=1, maximum=10)
        self.fit_digits.setToolTip("Significant figures for the equation and the parameters written on the plot "
                                   "and shown above (the table's values stay rounded to their standard error)")
        f.addRow("Sig. figures", self.fit_digits)
        f = card("Compare with another series", open_=False)
        self.fit_vs = QtWidgets.QComboBox()
        self.fit_vs.setToolTip("Another line to test against: the extra-sum-of-squares F test asks whether one "
                               "curve of this model through both lines fits as well as a curve through each")
        f.addRow(guide_label("Against", self._fit_guide, "stats-relationships.html#curves",
                             "Are two curves different?"), self.fit_vs)
        v.addStretch(1)
        self.fit_degree.valueChanged.connect(self._fit_edited)
        self.fit_line.currentIndexChanged.connect(self._fit_edited)
        self.fit_vs.currentIndexChanged.connect(self._fit_edited)
        self.fit_width.valueChanged.connect(self._fit_edited)
        self.fit_style.currentIndexChanged.connect(self._fit_edited)
        self.fit_where.currentIndexChanged.connect(self._fit_edited)
        self.fit_span.currentIndexChanged.connect(self._fit_edited)
        self.fit_digits.valueChanged.connect(self._fit_edited)
        for e in (self.fit_x0, self.fit_x1):
            e.editingFinished.connect(self._fit_edited)
        use.clicked.connect(self._fit_use_view)
        return scroll_column(w)

    def _show_fit_model(self, model) -> None:
        """Degree only for a polynomial; the chosen model's equation and its help under the selector."""
        self.fit_degree.setEnabled(model == "poly")
        eq = FIT.MODEL_HTML.get(model)
        self.fit_eq.setVisible(bool(eq))
        if eq:
            self.fit_eq.setText(f'{eq}<br><a href="plots.html#fits">How each model works</a>')

    def _fit_guide(self, page: str) -> None:
        """Open a guide's section in the drawer beside the window."""
        self.page.main.open_guide(page)

    def _fit_edited(self, *_) -> None:
        if self._loading or self.spec is None:
            return
        self.spec.update(fit=self.fit.currentData(), fit_degree=self.fit_degree.value(),
                         fit_line=max(0, self.fit_line.currentIndex()),
                         fit_vs=self.fit_vs.currentIndex() - 1,
                         fit_line_name=self.fit_line.currentText(),
                         fit_vs_name=self.fit_vs.currentText() if self.fit_vs.currentIndex() > 0 else "",
                         fit_x=[_opt_float(self.fit_x0.text()), _opt_float(self.fit_x1.text())],
                         fit_width=self.fit_width.value(), fit_style=self.fit_style.currentData(),
                         fit_where=self.fit_where.currentData(),
                         fit_pos=list(self.spec.get("fit_pos") or []) if self.fit_where.currentData() == "custom" else [],
                         fit_span=self.fit_span.currentData(), fit_digits=self.fit_digits.value(),
                         fit_show=[k for k, b in self.fit_show.items() if b.isChecked()])
        self._show_fit_model(self.spec["fit"])
        if self._live():
            self._to_look({k: self.spec[k] for k in ("fit", "fit_degree", "fit_line", "fit_vs", "fit_line_name", "fit_vs_name", "fit_x", *F.FIT_LOOK)})
        else:
            self.draw()
        self._show_fit()

    def _pick_fit_color(self) -> None:
        if self.spec is None:
            return
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.spec.get("fit_color") or F.FIT_LOOK["fit_color"]), self)
        if c.isValid():
            self.spec["fit_color"] = c.name()
            self.fit_color.setIcon(QtGui.QIcon(_swatch(c.name())))
            self._fit_edited()

    def _fit_use_view(self) -> None:
        if self.spec is None:
            return
        lo, hi = (list(self.spec.get("xlim") or []) + [None, None])[:2]
        chart = self.focus_chart
        view = chart.view_range() if self._live() else None
        if view is not None and (lo is None or hi is None):      # a range left to the data: what's in view now
            a, b = view[:2]
            if self.spec.get("xlog") and not getattr(chart, "web", False):
                a, b = 10.0 ** a, 10.0 ** b       # (pyqtgraph's log axis counts in powers of ten)
            kx = float(self.data.get("kx", 1.0) or 1.0)
            lo, hi = a * kx, b * kx
        self.fit_x0.setText("" if lo is None else f"{lo:g}")
        self.fit_x1.setText("" if hi is None else f"{hi:g}")
        self._fit_edited()

    def _show_fit(self) -> None:
        """The lines to pick from, and the result, for this figure and its numbers."""
        if self.spec is None:
            return
        names = F.fit_names(self.spec, self.data)
        keep, vs = F.fit_picks(self.spec, names)
        self.fit_line.blockSignals(True)
        self.fit_line.clear()
        self.fit_line.addItems(names)
        self.fit_line.setCurrentIndex(min(keep, len(names) - 1) if names else -1)
        self.fit_line.blockSignals(False)
        self.fit_vs.blockSignals(True)
        self.fit_vs.clear()
        self.fit_vs.addItems(["None", *names])
        self.fit_vs.setCurrentIndex(vs + 1 if 0 <= vs < len(names) else 0)
        self.fit_vs.blockSignals(False)
        self.fit_result.setText(F.fit_report(self.spec, self.data) if self.spec.get("fit") else
                                "Pick a model to fit: the fitted curve shows on the figure as a red dashed line.")
        got = self._pad_fit() if self.spec.get("fit") else "Pick a model first"
        ok = isinstance(got, dict)
        self.fit_push.setEnabled(ok)
        self.fit_push.setToolTip(("Add a DataPad column with this fit: " + (
            "through the same two columns" if got.get("fit_y") else "worked out again in each row (trial)")
            + ". Its settings open, to choose which number it gives") if ok else "")
        self.fit_push_why.setText("" if ok or not self.spec.get("fit") else got)
        self.fit_push_why.setVisible(bool(self.fit_push_why.text()))

    def _pad_fit(self) -> dict | str:
        """This fit as a DataPad Fit column's settings (padmodel.Column's), or why it can't be one.
        A Scatter's is through the same two columns; a chart of traces' is fitted in each trial."""
        chart, s = self.focus_chart, self.spec
        if not self._live() or chart is None:
            return "Only a chart's fit can go to the DataPad: open the chart itself here"
        out = {"fit": s["fit"], "fit_degree": int(s.get("fit_degree", 1))}
        lo, hi = (list(s.get("fit_x") or []) + [None, None])[:2]
        if chart.kind == "Scatter":
            x, tab = chart.xs.currentData(), self.page.pad_view.tab
            if chart.group:
                return "This plot's points are groups: a DataPad fit goes through the rows themselves"
            if x not in tab.values or x in tab.text:
                return "X isn't a DataPad column of numbers here, so a column can't fit against it"
            got = F.do_fit(s, self.data)
            if got is None:
                return "Nothing is fitted yet"
            _, f, xs = got
            for y in chart.columns.ticked():             # the column whose every row gives this same fit
                if y not in tab.values or y in tab.text:
                    continue
                try:
                    same = FIT.fit(s["fit"], tab.values[x], tab.values[y], out["fit_degree"])
                except (ValueError, RuntimeError, TypeError, np.linalg.LinAlgError):
                    continue
                if same.n == len(xs) and np.allclose(same.params, f.params, rtol=1e-4, atol=1e-12, equal_nan=True):
                    return {**out, "fit_x": x, "fit_y": y}
            return ("This fit leaves out some rows (one group, an X range, or points taken off the plot): "
                    "a DataPad fit goes through every row")
        if chart.kind in ("Response", "Stimulus"):
            k = int(self.data.get("plot", 0) or 0)
            if chart.kind == "Response":
                keys = getattr(chart, "_plot_keys", [])
                if not 0 <= k < len(keys):
                    return "These traces are each scaled to fit: stack them (Layout) to push a fit"
                channel, series = keys[k]
                if series:
                    return "Only a fit of the trace itself can go to the DataPad, not of what's worked out from it"
            else:
                channel = self.page.how()
            if channel not in self.page.names():
                return "The DataPad has no channel for this trace"
            out["channel"] = channel
            if lo is not None or hi is not None:         # the X range, in s from the trial's start, as its window
                kx = float(self.data.get("kx", 1.0) or 1.0)
                src = self.page.pad_view.src
                end = hi / kx if hi is not None else max((src.duration(i) for i in src.trials()), default=0.0)
                start = max(0.0, lo / kx) if lo is not None else 0.0
                if end <= start:
                    return "The X range is empty"
                out["span"] = (start, end)
            return out
        if chart.kind == "Response against stimulus":
            if lo is not None or hi is not None:
                return "A DataPad fit of one channel against another has no X range: clear it to push this fit"
            y, x = chart.cycle_resp.currentText(), self.page.repeats.channel()
            if x in self.page.names() and y in self.page.names():
                return {**out, "channel": y, "fit_x": x}
            return "The DataPad has no channel for one of these axes"
        return "A DataPad column can't fit this kind of chart: its points aren't channels or columns"

    def _push_fit(self) -> None:
        got = self._pad_fit() if self.spec is not None and self.spec.get("fit") else None
        if isinstance(got, dict):
            self.page.show_sub("analysis")
            self.page.pad_view.add_fit(**got)

    # -- a live chart's own settings, as a card of Data ------------------------------------------
    def _borrow_settings(self, chart) -> None:
        """What only the chart sets (a Scatter's Y and X, Exclude points…) as a card of Data, under
        Labels; what Style already sets (Log X/Y, Dot size) left out there."""
        box = getattr(chart, "settings_box", None)
        if box is None or getattr(chart, "hide_settings", False) or not box.layout() or box.layout().rowCount() == 0:
            self._borrowed = None
            return
        lay = chart._side
        self._borrowed = (box, lay.indexOf(box), box.title(), box.styleSheet(), not box.isHidden())
        lay.removeWidget(box)
        c = PK.Card(getattr(chart, "kind", "") or "Chart")
        box.setTitle("")
        box.setStyleSheet("QGroupBox { border: 0; margin: 0; padding: 0; background: transparent; }")
        c.form.addRow(box)
        box.show()
        self._borrowed_card = c
        self._data_lay.insertWidget(1, c)
        self._borrowed_hidden = []
        dups = list(getattr(chart, "logs", {}).values()) + [chart._fields.get("dots")]
        form = box.layout()
        for i in range(form.rowCount()):
            for role in (QtWidgets.QFormLayout.ItemRole.FieldRole, QtWidgets.QFormLayout.ItemRole.SpanningRole):
                it = form.itemAt(i, role)
                if it is None:
                    continue
                w, l = it.widget(), it.layout()
                inside = [w] if w is not None else [l.itemAt(k).widget() for k in range(l.count())] if l else []
                if any(d is not None and (d in inside or any(x is not None and x.isAncestorOf(d) for x in inside))
                       for d in dups):
                    form.setRowVisible(i, False)
                    self._borrowed_hidden.append(i)

    def _return_settings(self, chart) -> None:
        b = getattr(self, "_borrowed", None)
        if not b:
            return
        box, at, title, sheet, shown = b
        form = box.layout()
        for i in self._borrowed_hidden:
            form.setRowVisible(i, True)
        self._borrowed_card.form.removeWidget(box)
        self._data_lay.removeWidget(self._borrowed_card)
        self._borrowed_card.deleteLater()
        box.setTitle(title)
        box.setStyleSheet(sheet)
        try:
            chart._side.insertWidget(at, box)
            box.setVisible(shown)
        except RuntimeError:                     # the chart was closed
            pass
        self._borrowed = None

    def _lend_repeats(self, chart) -> None:
        """A cycle chart's repeats (how long one is, how they're found) as a card of Data too: they
        sit in its settings panel, which isn't shown here."""
        self._repeats_card = None
        rep = getattr(self.page, "repeats", None)
        if rep is None or getattr(chart, "help", "") != "cycles":
            return
        c = self._repeats_card = PK.Card("Repeats")
        c.form.addRow(rep)
        rep.show()
        self._data_lay.insertWidget(2 if getattr(self, "_borrowed", None) else 1, c)

    def _take_back_repeats(self, chart) -> None:
        c = getattr(self, "_repeats_card", None)
        if c is None:
            return
        rep = self.page.repeats
        c.form.removeWidget(rep)
        try:
            chart._side.insertWidget(2, rep)         # back in its settings panel, as the Canvas shows it
        except RuntimeError:                         # the chart was closed: kept for the next one
            rep.setParent(self.page)
            rep.hide()
        self._data_lay.removeWidget(c)
        c.deleteLater()
        self._repeats_card = None

    # -- chart focus --------------------------------------------------------------------------
    def _recolor_list(self) -> None:
        """The Colors tab's list of groups: the series, when the chart open here groups by them."""
        gc = getattr(self.page, "group_colors", None)
        if gc is not None:
            gc.refill_if_changed()

    def focus(self, chart) -> None:
        """Show a chart from the list (chartlist.py) here, big, with its settings."""
        if self.focus_chart is chart:
            self.page.show_sub("singleplot")
            return
        self.leave_focus(switch=False)
        self.focus_chart = chart
        chart.print_preview = True                    # drawn here as its figure prints: lines, fit, text in pt
        chart.installEventFilter(self._preview_sizer)
        self._view_now = None
        self._replacing = []
        self.chart_box.put(chart, chart.look.get("aspect"))
        chart.show()
        self.page.chart_list.select(chart)
        # beside it: Data, Style and Fit (the chart's own settings panel is not shown here)
        self._fig_lay.removeWidget(self.right)
        self.focus_side.addWidget(self.right)
        self.right.show()
        self.right.setCurrentIndex(0)
        self._borrow_settings(chart)
        self._lend_repeats(chart)
        self._hook = lambda: (setattr(self, "_live_stale", True), self._live_soon.start(), self.chart_box.recheck(),
                              self._sync_logs(chart), self._recolor_list()) if self.focus_chart is chart else None
        chart.look_hooks.append(self._hook)           # it redrew: the fitted curve over it again
        self._recolor_list()
        self.focus_title.setText(f"<b>{getattr(chart, 'name', '')}</b> · its settings are on the right")
        self._fill_canvas_buttons()
        self.mode.setCurrentIndex(1)
        try:
            spec = self._live_spec(chart)
        except Exception:
            spec = F.new_spec(kind="curves")
        self.show_spec(spec, live=True)
        self.page.show_sub("singleplot")
        if hasattr(chart, "refresh"):
            chart.refresh()

    def _quick_button(self) -> QtWidgets.QPushButton:
        """Quick charts ▾: a basic chart (Response, Stimulus, the DataPad's Scatter, Bars and
        Histogram, the spike sorting checks), opened here to look at and change."""
        b = QtWidgets.QPushButton("Quick charts")
        b.setToolTip("Open a basic chart here: the response, the stimulus, or a chart of DataPad columns. "
                     "Rasters, rates and phase plots are yours to build in the DataPad")
        menu = QtWidgets.QMenu(b)
        menu.setToolTipsVisible(True)
        menu.aboutToShow.connect(lambda: self._fill_quick(menu))
        b.setMenu(menu)
        return b

    def _active_button(self) -> QtWidgets.QPushButton:
        """Active charts ▾: the charts already made (the chart list), each to open here."""
        b = QtWidgets.QPushButton("Active charts")
        b.setToolTip("The charts you've made: pick one to open it here")
        menu = QtWidgets.QMenu(b)
        menu.setToolTipsVisible(True)
        menu.aboutToShow.connect(lambda: self._fill_active(menu))
        b.setMenu(menu)
        return b

    def _close_chart(self) -> None:
        """The × at the chart's corner: this chart closed (the next one made opens here, if any)."""
        chart = self.focus_chart
        if chart is None:
            return
        self.leave_focus(switch=False)
        self.page.chart_list.close_chart(chart)
        left = list(self.page.chart_list.charts())
        if left:
            self.focus(left[0])

    def showEvent(self, ev):
        super().showEvent(ev)
        self.page.catch_up()                     # trials or channels changed while another page was up

    def _refresh(self) -> None:
        """Refresh: the charts worked out again from the trials, ticks and DataPad as they are now."""
        self.page.chart_list.refresh()               # every chart made, the one shown among them
        self.data_changed()

    def _clear_charts(self) -> None:
        """Clear charts: every chart made, closed, after asking once."""
        n = len(self.page.chart_list.charts())
        if not n:
            return
        B = QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(self, "Clear charts", f"Close {'all ' + str(n) + ' charts' if n > 1 else 'the chart'}?"
                                          " Their settings go with them; the trials and the DataPad stay.",
                                          B.Yes | B.Cancel, B.Cancel) != B.Yes:
            return
        self.leave_focus(switch=False)
        self.page.chart_list.clear_all()

    def _fill_active(self, menu: QtWidgets.QMenu) -> None:
        menu.clear()
        here = list(self.page.chart_list.charts())
        if not here:
            menu.addAction("No charts yet: make one in Quick charts").setEnabled(False)
        for chart in here:
            # its figure's title when it has one (as plain text: a menu shows no <sub>), else its name
            title = re.sub(r"<[^>]*>", "", str((getattr(chart, "look", None) or {}).get("title", "") or "")).strip()
            name = title or getattr(chart, "name", "") or chart.kind
            a = menu.addAction(name.replace("&", "&&"))      # (a lone & would underline the next letter)
            a.setCheckable(True)
            a.setChecked(chart is self.focus_chart)           # the one open here
            a.setToolTip(f"Open this {chart.kind} chart here")
            a.triggered.connect(lambda _=False, ch=chart: self.focus(ch))

    def _fill_quick(self, menu: QtWidgets.QMenu) -> None:
        """A new chart of any kind (the ones made are in Active charts)."""
        from .chartlist import GROUPS, KINDS, TOP
        menu.clear()

        def fill(into, entries):
            for e in entries:
                if isinstance(e, dict):
                    for title, sub in e.items():
                        m = into.addMenu(title)
                        m.setToolTipsVisible(True)
                        fill(m, sub)
                    continue
                c = KINDS[e]
                a = into.addAction(c.kind)
                a.setToolTip(c.tip)
                a.triggered.connect(lambda _=False, k=c.kind: self.open_quick(k, new=True))

        fill(menu, TOP)
        for group, entries in GROUPS.items():
            sub = menu.addMenu(group)
            sub.setToolTipsVisible(True)
            fill(sub, entries)

    def open_quick(self, kind: str, new: bool = False) -> None:
        """A quick chart of this kind, here in chart focus: a new one (new), else the one already
        made, else a new one."""
        chart_list = self.page.chart_list
        chart = None if new else chart_list.first(kind)
        if chart is None:
            chart = chart_list.add(kind)
        if chart is not None:
            self.focus(chart)

    def _sync_logs(self, chart) -> None:
        """Log X or Log Y set in the chart's own settings (the Chart tab): the Figure tab's log boxes show it."""
        for key, box in (("xlog", self.xlog), ("ylog", self.ylog)):
            on = bool(chart.look.get(key))
            if box.isChecked() != on:
                box.blockSignals(True)
                box.setChecked(on)
                box.blockSignals(False)
                if self.spec is not None:
                    self.spec[key] = on
                if isinstance(getattr(self, "_shown", None), dict):
                    self._shown[key] = on             # (so unticking it here counts as a change)

    def _preview_resized(self) -> None:
        """The chart in focus changed size: its print preview (pt on the figure) at the new scale."""
        chart = self.focus_chart
        if chart is not None:
            chart.apply_look()
            self._apply_live()

    def leave_focus(self, switch: bool = True) -> None:
        chart = self.focus_chart
        if chart is None:
            return
        if getattr(self, "_hook", None) in getattr(chart, "look_hooks", []):
            chart.look_hooks.remove(self._hook)
        self._grab(chart, False)
        self.focus_chart = None
        self._recolor_list()                          # the Colors tab: the Trials list's groups again
        chart.print_preview = False                   # back in the list: its screen look
        chart.removeEventFilter(self._preview_sizer)
        chart.apply_look()
        self._return_settings(chart)
        self._take_back_repeats(chart)
        self.focus_side.removeWidget(self.right)
        self._fig_lay.addWidget(self.right)
        self.right.hide()
        self.chart_box.take()
        try:
            self.page.chart_list.hold(chart)         # back in the list
        except RuntimeError:                     # the chart was closed
            pass
        self.mode.setCurrentIndex(0)
        self.data = {}
        self.show_spec(None)
        if switch:
            self.page.show_sub("analysis")

    def _plot_names(self, chart) -> list[str]:
        """What each of a chart's stacked plots is called on its button: its title, else its axis label."""
        names = []
        for k, p in enumerate(chart.plots()):
            item = p.getPlotItem() if hasattr(p, "getPlotItem") else p
            t = getattr(item, "titleLabel", None)
            text = (t.text or "").strip() if t is not None else ""
            if not text:
                try:
                    text = (item.getAxis("left").labelText or "").strip()
                except Exception:
                    text = ""
            names.append(re.sub("<[^>]+>", "", text) or f"plot {k + 1}")
        return names

    def _fill_canvas_buttons(self) -> None:
        """A Send to Canvas button for the chart, or for each of its plots when they're stacked."""
        chart = self.focus_chart
        names = self._plot_names(chart) if chart is not None else []
        if len(names) == 1:
            names = [""]
        if names == self._canvas_names and self._canvas_btns.count():
            return
        self._canvas_names = names
        while self._canvas_btns.count():
            w = self._canvas_btns.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for k, name in enumerate(names or [""]):
            b = QtWidgets.QPushButton(f"Send {name} to Canvas" if name else "Send to Canvas")
            b.setToolTip(f"Put {'the ' + name + ' plot' if name else 'this chart'} on the Figure Canvas, as it looks "
                         "now (its zoom, lines, markers and threshold). To change it later, double-click it there: "
                         "it opens here, and this puts it back in its place")
            b.clicked.connect(lambda _=False, k=k if name else None: self._chart_to_canvas(k))
            self._canvas_btns.addWidget(b)

    def _chart_to_canvas(self, plot: int | None = None) -> None:
        """The chart, as it looks now, straight onto the Figure Canvas (no stop in figure editing).
        `plot`: only that one of its stacked plots (each channel, its dV/dt…)."""
        if self.focus_chart is None:
            return
        n = len(self.focus_chart.plots())
        try:
            if n > 1:                             # stacked plots: a figure of the one asked for (else each)
                figures = [F.from_chart(self.focus_chart, plot=k) for k in ([plot] if plot is not None else range(n))]
            else:
                figures = [F.from_chart(self.focus_chart)]
        except Exception as e:
            QtWidgets.QMessageBox.information(self, "Send to Canvas", f"Can't make a figure of it: {e}")
            return
        name = getattr(self.focus_chart, "name", "")
        canvas = self.page.figure_canvas
        look = getattr(self.focus_chart, "look", None) or {}
        own = {**look, **(look.get("fig") or {})}     # a width or text size you set on the chart is kept
        no_room = False
        for spec, data in figures:
            data["live"] = True                   # sent from the chart itself: double-click it there to come back
            was = next((q for q in self._replacing if q in canvas.panels and q.data.get("chart") == name
                        and q.data.get("plot") == data.get("plot")), None)
            if was is not None:                   # opened from the Canvas: sent again, it takes its figure's place
                spec = F.sent_figure(spec, data, look, was.spec["w_mm"], was.spec["h_mm"])
            else:                                 # new there: two fit side by side, labels a size that prints
                spec = F.sent_figure(spec, data, look, float(own.get("w_mm") or canvas.arriving_width()))
            p = canvas.add_panel(spec, data, linked=False, edited=was)
            no_room = no_room or (was is None and canvas.covered(p))
        self.page.show_sub("plotcanvas")
        if no_room:
            self.page.main.statusBar().showMessage(
                "No room was left on the page, so the new figure lies over others: drag it clear, "
                "make figures smaller, or pick a bigger page.", 12000)

    def _canvas_follow(self) -> None:
        """The Canvas figures this chart was opened from, drawn again from it (when the Canvas is
        out of sight, it does this itself as it's shown)."""
        canvas = getattr(self.page, "figure_canvas", None)
        if canvas is not None and canvas.isVisible():
            canvas.follow_charts()

    def chart_of(self, panel):
        """The chart a Canvas figure was sent from, if it's still here."""
        d = panel.data or {}
        if not (d.get("live") and d.get("chart")):
            return None
        return next((c for c in self.page.chart_list.charts() if getattr(c, "name", "") == d["chart"]), None)

    def reopen_chart(self, panel) -> bool:
        """A Canvas figure double-clicked: if it was sent from a chart that's still here, that chart
        opens, live (Send to Canvas then puts it back in the figure's place). False: no such chart."""
        d = panel.data or {}
        chart = self.chart_of(panel)
        if chart is None:
            return False
        self.focus(chart)
        self._replacing = [q for q in self.page.figure_canvas.panels
                           if (q.data or {}).get("live") and q.data.get("chart") == d["chart"]]
        self.focus_title.setText(f"<b>{chart.name}</b> · from the Canvas: Send to Canvas puts it back in its place")
        self.page.show_sub("singleplot")
        return True

TOOLS = (("select", "Select", "Drag the legend or the fit's numbers to move them; click a title, label or "
                                "legend entry to type over it"),
         ("pan", "Pan", "Drag the plot to move the data (the wheel zooms)"),
         ("zoom", "Zoom box", "Drag a box to zoom to it (Ctrl/⌘-click: back a zoom)"))
# what each card holds, as figure-spec keys: its dot (changed) and its Reset
SECTION_KEYS = {"Labels": ("title", "xlabel", "ylabel"), "Ranges": ("xlim", "ylim", "xlog", "ylog"),
                "Text": F.SECTIONS["text"], "Lines": ("lw", "cap", "err_style", "connect"), "Markers": ("marker", "ms", "fill", "edge", "edge_w"),
                "Bars and shapes": ("shape_fill", "shape_edge", "shape_edge_w"),
                "Smoothing": ("smooth", "smooth_unit", "smooth_method"),
                "Ticks and frame": ("box", "ticks", "axw", "tick_len", "tick_pad", "nticks", "xrot", "grid", "zero"),
                "Figure colors": F.SECTIONS["colors"], "Legend": F.SECTIONS["legend"],
                "Color bar": ("colorbar", "colorbar_labels", "colorbar_text", "colorbar_title")}


def _norm(v):
    """A setting as compared with its starting value: 0, None, False and "" alike; lists by value."""
    if isinstance(v, (list, tuple)):
        return tuple(_norm(x) for x in v)
    if v in (None, False, "", 0, 0.0):
        return None
    return round(v, 6) if isinstance(v, float) else v


SHAPES = [("Fill the window", None), ("4 : 3", 0.75), ("3 : 2", 2 / 3), ("16 : 9", 9 / 16),       # width : height
          ("1 : 1 (square)", 1.0), ("3 : 4 (portrait)", 4 / 3), ("2 : 3 (portrait)", 1.5)]


class _Resized(QtCore.QObject):
    """Calls back (once it has settled) when the widget it watches changes size."""

    def __init__(self, then):
        super().__init__()
        self._timer = QtCore.QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(then)

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.Resize:
            self._timer.start()
        return False


class _AspectBox(QtWidgets.QWidget):
    """Holds the live chart so its main plot has a chosen shape (height / width), centred;
    None fills the box. The chart's bars and other stacked plots share its height, so the
    size is found in a few steps, each measuring what the plot got."""

    def __init__(self):
        super().__init__()
        self.child, self.aspect = None, None
        self._size = None                         # (w, h) of the chart, while shaped
        self._steps = 0
        self.scale = 1.0                          # how much of the room it takes (the wheel, beside the chart)
        self.on_scale = None                      # f(): it was made bigger or smaller
        self.on_close = None                      # f(): the × at the chart's corner
        self.close_btn = QtWidgets.QToolButton(self, text="×")
        self.close_btn.setToolTip("Close this chart")
        self.close_btn.setAutoRaise(True)
        self.close_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setStyleSheet("QToolButton { font-size: 15px; color: palette(placeholder-text); border: none; background: transparent; }"
                                     "QToolButton:hover { color: #c62828; background: rgba(128, 128, 128, 40); border-radius: 4px; }")
        self.close_btn.clicked.connect(lambda: self.on_close is not None and self.on_close())
        self.close_btn.hide()

    def _put_close(self) -> None:
        """The × sits in the chart's top right corner, over it."""
        if self.child is None:
            self.close_btn.hide()
            return
        g = self.child.geometry()
        self.close_btn.move(g.right() - self.close_btn.width() - 3, g.top() + 3)
        self.close_btn.show()
        self.close_btn.raise_()

    def _room(self) -> QtCore.QRect:
        r = self.rect()
        w, h = int(r.width() * self.scale), int(r.height() * self.scale)
        return QtCore.QRect(r.x() + (r.width() - w) // 2, r.y() + (r.height() - h) // 2, w, h)

    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        if not d or self.child is None:
            return super().wheelEvent(ev)
        self.set_scale(self.scale * (1.1 if d > 0 else 1 / 1.1))
        ev.accept()

    def set_scale(self, scale: float) -> None:
        scale = min(1.0, max(0.25, float(scale)))
        if scale != self.scale and self.child is not None:
            k, self.scale = scale / self.scale, scale
            if self.aspect and self.child.width() and self.child.height():
                # the shape it has, bigger or smaller: not found again from scratch (it would jump, then settle)
                self._size = (max(50, int(self.child.width() * k)), max(50, int(self.child.height() * k)))
                self._steps = 4                   # (a last small correction, if its plot's share changed)
                self._place()
            else:
                self._restart()
            if self.on_scale is not None:
                self.on_scale()

    def put(self, w, aspect=None) -> None:
        self.child, self.aspect = w, aspect
        w.setParent(self)
        w.show()
        self._restart()

    def take(self):
        w, self.child = self.child, None
        self.close_btn.hide()
        if getattr(w, "web", False):
            w.set_plot_aspect(None)               # back in the list: its own shape
        return w

    def _web(self) -> bool:
        """A chart drawn in a web page (padcharts): it fills the room and shapes its plot itself."""
        return getattr(self.child, "web", False)

    def set_aspect(self, aspect) -> None:
        if aspect == self.aspect:                 # as it is: left where it's settled
            return
        self.aspect = aspect
        self._restart()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._restart()

    def _restart(self) -> None:
        self._size, self._steps = None, 0
        self._place()

    def _place(self) -> None:
        if self.child is None:
            return
        r = self._room()
        if not self.aspect or self._web():
            self.child.setGeometry(r)
            self._put_close()
            if self._web():
                self.child.set_plot_aspect(self.aspect)
            return
        w, h = self._size or (r.width(), int(r.width() * self.aspect))
        if w > r.width() or h > r.height():       # too big for the room: smaller, the same shape
            k = min(r.width() / w, r.height() / h)
            w, h = int(w * k), int(h * k)
        self.child.setGeometry(QtCore.QRect(r.x() + (r.width() - w) // 2, r.y() + (r.height() - h) // 2, w, h))
        self._put_close()
        if self._steps < 6:                       # once its layout has settled, measure the plot
            QtCore.QTimer.singleShot(80, self._settle)

    def recheck(self) -> None:
        """The chart redrew (its plots may be new): check the shape again."""
        if self.aspect and self.child is not None:
            self._steps = min(self._steps, 3)
            QtCore.QTimer.singleShot(80, self._settle)

    def _settle(self) -> None:
        if self.child is None or not self.aspect or self._web():
            return
        try:
            plot = self.child.plots()[self.child.main_plot()]
        except Exception:
            return
        r = self._room()
        cw, ch, pw_, ph = self.child.width(), self.child.height(), plot.width(), plot.height()
        if not (cw and ch and pw_ and ph):
            return
        target = pw_ * self.aspect
        if abs(ph - target) <= 2:
            return
        self._steps += 1
        share = max(0.15, ph / ch)                # how much of the chart's height the plot gets
        h = ch + (target - ph) / share
        w = cw
        if h > r.height():                        # too tall for the room: narrower instead
            w = int(cw * r.height() / h)
            h = r.height()
        self._size = (max(50, int(w)), max(50, int(h)))
        self._place()


def _row(*ws) -> QtWidgets.QWidget:
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        lay.addWidget(x)
    lay.addStretch(1)
    return w
