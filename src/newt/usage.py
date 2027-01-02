"""What students do in Newt, for their instructor (docs/usage-tracking.md).

    usage.log("guide_open", "filtering", came_from="menu")

log() only adds the event to a list in memory, so it never slows the app. A timer writes
the list to a JSON-lines file a day under the computer's Newt data folder (usage/), and
every 5 minutes, and when Newt closes, up to 500 unsent lines are POSTed to the
instructor's Apps Script (tools/usage_sheet.gs), which adds them to a UW Google Sheet.
A failed send is tried again later, waiting longer each time. Unsent lines are capped
at 20 MB, oldest dropped first.

Where it's sent: the address and key this copy of Newt was built with (usage_endpoint,
a JSON file {"url": ..., "key": ...} written by the release from the repository secret
NEWT_USAGE_ENDPOINT), or NEWT_USAGE_URL / NEWT_USAGE_KEY, or the computer's settings
usage_url / usage_key. With none, Newt records nothing. The computer's setting
usage_off (Settings, or the instructor's own computer) turns it off as well.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui

from . import __version__

ENDPOINT_FILE = Path(__file__).with_name("usage_endpoint")
WRITE_MS = 5_000                  # the list in memory goes to disk this often
SEND_S = 5 * 60                   # and unsent lines are sent this often
MAX_WAIT_S = 60 * 60              # after failures, at most this long between tries
BATCH = 500                       # lines a send
CAP = 20 * 1024 * 1024            # unsent bytes kept at most
IDLE_S = 60                       # no input this long: not active
DETAIL_CHARS = 2_000              # a written answer is kept up to this long

_rec: "_Recorder | None" = None


def endpoint(settings) -> tuple[str, str]:
    """The Apps Script address and key, or ("", "")."""
    url = os.environ.get("NEWT_USAGE_URL") or str(settings.value("usage_url", "") or "")
    key = os.environ.get("NEWT_USAGE_KEY") or str(settings.value("usage_key", "") or "")
    if not url:
        try:
            built = json.loads(ENDPOINT_FILE.read_text(encoding="utf-8"))
            url, key = str(built.get("url", "")), key or str(built.get("key", ""))
        except (OSError, ValueError, AttributeError):
            pass
    return url.strip(), key.strip()


def is_off(settings) -> bool:
    return str(settings.value("usage_off", "false")).lower() in ("true", "1")


def records(settings) -> bool:
    """Whether Newt records on this computer: it has somewhere to send, and isn't turned off."""
    return bool(endpoint(settings)[0]) and not is_off(settings)


def folder() -> Path:
    base = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base or Path.home() / ".newt") / "usage"


def log(event: str, item: str = "", **detail) -> None:
    """Record one event. Does nothing when Newt isn't recording."""
    if _rec is not None:
        _rec.add(event, item, detail)


