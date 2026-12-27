"""What is left of the Stimulator page: the output and its buttons (Send, Repeat, Stop, Save,
Load), which Complex Stimulus (complexstimpage.py) lays out on its own page, and two parts it
keeps unseen: the segment editors, which hold each output's stimulus, and the stimulus in
words. Every change applies straight away to the stimulus that Send and Repeat send.
"""
from __future__ import annotations

from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import style
from .owned import own
from .unitbox import UnitSpinBox

from . import stim as stimmod
from .stim import Stimulus
from .segmenteditor import SegmentEditor


def _spin(lo, hi, decimals=4, unit="", step=1.0):
    return UnitSpinBox(lo, hi, unit, decimals=decimals, step=step)


# The dot's colour for the first and second output: (light mode, dark mode).
OUTPUT_COLORS = {False: ("#1a5fd0", "#b36b00"), True: ("#4d8dff", "#e69f00")}


def _dot(color: str) -> QtGui.QIcon:
    pix = QtGui.QPixmap(20, 20)
    pix.setDevicePixelRatio(2.0)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(color))
    p.drawEllipse(QtCore.QRectF(1, 1, 8, 8))
    p.end()
    return QtGui.QIcon(pix)


class StimEditors(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        own(main, self)
        self.main = main
        self._colors = OUTPUT_COLORS[False]
        self._loading = False
        self._units = None                 # (units, scale) the level fields currently show
        self._mode = style.LIGHT
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(16)

        # ---- left: which output, then its shape and settings ----------------
        # In panels, so the Stimulus page (complexstimpage.py) can lay them out with the protocol's.
        self.fields_panel = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(self.fields_panel)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        self.editors: list[SegmentEditor] = []
        self.out_heads: list[QtWidgets.QWidget] = []
        self.out_dots: list[QtWidgets.QLabel] = []
        for i in range(2):
            head = QtWidgets.QWidget()
            hl = QtWidgets.QHBoxLayout(head)
            hl.setContentsMargins(0, 4 if i else 0, 0, 0)
            hl.setSpacing(6)
            dot = QtWidgets.QLabel()
            name = QtWidgets.QLabel()
            name.setObjectName("outName")
            hl.addWidget(dot)
            hl.addWidget(name)
            if i == 1:
                rm = QtWidgets.QToolButton(text="✕", autoRaise=True)
                rm.setToolTip("Stop using the second output")
                rm.setAccessibleName("Remove the second output")
                rm.clicked.connect(lambda: QtCore.QTimer.singleShot(0, lambda: self.main.set_stimulus2(None)))
                hl.addWidget(rm)
                self.btn_remove_out = rm
            hl.addStretch(1)
            ed = SegmentEditor(self._unit_info)
            ed.edited.connect(self._changed)
            ed.problem.connect(self._show_problem)
            left.addWidget(head)
            left.addWidget(ed)
            self.out_heads.append(head)
            self.out_dots.append(dot)
            self.editors.append(ed)
        self.btn_add_out = QtWidgets.QPushButton("+ Add second output")
        self.btn_add_out.setToolTip("Send a second stimulus on the other analog output, on the same timeline")
        left.addWidget(self.btn_add_out, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        left.addStretch(1)

        self.output_panel = QtWidgets.QWidget()
        ov = QtWidgets.QVBoxLayout(self.output_panel)
        ov.setContentsMargins(0, 0, 0, 0)
        bottom = QtWidgets.QFormLayout()
        self.output = QtWidgets.QComboBox()
        self.output.addItems(list(stimmod.AO_CHANNELS))
        self.output.setToolTip("Which analog output sends the first stimulus (a second one uses the other)")
        self.monitor = QtWidgets.QComboBox()
        self.monitor.setToolTip("Record the stimulus on a spare input (wire the output to it). "
                                "This adds a channel named Stim with exact timing.")
        self.repeat = _spin(0.05, 3600, unit="s", step=0.5)
        self.repeat.setToolTip("Repeat fires the stimulus this often")
        bottom.addRow("Output", self.output)
        bottom.addRow("Record on", self.monitor)
        ov.addLayout(bottom)
        self.sim_note = QtWidgets.QLabel()            # simulated backend: where the stimulus goes
        self.sim_note.setWordWrap(True)
        self.sim_note.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.sim_note.linkActivated.connect(lambda href: self.main.tabs.show_tab(href if href == "board" else "sim"))
        self.sim_note.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.NoContextMenu)   # not Copy Link Location
        self.sim_note.setVisible(False)
        ov.addWidget(self.sim_note)
        self.buttons_panel = QtWidgets.QWidget()
        btns = QtWidgets.QHBoxLayout(self.buttons_panel)
        btns.setContentsMargins(0, 0, 0, 0)
        self.btn_fire = QtWidgets.QPushButton("Fire")
        self.btn_fire.setObjectName("start")
        self.btn_fire.setToolTip("Send the stimulus once (Ctrl+F)")
        self.btn_repeat = QtWidgets.QPushButton("Repeat", checkable=True)
        self.btn_repeat.setToolTip("Keep sending it every few seconds until you press Stop")
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.btn_stop.setToolTip("Stop the stimulus and set the output to 0 V (Esc)")
        self.btn_save = QtWidgets.QPushButton("Save…")
        self.btn_load = QtWidgets.QPushButton("Load…")
        for b in (self.btn_fire, self.btn_repeat):
            btns.addWidget(b)
        btns.addWidget(QtWidgets.QLabel("every"))
        btns.addWidget(self.repeat)
        btns.addWidget(self.btn_stop)
        btns.addStretch(1)
        for b in (self.btn_save, self.btn_load):
            btns.addWidget(b)
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(self.fields_panel, 1)
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        column.addWidget(line)
        column.addWidget(self.output_panel)
        column.addWidget(self.buttons_panel)
        outer.addLayout(column, 0)

        # ---- right: the stimulus in words, or what is wrong with it. Unseen now: Complex
        # Stimulus (complexstimpage.py) draws its own picture and parks this panel.
        self.preview_panel = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(self.preview_panel)
        right.setContentsMargins(0, 0, 0, 0)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        right.addWidget(self.info)
        right.addWidget(self.message)
        outer.addWidget(self.preview_panel, 1)

        # ---- signals -------------------------------------------------------
        self._apply_units()
        self.set_stimulus(main.stimulus)
        self.repeat.setValue(main.stim_repeat_s)
        self.repeat.valueChanged.connect(lambda v: setattr(self.main, "stim_repeat_s", float(v)))
        self.btn_fire.clicked.connect(lambda: self.main.fire_stimulus())
        self.btn_repeat.toggled.connect(self.main.set_repeat)
        self.btn_stop.clicked.connect(self.main.stop_stimulus)
        self.output.activated.connect(lambda *_: self.main.set_stim_output(self.output.currentText()))
        self.monitor.activated.connect(lambda *_: self._monitor_picked())
        self.sync()
        self.apply_theme(style.LIGHT)
        self.btn_save.clicked.connect(self._save)
        self.btn_load.clicked.connect(self._load)
        self.btn_add_out.clicked.connect(self._add_output)
        self.outputs_changed()

    # -- which output ----------------------------------------------------------
    def _current(self) -> Stimulus:
        """The stimulus the fields edit: the first output's."""
        return self.main.stimulus

    def outputs_changed(self) -> None:
        """Show a segment table per output in use, and the add button to match."""
        main = self.main
        two = main.stimulus2 is not None
        names = [main.cfg.stim_output, main.second_output]
        for i, (head, dot, ed) in enumerate(zip(self.out_heads, self.out_dots, self.editors)):
            on = i == 0 or two
            head.setVisible(on)
            ed.setVisible(on)
            dot.setPixmap(_dot(self._colors[i]).pixmap(10, 10))
            head.findChild(QtWidgets.QLabel, "outName").setText(f"<b>{names[i]}</b>")
        self.btn_add_out.setVisible(not two)
        self.btn_add_out.setText(f"+ Add second output ({main.second_output})")
        self.btn_fire.setText("Fire both" if two else "Fire")
        self._show_sim_note()
        self._load_fields()

    def _add_output(self) -> None:
        self.main.set_stimulus2(Stimulus(parts=[stimmod.new_part("base", dur=10.0),
                                                stimmod.new_part("step"),
                                                stimmod.new_part("base", dur=30.0)]))

    # -- widgets <-> Stimulus ------------------------------------------------
    def set_stimulus(self, s: Stimulus) -> None:
        """The stimulus changed elsewhere (a protocol, Load): show it."""
        self._load_fields()

    def _load_fields(self, *_) -> None:
        self._loading = True
        self.editors[0].set_stimulus(self.main.stimulus)
        if self.main.stimulus2 is not None:
            self.editors[1].set_stimulus(self.main.stimulus2)
        self._loading = False
        self._changed()          # the stimulus Send sends follows the fields

    def stimulus(self) -> Stimulus:
        return self.editors[0].stimulus()

    def set_locked(self, locked: bool) -> None:
        for ed in self.editors:
            ed.set_locked(locked)
        self.btn_add_out.setEnabled(not locked)
        if self.btn_remove_out is not None:
            self.btn_remove_out.setEnabled(not locked)

    def _unit_info(self):
        """(units, volts → units scale, accepted units) for the level boxes."""
        return self._unit_label, self._scale, self._level_families()

    # -- reacting to edits ---------------------------------------------------
    def _changed(self, *_):
        if self._loading:
            return
        # Loading fields from a stimulus gives the same stimulus back: only a real change is
        # passed on (each one re-checks the whole protocol).
        s = self.editors[0].stimulus()
        if s != self.main.stimulus:
            self.main._stimulus_edited(s)
        if self.main.stimulus2 is not None:
            s2 = self.editors[1].stimulus()
            if s2 != self.main.stimulus2:
                self.main._stimulus2_edited(s2)
        self._update_message()

    def _update_message(self):
        """The limit, and the stimulus in words (or what is wrong with it)."""
        cfg, main = self.main.cfg, self.main
        units, k = self._unit_label, self._scale
        in_units = f" ({cfg.stim_max_v * k:g} {units})" if self._converted else ""
        two = main.stimulus2 is not None
        where = f"{cfg.stim_output} + {main.second_output} together" if two else f"Output {cfg.stim_output}"
        self.info.setText(f"{where} · {cfg.stim_rate:,.0f} samples/s{' each' if two else ''} · "
                          f"limit ±{cfg.stim_max_v:g} V{in_units} (set in the config)")
        names = [cfg.stim_output, main.second_output]
        lines, longest = [], 0
        for lane, st in enumerate([main.stimulus] + ([main.stimulus2] if two else [])):
            label = f"{names[lane]}: " if two else ""           # with two outputs, say which one it is
            try:
                wave = st.waveform(cfg.stim_rate)
                stimmod.check_limit(wave, cfg.stim_max_v)
            except ValueError as e:
                self._show_problem(f"{label}{e}")
                return
            longest = max(longest, len(wave))
            lines.append(f"{label}{st.describe(units, k)}")
            lines += [f"{label}{x}" for x in st.rounding_notes(cfg.stim_rate)]
        lines.append(f"{longest / cfg.stim_rate * 1000:g} ms · {longest:,} samples" + (" per output" if two else ""))
        self.show_message("\n".join(lines))

    def _show_problem(self, text: str):
        self.show_message(text, error=True)

    def show_message(self, text: str, error: bool = False):
        t = style.tokens(self._mode)
        self.message.setStyleSheet(f"color: {t['error'] if error else t['muted']}")
        self.message.setText(text)

    # -- output, monitor, repeat (owned by the main window) --------------------
    def sync(self) -> None:
        """Show the main window's current output, monitor input and repeat state."""
        cfg = self.main.cfg
        if self._units != (cfg.stim_units, cfg.stim_scale):
            self._apply_units()
            for ed in self.editors:
                ed.refresh_units()
        self.output.setCurrentText(cfg.stim_output)
        self.monitor.blockSignals(True)
        self.monitor.clear()
        for label, phys, enabled, tip in self.main.monitor_choices():
            self.monitor.addItem(label, phys)
            i = self.monitor.count() - 1
            self.monitor.setItemData(i, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
            if not enabled:
                self.monitor.model().item(i).setEnabled(False)
        self.monitor.setCurrentIndex(max(0, self.monitor.findData(cfg.stim_monitor)))
        self.monitor.blockSignals(False)
        self.btn_repeat.blockSignals(True)
        self.btn_repeat.setChecked(self.main.repeating)
        self.btn_repeat.blockSignals(False)
        self._show_sim_note()
        self._update_message()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._show_sim_note()

    def _show_sim_note(self) -> None:
        """With the simulated backend, say which cells the stimulus drives, and link to the tab."""
        cfg = self.main.cfg
        self.sim_note.setVisible(cfg.backend == "simulated")
        if cfg.backend != "simulated":
            return
        board = cfg.sim_breadboard
        on_board = any(p.kind == "vin" for p in board.parts) and any(p.input for p in board.probes())
        driven = [f"cell {i + 1} ({c.stimulus:g} mV)" for i, c in enumerate(cfg.sim_network.cells) if c.stimulus]
        if on_board:                             # a probe records the breadboard: that is where it is seen
            what = "⚡ Simulated: the stimulus drives the Input voltage on your breadboard."
            link = "<a href='board'>Open the Breadboard simulator</a>"
        else:
            what = ("⚡ Simulated: the stimulus is injected into " + ", ".join(driven) + "."
                    if driven else "⚡ Simulated: <b>no cell</b> receives the stimulus yet.")
            link = "<a href='sim'>Choose cells on the Neural network simulator page</a>"
        if self.main.stimulus2 is not None:
            what += f" Only {cfg.stim_output}'s: {self.main.second_output} isn't simulated."
        self.sim_note.setText(f"{what} {link}")

    def _monitor_picked(self):
        phys = self.monitor.currentData() or ""
        self.main.set_stim_monitor(phys)
        self.sync()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        self._colors = OUTPUT_COLORS[mode == style.DARK]
        for i, dot in enumerate(getattr(self, "out_dots", [])):
            dot.setPixmap(_dot(self._colors[i]).pixmap(10, 10))
        for ed in getattr(self, "editors", []):
            ed.apply_theme(mode)
        self._update_message()

    # -- units ---------------------------------------------------------------
    @property
    def _scale(self) -> float:
        return self._units[1] if self._units else 1.0

    @property
    def _unit_label(self) -> str:
        return self._units[0] if self._units else "V"

    @property
    def _converted(self) -> bool:
        return self._units not in (None, ("V", 1.0))

    def _level_families(self) -> list:
        """Units a level can be typed in: the configured one with any prefix (mA in a
        µA field), or volts at the output (mV, V), converted with the scale."""
        units, k = self._units or ("V", 1.0)
        return [(units, 1.0), ("V", k)]

    def _apply_units(self) -> None:
        """Note the [stimulator] units setting the level fields now show (sync refreshes them
        when it changes)."""
        cfg = self.main.cfg
        self._units = (cfg.stim_units, cfg.stim_scale)

    # -- files -----------------------------------------------------------------
    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save stimulus", "stimulus.json",
                                                        "Stimulus (*.json)")
        if path:
            self.main.stimulus.save(path, second=self.main.stimulus2)
            self.show_message(f"Saved to {Path(path).name}")

    def _load(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load stimulus", "", "Stimulus (*.json)")
        if not path:
            return
        try:
            s, s2 = Stimulus.load_pair(path)      # files from before two outputs: s2 is None
        except ValueError as e:
            self.show_message(str(e), error=True)
            return
        self.main.set_stimulus2(s2)
        self.main.set_stimulus(s)


StimWindow = StimEditors   # older name
