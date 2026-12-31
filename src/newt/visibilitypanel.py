"""What Students See: the instructor's list of what every copy of Newt shows (visibility.py).

Opened from the avatar menu, instructors only. Each row is one thing students might see, set to
Shown, Hidden, or From a date in four columns: Student, PF and TA each set that rank's rule, and All
sets the three at once (it reads Mixed, grayed, once they differ). A row coming to be shown (Hidden now, Shown or a date in the
draft, or any date) gets a line for a note that goes with it in students' What's New
(whatsnew.py). Rows sit under a parent row (a lesson's unit, a lab, a guide's or page's group) that sets
all of its rows at once, column by column, and folds them away. The boxes on the left check rows (a parent's
or a section's checks its rows listed now), and Set checked, on the top bar, sets them all at once. A lesson's Parts button lists its parts under it (lessonparts.py), each with its own
rules; they follow the lesson until changed, and Show all, Hide all and Set checked leave them alone. A row dragged onto another makes a group
the instructor names, a parent row like the rest (_put): how this computer's list is arranged, never what
students see. Changes are a draft until Publish, which puts visibility.json on
the lessons site (QuizHub.publish_visibility) and records it in the Edit Trace. The eye
on the top bar (StudentViewButton) shows this Newt as a student, PF or TA would see it, draft included,
until it is turned off.
"""
from __future__ import annotations

import json

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import style, visibility as V
from .guidepage import GUIDES

SIM_PAGES = ("board", "bristle", "sim")          # app pages listed with the simulators
_CHOICES = ("Shown", "Hidden", "From a date")
_GAP = 8                                         # between a row's columns (and their headings)
_COLUMNS = (("all", "All"),) + tuple((w, V.RANK_NAMES[w]) for w in V.RANKS)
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
    #vis QLabel#colHead { color: #5c6370; font-size: 11px; font-weight: 600; }
    #vis QComboBox#mixed { color: #9aa0a8; font-style: italic; }
    #vis QLabel#unitOff { color: #9aa0a8; }
    #vis QCheckBox { background: transparent; spacing: 0; }
    #vis QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #8c96a3; border-radius: 4px; background: #fff; }
    #vis QCheckBox::indicator:hover { border-color: #0f766e; }
    #vis QCheckBox::indicator:checked { background: #0f766e; border-color: #0f766e; image: url(CHECK); }
    #vis QCheckBox::indicator:indeterminate { background: #9cc9c3; border-color: #0f766e; }
    #vis QCheckBox::indicator:disabled { border-color: #dfe3e8; }
    #vis QToolButton#fold { border: 0; background: transparent; color: #5c6370; padding: 0; font-size: 13px; }
    #vis QToolButton#parts { border: 0; background: transparent; color: #0f766e; font-size: 12px; padding: 0 4px; }
    #vis QToolButton#parts:hover { text-decoration: underline; }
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


class _Tick(QtWidgets.QCheckBox):
    """The box at the left of a row; over several rows (a parent's, a section's) half-filled when
    only some are checked, and a click then checks the rest."""
    W = 18

    def __init__(self, tip: str, tall: int = 0):
        super().__init__()
        self.setFixedWidth(self.W)
        self.setMinimumHeight(tall)
        self.setToolTip(tip)

    def nextCheckState(self) -> None:
        self.setChecked(self.checkState() != QtCore.Qt.CheckState.Checked)

    def show_of(self, rows: list) -> None:
        n, S = sum(r.tick.isChecked() for r in rows), QtCore.Qt.CheckState
        self.setCheckState(S.Unchecked if not n else S.Checked if n == len(rows) else S.PartiallyChecked)
        self.setEnabled(bool(rows))


_MIME = "application/x-newt-visibility-row"


class _Drop:
    """Somewhere rows can be dropped (a row, a parent row, a section's heading): outlined while they
    are over it, and named to the panel, which moves them once the drag is over."""
    panel: "VisibilityPanel | None" = None
    _over = False

    def _light(self, on: bool) -> None:
        self._over = on
        self.update()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(_MIME) and self.panel is not None and self.panel._may_drop(self):
            e.acceptProposedAction()
            self._light(True)

    def dragLeaveEvent(self, e) -> None:
        self._light(False)

    def dropEvent(self, e) -> None:
        self._light(False)
        self.panel._dropped = self
        e.acceptProposedAction()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self._over:
            p = QtGui.QPainter(self)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.setPen(QtGui.QPen(QtGui.QColor("#0f766e"), 2))
            p.setBrush(QtGui.QColor(15, 118, 110, 26))
            p.drawRoundedRect(self.rect().adjusted(5, 1, -5, -1), 7, 7)


class _Head(_Drop, QtWidgets.QWidget):
    """A section's heading: a row dropped on it leaves its group."""
    def __init__(self, section: str):
        super().__init__()
        self.section = section
        self.setAcceptDrops(True)


