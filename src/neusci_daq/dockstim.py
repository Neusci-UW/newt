"""The stimulator docked under Trials on the Record page: what Simple Stimulus is set to
send (a small labeled picture, the stimulus in a line, how many and how often, Raise) and
Send one, so students can stimulate and watch without changing tabs.

It holds no settings of its own and changes none: they are Simple Stimulus's (`page`),
changed there ("edit…"). Start, on the run bar, sends them all. The ▾ folds it down to its header.
"""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtWidgets

from . import stim as stimmod
from . import style
from .designparts import StimPicture
from .simplestim import DIM, MODES, WAVES, PulseDiagram, TimeSpin
from .simplestimulus import time_text

NOUNS = {"single": "pulse", "pair": "pulse pair", "train": "train", "sine": "sine wave", "triangle": "triangle wave"}


def simple_plan(page) -> dict:
    """What Start sends with Simple Stimulus, from the page's settings: how many stimuli
    (0: until Stop) and how far apart and, with Raise on, the amplitudes they run through
    (`steps` of them, from Amplitude to `top`, the last one at or under Raise's limit)."""
    d = page.values()
    n, by, to, a = page.run_repeats(), float(d["ramp_by"]), float(d["ramp_to"]), float(d["level"])
    steps = 0
    if d["ramp"]:
        steps = int((to - a) / by + 1e-9) + 1 if by and (to - a) / by >= 0 else 1
    count = n or steps                           # Repeats on "until Stop": Raise's limit ends it
    top = a + (steps - 1) * by if steps else a
    last = a + (min(count, steps) - 1) * by if steps else a
    return dict(mode=d["mode"], count=count, repeats=n, every=page.spacing_s(), steps=steps, by=by,
                first=a, last=last, top=top)


def plan_lines(page, units: str) -> list[str]:
    """The docked stimulator's lines for simple_plan: how many and how often, and Raise."""
    p = simple_plan(page)
    n, steps = p["count"], p["steps"]
    out = [f"{n} stimuli, one every {p['every']:.3g} s" if n > 1 else
           ("1 stimulus" if n == 1 else f"One every {p['every']:.3g} s, until Stop")]
    if steps > 1:
        text = f"Raise {p['first']:g} → {p['top']:g} {units} by {abs(p['by']):g}"
        if p["repeats"] and p["repeats"] < steps:
            text += f": {p['repeats']} of the {steps} steps"
        elif p["repeats"] > steps:
            text += f", then {p['repeats'] - steps} more at {p['top']:g} {units}"
        out.append(text)
    return out


def timing_line(how: str, more) -> str:
    """The docked stimulator's notice when a saved trial won't know exactly when its stimulus
    started (main.stim_timing): rich text with a "Record it…" link, "" when it will."""
    if not how:
        return ""
    if how == "matched":
        says = f"Saved trials are lined up on {more or 'the first channel'}’s response: it can sit a few ms late."
    else:
        says = f"In saved trials its time is good to about {max(1, round(float(more) * 1000))} ms."
    return f"<b>Not recorded on a channel.</b> {says} <a href='#record'>Record it…</a>"


