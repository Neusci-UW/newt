"""A class join link: students open it, or type its code, and go on the class list themselves.

An instructor makes one in the Instructor tab's Users section (the Join link card), for a section or
for none. It looks like newt://join/4F2A-9C01, and an installed Newt opens it: the Mac app's
Info.plist (tools/make_mac_app.py) and the Windows installer (packaging/newt.iss) say newt: links
are Newt's. A student signed in with their NetID who opens it goes on the class list (roster.py) as
a student in the link's sections, with no Confirm from the instructor. Where a mail program won't
open the link, the same code is typed at Join a Class… in the student's card menu.

A link only ever gives student rank: anyone it is forwarded to can use it until it runs out (DAYS),
so instructors and TAs still go on the list by hand and get a setup code.

The live links are kept as join.json beside roster.json. They have their own file because a Newt
from before join links rewrites roster.json with only what it knows, and would drop them.

    codes   {code: {sections, until, by, at}}

The code is kept as it is, not hashed: the key that reads this file also writes the class list.
"""
from __future__ import annotations

import base64
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from pyqtgraph.Qt import QtCore, QtWidgets

from . import roster
from .users import is_netid

FILE = "join.json"
DAYS = 30
_CODE = re.compile(r"^(?:newt:(?://)?join/)?([0-9a-f]{4})-?([0-9a-f]{4})/?$", re.I)
_known: dict = {}                 # the links as last read: what an invite email adds (invite_lines)


def code_in(text: str) -> str:
    """The code in a link, or as typed ("newt://join/4f2a-9c01", "4F2A9C01" -> "4F2A-9C01"); "" if none."""
    m = _CODE.match((text or "").strip())
    return f"{m[1]}-{m[2]}".upper() if m else ""


def link_for(code: str) -> str:
    return f"newt://join/{code}"


def live(v: dict) -> bool:
    try:
        return datetime.fromisoformat(v.get("until", "")) > datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False


def _clean(j) -> dict:
    """The links that still work (one that ran out goes at the next write)."""
    codes = {}
    for code, v in ((j.get("codes") if isinstance(j, dict) else None) or {}).items():
        if code_in(code) == code and isinstance(v, dict) and live(v):
            codes[code] = {"sections": [str(x) for x in v.get("sections") or [] if str(x).strip()],
                           "until": v["until"], "by": str(v.get("by", "")), "at": str(v.get("at", ""))}
    return {"codes": codes}


# -- reading and writing the links (as roster.fetch and roster.change do the class list) -----------
def fetch(done) -> None:
    """The live links as GitHub has them now: done({codes, sha}) or {error}."""
    from .quizzes import SUGGEST_REPO
    token = roster._token()
    if not token:
        return done({"error": "this copy of Newt has no key for the class list"})

    def got(code, data, problem):
        global _known
        if code == 404:
            _known = {}
            return done({"codes": {}, "sha": ""})
        if code != 200 or not isinstance(data, dict):
            return done({"error": problem or roster._Net._say(code, data, SUGGEST_REPO)})
        try:
            j = _clean(json.loads(base64.b64decode(data.get("content", "")).decode("utf-8")))
        except (ValueError, TypeError):
            j = _clean({})
        _known = j["codes"]
        done({**j, "sha": data.get("sha", "")})
    roster._gh()._request("GET", f"/repos/{SUGGEST_REPO}/contents/{FILE}", token, None, got)


def _change(fn, done, message: str, tries: int = 5) -> None:
    """Read the links, fn(codes) changes them, write them back; again if another Newt wrote meanwhile."""
    from .quizzes import SUGGEST_REPO

    def got(j):
        if "error" in j:
            return done(j)
        codes = dict(j["codes"])
        fn(codes)
        body = {"message": message,
                "content": base64.b64encode((json.dumps({"codes": codes}, indent=1) + "\n")
                                            .encode("utf-8")).decode("ascii")}
        if j["sha"]:
            body["sha"] = j["sha"]

        def put(code, data, problem):
            global _known
            if code in (200, 201):
                _known = codes
                return done({"codes": codes})
            if code in (409, 422) and tries > 1:
                return QtCore.QTimer.singleShot(secrets.randbelow(1500) + 300,
                                                lambda: _change(fn, done, message, tries - 1))
            done({"error": problem or roster._Net._say(code, data, SUGGEST_REPO)})
        roster._gh()._request("PUT", f"/repos/{SUGGEST_REPO}/contents/{FILE}", roster._token(), body, put)
    fetch(got)


