"""The Instructor tab: every instructor-only tool in one place, shown only to the instructor.

A sidebar picks a section:
    Students   Usage, Suggestions        (usageview.py: one web page for both)
               Questions                 (questions.QuestionsSection: students' questions to answer)
    Course     What Students See         (visibilitypanel.py, in place)
               Installed copies          (copiesview.py: which copies follow that list)
               To publish                (publishqueue.QueueSection: saved changes, sent together)
               Edit Trace                (instructors.TraceWindow, in place)
    Setup      Users                     (users.ManageUsers in place, the class list: rosterview.py)
               This computer             (recording student use, quest testing)
    Guide      (no heading)              (web/static/instructor-guide.html, in place)

The dialogs are put in their sections as they are (made plain widgets); restyling them to the
Lessons' look can follow. The avatar menu keeps only the person's own things.
"""
from __future__ import annotations

from pathlib import Path

from pyqtgraph.Qt import QtCore, QtWidgets

from . import lightdark, usage
from .style import PURPLE

GUIDE = Path(__file__).with_name("web") / "static" / "instructor-guide.html"    # Newt's own, not on the guides' public site
SECTIONS = (("Students", (("usage", "Usage"), ("suggest", "Suggestions"), ("questions", "Questions"))),
            ("Course", (("vis", "What Students See"), ("copies", "Installed copies"), ("queue", "To publish"), ("trace", "Edit Trace"))),
            ("Setup", (("users", "Users"), ("computer", "This computer"))),
            ("", (("guide", "Guide"),)))
TA_SECTIONS = {"questions"}     # what a TA sees here (roster.py): answering students' questions
DEV_SECTIONS = {"vis", "queue"}  # what anyone sees on the development branch (visibility.dev_checkout)


def sections(settings) -> set[str]:
    """The sections for the person signed in (none: no Instructor tab)."""
    from . import roster, visibility
    role = roster.role_of(settings)
    if role == "instructor":
        return {k for _, items in SECTIONS for k, _ in items}
    return (TA_SECTIONS if role == "ta" else set()) | (DEV_SECTIONS if visibility.dev_checkout() else set())


_STYLE = f"""
#instrNav {{ background: #fafbfa; border-right: 1px solid #d6dcd8; }}
#instrNav QLabel#head {{ color: #5b6662; font-size: 11px; font-weight: 600; letter-spacing: 1px; padding: 12px 10px 2px 10px; }}
#instrNav QPushButton {{ text-align: left; border: 0; border-radius: 8px; padding: 7px 10px; color: #1c2220; background: transparent; }}
#instrNav QPushButton:hover {{ background: #f0f2f0; }}
#instrNav QPushButton:checked {{ background: #f1ebfd; color: {PURPLE}; font-weight: 600; }}
#instrNav QLabel#who {{ color: #5b6662; padding: 10px; border-top: 1px solid #d6dcd8; }}
#instrBody, #instrBody QWidget#section {{ background: #f3f4f1; }}
#instrBody QFrame#card {{ background: #ffffff; border: 1px solid #d6dcd8; border-radius: 12px; }}
#instrBody QLabel {{ color: #1c2220; background: transparent; }}
#instrBody QLabel#title {{ font-size: 19px; font-weight: 600; }}
#instrBody QLabel#h3 {{ font-size: 15px; font-weight: 600; }}
#instrBody QLabel#dim {{ color: #5b6662; }}
#instrBody QFrame#card QPushButton {{ background: #fff; color: #1c2220; border: 1px solid #d6dcd8; border-radius: 7px; padding: 5px 12px; }}
#instrBody QFrame#card QPushButton:disabled {{ color: #9aa29e; }}
#instrBody QFrame#card QComboBox {{ background: #fff; color: #1c2220; border: 1px solid #d6dcd8; border-radius: 7px; padding: 4px 8px; }}
#instrBody QFrame#card QCheckBox {{ color: #1c2220; }}
"""


def _label(text: str, name: str = "", wrap: bool = False) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def _card(title: str, sub: str = "") -> tuple[QtWidgets.QFrame, QtWidgets.QVBoxLayout]:
    card = QtWidgets.QFrame(objectName="card")
    v = QtWidgets.QVBoxLayout(card)
    v.setContentsMargins(18, 14, 18, 14)
    v.setSpacing(6)
    v.addWidget(_label(title, "h3"))
    if sub:
        v.addWidget(_label(sub, "dim", True))
    return card, v


