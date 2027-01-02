"""Analysis: trial lists, event detection, spike sorting, and the Analysis tab."""
import time

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets
import pytest

from newt import analysis as A, trialfile
from newt import colors as cm, groupsfile, session, simulation as sim
from newt.channels import ColorButton
from newt.gui import REVIEW
from newt.chartlist import KINDS
from newt.helpview import HelpDialog, TOPICS

from test_channels import app, make_cfg, pump, win  # noqa: F401  (fixtures)

FS = 20000


def fake_trials(n=20, per_cell=4, noise=0.02, seed=0):
    """1 s trials with spikes from the three default simulated cells (0.4, 0.9, 1.6 V)."""
    rng = np.random.default_rng(seed)
    cells = sim.default_network().cells
    out, truth = [], []
    for b in range(n):
        y = noise * rng.standard_normal(FS)
        # distinct times at least 10 ms apart, so no two spikes overlap
        times = rng.choice(np.arange(200, FS - 200, 200), per_cell * len(cells), replace=False)
        for k, t in enumerate(times):
            u = k % len(cells)
            w, tr = sim.spike_shape(cells[u], FS)
            y[t - tr:t - tr + len(w)] += w
            truth.append((b, t, u))
        out.append((b, y, float(FS)))
    return out, truth


def test_parse_trials():
    assert A.parse_trials("", 5) == [0, 1, 2, 3, 4] and A.parse_trials("all", 3) == [0, 1, 2]
    assert A.parse_trials("1-3, 5", 10) == [0, 1, 2, 4]
    assert A.parse_trials("8-", 10) == [7, 8, 9] and A.parse_trials("-2", 10) == [0, 1]
    assert A.parse_trials("4-40", 6) == [3, 4, 5]
    for bad in ("x", "5-2", "0"):
        with pytest.raises(ValueError):
            A.parse_trials(bad, 10)


def test_detect_finds_each_spike_once_at_its_peak():
    trials, truth = fake_trials(n=1)
    y = trials[0][1]
    idx = A.detect(y, FS, 5 * A.noise_sd(y), "negative", dead_ms=1.0)
    true = sorted(t for _, t, _ in truth)
    assert len(idx) == len(true)
    assert np.all(np.abs(np.array(sorted(idx)) - true) <= 1)        # at the trough
    assert A.noise_sd(y) == pytest.approx(0.02, rel=0.1)            # spikes barely change it


def test_sorting_finds_the_three_cells():
    trials, truth = fake_trials()
    ev = A.find_events(trials, threshold=5, fixed=False)
    assert ev.n_units == 3
    s = ev.summary()
    assert [round(x["amplitude"], 1) for x in s] == [-0.4, -0.9, -1.6]   # unit 1 is the smallest
    assert [x["count"] for x in s] == [80, 80, 80]
    assert [round(x["width_ms"], 1) for x in s] == [0.3, 0.6, 0.8]
    assert s[0]["rate"] == pytest.approx(4.0)                        # 80 in 20 s
    true = {(b, t): u for b, t, u in truth}
    got = [true.get((b, int(round(t * FS)))) for b, t in zip(ev.trial, ev.t)]
    assert all(g == u for g, u in zip(got, ev.unit) if g is not None)


def test_a_set_number_of_units_and_a_fixed_threshold():
    trials, _ = fake_trials()
    assert A.find_events(trials, threshold=5, fixed=False, n_units=1).n_units == 1
    ev = A.find_events(trials, threshold=1.2, fixed=True)            # only the biggest cell
    assert len(ev.t) == 80 and ev.n_units == 1 and ev.level == 1.2


def test_positive_events_and_problems():
    trials, _ = fake_trials(n=2)
    flipped = [(b, -y, fs) for b, y, fs in trials]
    assert len(A.find_events(flipped, threshold=5, fixed=False, polarity="positive").t) == 24
    with pytest.raises(ValueError, match="sample rates"):
        A.find_events([(0, trials[0][1], 20000.0), (1, trials[1][1], 10000.0)], threshold=5, fixed=False)
    with pytest.raises(ValueError):
        A.find_events([], threshold=5, fixed=False)


# ---------------------------------------------------------------- the tab and pages
def record(app, win, n):
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    for _ in range(n):
        win.btn_rec.setChecked(True)
        pump(app, 0.4)
        win.btn_rec.setChecked(False)
        pump(app, 0.05)
    win.btn_run.setChecked(False)


@pytest.mark.new_trials_unticked
def test_new_trials_start_unticked_and_their_group_ticks_them(app, win):
    record(app, win, 1)
    ap = win.analysis_page
    ap.catch_up()
    assert ap.hidden_trials() == {0}                                 # students find and tick them
    head = ap.trials_panel.tree.topLevelItem(0)
    assert head.checkState(0) == QtCore.Qt.CheckState.Unchecked      # none of its trials ticked: nor is it
    ap.set_hidden(head.data(0, QtCore.Qt.ItemDataRole.UserRole), False)
    assert ap.hidden_trials() == set()                               # ticking the group ticks them all


def test_up_down_step_through_the_trials_panel(app, win):
    record(app, win, 3)
    win.show()
    assert win.mode == "live"
    win.step_trial(1)                                                # ↓ from Live: the group's Average is first
    assert win.mode == REVIEW and win._showing_average
    win.step_trial(1)                                                # then its trials
    assert not win._showing_average and win.trial_shown.index == 0
    win.step_trial(1)
    win.step_trial(1)
    assert win.trial_shown.index == 2
    win.step_trial(1)                                                # past the end: stays
    assert win.trial_shown.index == 2
    win.step_trial(-1)
    assert win.trial_shown.index == 1
    win.step_trial(-1)
    win.step_trial(-1)                                               # back up to the Average
    assert win.mode == REVIEW and win._showing_average
    win.step_trial(-1)                                               # ↑ past the first: Live
    assert win.mode == "live" and len(win.trials) == 3


def test_analysis_tab_overlays_trials_and_finds_events(app, win, tmp_path):
    from newt.simpage import SimPage                           # noqa: F401
    net = sim.default_network()
    net.recordings = [sim.Recording("ai0", 1, "extracellular", noise_v=0.02),
                      sim.Recording("ai1", 2, "extracellular", noise_v=0.02)]
    win.cfg.sim_network = net
    win.apply_setup(sample_rate=20000)
    record(app, win, 3)
    win.resize(1400, 900)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    page = win.analysis_page.spikes
    assert page.channel.count() == 2 and win.analysis_page.current.maximum() == 3
    assert len(means(R(page))) == 1 and not trial_curves(R(page))        # nothing picked: the group's average
    win.analysis_page.select_trials([1, 2])
    assert trials_shown(page) == 2 and not means(R(page))           # trials picked: their own traces
    win.analysis_page.select_trials([])
    ev = page.find()
    assert ev is not None and len(ev.t) > 0 and page.table.rowCount() == ev.n_units
    assert len(C(page, "Raster").raster_dots.data) == len(ev.t)
    assert "event" in page.message.text()
    out = page.export(tmp_path / "events.csv")
    assert out.read_text().splitlines()[0] == "trial,time_s,unit,amplitude,channel"
    assert len(out.read_text().splitlines()) == len(ev.t) + 1


def test_dragging_the_threshold_sets_a_fixed_level(app, win):
    record(app, win, 1)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    page = win.analysis_page.spikes
    base = page.baseline()
    R(page).thr_line.setValue(base - 0.3)
    R(page)._thr_dragged()
    assert page.method.currentData() is False and page.threshold.text() == "0.3 V"   # the channel's unit
    assert page._threshold() == ("level", pytest.approx(0.3))
    assert page.polarity.currentData() == "negative"


# ---------------------------------------------------------------- thresholds with units, bimodal, biphasic
def test_parse_threshold():
    assert A.parse_threshold("50 mV", "V") == ("level", pytest.approx(0.05))
    assert A.parse_threshold("0.05 V", "mV") == ("level", pytest.approx(50))
    assert A.parse_threshold("200 uV", "V") == ("level", pytest.approx(0.0002))
    assert A.parse_threshold("5", "V") == ("sd", 5) and A.parse_threshold("4.5 SD", "V") == ("sd", 4.5)
    assert A.parse_threshold("3σ", "V") == ("sd", 3)
    for bad in ("lots", "5 kg", "50 ms"):
        with pytest.raises(ValueError, match="noise SDs"):
            A.parse_threshold(bad, "V")


def test_bimodal_threshold_sits_between_noise_and_spikes():
    trials, truth = fake_trials()
    level, note = A.bimodal_level([y for _, y, _ in trials], FS)
    assert 0.06 < level < 0.4                                        # above the noise, below the smallest spike
    ev = A.find_events(trials, bimodal=True)
    assert len(ev.t) == len(truth) and ev.n_units == 3 and "Bimodal" in ev.notes[0]
    flat = [(0, 0.02 * np.random.default_rng(1).standard_normal(FS * 5), float(FS))]
    level, note = A.bimodal_level([flat[0][1]], FS)
    assert level is None and "two clear groups" in note
    ev = A.find_events(flat, bimodal=True, threshold=6)              # falls back to 6 SD
    assert "instead" in ev.notes[0] and ev.level == pytest.approx(6 * A.noise_sd(flat[0][1]))


def test_biphasic_keeps_spikes_and_drops_one_sided_artifacts():
    trials, truth = fake_trials(n=5)
    y = trials[0][1].copy()
    for t in (1100, 7100, 15100):                                    # monophasic dips, 1 ms wide, between spikes
        y[t:t + 20] -= 1.0
    data = [(0, y, float(FS))]
    plain = A.find_events(data)
    strict = A.find_events(data, biphasic=0.3)
    assert len(plain.t) == 12 + 3 and len(strict.t) == 12             # the three dips are gone


def test_threshold_field_takes_a_level_with_units(app, win):
    net = sim.default_network()
    for c in net.cells:
        c.drive_mv = 14                                              # fire often: plenty of spikes
    net.recordings = [sim.Recording("ai0", 1, "extracellular", noise_v=0.02),
                      sim.Recording("ai1", 2, "extracellular", noise_v=0.02)]
    win.cfg.sim_network = net
    win.apply_setup(sample_rate=20000)
    record(app, win, 2)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    page = win.analysis_page.spikes
    page.threshold.setText("500 mV")
    page.threshold.editingFinished.emit()
    ev = page.find()
    assert ev.level == pytest.approx(0.5) and "0.5 V" in page.message.text()        # typed in mV, said in V
    assert all(abs(a) >= 0.5 for a in ev.amplitude)
    page.threshold.setText("lots")
    page.threshold.editingFinished.emit()
    assert "noise SDs" in page.message.text()
    page.threshold.setText("5 SD")
    page.method.setCurrentIndex(1)                                   # bimodal
    page.biphasic.setChecked(True)
    ev = page.find()
    assert ev is not None and ev.notes and len(ev.t) > 0


# ---------------------------------------------------------------- sub-tabs, stepping, comparison
def key(widget, k):
    from pyqtgraph.Qt import QtCore, QtGui, QtWidgets
    for t in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
        QtWidgets.QApplication.sendEvent(widget, QtGui.QKeyEvent(t, k, QtCore.Qt.KeyboardModifier.NoModifier))


def test_arrow_keys_and_slider_step_the_analysis_trial(app, win):
    from pyqtgraph.Qt import QtCore
    record(app, win, 4)
    win.open_session(win.session_dir)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    assert not ap.chart_list.charts()                                      # empty: you choose every chart
    R(ap.spikes).plots()[0].setFocus()
    key(R(ap.spikes).plots()[0], QtCore.Qt.Key.Key_Right)
    pump(app, 0.05)
    assert ap.current.value() == 2 and win.trial_shown.index == 0   # Analysis, not review
    ap.current.setValue(4)
    ap.step(1)                                                       # past the end: stays
    assert ap.current.value() == 4
    win.tabs.pick("acq")
    pump(app, 0.05)
    win.step_trial(1)                                                # ↓ on Acquisition: the review trial
    assert win.trial_shown.index == 1


def quiet_start(win):
    """Start sends nothing (the run bar's Stimulus on None): the tests' own Repeat does. And
    each trial stays whole, as recorded, rather than split into a trial per stimulus."""
    win.set_record_stim("none")
    win.split_in_background = lambda *a, **k: None


def stim_session(app, win, n=3):
    """A simulated recording: Ch2 (ai1) records cell 1 extracellularly, and a Stim
    channel (ai2) records a 1 V pulse every 0.25 s."""
    from newt.stim import Stimulus
    net = sim.default_network()
    net.recordings = [sim.Recording("ai1", 0, "extracellular", noise_v=0.02)]
    net.cells[0].stimulus = 40                                       # each pulse makes cell 1 fire
    win.cfg.sim_network = net
    win.apply_setup(sample_rate=20000)
    quiet_start(win)
    assert win.set_stim_monitor("ai2")                               # adds a channel named Stim
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=1, width_ms=1))
    win.stim_repeat_s = 0.25
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.set_repeat(True)
    for _ in range(n):
        win.btn_rec.setChecked(True)
        pump(app, 1.0)
        win.btn_rec.setChecked(False)
    win.set_repeat(False)
    win.btn_run.setChecked(False)


def test_raw_view_shows_rate_histogram_and_waveforms(app, win):
    stim_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    spikes = win.analysis_page.spikes
    spikes.channel.setCurrentText("Ch2")
    ev = spikes.find()
    assert ev is not None and len(ev.t) > 5
    assert C(spikes, "Rate").plot.getPlotItem().listDataItems()                # spikes/s during a trial
    assert C(spikes, "AP sizes").plot.getPlotItem().listDataItems()                     # AP sizes
    assert C(spikes, "Waveforms").plot.getPlotItem().listDataItems()


