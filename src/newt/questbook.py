"""Quests & Rewards (quest_browser_mockup.html, layout A): the quest journal and what points
and quests unlock. It opens from the card's menu (top right) and from the Guide tab's rank line.

Quests: chapters that fold open, with what each one counts and earns on the right: the
getting started quests, the course's lessons (main quests: done when every checkpoint
question on the page is answered, as lessons/lesson.js reports it; a lesson with no questions
yet gives no points) and the guides (a guide counts once its end quiz is all right). Each lab's
experiments are to join as side quests, done when Newt finds the recording and the measure
with its error in the student's file.

Rewards: the ranks along a line, then logos (the newt at the top right), card frames, titles
and color themes (style.SKINS). Logos come from quests and guides, frames from rank; a theme needs
every quest and more besides. Nothing here locks a tool a lab
needs. What is worn: the logo, title and theme in the person's own settings, the frame on their card.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import visibility
from . import style
from .ranks import (DEFAULT_RANKS, QUESTS, SERIES_LOGO, done_levels, fraction, guides_read, lesson_done, lesson_progress,
                    points, rank_name, rank_of, title_shown, to_next, won_short, won_text, xp_of)
from .guidepage import GUIDES
from .users import is_admin, look_of, paint_avatar, set_look

AMBER, PURPLE, GREEN = "#f5a623", "#7c3aed", "#1f8a4c"
ICON = Path(__file__).with_name("icons") / "icon_256.png"
SHELF_TITLES = {"Build": "Circuit builder", "Record": "Clean signal", "Analyze": "Spike sorter",
                "Measure": "Power user", "Test": "Error-bar keeper"}
ORGANISMS = {"squid": ("🦑", "#f2edff"), "lobster": ("🦞", "#fff0ea"), "owl": ("🦉", "#f6f0e6")}



def _vis_mark(it: QtWidgets.QTreeWidgetItem, key: str) -> None:
    """A row students don't see today, tinted for the instructor (visibility.mark)."""
    m = visibility.mark(key)
    if m:
        c = QtGui.QColor(m[0])
        c.setAlpha(40)
        for col in range(it.columnCount()):
            it.setBackground(col, c)
        it.setToolTip(0, f"Students: {m[1].lower()}")

class Got:
    """What a person has so far: quests done, guides read, points and rank."""

    def __init__(self, settings):
        self.done, self.read = done_levels(settings), guides_read(settings)
        self.lessons = lesson_progress(settings)              # {page file: {lesson id: [title, answered, questions]}}
        self.xp = xp_of(settings, self.done)
        self.rank = rank_of(self.xp)
        self.pages = sum(1 for rows in self.lessons.values() if isinstance(rows, dict) and lesson_done(rows))
        self.admin = is_admin(settings)

    def shelf(self, i: int) -> bool:
        return all(f in self.read for f, _ in GUIDES[i][1])

    def meets(self, w: str) -> bool:
        """One thing that wins a reward (ranks._WON)."""
        if w == "quests":
            return {k for k, _ in QUESTS} <= self.done
        if w == "guides":
            return self.every_guide
        if w.startswith("shelf:"):
            return any(shelf == w[6:] and self.shelf(i) for i, (shelf, _) in enumerate(GUIDES))
        if w.startswith("rank:"):
            return self.rank >= int(w[5:])
        if w.startswith("lessons:"):
            return self.pages >= int(w[8:])
        return True

    def count(self, w: str) -> str:
        """How far along it is, in numbers."""
        if w == "quests":
            return f"{len({k for k, _ in QUESTS} & self.done)} of {len(QUESTS)}"
        if w == "guides":
            every = [f for _, fs in GUIDES for f, _ in fs]
            return f"{sum(f in self.read for f in every)} of {len(every)}"
        if w.startswith("rank:"):
            return f"{self.xp} of {points().ranks[int(w[5:])][1]} XP"
        if w.startswith("lessons:"):
            return f"{min(self.pages, int(w[8:]))} of {w[8:]}"
        return ""

    @property
    def every_guide(self) -> bool:
        return all(self.shelf(i) for i in range(len(GUIDES)))


@dataclass
class Reward:
    kind: str                       # "logo" | "frame" | "title" | "theme"
    key: str                        # "" is the plain one (no frame, no title)
    name: str
    won: str                        # what wins it (ranks.won_text): "" for the ones everyone has
    fact: str

    @property
    def how(self) -> str:
        """How to win it; "" for the ones everyone has."""
        return won_text(self.won)

    def has(self, g: "Got") -> bool:
        if self.kind == "theme" and g.admin:
            return True                     # an instructor can see each one worn
        return all(g.meets(w) for w in self.won.split("+"))

    @property
    def editable(self) -> bool:
        """The instructor may rename it, say what it is and what wins it (Points and rewards). Not the plain
        ones everyone has, nor the ranks' titles, which are the ranks' own names."""
        return bool(self.key) and self.key != "classic" and not (self.kind == "title" and self.key in dict(DEFAULT_RANKS))


# The logos the getting started quests can win: ranks.SERIES_LOGO at the end of the series. Squid and
# lobster wait for the quests still to come.
QUEST_LOGOS = {
    "night": ("Night newt", "Looks its best with the dark theme."),
    "squid": ("Squid giant axon", "Hodgkin and Huxley plotted current against voltage in the squid giant axon."),
    "lobster": ("Lobster axon",
                "Hodgkin and Rushton measured the membrane’s resistance and capacitance in lobster nerve fibres (1946)."),
}


