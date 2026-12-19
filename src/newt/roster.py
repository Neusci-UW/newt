"""The class list: every NetID's rank (instructor > TA > student) and sections, the same in every Newt.

An instructor uploads a CSV (netid, role, sections, and optionally name), or adds, edits and removes
one person at a time, from the Instructor tab's Users section. It is kept as roster.json in the private suggestions repository (quizzes.SUGGEST_REPO),
read with the key every copy of Newt carries, and cached on each computer so sign-in works offline.

    people    {netid: {role, sections, name, pw, code, mailed}}
                mailed  {"invite"|"notice": day} the instructor last emailed them (classmail.py)
                pw    an instructor's or TA's own password, as a salted hash (never the password)
                code  a one-time setup code an instructor made for them (hashed, with a last day),
                      swapped for their own password at their first sign-in
    unlisted  {netid: {at}}         signed in but not on the list: waiting for the instructor
    refused   {netid: {by, at}}     the instructor said they aren't in the course: not let in

Anyone not on the list still uses Newt as a student; their Newt reports them once (unlisted) and
the instructor's bell says so, to confirm (they join the list as a student) or refuse.

The very first instructor: while the list has no instructor, this computer's old instructor
password (users.instructor_pw) makes whoever types it the first one.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from pyqtgraph.Qt import QtCore

from .users import APP, ORG, is_netid, tidy_netid

FILE = "roster.json"
ROLES = ("instructor", "ta", "student")
_CACHE = "roster_cache"           # a machine key (users.MACHINE): the list as last read
_REPORTED = "roster_reported"     # in the person's own settings: this NetID's Newt already said "not listed"
MIN_PW = 8
CODE_DAYS = 7


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(r) -> dict:
    r = r if isinstance(r, dict) else {}
    people = {k: v for k, v in (r.get("people") or {}).items() if is_netid(k) and isinstance(v, dict)}
    for p in people.values():
        p["role"] = p.get("role") if p.get("role") in ROLES else "student"
        p["sections"] = [str(x) for x in p.get("sections") or [] if str(x).strip()]
    return {"people": people,
            "unlisted": {k: v for k, v in (r.get("unlisted") or {}).items() if is_netid(k)},
            "refused": {k: v for k, v in (r.get("refused") or {}).items() if is_netid(k)}}


def cached() -> dict:
    try:
        return _clean(json.loads(str(QtCore.QSettings(ORG, APP).value(_CACHE, "") or "{}")))
    except ValueError:
        return _clean({})


def _keep(r: dict) -> None:
    s = QtCore.QSettings(ORG, APP)
    s.setValue(_CACHE, json.dumps(r, ensure_ascii=False))
    s.sync()


def entry(netid: str, r: dict | None = None) -> dict:
    """This NetID's line on the list ({} if it isn't on it)."""
    return (r or cached())["people"].get(netid or "", {})


def role_in(netid: str, r: dict | None = None) -> str:
    return entry(netid, r).get("role", "student")


def has_instructor(r: dict | None = None) -> bool:
    return any(p["role"] == "instructor" for p in (r or cached())["people"].values())


def role_of(settings) -> str:
    """Who is signed in: "instructor", "ta" or "student" (set at sign-in, once their password was right)."""
    return getattr(settings, "role", "student")


def rank_of(settings) -> str:
    """Whose rules this person follows in What Students See (visibility.py): "ta", "pf" (a rank
    typed PF or Peer facilitator), or "student"."""
    if role_of(settings) == "ta":
        return "ta"
    typed = "".join(ch for ch in str(entry(getattr(settings, "user", "")).get("rank") or "").lower() if ch.isalpha())
    return "pf" if typed in ("pf", "pfs", "peerfacilitator") else "student"


def is_ta(settings) -> bool:
    from . import visibility
    return role_of(settings) == "ta" and not visibility.preview


def is_staff(netid: str, r: dict | None = None) -> bool:
    return role_in(netid, r) in ("instructor", "ta")


# -- passwords and setup codes: only salted hashes are kept --------------------------------------
def _hash(pw: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000).hex()


def _hashed(pw: str) -> dict:
    salt = os.urandom(16)
    return {"salt": salt.hex(), "hash": _hash(pw, salt)}


def _matches(stored, pw: str) -> bool:
    try:
        return bool(stored) and hmac.compare_digest(_hash(pw, bytes.fromhex(stored["salt"])), stored["hash"])
    except (KeyError, TypeError, ValueError):
        return False


def needs_setup(netid: str, r: dict | None = None) -> bool:
    """On the list as instructor or TA, with no password of their own yet."""
    return is_staff(netid, r) and not entry(netid, r).get("pw")


def password_right(netid: str, pw: str, r: dict | None = None) -> bool:
    return _matches(entry(netid, r).get("pw"), pw)


def code_right(netid: str, code: str, r: dict | None = None) -> bool:
    c = entry(netid, r).get("code") or {}
    try:
        live = datetime.fromisoformat(c.get("until", "")) > datetime.now(timezone.utc)
    except ValueError:
        live = False
    return live and _matches(c, code.strip().upper())


def new_code() -> str:
    return "-".join(secrets.token_hex(2).upper() for _ in range(2))     # e.g. 4F2A-9C01


# -- reading and writing the list ----------------------------------------------------------------
class _Net(QtCore.QObject):
    """GitHub, asked the way quizzes.QuizHub asks it (its _request), without needing a window."""

    def __init__(self):
        super().__init__()
        self._net = None

    from .quizzes import QuizHub as _Q
    _request = _Q._request
    _say = staticmethod(_Q._say)
    del _Q


_net: _Net | None = None


def _gh() -> _Net:
    global _net
    if _net is None:
        _net = _Net()
    return _net


def _token() -> str:
    from .quizzes import app_token
    return app_token(QtCore.QSettings(ORG, APP))


def fetch(done) -> None:
    """The list as GitHub has it now (and cached): done({people, unlisted, refused, sha}) or {error}."""
    from .quizzes import SUGGEST_REPO
    token = _token()
    if not token:
        return done({"error": "this copy of Newt has no key for the class list"})

    def got(code, data, problem):
        if code == 404:
            r = _clean({})
            _keep(r)
            return done({**r, "sha": ""})
        if code != 200 or not isinstance(data, dict):
            return done({"error": problem or _Net._say(code, data, SUGGEST_REPO)})
        try:
            r = _clean(json.loads(base64.b64decode(data.get("content", "")).decode("utf-8")))
        except (ValueError, TypeError):
            r = _clean({})
        _keep(r)
        done({**r, "sha": data.get("sha", "")})
    _gh()._request("GET", f"/repos/{SUGGEST_REPO}/contents/{FILE}", token, None, got)


def change(fn, done, message: str = "The class list, from Newt", tries: int = 5) -> None:
    """Read the list, fn(list) -> new list, write it back; again if another Newt wrote it meanwhile."""
    from .quizzes import SUGGEST_REPO

    def got(r):
        if "error" in r:
            return done(r)
        sha = r.pop("sha", "")
        new = _clean(fn(json.loads(json.dumps(r))))
        if new == r:
            return done(new)
        body = {"message": message,
                "content": base64.b64encode((json.dumps(new, ensure_ascii=False, indent=1) + "\n")
                                            .encode("utf-8")).decode("ascii")}
        if sha:
            body["sha"] = sha

        def put(code, data, problem):
            if code in (200, 201):
                _keep(new)
                return done(new)
            if code in (409, 422) and tries > 1:
                return QtCore.QTimer.singleShot(secrets.randbelow(1500) + 300,
                                                lambda: change(fn, done, message, tries - 1))
            done({"error": problem or _Net._say(code, data, SUGGEST_REPO)})
        _gh()._request("PUT", f"/repos/{SUGGEST_REPO}/contents/{FILE}", _token(), body, put)
    fetch(got)


def set_password(netid: str, pw: str, done) -> None:
    """Their own password, in place of any setup code."""
    hashed = _hashed(pw)

    def fn(r):
        p = r["people"].get(netid)
        if p is not None:
            p["pw"] = hashed
            p.pop("code", None)
        return r
    change(fn, done, f"A password for {netid}")


def give_code(netid: str, done) -> str:
    """A one-time setup code for an instructor or TA on the list (their old password stops working)."""
    code = new_code()
    stamp = {**_hashed(code), "until": (datetime.now(timezone.utc) + timedelta(days=CODE_DAYS)).isoformat()}

    def fn(r):
        p = r["people"].get(netid)
        if p is not None:
            p["code"] = stamp
            p.pop("pw", None)
        return r
    change(fn, done, f"A setup code for {netid}")
    return code


def make_first(netid: str, pw: str, done) -> None:
    """While the list has no instructor: this NetID becomes the first, with this password."""
    hashed = _hashed(pw)

    def fn(r):
        if not has_instructor(r):
            r["people"][netid] = {**r["people"].get(netid, {}), "role": "instructor", "pw": hashed}
            r["unlisted"].pop(netid, None)
        return r
    change(fn, done, f"{netid}, the first instructor")


# -- the uploaded CSV --------------------------------------------------------------------------
# Other names a column may go by (the app itself says Rank), lower case with single spaces.
_HEADS = {"net id": "netid", "uw netid": "netid", "uw net id": "netid", "rank": "role", "section": "sections",
          "student name": "name", "full name": "name"}
_ORDER = ("netid", "role", "sections", "name")
_NO_NETID = "The first row needs a netid column (and role, sections, name if you have them)."


def _role(text: str) -> str:
    """A rank cell as a role: Instructor, T.A., Teaching assistant… (not always one of ROLES)."""
    t = text.strip().lower().replace(".", "")
    return {"teacher": "instructor", "teaching assistant": "ta"}.get(t, t)


def _ranked(rank: str) -> dict:
    """{role} for instructor, ta or student; any other rank is kept as typed ({role, rank}) and can do
    what a student can."""
    return {"role": rank} if rank in ROLES else {"role": "student", "rank": rank}


def rank_name(p: dict) -> str:
    """A person's rank as the class list shows it: Instructor, TA, Student, or their own rank as typed."""
    return str(p.get("rank") or {"instructor": "Instructor", "ta": "TA"}.get(p.get("role"), "Student"))


