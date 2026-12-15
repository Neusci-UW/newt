"""Trials: protocols that step one or two stimulus settings, lined up and measured."""
import json

import h5py
import numpy as np
import pytest

from newt import protocols as T
from newt import session
from newt.stim import Stimulus

from test_channels import app, make_cfg, pump, win  # noqa: F401  (fixtures)


# ---------------------------------------------------------------- values
def test_range_never_goes_past_to():
    assert T.range_values(0.5, 3.0, 0.5) == [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    assert T.range_values(0.5, 3.0, 0.7) == [0.5, 1.2, 1.9, 2.6]          # stops short of 3.0


def test_range_has_no_rounding_drift_and_counts_down():
    v = T.range_values(0.1, 1.0, 0.1)
    assert len(v) == 10 and v[-1] == 1.0
    assert T.range_values(3, 0.5, 0.5) == [3.0, 2.5, 2.0, 1.5, 1.0, 0.5]
    assert T.range_values(2, 2, 1) == [2.0]


@pytest.mark.parametrize("step", [0, -0.5])
def test_range_needs_a_positive_step(step):
    with pytest.raises(ValueError, match="more than 0"):
        T.range_values(0, 1, step)


def test_range_has_a_limit():
    with pytest.raises(ValueError, match="most is"):
        T.range_values(0, 1000, 1)


def test_list_takes_commas_or_spaces_in_the_order_typed():
    assert T.parse_list("2, 0.5  1;3") == [2.0, 0.5, 1.0, 3.0]


@pytest.mark.parametrize("text,msg", [("", "at least one"), ("1, x", "isn't a number"),
                                      ("1 2 1", "twice")])
def test_list_mistakes_are_explained(text, msg):
    with pytest.raises(ValueError, match=msg):
        T.parse_list(text)


# ---------------------------------------------------------------- order
def _p(order, repeats=2):
    return T.Protocol(a=T.Variable("amplitude_v"), b=T.Variable("width_ms"), repeats=repeats, order=order)


def test_blocked_runs_all_repeats_of_a_combination_together():
    seq = T.sequence(_p("blocked"), [1, 2], [5, 6])
    assert [(t.ia, t.ib) for t in seq] == [(0, 0), (0, 0), (1, 0), (1, 0), (0, 1), (0, 1), (1, 1), (1, 1)]
    assert [t.n for t in seq] == list(range(1, 9))


def test_interleaved_runs_every_combination_once_per_repeat():
    seq = T.sequence(_p("interleaved"), [1, 2], [5, 6])
    assert [(t.rep, t.ia, t.ib) for t in seq[:4]] == [(1, 0, 0), (1, 1, 0), (1, 0, 1), (1, 1, 1)]
    assert [t.rep for t in seq[4:]] == [2] * 4


def test_random_shuffles_within_each_repeat():
    seq = T.sequence(_p("random", repeats=5), [1, 2, 3], [5, 6], np.random.default_rng(3))
    for r in range(1, 6):
        combos = sorted((t.ia, t.ib) for t in seq if t.rep == r)
        assert combos == sorted((i, j) for i in range(3) for j in range(2))
    assert [(t.ia, t.ib) for t in seq] != [(t.ia, t.ib) for t in T.sequence(_p("interleaved", 5), [1, 2, 3], [5, 6])]


def test_one_variable_has_no_b():
    p = T.Protocol(a=T.Variable("amplitude_v"), b=None, repeats=1)
    seq = T.sequence(p, [1, 2, 3], None)
    assert [t.b for t in seq] == [None] * 3


# ---------------------------------------------------------------- applying values
def test_values_change_the_waveform_for_every_shape():
    rate = 5000
    w, delay = T.make_wave(Stimulus(shape="pulse", delay_ms=4, width_ms=1), _p("blocked"), 2.0, 0.4, rate)
    assert w.max() == 2.0 and np.count_nonzero(w) == 2 and delay == 4
    p = T.Protocol(a=T.Variable("count"))
    w, _ = T.make_wave(Stimulus(shape="pulse", width_ms=1, interval_ms=10), p, 3, None, rate)
    assert np.count_nonzero(np.diff(np.concatenate([[0.0], w])) > 0) == 3   # 3 rising edges
    p = T.Protocol(a=T.Variable("freq_hz"))
    w, _ = T.make_wave(Stimulus(shape="sine", amplitude_v=1, duration_ms=100), p, 20, None, rate)
    assert abs(np.sum(np.diff(np.sign(w[:-1])) > 0) - 2) <= 1          # 2 cycles in 100 ms
    p = T.Protocol(a=T.Variable("scale"))
    base = Stimulus(shape="custom").waveform(rate)
    w, _ = T.make_wave(Stimulus(shape="custom"), p, 0.5, None, rate)
    assert np.allclose(w, base * 0.5)


def test_count_must_be_whole():
    with pytest.raises(ValueError, match="whole number"):
        T.apply(Stimulus(shape="pulse"), "count", 2.5)


# ---------------------------------------------------------------- checks
def test_check_counts_trials_time_and_peak():
    p = T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 2, 0.5), b=T.Variable("width_ms", "list", text="0.2 1"),
                   repeats=3, gap_s=2)
    c = T.check(p, Stimulus(shape="pulse", delay_ms=5), 5000, 5)
    assert c.ok and c.n_trials == 24 and c.duration_s == 48 and c.peak_v == 2


