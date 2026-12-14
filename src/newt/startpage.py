"""The Guide tab (StartPage), and the drawer the guides open in.

Guide is the first tab: the getting started quests as cards with their progress, and every
guide under them, a row to each step, each guide with its thumbnail (guidethumbs, as on the HTML index). Newt opens on it until the first quest is finished; after that it opens
on Record, and the tab stays. A card starts its quest (or goes back to the one that is on);
a guide opens in the GuideDrawer, on the right of the window, so it's read beside the work.

The page is plain widgets and reads the quest only when something about it changes, so it
costs nothing while a recording runs.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6 import QtSvg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import visibility
from . import guidethumbs, style
from .membranepage import MembranePage
from .quest import AMBER
from .quizzes import hub
from .ranks import guides_read, rank_name, rank_of, to_next
from .users import is_admin

# The guides: tutorials and background, as pages (shared with the HTML front end)
GUIDE_PAGES = Path(__file__).with_name("web") / "static" / "guides"
INSTRUCTOR_GUIDE = GUIDE_PAGES.parent / "instructor-guide.html"    # Newt's own, listed for the instructor only
GUIDES = (                          # the same steps as guides/index.html and guide.js
    ("Build", (("electricity.html", "Electricity basics"), ("breadboard.html", "The Breadboard simulator"), ("circuits.html", "Circuits on the breadboard"),
               ("amplifiers.html", "A-M Systems 1600 and 1700"))),
    ("Record", (("experiment.html", "The experiment, end to end"), ("recording.html", "Recording"), ("sampling.html", "Choosing a sampling rate"),
                ("signal-size.html", "Signal size and the USB-6003"))),
    ("Analyze", (("filtering.html", "Low-pass and high-pass filters"), ("spikes.html", "Finding and sorting spikes"),
                 ("responses.html", "Responses to a stimulus"))),
    ("Measure", (("recipes.html", "DataPad recipes"), ("windows.html", "Where to measure"),
                 ("plots.html", "Plots and figures"))),
    ("Test", (("sample-size.html", "How many is enough?"), ("stats-groups.html", "Comparing groups"),
              ("stats-relationships.html", "Trends and relationships"), ("stats-tests.html", "Parametric or non-parametric?"))),
)


def _unlisted() -> tuple:
    """Any guide page GUIDES leaves out, under its <title>, so the tab always has every guide."""
    listed = {f for _, pages in GUIDES for f, _ in pages} | {"index.html"}
    out = []
    for path in sorted(GUIDE_PAGES.glob("*.html")):
        if path.name not in listed:
            text = path.read_text(encoding="utf-8", errors="replace")
            a, b = text.find("<title>"), text.find("</title>")
            out.append((path.name, text[a + 7:b].strip() if 0 <= a < b else path.stem))
    return tuple(out)


if _extra := _unlisted():
    GUIDES += (("More guides", _extra),)


def _label(text: str, name: str, wrap: bool = False, size: float = 1.0, bold: bool = False) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text)
    lab.setObjectName(name)
    lab.setWordWrap(wrap)
    f = lab.font()
    f.setPointSizeF(f.pointSizeF() * size)
    f.setBold(bold)
    lab.setFont(f)
    return lab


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


class _Thumb(QtWidgets.QWidget):
    """A guide's drawing, on the guides' page color, in the theme's colors. Drawn once a theme, then kept."""
    SIZE = QtCore.QSize(112, 63)

    def __init__(self, file: str):
        super().__init__()
        self.file = file
        self.dark = False
        self._kept: QtGui.QPixmap | None = None
        self.setFixedSize(self.SIZE)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_dark(self, dark: bool) -> None:
        if dark != self.dark:
            self.dark, self._kept = dark, None
            self.update()

    def paintEvent(self, e) -> None:
        ratio = self.devicePixelRatioF()
        if self._kept is None or self._kept.devicePixelRatio() != ratio:
            pm = QtGui.QPixmap(self.SIZE * ratio)
            pm.setDevicePixelRatio(ratio)
            pm.fill(QtCore.Qt.GlobalColor.transparent)
            p = QtGui.QPainter(pm)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            box = QtCore.QRectF(0, 0, self.SIZE.width(), self.SIZE.height())
            ground = QtGui.QPainterPath()
            ground.addRoundedRect(box, 5, 5)
            p.fillPath(ground, QtGui.QColor(guidethumbs.palette(self.dark)["bg"]))
            QtSvg.QSvgRenderer(QtCore.QByteArray(guidethumbs.svg(self.file, self.dark))).render(p, box)
            p.end()
            self._kept = pm
        QtGui.QPainter(self).drawPixmap(0, 0, self._kept)