def test_comparison_traces_derivatives_and_triggered_averages(app, win):
    stim_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.spikes.channel.setCurrentText("Ch2")
    ap.spikes.find()
    put(ap, "Response")
    pump(app, 0.2)
    response = ap.chart("Response")
    assert response.names() == ["Ch1", "Ch2"]                         # the stimulus (Stim, and as sent) has its own chart
    assert len(response._plots) == 2
    response.series.item(1, 1).setCheckState(QtCore.Qt.CheckState.Checked)   # + Ch2 dV/dt
    assert len(response._plots) == 3
    ap.chart("Response").layout_mode.setCurrentIndex(1)                               # overlaid
    assert len(ap.chart("Response")._plots) == 1
    assert ap.chart("Stimulus-triggered rate").trigger.currentData() == "Stim"                       # picked as the stimulus channel
    pp = ap.chart("Stimulus-triggered rate").plot.getPlotItem().listDataItems()[0]
    edges, rate = pp.getData()                                       # a stepped plot: bin edges
    peak_bin = edges[np.argmax(rate)]                                # its left edge
    assert 0 <= peak_bin < 30                                        # fires just after each stimulus
    psth = ap.chart("Stimulus-triggered rate")
    psth.align.setCurrentIndex(psth.align.findData("pulse"))         # single pulses: every pulse is the same
    assert psth.state()["fields"]["align"] == "pulse"
    ap.chart("Spike-triggered average").sta_channel.setCurrentIndex(ap.chart("Spike-triggered average").sta_channel.findData("Stim"))
    t, mean = ap.chart("Spike-triggered average").plot.getPlotItem().listDataItems()[-1].getData()
    assert mean[t < 0].max() > 0.5                                   # the stimulus comes before the spike
    ap.stim_channel.setCurrentIndex(ap.stim_channel.findData(""))   # stimuli from the notes: every channel
    pump(app, 0.1)
    assert "Stim" in response.names() and len(response._multi.items) == 3   # listed, to tick if you want it
    response.series.item(2, 0).setCheckState(QtCore.Qt.CheckState.Checked)
    assert len(response._plots) == 1 and len(response._multi.items) == 4
    ap.stim_channel.setCurrentIndex(ap.stim_channel.findData("Stim"))
    pump(app, 0.1)
    assert len(response._multi.items) == 3                           # overlaid: Ch1, Ch2 and its dV/dt


def test_cycles_of_a_sine_line_up_by_phase():
    t = np.arange(FS) / FS
    y = 2 * np.sin(2 * np.pi * 10 * t) + 0.02 * np.random.default_rng(1).normal(size=FS)
    bounds = A.cycle_bounds(y)
    assert len(bounds) in (8, 9)                                     # noise can't start a cycle
    assert np.diff(bounds, axis=1) == pytest.approx(FS / 10, rel=0.02)
    rows = A.cycle_rows(y, bounds)
    assert rows.shape == (len(bounds), A.CYCLE_POINTS)
    assert rows.mean(0)[90] == pytest.approx(2, abs=0.05)            # the top of the sine at 90°
    k, deg = A.spike_phases(bounds[3, 0] / FS + np.array([0.025]), bounds, FS)
    assert k[0] == 3 and deg[0] == pytest.approx(90, abs=2)
    assert A.spike_phases(np.array([bounds[-1, 1] / FS + 0.001]), bounds, FS)[0].size == 0


def test_cycles_leave_out_gaps_and_noise():
    t = np.arange(FS) / FS
    y = np.sin(2 * np.pi * 10 * t)
    y[(t > 0.4) & (t < 0.6)] = 0                                     # a pause between two bursts
    bounds = A.cycle_bounds(y)
    assert len(bounds) == 6 and np.diff(bounds, axis=1).max() < FS / 10 * 1.1
    assert len(A.cycle_bounds(np.random.default_rng(2).normal(size=FS))) == 0
    assert len(A.cycle_bounds(np.zeros(FS))) == 0


def _custom_shape(n_repeats=8, rest=0.04, noise=0.02):
    """A shape that rises twice per repeat, with a pause after it."""
    s = np.arange(int(0.08 * FS)) / FS
    one = np.exp(-((s - 0.015) / 0.004) ** 2) + 0.7 * np.exp(-((s - 0.05) / 0.008) ** 2)
    one = np.r_[one, np.zeros(int(rest * FS))]
    y = np.r_[np.zeros(int(0.03 * FS)), np.tile(one, n_repeats), np.zeros(int(0.05 * FS))]
    return y + noise * np.random.default_rng(3).normal(size=len(y)), len(one)


def test_repeats_of_a_custom_shape_are_found_by_shape():
    y, n = _custom_shape()
    r = A.find_repeats(y, FS)
    assert r.method == "shape" and len(r.bounds) == 8
    assert np.diff(r.bounds, axis=1) == pytest.approx(n, abs=n * 0.02)  # not one per rise
    assert len(A.cycle_bounds(y)) != 8                               # which crossings would get wrong


def test_repeats_by_hand_fall_back_and_one_offs_have_none():
    y, n = _custom_shape()
    r = A.find_repeats(y, FS, length_s=n / FS, start_s=0.03)
    assert r.method == "hand" and len(r.bounds) == 8
    t = np.arange(FS) / FS
    chirp = np.sin(2 * np.pi * (5 * t + 10 * t ** 2))                # no one length: rises still work
    assert A.find_repeats(chirp, FS).method == "crossing"
    pulse = np.where((t > 0.3) & (t < 0.31), 1.0, 0.0)
    assert len(A.find_repeats(pulse, FS).bounds) == 0
    assert len(A.find_repeats(np.random.default_rng(1).normal(size=FS), FS).bounds) == 0


def test_a_repeat_unlike_the_others_is_left_out_and_counted():
    y, n = _custom_shape()
    start = int(0.03 * FS) + 3 * n
    y[start:start + n] = -y[start:start + n] * 0.6 + 0.3 * np.sin(np.arange(n) / 40)
    r = A.find_repeats(y, FS, length_s=n / FS, start_s=0.03)
    assert len(r.bounds) == 7


def test_fits_clean_up_a_noisy_coarse_stimulus():
    t = np.arange(FS) / FS
    rng = np.random.default_rng(5)

    def recorded(y):
        return np.round((y + rng.normal(0, 0.02, len(y))) / 0.05) * 0.05    # noise, then 50 mV steps
    steps = np.where((t > 0.2) & (t < 0.5), 1.0, 0.0) + np.clip((t - 0.6) / 0.2, 0, 1) * (t < 0.8)
    fit = A.fit_stimulus(recorded(steps), FS, "Piecewise linear")
    assert np.abs(fit - steps).mean() < 0.3 * np.abs(recorded(steps) - steps).mean()
    assert abs(np.argmax(np.diff(fit)) - 0.2 * FS) < 20              # the step stays sharp, in the right place
    sine = np.sin(2 * np.pi * 10 * t)
    noisy = recorded(sine)
    assert np.abs(A.fit_stimulus(noisy, FS, "Sine") - sine).mean() < 0.3 * np.abs(noisy - sine).mean()
    y, n = _custom_shape(noise=0.05)
    clean, _ = _custom_shape(noise=0)
    for kind in ("Repeat average", "Harmonics", "Smooth"):
        assert np.abs(A.fit_stimulus(y, FS, kind) - clean).mean() < np.abs(y - clean).mean()
    assert A.fit_stimulus(y, FS, "Off") is not None


def test_a_sine_fit_keeps_a_pause_between_bursts():
    t = np.arange(FS) / FS
    y = np.sin(2 * np.pi * 10 * t)
    y[(t > 0.4) & (t < 0.6)] = 0
    fit = A.fit_stimulus(y, FS, "Sine")
    assert np.abs(fit[(t > 0.42) & (t < 0.58)]).max() < 0.01
    assert np.abs(fit - y).mean() < 0.01


def test_vector_strength():
    assert A.vector_strength(np.full(20, 90.0)) == pytest.approx((1, 90))
    assert A.vector_strength(np.arange(0, 360, 10.0))[0] == pytest.approx(0, abs=1e-9)


def test_a_sine_fit_reaches_the_first_and_last_cycles():
    t = np.arange(FS) / FS
    clean = np.sin(2 * np.pi * 5 * t)
    steps = np.round(clean * 40) / 40                                # a coarse recording
    fit = A.fit_stimulus(steps, FS, "Sine")
    assert np.abs(fit - clean).max() < 0.02 and not np.isclose(fit, steps, atol=1e-12).mean() > 0.05


def test_a_recorded_stimulus_lines_up_with_what_was_sent():
    from newt.stim import Stimulus
    s = Stimulus(shape="sine", amplitude_v=2, freq_hz=20, duration_ms=500, delay_ms=50)
    rate = 5000.0
    wave = s.waveform(rate)
    sent = A.Sent(0.12, wave, rate, *s.repeat())
    n = int(len(wave) / rate * FS)
    y = np.zeros(FS)
    at = int(0.2 * FS)
    shape = np.interp(np.arange(n) / FS, np.arange(len(wave)) / rate, wave)
    y[at:at + n] += 0.003 * shape + 0.001
    noisy = np.round((y + np.random.default_rng(0).normal(0, 0.0001, FS)) * 2000) / 2000
    found = A.line_up(noisy, FS, sent)
    assert abs(found[0] - at) <= 1 and found[1] == pytest.approx(0.003, rel=0.05)
    fit = A.fit_stimulus(noisy, FS, "Known waveform", sent=(sent,))
    assert np.abs(fit[at:at + n] - y[at:at + n]).max() < 0.0003
    r = A.find_repeats(noisy, FS, sent=(sent,))
    assert r.method == "known" and len(r.bounds) == 10
    assert r.bounds[0, 0] == pytest.approx(at + 0.05 * FS, abs=2)
    assert np.diff(r.bounds, axis=1) == pytest.approx(0.05 * FS)
    assert A.line_up(np.zeros(FS), FS, sent) is None
    assert A.fit_stimulus(noisy, FS, "Known waveform") == pytest.approx(noisy)     # nothing saved: left alone


def test_derivatives_of_a_sine():
    t = np.arange(FS) / FS
    y = np.sin(2 * np.pi * 5 * t)
    assert A.derivative(y, FS)[200:-200].max() == pytest.approx(2 * np.pi * 5, rel=0.01)
    assert A.derivative(y, FS, 2)[200:-200].max() == pytest.approx((2 * np.pi * 5) ** 2, rel=0.02)
    assert A.rate_trace(np.array([0.2, 0.5]), 1.0, 1000).sum() / 1000 == pytest.approx(2)


# ---------------------------------------------------------------- grouping by stimulus
def test_signature_and_notes():
    fs = 20000
    y = 0.002 * np.random.default_rng(0).standard_normal(fs)
    for k in range(3):
        y[2000 + k * 1000:2000 + k * 1000 + 20] += 2.0
    sig = A.pulse_signature(y, fs)
    assert sig == pytest.approx((3, 2.0, 1.0, 50.0), abs=0.01)
    assert A.describe_signature(sig) == "Train of 3 pulses of 2 V, 1 ms, every 50 ms"
    y2 = 0.002 * np.random.default_rng(2).standard_normal(fs)
    for t in (1000, 6000, 11000, 16000):                             # a pulse repeated every 250 ms
        y2[t:t + 20] += 1.0
    assert A.pulse_signature(y2, fs) == pytest.approx((1, 1.0, 1.0, 0.0), abs=0.01)   # one pulse, any repeats
    assert A.describe_signature((1, 1.0, 1.0, 0.0)) == "Pulse of 1 V, 1 ms"
    assert A.same_stimulus(A.pulse_signature(y * 1.004, fs), sig, fs)    # a little different: the same
    assert A.same_stimulus((1, 1.0, 0.95, 0.0), (1, 1.0, 0.9, 0.0), fs)  # a sample's jitter in width
    assert not A.same_stimulus((1, 1.0, 1.0, 0.0), (1, 2.0, 1.0, 0.0), fs)
    assert not A.same_stimulus((1, 1.0, 1.0, 0.0), (3, 1.0, 1.0, 50.0), fs)
    keys = A.cluster_signatures({0: (1, 1.0, 0.93, 0.0), 1: (1, 1.0, 0.9, 0.0), 2: None, 3: (1, 2.0, 0.9, 0.0)}, fs)
    assert keys[0] == keys[1] != keys[3] and keys[2] is None
    assert A.pulse_signature(0.002 * np.random.default_rng(1).standard_normal(fs), fs) is None
    assert A.stimulus_notes([(0, "Stim: Pulse 2 V, 1 ms"), (1, "Stim: Pulse 2 V, 1 ms"), (2, "note"),
                             (3, "Trial 4/20: a = 1 V")]) == ("Pulse 2 V, 1 ms", "a = 1 V")
    groups = A.group_trials({0: "x", 1: None, 2: "y", 3: "x"}, {"x": "X", "y": "Y"})
    assert groups == [("X", [0, 3]), ("Y", [2]), ("No stimulus found", [1])]


def two_stimulus_session(app, win, one_pulse=False):
    """Trials 1-2: 1 V pulses; trials 3-4: 2 V pulses (every 0.25 s). With one_pulse, each trial
    is 0.8 s of samples holding a single pulse, so however slow the computer is, the trials
    differ in amplitude alone."""
    from newt.stim import Stimulus
    net = sim.default_network()
    net.recordings = [sim.Recording("ai1", 0, "extracellular", noise_v=0.02)]
    net.cells[0].stimulus = 40
    win.cfg.sim_network = net
    win.apply_setup(sample_rate=20000)
    quiet_start(win)
    assert win.set_stim_monitor("ai2")
    win.stim_repeat_s = 0.25
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    for amp in (1, 1, 2, 2):
        win.set_stimulus(Stimulus(shape="pulse", amplitude_v=amp, width_ms=10 if one_pulse else 1))
        if one_pulse:
            win.btn_rec.setChecked(True)
            record_for(app, win, 0.1)                                # some rest first
            assert win.fire_stimulus()
            record_for(app, win, 0.8)
        else:
            win.set_repeat(True)
            win.btn_rec.setChecked(True)
            pump(app, 0.8)
        win.btn_rec.setChecked(False)
        win.set_repeat(False)
        pump(app, 0.1)
    win.btn_run.setChecked(False)


def record_for(app, win, s):
    """Until the trial holds this many seconds of samples, not seconds on the clock."""
    end = time.time() + 30
    while win.recorder.samples_written < s * win.backend.actual_rate:
        assert time.time() < end, "the trial isn't growing"
        pump(app, 0.01)