def own_rewards() -> list[Reward]:
    """Every reward as Newt first made it, in the order the Rewards tab shows them: the getting started
    series' logo first. A rank's title keeps the rank's first name as its key (what is worn)."""
    last = len(DEFAULT_RANKS) - 1
    R = [Reward("logo", "classic", "Classic newt", "", "The newt you started with.")]
    R += [Reward("logo", SERIES_LOGO, QUEST_LOGOS[SERIES_LOGO][0], "quests", QUEST_LOGOS[SERIES_LOGO][1])]
    R += [Reward("logo", "owl", "Barn owl", "guides",
                 "Barn owls find a sound from about a hundredth of a millisecond’s difference in when it reaches each ear."),
          Reward("logo", "gold", "Golden newt", f"rank:{last}", "For the top rank."),
          Reward("frame", "", "No frame", "", "Your card as it is.")]
    R += [Reward("frame", k, n, f"rank:{r}", "A ring around your card, wherever it shows.")
          for k, n, r in (("bronze", "Bronze ring", 1), ("silver", "Silver ring", 2), ("gold", "Gold ring", 3),
                          ("spike", "Spike ring", last))]
    R += [Reward("title", "", "No title", "", "Just your name.")]
    R += [Reward("title", n, n, f"rank:{r}" if r else "", "Your rank, as a title beside your name.")
          for r, (n, _) in enumerate(DEFAULT_RANKS)]
    R += [Reward("title", "Ohm’s apprentice", "Ohm’s apprentice", "quests", "For the getting started quests.")]
    R += [Reward("title", t, t, f"shelf:{shelf}", f"For reading every {shelf} guide.")
          for shelf, _ in GUIDES for t in (SHELF_TITLES.get(shelf, shelf),)]
    R += [Reward("theme", "", "Newt’s own", "", "The plain light and dark."),
          Reward("theme", "scope", "Oscilloscope", "quests+rank:3",
                 "The green glow of the phosphor screens spikes were first watched on."),
          Reward("theme", "sea", "Squid blue", f"quests+rank:{last}",
                 "The sea the squid giant axon came from."),
          Reward("theme", "golgi", "Golgi stain", "quests+guides",
                 "Golgi’s silver stain fills a few neurons completely, dark against amber."),
          Reward("theme", "nissl", "Nissl violet", "quests+lessons:4",
                 "Cresyl violet stains the Nissl substance, so every cell body shows."),
          Reward("theme", "confocal", "Confocal", "quests+guides+lessons:8",
                 "Magenta, as a fluorescent dye looks under the confocal microscope. The hardest to win.")]
    return R


def rewards() -> list[Reward]:
    """Every reward as this Newt counts it: Newt's own, as the instructor changed them (ranks.points())."""
    p = points()
    out = []
    for r in own_rewards():
        if r.kind == "title" and r.key in dict(DEFAULT_RANKS):
            r.name = title_shown(r.key)          # a rank's title is the rank's name, as it is now
        elif r.editable:
            for k, v in p.rewards.get(_rid(r), {}).items():
                setattr(r, k, v)
        out.append(r)
    return out


def won_by(rs: list[Reward], kind: str, won: str) -> Reward | None:
    """The first reward of a kind that `won` wins (the quests' badge, the guides' title…)."""
    return next((r for r in rs if r.kind == kind and r.won == won), None)


def _rid(r: Reward) -> str:
    return f"{r.kind}:{r.key}"


def _seen(settings) -> set[str]:
    return {x for x in str(settings.value("rewards_seen", "") or "").split("|") if x}


def new_rewards(settings, name: str = "") -> int:
    """How many rewards this person has won and not yet looked at (the card's menu shows it)."""
    g, seen = Got(settings), _seen(settings)
    return sum(1 for r in rewards() if r.how and r.has(g) and _rid(r) not in seen)


def worn(settings, kind: str, name: str = "") -> str:
    """The logo or title a person has on ("" for none), or their frame."""
    if kind == "frame":
        return look_of(name).get("frame", "") if name else ""
    return str(settings.value(f"wear_{kind}", "") or "")


# -- logos --------------------------------------------------------------------------------
_PIX: dict = {}


def _recolour(img: QtGui.QImage, key: str) -> QtGui.QImage:
    """The newt as the night one (lightness turned over, hue kept) or the golden one."""
    img = img.convertToFormat(QtGui.QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    bits = img.constBits()
    if hasattr(bits, "setsize"):                 # PyQt hands back a pointer; PySide a buffer
        bits.setsize(img.sizeInBytes())
    a = np.frombuffer(bits, np.uint8).reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4).astype(np.float32)
    bgr = a[..., :3]
    if key == "night":
        bgr = 255 - bgr.max(axis=2, keepdims=True) - bgr.min(axis=2, keepdims=True) + bgr
    else:
        y = (0.11 * bgr[..., 0] + 0.59 * bgr[..., 1] + 0.3 * bgr[..., 2])[..., None] / 255
        dark, mid, light = (np.array(c[::-1], np.float32) for c in ((59, 42, 6), (224, 168, 32), (255, 246, 214)))
        bgr = np.where(y < 0.5, dark + (mid - dark) * (y * 2), mid + (light - mid) * (y * 2 - 1))
    out = np.concatenate([np.clip(bgr, 0, 255), a[..., 3:]], axis=2).astype(np.uint8)
    return QtGui.QImage(out.tobytes(), w, h, 4 * w, QtGui.QImage.Format.Format_ARGB32).copy()


