"""Acquisition backends. Each runs a thread that publishes Chunks to subscriber queues.

Data is always published as raw volts; per-channel scaling happens at display/export
time so the recorded file keeps what the ADC actually measured.
"""
from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass

import numpy as np

from . import breadboard as bb
from . import bristle
from . import simulation as sim
from .config import Config, read_seconds
from .trialfile import at_limit

LIMIT_SHOWN_S = 5.0     # a channel that touched its input limit says so in the status line this long
STOP_WAIT_S = 5.0       # Stop waits this long for the acquiring thread to end
READ_SLACK_S = 2.0      # a read is given its own length and this much more: then the device isn't answering
STUCK = ("The input device hasn't answered since the last Stop. Wait a few seconds and press Start again; "
         "if it still won't start, unplug it and plug it back in.")


@dataclass
class Chunk:
    data: np.ndarray      # (n_channels, n_samples), volts
    t: np.ndarray         # (n_samples,), seconds since start
    start_index: int      # index of first sample in the stream


class Backend:
    hardware_timed = True
    stop_wait_s = STOP_WAIT_S     # (a backend whose read can block makes it longer than that read: NidaqmxBackend)

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.actual_rate = cfg.sample_rate
        self.error: BaseException | None = None
        self._subs: list[queue.Queue] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._limits = None                       # limits(), as an array, while running
        self._limit_seen = np.zeros(0)            # when each channel last touched its limit (time.monotonic)

    # -- public API -------------------------------------------------------
    def subscribe(self, q: queue.Queue | None = None) -> queue.Queue:
        """A queue that gets every chunk: a new one, or `q` (moving it over from another
        backend when the input device changes)."""
        q = queue.Queue() if q is None else q
        self._subs = self._subs + [q]       # replaced, not changed, so _publish never sees it mid-change
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        """Stop sending chunks to `q` (a queue nobody reads would grow forever)."""
        self._subs = [s for s in self._subs if s is not q]

    def start(self) -> None:
        """Configure hardware in the caller's thread so setup errors raise here."""
        if self._thread is not None and self._thread.is_alive():
            # the last run's read never came back (see stop): that thread still holds the device,
            # and clearing _stop would set it acquiring again beside the new one
            raise RuntimeError(STUCK)
        self.error = None
        self._stop.clear()
        # The rate may have changed since this backend was made; hardware backends
        # replace it in _setup with what the device actually does.
        self.actual_rate = self.cfg.sample_rate
        self._setup()
        lim = self.limits()
        self._limits = np.asarray(lim, float).reshape(-1, 2) if lim else None
        self._limit_seen = np.zeros(len(self.cfg.channels))
        self._thread = threading.Thread(target=self._run, daemon=True, name="daq-acq")
        self._thread.start()

    def stop(self) -> None:
        """Ask the acquiring thread to end, and wait for it (stop_wait_s). One still in a read
        when the wait is over (a device that has stopped answering) is left to end by itself,
        and `running` stays true until it has: it still holds the device, so a Start before
        then is refused here (start) instead of by the driver."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=self.stop_wait_s)
            if thread.is_alive():
                return
        self._thread = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -- internals --------------------------------------------------------
    def _run(self):
        try:
            self._loop()
        except BaseException as e:  # surfaced to the GUI via .error
            self.error = e
        finally:
            try:
                self._teardown()
            except Exception:
                pass

    def limits(self) -> list[tuple[float, float]] | None:
        """Each channel's input range, (lowest, highest) V: a sample there is clipped. None for
        a device that has no such limit."""
        return [tuple(c.range) for c in self.cfg.channels]

    def at_limit(self) -> list[tuple[str, tuple[float, float]]]:
        """The channels that touched their input limit in the last LIMIT_SHOWN_S, as
        trialfile.limit_note takes them. For the GUI: nothing is worked out here."""
        lim, seen = self._limits, self._limit_seen
        if lim is None or len(seen) != len(self.cfg.channels) or not seen.any():
            return []
        since = time.monotonic() - LIMIT_SHOWN_S
        return [(c.name, (float(lim[k, 0]), float(lim[k, 1])))
                for k, c in enumerate(self.cfg.channels) if seen[k] > since]

    def _publish(self, chunk: Chunk):
        if self._limits is not None:                # on this thread, not the GUI's: a max and a min of the read
            hit = at_limit(chunk.data, self._limits)
            if hit.any() and len(hit) == len(self._limit_seen):
                self._limit_seen[hit] = time.monotonic()
        for q in self._subs:
            q.put(chunk)

    def _setup(self): ...
    def _loop(self): raise NotImplementedError
    def _teardown(self): ...


class SimulatedBackend(Backend):
    """Fake recordings for developing and teaching without hardware: a small network
    of integrate-and-fire cells, each input recording one of them (see
    simulation.py, and the Neural network simulator page), or a breadboard circuit, an
    input a probe is set to recording its node (breadboard.py), or a bristle's sensory
    neuron on the input it's given (bristle.py). Settings changed while
    running apply from the next chunk."""

    def limits(self):
        return None                               # nothing here clips: a simulated trace goes as far as it goes

    _pending = None    # (monitor input, waveform at the input rate, sample fired at, offset_s) from SimulatedOutput
    # Kept from run to run (Stop then Start, or a real input device and back), so the cells
    # carry on where they were instead of settling from rest again.
    _rng = None
    _net = None        # NetworkState, made on the first chunk
    _net_cfg = None    # the settings it was made from
    _board = None      # breadboard.BoardState, made when a probe first records
    _board_cfg = None
    _bristle = None    # bristle.BristleState, made when an input first records the neuron
    _bristle_cfg = None
    stim_starts = ()         # (before acquiring starts; _setup makes the list) having it says: this backend knows

    def _setup(self):
        if self._rng is None:
            self._rng = np.random.default_rng(0)
        if self._net is not None:
            self._net.stim = []       # a stimulus from the last run doesn't carry on
        self._pending = None
        self._stim = None             # (monitor input, waveform, position) being played
        # where each waveform sent began in the stream (s), in the order sent: exact, so a
        # stimulus can be lined up with no Stim channel recording it (protocols.Capture)
        self.stim_starts: list[float] = []
        self._tail: dict[str, np.ndarray] = {}    # per input: spike samples past the last chunk
        self._spike_log: list[tuple[float, int]] = []   # (time s, cell) of recent spikes
        self._time = 0.0

    def inject(self, monitor: str, wave: np.ndarray, rate: float, offset_s: float | None = None) -> None:
        """Play a stimulus: `wave` appears on the `monitor` input, and is injected as a
        current into the cells that the stimulus drives. `offset_s`: given for the first
        stretch played of a waveform sent, how far into that waveform it starts (s): where the
        waveform began in the stream is then kept in stim_starts."""
        fs = self.cfg.sample_rate
        t_in = np.arange(len(wave)) / rate
        t_ai = np.arange(0, len(wave) / rate, 1.0 / fs)
        w = np.interp(t_ai, t_in, wave) if len(wave) > 1 else np.asarray(wave, float)
        t0 = getattr(self, "_t0", None)        # the sample this call lands on, not the next chunk's start
        at = int(round((time.perf_counter() - t0) * fs)) if t0 is not None else None
        self._pending = (monitor, w, at, offset_s)

    def rates(self, window_s: float = 10.0) -> list[float]:
        """Each cell's firing rate over the last `window_s` seconds (spikes/s)."""
        n = len(self.cfg.sim_network.cells)
        span = min(window_s, max(self._time, 1e-9))
        counts = np.zeros(n)
        for t, c in list(self._spike_log):
            if t >= self._time - window_s and c < n:
                counts[c] += 1
        return list(counts / span)

    def _network(self) -> sim.NetworkState:
        net = self.cfg.sim_network                    # may be replaced while running
        if self._net is None:
            self._net = sim.NetworkState(net, self._rng)
        elif net is not self._net_cfg:
            self._net.configure(net)
        self._net_cfg = net
        return self._net

    def _breadboard(self, fs: float) -> bb.BoardState:
        board = self.cfg.sim_breadboard                # may be replaced while running
        if self._board is None or self._board.dt != 1.0 / fs:
            self._board = bb.BoardState(board, 1.0 / fs)
        elif board is not self._board_cfg:
            try:
                self._board.configure(board)
            except ValueError:                         # the page checks first; keep the old circuit
                pass
        self._board_cfg = board
        return self._board

    def _bristle_state(self, fs: float) -> bristle.BristleState:
        cfg = self.cfg.sim_bristle                     # may be replaced while running
        if self._bristle is None or self._bristle.dt != 1.0 / fs:
            self._bristle = bristle.BristleState(cfg, 1.0 / fs)
        elif cfg is not self._bristle_cfg:
            try:
                self._bristle.configure(cfg)
            except ValueError:                         # the page checks first; keep the old bristle
                pass
        self._bristle_cfg = cfg
        return self._bristle

    def _record(self, rec: sim.Recording, cell: sim.Cell, v_mv: np.ndarray, spikes_s: list[float],
                t: np.ndarray, fs: float) -> np.ndarray:
        """One input's trace for this chunk, from its cell's membrane potential (mV at
        the chunk's samples) and spike times (s from the chunk's start)."""
        cs = len(t)
        if rec.kind == "intracellular":
            shape = sim.intracellular_ap(cell, fs)
            trace_mv = v_mv.copy()
            tail = self._tail.get(rec.physical)
            if tail is not None:                       # an action potential from the last chunk
                m = min(cs, len(tail))
                trace_mv[:m] = tail[:m]
            nxt = None
            for ts in spikes_s:
                i = int(round(ts * fs))
                end = i + len(shape)
                if end > cs:
                    nxt = shape[cs - i:] if i < cs else shape
                trace_mv[i:min(end, cs)] = shape[:min(end, cs) - i]
            self._tail[rec.physical] = nxt
            y = rec.gain * trace_mv / 1000.0
        else:
            w, trough = sim.spike_shape(cell, fs)
            tail = self._tail.get(rec.physical)
            out = np.zeros(cs + len(w))
            if tail is not None:
                out[:len(tail)] += tail
            for ts in spikes_s:
                a = int(round(ts * fs)) - trough
                out[max(a, 0):a + len(w)] += w[max(-a, 0):]
            self._tail[rec.physical] = out[cs:].copy()
            y = out[:cs]
        return y + rec.sine_v * np.sin(2 * np.pi * rec.sine_hz * t) + rec.noise_v * self._rng.standard_normal(cs)

    def _loop(self):
        fs, cs = self.cfg.sample_rate, self.cfg.chunk_size
        idx, t0 = 0, time.perf_counter()
        self._t0 = t0
        steps_done = 0
        while not self._stop.is_set():
            net_cfg = self.cfg.sim_network
            state = self._network()
            t = (idx + np.arange(cs)) / fs
            if self._pending is not None:
                monitor, w, at, offset = self._pending
                self._pending = None
                # chunks are made one chunk ahead of real time: a fixed one-chunk delay puts
                # the stimulus mid-chunk, at the sample it was fired, instead of snapping to a chunk
                lead = min(at + cs - idx, cs) if at is not None and at + cs > idx else 0
                if offset is not None:
                    self.stim_starts.append((idx + lead) / fs - offset)
                    del self.stim_starts[:-64]
                if lead:
                    w = np.concatenate([np.zeros(lead), w])
                self._stim = (monitor, w, 0)
                state.stim = []                    # a new stimulus (or Stop) replaces the one playing
                state.stimulate(w, fs)
            # run the network up to the end of this chunk
            steps = int(round((idx + cs) / fs / sim.SIM_DT)) - steps_done
            v, spikes = state.run(max(steps, 0))
            t_net = (steps_done + np.arange(len(v))) * sim.SIM_DT
            steps_done += len(v)
            chunk_start = idx / fs
            by_cell: dict[int, list[float]] = {}
            for k, c in spikes:
                ts = t_net[k]
                by_cell.setdefault(c, []).append(ts - chunk_start)
                self._spike_log.append((ts, c))
            self._time = (idx + cs) / fs
            while self._spike_log and self._spike_log[0][0] < self._time - 30:
                self._spike_log.pop(0)
            stim = np.zeros(cs)
            if self._stim is not None:
                monitor, w, pos = self._stim
                seg = w[pos:pos + cs]
                stim[:len(seg)] = seg
                self._stim = None if pos + cs >= len(w) else (monitor, w, pos + cs)
            # breadboard probes: stepped only while one records, driven by the same stimulus
            probes = {p.input: p for p in self.cfg.sim_breadboard.probes() if p.input}
            board_v = {}
            if probes:
                tr = self._breadboard(fs).run(stim, [p.a for p in probes.values()])
                board_v = dict(zip(probes, tr))
            # the bristle's neuron: stepped only while an input records it,
            # its actuator driven by the same stimulus
            bris = self.cfg.sim_bristle
            bristle_v = self._bristle_state(fs).run(stim) if bris.input else None
            data = np.empty((len(self.cfg.channels), cs))
            for i, ch in enumerate(self.cfg.channels):
                if ch.physical == self.cfg.stim_monitor:
                    data[i] = 0.002 * self._rng.standard_normal(cs) + stim    # a clean wire
                    continue
                if bristle_v is not None and ch.physical == bris.input:
                    data[i] = bristle_v + bris.noise_v * self._rng.standard_normal(cs)
                    continue
                if ch.physical in board_v:
                    data[i] = board_v[ch.physical] + probes[ch.physical].noise_v * self._rng.standard_normal(cs)
                    continue
                rec = sim.recording_for(net_cfg, ch.physical)
                if rec.cell < 0:                                          # no cell assigned
                    data[i] = rec.noise_v * self._rng.standard_normal(cs)
                    if rec.sine_v:
                        data[i] += rec.sine_v * np.sin(2 * np.pi * rec.sine_hz * t)
                    continue
                c = min(rec.cell, len(net_cfg.cells) - 1)
                v_mv = np.interp(t, t_net, v[:, c]) if len(v) else np.full(cs, state.v[c])
                data[i] = self._record(rec, net_cfg.cells[c], v_mv, by_cell.get(c, []), t, fs)
            self._publish(Chunk(data, t, idx))
            idx += cs
            # pace to real time
            delay = t0 + idx / fs - time.perf_counter()
            if delay > 0:
                time.sleep(delay)


