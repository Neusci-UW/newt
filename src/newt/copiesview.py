"""The Instructor tab's Installed copies: which copies of Newt follow the published What Students See list.

Every copy reports to the usage Sheet each time it asks for the list (gui._report_visibility): which
list it has (visibility.stamp), whether it reached the site, and anything on screen that doesn't match.
This section reads those rows back (usage.read_rows) and sets them against the published versions of
visibility.json on GitHub. A copy is one computer (usage_computer, a random id). states() does the sorting:

    ok       has the published list, and its screen matches it
    waiting  hasn't asked for the list since it was published
    problem  something on screen doesn't match, or it asked since and still has another list
    old      has sent usage rows but never a report: a Newt from before reports
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from pyqtgraph.Qt import QtCore, QtWidgets

from . import usage
from . import visibility as V
from .quizzes import hub

GRACE = timedelta(minutes=20)        # GitHub Pages can serve the last list this long after a publish
OLDER = 10                           # published versions looked through, to date an older list
KINDS = (("ok", "Following it", "#2b6e3f"), ("waiting", "Not opened since", "#1c2220"),
         ("problem", "Problem", "#b42318"), ("old", "Too old to report", "#8a5200"))
_INK = {k: c for k, _, c in KINDS}
_ORDER = {"problem": 0, "old": 1, "waiting": 2, "ok": 3}
_HEADS = ("Computer", "Last used by", "Newt", "Last checked", "Status")
_WIDE = (1, 2, 1, 2, 5)


def _time(text: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _when(t: datetime | None, clock: bool = True) -> str:
    if t is None:
        return "Unknown"
    t = t.astimezone()
    year = f", {t.year}" if t.year != datetime.now().year else ""
    return f"{t:%b} {t.day}{year}" + (f", {t:%H:%M}" if clock else "")


def states(data: dict, versions: list[tuple[str, datetime]], name=lambda key: key) -> list[dict]:
    """One dict a computer {computer, student, version, checked, kind, status}, the ones to look at first.
    data: the Sheet's {columns, rows}; versions: [(stamp, when published)] of the list, newest first."""
    col = {c: i for i, c in enumerate(data["columns"])}
    last, report = {}, {}
    for r in data["rows"]:
        t, pc = _time(r[col["t"]]), r[col["computer"]]
        if t is None or not pc:
            continue
        if pc not in last or t >= last[pc][0]:
            last[pc] = (t, r)
        if r[col["event"]] == "visibility" and (pc not in report or t >= report[pc][0]):
            report[pc] = (t, r)
    now, published = versions[0]
    dated = {}
    for s, t in versions:
        dated.setdefault(s, t)
    out = []
    for pc, (seen, r) in last.items():
        checked, rep = report.get(pc, (None, None))
        if rep is None:
            kind, status = "old", "Too old to report, needs an update"
        else:
            kind, status = _judge(rep[col["item"]], rep[col["detail"]], checked, seen, now, published, dated, name)
        out.append({"computer": pc, "student": r[col["student"]] or "guest", "version": r[col["version"]],
                    "checked": checked, "seen": seen, "kind": kind, "status": status})
    out.sort(key=lambda d: d["seen"], reverse=True)
    out.sort(key=lambda d: _ORDER[d["kind"]])
    return out


def _judge(has: str, detail: str, checked, seen, now: str, published, dated: dict, name) -> tuple[str, str]:
    try:
        d = json.loads(detail or "{}")
    except ValueError:
        d = {}
    d = d if isinstance(d, dict) else {}
    wrong = [f"{word} {', '.join(name(k) for k in d[what][:3])}" + (f" and {len(d[what]) - 3} more" if len(d[what]) > 3 else "")
             + end for what, word, end in (("showing", "Shows", ", which is hidden"), ("missing", "Doesn't show", ""))
             if isinstance(d.get(what), list) and d[what]]
    if wrong:
        return "problem", "; ".join(wrong)
    if has == now:
        return "ok", "Following the list"
    if checked < published + GRACE:
        return "waiting", ("Not opened since you published" if seen < published else "Hasn't checked since you published")
    which = f"on the {_when(dated[has], False)} list" if has in dated else "on an older list" if has else "has no list yet"
    why = {"unreachable": "Can't reach the site", "unreadable": "Couldn't read the list",
           "missing": "Found no list on the site"}.get(d.get("got"), "The site gave it an older list")
    return "problem", f"{why}, {which}"