def logo_pixmap(key: str, px: int, dpr: float = 2.0) -> QtGui.QPixmap:
    """A logo `px` points across: the newt (as it is, night or golden) or an organism's badge."""
    k = (key, px, dpr)
    if k in _PIX:
        return _PIX[k]
    n = max(8, round(px * dpr))
    if key in ORGANISMS:
        emoji, bg = ORGANISMS[key]
        img = QtGui.QImage(n, n, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(img)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 30), max(1.0, n / 64)))
        p.setBrush(QtGui.QColor(bg))
        p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, n - 1, n - 1), n * 0.22, n * 0.22)
        f = QtGui.QFont()
        f.setFamilies(["Apple Color Emoji", "Segoe UI Emoji", "Noto Color Emoji"])
        f.setPixelSize(max(6, round(n * 0.44)))
        p.setFont(f)
        p.drawText(QtCore.QRectF(0, n * 0.06, n, n * 0.6), QtCore.Qt.AlignmentFlag.AlignCenter, emoji)
        pen = QtGui.QPen(QtGui.QColor(PURPLE), n * 0.045)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x * n, y * n) for x, y in
                                        ((.08, .82), (.36, .82), (.42, .82), (.48, .62), (.54, .93), (.6, .82), (.92, .82))]))
        p.end()
    else:
        img = QtGui.QImage(str(ICON)).scaled(n, n, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                             QtCore.Qt.TransformationMode.SmoothTransformation)
        if key in ("night", "gold"):
            img = _recolour(img, key)
    pm = QtGui.QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    _PIX[k] = pm
    return pm


def logo_icon(key: str) -> QtGui.QIcon | None:
    """The toolbar's logo for a worn key; None for the classic newt (the app's own icon)."""
    return None if key in ("", "classic") else QtGui.QIcon(logo_pixmap(key, 43))


# -- small painted pieces ----------------------------------------------------------------
class RankTrack(QtWidgets.QWidget):
    """The ranks along a line, each where its points put it, filled as far as the points earned."""

    def __init__(self):
        super().__init__()
        self.xp, self.t = 0, style.tokens(style.LIGHT)
        self.setFixedHeight(54)

    def show_xp(self, xp: int, t: dict) -> None:
        if (xp, t) != (self.xp, self.t):
            self.xp, self.t = xp, t
            self.update()

    def paintEvent(self, e) -> None:
        q = QtGui.QPainter(self)
        q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        ranks = points().ranks
        t, top, k = self.t, ranks[-1][1], rank_of(self.xp)
        x0, x1, y = 9.0, self.width() - 9.0, 10.0
        q.setPen(QtCore.Qt.PenStyle.NoPen)
        q.setBrush(QtGui.QColor(t["line"]))
        q.drawRoundedRect(QtCore.QRectF(x0, y - 2, x1 - x0, 4), 2, 2)
        q.setBrush(QtGui.QColor(AMBER))
        q.drawRoundedRect(QtCore.QRectF(x0, y - 2, (x1 - x0) * min(1.0, self.xp / top), 4), 2, 2)
        name, small = QtGui.QFont(self.font()), QtGui.QFont(self.font())
        if small.pointSizeF() > 0:
            small.setPointSizeF(small.pointSizeF() * 0.88)
        for i, (rank, at) in enumerate(ranks):
            x = x0 + (x1 - x0) * at / top
            q.setPen(QtGui.QPen(QtGui.QColor(AMBER if i <= k else t["line"]), 2))
            q.setBrush(QtGui.QColor(AMBER if i <= k else t["panel"]))
            q.drawEllipse(QtCore.QPointF(x, y), 7, 7)
            name.setBold(i <= k)
            for font, text, color, base in ((name, rank, t["ink"] if i <= k else t["subtle"], y + 25),
                                            (small, f"{at} XP", t["subtle"], y + 40)):
                w = QtGui.QFontMetricsF(font).horizontalAdvance(text)
                left = 0.0 if i == 0 else self.width() - w if i == len(ranks) - 1 else x - w / 2
                q.setFont(font)
                q.setPen(QtGui.QColor(color))
                q.drawText(QtCore.QPointF(left, base), text)


class _Card(QtWidgets.QWidget):
    """A person's card at a size, with their frame (or one being tried)."""

    def __init__(self, name: str, size: int):
        super().__init__()
        self.name, self.look = name, look_of(name) if name else {"colour": "#8a9099", "shape": "circle", "emoji": ""}
        self.setFixedSize(size, size)

    def set_look(self, look: dict) -> None:
        self.look = dict(look)
        self.update()

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        paint_avatar(p, QtCore.QRectF(1, 1, self.width() - 2, self.height() - 2), self.name or "?", self.look)


def _dot(state: str) -> QtGui.QIcon:
    """The journal's marks: done (a green tick), under way (half), or not yet (a ring)."""
    pm = QtGui.QPixmap(28, 28)
    pm.setDevicePixelRatio(2)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    r = QtCore.QRectF(1.5, 1.5, 11, 11)
    if state == "done":
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(GREEN))
        p.drawEllipse(r)
        pen = QtGui.QPen(QtGui.QColor("#ffffff"), 1.6)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(4.4, 7.2), QtCore.QPointF(6.3, 9.1), QtCore.QPointF(9.8, 5.2)]))
    else:
        p.setPen(QtGui.QPen(QtGui.QColor(AMBER if state == "half" else "#a3a9b5"), 1.4))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
        if state == "half":
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(AMBER))
            p.drawPie(r, 90 * 16, 180 * 16)
    p.end()
    return QtGui.QIcon(pm)


def _paint_theme(p: QtGui.QPainter, r: QtCore.QRectF, key: str) -> None:
    """A small window in a color theme: dark on the left half, light on the right."""
    whole = QtGui.QPainterPath()
    whole.addRoundedRect(r, 7, 7)
    p.save()
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    for mode, x in ((style.DARK, r.left()), (style.LIGHT, r.center().x())):
        t = style.tokens(mode, key)
        half = QtCore.QRectF(x, r.top(), r.width() / 2, r.height())
        p.setClipPath(whole)
        p.fillRect(half, QtGui.QColor(t["ground"]))
        p.fillRect(QtCore.QRectF(x, r.top(), half.width(), 10), QtGui.QColor(t["button"]))
        p.setBrush(QtGui.QColor(t["focus"]))
        p.drawRoundedRect(QtCore.QRectF(x + 6, r.top() + 16, half.width() - 12, 8), 3, 3)
        for k, name in enumerate(("ink", "link")):
            p.setBrush(QtGui.QColor(t[name]))
            p.drawRoundedRect(QtCore.QRectF(x + 6, r.top() + 29 + 8 * k, half.width() - 12 - 8 * k, 3), 1.5, 1.5)
    p.restore()
    p.setPen(QtGui.QPen(QtGui.QColor(128, 128, 128, 110), 1))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawPath(whole)


