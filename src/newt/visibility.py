"""What students see: one list, published by an instructor, that every copy of Newt follows.

  visibility.json   on the lessons site (LIVE_SITE, published to LESSONS_REPO like points.json):
                    {"newt": "visibility", "rules": {"<key>": "shown" | "hidden" | "YYYY-MM-DD"},
                     "notes": {"<key>": "a line for What's New"}}
                    A key left out is hidden: everything starts hidden until an instructor shows it. A date: shown from that day on (this computer's date).
                    A note goes with the thing in What's New when it comes to be shown (whatsnew.py).
  keys              page:<tab id>        an app page (Record, DataPad, Breadboard simulator…)
                    lesson:<lesson id>   a lesson and its simulator
                    quest:<level key>    a getting started quest
                    guide:<file>         a guide
                    lab:<id>, lab:<id>/<part>   a lab, or one part of it (LABS lists them)
                    control:<name>       a button or menu item, registered with control()

Every copy reads the file when it starts and every few minutes after (gui.py), and keeps the last
one it read, so a computer offline follows the list as it last saw it. Hiding is not a lock: it
keeps things out of students' way, nothing more. The instructor sees everything, hidden things
marked, unless Preview as a student is on.
"""
from __future__ import annotations

import json
import re
from datetime import date

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

LIVE = "visibility_live"          # the site's visibility.json as last fetched (machine settings)
FILE = "visibility.json"
HIDDEN = "hidden"
SHOWN = "shown"
_DATE = re.compile(r"\d{4}-\d\d-\d\d")
_KEY = re.compile(r"(page|lesson|quest|guide|lab|control):[A-Za-z0-9_.\-/]{1,80}")

# Labs, as they're built: (id, title, [(part id, part title)]). The panel lists them under Labs.
LABS: list[tuple[str, str, list[tuple[str, str]]]] = []

_rules: dict[str, str] | None = None
_notes: dict[str, str] = {}                      # the published notes for What's New
_draft: dict[str, str] | None = None             # the instructor's unpublished rules, while previewing
_controls: dict[str, tuple[str, list]] = {}      # key: (name, [widgets and actions])
preview = False                                  # the instructor's Preview as a student
instructor = False                               # set by the window: the instructor is signed in


class _Signals(QtCore.QObject):
    changed = QtCore.Signal()        # the rules (or the preview, or the day) changed: apply them again


signals = _Signals()


def _machine():
    from .ranks import machine
    return machine()


def parse(text: str) -> dict[str, str] | None:
    """The rules in a visibility.json, the ones that make sense; None if it isn't one."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("rules"), dict):
        return None
    return {k: v for k, v in data["rules"].items()
            if isinstance(k, str) and _KEY.fullmatch(k) and isinstance(v, str) and (v in (HIDDEN, SHOWN) or _DATE.fullmatch(v))}


def parse_notes(text: str) -> dict[str, str]:
    """The What's New notes in a visibility.json: {key: one line}."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    notes = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(notes, dict):
        return {}
    return {k: " ".join(v.split())[:200] for k, v in notes.items()
            if isinstance(k, str) and _KEY.fullmatch(k) and isinstance(v, str) and v.strip()}


def text_of(rules: dict[str, str], notes: dict[str, str] | None = None) -> str:
    """A visibility.json, the same text for the same rules and notes."""
    data = {"newt": "visibility", "rules": dict(sorted(rules.items()))}
    notes = {k: v.strip() for k, v in (notes or {}).items() if v.strip()}
    if notes:
        data["notes"] = dict(sorted(notes.items()))
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def rules() -> dict[str, str]:
    """The rules followed now: the published ones (on the instructor's copy, the queued ones,
    publishqueue.py), or the instructor's draft while previewing."""
    if preview and _draft is not None:
        return _draft
    return base_rules()


def _queued() -> str | None:
    from . import publishqueue
    return publishqueue.text_of("visibility")


def base_rules() -> dict[str, str]:
    """What the instructor's changes start from: the queued list if there is one, else the live one."""
    q = _queued()
    return (parse(q) or {}) if q is not None else live_rules()


def base_notes() -> dict[str, str]:
    q = _queued()
    return parse_notes(q) if q is not None else live_notes()


def live_rules() -> dict[str, str]:
    global _rules
    global _notes
    if _rules is None:
        text = str(_machine().value(LIVE, "") or "")
        _rules, _notes = parse(text) or {}, parse_notes(text)
    return _rules


def live_notes() -> dict[str, str]:
    live_rules()
    return _notes


def has_live() -> bool:
    """A visibility.json has been read on this computer before (or there is none on the site)."""
    return _machine().contains(LIVE)