class DockedStimulator(QtWidgets.QFrame):
    def __init__(self, main, page):
        super().__init__()
        self.main, self.page = main, page
        self._mode = style.LIGHT
        self.setObjectName("dockStim")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(230)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(6)
        self.lamp = QtWidgets.QLabel()
        self.title = QtWidgets.QLabel("<b>Simple Stimulus</b>")
        self.btn_edit = QtWidgets.QPushButton("edit…")
        self.btn_edit.setFlat(True)
        self.btn_edit.setToolTip("Open Acquisition › Simple Stimulus to change the stimulus, how many are sent "
                                 "and how often, and Raise")
        self.btn_fold = QtWidgets.QToolButton(autoRaise=True, checkable=True)
        self.btn_fold.setToolTip("Fold the stimulator away")
        self.btn_fold.setAccessibleName("Show or hide the stimulator")
        head.addWidget(self.lamp)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.btn_edit)
        head.addWidget(self.btn_fold)
        v.addLayout(head)

        self.body = QtWidgets.QWidget()
        b = QtWidgets.QVBoxLayout(self.body)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(6)
        self.diagram = PulseDiagram()
        self.diagram.setMinimumHeight(110)
        self.diagram.setMaximumHeight(110)
        self.diagram.pad = 40
        b.addWidget(self.diagram)
        self.what = QtWidgets.QLabel()               # Single pulse · 4 V · 100 ms
        self.what.setWordWrap(True)
        b.addWidget(self.what)
        self.plan = QtWidgets.QLabel()               # 10 stimuli, one every 2 s / Raise 4 → 8 V by 0.2
        self.plan.setWordWrap(True)
        b.addWidget(self.plan)
        self.btn_fire = QtWidgets.QPushButton("Send one")
        self.btn_fire.setMinimumHeight(28)
        self.btn_fire.setToolTip("Send the stimulus once, now. Start sends them all")
        b.addWidget(self.btn_fire, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.last = QtWidgets.QLabel()
        self.last.setWordWrap(True)
        b.addWidget(self.last)
        self.timing = QtWidgets.QLabel()             # the stimulus isn't recorded: how close its time will be
        self.timing.setObjectName("timing")
        self.timing.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.timing.setWordWrap(True)
        self.timing.setToolTip("Complex Stimulus › Output › Record on: wire the output to a spare input, "
                               "and each stimulus is lined up on it exactly")
        self.timing.linkActivated.connect(lambda _href: main.tabs.show_tab("stim"))
        self.timing.hide()
        self._timing_shown = None
        b.addWidget(self.timing)
        v.addWidget(self.body)

        self.btn_edit.clicked.connect(lambda: main.tabs.show_tab("simple"))
        self.btn_fold.toggled.connect(self._fold)
        self.btn_fire.clicked.connect(page.fire)
        page.changed.connect(self.sync)
        page.state_changed.connect(self.refresh)
        self.timer = QtCore.QTimer(self, interval=300, timeout=self.refresh)

        self.btn_fold.setChecked(not main.settings.value("dock_stim_open", True, type=bool))
        self._fold(self.btn_fold.isChecked())
        self.sync()

    # -- the page's settings, shown here (they're changed on Simple Stimulus) ------------
    def sync(self) -> None:
        d = self.page.values()
        units = self.main.cfg.stim_units or "V"
        self.what.setText(f"{dict(MODES)[d['mode']]} · {self.page.describe()}")
        self.plan.setText("\n".join(plan_lines(self.page, units)))
        self._draw(d)
        self.refresh()

    def _draw(self, d: dict) -> None:
        units, mode = self.main.cfg.stim_units or "V", d["mode"]
        labels = {"amp": f"{d['level']:g} {units}", "width": time_text(d['width'])}
        if mode == "pair":
            labels["gap"] = time_text(d['interval'])
        elif mode == "train":
            labels["gap"] = f"{d['rate']:g} Hz"
            labels["count"] = f"{d['count']} pulses"
        elif mode in WAVES:
            labels.update(freq=f"{d['freq']:g} Hz", dur=time_text(d['dur']))
        t = style.tokens(self._mode)
        self.diagram.show_values(mode, labels, (t["focus"], DIM[self._mode], t["subtle"], t["field_border"]))

    def refresh(self) -> None:
        main, page = self.main, self.page
        t = style.tokens(self._mode)
        state, ok = page.state()
        busy = main.stim_out is not None and main.stim_out.busy
        state = state.replace(" on the Record page", "")
        self.lamp.setText(f"<span style='color:{'#1e8e3e' if ok else t['error']}'>●</span>")
        self.lamp.setToolTip(state)
        self.btn_fire.setEnabled(ok and not busy and not page.repeating)
        last = page.last_sent()
        msg = page.message.text()
        if msg and page.message.styleSheet().find(t["error"]) >= 0:
            self.last.setStyleSheet(f"color: {t['error']}")
            self.last.setText(msg)
        else:
            self.last.setStyleSheet(f"color: {t['subtle']}")
            text = (state if not ok or page.repeating else
                    (f"Last: {' · '.join(last.split('   ')[:2])}" if last else "Ready"))
            if msg and ok and not page.repeating:        # why repeating stopped, a preset loaded, …
                text = f"{msg}\n{text}"
            self.last.setText(text)
        # with Record on and no channel recording the stimulus: how close its time will be
        rec = getattr(main, "btn_rec", None)
        note = timing_line(*main.stim_timing()) if rec is not None and rec.isChecked() else ""
        if (note, self._mode) != self._timing_shown:
            self._timing_shown = (note, self._mode)
            ground, ink = style.NOTICE[self._mode if self._mode in style.NOTICE else style.LIGHT]
            self.timing.setStyleSheet(f"QLabel#timing {{ background: {ground}; color: {t['ink']};"
                                      f" border-radius: 6px; padding: 4px 8px; }}")
            self.timing.setText(note.replace("<b>", f"<b style='color:{ink}'>"))
            self.timing.setVisible(bool(note))

    # -- state -------------------------------------------------------------------------
    def _fold(self, folded: bool) -> None:
        self.body.setVisible(not folded)
        self.btn_fold.setArrowType(QtCore.Qt.ArrowType.RightArrow if folded else QtCore.Qt.ArrowType.DownArrow)
        self.main.settings.setValue("dock_stim_open", not folded)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()
        self.timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QFrame#dockStim {{ background: {t['ground']}; border-top: 1px solid {t['line']}; }}"
                           f"QPushButton {{ padding: 3px 10px; }}")
        self.btn_edit.setStyleSheet(f"QPushButton {{ color: {t['focus']}; background: transparent; border: none;"
                                    f" padding: 0 2px; }}")
        self.plan.setStyleSheet(f"color: {t['subtle']}")
        self.sync()


