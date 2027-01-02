"""What students see: one list, published by an instructor, that every copy of Newt follows.

  visibility.json   on the lessons site (LIVE_SITE, published to LESSONS_REPO like points.json):
                    {"newt": "visibility", "rules": {"<key>": "shown" | "hidden" | "YYYY-MM-DD"},
                     "ranks": {"pf": {"<key>": rule}, "ta": {"<key>": rule}},
                     "notes": {"<key>": "a line for What's New"}}
                    "rules" are students'. A key left out is hidden: everything starts hidden until an instructor shows it. A date: shown from that day on (this computer's date).
                    "ranks" hold a PF's or TA's rule where it differs from students'; a key a rank
                    leaves out follows students. (Copies of Newt older than ranks read only "rules".)
                    A note goes with the thing in What's New when it comes to be shown (whatsnew.py).
  ranks             student, pf (a class-list rank typed PF), ta (roster.rank_of); the instructor
                    is none of them and sees everything.
  keys              page:<tab id>        an app page (Record, DataPad, Breadboard simulator…)
                    lesson:<lesson id>   a lesson and its simulator
                    lesson:<id>/<part>   one part of it: a simulation, theory tab, calculator, quiz…
                                         (lessonparts.py). Unlike the rest, a part left out is
                                         shown: it follows its lesson.
                    quest:<level key>    a getting started quest
                    guide:<file>         a guide
                    lab:<id>, lab:<id>/<part>   a lab, or one part of it (LABS lists them)
                    control:<name>       a button or menu item, registered with control()

Every copy reads the file when it starts and every few minutes after (gui.py), and keeps the last
one it read, so a computer offline follows the list as it last saw it. Hiding is not a lock: it
keeps things out of students' way, nothing more. The instructor sees everything, hidden things
marked, unless Preview as a student is on.

A copy run from a checkout on the development branch (dev_checkout) can always set the list, whoever is
signed in: its Instructor tab has What Students See and To publish. Publishing still takes a GitHub key
that can write the lessons site.

Each time a copy asks for the list it reports which one it follows (stamp) to the usage Sheet
(gui._report_visibility, docs/usage-tracking.md), so the instructor can tell which copies keep up.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

LIVE = "visibility_live"          # the site's visibility.json as last fetched (machine settings)
STAMP = "visibility_stamp"        # which visibility.json that was (stamp())
FILE = "visibility.json"
HIDDEN = "hidden"
SHOWN = "shown"
_DATE = re.compile(r"\d{4}-\d\d-\d\d")
_KEY = re.compile(r"(page|lesson|quest|guide|lab|control):[A-Za-z0-9_.\-/]{1,80}")

# The Labs tab's labs: (id, title, [(part id, part title)]). The id is its page (labpage.py) and its tab's.
# The panel lists them under Labs.
LABS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("lab0", "Lab 0: Introduction to Lab Equipment", []),
]

RANKS = ("student", "pf", "ta")                  # whom a rule is for
RANK_NAMES = {"student": "Student", "pf": "PF", "ta": "TA"}
_PLURAL = {"student": "Students", "pf": "PFs", "ta": "TAs"}

_rules: dict[str, str] | None = None
_ranks: dict[str, dict[str, str]] = {}           # the published PF and TA rules (where they differ)
_notes: dict[str, str] = {}                      # the published notes for What's New
_draft: dict[str, str] | None = None             # the instructor's unpublished rules, while previewing
_draft_ranks: dict[str, dict[str, str]] = {}
_controls: dict[str, tuple[str, list]] = {}      # key: (name, [widgets and actions])
preview = False                                  # the instructor's Preview as a student (or PF, TA)
preview_rank = "student"                         # whom the preview shows Newt as
instructor = False                               # set by the window: the instructor is signed in
rank = "student"                                 # set by the window: whose rules the person signed in follows


class _Signals(QtCore.QObject):
    changed = QtCore.Signal()        # the rules (or the preview, or the day) changed: apply them again


signals = _Signals()


def _machine():
    from .ranks import machine
    return machine()


@lru_cache(maxsize=1)
def dev_checkout() -> bool:
    """Whether this Newt runs from a git checkout on the development branch (as it was at start)."""
    if getattr(sys, "frozen", False):
        return False
    git = Path(__file__).resolve().parents[2] / ".git"
    try:
        if git.is_file():                        # a linked worktree: .git names its folder
            git = (git.parent / git.read_text(encoding="utf-8").partition("gitdir:")[2].strip()).resolve()
        return (git / "HEAD").read_text(encoding="utf-8").strip() == "ref: refs/heads/development"
    except OSError:
        return False


def may_set() -> bool:
    """Whether this copy may change the list: the instructor's, or any on the development branch."""
    return not preview and (instructor or dev_checkout())


