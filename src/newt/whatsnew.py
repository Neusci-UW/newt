"""What's New: what the instructor has newly shown students (visibility.py), with a way to each.

After each read of visibility.json (when Newt opens, then every few hours: gui.py) this compares
what is shown now with what was shown at the last read, for the person signed in. Anything that
wasn't shown and is now (a Publish, or a From-a-date day arriving) is new to them. When Newt
has just opened they get the What's New card; later on, only the count on the bell in the corner
(bell.py), whose list opens each, so a recording is never interrupted. Each item has Open →, which goes there.

A person's first read only records what is shown: nothing is new to someone just starting.
Items wait (whats_new_pending) until the card is closed, they're marked read or opened. The instructor,
who sees everything, gets none of this. A note the instructor typed beside the row in What
Students See (visibility.json's "notes") is shown under the item.
"""
from __future__ import annotations

import json

from pyqtgraph.Qt import QtCore, QtWidgets

from . import lightdark, visibility as V

_SHOWN = "whats_new_shown"          # what was shown at the last read (this person's settings)
_PENDING = "whats_new_pending"      # new things not yet looked at
_TAGS = {"lesson": ("LESSON", "#0f766e", "#e6f4f2"), "quest": ("QUEST", "#7a4fd0", "#f1ebfd"),
         "guide": ("GUIDE", "#a15c00", "#fff3e0"), "page": ("PAGE", "#1a5fd0", "#eef4ff"),
         "control": ("BUTTON", "#1a5fd0", "#eef4ff"), "lab": ("LAB", "#0f766e", "#e6f4f2")}
_STYLE = """
    #wn { background: #ffffff; }
    #wn QLabel { color: #1c2220; background: transparent; }
    #wn QLabel#title { font-size: 19px; font-weight: 600; }
    #wn QLabel#dim, #wn QLabel#note { color: #5b6662; }
    #wn QFrame#line { border-top: 1px solid #eef0ee; }
    #wn QPushButton#go { border: 0; background: transparent; color: #1a5fd0; font-weight: 600; padding: 2px 4px; }
    #wn QPushButton#go:hover { text-decoration: underline; }
    #wn QPushButton#ok { background: #0f766e; color: #fff; border: 0; border-radius: 8px; padding: 7px 18px; font-weight: 600; }
"""


def _load(settings, key: str):
    try:
        v = json.loads(str(settings.value(key, "") or "null"))
    except ValueError:
        return None
    return v if isinstance(v, list) else None


def _shown_now() -> list[str]:
    return sorted(k for k in V.listed(live=True) if not V.hidden_now(k))


# -- what each key is, and how to get there ----------------------------------------------------
def describe(main, key: str):
    """(kind, title, go or None) for a key this Newt has; None if it has no such thing."""
    kind, _, name = key.partition(":")
    if kind == "lesson":
        name, _, part = name.partition("/")
        c = next((c for c in main._course_all() if c["id"] == name and c.get("on")), None)
        if c is None:
            return None
        title = c.get("title") or c.get("tab") or c["id"]
        if part:
            from .lessonpage import LESSON_PAGES
            from .lessonparts import parts
            words = next((t for i, t, _ in parts(LESSON_PAGES / c["file"]) if i == part), None)
            if words is None:
                return None
            title = f"{title} \u203a {words}"

        def go(c=c):
            if c["id"] in main.lesson_pages:
                main.tabs.show_tab(c["id"])
            else:
                main.open_lesson(c["file"])
        return kind, title, go
    if kind == "quest":
        levels = main.quest.levels
        i = next((i for i, lv in enumerate(levels) if lv.key == name), None)
        if i is None:
            return None

        def go(i=i):
            main.tabs.show_tab("start")
            if main.quest.state != "on":
                main.quest.offer(i)
        return kind, f"{i + 1}. {levels[i].title}", go
    if kind == "guide":
        from .guidepage import GUIDES
        title = next((t for _, pages in GUIDES for f, t in pages if f == name), None)
        return None if title is None else (kind, title, lambda: main.open_guide(name))
    if kind == "page":
        names = main.tabs.names
        if name not in names:
            return None
        group = next((g for _, g, kids in main.tabs.groups if name in kids and g != names[name]), "")
        return kind, (f"{group} › " if group else "") + names[name], lambda: main.tabs.show_tab(name)
    if kind == "control":
        entry = V._controls.get(key)
        if entry is None:
            return None
        return kind, entry[0], _control_go(main, entry[1])
    if kind == "lab":
        lab, _, part = name.partition("/")
        for lid, title, parts in V.LABS:
            if lid == lab:
                t = next((pt for p, pt in parts if p == part), None) if part else title
                return None if t is None else (kind, t if not part else f"{title} › {t}",
                                               lambda lid=lid: main.tabs.show_tab(lid))
    return None