def _row(v: QtWidgets.QVBoxLayout, title: str, sub: str, *widgets) -> None:
    """A setting's row: what it is on the left, its controls on the right."""
    line = QtWidgets.QFrame()
    line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
    line.setStyleSheet("background: #edf0ee; border: 0; max-height: 1px;")
    v.addWidget(line)
    h = QtWidgets.QHBoxLayout()
    txt = QtWidgets.QVBoxLayout()
    txt.setSpacing(1)
    t = _label(title)
    t.setStyleSheet("font-weight: 600;")
    txt.addWidget(t)
    txt.addWidget(_label(sub, "dim", True))
    h.addLayout(txt, 1)
    for w in widgets:
        h.addWidget(w)
    v.addLayout(h)


def _page(title: str, sub: str = "") -> tuple[QtWidgets.QScrollArea, QtWidgets.QVBoxLayout]:
    inner = QtWidgets.QWidget(objectName="section")
    v = QtWidgets.QVBoxLayout(inner)
    v.setContentsMargins(26, 22, 26, 22)
    v.setSpacing(14)
    h = QtWidgets.QHBoxLayout()
    h.addWidget(_label(title, "title"))
    if sub:
        h.addSpacing(10)
        h.addWidget(_label(sub, "dim"))
    h.addStretch(1)
    v.addLayout(h)
    scroll = QtWidgets.QScrollArea()
    scroll.setWidget(inner)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    return scroll, v


def _in_place(dialog: QtWidgets.QDialog) -> QtWidgets.QDialog:
    """A dialog as a plain widget, to sit in a section rather than pop up."""
    dialog.setWindowFlags(QtCore.Qt.WindowType.Widget)
    dialog.setSizeGripEnabled(False)
    return dialog


