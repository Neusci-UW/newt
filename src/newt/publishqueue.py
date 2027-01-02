"""The instructor's publish queue: changes saved in instructor mode wait here, then go out together.

What every copy reads from the lessons site (LESSONS_REPO) is queued, not sent when it's saved:
    visibility   What Students See            visibility.json      (visibilitypanel.py)
    points       Points and rewards           points.json          (pointsform.py)
    quiz:<name>  a guide's quiz               quizzes/<name>.json  (the guide's quiz.js, via LessonBridge)
    defaults:<page>  a lesson's class defaults defaults/<page>.json (lessons/floatbar.js, via LessonBridge)
    page:<file>  a lesson page's text        <file>.html          (Edit text, lessons/textedit.js)
                 or its quest's steps        quests/<page>.js     (the same; the row says Quest steps)
A page's text is the exception to waiting: each save is sent at once (send_page), and stays here only
if it couldn't go (offline, no GitHub key, or the live page has changed since).

One row per file: saving the same thing again replaces its row, its changes merged with the
earlier ones (so the trace still says what changed from what is live). The queue is kept in this
computer's settings, so it waits across restarts. The instructor's own Newt already shows what is
queued (visibility.rules, ranks.points, the quiz's source, the page's defaults); students get it
when Publish all sends it. A row that fails stays queued; Publish all again sends what is left.
The Instructor tab's To publish section shows the queue (QueueSection); the window's pill says
how many changes wait, from any tab.
"""
from __future__ import annotations

import json
from datetime import datetime

from pyqtgraph.Qt import QtCore, QtWidgets

from . import lightdark

KEY = "publish_queue"
COLORS = {"visibility": "#1a5fd0", "defaults": "#2b8a3e", "quiz": "#e8590c", "points": "#7a4fd0", "page": "#0b7285"}


class _Signals(QtCore.QObject):
    changed = QtCore.Signal()          # a row added, replaced, discarded or published
    discarded = QtCore.Signal(str)     # a row's key, once its change has been undone here
    page_sent = QtCore.Signal(str, str)    # a page's file, and "" when its text is live or what went wrong


signals = _Signals()


def _machine():
    from .ranks import machine
    return machine()


def items() -> list[dict]:
    """The queued rows, oldest first: {key, kind, title, summary, text, when, extra}."""
    try:
        data = json.loads(str(_machine().value(KEY, "") or "[]"))
    except ValueError:
        return []
    return [d for d in data if isinstance(d, dict) and isinstance(d.get("key"), str) and isinstance(d.get("text"), str)] \
        if isinstance(data, list) else []


def _store(rows: list[dict]) -> None:
    s = _machine()
    s.setValue(KEY, json.dumps(rows, ensure_ascii=False)) if rows else s.remove(KEY)
    s.sync()
    signals.changed.emit()


def get(key: str) -> dict | None:
    return next((d for d in items() if d["key"] == key), None)


def text_of(key: str) -> str | None:
    """The queued text of a file, for the instructor's own view; None if it isn't queued."""
    from . import visibility
    if not (visibility.instructor or key == "visibility" and visibility.dev_checkout()):
        return None
    d = get(key)
    return d["text"] if d else None


def _merge_changes(old: list, new: list) -> list:
    """[{what, from, to}] of two saves, as one: the first from, the last to; dropped if they meet."""
    out: dict[str, dict] = {}
    for c in list(old or []) + list(new or []):
        if not isinstance(c, dict):
            continue
        w = str(c.get("what", ""))
        if w in out:
            out[w]["to"] = c.get("to", "")
        else:
            out[w] = dict(c)
    return [c for c in out.values() if c.get("from") != c.get("to")]


def add(key: str, kind: str, title: str, summary: str, text: str, extra: dict | None = None) -> None:
    """Queue a file (replacing its earlier row, at the end). An empty summary: one made from extra's changes."""
    extra = dict(extra or {})
    rows = items()
    old = next((d for d in rows if d["key"] == key), None)
    if old is not None:
        oe = old.get("extra") or {}
        if "changes" in extra or "changes" in oe:
            extra["changes"] = _merge_changes(oe.get("changes", []), extra.get("changes", []))
        if "accepted" in extra or "accepted" in oe:
            seen = {a.get("number"): a for a in list(oe.get("accepted", [])) + list(extra.get("accepted", []))
                    if isinstance(a, dict)}
            extra["accepted"] = list(seen.values())
        rows.remove(old)
    if not summary and "changes" in extra:       # (covering the earlier saves too)
        summary = summary_of(extra["changes"])
    rows.append({"key": key, "kind": kind, "title": title, "summary": summary, "text": text,
                 "when": datetime.now().isoformat(timespec="minutes"), "extra": extra})
    _store(rows)


