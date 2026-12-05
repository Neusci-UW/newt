"""The stimulator: shapes, safety, the NI output task, and the menu."""
import sys
import time
import types

import numpy as np
import pytest

from newt import config, session, trialfile
from newt import stim as stimmod
from pyqtgraph.Qt import QtWidgets
from newt.stim import Stimulus, check_limit, load_wave_file

from test_channels import app, make_cfg, pump, win  # noqa: F401  (fixtures)

RATE = 5000.0


# ---------------------------------------------------------------- shapes
def test_single_pulse():
    w = Stimulus(shape="pulse", amplitude_v=2, width_ms=1, delay_ms=2).waveform(RATE)
    assert len(w) == 10 + 5 + 1                       # 2 ms delay, 1 ms pulse, final 0 V
    assert np.all(w[:10] == 0) and np.all(w[10:15] == 2) and w[-1] == 0


def test_train_and_biphasic():
    w = Stimulus(shape="pulse", amplitude_v=1, width_ms=1, count=3, interval_ms=4).waveform(RATE)
    starts = np.flatnonzero(np.diff(np.r_[0, w]) > 0)
    assert list(starts) == [0, 20, 40] and w.sum() == 15
    b = Stimulus(shape="pulse", amplitude_v=1.5, width_ms=1, biphasic=True).waveform(RATE)
    assert np.all(b[:5] == 1.5) and np.all(b[5:10] == -1.5) and b[-1] == 0


def test_step_ramp_sine():
    s = Stimulus(shape="step", amplitude_v=-0.5, duration_ms=10).waveform(RATE)
    assert np.all(s[:-1] == -0.5) and len(s) == 51
    r = Stimulus(shape="ramp", start_v=0, end_v=4, duration_ms=10).waveform(RATE)
    assert r[0] == 0 and r[-2] == pytest.approx(4) and np.all(np.diff(r[:-1]) > 0)
    n = Stimulus(shape="sine", amplitude_v=1, freq_hz=100, duration_ms=10, offset_v=0.5).waveform(RATE)
    assert n[:-1].max() == pytest.approx(1.5, abs=0.01) and n[:-1].min() == pytest.approx(-0.5, abs=0.01)


def test_custom_segments_make_any_shape():
    segs = [{"duration_ms": 2, "start_v": 0, "end_v": 2},    # ramp up
            {"duration_ms": 2, "start_v": 2, "end_v": 2},    # hold
            {"duration_ms": 1, "start_v": -1, "end_v": -1}]  # jump negative
    w = Stimulus(shape="custom", segments=segs).waveform(RATE)
    assert len(w) == 10 + 10 + 5 + 1
    assert w[0] == 0 and np.all(w[10:20] == 2) and np.all(w[20:25] == -1) and w[-1] == 0


def test_waveform_files(tmp_path):
    one = tmp_path / "one.csv"
    one.write_text("volts\n0\n1\n2\n1\n")
    w = Stimulus(shape="file", file=str(one), file_rate=1000).waveform(RATE)
    assert w.max() == pytest.approx(2) and len(w) == 3 * 5 + 1 + 1    # 3 ms resampled, + 0 V
    two = tmp_path / "two.txt"
    two.write_text("# time volts\n0 0\n0.002 3\n")
    w2 = load_wave_file(two, RATE, RATE)
    assert len(w2) == 11 and w2[-1] == pytest.approx(3) and w2[5] == pytest.approx(1.5)
    bad = tmp_path / "bad.csv"
    bad.write_text("0,1\n1\n")
    with pytest.raises(ValueError, match="same 1 or 2 columns"):
        load_wave_file(bad, RATE, RATE)


def test_problems_are_explained():
    with pytest.raises(ValueError, match="shorter than one output sample"):
        Stimulus(shape="pulse", width_ms=0.1).waveform(RATE)
    with pytest.raises(ValueError, match="Interval"):
        Stimulus(shape="pulse", width_ms=2, count=2, interval_ms=1).waveform(RATE)
    with pytest.raises(ValueError, match="half the output rate"):
        Stimulus(shape="sine", freq_hz=3000).waveform(RATE)
    with pytest.raises(ValueError, match="limit is 60"):
        Stimulus(shape="step", duration_ms=61000).waveform(RATE)
    with pytest.raises(ValueError, match="5 V limit"):
        check_limit(Stimulus(shape="pulse", amplitude_v=6).waveform(RATE), 5.0)
    assert Stimulus(shape="pulse", width_ms=0.3).rounding_notes(RATE) == \
        ["Width 0.3 ms rounds to 0.4 ms (output steps are 0.2 ms)."]
    assert len(Stimulus(shape="pulse", width_ms=0.3).waveform(RATE)) == 2 + 1     # notes match what's sent
    assert len(Stimulus(shape="pulse", width_ms=0.5).waveform(RATE)) == 3 + 1     # halves round up, not to even
    seg = Stimulus(parts=[stimmod.new_part("pulse", 6, 0.3)])                     # the same, as segments
    with pytest.raises(ValueError, match="5 V limit"):
        check_limit(seg.waveform(RATE), 5.0)
    assert seg.rounding_notes(RATE) == ["A's width 0.3 ms rounds to 0.4 ms (output steps are 0.2 ms)."]
    assert len(seg.waveform(RATE)) == 2 + 1