def _control_go(main, things):
    """Go to the page a button is on (a menu item: nowhere)."""
    pages = {w: pid for pid, w in main.tabs.pages.items()}
    for t in things:
        w = t if isinstance(t, QtWidgets.QWidget) else None
        while w is not None:
            if w in pages:
                return lambda pid=pages[w]: main.tabs.show_tab(pid)
            w = w.parentWidget()
    return None


# -- the check ---------------------------------------------------------------------------------
class WhatsNew(QtCore.QObject):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.card = None
        self.opened = False          # Newt has had its first read since it opened

    def check(self) -> None:
        """After a read of visibility.json: anything newly shown is new to this person."""
        startup, self.opened = not self.opened, True
        if V.instructor:
            return
        s = self.main.settings
        now = _shown_now()
        was = _load(s, _SHOWN)
        if was != now:
            s.setValue(_SHOWN, json.dumps(now))
        if was is None:
            return                                   # the first read: nothing is new yet
        pending = [k for k in (_load(s, _PENDING) or []) if not V.hidden_now(k)]
        pending += [k for k in now if k not in was and k not in pending]
        items = [(k, d) for k in pending if (d := describe(self.main, k)) is not None]
        self._keep([k for k, _ in items])
        if not items:
            return
        if self.card is not None and self.card.isVisible():
            self.card.close()
            self.show_card(items)
        elif startup:
            self.show_card(items)
        # later on, only the bell's count (bell.py), so a recording is never interrupted
        from . import bell
        bell.refresh(self.main)

    def _keep(self, keys: list[str]) -> None:
        s = self.main.settings
        s.remove(_PENDING) if not keys else s.setValue(_PENDING, json.dumps(keys))
        from . import bell
        bell.refresh(self.main)

    def items(self) -> list:
        """What waits, as (key, (kind, title, go)): the bell's rows."""
        if V.instructor:
            return []
        keys = [k for k in (_load(self.main.settings, _PENDING) or []) if not V.hidden_now(k)]
        return [(k, d) for k in keys if (d := describe(self.main, k)) is not None]

    def drop(self, key: str) -> None:
        """One opened from the bell: it waits no more."""
        self._keep([k for k in (_load(self.main.settings, _PENDING) or []) if k != key])

    def done(self) -> None:
        """Looked at: nothing waits any more."""
        self._keep([])

    # -- the card -----------------------------------------------------------------------------
    def show_card(self, items) -> None:
        notes = V.live_notes()
        d = QtWidgets.QDialog(self.main, objectName="wn")
        d.setWindowTitle("What's new")
        d.setStyleSheet(_STYLE)
        lightdark.follow(d)
        d.setMinimumWidth(440)
        v = QtWidgets.QVBoxLayout(d)
        v.setContentsMargins(22, 18, 22, 16)
        v.setSpacing(2)
        v.addWidget(QtWidgets.QLabel("What's new", objectName="title"))
        v.addWidget(QtWidgets.QLabel("Shown by your instructor since you last looked", objectName="dim"))
        v.addSpacing(10)
        for key, (kind, title, go) in items:
            line = QtWidgets.QFrame(objectName="line")
            h = QtWidgets.QHBoxLayout(line)
            h.setContentsMargins(0, 9, 0, 9)
            h.setSpacing(10)
            text, ink, fill = _TAGS[kind]
            tag = QtWidgets.QLabel(text)
            tag.setStyleSheet(f"color:{ink};background:{fill};font-size:10px;font-weight:600;"
                              "border-radius:8px;padding:2px 7px;")
            h.addWidget(tag, 0, QtCore.Qt.AlignmentFlag.AlignTop)
            t = QtWidgets.QVBoxLayout()
            t.setSpacing(1)
            name = QtWidgets.QLabel(title)
            name.setStyleSheet("font-weight:600;")
            t.addWidget(name)
            if notes.get(key):
                n = QtWidgets.QLabel(notes[key], objectName="note")
                n.setWordWrap(True)
                t.addWidget(n)
            h.addLayout(t, 1)
            if go is not None:
                b = QtWidgets.QPushButton("Open →", objectName="go")
                b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda _=False, go=go: (d.accept(), go()))
                h.addWidget(b, 0, QtCore.Qt.AlignmentFlag.AlignTop)
            v.addWidget(line)
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        ok = QtWidgets.QPushButton("Got it", objectName="ok")
        ok.setDefault(True)
        ok.clicked.connect(d.accept)
        foot.addWidget(ok)
        v.addSpacing(8)
        v.addLayout(foot)
        d.finished.connect(lambda _: self.done())
        self.card = d
        d.open()