def complex_plan(tr) -> str:
    """What Start runs with Complex Stimulus (`tr`: the protocols page, its check passed):
    6 stimuli × 3 repeats = 18 trials, one every 2 s."""
    total, reps, gap = tr.chk.n_trials, max(1, tr.protocol.repeats), tr.protocol.gap_s
    many = f"{total // reps} stimuli × {reps} repeats = {total} trials" if reps > 1 else f"{total} stimuli"
    return f"{many}, one every {gap:g} s"


class DockedDesign(QtWidgets.QFrame):
    """Complex Stimulus's stimulus, docked under Trials instead: a small picture of every
    trial, what Start will run, and the progress. It's changed on Complex Stimulus
    ("edit…"); Start and Stop, on the run bar, run and end it."""

    MAX_DRAWN = 10                   # trials drawn in the small picture

    def __init__(self, main):
        super().__init__()
        self.main = main
        self._mode = style.LIGHT
        self.setObjectName("dockStim")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(230)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)
        head = QtWidgets.QHBoxLayout()
        self.lamp = QtWidgets.QLabel()
        self.title = QtWidgets.QLabel("<b>Complex Stimulus</b>")
        self.btn_edit = QtWidgets.QPushButton("edit…")
        self.btn_edit.setFlat(True)
        self.btn_edit.setToolTip("Open Acquisition › Complex Stimulus to change the stimulus or the trials")
        head.addWidget(self.lamp)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.btn_edit)
        v.addLayout(head)
        self.picture = StimPicture()
        self.picture.compact = True
        self.picture.setMinimumHeight(80)
        self.picture.setMaximumHeight(80)
        v.addWidget(self.picture)
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        v.addWidget(self.what)
        self.plan = QtWidgets.QLabel()               # 6 stimuli × 3 repeats = 18 trials, one every 2 s
        self.plan.setWordWrap(True)
        v.addWidget(self.plan)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        v.addWidget(self.progress)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        v.addWidget(self.status)

        self.btn_edit.clicked.connect(lambda: main.tabs.show_tab("stim"))
        main.trials_page.placed.connect(self.redraw)
        self.timer = QtCore.QTimer(self, interval=300, timeout=self.refresh)

    def _run(self) -> None:
        """What the run bar's Start does with Stimulus on Complex."""
        tr = self.main.trials_page
        if tr.varying:
            if not tr.run_protocol():
                self.refresh()                  # its summary says what's missing
        else:
            self.main.fire_stimulus()

    def redraw(self) -> None:
        """The small picture: every trial (up to MAX_DRAWN), the first bold."""
        if not self.isVisible():
            return
        main = self.main
        s = stimmod.to_segments(main.stimulus)
        n = main.stimulus_page.n_trials.value() if hasattr(main, "stimulus_page") else 1
        waves, ids = [], []
        for t in list(range(1, min(n, self.MAX_DRAWN))) + [0]:
            try:
                waves.append(s.at_trial(t).waveform(main.cfg.stim_rate))
                ids.append(t)
            except (ValueError, OSError):
                pass
        self.picture.set_data(waves, [], [], -1, [], main.cfg.stim_rate, "V", 1.0, trial_ids=ids, n_trials=n)
        self.refresh()

    def refresh(self) -> None:
        main, tr = self.main, self.main.trials_page
        t = style.tokens(self._mode)
        running = tr.running
        what, plan = main.describe_stimuli(), ""
        if tr.varying and tr.chk is not None:
            plan = complex_plan(tr) if tr.chk.ok else (tr.chk.errors[0] if tr.chk.errors else "Not ready")
        self.what.setText(what if len(what) < 140 else what[:137] + "…")
        self.plan.setText(plan)
        self.plan.setVisible(bool(plan))
        if running:
            n = min(tr.next_i, len(tr.trials))
            self.progress.setMaximum(max(1, len(tr.trials)))
            self.progress.setValue(n)
            state, ok = f"Stimulus {n} of {len(tr.trials)}" + (" · paused" if tr.paused else ""), True
        elif tr.varying and tr.chk is not None and not tr.chk.ok:
            state, ok = "Fix it on Complex Stimulus (edit…).", False
        elif tr.varying and not any(c.physical == main.cfg.stim_monitor for c in main.cfg.channels):
            # trials are lined up on the recorded stimulus: Start records it on a spare input
            spare = main.spare_input()
            state, ok = ((f"Start adds a Stim channel on {spare} to line the trials up.", True) if spare else
                         ("No spare input to record the stimulus on: free one up so trials can be lined up.", False))
        else:
            state, ok = "Ready", True
        self.progress.setVisible(running)
        self.status.setText(state)
        self.status.setStyleSheet(f"color: {t['subtle'] if ok else t['error']}")
        self.lamp.setText(f"<span style='color:{'#1e8e3e' if ok else t['error']}'>●</span>")

    def showEvent(self, ev):
        super().showEvent(ev)
        self.redraw()
        self.timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QFrame#dockStim {{ background: {t['ground']}; border-top: 1px solid {t['line']}; }}"
                           f"QPushButton {{ padding: 3px 6px; }}")
        self.btn_edit.setStyleSheet(f"QPushButton {{ color: {t['focus']}; background: transparent; border: none;"
                                    f" padding: 0 2px; }}")
        self.what.setStyleSheet(f"color: {t['muted']}")
        self.plan.setStyleSheet(f"color: {t['subtle']}")
        self.picture.apply_theme(mode)
        self.redraw()