def test_check_refuses_values_over_the_safety_limit():
    p = T.Protocol(a=T.Variable("amplitude_v", "range", 1, 8, 1))
    c = T.check(p, Stimulus(shape="pulse"), 5000, 5)
    assert not c.ok and "above the 5 V limit" in c.errors[0]


def test_check_warns_when_values_round_to_the_same_output():
    p = T.Protocol(a=T.Variable("width_ms", "list", text="0.3 0.4 1"))
    c = T.check(p, Stimulus(shape="pulse"), 5000, 5)
    assert c.ok and "both round to 0.4 ms" in c.warnings[0]


def test_check_refuses_trials_that_would_overlap():
    p = T.Protocol(a=T.Variable("duration_ms", "list", text="100 500"), gap_s=0.3)
    c = T.check(p, Stimulus(shape="step"), 5000, 5)
    assert not c.ok and "would overlap" in c.errors[0]


def test_check_refuses_settings_that_dont_fit_the_shape_and_same_a_b():
    c = T.check(T.Protocol(a=T.Variable("freq_hz")), Stimulus(shape="pulse"), 5000, 5)
    assert "isn't a setting" in c.errors[0]
    c = T.check(T.Protocol(a=T.Variable("amplitude_v"), b=T.Variable("amplitude_v")), Stimulus(), 5000, 5)
    assert any("same setting" in e for e in c.errors)


def test_protocol_saves_and_loads():
    p = T.Protocol(name="x", a=T.Variable("width_ms", "list", text="1 2"), b=T.Variable("amplitude_v"),
                   repeats=4, order="random", gap_s=1.5, measure="latency")
    assert T.Protocol.loads(p.dumps()) == p
    assert T.Protocol.loads(T.Protocol(b=None).dumps()).b is None
    with pytest.raises(ValueError, match="isn't a saved protocol"):
        T.Protocol.loads("{nope")


# ---------------------------------------------------------------- finding and measuring
def test_finds_the_stimulus_exactly_whatever_its_size_and_offset():
    rng = np.random.default_rng(0)
    wave, _ = T.make_wave(Stimulus(shape="pulse", delay_ms=5, width_ms=0.4), T.Protocol(), 2.0, None, 5000)
    tpl, pad = T.template(wave, 5000, 10000)
    x = 0.003 * rng.standard_normal(20000) + 0.7          # an offset on the input
    body = tpl[pad:-pad]
    x[12345:12345 + len(body)] += 0.3 * body              # recorded at 30%
    k, match = T.find_stimulus(x, tpl)
    assert k + pad == 12345 and match > 0.95


def test_finds_a_stimulus_with_no_delay_from_its_edge():
    wave = Stimulus(shape="step", amplitude_v=1, duration_ms=20).waveform(5000)
    tpl, pad = T.template(wave, 5000, 10000)
    x = np.zeros(5000)
    x[1000:1200] = 1.0
    k, match = T.find_stimulus(x, tpl)
    assert k + pad == 1000 and match > 0.99