class CopiesSection(QtWidgets.QScrollArea):
    def __init__(self, main, label):
        """label: instructorpage's builder."""
        super().__init__()
        self.main, self._label, self._busy = main, label, False
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        inner = QtWidgets.QWidget(objectName="section")
        self.setWidget(inner)
        v = QtWidgets.QVBoxLayout(inner)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(14)
        h = QtWidgets.QHBoxLayout()
        h.addWidget(label("Installed copies", "title"))
        h.addStretch(1)
        self.again = QtWidgets.QPushButton("Load again")
        self.again.setStyleSheet("QPushButton { background: #ffffff; color: #1c2220; border: 1px solid #d6dcd8; "
                                 "border-radius: 7px; padding: 5px 12px; } QPushButton:disabled { color: #9aa29e; }")
        self.again.clicked.connect(self.refresh)
        h.addWidget(self.again)
        v.addLayout(h)
        self.status = label("", "dim", True)
        v.addWidget(self.status)
        tiles = QtWidgets.QHBoxLayout()
        tiles.setSpacing(10)
        self.counts: dict[str, QtWidgets.QLabel] = {}
        for kind, words, ink in KINDS:
            f = QtWidgets.QFrame(objectName="card")
            fv = QtWidgets.QVBoxLayout(f)
            fv.setContentsMargins(14, 10, 14, 10)
            fv.addWidget(label(words, "dim"))
            n = self.counts[kind] = label("–")
            n.setStyleSheet(f"font-size: 24px; font-weight: 600; color: {ink};")
            fv.addWidget(n)
            tiles.addWidget(f, 1)
        v.addLayout(tiles)
        self.card = QtWidgets.QFrame(objectName="card")
        self.card_lay = QtWidgets.QVBoxLayout(self.card)
        self.card_lay.setContentsMargins(18, 10, 18, 10)
        self.table: QtWidgets.QWidget | None = None
        v.addWidget(self.card)
        self.card.hide()
        v.addStretch(1)
        self.refresh()

    # -- loading: the Sheet's rows, then the list's published versions ------------------------------
    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.again.setEnabled(False)
        self.status.setText("Loading…")
        usage.read_rows(self, self.main.settings, self._rows)

    def _rows(self, data: dict | None, problem: str) -> None:
        if data is None:
            return self._finish(problem)
        self._data, self._versions = data, []

        def history(answer: dict) -> None:
            self._todo = answer.get("versions", [])[:OLDER]
            if not self._todo:
                return self._finish("Couldn't read when the list was published"
                                    + (f": {answer['error']}." if "error" in answer else "."))
            self._next_version()
        hub(self.main).page_history(V.FILE, history)

    def _next_version(self) -> None:
        """Read one more published list, until every list a copy has is dated."""
        c = self._data["columns"]
        have = {r[c.index("item")] for r in self._data["rows"] if r[c.index("event")] == "visibility"} - {""}
        if not self._todo or (self._versions and have <= {s for s, _ in self._versions}):
            return self._show()
        v = self._todo.pop(0)

        def got(answer: dict) -> None:
            t = _time(v["when"])
            if "text" in answer and t is not None:
                self._versions.append((V.stamp(answer["text"]), t))
            elif not self._versions:             # the newest one is what everything is compared with
                return self._finish(f"Couldn't read the published list: {answer.get('error', 'no date')}.")
            self._next_version()
        hub(self.main).page_version(V.FILE, v["sha"], got)

    def _finish(self, words: str) -> None:
        self._busy = False
        self.again.setEnabled(True)
        self.status.setText(words)

    # -- showing it -----------------------------------------------------------------------------------
    def _name(self, key: str) -> str:
        """A key of the list, as Newt's screen names it."""
        kind, _, rest = key.partition(":")
        if kind == "lesson":
            return next((c.get("title") or rest for c in self.main._course_all() if c["id"] == rest), rest)
        if kind == "control":
            return dict(V.controls()).get(key, rest)
        return self.main.tabs.names.get(rest, rest)

    def _show(self) -> None:
        copies = states(self._data, self._versions, self._name)
        for kind, lab in self.counts.items():
            lab.setText(str(sum(c["kind"] == kind for c in copies)))
        if self.table is not None:
            self.card_lay.removeWidget(self.table)
            self.table.deleteLater()
        self.table = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(self.table)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(0)
        for i, (words, wide) in enumerate(zip(_HEADS, _WIDE)):
            g.addWidget(self._label(words, "dim"), 0, i)
            g.setColumnStretch(i, wide)
        g.setRowMinimumHeight(0, 28)
        for n, c in enumerate(copies):
            line = QtWidgets.QFrame()
            line.setStyleSheet("background: #edf0ee; border: 0;")
            line.setFixedHeight(1)
            g.addWidget(line, 2 * n + 1, 0, 1, len(_HEADS))
            cells = (c["computer"][:4], c["student"], c["version"], _when(c["checked"]), c["status"])
            for i, words in enumerate(cells):
                lab = self._label(words, wrap=i == len(cells) - 1)
                lab.setTextFormat(QtCore.Qt.TextFormat.PlainText)     # (from the Sheet: never as HTML)
                lab.setContentsMargins(0, 7, 0, 7)
                if i == len(cells) - 1:
                    lab.setStyleSheet(f"color: {_INK[c['kind']]};")
                g.addWidget(lab, 2 * n + 2, i)
        self.card_lay.addWidget(self.table)
        self.card.setVisible(bool(copies))
        self._finish(f"List published {_when(self._versions[0][1])}"
                     + ("" if copies else ". No copy has sent anything to the usage Sheet yet."))
