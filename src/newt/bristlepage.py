"""The Bristle simulator page, under Data Simulation: a touch bristle pushed by a linear
actuator that the stimulator drives, and the sensory neuron under it, recorded on the
input you give it.

Changes apply straight away, while recording too (with another input device, a
banner says they're recorded only on Simulated cells), and Setup › Save channel setup
writes them to the config's [simulated.bristle] section. See bristle.py for the model.
"""
from __future__ import annotations

import math
from dataclasses import replace

import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import bristle as br
from . import colors, style, theme
from .viewkit import scroll_column

# The picture, in its own units (640 x 400, y down)
_PIVOT = (230.0, 250.0)
_TILT = 35.0          # degrees the bristle leans at rest
_SHAFT = 190.0        # the shaft as drawn, whatever its length is set to
_ARM = 22.0           # the short arm as drawn: far longer than it is, so it can be seen
_TOUCH = 0.9          # how far up the drawn shaft the rod pushes
_STIM = "#E69F00"


def _turned(x: float, y: float, deg: float) -> QtCore.QPointF:
    """A point given from the pivot (y down the shaft), with the shaft turned `deg` clockwise."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return QtCore.QPointF(_PIVOT[0] + x * c - y * s, _PIVOT[1] + x * s + y * c)


def _pen(color: str, width: float) -> QtGui.QPen:
    """A pen whose width is in the picture's units, so it scales with the picture."""
    pen = QtGui.QPen(QtGui.QColor(color), width)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    return pen


