"""Undo and Redo, one history per tab. The pages under a tab share it (Analysis: the DataPad,
Single Plot and Figure Canvas), so ⌘Z takes back the last change made anywhere in that tab, in
the order made, and shows the page it changes. Tabs keep apart: they meet only through recorded
data, which undo never touches.

A page gives `get()`, what a person has set on it (small, and never data or what follows from
data), and `put(state)`, which makes it so again. The Watcher looks for changes after each
click, key or scroll; a page that keeps track of its own changes (the Figure Canvas) gives no
`get` and tells its history itself (`push`)."""
from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

STEPS = 50                    # changes kept per tab
MERGE_S = 1.5                 # keys or scrolls on one page closer than this are one step
LOOK_MS = 150                 # after a click or key, how long the page has to settle before it's looked at


def same_value(a: Any, b: Any) -> bool:
    """a and b hold the same values: dataclasses, lists, dicts and arrays compared inside."""
    if a is b:
        return True
    if type(a) is not type(b):
        return False
    if isinstance(a, np.ndarray):
        return a.shape == b.shape and bool(np.array_equal(a, b))
    if dataclasses.is_dataclass(a):
        return all(same_value(getattr(a, f.name), getattr(b, f.name)) for f in dataclasses.fields(a))
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_value(a[k], b[k]) for k in a)
    return bool(a == b)


@dataclass
class _Page:
    pid: str
    name: str
    widget: QtWidgets.QWidget | None      # None: a part of another page (Single Plot's view)
    put: Callable[[Any], None]
    get: Callable[[], Any] | None
    same: Callable[[Any, Any], bool]
    was: Any = None


@dataclass
class _Step:
    """One step: each page it changed, (pid, before, after), the page it was made on first. One
    change can reach another page (a channel renamed: the protocol that names it), so a look's
    changes, on any of the tab's pages, are one step."""
    changes: list[tuple[str, Any, Any]]
    tag: str | None
    at: float

    @property
    def pids(self) -> list[str]:
        return [c[0] for c in self.changes]


class History(QtCore.QObject):
    """One tab's changes, oldest first, and those undone."""
    changed = QtCore.Signal()

    def __init__(self, show: Callable[[str], None]):
        super().__init__()
        self.show = show                         # show(pid): bring that page forward
        self.pages: dict[str, _Page] = {}
        self.undos: list[_Step] = []
        self.redos: list[_Step] = []
        self.busy = False                        # putting a step back: what that changes isn't a step
        self.cleared = 0                         # how many times cleared (a step putting back can clear it)

    def add(self, pid: str, name: str, widget: QtWidgets.QWidget | None, put: Callable[[Any], Any],
            get: Callable[[], Any] | None = None, same: Callable[[Any, Any], bool] | None = None) -> None:
        """A page: put(state) makes it so (False: refused, and it says why); get() is what's set
        now, None for a page that pushes its own changes."""
        self.pages[pid] = _Page(pid, name, widget, put, get, same or (lambda a, b: a == b))

    def look(self, tag: str | None = None, showing: list[str] = ()) -> None:
        """Each page as it is now against how it was: what changed is a step, made on the
        page showing (`showing`) if one of them changed."""
        if self.busy:
            return
        changes = []
        for p in self.pages.values():
            if p.get is None:
                continue
            now = p.get()
            if p.was is None:
                p.was = now
            elif not p.same(now, p.was):
                changes.append((p.pid, p.was, now))
                p.was = now
        if changes:
            changes.sort(key=lambda c: c[0] not in showing)
            self._add(changes, tag, MERGE_S)

    def push(self, pid: str, before: Any, after: Any, tag: str | None = None, within: float = MERGE_S) -> None:
        """Page `pid` changed from `before` to `after` (a page that keeps track itself)."""
        if not self.busy:
            self._add([(pid, before, after)], tag, within)

    def _add(self, changes: list, tag: str | None, within: float) -> None:
        """A step. Changes with the same tag on the same pages, each within `within` s of the
        last (keys held, a number dialled), are one step."""
        t = time.monotonic()
        last = self.undos[-1] if self.undos else None
        if tag and last is not None and last.tag == tag and last.pids == [c[0] for c in changes] \
                and t - last.at < within:
            last.changes = [(pid, b, c[2]) for (pid, b, _), c in zip(last.changes, changes)]
            last.at = t
            if all(self.pages[pid].same(b, a) for pid, b, a in last.changes):
                self.undos.pop()                 # typed and taken back: nothing to undo
        else:
            self.undos.append(_Step(changes, tag, t))
            del self.undos[:-STEPS]
        self.redos.clear()
        self.changed.emit()

    def rebase(self) -> None:
        """The pages as they are now are where the next change starts from (what changed
        while the tab wasn't in use wasn't a person's doing here)."""
        for p in self.pages.values():
            if p.get is not None:
                p.was = p.get()

    def clear(self) -> None:
        self.cleared += 1
        self.undos.clear()
        self.redos.clear()
        self.rebase()
        self.changed.emit()

    def undo(self) -> None:
        self._go(self.undos, self.redos, 1)

    def redo(self) -> None:
        self._go(self.redos, self.undos, 2)

    def _go(self, take: list, give: list, which: int) -> None:
        if not take:
            return
        step, cleared = take.pop(), self.cleared
        self.show(step.pids[0])
        done = True
        self.busy = True
        try:
            for change in step.changes:              # the page it was made on first: the others follow it
                if self.pages[change[0]].put(change[which]) is False:     # refused (it says why)
                    done = False
                    break
        finally:
            self.busy = False
        if self.cleared != cleared:              # it started a new session: nothing to go back to
            return
        for pid in step.pids:
            p = self.pages[pid]
            if p.get is not None:
                p.was = p.get()
        step.tag = None                          # what's done next is a step of its own
        (give if done else take).append(step)
        self.changed.emit()

    def next_name(self, undo: bool = True) -> str:
        """The page the next Undo (or Redo) changes, '' with none."""
        steps = self.undos if undo else self.redos
        return self.pages[steps[-1].pids[0]].name if steps else ""


