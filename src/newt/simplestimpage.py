"""Acquisition › Simple Stimulus: a stimulator box on screen, for teaching labs.

Pick a pulse type (single pulse, pulse pair, train), read the labeled picture, set the
numbers, press Stimulate. A pulse pair can also be sent every few seconds, and it remembers
named presets. Amplitudes that change from stimulus to stimulus are Complex Stimulus's. There
are no protocol plans or response charts: students watch the Record page.

It keeps its own stimulus, separate from Complex Stimulus's, and sends it through the
main window's send_wave, so each stimulus is still a comment and saved with the trial.
"""
from __future__ import annotations

import json
import math
import time

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import style
from .mainparts import LIVE

from . import simplestimulus as SS
from .simplestimulus import DEFAULTS, FIELDS, MARKED, MODES, NAMES, WAVES, time_text
from .stim import Stimulus
from .unitbox import UnitSpinBox, symbol_field

DIM = {style.LIGHT: "#d9822b", style.DARK: "#f0a35a"}


def _repeats_spin() -> QtWidgets.QSpinBox:
    """How many Start repeating sends; 0 shows as "until Stop"."""
    s = QtWidgets.QSpinBox(minimum=0, maximum=10000)
    s.setSpecialValueText("until Stop")
    s.setSuffix(" times")
    s.setKeyboardTracking(False)
    s.setToolTip("How many stimuli Repeat sends before it stops by itself (0 = until Stop)")
    return s


class _Spin(QtWidgets.QDoubleSpinBox):
    """Shows 2.2 rather than 2.200."""

    def textFromValue(self, v: float) -> str:
        return f"{v:.{self.decimals()}f}".rstrip("0").rstrip(".") or "0"


def level_families(units: str, k: float) -> list:
    """Units a stimulus level can be typed in: the stimulator's units ([stimulator] units,
    `k` of them to a volt) with any prefix, or volts at the output (mV, V)."""
    return [(units, 1.0)] + ([("V", k)] if units != "V" else [])


def set_level_units(box: UnitSpinBox, units: str, k: float, top: float = 1e5) -> None:
    """A level box in the stimulator's units: ±top volts' worth, as finely as a mV. A bare number
    typed is in those units (in volts, in the unit shown: 200 in a box showing mV is 200 mV)."""
    box.blockSignals(True)
    box.setDecimals(3 + max(0, math.ceil(-math.log10(k) - 1e-9)) if k < 1 else 3)
    box.setRange(-top * k, top * k)
    box.setSingleStep(0.1 * k)
    box.set_unit(units, level_families(units, k))
    box.bare = units if units != "V" else ""    # 10 typed is 10 µA, even while 1 A shows; volts: the unit shown
    box.blockSignals(False)


def level_spin(units: str, k: float, tip: str, top: float = 1e5) -> UnitSpinBox:
    """A level box (see set_level_units) in the page's larger type: takes 500 mV, 2 µA, 1 V."""
    s = UnitSpinBox(-top * k, top * k, units, level_families(units, k))
    set_level_units(s, units, k, top)
    return _big(s, tip)


def unit_spin(lo, hi, decimals, unit, tip) -> UnitSpinBox:
    """A number box with a unit, in the page's larger type: takes 2 kHz as well as 2000 Hz."""
    return _big(UnitSpinBox(lo, hi, unit, decimals=decimals), tip)


def _big(s, tip):
    s.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)   # steps scale with the value
    s.setKeyboardTracking(False)
    s.setMinimumWidth(110)
    s.setToolTip(tip)
    f = s.font()
    f.setPointSizeF(f.pointSizeF() * 1.15)
    s.setFont(f)
    return s


def _spin(lo, hi, decimals, suffix, tip):
    s = _Spin(minimum=lo, maximum=hi, decimals=decimals)
    s.setSuffix(f" {suffix}" if suffix else "")
    s.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)   # steps scale with the value
    s.setKeyboardTracking(False)
    s.setMinimumWidth(110)
    s.setToolTip(tip)
    f = s.font()
    f.setPointSizeF(f.pointSizeF() * 1.15)
    s.setFont(f)
    return s


class TimeSpin(UnitSpinBox):
    """A time box that takes "10 s" and "10 ms" as typed: two different times. value() stays
    in the box's own unit (`unit`: ms or s). It shows ms under a second and s from there, and
    a bare number is in the unit shown."""

    def __init__(self, lo, hi, decimals, unit, tip):
        super().__init__(lo, hi, unit, decimals=decimals)
        self.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        self.setToolTip(f"{tip} (type the unit to change it: 10 ms, 10 s)")

    def _best_unit(self, v: float) -> str:
        return "s" if abs(v) >= self._convert("s") * (1 - 1e-9) else "ms"


def _time_spin(lo, hi, decimals, unit, tip):
    """A time box in the page's larger type (see _spin)."""
    s = TimeSpin(lo, hi, decimals, unit, tip)
    s.setMinimumWidth(110)
    f = s.font()
    f.setPointSizeF(f.pointSizeF() * 1.15)
    s.setFont(f)
    return s