def unsent() -> int:
    """Rows on this computer not yet sent to the Sheet."""
    d = folder()
    try:
        sent = json.loads((d / "sent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = {}
    n = sum(max(0, _count(p) - int(sent.get(p.name, 0))) for p in d.glob("*.jsonl"))
    return n + (len(_rec.pending) if _rec is not None else 0)


def read_rows(owner: QtCore.QObject, settings, done) -> None:
    """Every row of the Sheet, for the instructor (usageview.py, copiesview.py): done({columns, rows}, ""),
    or done(None, what went wrong), on the event loop. `owner` keeps the connection; gone, nothing is called."""
    url, key = endpoint(settings)
    if not url:
        return done(None, "This copy of Newt has no usage Sheet set up (usage_endpoint; see docs/usage-tracking.md).")
    try:
        from PyQt6 import QtNetwork
    except ImportError:
        return done(None, "This Newt can't reach the network.")
    net = QtNetwork.QNetworkAccessManager(owner)
    req = QtNetwork.QNetworkRequest(QtCore.QUrl(url))
    req.setHeader(QtNetwork.QNetworkRequest.KnownHeaders.ContentTypeHeader, "text/plain")
    req.setRawHeader(b"User-Agent", b"Newt")
    req.setTransferTimeout(90_000)
    reply = net.post(req, json.dumps({"key": key, "action": "read"}).encode("utf-8"))

    def answered() -> None:
        status = reply.attribute(QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        error = reply.errorString() if reply.error() != QtNetwork.QNetworkReply.NetworkError.NoError else ""
        text = bytes(reply.readAll()).decode("utf-8", "replace")
        net.deleteLater()                       # (and the reply with it)
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return done(None, f"Couldn't load the usage Sheet: {error or f'it answered {status} without data'}.")
        if data.get("error") == "key":
            return done(None, "The usage Sheet refused this computer's key: USAGE_KEY in the "
                              "Apps Script's Script Properties must match usage_endpoint.")
        if "columns" not in data:
            return done(None, "The Apps Script is an older version that can't be read from. Paste in "
                              "tools/usage_sheet.gs, then Deploy → Manage deployments → edit → Version: New version.")
        done(data, "")
    reply.finished.connect(answered)


def start(settings, app) -> None:
    """Begin recording for the person signed in, if this computer records."""
    global _rec
    if _rec is not None or not records(settings) or getattr(settings, "admin", False):
        return                                         # the instructor's own sittings aren't recorded
    _rec = _Recorder(settings, app)
    log("session_start", "", os=QtCore.QSysInfo.prettyProductName(),
        input=str(settings.value("live_input", "") or ""),
        lessons="live" if str(settings.value("lessons_live", "true")).lower() in ("true", "1") else "bundled")


def stop() -> None:
    """Newt is closing: the last events to disk, and one try at sending them."""
    global _rec
    if _rec is None:
        return
    r, _rec = _rec, None
    r.add("session_end", "", {"minutes": round((time.monotonic() - r.opened) / 60, 1),
                              "active_minutes": round(r.clock.total / 60, 1)})
    r.finish()


def _clip(v):
    if isinstance(v, str) and len(v) > DETAIL_CHARS:
        return v[:DETAIL_CHARS]
    if isinstance(v, dict):
        return {k: _clip(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clip(x) for x in v]
    return v


class _ActiveClock(QtCore.QObject):
    """Active time, sampled every few seconds: the pointer moved or focus changed since the
    last look, and Newt is in front. Polling, not an event filter, so no Python runs on
    every Qt event during recording."""

    TICK_MS = 5_000

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.total = 0.0
        self._last_input = time.monotonic()
        self._last_tick = self._last_input
        self._pos = QtGui.QCursor.pos()
        self._focus = id(app.focusWidget())
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(self.TICK_MS)

    def _tick(self):
        now = time.monotonic()
        pos, focus = QtGui.QCursor.pos(), id(self.app.focusWidget())
        if pos != self._pos or focus != self._focus:
            self._last_input = now
            self._pos, self._focus = pos, focus
        front = self.app.applicationState() == QtCore.Qt.ApplicationState.ApplicationActive
        if front and now - self._last_input <= IDLE_S:
            self.total += now - self._last_tick
        self._last_tick = now


class _Recorder(QtCore.QObject):
    def __init__(self, settings, app):
        super().__init__(app)
        self.url, self.key = endpoint(settings)
        self.student = settings.user if getattr(settings, "user", "") else "guest"
        self.session = uuid.uuid4().hex
        self.computer = str(settings.value("usage_computer", "") or "")
        if not self.computer:
            self.computer = uuid.uuid4().hex
            settings.setValue("usage_computer", self.computer)
        self.opened = time.monotonic()
        self.dir = folder()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pending: list[str] = []
        self.clock = _ActiveClock(app)
        self._net = None
        self._sending = None              # (reply, {file: lines after this send})
        self._wait = SEND_S
        self._next_send = time.monotonic() + 30   # a first try soon after opening: last sitting's leftovers
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(WRITE_MS)

    # -- recording ---------------------------------------------------------------------------
    def add(self, event: str, item: str, detail: dict) -> None:
        row = {"t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "student": self.student, "session": self.session, "computer": self.computer,
               "version": __version__, "event": event, "item": str(item or ""),
               "detail": _clip(detail)}
        self.pending.append(json.dumps(row, ensure_ascii=False, default=str))

    def _write(self) -> None:
        if not self.pending:
            return
        lines, self.pending = self.pending, []
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        try:
            with open(self.dir / f"{day}.jsonl", "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError:
            self.pending = lines + self.pending     # try again next tick
            del self.pending[:-10_000]

    def _tick(self) -> None:
        self._write()
        if self._sending is None and time.monotonic() >= self._next_send:
            self._send()

    # -- what's been sent: usage/sent.json, {file name: lines already sent} -----------------------
    def _sent(self) -> dict:
        try:
            return json.loads((self.dir / "sent.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_sent(self, sent: dict) -> None:
        tmp = self.dir / "sent.json.tmp"
        tmp.write_text(json.dumps(sent), encoding="utf-8")
        tmp.replace(self.dir / "sent.json")

    def _tidy(self, sent: dict) -> dict:
        """Delete days fully sent (not today's), and the oldest unsent past the cap."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d") + ".jsonl"
        files = sorted(self.dir.glob("*.jsonl"))
        for p in files:
            if p.name != today and sent.get(p.name, 0) >= _count(p):
                p.unlink(missing_ok=True)
                sent.pop(p.name, None)
        files = [p for p in sorted(self.dir.glob("*.jsonl"))]
        size = sum(p.stat().st_size for p in files)
        while size > CAP and len(files) > 1:
            p = files.pop(0)
            size -= p.stat().st_size
            p.unlink(missing_ok=True)
            sent.pop(p.name, None)
        sent = {k: v for k, v in sent.items() if (self.dir / k).exists()}
        return sent

    def _batch(self) -> tuple[list, dict]:
        sent = self._tidy(self._sent())
        self._save_sent(sent)
        rows, after = [], {}
        for p in sorted(self.dir.glob("*.jsonl")):
            done = sent.get(p.name, 0)
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
            take = lines[done:done + BATCH - len(rows)]
            for line in take:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass                   # a line cut short by a crash: skipped, counted as sent
            if take:
                after[p.name] = done + len(take)
            if len(rows) >= BATCH:
                break
        return rows, after

    # -- sending -------------------------------------------------------------------------------
    def _send(self):
        try:
            rows, after = self._batch()
        except OSError:
            rows, after = [], {}
        if not rows:
            self._next_send = time.monotonic() + SEND_S
            return None
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            self._next_send = time.monotonic() + MAX_WAIT_S
            return None
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(self.url))
        req.setHeader(QtNetwork.QNetworkRequest.KnownHeaders.ContentTypeHeader, "text/plain")
        req.setRawHeader(b"User-Agent", b"Newt")
        req.setTransferTimeout(30_000)
        body = json.dumps({"key": self.key, "rows": rows}, ensure_ascii=False).encode("utf-8")
        reply = self._net.post(req, body)
        self._sending = (reply, after)
        reply.finished.connect(lambda: self._answered(reply, after))
        return reply

    def _answered(self, reply, after: dict) -> None:
        from PyQt6 import QtNetwork
        status = reply.attribute(QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        text = bytes(reply.readAll()).decode("utf-8", "replace")
        reply.deleteLater()
        self._sending = None
        ok = status == 200 and '"ok":true' in text.replace(" ", "")
        if ok:
            sent = self._sent()
            sent.update(after)
            try:
                self._save_sent(sent)
            except OSError:
                pass
            self._wait = SEND_S
            more = any(_count(self.dir / k) > v for k, v in after.items())
            self._next_send = time.monotonic() + (5 if more else SEND_S)
        else:
            self._wait = min(self._wait * 2, MAX_WAIT_S)
            self._next_send = time.monotonic() + self._wait

    def finish(self) -> None:
        """Closing: write everything, then wait up to 3 s for one send."""
        self._timer.stop()
        self._write()
        if self._sending is not None:
            reply = self._sending[0]
        else:
            reply = self._send()
        if reply is None:
            return
        loop = QtCore.QEventLoop()
        reply.finished.connect(loop.quit)
        QtCore.QTimer.singleShot(3000, loop.quit)
        if not reply.isFinished():
            loop.exec()


def _count(p: Path) -> int:
    try:
        with open(p, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0