def add_page(file: str, before: str, after: str, note: str = "") -> None:
    """Queue a lesson page's text, changed with Edit text: the whole file, and what it was before the
    first queued edit (so Discard can put it back). `note` says what it is, if not an edit, in the history.
    `file` is the page's name, or quests/<page>.js for the words of its quest's steps."""
    old = get(f"page:{file}")
    oe = (old or {}).get("extra") or {}
    orig = oe.get("orig") if isinstance(oe.get("orig"), str) else before
    if after == orig:                            # edited back to what it was: nothing to publish
        return _store([d for d in items() if d["key"] != f"page:{file}"]) if old else None
    n = int(oe.get("edits", 0) or 0) + 1
    stem = file.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    name = "Overview" if file == "index.html" else stem.replace("_", " ").capitalize()
    kind = "Page text"
    if file.startswith("quests/"):               # a quest's steps: named as the lesson's tab is (Time)
        from .lessonpage import course
        kind = "Quest steps"
        name = next((c["tab"] for c in course() if c["file"] == f"{stem}.html" and c.get("tab")), name)
    add(f"page:{file}", "page", f"{kind} · {name}", f"{n} edit{'s' * (n != 1)} to {file}", after,
        {"orig": orig, "edits": n, "note": note})


def discard(key: str) -> None:
    rows = items()
    gone = [d for d in rows if d["key"] == key]
    for d in gone:
        _after_discard(d)
    _store([d for d in rows if d["key"] != key])
    for d in gone:
        signals.discarded.emit(key)


def discard_all() -> None:
    rows = items()
    for d in rows:
        _after_discard(d)
    _store([])
    for d in rows:
        signals.discarded.emit(d["key"])


def _after_discard(row: dict) -> None:
    """The instructor's view goes back to what is live."""
    from . import ranks, visibility
    key = row["key"]
    if row.get("kind") == "page":                # this computer's copy of the page, as it was
        orig = (row.get("extra") or {}).get("orig")
        if isinstance(orig, str):
            from .lessonpage import LESSON_PAGES
            f = LESSON_PAGES / key.split(":", 1)[1]
            try:
                with open(f, "w", encoding="utf-8", newline="") as fh:
                    fh.write(orig)
            except OSError:
                pass
    elif key == "points":
        ranks.reload()
    elif key == "visibility":
        visibility.signals.changed.emit()


def summary_of(changes: list, none: str = "No changes") -> str:
    """A line for a row: the first few changes, and how many more."""
    words = [f"{c.get('what', '')}: {c.get('to', '')}" for c in changes if isinstance(c, dict)]
    if not words:
        return none
    more = len(words) - 3
    return "; ".join(words[:3]) + (f"; and {more} more" if more > 0 else "")


def when_text(iso: str) -> str:
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    day = "today" if t.date() == datetime.now().date() else t.strftime("%b %-d")
    return f"{day} {t.strftime('%H:%M')}"


# -- Publish all ---------------------------------------------------------------------------------
class Publisher(QtCore.QObject):
    """Sends the queue, one row at a time; each sent row leaves it."""
    step = QtCore.Signal(str, str)        # a row's key, and "" when sent or what went wrong
    finished = QtCore.Signal(int, int)    # how many were sent, how many failed

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.busy = False

    def start(self) -> None:
        if self.busy:
            return
        self.busy = True
        self._rows = items()
        self._sent = self._failed = 0
        self._asked = False
        self._next()

    def _next(self) -> None:
        if not self._rows:
            self.busy = False
            return self.finished.emit(self._sent, self._failed)
        row = self._rows[0]
        self._send(row, lambda r: self._done(row, r))

    def _send(self, row: dict, done) -> None:
        from .quizzes import hub
        h, kind, text, extra = hub(self.main), row["kind"], row["text"], row.get("extra") or {}
        if kind == "visibility":
            h.publish_visibility(text, extra.get("changes", []), done)
        elif kind == "points":
            h.publish_points(text, extra.get("changes", []), done)
        elif kind == "quiz":
            h.publish(row["key"].split(":", 1)[1], text, extra.get("accepted", []), done)
        elif kind == "defaults":
            h.publish_defaults(row["key"].split(":", 1)[1], text, done)
        elif kind == "page":
            h.publish_page(row["key"].split(":", 1)[1], text, int(extra.get("edits", 0) or 0), done)
        else:
            done({"error": "Newt doesn't know how to publish this"})

    def _done(self, row: dict, r: dict) -> None:
        if r.get("error") == "token" and not self._asked:
            self._asked = True
            if self._ask_token():
                return self._next()                 # the same row again, with the key
        self._rows.pop(0)
        if "error" in r:
            self._failed += 1
            self.step.emit(row["key"], "no GitHub key" if r["error"] == "token" else str(r["error"]))
        else:
            self._sent += 1
            self._landed(row)
            rows = [d for d in items() if not (d["key"] == row["key"] and d["when"] == row["when"]
                                               and d["text"] == row["text"])]
            for d in rows:                       # saved again meanwhile: that waits, and starts from what is live now
                if d["key"] == row["key"] and d["kind"] == "page":
                    d["extra"] = {**(d.get("extra") or {}), "orig": row["text"]}
            _store(rows)
            self.step.emit(row["key"], "")
        self._next()

    def _ask_token(self) -> bool:
        from .quizzes import LESSONS_REPO, hub
        key, ok = QtWidgets.QInputDialog.getText(
            self.main, "Publish all", f"Your GitHub key, one that can write {LESSONS_REPO}.\n"
            "It is kept on this computer, for you, the first time you publish.",
            QtWidgets.QLineEdit.EchoMode.Password)
        if not ok or not key.strip():
            return False
        problem = hub(self.main).set_token(key)
        if problem:
            QtWidgets.QMessageBox.warning(self.main, "Publish all", problem[0].upper() + problem[1:] + ".")
            return False
        return True

    def _landed(self, row: dict) -> None:
        """What this Newt keeps once a row is live, as when it fetches it."""
        from . import ranks, visibility
        if row["kind"] == "visibility":
            visibility.store_live(row["text"])
        elif row["kind"] == "points":
            s = ranks.machine()
            s.setValue(ranks.LIVE, row["text"])
            s.remove(ranks.HERE)
            try:                                 # Newt's own copy of the lessons follows the site
                ranks.POINTS_FILE.write_text(row["text"], encoding="utf-8")
            except OSError:
                pass
            ranks.reload()