class PulseDiagram(QtWidgets.QWidget):
    """The pulse type drawn with its settings labeled, in the colors of the boxes below."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.mode, self.labels, self.colors = "single", {}, ("#1a5fd0", "#d9822b", "#5c6370", "#c9ced6")
        self.pad = 0          # px kept clear on the left for the amplitude label (narrow copies)

    def show_values(self, mode: str, labels: dict, colors: tuple) -> None:
        self.mode, self.labels, self.colors = mode, labels, colors
        self.update()

    def paintEvent(self, ev):
        wave, dim, text, axis = (QtGui.QColor(c) for c in self.colors)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        base, top = h - max(42, round(0.16 * h)), max(34, round(0.16 * h))   # room around a tall picture
        squarish = h > 200 and w < 2.4 * h         # wider pulses, so they aren't tall slivers
        lab = self.labels
        if self.mode in WAVES:
            self._paint_wave(p, w, top, base, wave, dim, axis)
            p.end()
            return
        p.setPen(QtGui.QPen(axis, 1))
        p.drawLine(16, base, w - 16, base)
        # where the pulses are, as (x0, x1) in pixels
        X = lambda f: self.pad + f * (w - self.pad)
        if self.mode == "single":
            xs = [(X(0.34), X(0.66))] if squarish else [(X(0.42), X(0.55))]
        elif self.mode == "pair":
            xs = ([(X(0.24), X(0.40)), (X(0.62), X(0.78))] if squarish
                  else [(X(0.28), X(0.36)), (X(0.62), X(0.70))])
        else:
            xs = [(X(0.2 + i * 0.13), X(0.2 + i * 0.13 + 0.03)) for i in range(5)]
        path = QtGui.QPainterPath(QtCore.QPointF(16, base))
        for x0, x1 in xs:
            for x, y in ((x0, base), (x0, top), (x1, top), (x1, base)):
                path.lineTo(x, y)
        path.lineTo(w - 16, base)
        p.setPen(QtGui.QPen(wave, 3))
        p.drawPath(path)

        bold = QtGui.QFont(self.font())
        bold.setBold(True)
        p.setFont(bold)

        def arrow(x0, y0, x1, y1):
            _arrow(p, dim, x0, y0, x1, y1)

        def label(x, y, s, align):
            p.setPen(dim)
            r = QtCore.QRectF(x - 200, y - 10, 400, 20)
            if align == "right":
                r = QtCore.QRectF(x - 400, y - 10, 400, 20)
            flag = {"right": QtCore.Qt.AlignmentFlag.AlignRight, "center": QtCore.Qt.AlignmentFlag.AlignHCenter}[align]
            p.drawText(r, flag | QtCore.Qt.AlignmentFlag.AlignVCenter, s)

        x0, x1 = xs[0]
        ax = x0 - 18
        arrow(ax, top, ax, base)
        label(ax - 8, (top + base) / 2, lab.get("amp", ""), "right")
        if self.mode == "single":
            arrow(x0, base + 16, x1, base + 16)
            label((x0 + x1) / 2, base + 31, lab.get("width", ""), "center")
        else:
            nx0 = xs[1][0]
            arrow(x0, base + 16, nx0, base + 16)
            label((x0 + nx0) / 2, base + 31, lab.get("gap", ""), "center")
            p.setPen(QtGui.QPen(text))
            p.setFont(self.font())
            p.drawText(QtCore.QRectF(x0 - 60, top - 22, x1 - x0 + 120, 18),
                       QtCore.Qt.AlignmentFlag.AlignHCenter, lab.get("width", ""))
        if self.mode == "train":
            p.setFont(bold)
            p.setPen(QtGui.QPen(dim, 2))
            y = top - 10
            p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(xs[1][0], y + 5), QtCore.QPointF(xs[1][0], y),
                                            QtCore.QPointF(xs[-1][1], y), QtCore.QPointF(xs[-1][1], y + 5)]))
            label((xs[1][0] + xs[-1][1]) / 2, y - 12, lab.get("count", ""), "center")
        p.end()


def _arrow(p, dim, x0, y0, x1, y1):
    p.setPen(QtGui.QPen(dim, 2))
    p.drawLine(QtCore.QPointF(x0, y0), QtCore.QPointF(x1, y1))
    line = QtCore.QLineF(x0, y0, x1, y1)
    for a, b in ((line.p1(), line.p2()), (line.p2(), line.p1())):
        v = QtCore.QLineF(a, b).unitVector()
        d = QtCore.QPointF(v.dx() * 7, v.dy() * 7)
        n = QtCore.QPointF(-d.y() * 0.5, d.x() * 0.5)
        p.setBrush(dim)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.drawPolygon(QtGui.QPolygonF([a, a + d + n, a + d - n]))


def _paint_wave(self, p, w, top, base, wave, dim, axis):
    """A sine or triangle wave: 3 cycles drawn, amplitude from the middle line to a peak,
    the frequency over one cycle, the duration under the whole wave."""
    import math
    mid = (top + base) / 2
    X = lambda f: self.pad + f * (w - self.pad)
    x0, x1 = X(0.18), X(0.88)
    cyc = (x1 - x0) / 3
    p.setPen(QtGui.QPen(axis, 1))
    p.drawLine(QtCore.QPointF(16, mid), QtCore.QPointF(w - 16, mid))
    amp = mid - top
    path = QtGui.QPainterPath(QtCore.QPointF(16, mid))
    path.lineTo(x0, mid)
    for i in range(121):
        ph = i / 120 * 3                       # cycles
        if self.mode == "sine":
            y = math.sin(2 * math.pi * ph)
        else:
            f = ph % 1
            y = 4 * f if f < 0.25 else (2 - 4 * f if f < 0.75 else 4 * f - 4)
        path.lineTo(x0 + ph * cyc, mid - y * amp)
    path.lineTo(w - 16, mid)
    p.setPen(QtGui.QPen(wave, 3))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    bold = QtGui.QFont(self.font())
    bold.setBold(True)
    p.setFont(bold)
    lab = self.labels
    ax = x0 + cyc / 4                          # the first peak
    _arrow(p, dim, ax, top, ax, mid)
    p.setPen(dim)
    p.drawText(QtCore.QRectF(x0 - 410, (top + mid) / 2 - 10, 400, 20),
               QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, lab.get("amp", ""))
    # one cycle, peak to peak, above the wave
    y = top - 10
    p.setPen(QtGui.QPen(dim, 2))
    a, b = x0 + cyc * 1.25, x0 + cyc * 2.25
    p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(a, y + 5), QtCore.QPointF(a, y),
                                    QtCore.QPointF(b, y), QtCore.QPointF(b, y + 5)]))
    p.setPen(dim)
    p.drawText(QtCore.QRectF((a + b) / 2 - 200, y - 22, 400, 18), QtCore.Qt.AlignmentFlag.AlignHCenter,
               lab.get("freq", ""))
    _arrow(p, dim, x0, base + 16, x1, base + 16)
    p.setPen(dim)
    p.drawText(QtCore.QRectF((x0 + x1) / 2 - 200, base + 21, 400, 20), QtCore.Qt.AlignmentFlag.AlignHCenter,
               lab.get("dur", ""))


PulseDiagram._paint_wave = _paint_wave


class ShapeButton(QtWidgets.QPushButton):
    """A kind of stimulus in the gallery: a small drawing of its shape over its name."""

    W, H = 60, 24                    # the drawing, px
    PULSES = {"single": ((20, 40),), "pair": ((12, 22), (38, 48)),
              "train": ((8, 14), (20, 26), (32, 38), (44, 50))}

    def __init__(self, key: str, name: str):
        super().__init__(name, checkable=True)
        self.setObjectName("stimShape")
        self.key = key
        self.colors = ("#5c6370", "#1a5fd0")       # not picked, picked
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setFixedWidth(124)
        self.setMinimumHeight(58)

    def set_colors(self, plain: str, picked: str) -> None:
        self.colors = (plain, picked)
        self.update()

    def _path(self) -> QtGui.QPainterPath:
        w, h = self.W, self.H
        path = QtGui.QPainterPath()
        if self.key in WAVES:
            for i in range(61):
                ph = i / 60 * 2                    # cycles
                y = math.sin(2 * math.pi * ph)
                if self.key == "triangle":
                    y = 2 / math.pi * math.asin(max(-1.0, min(1.0, y)))
                pt = QtCore.QPointF(i / 60 * w, h / 2 - y * (h / 2 - 2))
                path.lineTo(pt) if i else path.moveTo(pt)
            return path
        path.moveTo(0, h - 2)
        for a, b in self.PULSES[self.key]:
            for x, y in ((a, h - 2), (a, 2), (b, 2), (b, h - 2)):
                path.lineTo(x, y)
        path.lineTo(w, h - 2)
        return path

    def paintEvent(self, ev):
        opt = QtWidgets.QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = ""
        p = QtWidgets.QStylePainter(self)
        p.drawControl(QtWidgets.QStyle.ControlElement.CE_PushButton, opt)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        color = QtGui.QColor(self.colors[1 if self.isChecked() else 0])
        font = QtGui.QFont(self.font())
        font.setBold(self.isChecked())
        p.setFont(font)
        line = QtGui.QFontMetrics(font).height()
        y = (self.height() - self.H - 6 - line) / 2
        p.setPen(color)
        p.drawText(QtCore.QRectF(0, y + self.H + 6, self.width(), line),
                   QtCore.Qt.AlignmentFlag.AlignCenter, self.text())
        p.translate((self.width() - self.W) / 2, y)
        p.setPen(QtGui.QPen(color, 2))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawPath(self._path())
        p.end()


class SimpleStimPage(QtWidgets.QWidget):
    changed = QtCore.Signal()        # a setting changed (the Record page's docked stimulator follows)
    state_changed = QtCore.Signal()  # sent one, or started or stopped repeating

    def __init__(self, main):
        super().__init__()
        self.main = main
        self._mode = style.LIGHT
        self.sent = 0
        self.repeating = False
        self.rep_sent = 0                # how many this run of repeating has sent
        self.timer = QtCore.QTimer(self, timeout=self._tick)
        self.timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)
        self.state_timer = QtCore.QTimer(self, interval=300, timeout=self._refresh)
        saved = self._load_settings()

        # ---- left: the gallery of shapes, then the picture over its settings -------------
        left = QtWidgets.QWidget()
        lh = QtWidgets.QHBoxLayout(left)
        lh.setContentsMargins(20, 16, 20, 16)
        lh.setSpacing(14)
        gallery = QtWidgets.QVBoxLayout()
        gallery.setSpacing(8)
        self.mode_group = QtWidgets.QButtonGroup(self)
        self.mode_buttons = {}
        for key, name in MODES:
            b = ShapeButton(key, name)
            self.mode_group.addButton(b)
            self.mode_buttons[key] = b
            gallery.addWidget(b, 1)
        lh.addLayout(gallery)
        lv = QtWidgets.QVBoxLayout()
        lv.setSpacing(14)
        lh.addLayout(lv, 1)
        self.name = symbol_field(QtWidgets.QLineEdit())       # 10kOhm 1uF shows as 10kΩ 1µF
        self.name.setPlaceholderText("Optional")
        self.name.setFixedWidth(160)
        self.name.setToolTip("Replaces the kind of stimulus in its groups' names: Step 5 V named Big is Big 5 V. "
                             "Empty: Newt names it")

        self.diagram = PulseDiagram()
        self.diagram.pad = 40            # room for the amplitude label in a narrower window
        self.diagram_box = QtWidgets.QFrame()
        self.diagram_box.setObjectName("simpleDiagram")
        db = QtWidgets.QVBoxLayout(self.diagram_box)
        db.setContentsMargins(8, 8, 8, 4)
        db.addWidget(self.diagram)
        lv.addWidget(self.diagram_box, 1)          # the picture takes all the height there is

        units, k = main.cfg.stim_units or "V", main.cfg.stim_scale or 1.0
        self.level = level_spin(units, k, "How strong each pulse is")
        self.width = _time_spin(0.01, 10000, 3, "ms", "How long each pulse lasts")
        self.interval = _time_spin(0.1, 100000, 2, "ms", "From the start of the first pulse to the start of the second")
        self.rate = unit_spin(0.01, 5000, 2, "Hz", "Pulses per second in the train")
        self.freq = unit_spin(0.01, 2500, 2, "Hz", "Cycles per second")
        self.dur = _time_spin(1, 600000, 1, "ms", "How long the wave lasts")
        self.offset = level_spin(units, k, "A steady level the whole stimulus sits on (0 = none)")
        self.pre = _time_spin(0, 600000, 2, "ms", "Before the stimulus starts and, the same again, after it "
                              "ends, at the offset level. Each stimulus is saved as a trial from the start of "
                              "Pre/Post stim to its end")
        self.post = _time_spin(0, 600000, 2, "ms", "The same as Pre/Post stim (not shown)")
        self.count = QtWidgets.QSpinBox(minimum=2, maximum=1000)
        self.count.setKeyboardTracking(False)
        self.count.setMinimumWidth(110)
        self.count.setFont(self.level.font())
        self.count.setToolTip("How many pulses in the train")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        self.field_labels = {}
        for col, (key, name, w) in enumerate((("pre", "Pre/Post stim", self.pre), ("level", "Amplitude", self.level), ("width", "Width", self.width),
                                               ("interval", "Interval", self.interval), ("rate", "Rate", self.rate),
                                               ("count", "Pulses", self.count), ("freq", "Frequency", self.freq),
                                               ("dur", "Duration", self.dur), ("offset", "Offset", self.offset),
                                               ("post", "Post-stim", self.post))):
            lab = QtWidgets.QLabel(name)
            self.field_labels[key] = lab
            w.setMinimumWidth(102)                  # a train's six fit without widening the window
            grid.addWidget(lab, 0, col)
            grid.addWidget(w, 1, col)
        grid.setColumnStretch(10, 1)
        lv.addLayout(grid)

        # Every and Repeats are for Pulse pair only: every other stimulus goes out once per Start,
        # with the buffer before and after it (amplitudes that change from trial to trial are
        # Complex Stimulus's)
        self.send_row = QtWidgets.QWidget()
        send = QtWidgets.QHBoxLayout(self.send_row)
        send.setContentsMargins(0, 0, 0, 0)
        send.setSpacing(10)
        send.addWidget(QtWidgets.QLabel("<b>Start repeating</b> sends one every"))
        self.every = _time_spin(0.05, 3600, 2, "s", "From the start of one stimulus to the start of the next")
        self.every.setMinimumWidth(90)
        send.addWidget(self.every)
        self.repeats = _repeats_spin()
        self.repeats.setMinimumWidth(110)
        self.repeats.setFont(self.level.font())
        send.addWidget(self.repeats)
        send.addStretch(1)
        keep = self.send_row.sizePolicy()          # its place is kept, so the picture stays the same size
        keep.setRetainSizeWhenHidden(True)
        self.send_row.setSizePolicy(keep)
        last = QtWidgets.QHBoxLayout()             # the name, and a Pulse pair's repeating
        last.setSpacing(10)
        last.addWidget(QtWidgets.QLabel("Custom stimulus name"))
        last.addWidget(self.name)
        last.addSpacing(14)
        last.addWidget(self.send_row, 1)
        lv.addLayout(last)
        # The buffer saved before and after each stimulus, outside it: always 0 now. Pre/Post stim
        # is the one setting (part of what's sent, so an offset holds through it). These stay for
        # what reads them and for saved settings. `windows` is no longer read here (Simple
        # on the run bar always saves each stimulus as a trial); it stays for the web front end.
        self.windows = QtWidgets.QCheckBox("Save around each stimulus", self)
        self.windows.setToolTip("Save each stimulus as its own trial")
        # the buffer: acquired before each stimulus starts and, the same again, after it ends.
        # Saved settings still carry `after`, the same as `before`, for the web front end.
        self.before = _time_spin(0, 60000, 1, "ms", "Acquired before each stimulus starts, and after it ends")
        for w in (self.windows, self.before):
            w.setParent(self)
            w.hide()

        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        lv.addWidget(self.message)

        # ---- right: buttons, state, what was sent, presets -----------------------------
        right = QtWidgets.QWidget()
        right.setObjectName("simpleSide")
        right.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        right.setFixedWidth(310)
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(16, 16, 16, 16)
        rv.setSpacing(10)
        self.btn_fire = QtWidgets.QPushButton("Stimulate")
        self.btn_fire.setObjectName("start")
        self.btn_fire.setMinimumHeight(48)
        f = self.btn_fire.font()
        f.setPointSizeF(f.pointSizeF() * 1.3)
        self.btn_fire.setFont(f)
        self.btn_fire.setToolTip("Send the stimulus once")
        rv.addWidget(self.btn_fire)
        row = QtWidgets.QHBoxLayout()
        self.btn_repeat = QtWidgets.QPushButton("Start repeating")
        self.btn_repeat.setToolTip("Send the stimulus every few seconds, as many times as set (or until Stop)")
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.btn_stop.setToolTip("Stop sending and set the output to 0 V (Esc)")
        row.addWidget(self.btn_repeat, 1)
        row.addWidget(self.btn_stop, 1)
        rv.addLayout(row)
        self.lamp = QtWidgets.QLabel()
        self.lamp.setWordWrap(True)
        rv.addWidget(self.lamp)

        rv.addWidget(self._heading("Sent"))
        self.log = QtWidgets.QListWidget()
        self.log.setToolTip("Each stimulus is also a comment on the recording")
        self.log.setMinimumHeight(120)
        rv.addWidget(self.log, 1)

        rv.addWidget(self._heading("Presets"))
        self.presets = QtWidgets.QListWidget()
        self.presets.setToolTip("Click a preset to load its settings")
        self.presets.setMaximumHeight(130)
        rv.addWidget(self.presets)
        prow = QtWidgets.QHBoxLayout()
        self.btn_save_preset = QtWidgets.QPushButton("Save as preset…")
        self.btn_del_preset = QtWidgets.QPushButton("Delete")
        prow.addWidget(self.btn_save_preset)
        prow.addWidget(self.btn_del_preset)
        prow.addStretch(1)
        rv.addLayout(prow)
        self.output_note = QtWidgets.QLabel()
        self.output_note.setWordWrap(True)
        self.output_note.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.output_note.linkActivated.connect(lambda *_: main.tabs.show_tab("stim"))
        rv.addWidget(self.output_note)

        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(left, 1)
        outer.addWidget(right)

        # ---- values and signals -----------------------------------------------------
        self._set_values(saved)
        self._fill_presets()
        self.mode_group.buttonClicked.connect(lambda *_: self._changed())
        for w in (self.level, self.width, self.interval, self.rate, self.every, self.freq, self.dur, self.offset, self.before, self.pre, self.post):
            w.valueChanged.connect(self._changed)
        self.count.valueChanged.connect(self._changed)
        self.repeats.valueChanged.connect(self._changed)
        self.windows.toggled.connect(self._changed)
        self.name.editingFinished.connect(self._changed)
        self.btn_fire.clicked.connect(self.fire)
        self.btn_repeat.clicked.connect(self.start_repeat)
        self.btn_stop.clicked.connect(main.stop_stimulus)       # stops this page's repeating too (halt)
        self.presets.itemClicked.connect(self._preset_picked)
        self.btn_save_preset.clicked.connect(self._save_preset)
        self.btn_del_preset.clicked.connect(self._delete_preset)
        self._changed()

    @staticmethod
    def _heading(text: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(f"<b>{text.upper()}</b>")
        lab.setContentsMargins(0, 6, 0, 0)
        return lab

    # -- settings ------------------------------------------------------------------------
    def _load_settings(self) -> dict:
        try:
            d = json.loads(self.main.settings.value("simple_stim", "") or "{}")
        except (ValueError, TypeError):
            d = {}
        return {**DEFAULTS, **{k: v for k, v in d.items() if k in DEFAULTS}}

    def values(self) -> dict:
        return dict(mode=self.mode(), level=self.level.value(), width=self.width.value(),
                    interval=self.interval.value(), rate=self.rate.value(), count=self.count.value(),
                    every=self.every.value(), freq=self.freq.value(), dur=self.dur.value(),
                    offset=self.offset.value(), windows=self.windows.isChecked(), before=self.before.value(),
                    after=self.before.value(), repeats=self.repeats.value(), pre=self.pre.value(),
                    post=self.post.value(), name=self.name.text().strip())

    def undo_put(self, d: dict) -> None:
        """The settings as `d` (a values()) has them, for Undo."""
        self._set_values(d)
        self._changed()

    def _set_values(self, d: dict) -> None:
        d = {**DEFAULTS, **d}
        widgets = (self.level, self.width, self.interval, self.rate, self.count, self.every,
                   self.freq, self.dur, self.offset,
                   self.windows, self.before, self.repeats, self.pre, self.post)
        for w in widgets:
            w.blockSignals(True)
        self.mode_buttons.get(d["mode"], self.mode_buttons["single"]).setChecked(True)
        self.level.setValue(float(d["level"]))
        self.width.setValue(float(d["width"]))
        self.interval.setValue(float(d["interval"]))
        self.rate.setValue(float(d["rate"]))
        self.count.setValue(int(d["count"]))
        self.every.setValue(float(d["every"]))
        self.freq.setValue(float(d["freq"]))
        self.dur.setValue(float(d["dur"]))
        self.offset.setValue(float(d["offset"]))
        self.windows.setChecked(bool(d["windows"]))
        self.before.setValue(float(d["before"]))
        self.repeats.setValue(int(d["repeats"]))
        self.pre.setValue(float(d["pre"]))
        self.post.setValue(float(d["post"]))
        self.name.setText(str(d.get("name", "")))
        for w in widgets:
            w.blockSignals(False)

    def units_changed(self, old_k: float) -> None:
        """The stimulator's units changed (Setup ▸ Stimulus units): the level boxes take the new
        ones, keeping the volts they send (10 V shown as 10 µA through 1 MΩ)."""
        cfg = self.main.cfg
        units, k = cfg.stim_units or "V", cfg.stim_scale or 1.0
        for box in (self.level, self.offset):
            volts = box.value() / (old_k or 1.0)
            set_level_units(box, units, k)
            box.blockSignals(True)
            box.setValue(volts * k)
            box.blockSignals(False)
        self._changed()

    def mode(self) -> str:
        return next((k for k, b in self.mode_buttons.items() if b.isChecked()), "single")

    def repeats_on(self) -> bool:
        """Every and Repeats apply to Pulse pair only."""
        return self.mode() == "pair"

    def run_repeats(self) -> int:
        """How many Start sends: Pulse pair, Repeats (0 = until Stop); anything else, one."""
        return self.repeats.value() if self.repeats_on() else 1

    def buffer_ms(self) -> float:
        """Acquired before each stimulus starts, and the same after it ends, outside what's sent:
        none (Pre/Post stim is part of the stimulus)."""
        return 0.0

    def pre_post_ms(self) -> float:
        """Pre/Post stim: before the stimulus and, the same again, after it."""
        return self.pre.value()

    def stim_seconds(self) -> float:
        try:
            return len(self.stimulus().waveform(self.main.cfg.stim_rate)) / float(self.main.cfg.stim_rate)
        except (ValueError, ZeroDivisionError):
            return 0.0

    def spacing_s(self) -> float:
        """Start to start: Pulse pair, Every; otherwise the stimulus with a buffer each side,
        so one's after and the next one's before don't overlap."""
        if self.repeats_on():
            return self.every.value()
        return self.stim_seconds() + 2 * self.buffer_ms() / 1000 + 0.05

    # -- the stimulus ----------------------------------------------------------------------
    def stimulus(self) -> Stimulus:
        """What Stimulate sends, in volts at the output (simplestimulus.stimulus)."""
        return SS.stimulus(self.values(), self.main.cfg.stim_scale or 1.0)

    def _shape(self) -> Stimulus:
        """A pulse, two, a train, or a wave, before the offset."""
        return SS.shape(self.values(), self.main.cfg.stim_scale or 1.0)

    def describe(self) -> str:
        return SS.describe(self.values(), self.main.cfg.stim_units or "V")

    def _changed(self, *_):
        mode = self.mode()
        widgets = {"level": self.level, "width": self.width, "interval": self.interval, "rate": self.rate,
                   "count": self.count, "freq": self.freq, "dur": self.dur, "offset": self.offset,
                   "pre": self.pre, "post": self.post}
        for key, w in widgets.items():
            w.setVisible(key in FIELDS[mode])
            self.field_labels[key].setVisible(key in FIELDS[mode])
        for w, v in ((self.post, self.pre.value()), (self.before, 0.0)):
            if w.value() != v:                  # post-stim follows Pre/Post stim; no buffer outside it
                w.blockSignals(True)
                w.setValue(v)
                w.blockSignals(False)
        self.send_row.setVisible(self.repeats_on())
        self.btn_repeat.setVisible(self.repeats_on())
        self.main.settings.setValue("simple_stim", json.dumps(self.values()))
        self._draw()
        self.changed.emit()
        try:
            self.stimulus().waveform(self.main.cfg.stim_rate)
            self.show_message("")
        except ValueError as e:
            self.show_message(str(e), error=True)

    def _draw(self) -> None:
        units, mode = self.main.cfg.stim_units or "V", self.mode()
        labels = {"amp": f"Amplitude {self.level.value():g} {units}", "width": f"Width {time_text(self.width.value())}"}
        if mode == "pair":
            labels["gap"] = f"Interval {time_text(self.interval.value())} (start to start)"
        elif mode == "train":
            labels["gap"] = f"{1000 / self.rate.value():.4g} ms → {self.rate.value():g} Hz"
            labels["count"] = f"{self.count.value()} pulses"
        elif mode in WAVES:
            labels.update(freq=f"{self.freq.value():g} Hz", dur=f"Duration {time_text(self.dur.value())}")
        t = style.tokens(self._mode)
        self.diagram.show_values(mode, labels, (t["focus"], DIM[self._mode], t["subtle"], t["field_border"]))
        # the boxes whose values are labeled in orange on the picture get an orange mark
        for key, lab in self.field_labels.items():
            lab.setText(f"<span style='color:{DIM[self._mode]}'>■</span> {NAMES[key]}" if key in MARKED[mode]
                        else NAMES[key])

    # -- sending -------------------------------------------------------------------------
    def fire(self) -> bool:
        main = self.main
        if main.protocol_runner.running:
            self.show_message("A protocol is running on Complex Stimulus; stop it first.", error=True)
            return False
        if main.repeating:
            main.set_repeat(False)
        if main.stim_out is not None and main.stim_out.busy:
            self.show_message("The previous stimulus is still running.", error=True)
            return False
        s = self.stimulus()
        try:
            wave = s.waveform(main.cfg.stim_rate)
        except ValueError as e:
            self.show_message(str(e), error=True)
            return False
        desc = self.describe()
        if not main.send_wave(wave, desc, s):
            self.show_message(main.statusBar().currentMessage().lstrip("⚠ "), error=True)
            return False
        self.sent += 1
        self.log.insertItem(0, f"#{self.sent}   {desc}   {time.strftime('%H:%M:%S')}")
        while self.log.count() > 200:
            self.log.takeItem(self.log.count() - 1)
        self.show_message("")
        if self.repeating:
            self.rep_sent += 1
        self.state_changed.emit()
        return True

    def start_repeat(self) -> None:
        if self.repeating:
            return
        self.repeating = True
        self.rep_sent = 0
        if not self.fire():
            self.repeating = False
            return
        if self._all_sent():
            return
        self.timer.start(int(self.spacing_s() * 1000))
        self._refresh()
        self.state_changed.emit()

    def _tick(self) -> None:
        if self.main.stim_out is not None and self.main.stim_out.busy:
            self.show_message("Skipped one: the previous stimulus was still running. "
                              "Send them further apart.", error=True)
            return
        if not self.fire():
            self.halt()
            return
        if self._all_sent():
            return
        if self.timer.interval() != int(self.spacing_s() * 1000):
            self.timer.setInterval(int(self.spacing_s() * 1000))

    def _all_sent(self) -> bool:
        """Stop once this run has sent as many as Repeats asks for (0 = until Stop)."""
        n = self.run_repeats()
        if not self.repeating or not n or self.rep_sent < n:
            return False
        self.halt()
        self.show_message(f"Sent {n}: done." if n > 1 else "Sent.")
        return True

    def halt(self) -> None:
        """Stop repeating (the main window's stop_stimulus calls this, so Esc works here)."""
        self.repeating = False
        self.timer.stop()
        self._refresh()
        self.state_changed.emit()

    # -- presets -------------------------------------------------------------------------
    def _saved_presets(self) -> list[dict]:
        try:
            out = json.loads(self.main.settings.value("simple_stim_presets", "") or "[]")
            return [p for p in out if isinstance(p, dict) and p.get("name")]
        except (ValueError, TypeError):
            return []

    def _fill_presets(self) -> None:
        self.presets.clear()
        for p in self._saved_presets():
            self.presets.addItem(p["name"])
        if not self.presets.count():
            item = QtWidgets.QListWidgetItem("No presets yet")
            item.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            self.presets.addItem(item)
        self.btn_del_preset.setEnabled(bool(self._saved_presets()))

    def _preset_picked(self, item) -> None:
        p = next((p for p in self._saved_presets() if p["name"] == item.text()), None)
        if p is not None:
            self.halt()
            self._set_values(p.get("values", {}))
            self._changed()
            self.show_message(f"Loaded “{p['name']}”")

    def _save_preset(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "Save preset", "Name:",
                                                  text=f"{dict(MODES)[self.mode()]} {self.describe()}")
        name = name.strip()
        if not ok or not name:
            return
        presets = [p for p in self._saved_presets() if p["name"] != name]
        presets.append({"name": name, "values": self.values()})
        self.main.settings.setValue("simple_stim_presets", json.dumps(presets))
        self._fill_presets()

    def _delete_preset(self) -> None:
        item = self.presets.currentItem()
        if item is None or not item.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled:
            self.show_message("Click a preset first, then Delete.")
            return
        presets = [p for p in self._saved_presets() if p["name"] != item.text()]
        self.main.settings.setValue("simple_stim_presets", json.dumps(presets))
        self._fill_presets()

    # -- state ---------------------------------------------------------------------------
    def show_message(self, text: str, error: bool = False) -> None:
        t = style.tokens(self._mode)
        self.message.setStyleSheet(f"color: {t['error'] if error else t['muted']}")
        self.message.setText(text)

    def last_sent(self) -> str:
        return self.log.item(0).text() if self.log.count() else ""

    def state(self) -> tuple[str, bool]:
        """(what the stimulator is doing or what's missing, whether it can send now)."""
        main = self.main
        backend = getattr(main, "backend", None)
        live = main.mode == LIVE and backend is not None and backend.running
        protocol = main.protocol_runner.running
        if main.stim_out is None:
            state, ok = "No stimulator: it needs the nidaqmx (or simulated) backend.", False
        elif protocol:
            state, ok = "A protocol is running on Complex Stimulus.", False
        elif not live:
            state, ok = "Ready: sending starts acquiring (and recording, with Record on)", True
        elif self.repeating:
            n = self.run_repeats()
            of = f"{self.rep_sent} of {n}" if n else f"{self.rep_sent} so far"
            state, ok = f"Sending every {self.spacing_s():.3g} s · {of}…", True
        else:
            state, ok = "Ready", True
        return state, ok

    def _refresh(self) -> None:
        main, cfg = self.main, self.main.cfg
        t = style.tokens(self._mode)
        busy = main.stim_out is not None and main.stim_out.busy
        state, ok = self.state()
        color = "#1e8e3e" if ok else t["error"]
        self.lamp.setText(f"<span style='color:{color}'>●</span> {state}")
        self.btn_fire.setEnabled(ok and not busy and not self.repeating)
        self.btn_repeat.setEnabled(ok and not self.repeating)
        self.btn_stop.setEnabled(self.repeating or busy or main.repeating)
        mon = next((c for c in cfg.channels if c.physical == cfg.stim_monitor), None) if cfg.stim_monitor else None
        where = f"recorded on {mon.name}" if mon is not None else "not recorded"
        self.output_note.setText(f"Output {cfg.stim_output}, {where}, limit ±{cfg.stim_max_v:g} V · "
                                 f"<a href='#' style='color: {t['picked']}'>change on Complex Stimulus</a>")

    def showEvent(self, ev):
        super().showEvent(ev)
        self._refresh()
        self.state_timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.state_timer.stop()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QWidget#simpleSide {{ background: {t['ground']}; border-left: 1px solid {t['line']}; }}"
                           f"QFrame#simpleDiagram {{ background: {t['panel']}; border: 1px solid {t['line']};"
                           f" border-radius: 8px; }}"
                           f"QPushButton#stimShape {{ background: {t['panel']}; border: 1px solid {t['line']};"
                           f" border-radius: 8px; }}"
                           f"QPushButton#stimShape:hover {{ background: {t['button_hover']}; }}"
                           f"QPushButton#stimShape:checked {{ background: {t['selection']};"
                           f" border-color: {t['focus']}; }}")
        for b in self.mode_buttons.values():
            b.set_colors(t["ink"], t["picked"])
        self._draw()
        self._refresh()