def test_no_stimulus_means_no_match():
    tpl, _ = T.template(Stimulus().waveform(5000), 5000, 10000)
    _, match = T.find_stimulus(np.random.default_rng(1).standard_normal(5000) * 0.01, tpl)
    assert match < T.MATCH_THRESHOLD


def test_cut_and_measure():
    rate = 1000.0
    t = np.arange(1000) / rate
    data = np.vstack([np.where((t > 0.502) & (t < 0.505), 2.0, 0.0), t])
    t_ms, w = T.cut(t, data, 0.5, 10, 20, rate)
    assert t_ms[0] == -10 and t_ms[-1] == 20 and w.shape == (2, 31)
    assert T.measure("p2p", t_ms, w[0], 0, 10) == 2.0
    assert T.measure("max", t_ms, w[0], 0, 10) == 2.0 and T.measure("min", t_ms, w[0], 0, 10) == 0.0
    assert T.measure("latency", t_ms, w[0], 0, 10) == 3.0
    assert np.isnan(T.measure("p2p", t_ms, w[0], 50, 60))
    assert T.cut(t, data, 0.005, 10, 20, rate) is None        # not enough data before


def test_stats_ignore_missing_values():
    assert T.stats([1, 3, float("nan")]) == (2, 2.0, pytest.approx(1.4142, abs=1e-4))
    assert T.stats([5]) == (1, 5.0, 0.0)
    assert T.stats([])[0] == 0


def test_capture_never_takes_another_trials_stimulus():
    """Two pulses that differ only in size match equally well, so each trial must
    only look between its own send and the next one's. (Looking a fixed 0.25 s
    back, trial 2 used to find trial 1's pulse.)"""
    rate, out = 10000.0, 5000.0
    p = T.Protocol(a=T.Variable("amplitude_v"), gap_s=0.2, before_ms=5, after_ms=20)
    s = Stimulus(shape="pulse", delay_ms=5, width_ms=1)
    cap = T.Capture(rate, 0, lambda raw: raw, keep_s=10, read_s=0.05)
    t = np.arange(int(2 * rate)) / rate
    x = np.zeros_like(t)
    sent_at = {1: 0.40, 2: 0.60}                   # newest recorded sample when each was sent
    starts = {1: 0.42, 2: 0.62}                    # when each really started
    amps = {1: 1.0, 2: 2.0}
    for n, t0 in starts.items():
        i = int(round(t0 * rate))
        x[i + 50:i + 60] = amps[n]                 # 5 ms delay, 1 ms pulse
    done = 0
    for n in (1, 2):
        upto = int(round(sent_at[n] * rate))
        cap.add(t[done:upto], x[None, done:upto])
        done = upto
        w, d = T.make_wave(s, p, amps[n], None, out)
        cap.sent(T.Trial(n, 1, n - 1, 0, amps[n], None), w, out, d)
    cap.add(t[done:], x[None, done:])
    got = {r.trial.n: r for r in cap.resolve(p, force=True)}
    for n in (1, 2):
        assert got[n].found
        assert got[n].t0 == pytest.approx(starts[n] + 0.005, abs=1e-4)
        assert got[n].data[0].max() == amps[n]     # its own pulse, not the other one


def test_capture_waits_for_the_recording_to_move_on_before_the_next_trial():
    cap = T.Capture(1000, 0, lambda r: r, keep_s=5, read_s=0.05)
    assert cap.can_send(0.5)
    cap.add(np.arange(100) / 1000, np.zeros((1, 100)))
    w = np.ones(10)
    cap.sent(T.Trial(1, 1, 0, 0, 1, None), w, 5000, 0)
    assert not cap.can_send(0.5)                     # the clock moved on, the recording didn't
    cap.add(np.arange(100, 600) / 1000, np.zeros((1, 500)))
    assert cap.can_send(0.5)


