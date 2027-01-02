"""The protocol runner: send a stimulus many times while stepping one or two of its
settings, line each one up on the recorded stimulus, and save each as a trial. It was once a
page of its own; now Complex Stimulus (complexstimpage.py) lays out its controls, and this file
is those controls and the runner. The protocol logic lives in protocols.py.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from pyqtgraph.Qt import QtCore, QtWidgets

from . import style
from . import protocols as T
from . import recorder, session
from .backends import error_text
from .config import no_channels
from .unitbox import UnitSpinBox

ROW_GAP = 8          # px between the parts of a settings row (box, button, label)
REST_MIN_S = 3.0     # a wait this long or longer between stimuli: stop acquiring during it
FULL_MAX_SAMPLES = 20_000_000   # a whole protocol sent as one output, up to this many samples per output
WAKE_SETTLE_S = 0.1  # acquiring again this long before the earliest sample a trial keeps
OUT_END_SLACK_S = 0.5   # an output that stops this close to its waveform's end has finished, not failed

def _unit_spin(lo, hi, width=80):
    s = UnitSpinBox(lo, hi, "", decimals=3)
    s.setMinimumWidth(width)
    return s


class _Segmented(QtWidgets.QWidget):
    """A row of buttons where exactly one is on."""

    picked = QtCore.Signal(str)

    def __init__(self, items: list[tuple[str, str]], tip: str = ""):
        super().__init__()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.group = QtWidgets.QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QtWidgets.QPushButton] = {}
        for key, label in items:
            b = QtWidgets.QPushButton(label, checkable=True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, key=key: self.picked.emit(key))
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[key] = b

    def set(self, key: str) -> None:
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def value(self) -> str:
        for k, b in self.buttons.items():
            if b.isChecked():
                return k
        return next(iter(self.buttons))


class VarRow(QtWidgets.QWidget):
    """One variable: which setting, and its values as a Range or a List."""

    changed = QtCore.Signal()
    removed = QtCore.Signal()

    def __init__(self, name: str, removable: bool = False):
        super().__init__()
        self.name = name
        self._shape = "pulse"
        self._loading = False
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(6)
        self.tag = tag = QtWidgets.QLabel(f"Vary {name}")
        tag.setMinimumWidth(56)
        self.setting = QtWidgets.QComboBox()
        self.setting.setToolTip(f"Which setting of the stimulus {name} steps through")
        self.mode = _Segmented([("range", "Range"), ("list", "List")],
                               "Range: from, to and step. List: any values, in the order typed.")
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.setting, 1)
        top.addWidget(self.mode)
        self.btn_remove = None
        if removable:
            self.btn_remove = QtWidgets.QToolButton()
            self.btn_remove.setObjectName("remove")
            self.btn_remove.setText("✕")
            self.btn_remove.setToolTip("Don't vary a second setting")
            self.btn_remove.setAccessibleName(f"Remove {name}")
            self.btn_remove.clicked.connect(self.removed.emit)
            top.addWidget(self.btn_remove)
        g.addWidget(tag, 0, 0)
        g.addLayout(top, 0, 1)

        self.range_box = QtWidgets.QWidget()
        r = QtWidgets.QHBoxLayout(self.range_box)
        r.setContentsMargins(0, 0, 0, 0)
        r.setSpacing(4)
        # in the setting's unit, which may be typed (500 mV, 1 s): see _update_units
        self.start = _unit_spin(-1e6, 1e6)
        self.stop = _unit_spin(-1e6, 1e6)
        self.step = _unit_spin(0, 1e6)
        for lab, w in (("from", self.start), ("to", self.stop), ("step", self.step)):
            r.addWidget(QtWidgets.QLabel(lab))
            r.addWidget(w)
        r.addStretch(1)
        self.list_edit = QtWidgets.QLineEdit()
        self.list_edit.setPlaceholderText("e.g. 0.5, 1, 2, 3")
        self.list_edit.setToolTip("Values separated by commas or spaces, in the order you want them")
        self.count = QtWidgets.QLabel()
        vals = QtWidgets.QVBoxLayout()
        vals.setSpacing(3)
        vals.addWidget(self.range_box)
        vals.addWidget(self.list_edit)
        vals.addWidget(self.count)
        g.addLayout(vals, 1, 1)
        g.setColumnStretch(1, 1)

        self.setting.activated.connect(self._setting_picked)
        self.mode.picked.connect(self._mode_picked)
        for w in (self.start, self.stop, self.step):
            w.valueChanged.connect(self._edited)
        self.list_edit.editingFinished.connect(self._edited)
        self._list_text = ""

    def set_inline(self, on: bool) -> None:
        """Inline in the stimulus form, beside the setting it varies: just its values."""
        for w in (self.tag, self.setting) + ((self.btn_remove,) if self.btn_remove is not None else ()):
            w.setVisible(not on)

    # -- in and out ------------------------------------------------------------
    def set_shape(self, shape, avoid: str = "") -> None:
        """Offer the settings of `shape` (with a second output, of both: see
        trials.settings_of); keep the current one if it still applies."""
        self._shape = shape
        cur = self.setting.currentData()
        self.setting.blockSignals(True)
        self.setting.clear()
        for key, label, unit in T.settings_of(shape):
            self.setting.addItem(f"{label} ({unit})" if unit and unit != "×" else label, key)
        keys = [k for k, _, _ in T.settings_of(shape)]
        if cur not in keys:
            cur = next((k for k in keys if k != avoid), keys[0] if keys else "")
            if cur:
                self._set_range(*T.default_range(cur))
        self.setting.setCurrentIndex(max(0, self.setting.findData(cur)))
        self.setting.blockSignals(False)
        self._update_units()

    def set_var(self, v: T.Variable) -> None:
        self._loading = True
        self.setting.setCurrentIndex(max(0, self.setting.findData(v.key)))
        self.mode.set(v.mode)
        self._set_range(v.start, v.stop, v.step)
        self._list_text = v.text
        self.list_edit.setText(v.text)
        self._loading = False
        self._show_mode()
        self._update_units()

    def var(self) -> T.Variable:
        return T.Variable(key=self.setting.currentData() or "", mode=self.mode.value(),
                          start=self.start.value(), stop=self.stop.value(), step=self.step.value(),
                          text=self.list_edit.text())

    def set_locked(self, locked: bool) -> None:
        for w in (self.setting, self.mode, self.start, self.stop, self.step, self.list_edit):
            w.setEnabled(not locked)
        if self.btn_remove is not None:
            self.btn_remove.setEnabled(not locked)

    def show_count(self, text: str, error: bool, mode: str) -> None:
        t = style.tokens(mode)
        self.count.setStyleSheet(f"color: {t['error'] if error else t['subtle']}")
        self.count.setText(text)

    # -- internals ---------------------------------------------------------------
    def _set_range(self, a, b, c):
        for w, v in ((self.start, a), (self.stop, b), (self.step, c)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)

    def _setting_picked(self, *_):
        key = self.setting.currentData()
        self._set_range(*T.default_range(key))
        self._update_units()
        self.changed.emit()

    def _mode_picked(self, *_):
        self._show_mode()
        self.changed.emit()

    def _show_mode(self):
        is_range = self.mode.value() == "range"
        self.range_box.setVisible(is_range)
        self.list_edit.setVisible(not is_range)

    def _edited(self, *_):
        if not self._loading:
            self.changed.emit()

    def _update_units(self):
        unit = T.setting_info(self._shape, self.setting.currentData() or "")[1]
        hint = f" In {unit}: type another, like 500 mV or 1 s" if unit not in ("", "×") else ""
        for w, what in ((self.start, "The first value."), (self.stop, "The last value."),
                        (self.step, "How far apart the values are.")):
            v = w.value()
            w.blockSignals(True)
            w.set_unit(unit)
            w.setValue(v)
            w.blockSignals(False)
            w.setToolTip(what + hint)                 # also when the setting has no unit


class ProtocolRunner(QtWidgets.QWidget):
    placed = QtCore.Signal()       # what's varied, or whether it can be changed, may have changed
    progressed = QtCore.Signal()   # a response came in: how far the run is, how many are saved

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.varying = main.settings.value("stim_varying", False, type=bool)   # a setting is stepped
        self._mode = style.LIGHT
        self._loading = False
        self._has_b = False
        self.protocol = self._saved_protocol()
        self.chk: T.Check | None = None
        self.trials: list[T.Trial] = []
        self.results: dict[int, T.Result] = {}
        self.running = False
        self.resting, self._sent_in_recording = False, []   # not acquiring during a long wait; the protocol trials sent during the recording under way
        self._full, self._out_on, self._sched, self._tw = True, False, {}, []   # the whole protocol as one output
        self._out_s, self._out_failed = 0.0, None        # that output's length; why it stopped early (output_failed), None if it didn't
        self._windows, self._sent = False, {}            # saving each stimulus's window; what each trial sent
        self._bars, self._origin = {}, None             # bars drawn as sent (_bar_now); the output's clock in the stream
        self._trials_timer = QtCore.QTimer(self, singleShot=True, interval=500, timeout=self._trials_saved)
        self.paused = False
        self.next_i = 0
        self._next_fire = 0.0
        self.capture: T.Capture | None = None
        self._q = None
        self._run = None                # what the current/last run used: dict
        self.timer = QtCore.QTimer(self, interval=20, timeout=self._tick)

        self._build_controls()
        self._load_protocol_into_widgets(self.protocol)
        self.apply_theme(style.LIGHT)
        self.sync()

    def _build_controls(self) -> None:
        """The controls Complex Stimulus lays out on its own page (complexstimpage.py). Two stay
        here, unseen: `row_a` holds what is stepped per trial, `summary` the text of the
        state line."""
        self.name = QtWidgets.QLineEdit()
        self.name.setAccessibleName("Protocol name")
        self.name.setToolTip("A name for this protocol, saved with it")
        self.btn_save = QtWidgets.QPushButton("Save…")
        self.btn_save.setToolTip("Save this protocol to a file")
        self.btn_load = QtWidgets.QPushButton("Load…")
        self.btn_load.setToolTip("Load a saved protocol")
        self.row_a = VarRow("a")
        self.row_b = VarRow("b", removable=True)
        self.btn_add_b = QtWidgets.QPushButton("+ Add a second variable (b)")
        self.repeats = QtWidgets.QSpinBox(minimum=1, maximum=1000)
        self.repeats.setKeyboardTracking(False)
        self.repeats.setToolTip("How many times each value is sent")
        self.order = _Segmented(list(T.ORDERS.items()),
                                "Blocked: all repeats of one value, then the next. Interleaved: every value "
                                "once per repeat. Random: every value once per repeat, shuffled.")
        self.gap = UnitSpinBox(0, 3600, "s", decimals=3, step=0.5)
        self.gap.setMinimumWidth(78)
        self.gap.setToolTip("From the end of one stimulus to the start of the next. 0: the next starts as "
                            "soon as this one ends")
        # No window around each stimulus to set: a trial is the stimulus as designed, from its first
        # segment to its last (a Baseline segment at either end is its time before or after).
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_run = QtWidgets.QPushButton("Run protocol")
        self.btn_run.setObjectName("start")
        self.btn_pause = QtWidgets.QPushButton("Pause", checkable=True)
        self.btn_pause.setToolTip("Hold the next stimulus; Resume carries on where it left off")
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.btn_stop.setToolTip("End the protocol and keep the stimuli so far (Esc)")
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        v = QtWidgets.QVBoxLayout(self)
        for w in (self.name, self.btn_save, self.btn_load, self.row_a, self.row_b, self.btn_add_b, self.repeats,
                  self.order, self.gap, self.summary, self.btn_run, self.btn_pause, self.btn_stop, self.message):
            v.addWidget(w)

        self.name.editingFinished.connect(self._settings_changed)
        self.row_a.changed.connect(self._settings_changed)
        self.row_b.changed.connect(self._settings_changed)
        self.row_b.removed.connect(lambda: self._set_b(False))
        self.btn_add_b.clicked.connect(lambda: self._set_b(True))
        self.repeats.valueChanged.connect(self._settings_changed)
        self.order.picked.connect(self._settings_changed)
        self.gap.valueChanged.connect(self._settings_changed)
        self.btn_run.clicked.connect(self.run_protocol)
        self.btn_pause.toggled.connect(self.set_paused)
        self.btn_stop.clicked.connect(lambda: self.stop_protocol("Protocol stopped"))
        self.btn_save.clicked.connect(self._save)
        self.btn_load.clicked.connect(self._load)

    # ======================================================================
    # protocol <-> widgets
    # ======================================================================
    def _saved_protocol(self) -> T.Protocol:
        text = self.main.settings.value("trials_protocol", "") or ""
        if text:
            try:
                return T.Protocol.loads(text)
            except ValueError:
                pass
        return T.Protocol(name="Protocol", a=T.trials_variable(1))

    def _load_protocol_into_widgets(self, p: T.Protocol) -> None:
        # A protocol from before segments: its a becomes per-trial values on the stimulus.
        m = self.main
        p, s, s2 = T.upgrade(p, m.stimulus, m.stimulus2)
        if s2 is not m.stimulus2:
            m.set_stimulus2(s2)
        if s is not m.stimulus:
            m.set_stimulus(s)
        self._loading = True
        shape = self._shapes()
        self.name.setText(p.name)
        self.row_a.set_shape(shape)
        self.row_a.set_var(p.a)
        self.row_b.set_shape(shape, avoid=p.a.key)
        if p.b is not None:
            self.row_b.set_var(p.b)
        self._show_b(p.b is not None)
        self.repeats.setValue(p.repeats)
        self.order.set(p.order if p.rest_s is not None else "blocked")   # saved before Between was a rest: the new defaults
        self.gap.setValue(p.rest_s or 0.0)            # saved before Between was a rest: 0
        # What to measure in each response is no longer set here; a protocol keeps what it had.
        self._measure = {"measure": p.measure, "measure_from_ms": p.measure_from_ms,
                         "measure_to_ms": p.measure_to_ms, "measure_channel": p.measure_channel}
        self._loading = False
        self._settings_changed()
        self.placed.emit()

    def set_varying(self, on: bool) -> None:
        """Whether a setting is stepped: off, Fire sends the stimulus as it is."""
        self.varying = on
        self.main.settings.setValue("stim_varying", on)
        if not on and self._has_b:
            self._set_b(False)
        self._update_buttons()

    def protocol_from_widgets(self) -> T.Protocol:
        return T.Protocol(name=self.name.text().strip() or "Protocol", a=self.row_a.var(),
                          b=self.row_b.var() if self._has_b else None, repeats=self.repeats.value(),
                          order=self.order.value(), rest_s=self.gap.value(),
                          **self._measure)

    def _show_b(self, on: bool) -> None:
        self._has_b = on
        self.row_b.setVisible(on)
        self.btn_add_b.setVisible(not on)

    def _set_b(self, on: bool) -> None:
        if on:
            a_key = self.row_a.var().key
            self.row_b.set_shape(self._shapes(), avoid=a_key)
            if self.row_b.var().key == a_key:
                keys = [k for k, _, _ in T.settings_of(self._shapes()) if k != a_key]
                # with two outputs, b starts on the other output's first setting
                other = [k for k in keys if bool(T.split_key(k)[0]) != bool(T.split_key(a_key)[0])]
                pick = (other or keys or [""])[0]
                if pick:
                    self.row_b.set_var(T.Variable(pick, "range", *T.default_range(pick)))
        self._show_b(on)
        self._settings_changed()

    def _shapes(self):
        """The stimulus shape, or with a second output, (first shape, second shape, first
        output, second output): what trials.settings_of and setting_info take."""
        m = self.main
        if m.stimulus2 is None:
            return m.stimulus
        return (m.stimulus, m.stimulus2, m.cfg.stim_output, m.second_output)

    def stimulus_changed(self) -> None:
        """The Stimulator tab's stimulus changed (here or there)."""
        if self.running:
            return
        shape = self._shapes()
        keys = [k for k, _, _ in T.settings_of(shape)]
        if self._has_b and self.row_b.var().key not in keys:      # the setting it varied is gone
            self._show_b(False)
        if self.varying and self.row_a.var().key not in keys:
            self.varying = False
            self.main.settings.setValue("stim_varying", False)
        self.row_a.set_shape(shape)
        self.row_b.set_shape(shape, avoid=self.row_a.var().key)
        self._settings_changed()
        self.placed.emit()

    # ======================================================================
    # reacting to settings
    # ======================================================================
    def _settings_changed(self, *_):
        if self._loading:
            return
        self.protocol = self.protocol_from_widgets()
        self.main.settings.setValue("trials_protocol", self.protocol.dumps())
        cfg, main = self.main.cfg, self.main
        s = main.stimulus
        self.chk = T.check(self.protocol, s, cfg.stim_rate, cfg.stim_max_v, main.stimulus2,
                           (cfg.stim_output, main.second_output),
                           read_s=cfg.chunk_size / max(float(cfg.sample_rate), 1e-9))
        self._show_counts()
        self._update_summary()

    def _show_counts(self):
        shape = self._shapes()
        for row, var in ((self.row_a, self.protocol.a), (self.row_b, self.protocol.b)):
            if var is None:
                continue
            try:
                vals = var.values()
            except ValueError as e:
                row.show_count(str(e), True, self._mode)
                continue
            unit = T.setting_info(shape, var.key)[1]
            text = f"{len(vals)} value{'s' if len(vals) != 1 else ''}"
            if var.mode == "range":
                text += f", last {T.fmt(vals[-1], unit)}"
            else:
                text += ": " + ", ".join(T.fmt(v, unit) for v in vals[:8]) + (" …" if len(vals) > 8 else "")
            row.show_count(text, False, self._mode)

    def _update_summary(self):
        t = style.tokens(self._mode)
        c, cfg = self.chk, self.main.cfg
        problems = list(c.errors) if c else []
        if problems:
            self.summary.setStyleSheet(f"color: {t['error']}")
            self.summary.setText("\n".join(problems))
        else:
            mins, secs = divmod(int(round(c.duration_s)), 60)
            dur = f"{mins} min {secs} s" if mins else f"{secs} s"
            text = (f"{c.n_trials} stimuli · about {dur} · highest {c.peak_v:g} V "
                    f"(limit {cfg.stim_max_v:g} V)")
            if c.warnings:
                text += "\n" + "\n".join(c.warnings)
            self.summary.setStyleSheet(f"color: {t['muted'] if not c.warnings else t['error']}")
            self.summary.setText(text)
        self._update_buttons()

    def _update_buttons(self):
        idle = not self.running
        can = idle and self.varying and bool(self.chk and self.chk.ok)
        self.btn_run.setEnabled(can)
        self.btn_pause.setEnabled(self.running)
        self.btn_stop.setEnabled(self.running)
        for w in (self.name, self.btn_add_b, self.repeats, self.order, self.gap, self.btn_load):
            w.setEnabled(idle)
        self.row_a.set_locked(not idle)
        self.row_b.set_locked(not idle)
        self.placed.emit()

    def sync(self) -> None:
        """Channels or the stimulus input changed in the main window."""
        self._settings_changed()

    # ======================================================================
    # running
    # ======================================================================
    def _ensure_stim_recorded(self) -> bool:
        """Stimuli are lined up on the recorded stimulus: record it on a spare input if it isn't yet."""
        cfg = self.main.cfg
        if cfg.stim_monitor and any(ch.physical == cfg.stim_monitor for ch in cfg.channels):
            return True
        spare = self.main.spare_input()                  # never an input that's recording a channel
        return bool(spare) and self.main.set_stim_monitor(spare)

    def run_protocol(self) -> bool:
        main, cfg = self.main, self.main.cfg
        self._settings_changed()
        c = self.chk
        problem = None
        if main.stim_out is None:
            problem = "Protocols needs the nidaqmx (or simulated) backend to send stimuli."
        elif main.mode != "live" and not main.leave_review():   # looking at a trial: live again first
            return False
        elif not self._ensure_stim_recorded():
            problem = "No spare input to record the stimulus on: free one up so stimuli can be lined up."
        elif not c or not c.ok:
            problem = "Fix the protocol first: " + (c.errors[0] if c and c.errors else "")
        elif main.stim_out.busy:
            problem = "A stimulus is still being sent; wait for it to finish."
        if problem:
            self.show_message(problem, error=True)
            return False
        # With Record on, each stimulus's window (Before to After) is saved as a trial of
        # its own, and nothing in between: no trial of the whole run.
        self._windows = main.btn_rec.isChecked()
        self._bars = {}                                 # trials whose bar went on as they were sent: n → index (whole protocol) or None, sending order
        if not main.backend.running:                     # start acquiring for it
            main.ensure_acquiring(record=not self._windows)
            if not main.backend.running:
                self.show_message("Couldn't start acquiring." if main.cfg.channels else no_channels(main.cfg), error=True)
                return False
        main.set_repeat(False)
        p = self.protocol
        self.trials = T.sequence(p, c.a_vals, c.b_vals)
        # Every trial's waveform, made now: the whole protocol goes to the output as one
        # hardware-timed waveform (each trial at its exact time), not trial by trial.
        try:
            self._tw = [T.make_trial(main.stimulus, p, tr.a, tr.b, cfg.stim_rate, main.stimulus2,
                                     (cfg.stim_output, main.second_output)) for tr in self.trials]
        except ValueError as e:
            self.show_message(f"Can't make the stimuli: {e}", error=True)
            return False
        longest = max((t.wave.shape[-1] for t in self._tw), default=0) / cfg.stim_rate
        if longest > p.gap_s:
            self.show_message(f"Every ({p.gap_s:g} s) is shorter than a stimulus ({longest:.3g} s): "
                              "make Every longer.", error=True)
            return False
        total = (len(self._tw) - 1) * p.gap_s * cfg.stim_rate + (self._tw[-1].wave.shape[-1] if self._tw else 0)
        self._full = total <= FULL_MAX_SAMPLES
        if not self._full:
            self.show_message(f"The whole protocol would be {total / 1e6:.0f} million samples per output: "
                              "sending it stimulus by stimulus instead.")
        self._out_on, self._sched = False, {}
        if self._windows and main.recorder.recording:   # a trial from before: end it here
            main._stop_trial()
        self._sent = {}
        self._new_capture(p, c)
        self._q = main.backend.subscribe()
        self._run = {"protocol": p, "stimulus": main.stimulus, "shape": self._shapes(),
                     "stimulus2": main.stimulus2, "outs": (cfg.stim_output, main.second_output),
                     "a_vals": c.a_vals, "b_vals": c.b_vals, "channels": [ch.name for ch in cfg.channels],
                     "units": [ch.units for ch in cfg.channels], "out_rate": cfg.stim_rate,
                     "trial": main.recorder.path.name if main.recorder.recording and main.recorder.path else ""}
        self.results = {}
        self.running, self.paused, self.next_i = True, False, 0
        self.resting, self._sent_in_recording = False, []
        self._next_fire = time.monotonic() + 0.2
        main._lock_channels(True)
        self.btn_pause.blockSignals(True)
        self.btn_pause.setChecked(False)
        self.btn_pause.setText("Pause")
        self.btn_pause.blockSignals(False)
        self._update_buttons()
        self.timer.start()
        self.show_message(f"Running {p.name}: {len(self.trials)} trials")
        main._update_stim_chip()
        return True

    def _new_capture(self, p: T.Protocol, c) -> None:
        """Somewhere to collect the stream for lining stimuli up: at the start, and
        after a rest (the stream's clock starts again from 0)."""
        main, cfg = self.main, self.main.cfg
        rate = main.backend.actual_rate if main.backend.hardware_timed else cfg.sample_rate
        chans = list(cfg.channels)
        mon_row = next(i for i, ch in enumerate(chans) if ch.physical == cfg.stim_monitor)
        to_units = lambda raw: np.vstack([ch.to_units(raw[i]) for i, ch in enumerate(chans)])
        keep = max(10.0, 3 * (min(p.gap_s, REST_MIN_S) + c.longest_s + (p.before_ms + p.after_ms) / 1000.0) + 2)
        lags = list(getattr(getattr(self, "capture", None), "lags", None) or []) if self._run else []
        self.capture = T.Capture(rate, mon_row, to_units, keep, read_s=cfg.chunk_size / max(rate, 1e-9))
        self.capture.lags = lags                         # after a rest: the same output, the same delay
        self.capture.after_from_end = True               # after counts from the end of what was sent

    def _start_output(self, first: int) -> bool:
        """Send trials first.. to the end as one waveform, each `Every` after the one before,
        timed by the output's own clock. Trial `first` starts now."""
        p, main = self._run["protocol"], self.main
        rate = self._run["out_rate"]
        waves = self._tw[first:]
        step = int(round(p.gap_s * rate))
        n = step * (len(waves) - 1) + waves[-1].wave.shape[-1]
        chans = waves[0].channels
        full = np.zeros((len(chans), n)) if len(chans) > 1 else np.zeros(n)
        for j, t in enumerate(waves):
            full[..., j * step:j * step + t.wave.shape[-1]] = t.wave
        if not main.send_wave(full, f"{p.name}: stimuli {first + 1}–{len(self.trials)}, {p.rest_s or 0:g} s between",
                              None, channels=chans):
            self.stop_protocol(f"Stopped at stimulus {first + 1}")
            return False
        # each trial's time comes from when the output's clock really starts (writing a long
        # protocol to the device takes a moment): set once it reports it
        self._sched, self._sched_from = {}, (first, step / rate, len(waves))
        self._out_s = n / rate                          # how long the output takes (_output_ended_early)
        self._origin = None                             # where this waveform starts in the stream, once one of its trials is found
        self._next_fire = float("inf")
        self._out_on = True
        return True

    def _mark_trial(self, i: int) -> None:
        """Trial i is playing (the whole protocol was sent at once): note it to be lined up
        on the recorded stimulus, and log it as sending it would."""
        p, main = self._run["protocol"], self.main
        tr, t = self.trials[i], self._tw[i]
        label = f"Stimulus {tr.n}/{len(self.trials)}: " + T.describe(p, self._run["shape"], tr.a, tr.b)
        # its time is known exactly (the output's clock): if this runs late, the app having
        # been busy, look for it from when it really started, not from now
        late = time.monotonic() - self._sched.get(i, time.monotonic())
        self.capture.sent(tr, t.first, self._run["out_rate"], t.delay_ms, late_s=late)
        self._bar_now(tr.n, i)
        if main.recorder.recording:
            main._log_comment(label)
        for fn in getattr(main, "sent_hooks", ()):
            fn(label, t.stimulus)
        self._sent_in_recording.append(tr.n)
        self._sent[tr.n] = (label, t.stimulus, t.stimulus2, t.delay_ms)
        self.next_i += 1
        self._next_fire = self._sched.get(self.next_i, time.monotonic())
        main._update_stim_chip()

    def _pre_s(self) -> float:
        """How much of a trial is recorded before its stimulus is sent: the part of Before
        that reaches past the start of the waveform (its leading baseline is sent, so it's
        recorded after)."""
        p = self._run["protocol"] if self._run else self.protocol
        s = self._run["stimulus"] if self._run else self.main.stimulus
        rate = self.main.cfg.stim_rate
        onset = s.onset_samples(rate) / rate if rate > 0 else 0.0
        return max(0.0, p.before_ms / 1000.0 - onset)

    def _wake_lead(self) -> float:
        """How long before the next stimulus to start acquiring again after a rest: just
        what the trial keeps from before it's sent, and a moment to settle."""
        return self._pre_s() + WAKE_SETTLE_S

    def _rest(self) -> None:
        """A long wait before the next stimulus: stop acquiring until just before it.
        While recording, the stretch so far is saved as a trial of its own."""
        self._save_to_trial()
        self._sent_in_recording = []
        self.resting = True
        self.main.rest_acquiring()
        self.main._lock_channels(True)          # ending the trial unlocked them

    def _wake(self) -> bool:
        """Acquiring again after a rest. False (protocol stopped) if it couldn't start."""
        self.resting = False
        self._drain()                           # anything left from before the rest
        if not self.main.resume_acquiring(record=not self._windows, keep_trace=True):
            self.stop_protocol("Stopped: couldn't start acquiring again")
            return False
        self.main._lock_channels(True)
        self._new_capture(self._run["protocol"], self.chk)
        return True

    def set_paused(self, on: bool) -> None:
        if not self.running:
            return
        self.paused = on
        self.btn_pause.setText("Resume" if on else "Pause")
        if on and self._full and self._out_on:
            # the rest of the protocol is sent again on Resume; the stimulus playing now finishes
            self._out_on = False
            self._pause_token = token = object()
            i = self.next_i - 1
            end = (self._sched.get(i, 0.0) + self._tw[i].wave.shape[-1] / self._run["out_rate"]) if i >= 0 else 0.0
            wait_ms = max(0, int((end - time.monotonic()) * 1000) + 20)
            QtCore.QTimer.singleShot(wait_ms, lambda: self.paused and self._pause_token is token
                                     and self.main.stim_out.stop())
        if not on:
            self._next_fire = time.monotonic()
        self.show_message("Paused: Resume carries on with stimulus "
                          f"{self.next_i + 1}" if on else "Resumed")
        self.main._update_stim_chip()

    def _output_ended_early(self, now: float) -> bool:
        """The whole protocol is out as one waveform (_out_on), and the output has stopped with
        stimuli still to come: its device gave an error or dropped out. (It stops at the
        waveform's own end too: stimuli not marked by then are only late being marked, after a
        busy moment in the GUI, so that isn't a failure.) Never on Pause, which stops the
        output on purpose: _out_on is off by then."""
        out = self.main.stim_out
        if out.error is not None:
            return True
        if out.busy:
            return False
        started = getattr(out, "started_at", None)
        return started is None or now < started + self._out_s - OUT_END_SLACK_S

    def output_failed(self, why: str = "") -> None:
        """The output stopped before the protocol's end: its device gave an error or dropped
        out (`why`, in plain words; the output's own error if not given). The stimuli after
        this were never sent, so the protocol stops here and says so. It used to carry on
        marking them as sent, and end by blaming the wire for what couldn't be lined up."""
        if not self.running:
            return
        out = self.main.stim_out
        if not why and out is not None and out.error is not None:
            why = error_text(out.error, brief=True)
        self._out_failed = why
        self.stop_protocol(f"The output stopped early, at stimulus {max(self.next_i, 1)}")
        if out is not None:
            out.error = None        # said here (and stopping it couldn't set the outputs to 0 V either: the same failure)

    def stop_protocol(self, why: str = "Protocol stopped") -> None:
        if not self.running:
            return
        self.running = False
        if self.resting:                        # Start is still on: back to streaming
            self.resting = False
            if self.main.btn_run.isChecked():
                self.main.resume_acquiring(record=not self._windows, keep_trace=True)
        if self.main.stim_out is not None:
            self.main.stim_out.stop()          # output to 0 V
        self._drain()
        if self.capture is not None:
            for r in self.capture.resolve(self._run["protocol"], force=True):
                self._add_result(r)
        self._end(why)

    def _end(self, why: str):
        self.running = False
        self.timer.stop()
        if self._q is not None:
            self.main.backend.unsubscribe(self._q)
            self._q = None
        self.main._lock_channels(self.main.recorder.recording)
        self._save_to_trial()
        found = sum(1 for r in self.results.values() if r.found)
        # a stimulus that is 0 V throughout (a family's step of 0) has nothing to line up on: it is kept,
        # timed as the ones found were (Capture.lags), and is no sign of a loose wire
        flat = {tr.n for tr, tw in zip(self.trials, self._tw) if not np.any(tw.first)}
        timed = sum(1 for r in self.results.values() if not r.found and r.trial.n in flat and r.raw is not None)
        missed = len(self.results) - found - timed
        msg = f"{why}: {found + timed} of {len(self.trials)} stimuli recorded"
        if timed:
            msg += f" ({timed} at a level of 0, timed from the others)"
        failed, self._out_failed = self._out_failed, None     # the output stopped early (output_failed): why, "" if not known
        if missed and failed is not None:
            msg += f"; {missed} couldn't be lined up"       # (the output had stopped: not the wire)
        elif missed:
            msg += (f"; {missed} couldn't be lined up (the recorded stimulus didn't match what was "
                    "sent: check the wire from the output to the input)")
        if failed:
            msg += f". {failed}"
        bad = bool(missed) or failed is not None
        self.show_message(msg, error=bad)
        self.main._stim_message(msg, error=bad)
        self._update_buttons()
        self.main._update_stim_chip()

    def chip_text(self) -> str:
        if not self.running:
            return ""
        n = min(self.next_i, len(self.trials))
        cur = self.trials[n - 1] if n else None
        text = f"Stimulus {n} of {len(self.trials)}"
        if cur is not None:
            text += " · " + T.describe(self._run["protocol"], self._run["shape"], cur.a, cur.b)
        wait = self._next_fire - time.monotonic()
        if n < len(self.trials) and not self.paused and 1 <= wait < float("inf"):
            text += f" · {'not acquiring, ' if self.resting else ''}next in {int(wait)} s"
        return ("Paused · " if self.paused else "") + text

    def _drain(self):
        if self._q is None or self.capture is None:
            return
        while True:
            try:
                c = self._q.get_nowait()
            except Exception:
                break
            self.capture.add(c.t, c.data)

    def _tick(self):
        if self.capture is None:
            return
        self._drain()
        p = self._run["protocol"]
        for r in self.capture.resolve(p):
            self._add_result(r)
        if not self.running:
            return
        now = time.monotonic()
        if (self._full and self._out_on and self.next_i < len(self.trials)
                and self._output_ended_early(now)):
            self.output_failed()              # the rest was never sent: stop here, and say so (during a rest too)
            return
        lead = self._wake_lead()
        if self.resting:
            if self.paused or now < self._next_fire - lead:
                return
            if not self._wake():
                return
        if not self.main.backend.running:
            self.stop_protocol("Acquisition stopped")
            return
        if self.next_i < len(self.trials):
            if (self.next_i and not self.paused and not self.capture.pending
                    and (self._full or not self.main.stim_out.busy)        # (whole protocol: it's always busy)
                    and self._next_fire - now >= max(REST_MIN_S, lead + 1.0)):
                self._rest()                  # this one's data is in; nothing to record till the next
                return
            held = float(self.capture.t[-1] - self.capture.t[0]) if self.capture.t.size else 0.0
            if self._full:
                if not self._out_on:              # the start, or Resume: send the rest of it, once
                    if self.paused or now < self._next_fire or held < self._pre_s() + 0.05:
                        return                    # (the baseline before it isn't recorded yet)
                    if self.main.stim_out.busy:   # (Resume: the last stimulus is still finishing)
                        return
                    if not self._start_output(self.next_i):
                        return
                if not self._sched:
                    started = getattr(self.main.stim_out, "started_at", None)
                    if started is None:
                        return                    # still being written to the output
                    first, dt, n = self._sched_from
                    self._sched = {first + j: started + j * dt for j in range(n)}
                    self._next_fire = self._sched[self.next_i]
                if self.paused or now < self._next_fire:
                    return
                self._mark_trial(self.next_i)     # the output plays it now: line it up and log it
                return
            if self.paused or now < self._next_fire or held < self._pre_s() + 0.05:
                return                        # (the baseline before it isn't recorded yet)
            if self.main.stim_out.busy or not self.capture.can_send(p.gap_s):
                return                        # too soon after the last one; try again shortly
            tr = self.trials[self.next_i]
            try:
                t = T.make_trial(self._run["stimulus"], p, tr.a, tr.b, self._run["out_rate"],
                                 self._run["stimulus2"], self._run["outs"])
            except ValueError as e:
                self.stop_protocol(f"Stopped at stimulus {tr.n}: {e}")
                return
            label = (f"Stimulus {tr.n}/{len(self.trials)}: "
                     + T.describe(p, self._run["shape"], tr.a, tr.b))
            if not self.main.send_wave(t.wave, label, t.stimulus, channels=t.channels,
                                       stimulus2=t.stimulus2):
                self.stop_protocol(f"Stopped at stimulus {tr.n}")
                return
            # lined up on the first output's waveform: that's the one recorded (Line up on)
            self.capture.sent(tr, t.first, self._run["out_rate"], t.delay_ms)
            self._bar_now(tr.n)
            self._sent_in_recording.append(tr.n)
            self._sent[tr.n] = (label, t.stimulus, t.stimulus2, t.delay_ms)
            self.next_i += 1
            self._next_fire = max(self._next_fire + p.gap_s, now + 0.05)
            self.main._update_stim_chip()
        elif not self.capture.pending:
            self._end("Protocol finished")
            if self.main.btn_run.isChecked() and self.main.settings.value("record_stim", "none") != "none":
                self.main.btn_run.setChecked(False)   # its last window is in: stop now, no tail

    # ======================================================================
    # results
    # ======================================================================
    def set_saving_windows(self, on: bool) -> None:
        """Record turned on or off during a protocol: save the stimuli from now on, or not."""
        self._windows = on

    def _bar_now(self, n: int, i: int | None = None) -> None:
        """A stimulus just went out, its trial to be saved: its bar on the live history now, where the
        trial should start, so it comes in at the right edge with the trace (as Simple Stimulus's do,
        windowsaver), not later in the middle once the trial is saved. `i`: its index in the whole
        protocol sent as one waveform, so its place can come from the output's clock."""
        if not self._windows or not hasattr(self.main, "mark_trial_sent") or not self.capture.pending:
            return
        self._bars[n] = i
        at = self._clock_start(i)
        if at is not None:
            self.main.mark_trial_sent(at, exact=True)
            return
        from .liveview import STIM_LATENCY_S        # (none found yet: from when it was sent)
        c = self.capture
        pd = c.pending[-1]
        lag = c.typical_lag() if c.lags else STIM_LATENCY_S
        self.main.mark_trial_sent(pd.t_fire + pd.delay_s + lag - self._ahead(pd.delay_s))

    def _ahead(self, delay_s: float) -> float:
        """How far ahead of a stimulus's time 0 its saved trial starts (Capture._saved): Before
        ahead of the stimulus's first sample, leading baseline segments and all; not Before
        ahead of its time 0."""
        before = self._run["protocol"].before_ms / 1000.0
        return delay_s + before if self.capture.after_from_end else max(before, delay_s)

    def _clock_start(self, i: int | None) -> float | None:
        """Where trial i's saved window starts (a time of the stream), from the output's clock:
        the whole protocol is one waveform, so once one of its trials is found in the recording,
        every other one's place follows from it. None till then, and once the stream restarts."""
        o = getattr(self, "_origin", None)
        if i is None or o is None or o[1] != getattr(self.main, "_t_shift", 0.0):
            return None
        first, dt, _ = self._sched_from
        delay = self._tw[i].delay_ms / 1000.0
        return o[0] + (i - first) * dt + delay - self._ahead(delay)

    def _learn_clock(self, i: int, t0: float) -> None:
        """Trial i (of the waveform playing) was found starting at t0: where the waveform
        starts in the stream, and the bars of the trials sent but not saved yet moved there."""
        first, dt, _ = getattr(self, "_sched_from", (0, 0.0, 0))
        if not (self._full and self._out_on) or i < first or self._clock_start(i) is not None:
            return                                      # (one of an earlier waveform; already known)
        self._origin = (t0 - self._tw[i].delay_ms / 1000.0 - (i - first) * dt,
                        getattr(self.main, "_t_shift", 0.0))
        for k, j in enumerate(self._bars.values()):
            at = self._clock_start(j)
            if at is not None:
                self.main.move_sent_bar(k, at)

    def _save_window(self, r: T.Result) -> None:
        """One stimulus's window as a trial of its own: Before to After, every channel,
        with the stimulus that was sent, so Analysis groups it with the identical ones."""
        if r.trial.n in self._bars:
            i = self._bars.pop(r.trial.n)
            self.main.drop_sent_bar()                   # the real one goes on below, once saved
            if i is not None and r.found and np.isfinite(r.t0):
                self._learn_clock(i, r.t0)
        if r.raw is None or self.capture is None or r.trial.n not in self._sent:
            return
        import json
        main, run = self.main, self._run
        p = run["protocol"]
        label, s1, s2, delay_ms = self._sent[r.trial.n]
        rate = self.capture.rate
        at = r.raw_before_s                             # the stimulus's time 0 is here in the trial
        sent = {"t": at - delay_ms / 1000.0, "rate": run["out_rate"], "settings": s1.to_dict(),
                "output": run["outs"][0]}
        if s2 is not None:
            sent["second"] = {"output": run["outs"][1], "settings": s2.to_dict()}
        tr = r.trial
        trials = {"protocol": p.to_dict(), "stimulus": run["stimulus"].to_dict(),
                  "trials": [{"n": tr.n, "rep": tr.rep, "a": tr.a, "b": tr.b, "found": bool(r.found),
                              "use": bool(r.use), "t": at if r.found else None}]}
        path = session.next_trial_path(main._ensure_session_dir())
        try:
            recorder.write_trial(path, main.backend, r.raw, rate,
                                 {"stimuli": json.dumps([sent]), "trials": json.dumps(trials),
                                  **({"label": main.trial_label} if main.trial_label else {})},
                                 [{"t": at, "sample_index": int(round(at * rate)), "text": label}])
        except OSError as e:
            self.show_message(f"Couldn't save stimulus {tr.n}: {e}", error=True)
            return
        main.session_trial_added(path)
        if np.isfinite(r.t0):                           # a trial bar on the live history
            main.mark_trial_start(r.t0 - r.raw_before_s, r.raw.shape[1] / rate)
        self._trials_timer.start()                      # show them, a few at a time

    def _trials_saved(self) -> None:
        main = self.main
        main.analysis_page.source_changed()             # new trials to analyze and group
        main._trial_changed(started=False)

    def _add_result(self, r: T.Result):
        self.results[r.trial.n] = r
        if self._windows:
            self._save_window(r)
        elif r.trial.n in self._bars:                   # Record went off since: not saved, no bar
            self._bars.pop(r.trial.n)
            self.main.drop_sent_bar()
        if not r.found:
            r.use = False                               # kept with the recording (_save_to_trial)
        # Low lag: this runs while acquiring, so no `placed` here (nothing that can be set has
        # changed, and it rebuilds the whole Complex Stimulus page: 17 ms a stimulus).
        self.progressed.emit()

    # ======================================================================
    # theme, messages
    # ======================================================================
    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        self._settings_changed()

    def shutdown(self) -> None:
        """Called when the window closes: stop any protocol."""
        if self.running:
            self.stop_protocol("Window closed")
        self.timer.stop()
        if self._q is not None:
            self.main.backend.unsubscribe(self._q)
            self._q = None

    def show_message(self, text: str, error: bool = False):
        t = style.tokens(self._mode)
        self.message.setStyleSheet(f"color: {t['error'] if error else t['muted']}")
        self.message.setText(text)

    # ======================================================================
    # saving
    # ======================================================================
    def _save_to_trial(self):
        """Keep the protocol and each trial's values and timing with the recording."""
        rec = self.main.recorder
        if not rec.recording or not self._run or not self._sent_in_recording:
            return
        import json
        trials = []
        for tr in self.trials:
            if tr.n not in self._sent_in_recording:   # sent in an earlier trial (before a rest), or not yet
                continue
            r = self.results.get(tr.n)
            trials.append({"n": tr.n, "rep": tr.rep, "a": tr.a, "b": tr.b,
                           "found": bool(r and r.found), "use": bool(r and r.use),
                           "t": (r.t0 - rec.trial_start) if (r and r.found) else None})
        saved = {"protocol": self._run["protocol"].to_dict(), "stimulus": self._run["stimulus"].to_dict(),
                 "trials": trials}
        if self._run.get("stimulus2") is not None:
            saved["output"] = self._run["outs"][0]
            saved["second"] = {"output": self._run["outs"][1], "stimulus": self._run["stimulus2"].to_dict()}
        rec.set_attr("trials", json.dumps(saved))

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save protocol", "protocol.json", "Protocol (*.json)")
        if path:
            Path(path).write_text(self.protocol_from_widgets().dumps(), encoding="utf-8")
            self.show_message(f"Saved to {Path(path).name}")

    def _load(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load protocol", "", "Protocol (*.json)")
        if not path:
            return
        try:
            p = T.Protocol.loads(Path(path).read_text(encoding="utf-8"))
        except (ValueError, OSError) as e:
            self.show_message(str(e), error=True)
            return
        self._load_protocol_into_widgets(p)