class _Tile(QtWidgets.QAbstractButton):
    """One reward: its picture, its name, and whether it is on, yours, or how to win it."""
    W, H = 150, 128

    def __init__(self, book: "QuestBook", r: Reward):
        super().__init__()
        self.book, self.r = book, r
        self.setFixedSize(self.W, self.H)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip(r.fact)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        b, r, t = self.book, self.r, self.book.t
        owned, on = r.has(b.got), b.wearing(r)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        box = QtCore.QRectF(1, 1, self.W - 2, self.H - 2)
        p.setPen(QtGui.QPen(QtGui.QColor(t["focus"] if on else t["focus"] if self.underMouse() and owned else t["line"]),
                            2 if on else 1))
        p.setBrush(QtGui.QColor(t["panel"]))
        p.drawRoundedRect(box, 10, 10)
        icon = QtCore.QRectF(self.W / 2 - 24, 12, 48, 48)
        p.setOpacity(1.0 if owned else 0.32)
        if r.kind == "logo":
            p.drawPixmap(icon.toRect(), logo_pixmap(r.key, 48))
        elif r.kind == "frame":
            paint_avatar(p, icon.adjusted(2, 2, -2, -2), b.name or "?", {**b.look, "frame": r.key})
        elif r.kind == "theme":
            p.setOpacity(1.0 if owned else 0.55)
            _paint_theme(p, icon.adjusted(-14, 0, 14, 0), r.key)
        else:
            f = QtGui.QFont(self.font())
            f.setItalic(True)
            f.setPointSizeF(f.pointSizeF() * 1.1)
            p.setFont(f)
            p.setPen(QtGui.QColor(t["ink"]))
            text = f"“{r.name}”" if r.key else "—"
            p.drawText(QtCore.QRectF(6, 12, self.W - 12, 48), QtCore.Qt.AlignmentFlag.AlignCenter,
                       QtGui.QFontMetrics(f).elidedText(text, QtCore.Qt.TextElideMode.ElideRight, self.W - 12))
        p.setOpacity(1.0)
        f = QtGui.QFont(self.font())
        f.setBold(True)
        p.setFont(f)
        p.setPen(QtGui.QColor(t["ink"]))
        if r.kind != "title" or not r.key:
            p.drawText(QtCore.QRectF(6, 64, self.W - 12, 18), QtCore.Qt.AlignmentFlag.AlignCenter,
                       QtGui.QFontMetrics(f).elidedText(r.name, QtCore.Qt.TextElideMode.ElideRight, self.W - 12))
        f.setBold(False)
        if f.pointSizeF() > 0:
            f.setPointSizeF(f.pointSizeF() * 0.86)
        p.setFont(f)
        state = "Wearing" if on else "Click to put on" if owned else f"🔒 {won_short(r.won) if '+' in r.won else r.how}"
        p.setPen(QtGui.QColor(t["picked"] if on else t["subtle"]))
        p.drawText(QtCore.QRectF(8, 84, self.W - 16, 40),
                   QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.TextFlag.TextWordWrap, state)
        if owned and _rid(r) in b.fresh:
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(t["focus"]))
            p.drawRoundedRect(QtCore.QRectF(self.W - 44, 8, 36, 16), 8, 8)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QtGui.QColor("#ffffff"))
            p.drawText(QtCore.QRectF(self.W - 44, 8, 36, 16), QtCore.Qt.AlignmentFlag.AlignCenter, "NEW")


# -- the window ---------------------------------------------------------------------------
def _label(text: str = "", name: str = "", rich: bool = False, wrap: bool = False, scale: float = 1.0,
           bold: bool = False, italic: bool = False) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text)
    if name:
        lab.setObjectName(name)
    if rich:
        lab.setTextFormat(QtCore.Qt.TextFormat.RichText)
    lab.setWordWrap(wrap)
    f = lab.font()
    if scale != 1.0 and f.pointSizeF() > 0:
        f.setPointSizeF(f.pointSizeF() * scale)
    f.setBold(bold)
    f.setItalic(italic)
    lab.setFont(f)
    return lab


