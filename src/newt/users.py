"""Who's using Newt: a UW NetID given at launch (no password), so each person's quests, chart
layouts and windows are their own. A card from before NetIDs (a typed name) asks once for its
NetID and moves to it. Guest keeps nothing. The computer's own settings (the
DAQ setup, the board folder, the theme, each session's stimulus channel) stay shared."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import lightdark, ranks

# A built Newt (the .dmg / installer) keeps the real class's people, roster and settings; running
# from the repo keeps its own, so developing never touches the student list or instructor setup.
ORG = "newt"
APP = "newt-daq-visualizer" if getattr(sys, "frozen", False) else "newt-daq-visualizer-dev"
OLD_ORG, OLD_APP = "neusci", "neusci-daq-visualizer"   # the name before the rename: migrate() moves it


def machine_settings() -> QtCore.QSettings:
    """This computer's own settings, whoever is signed in (or no one): who has used Newt here,
    the class list's copy, the MACHINE keys below. The one place that says where they are."""
    return QtCore.QSettings(ORG, APP)


GUEST = ""                     # the guest's name: nothing kept
ENV = "NEWT_USER"              # set by Switch User for the relaunch, so it doesn't ask again
# Keys that belong to the computer, not the person (a key, or a prefix ending in /).
MACHINE = ("daq_setup", "board_folder", "plot_theme", "live_input", "lessons_live",
           "lessons_live_course", "users", "stim_channel/", "instructor_pw", "points_here", "points_live",
           "usage_off", "usage_url", "usage_key", "usage_computer", "roster_cache")
INSTRUCTOR = "Instructor"      # the old shared instructor card (before the class list, roster.py): hidden
# Students are known by their UW NetID: a letter, then letters and digits, 8 at most, lowercase.
_NETID = re.compile(r"[a-z][a-z0-9]{0,7}")
NETID_RULE = ("A NetID is 1–8 letters and digits, starting with a letter and with no spaces: "
              "the part of your UW email before @uw.edu.")
# What's recorded, said where a student first gives their NetID, on a computer that records
# (usage.py, docs/usage-tracking.md). One that doesn't says nothing.
RECORDS_NOTE = ("Newt records what you do in it (pages, your answers and what you write in them, "
                "analysis steps) for your instructor. Not your data or files.")


SIGNED_IN = "signed_in"   # machine setting: who stays signed in across launches until Log Out


def _records() -> bool:
    from . import usage
    return usage.records(machine_settings())


def tidy_netid(text: str) -> str:
    """A NetID as typed, tidied: lowercase, and a whole email cut to the part before @."""
    return text.strip().lower().split("@", 1)[0]


def is_netid(name: str) -> bool:
    return bool(_NETID.fullmatch(name or ""))


def needs_netid(name: str) -> bool:
    """A card from before NetIDs: a typed name that isn't one (not Guest, not the instructor)."""
    return bool(name) and name != INSTRUCTOR and not is_netid(name)


def _machine(key: str) -> bool:
    return any(key == k or (k.endswith("/") and key.startswith(k)) for k in MACHINE)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "user"


class UserSettings(QtCore.QSettings):
    """The computer's settings, with every key but MACHINE's kept in the person's own store."""

    def __init__(self, name: str):
        super().__init__(ORG, APP)
        self.user = name
        self.admin = False         # set by sign_in: an instructor on the class list, password right
        self.role = "student"      # "instructor", "ta" or "student" (roster.py)
        if name == GUEST:
            self._dir = tempfile.mkdtemp(prefix="newt-guest-")
            self._own = QtCore.QSettings(os.path.join(self._dir, "guest.ini"), QtCore.QSettings.Format.IniFormat)
        else:
            self._dir = None
            self._own = QtCore.QSettings(ORG, f"{APP}.user.{_slug(name)}")
        for k in self._own.allKeys():           # an empty value (quest checkpoints once put them back) reads as
            if self._own.value(k) is None:      # None, not the default a page asks for: gone, it reads as unset
                self._own.remove(k)

    def allKeys(self) -> list:
        """Every key value() reads: the computer's own (MACHINE) and the person's."""
        return [k for k in QtCore.QSettings.allKeys(self) if _machine(k)] + list(self._own.allKeys())

    def value(self, key, default=None, type=None):   # noqa: A002 (QSettings' own name)
        store = self if _machine(key) else self._own
        args = (key, default) if type is None else (key, default, type)
        return QtCore.QSettings.value(store, *args)

    def setValue(self, key, value):
        (QtCore.QSettings.setValue(self, key, value) if _machine(key) else self._own.setValue(key, value))

    def remove(self, key):
        (QtCore.QSettings.remove(self, key) if _machine(key) else self._own.remove(key))

    def sync(self):
        QtCore.QSettings.sync(self)
        self._own.sync()
        if self._dir:
            shutil.rmtree(self._dir, ignore_errors=True)


# -- the list of people on this computer ---------------------------------------------------------
def migrate() -> None:
    """Once, for an installed Newt: copy the computer's settings and each person's own from the
    old name (neusci / neusci-daq-visualizer) to the new one, so nobody's quests, the class list
    or the instructor's setup are lost. The old settings are left as they were. A copy run from
    the repo never does this: its settings are its own, apart from the class's."""
    if not getattr(sys, "frozen", False):
        return
    def store(org, app):                 # without the Mac's system-wide keys, which allKeys() adds
        s = QtCore.QSettings(org, app)
        s.setFallbacksEnabled(False)
        return s
    new = store(ORG, APP)
    if new.value("migrated_from", "") or new.allKeys():
        return
    old = store(OLD_ORG, OLD_APP)
    if not old.allKeys():
        return
    names = {p["name"] for p in people(old)} | {INSTRUCTOR}
    for name in names:
        src = store(OLD_ORG, f"{OLD_APP}.user.{_slug(name)}")
        dst = store(ORG, f"{APP}.user.{_slug(name)}")
        for k in src.allKeys():
            dst.setValue(k, src.value(k))
        dst.sync()
    for k in old.allKeys():
        new.setValue(k, old.value(k))
    new.setValue("migrated_from", OLD_APP)
    new.sync()


def people(s: QtCore.QSettings) -> list[dict]:
    try:
        v = json.loads(str(s.value("users", "[]") or "[]"))
        return [p for p in v if isinstance(p, dict) and p.get("name")]
    except ValueError:
        return []


def _used(s: QtCore.QSettings, name: str) -> None:
    ps = people(s)
    me = next((p for p in ps if p["name"].lower() == name.lower()), {})
    rest = [p for p in ps if p is not me]
    s.setValue("users", json.dumps([{**me, "name": name, "used": time.time()}, *rest]))   # (keeps their look)


PALETTE = ("#1a5fd0", "#c2410c", "#0f766e", "#7c3aed", "#b91c1c", "#a16207", "#0369a1", "#be185d",
           "#4d7c0f", "#334155")
