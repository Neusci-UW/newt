"""Instructors and the Edit Trace.

Signing in as Instructor asks which instructor you are: a card for each instructor, from one
list in the private suggestions repository (quizzes.ROSTER), so every Newt shows the same
instructors, and Add me for someone new. The name says who did what (the Instructor password
is still the lock): each quiz published and each suggestion answered is traced under it.

The Edit Trace (the avatar menu's Edit Trace…) shows every instructor's edits, newest first:
the words a quiz edit changed, and how each suggestion was answered.
"""
from __future__ import annotations

import difflib
import html
import json
import re
from datetime import datetime

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from .quizzes import hub
from .users import APP, ORG, CardEditor, _Avatar, _Tile, clean_look, is_admin

_CACHE = "instructors_cache"        # the list as last read, shown at once while GitHub is asked
_STYLE = """
    #who { background: #ffffff; }
    #who QLabel { color: #1f2328; background: transparent; }
    #who QLabel#sub, #who QLabel#note { color: #5c6370; }
    #who QLabel#error { color: #b42318; }
    #who QLineEdit { background: #fff; color: #1f2328; border: 1px solid #c9ced6; border-radius: 8px; padding: 8px 10px; }
    #who QLineEdit:focus { border-color: #1a5fd0; }
    #who QPushButton { background: #e3e6ea; color: #1f2328; border: 0; border-radius: 8px; padding: 7px 16px; }
    #who QPushButton#go { background: #1a5fd0; color: #fff; font-weight: 600; }
    #who QPushButton#chip { background: #fff; border: 1px solid #c9ced6; border-radius: 13px; padding: 3px 12px; }
    #who QPushButton#chip:checked { background: #f1ebfd; border-color: #7a4fd0; color: #4b2a96; font-weight: 600; }
    #who QPushButton#link { background: transparent; color: #1a5fb4; padding: 4px; }
    #who QListWidget { border: 0; background: #fafbfc; color: #1f2328; }
    #who QListWidget::item { padding: 6px 8px; border-radius: 8px; }
    #who QListWidget::item:selected { background: #eef4ff; color: #1f2328; font-weight: 600; }
    #who QScrollArea, #who #feed { background: #ffffff; border: 0; }
    #who QFrame#entry { border: 1px solid #e4e6ea; border-radius: 10px; background: #fff; }
    #who QFrame#entry[open="true"] { border-color: #b9a4ea; }"""


def _bold(text: str, size: float) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    f = label.font()
    f.setPointSizeF(size)
    f.setBold(True)
    label.setFont(f)
    return label


def cached() -> list:
    try:
        people = json.loads(str(QtCore.QSettings(ORG, APP).value(_CACHE, "") or "[]"))
    except ValueError:
        people = []
    return [p for p in people if isinstance(p, dict) and isinstance(p.get("name"), str)]


def _keep(people: list) -> None:
    s = QtCore.QSettings(ORG, APP)
    s.setValue(_CACHE, json.dumps(people, ensure_ascii=False))
    s.sync()


def _day(at: str) -> datetime | None:
    try:
        return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


def _when(at: str) -> str:
    t = _day(at)
    return f"{t.day} {t:%b}, {t:%H:%M}" if t else ""