def test_stimuli_too_close_to_tell_apart_are_refused_when_sent_as_one_waveform():
    s = Stimulus(shape="pulse", delay_ms=5)                                  # 6 ms long
    a = T.Variable("amplitude_v", "range", 0.5, 2, 0.5)
    assert T.check(T.Protocol(a=a, rest_s=0.0), s, 5000, 5).ok               # sent one by one: spaced as they go
    c = T.check(T.Protocol(a=a, rest_s=0.0), s, 5000, 5, read_s=0.05)        # as one waveform, read every 50 ms
    assert not c.ok and "set Between to at least 0.21 s" in c.errors[0]
    assert T.check(T.Protocol(a=a, rest_s=0.21), s, 5000, 5, read_s=0.05).ok
    one = T.Protocol(a=T.Variable("amplitude_v", "list", text="1"), repeats=1, rest_s=0.0)
    assert T.check(one, s, 5000, 5, read_s=0.05).ok                          # a single stimulus has no neighbour


# ---------------------------------------------------------------- in the window
def _ready(app, win, protocol):
    win.set_stim_monitor("ai3")
    win.set_stimulus(Stimulus(shape="pulse", delay_ms=5, amplitude_v=1, width_ms=1))
    win.protocol_runner._load_protocol_into_widgets(protocol)
    win.btn_run.setChecked(True)
    pump(app, 0.3)
    return win.protocol_runner


def _run_to_end(app, tp, limit=20):
    import time
    t0 = time.time()
    while tp.running and time.time() - t0 < limit:
        pump(app, 0.03)


def _saved_stimuli(win):
    """What a protocol run with Record on left in the session: each stimulus's window is a trial
    of its own. [(its "trials" note, its "stimuli" note, its comments)], in the order sent."""
    out = []
    for path in session.list_trials(win.session_dir):
        with h5py.File(path) as f:
            if "trials" in f.attrs:           # not the trial Record began before Run ended it
                texts = [c["text"].decode() if isinstance(c["text"], bytes) else c["text"] for c in f["comments"][:]]
                out.append((json.loads(f.attrs["trials"]), json.loads(f.attrs["stimuli"]), texts))
    return out


def test_protocols_are_part_of_the_complex_stimulus_page(win):
    sp = win.complex_page
    assert win.tabs.pages["stim"] is sp and sp.runner is win.protocol_runner
    assert win.tabs.pane.sub_bar.tabText(2) == "Complex Stimulus"   # a sub-page of Acquisition
    assert "trials" not in win.tabs.pages                           # no page of their own any more
    tp = win.protocol_runner
    for w in (tp.btn_run, tp.repeats, tp.order, tp.gap, tp.btn_add_b):   # its controls are that page's
        assert sp.isAncestorOf(w)


def test_run_records_the_stimulus_and_starts_acquiring_itself(app, win):
    tp = win.protocol_runner
    tp._load_protocol_into_widgets(T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 1, 0.5), repeats=1,
                                              rest_s=0.3))
    assert not win.cfg.stim_monitor and tp.btn_run.isEnabled()       # nothing to set up first
    assert not win.btn_run.isChecked()
    assert tp.run_protocol()                                         # no need to press Start first
    assert win.cfg.stim_monitor == win.cfg.channels[-1].physical == "ai2"   # recorded on a spare input
    assert win.btn_run.isChecked() and win.backend.running and tp.running
    _run_to_end(app, tp)
    assert len(tp.results) == 2 and all(r.found for r in tp.results.values())
    win.btn_run.setChecked(False)


def test_run_is_refused_while_stimuli_are_too_close_to_tell_apart(app, win):
    tp = _ready(app, win, T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 2, 0.5), repeats=1, rest_s=0.0))
    assert not tp.btn_run.isEnabled() and "set Between to at least 0.21 s" in tp.summary.text()
    assert not tp.run_protocol() and not tp.running
    tp.gap.setValue(0.21)
    assert tp.btn_run.isEnabled() and "too close" not in tp.summary.text()