class _GuideCard(QtWidgets.QPushButton):
    """One guide: its thumbnail and its name. A button, so it takes the keyboard too."""

    def __init__(self, file: str, name: str):
        super().__init__()
        self.file = file
        self.setObjectName("guideCard")
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Opens beside your work, on the right of the window")
        self.setAccessibleName(name)
        self.thumb = _Thumb(file)
        title = _label(name, "guideTitle", wrap=True, bold=True)
        title.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(8, 8, 10, 8)
        h.setSpacing(10)
        h.addWidget(self.thumb)
        h.addWidget(title, 1)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(260, _Thumb.SIZE.height() + 16)

    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(200, _Thumb.SIZE.height() + 16)


class StartPage(QtWidgets.QWidget):
    PER_ROW = 4                                     # quest cards to a row

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.quest = None
        self.cards: list[_LevelCard] = []
        self.setObjectName("startPage")
        scroll = QtWidgets.QScrollArea()                # the quests and every guide outgrow a short window
        scroll.setObjectName("startScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QtWidgets.QWidget()
        inner.setObjectName("startInner")
        scroll.setWidget(inner)
        scroll.viewport().setAutoFillBackground(False)
        page = QtWidgets.QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.addWidget(scroll)
        outer = QtWidgets.QHBoxLayout(inner)
        outer.setContentsMargins(24, 22, 24, 24)
        column = QtWidgets.QWidget()
        column.setMaximumWidth(1040)
        outer.addStretch(1)
        outer.addWidget(column, 20)
        outer.addStretch(1)
        v = QtWidgets.QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        # experience: the rank and the points, on one line; the ranks and rewards are in Quests & Rewards
        box = QtWidgets.QFrame()
        box.setObjectName("startXp")
        b = QtWidgets.QVBoxLayout(box)
        b.setContentsMargins(16, 10, 10, 10)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        self.rank, self.pts, self.to_next = _label("", "startRank", size=1.25), _label("", "startBlurb"), _label("", "startBlurb")
        self.rank.setTextFormat(QtCore.Qt.TextFormat.RichText)
        head.addWidget(self.rank)
        head.addWidget(self.pts)
        head.addStretch(1)
        head.addWidget(self.to_next)
        book = QtWidgets.QPushButton("Quests && Rewards…")
        book.setObjectName("startBook")
        book.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        book.setToolTip("Every quest, what each one gives, and the logos, frames and titles to win")
        book.clicked.connect(lambda: self.main.open_quests())
        head.addSpacing(8)
        head.addWidget(book)
        b.addLayout(head)
        v.addWidget(box)
        v.addSpacing(8)
        v.addWidget(_label("Getting started quests", "startDim"))
        self.levels = QtWidgets.QGridLayout()          # four to a row: eight quests on two
        self.levels.setSpacing(12)
        v.addLayout(self.levels)
        v.addSpacing(16)
        v.addWidget(_label("Guides", "startDim"))
        guides = QtWidgets.QGridLayout()                # a row to each step: its name, then its guides, three across
        guides.setHorizontalSpacing(12)
        guides.setVerticalSpacing(10)
        guides.setColumnMinimumWidth(0, 84)
        self.guide_cards: list[_GuideCard] = []
        row = 0
        for n, (group, pages) in enumerate(GUIDES):
            head = QtWidgets.QVBoxLayout()
            head.setContentsMargins(0, 8, 0, 0)
            head.setSpacing(2)
            if group != "More guides":
                head.addWidget(_label(f"Step {n + 1}", "startDim"))
            head.addWidget(_label(group, "startGroup", bold=True))
            head.addStretch(1)
            guides.addLayout(head, row, 0)
            for i, (file, name) in enumerate(pages):
                card = _GuideCard(file, name)
                card.clicked.connect(lambda _=False, file=file: self.main.open_guide(file))
                guides.addWidget(card, row + i // 3, 1 + i % 3)
                self.guide_cards.append(card)
            row += max(1, -(-len(pages) // 3))
        self.instructor_card = None
        if is_admin(main.settings):                     # the instructor's own guide: not on the guides' public site
            head = QtWidgets.QVBoxLayout()
            head.setContentsMargins(0, 8, 0, 0)
            head.addWidget(_label("Instructors", "startGroup", bold=True))
            head.addStretch(1)
            guides.addLayout(head, row, 0)
            self.instructor_card = _GuideCard(INSTRUCTOR_GUIDE.name, "Instructor guide")
            self.instructor_card.setToolTip("Only the instructor sees this guide")
            self.instructor_card.clicked.connect(lambda: self.main.open_guide(INSTRUCTOR_GUIDE.name))
            guides.addWidget(self.instructor_card, row, 1)
            row += 1
        for c in (1, 2, 3):
            guides.setColumnStretch(c, 1)
        v.addLayout(guides)
        v.addStretch(1)
        self.apply_theme(style.LIGHT)

    def set_quest(self, quest) -> None:
        """The quests' cards (the quest is made after the tabs, so it arrives here)."""
        self.quest = quest
        for i, lv in enumerate(quest.levels):
            card = _LevelCard(i + 1, lv.title, lv.blurb)
            card.button.clicked.connect(lambda _=False, i=i: self.press(i))
            self.levels.addWidget(card, i // self.PER_ROW, i % self.PER_ROW)
            self.levels.setColumnStretch(i % self.PER_ROW, 1)
            self.cards.append(card)
        quest.moved.connect(self.refresh)
        self.refresh()

    def apply_visibility(self) -> None:
        """What students see (visibility.py): guides and quests the instructor has hidden."""
        for card in self.guide_cards:
            card.setVisible(visibility.shown(f"guide:{card.file}"))
            visibility.outline(card, f"guide:{card.file}")
        if self.instructor_card is not None:
            self.instructor_card.setVisible(not visibility.preview)     # Preview as a student hides it too
        self.refresh()

    def press(self, level: int) -> None:
        """A quest's button (here or in Quests & Rewards): start it, or go back to it if it is on."""
        q = self.quest
        if not visibility.shown(f"quest:{q.levels[level].key}") and not (q.state == "on" and q.level == level):
            return                                      # hidden by the instructor (visibility.py)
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
        self.rank.setText(f"<span style='color:{AMBER}'>◆</span> <b>{rank_name(k)}</b>")
        self.pts.setText(f"{xp} XP")
        self.to_next.setText(to_next(xp))
        on = q.level if q.state == "on" else None
        nxt = on if on is not None else next((i for i, lv in enumerate(q.levels) if lv.key not in done), None)
        for i, (card, lv) in enumerate(zip(self.cards, q.levels)):
            card.setVisible(visibility.shown(f"quest:{lv.key}"))
            visibility.outline(card, f"quest:{lv.key}")
            n = len(lv.objectives)
            if i == on:
                k = lv.steps[q.step].obj if q.step < len(lv.steps) else n
                card.show_progress(k, n, f"Objective {min(k + 1, n)} of {n}", "Continue", i == nxt,
                                   f"✓ {lv.xp} XP" if lv.key in done else f"+{lv.xp} XP")
            elif lv.key in done:
                card.show_progress(n, n, "Done", "Play again", i == nxt, f"✓ {lv.xp} XP")
            else:
                card.show_progress(0, n, "Not started", "Start", i == nxt, f"+{lv.xp} XP")

    def apply_theme(self, mode: str) -> None:
        t = style.tokens(mode)
        self._mode = mode
        for card in self.guide_cards + [c for c in (self.instructor_card,) if c is not None]:
            card.thumb.set_dark(mode == style.DARK)
        self.setStyleSheet(f"""
QScrollArea#startScroll, QWidget#startInner {{ background: transparent; }}
#startCard, #startXp {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px; }}
QLabel#startRank {{ color: {t['ink']}; }}
QLabel#startPoints {{ color: {AMBER if mode == style.DARK else '#b97a0c'}; }}
#startCard[now="true"] {{ border: 2px solid {t['focus']}; }}
QLabel#startDim {{ color: {t['subtle']}; }}
QLabel#startBlurb {{ color: {t['muted']}; }}
QProgressBar#startBar {{ background: {t['line']}; border: none; border-radius: 2px; }}
QProgressBar#startBar::chunk {{ background: {t['focus']}; border-radius: 2px; }}
QPushButton#guideCard {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px; padding: 0; }}
QPushButton#guideCard:hover, QPushButton#guideCard:focus {{ border-color: {t['focus']}; }}
QLabel#guideTitle {{ color: {t['link']}; }}
QPushButton#startBook {{ background: {t['button']}; border: 0; border-radius: 7px; padding: 5px 12px; color: {t['ink']}; }}
QPushButton#startBook:hover {{ background: {t['button_hover']}; }}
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
        self.read_note = _label("", "guideRead")
        self.read_note.setTextFormat(QtCore.Qt.TextFormat.RichText)
        head.addSpacing(8)
        # Read the quiz, suggest a change to it (anyone), or change it (the instructor): quiz.js
        self.quizzes = hub(main)
        self.quizzes.waiting.connect(self._waiting)
        self.modes = {}
        group = QtWidgets.QButtonGroup(self)
        for m, text, tip in (("read", "Read", "Answer the quiz at the end of the guide"),
                             ("suggest", "Suggest", "Suggest a change to a question, or a new one: it goes to the instructor"),
                             ("edit", "Edit", "Change this guide's quiz, and take or turn down suggestions")):
            b = QtWidgets.QPushButton(text)
            b.setObjectName("guideMode")
            b.setProperty("pos", m)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, m=m: self.set_mode(m))
            group.addButton(b)
            head.addWidget(b)
            self.modes[m] = b
        head.setSpacing(0)
        self.modes["read"].setChecked(True)
        self.modes["edit"].hide()
        head.addSpacing(8)
        head.addWidget(self.read_note)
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
        self._shown = ""                        # the guide on show (links are followed inside the page)
        self._files = {f for _, pages in GUIDES for f, _ in pages}
        self._watch = QtCore.QTimer(self)       # is the guide's quiz all right? asked now and then, only while open
        self._watch.setInterval(1500)
        self._watch.timeout.connect(self._ask_end)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._watch.start()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self._watch.stop()

    _END_JS = ("(function(){var q=window.GuideQuiz;"
               "return (q&&q.done?'1:':'0:')+location.pathname.split('/').pop();})()")

    def _ask_end(self) -> None:
        view = getattr(self.page, "view", None)
        if view is not None and getattr(self.main, "quest", None) is not None:
            view.page().runJavaScript(self._END_JS, self._at_end)

    def set_mode(self, mode: str) -> None:
        """Read, Suggest or Edit (the instructor's) the quiz of the guide on show."""
        if mode == "edit" and not is_admin(self.main.settings):
            mode = "read"
        self.quizzes.mode = mode
        self.modes[mode].setChecked(True)
        view = getattr(self.page, "view", None)
        if view is not None:
            view.page().runJavaScript(f"window.GuideQuiz && GuideQuiz.setMode('{mode}')")

    def _waiting(self, name: str, n: int) -> None:
        if f"{name}.html" == self._shown:
            self.modes["edit"].setText(f"Edit · {n}" if n else "Edit")

    def _at_end(self, answer) -> None:
        end, _, file = str(answer or "").partition(":")
        quiz = file in self._files
        for b in self.modes.values():
            b.setVisible(quiz)
        admin = is_admin(self.main.settings)
        self.modes["edit"].setVisible(quiz and admin)
        last = "1" if not admin else ""           # Suggest ends the control when Edit isn't there
        if self.modes["suggest"].property("last") != last:
            self.modes["suggest"].setProperty("last", last)
            self.modes["suggest"].style().polish(self.modes["suggest"])
        if not admin and self.quizzes.mode == "edit":
            self.set_mode("read")
        if not quiz:
            self.read_note.setText("")
            return
        amber = AMBER if self._mode == style.DARK else "#b97a0c"
        if file != self._shown:                 # a new guide on show: say whether it is already read
            self._shown = file
            self.modes["edit"].setText("Edit")
            self.read_note.setText("✓ Quiz passed" if file in guides_read(self.main.settings) else "")
        if end == "1":
            got, rank = self.main.quest.read_guide(file)
            if got:
                self.read_note.setText(f"✓ Quiz passed · <b style='color:{amber}'>+{got} XP</b>"
                                       + (f" · New rank: <b>{rank}</b>" if rank else ""))

    def open(self, file: str) -> None:
        """A guide; "circuits.html#tau" opens it at that section."""
        file, _, part = file.partition("#")
        if file == INSTRUCTOR_GUIDE.name:
            if not is_admin(self.main.settings):
                return
            path = INSTRUCTOR_GUIDE
        else:
            path = GUIDE_PAGES / file
        if self.page is None:
            self.page = MembranePage(self.main, page=path, what="Newt guides")
            self.page.apply_theme(self._mode)
            self._body.addWidget(self.page, 1)
            if part:
                self.page.show_part(part)
        else:
            self.page.open_at(path, part)
        self.show()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        # Read · Suggest · Edit as one segmented control; Suggest is purple, as its marks on the page are
        purple = "#7a4fd0" if mode == style.LIGHT else "#b69cff"
        self.setStyleSheet(f"""
QPushButton#guideMode {{ background: {t['button']}; border: 0; border-radius: 0; padding: 3px 10px; color: {t['ink']}; }}
QPushButton#guideMode:hover {{ background: {t['button_hover']}; }}
QPushButton#guideMode[pos="read"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton#guideMode[pos="edit"], QPushButton#guideMode[last="1"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton#guideMode:checked {{ background: {t['focus']}; color: white; }}
QPushButton#guideMode[pos="suggest"]:checked {{ background: {purple}; }}
""")
        if self.page is not None:
            self.page.apply_theme(mode)
