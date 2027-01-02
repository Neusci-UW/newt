import time
import warnings

import numpy as np
import pytest

from newt import config, trialfile
from newt.backends import Chunk, SimulatedBackend
from newt.recorder import Recorder
from newt.trialfile import load_recording

from test_channels import app, pump, win  # noqa: F401  (fixtures)


def make_cfg(**kw):
    c = config.Config(backend="simulated", sample_rate=1000, chunk_size=50,
                      channels=[config.Channel("ai0", "A", "mV", scale=2.0, offset=1.0),
                                config.Channel("ai1", "B")], **kw)
    config.validate(c)
    return c


def test_record_roundtrip(tmp_path):
    be = SimulatedBackend(make_cfg())
    rec = Recorder(be)
    be.start()
    time.sleep(0.2)
    rec.start(tmp_path / "r.h5")
    time.sleep(0.5)
    rec.add_comment("drug on")
    time.sleep(0.2)
    rec.stop()
    be.stop()
    assert be.error is None
    r = load_recording(tmp_path / "r.h5")
    assert r["data"].shape[0] == 2 and r["data"].shape[1] > 300
    np.testing.assert_allclose(r["data"][0], r["raw_volts"][0] * 2 + 1)
    assert r["comments"]["text"][0] in (b"drug on", "drug on")
    assert list(r["attrs"]["channel_names"]) == ["A", "B"]
    assert r["t"][0] == 0


def test_a_comment_as_a_read_arrives_has_matching_time_and_sample(tmp_path):
    """Typed after a read has come in but before it's in the file: its time and its sample number
    (which the .mat export uses) are still the same moment."""
    rec = Recorder(SimulatedBackend(make_cfg()))
    chunk = lambda i: Chunk(np.zeros((2, 50), "f4"), (i * 50 + np.arange(50)) / 1000, i * 50)
    write, n = rec._write, iter(range(10))

    def comment_then_write(c):
        rec.add_comment(f"before read {next(n)}")
        write(c)
    rec._write = comment_then_write
    rec.start(tmp_path / "r.h5")
    for i in range(20, 24):                     # 1 s into the stream
        rec._q.put(chunk(i))
    end = time.time() + 10
    while rec.samples_written < 200 and rec.error is None and time.time() < end:
        time.sleep(0.01)
    assert rec.error is None
    got = rec.get_comments()
    rec.stop()
    rec.close()
    assert [c["sample_index"] for c in got] == [0, 50, 100, 150]
    assert [c["t"] for c in got] == pytest.approx([0, 0.049, 0.099, 0.149])


def test_rejects_over_aggregate_rate():
    c = make_cfg()
    c.backend, c.sample_rate = "nidaqmx", 60_000
    with pytest.raises(ValueError, match="limit"):
        config.validate(c)


def test_diff_limits_channels():
    c = make_cfg()
    c.backend, c.terminal_config = "nidaqmx", "DIFF"
    c.channels[1].physical = "ai5"
    with pytest.raises(ValueError, match="ai0–ai3"):
        config.validate(c)


def test_warns_on_fake_gain():
    c = make_cfg()
    c.backend = "nidaqmx"
    c.channels[0].range = (-0.1, 0.1)
    with pytest.warns(UserWarning, match="does NOT add gain"):
        config.validate(c)


def test_example_config_loads():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        cfg = config.load("config.toml")
    assert cfg.backend == "nidaqmx" and not cfg.channels and not cfg.spare_channels   # Newt starts with none



def test_trials_are_labelled_with_the_new_rate_after_a_rate_change(app, win):
    """The simulated backend used to keep the rate it was made with, so a trial
    recorded after changing the rate was stored at the old one (10× too long)."""
    from newt import session
    win.apply_setup(sample_rate=20000)
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.btn_rec.setChecked(True)
    pump(app, 0.5)
    win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    b = trialfile.read_trial(win.trials[-1])
    assert b["sample_rate"] == 20000 and win.backend.actual_rate == 20000
    assert 0.3 < b["duration_s"] < 1.5