def test_a_full_protocol_lines_up_every_trial_and_saves_it(app, win, tmp_path):
    p = T.Protocol(name="sd", a=T.Variable("amplitude_v", "range", 0.5, 1.5, 0.5),
                   b=T.Variable("width_ms", "list", text="0.4 1"), repeats=2, order="random",
                   rest_s=0.3, before_ms=5, after_ms=20)
    tp = _ready(app, win, p)
    # a protocol from before segments: a is the trial number now, and the amplitudes it stepped
    # are the pulse's per-trial list; b steps the pulse's width
    assert tp.protocol.a == T.trials_variable(3) and tp.protocol.b.key == "seg:1:dur"
    assert win.stimulus.parts[1]["d_level"] == "0.5, 1, 1.5"
    win.btn_rec.setChecked(True)
    pump(app, 0.1)
    assert tp.run_protocol()
    pump(app, 0.4)
    assert tp.running and not win.stim_chip.isHidden() and win.stim_chip_text.text().startswith("Stimulus ")
    assert not win.strips[0].name.isEnabled() or not win.btn_add_ch.isEnabled()   # channels locked
    _run_to_end(app, tp)
    assert not tp.running and len(tp.results) == 12
    assert all(r.found for r in tp.results.values()), tp.message.text()
    mon = tp._run["channels"].index("Stim")
    for r in tp.results.values():                 # each lined up on its own stimulus
        k0 = int(np.argmin(np.abs(r.t_ms)))
        assert abs(r.data[mon][k0:k0 + 30].max() - 0.5 * r.trial.a) < 0.05     # trial 1, 2, 3: 0.5, 1, 1.5 V
        assert abs(r.data[mon][:k0 - 2]).max() < 0.05
    assert "12 of 12" in tp.message.text()
    win.btn_rec.setChecked(False)
    pump(app, 0.2)
    files = _saved_stimuli(win)                  # one file per stimulus, each with its own stimulus
    assert len(files) == 12 and all(saved["protocol"]["name"] == "sd" for saved, _, _ in files)
    trials = [t for saved, _, _ in files for t in saved["trials"]]
    assert [t["n"] for t in trials] == list(range(1, 13))
    assert all(t["found"] and t["t"] > 0 for t in trials)
    assert all(len(sent) == 1 for _, sent, _ in files)
    assert files[0][2][0].startswith("Stimulus 1/12: trial ")
    win.btn_run.setChecked(False)


def test_escape_and_the_chip_stop_a_protocol_and_keep_the_trials_so_far(app, win):
    tp = _ready(app, win, T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 2, 0.5), repeats=3, rest_s=0.3,
                                     after_ms=20))
    assert tp.run_protocol()
    pump(app, 1.0)
    win._escape()
    assert not tp.running and not win.stim_chip.isVisible()
    assert 1 <= len(tp.results) < 12 and "Protocol stopped" in tp.message.text()
    assert win.btn_add_ch.isEnabled()                 # channels unlocked again
    assert tp.run_protocol()
    pump(app, 0.5)
    win.btn_chip_stop.click()
    assert not tp.running
    win.btn_run.setChecked(False)


def test_stopping_acquisition_stops_the_protocol(app, win):
    tp = _ready(app, win, T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 2, 0.5), repeats=3, rest_s=0.3,
                                     after_ms=20))
    assert tp.run_protocol()
    pump(app, 0.5)
    win.btn_run.setChecked(False)
    pump(app, 0.1)
    assert not tp.running


def test_fire_repeat_and_channel_changes_are_refused_while_running(app, win):
    tp = _ready(app, win, T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 2, 0.5), repeats=3, rest_s=0.3,
                                     after_ms=20))
    assert tp.run_protocol()
    assert not win.fire_stimulus()
    win.set_repeat(True)
    assert not win.repeating
    assert not win.add_channel()
    assert len(win.cfg.channels) == 3
    win.stop_stimulus()
    win.btn_run.setChecked(False)


def test_settings_are_locked_while_running(app, win):
    tp = _ready(app, win, T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 2, 0.5), repeats=3, rest_s=0.3,
                                     after_ms=20))
    assert tp.run_protocol()
    assert not tp.row_a.setting.isEnabled() and not tp.repeats.isEnabled() and not tp.btn_run.isEnabled()
    assert tp.btn_pause.isEnabled() and tp.btn_stop.isEnabled()
    tp.btn_pause.click()
    assert tp.paused and win.stim_chip_text.text().startswith("Paused")
    n = tp.next_i
    pump(app, 0.8)
    assert tp.next_i == n                              # nothing sent while paused
    tp.btn_pause.click()
    pump(app, 0.5)
    assert tp.next_i > n
    win.stop_stimulus()
    assert tp.row_a.setting.isEnabled()
    win.btn_run.setChecked(False)


