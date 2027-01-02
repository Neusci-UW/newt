"""Write acquired chunks to HDF5 on a background thread (the layout is in trialfile.py).

File layout:
  /raw_volts   (n_channels, N) float32   -- unscaled ADC volts
  /t           (N,) float64              -- only for software-timed backends
  /comments    compound(t, sample_index, text)
  attrs: sample_rate, hardware_timed, device, backend, start_time,
         channel_names, physical, units, scale, offset, colors, input_range
         (colors are display-only and may be changed later)
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from .backends import Backend, Chunk
from .config import read_seconds
from .trialfile import COMMENT_DT, decode_comments, write_comments_dataset

FLUSH_S = 2.0       # what's recorded goes to the file this often: a crash loses at most this much
LINE_UP_S = 0.25    # a waveform sent begins in the stream within this of when it was sent (and a read)
_WAKE = object()    # on the writer's queue: run what _later queued


def _trial_attrs(f: h5py.File, backend: Backend) -> None:
    """What every trial says about how it was recorded."""
    cfg = backend.cfg
    a = f.attrs
    a["sample_rate"] = backend.actual_rate
    a["hardware_timed"] = backend.hardware_timed
    a["device"], a["backend"] = cfg.device, cfg.backend
    a["terminal_config"] = cfg.terminal_config
    a["start_time"] = datetime.now().isoformat()
    a["label"] = ""        # the Series name, put over this when one is typed (no label at all: an older trial)
    board = board_parts(cfg)
    if board:                                     # the breadboard it was recorded from: its parts' values
        a["board"] = json.dumps(board)
    a["channel_names"] = [c.name for c in cfg.channels]
    a["physical"] = [c.physical for c in cfg.channels]
    a["units"] = [c.units for c in cfg.channels]
    a["scale"] = [c.scale for c in cfg.channels]
    a["offset"] = [c.offset for c in cfg.channels]
    a["colors"] = [c.color for c in cfg.channels]
    limits = backend.limits()
    if limits:                                    # so a trial opened later can say it touched the limit
        a["input_range"] = np.asarray(limits, float).reshape(-1, 2)


def board_parts(cfg) -> list[dict]:
    """The simulated breadboard's parts, [{kind, value, r_s}], when a probe records from it (else [])."""
    board = getattr(cfg, "sim_breadboard", None)
    if cfg.backend != "simulated" or board is None or not any(p.kind == "probe" and p.input for p in board.parts):
        return []
    return [{"kind": p.kind, "value": float(p.value), "r_s": float(p.r_s)} for p in board.parts if p.kind != "probe"]


def write_trial(path: str | Path, backend: Backend, raw: np.ndarray, rate: float,
                attrs: dict | None = None, comments: list[dict] = ()) -> Path:
    """A whole trial in one go, in the same form Recorder writes as it goes: `raw`
    (channels, samples) volts at `rate`, e.g. one stimulus's window from a protocol."""
    path = Path(path)
    raw = np.asarray(raw, np.float32)
    with h5py.File(path, "w") as f:
        f.create_dataset("raw_volts", data=raw, maxshape=(raw.shape[0], None),
                         chunks=(raw.shape[0], max(1, min(raw.shape[1], 1024))))
        if not backend.hardware_timed:
            f.create_dataset("t", data=np.arange(raw.shape[1]) / rate, maxshape=(None,))
        f.create_dataset("comments", shape=(0,), maxshape=(None,), dtype=COMMENT_DT)
        _trial_attrs(f, backend)
        f.attrs["sample_rate"] = rate
        for k, v in (attrs or {}).items():
            f.attrs[k] = v
        if comments:
            write_comments_dataset(f, list(comments))
    return path