def _sections(text: str) -> list[str]:
    return text.replace(",", " ").replace(";", " ").split()


def parse_csv(text: str) -> tuple[dict, list[str]]:
    """{netid: {role, sections, name}} from the CSV, and what couldn't be read (one line each)."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        return {}, ["The file is empty."]
    head = [_HEADS.get(h, h) for h in (" ".join(h.lower().replace("_", " ").split()) for h in rows[0])]
    col = {h: i for i, h in reversed(list(enumerate(head))) if h in _ORDER}
    body = list(enumerate(rows[1:], start=2))
    if not col and len(rows[0]) > 1 and is_netid(tidy_netid(rows[0][0])) and _role(rows[0][1]) in ROLES:
        body = list(enumerate(rows, start=1))            # no header row: the first row is already a person
    # A column whose heading we don't know is read by its place: netid, rank, sections, name. Rank and
    # sections only when what's in the column looks like them, so an email or major column isn't taken.
    free = lambda i: i not in col.values()   # noqa: E731
    down = lambda i: [r[i].strip() for _, r in body if i < len(r) and r[i].strip()]   # noqa: E731
    guessed = "netid" not in col and free(0)
    if guessed:
        col["netid"] = 0
    if "netid" not in col:
        return {}, [_NO_NETID]
    if "role" not in col and col["netid"] == 0 and free(1) and down(1) and all(_role(v) in ROLES for v in down(1)):
        col["role"] = 1
    if col["netid"] == 0 and col.get("role") == 1:       # in the usual order so far: the rest follow it
        if "sections" not in col and free(2) and all(len(s) <= 4 and s.isalnum()
                                                     for v in down(2) for s in _sections(v)):
            col["sections"] = 2
        if "name" not in col and free(3):
            col["name"] = 3
    out, bad = {}, []
    for n, row in body:
        cell = lambda h: row[col[h]].strip() if h in col and col[h] < len(row) else ""   # noqa: E731
        if not any(x.strip() for x in row):
            continue
        netid = tidy_netid(cell("netid"))
        role = _role(cell("role") or "student")
        if not is_netid(netid):
            bad.append(f"Row {n}: “{cell('netid')}” isn't a NetID.")
            continue
        out[netid] = {**_ranked(role if role in ROLES else " ".join(cell("role").split())),
                      "sections": _sections(cell("sections")), "name": cell("name")}
    if guessed and not out:
        return {}, [_NO_NETID]
    return out, bad


def upload(people: dict, me: str, done) -> None:
    """The new list in place of the old. Passwords and codes stay with those still on it as staff,
    and you can't take yourself off as instructor."""
    def fn(r):
        new = {}
        for netid, p in people.items():
            old = r["people"].get(netid, {})
            keep = {k: old[k] for k in ("pw", "code") if k in old and p["role"] != "student"}
            if old.get("mailed"):
                keep["mailed"] = old["mailed"]           # who was emailed (classmail.py)
            new[netid] = {**p, **keep}
        if me and new.get(me, {}).get("role") != "instructor" and r["people"].get(me, {}).get("role") == "instructor":
            new[me] = {**new.get(me, {}), **r["people"][me], "role": "instructor"}
        r["people"] = new
        r["unlisted"] = {k: v for k, v in r["unlisted"].items() if k not in new}
        r["refused"] = {k: v for k, v in r["refused"].items() if k not in new}
        return r
    change(fn, done, "A new class list, from Newt")