def make(sections: list[str], by: str, done) -> str:
    """A new link for these sections (none: no section), good for DAYS days. Returns its code."""
    code, now = roster.new_code(), datetime.now(timezone.utc)
    stamp = {"sections": sections, "until": (now + timedelta(days=DAYS)).isoformat(timespec="seconds"),
             "by": by, "at": now.isoformat(timespec="seconds")}
    _change(lambda codes: codes.__setitem__(code, stamp), done, f"A join link from {by}")
    return code


def end(code: str, done) -> None:
    """The link stops working; whoever used it stays on the class list."""
    _change(lambda codes: codes.pop(code, None), done, "A join link ended")


def join(netid: str, code: str, done) -> None:
    """This NetID onto the class list as a student in the link's sections: done({role, sections})
    or {error}. Never changes an instructor's or TA's line, and never lets a refused NetID in."""
    def got(j):
        if "error" in j:
            return done({"error": f"Newt couldn't reach the class list ({j['error']}). Try again when you're online."})
        v = j["codes"].get(code)
        if v is None:
            return done({"error": "That class code isn't right, or it has run out. Ask your instructor for a new link."})
        out = {}

        def fn(r):
            out.clear()
            if netid in r["refused"]:
                out["error"] = ("This NetID isn't confirmed for this course. If that's wrong, ask your "
                                "instructor to let you back in.")
                return r
            p = r["people"].setdefault(netid, {"role": "student", "sections": [], "name": ""})
            if p["role"] == "student":
                p["sections"] += [s for s in v["sections"] if s not in p["sections"]]
            r["unlisted"].pop(netid, None)
            out.update(role=p["role"], sections=list(p["sections"]))
            return r

        def saved(r):
            done({"error": f"That didn't save: {r['error']}"} if "error" in r else dict(out))
        roster.change(fn, saved, f"{netid} joined by a class link")
    fetch(got)


# -- the student's side --------------------------------------------------------------------------
def use(parent, settings, text: str) -> None:
    """Join whoever is signed in, with this link or code, and say how it went."""
    def say(words: str) -> None:
        QtWidgets.QMessageBox.information(parent, "Join a class", words)
    netid, code = getattr(settings, "user", ""), code_in(text)
    if not code:
        return say("That isn't a class link or code. A code looks like 4F2A-9C01.")
    if not is_netid(netid):
        return say("Sign in with your UW NetID first (Switch User… on your card), then open the link again.")
    if roster.role_of(settings) != "student":
        return say("You're on the class list already. A join link is for students.")

    def done(res):
        if "error" in res:
            return say(res["error"])
        if res["role"] != "student":
            return say("You're on the class list already. A join link is for students.")
        s = res["sections"]
        say("You're on the class list" + (f", in section{'s' * (len(s) > 1)} {', '.join(s)}" if s else "") + ".")
    join(netid, code, done)


def ask(parent, settings) -> None:
    """Join a Class… in the card menu: the link or its code, typed or pasted."""
    text, ok = QtWidgets.QInputDialog.getText(parent, "Join a class", "The link or class code from your instructor:")
    if ok and text.strip():
        use(parent, settings, text)


# -- the instructor's side -----------------------------------------------------------------------
def code_for(section: str) -> str:
    """The live link an invite to this section carries ("": all sections): that section's, else the
    one with no section. "" if there is none."""
    codes = {c: v for c, v in _known.items() if live(v)}
    for want in ([section] if section else []) + [""]:
        fits = [c for c, v in codes.items() if (want in v["sections"] if want else not v["sections"])]
        if fits:
            return max(fits, key=lambda c: codes[c]["until"])
    return ""