class NidaqmxBackend(Backend):
    """Hardware-timed continuous acquisition with NI's official `nidaqmx` package.
    All channels are in ONE task, so each scan samples every channel in order on the
    device clock (still multiplexed: ~10 us inter-channel skew, not simultaneous)."""

    def _setup(self):
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, TerminalConfiguration
        from nidaqmx.stream_readers import AnalogMultiChannelReader

        term = {"RSE": TerminalConfiguration.RSE,
                "DIFF": getattr(TerminalConfiguration, "DIFF", None)
                or getattr(TerminalConfiguration, "DIFFERENTIAL")}[self.cfg.terminal_config]
        self._task = nidaqmx.Task()
        try:
            for ch in self.cfg.channels:
                self._task.ai_channels.add_ai_voltage_chan(
                    f"{self.cfg.device}/{ch.physical}", name_to_assign_to_channel=ch.name,
                    terminal_config=term, min_val=ch.range[0], max_val=ch.range[1])
            # Host buffer: ~10 s, so a GUI hiccup doesn't overflow the 2047-sample FIFO.
            buf = int(max(10 * self.cfg.sample_rate, 10 * self.cfg.chunk_size))
            self._task.timing.cfg_samp_clk_timing(
                rate=self.cfg.sample_rate, sample_mode=AcquisitionType.CONTINUOUS,
                samps_per_chan=buf)
            self.actual_rate = self._task.timing.samp_clk_rate  # device may coerce
            # A read waits for its samples: its own length and a little more, then the device isn't
            # answering. Stop waits longer than that, so the task is closed before the next Start.
            self._read_timeout = read_seconds(self.cfg, self.actual_rate) + READ_SLACK_S
            self.stop_wait_s = max(STOP_WAIT_S, self._read_timeout + 1.0)
            self._reader = AnalogMultiChannelReader(self._task.in_stream)
            self._task.start()
        except Exception:
            self._task.close()
            raise

    def _loop(self):
        n, cs, idx = len(self.cfg.channels), self.cfg.chunk_size, 0
        while not self._stop.is_set():
            data = np.empty((n, cs))
            # Blocks until cs samples/channel are available. Overflow raises DaqError -200279,
            # and a device that stops sending -200284: either ends the run and is shown in the
            # GUI (error_text).
            self._reader.read_many_sample(data, number_of_samples_per_channel=cs, timeout=self._read_timeout)
            t = (idx + np.arange(cs)) / self.actual_rate
            self._publish(Chunk(data, t, idx))
            idx += cs

    def _teardown(self):
        try:
            self._task.stop()       # (raises if the device has gone: unplugged mid-run)
        finally:
            self._task.close()      # always: a task left open keeps the device reserved