# -- one person at a time ------------------------------------------------------------------------
def set_person(netid: str, role: str, sections: list[str], name: str, me: str, done) -> None:
    """Put this NetID on the list, or change its line (role: instructor, ta, student, or a rank of
    your own). As in an upload: someone made a student loses their password, and you stay an instructor."""
    def fn(r):
        old = {k: v for k, v in r["people"].get(netid, {}).items() if k != "rank"}
        p = {**old, **_ranked("instructor" if netid == me and old.get("role") == "instructor" else role),
             "sections": sections, "name": name}
        if p["role"] == "student":
            p.pop("pw", None)
            p.pop("code", None)
        r["people"][netid] = p
        r["unlisted"].pop(netid, None)
        r["refused"].pop(netid, None)
        return r
    change(fn, done, f"{netid} on the class list")


def remove_people(netids: list[str], me: str, done) -> None:
    """Off the list, in one save (never yourself)."""
    gone = [n for n in netids if n != me]

    def fn(r):
        for n in gone:
            r["people"].pop(n, None)
        return r
    change(fn, done, f"{gone[0]} off the class list" if len(gone) == 1 else f"{len(gone)} off the class list")


def clear(me: str, done) -> None:
    """Everyone off the list but you."""
    def fn(r):
        r["people"] = {k: v for k, v in r["people"].items() if k == me}
        return r
    change(fn, done, "The class list cleared")