def invite_lines(section: str) -> str:
    """What an invite email adds below its text, or "" with no link for these people."""
    code = code_for(section)
    return "" if not code else (
        "\nJoin the class list: once Newt is installed and you're signed in, open this link:\n"
        f"   {link_for(code)}\n"
        "If the link doesn't open Newt, click your card at the top right of Newt, choose\n"
        f"Join a Class…, and type {code}\n")


def _what(v: dict) -> str:
    s = v["sections"]
    return f"Section{'s' * (len(s) > 1)} {', '.join(s)}" if s else "No section"


class JoinLinks(QtWidgets.QWidget):
    """The Join link card: the live links, each with Copy link and End, and a new one for the
    sections typed. changed(): after each read, so the Email the class card can say what it adds."""

    def __init__(self, main, card, label, changed=None):
        super().__init__()
        self.main, self.changed, self.codes = main, changed, dict(_known)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        c, cv = card("Join link", "Students open it once Newt is installed and they're signed in: they go on "
                                  "the class list as a student in its sections, with no Confirm from you. It "
                                  f"works for {DAYS} days, for anyone who has it, so it never gives TA or "
                                  "instructor rank. An invite email adds the link that fits who it goes to.")
        self.rows = QtWidgets.QVBoxLayout()
        self.rows.setSpacing(4)
        cv.addLayout(self.rows)
        row = QtWidgets.QHBoxLayout()
        self.status = label("", "dim", True)
        row.addWidget(self.status, 1)
        row.addWidget(QtWidgets.QLabel("Sections"))
        self.sections = QtWidgets.QLineEdit(placeholderText="e.g. AB (empty: no section)")
        self.sections.setFixedWidth(220)
        self.sections.returnPressed.connect(self._make)
        row.addWidget(self.sections)
        b = QtWidgets.QPushButton("Make a link")
        b.clicked.connect(self._make)
        row.addWidget(b)
        cv.addLayout(row)
        v.addWidget(c)
        self._fill()

    def refresh(self) -> None:
        fetch(self._got)

    def _got(self, j: dict) -> None:
        if "error" in j:
            self.status.setText(f"Couldn't read the join links: {j['error']}")
            return
        self.status.setText("")
        self.codes = j["codes"]
        self._fill()
        if self.changed:
            self.changed()

    def _fill(self) -> None:
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        if not self.codes:
            self.rows.addWidget(QtWidgets.QLabel("No join link yet.", objectName="dim"))
        for code, v in sorted(self.codes.items(), key=lambda cv: cv[1]["at"]):
            w = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            until = datetime.fromisoformat(v["until"]).astimezone()
            lab = QtWidgets.QLabel(f"<b>{_what(v)}</b> · {link_for(code)} · until {until.day} {until:%b}")
            lab.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            h.addWidget(lab, 1)
            for text, fn in (("Copy link", self._copy), ("End", self._end)):
                b = QtWidgets.QPushButton(text)
                b.clicked.connect(lambda _=False, c=code, fn=fn: fn(c))
                h.addWidget(b)
            self.rows.addWidget(w)

    def _make(self) -> None:
        sections = [x for x in self.sections.text().replace(",", " ").replace(";", " ").split() if x]
        self.status.setText("Making the link…")
        before = set(self.codes)

        def done(j):
            if "error" in j:
                self.status.setText(f"That didn't save: {j['error']}")
                return
            self.sections.clear()
            self._got(j)
            for code in set(j["codes"]) - before:      # the new one, ready to paste
                self._copy(code)
        make(sections, getattr(self.main.settings, "user", ""), done)

    def _copy(self, code: str) -> None:
        QtWidgets.QApplication.clipboard().setText(link_for(code))
        self.status.setText(f"{link_for(code)} is copied.")

    def _end(self, code: str) -> None:
        if QtWidgets.QMessageBox.question(
                self.window(), "Join link",
                f"End {link_for(code)}? Students who already used it stay on the class list.") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.status.setText("Ending the link…")

        def done(j):
            if "error" in j:
                self.status.setText(f"That didn't save: {j['error']}")
                return
            self._got(j)
            self.status.setText("The link is ended.")
        end(code, done)