# -- which instructor are you? ---------------------------------------------------------------------
class InstructorPicker(QtWidgets.QDialog):
    """Which instructor are you? A card for each instructor (the same in every Newt), and Add me."""

    def __init__(self, main):
        super().__init__(main)
        self.main, self.people, self.last = main, cached(), {}
        self.setWindowTitle("Newt")
        self.setObjectName("who")
        self.setStyleSheet(_STYLE)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(30, 22, 30, 16)
        v.setSpacing(6)
        v.addWidget(_bold("Which instructor are you?", 20), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        sub = QtWidgets.QLabel("Your edits and answers to suggestions are kept under your name.", objectName="sub")
        v.addWidget(sub, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(12)
        self.grid = QtWidgets.QGridLayout()
        self.grid.setSpacing(12)
        self.grid.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addLayout(self.grid)
        self.new_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.new_row)
        row.setContentsMargins(0, 10, 0, 0)
        self.edit = QtWidgets.QLineEdit(placeholderText="Your name, as other instructors know you")
        self.edit.returnPressed.connect(self._add)
        self.go = QtWidgets.QPushButton("Make my card…", objectName="go")
        self.go.clicked.connect(self._add)
        row.addWidget(self.edit, 1)
        row.addWidget(self.go)
        self.new_row.hide()
        v.addWidget(self.new_row)
        self.error = QtWidgets.QLabel("", objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        v.addWidget(self.error)
        v.addSpacing(6)
        self.note = QtWidgets.QLabel("Asking GitHub for the instructors…", objectName="note")
        v.addWidget(self.note, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        self._fill()
        h = hub(main)
        h.roster(self._got)
        h.trace_list(1, self._traced)

    def _fill(self) -> None:
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        tiles = []
        for p in self.people:
            t = self.last.get(p["name"].lower())
            sub = f"last edit {t.day} {t:%b}" if t else "no edits yet"
            tile = _Tile(p["name"], sub, clean_look(p["name"], p.get("look")))
            tile.clicked.connect(lambda _=False, n=p["name"]: self._pick(n))
            tiles.append(tile)
        add = _Tile("Add me", "a new instructor", None)
        add.clicked.connect(self._add_me)
        for i, t in enumerate([*tiles, add]):
            self.grid.addWidget(t, i // 3, i % 3)
        self.adjustSize()

    def _got(self, answer: dict) -> None:
        if "error" in answer:
            self.note.setText("The list couldn't be had from GitHub: these are the instructors as last seen here.")
            return
        self.people = answer["instructors"]
        _keep(self.people)
        self.note.setText("The list comes from GitHub: every Newt shows the same instructors.")
        if not self.people:
            self._add_me()
        self._fill()

    def _traced(self, answer: dict) -> None:
        for e in answer.get("entries", []):
            t, key = _day(e.get("at", "")), str(e.get("by", "")).lower()
            if t and key not in self.last:
                self.last[key] = t
        if self.last:
            self._fill()

    def _add_me(self) -> None:
        self.new_row.show()
        self.edit.setFocus()

    def _add(self) -> None:
        name = " ".join(self.edit.text().split())[:40]
        if not name:
            return
        known = next((p for p in self.people if p["name"].lower() == name.lower()), None)
        if known is not None:
            return self._pick(known["name"])
        card = CardEditor(name, self)
        if card.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.go.setEnabled(False)
        self.go.setText("Adding…")
        self.error.hide()

        def added(answer):
            self.go.setEnabled(True)
            self.go.setText("Make my card…")
            if "error" in answer:
                self.error.setText(f"You couldn't be added to the list on GitHub ({answer['error']}).")
                self.error.show()
                return
            self.people = answer.get("instructors", self.people)
            _keep(self.people)
            self._pick(name)
        hub(self.main).add_instructor(name, card.look, added)

    def _pick(self, name: str) -> None:
        self.main.settings.setValue("instructor_name", name)
        self.accept()


def ask_who(main) -> None:
    """After the Instructor password, and Change Instructor…: which instructor this is."""
    if not is_admin(main.settings):
        return
    InstructorPicker(main).exec()
    badge = getattr(main, "user_badge", None)
    if badge is not None:
        badge.show_rank()


# -- the Edit Trace --------------------------------------------------------------------------------
_DEL = "background-color:#ffe3e1;color:#8e1b12;text-decoration:line-through"
_INS = "background-color:#dcf5e3;color:#11602b"
_TAGS = {"wrong": ("Something’s wrong", "#b42318", "#fdecea"), "confusion": ("Confusion point", "#9a6700", "#fff4d6"),
         "idea": ("An idea", "#1a7f37", "#e6f4ea"), "quiz": ("Quiz", "#7a4fd0", "#f1ebfd")}


def fmt(text: str) -> str:
    """The quizzes' own markup as rich text: R_s, 10^11, **Start** and `code` (as quiz.js shows them)."""
    parts = str(text or "").split("`")
    out = []
    for i, part in enumerate(parts):
        part = html.escape(part, quote=False)
        if i % 2:
            out.append(f'<span style="font-family:Menlo,Consolas,monospace">{part}</span>')
        else:
            part = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", part)
            part = re.sub(r"_([A-Za-z0-9∞]+)", r"<sub>\1</sub>", part)
            out.append(re.sub(r"\^(−?-?[0-9]+)", r"<sup>\1</sup>", part))
    return "".join(out)


def word_diff(old: str, new: str) -> str:
    """The words taken out struck through in red, the words put in green."""
    a, b = str(old or "").split(), str(new or "").split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(fmt(" ".join(a[i1:i2])))
            continue
        if i2 > i1:
            out.append(f'<span style="{_DEL}">{fmt(" ".join(a[i1:i2]))}</span>')
        if j2 > j1:
            out.append(f'<span style="{_INS}">{fmt(" ".join(b[j1:j2]))}</span>')
    return " ".join(out)


def _answer_of(q: dict) -> str:
    if isinstance(q.get("a"), list):
        ok = q.get("ok")
        return str(q["a"][ok]) if isinstance(ok, int) and 0 <= ok < len(q["a"]) else "(none chosen)"
    tol = f" ± {q['tol']}" if q.get("tol") not in (None, "") else ""
    return f"{q.get('num', '')}{tol} {q.get('unit', '')}".strip()


def change_html(c: dict) -> str:
    """One question of a publish: what kind of change, then the words."""
    box = '<div style="margin:6px 0">{}</div>'
    lab = '<span style="color:#5c6370;font-size:11px;font-weight:600">{}</span><br>'
    n = c.get("n", "?")
    if c.get("what") == "new":
        return box.format(lab.format(f"QUESTION {n} · NEW") + f'<span style="{_INS}">{fmt(c.get("after", {}).get("q", ""))}</span>')
    if c.get("what") == "removed":
        return box.format(lab.format(f"QUESTION {n} · REMOVED") + f'<span style="{_DEL}">{fmt(c.get("before", {}).get("q", ""))}</span>')
    old, new = c.get("before") or {}, c.get("after") or {}
    if not old or not new:
        return box.format(lab.format(f"QUESTION {n} · CHANGED"))
    what, lines = [], []
    if old.get("q") != new.get("q"):
        what.append("REWORDED")
        lines.append(word_diff(old.get("q", ""), new.get("q", "")))
    else:
        lines.append(fmt(new.get("q", "")))
    if old.get("a") != new.get("a") and isinstance(new.get("a"), list):
        what.append("CHOICES")
        lines.append("Choices: " + word_diff(" · ".join(map(str, old.get("a") or [])), " · ".join(map(str, new["a"]))))
    if _answer_of(old) != _answer_of(new):
        what.append("RIGHT ANSWER")
        lines.append(f'Right answer: <span style="{_DEL}">{fmt(_answer_of(old))}</span> → '
                     f'<span style="{_INS}">{fmt(_answer_of(new))}</span>')
    if old.get("why") != new.get("why"):
        what.append("EXPLANATION")
        lines.append("Explanation: " + word_diff(old.get("why", ""), new.get("why", "")))
    if old.get("see") != new.get("see"):
        what.append("SECTION")
        lines.append(f"Read again: {html.escape(str(old.get('see', '')))} → {html.escape(str(new.get('see', '')))}")
    return box.format(lab.format(f"QUESTION {n} · " + (" · ".join(what) or "CHANGED")) + "<br>".join(lines))


def _guide_titles() -> dict:
    from .startpage import GUIDES
    return {f[:-5]: t for _, pages in GUIDES for f, t in pages}


def _tag(kind: str) -> str:
    text, ink, fill = _TAGS.get(kind, _TAGS["idea"])
    return f'<span style="color:{ink};background-color:{fill};font-weight:600">&nbsp;{text}&nbsp;</span>'


class _Entry(QtWidgets.QFrame):
    """One edit in the trace: a line always, the details on a click."""

    def __init__(self, window, e: dict, look: dict, titles: dict):
        super().__init__()
        self.window, self.e, self.opened = window, e, False
        self.setObjectName("entry")
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(12, 10, 12, 10)
        h.setSpacing(12)
        h.addWidget(_Avatar(e["by"], look, 26), 0, QtCore.Qt.AlignmentFlag.AlignTop)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(4)
        by = f"<b>{html.escape(e['by'])}</b>"
        if e["trace"] == "publish":
            changes, taken = e.get("changes") or [], e.get("taken") or []
            count = {w: sum(c.get("what") == w for c in changes) for w in ("changed", "new", "removed")}
            bits = [f"{n} {w}" for w, n in count.items() if n] + ([f"{len(taken)} suggestion{'s' * (len(taken) != 1)}"] if taken else [])
            title = titles.get(e.get("guide"), e.get("guide", ""))
            line = (f"{by} published the <b>{html.escape(title)}</b> quiz "
                    f'<span style="color:#7a4fd0;background-color:#f1ebfd;font-weight:600">&nbsp;{" · ".join(bits) or "no change"}&nbsp;</span>')
            detail = "".join(change_html(c) for c in changes)
            for t in taken:
                who = html.escape(str(t.get("by") or "someone"))
                q = f" for Question {t['n']}" if t.get("n") else ""
                how = f' <i style="color:#5c6370">— “{html.escape(t["how"])}”</i>' if t.get("how") else ""
                detail += f'<div style="margin:6px 0">{_tag("quiz").replace("Quiz", "Accepted")} {who}’s suggestion{q}{how}</div>'
        elif e["trace"] in ("points", "visibility"):
            changes = [c for c in e.get("changes") or [] if isinstance(c, dict)]
            what = "the points and rewards" if e["trace"] == "points" else "what students see"
            line = (f"{by} published <b>{what}</b> "
                    f'<span style="color:#7a4fd0;background-color:#f1ebfd;font-weight:600">&nbsp;'
                    f'{len(changes)} change{"s" * (len(changes) != 1)}&nbsp;</span>')
            detail = "".join(f'<div style="margin:4px 0"><b>{html.escape(str(c.get("what", "")))}</b>: '
                             f'{html.escape(str(c.get("from", "")))} → {html.escape(str(c.get("to", "")))}</div>'
                             for c in changes)
        else:
            a = e.get("about") or {}
            verb = "marked done" if e.get("reason") == "completed" else "dismissed"
            student = html.escape(str(a.get("by") or "someone"))
            if a.get("kind") == "quiz":
                q = f" for Question {a['n']}" if a.get("n") else ""
                guide = titles.get(a.get("guide"), a.get("guide", ""))
                line = f"{by} {verb}: {_tag('quiz')} {student}’s suggestion{q} in <b>{html.escape(guide)}</b>"
            else:
                where = f" on {html.escape(a['where'])}" if a.get("where") else ""
                line = f"{by} {verb}: {_tag(a.get('type', 'idea'))} from {student}{where}"
            text = html.escape(str(a.get("text") or "")).replace("\n", "<br>")
            detail = f"<div>“{text}”</div>" if text else ""
            if e.get("how"):
                line += f'<br><i style="color:#5c6370">How: {html.escape(e["how"])}</i>'
        self.line = QtWidgets.QLabel(line)
        self.line.setWordWrap(True)
        col.addWidget(self.line)
        self.detail = QtWidgets.QWidget()
        d = QtWidgets.QHBoxLayout(self.detail)
        d.setContentsMargins(0, 6, 0, 0)
        self.shot = QtWidgets.QLabel()
        self.shot.hide()
        d.addWidget(self.shot, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        words = QtWidgets.QLabel(detail + (f'<div style="margin-top:6px"><a href="{html.escape(e["url"])}">Open on GitHub</a></div>'
                                           if e.get("url") else ""))
        words.setWordWrap(True)
        words.setOpenExternalLinks(True)
        words.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextBrowserInteraction)
        d.addWidget(words, 1)
        self.detail.hide()
        col.addWidget(self.detail)
        h.addLayout(col, 1)
        when = QtWidgets.QLabel(_when(e.get("at", "")), objectName="sub")
        h.addWidget(when, 0, QtCore.Qt.AlignmentFlag.AlignTop)

    def mousePressEvent(self, ev) -> None:
        self.opened = not self.opened
        self.detail.setVisible(self.opened)
        self.setProperty("open", "true" if self.opened else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        path = (self.e.get("about") or {}).get("picture")
        if self.opened and path and self.shot.pixmap().isNull():
            hub(self.window.main).picture(path, self._picture)
        super().mousePressEvent(ev)

    def _picture(self, data: bytes) -> None:
        pix = QtGui.QPixmap()
        if data and pix.loadFromData(data):
            self.shot.setPixmap(pix.scaledToWidth(170, QtCore.Qt.TransformationMode.SmoothTransformation))
            self.shot.show()


class TraceWindow(QtWidgets.QDialog):
    """Every instructor's edits, newest first: quiz edits word by word, and how each suggestion was answered."""

    def __init__(self, main):
        super().__init__(main)
        self.main, self.entries, self.page, self.more, self.looks = main, [], 1, False, {}
        self.setWindowTitle("Edit Trace")
        self.setObjectName("who")
        self.setStyleSheet(_STYLE)
        self.resize(1040, 680)
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        left = QtWidgets.QWidget()
        left.setFixedWidth(230)
        left.setStyleSheet("background: #fafbfc; border-right: 1px solid #e4e6ea;")
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(12, 16, 12, 12)
        lv.addWidget(QtWidgets.QLabel("INSTRUCTORS", objectName="note"))
        self.who = QtWidgets.QListWidget()
        self.who.currentRowChanged.connect(lambda *_: self._fill())
        lv.addWidget(self.who, 1)
        lv.addWidget(QtWidgets.QLabel("SHOW", objectName="note"))
        row = QtWidgets.QHBoxLayout()
        self.show_kind = QtWidgets.QButtonGroup(self)
        for key, text in (("all", "All"), ("publish", "Quizzes"), ("points", "Points"), ("visibility", "Visibility"), ("answer", "Suggestions")):
            b = QtWidgets.QPushButton(text, objectName="chip")
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.setProperty("key", key)
            self.show_kind.addButton(b)
            row.addWidget(b)
        lv.addLayout(row)
        self.show_kind.buttonToggled.connect(lambda *_: self._fill())
        h.addWidget(left)
        right = QtWidgets.QVBoxLayout()
        right.setContentsMargins(22, 16, 22, 12)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(_bold("Edit Trace", 16))
        top.addStretch(1)
        self.status = QtWidgets.QLabel("", objectName="sub")
        top.addWidget(self.status)
        refresh = QtWidgets.QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        top.addWidget(refresh)
        right.addLayout(top)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        right.addWidget(self.scroll, 1)
        h.addLayout(right, 1)
        self.refresh()

    def refresh(self) -> None:
        self.entries, self.page = [], 1
        self.status.setText("Asking GitHub…")
        h = hub(self.main)
        h.roster(self._roster)
        h.trace_list(1, self._got)

    def _older(self) -> None:
        self.page += 1
        self.status.setText("Asking GitHub…")
        hub(self.main).trace_list(self.page, self._got)

    def _roster(self, answer: dict) -> None:
        people = answer.get("instructors") if "error" not in answer else cached()
        self.looks = {p["name"]: clean_look(p["name"], p.get("look")) for p in people or []}
        self._names()

    def _got(self, answer: dict) -> None:
        if "error" in answer:
            self.status.setText(answer["error"])
            return
        self.entries += answer["entries"]
        self.more = answer["more"]
        self.status.setText("")
        self._names()

    def _names(self) -> None:
        """Everyone, then each instructor with how many edits; the one shown stays chosen."""
        keep = self.who.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) if self.who.currentItem() else ""
        count = {}
        for e in self.entries:
            count[e["by"]] = count.get(e["by"], 0) + 1
        names = list(dict.fromkeys([*self.looks, *count]))
        self.who.blockSignals(True)
        self.who.clear()
        for name, label in (("", "Everyone"), *((n, n) for n in names)):
            it = QtWidgets.QListWidgetItem(f"{label}    {count.get(name, len(self.entries) if not name else 0)}")
            it.setData(QtCore.Qt.ItemDataRole.UserRole, name)
            if name:
                pix = QtGui.QPixmap(22, 22)
                pix.fill(QtCore.Qt.GlobalColor.transparent)
                av = _Avatar(name, self.looks.get(name) or clean_look(name, None), 22)
                av.render(pix)
                it.setIcon(QtGui.QIcon(pix))
            self.who.addItem(it)
        row = next((i for i in range(self.who.count())
                    if self.who.item(i).data(QtCore.Qt.ItemDataRole.UserRole) == keep), 0)
        self.who.setCurrentRow(row)
        self.who.blockSignals(False)
        self._fill()

    def _fill(self) -> None:
        name = self.who.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) if self.who.currentItem() else ""
        kind = self.show_kind.checkedButton().property("key")
        shown = [e for e in self.entries if (not name or e["by"] == name) and kind in ("all", e["trace"])]
        feed = QtWidgets.QWidget(objectName="feed")
        v = QtWidgets.QVBoxLayout(feed)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(8)
        titles, heading, now = _guide_titles(), None, datetime.now().astimezone()
        for e in shown:
            t = _day(e.get("at", ""))
            if t is None:
                continue
            ago = (now.date() - t.date()).days
            day = ("TODAY" if ago == 0 else "THIS WEEK" if ago < 7 else "LAST WEEK" if ago < 14
                   else f"{t:%B %Y}".upper())
            if day != heading:
                heading = day
                v.addSpacing(6)
                v.addWidget(QtWidgets.QLabel(day, objectName="note"))
            v.addWidget(_Entry(self, e, self.looks.get(e["by"]) or clean_look(e["by"], None), titles))
        if not shown:
            v.addWidget(QtWidgets.QLabel("No edits here yet." if not self.status.text() else "", objectName="sub"))
        if self.more:
            older = QtWidgets.QPushButton("Show older", objectName="link")
            older.clicked.connect(self._older)
            v.addWidget(older, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        self.scroll.setWidget(feed)


def open_trace(main) -> None:
    """The avatar menu's Edit Trace…: instructors only."""
    if not is_admin(main.settings):
        return
    win = getattr(main, "_trace_window", None)
    if win is None:
        win = main._trace_window = TraceWindow(main)
    else:
        win.refresh()
    win.show()
    win.raise_()
    win.activateWindow()