def test_the_settings_to_step_follow_the_stimulators_segments(win):
    tp, sp = win.protocol_runner, win.complex_page
    offered = lambda: [tp.row_b.setting.itemData(i) for i in range(tp.row_b.setting.count())]
    win.set_stimulus(Stimulus(shape="sine"))            # an older shape: it becomes segments
    assert win.stimulus.shape == "segments" and [p["kind"] for p in win.stimulus.parts] == ["base", "sine"]
    assert offered() == ["trial", "seg:0:dur"] + ["seg:1:" + f for f, _, _ in T.SEG_FIELDS["sine"]]
    assert T.setting_info(win.stimulus, "seg:1:freq") == ("B · Sine frequency", "Hz")
    sp._pick(1)
    sp.panel.edited.emit(stim.new_part("step"))         # the sine made a step, on the picture's panel
    assert [p["kind"] for p in win.stimulus.parts] == ["base", "step"]
    assert offered() == ["trial", "seg:0:dur", "seg:1:level", "seg:1:dur"]


def test_range_or_list_for_each_variable_and_b_can_be_added_and_removed(win):
    tp, sp = win.protocol_runner, win.complex_page
    win.set_stimulus(Stimulus(shape="pulse"))
    sp.n_trials.setValue(4)                             # a is the trial number: How many
    tp.repeats.setValue(1)
    assert tp.protocol.a.key == "trial" and tp.protocol.a.values() == [1, 2, 3, 4]
    tp.btn_add_b.click()
    assert tp.protocol.b is not None and tp.protocol.b.key != tp.protocol.a.key
    tp.row_b.setting.setCurrentIndex(tp.row_b.setting.findData("seg:1:dur"))     # the pulse's width
    tp.row_b.setting.activated.emit(tp.row_b.setting.currentIndex())
    tp.row_b.mode.buttons["list"].click()
    tp.row_b.list_edit.setText("0.2, 1")
    tp.row_b.list_edit.editingFinished.emit()
    assert tp.protocol.b.values() == [0.2, 1.0] and "2 values" in tp.row_b.count.text()
    tp.gap.setValue(0.3)                                # (stimuli this short need a rest between them)
    assert tp.chk.n_trials == 8 and tp.btn_run.text() == "Run 8 stimuli"         # 4 trials × 2 widths
    tp.row_b.mode.buttons["range"].click()
    tp.row_b.start.setValue(0.5); tp.row_b.stop.setValue(3); tp.row_b.step.setValue(0.7)
    assert "4 values, last 2.6 ms" in tp.row_b.count.text()
    tp.row_b.btn_remove.click()
    assert tp.protocol.b is None and tp.btn_add_b.isVisibleTo(sp)


def test_protocol_is_remembered(win, tmp_path):
    tp = win.protocol_runner
    tp.repeats.setValue(7)
    from newt.protocolrunner import ProtocolRunner
    again = ProtocolRunner(win)
    assert again.protocol.repeats == 7


def test_settings_rows_have_space_between_their_parts(app, win):
    tp, sp = win.protocol_runner, win.complex_page
    win.resize(1300, 700)
    win.show()
    win.tabs.pick("stim")
    pump(app, 0.2)
    gap = lambda a, b: b.mapTo(win, b.rect().topLeft()).x() - a.mapTo(win, a.rect().topRight()).x()
    assert all(w.isVisible() for w in (sp.n_trials, tp.repeats, tp.order, tp.gap, tp.btn_save, tp.btn_load))
    # the Trials row: How many, Repeat each, Order, Every
    assert gap(sp.n_trials, tp.repeats) >= 8 and gap(tp.repeats, tp.order) >= 8 and gap(tp.order, tp.gap) >= 8
    assert gap(tp.btn_save, tp.btn_load) >= 8 and gap(tp.btn_pause, tp.btn_stop) >= 8
    tp.btn_add_b.click()                               # the second setting's row, under it
    pump(app, 0.2)
    rb = tp.row_b
    assert rb.isVisible() and gap(rb.tag, rb.setting) >= 6 and gap(rb.setting, rb.mode) >= 6
    assert gap(rb.start, rb.stop) >= 8 + 10            # "to" sits between them