class QuestBook(QtWidgets.QDialog):
    """Quests & Rewards. One window, reused; it reads the quests and settings only when shown
    or when the quests move, so it costs nothing while a recording runs."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.settings = main.settings
        self.name = getattr(main.settings, "user", "")
        self.setWindowTitle("Quests & Rewards")
        self.resize(960, 650)
        self.t = style.tokens(style.LIGHT)
        self.sel: tuple = ("chapter", "start")
        self.fresh: set[str] = set()
        self.got = Got(self.settings)
        self.look = look_of(self.name) if self.name else {"colour": "#8a9099", "shape": "circle", "emoji": "", "frame": ""}
        quest = main.quest
        self.all = rewards()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # who: the card, name and title, rank, and the points to the next rank
        head = QtWidgets.QFrame(objectName="qbHead")
        h = QtWidgets.QHBoxLayout(head)
        h.setContentsMargins(20, 14, 20, 12)
        h.setSpacing(14)
        self.card = _Card(self.name, 58)
        h.addWidget(self.card)
        who = QtWidgets.QVBoxLayout()
        who.setSpacing(2)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(_label(self.name or "Guest", "qbName", scale=1.3, bold=True))
        self.title_lab = _label("", "qbDim", italic=True)
        top.addWidget(self.title_lab)
        top.addStretch(1)
        who.addLayout(top)
        self.rank_lab = _label("", "qbInk", rich=True)
        who.addWidget(self.rank_lab)
        h.addLayout(who)
        h.addSpacing(18)
        pts = QtWidgets.QVBoxLayout()
        pts.setSpacing(4)
        nums = QtWidgets.QHBoxLayout()
        self.xp_lab, self.next_lab = _label("", "qbInk", rich=True), _label("", "qbDim")
        nums.addWidget(self.xp_lab)
        nums.addStretch(1)
        nums.addWidget(self.next_lab)
        pts.addLayout(nums)
        self.bar = QtWidgets.QProgressBar(objectName="qbBar")
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(9)
        pts.addWidget(self.bar)
        pts.addWidget(_label("Quests, lessons and guides give points. Lab experiments will too.", "qbDim", scale=0.9))
        h.addLayout(pts, 1)
        v.addWidget(head)

        self.tabs = QtWidgets.QTabWidget(objectName="qbTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._quests_tab(), "Quests")
        self.tabs.addTab(self._rewards_tab(), "Rewards")
        if is_admin(self.settings):                  # what things are worth and what wins what: instructors only
            from .pointsform import PointsForm
            self.tabs.addTab(PointsForm(self), "Points and rewards")
        self.tabs.currentChanged.connect(self._tab_changed)
        v.addWidget(self.tabs, 1)
        quest.moved.connect(self._moved)
        self.apply_theme(main._app_mode())

    # -- the Quests tab ---------------------------------------------------------------------
    def _quests_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.tree = QtWidgets.QTreeWidget(objectName="qbTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(18)
        self.tree.setIconSize(QtCore.QSize(14, 14))
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._picked)
        h.addWidget(self.tree, 1)
        side = QtWidgets.QFrame(objectName="qbDetail")
        side.setFixedWidth(340)
        d = QtWidgets.QVBoxLayout(side)
        d.setContentsMargins(20, 18, 20, 18)
        d.setSpacing(6)
        self.d_kind = _label("", "qbKind", scale=0.82, bold=True)
        self.d_title = _label("", "qbInk", rich=True, wrap=True, scale=1.25, bold=True)
        self.d_body = _label("", "qbBody", rich=True, wrap=True)
        gain = QtWidgets.QFrame(objectName="qbGain")
        g = QtWidgets.QHBoxLayout(gain)
        g.setContentsMargins(10, 8, 10, 8)
        g.setSpacing(10)
        self.d_pic = QtWidgets.QLabel()
        self.d_pic.setFixedSize(40, 40)
        self.d_gain = _label("", "qbInk", rich=True, wrap=True)
        g.addWidget(self.d_pic, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        g.addWidget(self.d_gain, 1)
        self.d_gain_box = gain
        self.d_go = QtWidgets.QPushButton(objectName="qbGo")
        self.d_go.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.d_go.clicked.connect(self._go)
        for wdg in (self.d_kind, self.d_title, self.d_body):
            d.addWidget(wdg)
        d.addSpacing(6)
        d.addWidget(gain)
        d.addSpacing(6)
        d.addWidget(self.d_go, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        d.addStretch(1)
        h.addWidget(side)
        return w

    def _fill_tree(self) -> None:
        q, g = self.main.quest, self.got
        self.tree.blockSignals(True)
        self.tree.clear()
        bold = QtGui.QFont(self.tree.font())
        bold.setBold(True)
        dim = QtGui.QColor(self.t["subtle"])

        def item(parent, text, xp, key, state=None):
            it = QtWidgets.QTreeWidgetItem(parent, [text, xp])
            it.setData(0, QtCore.Qt.ItemDataRole.UserRole, key)
            it.setForeground(1, dim)
            it.setTextAlignment(1, QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            if state:
                it.setIcon(0, _dot(state))
            if parent is self.tree:
                it.setFont(0, bold)
            return it

        on = q.level if q.state == "on" else None
        p = points()
        got_q = sum(p.quests.get(k, 0) for k in g.done)
        start = item(self.tree, "Getting started", f"{got_q} / {sum(p.quests.values())} XP", ("chapter", "start"))
        for i, lv in enumerate(q.levels):
            if not visibility.shown(f"quest:{lv.key}"):
                continue
            _vis_mark(item(start, lv.title, f"{lv.xp}", ("level", i),
                           "done" if lv.key in g.done else "half" if i == on else "todo"), f"quest:{lv.key}")
        course = self._lessons()
        if course:
            les = item(self.tree, "Lessons", f"{sum(1 for c in course if lesson_done(self._rows(c))) * p.lesson} XP",
                       ("chapter", "lessons"))
            for n, c in enumerate(course, 1):
                rows = self._rows(c)
                asked = [r for r in rows.values() if r[2] > 0]
                state = "done" if lesson_done(rows) else "half" if any(r[1] for r in asked) else "todo"
                _vis_mark(item(les, f"{n} · {c.get('title') or c.get('tab') or c['id']}",
                               "—" if rows and not asked else f"{p.lesson}", ("lesson", c["id"]), state),
                          f"lesson:{c['id']}")
        read = sum(1 for _, pages in GUIDES for f, _ in pages if f in g.read)
        total = sum(len(pages) for _, pages in GUIDES)
        guides = item(self.tree, "Guides", f"{read * p.guide} / {total * p.guide} XP", ("chapter", "guides"))
        for i, (shelf, pages) in enumerate(GUIDES):
            n = sum(1 for f, _ in pages if f in g.read)
            sh = item(guides, shelf, f"{n}/{len(pages)}", ("shelf", i), "done" if n == len(pages) else "half" if n else "todo")
            for f, name in pages:
                if not visibility.shown(f"guide:{f}"):
                    continue
                _vis_mark(item(sh, name, f"{p.guide}", ("guide", f), "done" if f in g.read else "todo"), f"guide:{f}")
        self.tree.expandAll()
        pick = None
        it = QtWidgets.QTreeWidgetItemIterator(self.tree)
        while it.value():
            if tuple(it.value().data(0, QtCore.Qt.ItemDataRole.UserRole) or ()) == self.sel:
                pick = it.value()
            it += 1
        self.tree.setCurrentItem(pick or start)
        self.tree.blockSignals(False)
        self._detail()

    def _lessons(self) -> list[dict]:
        """The course's lessons that have tabs, in course order."""
        try:
            return [c for c in self.main._course() if c.get("on")]
        except Exception:
            return []

    def _rows(self, c: dict) -> dict:
        """What a lesson page last said: {lesson id: [title, answered, questions]}."""
        rows = self.got.lessons.get(c["file"], {})
        return {k: r for k, r in rows.items() if isinstance(r, list) and len(r) == 3} if isinstance(rows, dict) else {}

    def _picked(self, cur, _prev) -> None:
        if cur is not None:
            self.sel = tuple(cur.data(0, QtCore.Qt.ItemDataRole.UserRole))
            self._detail()

    def _kind(self, text: str, color: str) -> None:
        self.d_kind.setText(text)
        self.d_kind.setStyleSheet(f"color: {color}; letter-spacing: 1px;")

    def _gain(self, pix: QtGui.QPixmap | None, faded: bool, html: str) -> None:
        if pix is None:
            self.d_pic.hide()
        else:
            if faded:
                img = QtGui.QPixmap(pix.size())
                img.setDevicePixelRatio(pix.devicePixelRatio())
                img.fill(QtCore.Qt.GlobalColor.transparent)
                p = QtGui.QPainter(img)
                p.setOpacity(0.32)
                p.drawPixmap(0, 0, pix)
                p.end()
                pix = img
            self.d_pic.setPixmap(pix)
            self.d_pic.show()
        self.d_gain.setText(html)

    def _detail(self) -> None:
        q, g, kind, key = self.main.quest, self.got, self.sel[0], self.sel[1]
        amber = "#b97a0c" if self.mode == style.LIGHT else AMBER
        tick, ring = f"<span style='color:{GREEN}'>✓</span>", f"<span style='color:{self.t['subtle']}'>○</span>"
        self.d_go.show()
        if kind == "level":
            lv, i = q.levels[key], key
            done, on = lv.key in g.done, q.state == "on" and q.level == i
            n = len(lv.objectives)
            k = n if done and not on else (lv.steps[q.step].obj if on and q.step < len(lv.steps) else n if on else 0)
            self._kind(f"GETTING STARTED · QUEST {i + 1}", amber)
            self.d_title.setText(lv.title)
            objs = "<br>".join(f"{tick if j < k else ring}&nbsp; {o}" for j, o in enumerate(lv.objectives))
            self.d_body.setText(f"{lv.blurb}<p style='line-height:140%'>{objs}</p>")
            last = i == len(q.levels) - 1        # the series' badge, kept for its end
            badge = won_by(self.all, "logo", "quests") if last else None
            self._gain(logo_pixmap(badge.key, 40) if badge else None, not done,
                       f"<b style='color:{amber}'>+{lv.xp} XP</b>{' ✓' if done else ''}"
                       + (f"<br>Badge, for all {len(q.levels)} quests: {badge.name}" if badge else ""))
            self.d_go.setText("Continue" if on else "Play again" if done else "Start")
        elif kind == "lesson":
            c = next((c for c in self._lessons() if c["id"] == key), {"id": key, "file": "", "title": key})
            rows = self._rows(c)
            asked = [r for r in rows.values() if r[2] > 0]
            done = lesson_done(rows)
            self._kind("MAIN QUEST · LESSON", amber)
            self.d_title.setText(c.get("title") or c.get("tab") or key)
            desc = c.get("desc", "")
            if not rows:
                note = "Not opened yet. Its checkpoint questions are counted once you open it."
            elif not asked:
                note = "No checkpoint questions yet, so it gives no points for now."
            else:
                note = "<br>".join(f"{tick if r[1] >= r[2] else ring}&nbsp; {r[0]}: {min(r[1], r[2])} of {r[2]} answered"
                                   for r in asked)
            self.d_body.setText(f"{desc}<p style='line-height:140%'>{note}</p>")
            self._gain(None, False, f"<b style='color:{amber}'>+{points().lesson} XP</b>{' ✓' if done else ''}<br>"
                                    + ("Once it has checkpoint questions" if rows and not asked
                                       else "When every checkpoint question is answered"))
            self.d_go.setText("Open lesson")
        elif kind == "guide":
            shelf_i = next(i for i, (_, pages) in enumerate(GUIDES) if any(f == key for f, _ in pages))
            shelf, pages = GUIDES[shelf_i]
            name = next(n for f, n in pages if f == key)
            n, read = sum(1 for f, _ in pages if f in g.read), key in g.read
            self._kind("SIDE READING · GUIDE", PURPLE if self.mode == style.LIGHT else "#b69cff")
            self.d_title.setText(name)
            self.d_body.setText(f"From the {shelf} guides ({n} of {len(pages)} done).<br><br>"
                                "<b>Counts as done</b> once every question of the quiz at its end is right.")
            owl = won_by(self.all, "logo", "guides")
            every = self._prize("logo", "guides", "Every guide")
            self._gain(logo_pixmap(owl.key, 40) if owl else None, not g.every_guide, "<br>".join(x for x in (
                f"<b style='color:{amber}'>+{points().guide} XP</b>{' ✓' if read else ''}",
                self._prize("title", f"shelf:{shelf}", f"All {len(pages)} {shelf} guides"),
                every and f"<span style='color:{self.t['subtle']}'>{every}</span>") if x))
            self.d_go.setText("Read again" if read else "Open guide")
        elif kind == "shelf":
            shelf, pages = GUIDES[key]
            self._kind("GUIDES", PURPLE if self.mode == style.LIGHT else "#b69cff")
            self.d_title.setText(shelf)
            self.d_body.setText("<br>".join(f"{tick if f in g.read else ring}&nbsp; {n}" for f, n in pages))
            every = self._prize("title", f"shelf:{shelf}", "Every one")
            self._gain(None, False, f"<b style='color:{amber}'>{len(pages) * points().guide} XP</b> in all"
                                    + (f"<br>{every}" if every else ""))
            self.d_go.hide()
        elif key == "lessons":
            self._kind("MAIN QUESTS", amber)
            self.d_title.setText("Lessons")
            self.d_body.setText("Your course’s lessons, in order. A lesson counts once every checkpoint question "
                                "in it is answered; one with no questions yet gives no points for now.")
            self._gain(None, False, f"<b style='color:{amber}'>+{points().lesson} XP</b> a lesson")
            self.d_go.hide()
        elif key == "start":
            self._kind("GETTING STARTED", amber)
            self.d_title.setText("Getting started quests")
            self.d_body.setText("Three quests on one RC circuit: build it and record it, sweep it for an I–V plot "
                                "with a fit, then find R and C with their errors and a test.")
            self._gain(None, False, f"<b style='color:{amber}'>{sum(points().quests.values())} XP</b> in all<br>"
                                    "Each quest: a badge for the logo")
            self.d_go.hide()
        else:
            self._kind("SIDE READING", PURPLE if self.mode == style.LIGHT else "#b69cff")
            self.d_title.setText("Guides")
            self.d_body.setText("Tutorials and background, read beside your work. A guide counts once every "
                                "question of the quiz at its end is right.")
            owl, every = won_by(self.all, "logo", "guides"), self._prize("logo", "guides", "Every guide")
            self._gain(logo_pixmap(owl.key, 40) if owl else None, not g.every_guide,
                       f"<b style='color:{amber}'>+{points().guide} XP</b> a guide" + (f"<br>{every}" if every else ""))
            self.d_go.hide()

    def _prize(self, kind: str, won: str, what: str) -> str:
        """`what`, and the reward it wins ("" if none of that kind is won so)."""
        r = won_by(self.all, kind, won)
        return "" if r is None else f"{what}: the title “{r.name}”" if kind == "title" else f"{what}: the {r.name} badge"

    def _go(self) -> None:
        kind, key = self.sel
        if kind == "level":
            self.hide()
            self.main.guide_page.press(key)
        elif kind == "guide":
            self.hide()
            self.main.open_guide(key)
        elif kind == "lesson":
            self.hide()
            self.main.tabs.show_tab(key)

    # -- the Rewards tab --------------------------------------------------------------------
    def _rewards_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        prev = QtWidgets.QFrame(objectName="qbPreview")
        prev.setFixedWidth(240)
        p = QtWidgets.QVBoxLayout(prev)
        p.setContentsMargins(18, 22, 18, 18)
        p.setSpacing(4)
        self.big = _Card(self.name, 92)
        p.addWidget(self.big, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        p.addSpacing(8)
        p.addWidget(_label(self.name or "Guest", "qbInk", scale=1.2, bold=True), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.p_title = _label("", "qbDim", italic=True)
        self.p_rank = _label("", "qbDim", rich=True)
        p.addWidget(self.p_title, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        p.addWidget(self.p_rank, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        p.addSpacing(14)
        bar = QtWidgets.QFrame(objectName="qbMiniBar")
        b = QtWidgets.QHBoxLayout(bar)
        b.setContentsMargins(10, 6, 10, 6)
        b.setSpacing(10)
        self.mini = _Card(self.name, 32)
        self.mini_logo = QtWidgets.QLabel()
        b.addWidget(self.mini)
        b.addWidget(self.mini_logo)
        p.addWidget(bar, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        p.addWidget(_label("your toolbar", "qbDim", scale=0.85), 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        p.addSpacing(14)
        self.fact = _label("", "qbBody", rich=True, wrap=True, scale=0.95)
        p.addWidget(self.fact)
        p.addStretch(1)
        h.addWidget(prev)

        right = QtWidgets.QWidget()
        r = QtWidgets.QVBoxLayout(right)
        r.setContentsMargins(20, 16, 20, 12)
        r.setSpacing(12)
        self.track = RankTrack()
        r.addWidget(self.track)
        cats = QtWidgets.QHBoxLayout()
        cats.setSpacing(6)
        self.cat_group = QtWidgets.QButtonGroup(self)
        for i, (k, text) in enumerate((("logo", "Logos"), ("frame", "Card frames"), ("title", "Titles"), ("theme", "Themes"))):
            btn = QtWidgets.QPushButton(text, objectName="qbCat")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            btn.setProperty("kind", k)
            self.cat_group.addButton(btn, i)
            cats.addWidget(btn)
        cats.addStretch(1)
        self.cat_group.idClicked.connect(lambda _i: self._fill_tiles())
        r.addLayout(cats)
        scroll = QtWidgets.QScrollArea(objectName="qbScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.grid_host = QtWidgets.QWidget(objectName="qbGrid")
        self.grid = QtWidgets.QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        scroll.setWidget(self.grid_host)
        r.addWidget(scroll, 1)
        r.addWidget(_label("Logos come from quests and guides, frames from rank, so points from any mix of quests count. "
                           "A theme takes every quest and more. "
                           "Nothing here locks a tool a lab needs.", "qbDim", wrap=True, scale=0.9))
        h.addWidget(right, 1)
        return w

    def wearing(self, r: Reward) -> bool:
        if r.kind == "frame":
            return self.look.get("frame", "") == r.key
        w = worn(self.settings, r.kind)
        return w == r.key or (r.kind == "logo" and not w and r.key == "classic")

    def _fill_tiles(self) -> None:
        kind = self.cat_group.checkedButton().property("kind")
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        for n, r in enumerate(x for x in self.all if x.kind == kind):
            tile = _Tile(self, r)
            tile.clicked.connect(lambda _=False, r=r: self._tile(r))
            self.grid.addWidget(tile, n // 4, n % 4)
        self.grid.setRowStretch(self.grid.rowCount(), 1)
        self.grid.setColumnStretch(4, 1)

    def _tile(self, r: Reward) -> None:
        owned = r.has(self.got)
        self.fact.setText(f"<b>{r.name}.</b> {r.fact}" + ("" if owned else f"<br><br>🔒 {r.how}."
                          + "".join(f"<br>{'✓' if self.got.meets(w) else '○'} {won_short(w)[:1].upper() + won_short(w)[1:]}: {self.got.count(w)}"
                                    for w in r.won.split("+") if "+" in r.won and self.got.count(w))))
        if not owned:
            return
        if r.kind == "frame":
            if self.name:
                self.look = {**look_of(self.name), "frame": r.key}
                set_look(self.name, self.look)
        else:
            self.settings.setValue(f"wear_{r.kind}", r.key)
        if r.kind == "logo":
            self.main.wear_logo(r.key)
        elif r.kind == "theme":
            self.main.wear_theme(r.key)
        self.main.user_badge.update()
        self._who()
        for t in self.grid_host.findChildren(_Tile):
            t.update()

    def _tab_changed(self, i: int) -> None:
        if i == 1:                                   # Rewards: mark what is new as seen (the tiles still say NEW this time)
            seen = _seen(self.settings)
            self.fresh = {_rid(r) for r in self.all if r.how and r.has(self.got)} - seen
            self.settings.setValue("rewards_seen", "|".join(sorted(seen | self.fresh)))
            self._fill_tiles()

    # -- refresh and theme ------------------------------------------------------------------
    def _who(self) -> None:
        g = self.got
        title = title_shown(worn(self.settings, "title"))
        amber = "#b97a0c" if self.mode == style.LIGHT else AMBER
        self.card.set_look(self.look)
        self.big.set_look(self.look)
        self.mini.set_look(self.look)
        self.title_lab.setText(f"“{title}”" if title else "")
        self.p_title.setText(f"“{title}”" if title else "")
        rank = f"<span style='color:{AMBER}'>◆</span> <b>{rank_name(g.rank)}</b>"
        self.rank_lab.setText(rank)
        self.p_rank.setText(rank)
        self.xp_lab.setText(f"<b style='color:{amber}'>{g.xp} XP</b>")
        self.next_lab.setText(to_next(g.xp))
        self.bar.setValue(round(fraction(g.xp) * 1000))
        self.mini_logo.setPixmap(logo_pixmap(worn(self.settings, "logo") or "classic", 32))
        self.track.show_xp(g.xp, self.t)

    def refresh(self) -> None:
        self.all = rewards()
        self.got = Got(self.settings)
        if self.name:
            self.look = look_of(self.name)
        self._who()
        self._fill_tree()
        if self.tabs.currentIndex() == 1:
            self._fill_tiles()

    def _moved(self) -> None:
        if self.isVisible():
            self.refresh()

    def open_at(self, tab: int = 0) -> None:
        self.refresh()
        self.tabs.setCurrentIndex(tab)
        if tab == 1:
            self._tab_changed(1)
        self.show()
        self.raise_()
        self.activateWindow()

    def apply_theme(self, mode: str) -> None:
        self.mode, t = mode, style.tokens(mode)
        self.t = t
        self.setStyleSheet(f"""
QDialog {{ background: {t['ground']}; }}
#qbHead {{ background: {t['panel']}; border-bottom: 1px solid {t['line']}; }}
QLabel#qbName, QLabel#qbInk {{ color: {t['ink']}; }}
QLabel#qbDim {{ color: {t['subtle']}; }}
QLabel#qbBody {{ color: {t['muted']}; }}
QProgressBar#qbBar {{ background: {t['line']}; border: 0; border-radius: 4px; }}
QProgressBar#qbBar::chunk {{ background: {AMBER}; border-radius: 4px; }}
QTreeWidget#qbTree {{ background: {t['ground']}; border: 0; padding: 8px 4px; color: {t['ink']}; }}
QTreeWidget#qbTree::item {{ padding: 4px 2px; }}
QTreeWidget#qbTree::item:selected {{ background: {t['selection']}; color: {t['ink']}; }}
#qbDetail, #qbPreview {{ background: {t['panel']}; }}
#qbDetail {{ border-left: 1px solid {t['line']}; }}
#qbPreview {{ border-right: 1px solid {t['line']}; }}
#qbGain {{ background: {'#fbf7ee' if mode == style.LIGHT else '#2e2818'}; border: 1px solid {'#f0e2c0' if mode == style.LIGHT else '#4a3f22'}; border-radius: 8px; }}
QPushButton#qbGo {{ background: {t['focus']}; color: #ffffff; border: 0; border-radius: 8px; padding: 7px 18px; font-weight: 600; }}
QPushButton#qbCat {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 6px; padding: 5px 12px; }}
QPushButton#qbCat:checked {{ background: {t['selection']}; border-color: {t['focus']}; }}
#qbMiniBar {{ background: {t['ground']}; border: 1px solid {t['line']}; border-radius: 8px; }}
#qbScroll, #qbGrid {{ background: transparent; }}
""")
        if hasattr(self, "track"):
            self._who()
            self._fill_tree()