class BristlePage(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self._mode = style.LIGHT
        self._loading = False
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(16)

        # ---- left: the bristle -----------------------------------------------------
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(10)
        intro = QtWidgets.QLabel(
            "A touch bristle and the sensory neuron under it. The bristle is a lever: a push at its tip turns "
            "it about its socket, and its short arm presses on the tip of the neuron's dendrite. That opens "
            "channels there, which depolarizes the neuron until it fires. Changes apply straight away.")
        intro.setWordWrap(True)
        left.addWidget(intro)

        top = QtWidgets.QHBoxLayout()
        f = QtWidgets.QFormLayout()
        self.length = QtWidgets.QDoubleSpinBox(minimum=10, maximum=2000, decimals=0, singleStep=10, suffix=" µm")
        self.length.setToolTip("From the pivot to the tip, where the rod pushes")
        self.arm = QtWidgets.QDoubleSpinBox(minimum=0.1, maximum=50, decimals=1, singleStep=0.5, suffix=" µm")
        self.arm.setToolTip("From the pivot to the dendrite's tip: the shorter it is, the less the dendrite is moved")
        self.lever = QtWidgets.QLabel()
        f.addRow("Shaft length", self.length)
        f.addRow("Short arm", self.arm)
        f.addRow("Lever", self.lever)
        top.addLayout(f)
        top.addStretch(1)
        self.btn_reset = QtWidgets.QPushButton("Reset to the default bristle")
        self.btn_reset.setToolTip("A 300 µm shaft with a 2 µm short arm, and a rod that moves 10 µm per volt. "
                                  "The input recording the neuron is kept")
        top.addWidget(self.btn_reset, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        left.addLayout(top)

        box = QtWidgets.QGroupBox("⚡ Stimulator → actuator: how far the rod pushes")
        v = QtWidgets.QVBoxLayout(box)
        hint = QtWidgets.QLabel("Whatever the Stimulus tab sends drives a linear actuator: its rod extends in "
                                "proportion to the voltage and pushes the bristle's tip. A negative voltage "
                                "draws the rod back off the bristle.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        f = QtWidgets.QFormLayout()
        self.travel = QtWidgets.QDoubleSpinBox(minimum=0.1, maximum=1000, decimals=1, singleStep=1, suffix=" µm per V")
        self.travel.setToolTip("How far the rod extends for each volt from the stimulator")
        f.addRow("Travel", self.travel)
        v.addLayout(f)
        wire = QtWidgets.QHBoxLayout()
        self.stim_wire = QtWidgets.QLabel()
        self.stim_wire.setWordWrap(True)
        self.btn_record_stim = QtWidgets.QPushButton()
        self.btn_record_stim.setToolTip("Record the stimulus on a spare input (a channel named Stim). "
                                        "Protocols needs it to line the responses up with each stimulus")
        self.btn_open_stim = QtWidgets.QPushButton("Open the Stimulator")
        wire.addWidget(self.stim_wire, 1)
        wire.addWidget(self.btn_record_stim)
        wire.addWidget(self.btn_open_stim)
        v.addLayout(wire)
        left.addWidget(box)

        box = QtWidgets.QGroupBox("Recording: the input that records the neuron")
        f = QtWidgets.QFormLayout(box)
        self.input = QtWidgets.QComboBox()
        self.input.setToolTip("The input that records the neuron's membrane potential (Not recorded: the bristle isn't simulated)")
        self.gain = QtWidgets.QDoubleSpinBox(minimum=0.1, maximum=1000, decimals=1, singleStep=1)
        self.gain.setToolTip("Trace V per V of membrane potential (10 shows -65 mV as -0.65 V)")
        self.noise = QtWidgets.QDoubleSpinBox(minimum=0, maximum=1, decimals=3, singleStep=0.001, suffix=" V")
        self.noise.setToolTip("Recording noise on the trace (RMS)")
        f.addRow("Input", self.input)
        f.addRow("Gain", self.gain)
        f.addRow("Noise", self.noise)
        left.addWidget(box)

        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        left.addWidget(self.message)
        left.addStretch(1)
        left_box = QtWidgets.QWidget()
        left_box.setLayout(left)
        left.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_column(left_box), 2)

        # ---- right: a picture of the bristle ----------------------------------------
        right = QtWidgets.QVBoxLayout()
        self.diagram = pg.PlotWidget()
        self.diagram.setMenuEnabled(False)
        self.diagram.setMouseEnabled(False, False)
        self.diagram.hideButtons()
        d = self.diagram.getPlotItem()
        d.hideAxis("left")
        d.hideAxis("bottom")
        d.setAspectLocked(True)
        d.invertY(True)
        d.disableAutoRange()
        d.setTitle("Bristle")
        right.addWidget(self.diagram, 1)
        key = QtWidgets.QLabel("⚡ = the stimulator's actuator. The short arm is drawn far longer than it is. "
                               "The glow at the dendrite's tip is its channels. The label shows the input recording the neuron.")
        key.setWordWrap(True)
        right.addWidget(key)
        self.no_input_note = QtWidgets.QLabel("No input records the neuron yet, so nothing of it is recorded: "
                                              "Recording says which input records it.")
        self.no_input_note.setWordWrap(True)
        right.addWidget(self.no_input_note)
        outer.addLayout(right, 3)

        # ---- signals ---------------------------------------------------------------
        self.load()
        for w in (self.length, self.arm, self.travel, self.gain, self.noise):
            w.setKeyboardTracking(False)       # apply when you finish typing, not on every digit
            w.valueChanged.connect(self._changed)
        self.input.currentIndexChanged.connect(self._changed)
        self.btn_reset.clicked.connect(self._reset)
        self.btn_record_stim.clicked.connect(self._record_stimulus)
        self.btn_open_stim.clicked.connect(lambda: self.main.tabs.show_tab("stim"))
        self.apply_theme(style.LIGHT)

    # -- config -> widgets ------------------------------------------------------------
    @property
    def bristle(self) -> br.Bristle:
        return self.main.cfg.sim_bristle

    def sync(self) -> None:
        """After a channel or stimulus-wire change: the inputs the neuron can be recorded on may differ."""
        self.load()

    def load(self) -> None:
        b, cfg = self.bristle, self.main.cfg
        self._loading = True
        self.length.setValue(b.length_um)
        self.arm.setValue(b.arm_um)
        self.travel.setValue(b.um_per_v)
        self.gain.setValue(b.gain)
        self.noise.setValue(b.noise_v)
        self.input.clear()
        self.input.addItem("Not recorded", "")
        for c in cfg.channels:
            if c.physical != cfg.stim_monitor:
                self.input.addItem(f"{c.physical} ({c.name})", c.physical)
        if b.input and self.input.findData(b.input) < 0:      # kept, so switching the channel back on finds it
            self.input.addItem(f"{b.input} (not a channel now)", b.input)
        self.input.setCurrentIndex(max(0, self.input.findData(b.input)))
        self._loading = False
        self._refresh()

    def _refresh(self) -> None:
        """Everything that follows from the settings: the lever's ratio, the wire, the notes, the picture."""
        b, cfg = self.bristle, self.main.cfg
        ratio = b.length_um / b.arm_um
        self.lever.setText(f"movement ÷ {ratio:.4g}, force × {ratio:.4g}")
        ch = next((c for c in cfg.channels if c.physical == cfg.stim_monitor), None) if cfg.stim_monitor else None
        if ch is not None:
            self.stim_wire.setText(f"The stimulus is recorded on {ch.physical} ({ch.name}).")
            self.btn_record_stim.setVisible(False)
        else:
            spare = self.main.spare_input()
            self.stim_wire.setText("The stimulus isn't recorded on an input yet: Protocols needs that.")
            self.btn_record_stim.setText(f"Record it on {spare}" if spare else "No spare input")
            self.btn_record_stim.setEnabled(bool(spare))
            self.btn_record_stim.setVisible(True)
        if b.input and self.main.cfg.sim_breadboard.probe_on(b.input) is not None:
            self._show_message(f"A Breadboard probe is set to {b.input} too: it's the bristle's neuron that {b.input} records.")
        self.no_input_note.setStyleSheet(f"color: {style.tokens(self._mode)['error']}")
        self.no_input_note.setVisible(not b.input)
        self._redraw()

    # -- widgets -> config ------------------------------------------------------------
    def _changed(self, *_) -> None:
        if self._loading:
            return
        new = replace(self.bristle, input=self.input.currentData() or "", um_per_v=self.travel.value(),
                      length_um=self.length.value(), arm_um=self.arm.value(), gain=self.gain.value(),
                      noise_v=self.noise.value())
        self._apply(new)

    def _apply(self, new: br.Bristle) -> None:
        try:
            br.validate(new)
        except ValueError as e:
            self._show_message(str(e), error=True)
            return
        # A new object, so the acquisition thread picks up the change all at once.
        self.main.cfg.sim_bristle = new
        self._show_message("")
        self._refresh()

    def _reset(self) -> None:
        self.main.cfg.sim_bristle = br.Bristle(input=self.bristle.input)
        self._show_message("")
        self.load()

    def _record_stimulus(self) -> None:
        spare = self.main.spare_input()
        if spare and self.main.set_stim_monitor(spare):      # syncs this tab too
            self._show_message(f"The stimulus is now recorded on {spare}, as a channel named Stim.")

    def _show_message(self, text: str, error: bool = False) -> None:
        t = style.tokens(self._mode)
        self.message.setStyleSheet(f"color: {t['error'] if error else t['muted']}")
        self.message.setText(text)

    # -- the picture --------------------------------------------------------------------
    def _redraw(self) -> None:
        """Draw the picture afresh: the bristle at rest, the neuron under it, the electrode."""
        d = self.diagram.getPlotItem()
        d.clear()
        dark = self._mode == style.DARK
        th = theme.THEMES[theme.DARK if dark else theme.LIGHT]
        fg, neuron = th.foreground, colors.PALETTE[1]
        none = QtGui.QPen(QtCore.Qt.PenStyle.NoPen)

        def shape(path=None, pen=none, brush=None, z=0.0):
            item = QtWidgets.QGraphicsPathItem()
            if path is not None:
                item.setPath(path)
            item.setPen(pen)
            if brush is not None:
                item.setBrush(QtGui.QBrush(QtGui.QColor(brush)))
            item.setZValue(z)
            d.addItem(item)
            return item

        def text(s, x, y, anchor=(0, 0.5), color=fg):
            item = pg.TextItem(s, color=color, anchor=anchor)
            item.setPos(x, y)
            item.setZValue(10)
            d.addItem(item)
            return item

        cuticle = QtGui.QPainterPath()
        cuticle.addRect(QtCore.QRectF(20, 243, 188, 22))
        cuticle.addRect(QtCore.QRectF(252, 243, 368, 22))
        shape(cuticle, brush="#6e5a3c" if dark else "#c8a97a")
        text("cuticle", 610, 278, anchor=(1, 0.5))
        # the neuron: axon, cell body, dendrite up to the bristle's short arm
        axon = QtGui.QPainterPath(QtCore.QPointF(196, 360))
        axon.cubicTo(150, 376, 90, 388, 24, 392)
        shape(axon, pen=_pen(neuron, 4), z=1)
        body = QtGui.QPainterPath()
        body.addEllipse(QtCore.QPointF(214, 354), 22, 16)
        shape(body, brush=neuron, z=2)
        dendrite = QtGui.QPainterPath(QtCore.QPointF(214, 340))
        dendrite.cubicTo(210, 312, 205, 287, 210, 263)
        shape(dendrite, pen=_pen(neuron, 6), z=1)
        glow = QtGui.QPainterPath()                    # the channels at the tip, as open as they are at rest
        r = 6 + 10 * br.REST_OPEN
        glow.addEllipse(QtCore.QPointF(210, 262), r, r)
        glow_color = QtGui.QColor("#a88cf2" if dark else "#6b3fb8")
        glow_color.setAlpha(int(50 + 190 * br.REST_OPEN))
        shape(glow, brush=glow_color, z=3)
        text("dendrite", 224, 302)
        text("sensory neuron", 246, 336)
        text("axon", 96, 366, anchor=(0.5, 0.5))
        # the electrode on the cell body, in its input's color
        b = self.bristle
        ch = next((c for c in self.main.cfg.channels if c.physical == b.input), None)
        tip_color = ch.color if ch is not None and ch.color else style.tokens(self._mode)["muted"]
        electrode = QtGui.QPainterPath(QtCore.QPointF(232, 358))
        electrode.lineTo(330, 386)
        shape(electrode, pen=_pen(tip_color, 2.5), z=4)
        text(f"{b.input} ({ch.name})" if ch is not None else f"{b.input} (not a channel now)" if b.input else "not recorded",
             336, 388, color=tip_color)
        # the bristle and the actuator
        shaft = QtGui.QPainterPath()
        shaft.addPolygon(QtGui.QPolygonF([_turned(x, y, _TILT) for x, y in
                                          ((-6, _ARM), (6, _ARM), (5, 0), (0, -_SHAFT), (-5, 0))]))
        shaft.closeSubpath()
        shape(shaft, brush="#c9a87a" if dark else "#6b4a2b", z=5)
        pivot = QtGui.QPainterPath()
        pivot.addEllipse(QtCore.QPointF(*_PIVOT), 3, 3)
        shape(pivot, pen=_pen(fg, 1), brush=th.background, z=6)
        text("bristle", 262, 150, anchor=(1, 0.5))     # on the side the shaft never sweeps over
        rod = QtGui.QPainterPath(_turned(-4, -_TOUCH * _SHAFT, _TILT))     # its tip resting on the shaft
        rod.lineTo(_turned(-60, -_TOUCH * _SHAFT, _TILT))
        shape(rod, pen=_pen(fg, 5), z=4)
        case = QtGui.QPainterPath()
        corners = [_turned(-60, -_TOUCH * _SHAFT - 14, _TILT), _turned(-130, -_TOUCH * _SHAFT - 14, _TILT),
                   _turned(-130, -_TOUCH * _SHAFT + 14, _TILT), _turned(-60, -_TOUCH * _SHAFT + 14, _TILT)]
        case.addPolygon(QtGui.QPolygonF(corners))
        case.closeSubpath()
        shape(case, pen=_pen(_STIM, 2), brush=th.background, z=5)
        mid = _turned(-95, -_TOUCH * _SHAFT, _TILT)
        text("⚡", mid.x(), mid.y(), anchor=(0.5, 0.5), color=_STIM)
        text("linear actuator", 205, 50, anchor=(1, 0.5))
        d.setXRange(0, 640, padding=0)
        d.setYRange(0, 400, padding=0)

    def showEvent(self, e):
        super().showEvent(e)
        self._refresh()                      # the channels or the stimulus wire may have changed meanwhile

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        th = theme.THEMES[theme.DARK if mode == style.DARK else theme.LIGHT]
        self.diagram.setBackground(th.background)
        self.diagram.getPlotItem().setTitle("Bristle", color=th.foreground)
        self._refresh()