SHAPES = ("circle", "squircle", "hexagon", "diamond")
EMOJI = ("🦎", "🐸", "🐙", "🦑", "🐌", "🪲", "🦗", "🐝", "🦀", "🐟", "🐭", "🪱",
         "🧠", "🔬", "⚡", "🧪", "🌱", "🦠", "👁️", "🫀")
LOGO = os.path.join(os.path.dirname(__file__), "icons", "logo.png")
# Card frames, won by rank (questbook.py): the ring's colour, and a soft halo outside it.
FRAME_PENS = {"bronze": ("#b0793c", None), "silver": ("#9aa3af", "#e3e7ec"),
              "gold": ("#d9a420", "#f6df92"), "spike": ("#7c3aed", "#e4d9ff")}
AMBER = "#f5a623"


def _colour(name: str) -> str:
    return PALETTE[sum(map(ord, name.lower())) % 8]


def look_of(name: str) -> dict:
    """A person's card: colour, shape and what's inside ("" for their initial)."""
    saved = next((p.get("look") for p in people(machine_settings())
                  if p["name"].lower() == name.lower()), None) or {}
    return clean_look(name, saved)


def clean_look(name: str, saved) -> dict:
    """A card as it may be drawn: anything unknown in `saved` falls back to the name's own."""
    saved = saved if isinstance(saved, dict) else {}
    return {"colour": saved.get("colour") if saved.get("colour") in PALETTE else _colour(name),
            "shape": saved.get("shape") if saved.get("shape") in SHAPES else "circle",
            "emoji": saved.get("emoji") if saved.get("emoji") in EMOJI else "",
            "frame": saved.get("frame") if saved.get("frame") in FRAME_PENS else ""}


def set_look(name: str, look: dict) -> None:
    s = machine_settings()
    ps = people(s)
    for p in ps:
        if p["name"].lower() == name.lower():
            p["look"] = dict(look)
    s.setValue("users", json.dumps(ps))
    s.sync()


def shape_path(shape: str, r: QtCore.QRectF) -> QtGui.QPainterPath:
    path = QtGui.QPainterPath()
    if shape == "squircle":
        path.addRoundedRect(r, r.width() * 0.27, r.height() * 0.27)
    elif shape in ("hexagon", "diamond"):
        x, y, w, h = r.x(), r.y(), r.width(), r.height()
        pts = ([(0.25, 0.04), (0.75, 0.04), (1, 0.5), (0.75, 0.96), (0.25, 0.96), (0, 0.5)] if shape == "hexagon"
               else [(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)])
        path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x + a * w, y + b * h) for a, b in pts]))
        path.closeSubpath()
    else:
        path.addEllipse(r)
    return path


def paint_avatar(p: QtGui.QPainter, r: QtCore.QRectF, name: str, look: dict) -> None:
    """The person's shape in their colour, with their emoji or initial, and their frame if they wear one."""
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    ring = FRAME_PENS.get(look.get("frame", ""))
    if ring:
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        edge = r.adjusted(1.5, 1.5, -1.5, -1.5)
        if ring[1]:
            p.setPen(QtGui.QPen(QtGui.QColor(ring[1]), 3))
            p.drawPath(shape_path(look["shape"], edge))
        p.setPen(QtGui.QPen(QtGui.QColor(ring[0]), 1.8))
        p.drawPath(shape_path(look["shape"], edge.adjusted(1.2, 1.2, -1.2, -1.2)))
        r = r.adjusted(4.5, 4.5, -4.5, -4.5)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(look["colour"]))
    p.drawPath(shape_path(look["shape"], r))
    f = QtGui.QFont(p.font())
    if look["emoji"]:
        f.setFamilies(["Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji"])
        f.setPixelSize(max(8, int(r.height() * 0.5)))
        text = look["emoji"]
    else:
        f.setBold(True)
        f.setPixelSize(max(8, int(r.height() * 0.42)))
        text = (name[:1] or "?").upper()
    p.setFont(f)
    p.setPen(QtGui.QColor("#ffffff"))
    p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, text)
    p.restore()


class _Avatar(QtWidgets.QWidget):
    """A person's card at any size (the editor's preview)."""

    def __init__(self, name: str, look: dict, size: int, parent=None):
        super().__init__(parent)
        self.name, self.look = name, look
        self.setFixedSize(size, size)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        paint_avatar(p, QtCore.QRectF(1, 1, self.width() - 2, self.height() - 2), self.name, self.look)


class _Choice(QtWidgets.QAbstractButton):
    """One choice in the editor: a colour swatch, a shape, or an emoji; ringed when chosen."""

    def __init__(self, kind: str, value: str, editor, parent=None):
        super().__init__(parent)
        self.kind, self.value, self.editor = kind, value, editor
        self.setFixedSize(38, 38)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip({"colour": "Colour", "shape": value.capitalize(), "emoji": "Your initial" if not value else ""}
                        .get(kind, ""))

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        on = self.editor.look[self.kind] == self.value
        r = QtCore.QRectF(5, 5, 28, 28)
        if self.kind == "colour":
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(self.value))
            p.drawEllipse(r)
            if on:
                p.setPen(QtGui.QPen(lightdark.color("ink", "#1f2328"), 2.5))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawEllipse(r.adjusted(-3.5, -3.5, 3.5, 3.5))
            return
        if on or self.underMouse():
            p.setPen(QtGui.QPen(lightdark.color("edge", "#1a5fd0" if on else "#c9ced6"), 1.5))
            p.setBrush(lightdark.color("fill", "#eef3fb" if on else "#ffffff"))
            p.drawRoundedRect(QtCore.QRectF(1, 1, 36, 36), 8, 8)
        if self.kind == "shape":
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(self.editor.look["colour"] if on else "#aab0b8"))
            p.drawPath(shape_path(self.value, r.adjusted(2, 2, -2, -2)))
        else:                                      # the emoji alone, large; "" is their initial
            f = QtGui.QFont(p.font())
            if self.value:
                f.setFamilies(["Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji"])
                f.setPixelSize(23)
            else:
                f.setBold(True)
                f.setPixelSize(18)
            p.setFont(f)
            p.setPen(lightdark.color("ink", "#1f2328"))
            p.drawText(QtCore.QRectF(0, 0, 38, 38), QtCore.Qt.AlignmentFlag.AlignCenter,
                       self.value or (self.editor.name[:1] or "?").upper())


