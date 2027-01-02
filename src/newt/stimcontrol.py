"""The main window's stimulator: the stimulus, Fire, Repeat, Stop, the output and the
stimulus monitor."""
from __future__ import annotations

import json

import numpy as np

from . import stim as stimmod
from .channels import ChannelRow, ChannelStrip
from .config import Channel, no_channels, valid_inputs
from .stim import Stimulus
from .stimeditors import StimEditors
from . import colors
from .mainparts import LIVE
from pyqtgraph.Qt import QtCore

START_SETTLE_MS = 300    # acquiring this long before a stimulus that started it is sent


class StimulatorMixin:
    # -- stimulator ----------------------------------------------------------
    def _saved_stimulus(self, key: str = "stimulus") -> Stimulus | None:
        """The stimulus remembered under `key`: "stimulus" (always one: with nothing saved, no
        segments yet, for students to add) or "stimulus2" (None when only one output is used)."""
        empty = Stimulus(shape="segments", parts=[]) if key == "stimulus" else None
        try:
            d = json.loads(self.settings.value(key, "") or "{}")
            return Stimulus.from_dict(d) if d else empty
        except Exception:
            return empty

    # -- a second output ---------------------------------------------------------
    @property
    def second_output(self) -> str:
        """The output a second stimulus goes to: the one the first isn't on."""
        return stimmod.other_output(self.cfg.stim_output)

    def set_stimulus2(self, s: Stimulus | None) -> None:
        """A stimulus for the other output too (sent with the first, from the same start),
        or None for one output only."""
        if self.stim_out is not None and self.stim_out.busy:
            self.stop_stimulus()
        self._stimulus2_edited(s)
        if hasattr(self, "stim_editors"):
            self.stim_editors.outputs_changed()

    def _stimulus2_edited(self, s: Stimulus | None) -> None:
        self.stimulus2 = s
        self.settings.setValue("stimulus2", json.dumps(s.to_dict()) if s is not None else "")
        if hasattr(self, "protocol_runner"):
            self.protocol_runner.stimulus_changed()

    def stimulus_waves(self, trial: int = 0) -> tuple[list[str], np.ndarray]:
        """(outputs, waveform) Fire sends: the first stimulus on its output and the second,
        if any, on the other, as trial `trial` (0 = the first) sends them. Raises
        ValueError, naming the output when there are two."""
        cfg = self.cfg
        streams = [(cfg.stim_output, self.stimulus.at_trial(trial))]
        if self.stimulus2 is not None:
            streams.append((self.second_output, self.stimulus2.at_trial(trial)))
        waves = {}
        for out, s in streams:
            try:
                waves[out] = s.waveform(cfg.stim_rate)
            except ValueError as e:
                raise ValueError(f"{out}: {e}" if len(streams) > 1 else str(e)) from None
        return stimmod.combine(waves)

    def describe_stimuli(self, trial: int | None = None) -> str:
        """What Fire sends, for comments and messages: with two outputs, each by name.
        With `trial`, that trial's version, prefixed "Trial n:"."""
        cfg = self.cfg
        s1, s2 = self.stimulus, self.stimulus2
        if trial is not None:
            s1, s2 = s1.at_trial(trial), (s2.at_trial(trial) if s2 is not None else None)
        text = s1.describe(cfg.stim_units, cfg.stim_scale)
        if s2 is not None:
            text = (f"{cfg.stim_output}: {text}; {self.second_output}: "
                    + s2.describe(cfg.stim_units, cfg.stim_scale))
        return text if trial is None else f"Trial {trial + 1}: {text}"

    def repeat_trials(self) -> int:
        """How many trials Repeat steps through: Complex Stimulus's How many when a
        segment changes from trial to trial, else 1 (the same stimulus every time)."""
        steps = self.stimulus.steps or (self.stimulus2 is not None and self.stimulus2.steps)
        page = getattr(self, "complex_page", None)
        return max(1, page.n_trials.value()) if steps and page is not None else 1

    def set_stimulus(self, s: Stimulus) -> None:
        """Use stimulus `s` for Fire and Repeat, and show it on Complex Stimulus."""
        self._stimulus_edited(s)
        if hasattr(self, "stim_editors"):
            self.stim_editors.set_stimulus(s)

    def _stimulus_edited(self, s: Stimulus) -> None:
        """The stimulus that Fire and Repeat send (remembered between runs)."""
        self.stimulus = s
        self.settings.setValue("stimulus", json.dumps(s.to_dict()))
        if hasattr(self, "protocol_runner"):
            self.protocol_runner.stimulus_changed()

    def open_stim_window(self) -> StimEditors:
        """Show the Complex Stimulus tab."""
        self.tabs.show_tab("stim")
        return self.stim_editors

    def _stim_message(self, text: str, error: bool = False) -> None:
        self.statusBar().showMessage(("⚠ " if error else "") + text, 10000)
        self.stim_editors.show_message(text, error)

    def _escape(self):
        if self.protocol_runner.running:              # stopping a stimulus always comes first
            self.stop_stimulus()
            return
        if self.repeating or getattr(getattr(self, "simple_page", None), "repeating", False) \
                or (self.stim_out is not None and self.stim_out.busy):
            self.stop_stimulus()
            self._stim_message("Stimulus stopped")
            return
        self.clear_readout()                     # nothing to stop: the cursor or highlight goes

    def fire_stimulus(self, trial: int | None = None) -> bool:
        """Send the current stimulus once (as trial `trial`, 0 = the first, when given).
        Returns False (with a message) if it can't."""
        if self.stim_out is None:
            self._stim_message("The stimulator needs the nidaqmx (or simulated) backend.", error=True)
            return False
        if self.protocol_runner.running:
            self._stim_message("A protocol is running (Acquisition › Complex Stimulus); stop it first.", error=True)
            return False
        try:
            chans, wave = self.stimulus_waves(trial or 0)
            desc = self.describe_stimuli(trial)
            s1, s2 = self.stimulus, self.stimulus2
            if trial is not None:                # what was sent, for the recording
                s1, s2 = s1.at_trial(trial), (s2.at_trial(trial) if s2 is not None else None)
        except ValueError as e:
            self._stim_message(str(e), error=True)
            return False
        return self.send_wave(wave, desc, s1, channels=chans, stimulus2=s2)

    def _fire_repeat_trial(self) -> bool:
        """Repeat's next send: per-trial changes step on each repeat, starting over
        after the last trial."""
        n = self.repeat_trials()
        if n == 1:
            return self.fire_stimulus()
        t = self._repeat_i % n
        if not self.fire_stimulus(t):
            return False
        self._repeat_i = t + 1
        return True

    def send_wave(self, wave, desc: str, stimulus: Stimulus | None = None,
                  channels: list[str] | None = None, stimulus2: Stimulus | None = None) -> bool:
        """Send `wave` (volts at the output rate; one row per output in `channels` for
        two), and note it as a comment and save the `stimulus` (and `stimulus2`, on the
        other output) it came from with the trial while recording."""
        channels = channels or [self.cfg.stim_output]
        if self.stim_out is None:
            self._stim_message("The stimulator needs the nidaqmx (or simulated) backend.", error=True)
            return False
        if self.mode != LIVE and not self.backend.running and not self.leave_review():   # live again first
            return False
        if not self.backend.running:            # a stimulus page's Send starts acquiring too
            if not self.ensure_acquiring():
                if not self.cfg.channels:
                    self._stim_message(no_channels(self.cfg), error=True)
                return False
            # let the stream (and the trial, with Record on) get going first, so the
            # recording holds the whole stimulus
            def later():
                if self.backend.running:
                    self.send_wave(wave, desc, stimulus, channels=channels, stimulus2=stimulus2)
            settle = START_SETTLE_MS
            if self._simple_windows():           # its Before (the baseline) is recorded first
                settle = max(settle, int(self.simple_page.before.value()) + 100)
            QtCore.QTimer.singleShot(settle, later)
            self._stim_message("Started acquiring; sending the stimulus…")
            return True
        try:
            stimmod.check_limit(wave, self.cfg.stim_max_v)
            sent_at = self.recorder.last_t
            self.stim_out.fire(wave, self.cfg.stim_rate, channels)
        except (ValueError, RuntimeError) as e:
            self._stim_message(str(e), error=True)
            return False
        if self.recorder.recording:
            self._log_comment(f"Stim: {desc}" if not desc.startswith("Stimulus ") else desc)
            if stimulus is not None:
                second = ({"output": self.second_output, "settings": stimulus2.to_dict()}
                          if stimulus2 is not None and len(channels) > 1 else None)
                # where the backend says it began, if it knows (simulated): the note is then exact,
                # so a trial with no channel recording the stimulus still lines up on it
                backend = self.backend
                known = ((lambda: list(backend.stim_starts))
                         if hasattr(backend, "stim_starts") and np.any(wave) else None)
                self.recorder.add_stimulus(stimulus.to_dict(), self.cfg.stim_rate,
                                           output=self.cfg.stim_output, second=second,
                                           known=known, sent_at=sent_at)
        self._stim_sent, self._stim_idle_since = True, None   # acquiring stops after the last one
        ws = getattr(self, "window_saver", None)
        if ws is not None and ws.running and not self.protocol_runner.running:
            ws.sent(wave, self.cfg.stim_rate, desc, stimulus, stimulus2 if len(channels) > 1 else None,
                    (self.cfg.stim_output, self.second_output))
        for fn in getattr(self, "sent_hooks", ()):     # pages that list what was sent
            fn(desc, stimulus)
        self._stim_message(f"Stimulus sent on {' and '.join(channels)}: {desc}")
        self._update_stim_chip()
        return True

    def stop_stimulus(self) -> None:
        if hasattr(self, "protocol_runner") and self.protocol_runner.running:
            self.protocol_runner.stop_protocol("Protocol stopped")
        self.set_repeat(False)
        if hasattr(self, "simple_page"):
            self.simple_page.halt()
        if hasattr(self, "dock_timed"):
            self.dock_timed.halt()
        if self.stim_out is not None:
            self.stim_out.stop()
        self._update_stim_chip()

    def set_repeat(self, on: bool) -> None:
        if on and hasattr(self, "protocol_runner") and self.protocol_runner.running:
            self._stim_message("A protocol is running (Acquisition › Complex Stimulus); stop it first.", error=True)
            on = False
        if on and not self.repeating:
            self.repeating = True          # set first, so the chip shows "every N s"
            self._repeat_i = 0
            if not self._fire_repeat_trial():
                self.repeating = False
            else:
                self.stim_timer.start(int(self.stim_repeat_s * 1000))
                self._stim_message(f"Repeating every {self.stim_repeat_s:g} s")
        elif not on:
            self.repeating = False
            self.stim_timer.stop()
        self.settings.setValue("stim_repeat_s", self.stim_repeat_s)
        b = self.stim_editors.btn_repeat
        if b.isChecked() != self.repeating:
            b.blockSignals(True)
            b.setChecked(self.repeating)
            b.blockSignals(False)
        self._update_stim_chip()

    def _repeat_fire(self):
        if self.stim_out is not None and self.stim_out.busy:
            self._stim_message("Skipped one repeat: the previous stimulus was still running. "
                               "Use a longer repeat time.", error=True)
            return
        if not self._fire_repeat_trial():
            self.set_repeat(False)
        elif self.stim_timer.interval() != int(self.stim_repeat_s * 1000):
            self.stim_timer.setInterval(int(self.stim_repeat_s * 1000))

    def set_stim_output(self, ch: str) -> None:
        """The first stimulus's output. A second stimulus moves to the other one."""
        if self.stim_out is not None and self.stim_out.busy:
            self.stop_stimulus()
        self.cfg.stim_output = ch
        self.stim_editors.sync()
        self.stim_editors.outputs_changed()
        if hasattr(self, "protocol_runner"):
            self.protocol_runner.stimulus_changed()
        self.statusBar().showMessage(f"Stimulator output: {ch}", 6000)

    def _load_stim_units(self) -> None:
        """At start-up: Setup ▸ Stimulus units reopens as last left (its formula, variables and
        units), but unticked: Newt always starts without converting the stimulus. Only the config
        file's [stimulator] units (an isolator's, say) apply from the start."""
        try:
            d = json.loads(self.settings.value("stim_units", "") or "{}")
            if d:
                from .config import stim_vars_from
                self.cfg.stim_formula, self.cfg.stim_vars = str(d.get("formula", "")), stim_vars_from(d)
                self.cfg.stim_formula_unit = str(d.get("formula_unit", "") or
                                                 (d.get("units", "") if d.get("convert") else ""))
                self.cfg.stim_convert = self.cfg.stim_units != "V" or self.cfg.stim_scale != 1
        except (ValueError, KeyError, TypeError):
            pass

    def monitor_units(self, ch) -> tuple[str, float]:
        """How live channel `ch` is shown: in the stimulus's units when it records the stimulus in
        volts and Setup ▸ Stimulus units converts it (units, so many to a volt); else in its own
        (units, 1). Its file keeps the volts it recorded."""
        cfg = self.cfg
        if (cfg.stim_monitor and ch.physical == cfg.stim_monitor and ch.units == "V"
                and (cfg.stim_units != "V" or cfg.stim_scale != 1)):
            return cfg.stim_units or "V", cfg.stim_scale or 1.0
        return ch.units, 1.0

    def monitor_name(self) -> str:
        """The live channel the stimulus is recorded on, or ""."""
        return next((r.ch.name for r in self.rows if self.cfg.stim_monitor
                     and r.ch.physical == self.cfg.stim_monitor), "")

    def stim_units_dialog(self) -> None:
        from .stimunitsdialog import StimUnitsDialog
        d = StimUnitsDialog(self)
        if d.exec():                            # the window closes first: the pages it changes are rebuilt after,
            self.raise_()                       # with Newt in front again (on a Mac it could go behind)
            self.activateWindow()
            self.set_stim_units(*d.picked)
        d.deleteLater()

    def set_stim_units(self, units: str, scale: float, formula: str = "", variables: list | None = None,
                       convert: bool | None = None, formula_unit: str = "") -> None:
        """Show (and type) stimulus levels in `units`, `scale` of them to a volt. What is sent and
        saved stays in volts: Simple Stimulus's boxes keep the volts they send. `formula`,
        `variables`, `formula_unit` and `convert` (Setup ▸ Stimulus units' tick) are kept so the
        dialog reopens as left."""
        old = self.cfg.stim_scale or 1.0
        self.cfg.stim_units, self.cfg.stim_scale = units or "V", float(scale)
        self.cfg.stim_formula, self.cfg.stim_vars = formula, list(variables or [])
        self.cfg.stim_formula_unit = formula_unit
        self.cfg.stim_convert = (units != "V" or scale != 1) if convert is None else bool(convert)
        self.settings.setValue("stim_units", json.dumps({"units": self.cfg.stim_units, "scale": self.cfg.stim_scale,
                                                         "convert": self.cfg.stim_convert, "formula": formula,
                                                         "vars": self.cfg.stim_vars, "formula_unit": formula_unit}))
        if hasattr(self, "simple_page"):
            self.simple_page.units_changed(old)
        self.stim_editors.sync()
        if hasattr(self, "complex_page"):
            self.complex_page.refresh()
        if hasattr(self, "protocol_runner"):
            self.protocol_runner.stimulus_changed()
        if hasattr(self, "dock_stim"):             # the docked Simple and Complex Stimulus, in the new units
            self.dock_stim.sync()
        if hasattr(self, "dock_design"):
            self.dock_design.redraw()
            self.dock_design.refresh()
        if hasattr(self, "analysis_page"):         # Stimulus sent (and the DataPad's columns on it) in the new units
            self.analysis_page.source_changed()
        if hasattr(self, "_build_live_plots"):     # the channel recording the stimulus, live, too
            self._build_live_plots()
            self._redraw_live()
        if hasattr(self, "_show_run_plan"):
            self._show_run_plan()
        self.statusBar().showMessage("Stimulus levels in " + (f"{units} ({scale:.4g} {units} per volt)"
                                                              if units != "V" or scale != 1 else "volts"), 6000)

    def monitor_choices(self) -> list[tuple[str, str, bool, str]]:
        """Inputs the stimulus can be recorded on: (label, input, usable, tooltip)."""
        used = {r.ch.physical: r.ch.name for r in self.rows
                if not (r.ch.physical == self.cfg.stim_monitor and r.ch.name == "Stim")}
        out = [("None (don't record it)", "", True, "")]
        for phys in valid_inputs(self.cfg):
            if phys in used:
                out.append((f"{phys} ({used[phys]})", phys, True,
                            f"{used[phys]} becomes the channel that records the stimulus"))
            else:
                pair = f" (minus input ai{int(phys[2:]) + 4})" if self.cfg.terminal_config == "DIFF" else ""
                out.append((phys, phys, True, f"Wire {self.cfg.stim_output} to {phys}{pair}, and AO GND to AI GND"))
        return out

    def fill_monitor_combo(self, combo, skip=()) -> None:
        """Fill `combo` with the inputs the stimulus can be recorded on, the current one picked,
        leaving out `skip` (inputs a simulator page has recording a neuron)."""
        combo.blockSignals(True)
        combo.clear()
        for label, phys, enabled, tip in self.monitor_choices():
            if phys and phys in skip and phys != self.cfg.stim_monitor:
                continue
            combo.addItem(label, phys)
            i = combo.count() - 1
            combo.setItemData(i, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
            if not enabled:
                combo.model().item(i).setEnabled(False)
        combo.setCurrentIndex(max(0, combo.findData(self.cfg.stim_monitor)))
        combo.blockSignals(False)

    def spare_input(self) -> str:
        """An input no channel is using, to record the stimulus on by itself ("" if every
        input is taken). Never one that's recording something: it would stop recording it."""
        used = {r.ch.physical for r in self.rows}
        return next((phys for phys in valid_inputs(self.cfg) if phys not in used), "")

    def set_stim_monitor(self, phys: str) -> bool:
        """Record the stimulus on input `phys` (a channel named Stim), or stop recording it ("")."""
        old = self.cfg.stim_monitor
        if phys == old:
            return True
        rows = [r for r in self._copy_rows() if not (old and r.ch.physical == old and r.ch.name == "Stim")]
        existing = next((r for r in rows if r.ch.physical == phys), None) if phys else None
        if phys and existing is None:                    # a new channel, named Stim
            if any(r.ch.name == "Stim" for r in rows):
                self._channel_message("Another channel is already named Stim; rename it first.")
                return False
            color = colors.next_color(r.ch.color for r in rows)
            rows.append(ChannelRow(Channel(phys, "Stim", units="V", color=color)))
        # an existing channel just becomes the stimulus channel: no restart unless one goes away
        same = [(r.ch.physical, r.ch.name) for r in rows] == [(r.ch.physical, r.ch.name) for r in self.rows]
        if not same and not self.apply_channels(rows):
            return False
        self.cfg.stim_monitor = phys
        self._stim_monitor_changed(phys)
        return True

    def _stim_monitor_changed(self, phys: str) -> None:
        """Show where the stimulus is recorded everywhere that cares."""
        if self.cfg.stim_units != "V" or self.cfg.stim_scale != 1:   # it is shown in the stimulus's units
            self._build_live_plots()
            self._redraw_live()
        for strip in self.strips:
            if isinstance(strip, ChannelStrip):
                strip.stim.blockSignals(True)
                strip.stim.setChecked(bool(phys) and strip.row.ch.physical == phys)
                strip.stim.blockSignals(False)
        self.stim_editors.sync()
        if self.sim_page:
            self.sim_page.sync()
        if getattr(self, "breadboard_page", None):
            self.breadboard_page.sync()
        if getattr(self, "bristle_page", None):
            self.bristle_page.sync()
        self.protocol_runner.sync()
        name = next((r.ch.name for r in self.rows if r.ch.physical == phys), "") if phys else ""
        if self.mode == LIVE:                            # the Trials list's Stimulus channel follows
            self.set_stim_channel(name, from_monitor=True)
        self.statusBar().showMessage(f"Recording the stimulus on {phys} ({name})" if phys
                                     else "Not recording the stimulus", 8000)