def test_save_load_and_describe(tmp_path):
    s = Stimulus(shape="pulse", amplitude_v=2, width_ms=1, count=5, interval_ms=100)
    assert s.describe() == "Pulse 2 V, 1 ms ×5 every 100 ms"
    back = Stimulus.load(s.save(tmp_path / "s.json"))
    assert back == stimmod.to_segments(s) and back.shape == "segments"   # an older shape loads as segments
    assert back.describe() == "Baseline 0 ms · Pulse 2 V, 1 ms ×5 every 100 ms"
    np.testing.assert_array_equal(back.waveform(RATE), s.waveform(RATE))  # the same samples
    assert Stimulus.load(back.save(tmp_path / "seg.json")) == back        # segments load as saved
    (tmp_path / "junk.json").write_text("not json")
    with pytest.raises(ValueError, match="isn't a saved stimulus"):
        Stimulus.load(tmp_path / "junk.json")


def test_config_stimulator_section(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.stim_output, cfg.stim_max_v, cfg.stim_monitor = "ao1", 8.0, "ai3"
    back = config.load(config.save(cfg, tmp_path / "c.toml"))
    assert (back.stim_output, back.stim_rate, back.stim_max_v, back.stim_monitor) == ("ao1", 5000, 8.0, "ai3")
    cfg.stim_rate = 10000
    with pytest.raises(ValueError, match="5,000"):
        config.validate(cfg)


# ---------------------------------------------------------------- NI output task
class FakeTask:
    log = []

    def __init__(self):
        self.done_at = None
        FakeTask.log.append(("task",))
        self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=self._add)
        self.timing = types.SimpleNamespace(cfg_samp_clk_timing=self._timing)

    def _add(self, name, min_val, max_val):
        FakeTask.log.append(("chan", name, min_val, max_val))

    def _timing(self, rate, sample_mode, samps_per_chan):
        FakeTask.log.append(("timing", rate, sample_mode, samps_per_chan))
        self.duration = samps_per_chan / rate

    def write(self, data, auto_start):
        FakeTask.log.append(("write", np.atleast_1d(np.asarray(data, float)).copy(), auto_start))

    def start(self):
        self.done_at = time.monotonic() + self.duration
        FakeTask.log.append(("start",))

    def is_task_done(self):
        return time.monotonic() >= self.done_at

    def stop(self):
        FakeTask.log.append(("stop",))

    def close(self):
        FakeTask.log.append(("close",))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@pytest.fixture
def fake_nidaqmx(monkeypatch):
    mod = types.ModuleType("nidaqmx")
    mod.Task = FakeTask
    consts = types.ModuleType("nidaqmx.constants")
    consts.AcquisitionType = types.SimpleNamespace(FINITE="FINITE", CONTINUOUS="CONTINUOUS")
    monkeypatch.setitem(sys.modules, "nidaqmx", mod)
    monkeypatch.setitem(sys.modules, "nidaqmx.constants", consts)
    FakeTask.log = []
    return FakeTask.log


def test_nidaqmx_output_sends_a_finite_hardware_timed_task(fake_nidaqmx, tmp_path):
    from newt.stimout import NidaqmxOutput
    cfg = make_cfg(tmp_path)
    cfg.device, cfg.stim_output = "Dev1", "ao1"
    out = NidaqmxOutput(cfg)
    wave = Stimulus(shape="pulse", amplitude_v=2, width_ms=1).waveform(RATE)
    out.fire(wave, RATE)
    deadline = time.time() + 2
    while out.busy and time.time() < deadline:
        time.sleep(0.01)
    assert out.error is None
    kinds = [e[0] for e in fake_nidaqmx]
    assert kinds == ["task", "chan", "timing", "write", "start", "stop", "close"]
    assert fake_nidaqmx[1] == ("chan", "Dev1/ao1", -10.0, 10.0)
    assert fake_nidaqmx[2][1:] == (RATE, "FINITE", len(wave))
    np.testing.assert_array_equal(fake_nidaqmx[3][1], wave)
    assert fake_nidaqmx[3][2] is False