class CardEditor(QtWidgets.QDialog):
    """Make it yours: the colour, shape and emoji of a person's card."""

    def __init__(self, name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Your card")
        self.name, self.look = name, look_of(name)
        self.setObjectName("card")
        self.setStyleSheet("""
            #card { background: #ffffff; }
            #card QLabel { color: #1f2328; background: transparent; }
            #card QLabel#lab { color: #5c6370; font-weight: 600; }
            #card QPushButton { background: #e3e6ea; color: #1f2328; border: 0; border-radius: 8px; padding: 7px 16px; }
            #card QPushButton#ok { background: #1a5fd0; color: #fff; font-weight: 600; }""")
        lightdark.follow(self)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 18)
        v.setSpacing(6)
        top = QtWidgets.QHBoxLayout()
        self.preview = _Avatar(name, self.look, 76)
        top.addWidget(self.preview)
        title = QtWidgets.QLabel(f"Make it yours, {name}")
        f = title.font()
        f.setPointSizeF(18)
        f.setBold(True)
        title.setFont(f)
        top.addSpacing(12)
        top.addWidget(title, 1)
        v.addLayout(top)
        self.choices: list[_Choice] = []
        for label, kind, values, per_row in (("COLOUR", "colour", PALETTE, 10), ("SHAPE", "shape", SHAPES, 10),
                                             ("INSIDE", "emoji", ("", *EMOJI), 11)):
            v.addSpacing(8)
            v.addWidget(QtWidgets.QLabel(label, objectName="lab"))
            g = QtWidgets.QGridLayout()
            g.setSpacing(4)
            for i, val in enumerate(values):
                c = _Choice(kind, val, self)
                c.clicked.connect(lambda _=False, k=kind, x=val: self._choose(k, x))
                g.addWidget(c, i // per_row, i % per_row)
                self.choices.append(c)
            g.setColumnStretch(per_row, 1)
            v.addLayout(g)
        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QtWidgets.QPushButton("Save", objectName="ok")
        ok.setDefault(True)
        ok.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        v.addSpacing(14)
        v.addLayout(btns)

    def _choose(self, kind: str, value: str) -> None:
        self.look[kind] = value
        self.preview.update()
        for c in self.choices:
            c.update()

    def _save(self) -> None:
        set_look(self.name, self.look)
        self.accept()


class _RankRow(QtWidgets.QWidget):
    """In the card's menu: the rank and points, a bar to the next rank, and what is left."""

    def __init__(self):
        super().__init__()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(14, 0, 14, 6)
        v.setSpacing(3)
        self.top, self.left = QtWidgets.QLabel(), QtWidgets.QLabel()
        self.top.setTextFormat(QtCore.Qt.TextFormat.RichText)
        f = self.left.font()
        f.setPointSizeF(max(8.0, f.pointSizeF() * 0.85))
        self.left.setFont(f)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.setStyleSheet(f"QProgressBar {{ background: rgba(128,128,128,0.22); border: 0; border-radius: 2px; }}"
                               f"QProgressBar::chunk {{ background: {AMBER}; border-radius: 2px; }}")
        for w in (self.top, self.bar, self.left):
            v.addWidget(w)

    def show_xp(self, xp: int) -> None:
        self.top.setText(f"<span style='color:{AMBER}'>◆</span> <b>{ranks.rank_name(ranks.rank_of(xp))}</b> · {xp} XP")
        self.bar.setValue(round(ranks.fraction(xp) * 1000))
        self.left.setText(ranks.to_next(xp))


class UserBadge(QtWidgets.QToolButton):
    """The signed-in person's card at the top right; its menu edits the card, manages the
    people on this computer, switches user or logs out."""

    def __init__(self, settings, switch, log_out, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.name = getattr(settings, "user", "")
        self.setFixedSize(45, 45)
        self.setAutoRaise(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setStyleSheet("QToolButton { border: 0; background: transparent; } "
                           "QToolButton::menu-indicator { image: none; width: 0; }")
        self.open_quests = None                 # set by the window: opens Quests & Rewards
        m = QtWidgets.QMenu(self)
        self.head = m.addAction("")
        self.head.setEnabled(False)
        self.rank_row = _RankRow()
        rank = QtWidgets.QWidgetAction(m)
        rank.setDefaultWidget(self.rank_row)
        m.addAction(rank)
        m.addSeparator()
        self.act_quests = m.addAction("Quests && Rewards…", lambda: self.open_quests and self.open_quests())
        self.act_edit = m.addAction("Edit My Card…", self._edit)
        self.act_join = m.addAction("Join a Class…", self._join)   # a student's class link or code (joinlink.py)
        m.addAction("Switch User…", switch)
        m.addSeparator()
        m.addAction("Log Out", log_out)
        self.setMenu(m)
        m.aboutToShow.connect(self.show_rank)
        self._named()

    def show_rank(self) -> None:
        """The rank line under the name, and how many rewards are new (read as the menu opens)."""
        xp = ranks.xp_of(self.settings)
        self.rank_row.show_xp(xp)
        try:
            from .questbook import new_rewards
            n = new_rewards(self.settings, self.name)
        except Exception:
            n = 0
        self.act_quests.setText("Quests && Rewards…" + (f"   ({n} new)" if n else ""))
        title = ranks.title_shown(str(self.settings.value("wear_title", "") or ""))
        self.head.setText(f"Signed in as {self._who()}" + (f" · “{title}”" if title else "") if self.name
                          else "Guest (nothing is kept)")
        self.setToolTip((f"Signed in as {self.name}" if self.name else "Using Newt as a guest: nothing is kept")
                        + f" · {ranks.rank_name(ranks.rank_of(xp))}")

    def _who(self) -> str:
        """The NetID, and the rank for staff ("kyobi · Instructor", "jlee · TA")."""
        who = {"instructor": "Instructor", "ta": "TA"}.get(getattr(self.settings, "role", ""), "")
        return f"{self.name} · {who}" if who else self.name

    def _named(self) -> None:
        self.head.setText(f"Signed in as {self._who()}" if self.name else "Guest (nothing is kept)")
        self.act_edit.setVisible(bool(self.name))
        self.act_join.setVisible(is_netid(self.name) and getattr(self.settings, "role", "student") == "student")
        self.setToolTip(f"Signed in as {self.name}" if self.name else "Using Newt as a guest: nothing is kept")
        self.update()

    def _join(self) -> None:
        from . import joinlink
        joinlink.ask(self.window(), self.settings)

    def _edit(self) -> None:
        if CardEditor(self.name, self.window()).exec():
            self.update()

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        r = QtCore.QRectF(2, 2, self.width() - 4, self.height() - 4)
        if self.name:
            paint_avatar(p, r, self.name, look_of(self.name))
        else:
            paint_avatar(p, r, "?", {"colour": "#8a9099", "shape": "circle", "emoji": ""})
        if self.underMouse():
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.setPen(QtGui.QPen(QtGui.QColor("#1a5fd0"), 1.5))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(-1, -1, 1, 1))


def _progress(name: str) -> str:
    """This person's rank and points, from their own settings ("◆ Builder · 180 XP")."""
    xp = ranks.xp_of(QtCore.QSettings(ORG, f"{APP}.user.{_slug(name)}"))
    return f"◆ {ranks.rank_name(ranks.rank_of(xp))} · {xp} XP"


class _Tile(QtWidgets.QAbstractButton):
    """A person's card: a coloured initial, their name and quest level; lifts when hovered."""
    W, H, LIFT = 128, 132, 4

    def __init__(self, name: str, sub: str, look: dict | None, parent=None, old: bool = False):
        super().__init__(parent)
        self.name, self.sub, self.look = name, sub, look   # look None: the dashed "Add me"
        self.old = old                                     # a typed name from before NetIDs: tagged
        self.setFixedSize(self.W, self.H + self.LIFT)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(name)
        self._lift = 0.0
        self._anim = QtCore.QVariantAnimation(self, duration=140)
        self._anim.valueChanged.connect(self._lifted)

    def _lifted(self, v) -> None:
        self._lift = float(v)
        self.update()

    def _to(self, end: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._lift)
        self._anim.setEndValue(end)
        self._anim.start()

    def enterEvent(self, e):
        self._to(float(self.LIFT))
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._to(0.0)
        super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        top = self.LIFT - self._lift
        card = QtCore.QRectF(1, top + 1, self.W - 2, self.H - 2)
        k = self._lift / self.LIFT
        if k > 0:                                  # a soft shadow as it lifts
            for i in range(4):
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(QtGui.QColor(0, 0, 0, int(10 * k)))
                p.drawRoundedRect(card.adjusted(-i, 2 + i, i, 2 + i), 14, 14)
        p.setBrush(lightdark.color("fill", "#f7f8fa"))             # a light grey card on the white window
        p.setPen(QtGui.QPen(lightdark.color("edge", "#1a5fd0" if self.underMouse() else "#e3e6ea"), 1.2))
        p.drawRoundedRect(card, 14, 14)
        disc = QtCore.QRectF((self.W - 52) / 2, top + 16, 52, 52)
        f = self.font()
        if self.look is None:
            pen = QtGui.QPen(lightdark.color("edge", "#c9ced6"), 2, QtCore.Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(lightdark.color("fill", "#f7f8fa"))
            p.drawEllipse(disc.adjusted(1, 1, -1, -1))
            f.setPointSizeF(17)
            f.setBold(True)
            p.setFont(f)
            p.setPen(lightdark.color("ink", "#6b7280"))
            p.drawText(disc, QtCore.Qt.AlignmentFlag.AlignCenter, "+")
        else:
            paint_avatar(p, disc, self.name, self.look)
        f.setBold(True)
        f.setPointSizeF(13)
        p.setFont(f)
        p.setPen(lightdark.color("ink", "#1f2328"))
        nm = QtGui.QFontMetrics(f).elidedText(self.name, QtCore.Qt.TextElideMode.ElideRight, self.W - 14)
        p.drawText(QtCore.QRectF(0, top + 76, self.W, 20), QtCore.Qt.AlignmentFlag.AlignCenter, nm)
        f.setPointSizeF(11)
        f.setBold(False)
        p.setFont(f)
        fm, sub = QtGui.QFontMetrics(f), self.sub
        if fm.horizontalAdvance(sub) > self.W - 10:              # a long rank: its name without the points
            sub = sub.split(" · ")[0]
        if sub.startswith("◆ "):                                  # the rank's diamond in amber
            x = (self.W - fm.horizontalAdvance(sub)) / 2
            p.setPen(QtGui.QColor(AMBER))
            p.drawText(QtCore.QPointF(x, top + 98 + fm.ascent() + 1), "◆")
            p.setPen(lightdark.color("ink", "#6b7280"))
            p.drawText(QtCore.QPointF(x + fm.horizontalAdvance("◆ "), top + 98 + fm.ascent() + 1), sub[2:])
        else:
            p.setPen(lightdark.color("ink", "#6b7280"))
            p.drawText(QtCore.QRectF(0, top + 98, self.W, 18), QtCore.Qt.AlignmentFlag.AlignCenter, sub)
        if self.old:                                   # "needs NetID", top right, in amber
            f.setPointSizeF(9)
            p.setFont(f)
            text = "needs NetID"
            w = QtGui.QFontMetrics(f).horizontalAdvance(text) + 10
            tag = QtCore.QRectF(self.W - w - 7, top + 7, w, 15)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(lightdark.color("fill", "#fff4d6"))
            p.drawRoundedRect(tag, 5, 5)
            p.setPen(lightdark.color("ink", "#9a6700"))
            p.drawText(tag, QtCore.Qt.AlignmentFlag.AlignCenter, text)


class _Logo(QtWidgets.QWidget):
    """Newt's full logo, with its title, standing still."""

    S = 360                                            # side of the square logo

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pix = QtGui.QPixmap(LOGO)
        self.setFixedSize(self.S + 10, self.S + 10)

    def paintEvent(self, _e):
        if self.pix.isNull():
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(5, 5, self.S, self.S)
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(r, 36, 36)                 # its white square, with soft corners
        p.setClipPath(clip)
        p.drawPixmap(r.toRect(), self.pix)


_SIGNIN_CSS = """
    #signin { background: #ffffff; }                 /* the logo's own white */
    #signin QMessageBox, #signin QInputDialog { background: #ffffff; }
    #signin QLabel { color: #1f2328; background: transparent; }
    #signin QLabel#sub, #signin QLabel#help { color: #5c6370; }
    #signin QLabel#note { color: #8a9099; }
    #signin QLabel#lab { font-weight: 600; }
    #signin QLabel#err { color: #b42318; }
    #signin QLabel#rec { color: #3d434c; background: #f4f6f9; border-radius: 8px; padding: 8px 12px; }
    #signin QFrame#idbox { background: #fff; border: 1px solid #c9ced6; border-radius: 8px; }
    #signin QFrame#idbox[focus="true"] { border-color: #1a5fd0; }
    #signin QFrame#idbox[bad="true"] { border-color: #b42318; }
    #signin QFrame#idbox QLineEdit { background: transparent; color: #1f2328; border: 0; padding: 8px 2px 8px 10px; }
    #signin QFrame#idbox QLabel { color: #9aa1ab; padding-right: 10px; }
    #signin QPushButton#go { background: #1a5fd0; color: #fff; border: 0; border-radius: 8px;
                             padding: 8px 18px; font-weight: 600; }
    #signin QPushButton#go:hover { background: #2d6fe0; }
    #signin QPushButton#go:disabled { background: #a9c1ea; }
    #signin QPushButton#guest { background: transparent; color: #1a5fb4; border: 0; padding: 4px; }
    #signin QPushButton#guest:hover { text-decoration: underline; }"""


def _label(text: str, name: str, wrap: bool = False) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text, objectName=name)
    lab.setWordWrap(wrap)
    return lab


def _link(text: str, tip: str, fn) -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(text, objectName="guest")
    b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


class NetIdField(QtWidgets.QWidget):
    """Your UW NetID: the box (with @uw.edu after it) and its button, what a NetID is, and, when
    what's typed can't be one, why. Tidies as you type; the button waits for a real NetID."""

    submitted = QtCore.Signal(str)

    def __init__(self, button: str, parent=None):
        super().__init__(parent)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(5)
        v.addWidget(_label("Your UW NetID", "lab"))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.box = QtWidgets.QFrame(objectName="idbox")
        h = QtWidgets.QHBoxLayout(self.box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.edit = QtWidgets.QLineEdit(placeholderText="e.g. bo3")
        self.edit.textEdited.connect(self._edited)
        self.edit.returnPressed.connect(self._go)
        self.edit.installEventFilter(self)
        h.addWidget(self.edit, 1)
        h.addWidget(QtWidgets.QLabel("@uw.edu"))
        self.go = QtWidgets.QPushButton(button, objectName="go")
        self.go.setEnabled(False)
        self.go.clicked.connect(self._go)
        row.addWidget(self.box, 1)
        row.addWidget(self.go)
        v.addLayout(row)
        self.help = _label("The part of your UW email before @uw.edu. Typing the whole email works too.",
                           "help", True)
        self.err = _label(NETID_RULE, "err", True)
        self.err.hide()
        v.addWidget(self.help)
        v.addWidget(self.err)

    def setFocus(self) -> None:          # noqa: N802 (Qt's name)
        self.edit.setFocus()

    def eventFilter(self, obj, e):       # noqa: N802
        if obj is self.edit and e.type() in (QtCore.QEvent.Type.FocusIn, QtCore.QEvent.Type.FocusOut):
            self._mark("focus", e.type() == QtCore.QEvent.Type.FocusIn)
        return False

    def _mark(self, prop: str, on: bool) -> None:
        self.box.setProperty(prop, on)
        self.box.style().unpolish(self.box)
        self.box.style().polish(self.box)

    def _edited(self, text: str) -> None:
        tidy = text.lower()
        if "@" in tidy:
            tidy = tidy.split("@", 1)[0].strip()
        if tidy != text:
            at = min(self.edit.cursorPosition(), len(tidy))
            self.edit.setText(tidy)
            self.edit.setCursorPosition(at)
        ok, typed = is_netid(tidy.strip()), bool(tidy.strip())
        self.go.setEnabled(ok)
        self.help.setVisible(ok or not typed)
        self.err.setVisible(typed and not ok)
        self._mark("bad", typed and not ok)

    def _go(self) -> None:
        netid = tidy_netid(self.edit.text())
        if is_netid(netid):
            self.submitted.emit(netid)


def _rank_line(netid: str, r: dict) -> str:
    """Under an instructor's or TA's card: "Instructor", "TA · AB, AC"."""
    p = r["people"].get(netid, {})
    if p.get("role") == "instructor":
        return "Instructor"
    if p.get("role") == "ta":
        return "TA" + (f" · {', '.join(p['sections'])}" if p.get("sections") else "")
    return ""


class _StaffPanel(QtWidgets.QWidget):
    """Under the NetID box, for an instructor or TA on the class list: their password, or, the first
    time, the setup code an instructor gave them and a password of their own. Also says when a
    NetID was refused. Students never see it."""

    def __init__(self, dialog):
        super().__init__()
        self.d, self.netid, self.mode = dialog, "", ""
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 12, 0, 0)
        v.setSpacing(5)
        self.who = _label("", "lab", True)
        v.addWidget(self.who)
        self.boxes = []
        for _ in range(3):
            lab = _label("", "help")
            box = QtWidgets.QFrame(objectName="idbox")
            h = QtWidgets.QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            edit = QtWidgets.QLineEdit()
            edit.returnPressed.connect(self._go)
            h.addWidget(edit)
            v.addWidget(lab)
            v.addWidget(box)
            self.boxes.append((lab, box, edit))
        self.err = _label("", "err", True)
        v.addWidget(self.err)
        row = QtWidgets.QHBoxLayout()
        self.help = _label("", "help", True)
        row.addWidget(self.help, 1)
        self.go = QtWidgets.QPushButton("Sign in", objectName="go")
        self.go.clicked.connect(self._go)
        row.addWidget(self.go, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        v.addLayout(row)
        self.hide()

    def open(self, netid: str, mode: str) -> None:
        from . import roster
        self.netid, self.mode = netid, mode
        rank = "an instructor" if roster.role_in(netid, self.d.r) == "instructor" else "a TA"
        fields = {"pw": ["Your password"],
                  "setup": ["Setup code from your instructor", "Choose your password (8 characters or more)",
                            "Type it again"],
                  "first": ["This computer's instructor password"]}[mode]
        self.who.setText({"first": f"{netid} becomes the class list's first instructor."}.get(
            mode, f"{netid} is {rank}."))
        for i, (lab, box, edit) in enumerate(self.boxes):
            on = i < len(fields)
            lab.setVisible(on)
            box.setVisible(on)
            edit.clear()
            edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Normal if mode == "setup" and i == 0
                             else QtWidgets.QLineEdit.EchoMode.Password)
            if on:
                lab.setText(fields[i])
        self.help.setText({"pw": "The same on every Newt computer. Forgot it? Ask an instructor for a new setup code.",
                           "setup": "Only the first time. Needs the internet.",
                           "first": "It becomes your own password, on every Newt computer. Needs the internet."}[mode])
        self.help.show()
        self.err.hide()
        self.go.show()
        self.go.setEnabled(True)
        self.go.setText("Sign in")
        self.show()
        self.boxes[0][2].setFocus()
        self.d.adjustSize()

    def refused(self, netid: str) -> None:
        self.who.setText(f"{netid} isn't confirmed for this course.")
        for lab, box, _ in self.boxes:
            lab.hide()
            box.hide()
        self.err.setText("If that's wrong, ask your instructor to let you back in.")
        self.err.show()
        self.help.hide()
        self.go.hide()
        self.show()
        self.d.adjustSize()

    def close_panel(self) -> None:
        self.hide()

    def _say(self, text: str) -> None:
        self.err.setText(text)
        self.err.show()
        self.go.setEnabled(True)
        self.go.setText("Sign in")

    def _go(self) -> None:
        from . import roster
        a, b, c = (e.text() for _, _, e in self.boxes)
        n, r = self.netid, self.d.r
        role = roster.role_in(n, r)
        if self.mode == "pw":
            if roster.password_right(n, a, r):
                return self.d.signed_in(n, role)
            self.boxes[0][2].selectAll()
            return self._say("That isn't your password.")
        if self.mode == "first":
            if not password_right(a):
                return self._say("That isn't this computer's instructor password.")
            done = lambda res: self._say(res["error"]) if "error" in res else self.d.signed_in(n, "instructor")  # noqa: E731
            self.go.setEnabled(False)
            self.go.setText("Saving…")
            return roster.make_first(n, a, done)
        if not roster.code_right(n, a, r):
            return self._say("That code isn't right, or it's more than a week old. Ask your instructor for a new one.")
        if len(b) < roster.MIN_PW:
            return self._say(f"Use at least {roster.MIN_PW} characters.")
        if b != c:
            return self._say("Those two passwords weren't the same.")
        self.go.setEnabled(False)
        self.go.setText("Saving…")
        roster.set_password(n, b, lambda res: self._say(res["error"]) if "error" in res else self.d.signed_in(n, role))


class SignInDialog(QtWidgets.QDialog):
    """Who's using Newt? A card for each person here, Add me for someone new (by UW NetID), or
    Guest. A card from before NetIDs asks once for its NetID (MoveToNetId). An instructor or TA on
    the class list (roster.py) gives their password in the card itself (_StaffPanel).
    ask: open straight at this NetID's password (Switch User to an instructor or TA)."""

    def __init__(self, parent=None, ask: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Newt")
        self.name: str | None = None
        self.role = "student"
        self.setObjectName("signin")
        self.setStyleSheet(_SIGNIN_CSS)
        lightdark.follow(self)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(30, 22, 30, 16)
        v.setSpacing(6)
        v.addWidget(_Logo(), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        title = QtWidgets.QLabel("Who's using Newt?")
        f = title.font()
        f.setPointSizeF(22)
        f.setBold(True)
        title.setFont(f)
        v.addWidget(title, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(_label("Your quests and charts are kept under your UW NetID.", "sub"),
                    0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(14)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(12)
        known = [p for p in people(machine_settings()) if p["name"] != INSTRUCTOR][:11]
        from . import roster
        self.r = roster.cached()
        self._first_next = False                  # the NetID box leads to First instructor sign-in (_first)
        tiles = [_Tile(p["name"], _rank_line(p["name"], self.r) or _progress(p["name"]), look_of(p["name"]),
                       old=needs_netid(p["name"])) for p in known]
        for t in tiles:
            t.clicked.connect(lambda _=False, n=t.name: self._card(n))
        add = _Tile("Add me", "", None)
        add.clicked.connect(self._add_me)
        for i, t in enumerate([*tiles, add]):
            grid.addWidget(t, i // 3, i % 3)
        v.addLayout(grid)
        grid.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.new_row = QtWidgets.QWidget()
        nv = QtWidgets.QVBoxLayout(self.new_row)
        nv.setContentsMargins(0, 10, 0, 0)
        nv.setSpacing(8)
        self.field = NetIdField("Start")
        self.field.submitted.connect(self._typed)
        nv.addWidget(self.field)
        if _records():
            nv.addWidget(_label(RECORDS_NOTE, "rec", True))
        v.addWidget(self.new_row)
        self.new_row.setVisible(not known)          # nobody yet: the NetID box straight away
        v.addSpacing(8)
        v.addWidget(_link("Use as guest", "Starts fresh and keeps nothing", lambda: self._pick(GUEST)),
                    0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.staff = _StaffPanel(self)
        v.addWidget(self.staff)
        self.first = _link("First instructor sign-in", "No instructor on the class list yet: type your NetID, "
                           "then this computer's instructor password", self._first)
        self.first.setVisible(_stored() is not None and not roster.has_instructor(self.r))
        v.addWidget(self.first, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(10)
        v.addWidget(_label("Not a password: use your own NetID. Switch later from your card at the top right.",
                           "note"), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        if not known:
            self.field.setFocus()
        roster.fetch(self._got)
        if ask:                                   # Switch User to an instructor or TA: their password
            QtCore.QTimer.singleShot(0, lambda: self._pick(ask))

    def _add_me(self) -> None:
        if self._first_next:                      # back to a plain NetID box
            self._first_next = False
            self.field.go.setText("Start")
            self.field.help.setText("The part of your UW email before @uw.edu. Typing the whole email works too.")
        self.new_row.show()
        self.field.setFocus()

    def _typed(self, netid: str) -> None:
        if self._first_next:                      # First instructor sign-in asked for the NetID: its password next
            return self.staff.open(netid, "first")
        known = {p["name"].lower(): p["name"] for p in people(machine_settings())}
        self._pick(known.get(netid, netid))       # a NetID with a card here opens that card

    def _card(self, name: str) -> None:
        if not needs_netid(name):
            return self._pick(name)
        d = MoveToNetId(name, self)
        if d.exec() == QtWidgets.QDialog.DialogCode.Accepted and d.name:
            self._pick(d.name)

    def _got(self, r: dict) -> None:
        """The class list as GitHub has it now (the cached one until then)."""
        if "error" not in r:
            self.r = r
            from . import roster
            self.first.setVisible(_stored() is not None and not roster.has_instructor(r))

    def _first(self) -> None:
        """Your NetID, then this computer's instructor password. With no NetID typed yet, the box asks for
        it first (its button says Next), so the link never seems to do nothing."""
        netid = tidy_netid(self.field.edit.text())
        if is_netid(netid):
            return self.staff.open(netid, "first")
        self._first_next = True
        self.staff.close_panel()
        self.field.go.setText("Next")
        self.field.help.setText("First instructor: type your NetID, then Next. "
                                "After it, this computer's instructor password.")
        self.new_row.show()
        self.field.setFocus()
        self.adjustSize()

    def _pick(self, name: str) -> None:
        from . import roster
        self.staff.close_panel()
        if name and name in self.r["refused"]:
            self.staff.refused(name)
            return
        if name and roster.is_staff(name, self.r):
            self.staff.open(name, "setup" if roster.needs_setup(name, self.r) else "pw")
            return
        self.name, self.role = name, "student"
        self.accept()

    def signed_in(self, name: str, role: str) -> None:
        self.name, self.role = name, role
        self.accept()


class MoveToNetId(QtWidgets.QDialog):
    """Which NetID is yours? Asked once of a card from before NetIDs: its quests, charts,
    windows and look move to the NetID (rename_person). .name: the card to open, or None."""

    def __init__(self, old: str, parent=None):
        super().__init__(parent)
        self.old, self.name = old, None
        self.setWindowTitle("Newt")
        self.setObjectName("signin")
        self.setStyleSheet(_SIGNIN_CSS)
        lightdark.follow(self)
        self.setMinimumWidth(440)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(30, 22, 30, 16)
        v.setSpacing(6)
        title = QtWidgets.QLabel(f"Which NetID is yours, {old}?")
        f = title.font()
        f.setPointSizeF(19)
        f.setBold(True)
        title.setFont(f)
        v.addWidget(title, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        sub = _label("Newt now keeps everyone under their UW NetID.\nYour quests, charts and windows move with you.",
                     "sub")
        sub.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(sub, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(10)
        self.field = NetIdField("Move to my NetID")
        self.field.submitted.connect(self._move)
        v.addWidget(self.field)
        if _records():
            v.addSpacing(4)
            v.addWidget(_label(RECORDS_NOTE, "rec", True))
        v.addSpacing(6)
        v.addWidget(_link("Not me", "Back to the cards", self.reject), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.field.setFocus()

    def _move(self, netid: str) -> None:
        there = next((p["name"] for p in people(machine_settings()) if p["name"].lower() == netid), None)
        if there:
            if QtWidgets.QMessageBox.question(
                    self, "Newt", f"{there} is already here. Use that card?\n\n"
                    f"{self.old}'s quests stay on {self.old}'s card.") != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            self.name = there
            return self.accept()
        problem = rename_person(self.old, netid)
        if problem:
            QtWidgets.QMessageBox.information(self, "Newt", problem)
            return
        self.name = netid
        self.accept()


def previous_session(settings) -> str | None:
    """The session this person had last: the newer of their most recent saved or opened session
    and their last unsaved recording, if either is still there."""
    from pathlib import Path
    from . import newtfile, session
    recent = settings.value("recent_sessions", [])
    recent = [recent] if isinstance(recent, str) else list(recent or [])
    found = []
    for p in [str(settings.value("last_live_session", "") or ""), *recent[:1]]:
        if not p:
            continue
        there = Path(p).is_file() if (newtfile.is_session_file(p) or p.lower().endswith(".mat")) \
            else session.is_session(p)
        if there:
            found.append((Path(p).stat().st_mtime, p))
    return max(found)[1] if found else None


class SessionChoice(QtWidgets.QDialog):
    """After the card: pick up the last session, or start a new one. .path: the one to load."""

    def __init__(self, name: str, previous: str, parent=None):
        super().__init__(parent)
        from pathlib import Path
        self.path: str | None = None
        self.setWindowTitle("Newt")
        self.setObjectName("signin")
        self.setStyleSheet(_SIGNIN_CSS + """
    #signin QPushButton#new { background: #fff; color: #1a5fd0; border: 1px solid #c9ced6;
                              border-radius: 8px; padding: 8px 18px; font-weight: 600; }
    #signin QPushButton#new:hover { border-color: #1a5fd0; }""")
        lightdark.follow(self)
        self.setMinimumWidth(420)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(30, 22, 30, 18)
        v.setSpacing(6)
        title = QtWidgets.QLabel(f"Welcome back, {name}")
        f = title.font()
        f.setPointSizeF(19)
        f.setBold(True)
        title.setFont(f)
        v.addWidget(title, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        when = time.strftime("%-d %b, %-I:%M %p", time.localtime(Path(previous).stat().st_mtime))
        sub = _label(f"Last session: {Path(previous).name}, {when}", "sub")
        sub.setToolTip(previous)
        v.addWidget(sub, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        v.addSpacing(12)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(10)
        load = QtWidgets.QPushButton("Load previous session", objectName="go")
        load.setToolTip(previous)
        load.clicked.connect(lambda: self._done(previous))
        new = QtWidgets.QPushButton("Start new session", objectName="new")
        new.clicked.connect(lambda: self._done(None))
        for b in (load, new):
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            row.addWidget(b, 1)
        v.addLayout(row)
        load.setDefault(True)
        load.setFocus()

    def _done(self, path: str | None) -> None:
        self.path = path
        self.accept()


def sign_in(parent=None) -> UserSettings | None:
    """Ask who's using Newt (unless Switch User already did); None if the window was closed."""
    from . import roster
    name, role, r = os.environ.pop(ENV, None), "student", roster.cached()
    machine = machine_settings()
    ask = None
    if name is not None and (roster.is_staff(name, r) or name in r["refused"] or name == INSTRUCTOR):
        ask, name = (name if name != INSTRUCTOR else None), None   # Switch User to staff asks for the password
    elif name is None:
        name = machine.value(SIGNED_IN) or None    # signed in until Log Out, staff too (no password again)
        if name in r["refused"] or name == INSTRUCTOR:
            name = None
        elif name is not None:
            role = roster.role_in(name, r)
    if name is None:
        d = SignInDialog(parent, ask=ask)
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted or d.name is None:
            return None
        name, role = d.name, d.role
    if name == GUEST:
        machine.remove(SIGNED_IN)
    else:
        machine.setValue(SIGNED_IN, name)
    s = UserSettings(name)
    s.role = role
    s.admin = role == "instructor"
    if s.admin:
        s.setValue("instructor_name", roster.entry(name).get("name") or name)   # who's named in the Edit Trace
        ranks.save_done(s, set())    # each sign-in starts with no quest done: Quest Testing sets them
    s.load_path = None         # the session to open at start (SessionChoice), if any
    if name != GUEST:
        _used(s, name)
        previous = previous_session(s)
        if previous:
            d = SessionChoice(name, previous, parent)
            if d.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return None
            s.load_path = d.path
    return s


def is_admin(settings) -> bool:
    """Whether the instructor is signed in: for anything only the instructor may do.
    False while the instructor previews as a student (visibility.py), so instructor tools hide."""
    from . import visibility
    return bool(getattr(settings, "admin", False)) and not visibility.preview


# -- this computer's old instructor password (before the class list): only for the first instructor ------
def _stored() -> dict | None:
    try:
        d = json.loads(str(machine_settings().value("instructor_pw", "") or ""))
        return d if isinstance(d, dict) and d.get("salt") and d.get("hash") else None
    except ValueError:
        return None


def password_right(pw: str) -> bool:
    from .roster import _matches         # hashed as the class list's passwords are: the one place for it
    return _matches(_stored(), pw)


def relaunch_as(name: str | None) -> None:
    """Start a new Newt for `name` (this one is closing); None: at the sign-in window."""
    args = [*sys.argv[1:]] if getattr(sys, "frozen", False) else ["-m", "newt", *sys.argv[1:]]
    env = QtCore.QProcessEnvironment.systemEnvironment()
    if name is not None:
        env.insert(ENV, name)
    else:
        env.remove(ENV)
        machine_settings().remove(SIGNED_IN)   # Log Out: the next launch asks who it is
    p = QtCore.QProcess()
    p.setProgram(sys.executable)
    p.setArguments(args)
    p.setProcessEnvironment(env)
    p.startDetached()


def pick_other(parent) -> str | None:
    """Switch User: the name picked, or None if cancelled."""
    d = SignInDialog(parent)
    return d.name if d.exec() == QtWidgets.QDialog.DialogCode.Accepted else None


class AboutCard(QtWidgets.QFrame):
    """NEWT's logo, version and publication date, in a small card that closes on a click away."""

    def __init__(self, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        from . import __published__, __version__
        self.setObjectName("about")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet("#about { background: #ffffff; border: 1px solid #d9dce1; border-radius: 10px; }"
                           "#about QLabel { color: #1f2328; background: transparent; }"
                           "#about QLabel#dim { color: #5c6370; }")
        lightdark.follow(self)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 16, 22, 16)
        v.setSpacing(4)
        logo = QtWidgets.QLabel()
        logo.setPixmap(QtGui.QPixmap(LOGO).scaledToWidth(150, QtCore.Qt.TransformationMode.SmoothTransformation))
        v.addWidget(logo, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        ver = QtWidgets.QLabel(f"Version {__version__}")
        f = ver.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.15)
        ver.setFont(f)
        v.addWidget(ver, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        try:
            day = time.strftime("%-d %B %Y", time.strptime(__published__, "%Y-%m-%d"))
        except ValueError:
            day = __published__
        v.addWidget(QtWidgets.QLabel(f"Published {day}", objectName="dim"), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)


# -- Manage Users ----------------------------------------------------------------------------------
def _own_store(name: str) -> QtCore.QSettings:
    return QtCore.QSettings(ORG, f"{APP}.user.{_slug(name)}")


def _wipe(store: QtCore.QSettings) -> None:
    path = store.fileName()
    store.clear()
    store.sync()
    if path.endswith(".plist") and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def rename_person(old: str, new: str, current=None) -> str | None:
    """Rename someone, keeping everything kept under their name. A problem, or None."""
    new = " ".join(new.split())
    if not new:
        return "Type a name."
    if new.lower() == INSTRUCTOR.lower() or old == INSTRUCTOR:
        return f"{INSTRUCTOR} is kept for the instructor."
    if new.lower() != old.lower() and any(p["name"].lower() == new.lower() for p in people(machine_settings())):
        return f"Someone here is already called {new}."
    if _slug(new) != _slug(old):
        src, dst = _own_store(old), _own_store(new)
        for k in src.allKeys():
            dst.setValue(k, src.value(k))
        dst.sync()
        _wipe(src)
        if current is not None and getattr(current, "user", None) == old:
            current._own = dst                    # the one signed in keeps going, under the new name
    if current is not None and getattr(current, "user", None) == old:
        current.user = new
    s = machine_settings()
    ps = people(s)
    for p in ps:
        if p["name"] == old:
            p["name"] = new
    s.setValue("users", json.dumps(ps))
    s.sync()
    return None


def reset_person(name: str) -> None:
    """Clear their quests, chart layouts and windows; their name and card stay."""
    _wipe(_own_store(name))


def remove_person(name: str) -> None:
    """Their name, card and everything kept under it."""
    _wipe(_own_store(name))
    s = machine_settings()
    s.setValue("users", json.dumps([p for p in people(s) if p["name"] != name]))
    s.sync()


def _when(t: float) -> str:
    days = int((time.time() - t) // 86400)
    return ("today" if days < 1 else "yesterday" if days < 2 else
            time.strftime("%A", time.localtime(t)) if days < 7 else time.strftime("%-d %b %Y", time.localtime(t)))


class ManageUsers(QtWidgets.QDialog):
    """Everyone on this computer: rename, reset their progress, or remove them."""

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.me = getattr(settings, "user", None)
        self.setWindowTitle("Manage Users")
        self.setObjectName("manage")
        self.setStyleSheet("""
            #manage { background: #ffffff; }
            #manage QMessageBox, #manage QInputDialog { background: #ffffff; }
            #manage QLabel { color: #1f2328; background: transparent; }
            #manage QLabel#dim { color: #6b7280; }
            #manage QScrollArea, #manage #rows { background: #ffffff; border: 0; }
            #manage QPushButton { background: #eef0f3; color: #1f2328; border: 0; border-radius: 7px; padding: 5px 12px; }
            #manage QPushButton:hover { background: #e1e4e8; }
            #manage QPushButton:disabled { color: #b0b5bc; background: #f5f6f8; }
            #manage QPushButton#danger { color: #b42318; }
            #manage QPushButton#danger:disabled { color: #e0b4b0; }""")
        lightdark.follow(self)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        title = QtWidgets.QLabel("People on this computer")
        f = title.font()
        f.setPointSizeF(18)
        f.setBold(True)
        title.setFont(f)
        v.addWidget(title)
        v.addWidget(QtWidgets.QLabel("Only the instructor sees this.", objectName="dim"))
        v.addSpacing(8)
        self.rows = QtWidgets.QWidget(objectName="rows")
        self.list = QtWidgets.QVBoxLayout(self.rows)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.rows)
        scroll.setMinimumSize(620, 320)
        v.addWidget(scroll, 1)
        done = QtWidgets.QPushButton("Done")
        done.clicked.connect(self.accept)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(done)
        v.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        while self.list.count():
            it = self.list.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        everyone = [p for p in people(machine_settings()) if p["name"] != INSTRUCTOR]
        if not everyone:
            self.list.addWidget(QtWidgets.QLabel("Nobody yet: NetIDs are added at sign-in.", objectName="dim"))
        for p in everyone:
            self.list.addWidget(self._row(p))
        self.list.addStretch(1)

    def _row(self, p: dict) -> QtWidgets.QWidget:
        name = p["name"]
        me = name == self.me
        w = QtWidgets.QWidget()
        w.setStyleSheet("border-bottom: 1px solid #eceef0;")
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(4, 10, 4, 10)
        h.addWidget(_Avatar(name, look_of(name), 38))
        h.addSpacing(8)
        text = QtWidgets.QVBoxLayout()
        text.setSpacing(1)
        nm = QtWidgets.QLabel(name + ("  (you)" if me else ""))
        f = nm.font()
        f.setBold(True)
        nm.setFont(f)
        nm.setStyleSheet("border: 0;")
        sub = QtWidgets.QLabel(f"{_progress(name)} · last signed in {_when(float(p.get('used', 0)))}"
                               + (" · needs NetID" if needs_netid(name) else ""), objectName="dim")
        sub.setStyleSheet("border: 0;")
        text.addWidget(nm)
        text.addWidget(sub)
        h.addLayout(text, 1)
        busy = "You're signed in as this person: switch user first." if me else ""
        for label, fn, danger, mine_ok in (("Rename…", self._rename, False, True),
                                           ("Reset progress…", self._reset, False, False),
                                           ("Remove…", self._remove, True, False)):
            b = QtWidgets.QPushButton(label, objectName="danger" if danger else "")
            b.setStyleSheet("")
            b.clicked.connect(lambda _=False, n=name, fn=fn: fn(n))
            if me and not mine_ok:
                b.setEnabled(False)
                b.setToolTip(busy)
            h.addWidget(b)
        return w

    def _rename(self, name: str) -> None:
        new, ok = QtWidgets.QInputDialog.getText(self, "Rename", f"{name}'s UW NetID:",
                                                 text="" if needs_netid(name) else name)
        new = tidy_netid(new)
        if not ok or new == name:
            return
        problem = None if is_netid(new) else NETID_RULE
        problem = problem or rename_person(name, new, self.settings)
        if problem:
            QtWidgets.QMessageBox.information(self, "Rename", problem)
        if self.me == name and getattr(self.settings, "user", name) != name:
            self.me = self.settings.user
        self._fill()

    def _reset(self, name: str) -> None:
        if QtWidgets.QMessageBox.question(
                self, "Reset progress", f"Clear {name}'s quests, chart layouts and windows?\n\n"
                "Their name and card stay. This can't be undone.") == QtWidgets.QMessageBox.StandardButton.Yes:
            reset_person(name)
            self._fill()

    def _remove(self, name: str) -> None:
        if QtWidgets.QMessageBox.question(
                self, "Remove", f"Remove {name} and everything kept under their name: quests, chart layouts, "
                "windows and card?\n\nRecordings and .newt files aren't touched. This can't be undone."
        ) == QtWidgets.QMessageBox.StandardButton.Yes:
            remove_person(name)
            self._fill()