class DockedTimed(QtWidgets.QFrame):
    """With the run bar's Stimulus on None, under Trials: Start acquires for a set time,
    Acquisitions times, with an optional wait between (acquiring stops while it waits). With
    Record on, each one is a trial of its own. Acquiring stops after the last."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self._mode = style.LIGHT
        self.rep = 0                      # 1..n while running, 0 when not
        self.waiting = False
        self._until = 0.0                 # when this acquisition (or wait) ends, monotonic
        self.setObjectName("dockStim")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(230)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)
        v.addWidget(QtWidgets.QLabel("<b>Timed acquisition</b>"))
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(4)
        st = main.settings
        self.length = TimeSpin(0, 36000, 1, "s", "How long each acquisition lasts after Start. "
                                  "0 (until Stop): Start acquires until you press Stop")
        self.length.setSpecialValueText("until Stop")
        self.length.setValue(float(st.value("timed_s", 0.0)))
        self.repeats = QtWidgets.QSpinBox(minimum=1, maximum=1000)
        self.repeats.setKeyboardTracking(False)
        self.repeats.setToolTip("How many acquisitions Start makes; with Record on, each is a trial of its own")
        self.repeats.setValue(int(st.value("timed_n", 1)))
        self.wait = TimeSpin(0, 36000, 1, "s", "Time between one acquisition's end and the next one's start "
                                "(acquiring stops while waiting). 0: straight after")
        self.wait.setValue(float(st.value("timed_wait", 0.0)))
        form.addRow("Acquire for", self.length)
        form.addRow("Acquisitions", self.repeats)
        form.addRow("Wait", self.wait)
        v.addLayout(form)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        v.addWidget(self.progress)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        for key, w in (("timed_s", self.length), ("timed_n", self.repeats), ("timed_wait", self.wait)):
            w.valueChanged.connect(lambda val, key=key: (self.main.settings.setValue(key, val), self._show()))
        self.timer = QtCore.QTimer(self, interval=100, timeout=self._tick)
        self._show()

    @property
    def running(self) -> bool:
        return self.rep > 0

    def begin(self) -> None:
        """Start was pressed (acquiring has started): the first acquisition (none to time
        with Acquire for at 0: acquiring goes on until Stop)."""
        import time
        if self.length.value() <= 0:
            return
        self.rep, self.waiting = 1, False
        self._until = time.monotonic() + self.length.value()
        self.timer.start()
        self._lock(True)
        self._show()

    def halt(self) -> None:
        """Stop, Esc, or the last one ended."""
        if not self.running:
            return
        self.rep, self.waiting = 0, False
        self.timer.stop()
        self._lock(False)
        self._show()

    def _lock(self, on: bool) -> None:
        for w in (self.length, self.repeats, self.wait):
            w.setEnabled(not on)

    def _tick(self) -> None:
        import time
        main = self.main
        if not main.btn_run.isChecked():
            self.halt()
            return
        now = time.monotonic()
        if now < self._until:
            self._show(now)
            return
        if self.waiting:                                 # the wait is over: the next one
            self.waiting = False
            self._until = now + self.length.value()
            if not main.resume_acquiring(keep_trace=True):
                self.halt()
                return
        elif self.rep >= self.repeats.value():           # the last one: done
            self.halt()
            main.btn_run.setChecked(False)
            main.statusBar().showMessage("Timed acquisition finished", 10000)
            return
        else:
            self.rep += 1
            if self.wait.value() > 0:                    # stop acquiring until the next
                self.waiting = True
                self._until = now + self.wait.value()
                main.rest_acquiring()
                main._lock_channels(True)
            else:                                        # straight on: a new trial, same stream
                self._until = now + self.length.value()
                if main.recorder.recording:
                    main._stop_block()
                    main._start_block()
        self._show(now)

    def _show(self, now: float | None = None) -> None:
        import time
        n, t, w = self.repeats.value(), self.length.value(), self.wait.value()
        self.repeats.setEnabled(t > 0 and not self.running)
        self.wait.setEnabled(t > 0 and n > 1 and not self.running)
        if not self.running:
            total = n * t + (n - 1) * w
            self.progress.setVisible(False)
            if t <= 0:
                self.status.setText("Start acquires until you press Stop")
                return
            self.status.setText(f"Start acquires {n} × {t:g} s" + (f", {w:g} s apart" if n > 1 and w else "")
                                + (f" ({total:g} s in all)" if n > 1 else ""))
            return
        now = time.monotonic() if now is None else now
        left = max(0.0, self._until - now)
        self.progress.setVisible(True)
        self.progress.setMaximum(n * 100)
        frac = 0.0 if self.waiting else 1.0 - left / max(t, 1e-9)     # of this one (none yet, waiting)
        self.progress.setValue(int((self.rep - 1 + frac) * 100))
        self.status.setText(f"Acquisition {self.rep} of {n} · next in {left:.0f} s" if self.waiting
                            else f"Acquisition {self.rep} of {n} · {left:.0f} s left")

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QFrame#dockStim {{ background: {t['ground']}; border-top: 1px solid {t['line']}; }}"
                           f"QPushButton {{ padding: 3px 6px; }}")
        self.status.setStyleSheet(f"color: {t['muted']}")