# -- NetIDs not on the list ----------------------------------------------------------------------
def report_unlisted(settings) -> None:
    """Once per NetID: if the list exists and this student isn't on it, tell the instructor."""
    netid = getattr(settings, "user", "")
    if not is_netid(netid) or settings.value(_REPORTED, False, type=bool):
        return

    def got(r):
        if "error" in r or not r["people"] or netid in r["people"] or netid in r["refused"]:
            return
        if netid in r["unlisted"]:
            settings.setValue(_REPORTED, True)
            return

        def fn(cur):
            if netid not in cur["people"] and netid not in cur["refused"]:
                cur["unlisted"].setdefault(netid, {"at": _now()})
            return cur

        def done(res):
            if "error" not in res:
                settings.setValue(_REPORTED, True)
        change(fn, done, f"{netid} isn't on the class list")
    fetch(got)


def confirm(netid: str, done) -> None:
    """Yes, in the course: on the list as a student."""
    def fn(r):
        r["unlisted"].pop(netid, None)
        r["refused"].pop(netid, None)
        r["people"].setdefault(netid, {"role": "student", "sections": [], "name": ""})
        return r
    change(fn, done, f"{netid} confirmed")


def refuse(netid: str, by: str, done) -> None:
    """Not in the course: their next sign-in is turned away."""
    def fn(r):
        r["unlisted"].pop(netid, None)
        r["people"].pop(netid, None)
        r["refused"][netid] = {"by": by, "at": _now()}
        return r
    change(fn, done, f"{netid} refused")


def let_back(netid: str, done) -> None:
    def fn(r):
        r["refused"].pop(netid, None)
        return r
    change(fn, done, f"{netid} let back in")