class MultiChannelIOBackend(Backend):
    """Adapter for sjfleming/MultiChannelIO. SOFTWARE-TIMED polling:
    every sample is a separate start/read/stop per channel, so the rate is whatever
    the USB round-trips allow, with jitter, and channels are not sampled together.
    Timestamps are recorded per scan; `actual_rate` reports what was achieved."""

    hardware_timed = False

    def _setup(self):
        try:
            from MultiChannelIO import MultiChannelIO
        except ImportError as e:
            raise ImportError("MultiChannelIO.py not importable. Clone sjfleming/MultiChannelIO "
                              "and add it to PYTHONPATH (see README).") from e
        dev = self.cfg.device
        self._names = [f"{dev}/{ch.physical}" for ch in self.cfg.channels]
        # Override the library defaults: scaling would otherwise be x100,
        # reset=True would zero your outputs, and the DO line defaults to Dev1.
        self._daq = MultiChannelIO(
            self._names, [], digitalChannels=[f"/{dev}/port0/line0"],
            scalings=[1.0] * len(self._names),
            limit=[tuple(ch.range) for ch in self.cfg.channels],
            reset=False)
        self._daq.configure()
        self.actual_rate = float("nan")

    def _loop(self):
        n, cs, fs = len(self._names), self.cfg.chunk_size, self.cfg.sample_rate
        period, idx = 1.0 / fs, 0
        t0 = time.perf_counter()
        next_t = t0
        data, ts = np.empty((n, cs)), np.empty(cs)
        k = 0
        while not self._stop.is_set():
            ts[k] = time.perf_counter() - t0
            for i, name in enumerate(self._names):
                data[i, k] = self._daq.read(name, 1)
            k += 1
            if k == cs:
                self.actual_rate = (cs - 1) / (ts[-1] - ts[0]) if ts[-1] > ts[0] else float("nan")
                self._publish(Chunk(data.copy(), ts.copy(), idx))
                idx += cs
                k = 0
            next_t += period
            delay = next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.perf_counter()  # behind: don't burst to catch up

    def _teardown(self):
        from PyDAQmx.DAQmxFunctions import DAQmxClearTask  # library never clears its tasks
        for handles in (self._daq.inputTaskHandles, self._daq.outputTaskHandles,
                        self._daq.digitalTaskHandles):
            for h in handles.values():
                DAQmxClearTask(h)


