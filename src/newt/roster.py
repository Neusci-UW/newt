"""The class list: every NetID's rank (instructor > TA > student) and sections, the same in every Newt.

An instructor uploads a CSV (netid, role, sections, and optionally name) from the Instructor tab's
Users section. It is kept as roster.json in the private suggestions repository (quizzes.SUGGEST_REPO),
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
def parse_csv(text: str) -> tuple[dict, list[str]]:
    """{netid: {role, sections, name}} from the CSV, and what couldn't be read (one line each)."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        return {}, ["The file is empty."]
    head = [h.strip().lower() for h in rows[0]]
    if "netid" not in head:
        return {}, ["The first row needs a netid column (and role, sections, name if you have them)."]
    col = {h: i for i, h in enumerate(head)}
    out, bad = {}, []
    for n, row in enumerate(rows[1:], start=2):
        cell = lambda h: row[col[h]].strip() if h in col and col[h] < len(row) else ""   # noqa: E731
        if not any(x.strip() for x in row):
            continue
        netid = tidy_netid(cell("netid"))
        role = (cell("role") or "student").lower().replace(".", "")
        role = {"teacher": "instructor", "teaching assistant": "ta"}.get(role, role)
        if not is_netid(netid):
            bad.append(f"Row {n}: “{cell('netid')}” isn't a NetID.")
            continue
        if role not in ROLES:
            bad.append(f"Row {n}: role “{cell('role')}” should be instructor, ta or student.")
            continue
        sections = [x for x in cell("sections").replace(",", " ").replace(";", " ").split() if x]
        out[netid] = {"role": role, "sections": sections, "name": cell("name")}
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