# ---------------------------------------------------------------- a second output
from newt import stim  # noqa: E402

RATE = 5000.0


def test_settings_of_two_outputs_name_the_second_after_its_output():
    two = ("pulse", "step", "ao0", "ao1")
    keys = [k for k, _, _ in T.settings_of(two)]
    assert keys[:2] == ["amplitude_v", "width_ms"] and "ao1:amplitude_v" in keys and "ao1:duration_ms" in keys
    assert T.setting_info(two, "ao1:amplitude_v") == ("ao1 · Level", "V")
    assert T.setting_info(two, "amplitude_v") == ("ao0 · Amplitude", "V")
    assert T.setting_info("pulse", "amplitude_v") == ("Amplitude", "V")       # one output: as before
    assert T.default_range("ao1:delay_ms") == T.DEFAULT_RANGES["delay_ms"]


def test_a_trial_steps_the_output_its_setting_belongs_to():
    s1 = Stimulus(shape="pulse", amplitude_v=1, width_ms=2)
    s2 = Stimulus(shape="step", amplitude_v=-1, duration_ms=10, delay_ms=4)
    p = T.Protocol(a=T.Variable("ao1:amplitude_v", "list", text="-2, -3"),
                   b=T.Variable("amplitude_v", "list", text="1, 2"))
    t = T.make_trial(s1, p, -3, 2, RATE, s2, ("ao0", "ao1"))
    assert t.channels == ["ao0", "ao1"] and t.wave.shape[0] == 2
    assert t.wave[0].max() == pytest.approx(2) and t.wave[1].min() == pytest.approx(-3)
    assert t.wave[1][:stim.samples(4, RATE)].max() == 0                        # ao1's own delay
    np.testing.assert_array_equal(t.first, t.wave[0][:len(t.first)])          # lined up on ao0
    assert (t.stimulus.amplitude_v, t.stimulus2.amplitude_v) == (2, -3)
    assert t.wave[0][-1] == 0 and t.wave[1][-1] == 0                           # both end at 0 V
    with pytest.raises(ValueError, match="ao1, which isn't in use"):
        T.make_trial(s1, p, -3, 2, RATE)                                        # no second output


def test_check_finds_a_setting_of_an_output_not_in_use_and_both_limits():
    s1, s2 = Stimulus(amplitude_v=1), Stimulus(shape="step", amplitude_v=1, duration_ms=10)
    p = T.Protocol(a=T.Variable("ao1:amplitude_v", "range", 1, 3, 1), gap_s=1)
    assert any("ao1, which isn't in use" in e for e in T.check(p, s1, RATE, 10).errors)
    assert T.check(p, s1, RATE, 10, s2, ("ao0", "ao1")).ok
    over = T.check(p, s1, RATE, 2.5, s2, ("ao0", "ao1"))                     # ao1 reaches 3 V
    assert not over.ok and any("limit" in e for e in over.errors)


def test_old_protocols_and_stimulus_files_still_load(tmp_path):
    old = T.Protocol(a=T.Variable("amplitude_v", "range", 0.5, 1, 0.5))
    assert T.Protocol.loads(old.dumps()).a.key == "amplitude_v"                # plain key: the first output
    # A file from before segments: its shape comes back as a baseline (its delay), then the shape.
    part = lambda s: (s.shape, s.parts[1]["kind"], s.parts[1]["level"])
    one = tmp_path / "one.json"
    Stimulus(shape="pulse", amplitude_v=2).save(one)
    assert Stimulus.load_pair(one)[1] is None and part(Stimulus.load(one)) == ("segments", "pulse", 2)
    two = tmp_path / "two.json"
    Stimulus(shape="pulse", amplitude_v=2).save(two, second=Stimulus(shape="step", amplitude_v=-3))
    s1, s2 = Stimulus.load_pair(two)
    assert part(s1) == ("segments", "pulse", 2) and part(s2) == ("segments", "step", -3)
    assert json.loads(two.read_text())["amplitude_v"] == 2                     # as Argus, before the rename, reads it
    # ...and the old protocol's a becomes the trial number, its values a per-trial list on that segment
    p, s, _ = T.upgrade(old, s1)
    assert p.a == T.trials_variable(2) and s.parts[1]["d_level"] == "0.5, 1"