def test_trials_are_grouped_by_their_stimulus(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    spikes = ap.spikes
    assert ap.stim_channel.currentData() == "Stim"                  # a stimulus channel: exact times
    ap.stim_channel.setCurrentIndex(0)                               # None: what each trial saved it sent
    assert [(label, trials) for label, trials in ap.groups] == [("Pulse 1 V", [0, 1]), ("Pulse 2 V", [2, 3])]
    ap.stim_channel.setCurrentIndex(ap.stim_channel.findData("Stim"))    # the same from the stimulus wire
    assert [(label, trials) for label, trials in ap.groups] == [("Pulse 1 V", [0, 1]), ("Pulse 2 V", [2, 3])]
    ap.select_trials([2, 3])                                         # just the 2 V trials
    assert spikes.chosen_or_none() == [2, 3]
    assert len(means(R(spikes))) == 1 and trials_shown(spikes) == 0         # a group ticked whole: its average
    ap.select_trials([])                                             # all trials, then compare groups
    spikes.channel.setCurrentText("Ch2")
    spikes.find()
    put(ap, "Response")
    pump(app, 0.2)
    ap.chart("Stimulus-triggered rate").trigger.setCurrentIndex(ap.chart("Stimulus-triggered rate").trigger.findData("Stim"))
    curves = ap.chart("Stimulus-triggered rate").plot.getPlotItem().listDataItems()
    assert len(curves) == 2



def test_stimulus_channel_is_set_after_recording_and_remembered(app, win, tmp_path):
    """The stimulus channel is picked after recording (None falls back to the notes),
    the other tabs follow it, and it's remembered for the session."""
    from newt.gui import MainWindow
    two_stimulus_session(app, win)
    win.open_session(win.session_dir)                                # review it
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.stim_channel.setCurrentIndex(0)                               # None: what each trial saved it sent still groups
    assert len(ap.groups) == 2 and "as saved when sent" in ap.group_note.text()
    ap.stim_channel.setCurrentIndex(ap.stim_channel.findData("Stim"))
    put(ap, "Response")
    assert ap.chart("Stimulus-triggered rate").trigger.currentData() == "Stim"                 # Response follows it
    w2 = MainWindow(make_cfg(tmp_path), settings=win.settings)        # open it again: remembered
    w2.open_session(win.review_dir)
    w2.show()
    w2.tabs.pick("analysis")
    pump(app, 0.2)
    assert w2.analysis_page.stim_channel.currentData() == "Stim"
    w2.close()


def test_raw_view_shows_the_stimulus_groups(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    assert "2 different stimuli" in ap.group_note.text()
    assert len(means(R(ap.spikes))) == 2 and len(C(ap.spikes, "Raster").group_marks.opts["x0"]) == 4   # an average each; row marks
    ap.select_trials([2, 3])                                         # one group ticked whole: its average
    assert ap.spikes.chosen_or_none() == [2, 3] and len(means(R(ap.spikes))) == 1


def test_isi_histogram():
    trials, _ = fake_trials()
    ev = A.find_events(trials)
    isi = A.intervals_ms(ev)
    assert len(isi) == len(ev.t) - ev.n_units * len(trials)          # within a unit and a trial
    assert isi.min() >= 10                                           # the fake spikes are >= 10 ms apart



def test_analysis_uses_the_named_groups(app, win):
    two_stimulus_session(app, win)
    win.rename_group("Pulse 1 V", "Weak")
    win.move_trial(3, "Odd one")
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    assert [(n, b) for n, b in ap.groups] == [("Weak", [0, 1]), ("Pulse 2 V", [2]), ("Odd one", [3])]
    assert ap.trials_panel.tree.topLevelItem(0).text(0) == "⠿ Weak  (2)"


# ---------------------------------------------------------------- a chosen stimulus channel: any waveform
def test_any_waveform_on_the_stimulus_channel_is_a_stimulus():
    from newt.analysispage import AnalysisPage
    fs = 20000
    t = np.arange(fs) / fs
    rng = np.random.default_rng(0)

    def trial(y):
        y = y + 0.0002 * rng.standard_normal(fs)
        return {"data": np.vstack([y]), "channel_names": ["Stim"], "units": ["V"], "sample_rate": float(fs),
                "comments": []}
    trials = ([trial(0.005 * np.sin(2 * np.pi * 5 * t + ph)) for ph in (0, 1, 2)]         # same sine, any phase
              + [trial(0.007 * np.sin(2 * np.pi * 5 * t)) for _ in range(2)]            # bigger
              + [trial(0.005 * np.sin(2 * np.pi * 10 * t)) for _ in range(2)]           # faster
              + [trial(0.01 * np.sign(np.sin(2 * np.pi * 10 * t)))]                     # square
              + [trial(np.zeros(fs))])                                                  # nothing
    groups = AnalysisPage._group(trials, "Stim")
    assert [b for _, b in groups] == [[0, 1, 2], [3, 4], [5, 6], [7], [8]]
    names = [n for n, _ in groups]
    assert names[0].startswith("5Hz 5") and names[1].startswith("5Hz 7") and names[2].startswith("10Hz 5")
    assert all(n.endswith("mV") for n in names[:4])                  # a sine is just its frequency and size
    assert names[3].startswith("Square 10Hz") and names[4] == "No stimulus found"
    assert len(set(names)) == len(names)                             # every stimulus its own name
    assert A.unique_names({1: "Sine 5 Hz", 2: "Sine 5 Hz", 3: "X"}) == {1: "Sine 5 Hz", 2: "Sine 5 Hz (2)", 3: "X"}


def test_a_sine_in_bursts_is_named_as_one_and_grouped_by_frequency():
    from newt.analysispage import AnalysisPage
    fs = 20000
    t = np.arange(4 * fs) / fs
    rng = np.random.default_rng(0)
    on = (t % 1.0) < 0.4                                             # 400 ms on, every second

    def trial(hz, amp=1.0):
        y = np.where(on, amp * np.sin(2 * np.pi * hz * t), 0.0) + 0.001 * rng.standard_normal(t.size)
        return {"data": np.vstack([y]), "channel_names": ["Stim"], "units": ["V"], "sample_rate": float(fs),
                "comments": []}
    trials = [trial(20), trial(20), trial(50), trial(50, 0.5), trial(20, 0.0)]
    groups = AnalysisPage._group(trials, "Stim")
    assert [b for _, b in groups] == [[0, 1], [2], [3], [4]]
    assert [n for n, _ in groups] == ["20Hz 1V bursts", "50Hz 1V bursts", "50Hz 500mV bursts", "No stimulus found"]
    sig = A.stimulus_signature(trials[0]["data"][0], fs)
    assert sig[0] == "burst" and sig[1] == pytest.approx(20, abs=0.5) and sig[2] == pytest.approx(1, abs=0.02)
    # a train of pulses one way is still pulses, and its size isn't 0
    pulses = np.where((t % 0.05) < 0.001, 2.0, 0.0)
    assert A.stimulus_signature(pulses, fs)[:3] == ("pulse", 80, 2.0)


def test_stimuli_line_up_on_each_train_or_burst_or_on_every_pulse():
    fs = 20000
    t = np.arange(3 * fs) / fs
    on = (t % 1.0) < 0.4                                             # 400 ms on, every second
    burst = np.where(on, np.sin(2 * np.pi * 20 * t), 0.0)
    both = A.stimulus_times(burst, fs)
    assert len(both) == pytest.approx(3 * 8 * 2, abs=3)              # peaks and troughs: twice a cycle
    once = A.stimulus_times(burst, fs, one_way=True)
    assert len(once) == pytest.approx(3 * 8, abs=2)                  # once a cycle
    assert np.allclose(np.diff(once)[np.diff(once) < 0.1], 0.05, atol=1e-3)
    starts = A.train_starts(both)
    assert np.allclose(starts, [0, 1, 2], atol=0.01)                 # one per burst, where it starts
    train = np.where((t % 1.0 < 0.2) & (t % 0.05 < 0.001), -2.0, 0.0)   # 4 pulses down, every second
    assert len(A.stimulus_times(train, fs, one_way=True)) == 12      # a pulse's own way, down
    assert np.allclose(A.train_starts(A.stimulus_times(train, fs)), [0, 1, 2], atol=1e-3)


def test_the_lab_recording_sorts_into_its_25_sine_stimuli():
    """AU26_Lab1_Data.mat: 250 trials, a sine on Channel 1 at 5 frequencies × 5 amplitudes."""
    import glob
    from newt.analysispage import AnalysisPage
    paths = sorted(glob.glob("data/imported/AU26_Lab1_Data/block_*.h5"))
    if len(paths) != 250:
        pytest.skip("the lab recording isn't on this computer")
    groups = AnalysisPage._group([trialfile.read_trial(p) for p in paths], "Channel 1")
    assert len(groups) == 25 and all(len(b) == 10 for _, b in groups)
    assert groups[0][1] == list(range(10)) and groups[0][0].startswith("5Hz ")
    assert [n.split()[0] for n, _ in groups[:5]] == ["5Hz", "10Hz", "15Hz", "20Hz", "25Hz"]


# ---------------------------------------------------------------- spread across trials
def test_mean_spread():
    rows = np.array([[1, 2, np.nan], [3, 4, 5], [5, 6, np.nan]], float)
    mean, sd, sem, n = A.mean_spread(rows)
    assert np.allclose(mean, [3, 4, 5]) and list(n) == [3, 3, 1]
    assert sd[0] == pytest.approx(2.0) and sem[0] == pytest.approx(2 / np.sqrt(3))
    assert np.isnan(sd[2]) and np.isnan(sem[2])                     # one trial: no spread
    centers, rates = A.triggered_rates({0: np.array([0.105, 0.11, 0.62])}, {0: np.array([0.1, 0.6])}, 10, 30, 10)
    assert rates.shape == (2, 4) and list(rates[:, 1]) == [100.0, 0.0]   # 5 ms after: 1 spike in 10 ms


def test_averages_show_and_export_sd_and_sem(app, win, tmp_path):
    import csv
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    spikes = ap.spikes
    spikes.channel.setCurrentText("Ch1")
    ap.spread_box.setCurrentIndex(1)                                 # ± SD
    assert len(means(R(spikes))) == 2 and len(bands(R(spikes))) == 2           # each group: line + band
    chosen = spikes.chosen_or_none()
    rows = [ap.trace(i, "Ch1") for i in chosen if i in ap.groups[0][1]][:2]
    n = min(len(y) for y in rows)                                    # trials can differ by a chunk
    Y = np.array([y[:n] for y in rows])
    mean, sd = Y.mean(0), Y.std(0, ddof=1)
    up = bands(R(spikes))[0].getOriginalDataset()[1][:n]
    assert np.allclose(up, mean + sd)                                # the band is mean ± SD
    ap.spread_box.setCurrentIndex(2)                                 # ± SEM
    assert np.allclose(bands(R(spikes))[0].getOriginalDataset()[1][:n], mean + sd / np.sqrt(2))
    out = spikes.export_averages(tmp_path / "avg.csv")
    rows = list(csv.reader(out.open()))
    assert rows[0][0] == "time_s" and rows[0][1].startswith(ap.groups[0][0]) and "mean" in rows[0][1]
    assert float(rows[11][1]) == pytest.approx(mean[10], rel=1e-4)
    assert float(rows[11][2]) == pytest.approx(sd[10], rel=1e-4) and rows[11][4] == "2"
    spikes.channel.setCurrentText("Ch2")                                # the spike rate gets bands too
    spikes.find()
    put(ap, "Response")
    pump(app, 0.2)
    ap.chart("Stimulus-triggered rate").trigger.setCurrentIndex(ap.chart("Stimulus-triggered rate").trigger.findData("Stim"))
    fills = [x for x in ap.chart("Stimulus-triggered rate").plot.getPlotItem().items if isinstance(x, __import__("pyqtgraph").FillBetweenItem)]
    assert len(fills) == 2
    put(ap, "Spike Sorting")
    ap.spread_box.setCurrentIndex(0)
    assert bands(R(spikes)) == []


# ---------------------------------------------------------------- measuring (the DataPad)
def test_measurements():
    from newt import datapad as D
    fs = 10000.0
    t = np.arange(int(fs)) / fs
    y = 2 * np.sin(2 * np.pi * 7 * t) + 1
    m = {k: D.measure(k, t, y, fs, [0.1, 0.5, 0.9, 1.5]) for k in D.MEASUREMENTS}
    assert m["mean"] == pytest.approx(1, abs=1e-3) and m["p2p"] == pytest.approx(4, abs=1e-3)
    assert m["rms"] == pytest.approx(np.sqrt(3), abs=1e-3) and m["freq"] == pytest.approx(7, abs=0.01)
    assert m["area"] == pytest.approx(1000, abs=1)                    # V·ms: 1 V for 1 s
    bump = np.exp(-((t - 0.3) / 0.01) ** 2)
    assert D.measure("tmax", t, bump, fs) == pytest.approx(300) and D.measure("tmin", t, -bump, fs) == pytest.approx(300)   # ms
    assert m["rise"] == pytest.approx(4 * np.pi * 7 / 1000, rel=1e-3) and m["spikes"] == 3      # per ms
    w = D.window(t, 0.2, 0.3)
    assert t[w][0] == pytest.approx(0.2) and t[w][-1] == pytest.approx(0.3)
    assert D.measure("slope", t[w], 3 * t[w] + 1, fs) == pytest.approx(0.003)                 # 3 V/s is 0.003 V/ms
    assert np.isnan(D.measure("spikes", t, y, fs)) and np.isnan(D.measure("mean", t, np.full(len(t), np.nan), fs))


class _FakeSource:
    """Three trials of a Complex Stimulus: A 0–0.1 s, B 0.1–0.4 s (a train of 3 pulses),
    C 0.4–0.5 s; Vm steps up by (trial + 1) × 5 mV in B. Spikes in unit 0 and unit 1."""

    def trials(self):
        return [0, 1, 2]

    def trace(self, i, ch):
        fs = 1000.0
        t = np.arange(500) / fs
        return -65 + np.where((t >= 0.1) & (t < 0.4), (i + 1) * 5.0, 0.0), fs

    def unit(self, ch):
        return "mV"

    def segments(self, i):
        return [("A", 0.0, 0.1, {"kind": "base", "level": 0.0}),
                ("B", 0.1, 0.4, {"kind": "pulse", "level": 1e-10 * (i + 1), "count": 3, "interval": 100.0}),
                ("C", 0.4, 0.5, {"kind": "base", "level": 0.0})]

    def spikes(self, i, units=None):
        t, u = np.array([0.15, 0.2, 0.25, 0.45]), np.array([0, 1, 0, 0])
        keep = np.ones(len(t), bool) if units in (None, [-1]) else np.isin(u, units)
        return t[keep]

    def spike_channel(self):
        return "Vm"

    def group(self, i):
        return "Run 1", i + 1

    def stim_units(self):
        return "pA", 1e12

    def duration(self, i):
        return 0.5


def test_datapad_columns_rows_and_formulas():
    from newt import padmodel as P
    pad = P.Pad()
    pad.columns = [P.Column("Vrest", channel="Vm", sel=P.Selection.seg("A")),
                   P.Column("V", channel="Vm", sel=P.Selection("B", "B", "last", 50)),
                   P.Column("I_B", kind="level", sel=P.Selection.seg("B")),
                   P.Column("dV", kind="formula", expr="V - Vrest"),
                   P.Column("R", kind="formula", expr="dV / I_B * 1000"),
                   P.Column("bad", kind="formula", expr="dV / nothing")]
    tab = pad.compute(_FakeSource())
    assert tab.values["V"] == pytest.approx([-60, -55, -50]) and tab.units["V"] == "mV"
    assert tab.values["I_B"] == pytest.approx([100, 200, 300]) and tab.units["I_B"] == "pA"
    assert tab.values["R"] == pytest.approx([50, 50, 50])
    assert "nothing" in tab.errors["bad"] and np.isnan(tab.values["bad"]).all()
    pad.rows_mode = "segment"                        # a row for each segment of each trial
    assert [r.label for r in pad.rows(_FakeSource())] == ["A", "B", "C"] * 3
    pad.rows_mode, pad.rows_seg = "pulse", "B"       # each pulse of B's train
    rows = pad.rows(_FakeSource())
    assert [r.label for r in rows[:3]] == ["B·1", "B·2", "B·3"] and rows[1].t0 == pytest.approx(0.2)
    pad.rows_mode, pad.manual = "manual", [{"trial": 1, "t0": 0.1, "t1": 0.2}]
    assert pad.rows(_FakeSource()) == [P.Row(1, 0.1, 0.2, "1")]


def test_datapad_spike_columns_follow_the_units():
    from newt import padmodel as P
    pad = P.Pad()
    pad.columns = [P.Column("n", key="spikes", sel=P.Selection.seg("B")),
                   P.Column("n0", key="spikes", sel=P.Selection.seg("B"), units=[0]),
                   P.Column("n1", key="spikes", over="row", units=[1])]
    tab = pad.compute(_FakeSource())
    assert tab.values["n"] == pytest.approx([3, 3, 3])     # 0.45 s is in C, not B
    assert tab.values["n0"] == pytest.approx([2, 2, 2]) and tab.values["n1"] == pytest.approx([1, 1, 1])

    class NoSpikes(_FakeSource):
        def spikes(self, i, units=None):
            return None
    pad2 = P.Pad()
    pad2.columns = [P.Column("n", key="spikes", sel=P.Selection.seg("B"))]
    assert "No spikes found" in pad2.compute(NoSpikes()).errors["n"]


def test_the_fx_bar_reads_recipes_back():
    from newt import padmodel as P
    c = P.Column("V", channel="Vm", sel=P.Selection.seg("B"))
    for text in ("max(Vm, B-D, first 20 ms)", "slope(Vm, 100-200 ms)", "mean(Vm, row)", "mean(Vm, B, +5 to +25 ms)",
                 "level(B)", "= dV / I_B", "spikes(B)", "rate(row, unit 2)", "spikes(B, all units)"):
        got = P.parse_recipe(text, c, ["Vm", "Stim"])
        assert P.parse_recipe(got.recipe(), c, ["Vm", "Stim"]).to_dict() == got.to_dict(), text
    assert P.parse_recipe("rate(row, unit 2)", c, ["Vm"]).units == [1]
    named = P.parse_recipe("max(window=B-D, channel=Vm, part=first 20 ms)", c, ["Vm"])
    assert named.recipe() == "max(Vm, B-D, first 20 ms)"             # by name or by place: the same
    assert P.parse_recipe("mean(Vm, window=B)", c, ["Vm"]).recipe() == "mean(Vm, B)"
    assert P.parse_recipe("spikes(window=B, units=2)", c, ["Vm"]).units == [1]
    assert P.parse_recipe("mean(dV)", c, ["Vm"]).kind == "formula"   # a column's mean, not a measurement
    for bad in ("mean(window=B, Vm)", "mean(Vm, B, chan=Vm)", "mean(Vm, B, channel=Vm)"):
        with pytest.raises(ValueError):
            P.parse_recipe(bad, c, ["Vm"])
    assert P.parse_recipe("= dV / I_B", c, ["Vm"]).kind == "formula"
    with pytest.raises(ValueError, match="No channel"):
        P.parse_recipe("mean(Xx, B)", c, ["Vm"])
    with pytest.raises(ValueError):
        P.parse_recipe("mean(Vm, Q?)", c, ["Vm"])


def test_datapad_spike_column_counts_what_the_sorter_found(app, win):
    from newt import padmodel as P
    ap, spikes = two_stimulus_charts(app, win)
    ev = spikes.find()
    pv = ap.pad_view
    pv.pad.columns = [P.Column("n", key="spikes", over="row")]
    pv.column_edited()
    pump(app, 0.2)
    shown = list(spikes.shown_units())
    for r, row in zip(pv.tab.values["n"], pv.tab.rows):
        assert r == ((ev.trial == row.trial) & np.isin(ev.unit, shown)).sum()


def test_fitting_models():
    from newt import fitting as F
    x = np.linspace(-2, 5, 60)
    r = F.fit("poly", x, 0.5 * x ** 3 - 2 * x + 1, 3)
    assert np.allclose(r.params, [1, -2, 0, 0.5], atol=1e-8) and r.r2 == pytest.approx(1)
    assert r.equation == "y = 0.5·x^3 − 2·x + 1"
    assert F.fit("poly", x, 3 * x + 2, 1).equation == "y = 3·x + 2"
    t = np.linspace(0, 0.1, 200)
    assert F.fit("exp", t, 5 * np.exp(-t / 0.02) + 1).params == pytest.approx([5, 0.02, 1], rel=1e-6)
    v = np.linspace(-80, 20, 40)
    assert F.fit("boltzmann", v, 1 / (1 + np.exp((-30 - v) / 6))).params[2:] == pytest.approx([-30, 6], rel=1e-6)
    assert F.fit("power", x[x > 0], 2 * x[x > 0] ** 1.5).params == pytest.approx([2, 1.5])
    with pytest.raises(ValueError, match="at least 4 points"):
        F.fit("poly", [1, 2, 3], [1, 2, 3], 3)
    with pytest.raises(ValueError, match="above zero"):
        F.fit("log", x, x, 1)




# ---------------------------------------------------------------- Spike Sorting
def test_spike_sorting_shows_the_stimulus_and_leaves_it_out_of_the_channels(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap, spikes = win.analysis_page, win.analysis_page.spikes
    channels = [spikes.channel.itemText(i) for i in range(spikes.channel.count())]
    assert ap.stim_channel.currentData() == "Stim" and "Stim" not in channels and "Ch2" in channels
    assert C(spikes, "Stimulus").plot.isVisible()
    x, y = C(spikes, "Stimulus").stim_items[0].getOriginalDataset()
    y = y[0]
    assert len(y) and np.nanmax(y) == pytest.approx(1, abs=0.05)     # the 1 V pulses of trial 1
    assert len(C(spikes, "Stimulus").stim_onsets.data) == 0            # the trace is enough: no triangles on it
    ap.stim_channel.setCurrentIndex(0)                               # None: what each trial saved it sent
    assert "Stim" in [spikes.channel.itemText(i) for i in range(spikes.channel.count())]
    assert "as sent" in C(spikes, "Stimulus").plot.getPlotItem().getAxis("left").labelText


def test_ticking_units_chooses_what_the_charts_show(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    spikes = win.analysis_page.spikes
    spikes.channel.setCurrentText("Ch2")
    ev = spikes.find()
    assert ev is not None and len(ev.t) >= 4
    ev.unit = np.arange(len(ev.t)) % 2                               # two units, whatever the sorter made
    spikes._show_results()
    spikes.page.events_changed()
    assert spikes.table.rowCount() == 2
    assert R(spikes).event_hl.getData()[0] is None or not len(R(spikes).event_hl.getData()[0])   # nothing yet
    assert len(R(spikes).marks.data) == len(ev.t)                          # every chosen trial's events are marked
    assert spikes.table.item(0, 0).checkState() == QtCore.Qt.CheckState.Checked
    spikes.table.item(0, 0).setCheckState(QtCore.Qt.CheckState.Unchecked)   # leave out unit 1
    mine = ev.unit == 1
    xs = R(spikes).event_hl.getData()[0]
    assert np.isfinite(xs).sum() > 0 and mine.sum() == np.isnan(xs).sum()   # one segment per event, in any trial
    assert len(R(spikes).marks.data) == mine.sum() and len(C(spikes, "Raster").raster_dots.data) == mine.sum()   # the others are gone
    assert len(C(spikes, "AP sizes").plot.getPlotItem().listDataItems()) == 1   # just that unit on the charts
    assert set(C(spikes, "Rate")._rate_items) == {1}
    C(spikes, "Waveforms").norm_waves.setChecked(True)                                  # redrawn: the ticks stay
    assert spikes.shown_units() == {1} and spikes.table.item(0, 0).checkState() == QtCore.Qt.CheckState.Unchecked
    spikes.show_units(set())                                            # none: nothing to see
    assert len(R(spikes).marks.data) == 0 and not C(spikes, "Rate")._rate_items
    spikes.show_units({0, 1})
    assert len(R(spikes).marks.data) == len(ev.t) and None in C(spikes, "Rate")._rate_items


def test_normalize_options(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    spikes = win.analysis_page.spikes
    spikes.channel.setCurrentText("Ch2")
    ev = spikes.find()
    assert ev is not None and len(ev.t)
    C(spikes, "AP sizes").norm.setChecked(True)
    C(spikes, "Intervals").norm.setChecked(True)
    C(spikes, "Waveforms").norm_waves.setChecked(True)
    C(spikes, "Rate").norm_rate.setChecked(True)
    for pw in (C(spikes, "AP sizes").plot, C(spikes, "Intervals").plot):
        sums = [item.getData()[1].sum() for item in pw.getPlotItem().listDataItems()]
        assert max(sums) == pytest.approx(1)                         # a fraction of the unit's events (a
                                                                     # small unit may have no intervals)
    peak = int(np.argmin(np.abs(ev.wave_t_ms)))
    mean = C(spikes, "Waveforms").plot.getPlotItem().listDataItems()[1].getData()[1]
    assert abs(mean[peak]) == pytest.approx(1, abs=1e-6)             # the unit's average peak is 1
    shown = C(spikes, "Waveforms").plot.getPlotItem().listDataItems()[0].getData()[1]
    tall = ev.waves[ev.unit == 0][:, peak]
    if np.ptp(tall):                                                 # spikes keep their sizes within a unit
        sizes = shown.reshape(-1, len(ev.wave_t_ms) + 1)[:, peak]
        assert np.ptp(np.abs(sizes)) > 0
    rate = C(spikes, "Rate").plot.getPlotItem().listDataItems()[-1].getData()[1]
    assert np.nanmax(rate) == pytest.approx(1)






def trials_shown(spikes):
    return sum(item.getOriginalDataset()[1].shape[0] for item in trial_curves(R(spikes)))


def R(spikes):
    """Response showing just the sorted channel's V, as the Trials chart did (Response took
    its place)."""
    chart = C(spikes, "Response")
    want = {(spikes.channel.currentText(), 0)}
    if chart.ticked() != want:
        chart.series.blockSignals(True)
        for r in range(chart.series.rowCount()):
            name = chart.series.verticalHeaderItem(r).text()
            for c in range(chart.series.columnCount()):
                chart.series.item(r, c).setCheckState(QtCore.Qt.CheckState.Checked if (name, c) in want
                                                      else QtCore.Qt.CheckState.Unchecked)
        chart.series.blockSignals(False)
        chart.refresh()
    return chart


def trial_curves(chart):
    """The trials drawn on a chart's first plot."""
    from newt.plotzoom import OverlayCurve
    return [i for i in chart.plots()[0].getPlotItem().listDataItems() if isinstance(i, OverlayCurve)]


def means(chart):
    """The averages drawn on a chart's first plot."""
    from newt.plotzoom import OverlayCurve, TraceCurve
    return [i for i in chart.plots()[0].getPlotItem().listDataItems()
            if isinstance(i, TraceCurve) and not isinstance(i, OverlayCurve) and i.zValue() == 6]


def bands(chart):
    """The ± SD / SEM bands on a chart's first plot: each one's upper edge."""
    from newt.plotzoom import OverlayCurve, TraceCurve
    return [i for i in chart.plots()[0].getPlotItem().listDataItems()
            if isinstance(i, TraceCurve) and not isinstance(i, OverlayCurve) and i.zValue() == 4][::2]


def see_charts(ap):
    """The list of charts is never on screen (each chart opens in Single Plot). Shown here, all its
    charts at once, so every one draws: a chart draws only while it can be seen."""
    held = ap.chart_list
    if not held.isVisible():
        held.resize(1400, 900)
        held.show()


def C(spikes, kind):
    """The first chart of this kind in the chart list, made first if it isn't there yet; the list shown."""
    see_charts(spikes.page)
    chart = spikes.page.chart(kind)
    if chart is None:
        chart = spikes.page.chart_list.add(kind)
        pump(QtWidgets.QApplication.instance(), 0.05)
    return chart


# The charts the tests use together: what the built-in layouts held, before the chart list started empty.
SETS = {
    "Spike Sorting": ("Stimulus", "Response", "Raster", "Rate", "PCA map", "Waveforms", "AP sizes", "Intervals"),
    "Response": ("Response", "Stimulus-triggered rate", "Spike-triggered average", "Response against stimulus",
                 "Stimulus fit", "Stimulus cycle", "Response by cycle", "Spikes by cycle", "Spikes per phase"),
    "Waveforms": ("V against dV/dt", "V", "dV/dt"),
}


def put(ap, name):
    """Make these charts (those not made yet), as a student would; the list shown."""
    see_charts(ap)
    for kind in SETS[name]:
        if ap.chart_list.first(kind) is None:
            ap.chart_list.add(kind)
    pump(QtWidgets.QApplication.instance(), 0.05)


def _spike_sorting(app, win):
    stim_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.spikes.channel.setCurrentText("Ch2")
    put(ap, "Spike Sorting")
    return ap, ap.spikes


def test_ticks_choose_the_trials_and_highlighting_just_looks(app, win):
    ap, spikes = _spike_sorting(app, win)
    assert ap.trials_panel.isVisible() and ap.trials_panel.title.text().startswith("<b>Trials</b>")
    panel, tree = ap.trials_panel, ap.trials_panel.tree
    every = len(spikes.chosen_or_none())
    assert not panel.btn_tick_hl.isEnabled() and not panel.btn_only_hl.isEnabled()
    for item in panel.items():                                       # as a drag across two trials would
        data = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        item.setSelected(data[0] == "trial" and data[1] in (0, 2))
    pump(app, 0.3)
    assert ap.picked == [] and len(spikes.chosen_or_none()) == every    # highlighting alone analyzes nothing new
    assert ap.index() in (0, 2) and panel.btn_only_hl.isEnabled()    # but shows the trial you're on
    panel.btn_only_hl.click()
    pump(app, 0.3)
    assert ap.picked == [0, 2] and spikes.chosen_or_none() == [0, 2]
    assert tree.selectedItems()
    ap.source_changed()                                              # a refill keeps the highlight
    assert panel.selected_trials() == [0, 2]
    panel.btn_select.click()                                         # Select all: every trial again
    pump(app, 0.05)
    assert ap.picked == [] and len(spikes.chosen_or_none()) == every


def test_tick_highlighted_adds_to_the_ticked_trials(app, win):
    ap, spikes = _spike_sorting(app, win)
    ap.select_trials([0])
    assert spikes.chosen_or_none() == [0]
    ap.tick_highlighted([2], [], False)
    assert spikes.chosen_or_none() == [0, 2]                           # added, nothing unticked


def test_spikes_are_found_by_themselves_on_the_ticked_trials(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.clear()
    spikes._paused = False
    ap.select_trials([0])
    pump(app, 0.6)                                                   # no Find pressed
    assert spikes.events is not None and set(spikes.events.trial.tolist()) <= {0}
    found = dict(spikes._memo)
    ap.tick_highlighted([1], [], False)
    pump(app, 0.6)
    assert spikes.events is not None and set(spikes.events.trial.tolist()) <= {0, 1}
    assert all(k in spikes._memo for k in found)                        # trial 0 wasn't searched again
    spikes.clear()
    ap.tick_highlighted([2], [], False)
    pump(app, 0.6)
    assert spikes.events is None                                        # Clear stops it until Find again


def test_spikes_are_found_when_a_session_opens(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.clear()
    spikes._paused = False                                              # as when NEWT starts
    spikes._done = set()
    ap.refresh()                                                     # the trials read, as on opening
    pump(app, 0.6)
    assert spikes.events is not None                                    # nothing ticked or pressed


def test_units_keep_their_numbers_when_more_trials_are_sorted():
    rng = np.random.default_rng(1)
    big, small = np.sin(np.linspace(0, 3, 20)) * 5, np.sin(np.linspace(0, 3, 20))
    def events(order):
        waves = np.vstack([w + rng.normal(0, 0.05, (10, 20)) for w in order])
        unit = np.repeat(np.arange(len(order)), 10)
        return A.Events(np.zeros(len(unit), int), np.zeros(len(unit)), unit, np.zeros(len(unit)), waves,
                        np.arange(20), 1.0, 1.0, [])
    before, after = events([big, small]), events([small, big])     # sorted again, numbered the other way
    assert list(np.unique(A.match_units(before, after)[after.unit == 0])) == [1]
    assert list(np.unique(A.match_units(before, after)[after.unit == 1])) == [0]


def test_the_raster_has_a_row_for_each_chosen_trial(app, win):
    ap, spikes = _spike_sorting(app, win)
    ap.select_trials([0, 2])
    ev = spikes.find()
    vb = C(spikes, "Raster").plot.getPlotItem().vb
    assert vb.viewRange()[1] == pytest.approx([0.5, 2.5])
    assert set(C(spikes, "Raster").raster_dots.data["y"]) <= {1, 2} and C(spikes, "Raster").raster_dots.opts["size"] == 4
    assert np.array_equal(C(spikes, "Raster").raster_dots.data["y"], np.where(ev.trial == 0, 1, 2))
    assert not C(spikes, "Raster").plot.getPlotItem().getAxis("left").style["showValues"]   # no trial numbers
    ap.current.setValue(2)                                           # not chosen: no highlighted row
    assert not C(spikes, "Raster").cur_band.isVisible()
    ap.current.setValue(3)
    assert C(spikes, "Raster").cur_band.isVisible() and C(spikes, "Raster").cur_band.getRegion() == pytest.approx((1.5, 2.5))


def test_the_central_plots_share_one_time_axis_that_stops_at_the_data(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.find()
    pump(app, 0.05)
    plots = [R(spikes).plots()[0], C(spikes, "Stimulus").plot, C(spikes, "Raster").plot, C(spikes, "Rate").plot]
    x = lambda pw: pw.getPlotItem().vb.viewRange()[0]
    end = R(spikes)._end
    for pw in plots:
        assert x(pw) == pytest.approx([0, end], abs=1e-6)
    C(spikes, "Rate").plot.getPlotItem().vb.zoom_time(0.5, end / 2)           # zoom one: they all follow
    pump(app, 0.05)
    assert x(R(spikes).plots()[0])[1] - x(R(spikes).plots()[0])[0] == pytest.approx(end / 2, rel=0.01)
    for pw in plots:
        assert x(pw) == pytest.approx(x(R(spikes).plots()[0]))
    C(spikes, "Raster").plot.getPlotItem().vb.zoom_time(100, end / 2)              # out: never past the data
    pump(app, 0.05)
    for pw in plots:
        assert x(pw) == pytest.approx([0, end], abs=1e-6)


def test_spikes_per_second_during_a_trial():
    ev = A.Events(trial=np.array([0, 0, 1, 1]), t=np.array([0.1, 0.2, 0.1, 1.2]), unit=np.zeros(4, int),
                  amplitude=np.ones(4), waves=np.empty((4, 0)), wave_t_ms=np.empty(0), level=1.0, duration_s=3.0)
    edges, rates = A.trial_rate(ev, {0: 1.5, 1: 1.5}, 1.0)
    assert edges.tolist() == [0, 1, 1.5]                             # the last bin stops at the data
    assert rates[None].tolist() == [[2.0, 0.0], [1.0, 2.0]]          # each trial's
    assert A.mean_spread(rates[None])[0].tolist() == [1.5, 1.0]      # the mean of the 2 trials
    edges, rates = A.trial_rate(ev, {0: 1.0, 1: 1.5}, 1.0)           # trial 0 stops after 1 s
    assert np.isnan(rates[None][0, 1]) and A.mean_spread(rates[None])[0].tolist() == [1.5, 2.0]   # not pulled down


def test_the_trials_list_picks_the_trial(app, win):
    ap, spikes = _spike_sorting(app, win)
    assert ap.trials_panel.isVisible() and not ap.trial_bar.isVisible()   # no trial bar: the Trials list picks it
    ap._trial_clicked(("trial", 1))                                  # a trial clicked in the Trials list
    assert ap.index() == 1
    ap.step(-1)                                                      # ← and → step from it
    assert ap.index() == 0
    ap.step(1)
    assert ap.index() == 1
    ap.select_trials([2, 3])                                         # and it stays among the chosen ones
    assert ap.index() == 2


def test_rate_bins_are_in_the_rate_charts_settings(app, win):
    ap, spikes = _spike_sorting(app, win)
    chart = C(spikes, "Rate")
    ap.single_plot.focus(chart)                                      # its settings: beside it, in Single Plot
    ap.show_sub("singleplot")
    pump(app, 0.05)
    assert chart.rate_bin.isVisible() and ap.chart_list.options.currentWidget() is chart.options_panel
    spikes.find()
    n = len(chart.plot.getPlotItem().listDataItems()[0].getData()[0])
    chart.rate_bin.setValue(0.05)
    assert len(chart.plot.getPlotItem().listDataItems()[0].getData()[0]) > n


def test_a_group_shows_its_average_and_trials_their_own_traces(app, win):
    ap, spikes = _spike_sorting(app, win)
    name = ap.shown[0][0]
    ap.select_groups([name])
    assert len(means(R(spikes))) == 1 and not trial_curves(R(spikes))
    assert means(R(spikes))[0].opts["pen"].color() == QtGui.QColor(ap.group_color(0))
    ap.select_trials([0, 1])
    assert not means(R(spikes)) and trials_shown(spikes) == 2
    alpha = trial_curves(R(spikes))[0].opts["pen"].color().alpha()
    ap.select_trials([0])
    assert trial_curves(R(spikes))[0].opts["pen"].color().alpha() == 255 > alpha   # one on its own is solid


def test_group_colors_are_editable_and_saved_with_the_session(app, win):
    ap, spikes = _spike_sorting(app, win)
    name = ap.shown[0][0]
    ap.set_group_color(name, "#123456")
    ap.select_groups([name])
    assert means(R(spikes))[0].opts["pen"].color() == QtGui.QColor("#123456")
    assert groupsfile.load(ap._folder())["colors"] == {name: "#123456"}
    ap.set_group_color(name, None)
    assert ap.group_color(0) != "#123456"


def test_color_maps_run_across_groups_and_trials(app, win):
    ap, spikes = _spike_sorting(app, win)
    ap.group_map.setCurrentText("Viridis")
    assert ap.group_color(0) == cm.sample("Viridis", 0).name()
    assert groupsfile.load(ap._folder())["page_map"] == "Viridis"
    ap.select_trials([0, 1, 2])
    chart = R(spikes)                                                   # a whole group ticked: its average, until
    chart.view_pick.setCurrentIndex(chart.view_pick.findData("trials"))   # the chart's Show is All trials
    ap.trial_map.setCurrentText("Opacity")
    alphas = sorted(item.opts["pen"].color().alpha() for item in trial_curves(R(spikes)))
    assert len(alphas) == 3 and alphas[0] < alphas[-1] == 255
    ap.trial_map.setCurrentText("Plasma")
    assert len({item.opts["pen"].color().name() for item in trial_curves(R(spikes))}) == 3


def test_the_stimulus_chart_shows_every_chosen_trial(app, win):
    ap, spikes = _spike_sorting(app, win)
    assert sum(s.getOriginalDataset()[1].shape[0] for s in C(spikes, "Stimulus").stim_items) == len(ap.trials)
    ap.select_trials([0, 1])
    assert sum(s.getOriginalDataset()[1].shape[0] for s in C(spikes, "Stimulus").stim_items) == 2


def test_the_stimulus_is_the_color_of_its_response(app, win):
    ap, spikes = _spike_sorting(app, win)
    name = ap.shown[0][0]
    ap.select_groups([name])
    assert C(spikes, "Stimulus").stim_items[0].opts["pen"].color() == means(R(spikes))[0].opts["pen"].color()
    ap.trial_map.setCurrentText("Plasma")
    ap.select_trials([0, 1])
    trials = {item.opts["pen"].color().name() for item in trial_curves(R(spikes))}
    assert {item.opts["pen"].color().name() for item in C(spikes, "Stimulus").stim_items} == trials and len(trials) == 2


def test_clear_stops_searching_until_find(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.btn_find.click()
    assert spikes.events is not None
    spikes.btn_clear.click()
    assert spikes.events is None and spikes.table.rowCount() == 0
    spikes.dead.setValue(2.0)
    pump(app, 0.5)
    assert spikes.events is None                                        # paused
    spikes.btn_find.click()
    assert spikes.events is not None
    spikes.dead.setValue(3.0)
    pump(app, 0.5)
    assert spikes.events is not None                                    # and back on


def test_raster_points_keep_their_size_and_it_can_be_set(app, win):
    ap, spikes = _spike_sorting(app, win)
    ev = spikes.find()
    ev.unit = np.arange(len(ev.t)) % 2
    spikes._show_results()
    spikes.page.events_changed()
    R(spikes).mark_size.setValue(4)
    assert R(spikes).marks.opts["size"] == 4
    R(spikes).mark_size.setValue(9)
    C(spikes, "Raster").point_size.setValue(5)
    assert C(spikes, "Raster").raster_dots.opts["size"] == 5
    spikes.find()
    spikes.show_units({0})
    assert C(spikes, "Raster").raster_dots.opts["size"] == 5
    R(spikes).mark_size.setValue(4)
    assert R(spikes).marks.opts["size"] == 4
    R(spikes).mark_size.setValue(9)
    spikes.show_units(spikes.shown_units() | set(range(spikes.events.n_units)))


def test_the_threshold_says_what_it_is(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.find()
    assert "threshold" in R(spikes).thr_label.toPlainText()


def test_the_threshold_can_be_hidden_without_changing_the_search(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.btn_clear.click()
    ap.chart_list.close_chart(R(spikes))
    assert not R(spikes).show_thr.isChecked() and not R(spikes).show_dots.isChecked()   # off until spikes are found
    found = len(spikes.find().t)
    assert R(spikes).show_thr.isChecked() and R(spikes).show_dots.isChecked() and R(spikes).thr_line.isVisible()
    R(spikes).show_thr.setChecked(False)
    assert not R(spikes).thr_line.isVisible()
    assert len(spikes.find().t) == found
    assert not R(spikes).thr_line.isVisible()                              # a new search leaves it hidden
    R(spikes).show_thr.setChecked(True)
    assert R(spikes).thr_line.isVisible()


def test_the_raster_shows_as_many_rows_as_trials_are_chosen(app, win):
    ap, spikes = _spike_sorting(app, win)
    vb = C(spikes, "Raster").plot.getPlotItem().vb
    for pick in ([0], [0, 1], [0, 1, 2], [1], [0, 2]):
        ap.select_trials(pick)
        pump(app, 0.05)
        assert vb.viewRange()[1] == [0.5, len(pick) + 0.5]


def test_pca_map_shows_every_unit_even_while_one_is_highlighted(app, win):
    ap, spikes = _spike_sorting(app, win)
    ev = spikes.find()
    ev.unit = np.arange(len(ev.t)) % 2
    spikes._show_results()
    spikes.page.events_changed()
    p = C(spikes, "PCA map").plot.getPlotItem()
    assert len(p.listDataItems()) == 2 and "PC1" in p.getAxis("bottom").labelText
    spikes.show_units({0})
    assert all(item.isVisible() for item in p.listDataItems())
    spikes.show_units({0, 1})


def test_charts_open_close_and_come_back_from_a_file(app, win, tmp_path):
    from newt.gui import MainWindow
    ap, spikes = _spike_sorting(app, win)
    chart_list = ap.chart_list
    chart_list.close_chart(C(spikes, "Intervals"))
    pump(app, 0.1)
    assert ap.chart("Intervals") is None and C(spikes, "AP sizes").plot.isVisible()
    chart_list.add("Intervals")
    pump(app, 0.1)
    assert C(spikes, "Intervals").plot.isVisible()
    chart_list.clear_all()
    pump(app, 0.1)
    assert not chart_list.charts()
    chart_list.add("Raster")
    w2 = MainWindow(make_cfg(tmp_path), settings=win.settings)        # open it again: no charts, not
    w2._ask_unsaved = lambda: "discard"                               # the ones left open last time
    c2 = w2.analysis_page.chart_list
    assert not c2.charts()
    c2.restore_app_state(chart_list.app_state())                         # a .newt file brings its own back
    assert [c.kind for c in c2.charts()] == ["Raster"]
    w2.close()
    chart_list.clear_all()                                               # Clear charts: none again
    pump(app, 0.1)
    assert not chart_list.charts()


def test_a_chart_you_open_stays_and_says_why_it_is_empty(app, win):
    ap, spikes = _spike_sorting(app, win)
    ap.stim_channel.setCurrentIndex(0)                               # no stimulus channel
    for c in ap.chart_list.charts():
        if c.kind == "Stimulus":
            ap.chart_list.close_chart(c)
    ap.groups_changed()
    pump(app, 0.1)
    if not ap.how():
        chart = ap.chart_list.add("Stimulus")
        pump(app, 0.2)
        assert chart.isVisible() and chart.plot.width() > 50
    again = ap.chart_list.add("Raster")                                # a second one of a kind
    pump(app, 0.05)
    assert again.isVisible()
    fit = ap.chart_list.add("Stimulus fit")
    pump(app, 0.2)
    assert fit.isVisible()


def test_any_chart_can_be_open_twice_with_its_own_settings(app, win):
    ap, spikes = _spike_sorting(app, win)
    chart_list = ap.chart_list
    ev = spikes.find()
    ev.unit = np.arange(len(ev.t)) % 2
    spikes._show_results()
    ap.events_changed()
    first = C(spikes, "Raster")
    first.point_size.setValue(4)
    second = chart_list.add("Raster")                                    # a second one of the kind
    pump(app, 0.2)
    assert second.name == "Raster 2" and second.isVisible()
    second.point_size.setValue(7)
    assert first.point_size.value() == 4
    assert first.raster_dots.opts["size"] == 4 and second.raster_dots.opts["size"] == 7
    second.units_own.setChecked(True)                                # its own units
    second.show_unit(0, False)
    assert len(second.raster_dots.data) == (ev.unit == 1).sum() and len(first.raster_dots.data) == len(ev.t)
    spikes.show_units({0})                                              # the others follow the ticks; it doesn't
    assert len(first.raster_dots.data) == (ev.unit == 0).sum()
    assert len(second.raster_dots.data) == (ev.unit == 1).sum()
    assert "Unit 2" in second.tag()
    for kind in KINDS:                                               # every kind can be opened again
        chart = chart_list.add(kind)
        pump(app, 0.02)
        assert chart_list.add(kind).kind == KINDS[kind].kind == chart.kind   # ("Bars", an old name, opens as Groups)
    assert ap.chart_list.first("Raster") is first


def test_a_pinned_chart_keeps_its_trials(app, win):
    ap, spikes = _spike_sorting(app, win)
    ap.select_trials([0])
    raster = C(spikes, "Raster")
    raster.set_pinned(True)
    assert raster.pin["stems"] == [ap._paths[0].stem] and "1 trial" in raster.tag()
    ap.select_trials([1, 2])
    pump(app, 0.1)
    assert raster.trials() == [0] and R(spikes).trials() == [1, 2]
    ev = spikes.find()
    assert set(ev.trial.tolist()) <= {0, 1, 2} and 0 in ev.trial.tolist()   # its trials are searched too
    assert len(raster.raster_dots.data) == (ev.trial == 0).sum()
    assert len(R(spikes).marks.data) == (ev.trial != 0).sum()
    raster.set_pinned(False)
    assert raster.trials() == [1, 2]


def test_the_left_panel_takes_only_the_room_it_shows(app, win):
    ap, spikes = _spike_sorting(app, win)
    win.show()
    for key in ("spikes", "trials", "groups", "channels"):
        ap.open_panel(key)
        pump(app, 0.05)
        shown = ap.panels[key]
        assert ap.panel() == key
        assert ap.drawer.width() <= shown.width() + 2                  # no blank strip over the board
        assert ap.chart_list.geometry().left() <= ap.drawer.geometry().right() + 2
    ap.open_panel("")
    assert ap.panel() == "" and not ap.drawer.isVisible()


def test_the_quick_charts_menu_offers_only_the_basics(app, win):
    """Single Plot's Quick charts ▾: the basic charts (canvas.TOP), then a submenu of the two spike
    sorting checks (canvas.GROUPS). The analyses (Raster, Rate, the cycle charts…) aren't handed
    out: a student builds them in the DataPad. Their charts are still known, for saved sessions."""
    from newt.chartlist import GROUPS, TOP
    ap, spikes = _spike_sorting(app, win)
    menu = QtWidgets.QMenu()
    ap.single_plot._fill_quick(menu)
    heads = [a.text() for a in menu.actions() if a.menu() is not None]
    assert heads == list(GROUPS) == ["Check the spike sorting"]
    assert [a.text() for a in menu.actions() if a.menu() is None] == list(TOP)

    def leaves(m):
        return [x for a in m.actions() for x in (leaves(a.menu()) if a.menu() is not None else [a])]
    items = {a.text(): a for a in leaves(menu)}
    assert set(items) == {"Response", "Stimulus", "Scatter", "Groups", "Histogram", "Waveforms", "PCA map"}
    assert set(items) < set(KINDS) and {"Raster", "Rate", "Intervals", "Spikes per phase"} <= set(KINDS)
    check = next(a.menu() for a in menu.actions() if a.text() == "Check the spike sorting")
    assert [a.text() for a in check.actions()] == ["Waveforms", "PCA map"]
    assert items["Histogram"].toolTip() == KINDS["Histogram"].tip
    n = len(ap.chart_list.charts())
    items["Histogram"].trigger()                                     # a new one, opened here to change
    assert len(ap.chart_list.charts()) == n + 1 and ap.single_plot.focus_chart.kind == "Histogram"


def test_old_traces_and_trials_charts_open_as_response(app, win):
    import json
    ap, spikes = _spike_sorting(app, win)
    spikes.btn_clear.click()                                            # no spikes yet
    old = {"charts": [{"id": "Traces 1", "kind": "Traces", "name": "Traces", "ticked": [["Ch1", 0], ["Stim", 0]],
                       "place": [0, 0, 400, 280]},
                      {"id": "Trials 2", "kind": "Trials", "name": "Trials", "fields": {"channel": "", "dots": 5},
                       "place": [0, 300, 400, 280]}]}
    ap.chart_list.restore_app_state({"layout": "Old", "layouts": {"Old": old}, "own": ["Old"], "lock": False})   # a file's
    pump(app, 0.2)
    traces, trials = ap.chart_list.charts()
    assert traces.kind == trials.kind == "Response" and (traces.name, trials.name) == ("Response", "Response 2")
    assert traces.ticked() == {("Ch1", 0)}                           # the stimulus is left out
    assert not traces.show_thr.isChecked()
    assert trials.ticked() == {("Ch2", 0)} and trials.show_thr.isChecked() and trials.show_dots.isChecked()
    assert trials.mark_size.value() == 5
    spikes.find()
    assert trials.show_thr.isChecked() and traces.show_thr.isChecked()   # spikes found: on by themselves
    trials.show_dots.setChecked(False)
    spikes.find()
    assert not trials.show_dots.isChecked() and not len(trials.marks.data)   # after that, as you set it


def test_a_chart_can_show_its_own_groups(app, win):
    ap, spikes = two_stimulus_charts(app, win)
    first, second = ap.shown[0][0], ap.shown[1][0]
    trials = R(spikes)
    assert trials.pin is None and set(trials.trials()) == set(ap.shown[0][1]) | set(ap.shown[1][1])   # the page's
    trials.set_own_groups([second])
    pump(app, 0.1)
    assert trials.pin["pages"] == [second] and second in trials.tag()
    assert set(trials.trials()) == set(ap.shown[1][1])
    ap.set_hidden(("group", second), True)                            # hidden on the page: still its own
    assert set(trials.trials()) == set(ap.shown[1][1]) and not set(C(spikes, "Raster").trials()) & set(ap.shown[1][1])
    trials.set_own_groups(None)                                      # the page's again
    assert trials.pin is None and not set(trials.trials()) & set(ap.shown[1][1])


def test_the_repeats_show_with_whichever_phase_chart_is_open(app, win):
    ap, spikes = _spike_sorting(app, win)
    put(ap, "Response")
    pump(app, 0.1)
    one, other = ap.chart("Spikes per phase"), ap.chart("Stimulus cycle")
    ap.single_plot.focus(one)                                        # opened in Single Plot: the repeats a card of Data
    pump(app, 0.05)
    assert ap.repeats.cycle_len.isVisible() and ap.single_plot.data_page.isAncestorOf(ap.repeats)
    ap.single_plot.focus(other)
    pump(app, 0.05)
    assert ap.repeats.cycle_len.isVisible() and ap.single_plot.data_page.isAncestorOf(ap.repeats)
    ap.single_plot._close_chart()                                    # the × at its corner: they outlive it
    pump(app, 0.05)
    assert other not in ap.chart_list.charts()
    ap.repeats.cycle_len.setValue(50)
    assert ap.repeats.setting()[0] == pytest.approx(0.05)


def test_charts_against_time_zoom_together_unless_told_not_to(app, win):
    ap, spikes = _spike_sorting(app, win)
    raster, rate = C(spikes, "Raster"), C(spikes, "Rate")
    raster.plot.getPlotItem().setXRange(0.1, 0.2, padding=0)
    pump(app, 0.05)
    assert rate.plot.getPlotItem().viewRange()[0] == pytest.approx([0.1, 0.2], abs=0.01)
    rate.link_box.setChecked(False)
    raster.plot.getPlotItem().setXRange(0.3, 0.4, padding=0)
    pump(app, 0.05)
    assert rate.plot.getPlotItem().viewRange()[0] == pytest.approx([0.1, 0.2], abs=0.01)


def test_opening_a_chart_shows_its_settings(app, win):
    ap, spikes = _spike_sorting(app, win)
    chart_list, sp = ap.chart_list, ap.single_plot
    chart = C(spikes, "Rate")
    sp.focus(chart)                                                  # as Active charts ▾ does
    pump(app, 0.05)
    assert sp.focus_chart is chart and win.tabs.is_visible("singleplot")
    assert chart_list.active is chart and chart_list.options.currentWidget() is chart.options_panel
    assert sp.right.tabText(sp.right.currentIndex()) == "Data"
    sp.leave_focus()
    assert sp.focus_chart is None and chart.parent() is chart_list       # back in the list


def test_a_charts_look_line_thickness_grid_and_axis_ranges(app, win):
    ap, spikes = _spike_sorting(app, win)
    win.show()
    chart = C(spikes, "Rate")
    sp = ap.single_plot
    sp.focus(chart)                                                  # its look is Single Plot's Figure tab:
    pump(app, 0.1)
    pi = chart.plot.getPlotItem()
    assert chart.look["thick"] == 1.0 and pi.ctrl.xGridCheck.isChecked()
    sp.lw.setValue(2 * sp.lw.value())                                # Line width: twice as thick
    pump(app, 0.05)
    assert chart.look["thick"] == 2.0
    sp.grid.setCurrentIndex(sp.grid.findData("none"))
    pump(app, 0.05)
    assert not pi.ctrl.xGridCheck.isChecked()
    sp.y0.setText("0")
    sp.y1.setText("123")
    sp.y1.editingFinished.emit()
    pump(app, 0.05)
    assert chart.look["y"] == [0.0, 123.0]
    assert pi.vb.viewRange()[1][1] == pytest.approx(123.0)
    chart.redraw()
    assert pi.vb.viewRange()[1][1] == pytest.approx(123.0)           # stays when drawn again
    state = chart.state()
    assert state["look"]["thick"] == 2.0 and state["look"]["grid"] is False
    sp.y0.setText("")                                                # blank: the data's range again
    sp.y1.setText("")
    sp.y1.editingFinished.emit()
    pump(app, 0.05)
    assert chart.look["y"] == [None, None]


def test_the_left_strip_folds_out_one_panel_at_a_time(app, win):
    ap, spikes = _spike_sorting(app, win)
    assert ap.panel() == "trials" and ap.trials_panel.tree.isVisible() and not spikes.isVisible()
    ap.rail.buttons["spikes"].click()
    pump(app, 0.05)
    assert ap.panel() == "spikes" and spikes.btn_find.isVisible() and not ap.trials_panel.tree.isVisible()
    ap.rail.buttons["channels"].click()
    pump(app, 0.05)
    assert ap.stim_channel.isVisible() and not spikes.isVisible()
    ap.rail.buttons["channels"].click()                              # again: folded away
    pump(app, 0.05)
    assert ap.panel() == "" and not ap.stim_channel.isVisible()
    ap.open_panel("groups")
    assert ap.spread_box.isVisibleTo(ap)
    assert ap.single_plot.isAncestorOf(ap.group_colors) and not ap.panels["groups"].isAncestorOf(ap.group_colors)


def two_stimulus_charts(app, win):
    """Two stimuli, so two groups, with the spike-sorting charts made."""
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.spikes.channel.setCurrentText("Ch2")
    put(ap, "Spike Sorting")
    assert len(ap.shown) >= 2
    return ap, ap.spikes


def _sine_session(app, win, n=2):
    """As stim_session, with a 20 Hz sine on the Stim channel and Ch2 following it."""
    from newt.stim import Stimulus
    stim_session(app, win, n=0)
    win.set_stimulus(Stimulus(shape="sine", amplitude_v=1, freq_hz=20, duration_ms=800))
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.set_repeat(True)
    for _ in range(n):
        win.btn_rec.setChecked(True)
        pump(app, 1.0)
        win.btn_rec.setChecked(False)
    win.set_repeat(False)
    win.btn_run.setChecked(False)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.spikes.channel.setCurrentText("Ch2")
    put(ap, "Response")
    pump(app, 0.2)
    return ap, ap


def test_comparison_overlays_cycles_by_phase(app, win):
    ap, cmp = _sine_session(app, win)
    assert ap.repeats.channel() == "Stim" and ap.chart("Response by cycle").cycle_resp.currentText() != "Stim"
    stim = ap.chart("Stimulus cycle").plot.getPlotItem().listDataItems()[0].getData()
    assert stim[1].argmax() == pytest.approx(90, abs=15)             # a sine, from its rise
    assert ap.chart("Response by cycle").plot.getPlotItem().listDataItems()
    assert ap.chart("Response against stimulus").plot.getPlotItem().listDataItems()
    n = len(ap.chart("Response by cycle").plot.getPlotItem().items)
    ap.chart("Response by cycle").cycle_each.setChecked(False)
    assert len(ap.chart("Response by cycle").plot.getPlotItem().items) < n
    ap.repeats.cycle_skip.setValue(5)
    assert ap.chart("Stimulus cycle").plot.getPlotItem().listDataItems()
    assert not ap.chart("Spikes per phase").plot.getPlotItem().listDataItems()   # no spikes found yet
    ap.spikes.find()
    pump(app, 0.1)
    assert ap.chart("Spikes per phase").plot.getPlotItem().listDataItems()


def test_cycle_charts_have_check_boxes_and_say_when_there_are_none(app, win):
    ap, spikes = _spike_sorting(app, win)
    put(ap, "Response")
    pump(app, 0.1)
    ap.stim_channel.setCurrentIndex(ap.stim_channel.findData("Ch1"))
    assert not ap.chart("Stimulus cycle").plot.getPlotItem().listDataItems()
    assert "None" in ap.repeats.message.text()


def test_waveforms_plot_v_against_dv_dt(app, win):
    ap, spikes = _spike_sorting(app, win)
    ev = spikes.find()
    put(ap, "Waveforms")
    pump(app, 0.1)
    view = ap.chart("V against dV/dt")
    v, d = view.plot.getPlotItem().listDataItems()[-1].getData()
    assert v == pytest.approx(ev.waves[ev.unit == ev.n_units - 1].mean(0))
    assert np.abs(d).max() > 0
    view.each.setChecked(False)
    assert len(view.plot.getPlotItem().listDataItems()) == ev.n_units
    if ev.n_units > 1:
        spikes.show_units({0})                                          # the units ticked
        assert len(view.plot.getPlotItem().listDataItems()) == 1
        spikes.show_units(set(range(ev.n_units)))
    spikes.clear()
    assert not view.plot.getPlotItem().listDataItems()


def test_scale_bars_replace_the_axes_and_follow_the_zoom(app, win):
    ap, spikes = _spike_sorting(app, win)
    win.resize(1600, 1000)
    pump(app, 0.1)
    p = R(spikes).plots()[0].getPlotItem()
    raster = C(spikes, "Raster").plot.getPlotItem()
    assert p.getAxis("left").isVisible() and getattr(p, "_scale_bar", None) is None
    R(spikes).bars.setChecked(True)                                     # each chart's own Scale bars box
    pump(app, 0.05)
    bar = p._scale_bar
    assert not p.getAxis("left").isVisible() and raster.getAxis("left").isVisible()   # just this chart's
    for kind in ("Raster", "Stimulus"):
        C(spikes, kind).bars.setChecked(True)
    pump(app, 0.05)
    assert not raster.getAxis("left").isVisible()
    assert bar.x_text.endswith("s") and bar.y_text.endswith("V")
    assert C(spikes, "Stimulus").plot.getPlotItem()._scale_bar.x_text == ""       # it shares the time below
    data = p.vb.sceneBoundingRect()
    line = bar.mapRectToScene(QtCore.QRectF(-1, -bar.py, bar.px + 1, bar.py + 1))
    assert line.left() < data.left() and line.bottom() > data.bottom()   # outside the plotting area
    first = bar.x_text
    p.setXRange(0, 0.01, padding=0)
    pump(app, 0.05)
    assert bar.x_text != first
    class Drag:
        def button(self): return QtCore.Qt.MouseButton.LeftButton
        def accept(self): pass
        def pos(self): return QtCore.QPointF(-30, -20)
        def lastPos(self): return QtCore.QPointF(0, 0)
    at = bar.pos()
    bar.mouseDragEvent(Drag())
    assert bar.pos().x() == pytest.approx(at.x() - 30)
    gap = bar.gap
    R(spikes).redraw()                                              # redrawing keeps it there
    p = R(spikes).plots()[0].getPlotItem()                              # (Response draws its plots anew)
    assert p._scale_bar.gap == gap
    resp = R(spikes)
    resp.bars.setChecked(False)
    assert p.getAxis("left").isVisible() and p._scale_bar is None
    assert resp.state()["fields"]["bars"] is False                   # kept with the chart, in its layout
    resp.series.item(0, 0).setCheckState(QtCore.Qt.CheckState.Checked)   # Ch1 too: two rows
    pump(app, 0.1)
    resp.bars.setChecked(True)
    x_text = lambda: [pw.getPlotItem()._scale_bar.x_text for pw in resp._plots]
    assert len(resp._plots) == 2
    assert not x_text()[0] and x_text()[1].endswith("s")             # the time only on the last row
    resp.bar_time.setCurrentIndex(resp.bar_time.findData("each"))    # Time bar: On every plot
    assert all(t.endswith("s") for t in x_text())
    resp.bars.setChecked(False)


def test_a_trace_drawn_small_regroups_when_its_plot_grows(app, win):
    from newt.plotzoom import OverlayCurve, plot_widget
    pw = plot_widget()
    pw.resize(80, 200)
    pw.show()
    item = OverlayCurve()
    item.mode = "peak"
    pw.getPlotItem().addItem(item)
    pump(app, 0.05)
    item.set_traces(np.sin(np.arange(20000) / 20000 * 40 * np.pi)[None, :], 20000)
    pw.getPlotItem().setXRange(0, 1, padding=0)
    pump(app, 0.1)
    coarse = len(item.xData)
    pw.resize(1200, 200)
    pump(app, 0.2)
    assert len(item.xData) > coarse * 4


def test_response_traces_follow_spike_sortings_rules(app, win):
    ap, spikes = _spike_sorting(app, win)
    put(ap, "Response")
    pump(app, 0.1)
    from newt.plotzoom import OverlayCurve, TraceCurve
    name = ap.shown[0][0]
    ap.select_groups([name])
    items = ap.chart("Response")._plots[0].getPlotItem().listDataItems()
    assert len(items) == 1 and isinstance(items[0], TraceCurve) and not isinstance(items[0], OverlayCurve)
    assert items[0].opts["pen"].color() == QtGui.QColor(ap.group_color(0))
    ap.select_trials([0, 1])
    ap.trial_map.setCurrentText("Plasma")
    items = ap.chart("Response")._plots[0].getPlotItem().listDataItems()
    assert sum(i.getOriginalDataset()[1].shape[0] for i in items if isinstance(i, OverlayCurve)) == 2
    assert len({i.opts["pen"].color().name() for i in items}) == 2
    ap.spread_box.setCurrentIndex(1)
    ap.select_groups([name])
    assert any(isinstance(i, __import__("pyqtgraph").FillBetweenItem) for i in ap.chart("Response")._plots[0].getPlotItem().items)
    ap.spread_box.setCurrentIndex(0)


def test_response_uses_the_units_ticked_on_spike_sorting(app, win):
    ap, cmp = _sine_session(app, win)
    spikes = ap.spikes
    ev = spikes.find()
    ev.unit = np.arange(len(ev.t)) % 2
    spikes._show_results()
    spikes.page.events_changed()
    put(ap, "Response")
    pump(app, 0.1)
    assert sum(len(v) for v in ap.chart("Spike-triggered average")._times().values()) == len(ev.t)
    spikes.color_of(0)
    dots = [i for i in ap.chart("Spikes by cycle").plot.getPlotItem().items if isinstance(i, __import__("pyqtgraph").ScatterPlotItem)]
    assert {d.opts["brush"].color().name() for d in dots} == {spikes.color_of(0).lower(), spikes.color_of(1).lower()}
    spikes.show_units({1})
    assert sum(len(v) for v in ap.chart("Spike-triggered average")._times().values()) == int((ev.unit == 1).sum())
    dots = [i for i in ap.chart("Spikes by cycle").plot.getPlotItem().items if isinstance(i, __import__("pyqtgraph").ScatterPlotItem)]
    assert {d.opts["brush"].color().name() for d in dots} == {spikes.color_of(1).lower()}


def test_gain_corrects_every_analysis_and_not_the_recording(app, win):
    ap, spikes = _spike_sorting(app, win)
    before = ap.trace(0, "Ch2").copy()
    stored = ap.trials[0]["data"][ap.trials[0]["channel_names"].index("Ch2")].copy()
    amplitude = np.abs(spikes.find().amplitude).mean()
    ap.gain_channel.setCurrentText("Ch2")
    ap.gain.setValue(2)
    pump(app, 0.3)
    assert ap.trace(0, "Ch2") == pytest.approx(before / 2)
    assert np.abs(spikes.find().amplitude).mean() == pytest.approx(amplitude / 2, rel=0.02)
    assert ap.trials[0]["data"][ap.trials[0]["channel_names"].index("Ch2")] == pytest.approx(stored)
    saved = groupsfile.load(ap._folder())
    assert saved["gains"] == {"Ch2": 2}
    ap.gain_channel.setCurrentText("Stim")
    assert ap.gain.value() == 1                                      # each channel has its own
    ap.gain_channel.setCurrentText("Ch2")
    assert ap.gain.value() == 2
    ap.gain.setValue(1)
    assert ap.trace(0, "Ch2") == pytest.approx(before) and groupsfile.load(ap._folder())["gains"] == {}


def test_a_stimulus_fit_is_read_everywhere_and_shown_against_the_recording(app, win):
    ap, cmp = _sine_session(app, win)
    y = ap.trace(0, "Stim").copy()
    ap.fit_box.setCurrentText("Sine")
    pump(app, 0.2)
    assert np.abs(ap.trace(0, "Stim") - y).max() > 0 and ap.recorded(0, "Stim") == pytest.approx(y)
    assert ap.chart("Stimulus fit").isVisible() and "RMS" in ap.chart("Stimulus fit").resid_plot.getPlotItem().titleLabel.text
    assert groupsfile.load(ap._folder())["stim_fit"] == "Sine"
    ap.fit_box.setCurrentText("Off")
    pump(app, 0.1)
    assert ap.trace(0, "Stim") == pytest.approx(y)
    assert ap.chart("Stimulus fit").isVisible()                      # you put it there: it stays


def test_repeats_can_be_typed_or_marked_and_a_one_off_says_so(app, win):
    ap, cmp = _sine_session(app, win)
    assert ap.repeats.found(0).method in ("known", "shape")         # depends where the trial cut the stimulus
    ap.repeats.cycle_len.setValue(50)                                       # 20 Hz
    assert ap.repeats.found(0).method == "hand"
    ap.repeats.cycle_len.setValue(0)
    ap.repeats.btn_mark.setChecked(True)
    vb = ap.chart("Response")._plots[0].getPlotItem().vb
    assert vb.on_drag_select is not None
    vb.on_drag_select(0.1, 0.15, True)
    assert not ap.repeats.btn_mark.isChecked() and ap.repeats.cycle_len.value() == pytest.approx(50)
    assert ap.repeats._cycle_start == pytest.approx(0.1) and vb.on_drag_select is None or ap.chart("Response")._plots
    ap.repeats.cycle_len.setValue(0)
    assert ap.repeats._cycle_start is None
    marks = [i for pw in ap.chart("Response")._plots for i in pw.getPlotItem().items
             if isinstance(i, __import__("pyqtgraph").ScatterPlotItem)]
    assert not any(len(i.data) for i in marks)                       # the cuts aren't marked on the traces


def test_a_pulse_recording_has_no_cycles_to_overlay_when_it_is_one_pulse():
    t = np.arange(FS) / FS
    assert A.find_repeats(np.where(t < 0.01, 1.0, 0.0), FS).method == ""


def test_every_analysis_chart_zooms_by_the_same_rules(app, win):
    from newt.chartlist import KINDS
    from newt.padcharts import PadChart
    from newt.plotzoom import WheelViewBox
    for kind in KINDS:
        win.analysis_page.chart_list.add(kind)
    drawn = [k for k, c in KINDS.items() if not issubclass(c, PadChart)]   # the DataPad's charts: uPlot, not here
    zooms = lambda pw: any(pw.getPlotItem().vb.state["mouseEnabled"])
    assert not zooms(win.analysis_page.alike.plot)                   # the alike map is a still picture: left out
    plots = [pw for pw in win.analysis_page.findChildren(__import__("pyqtgraph").PlotWidget) if zooms(pw)]
    assert len(plots) >= len(drawn) and all(isinstance(pw.getPlotItem().vb, WheelViewBox) for pw in plots)
    assert all(isinstance(pw.getPlotItem().vb, WheelViewBox) for pw in win.findChildren(__import__("pyqtgraph").PlotWidget)
               if zooms(pw) and pw is not getattr(win.sim_page, "diagram", None))


def test_every_help_topic_opens(app, win):
    for key in TOPICS:
        dlg = HelpDialog(key)
        assert dlg.findChild(QtWidgets.QLabel) is not None and TOPICS[key]["glossary"]
        dlg.deleteLater()
    assert win.analysis_page.spikes.btn_help.toolTip()


def test_find_rescales_y_and_settings_search_again(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.btn_find.click()
    first = spikes.events
    assert first is not None
    pump(app, 0.2)
    vb = lambda: R(spikes).plots()[0].getPlotItem().vb                  # Response draws its plots again
    fit = vb().viewRange()[1]
    vb().setYRange(fit[0] / 100, fit[1] / 100, padding=0)              # zoomed in, as by hand
    C(spikes, "AP sizes").plot.getPlotItem().setYRange(0, 0.001, padding=0)
    C(spikes, "Raster").plot.getPlotItem().setYRange(1, 2, padding=0)
    spikes.btn_find.click()
    pump(app, 0.2)
    lo, hi = vb().viewRange()[1]
    assert lo <= R(spikes).marks.data["y"].min() and hi - lo > 50 * (fit[1] - fit[0]) / 100
    assert C(spikes, "AP sizes").plot.getPlotItem().vb.viewRange()[1][1] > 0.001
    assert C(spikes, "Raster").plot.getPlotItem().vb.viewRange()[1] == pytest.approx([0.5, len(C(spikes, "Raster")._rows) + 0.5])
    zoomed = (fit[0] / 100, fit[1] / 100)
    vb().setYRange(*zoomed, padding=0)
    for change in (lambda: spikes.dead.setValue(2.0), lambda: spikes.post.setValue(3.0),
                   lambda: spikes.units.setCurrentIndex(2), lambda: spikes.bip_frac.setValue(0.5)):
        was = spikes.events
        change()
        pump(app, 0.5)
        assert spikes.events is not None and spikes.events is not was      # searched without pressing Find
    assert vb().viewRange()[1] == pytest.approx(zoomed, rel=1e-3)      # and left the zoom alone
    R(spikes).thr_line.setValue(R(spikes).thr_line.value() * 1.1)
    R(spikes)._thr_dragged()
    pump(app, 0.5)
    assert spikes.events is not None


def test_a_unit_color_reaches_every_graph(app, win):
    ap, spikes = _spike_sorting(app, win)
    ev = spikes.find()
    ev.unit = np.arange(len(ev.t)) % 2
    spikes._show_results()
    spikes.page.events_changed()
    assert isinstance(spikes.table.cellWidget(0, 5), ColorButton) and spikes.table.cellWidget(0, 5).toolTip()
    spikes.set_unit_color(0, "#123456")
    want = QtGui.QColor("#123456")
    assert spikes.table.cellWidget(0, 5).color == "#123456"
    assert C(spikes, "Rate")._rate_items[0].opts["pen"].color() == want
    for kind in ("AP sizes", "Intervals", "Waveforms"):
        assert C(spikes, kind).plot.getPlotItem().listDataItems()[1 if kind == "Waveforms" else 0].opts["pen"].color() == want
    first = np.flatnonzero(ev.unit == 0)[0]
    assert C(spikes, "Raster").raster_dots.data["brush"][first].color() == want
    assert R(spikes).marks.data["brush"][first].color() == want


def test_groups_and_trials_can_be_hidden_and_color_maps_skip_them(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.spikes.channel.setCurrentText("Ch2")
    ap.group_map.setCurrentText(next(n for n in cm.MAPS))
    first, second = (name for name, _ in ap.shown)
    before = ap.group_color(1)
    ap.set_hidden(("group", first), True)
    pump(app, 0.1)
    assert not set(ap.spikes.chosen_or_none()) & set(ap.shown[0][1])    # gone from everything
    assert ap.group_color(1) != before                               # the map spreads across what's left
    assert groupsfile.load(ap._folder())["hidden_groups"] == [first]
    assert ap.trials_panel.tree.topLevelItem(0).checkState(0) == QtCore.Qt.CheckState.Unchecked
    one = ap.shown[1][1][0]
    ap.set_hidden(("trial", one), True)
    assert one not in ap.spikes.chosen_or_none()
    ap.show_all()
    pump(app, 0.1)
    assert len(ap.spikes.chosen_or_none()) == len(ap.trials) and ap.group_color(1) == before


def test_a_groups_tick_sets_its_trials_unless_you_set_one(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    ap.spikes.channel.setCurrentText("Ch2")
    name, members = ap.shown[0]
    keep, out = members[0], members[1]
    ap.set_hidden(("trial", keep), False)                            # you ticked this one yourself
    ap.set_hidden(("group", name), True)
    assert keep in ap.spikes.chosen_or_none() and out not in ap.spikes.chosen_or_none()
    ap.set_hidden(("trial", out), True)                              # and unticked this one
    ap.set_hidden(("group", name), False)
    assert out not in ap.spikes.chosen_or_none() and keep in ap.spikes.chosen_or_none()
    ap.hide_all()
    assert ap.spikes.chosen_or_none() == []
    ap.show_all()
    assert len(ap.spikes.chosen_or_none()) == len(ap.trials)
    assert ap.trials_panel.btn_select.isVisible() and ap.trials_panel.btn_deselect.isVisible()


def test_groups_start_collapsed_and_stay_as_you_left_them(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    tree = ap.trials_panel.tree
    assert not tree.topLevelItem(0).isExpanded()
    tree.topLevelItem(0).setExpanded(True)
    ap.set_hidden(("group", ap.shown[1][0]), True)                    # rebuilds the browser
    pump(app, 0.1)
    assert tree.topLevelItem(0).isExpanded() and not tree.topLevelItem(1).isExpanded()


def test_groups_can_be_dragged_and_sorted(app, win):
    two_stimulus_session(app, win, one_pulse=True)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    names = [n for n, _ in ap.shown]
    ap.move_group(names[1], 0)
    assert [n for n, _ in ap.shown] == names[::-1]
    assert groupsfile.load(ap._folder())["order"] == names[::-1]
    assert ap.trials_panel.tree.topLevelItem(0).data(0, QtCore.Qt.ItemDataRole.UserRole) == ("group", names[1])
    ap.move_group(names[1], 2)                                       # to the end: back again
    assert [n for n, _ in ap.shown] == names
    ap.move_group(names[1], 0)
    ap.sort_groups([["first", 1]])                                   # Sort by Acquisition order: your order set aside
    assert [n for n, _ in ap.shown] == names and ap.trials_panel.sort_box.sorts == [["first", 1]]
    ap.sort_groups([["shape", 1]])                                   # Stimulus shape: the smaller pulse first
    sizes = [abs(ap._signature_of(ap._paths, "Stim")(b[0], ap.recorded(b[0], "Stim"), ap.trials[b[0]]["sample_rate"])[2])
             for _, b in ap.shown]
    assert sizes == sorted(sizes)
    assert ap.trials_panel.sort_box.sorts == [["shape", 1]]


def test_groups_combine_split_and_join_by_likeness(app, win):
    two_stimulus_session(app, win)
    win.show()
    win.tabs.pick("analysis")
    pump(app, 0.2)
    ap = win.analysis_page
    one, two = [n for n, _ in ap.shown]                               # Pulse 1 V, Pulse 2 V
    ap.combine_groups([one, two])
    pump(app, 0.1)
    both = ap.shown[0][0]
    assert [b for _, b in ap.shown] == [[0, 1, 2, 3]] and ap._kinds == {both: "combined"}
    assert "combined" in ap.trials_panel.tree.topLevelItem(0).text(0)
    assert [name for _, name, _ in ap.plan([0, 1, 2, 3])[0]] == [both]           # one average of all its trials
    ap._set_look("avg_each", True)                                    # or one for each stimulus in it
    assert [(name, b) for _, name, b in ap.plan([0, 1, 2, 3])[0]] == [(f"{both}: {one}", [0, 1]),
                                                                      (f"{both}: {two}", [2, 3])]
    ap.split_group(both)
    pump(app, 0.1)
    assert [n for n, _ in ap.shown] == [one, two] and ap._kinds == {}
    # Group alike stimuli: the map joins them live, Keep makes that a group you can split
    ap.set_alike({"feats": ["amp"]})
    assert ap._map is not None and len(ap.shown) == 2 and ap.alike.plot.isVisibleTo(ap.alike)
    ap.set_alike({"n": 1})
    assert [b for _, b in ap.shown] == [[0, 1, 2, 3]] and list(ap._kinds.values()) == ["alike"]
    assert ap.alike.keep.isEnabled()
    ap.keep_alike()
    pump(app, 0.1)
    d = groupsfile.load(ap._folder())
    assert d["merged"] == [] and d["alike"]["n"] == 0 and d["alike"]["feats"] == ["amp"]
    assert list(ap._kinds.values()) == ["combined"]
    ap.split_group(ap.shown[0][0])
    pump(app, 0.1)
    assert [n for n, _ in ap.shown] == [one, two]
    # sorted by stimulus shape (your order set aside)
    ap.move_group(one, 2)
    assert [n for n, _ in ap.shown] == [two, one]
    ap.sort_groups([["shape", 1]])                                    # the smaller pulse first
    assert [n for n, _ in ap.shown] == [one, two] and ap.trials_panel.sort_box.sorts == [["shape", 1]]


def test_saved_order_goes_first_and_new_groups_after():
    shown = [("a", [0]), ("b", [1]), ("c", [2])]
    assert [n for n, _ in groupsfile.arrange(shown, {"order": ["c", "a"]}, None)] == ["c", "a", "b"]
    size = {0: {"freq": 3}, 1: {"freq": 1}, 2: {"freq": 2}}
    assert [n for n, _ in groupsfile.arrange(shown, {"sorts": [["freq", 1]]}, lambda b: size[b[0]])] == ["b", "c", "a"]


def test_analysis_saves_with_the_session_and_comes_back(app, win, tmp_path):
    from newt import analysisfile
    from newt.gui import MainWindow
    ap, spikes = _spike_sorting(app, win)
    assert not ap.has_unsaved_analysis()
    ev = spikes.find()
    spikes.threshold.setText("6 SD")
    spikes.find()
    ev = spikes.events
    spikes.set_unit_color(0, "#123456")
    spikes.unit_opacity[0] = 0.5
    from newt import padmodel as P
    ap.pad_view.pad.columns.append(P.Column("n", key="spikes", over="row"))
    n = len(ap.pad_view.pad.columns)
    assert ap.has_unsaved_analysis()
    asked = []
    win._ask_unsaved_analysis = lambda: asked.append(1) or "cancel"
    assert not win._resolve_unsaved() and asked                      # Cancel stays
    assert ap.save_analysis() and not ap.has_unsaved_analysis()
    folder = ap._folder()
    assert analysisfile.exists(folder)
    before = sorted(p.name for p in session.list_trials(folder))
    w2 = MainWindow(make_cfg(tmp_path), settings=win.settings)
    w2._ask_unsaved = lambda: "discard"
    w2.open_session(folder)
    w2.show()
    w2.tabs.pick("analysis")
    pump(app, 0.3)
    a2 = w2.analysis_page
    assert a2.spikes.events is not None and len(a2.spikes.events.t) == len(ev.t)
    assert a2.spikes.events.t == pytest.approx(ev.t) and a2.spikes.threshold.text() == "6 SD"
    assert a2.spikes.color_of(0) == "#123456" and a2.spikes.opacity_of(0) == 0.5
    assert len(a2.pad_view.pad.columns) == n and a2.pad_view.pad.columns[-1].key == "spikes"
    assert not a2.has_unsaved_analysis()
    assert sorted(p.name for p in session.list_trials(folder)) == before
    w2.close()


def test_zoom_and_move_buttons_show_over_a_chart(app, win):
    ap, spikes = _spike_sorting(app, win)
    win.resize(1400, 900)
    pump(app, 0.2)
    chart, other = C(spikes, "Raster"), C(spikes, "Rate")
    pw = chart.plot
    assert pw.buttons.x.isHidden()
    app.sendEvent(pw, QtCore.QEvent(QtCore.QEvent.Type.Enter))
    assert pw.buttons.x.isVisible() and pw.buttons.y.isVisible()
    area = pw.mapFromScene(pw.getPlotItem().vb.sceneBoundingRect()).boundingRect()
    assert area.contains(pw.buttons.y.geometry().topLeft()) and area.contains(pw.buttons.x.geometry().bottomRight())
    lo, hi = pw.getPlotItem().viewRange()[0]
    pw.buttons.zoom(0, 0.5)
    pump(app, 0.05)
    lo2, hi2 = pw.getPlotItem().viewRange()[0]
    assert hi2 - lo2 == pytest.approx((hi - lo) / 2, rel=0.02)
    assert other.plot.getPlotItem().viewRange()[0] == pytest.approx([lo2, hi2], abs=0.01)   # linked charts follow
    pw.buttons.move(0, 1)
    pump(app, 0.05)
    assert pw.getPlotItem().viewRange()[0][0] > lo2
    app.sendEvent(pw, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    assert pw.buttons.x.isHidden()


def test_channels_and_groups_settings_fold_out_on_the_left(app, win):
    ap, spikes = _spike_sorting(app, win)
    ap.open_panel("channels")
    pump(app, 0.05)
    assert ap.stim_channel.isVisible() and ap.fit_box.isVisible() and ap.gain.isVisible()
    assert not ap.spread_box.isVisible()
    ap.trials_panel.btn_groups.click()
    pump(app, 0.05)
    assert ap.spread_box.isVisible() and ap.trials_panel.btn_reset.isVisible()
    assert ap.single_plot.isAncestorOf(ap.group_map) and not ap.panels["groups"].isAncestorOf(ap.group_map)   # colors: Single Plot


def test_a_units_opacity_reaches_the_charts(app, win):
    ap, spikes = _spike_sorting(app, win)
    spikes.find()
    button = spikes.table.cellWidget(0, 5)
    row = button._opacity_row()                                      # what the menu holds
    button.opacity_slider.setValue(30)
    pump(app, 0.2)
    assert spikes.opacity_of(0) == pytest.approx(0.3)
    assert spikes.table.cellWidget(0, 5) is button                      # the menu stays open as it moves
    brush = R(spikes).marks.data["brush"][0]
    assert brush.color().alphaF() == pytest.approx(0.3, abs=0.01)
    assert C(spikes, "Raster").raster_dots.data["brush"][0].color().alphaF() == pytest.approx(0.3, abs=0.01)


def test_every_setting_says_what_it_does(app, win):
    kinds = (QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox, QtWidgets.QCheckBox, QtWidgets.QRadioButton,
             QtWidgets.QLineEdit, QtWidgets.QSlider)
    win.show()
    pump(app, 0.1)
    bare = []
    for page in (win, win.stim_editors, win.protocol_runner, win.analysis_page, win.sim_page, win.camera_panel):
        for w in page.findChildren(QtWidgets.QWidget):
            owners = []
            q = w.parentWidget()
            while q is not None:
                owners.append(q)
                q = q.parentWidget()
            if (isinstance(w, kinds) and not w.toolTip() and
                    not any(isinstance(q, (QtWidgets.QMenu, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox))
                            or type(q).__module__.startswith("pyqtgraph") for q in owners)):
                bare.append(f"{type(page).__name__}: {type(w).__name__} {getattr(w, 'text', str)()!r}")
    assert not bare, bare


def test_save_as_takes_the_analysis_with_it(app, win, tmp_path):
    from newt import analysisfile
    ap, spikes = _spike_sorting(app, win)
    spikes.find()
    assert ap.has_unsaved_analysis()
    folder = win.save_as(tmp_path / "kept")                    # one save step: the analysis goes too
    assert analysisfile.exists(folder) and not ap.has_unsaved_analysis()
