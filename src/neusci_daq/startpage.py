"""The Start page, and the drawer the guides open in.

Start is the first tab: the getting started quests as cards with their progress, and the
guides under them. Newt opens on it until the first quest is finished; after that it opens
on Record, and the tab stays. A card starts its quest (or goes back to the one that is on);
a guide opens in the GuideDrawer, on the right of the window, so it's read beside the work.

The page is plain widgets and reads the quest only when something about it changes, so it
costs nothing while a recording runs.
"""
from __future__ import annotations

from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import style
from .membranepage import MembranePage
from .quest import AMBER, RANKS, rank_of

# The guides: tutorials and background, as pages (shared with the HTML front end)
GUIDE_PAGES = Path(__file__).with_name("web") / "static" / "guides"
GUIDES = (
    ("Using Newt", (("recording.html", "Recording"), ("recipes.html", "DataPad recipes"),
                    ("plots.html", "Plots and figures"))),
    ("Recording well", (("sampling.html", "Choosing a sampling rate"),
                        ("signal-size.html", "Signal size and the USB-6003"),
                        ("filtering.html", "Low-pass and high-pass filters"),
                        ("amplifiers.html", "A-M Systems 1600 and 1700"))),
    ("Statistics", (("stats-groups.html", "Comparing groups"),
                    ("stats-relationships.html", "Trends and relationships"),
                    ("stats-tests.html", "Parametric or non-parametric?"))),
)


def _label(text: str, name: str, wrap: bool = False, size: float = 1.0, bold: bool = False) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text)
    lab.setObjectName(name)
    lab.setWordWrap(wrap)
    f = lab.font()
    f.setPointSizeF(f.pointSizeF() * size)
    f.setBold(bold)
    lab.setFont(f)
    return lab


class _RankTrack(QtWidgets.QWidget):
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
        t, top, k = self.t, RANKS[-1][1], rank_of(self.xp)
        x0, x1, y = 9.0, self.width() - 9.0, 10.0
        q.setPen(QtCore.Qt.PenStyle.NoPen)
        q.setBrush(QtGui.QColor(t["line"]))
        q.drawRoundedRect(QtCore.QRectF(x0, y - 2, x1 - x0, 4), 2, 2)
        q.setBrush(QtGui.QColor(AMBER))
        q.drawRoundedRect(QtCore.QRectF(x0, y - 2, (x1 - x0) * min(1.0, self.xp / top), 4), 2, 2)
        name, small = QtGui.QFont(self.font()), QtGui.QFont(self.font())
        if small.pointSizeF() > 0:
            small.setPointSizeF(small.pointSizeF() * 0.88)
        for i, (rank, at) in enumerate(RANKS):
            x = x0 + (x1 - x0) * at / top
            q.setPen(QtGui.QPen(QtGui.QColor(AMBER if i <= k else t["line"]), 2))
            q.setBrush(QtGui.QColor(AMBER if i <= k else t["panel"]))
            q.drawEllipse(QtCore.QPointF(x, y), 7, 7)
            name.setBold(i <= k)
            for font, text, color, base in ((name, rank, t["ink"] if i <= k else t["subtle"], y + 25),
                                            (small, f"{at} XP", t["subtle"], y + 40)):
                w = QtGui.QFontMetricsF(font).horizontalAdvance(text)
                left = 0.0 if i == 0 else self.width() - w if i == len(RANKS) - 1 else x - w / 2
                q.setFont(font)
                q.setPen(QtGui.QColor(color))
                q.drawText(QtCore.QPointF(left, base), text)


class _LevelCard(QtWidgets.QFrame):
    """One quest: its name, what it is, how far along it is, and the button that starts it."""

    def __init__(self, number: int, title: str, blurb: str):
        super().__init__()
        self.setObjectName("startCard")
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        v.addWidget(_label(f"Level {number}", "startDim"))
        v.addWidget(_label(title, "startTitle", size=1.25, bold=True))
        text = _label(blurb.replace("<br>", " "), "startBlurb", wrap=True)
        text.setTextFormat(QtCore.Qt.TextFormat.RichText)          # V<sub>max</sub>
        text.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft)
        v.addWidget(text, 1)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setObjectName("startBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        v.addWidget(self.bar)
        self.state, self.points = _label("", "startDim"), _label("", "startPoints", bold=True)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.state, 1)
        row.addWidget(self.points)
        v.addLayout(row)
        self.button = QtWidgets.QPushButton()
        self.button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        v.addWidget(self.button)

    def show_progress(self, done: int, of: int, state: str, button: str, now: bool, points: str = "") -> None:
        self.bar.setRange(0, max(1, of))
        self.bar.setValue(done)
        self.state.setText(state)
        self.points.setText(points)
        self.button.setText(button)
        if self.property("now") != now:             # the quest to do next has the outline
            self.setProperty("now", now)
            self.style().unpolish(self)
            self.style().polish(self)


