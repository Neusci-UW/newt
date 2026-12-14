"""What Students See: the instructor's list of what every copy of Newt shows (visibility.py).

Opened from the avatar menu, instructors only. Each row is one thing students might see, set to
Shown, Hidden, or From a date. A row coming to be shown (Hidden now, Shown or a date in the
draft, or any date) gets a line for a note that goes with it in students' What's New
(whatsnew.py). Rows sit under a parent row (a lesson's unit, a lab, a guide's or page's group) that sets
all of its rows at once and folds them away. Changes are a draft until Publish, which puts visibility.json on
the lessons site (QuizHub.publish_visibility) and records it in the Edit Trace. Preview as a
student shows this Newt as students would see it, draft included, until it is turned off or the
panel is closed.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import visibility as V
from .startpage import GUIDES

SIM_PAGES = ("board", "bristle", "sim")          # app pages listed with the simulators
_CHOICES = ("Shown", "Hidden", "From a date")
_STYLE = """
    #vis { background: #ffffff; }
    #vis QMessageBox, #vis QInputDialog { background: #ffffff; }
    #vis QLabel { color: #1f2328; background: transparent; }
    #vis QLabel#sub, #vis QLabel#kind, #vis QLabel#status, #vis QLabel#empty { color: #5c6370; }
    #vis QLabel#empty { font-style: italic; }
    #vis QLabel#title { font-size: 17px; font-weight: 600; }
    #vis QLabel#cardHead { color: #0f766e; font-weight: 600; letter-spacing: 1px; }
    #vis QLabel#count { color: #5c6370; }
    #vis QLabel#off { color: #9aa0a8; }
    #vis QLabel#unit, #vis QLabel#unitOff { font-weight: 600; }
    #vis QLabel#unitOff { color: #9aa0a8; }
    #vis QToolButton#fold { border: 0; background: transparent; color: #5c6370; padding: 0; font-size: 13px; }
    #vis QToolButton#fold:disabled { color: #c9ced6; }
    #vis QFrame#card { border: 1px solid #e3e6ea; border-radius: 10px; background: #ffffff; }
    #vis QWidget#body, #vis QScrollArea { background: #ffffff; }
    #vis QLineEdit#note { color: #1f2328; border-style: dashed; padding: 3px 8px; }
    #vis QLineEdit { background: #fff; color: #1f2328; border: 1px solid #c9ced6; border-radius: 8px; padding: 6px 9px; }
    #vis QComboBox { background: #fff; color: #1f2328; border: 1px solid #c9ced6; border-radius: 8px; padding: 5px 9px; }
    #vis QComboBox { combobox-popup: 0; }
    #vis QComboBox QFrame { background: #fff; border: 0; padding: 0; margin: 0; }
    #vis QComboBox QAbstractItemView { background: #fff; color: #1f2328; border: 1px solid #c9ced6;
        border-radius: 6px; padding: 3px; outline: 0; }
    #vis QComboBox QAbstractItemView::item { padding: 5px 9px; border-radius: 4px; color: #1f2328; }
    #vis QComboBox QAbstractItemView::item:hover,
    #vis QComboBox QAbstractItemView::item:selected { background: #e6f4f2; color: #1f2328; }
    #vis QToolButton#seg { border: 1px solid #c9ced6; border-radius: 8px; padding: 6px 14px;
        background: #fff; color: #1f2328; font-size: 13px; }
    #vis QToolButton#seg:checked { background: #0f766e; color: #fff; border-color: #0f766e; }
    #vis QPushButton { padding: 6px 14px; border-radius: 8px; border: 1px solid #c9ced6; background: #fff; color: #1f2328; }
    #vis QPushButton:checked { background: #e6f4f2; border-color: #0f766e; }
    #vis QPushButton#bar { font-size: 13px; }
    #vis QPushButton#publish { background: #0f766e; border-color: #0f766e; color: #fff; }
    #vis QPushButton#publish:disabled { background: #9cc9c3; border-color: #9cc9c3; }