def stamp(text: str) -> str:
    """A short name for one visibility.json, the same in every version of Newt: made from its text,
    not from what this version understands of it."""
    return hashlib.sha1(text.replace("\r", "").strip().encode("utf-8")).hexdigest()[:12]


def live_stamp() -> str:
    """Which published list this copy last read ("" if none)."""
    return str(_machine().value(STAMP, "") or "")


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


def parse_ranks(text: str) -> dict[str, dict[str, str]]:
    """The PF and TA rules in a visibility.json: {"pf": {key: rule}, "ta": {key: rule}}."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    ranks = data.get("ranks") if isinstance(data, dict) else None
    if not isinstance(ranks, dict):
        return {}
    out = {}
    for w in RANKS[1:]:
        d = ranks.get(w)
        if isinstance(d, dict):
            out[w] = {k: v for k, v in d.items() if isinstance(k, str) and _KEY.fullmatch(k)
                      and isinstance(v, str) and (v in (HIDDEN, SHOWN) or _DATE.fullmatch(v))}
    return {w: d for w, d in out.items() if d}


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


def tidy_ranks(rules: dict[str, str], ranks: dict[str, dict[str, str]] | None) -> dict[str, dict[str, str]]:
    """The PF and TA rules that differ from students' (the rest follow students)."""
    out = {}
    for w in RANKS[1:]:
        d = {k: v for k, v in (ranks or {}).get(w, {}).items() if v != rules.get(k, default(k))}
        if d:
            out[w] = dict(sorted(d.items()))
    return out


def text_of(rules: dict[str, str], notes: dict[str, str] | None = None,
            ranks: dict[str, dict[str, str]] | None = None) -> str:
    """A visibility.json, the same text for the same rules, ranks and notes."""
    data = {"newt": "visibility", "rules": dict(sorted(rules.items()))}
    ranks = tidy_ranks(rules, ranks)
    if ranks:
        data["ranks"] = ranks
    notes = {k: v.strip() for k, v in (notes or {}).items() if v.strip()}
    if notes:
        data["notes"] = dict(sorted(notes.items()))
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def rules() -> dict[str, str]:
    """The rules followed now: the published ones (on the instructor's copy, the queued ones,
    publishqueue.py), or the instructor's draft while previewing."""
    if preview and _draft is not None:
        return _draft
    return base_rules() if instructor else live_rules()


def ranks() -> dict[str, dict[str, str]]:
    """The PF and TA rules followed now (where they differ from students'), as rules() are."""
    if preview and _draft is not None:
        return _draft_ranks
    return base_ranks() if instructor else live_ranks()


def _queued() -> str | None:
    from . import publishqueue
    return publishqueue.text_of("visibility")


def base_rules() -> dict[str, str]:
    """What the instructor's changes start from: the queued list if there is one, else the live one."""
    q = _queued()
    return (parse(q) or {}) if q is not None else live_rules()


def base_ranks() -> dict[str, dict[str, str]]:
    q = _queued()
    return parse_ranks(q) if q is not None else live_ranks()


def base_notes() -> dict[str, str]:
    q = _queued()
    return parse_notes(q) if q is not None else live_notes()


def live_rules() -> dict[str, str]:
    global _rules, _ranks, _notes
    if _rules is None:
        text = str(_machine().value(LIVE, "") or "")
        _rules, _ranks, _notes = parse(text) or {}, parse_ranks(text), parse_notes(text)
    return _rules


def live_ranks() -> dict[str, dict[str, str]]:
    live_rules()
    return _ranks


def live_notes() -> dict[str, str]:
    live_rules()
    return _notes


def has_live() -> bool:
    """A visibility.json has been read on this computer before (or there is none on the site)."""
    return _machine().contains(LIVE)


def store_live(text: str | None) -> bool:
    """The site's visibility.json, just fetched or published (None: the site has none). True if it changed."""
    global _rules, _ranks, _notes
    new = {} if text is None else parse(text)
    notes = {} if text is None else parse_notes(text)
    if new is None:
        return False
    _machine().setValue(STAMP, "" if text is None else stamp(text))
    rk = tidy_ranks(new, {} if text is None else parse_ranks(text))
    first = not has_live()
    if new == live_rules() and rk == _ranks and notes == _notes and not first:
        return False
    _machine().setValue(LIVE, text_of(new, notes, rk))     # kept even when empty: has_live() says it was read
    _rules, _ranks, _notes = new, rk, notes
    signals.changed.emit()
    return True


SHOWN_UNLISTED = {"page:lessonhome"}


def is_part(key: str) -> bool:
    """A part of a lesson (lesson:<id>/<part>)."""
    return key.startswith("lesson:") and "/" in key