def test_nidaqmx_stop_cuts_it_short_and_sets_zero(fake_nidaqmx, tmp_path):
    from newt.stimout import NidaqmxOutput
    out = NidaqmxOutput(make_cfg(tmp_path))
    out.fire(Stimulus(shape="step", amplitude_v=1, duration_ms=5000).waveform(RATE), RATE)
    time.sleep(0.1)
    t0 = time.time()
    out.stop()
    assert time.time() - t0 < 1 and not out.busy
    writes = [e for e in fake_nidaqmx if e[0] == "write"]
    assert writes[-1][1].tolist() == [0.0, 0.0] and writes[-1][2] is True  # both outputs left at 0 V


def test_nidaqmx_error_is_reported_and_output_zeroed(fake_nidaqmx, tmp_path, monkeypatch):
    from newt.stimout import NidaqmxOutput
    monkeypatch.setattr(FakeTask, "start", lambda self: (_ for _ in ()).throw(RuntimeError("DAQmx -200xxx")))
    out = NidaqmxOutput(make_cfg(tmp_path))
    out.fire(Stimulus().waveform(RATE), RATE)
    out._thread.join(2)
    assert "200xxx" in str(out.error)
    assert [e for e in fake_nidaqmx if e[0] == "write"][-1][1].tolist() == [0.0, 0.0]


# ---------------------------------------------------------------- the menu, simulated
def test_fire_starts_acquiring_and_sends_once_it_has(app, win):
    assert not win.backend.running
    assert win.fire_stimulus()                   # no need to press Start first
    assert win.backend.running and win.stim_out.fired == 0
    pump(app, 0.6)
    assert win.stim_out.fired == 1
    win.btn_run.setChecked(False)


def test_record_stimulus_on_adds_and_removes_a_stim_channel(app, win):
    assert win.set_stim_monitor("ai3")
    assert [c.name for c in win.cfg.channels] == ["Ch1", "Ch2", "Stim"]
    assert win.cfg.channels[2].physical == "ai3" and win.cfg.stim_monitor == "ai3"
    assert win.set_stim_monitor("ai4")                      # move it
    assert [c.physical for c in win.cfg.channels] == ["ai0", "ai1", "ai4"]
    assert win.set_stim_monitor("")
    assert [c.name for c in win.cfg.channels] == ["Ch1", "Ch2"] and win.cfg.stim_monitor == ""


def test_an_existing_channel_can_record_the_stimulus_from_acquisition(app, win):
    from newt.channels import ChannelStrip
    strips = [s for s in win.strips if isinstance(s, ChannelStrip)]
    assert [s.stim.isVisible() or not s.stim.isHidden() for s in strips] == [True, True]
    assert not any(s.stim.isChecked() for s in strips)
    strips[1].stim.setChecked(True)                         # Ch2 records the stimulus
    pump(app, 0.05)
    assert win.cfg.stim_monitor == "ai1" and [c.name for c in win.cfg.channels] == ["Ch1", "Ch2"]
    assert win.stim_page.monitor.currentData() == "ai1"     # the Stimulator tab agrees
    strips = [s for s in win.strips if isinstance(s, ChannelStrip)]
    strips[0].stim.setChecked(True)                         # only one at a time
    pump(app, 0.05)
    assert win.cfg.stim_monitor == "ai0"
    assert [s.stim.isChecked() for s in win.strips if isinstance(s, ChannelStrip)] == [True, False]
    assert win.set_stim_monitor("ai3")                      # a new Stim channel, then back to Ch1
    assert win.set_stim_monitor("ai0")
    assert [c.name for c in win.cfg.channels] == ["Ch1", "Ch2"]   # the added Stim channel goes
    strips = [s for s in win.strips if isinstance(s, ChannelStrip)]
    strips[0].stim.setChecked(False)
    pump(app, 0.05)
    assert win.cfg.stim_monitor == "" and len(win.cfg.channels) == 2
    strips = [s for s in win.strips if isinstance(s, ChannelStrip)]
    strips[1].stim.setChecked(True)
    pump(app, 0.05)
    win._channel_removed([s for s in win.strips if isinstance(s, ChannelStrip)][1])   # remove it: unmarked
    pump(app, 0.05)
    assert win.cfg.stim_monitor == ""