class Recorder:
    def __init__(self, backend: Backend):
        self.backend = backend
        self.cfg = backend.cfg
        self._q = backend.subscribe()
        self._lock = threading.Lock()
        self._file: h5py.File | None = None
        self.path: Path | None = None
        # why the trial ended by itself: its file couldn't be written (the disk is full, its
        # drive has gone). For the GUI, which says so and takes it (_failed)
        self.error: BaseException | None = None
        self.samples_written = 0
        # the trial's newest saved sample: (stream time, samples saved with it). One tuple, set at
        # once, so the GUI thread never pairs one read's time with another's sample number
        self._newest: tuple[float, int] | None = None
        self.last_t = 0.0
        self.last_index = 0
        self._flushed = 0.0                     # when the file was last flushed (time.monotonic)
        # stimuli noted whose exact start the backend hasn't given yet (add_stimulus's `known`)
        self._known = None
        self._waiting: list[tuple[int, float]] = []   # (which note, latest sample as it was sent)
        self.last_comment: dict | None = None   # the latest add_comment, as get_comments has it
        self._sent: list[str] = []          # the trial's stimulus notes, each kept as its JSON (_write_sent)
        self._jobs: deque = deque()         # (file, job): writes asked for by the GUI thread (_later)
        self._began_last = float("-inf")              # the last start a note took
        self._thread = threading.Thread(target=self._consume, daemon=True, name="daq-rec")
        self._thread.start()

    @property
    def recording(self) -> bool:
        return self._file is not None

    def rebind(self, backend: Backend) -> None:
        """Record from another backend (the input device changed). Not while recording."""
        self.backend.unsubscribe(self._q)
        backend.subscribe(self._q)              # the same queue: the writer thread keeps reading it
        self.backend, self.cfg = backend, backend.cfg

    def start(self, path: str | Path | None = None) -> Path:
        cfg = self.cfg
        if path is None:
            Path(cfg.data_dir).mkdir(parents=True, exist_ok=True)
            path = Path(cfg.data_dir) / datetime.now().strftime("rec_%Y%m%d_%H%M%S.h5")
        n = len(cfg.channels)
        f = h5py.File(path, "w")
        try:
            f.create_dataset("raw_volts", shape=(n, 0), maxshape=(n, None), dtype="f4",
                             chunks=(n, max(1024, cfg.chunk_size)))
            if not self.backend.hardware_timed:
                f.create_dataset("t", shape=(0,), maxshape=(None,), dtype="f8", chunks=(4096,))
            f.create_dataset("comments", shape=(0,), maxshape=(None,), dtype=COMMENT_DT)
            _trial_attrs(f, self.backend)
            f.flush()                           # a whole file from the start: it opens even if the program dies now
        except Exception:
            # no room for even an empty trial (the disk): the half-made file isn't left in the
            # session, where it wouldn't open, and the caller says why (it raises, as a file
            # that can't be made at all does)
            try:
                f.close()
            except Exception:
                pass
            try:
                Path(path).unlink()
            except OSError:
                pass
            raise
        with self._lock:
            self.error = None
            self.samples_written = 0
            self._t_offset = None
            self._newest = None
            self._waiting, self._began_last = [], float("-inf")
            self._sent = []
            self._flushed = time.monotonic()
            self._file, self.path = f, Path(path)
        return self.path

    def close(self) -> None:
        """Stop recording and end the writer thread (call before the program exits)."""
        self.stop()
        self._q.put(None)
        self._thread.join(timeout=5)

    def stop(self) -> None:
        with self._lock:
            try:
                self._run_jobs()                # what was typed or sent just before: kept
                if self._file is not None:
                    self._line_up()
                    if not self.backend.hardware_timed:
                        self._file.attrs["sample_rate"] = self.backend.actual_rate
                    self._file.close()
                    self._file = None
            except Exception as e:              # (the disk, as it can fail the writer: _failed)
                self._failed(e)

    def _failed(self, e: BaseException) -> None:
        """(With the lock.) The trial's file can't be written any more: the trial ends here, with
        what reached the file (at most FLUSH_S is lost), and `error` says why. The writer thread
        carries on, for the next trial."""
        self.error = e
        f, self._file = self._file, None
        self._jobs.clear()
        try:
            if f is not None:
                f.close()
        except Exception:
            pass

    def set_colors(self, colors: list[str]) -> None:
        """Update the colors of the trial being recorded (display metadata only)."""
        with self._lock:
            if self._file is not None:
                self._file.attrs["colors"] = list(colors)
                self._file.flush()

    @property
    def trial_started(self) -> bool:
        """True once the first sample of the current trial has arrived."""
        return self._t_offset is not None

    @property
    def trial_start(self) -> float:
        """Stream time (s) of the first sample of the current or last trial."""
        return self._t_offset or 0.0

    def set_attr(self, key: str, value) -> None:
        """Store extra information with the trial being recorded (e.g. a trial protocol)."""
        with self._lock:
            if self._file is not None:
                self._file.attrs[key] = value
                self._file.flush()

    def add_stimulus(self, settings: dict, rate: float, output: str = "", second: dict | None = None,
                     known=None, sent_at: float | None = None) -> None:
        """Save what was just sent with the trial being recorded, at the latest acquired
        sample, so analysis can line up the known waveform with the recording. `second`
        is what went to the other output at the same time: {"output", "settings"}.

        The note says how its time was found, "timed": "sent" (the latest acquired sample,
        only good to about a read: "within", s), "exact" (the backend's own start, or found on
        the stimulus channel) or "matched" (lined up on another channel's response, "on": its
        name; stimwindows). The DataPad says so when it isn't exact (padmodel.timing).

        `known`: a function giving
        the stream times (s) at which the backend says the waveforms sent began, if it knows
        (simulated, as protocols.Capture's): the note's time becomes this one's, exact, once
        the backend gives it (see _line_up). `sent_at`: the latest acquired sample just before
        it was sent (stream time, s), to find it by."""
        if self._file is None:
            return
        last = self.last_t                      # (as it is now, not when the writer gets to it)
        entry = {"t": last - (self._t_offset or 0.0), "rate": rate, "settings": settings,
                 "timed": "sent", "within": read_seconds(self.cfg)}
        if output:
            entry["output"] = output
        if second:
            entry["second"] = second
        note, at = json.dumps(entry), last if sent_at is None else float(sent_at)

        def write():
            self._sent.append(note)
            self._write_sent()
            self._file.flush()
            if known is not None:
                self._known = known
                self._waiting.append((len(self._sent) - 1, at))
        self._later(write)

    def _later(self, job) -> None:
        """Have the writer thread do `job()` (with the lock, this trial's file open), so the GUI
        thread never waits on the file: a flush can take a while on a slow disk, and h5py lets
        one thread in at a time. Run after the samples already queued, or when the trial stops."""
        if self._file is not None:
            self._jobs.append((self._file, job))
            self._q.put(_WAKE)

    def _run_jobs(self) -> None:
        """(With the lock.) What _later queued, in order (a job for a trial that has closed: dropped)."""
        while self._jobs:
            f, job = self._jobs.popleft()
            if f is self._file:
                job()

    def _write_sent(self) -> None:
        """(With the lock, the file open.) The trial's stimulus notes into its "stimuli" attribute.
        Each is kept encoded, so a long session doesn't decode and encode them all again on the
        GUI thread with every stimulus sent."""
        self._file.attrs["stimuli"] = "[" + ", ".join(self._sent) + "]"

    def _line_up(self) -> None:
        """(With the lock, the file open.) Notes waiting for where the backend says their
        stimulus began get it as their time: the first start after the one the note before
        took, from a read before the stimulus was sent to LINE_UP_S after (and not past when
        the next was sent). One the backend never gives keeps the latest acquired sample."""
        if not self._waiting or self._t_offset is None:
            return
        read_s = read_seconds(self.cfg)
        starts = sorted(self._known())
        changed, keep = False, []
        for n, (k, at) in enumerate(self._waiting):
            hi = at + LINE_UP_S + read_s
            if n + 1 < len(self._waiting):
                hi = min(hi, self._waiting[n + 1][1])
            got = [t for t in starts if t > self._began_last and at - read_s <= t < hi]
            if not got:
                keep.append((k, at))
                continue
            self._began_last, keep = got[0], []          # (one before it still waiting: never given)
            if k < len(self._sent):
                note = json.loads(self._sent[k])
                note["t"], note["timed"] = got[0] - self._t_offset, "exact"
                note.pop("within", None)
                self._sent[k], changed = json.dumps(note), True
        self._waiting = keep
        if changed:
            self._write_sent()

    def get_comments(self) -> list[dict]:
        """Comments of the trial being recorded, as [{t, sample_index, text}]."""
        with self._lock:
            self._run_jobs()                    # (with any still waiting for the writer)
            if self._file is None:
                return []
            return decode_comments(self._file["comments"][:])

    def set_comments(self, comments: list[dict]) -> None:
        """Replace the comments of the trial being recorded (edit or delete)."""
        with self._lock:
            self._run_jobs()
            if self._file is not None:
                write_comments_dataset(self._file, comments)
                self._file.flush()

    def add_comment(self, text: str) -> float:
        """Comment at the trial's newest saved sample (its start, if none is saved yet).
        Returns its stream time (s)."""
        newest = self._newest                   # (read once: the writer thread replaces it)
        last = self.last_t if newest is None or self._file is None else newest[0]
        if self._file is not None:
            row = (0.0, 0, text) if newest is None else (last - self._t_offset, newest[1], text)
            # as get_comments gives it, so the Comments panel adds a row without reading them all
            self.last_comment = {"t": float(row[0]), "sample_index": int(row[1]), "text": text}

            def write():
                ds = self._file["comments"]
                ds.resize((ds.shape[0] + 1,))
                ds[-1] = row
                self._file.flush()
            self._later(write)
        return last

    def _consume(self):
        while True:
            chunk: Chunk | None = self._q.get()
            if chunk is None:   # sent by close()
                return
            if chunk is _WAKE:
                with self._lock:
                    try:
                        self._run_jobs()
                    except Exception as e:
                        self._failed(e)
                continue
            self.last_t, self.last_index = float(chunk.t[-1]), chunk.start_index
            with self._lock:
                if self._file is None:
                    continue
                try:
                    self._write(chunk)
                except Exception as e:          # the disk is full, or its drive has gone: said in the GUI,
                    self._failed(e)             # and this thread lives on (it used to end here, in silence)

    def _write(self, chunk: Chunk) -> None:
        """(With the lock, the file open.) One read onto the end of the trial."""
        if self._t_offset is None:
            self._t_offset = float(chunk.t[0])
        ds = self._file["raw_volts"]
        n0, k = ds.shape[1], chunk.data.shape[1]
        ds.resize((ds.shape[0], n0 + k))
        ds[:, n0:] = chunk.data
        if "t" in self._file:
            tds = self._file["t"]
            tds.resize((n0 + k,))
            tds[n0:] = chunk.t - self._t_offset
        self.samples_written = n0 + k
        self._newest = (float(chunk.t[-1]), n0 + k)
        self._line_up()
        now = time.monotonic()
        if now - self._flushed >= FLUSH_S:      # on this thread, not the GUI's: a few chunks to the system
            self._file.flush()
            self._flushed = now
