"""The DAQ bridge: the NI USB-6003 for Newt's JavaScript version (python -m newt.web.js --daq).

A browser can't load NI's driver, so this serves the device to the JavaScript engine
(static/engine/backends.js is the other end) over a WebSocket on the pages' own address,
ws://127.0.0.1:PORT/daq. It records and stimulates with what the Python version does:
backends.NidaqmxBackend (every input in one task, on the device's clock) and
stimout.NidaqmxOutput (each stimulus one finite, hardware-timed task). Nothing here times a
sample: DAQmx does, and the bridge passes each read on as it arrives.

Over the socket (numbers little-endian):
  text, from the engine    JSON {"id", "cmd", ...}, answered {"id", ...} or {"id", "problem"}:
      devices              {"devices": the NI DAQs plugged in (null while the driver loads),
                            "use": the one used, "error": why the driver didn't load}
      start {cfg}          {"run", "actual_rate", "device"}, then that run's reads
      stop                 acquiring stops
      fire {seq, rate, channels, n}
                           a stimulus: its samples are the next binary message; answered as it starts
      stim_stop            the stimulus stops, and both outputs go to 0 V
      zero                 both outputs to 0 V
  text, unasked            {"event": "stim_started", "fire": seq, "ago": s}   the output's clock started
                           {"event": "stim_done", "fire": seq, "error"}
                           {"event": "ai_error", "run", "error"}              acquiring ended by itself
  binary, to the engine    one read: u32 run, u32 channels, u32 samples per channel, f64 index of
                           its first sample, then f32[channels × samples] volts, a row per channel
  binary, from the engine  a stimulus: f32[outputs × n] volts, a row per output

There is one device: while one Newt window acquires or stimulates, another is told so. When
a window goes (closed, reloaded) or this stops, acquiring stops and the outputs go to 0 V.
Only this computer's own Newt page is let in (the request's Origin is checked): any other
web page open in the browser could otherwise drive the outputs.
"""
from __future__ import annotations

import base64
import hashlib
import json
import queue
import socket
import struct
import threading
import time
import warnings
from urllib.parse import urlsplit

import numpy as np

from .. import backends
from .. import config as cfgmod
from ..config import Channel, Config
from ..stim import AO_CHANNELS
from ..stimout import NidaqmxOutput

PATH = "/daq"
MAX_SAMPLES = 20_000_000        # per output: the most a whole protocol is sent as (protocolrunner.FULL_MAX_SAMPLES)
MAX_OUT_RATE = 5000.0           # S/s per output (USB-6003)
MAX_OUT_V = 10.0
MAX_MESSAGE = 4 * len(AO_CHANNELS) * MAX_SAMPLES + 4096      # bytes
BEHIND_S = 30.0                 # reads the page hasn't taken are kept this long, then the run ends
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"               # RFC 6455
IN_USE = "The NI DAQ is in use by another Newt window: stop it there, or close that window, first."


NO_DRIVER = ("NI's nidaqmx package isn't installed on this computer: pip install nidaqmx, "
             "with NI-DAQmx from ni.com.")


def first_line(e: BaseException) -> str:
    """An error in a line (DAQmx's run to a paragraph)."""
    if isinstance(e, ImportError) and "nidaqmx" in str(e):
        return NO_DRIVER
    return (str(e).strip().splitlines() or [type(e).__name__])[0]


# ---------------------------------------------------------------- the WebSocket
class Closed(Exception):
    """The page has gone."""