def test_fired_stimulus_is_recorded_on_the_stim_channel_and_logged(app, win):
    from newt import simulation as sim
    win.set_record_stim("none")                             # Start sends nothing itself: only Fire's goes out
    win.cfg.sim_network.recordings = [sim.Recording("ai0", 0, "intracellular", gain=10)]   # Ch1 records cell 1
    win.set_stim_monitor("ai3")
    win.set_stimulus(Stimulus(shape="step", amplitude_v=3, duration_ms=100, delay_ms=20))
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.btn_rec.setChecked(True)
    pump(app, 0.2)
    assert win.fire_stimulus()
    pump(app, 0.4)
    win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    blk = trialfile.read_block(win.blocks[-1])
    stim = blk["data"][2]
    assert stim.max() == pytest.approx(3, abs=0.02)
    assert (stim > 1.5).sum() == pytest.approx(0.1 * win.cfg.sample_rate, abs=3)   # 100 ms at the AI rate
    assert any(text.startswith("Stim:") and "Step 3 V" in text for _, text in blk["comments"])
    ch1 = blk["data"][0]                                    # cell 1, intracellular at gain 10
    assert ch1.max() - np.median(ch1) > 0.1                 # depolarized past threshold: > 10 mV


def test_limit_and_busy_are_refused_with_a_message(app, win):
    win.set_record_stim("none")                             # Start sends nothing itself
    win.cfg.stim_max_v = 5                                  # an instructor's lower limit
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=9))
    assert not win.fire_stimulus() and "limit" in win.statusBar().currentMessage()
    win.set_stimulus(Stimulus(shape="step", amplitude_v=1, duration_ms=1000))
    assert win.fire_stimulus()
    assert not win.fire_stimulus() and "still running" in win.statusBar().currentMessage()
    win.stop_stimulus()
    assert not win.stim_out.busy
    win.btn_run.setChecked(False)


def test_repeat_fires_until_stopped(app, win):
    win.set_record_stim("none")                             # Start sends nothing itself
    win.stim_repeat_s = 0.15
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=1, width_ms=1))
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.stim_page.btn_repeat.click()                       # the Repeat button on the tab
    pump(app, 0.55)
    n = win.stim_out.fired
    assert n >= 3
    win.btn_run.setChecked(False)                          # Stop also stops repeating
    assert not win.repeating and not win.stim_page.btn_repeat.isChecked()
    pump(app, 0.3)
    assert win.stim_out.fired == n


def test_output_choice_and_stimulus_are_remembered(win, tmp_path):
    from newt.gui import MainWindow
    win.set_stim_output("ao1")
    assert win.cfg.stim_output == "ao1" and win.stim_page.output.currentText() == "ao1"
    win.set_stimulus(Stimulus(shape="ramp", end_v=2))
    w2 = MainWindow(make_cfg(tmp_path), settings=win.settings)
    ramp = w2.stimulus.parts[1]                              # kept as segments: A its delay, B the ramp
    assert w2.stimulus == win.stimulus and (ramp["kind"], ramp["level"]) == ("ramp", 2)
    w2.close()


# ---------------------------------------------------------------- the window
# The Stimulator shows each output's stimulus as a row of segments (segmenteditor.py): a
# column per segment, with its level in row 1, its duration in row 3, a "per trial" box
# under each, and whatever else its kind needs (a train's Pulses and Every, a ramp's From,
# a sine's Freq) in a form at the bottom. An older shape (pulse, step…) shows as a baseline
# for its delay (A), then the shape (B).
def seg_box(page, col, row="level", out=0):
    """Segment `col`'s (0 = A) level or duration box, in output `out`'s table."""
    return page.editors[out].grid.itemAtPosition({"level": 1, "dur": 3}[row], col + 1).widget()


def seg_field(page, col, label, out=0):
    """A box at the bottom of segment `col`, by its label (Pulses, Every, From, Freq)."""
    form = page.editors[out].grid.itemAtPosition(5, col + 1).widget().layout()
    role = QtWidgets.QFormLayout.ItemRole
    for r in range(form.rowCount()):
        lab = form.itemAt(r, role.LabelRole)
        if lab is not None and lab.widget().text() == label:
            return form.itemAt(r, role.FieldRole).widget()
    raise KeyError(label)


def preview_xy(page):
    """The preview's bold line (drawn last): the samples Fire would send."""
    return page.preview.getPlotItem().listDataItems()[-1].getData()


