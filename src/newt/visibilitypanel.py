"""What Students See: the instructor's list of what every copy of Newt shows (visibility.py).

Opened from the avatar menu, instructors only. Each row is one thing students might see, set to
Shown, Hidden, or From a date. A row coming to be shown (Hidden now, Shown or a date in the
draft, or any date) gets a line for a note that goes with it in students' What's New
(whatsnew.py). Changes are a draft until Publish, which puts visibility.json on
the lessons site (QuizHub.publish_visibility) and records it in the Edit Trace. Preview as a
student shows this Newt as students would see it, draft included, until it is turned off or the
panel is closed.
"""
from __future__ import annotations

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
    #vis QFrame#card { border: 1px solid #e3e6ea; border-radius: 10px; background: #ffffff; }
    #vis QWidget#body, #vis QScrollArea { background: #ffffff; }
    #vis QLineEdit#note { color: #1f2328; border-style: dashed; padding: 3px 8px; }
    #vis QLineEdit { background: #fff; color: #1f2328; border: 1px solid #c9ced6; border-radius: 8px; padding: 6px 9px; }
    #vis QComboBox { background: #fff; color: #1f2328; border: 1px solid #c9ced6; border-radius: 8px; padding: 5px 9px; }
    #vis QComboBox QAbstractItemView { background: #fff; color: #1f2328; border: 1px solid #c9ced6;
        selection-background-color: #e6f4f2; selection-color: #1f2328; outline: 0; }
    #vis QToolButton#seg { border: 1px solid #c9ced6; padding: 4px 10px; background: #fff; color: #1f2328; }
    #vis QToolButton#seg:checked { background: #0f766e; color: #fff; border-color: #0f766e; }
    #vis QPushButton { padding: 6px 14px; border-radius: 8px; border: 1px solid #c9ced6; background: #fff; color: #1f2328; }
    #vis QPushButton:checked { background: #e6f4f2; border-color: #0f766e; }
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
        self.seg = QtWidgets.QButtonGroup(self)
        for i, text in enumerate(("All", "Hidden", "Shown")):
            b = QtWidgets.QToolButton(objectName="seg", text=text, checkable=True)
            b.setChecked(i == 0)
            self.seg.addButton(b, i)
            bar.addWidget(b)
        self.seg.idToggled.connect(lambda *_: self._filter())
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
        """[(section, [(key, name, kind, indent)])]: everything a student might see."""
        m = self.main
        names = m.tabs.names
        lesson_group = next((k for g, _, k in m.tabs.groups if g == m.LESSON_GROUP), [])
        sims = [(f"lesson:{c['id']}", c.get("title") or c.get("tab") or c["id"], "", 0)
                for c in m._course_all() if c.get("on")]
        apps = [(f"page:{p}", names[p], "app page", 0) for p in SIM_PAGES if p in names]
        labs = []
        for lab, title, parts in V.LABS:
            labs.append((f"lab:{lab}", title, "", 0))
            labs += [(f"lab:{lab}/{p}", t, "", 18) for p, t in parts]
        quests = [(f"quest:{lv.key}", f"{i}. {lv.title}", "", 0) for i, lv in enumerate(m.quest.levels, 1)]
        guides = [(f"guide:{f}", name, group, 0) for group, pages in GUIDES for f, name in pages]
        group_name = {p: gname for _, gname, kids in m.tabs.groups for p in kids}
        pages = [(f"page:{p}", f"{group_name.get(p, '')} › {names[p]}", "page", 0) for p in m.tabs.ids
                 if p not in lesson_group and p not in SIM_PAGES and p != "instructor"]
        pages += [(k, name, "control", 0) for k, name in V.controls()]
        return [("Lessons", sims), ("Simulators", apps), ("Labs", labs), ("Quests", quests), ("Guides", guides),
                ("Pages and controls", pages)]

    def fill(self) -> None:
        """Build the list afresh from what this Newt has, and the published rules."""
        while self.cols.count():
            w = self.cols.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.rows, self.cards = [], []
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
            rows = []
            for key, name, kind, indent in items:
                row = _Row(key, name, kind, indent)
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
        for card, _, rows in self.cards:
            any_on = False
            for r in rows:
                on = (not words or words in r.name.lower()) and (
                    want == 0 or (want == 1) == self._hidden(r))
                r.setVisible(on)
                any_on |= on
            card.setVisible(any_on or (not words and want == 0))

    def _changes(self) -> list[dict]:
        live = V.base_rules()
        names = {r.key: r.name for r in self.rows}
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