BACKENDS = {"nidaqmx": NidaqmxBackend, "multichannelio": MultiChannelIOBackend,
            "simulated": SimulatedBackend}


_DAQ = {"started": False, "done": threading.Event(), "error": ""}


def preload_daq() -> None:
    """Load the NI-DAQmx driver in the background, once, so the first switch to the NI DAQ
    doesn't wait for it (and daq_devices can answer without blocking)."""
    if _DAQ["started"]:
        return
    _DAQ["started"] = True

    def run():
        try:
            import nidaqmx.system
            nidaqmx.system.System.local().devices.device_names
        except Exception as e:
            _DAQ["error"] = str(e) or type(e).__name__
        finally:
            _DAQ["done"].set()
    threading.Thread(target=run, daemon=True, name="daq-preload").start()


def daq_devices(wait_s: float = 0.0) -> list[str] | None:
    """The NI DAQs plugged in now, [] if none (or no driver), None while the driver is still
    loading. Quick once it has loaded. wait_s: give a driver that is loading this long to
    finish first."""
    if wait_s and _DAQ["started"]:
        _DAQ["done"].wait(wait_s)
    if not _DAQ["done"].is_set():
        return None
    if _DAQ["error"]:
        return []
    try:
        import nidaqmx.system
        return list(nidaqmx.system.System.local().devices.device_names)
    except Exception:
        return []