def out_names(page):
    """The outputs whose segment tables show, by the name over each."""
    return [h.findChild(QtWidgets.QLabel, "outName").text().replace("<b>", "").replace("</b>", "")
            for h in page.out_heads if not h.isHidden()]


def test_window_fields_build_the_stimulus_and_preview(app, win):
    sw = win.open_stim_window()
    win.set_stimulus(Stimulus())                           # baseline, pulse, baseline
    seg_box(sw, 1).setValue(2.5)                           # B, the pulse: its height
    seg_box(sw, 1, "dur").setValue(2)                      # and width
    seg_field(sw, 1, "Pulses").setValue(3)
    seg_field(sw, 1, "Every").setValue(10)
    s, p = win.stimulus, win.stimulus.parts[1]
    assert (s.shape, p["kind"], p["level"], p["dur"], p["count"], p["interval"]) == \
        ("segments", "pulse", 2.5, 2, 3, 10)
    x, y = preview_xy(sw)
    assert y.max() == pytest.approx(2.5) and "Pulse 2.5 V, 2 ms ×3 every 10 ms" in sw.message.text()


def test_window_segment_table_and_errors(app, win):
    sw = win.open_stim_window()
    win.set_stimulus(Stimulus())
    ed = sw.editors[0]
    next(b for b in ed.add_buttons if b.text() == "+ Step").click()
    assert [p["kind"] for p in win.stimulus.parts] == ["base", "pulse", "base", "step"]
    box = ed.grid.itemAtPosition(2, 2).widget()            # B's "per trial" box for its level
    box.setText("abc")
    box.editingFinished.emit()
    assert "isn't a step like +0.5" in sw.message.text()
    box.setText("")
    box.editingFinished.emit()
    win.cfg.stim_max_v = 5
    seg_box(sw, 1).setValue(8)                             # over a 5 V limit
    assert "limit" in sw.message.text()


def test_loading_a_stimulus_updates_preview_and_what_fire_sends(app, win, tmp_path):
    sw = win.open_stim_window()
    custom = Stimulus(shape="custom", segments=[{"duration_ms": 10, "start_v": 0, "end_v": 3},
                                                {"duration_ms": 10, "start_v": -1, "end_v": -1}])
    win.set_stimulus(custom)                                # what Load does
    assert win.stimulus == stimmod.to_segments(custom)      # shown, and sent, as segments
    assert [p["kind"] for p in win.stimulus.parts] == ["base", "ramp", "step"]
    sent = win.stimulus_waves()[1]
    assert len(sent) == len(custom.waveform(win.cfg.stim_rate))
    x, y = preview_xy(sw)
    assert y.min() == sent.min() == pytest.approx(-1)       # the preview is what Fire sends
    assert y.max() == sent.max() == pytest.approx(3)        # (a ramp segment reaches its end level)


# ---------------------------------------------------------------- units
def test_describe_in_units():
    s = Stimulus(shape="pulse", amplitude_v=2, width_ms=1)
    assert s.describe() == "Pulse 2 V, 1 ms"
    assert s.describe("µA", 100) == "Pulse 200 µA, 1 ms"
    r = Stimulus(shape="ramp", start_v=0, end_v=0.5, duration_ms=10)
    assert r.describe("mA", 2) == "Ramp 0→1 mA over 10 ms"


def test_units_setting_is_saved_and_checked(tmp_path):
    c = config.Config(backend="simulated", channels=[config.Channel("ai0", "A")],
                      stim_units="µA", stim_scale=100)
    back = config.load(config.save(c, tmp_path / "u.toml"))
    assert (back.stim_units, back.stim_scale) == ("µA", 100)
    plain = config.Config(backend="simulated", channels=[config.Channel("ai0", "A")])
    stim_section = config.dumps(plain).split("[stimulator]")[1].split("[[channels]]")[0]
    assert "units" not in stim_section                     # unchanged files for volts
    with pytest.raises(ValueError, match="scale"):
        config.validate(config.Config(backend="simulated", channels=[config.Channel("ai0", "A")],
                                      stim_scale=0))


def test_stimulator_fields_show_units_but_stimulus_stays_in_volts(win):
    win.cfg.stim_units, win.cfg.stim_scale = "µA", 100
    win.cfg.stim_max_v = 5
    page = win.stim_page
    page.sync()                                            # picks up the new units
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=2, width_ms=1))
    amp = seg_box(page, 1)                                 # B, the pulse
    assert amp.value() == pytest.approx(200) and amp.text() == "200 µA"
    assert amp.maximum() == pytest.approx(1000)            # ±10 V at the output
    amp.setValue(150)
    assert win.stimulus.parts[1]["level"] == pytest.approx(1.5)   # sent in volts
    assert "150 µA" in page.message.text() and "(500 µA)" in page.info.text()
    win.set_stimulus(Stimulus(shape="custom", segments=[{"duration_ms": 5, "start_v": 0, "end_v": 0.5}]))
    to, start = seg_box(page, 1), seg_field(page, 1, "From")      # B is a ramp now: From 0 to 50 µA
    assert to.text() == "50 µA" and start.text() == "0 µA"
    to.setValue(80)
    assert win.stimulus.parts[1]["level"] == pytest.approx(0.8)