class StartPage(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.quest = None
        self.cards: list[_LevelCard] = []
        self.setObjectName("startPage")
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 24)
        column = QtWidgets.QWidget()
        column.setMaximumWidth(1040)
        outer.addStretch(1)
        outer.addWidget(column, 20)
        outer.addStretch(1)
        v = QtWidgets.QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        # experience: the rank, the points, and the ranks along a line
        box = QtWidgets.QFrame()
        box.setObjectName("startXp")
        b = QtWidgets.QVBoxLayout(box)
        b.setContentsMargins(16, 12, 16, 10)
        b.setSpacing(10)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        self.rank, self.pts, self.to_next = _label("", "startRank", size=1.25), _label("", "startBlurb"), _label("", "startBlurb")
        self.rank.setTextFormat(QtCore.Qt.TextFormat.RichText)
        head.addWidget(self.rank)
        head.addWidget(self.pts)
        head.addStretch(1)
        head.addWidget(self.to_next)
        b.addLayout(head)
        self.track = _RankTrack()
        b.addWidget(self.track)
        v.addWidget(box)
        v.addSpacing(8)
        v.addWidget(_label("Getting started quests", "startDim"))
        self.levels = QtWidgets.QHBoxLayout()
        self.levels.setSpacing(12)
        v.addLayout(self.levels)
        v.addSpacing(16)
        v.addWidget(_label("Guides", "startDim"))
        guides = QtWidgets.QHBoxLayout()
        guides.setSpacing(24)
        for group, pages in GUIDES:
            g = QtWidgets.QVBoxLayout()
            g.setSpacing(0)
            g.addWidget(_label(group, "startGroup", bold=True))
            g.addSpacing(4)
            for file, name in pages:
                b = QtWidgets.QPushButton(name)
                b.setObjectName("startLink")
                b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
                b.setToolTip("Opens beside your work, on the right of the window")
                b.clicked.connect(lambda _=False, file=file: self.main.open_guide(file))
                g.addWidget(b)
            g.addStretch(1)
            guides.addLayout(g, 1)
        v.addLayout(guides)
        v.addStretch(1)
        self.apply_theme(style.LIGHT)

    def set_quest(self, quest) -> None:
        """The quests' cards (the quest is made after the tabs, so it arrives here)."""
        self.quest = quest
        for i, lv in enumerate(quest.levels):
            card = _LevelCard(i + 1, lv.title, lv.blurb)
            card.button.clicked.connect(lambda _=False, i=i: self._pressed(i))
            self.levels.addWidget(card, 1)
            self.cards.append(card)
        quest.moved.connect(self.refresh)
        self.refresh()

    def _pressed(self, level: int) -> None:
        q = self.quest
        if q.state == "on" and q.level == level:        # Continue: back to the list, and the step's page
            q.unfold()
            page = q.steps[q.step].page if q.step < len(q.steps) else ""
            if page:
                self.main.tabs.show_tab(page)
        else:
            q.start(level)

    def refresh(self) -> None:
        q = self.quest
        if q is None:
            return
        done = q.done_levels()
        xp = q.xp(done)
        k = rank_of(xp)
        self.rank.setText(f"<span style='color:{AMBER}'>◆</span> <b>{RANKS[k][0]}</b>")
        self.pts.setText(f"{xp} XP")
        self.to_next.setText(f"{RANKS[k + 1][1] - xp} XP to {RANKS[k + 1][0]}" if k + 1 < len(RANKS) else "Top rank")
        self.track.show_xp(xp, style.tokens(self._mode))
        on = q.level if q.state == "on" else None
        nxt = on if on is not None else next((i for i in range(len(q.levels)) if i not in done), None)
        for i, (card, lv) in enumerate(zip(self.cards, q.levels)):
            n = len(lv.objectives)
            if i == on:
                k = lv.steps[q.step].obj if q.step < len(lv.steps) else n
                card.show_progress(k, n, f"Objective {min(k + 1, n)} of {n}", "Continue", i == nxt,
                                   f"✓ {lv.xp} XP" if i in done else f"+{lv.xp} XP")
            elif i in done:
                card.show_progress(n, n, "Done", "Play again", i == nxt, f"✓ {lv.xp} XP")
            else:
                card.show_progress(0, n, "Not started", "Start", i == nxt, f"+{lv.xp} XP")

    def apply_theme(self, mode: str) -> None:
        t = style.tokens(mode)
        self._mode = mode
        if hasattr(self, "track"):
            self.track.show_xp(self.track.xp, t)
        self.setStyleSheet(f"""
#startCard, #startXp {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px; }}
QLabel#startRank {{ color: {t['ink']}; }}
QLabel#startPoints {{ color: {AMBER if mode == style.DARK else '#b97a0c'}; }}
#startCard[now="true"] {{ border: 2px solid {t['focus']}; }}
QLabel#startDim {{ color: {t['subtle']}; }}
QLabel#startBlurb {{ color: {t['muted']}; }}
QProgressBar#startBar {{ background: {t['line']}; border: none; border-radius: 2px; }}
QProgressBar#startBar::chunk {{ background: {t['focus']}; border-radius: 2px; }}
QPushButton#startLink {{ text-align: left; background: transparent; border: none;
    border-bottom: 1px solid {t['line']}; border-radius: 0; padding: 7px 2px; color: {t['ink']}; }}
QPushButton#startLink:hover {{ color: {t['link']}; }}
""")


class GuideDrawer(QtWidgets.QWidget):
    """The guides, on the right of the window: one page, reused. Links between the guides
    are followed inside it. Chromium starts the first time a guide is opened, not before."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.page: MembranePage | None = None
        self._mode = style.LIGHT
        self.setMinimumWidth(360)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(10, 4, 6, 4)
        head.addWidget(_label("Guides", "guideHead", bold=True))
        head.addStretch(1)
        every = QtWidgets.QPushButton("All guides")
        every.setToolTip("The list of every guide")
        every.clicked.connect(lambda: self.open("index.html"))
        head.addWidget(every)
        close = QtWidgets.QToolButton()
        close.setText("×")
        close.setToolTip("Close the guide")
        close.clicked.connect(self.hide)
        head.addWidget(close)
        v.addLayout(head)
        self._body = v

    def open(self, file: str) -> None:
        path = GUIDE_PAGES / file
        if self.page is None:
            self.page = MembranePage(self.main, page=path, what="Newt guides")
            self.page.apply_theme(self._mode)
            self._body.addWidget(self.page, 1)
        elif self.page.page != path:
            self.page.page = path
            if self.page.view is not None:
                self.page._load()
        self.show()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        if self.page is not None:
            self.page.apply_theme(mode)