def daq_device(name: str, wait_s: float = 0.0) -> str:
    """The NI DAQ to use where a setup names `name`: that one if it's plugged in, or if the
    driver can't say what is (still loading, or nothing found: the error then names it).
    Otherwise the one that is there (the first, of several). Windows calls a second unit Dev2,
    and a setup never says so: it names Dev1 without anyone having chosen it. wait_s: as
    daq_devices."""
    found = daq_devices(wait_s) or []
    return name if name in found or not found else found[0]


# -- a device's errors, in plain words -----------------------------------------------------------
# NI-DAQmx's own messages run to a paragraph. These are the ones a class meets, by the driver's
# status code, each as what happened and what to do; error_text puts the driver's first line
# under it, so nothing is hidden.
_LOST = ("The NI DAQ stopped answering. Check that its USB cable is pushed in at both ends, "
         "then try again.")
_NOT_FOUND = "No NI DAQ was found. Plug in its USB cable, wait a few seconds, then try again."
_IN_USE = ("The NI DAQ is in use by another program or another Newt window. Close it there, "
           "then try again.")
_BEHIND_IN = ("The computer fell behind the NI DAQ and samples were lost, so acquiring stopped. "
              "Close other programs, or lower the sampling rate or the number of channels, then try again.")
_BEHIND_OUT = ("The computer fell behind the NI DAQ while it was sending the stimulus, so the output "
               "stopped. Close other programs, then send it again.")