def default(key: str) -> str:
    """A key's rule when the list leaves it out: hidden. The Overview, listed only lately, is
    shown until a rule says otherwise, so students keep it meanwhile. A lesson's part is shown
    whenever its lesson is."""
    return SHOWN if key in SHOWN_UNLISTED or is_part(key) else HIDDEN


def rule_in(rules_: dict[str, str], ranks_: dict[str, dict[str, str]], key: str, who: str = "student") -> str:
    """`who`'s rule for `key` in these lists: their rank's own, else students'."""
    r = ranks_.get(who, {}).get(key) if who != "student" else None
    return r if r is not None else rules_.get(key, default(key))


def viewer() -> str:
    """Whose rules apply here: the rank previewed, else the rank signed in."""
    return preview_rank if preview else rank


def rule(key: str, who: str | None = None) -> str:
    """"shown", "hidden" (also when it isn't listed), or the date it shows from, for `who`
    (student, pf or ta; the one looking if None)."""
    return rule_in(rules(), ranks(), key, who or viewer())


def is_hidden(r: str) -> bool:
    """A rule that hides today."""
    return r != SHOWN and (r == HIDDEN or date.today().isoformat() < r)


def hidden_now(key: str, who: str | None = None) -> bool:
    """Hidden today from `who` (the one looking if None; the instructor sees it anyway). A lesson's
    part is hidden while its lesson is."""
    return is_hidden(rule(key, who)) or (is_part(key) and hidden_now(key.partition("/")[0], who))


def shown(key: str) -> bool:
    """Whether to show it: always to the instructor (unless previewing as a student)."""
    if not hidden_now(key):
        return True
    return instructor and not preview


def published(key: str) -> bool:
    """Whether the live list shows it today to anyone (students, PFs or TAs); queued changes don't count."""
    return any(not is_hidden(rule_in(live_rules(), live_ranks(), key, w)) for w in RANKS)


def listed(live: bool = False) -> set[str]:
    """Every key the list (or the live one) names, for any rank."""
    rs, rk = (live_rules(), live_ranks()) if live else (rules(), ranks())
    return set(rs) | {k for d in rk.values() for k in d}


def lesson_parts(lesson: str) -> tuple[list[str], dict[str, tuple[str, str]]]:
    """(the parts of a lesson to hide from the one looking, {part: mark} to outline for the instructor)."""
    pre = f"lesson:{lesson}/"
    keys = sorted(k for k in listed() if k.startswith(pre))
    marks = {k[len(pre):]: m for k in keys if (m := mark(k))}
    return [k[len(pre):] for k in keys if not shown(k)], marks


# -- the instructor's view: what students don't see, outlined --------------------------------
HIDDEN_MARK = "#d9480f"           # hidden from students
SOON_MARK = "#1a5fd0"             # students see it from a date


def mark(key: str) -> tuple[str, str] | None:
    """(color, words) for something some rank doesn't see today, while the instructor browses
    (not previewing); None when every rank sees it, or someone else is looking."""
    if not instructor or preview:
        return None
    see = [w for w in RANKS if not hidden_now(key, w)]
    if len(see) == len(RANKS):
        return None
    if see:
        return HIDDEN_MARK, " and ".join(_PLURAL[w] for w in see) + " only"
    dates = sorted(r for r in (rule(key, w) for w in RANKS) if r not in (SHOWN, HIDDEN))
    return (SOON_MARK, when_text(dates[0])) if dates else (HIDDEN_MARK, "Hidden")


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
            paint_mark(QtGui.QPainter(self), self.rect(), self.m, tag=self.height() >= 48)    # on a small button it would cover the words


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


def set_preview(on: bool, draft: dict[str, str] | None = None,
                draft_ranks: dict[str, dict[str, str]] | None = None, who: str = "student") -> None:
    """Preview as a student (or a PF, a TA): the instructor sees what `who` would, with `draft`
    (unpublished) rules and rank rules."""
    global preview, _draft, _draft_ranks, preview_rank
    new = (on, dict(draft) if on and draft is not None else None,
           {w: dict(d) for w, d in (draft_ranks or {}).items()} if on else {}, who if on else "student")
    if new != (preview, _draft, _draft_ranks, preview_rank):
        preview, _draft, _draft_ranks, preview_rank = new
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


def controls_showing() -> list[str]:
    """The buttons and menu items on show although the list hides them (there should be none)."""
    out = []
    for k, (_, things) in _controls.items():
        for t in things if hidden_now(k) else ():
            try:
                if not t.isHidden() if isinstance(t, QtWidgets.QWidget) else t.isVisible():
                    out.append(k)
                    break
            except RuntimeError:      # deleted
                pass
    return out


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