# ---------------------------------------------------------------- typed units
def test_parse_quantity_and_unit_factor():
    from newt.units import _same_kind, parse_quantity, unit_factor
    assert unit_factor("s", "ms") == 1000 and unit_factor("us", "ms") == pytest.approx(0.001)
    assert unit_factor("mV", "V") == pytest.approx(0.001) and unit_factor("mA", "µA") == pytest.approx(1000)
    assert unit_factor("V", "ms") is None
    ms = _same_kind("ms")
    assert parse_quantity("0.5 s", ms) == (500, "s") and parse_quantity("250", ms) == (250, "")
    assert parse_quantity("300µs", ms)[0] == pytest.approx(0.3) and parse_quantity("1,500 ms", ms)[0] == 1500
    assert parse_quantity("2", ms, default_unit="s") == (2000, "s")       # bare number: the unit shown
    with pytest.raises(ValueError):
        parse_quantity("5 V", ms)


def type_into(box, text):
    box.lineEdit().setText(text)
    box.interpretText()


def test_stimulator_fields_take_typed_units(win):
    page = win.stim_page
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=1, width_ms=1, count=2))
    amp, width, every = seg_box(page, 1), seg_box(page, 1, "dur"), seg_field(page, 1, "Every")   # B, the pulses
    type_into(amp, "500 mV")
    type_into(width, "0.002 s")
    type_into(every, "50ms")
    assert amp.text() == "500 mV" and width.text() == "2 ms"   # best prefix
    p = win.stimulus.parts[1]
    assert (p["level"], p["dur"], p["interval"]) == pytest.approx((0.5, 2, 50))   # kept in V, ms
    type_into(amp, "3 kg")                                   # not a unit here: unchanged
    assert win.stimulus.parts[1]["level"] == pytest.approx(0.5)
    type_into(page.repeat, "500 ms")
    assert win.stim_repeat_s == pytest.approx(0.5) and page.repeat.text() == "500 ms"
    win.set_stimulus(Stimulus(shape="sine", freq_hz=10))
    freq = seg_field(page, 1, "Freq")
    type_into(freq, "1.5 kHz")
    assert win.stimulus.parts[1]["freq"] == pytest.approx(1500)
    assert freq.text() == "1500 Hz"                          # k only for a whole number (2 kHz)


def test_fields_keep_the_typed_unit(win):
    page = win.stim_page
    win.set_stimulus(Stimulus(shape="step", amplitude_v=1, duration_ms=100))
    dur = seg_box(page, 1, "dur")                            # B, the step
    step_ms = lambda: win.stimulus.parts[1]["dur"]
    type_into(dur, "1s")
    assert dur.text() == "1 s" and step_ms() == pytest.approx(1000)
    type_into(dur, "2")                                      # a bare number is in the unit shown
    assert dur.text() == "2 s" and step_ms() == pytest.approx(2000)
    dur.stepBy(1)                                            # arrows step in that unit: 10 ms -> 10 s
    assert step_ms() == pytest.approx(12000)
    win.set_stimulus(Stimulus(shape="step", amplitude_v=0.25, duration_ms=50))
    amp, dur = seg_box(page, 1), seg_box(page, 1, "dur")     # (new boxes for a new stimulus)
    assert dur.text() == "50 ms" and amp.text() == "250 mV"  # loaded values too
    type_into(amp, "300 mv")                                 # tidied: mv -> mV
    assert amp.text() == "300 mV"
    type_into(dur, "250 us")
    assert dur.text() == "250 µs" and step_ms() == pytest.approx(0.25)