class _Cell(QtWidgets.QWidget):
    """One column of a row: Shown, Hidden or From a date (its date under it). One that can read
    Mixed (the All column, a parent row's) does, grayed, when the rules it covers differ; a pick
    from it sets them all."""
    changed = QtCore.Signal(str)             # the rule picked
    W = 128

    def __init__(self, mixed: bool = False):
        super().__init__()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        self.choice = QtWidgets.QComboBox()
        self.choice.setView(QtWidgets.QListView())   # plain list popup, so the stylesheet styles it (no native Mac menu)
        self.choice.addItems(_CHOICES)
        if mixed:
            self.choice.addItem("Mixed")
            self.choice.view().setRowHidden(len(_CHOICES), True)     # read, never picked
        self.date = QtWidgets.QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("MMM d, yyyy")
        self.date.setDate(QtCore.QDate.currentDate().addDays(7))
        v.addWidget(self.choice)
        v.addWidget(self.date)
        self.setFixedWidth(self.W)
        self.choice.currentIndexChanged.connect(self._edited)
        self.date.dateChanged.connect(self._edited)
        self._look()

    def set(self, r: str | None) -> None:
        """Show rule r; None: Mixed."""
        for w in (self.choice, self.date):
            w.blockSignals(True)
        if r is None:
            self.choice.setCurrentIndex(len(_CHOICES))
        elif r in (V.SHOWN, V.HIDDEN):
            self.choice.setCurrentIndex(0 if r == V.SHOWN else 1)
        else:
            self.choice.setCurrentIndex(2)
            self.date.setDate(QtCore.QDate.fromString(r, "yyyy-MM-dd"))
        for w in (self.choice, self.date):
            w.blockSignals(False)
        self._look()

    def rule(self) -> str | None:
        i = self.choice.currentIndex()
        return (V.SHOWN if i == 0 else V.HIDDEN if i == 1
                else self.date.date().toString("yyyy-MM-dd") if i == 2 else None)

    def _look(self) -> None:
        i = self.choice.currentIndex()
        self.date.setVisible(i == 2)
        name = "mixed" if i == len(_CHOICES) else ""
        if self.choice.objectName() != name:
            self.choice.setObjectName(name)
            self.choice.setStyleSheet("")      # restyle for the new object name

    def _edited(self) -> None:
        self._look()
        r = self.rule()
        if r is not None:
            self.changed.emit(r)


def _one(rules) -> str | None:
    """The rule if they all agree, else None (Mixed)."""
    rules = set(rules)
    return next(iter(rules)) if len(rules) == 1 else None


class _Row(_Drop, QtWidgets.QWidget):
    changed = QtCore.Signal(str)             # key: a rule changed (rules() has them)
    noted = QtCore.Signal(str, str)          # key, What's New note

    def __init__(self, key: str, name: str, kind: str = "", indent: int = 0):
        super().__init__()
        self.key, self.name = key, name
        self.live = {w: V.HIDDEN for w in V.RANKS}
        self.setAcceptDrops(True)
        self._from = None                        # where a press that may become a drag began
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14 + indent, 3, 14, 3)
        outer.setSpacing(3)
        h = QtWidgets.QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(_GAP)
        outer.addLayout(h)
        top = QtCore.Qt.AlignmentFlag.AlignTop
        self.all, self.cells = _Cell(mixed=True), {w: _Cell() for w in V.RANKS}
        tall = self.all.choice.sizeHint().height()
        self.tick = _Tick("Check this row, for Set checked on the top bar", tall)
        h.addWidget(self.tick, 0, top)
        self.label = QtWidgets.QLabel(name)
        self.label.setMinimumHeight(tall)
        self.label.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self.label.setToolTip("Drag it onto another row to group them, onto a group to join it, "
                              "or onto the section's heading to leave its group")
        h.addWidget(self.label, 1, top)
        if kind:
            k = QtWidgets.QLabel(kind, objectName="kind")
            k.setMinimumHeight(tall)
            h.addWidget(k, 0, top)
        for c in (self.all, *self.cells.values()):
            h.addWidget(c, 0, top)
        self.all.changed.connect(lambda r: self.set_rule("all", r, True))
        for w, c in self.cells.items():
            c.changed.connect(lambda _r: self._sync(True))
        self.note = QtWidgets.QLineEdit(objectName="note", placeholderText="Note for students' What's New (optional)")
        self.note.setMaxLength(200)
        self.note.textEdited.connect(lambda t: self.noted.emit(self.key, t))
        outer.addWidget(self.note)

    def add_parts(self, clicked) -> None:
        """A lesson's button to list its parts under it, and the box they go in."""
        self.b_parts = QtWidgets.QToolButton(objectName="parts")
        self.b_parts.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.b_parts.setToolTip("Show or hide this lesson's simulations, theory tabs, calculator and quiz one by one")
        self.b_parts.setFixedHeight(self.label.minimumHeight())
        self.b_parts.clicked.connect(clicked)
        self.label.setWordWrap(True)             # a long title beside the button wraps, so the list never scrolls sideways
        h = self.layout().itemAt(0).layout()
        h.insertWidget(h.indexOf(self.all), self.b_parts, 0, QtCore.Qt.AlignmentFlag.AlignTop)

    def as_part(self) -> None:
        """Make this the row of a lesson's part: nothing to check or drag."""
        self.setAcceptDrops(False)
        self.tick.hide()
        self.label.unsetCursor()
        self.label.setToolTip("")
        self.label.setWordWrap(True)

    def mousePressEvent(self, e) -> None:
        self._from = e.position().toPoint() if e.button() == QtCore.Qt.MouseButton.LeftButton else None

    def mouseMoveEvent(self, e) -> None:
        if self._from is not None and self.panel is not None and (
                e.position().toPoint() - self._from).manhattanLength() >= QtWidgets.QApplication.startDragDistance():
            self._from = None
            self.panel._drag(self)

    def mouseReleaseEvent(self, e) -> None:
        self._from = None

    def contextMenuEvent(self, e) -> None:
        if self.panel is not None:
            self.panel._row_menu(self, e.globalPos())

    def set_rules(self, rules: dict[str, str], live: dict[str, str] | None = None, note: str | None = None) -> None:
        """Each rank's rule ({rank: rule}); the published ones and the note too, if given."""
        if live is not None:
            self.live = dict(live)
        if note is not None:
            self.note.setText(note)
        for w, c in self.cells.items():
            c.set(rules[w])
        self._sync()

    def set_rule(self, who: str, r: str, tell: bool = False) -> None:
        """One rank's rule, or every rank's ("all")."""
        for w in (V.RANKS if who == "all" else (who,)):
            self.cells[w].set(r)
        self._sync(tell)

    def rules(self) -> dict[str, str]:
        return {w: c.rule() for w, c in self.cells.items()}

    def _sync(self, tell: bool = False) -> None:
        rules = self.rules()
        self.all.set(_one(rules.values()))
        off = all(V.is_hidden(r) for r in rules.values())
        self.label.setObjectName("off" if off else "")
        self.label.setStyleSheet("")           # restyle for the new object name
        coming = any(r not in (V.HIDDEN, V.SHOWN) or (V.is_hidden(self.live[w]) and not V.is_hidden(r))
                     for w, r in rules.items())
        self.note.setVisible(coming or bool(self.note.text()))
        if tell:
            self.changed.emit(self.key)


