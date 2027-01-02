"""Email the class: the Instructor tab's Users section card that writes an email to NetIDs on the
class list (roster.py) and opens it in the instructor's own email app, addressed Bcc, to read and send.
Nothing is sent by Newt itself.

Two messages:
    invite   Join Newt: a link to the latest release and how to install it and sign in. The text
             can be edited and is remembered for next time.
    notice   Newly opened: what students can see now (visibility.json, as published) that they
             couldn't at the last notice, with where to find each (whatsnew.describe).

Content notices has a switch, off until the course opens: while it's off, publishing What Students
See offers nothing. While it's on, a Publish that opens something (or a From-a-date day arriving,
seen when Newt opens) offers the notice, filled in.

When the instructor says it went out, each NetID's line on the list gets the day (people[netid]
["mailed"] = {"invite": day, "notice": day}), so every instructor's Newt shows who was emailed.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from urllib.parse import quote

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import roster
from . import visibility as V

DOMAIN = "uw.edu"
RELEASES = "https://github.com/Neusci-UW/newt/releases/latest"
_ON = "classmail_notices_on"           # the Content notices switch (machine settings)
_NOTICED = "classmail_noticed"         # keys shown at the last notice (machine settings)
_OFFERED = "classmail_offered"         # keys already offered once, so a No isn't asked again
_TEXT = "classmail_invite_text"        # the invite as last edited
_SUBJECT = "classmail_invite_subject"
_URL_MAX = 1900 if sys.platform.startswith("win") else 8000    # Windows cuts mailto links near 2 000

INVITE_SUBJECT = "Join Newt for lab"
INVITE_TEXT = f"""Hi,

You're invited to use Newt, the program we use in lab to record and analyze data.

1. Download the latest version:
   {RELEASES}
   Mac (Apple silicon): NEWT-<version>.dmg
   Windows: NEWT-Setup-<version>.exe

2. Install it.
   Mac: open the .dmg and drag NEWT to Applications. The first time, macOS says it can't
   check NEWT: click Done, then open System Settings > Privacy & Security, scroll down and
   click Open Anyway.
   Windows: run NEWT-Setup. If Windows says it protected your PC, click More info, then
   Run anyway. If there is no Run anyway, Smart App Control is blocking it: don't turn that
   off (it can be hard to turn back on). Use a lab computer or a Mac, or reply to this email.

3. Start Newt and sign in with your NetID (the part of your UW email before @uw.edu).

4. Start with the first quest on the start page.