def test_typed_units_with_converted_stimulator_units(win):
    win.cfg.stim_units, win.cfg.stim_scale = "µA", 100       # 100 µA per V
    page = win.stim_page
    page.sync()
    win.set_stimulus(Stimulus(shape="step", amplitude_v=1, duration_ms=10))
    amp = seg_box(page, 1)                                   # B, the step
    type_into(amp, "0.05 mA")                                # 50 µA
    assert amp.text() == "50 µA" and win.stimulus.parts[1]["level"] == pytest.approx(0.5)
    type_into(amp, "2 V")                                    # volts at the output: 200 µA
    assert win.stimulus.parts[1]["level"] == pytest.approx(2)
    win.set_stimulus(Stimulus(shape="custom", segments=[{"duration_ms": 5, "start_v": 0, "end_v": 0.5}]))
    type_into(seg_box(page, 1, "dur"), "0.01 s")             # B is a ramp now
    type_into(seg_box(page, 1), "300 mV")                    # 0.3 V
    ramp = win.stimulus.parts[1]
    assert ramp["dur"] == pytest.approx(10) and ramp["level"] == pytest.approx(0.3)


def test_start_runs_the_run_bar_stimulus(app, win):
    win.set_record_stim("none")                              # None: Start sends nothing
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    assert win.stim_out.fired == 0
    win.btn_run.setChecked(False)

    sp = win.simple_page
    win.set_record_stim("simple")                            # Simple: one stimulus, a buffer each side
    sp.mode_buttons["single"].setChecked(True)
    sp._changed()
    buf = sp.buffer_ms() / 1000
    win.btn_run.setChecked(True)
    pump(app, 0.05)
    assert win.stim_out.fired == 0                           # the buffer before it, first
    pump(app, buf + 0.3)
    assert win.stim_out.fired == 1 and not sp.repeating
    pump(app, sp.stim_seconds() + buf + 0.8)
    assert not win.btn_run.isChecked()                       # and the buffer after it: then it stops
    assert win.stim_out.fired == 1

    sp.mode_buttons["pair"].setChecked(True)                 # Pulse pair: Every and Repeats still apply
    sp.repeats.setValue(0)
    sp._changed()
    win.btn_run.setChecked(True)
    pump(app, buf + 0.3)
    assert sp.repeating and win.stim_out.fired >= 2
    win.btn_run.setChecked(False)                            # Stop stops it
    assert not sp.repeating


def test_fields_show_numbers_under_1000_with_a_prefix(win):
    page = win.stim_page
    win.set_stimulus(Stimulus(shape="step", amplitude_v=0.0004, duration_ms=10000))
    amp, dur = seg_box(page, 1), seg_box(page, 1, "dur")     # B, the step
    assert dur.text() == "10 s" and amp.text() == "400 µV"
    type_into(dur, "2500 ms")
    assert dur.text() == "2.5 s"
    type_into(dur, "0.0003 s")
    assert dur.text() == "300 µs" and win.stimulus.parts[1]["dur"] == pytest.approx(0.3)
    type_into(amp, "0.75 V")
    assert amp.text() == "750 mV"
    win.set_stimulus(Stimulus(shape="sine", freq_hz=2000))
    assert seg_field(page, 1, "Freq").text() == "2 kHz"
    type_into(page.repeat, "3600 s")                         # no bigger prefix than s: stays in s
    assert page.repeat.text() == "3600 s"


def test_the_preview_fits_a_stimulus_that_changes_its_scale(app, win):
    from newt.stim import Stimulus
    page = win.stim_page
    vb = page.preview.getPlotItem().vb
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=1, width_ms=1))
    page._update_preview()
    vb.setXRange(0, 0.0005, padding=0)                               # zoomed in by hand
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=1, width_ms=1, biphasic=True))
    page._update_preview()
    vb.updateAutoRange()
    end = preview_xy(page)[0][-1]
    assert vb.viewRange()[0][1] >= end * 0.99


def test_a_block_saves_the_stimulus_sent(app, win):
    win.set_record_stim("none")                             # Start sends nothing itself
    s = Stimulus(shape="sine", amplitude_v=1, freq_hz=20, duration_ms=200)
    win.set_stimulus(s)
    sent = win.stimulus                                     # as segments: A its delay, B the sine
    assert sent == stimmod.to_segments(s)
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.btn_rec.setChecked(True)
    pump(app, 0.2)
    assert win.fire_stimulus()
    pump(app, 0.3)
    win.btn_rec.setChecked(False)
    pump(app, 0.1)
    win.btn_run.setChecked(False)
    block = trialfile.read_block(session.list_blocks(win.session_dir)[-1])
    saved = block["stimuli"][0]
    assert saved["rate"] == win.cfg.stim_rate and 0 <= saved["t"] < block["duration_s"] + 0.1
    assert Stimulus.from_dict(saved["settings"]) == sent
    assert s.repeat() == sent.repeat() == (0.05, 0.0, 4)
    assert Stimulus(shape="pulse", count=3, interval_ms=100, delay_ms=20).repeat() == (0.1, 0.02, 3)
    assert Stimulus(shape="step").repeat() == (0.0, 0.0, 0)