"""


class _Row(QtWidgets.QWidget):
    changed = QtCore.Signal(str, str)        # key, rule ("shown" / "hidden" / a date)
    noted = QtCore.Signal(str, str)          # key, What's New note

    def __init__(self, key: str, name: str, kind: str = "", indent: int = 0):
        super().__init__()
        self.key, self.name, self.live = key, name, ""
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14 + indent, 3, 14, 3)
        outer.setSpacing(3)
        h = QtWidgets.QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(h)
        self.label = QtWidgets.QLabel(name)
        h.addWidget(self.label, 1)
        if kind:
            k = QtWidgets.QLabel(kind, objectName="kind")
            h.addWidget(k)
        self.choice = QtWidgets.QComboBox()
        self.choice.setView(QtWidgets.QListView())   # plain list popup, so the stylesheet styles it (no native Mac menu)
        self.choice.addItems(_CHOICES)
        self.choice.setMinimumWidth(118)
        self.date = QtWidgets.QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("MMM d, yyyy")
        self.date.setMinimumWidth(118)
        h.addWidget(self.choice)
        h.addWidget(self.date)
        self.choice.currentIndexChanged.connect(self._edited)
        self.date.dateChanged.connect(self._edited)
        self.note = QtWidgets.QLineEdit(objectName="note", placeholderText="Note for students' What's New (optional)")
        self.note.setMaxLength(200)
        self.note.textEdited.connect(lambda t: self.noted.emit(self.key, t))
        outer.addWidget(self.note)

    def set_rule(self, r: str, live: str = V.HIDDEN, note: str = "") -> None:
        self.live = live
        self.note.setText(note)
        for w in (self.choice, self.date):
            w.blockSignals(True)
        if r not in (V.HIDDEN, V.SHOWN):
            self.choice.setCurrentIndex(2)
            self.date.setDate(QtCore.QDate.fromString(r, "yyyy-MM-dd"))
        else:
            self.choice.setCurrentIndex(1 if r == V.HIDDEN else 0)
            self.date.setDate(QtCore.QDate.fromString((date.today() + timedelta(days=7)).isoformat(), "yyyy-MM-dd"))
        for w in (self.choice, self.date):
            w.blockSignals(False)
        self._look()

    def rule(self) -> str:
        i = self.choice.currentIndex()
        return V.SHOWN if i == 0 else V.HIDDEN if i == 1 else self.date.date().toString("yyyy-MM-dd")

    def _look(self) -> None:
        self.date.setVisible(self.choice.currentIndex() == 2)
        r = self.rule()
        off = r != V.SHOWN and (r == V.HIDDEN or date.today().isoformat() < r)
        self.label.setObjectName("off" if off else "")
        self.label.setStyleSheet("")           # restyle for the new object name
        today = date.today().isoformat()
        hidden_live = self.live == V.HIDDEN or (self.live != V.SHOWN and today < self.live)
        coming = r not in (V.HIDDEN, V.SHOWN) or (hidden_live and not off)
        self.note.setVisible(coming or bool(self.note.text()))

    def _edited(self) -> None:
        self._look()
        self.changed.emit(self.key, self.rule())


class _UnitRow(QtWidgets.QWidget):
    """A parent row over its rows (a unit over its lessons, a lab over its parts, a group over
    its guides or pages): its choice sets every row in it and reads Mixed when they differ, and
    its arrow folds them away. It has no rule of its own, so the published list stays one rule
    a row."""
    picked = QtCore.Signal(str)              # the rule for every lesson in the unit
    folded = QtCore.Signal()
    INDENT = 22                              # its lessons start under its name (arrow + gap)

    def __init__(self, name: str, fold_key: str, shut: bool = False):
        super().__init__()
        self.name, self.fold_key, self.shut = name, fold_key, shut
        self.rows: list[_Row] = []
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(14, 5, 14, 3)
        lead = QtWidgets.QHBoxLayout()
        lead.setSpacing(6)
        self.arrow = QtWidgets.QToolButton(objectName="fold")
        self.arrow.setFixedSize(16, 20)
        self.arrow.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.arrow.clicked.connect(self._fold)
        lead.addWidget(self.arrow)
        self.label = QtWidgets.QLabel(name, objectName="unit")
        lead.addWidget(self.label, 1)
        h.addLayout(lead, 1)
        self.count = QtWidgets.QLabel(objectName="count")
        h.addWidget(self.count)
        self.choice = QtWidgets.QComboBox()
        self.choice.setView(QtWidgets.QListView())   # plain list popup, as the rows'
        self.choice.addItems(_CHOICES)
        self.choice.setMinimumWidth(118)
        self.date = QtWidgets.QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("MMM d, yyyy")
        self.date.setMinimumWidth(118)
        self.date.setDate(QtCore.QDate.currentDate().addDays(7))
        h.addWidget(self.choice)
        h.addWidget(self.date)
        self.choice.currentIndexChanged.connect(self._edited)
        self.date.dateChanged.connect(self._edited)
        self.set_open(not shut)

    def sync(self) -> None:
        """Show what its lessons are set to: one rule if they agree, else Mixed."""
        rules = {r.rule() for r in self.rows}
        mixed = len(rules) != 1
        for w in (self.choice, self.date):
            w.blockSignals(True)
        if mixed and self.choice.count() == len(_CHOICES):
            self.choice.addItem("Mixed")
        elif not mixed and self.choice.count() > len(_CHOICES):
            self.choice.removeItem(len(_CHOICES))
        if mixed:
            self.choice.setCurrentIndex(len(_CHOICES))
        else:
            r = next(iter(rules))
            self.choice.setCurrentIndex(0 if r == V.SHOWN else 1 if r == V.HIDDEN else 2)
            if r not in (V.SHOWN, V.HIDDEN):
                self.date.setDate(QtCore.QDate.fromString(r, "yyyy-MM-dd"))
        for w in (self.choice, self.date):
            w.blockSignals(False)
        self.date.setVisible(self.choice.currentIndex() == 2)
        hid = sum(1 for r in self.rows if VisibilityPanel._hidden(r))
        self.count.setText(f"{len(self.rows) - hid} of {len(self.rows)} shown")
        self.label.setObjectName("unitOff" if hid == len(self.rows) else "unit")
        self.label.setStyleSheet("")           # restyle for the new object name

    def set_open(self, open_: bool, can_fold: bool = True) -> None:
        self.arrow.setText("\u25be" if open_ else "\u25b8")
        self.arrow.setEnabled(can_fold)
        self.arrow.setToolTip("Fold these rows away" if open_ else "Show these rows")

    def _fold(self) -> None:
        self.shut = not self.shut
        self.folded.emit()

    def _edited(self) -> None:
        i = self.choice.currentIndex()
        if i >= len(_CHOICES):                 # Mixed: the lessons stay as they are
            return
        self.picked.emit(V.SHOWN if i == 0 else V.HIDDEN if i == 1 else self.date.date().toString("yyyy-MM-dd"))


PREVIEW_COLOR = "#f5a623"


class _Outline(QtWidgets.QWidget):
    """A colored line around the whole window; clicks go through it."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground)

    def paintEvent(self, e) -> None:
        p = QtGui.QPainter(self)
        w = 5
        p.setPen(QtGui.QPen(QtGui.QColor(PREVIEW_COLOR), w))
        p.drawRect(self.rect().adjusted(w // 2, w // 2, -(w + 1) // 2, -(w + 1) // 2))


def _eye_icon(ink: str, size: int = 32) -> QtGui.QIcon:
    """An eye: Student view's icon in the corner box."""
    scale = 2.0
    pix = QtGui.QPixmap(int(size * scale), int(size * scale))
    pix.setDevicePixelRatio(scale)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    s = size / 32
    pen = QtGui.QPen(QtGui.QColor(ink), 2.4 * s)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    path = QtGui.QPainterPath()
    path.moveTo(3 * s, 16 * s)
    path.quadTo(16 * s, 2 * s, 29 * s, 16 * s)
    path.quadTo(16 * s, 30 * s, 3 * s, 16 * s)
    p.drawPath(path)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(ink))
    p.drawEllipse(QtCore.QPointF(16 * s, 16 * s), 4.5 * s, 4.5 * s)
    p.end()
    return QtGui.QIcon(pix)


class StudentViewButton(QtWidgets.QToolButton):
    """Next to the bell, instructors only: Newt as students see it now (the published rules), click again to end."""
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.ink = "#000000"
        self.setCheckable(True)
        self.setAutoRaise(True)
        self.setIconSize(QtCore.QSize(26, 26))
        self.setFixedSize(40, 40)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QToolButton { border: 0; background: transparent; padding: 0; border-radius: 9px; }"
                           f"QToolButton:checked {{ background: {PREVIEW_COLOR}; }}")
        self.clicked.connect(self._clicked)
        V.signals.changed.connect(self.refresh)
        self.refresh()

    def set_ink(self, ink: str) -> None:
        self.ink = ink
        self.refresh()

    def refresh(self) -> None:
        on = V.preview
        self.setVisible(bool(getattr(self.main.settings, "admin", False)))
        self.setChecked(on)
        self.setIcon(_eye_icon("#1d2330" if on else self.ink))
        self.setToolTip("Student view on: click to end it" if on
                        else "Student view: see Newt as students see it now")

    def _clicked(self, on: bool) -> None:
        panel = getattr(self.main, "_vis_panel", None)
        if not on and panel is not None:
            panel.b_preview.setChecked(False)
        self.main._preview_from_corner = on
        V.set_preview(on)


