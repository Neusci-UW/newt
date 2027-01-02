"""A stand-in for NI's nidaqmx package, for trying Newt's DAQ bridge on a computer with no
NI DAQ (NI-DAQmx doesn't run on macOS). Not a test: nothing imports it unless it's put on
the path, ahead of the real package:

    PYTHONPATH=src:tests/fake_nidaqmx .venv/bin/python -m newt.web.js --daq

It has as much of nidaqmx as backends.NidaqmxBackend and stimout.NidaqmxOutput use, and one
device, Dev1, wired as tests/test_hw_6003.py wires the real one: what goes out of ao0 comes
back on ai3 (NEWT_FAKE_LOOPBACK names another input). Every other input gives a sine of its
own (ai0 2 Hz, ai1 3 Hz, …; 1 V) with a little noise. Samples are paced by a clock, as the
device's are, and the sample clock is coerced as the USB-6003's is (a divisor of 80 MHz), so
the rate it reports isn't always the rate asked for. NEWT_FAKE_NO_AO=1 makes the outputs fail.
"""
from __future__ import annotations

import math
import os
import threading
import time

import numpy as np

from . import constants, stream_readers, system      # noqa: F401  (as the real package has them)

DEVICE = "Dev1"
LOOPBACK = os.environ.get("NEWT_FAKE_LOOPBACK", "ai3")
TIMEBASE = 80e6


class DaqError(Exception):
    pass


class _Wire:
    """What the outputs are at: a waveform being played against the clock, or a level held."""

    def __init__(self):
        self.lock = threading.Lock()
        self.level = {"ao0": 0.0, "ao1": 0.0}
        self.playing = None          # (outputs, a row each, rate, when it started) or None

    def hold(self, now: float) -> None:
        """Stop playing: each output stays at what it was at."""
        with self.lock:
            if self.playing is None:
                return
            chans, rows, rate, t0 = self.playing
            k = min(int((now - t0) * rate), rows.shape[1] - 1)
            for ch, row in zip(chans, rows):
                self.level[ch] = float(row[max(k, 0)])
            self.playing = None

    def volts(self, ch: str, t: np.ndarray) -> np.ndarray:
        """Output `ch` at the times `t` (time.monotonic)."""
        with self.lock:
            out = np.full(len(t), self.level.get(ch, 0.0))
            if self.playing is not None and ch in self.playing[0]:
                chans, rows, rate, t0 = self.playing
                row = rows[chans.index(ch)]
                k = np.floor((t - t0) * rate).astype(int)
                on = k >= 0
                out[on] = row[np.minimum(k[on], len(row) - 1)]
            return out


WIRE = _Wire()


class _Channels:
    def __init__(self):
        self.names: list[str] = []

    def _add(self, physical: str) -> None:
        dev, _, ch = physical.partition("/")
        if dev != DEVICE:
            raise DaqError(f"Device identifier is invalid.\nDevice Specified: {dev}\nStatus Code: -200220")
        self.names.append(ch)

    def add_ai_voltage_chan(self, physical, name_to_assign_to_channel="", terminal_config=None,
                            min_val=-10.0, max_val=10.0):
        self._add(physical)

    def add_ao_voltage_chan(self, physical, min_val=-10.0, max_val=10.0):
        if os.environ.get("NEWT_FAKE_NO_AO"):        # to see what Newt says when the outputs fail
            raise DaqError("The specified resource is reserved.\nTask Name: _unnamedTask<0>\nStatus Code: -50103")
        self._add(physical)


class _Timing:
    def __init__(self, task):
        self._task = task
        self.samp_clk_rate = 0.0
        self.mode, self.samples = None, 0

    def cfg_samp_clk_timing(self, rate, sample_mode=None, samps_per_chan=0):
        n = max(1, len(self._task.ai_channels.names))
        if self._task.ai_channels.names:            # the inputs share one converter: its clock is what's divided
            self.samp_clk_rate = TIMEBASE / max(1, round(TIMEBASE / (rate * n))) / n
        else:
            self.samp_clk_rate = float(rate)
        self.mode, self.samples = sample_mode, int(samps_per_chan)


class Task:
    def __init__(self, *a, **k):
        self.ai_channels, self.ao_channels = _Channels(), _Channels()
        self.timing = _Timing(self)
        self.in_stream = self
        self._t0 = None
        self._wave = None
        self._read = 0               # samples per channel read so far
        self._rng = np.random.default_rng(1)

    def start(self):
        self._t0 = time.monotonic()
        self._read = 0
        if self._wave is not None:
            with WIRE.lock:
                WIRE.playing = (list(self.ao_channels.names), self._wave, self.timing.samp_clk_rate, self._t0)

    def write(self, data, auto_start=False):
        a = np.atleast_1d(np.asarray(data, float))
        chans = self.ao_channels.names
        if self.timing.mode is None:                 # no clock: the outputs go to these levels now
            WIRE.hold(time.monotonic())
            with WIRE.lock:
                for ch, v in zip(chans, a.ravel()):
                    WIRE.level[ch] = float(v)
            return
        self._wave = a.reshape(len(chans), -1)
        if auto_start:
            self.start()

    def is_task_done(self) -> bool:
        if self._wave is None or self._t0 is None:
            return True
        return time.monotonic() >= self._t0 + self._wave.shape[1] / self.timing.samp_clk_rate

    def stop(self):
        if self._wave is not None and self._t0 is not None:
            WIRE.hold(time.monotonic())              # (done or cut short: the output stays where it is)
        self._t0 = None

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # -- the inputs (stream_readers.AnalogMultiChannelReader reads through this) ---------
    def _read_many(self, data: np.ndarray, n: int, timeout: float) -> None:
        if self._t0 is None:
            raise DaqError("The task isn't running.")
        fs = self.timing.samp_clk_rate
        due = self._t0 + (self._read + n) / fs
        wait = due - time.monotonic()
        if wait > timeout:
            raise DaqError("Some or all of the samples requested have not yet been acquired.\nStatus Code: -200284")
        if wait > 0:
            time.sleep(wait)
        t = (self._read + np.arange(n)) / fs         # since the task started
        for i, ch in enumerate(self.ai_channels.names):
            if ch == LOOPBACK:
                data[i] = WIRE.volts("ao0", self._t0 + t) + 0.001 * self._rng.standard_normal(n)
            else:
                k = int(ch[2:]) if ch[2:].isdigit() else 0
                data[i] = np.sin(2 * math.pi * (2 + k) * t) + 0.01 * self._rng.standard_normal(n)
        self._read += n