class InstructorPage(QtWidgets.QWidget):
    count = QtCore.pyqtSignal(int)        # suggestions waiting: the tab's and the sidebar's badges
    asked = QtCore.pyqtSignal(int)        # questions waiting for an answer, the same way

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setStyleSheet(_STYLE)
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        nav = QtWidgets.QWidget(objectName="instrNav")
        nav.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        nav.setFixedWidth(220)
        nv = QtWidgets.QVBoxLayout(nav)
        nv.setContentsMargins(10, 8, 10, 8)
        nv.setSpacing(2)
        self.buttons: dict[str, QtWidgets.QPushButton] = {}
        group = QtWidgets.QButtonGroup(self)
        from . import roster
        self.ta = roster.role_of(main.settings) == "ta"
        mine = sections(main.settings)
        for head, items in SECTIONS:
            items = [(k, t) for k, t in items if k in mine]
            if not items:
                continue
            if head:
                nv.addWidget(_label(head.upper(), "head"))
            else:
                nv.addSpacing(14)           # an entry on its own, apart from the group above
            for key, text in items:
                b = QtWidgets.QPushButton(text)
                b.setCheckable(True)
                b.clicked.connect(lambda _, k=key: self.show_section(k))
                group.addButton(b)
                nv.addWidget(b)
                self.buttons[key] = b
        nv.addStretch(1)
        self.who = _label("", "who", True)
        self.who.setTextFormat(QtCore.Qt.TextFormat.RichText)
        nv.addWidget(self.who)
        h.addWidget(nav)
        self.body = QtWidgets.QStackedWidget(objectName="instrBody")
        h.addWidget(self.body, 1)
        self.made: dict[str, QtWidgets.QWidget] = {}
        self.usage_view = None
        self.current = "usage"
        self._waiting = 0
        self._show_who()
        if "queue" in self.buttons:
            from . import publishqueue
            publishqueue.signals.changed.connect(self._queued)
            self._queued()
        lightdark.follow(self)

    def apply_theme(self, mode: str) -> None:
        """The two web pages follow the app's light/dark mode (the rest: lightdark.py)."""
        for page in (self.usage_view, self.made.get("guide")):
            if page is not None:
                page.apply_theme(mode)

    def _queued(self) -> None:
        from . import publishqueue
        n = len(publishqueue.items())
        self.buttons["queue"].setText(f"To publish   ({n})" if n else "To publish")

    # -- sections, made the first time each is shown ---------------------------------------------
    def show_section(self, key: str) -> None:
        if key not in self.buttons:
            key = next(iter(self.buttons))
        self.current = key
        self.buttons[key].setChecked(True)
        w = self.made.get("usage" if key == "suggest" else key)
        if w is None:
            w = self._make(key)
            self.made["usage" if key == "suggest" else key] = w
            self.body.addWidget(w)
        elif key == "vis":
            self.main._vis_panel.fill()
        elif key in ("trace", "questions", "copies"):
            w.refresh()
        elif key == "users":
            self.class_list.refresh()
        elif key == "computer":
            self._fill_quests()
            self._show_sending()
        if self.usage_view is not None and key in ("usage", "suggest"):
            self.usage_view.show_tab(key)
        self.body.setCurrentWidget(w)

    def _make(self, key: str) -> QtWidgets.QWidget:
        if key in ("usage", "suggest"):
            from .usageview import UsageView
            self.usage_view = UsageView(self.main, self)
            self.usage_view.apply_theme(self.main._app_mode())
            self.usage_view.count.connect(self._count)
            self.usage_view.show_tab(key)
            return self.usage_view
        if key == "questions":
            from .questions import QuestionsSection
            w = QuestionsSection(self.main, self)
            w.count.connect(self.set_asked)
            return w
        if key == "vis":
            from .visibilitypanel import VisibilityPanel
            if getattr(self.main, "_vis_panel", None) is None:
                self.main._vis_panel = VisibilityPanel(self.main)
            panel = _in_place(self.main._vis_panel)
            panel.fill()
            return panel
        if key == "copies":
            from .copiesview import CopiesSection
            return CopiesSection(self.main, _label)
        if key == "queue":
            from .publishqueue import QueueSection
            return QueueSection(self.main, self)
        if key == "trace":
            from .instructors import TraceWindow
            return _in_place(TraceWindow(self.main))
        if key == "users":
            return self._users()
        if key == "guide":
            from .lessonpage import LessonPage
            page = LessonPage(self.main, page=GUIDE, what="Instructor guide")
            page.apply_theme(self.main._app_mode())
            return page
        return self._computer()

    def prefetch(self) -> None:
        """Soon after Newt opens: the suggestions count for the badges (the Usage page loads with it)."""
        if self.ta:
            return self.show_section("questions")       # (its count comes with it)
        if "usage" not in self.buttons:                 # the development branch: only What Students See
            return self.show_section("vis")
        if "usage" not in self.made:
            w = self._make("usage")
            self.made["usage"] = w
            self.body.addWidget(w)
            self.body.setCurrentWidget(w)
            self.buttons["usage"].setChecked(True)

    def _count(self, n: int) -> None:
        self._waiting = n
        self.buttons["suggest"].setText(f"Suggestions   ({n})" if n else "Suggestions")
        self.count.emit(n)

    def set_asked(self, n: int) -> None:
        self.buttons["questions"].setText(f"Questions   ({n})" if n else "Questions")
        self.asked.emit(n)

    # -- Users -----------------------------------------------------------------------------------
    def _users(self) -> QtWidgets.QWidget:
        from .users import ManageUsers
        page, v = _page("Users", "people with a card on this computer")
        manage = _in_place(ManageUsers(self.main.settings, self))
        for b in manage.findChildren(QtWidgets.QPushButton):
            if b.text().replace("&", "") in ("Close", "Done", "OK"):
                b.hide()                    # nothing to close: it's a section
        card, cv = _card("People")
        cv.addWidget(manage)
        v.addWidget(card)
        from .rosterview import ClassList
        self.class_list = ClassList(self.main, _card, _label)
        v.addWidget(self.class_list)
        v.addStretch(1)
        self._show_who()
        return page

    def _show_who(self) -> None:
        user = getattr(self.main.settings, "user", "") or "guest"      # (none when tests hand in plain settings)
        self.who.setText(f'Signed in as <b style="color:#1c2220">{user}</b> · {"TA" if self.ta else "instructor" if "usage" in self.buttons else "development branch"}')

    # -- This computer ---------------------------------------------------------------------------
    def _computer(self) -> QtWidgets.QWidget:
        s = self.main.settings
        page, v = _page("This computer", "settings for this copy of Newt, whoever signs in")
        card, cv = _card("Usage")
        rec = QtWidgets.QCheckBox("Record")
        rec.setChecked(not usage.is_off(s))
        rec.setEnabled(bool(usage.endpoint(s)[0]))
        rec.toggled.connect(lambda on: s.setValue("usage_off", not on))
        _row(cv, "Record student use", "Send what students do in Newt (pages, answers, analysis steps) to the "
             "course's usage Sheet. Untick for demos. Your own sittings are never recorded.", rec)
        self.sending = _label("", "dim", True)
        _row(cv, "Usage Sheet", "Rows are sent every 5 minutes while a student uses Newt, and when it closes.",
             self.sending)
        v.addWidget(card)

        card, cv = _card("Quest testing", "Reach any step of a quest without walking it from the start.")
        self.cp_box = QtWidgets.QComboBox()
        self.cp_box.setMinimumWidth(320)
        cp_load = QtWidgets.QPushButton("Load")
        cp_load.clicked.connect(lambda: self.cp_box.currentData() and self.main.quest_tester.load(self.cp_box.currentData()))
        _row(cv, "Load a checkpoint", "How everything stood as an objective began, from your last walk through.",
             self.cp_box, cp_load)
        self.lv_box, self.obj_box = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.lv_box.currentIndexChanged.connect(self._fill_objectives)
        jump = QtWidgets.QPushButton("Jump")
        jump.clicked.connect(lambda: self.lv_box.currentIndex() >= 0 and self.obj_box.currentIndex() >= 0
                             and self.main.quest_tester.jump(self.obj_box.currentIndex(), self.lv_box.currentIndex()))
        _row(cv, "Jump to an objective", "The quest from there, as it begins, without the work before it.",
             self.lv_box, self.obj_box, jump)
        snap, load = QtWidgets.QPushButton("Save one…"), QtWidgets.QPushButton("Load one…")
        snap.clicked.connect(self.main.quest_tester.bug_snapshot)
        load.clicked.connect(self.main.quest_tester._load_bug)
        _row(cv, "Bug snapshots", "A picture, a note and how everything stood. Also Ctrl+Shift+B (⌘⇧B) anywhere.",
             snap, load)
        self.done_box = QtWidgets.QWidget()
        self.done_lay = QtWidgets.QHBoxLayout(self.done_box)
        self.done_lay.setContentsMargins(0, 0, 0, 0)
        _row(cv, "Quests done", "Mark quests finished or not, for this person.", self.done_box)
        cps, bugs = QtWidgets.QPushButton("Checkpoints"), QtWidgets.QPushButton("Bug snapshots")
        cps.clicked.connect(lambda: self.main.quest_tester._reveal("quest_checkpoints"))
        bugs.clicked.connect(lambda: self.main.quest_tester._reveal("quest_bugs"))
        _row(cv, "Folders", "Where checkpoints and snapshots are kept.", cps, bugs)
        v.addWidget(card)
        v.addStretch(1)
        self.made["computer"] = page            # _fill_quests reads the boxes made above
        self._fill_quests()
        self._show_sending()
        return page

    def _show_sending(self) -> None:
        if not hasattr(self, "sending"):
            return
        url, _ = usage.endpoint(self.main.settings)
        if not url:
            self.sending.setText("Not set up in this copy of Newt (usage_endpoint; see docs/usage-tracking.md).")
            return
        n = usage.unsent()
        self.sending.setText(f"Connected · {url[:38]}… · " + (f"{n} rows waiting to send" if n else "nothing waiting"))

    def _fill_quests(self) -> None:
        from .questtest import _plain
        from .ranks import done_levels
        t, q = self.main.quest_tester, self.main.quest
        q._build()
        self.cp_box.clear()
        for f, meta in t.checkpoints():
            when = meta.get("time", "")[5:16].replace("T", " ")
            self.cp_box.addItem(f"{f.name}. {meta.get('objective', '')}  ({meta.get('trials', 0)} trials, {when})", f)
        self.cp_box.setEnabled(self.cp_box.count() > 0)
        if not self.cp_box.count():
            self.cp_box.addItem("No checkpoints yet")
        keep = self.lv_box.currentIndex()
        self.lv_box.blockSignals(True)
        self.lv_box.clear()
        for lv in q.levels:
            self.lv_box.addItem(_plain(lv.title))
        self.lv_box.setCurrentIndex(max(0, keep))
        self.lv_box.blockSignals(False)
        self._fill_objectives()
        while self.done_lay.count():
            w = self.done_lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        done = done_levels(self.main.settings)
        for i, lv in enumerate(q.levels):
            c = QtWidgets.QCheckBox(str(i))
            c.setToolTip(_plain(lv.title))
            c.setChecked(lv.key in done)
            c.toggled.connect(lambda on, k=lv.key: t.set_done(k, on))
            self.done_lay.addWidget(c)

    def _fill_objectives(self) -> None:
        from .questtest import _plain
        q = self.main.quest
        self.obj_box.clear()
        i = self.lv_box.currentIndex()
        if 0 <= i < len(q.levels):
            for o, name in enumerate(q.levels[i].objectives):
                self.obj_box.addItem(f"{o + 1}. {_plain(name)}")