DAQ_ERRORS = {
    -50405: _LOST,            # the USB transfer was aborted: unplugged mid-run
    -200284: _LOST,           # the samples asked for didn't come in time
    -201003: _NOT_FOUND,      # the device cannot be accessed
    -200220: _NOT_FOUND,      # no device of that name
    -50103: _IN_USE,          # the resource is reserved
    -200022: _IN_USE,         # reserved by a different task
    -200279: _BEHIND_IN,      # samples overwritten before they were read
    -200361: _BEHIND_IN,      # the device's own memory overflowed
    -200621: _BEHIND_OUT,     # the device's own memory ran dry
    -200018: _BEHIND_OUT,     # a sample was due before it arrived
    -200290: _BEHIND_OUT,     # stopped, so old samples weren't sent again
}
NO_DAQ_DRIVER = ("NI's driver for the NI DAQ (NI-DAQmx, from ni.com) isn't installed on this computer, "
                 "so the NI DAQ can't be used here.")


def _daq_code(e: BaseException) -> int | None:
    """The NI-DAQmx status code of an error, if it has one: nidaqmx's DaqError carries it, and
    its message ends with it ("Status Code: -200279")."""
    code = getattr(e, "error_code", None)
    if isinstance(code, int):
        return int(code)
    found = re.search(r"Status Code:\s*(-?\d+)", str(e))
    return int(found.group(1)) if found else None


def first_line(e: BaseException) -> str:
    """An error in a line: its message's first line (a driver's runs to a paragraph), or what
    kind of error it is, if it has no message."""
    return (str(e).strip().splitlines() or [type(e).__name__])[0]


def error_text(e: BaseException, brief: bool = False) -> str:
    """An error from a device, as a student reads it. For the NI-DAQmx errors a class meets
    (DAQ_ERRORS, or no driver): what happened and what to do, then the driver's own first
    line and code. Any other error: its own first line. brief: the plain sentence alone, for
    a status line."""
    own = first_line(e)
    code = _daq_code(e)
    if ((isinstance(e, ImportError) and "nidaqmx" in str(e))
            or type(e).__name__ in ("DaqNotFoundError", "DaqNotSupportedError")):
        plain = NO_DAQ_DRIVER
    else:
        plain = DAQ_ERRORS.get(code)
    if plain is None:
        return own
    if brief:
        return plain
    return f"{plain}\n\nDetails: {own}" + (f" (NI-DAQmx error {code})" if code is not None else "")


def make_backend(cfg: Config) -> Backend:
    if cfg.backend == "audio":
        from .audio import AudioBackend          # imported here: it needs Backend from this module
        return AudioBackend(cfg)
    return BACKENDS[cfg.backend](cfg)
