"""What students see: one list, published by an instructor, that every copy of Newt follows.

  visibility.json   on the lessons site (LIVE_SITE, published to LESSONS_REPO like points.json):
                    {"newt": "visibility", "rules": {"<key>": "hidden" | "YYYY-MM-DD"}}
                    A key left out is shown. A date: shown from that day on (this computer's date).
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

from pyqtgraph.Qt import QtCore

LIVE = "visibility_live"          # the site's visibility.json as last fetched (machine settings)
FILE = "visibility.json"
HIDDEN = "hidden"
_DATE = re.compile(r"\d{4}-\d\d-\d\d")
_KEY = re.compile(r"(page|lesson|quest|guide|lab|control):[A-Za-z0-9_.\-/]{1,80}")

# Labs, as they're built: (id, title, [(part id, part title)]). The panel lists them under Labs.
LABS: list[tuple[str, str, list[tuple[str, str]]]] = []

_rules: dict[str, str] | None = None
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
            if isinstance(k, str) and _KEY.fullmatch(k) and isinstance(v, str) and (v == HIDDEN or _DATE.fullmatch(v))}


def text_of(rules: dict[str, str]) -> str:
    """A visibility.json, the same text for the same rules."""
    return json.dumps({"newt": "visibility", "rules": dict(sorted(rules.items()))}, indent=1, ensure_ascii=False) + "\n"


def rules() -> dict[str, str]:
    """The rules followed now: the published ones, or the instructor's draft while previewing."""
    if preview and _draft is not None:
        return _draft
    return live_rules()


def live_rules() -> dict[str, str]:
    global _rules
    if _rules is None:
        _rules = parse(str(_machine().value(LIVE, "") or "")) or {}
    return _rules


def store_live(text: str | None) -> bool:
    """The site's visibility.json, just fetched or published (None: the site has none). True if it changed."""
    global _rules
    new = {} if text is None else parse(text)
    if new is None or new == live_rules():
        return False
    s = _machine()
    s.setValue(LIVE, text_of(new)) if new else s.remove(LIVE)
    _rules = new
    signals.changed.emit()
    return True


def rule(key: str) -> str:
    """"" (shown), "hidden", or the date it shows from."""
    return rules().get(key, "")


def hidden_now(key: str) -> bool:
    """Hidden from students today, whoever is looking."""
    r = rule(key)
    if not r:
        return False
    if r == HIDDEN:
        return True
    return date.today().isoformat() < r


def shown(key: str) -> bool:
    """Whether to show it: always to the instructor (unless previewing as a student)."""
    if not hidden_now(key):
        return True
    return instructor and not preview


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
        except RuntimeError:          # deleted
            _controls[k][1].remove(t)


def apply_controls() -> None:
    for k in _controls:
        _apply_control(k)


def when_text(r: str) -> str:
    """A rule, in words, for the instructor."""
    if not r:
        return "Shown"
    if r == HIDDEN:
        return "Hidden"
    d = date.fromisoformat(r)
    return f"From {d:%b} {d.day}" + (f", {d.year}" if d.year != date.today().year else "")