class PreviewFrame(QtCore.QObject):
    """While the instructor previews as a student: the window outlined, and End preview at the bottom."""
    def __init__(self, main, end):
        super().__init__(main)
        self.main = main
        self.outline = _Outline(main)
        self.bar = QtWidgets.QFrame(main, objectName="previewBar")
        self.bar.setStyleSheet(
            f"QFrame#previewBar {{ background: {PREVIEW_COLOR}; border-radius: 10px; }}"
            "QLabel { color: #1d2330; font-weight: 600; background: transparent; }"
            "QPushButton { background: #1d2330; color: white; font-weight: 700; border: none;"
            " border-radius: 7px; padding: 6px 16px; }"
            "QPushButton:hover { background: #343c50; }")
        h = QtWidgets.QHBoxLayout(self.bar)
        h.setContentsMargins(14, 6, 6, 6)
        h.setSpacing(12)
        h.addWidget(QtWidgets.QLabel("Previewing as a student"))
        b = QtWidgets.QPushButton("End preview")
        b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(end)
        h.addWidget(b)
        self.outline.hide()
        self.bar.hide()
        main.installEventFilter(self)

    def set_on(self, on: bool) -> None:
        self.outline.setVisible(on)
        self.bar.setVisible(on)
        if on:
            self._place()

    def _place(self) -> None:
        r = self.main.rect()
        self.outline.setGeometry(r)
        self.bar.adjustSize()
        self.bar.move((r.width() - self.bar.width()) // 2, r.height() - self.bar.height() - 14)
        self.outline.raise_()
        self.bar.raise_()

    def eventFilter(self, obj, e) -> bool:
        if self.bar.isVisible() and e.type() in (QtCore.QEvent.Type.Resize, QtCore.QEvent.Type.ChildAdded,
                                                 QtCore.QEvent.Type.LayoutRequest):
            QtCore.QTimer.singleShot(0, self._place)
        return False


class VisibilityPanel(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setObjectName("vis")
        self.setWindowTitle("What Students See")
        self.setStyleSheet(_STYLE)
        self.resize(720, 720)
        self.draft: dict[str, str] = {}
        self.notes: dict[str, str] = {}          # What's New notes, draft
        self.rows: list[_Row] = []
        self.cards: list[tuple[QtWidgets.QFrame, QtWidgets.QLabel, list[_Row]]] = []
        self.units: list[_UnitRow] = []
        self.unit_of: dict[str, _UnitRow] = {}   # row key -> its parent row
        self.shut: set[str] = set()              # parent rows folded away (fold_key), kept across fill()
        self._busy = False
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 14)
        v.setSpacing(8)
        v.addWidget(QtWidgets.QLabel("What students see", objectName="title"))
        sub = QtWidgets.QLabel("One list for every copy of Newt, read when it starts and every three hours. "
                               "You always see everything; hidden things are grayed here. Hiding keeps things "
                               "out of the way, it isn't a lock.", objectName="sub")
        sub.setWordWrap(True)
        v.addWidget(sub)
        bar = QtWidgets.QHBoxLayout()
        self.find = QtWidgets.QLineEdit(placeholderText="Find a simulator, lab, quest, guide, page or control…")
        self.find.textChanged.connect(self._filter)
        bar.addWidget(self.find, 1)
        b_h = 30                                  # one height for every control on the bar
        self.find.setFixedHeight(b_h)
        self.seg = QtWidgets.QButtonGroup(self)
        for i, text in enumerate(("All", "Hidden", "Shown")):
            b = QtWidgets.QToolButton(objectName="seg", text=text, checkable=True)
            b.setChecked(i == 0)
            self.seg.addButton(b, i)
            b.setFixedHeight(b_h)
            bar.addWidget(b)
        self.seg.idToggled.connect(lambda *_: self._filter())
        b_all = QtWidgets.QPushButton("Show all", objectName="bar")
        b_all.setToolTip("Set every row to Shown in the draft (queue it to publish)")
        b_all.clicked.connect(self.show_all)
        b_all.setFixedHeight(b_h)
        bar.addWidget(b_all)
        b_none = QtWidgets.QPushButton("Hide all", objectName="bar")
        b_none.setToolTip("Set every row to Hidden in the draft (queue it to publish)")
        b_none.clicked.connect(self.hide_all)
        b_none.setFixedHeight(b_h)
        bar.addWidget(b_none)
        self.b_presets = QtWidgets.QPushButton("Presets", objectName="bar")
        self.b_presets.setToolTip("Save this list under a name, or load a saved one into the draft")
        self.b_presets.setMenu(QtWidgets.QMenu(self.b_presets))
        self.b_presets.menu().aboutToShow.connect(self._preset_menu)
        self.b_presets.setFixedHeight(b_h)
        bar.addWidget(self.b_presets)
        v.addLayout(bar)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.body = QtWidgets.QWidget(objectName="body")
        self.cols = QtWidgets.QVBoxLayout(self.body)
        self.cols.setContentsMargins(0, 4, 0, 4)
        self.cols.setSpacing(12)
        scroll.setWidget(self.body)
        v.addWidget(scroll, 1)
        foot = QtWidgets.QHBoxLayout()
        self.status = QtWidgets.QLabel(objectName="status")
        foot.addWidget(self.status, 1)
        self.b_preview = QtWidgets.QPushButton("Preview as a student", checkable=True)
        self.b_preview.setToolTip("See this Newt as students would, with your unpublished changes")
        self.b_preview.toggled.connect(self._preview)
        foot.addWidget(self.b_preview)
        self.b_pub = QtWidgets.QPushButton("Add to publish queue", objectName="publish")
        self.b_pub.clicked.connect(self.publish)
        foot.addWidget(self.b_pub)
        v.addLayout(foot)

    # -- the list -------------------------------------------------------------------------------
    def _items(self) -> list[tuple[str, list[tuple]]]:
        """[(section, [(key, name, kind, indent)])]: everything a student might see. A row under
        a parent row has a fifth entry, the parent's name (a unit, a lab, a group)."""
        m = self.main
        names = m.tabs.names
        lesson_group = next((k for g, _, k in m.tabs.groups if g == m.LESSON_GROUP), [])
        sims = [("page:lessonhome", names.get("lessonhome", "Overview"), "page", 0)]
        sims += [(f"lesson:{c['id']}", c.get("title") or c.get("tab") or c["id"], "", 0, c.get("unit") or "")
                 for c in m._course_all() if c.get("on")]
        apps = [(f"page:{p}", names[p], "app page", 0) for p in SIM_PAGES if p in names]
        labs = []
        for lab, title, parts in V.LABS:
            group = title if parts else ""            # a lab with parts: the lab and its parts under one row
            labs.append((f"lab:{lab}", "The lab" if parts else title, "", 0, group))
            labs += [(f"lab:{lab}/{p}", t, "", 0, group) for p, t in parts]
        quests = [(f"quest:{lv.key}", f"{i}. {lv.title}", "", 0) for i, lv in enumerate(m.quest.levels, 1)]
        guides = [(f"guide:{f}", name, "", 0, group) for group, pages in GUIDES for f, name in pages]
        group_name = {p: gname for _, gname, kids in m.tabs.groups for p in kids}
        pages = [(f"page:{p}", names[p], "page", 0, group_name.get(p, "")) for p in m.tabs.ids
                 if p not in lesson_group and p not in SIM_PAGES and p != "instructor"]
        pages += [(k, name, "control", 0, "Controls") for k, name in V.controls()]
        return [("Lessons", sims), ("Simulators", apps), ("Labs", labs), ("Quests", quests), ("Guides", guides),
                ("Pages and controls", pages)]

    def fill(self) -> None:
        """Build the list afresh from what this Newt has, and the published rules."""
        while self.cols.count():
            w = self.cols.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.rows, self.cards, self.units, self.unit_of = [], [], [], {}
        self.draft = dict(V.base_rules())
        self.notes = dict(V.base_notes())
        live = V.base_rules()
        for title, items in self._items():
            card = QtWidgets.QFrame(objectName="card")
            cv = QtWidgets.QVBoxLayout(card)
            cv.setContentsMargins(0, 8, 0, 8)
            cv.setSpacing(0)
            head = QtWidgets.QHBoxLayout()
            head.setContentsMargins(14, 0, 14, 6)
            head.addWidget(QtWidgets.QLabel(title.upper(), objectName="cardHead"))
            head.addStretch(1)
            count = QtWidgets.QLabel(objectName="count")
            head.addWidget(count)
            cv.addLayout(head)
            rows, unit = [], None
            for key, name, kind, indent, *more in items:
                u = more[0] if more else ""
                if u != (unit.name if unit else ""):      # a run of rows with one parent, under its row
                    unit = _UnitRow(u, f"{title}/{u}", f"{title}/{u}" in self.shut) if u else None
                    if unit:
                        unit.picked.connect(lambda r, unit=unit: self._unit_changed(unit, r))
                        unit.folded.connect(self._folded)
                        cv.addWidget(unit)
                        self.units.append(unit)
                row = _Row(key, name, kind, indent + (_UnitRow.INDENT if unit else 0))
                if unit:
                    unit.rows.append(row)
                    self.unit_of[key] = unit
                row.set_rule(self.draft.get(key, V.HIDDEN), live.get(key, V.HIDDEN), self.notes.get(key, ""))
                row.changed.connect(self._changed)
                row.noted.connect(self._noted)
                cv.addWidget(row)
                rows.append(row)
            if not items:
                e = QtWidgets.QLabel("None yet. Each lab gets a row here when it's built." if title == "Labs"
                                     else "Nothing here.", objectName="empty")
                e.setContentsMargins(14, 4, 14, 4)
                cv.addWidget(e)
            self.cols.addWidget(card)
            self.rows += rows
            self.cards.append((card, count, rows))
        self.cols.addStretch(1)
        self._counts()
        self._filter()

    def _changed(self, key: str, r: str) -> None:
        if r != V.HIDDEN:
            self.draft[key] = r
        else:
            self.draft.pop(key, None)                # left out is hidden
        if self.b_preview.isChecked():
            V.set_preview(True, self.draft)
        self._counts()
        self._filter()

    def _unit_changed(self, unit: _UnitRow, r: str) -> None:
        """A parent row's choice: every row under it gets that rule in the draft."""
        for row in unit.rows:
            row.set_rule(r, row.live, self.notes.get(row.key, ""))
            if r != V.HIDDEN:
                self.draft[row.key] = r
            else:
                self.draft.pop(row.key, None)
        if self.b_preview.isChecked():
            V.set_preview(True, self.draft)
        self._counts()
        self._filter()

    def _folded(self) -> None:
        self.shut = {u.fold_key for u in self.units if u.shut}
        self._filter()

    def show_all(self) -> None:
        """Every row Shown in the draft; notes kept. Nothing reaches students until it is queued and published."""
        self._set_draft({r.key: V.SHOWN for r in self.rows}, self.notes)

    def hide_all(self) -> None:
        """Every row Hidden in the draft; notes kept. Nothing reaches students until it is queued and published."""
        self._set_draft({}, self.notes)

    def _set_draft(self, rules: dict[str, str], notes: dict[str, str]) -> None:
        """Make the draft these rules and notes (left out is hidden) and show them in the rows."""
        self.draft = {k: r for k, r in rules.items() if r != V.HIDDEN}
        self.notes = {k: t for k, t in notes.items() if t.strip()}
        for row in self.rows:
            row.set_rule(self.draft.get(row.key, V.HIDDEN), row.live, self.notes.get(row.key, ""))
        if self.b_preview.isChecked():
            V.set_preview(True, self.draft)
        self._counts()
        self._filter()

    # -- presets (this computer's settings) -------------------------------------------------------
    def _presets(self) -> dict[str, dict]:
        try:
            return json.loads(self.main.settings.value("visibility/presets", "{}")) or {}
        except (TypeError, ValueError):
            return {}

    def _store_presets(self, presets: dict[str, dict]) -> None:
        self.main.settings.setValue("visibility/presets", json.dumps(presets))

    def _preset_menu(self) -> None:
        menu = self.b_presets.menu()
        menu.clear()
        presets = self._presets()
        for name in sorted(presets, key=str.lower):
            menu.addAction(name, lambda n=name: self._load_preset(n))
        if not presets:
            menu.addAction("No presets yet").setEnabled(False)
        menu.addSeparator()
        menu.addAction("Save current as preset…", self._save_preset)
        if presets:
            gone = menu.addMenu("Delete preset")
            for name in sorted(presets, key=str.lower):
                gone.addAction(name, lambda n=name: self._delete_preset(n))

    def _save_preset(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "Save preset", "Preset name:")
        name = name.strip()
        if not ok or not name:
            return
        presets = self._presets()
        if name in presets and QtWidgets.QMessageBox.question(
                self, "Save preset", f"Replace the preset \u201c{name}\u201d?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        presets[name] = {"rules": dict(self.draft), "notes": dict(self.notes)}
        self._store_presets(presets)
        self.status.setText(f"Saved preset \u201c{name}\u201d")

    def _load_preset(self, name: str) -> None:
        p = self._presets().get(name)
        if p:
            self._set_draft(p.get("rules", {}), p.get("notes", {}))

    def _delete_preset(self, name: str) -> None:
        presets = self._presets()
        presets.pop(name, None)
        self._store_presets(presets)

    def _noted(self, key: str, text: str) -> None:
        if text.strip():
            self.notes[key] = text
        else:
            self.notes.pop(key, None)
        self._counts()

    def _counts(self) -> None:
        for _, count, rows in self.cards:
            hid = sum(1 for r in rows if self._hidden(r))
            count.setText(f"{len(rows) - hid} shown · {hid} hidden" if rows else "")
        for u in self.units:
            u.sync()
        n = len(self._changes())
        self.status.setText(f"{n} change{'s' * (n != 1)} not yet queued" if n else "Nothing new here")
        self.b_pub.setEnabled(bool(n) and not self._busy)

    @staticmethod
    def _hidden(row: _Row) -> bool:
        r = row.rule()
        return r != V.SHOWN and (r == V.HIDDEN or date.today().isoformat() < r)

    def _filter(self) -> None:
        words = self.find.text().strip().lower()
        want = self.seg.checkedId()
        sifting = bool(words) or want != 0       # a search, or Hidden / Shown, opens folded units
        ok = set()
        for card, _, rows in self.cards:
            any_on = False
            for r in rows:
                u = self.unit_of.get(r.key)
                on = (not words or words in r.name.lower() or (u is not None and words in u.name.lower())) and (
                    want == 0 or (want == 1) == self._hidden(r))
                r.setVisible(on and (u is None or sifting or not u.shut))
                if on:
                    ok.add(r.key)
                any_on |= on
            card.setVisible(any_on or not sifting)
        for u in self.units:
            u.setVisible(any(r.key in ok for r in u.rows))
            u.set_open(sifting or not u.shut, can_fold=not sifting)

    def _changes(self) -> list[dict]:
        live = V.base_rules()
        names = {r.key: (f"{u.name} › {r.name}" if (u := self.unit_of.get(r.key)) else r.name) for r in self.rows}
        out = [{"what": names.get(k, k), "from": V.when_text(live.get(k, V.HIDDEN)), "to": V.when_text(self.draft.get(k, V.HIDDEN))}
               for k in sorted(set(live) | set(self.draft)) if live.get(k, V.HIDDEN) != self.draft.get(k, V.HIDDEN)]
        was = V.base_notes()
        now = {k: v.strip() for k, v in self.notes.items() if v.strip()}
        out += [{"what": names.get(k, k), "from": "Note: " + (was.get(k) or "none"), "to": "Note: " + (now.get(k) or "none")}
                for k in sorted(set(was) | set(now)) if was.get(k, "") != now.get(k, "")]
        return out

    # -- preview and publish --------------------------------------------------------------------
    def _preview(self, on: bool) -> None:
        V.set_preview(on, self.draft if on else None)

    def closeEvent(self, e) -> None:
        self.b_preview.setChecked(False)
        super().closeEvent(e)

    def reject(self) -> None:
        self.b_preview.setChecked(False)
        super().reject()

    def publish(self) -> None:
        """Queue the list (publishqueue.py): it goes to every copy with the instructor's other changes."""
        changes = self._changes()
        if not changes:
            return
        from . import publishqueue
        publishqueue.add("visibility", "visibility", "What students see", "",
                         V.text_of(self.draft, self.notes), {"changes": changes})
        V.signals.changed.emit()                 # this Newt shows it now
        self._counts()
        self.status.setText("Queued. Publish it from Instructor › To publish.")