class Socket:
    """A WebSocket connection (RFC 6455), as much of one as the bridge needs: whole text and
    binary messages both ways, pings answered, no extensions."""

    def __init__(self, conn: socket.socket, rfile):
        self.conn, self.rfile = conn, rfile
        self._lock = threading.Lock()       # a read, an answer and an event may all be sent at once
        self.closed = False

    def send(self, data: str | bytes) -> None:
        if isinstance(data, str):
            self._frame(1, data.encode())
        else:
            self._frame(2, data)

    def _frame(self, op: int, payload: bytes) -> None:
        n = len(payload)
        if n < 126:
            head = struct.pack("!BB", 0x80 | op, n)
        elif n < 65536:
            head = struct.pack("!BBH", 0x80 | op, 126, n)
        else:
            head = struct.pack("!BBQ", 0x80 | op, 127, n)
        with self._lock:
            if self.closed:
                raise Closed
            try:
                self.conn.sendall(head + payload)
            except OSError as e:
                self.closed = True
                raise Closed from e

    def _read(self, n: int) -> bytes:
        try:
            data = self.rfile.read(n) if n else b""
        except (OSError, ValueError) as e:
            raise Closed from e
        if len(data) < n:
            raise Closed
        return data

    def recv(self) -> str | bytes:
        """The next message: text as str, binary as bytes. Raises Closed when it's over."""
        parts, text = [], False
        while True:
            b0, b1 = self._read(2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            if n > MAX_MESSAGE:
                raise Closed
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask is not None:
                data = _unmask(data, mask)
            if op == 8:                         # close
                raise Closed
            if op == 9:                         # ping
                self._frame(10, data)
                continue
            if op == 10:                        # pong
                continue
            if op in (1, 2):
                parts, text = [], op == 1
            parts.append(data)
            if fin:
                whole = parts[0] if len(parts) == 1 else b"".join(parts)
                return whole.decode() if text else whole

    def close(self) -> None:
        self.closed = True
        try:
            self.conn.shutdown(socket.SHUT_RDWR)        # (a read waiting on it ends)
        except OSError:
            pass


def _unmask(data: bytes, mask: bytes) -> bytes:
    """A browser's frame as it was before the browser masked it (4 bytes, over and over)."""
    n = len(data)
    if n < 64:
        return bytes(b ^ mask[i & 3] for i, b in enumerate(data))
    a = np.frombuffer(data + bytes(-n % 4), "<u4") ^ np.frombuffer(mask, "<u4")[0]
    return a.tobytes()[:n]


def _own_page(headers) -> bool:
    """Asked for by the page this server gave out, on this computer."""
    host = headers.get("Host", "")
    return (headers.get("Origin", "") == f"http://{host}"
            and urlsplit(f"//{host}").hostname in ("127.0.0.1", "localhost", "::1"))


# ---------------------------------------------------------------- the device
class _Reads(queue.Queue):
    """The reads waiting to go to the page. If the page stops taking them (a frozen tab),
    those past `cap` are dropped instead of kept for ever, and the run ends saying so."""

    def __init__(self, cap: int):
        super().__init__()
        self.cap, self.lost = cap, False

    def put(self, item, *a, **k):
        if self.lost or self.qsize() >= self.cap:
            self.lost = True
            return
        super().put(item)


class Session:
    """One Newt window's use of the device."""

    def __init__(self, bridge: "Bridge", sock: Socket):
        self.bridge, self.sock = bridge, sock
        self.cfg = Config(backend="nidaqmx")        # the output's (its device is set as it's used)
        self.backend: backends.NidaqmxBackend | None = None
        self.output = NidaqmxOutput(self.cfg)
        self.run = 0                                # counts the starts: a read says which it's from
        self._pump: threading.Thread | None = None
        self._watch: threading.Thread | None = None
        self._pending: dict | None = None           # a fire whose samples haven't come yet
        self._out_used = False                      # an output may be off 0 V
        self._closing = threading.Lock()
        self._closed = False

    # -- the conversation -------------------------------------------------------------
    def serve(self) -> None:
        try:
            while True:
                msg = self.sock.recv()
                if isinstance(msg, bytes):
                    self._samples(msg)
                    continue
                m = json.loads(msg)
                handler = {"devices": self._devices, "start": self._start, "stop": self._stop, "fire": self._fire,
                           "stim_stop": self._stim_stop, "zero": self._zero}.get(m.get("cmd"))
                try:
                    if handler is None:
                        raise ValueError(f"Unknown command {m.get('cmd')!r}")
                    out = handler(m)
                except Exception as e:          # said on the page
                    out = {"problem": first_line(e)}
                if out is not None:
                    after = out.pop("after", None)
                    self._say({"id": m.get("id"), **out})
                    if after is not None:
                        after()
        except (Closed, ValueError):            # (ValueError: not JSON, so not Newt's page)
            pass
        finally:
            self.close()

    def _say(self, d: dict) -> None:
        self.sock.send(json.dumps(d))

    def _event(self, **d) -> None:
        try:
            self._say(d)
        except Closed:
            pass

    @property
    def active(self) -> bool:
        return bool((self.backend is not None and self.backend.running) or self.output.busy)

    def close(self) -> None:
        """The window went, or the bridge is stopping: nothing is left running or off 0 V."""
        with self._closing:
            if self._closed:
                return
            self._closed = True
        self.sock.close()
        self._stop_ai()
        if self._out_used or self.output.busy:
            self.output.stop()
        self.bridge.release(self)

    # -- the inputs -------------------------------------------------------------------
    def _devices(self, m: dict) -> dict:
        return self.bridge.found()

    def _start(self, m: dict) -> dict:
        d = m.get("cfg") or {}
        rate = float(d["sample_rate"])
        chans = [Channel(str(c["physical"]), str(c.get("name") or c["physical"]),
                         range=tuple(float(v) for v in c.get("range") or cfgmod.USB6003_RANGE))
                 for c in d.get("channels") or []]
        if not chans:
            raise ValueError("No channels are on.")
        cfg = Config(backend="nidaqmx", device=self.bridge.device(), sample_rate=rate,
                     chunk_size=max(1, int(d.get("chunk_size") or cfgmod.auto_chunk_size(rate))),
                     terminal_config=str(d.get("terminal_config", "RSE")), channels=chans)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cfgmod.validate(cfg)
        self._stop_ai()
        self.bridge.claim(self)
        backend = backends.NidaqmxBackend(cfg)
        reads = _Reads(max(4, int(BEHIND_S * rate / cfg.chunk_size)))
        backend.subscribe(reads)
        backend.start()                             # a setup the device refuses raises here
        self.backend, self.run = backend, self.run + 1
        run = self.run

        def pump():                                 # (after the answer, so the answer is ahead of its reads)
            self._pump = threading.Thread(target=self._send_reads, args=(backend, reads, run), daemon=True,
                                          name="daq-bridge-reads")
            self._pump.start()
        return {"run": run, "actual_rate": float(backend.actual_rate), "device": cfg.device, "after": pump}

    def _send_reads(self, backend, reads: _Reads, run: int) -> None:
        n = len(backend.cfg.channels)
        try:
            while not reads.lost:
                try:
                    c = reads.get(timeout=0.1)
                except queue.Empty:
                    if not backend.running:         # stopped, or it ended by itself
                        break
                    continue
                self.sock.send(struct.pack("<IIId", run, n, c.data.shape[1], c.start_index)
                               + c.data.astype("<f4").tobytes())
        except Closed:
            return
        why = ""
        if reads.lost:
            backend.stop()
            why = f"Newt's page fell more than {BEHIND_S:g} s behind the DAQ, so acquiring stopped."
        elif backend.error is not None:
            why = first_line(backend.error)
        if why and run == self.run:
            self._event(event="ai_error", run=run, error=why)

    def _stop_ai(self) -> None:
        backend, self.backend = self.backend, None
        if backend is not None:
            backend.stop()
        pump, self._pump = self._pump, None
        if pump is not None and pump is not threading.current_thread():
            pump.join(timeout=5)

    def _stop(self, m: dict) -> dict:
        self._stop_ai()
        return {}

    # -- the outputs ------------------------------------------------------------------
    def _fire(self, m: dict) -> None:
        """A stimulus is coming: its samples are the next binary message, and answer this."""
        self._pending = m
        return None

    def _samples(self, data: bytes) -> None:
        m, self._pending = self._pending, None
        if m is None:
            return
        try:
            seq = self._send_stimulus(m, data)
        except Exception as e:
            self._say({"id": m.get("id"), "problem": first_line(e)})
            return
        self._say({"id": m.get("id")})
        self._watch = threading.Thread(target=self._watch_stimulus, args=(seq,), daemon=True, name="daq-bridge-stim")
        self._watch.start()

    def _send_stimulus(self, m: dict, data: bytes):
        rate, n = float(m["rate"]), int(m["n"])
        channels = [str(c) for c in m["channels"]]
        if not channels or len(set(channels)) != len(channels) or not set(channels) <= set(AO_CHANNELS):
            raise ValueError(f"A stimulus goes to {' or '.join(AO_CHANNELS)}.")
        if not 0 < rate <= MAX_OUT_RATE:
            raise ValueError(f"The output rate must be between 0 and {MAX_OUT_RATE:,.0f} S/s (USB-6003 limit).")
        if not 0 <= n <= MAX_SAMPLES or len(data) != 4 * n * len(channels):
            raise ValueError("The stimulus didn't arrive whole.")
        wave = np.frombuffer(data, "<f4").astype(float)
        if n and not float(np.nanmax(np.abs(wave))) <= MAX_OUT_V + 1e-6:      # (NaN fails this too)
            raise ValueError(f"A stimulus stays within ±{MAX_OUT_V:g} V.")
        if self.output.busy:
            raise RuntimeError("The previous stimulus is still running.")
        if self._watch is not None:                 # the last one's done: let it be said before this one's
            self._watch.join(timeout=2)
        self.bridge.claim(self)
        self.cfg.device = self.bridge.device()
        self._out_used = True
        self.output.fire(wave.reshape(len(channels), n) if len(channels) > 1 else wave, rate, channels)
        return m.get("seq")

    def _watch_stimulus(self, seq) -> None:
        """Say when the output's clock starts (a long protocol takes a while to write), and when it's done."""
        out, told = self.output, False
        while out.busy:
            if not told and out.started_at is not None:
                told = True
                self._event(event="stim_started", fire=seq, ago=time.monotonic() - out.started_at)
            time.sleep(0.002)
        if not told and out.started_at is not None:
            self._event(event="stim_started", fire=seq, ago=time.monotonic() - out.started_at)
        self._event(event="stim_done", fire=seq, error=first_line(out.error) if out.error is not None else "")

    def _stim_stop(self, m: dict) -> dict:
        self._pending = None
        if self._out_used or self.output.busy:
            self.output.stop()                      # (waits for it, then both outputs to 0 V)
            watch, self._watch = self._watch, None
            if watch is not None:
                watch.join(timeout=2)
            self._out_used = False
            err, self.output.error = self.output.error, None
            if err is not None:                     # (couldn't set them to 0 V: said once)
                raise err
        return {}

    def _zero(self, m: dict) -> dict:
        self.cfg.device = self.bridge.device()
        self.output.zero()
        return {}


class Bridge:
    """The device, for the windows that ask for it. `name`: the NI DAQ to use ("" picks)."""

    def __init__(self, name: str = ""):
        self.name = name
        self._lock = threading.Lock()
        self._owner: Session | None = None
        self._sessions: set[Session] = set()
        backends.preload_daq()                      # (on a thread of its own: the driver takes a while)

    def device(self) -> str:
        """The NI DAQ used: the one named, else Dev1 if it's there (or nothing is), else the first found."""
        if self.name:
            return self.name
        found = backends.daq_devices() or []
        return "Dev1" if "Dev1" in found or not found else found[0]

    def found(self) -> dict:
        return {"devices": backends.daq_devices(), "use": self.device(), "error": backends._DAQ["error"]}

    def claim(self, session: Session) -> None:
        with self._lock:
            other = self._owner
            if other is not None and other is not session and other.active:
                raise RuntimeError(IN_USE)
            self._owner = session

    def release(self, session: Session) -> None:
        with self._lock:
            if self._owner is session:
                self._owner = None
            self._sessions.discard(session)

    def serve(self, handler) -> None:
        """Answer the page's request for the socket (an http.server handler's GET), and stay
        with it until the page goes."""
        h = handler.headers
        key = h.get("Sec-WebSocket-Key", "")
        if h.get("Upgrade", "").lower() != "websocket" or not key:
            return handler.send_error(400, "The DAQ bridge is a WebSocket.")
        if not _own_page(h):
            return handler.send_error(403, "The DAQ bridge is for this computer's own Newt page.")
        accept = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()
        handler.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                             f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        handler.close_connection = True
        conn = handler.connection
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)      # each read goes now, not when a packet fills
        session = Session(self, Socket(conn, handler.rfile))
        with self._lock:
            self._sessions.add(session)
        session.serve()

    def close(self) -> None:
        """Newt is stopping: every window's acquiring stops and the outputs go to 0 V."""
        with self._lock:
            sessions = list(self._sessions)
        for s in sessions:
            s.close()