class Watcher(QtCore.QObject):
    """Finds which tab is in use (the page last pressed in) and, after each click, key or
    scroll, looks for changes on that tab's pages. Installed on the application."""
    active_changed = QtCore.Signal()

    _PRESS = (QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.KeyPress)
    _AFTER = {QtCore.QEvent.Type.MouseButtonRelease: None, QtCore.QEvent.Type.Drop: None,
              QtCore.QEvent.Type.KeyRelease: "key", QtCore.QEvent.Type.Wheel: "wheel"}

    def __init__(self, histories: list[History], visible: Callable[[], list[str]], parent=None):
        super().__init__(parent)
        self.histories = histories
        self.visible = visible                   # the pages showing, the one in front first
        self.of = {pid: h for h in histories for pid in h.pages}
        self.widgets = {id(p.widget): h for h in histories for p in h.pages.values() if p.widget is not None}
        self.active: History | None = None
        self.tag: str | None = None
        self.timer = QtCore.QTimer(singleShot=True, interval=LOOK_MS)
        self.timer.timeout.connect(self.flush)
        for h in histories:
            h.changed.connect(self.active_changed)

    def _history_of(self, obj) -> History | None:
        w = obj if isinstance(obj, QtWidgets.QWidget) else None
        while w is not None:
            h = self.widgets.get(id(w))
            if h is not None:
                return h
            w = w.parentWidget()
        return None

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        if t == QtCore.QEvent.Type.ShortcutOverride and self.active is not None and self._number_box(obj) \
                and (ev.matches(QtGui.QKeySequence.StandardKey.Undo) or ev.matches(QtGui.QKeySequence.StandardKey.Redo)):
            ev.ignore()                          # a number box: ⌘Z is the tab's Undo, not the box's typing
            return True
        if t in self._PRESS:
            h = self._history_of(obj)
            if h is not None and h is not self.active:
                self.use(h)
        elif t in self._AFTER and self.active is not None:
            self.tag = self._AFTER[t]
            idle = not self.timer.isActive()
            self.timer.start()
            if idle:
                self.active_changed.emit()       # (Undo can be asked for before the look)
        return False

    @staticmethod
    def _number_box(obj) -> bool:
        return isinstance(obj, QtWidgets.QAbstractSpinBox) or (
            isinstance(obj, QtWidgets.QLineEdit) and isinstance(obj.parentWidget(), QtWidgets.QAbstractSpinBox))

    def flush(self) -> None:
        """Look now for what the last click or key changed."""
        self.timer.stop()
        if self.active is not None:
            self.active.look(self.tag, self.visible())

    def use(self, h: History | None) -> None:
        """The tab `h` is now the one in use."""
        self.flush()
        if h is not None and h is not self.active:
            h.rebase()
        self.active = h
        self.active_changed.emit()

    def tabs_changed(self) -> None:
        """A different page is showing: its tab is in use (or none, on a tab without undo)."""
        shown = [self.of[pid] for pid in self.visible() if pid in self.of]
        if self.active not in shown:
            self.use(shown[0] if shown else None)

    def undo(self) -> None:
        self.flush()
        if self.active is not None:
            self.active.undo()

    def redo(self) -> None:
        self.flush()
        if self.active is not None:
            self.active.redo()

    def clear(self) -> None:
        """A session opened or started: nothing to undo in any tab. Again once what's still
        to load has loaded."""
        self.timer.stop()
        for h in self.histories:
            h.clear()
        QtCore.QTimer.singleShot(0, lambda: [h.clear() for h in self.histories])