class _PageSender(Publisher):
    """Sends one page's text as soon as it is saved. Not over a live page that has changed since the
    edit began: that row stays in the queue, for Publish all."""

    def __init__(self, main):
        super().__init__(main, main)
        self._asked = False                      # the GitHub key: asked for once, not at every save
        self._due: list[str] = []
        self.step.connect(self._sent_one)

    def send(self, file: str) -> None:
        if file not in self._due:
            self._due.append(file)
        self._more()

    def _more(self) -> None:
        while self._due and not self.busy:
            row = get(f"page:{self._due.pop(0)}")
            if row is not None:
                self.busy = True
                self._rows, self._sent, self._failed = [row], 0, 0
                self._next()

    def _send(self, row: dict, done) -> None:
        from .quizzes import hub
        extra = row.get("extra") or {}
        hub(self.main).publish_page(row["key"].split(":", 1)[1], row["text"], int(extra.get("edits", 0) or 0), done,
                                    base=extra.get("orig"), note=extra.get("note", ""))

    def _sent_one(self, key: str, problem: str) -> None:
        signals.page_sent.emit(key.split(":", 1)[1], problem)
        QtCore.QTimer.singleShot(0, self._more)  # saved again while this was on its way


def send_page(main, file: str) -> None:
    """Send a page's queued text to the live site now. Nothing waits: signals.page_sent says how it went."""
    sender = getattr(main, "_page_sender", None)
    if sender is None:
        sender = main._page_sender = _PageSender(main)
    sender.send(file)


