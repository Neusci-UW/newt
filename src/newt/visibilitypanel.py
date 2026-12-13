"""What Students See: the instructor's list of what every copy of Newt shows (visibility.py).

Opened from the avatar menu, instructors only. Each row is one thing students might see, set to
Shown, Hidden, or From a date. Changes are a draft until Publish, which puts visibility.json on
the lessons site (QuizHub.publish_visibility) and records it in the Edit Trace. Preview as a
student shows this Newt as students would see it, draft included, until it is turned off or the
panel is closed.
"""
from __future__ import annotations

from datetime import date, timedelta

from pyqtgraph.Qt import QtCore, QtWidgets

from . import visibility as V
from .quizzes import LESSONS_REPO, hub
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
    #vis QLineEdit { background: #fff; color: #1f2328; border: 1px solid #c9ced6; border-radius: 8px; padding: 6px 9px; }
    #vis QToolButton#seg { border: 1px solid #c9ced6; padding: 4px 10px; background: #fff; color: #1f2328; }
    #vis QToolButton#seg:checked { background: #0f766e; color: #fff; border-color: #0f766e; }
    #vis QPushButton { padding: 6px 14px; border-radius: 8px; border: 1px solid #c9ced6; background: #fff; color: #1f2328; }
    #vis QPushButton:checked { background: #e6f4f2; border-color: #0f766e; }
    #vis QPushButton#publish { background: #0f766e; border-color: #0f766e; color: #fff; }
    #vis QPushButton#publish:disabled { background: #9cc9c3; border-color: #9cc9c3; }
"""


class _Row(QtWidgets.QWidget):
    changed = QtCore.Signal(str, str)        # key, rule ("" / "hidden" / a date)

    def __init__(self, key: str, name: str, kind: str = "", indent: int = 0):
        super().__init__()
        self.key, self.name = key, name
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(14 + indent, 3, 14, 3)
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

    def set_rule(self, r: str) -> None:
        for w in (self.choice, self.date):
            w.blockSignals(True)
        if r and r != V.HIDDEN:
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
        return "" if i == 0 else V.HIDDEN if i == 1 else self.date.date().toString("yyyy-MM-dd")

    def _look(self) -> None:
        self.date.setVisible(self.choice.currentIndex() == 2)
        r = self.rule()
        off = bool(r) and (r == V.HIDDEN or date.today().isoformat() < r)
        self.label.setObjectName("off" if off else "")
        self.label.setStyleSheet("")           # restyle for the new object name

    def _edited(self) -> None:
        self._look()
        self.changed.emit(self.key, self.rule())


class VisibilityPanel(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setObjectName("vis")
        self.setWindowTitle("What Students See")
        self.setStyleSheet(_STYLE)
        self.resize(720, 720)
        self.draft: dict[str, str] = {}
        self.rows: list[_Row] = []
        self.cards: list[tuple[QtWidgets.QFrame, QtWidgets.QLabel, list[_Row]]] = []
        self._busy = False
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 14)
        v.setSpacing(8)
        v.addWidget(QtWidgets.QLabel("What students see", objectName="title"))
        sub = QtWidgets.QLabel("One list for every copy of Newt, read when it starts and every few minutes. "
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
        self.b_pub = QtWidgets.QPushButton("Publish to every copy", objectName="publish")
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
        sims += [(f"page:{p}", names[p], "app page", 0) for p in SIM_PAGES if p in names]
        labs = []
        for lab, title, parts in V.LABS:
            labs.append((f"lab:{lab}", title, "", 0))
            labs += [(f"lab:{lab}/{p}", t, "", 18) for p, t in parts]
        quests = [(f"quest:{lv.key}", f"{i}. {lv.title}", "", 0) for i, lv in enumerate(m.quest.levels, 1)]
        guides = [(f"guide:{f}", name, group, 0) for group, pages in GUIDES for f, name in pages]
        group_name = {p: gname for _, gname, kids in m.tabs.groups for p in kids}
        pages = [(f"page:{p}", f"{group_name.get(p, '')} › {names[p]}", "page", 0) for p in m.tabs.ids
                 if p not in lesson_group and p not in SIM_PAGES]
        pages += [(k, name, "control", 0) for k, name in V.controls()]
        return [("Simulators", sims), ("Labs", labs), ("Quests", quests), ("Guides", guides),
                ("Pages and controls", pages)]

    def fill(self) -> None:
        """Build the list afresh from what this Newt has, and the published rules."""
        while self.cols.count():
            w = self.cols.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.rows, self.cards = [], []
        self.draft = dict(V.live_rules())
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
                row.set_rule(self.draft.get(key, ""))
                row.changed.connect(self._changed)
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
        if r:
            self.draft[key] = r
        else:
            self.draft.pop(key, None)
        if self.b_preview.isChecked():
            V.set_preview(True, self.draft)
        self._counts()
        self._filter()

    def _counts(self) -> None:
        for _, count, rows in self.cards:
            hid = sum(1 for r in rows if self._hidden(r))
            count.setText(f"{len(rows) - hid} shown · {hid} hidden" if rows else "")
        n = len(self._changes())
        self.status.setText(f"{n} unpublished change{'s' * (n != 1)}" if n else "Everything here is published")
        self.b_pub.setEnabled(bool(n) and not self._busy)

    @staticmethod
    def _hidden(row: _Row) -> bool:
        r = row.rule()
        return bool(r) and (r == V.HIDDEN or date.today().isoformat() < r)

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
        live = V.live_rules()
        names = {r.key: r.name for r in self.rows}
        return [{"what": names.get(k, k), "from": V.when_text(live.get(k, "")), "to": V.when_text(self.draft.get(k, ""))}
                for k in sorted(set(live) | set(self.draft)) if live.get(k, "") != self.draft.get(k, "")]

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
        changes = self._changes()
        if not changes or self._busy:
            return
        text = V.text_of(self.draft)
        self._busy = True
        self.b_pub.setEnabled(False)
        self.status.setText("Publishing…")
        hub(self.main).publish_visibility(text, changes, lambda r: self._published(text, r))

    def _published(self, text: str, r: dict) -> None:
        self._busy = False
        if r.get("error") == "token":
            key, ok = QtWidgets.QInputDialog.getText(
                self, "Publish", f"Your GitHub key, one that can write {LESSONS_REPO}.\n"
                "It is kept on this computer, for you, the first time you publish.",
                QtWidgets.QLineEdit.EchoMode.Password)
            if not ok or not key.strip():
                return self._counts()
            problem = hub(self.main).set_token(key)
            if problem:
                QtWidgets.QMessageBox.warning(self, "Publish", problem[0].upper() + problem[1:] + ".")
                return self._counts()
            return self.publish()
        if "error" in r:
            QtWidgets.QMessageBox.warning(self, "Publish", f"It wasn’t published: {r['error']}")
            return self._counts()
        V.store_live(text)                       # this Newt follows it now; the others within minutes
        self._counts()
        self.status.setText("Published. Other copies follow it within about ten minutes.")
