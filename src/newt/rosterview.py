"""The Instructor tab's Users section, the class list part (roster.py): upload the list or add, edit
and remove one person at a time, give an instructor or TA a setup code, change your own password, and confirm or refuse NetIDs that signed
in without being on the list. The bell counts those waiting (main._unlisted)."""
from __future__ import annotations

from pathlib import Path

from pyqtgraph.Qt import QtCore, QtWidgets

from . import roster
from .users import is_netid, tidy_netid

ROLE_NAMES = {"instructor": "Instructor", "ta": "TA", "student": "Student"}


def check_unlisted(main) -> None:
    """For the instructor, soon after Newt opens: who's waiting to be confirmed (the bell's row)."""
    if roster.role_of(main.settings) != "instructor":
        return

    def got(r):
        if "error" not in r:
            set_unlisted(main, r)
    roster.fetch(got)


def set_unlisted(main, r: dict) -> None:
    main._unlisted = sorted(r["unlisted"])
    badge = getattr(main, "_instructor_badge", None)
    if badge is not None:
        badge()


class ClassList(QtWidgets.QWidget):
    """Five cards: the class list, the join link (joinlink.py), email the class (classmail.py), NetIDs
    not on it, your password."""

    def __init__(self, main, card, label):
        super().__init__()
        self.main, self.r = main, roster.cached()
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(14)

        c, cv = card("Class list", "Every NetID's rank (instructor, TA, student) and sections, the same in "
                                   "every Newt. Add, edit or remove one person here, or upload a CSV with a "
                                   "header row: netid, rank, sections (space-separated, e.g. AB AC), and "
                                   "name if you like, under those headings or in that order. A new upload "
                                   "replaces the list; passwords stay with those still on it.")
        top = QtWidgets.QHBoxLayout()
        self.summary = label("", "dim", True)
        top.addWidget(self.summary, 1)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText("Find a NetID, name or section")
        self.find.setClearButtonEnabled(True)
        self.find.setFixedWidth(230)
        self.find.textChanged.connect(self._filter)
        top.addWidget(self.find)
        cv.addLayout(top)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["NetID", "Name", "Rank", "Sections", "Sign-in"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setMinimumHeight(240)
        self.table.itemDoubleClicked.connect(lambda _item: self._edit())
        self.table.horizontalHeader().setSortIndicator(2, QtCore.Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setToolTip("Click a heading to sort by it; click again to reverse")
        cv.addWidget(self.table)
        self.status = label("", "dim", True)
        cv.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        for text, tip, fn in (("Add…", "Put one more NetID on the list", self._add),
                              ("Edit…", "Change the chosen person's name, rank or sections", self._edit),
                              ("Remove", "Take the chosen people off the list (Shift- or ⌘-click to choose several)", self._remove)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        self.code_b = QtWidgets.QPushButton("Give a setup code…")
        self.code_b.setToolTip("A one-time code for the chosen instructor or TA, good for a week: they "
                               "type it at sign-in and choose their own password")
        self.code_b.clicked.connect(self._give_code)
        clear = QtWidgets.QPushButton("Clear class list")
        clear.setToolTip("Take everyone but you off the list")
        clear.clicked.connect(self._clear)
        up = QtWidgets.QPushButton("Upload CSV…")
        up.clicked.connect(self._upload)
        row.addWidget(self.code_b)
        row.addWidget(clear)
        row.addWidget(up)
        cv.addLayout(row)
        v.addWidget(c)

        from .joinlink import JoinLinks
        self.join = JoinLinks(main, card, label, changed=lambda: self.mail._fill())
        v.addWidget(self.join)

        from .classmail import EmailClass
        self.mail = EmailClass(main, card, label)
        v.addWidget(self.mail)

        c, cv = card("Not on the list", "They signed in and use Newt as students. Confirm puts them on the list "
                                        "as a student; Refuse turns them away at their next sign-in.")
        self.waiting = QtWidgets.QVBoxLayout()
        self.waiting.setSpacing(4)
        cv.addLayout(self.waiting)
        v.addWidget(c)

        c, cv = card("Your password", "Yours alone, the same on every Newt computer. Only a salted hash is kept.")
        line = QtWidgets.QHBoxLayout()
        line.addStretch(1)
        b = QtWidgets.QPushButton("Change password…")
        b.clicked.connect(self._change_pw)
        line.addWidget(b)
        cv.addLayout(line)
        v.addWidget(c)

        self._fill()
        self.refresh()

    def refresh(self) -> None:
        self.status.setText("Asking GitHub for the class list…")
        roster.fetch(self._got)
        self.join.refresh()

    def _got(self, r: dict) -> None:
        if "error" in r:
            self.status.setText(f"Couldn't read the class list: {r['error']}. Showing this computer's copy.")
            return
        self.status.setText("")
        self.r = r
        set_unlisted(self.main, r)
        self._fill()

    def _fill(self) -> None:
        ppl = self.r["people"]
        self.mail.set_list(self.r)
        n = {k: sum(1 for p in ppl.values() if p["role"] == k and not p.get("rank")) for k in roster.ROLES}
        ranks = [p["rank"] for p in ppl.values() if p.get("rank")]
        own = [(k, ranks.count(k)) for k in sorted(set(ranks))]
        sections = sorted({s for p in ppl.values() for s in p["sections"]})
        self.summary.setText(
            "No class list yet." if not ppl else
            f"{n['instructor']} instructor{'s' * (n['instructor'] != 1)}, {n['ta']} TA{'s' * (n['ta'] != 1)}, "
            f"{n['student']} student{'s' * (n['student'] != 1)}" + "".join(f", {n} {rank}" for rank, n in own)
            + (f" · sections {', '.join(sections)}" if sections else ""))
        chosen = set(self._picked())
        everyone = sorted(ppl.items(), key=lambda kp: (roster.ROLES.index(kp[1]["role"]), kp[0]))
        self.table.clearSelection()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(everyone))
        model, sel = self.table.selectionModel(), QtCore.QItemSelectionModel.SelectionFlag
        for i, (netid, p) in enumerate(everyone):
            how = ("" if p["role"] == "student" else "password set" if p.get("pw")
                   else "setup code given" if p.get("code") else "needs a setup code")
            name = str(p.get("name") or "")
            role = roster.ROLES.index(p["role"])
            for j, (text, key) in enumerate((
                    (netid, (netid,)),
                    (name, (name.lower() or "\uffff", netid)),
                    (roster.rank_name(p), (role, roster.rank_name(p), netid)),
                    (" ".join(p["sections"]), (" ".join(p["sections"]) or "\uffff", role, netid)),
                    (how, (how or "\uffff", netid)))):
                self.table.setItem(i, j, _SortItem(text, key))
        self.table.setSortingEnabled(True)
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).text() in chosen:
                model.select(self.table.model().index(i, 0), sel.Select | sel.Rows)
        self.table.resizeColumnsToContents()
        self._filter()
        while self.waiting.count():
            item = self.waiting.takeAt(0)
            w = item.widget() or (item.layout() and _drop(item.layout()))
            if w:
                w.deleteLater()
        rows = [(k, False) for k in sorted(self.r["unlisted"])] + [(k, True) for k in sorted(self.r["refused"])]
        if not rows:
            self.waiting.addWidget(QtWidgets.QLabel("Nobody waiting.", objectName="dim"))
        for netid, refused in rows:
            w = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QtWidgets.QLabel(f"<b>{netid}</b>" + ("  · refused" if refused else "")), 1)
            if refused:
                b = QtWidgets.QPushButton("Let back in")
                b.clicked.connect(lambda _=False, n=netid: roster.let_back(n, self._done))
                h.addWidget(b)
            else:
                for text, fn in (("Confirm", lambda n: roster.confirm(n, self._done)),
                                 ("Refuse", lambda n: roster.refuse(n, self.main.settings.user, self._done))):
                    b = QtWidgets.QPushButton(text)
                    b.clicked.connect(lambda _=False, n=netid, fn=fn: fn(n))
                    h.addWidget(b)
            self.waiting.addWidget(w)

    def _picked(self) -> list[str]:
        """The NetIDs of the rows chosen in the list, top to bottom (not ones the Find box hides)."""
        rows = sorted(i.row() for i in self.table.selectionModel().selectedRows())
        return [self.table.item(i, 0).text() for i in rows if not self.table.isRowHidden(i)]

    def _chosen(self) -> str:
        """The NetID of the one row chosen in the list ("" if none or several, and the status line says so)."""
        got = self._picked()
        if len(got) != 1:
            self.status.setText("Choose just one person for that." if got else "Choose someone in the list first.")
        return got[0] if len(got) == 1 else ""

    def _filter(self) -> None:
        words = self.find.text().lower().split()
        for i in range(self.table.rowCount()):
            text = " ".join(self.table.item(i, j).text() for j in range(4)).lower()
            self.table.setRowHidden(i, not all(w in text for w in words))

    def _ask(self, netid: str = "") -> tuple | None:
        """The Add box, or the Edit box for netid: (netid, role, sections, name), None if cancelled."""
        p, me = self.r["people"].get(netid, {}), self.main.settings.user
        d = QtWidgets.QDialog(self.window())
        d.setWindowTitle(f"Edit {netid}" if netid else "Add to the class list")
        form = QtWidgets.QFormLayout(d)
        who = QtWidgets.QLineEdit(netid)
        who.setEnabled(not netid)
        name = QtWidgets.QLineEdit(str(p.get("name") or ""))
        rank = QtWidgets.QComboBox()
        for k in reversed(roster.ROLES):
            rank.addItem(ROLE_NAMES[k], k)
        for k in sorted({q["rank"] for q in self.r["people"].values() if q.get("rank")}):
            rank.addItem(k, k)                           # ranks of your own, from the upload
        rank.setCurrentIndex(rank.findData(p.get("rank") or p.get("role", "student")))
        if netid and netid == me:
            rank.setEnabled(False)
            rank.setToolTip("You can't change your own rank")
        sections = QtWidgets.QLineEdit(" ".join(p.get("sections", [])))
        sections.setPlaceholderText("AB AC")
        err = QtWidgets.QLabel("", objectName="dim")
        err.setWordWrap(True)
        form.addRow("NetID", who)
        form.addRow("Name", name)
        form.addRow("Rank", rank)
        form.addRow("Sections", sections)
        form.addRow(err)
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                         | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        form.addRow(box)

        def ok():
            n = netid or tidy_netid(who.text())
            if not is_netid(n):
                return err.setText(f"“{who.text().strip()}” isn't a NetID.")
            if not netid and n in self.r["people"]:
                return err.setText(f"{n} is already on the list: choose them there and use Edit….")
            d.accept()
        box.accepted.connect(ok)
        box.rejected.connect(d.reject)
        (name if netid else who).setFocus()
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        return (netid or tidy_netid(who.text()), rank.currentData(),
                sections.text().replace(",", " ").replace(";", " ").split(), name.text().strip())

    def _add(self) -> None:
        self._save(self._ask())

    def _edit(self) -> None:
        netid = self._chosen()
        if netid:
            self._save(self._ask(netid))

    def _save(self, got: tuple | None) -> None:
        if got is None:
            return
        self.status.setText("Saving the class list…")
        roster.set_person(*got, self.main.settings.user, self._done)

    def _remove(self) -> None:
        me = self.main.settings.user
        got = [n for n in self._picked() if n != me]
        if not got:
            self.status.setText("You can't take yourself off the list." if self._picked()
                                else "Choose someone in the list first.")
            return
        who = got[0] if len(got) == 1 else f"these {len(got)} people"
        names = "" if len(got) == 1 else "\n\n" + ", ".join(got[:12]) + ("…" if len(got) > 12 else "")
        if QtWidgets.QMessageBox.question(self.window(), "Class list", f"Take {who} off the class list?{names}") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.status.setText("Saving the class list…")
        roster.remove_people(got, me, self._done)

    def _clear(self) -> None:
        me = self.main.settings.user
        n = sum(1 for k in self.r["people"] if k != me)
        if not n:
            self.status.setText("Nobody else is on the list.")
            return
        if QtWidgets.QMessageBox.question(
                self.window(), "Clear class list",
                f"Take all {n} others off the class list? Only you stay on it.\n\nInstructors and TAs lose "
                f"their passwords. Newt keeps no copy to bring the list back: you would upload it again.",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
                QtWidgets.QMessageBox.StandardButton.Cancel) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.status.setText("Saving the class list…")
        roster.clear(me, self._done)

    def _done(self, r: dict) -> None:
        if "error" in r:
            self.status.setText("")
            QtWidgets.QMessageBox.information(self.window(), "Newt", f"That didn't save: {r['error']}")
            return
        self._got(r)

    def _upload(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self.window(), "The class list", "", "CSV (*.csv)")
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            QtWidgets.QMessageBox.information(self.window(), "Newt", f"Couldn't read that file: {e}")
            return
        people, bad = roster.parse_csv(text)
        if not people:
            QtWidgets.QMessageBox.information(self.window(), "Newt", "\n".join(bad) or "No NetIDs in that file.")
            return
        n = {k: sum(1 for p in people.values() if p["role"] == k) for k in roster.ROLES}
        gone = sorted(set(self.r["people"]) - set(people))
        words = (f"{n['instructor']} instructors, {n['ta']} TAs and {n['student']} students will replace the "
                 f"class list.")
        if gone:
            words += f"\n\n{len(gone)} on the old list aren't in this one: " + ", ".join(gone[:12]) + ("…" if len(gone) > 12 else "")
        if bad:
            words += f"\n\n{len(bad)} rows were skipped:\n" + "\n".join(bad[:8]) + ("\n…" if len(bad) > 8 else "")
        if QtWidgets.QMessageBox.question(self.window(), "Upload the class list", words) \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.status.setText("Saving the class list…")
        roster.upload(people, self.main.settings.user, self._done)

    def _give_code(self) -> None:
        netid = self._chosen()
        if not netid or self.r["people"].get(netid, {}).get("role", "student") == "student":
            self.status.setText("Choose an instructor or TA in the list first: students need no setup code.")
            return
        if netid == self.main.settings.user:
            self.status.setText("Use Change password… for your own.")
            return
        if QtWidgets.QMessageBox.question(
                self.window(), "Setup code",
                f"Give {netid} a new setup code? Their current password stops working.") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        def done(r):
            if "error" in r:
                return self._done(r)
            self._got(r)
            QtWidgets.QMessageBox.information(
                self.window(), "Setup code",
                f"Give {netid} this code (it's shown only now):\n\n{code}\n\n"
                f"They type their NetID at sign-in, then this code, then choose their own password. "
                f"It works for {roster.CODE_DAYS} days.")
        code = roster.give_code(netid, done)

    def _change_pw(self) -> None:
        me, w = self.main.settings.user, self.window()
        ask = lambda label: QtWidgets.QInputDialog.getText(   # noqa: E731
            w, "Change password", label, QtWidgets.QLineEdit.EchoMode.Password)
        old, ok = ask("Your password now:")
        if not ok:
            return
        if not roster.password_right(me, old, self.r):
            QtWidgets.QMessageBox.information(w, "Newt", "That isn't your password.")
            return
        new, ok = ask(f"Your new password ({roster.MIN_PW} characters or more):")
        if not ok:
            return
        if len(new) < roster.MIN_PW:
            QtWidgets.QMessageBox.information(w, "Newt", f"Use at least {roster.MIN_PW} characters.")
            return
        again, ok = ask("Type it again:")
        if not ok:
            return
        if again != new:
            QtWidgets.QMessageBox.information(w, "Newt", "Those weren't the same.")
            return
        roster.set_password(me, new, lambda r: self._done(r) if "error" in r else (
            self._got(r), QtWidgets.QMessageBox.information(w, "Newt", "Your password is changed.")))


class _SortItem(QtWidgets.QTableWidgetItem):
    """A cell that sorts by its own key (Rank by instructor → TA → student; blanks last), not its text."""

    def __init__(self, text: str, key: tuple):
        super().__init__(text)
        self.key = key

    def __lt__(self, other):
        return self.key < getattr(other, "key", (other.text(),))


def _drop(layout) -> None:
    while layout.count():
        w = layout.takeAt(0).widget()
        if w:
            w.deleteLater()