# -- the Instructor tab's To publish section -----------------------------------------------------
class QueueSection(QtWidgets.QScrollArea):
    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.publisher = Publisher(main, self)
        self.publisher.step.connect(self._step)
        self.publisher.finished.connect(self._finished)
        self.results: dict[str, str] = {}
        inner = QtWidgets.QWidget(objectName="section")
        v = QtWidgets.QVBoxLayout(inner)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)
        title = QtWidgets.QLabel("To publish", objectName="title")
        v.addWidget(title)
        sub = QtWidgets.QLabel("Changes you've saved, waiting to go to every copy of Newt together. "
                               "Your Newt already shows them; students get them when you publish.", objectName="dim")
        sub.setWordWrap(True)
        v.addWidget(sub)
        self.card = QtWidgets.QFrame(objectName="card")
        cv = QtWidgets.QVBoxLayout(self.card)
        cv.setContentsMargins(18, 10, 18, 14)
        cv.setSpacing(0)
        self.rows = QtWidgets.QVBoxLayout()
        self.rows.setSpacing(0)
        cv.addLayout(self.rows)
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        line.setStyleSheet("background: #d6dcd8; border: 0; max-height: 1px;")
        cv.addSpacing(8)
        cv.addWidget(line)
        cv.addSpacing(10)
        foot = QtWidgets.QHBoxLayout()
        self.b_all = QtWidgets.QPushButton("Publish all")
        self.b_all.setStyleSheet("QPushButton { background: #7a4fd0; border-color: #7a4fd0; color: white; font-weight: 600; padding: 6px 16px; }"
                                 "QPushButton:disabled { background: #c9b8ee; border-color: #c9b8ee; color: white; }")
        self.b_all.clicked.connect(self.publish_all)
        self.b_drop = QtWidgets.QPushButton("Discard all")
        self.b_drop.clicked.connect(self._discard_all)
        self.status = QtWidgets.QLabel("Copies follow within a few minutes.", objectName="dim")
        self.status.setWordWrap(True)
        foot.addWidget(self.b_all)
        foot.addWidget(self.b_drop)
        foot.addWidget(self.status, 1)
        cv.addLayout(foot)
        v.addWidget(self.card)
        v.addStretch(1)
        self.setWidget(inner)
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        signals.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        while self.rows.count():
            it = self.rows.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        rows = items()
        if not rows:
            e = QtWidgets.QLabel("Nothing waiting. What you save in instructor mode lands here.", objectName="dim")
            e.setContentsMargins(0, 6, 0, 6)
            self.rows.addWidget(e)
        for i, d in enumerate(rows):
            self.rows.addWidget(self._row(d, i > 0))
        busy = self.publisher.busy
        self.b_all.setText(f"Publish all ({len(rows)})" if rows else "Publish all")
        self.b_all.setEnabled(bool(rows) and not busy)
        self.b_drop.setEnabled(bool(rows) and not busy)

    def _row(self, d: dict, rule: bool) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        if rule:
            w.setStyleSheet("QWidget#qrow { border-top: 1px solid #eceeec; }")
        w.setObjectName("qrow")
        w.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 10, 0, 10)
        h.setSpacing(12)
        ic = QtWidgets.QLabel()
        ic.setFixedSize(16, 16)
        ic.setStyleSheet(f"background: {COLORS.get(d['kind'], '#5b6662')}; border-radius: 4px;")
        h.addWidget(ic, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        txt = QtWidgets.QVBoxLayout()
        txt.setSpacing(1)
        t = QtWidgets.QLabel(d.get("title", d["key"]))
        t.setStyleSheet("font-weight: 600;")
        txt.addWidget(t)
        s = QtWidgets.QLabel(d.get("summary", ""), objectName="dim")
        s.setWordWrap(True)
        txt.addWidget(s)
        problem = self.results.get(d["key"])
        if problem:
            p = QtWidgets.QLabel(f"✗ Not published: {problem}")
            p.setStyleSheet("color: #c92a2a;")
            p.setWordWrap(True)
            txt.addWidget(p)
        h.addLayout(txt, 1)
        h.addWidget(QtWidgets.QLabel(when_text(d.get("when", "")), objectName="dim"), 0, QtCore.Qt.AlignmentFlag.AlignTop)
        b = QtWidgets.QPushButton("Discard")
        b.setEnabled(not self.publisher.busy)
        b.clicked.connect(lambda _, k=d["key"]: self._discard(k))
        h.addWidget(b, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        return w

    def _discard(self, key: str) -> None:
        self.results.pop(key, None)
        discard(key)

    def _discard_all(self) -> None:
        n = len(items())
        if QtWidgets.QMessageBox.question(self, "Discard all", f"Discard all {n} waiting change{'s' * (n != 1)}? "
                                          "Your Newt goes back to what is live.") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.results.clear()
        discard_all()

    def publish_all(self) -> None:
        self.results.clear()
        self.status.setText("Publishing…")
        self.publisher.start()
        self.refresh()

    def _step(self, key: str, problem: str) -> None:
        if problem:
            self.results[key] = problem
        self.refresh()

    def _finished(self, sent: int, failed: int) -> None:
        self.refresh()
        if failed:
            self.status.setText(f"{sent} published; {failed} not. Those stay here: Publish all again to retry.")
        else:
            self.status.setText(f"Published {sent}. Copies follow within a few minutes.")
            if sent:
                from .classmail import offer_notice
                offer_notice(self.main, self)


# -- the window's pill: how many changes wait ----------------------------------------------------
class Pill(QtWidgets.QPushButton):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Changes saved in instructor mode, waiting to be published (Instructor › To publish)")
        self.setStyleSheet("QPushButton { background: #fff4e5; border: 1px solid #f0b866; color: #8a5200; "
                           "font-weight: 600; border-radius: 11px; padding: 3px 12px; }")
        lightdark.follow(self)
        self.clicked.connect(self._open)
        signals.changed.connect(self.refresh)
        from . import visibility
        visibility.signals.changed.connect(self.refresh)      # (previewing as a student hides it)
        self.refresh()

    def refresh(self) -> None:
        from .users import is_admin
        n = len(items())
        self.setText(f"●  {n} change{'s' * (n != 1)} to publish")
        self.setVisible(bool(n) and is_admin(self.main.settings))

    def _open(self) -> None:
        page = getattr(self.main, "instructor_page", None)
        if page is not None:
            self.main.tabs.show_tab("instructor")
            page.show_section("queue")