# ---------------------------------------------------------------- a second output
def test_both_outputs_go_in_one_task_from_one_clock(fake_nidaqmx, tmp_path):
    from newt.stimout import NidaqmxOutput
    out = NidaqmxOutput(make_cfg(tmp_path))
    chans, wave = stimmod.combine({"ao1": Stimulus(shape="step", amplitude_v=-2, duration_ms=4).waveform(RATE),
                                   "ao0": Stimulus(shape="pulse", amplitude_v=3, width_ms=1).waveform(RATE)})
    assert chans == ["ao0", "ao1"] and wave.shape[0] == 2 and wave[:, -1].tolist() == [0, 0]
    out.fire(wave, RATE, chans)
    out._thread.join(2)
    assert out.error is None
    assert [e[1] for e in fake_nidaqmx if e[0] == "chan"][:2] == ["Dev1/ao0", "Dev1/ao1"]
    assert sum(1 for e in fake_nidaqmx if e[0] == "task") == 1                  # one task: one clock
    sent = next(e for e in fake_nidaqmx if e[0] == "write")[1]
    assert sent.shape == wave.shape and sent[0].max() == 3 and sent[1].min() == -2
    with pytest.raises(ValueError, match="One row"):
        out.fire(wave, RATE, ["ao0"])


def test_default_limit_is_the_outputs_ten_volts(tmp_path):
    assert config.Config().stim_max_v == 10
    c = config.Config(backend="simulated", channels=[config.Channel("ai0", "A")], stim_max_v=5)
    assert config.load(config.save(c, tmp_path / "c.toml")).stim_max_v == 5   # a saved limit stays


def test_add_a_second_output_edit_it_fire_both_and_remove_it(app, win):
    win.set_record_stim("none")                             # Start sends nothing itself
    page = win.open_stim_window()
    assert out_names(page) == ["ao0"] and not page.btn_add_out.isHidden()
    assert page.btn_add_out.text() == "+ Add second output (ao1)"
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=4, width_ms=2))
    page.btn_add_out.click()
    assert win.stimulus2 is not None and out_names(page) == ["ao0", "ao1"]     # a table each, both showing
    assert page.btn_add_out.isHidden() and page.btn_fire.text() == "Fire both"
    assert [p["kind"] for p in win.stimulus2.parts] == ["base", "step", "base"]
    seg_box(page, 1, out=1).setValue(-3)                    # ao1's step
    assert win.stimulus2.parts[1]["level"] == -3
    pulse = win.stimulus.parts[1]                           # ao0 untouched
    assert (pulse["kind"], pulse["level"]) == ("pulse", 4) and seg_box(page, 1).value() == 4
    assert "ao0:" in page.message.text() and "ao1:" in page.message.text()
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    assert win.fire_stimulus() and win.stim_out.last_channels == ["ao0", "ao1"]
    win.stop_stimulus()
    win.btn_run.setChecked(False)
    page.btn_remove_out.click()
    pump(app, 0.05)                                         # removed once the click has finished
    assert win.stimulus2 is None and out_names(page) == ["ao0"] and page.btn_fire.text() == "Fire"


def test_second_output_follows_the_first_and_both_are_saved(app, win, tmp_path, monkeypatch):
    page = win.open_stim_window()
    win.set_stimulus2(Stimulus(shape="step", amplitude_v=2))
    win.set_stim_output("ao1")                               # the first moves: the second takes ao0
    assert win.second_output == "ao0" and out_names(page) == ["ao1", "ao0"]
    path = tmp_path / "pair.json"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    page._save()
    win.set_stimulus2(None)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    page._load()
    step = win.stimulus2.parts[1]                            # as segments: A its delay, B the step
    assert (step["kind"], step["level"]) == ("step", 2) and out_names(page) == ["ao1", "ao0"]
    win.set_stimulus2(None)
    win.set_stim_output("ao0")


def test_a_second_output_over_the_limit_is_refused_with_its_name(app, win):
    win.cfg.stim_max_v = 5
    win.set_stimulus2(Stimulus(shape="step", amplitude_v=8))
    assert "ao1:" in win.stim_page.message.text() and "limit" in win.stim_page.message.text()
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    assert not win.fire_stimulus() and "limit" in win.statusBar().currentMessage()
    win.btn_run.setChecked(False)
    win.set_stimulus2(None)