def test_a_protocol_on_two_outputs_runs_lines_up_and_saves_both(app, win, tmp_path):
    win.set_stimulus(Stimulus(shape="pulse", amplitude_v=1, width_ms=2))
    win.set_stimulus2(Stimulus(shape="step", amplitude_v=-1, duration_ms=10))
    p = T.Protocol(name="two", a=T.Variable("ao1:amplitude_v", "list", text="-1, -2"),
                   repeats=2, rest_s=0.3, before_ms=5, after_ms=20)
    tp = _ready(app, win, p)
    assert [tp.row_a.setting.itemData(i) for i in range(tp.row_a.setting.count())][-1].startswith("ao1:")
    # from before segments: a is the trial number, and ao1's levels are its step's per-trial list
    assert tp.protocol.a == T.trials_variable(2) and win.stimulus2.parts[1]["d_level"] == "-1, -2"
    assert T.setting_info(tp._shapes(), "ao1:seg:1:level") == ("ao1 · B · Step level", "V")
    win.btn_rec.setChecked(True)
    pump(app, 0.1)
    assert tp.run_protocol()
    _run_to_end(app, tp)
    assert len(tp.results) == 4 and all(r.found for r in tp.results.values()), tp.message.text()
    assert win.stim_out.last_channels == ["ao0", "ao1"]
    win.btn_rec.setChecked(False)
    pump(app, 0.2)
    trials = _saved_stimuli(win)                  # one trial per stimulus, each with both outputs'
    assert len(trials) == 4
    for saved, sent, _ in trials:
        second = sent[0]["second"]
        assert sent[0]["output"] == "ao0" and second["output"] == "ao1"
        step = second["settings"]["parts"][1]
        assert step["kind"] == "step" and step["level"] == -saved["trials"][0]["a"]    # trial 1: -1 V, trial 2: -2 V
    win.set_stimulus2(None)


def test_check_builds_each_outputs_stimulus_once(monkeypatch):
    """It runs on every edit: with a stepping only ao1, ao0's stimulus is the same in every
    trial and is built once, not once per trial."""
    built = []
    real = Stimulus.waveform
    monkeypatch.setattr(Stimulus, "waveform", lambda self, rate: built.append(self.shape) or real(self, rate))
    s1, s2 = Stimulus(amplitude_v=1), Stimulus(shape="step", amplitude_v=1, duration_ms=10)
    p = T.Protocol(a=T.Variable("ao1:amplitude_v", "range", 1, 6, 1), repeats=3, gap_s=1)
    assert T.check(p, s1, RATE, 10, s2, ("ao0", "ao1")).ok
    assert built.count("segments") == 1 and built.count("step") == 6       # s1 is segments, the shape by default


def test_a_preview_builds_only_the_output_it_shows(monkeypatch):
    built = []
    real = Stimulus.waveform
    monkeypatch.setattr(Stimulus, "waveform", lambda self, rate: built.append(self.shape) or real(self, rate))
    s1, s2 = Stimulus(amplitude_v=1), Stimulus(shape="step", amplitude_v=1, duration_ms=10)
    p = T.Protocol(a=T.Variable("ao1:amplitude_v", "list", text="-2"))
    w = T.output_wave(s1, p, -2, None, RATE, s2, second=True)
    assert built == ["step"] and w.min() == pytest.approx(-2)


def test_showing_a_stimulus_in_the_stimulator_does_not_recheck_the_protocol_twice(app, win, monkeypatch):
    calls = []
    real = win.protocol_runner.stimulus_changed
    monkeypatch.setattr(win.protocol_runner, "stimulus_changed", lambda: calls.append(1) or real())
    win.set_stimulus2(stim.to_segments(Stimulus(shape="step", amplitude_v=2)))
    assert len(calls) == 1                        # not again when the fields load it
    win.set_stimulus2(None)