Questions? Reply to this email.
"""

WHO = [("new", "Not emailed this yet"), ("all", "Everyone on the list"),
       ("student", "Students"), ("staff", "TAs and instructors")]


def _machine() -> QtCore.QSettings:
    from .users import machine_settings
    return machine_settings()


def notices_on() -> bool:
    return str(_machine().value(_ON, "false")).lower() == "true"


def set_notices_on(on: bool) -> None:
    _machine().setValue(_ON, "true" if on else "false")


# -- what's newly open -----------------------------------------------------------------------
def shown_now() -> list[str]:
    """Keys students see today under the published rules (not the instructor's draft)."""
    today = date.today().isoformat()
    return sorted(k for k, r in V.live_rules().items() if r == V.SHOWN or (r[:1].isdigit() and today >= r))


def _noticed() -> set[str]:
    try:
        v = json.loads(str(_machine().value(_NOTICED, "") or "[]"))
    except ValueError:
        v = []
    return set(v) if isinstance(v, list) else set()


def newly_open(main) -> list[tuple[str, str, str]]:
    """(key, kind, title) for what's open now and wasn't at the last notice, that this Newt knows."""
    from .whatsnew import describe
    out, old = [], _noticed()
    for k in shown_now():
        if k in old:
            continue
        d = describe(main, k)
        if d is not None:
            out.append((k, d[0], d[1]))
    return out


def mark_noticed(keys) -> None:
    _machine().setValue(_NOTICED, json.dumps(sorted(_noticed() | set(keys))))


_KIND = {"lesson": "Lesson", "quest": "Quest", "guide": "Guide", "page": "Page", "control": "Tool", "lab": "Lab"}
_WHERE = {"lesson": "in Course", "quest": "on the start page", "guide": "under Help and on the start page",
          "page": "in the tabs along the top", "control": "in Newt", "lab": "in the Labs tab"}


def notice_text(items: list[tuple[str, str, str]]) -> tuple[str, str]:
    """(subject, body) for the newly opened things."""
    notes = V.live_notes()
    lines = []
    for k, kind, title in items:
        lines.append(f"- {_KIND.get(kind, kind.title())}: {title} ({_WHERE.get(kind, 'in Newt')})")
        if notes.get(k):
            lines.append(f"  {notes[k]}")
    one = len(items) == 1
    subject = f"New in Newt: {items[0][2]}" if one else f"New in Newt: {len(items)} things to try"
    body = ("Hi,\n\nThis is now open in Newt:\n\n" if one else "Hi,\n\nThese are now open in Newt:\n\n") \
        + "\n".join(lines) + \
        f"\n\nOpen Newt and {'it is' if one else 'they are'} also listed under What's New (the bell in the corner).\n" \
        f"Don't have Newt yet? Download it here: {RELEASES}\n\nQuestions? Reply to this email.\n"
    return subject, body


# -- who --------------------------------------------------------------------------------------
def recipients(r: dict, who: str, section: str, kind: str, me: str = "") -> list[tuple[str, dict]]:
    out = []
    for netid, p in sorted(r["people"].items()):
        if netid == me:
            continue
        if section and section not in p["sections"]:
            continue
        if who == "student" and p["role"] != "student":
            continue
        if who == "staff" and p["role"] == "student":
            continue
        if who == "new" and (p.get("mailed") or {}).get(kind):
            continue
        out.append((netid, p))
    return out


def mark_mailed(netids: list[str], kind: str, done) -> None:
    today = date.today().isoformat()

    def fn(r):
        for n in netids:
            if n in r["people"]:
                r["people"][n]["mailed"] = {**(r["people"][n].get("mailed") or {}), kind: today}
        return r
    roster.change(fn, done, f"Emailed ({kind}), from Newt")


def mailto_batches(netids: list[str], subject: str, body: str) -> tuple[list[str], bool]:
    """mailto: links, each short enough to open, and whether the body had to be left out (too long)."""
    head = f"mailto:?subject={quote(subject)}"
    tail = f"&body={quote(body)}"
    with_body = len(head) + len(tail) + 400 <= _URL_MAX
    fixed = len(head) + (len(tail) if with_body else 0) + len("&bcc=")
    batches, cur = [], []
    for n in netids:
        addr = quote(f"{n}@{DOMAIN}")
        if cur and fixed + sum(len(a) + 3 for a in cur) + len(addr) > _URL_MAX:
            batches.append(cur)
            cur = []
        cur.append(addr)
    if cur:
        batches.append(cur)
    return [f"{head}&bcc={'%2C'.join(b)}{tail if with_body else ''}" for b in batches], not with_body


# -- the card ---------------------------------------------------------------------------------
class EmailClass(QtWidgets.QWidget):
    """The Email the class card. set_list(r) after each read of the class list."""

    def __init__(self, main, card, label):
        super().__init__()
        self.main, self.r = main, roster.cached()
        self._items: list[tuple[str, str, str]] = []
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        c, cv = card("Email the class", f"An email to NetIDs on the class list (@{DOMAIN}). It opens in your own "
                                        "email app, addressed Bcc, for you to read and send.")
        sw = QtWidgets.QHBoxLayout()
        self.on = QtWidgets.QCheckBox("Content notices")
        self.on.setChecked(notices_on())
        self.on.toggled.connect(self._toggled)
        self.on_note = label("", "dim", True)
        sw.addWidget(self.on)
        sw.addWidget(self.on_note, 1)
        cv.addLayout(sw)

        row = QtWidgets.QHBoxLayout()
        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("Invite to Newt", "invite")
        self.kind.addItem("Newly opened content", "notice")
        self.who = QtWidgets.QComboBox()
        for k, t in WHO:
            self.who.addItem(t, k)
        self.section = QtWidgets.QComboBox()
        self.count = label("", "dim")
        for w in (QtWidgets.QLabel("Message"), self.kind, QtWidgets.QLabel("To"), self.who, self.section):
            row.addWidget(w)
        row.addWidget(self.count, 1)
        cv.addLayout(row)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["NetID", "Name", "Rank", "Sections", "Last emailed"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.table.setMinimumHeight(130)
        self.table.setMaximumHeight(200)
        cv.addWidget(self.table)

        srow = QtWidgets.QHBoxLayout()
        self.subject = QtWidgets.QLineEdit()
        srow.addWidget(QtWidgets.QLabel("Subject"))
        srow.addWidget(self.subject, 1)
        cv.addLayout(srow)
        self.body = QtWidgets.QPlainTextEdit()
        self.body.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        self.body.setMinimumHeight(240)
        cv.addWidget(self.body)

        foot = QtWidgets.QHBoxLayout()
        self.status = label("", "dim", True)
        foot.addWidget(self.status, 1)
        self.reset_b = QtWidgets.QPushButton("Reset text")
        self.reset_b.setToolTip("Put back Newt's own invite text")
        self.reset_b.clicked.connect(self._reset)
        ca = QtWidgets.QPushButton("Copy addresses")
        ca.clicked.connect(self._copy_addresses)
        cm = QtWidgets.QPushButton("Copy message")
        cm.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self._text()))
        self.open_b = QtWidgets.QPushButton("Open in email…")
        self.open_b.setDefault(True)
        self.open_b.clicked.connect(self._open)
        for b in (self.reset_b, ca, cm, self.open_b):
            foot.addWidget(b)
        cv.addLayout(foot)
        v.addWidget(c)

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.who.currentIndexChanged.connect(self._fill)
        self.section.currentIndexChanged.connect(self._fill)
        self.subject.textEdited.connect(self._keep_text)
        self.body.textChanged.connect(self._keep_text)
        self._toggled(self.on.isChecked(), save=False)
        self._kind_changed()

    # what the controls say
    def _k(self) -> str:
        return self.kind.currentData()

    def _toggled(self, on: bool, save: bool = True) -> None:
        if save:
            set_notices_on(on)
        self.on_note.setText("On: a Publish in What Students See that opens something offers the notice, filled in."
                             if on else "Off until the course opens: opening things in What Students See offers no email.")

    def show_notice(self) -> None:
        """Choose Newly opened content (the Publish offer brings you here)."""
        self.kind.setCurrentIndex(1)
        self._kind_changed()

    def _kind_changed(self) -> None:
        self._loading = True
        if self._k() == "invite":
            s = _machine()
            self.subject.setText(str(s.value(_SUBJECT, "") or INVITE_SUBJECT))
            self.body.setPlainText(str(s.value(_TEXT, "") or INVITE_TEXT))
            self.who.setItemText(0, "Not invited yet")
        else:
            self._items = newly_open(self.main)
            if self._items:
                subj, body = notice_text(self._items)
            else:
                subj, body = "", ""
            self.subject.setText(subj)
            self.body.setPlainText(body)
            self.who.setItemText(0, "Not sent a notice yet")
        self.reset_b.setVisible(self._k() == "invite")
        self._loading = False
        self._fill()

    def _text(self) -> str:
        """The message as it goes out: an invite to students ends with the join link that fits them
        (joinlink.py), unless its code is in the text already."""
        body = self.body.toPlainText()
        if self._k() != "invite" or self.who.currentData() == "staff":
            return body
        from . import joinlink
        section = self.section.currentData() or ""
        code = joinlink.code_for(section)
        return body if not code or code in body else body.rstrip("\n") + "\n" + joinlink.invite_lines(section)

    def _keep_text(self) -> None:
        if getattr(self, "_loading", False) or self._k() != "invite":
            return
        s = _machine()
        s.setValue(_SUBJECT, self.subject.text())
        s.setValue(_TEXT, self.body.toPlainText())

    def _reset(self) -> None:
        s = _machine()
        s.remove(_SUBJECT)
        s.remove(_TEXT)
        self._kind_changed()

    def set_list(self, r: dict) -> None:
        self.r = r
        keep = self.section.currentData()
        self.section.blockSignals(True)
        self.section.clear()
        self.section.addItem("All sections", "")
        for s in sorted({s for p in r["people"].values() for s in p["sections"]}):
            self.section.addItem(f"Section {s}", s)
        i = self.section.findData(keep)
        self.section.setCurrentIndex(max(i, 0))
        self.section.blockSignals(False)
        self._fill()

    def _who(self) -> list[tuple[str, dict]]:
        return recipients(self.r, self.who.currentData(), self.section.currentData() or "", self._k(),
                          getattr(self.main.settings, "user", ""))

    def _fill(self) -> None:
        if not hasattr(self, "table"):
            return
        ppl = self._who()
        k = self._k()
        self.count.setText(f"{len(ppl)} {'person' if len(ppl) == 1 else 'people'}")
        self.table.setRowCount(len(ppl))
        for i, (netid, p) in enumerate(ppl):
            when = (p.get("mailed") or {}).get(k, "—")
            for j, t in enumerate((netid, p.get("name", ""), roster.rank_name(p), " ".join(p["sections"]), when)):
                self.table.setItem(i, j, QtWidgets.QTableWidgetItem(t))
        self.table.resizeColumnsToContents()
        if k == "notice" and not self._items:
            self.status.setText("Nothing newly opened since the last notice.")
        elif not self.r["people"]:
            self.status.setText("No class list yet: upload one above.")
        else:
            self.status.setText("The join link is added below the text."
                                if self._text() != self.body.toPlainText() else "")
        self.open_b.setEnabled(bool(ppl) and bool(self.body.toPlainText().strip()))

    def _copy_addresses(self) -> None:
        QtWidgets.QApplication.clipboard().setText(", ".join(f"{n}@{DOMAIN}" for n, _ in self._who()))
        self.status.setText("Addresses copied.")

    def _open(self) -> None:
        ppl = [n for n, _ in self._who()]
        subject, body = self.subject.text().strip(), self._text()
        links, no_body = mailto_batches(ppl, subject, body)
        if no_body:
            QtWidgets.QApplication.clipboard().setText(body)
        for i, link in enumerate(links):
            if i:
                more = QtWidgets.QMessageBox.question(
                    self.window(), "Email the class", f"Email {i} of {len(links)} is open. Open the next?")
                if more != QtWidgets.QMessageBox.StandardButton.Yes:
                    links = links[:i]
                    break
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(link, QtCore.QUrl.ParsingMode.TolerantMode))
        if no_body:
            self.status.setText("The message is too long for an email link: it's copied, so paste it into the email.")
        sent = QtWidgets.QMessageBox.question(
            self.window(), "Email the class",
            f"Did it go out? Yes marks {len(ppl)} {'person' if len(ppl) == 1 else 'people'} as emailed today"
            + (" and counts what's listed as noticed." if self._k() == "notice" else "."))
        if sent != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        if self._k() == "notice":
            mark_noticed(k for k, _, _ in self._items)
        self.status.setText("Saving who was emailed…")
        mark_mailed(ppl, self._k(), self._marked)

    def _marked(self, r: dict) -> None:
        if "error" in r:
            self.status.setText(f"Couldn't save who was emailed: {r['error']}")
            return
        self.status.setText("Marked as emailed.")
        if self._k() == "notice":
            self._kind_changed()
        self.set_list(r)


def offer_notice(main, parent=None) -> None:
    """After a Publish (or at start, for a From-a-date day): if notices are on and something newly
    opened, offer to write the notice."""
    if not notices_on() or roster.role_of(main.settings) != "instructor":
        return
    items = newly_open(main)
    s = _machine()
    try:
        offered = set(json.loads(str(s.value(_OFFERED, "") or "[]")))
    except (ValueError, TypeError):
        offered = set()
    if not items or {k for k, _, _ in items} <= offered:
        return
    s.setValue(_OFFERED, json.dumps(sorted(offered | {k for k, _, _ in items})))
    names = ", ".join(t for _, _, t in items[:3]) + (f" and {len(items) - 3} more" if len(items) > 3 else "")
    ans = QtWidgets.QMessageBox.question(parent or main, "Content notices",
                                         f"Newly open for students: {names}.\n\nEmail the class about it?")
    if ans != QtWidgets.QMessageBox.StandardButton.Yes:
        return
    page = getattr(main, "instructor_page", None)
    if page is None:
        return
    main.tabs.show_tab("instructor")
    page.show_section("users")
    cl = getattr(page, "class_list", None)
    if cl is not None and getattr(cl, "mail", None) is not None:
        cl.mail.show_notice()