def store_live(text: str | None) -> bool:
    """The site's visibility.json, just fetched or published (None: the site has none). True if it changed."""
    global _rules, _notes
    new = {} if text is None else parse(text)
    notes = {} if text is None else parse_notes(text)
    if new is None:
        return False
    first = not has_live()
    if new == live_rules() and notes == _notes and not first:
        return False
    _machine().setValue(LIVE, text_of(new, notes))     # kept even when empty: has_live() says it was read
    _rules, _notes = new, notes
    signals.changed.emit()
    return True


def rule(key: str) -> str:
    """"shown", "hidden" (also when it isn't listed), or the date it shows from."""
    return rules().get(key, HIDDEN)


def hidden_now(key: str) -> bool:
    """Hidden from students today, whoever is looking."""
    r = rule(key)
    if r == SHOWN:
        return False
    if r == HIDDEN:
        return True
    return date.today().isoformat() < r


def shown(key: str) -> bool:
    """Whether to show it: always to the instructor (unless previewing as a student)."""
    if not hidden_now(key):
        return True
    return instructor and not preview


# -- the instructor's view: what students don't see, outlined --------------------------------
HIDDEN_MARK = "#d9480f"           # hidden from students
SOON_MARK = "#1a5fd0"             # students see it from a date


def mark(key: str) -> tuple[str, str] | None:
    """(color, words) for something students don't see today, while the instructor browses
    (not previewing as a student); None when students see it, or a student is looking."""
    if not instructor or preview or not hidden_now(key):
        return None
    r = rule(key)
    return (HIDDEN_MARK, "Hidden") if r == HIDDEN else (SOON_MARK, when_text(r))


def paint_mark(p: QtGui.QPainter, rect: QtCore.QRect, m: tuple[str, str], tag: bool = True) -> None:
    """A dashed outline around `rect`, with its words in a small tag at the top right."""
    color = QtGui.QColor(m[0])
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    pen = QtGui.QPen(color, 2, QtCore.Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QtCore.QRectF(rect).adjusted(1, 1, -1, -1), 6, 6)
    if tag:
        f = p.font()
        f.setPointSizeF(max(7.0, f.pointSizeF() * 0.8))
        f.setBold(True)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        w, h = fm.horizontalAdvance(m[1]) + 10, fm.height() + 2
        box = QtCore.QRectF(rect.right() - w - 6, rect.top() + 4, w, h)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QtGui.QColor("white"))
        p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, m[1])
    p.restore()


class _Outline(QtWidgets.QWidget):
    """Laid over a widget: its mark, drawn on top; clicks go through."""

    def __init__(self, host: QtWidgets.QWidget):
        super().__init__(host)
        self.m: tuple[str, str] | None = None
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
        host.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.Resize:
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def paintEvent(self, _ev):
        if self.m:
            paint_mark(QtGui.QPainter(self), self.rect(), self.m)


def outline(widget, key: str) -> None:
    """Outline `widget` for the instructor if students don't see `key` today (else take it off)."""
    if not isinstance(widget, QtWidgets.QWidget):
        return
    m = mark(key)
    ov = getattr(widget, "_vis_outline", None)
    if m is None and ov is None:
        return
    if ov is None:
        ov = widget._vis_outline = _Outline(widget)
    ov.m = m
    ov.setGeometry(widget.rect())
    ov.setVisible(m is not None)
    ov.raise_()
    ov.update()


def lab_shown(lab: str, part: str = "") -> bool:
    """A lab, or one part of it (a hidden lab hides its parts)."""
    return shown(f"lab:{lab}") and (not part or shown(f"lab:{lab}/{part}"))


def set_preview(on: bool, draft: dict[str, str] | None = None) -> None:
    """Preview as a student: the instructor sees what students would, with `draft` (unpublished) rules."""
    global preview, _draft
    if on != preview or (on and draft != _draft):
        preview, _draft = on, (dict(draft) if draft is not None else None)
        signals.changed.emit()


# -- buttons and menu items -------------------------------------------------------------------
def control(key: str, name: str, *things) -> None:
    """Let the instructor hide a button or menu item (QWidget or QAction) as control:<key>."""
    k = f"control:{key}"
    entry = _controls.setdefault(k, (name, []))
    entry[1].extend(things)
    _apply_control(k)


def controls() -> list[tuple[str, str]]:
    return [(k, name) for k, (name, _) in _controls.items()]


def _apply_control(k: str) -> None:
    on = shown(k)
    for t in list(_controls[k][1]):
        try:
            t.setVisible(on)
            outline(t, k)
        except RuntimeError:          # deleted
            _controls[k][1].remove(t)


def apply_controls() -> None:
    for k in _controls:
        _apply_control(k)


def when_text(r: str) -> str:
    """A rule, in words, for the instructor."""
    if r == SHOWN:
        return "Shown"
    if r == HIDDEN:
        return "Hidden"
    d = date.fromisoformat(r)
    return f"From {d:%b} {d.day}" + (f", {d.year}" if d.year != date.today().year else "")