class _UnitRow(_Drop, QtWidgets.QWidget):
    """A parent row over its rows (a unit over its lessons, a lab over its parts, a group over
    its guides or pages): each of its columns sets that column in every row under it and reads
    Mixed when they differ, and its arrow folds them away. It has no rule of its own, so the
    published list stays one rule a row."""
    picked = QtCore.Signal(str, str)         # who ("all" or a rank), the rule for every row under it
    folded = QtCore.Signal()
    INDENT = 22                              # its lessons start under its name (arrow + gap)

    def __init__(self, name: str, fold_key: str, shut: bool = False):
        super().__init__()
        self.name, self.fold_key, self.shut = name, fold_key, shut
        self.section = fold_key.split("/", 1)[0]
        self.setAcceptDrops(True)
        self.rows: list[_Row] = []
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(14, 5, 14, 3)
        h.setSpacing(_GAP)
        top = QtCore.Qt.AlignmentFlag.AlignTop
        self.all, self.cells = _Cell(mixed=True), {w: _Cell(mixed=True) for w in V.RANKS}
        tall = self.all.choice.sizeHint().height()
        lead_w = QtWidgets.QWidget()
        lead_w.setMinimumHeight(tall)
        lead = QtWidgets.QHBoxLayout(lead_w)
        lead.setContentsMargins(0, 0, 0, 0)
        lead.setSpacing(6)
        self.tick = _Tick("Check the rows under it that are listed now, for Set checked on the top bar", tall)
        h.addWidget(self.tick, 0, top)
        self.arrow = QtWidgets.QToolButton(objectName="fold")
        self.arrow.setFixedSize(16, 20)
        self.arrow.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.arrow.clicked.connect(self._fold)
        lead.addWidget(self.arrow)
        self.label = QtWidgets.QLabel(name, objectName="unit")
        self.label.setToolTip("Double-click to rename; right-click to ungroup")
        lead.addWidget(self.label, 1)
        h.addWidget(lead_w, 1, top)
        self.count = QtWidgets.QLabel(objectName="count")
        self.count.setMinimumHeight(tall)
        h.addWidget(self.count, 0, top)
        for c in (self.all, *self.cells.values()):
            h.addWidget(c, 0, top)
        self.all.changed.connect(lambda r: self.picked.emit("all", r))
        for w, c in self.cells.items():
            c.changed.connect(lambda r, w=w: self.picked.emit(w, r))
        self.set_open(not shut)

    def mouseDoubleClickEvent(self, e) -> None:
        if self.panel is not None and self.label.rect().contains(self.label.mapFrom(self, e.position().toPoint())):
            self.panel._rename(self)

    def contextMenuEvent(self, e) -> None:
        if self.panel is not None:
            self.panel._unit_menu(self, e.globalPos())

    def sync(self) -> None:
        """Show what its rows are set to, column by column: one rule if they agree, else Mixed."""
        per = {w: [row.rules()[w] for row in self.rows] for w in V.RANKS}
        for w, c in self.cells.items():
            c.set(_one(per[w]))
        self.all.set(_one(r for rs in per.values() for r in rs))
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
    """Next to the bell, instructors only: Newt as students see it, unpublished changes included; click again
    to end. The arrow beside the eye picks whose view: Student, PF or TA."""
    ARROW = 16                               # the arrow's width, right of the eye

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.ink = "#000000"
        self.setCheckable(True)
        self.setAutoRaise(True)
        self.setIconSize(QtCore.QSize(26, 26))
        self.setFixedSize(40 + self.ARROW, 40)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        menu = QtWidgets.QMenu(self)
        menu.addAction("Preview as").setEnabled(False)
        self.whose = {}
        for w in V.RANKS:
            a = self.whose[w] = menu.addAction(V.RANK_NAMES[w])
            a.setCheckable(True)
            a.triggered.connect(lambda _on=False, w=w: self.preview_as(w))
        self.setMenu(menu)
        self.setStyleSheet("QToolButton { border: 0; background: transparent; padding: 0; border-radius: 9px; }"
                           f"QToolButton::menu-button {{ border: 0; background: transparent; width: {self.ARROW}px; }}"
                           "QToolButton::menu-arrow { image: none; }"       # (drawn in paintEvent, in the eye's ink)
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
        for w, a in self.whose.items():
            a.setChecked(on and w == V.preview_rank)
        self.setToolTip("Preview on: click to end it" if on
                        else "See Newt as students see it, with your unpublished changes. The arrow picks Student, PF or TA")
        self.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(QtGui.QColor("#1d2330" if V.preview else self.ink), 1.8, QtCore.Qt.PenStyle.SolidLine,
                            QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin))
        x, y = self.width() - self.ARROW / 2 - 2, self.height() / 2
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x - 4, y - 2), QtCore.QPointF(x, y + 2),
                                        QtCore.QPointF(x + 4, y - 2)]))
        p.end()

    def _clicked(self, on: bool) -> None:
        if on:
            self.preview_as("student")
        else:
            self.main.end_preview()

    def preview_as(self, who: str) -> None:
        """This Newt as `who` would see it, with What Students See's draft when it has changes."""
        if not V.preview:                        # ending it goes back to the Instructor tab if it began there
            self.main._preview_from_instructor = self.main.tabs.is_visible("instructor")
        panel = getattr(self.main, "_vis_panel", None)
        draft = panel is not None and bool(panel._changes())
        V.set_preview(True, panel.draft if draft else None, panel.draft_ranks if draft else None, who)
        self.refresh()                           # (picking the same one again would untick it)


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
        self.label = QtWidgets.QLabel()
        h.addWidget(self.label)
        b = QtWidgets.QPushButton("End preview")
        b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(end)
        h.addWidget(b)
        self.outline.hide()
        self.bar.hide()
        main.installEventFilter(self)
        V.signals.changed.connect(self._words)
        self._words()

    def _words(self) -> None:
        self.label.setText(f"Previewing as {dict(student='a student', pf='a PF', ta='a TA')[V.preview_rank]}")
        if self.bar.isVisible():
            self._place()

    def set_on(self, on: bool) -> None:
        self._words()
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
        self.setStyleSheet(_STYLE.replace("CHECK", style._url("check.svg")))
        self.resize(1060, 720)
        self.draft: dict[str, str] = {}          # students' rules (a key left out: V.default)
        self.draft_ranks: dict[str, dict[str, str]] = {}   # PF and TA rules where they differ from students'
        self.row_of: dict[str, _Row] = {}
        self.notes: dict[str, str] = {}          # What's New notes, draft
        self.rows: list[_Row] = []
        self.cards: list[tuple[QtWidgets.QFrame, QtWidgets.QLabel, list[_Row]]] = []
        self.units: list[_UnitRow] = []
        self.unit_of: dict[str, _UnitRow] = {}   # row key -> its parent row
        self.shut: set[str] = set()              # parent rows folded away (fold_key), kept across fill()
        self.open_parts: set[str] = set()        # lessons whose parts are listed under them, kept across fill()
        self.part_rows: dict[str, _Row] = {}
        self.part_box: dict[str, QtWidgets.QWidget] = {}
        self.listed: set[str] = set()            # the rows the search and Hidden / Shown leave in
        self._dragged: list[str] = []            # the rows being dragged (keys)
        self._dropped: _Drop | None = None       # and what they were dropped on
        self._busy = False
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 14)
        v.setSpacing(8)
        v.addWidget(QtWidgets.QLabel("What students see", objectName="title"))
        sub = QtWidgets.QLabel("One list for every copy of Newt, read when it starts and every three hours. "
                               "Each row has a rule for students, PFs (Rank PF on the class list) and TAs; "
                               "All sets the three at once. You always see everything; hidden things are grayed "
                               "here. Drag a row onto another to group them in this list. Hiding keeps things out of the way, it isn't a lock.", objectName="sub")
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
        b_all.setToolTip("Set every row to Shown for every rank in the draft (queue it to publish). Lessons' parts keep their own rules")
        b_all.clicked.connect(self.show_all)
        b_all.setFixedHeight(b_h)
        bar.addWidget(b_all)
        b_none = QtWidgets.QPushButton("Hide all", objectName="bar")
        b_none.setToolTip("Set every row to Hidden for every rank in the draft (queue it to publish). Lessons' parts keep their own rules")
        b_none.clicked.connect(self.hide_all)
        b_none.setFixedHeight(b_h)
        bar.addWidget(b_none)
        self.b_checked = QtWidgets.QPushButton("Set checked", objectName="bar")
        self.b_checked.setToolTip("Set every checked row at once, for every rank or just one, in the draft. "
                                  "Checked rows count even while the search or Hidden / Shown leaves them out")
        self.b_checked.setFixedHeight(b_h)
        self.b_checked.setMenu(self._checked_menu())
        bar.addWidget(self.b_checked)
        self.b_checked.setText("Set checked (88)")       # room for its count, so the bar never moves
        self.b_checked.ensurePolished()
        self.b_checked.setFixedWidth(self.b_checked.sizeHint().width())
        self.b_presets = QtWidgets.QPushButton("Presets", objectName="bar")
        self.b_presets.setToolTip("Save this list under a name, or load a saved one into the draft")
        self.b_presets.setMenu(QtWidgets.QMenu(self.b_presets))
        self.b_presets.menu().aboutToShow.connect(self._preset_menu)
        self.b_presets.setFixedHeight(b_h)
        bar.addWidget(self.b_presets)
        v.addLayout(bar)
        scroll = self.scroll = QtWidgets.QScrollArea()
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
                 if p not in lesson_group and p not in SIM_PAGES and p not in m.lab_pages and p != "instructor"]
        pages += [(k, name, "control", 0, "Controls") for k, name in V.controls()]
        return [("Lessons", sims), ("Simulators", apps), ("Labs", labs), ("Quests", quests), ("Guides", guides),
                ("Pages and controls", pages)]

    def fill(self) -> None:
        """Build the list afresh from what this Newt has, and the published rules."""
        self.draft = dict(V.base_rules())
        self.draft_ranks = {w: dict(d) for w, d in V.base_ranks().items()}
        self.notes = dict(V.base_notes())
        self._build()

    def _build(self) -> None:
        """The rows, arranged as the instructor has them, showing the draft."""
        while self.cols.count():
            w = self.cols.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.rows, self.cards, self.units, self.unit_of, self.row_of = [], [], [], {}, {}
        self.part_rows, self.part_box = {}, {}   # part key -> its row; lesson key -> the box they are in, once opened
        self.heads = []                          # (a section's box, its rows)
        live, live_ranks = V.base_rules(), V.base_ranks()
        for title, items in self._arranged():
            card = QtWidgets.QFrame(objectName="card")
            cv = QtWidgets.QVBoxLayout(card)
            cv.setContentsMargins(0, 8, 0, 8)
            cv.setSpacing(0)
            head_w = _Head(title)
            head_w.panel = self
            head = QtWidgets.QHBoxLayout(head_w)
            head.setContentsMargins(14, 0, 14, 6)
            head.setSpacing(_GAP)
            tick = _Tick(f"Check every row in {title} that is listed now, for Set checked on the top bar")
            head.addWidget(tick)
            head.addWidget(QtWidgets.QLabel(title.upper(), objectName="cardHead"))
            count = QtWidgets.QLabel(objectName="count")
            head.addWidget(count)
            head.addStretch(1)
            for who, words in _COLUMNS:
                col = QtWidgets.QLabel(words, objectName="colHead")
                col.setFixedWidth(_Cell.W)
                col.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
                col.setToolTip("Sets Student, PF and TA at once" if who == "all"
                               else f"What {dict(student='students', pf='PFs', ta='TAs')[who]} see")
                head.addWidget(col)
            cv.addWidget(head_w)
            rows, unit = [], None
            for key, name, kind, indent, *more in items:
                u = more[0] if more else ""
                if u != (unit.name if unit else ""):      # a run of rows with one parent, under its row
                    unit = _UnitRow(u, f"{title}/{u}", f"{title}/{u}" in self.shut) if u else None
                    if unit:
                        unit.panel = self
                        unit.picked.connect(lambda who, r, unit=unit: self._unit_changed(unit, who, r))
                        unit.folded.connect(self._folded)
                        unit.tick.clicked.connect(lambda on, unit=unit: self._check(unit.rows, on))
                        cv.addWidget(unit)
                        self.units.append(unit)
                row = _Row(key, name, kind, indent + (_UnitRow.INDENT if unit else 0))
                row.panel, row.section = self, title
                if unit:
                    unit.rows.append(row)
                    self.unit_of[key] = unit
                row.set_rules(self._draft_of(key), {w: V.rule_in(live, live_ranks, key, w) for w in V.RANKS},
                              self.notes.get(key, ""))
                self.row_of[key] = row
                row.changed.connect(self._changed)
                row.noted.connect(self._noted)
                row.tick.clicked.connect(lambda _on: self._ticks())
                cv.addWidget(row)
                rows.append(row)
                if key in self._files():
                    box = self.part_box[key] = QtWidgets.QWidget()
                    QtWidgets.QVBoxLayout(box).setContentsMargins(row.layout().contentsMargins().left() + 28, 0, 0, 4)
                    box.layout().setSpacing(0)
                    box.hide()
                    cv.addWidget(box)
                    row.add_parts(lambda _=False, key=key: self._open_parts(key))
                    if key in self.open_parts:
                        self._fill_parts(key)
            if not items:
                e = QtWidgets.QLabel("None yet. Each lab gets a row here when it's built." if title == "Labs"
                                     else "Nothing here.", objectName="empty")
                e.setContentsMargins(14, 4, 14, 4)
                cv.addWidget(e)
            self.cols.addWidget(card)
            self.rows += rows
            self.cards.append((card, count, rows))
            self.heads.append((tick, rows))
            tick.clicked.connect(lambda on, rows=rows: self._check(rows, on))
        self.cols.addStretch(1)
        self._counts()
        self._filter()

    # -- a lesson's parts -------------------------------------------------------------------------
    def _files(self) -> dict[str, str]:
        """{lesson key: its page's file}."""
        return {f"lesson:{c['id']}": c["file"] for c in self.main._course_all()}

    def _open_parts(self, key: str) -> None:
        self.open_parts ^= {key}
        if key in self.open_parts:
            self._fill_parts(key)
        self._redo()

    def _fill_parts(self, key: str) -> None:
        """Make a lesson's part rows, the first time they are opened."""
        box = self.part_box[key].layout()
        if box.count():
            return
        from .lessonpage import LESSON_PAGES
        from .lessonparts import parts
        live, live_ranks = V.base_rules(), V.base_ranks()
        for part, name, kind in parts(LESSON_PAGES / self._files()[key]):
            k = f"{key}/{part}"
            row = self.part_rows[k] = _Row(k, name, kind)
            row.as_part()
            row.set_rules(self._draft_of(k), {w: V.rule_in(live, live_ranks, k, w) for w in V.RANKS},
                          self.notes.get(k, ""))
            row.changed.connect(self._part_changed)
            row.noted.connect(self._noted)
            box.addWidget(row)
        if not box.count():
            box.addWidget(QtWidgets.QLabel("This lesson has no parts to set.", objectName="empty"))

    def _part_changed(self, key: str) -> None:
        self._store(key, self.part_rows[key].rules())
        self._redo()

    def _part_counts(self) -> None:
        """Each lesson's Parts button: how many of its parts some rank doesn't see."""
        named = {k for d in (self.draft, *self.draft_ranks.values()) for k in d if V.is_part(k)}
        hid: dict[str, int] = {}
        for k in named:
            if any(V.is_hidden(r) for r in self._draft_of(k).values()):
                lesson = k.partition("/")[0]
                hid[lesson] = hid.get(lesson, 0) + 1
        for key in self.part_box:
            n = hid.get(key, 0)
            self.row_of[key].b_parts.setText(("Parts" + (f" \u00b7 {n} hidden" if n else ""))
                                             + (" \u25be" if key in self.open_parts else " \u25b8"))

    def _names(self) -> dict[str, str]:
        """{key: its name with its parent's}, parts too, for the list of changes."""
        names = {r.key: (f"{u.name} › {r.name}" if (u := self.unit_of.get(r.key)) else r.name) for r in self.rows}
        from .lessonpage import LESSON_PAGES
        from .lessonparts import parts
        files = self._files()
        keys = {*self.draft, *self.notes, *V.base_rules(), *V.base_notes(),
                *(k for d in (*self.draft_ranks.values(), *V.base_ranks().values()) for k in d)}
        for key in {k.partition("/")[0] for k in keys if V.is_part(k)}:
            if key in files:
                names.update({f"{key}/{p}": f"{names.get(key, key)} › {t}" for p, t, _ in parts(LESSON_PAGES / files[key])})
        return names

    def _draft_of(self, key: str) -> dict[str, str]:
        """{rank: rule} in the draft."""
        return {w: V.rule_in(self.draft, self.draft_ranks, key, w) for w in V.RANKS}

    def _store(self, key: str, rules: dict[str, str]) -> None:
        """Put one row's rules in the draft: students' (left out when it's the default), and a PF's or
        TA's only where it differs from students'."""
        s = rules["student"]
        if s == V.default(key) and not (V.is_part(key) and key in V.base_rules()):    # (a part hidden before stays
            # listed once shown, so What's New can tell students)
            self.draft.pop(key, None)
        else:
            self.draft[key] = s
        for w in V.RANKS[1:]:
            d = self.draft_ranks.setdefault(w, {})
            if rules[w] == s:
                d.pop(key, None)
            else:
                d[key] = rules[w]

    def _redo(self) -> None:
        self._counts()
        self._filter()

    def _changed(self, key: str) -> None:
        self._store(key, self.row_of[key].rules())
        self._redo()

    def _unit_changed(self, unit: _UnitRow, who: str, r: str) -> None:
        """A parent row's choice: every row under it gets that rule, for one rank or all, in the draft."""
        for row in unit.rows:
            row.set_rule(who, r)
            self._store(row.key, row.rules())
        self._redo()

    def _folded(self) -> None:
        self.shut = {u.fold_key for u in self.units if u.shut}
        self._filter()

    # -- groups: how the instructor arranges the list (this computer's settings) -------------------
    def _groups(self) -> dict[str, list[str]]:
        """{row key: [section, group ("" for none), the row the group sits at ("" for its first)]}: only
        rows moved from where Newt puts them."""
        try:
            d = json.loads(self.main.settings.value("visibility/groups", "{}"))
            return {k: v for k, v in d.items() if isinstance(v, list) and len(v) == 3 and all(isinstance(x, str) for x in v)}
        except (TypeError, ValueError, AttributeError):
            return {}

    def _arranged(self) -> list[tuple[str, list[tuple]]]:
        """_items(), its rows in the instructor's groups. A group sits at the row it was made on; a
        row from another section comes after that section's own."""
        items, moved = self._items(), self._groups()
        if not moved:
            return items
        sections: dict[str, list[tuple]] = {title: [] for title, _ in items}
        came: list[tuple[str, tuple]] = []
        at: dict[tuple[str, str], str] = {}      # (section, group) -> the row it sits at
        for title, rows in items:
            for key, name, kind, indent, *more in rows:
                was = more[0] if more else ""
                to, group, spot = moved.get(key, (title, was, ""))
                if to not in sections:
                    to, group, spot = title, was, ""
                if name == "The lab" and group != was:
                    name = was                   # away from its lab's row, it says which lab
                if group and spot:
                    at[to, group] = spot
                row = (key, name, kind, indent, group)
                if to == title:
                    sections[to].append(row)
                else:
                    came.append((to, row))
        for to, row in came:
            sections[to].append(row)
        out = []
        for title, rows in sections.items():
            under: dict[str, list[tuple]] = {}
            for r in rows:
                if r[4]:
                    under.setdefault(r[4], []).append(r)
            spots = {}
            for g, rs in under.items():          # one whose row has left it sits at its first
                keys = [r[0] for r in rs]
                spots[at[title, g] if at.get((title, g)) in keys else keys[0]] = g
            done = []
            for r in rows:
                done += [r] if not r[4] else under[spots[r[0]]] if r[0] in spots else []
            out.append((title, done))
        return out

    def _arrange(self, keys: list[str], section: str, group: str, spot: str = "") -> None:
        """Put these rows in a section's group ("": none), and show the list again, the draft and the
        checked boxes as they were."""
        moved = self._groups()
        home = {k: (title, more[0] if more else "") for title, rows in self._items() for k, _, _, _, *more in rows}
        for k in keys:
            if home.get(k) == (section, group) and not spot:
                moved.pop(k, None)
            else:
                moved[k] = [section, group, spot]
        self._keep_groups(moved)

    def _keep_groups(self, moved: dict[str, list[str]]) -> None:
        self.main.settings.setValue("visibility/groups", json.dumps(moved))
        checked, y = {r.key for r in self._checked()}, self.scroll.verticalScrollBar().value()
        self._build()
        for r in self.rows:
            r.tick.setChecked(r.key in checked)
        self._ticks()
        QtCore.QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(y))

    def _drag(self, row: _Row) -> None:
        """Drag a row, or, from a checked one, every checked row listed now."""
        keys = [r.key for r in self._checked() if r.key in self.listed] if row.tick.isChecked() else [row.key]
        self._dragged, self._dropped = keys, None
        drag, data = QtGui.QDrag(self), QtCore.QMimeData()
        data.setData(_MIME, b"rows")
        drag.setMimeData(data)
        tag = QtWidgets.QLabel(row.name if len(keys) == 1 else f"{len(keys)} rows")
        tag.setStyleSheet("background: #0f766e; color: #ffffff; padding: 5px 10px; font-weight: 600;")
        tag.adjustSize()
        drag.setPixmap(tag.grab())
        drag.setHotSpot(QtCore.QPoint(-12, -6))
        edge = QtCore.QTimer(self, interval=30)  # near the list's top or bottom, it scrolls
        edge.timeout.connect(self._edge_scroll)
        edge.start()
        drag.exec(QtCore.Qt.DropAction.CopyAction)
        edge.stop()
        edge.deleteLater()
        if self._dropped is not None:            # after the mouse event that began it: the rows are built again
            QtCore.QTimer.singleShot(0, self._put)

    def _edge_scroll(self) -> None:
        port, bar = self.scroll.viewport(), self.scroll.verticalScrollBar()
        y = port.mapFromGlobal(QtGui.QCursor.pos()).y()
        if y < 36:
            bar.setValue(bar.value() - 12)
        elif y > port.height() - 36:
            bar.setValue(bar.value() + 12)

    def _may_drop(self, on: _Drop) -> bool:
        return not (isinstance(on, _Row) and on.key in self._dragged)

    def _put(self) -> None:
        """Move the dragged rows to what they were dropped on: a parent row or a row in a group (they
        join it), a section's heading (out of any group), or a row on its own (a new group, named now)."""
        on, keys = self._dropped, self._dragged
        self._dropped, self._dragged = None, []
        if on is None or not keys:
            return
        if isinstance(on, _Head):
            return self._arrange(keys, on.section, "")
        unit = on if isinstance(on, _UnitRow) else self.unit_of.get(on.key)
        if unit is not None:
            return self._arrange(keys, unit.section, unit.name)
        key, section = on.key, on.section
        name = self._ask_name("Name this group", "")
        if name:
            self._arrange([key, *keys], section, name, key)

    def _ask_name(self, title: str, now: str) -> str:
        name, ok = QtWidgets.QInputDialog.getText(self, title, "Group name:", text=now)
        return " ".join(name.split())[:60] if ok else ""

    def _rename(self, unit: _UnitRow) -> None:
        old, section, keys = unit.name, unit.section, [r.key for r in unit.rows]
        name = self._ask_name("Rename group", old)
        if name and name != old:
            if f"{section}/{old}" in self.shut:
                self.shut.add(f"{section}/{name}")
            self._arrange(keys, section, name, keys[0])

    def _row_menu(self, row: _Row, at: QtCore.QPoint) -> None:
        menu = QtWidgets.QMenu(self)
        if row.key in self.unit_of:
            menu.addAction("Take out of group", lambda: self._arrange([row.key], row.section, ""))
        self._undo_groups_item(menu)
        self._pop(menu, at)

    def _unit_menu(self, unit: _UnitRow, at: QtCore.QPoint) -> None:
        menu = QtWidgets.QMenu(self)
        menu.addAction("Rename group…", lambda: self._rename(unit))
        menu.addAction("Ungroup", lambda: self._arrange([r.key for r in unit.rows], unit.section, ""))
        self._undo_groups_item(menu)
        self._pop(menu, at)

    def _undo_groups_item(self, menu: QtWidgets.QMenu) -> None:
        a = menu.addAction("Put every row back where Newt had it", lambda: self._keep_groups({}))
        a.setEnabled(bool(self._groups()))

    @staticmethod
    def _pop(menu: QtWidgets.QMenu, at: QtCore.QPoint) -> None:
        menu.aboutToHide.connect(lambda: QtCore.QTimer.singleShot(0, menu.deleteLater))
        menu.popup(at)

    # -- the checked rows -------------------------------------------------------------------------
    def _checked(self) -> list[_Row]:
        return [r for r in self.rows if r.tick.isChecked()]

    def _check(self, rows: list[_Row], on: bool) -> None:
        """Check or uncheck those of `rows` listed now (folded ones too, not ones a search leaves out)."""
        for r in rows:
            if r.key in self.listed:
                r.tick.setChecked(on)
        self._ticks()

    def _ticks(self) -> None:
        """The boxes over several rows, and how many Set checked would set."""
        for tick, rows in [*((u.tick, u.rows) for u in self.units), *self.heads]:
            tick.show_of([r for r in rows if r.key in self.listed])
        n = len(self._checked())
        self.b_checked.setText(f"Set checked ({n})" if n else "Set checked")
        self.b_checked.setEnabled(bool(n))

    def _checked_menu(self) -> QtWidgets.QMenu:
        """Shown, Hidden or From a date: for every rank, or one."""
        menu = QtWidgets.QMenu(self)

        def choices(to: QtWidgets.QMenu, who: str) -> None:
            to.addAction("Shown", lambda: self.set_checked(who, V.SHOWN))
            to.addAction("Hidden", lambda: self.set_checked(who, V.HIDDEN))
            to.addAction("From a date…", lambda: self._checked_date(who))
        choices(menu, "all")
        menu.addSeparator()
        for w in V.RANKS:
            choices(menu.addMenu(f"{V.RANK_NAMES[w]} only"), w)
        menu.addSeparator()
        menu.addAction("Uncheck all", self.uncheck_all)
        return menu

    def set_checked(self, who: str, r: str) -> None:
        """Every checked row gets rule r, for one rank or all, in the draft; they stay checked."""
        for row in self._checked():
            row.set_rule(who, r)
            self._store(row.key, row.rules())
        self._redo()

    def _checked_date(self, who: str) -> None:
        d = QtWidgets.QDialog(self)
        d.setWindowTitle("Shown from")
        v = QtWidgets.QVBoxLayout(d)
        cal = QtWidgets.QCalendarWidget()
        cal.setSelectedDate(QtCore.QDate.currentDate().addDays(7))
        v.addWidget(cal)
        B = QtWidgets.QDialogButtonBox.StandardButton
        box = QtWidgets.QDialogButtonBox(B.Ok | B.Cancel)
        box.accepted.connect(d.accept)
        box.rejected.connect(d.reject)
        v.addWidget(box)
        if d.exec():
            self.set_checked(who, cal.selectedDate().toString("yyyy-MM-dd"))
        d.deleteLater()

    def uncheck_all(self) -> None:
        for r in self.rows:
            r.tick.setChecked(False)
        self._ticks()

    def show_all(self) -> None:
        """Every row Shown for every rank in the draft; notes kept. Nothing reaches students until it is queued and published."""
        rules, ranks = self._kept(V.SHOWN)
        self._set_draft(rules, self.notes, ranks)

    def hide_all(self) -> None:
        """Every row Hidden for every rank in the draft; notes kept. Nothing reaches students until it is queued and published."""
        rules, ranks = self._kept(V.HIDDEN)
        self._set_draft(rules, self.notes, ranks)

    def _kept(self, rule: str) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
        """Every row at `rule`, and the lessons' parts as the draft has them."""
        rules = {r.key: rule for r in self.rows} | {k: r for k, r in self.draft.items() if V.is_part(k)}
        return rules, {w: {k: r for k, r in d.items() if V.is_part(k)} for w, d in self.draft_ranks.items()}

    def _set_draft(self, rules: dict[str, str], notes: dict[str, str],
                   ranks: dict[str, dict[str, str]] | None = None) -> None:
        """Make the draft these rules, rank rules and notes, and show them in the rows."""
        self.draft = {k: r for k, r in rules.items() if r != V.default(k)}
        self.draft_ranks = V.tidy_ranks(self.draft, ranks)
        self.notes = {k: t for k, t in notes.items() if t.strip()}
        for row in (*self.rows, *self.part_rows.values()):
            row.set_rules(self._draft_of(row.key), note=self.notes.get(row.key, ""))
        self._redo()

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
        presets[name] = {"rules": dict(self.draft), "ranks": V.tidy_ranks(self.draft, self.draft_ranks),
                         "notes": dict(self.notes)}
        self._store_presets(presets)
        self.status.setText(f"Saved preset \u201c{name}\u201d")

    def _load_preset(self, name: str) -> None:
        p = self._presets().get(name)
        if p:
            self._set_draft(p.get("rules", {}), p.get("notes", {}), p.get("ranks", {}))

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
        self._part_counts()
        n = len(self._changes())
        self.status.setText(f"{n} change{'s' * (n != 1)} not yet queued" if n else "Nothing new here")
        self.b_pub.setEnabled(bool(n) and not self._busy)

    @staticmethod
    def _hidden(row: _Row) -> bool:
        """Hidden today from some rank."""
        return any(V.is_hidden(r) for r in row.rules().values())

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
                see = on and (u is None or sifting or not u.shut)
                r.setVisible(see)
                if r.key in self.part_box:
                    self.part_box[r.key].setVisible(see and r.key in self.open_parts)
                if on:
                    ok.add(r.key)
                any_on |= on
            card.setVisible(any_on or not sifting)
        for u in self.units:
            u.setVisible(any(r.key in ok for r in u.rows))
            u.set_open(sifting or not u.shut, can_fold=not sifting)
        self.listed = ok
        self._ticks()

    def _changes(self) -> list[dict]:
        live, live_ranks = V.base_rules(), V.base_ranks()
        names = self._names()
        keys = set(live) | set(self.draft) | {k for d in (*live_ranks.values(), *self.draft_ranks.values()) for k in d}
        out = []
        for k in sorted(keys):
            was = {w: V.rule_in(live, live_ranks, k, w) for w in V.RANKS}
            now = self._draft_of(k)
            if was == now:
                continue
            if _one(was.values()) is not None and _one(now.values()) is not None:     # every rank alike
                out.append({"what": names.get(k, k), "from": V.when_text(was["student"]), "to": V.when_text(now["student"])})
            else:
                out += [{"what": f"{names.get(k, k)} ({V.RANK_NAMES[w]})", "from": V.when_text(was[w]),
                         "to": V.when_text(now[w])} for w in V.RANKS if was[w] != now[w]]
        was = V.base_notes()
        now = {k: v.strip() for k, v in self.notes.items() if v.strip()}
        out += [{"what": names.get(k, k), "from": "Note: " + (was.get(k) or "none"), "to": "Note: " + (now.get(k) or "none")}
                for k in sorted(set(was) | set(now)) if was.get(k, "") != now.get(k, "")]
        return out

    # -- publish --------------------------------------------------------------------------------
    def publish(self) -> None:
        """Queue the list (publishqueue.py): it goes to every copy with the instructor's other changes."""
        changes = self._changes()
        if not changes:
            return
        from . import publishqueue
        publishqueue.add("visibility", "visibility", "What students see", "",
                         V.text_of(self.draft, self.notes, self.draft_ranks), {"changes": changes})
        V.signals.changed.emit()                 # this Newt shows it now
        self._counts()
        self.status.setText("Queued. Publish it from Instructor › To publish.")
