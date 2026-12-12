"""The quiz that ends each guide: where it is kept, who may change it, and how changes travel.

  lessons/quizzes/<guide>.json   the quiz, in Newt's copy of the lessons site. Publish puts it
                                 on the live site (LESSONS_REPO, which GitHub Pages serves), so
                                 every Newt reading the lessons live gets it the next time the
                                 guide opens; the guide pages themselves stay Newt's own.
  suggestions                    anyone can suggest a change to a question, or a new one. Each
                                 is an issue in a private repository (SUGGEST_REPO), sent with
                                 the key this copy of Newt was built with (app_token); only the
                                 instructor's Newt lists them, accepts or dismisses them.

The same repository takes Leave a suggestion here… (suggestions.py): a note from anywhere in
Newt, with a picture of the window (a file in the repository, as issues can't take pictures
through GitHub's API). The instructor reads both kinds in one list.

Publishing uses the instructor's own GitHub key (one that can write LESSONS_REPO), typed in
once, the first time they publish. The page side is web/static/guides/quiz.js, reached through
membranepage.LessonBridge. Nothing here waits on the network: each call answers through `done`,
on the event loop."""
from __future__ import annotations

import base64
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from pyqtgraph.Qt import QtCore

from .membranepage import LESSON_PAGES
from .users import is_admin

QUIZ_DIR = LESSON_PAGES / "quizzes"
LESSONS_REPO = "Neusci-UW/lessons"
SUGGEST_REPO = "Neusci-UW/newt-suggestions"
API = "https://api.github.com"
# The key suggestions are sent with: written beside the code by the release build (from the
# repository secret NEWT_SUGGEST_TOKEN); a lab computer can also be given one in its settings.
TOKEN_FILE = Path(__file__).with_name("suggest_token")
_NAME = re.compile(r"[a-z0-9-]{1,40}")
_ID = re.compile(r"q[0-9]{1,4}")
_SEE = re.compile(r"[A-Za-z0-9_-]{1,40}")
_LONG = 2000            # the most characters in any one text
_MARK = "newt-suggestion"
_TRACE = "newt-trace"   # an instructor's edit or answer, in a comment (the Edit Trace reads them)
ROSTER = "instructors.json"
# Leave a suggestion here…: what kind of suggestion it is
NOTE_KINDS = (("wrong", "Something’s wrong"), ("confusion", "Confusion point"), ("idea", "An idea"))


def app_token(settings) -> str:
    """The key this Newt sends suggestions with ("" if it has none)."""
    token = os.environ.get("NEWT_SUGGEST_TOKEN") or str(settings.value("suggest_token", "") or "")
    if not token:
        try:
            token = TOKEN_FILE.read_text(encoding="utf-8")
        except OSError:
            token = ""
    return token.strip()


def _text(v, empty: bool = False) -> bool:
    return isinstance(v, str) and len(v) <= _LONG and (empty or bool(v.strip()))


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check(quiz) -> tuple[dict | None, str]:
    """A quiz as it may be kept: (the quiz with only its known parts, "") or (None, what's wrong).
    quiz.js asks the same of a question before it lets Save or Publish go."""
    if not isinstance(quiz, dict) or not isinstance(quiz.get("questions"), list):
        return None, "that isn't a quiz"
    out, ids = [], set()
    for n, q in enumerate(quiz["questions"], 1):
        if not isinstance(q, dict):
            return None, f"question {n} isn't a question"
        qid = q.get("id")
        if not isinstance(qid, str) or not _ID.fullmatch(qid) or qid in ids:
            return None, f"question {n} needs an id of its own"
        ids.add(qid)
        if not _text(q.get("q")):
            return None, f"question {n} has no question"
        keep = {"id": qid, "q": q["q"].strip()}
        if "a" in q:
            a = q["a"]
            if not (isinstance(a, list) and 2 <= len(a) <= 8 and all(_text(x) for x in a)):
                return None, f"question {n} needs two to eight options, none of them empty"
            a = [x.strip() for x in a]
            if len(set(a)) != len(a):
                return None, f"question {n} has the same option twice"
            ok = q.get("ok")
            if not (isinstance(ok, int) and not isinstance(ok, bool) and 0 <= ok < len(a)):
                return None, f"question {n} needs its right option marked"
            keep.update(a=a, ok=ok)
        else:
            if not _number(q.get("num")):
                return None, f"question {n} needs a number for its answer"
            if not (_number(q.get("tol")) and q["tol"] >= 0):
                return None, f"question {n} needs how far off an answer can be and still count"
            keep.update(num=q["num"], tol=q["tol"])
            if _text(q.get("unit")):
                keep["unit"] = q["unit"].strip()
        if not (isinstance(q.get("see"), str) and _SEE.fullmatch(q["see"])):
            return None, f"question {n} needs the section a wrong answer is sent back to"
        if not _text(q.get("why")):
            return None, f"question {n} needs its explanation"
        keep.update(see=q["see"], why=q["why"].strip())
        out.append(keep)
    return {"guide": quiz.get("guide") if _text(quiz.get("guide")) else "", "questions": out}, ""


def file_text(name: str, quiz: dict) -> str:
    return json.dumps({"guide": f"{name}.html", "questions": quiz["questions"]}, ensure_ascii=False, indent=1) + "\n"


def load_local(name: str) -> dict | None:
    """This Newt's copy of a guide's quiz, if it has a sound one."""
    if not _NAME.fullmatch(name or ""):
        return None
    try:
        quiz, _ = check(json.loads((QUIZ_DIR / f"{name}.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    return quiz


def _quoted(part: dict) -> str:
    lines = [f"> {part.get('q', '')}"]
    lines += [f"> - {a}" for a in part.get("a") or []]
    if part.get("unit"):
        lines.append(f"> (in {part['unit']})")
    return "\n".join(lines)


def _age(iso: str) -> str:
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return ""
    days = (datetime.now(timezone.utc) - then).days
    return "today" if days < 1 else "yesterday" if days < 2 else f"{days} days ago" if days < 14 else f"{then.day} {then:%b}"


def hub(main) -> "QuizHub":
    """The window's one QuizHub, made the first time it is needed."""
    if getattr(main, "quizzes", None) is None:
        main.quizzes = QuizHub(main)
    return main.quizzes


def instructor_of(settings) -> str:
    """Which instructor is signed in (the name picked after the Instructor password), or ""."""
    return str(settings.value("instructor_name", "") or "") if is_admin(settings) else ""


def _key_name(settings) -> str:
    """Where this instructor's own GitHub key (for Publish) is kept on this computer."""
    who = re.sub(r"[^a-z0-9]+", "-", instructor_of(settings).lower()).strip("-")
    return f"github_token_{who}" if who else "github_token"


def quiz_changes(before: dict | None, after: dict) -> list:
    """What a publish changed, question by question: new, changed (before and after) or removed."""
    old = {q.get("id"): (i, q) for i, q in enumerate((before or {}).get("questions") or []) if isinstance(q, dict)}
    out, ids = [], set()
    for i, q in enumerate(after.get("questions") or []):
        ids.add(q.get("id"))
        if q.get("id") not in old:
            out.append({"what": "new", "n": i + 1, "after": q})
        elif old[q.get("id")][1] != q:
            out.append({"what": "changed", "n": i + 1, "before": old[q.get("id")][1], "after": q})
    out += [{"what": "removed", "n": i + 1, "before": q} for qid, (i, q) in old.items() if qid not in ids]
    return out


def _record(body: str, mark: str = _MARK):
    m = re.search(rf"<!-- {mark}\n(.*?)\n-->", body or "", re.S)
    try:
        rec = json.loads(m.group(1)) if m else None
    except ValueError:
        rec = None
    return rec if isinstance(rec, dict) else None


def _hidden(rec: dict, mark: str = _MARK) -> str:
    return f"<!-- {mark}\n" + json.dumps(rec, ensure_ascii=False).replace("-->", "--\\u003e") + "\n-->"


class QuizHub(QtCore.QObject):
    """The guides' quizzes and everyone's suggestions, for this window: one (hub())."""

    waiting = QtCore.pyqtSignal(str, int)     # a guide, and how many suggestions wait for it (the instructor's)

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.mode = "read"          # the guide drawer's Read · Suggest · Edit
        self.inbox_count = None     # suggestions waiting for the instructor, when last asked
        self._net = None

    # -- what the page asks first ---------------------------------------------------------------
    def source(self, name: str) -> dict:
        s = self.main.settings
        return {"live": bool(getattr(self.main, "lessons_live", False)), "local": load_local(name),
                "role": "instructor" if is_admin(s) else "student", "user": str(getattr(s, "user", "") or ""),
                "mode": self.mode, "suggest": bool(app_token(s))}

    def _admin(self) -> bool:
        return is_admin(self.main.settings)

    # -- the instructor's -----------------------------------------------------------------------
    def save(self, name: str, text: str) -> str:
        """Keep a quiz in this Newt's copy. "" when saved, otherwise what went wrong."""
        if not self._admin():
            return "only the instructor can change a quiz"
        if not _NAME.fullmatch(name or ""):
            return "that isn't a guide"
        try:
            quiz, problem = check(json.loads(text))
        except ValueError:
            return "that isn't a quiz"
        if problem:
            return problem
        try:
            QUIZ_DIR.mkdir(exist_ok=True)
            (QUIZ_DIR / f"{name}.json").write_text(file_text(name, quiz), encoding="utf-8")
        except OSError as e:
            return f"couldn't save it on this computer ({e.strerror or e})"
        return ""

    def set_token(self, token: str) -> str:
        if not self._admin():
            return "only the instructor publishes"
        token = (token or "").strip()
        if not re.fullmatch(r"(github_pat_|ghp_)[A-Za-z0-9_]{20,}", token):
            return "that doesn't look like a GitHub key (they start github_pat_ or ghp_)"
        self.main.settings.setValue(_key_name(self.main.settings), token)
        return ""

    def publish(self, name: str, text: str, accepted: list, done) -> None:
        """Save, then put the quiz on the live site, then close the suggestions taken into it and
        trace it: what changed, word by word, and which suggestions were taken in, and how.
        accepted: [{number, how, by, n}]."""
        problem = self.save(name, text)
        if problem:
            return done({"error": problem})
        token = str(self.main.settings.value(_key_name(self.main.settings), "") or "")
        before = None
        if not token:
            return done({"error": "token"})
        quiz = load_local(name)
        path = f"/repos/{LESSONS_REPO}/contents/quizzes/{name}.json"

        def put(code, data, problem):
            nonlocal before
            if code not in (200, 404):
                return done({"error": "token" if code == 401 else problem or self._say(code, data, LESSONS_REPO)})
            try:
                before = json.loads(base64.b64decode(data.get("content", "")).decode("utf-8")) if code == 200 else None
            except (ValueError, AttributeError, TypeError):
                before = None
            who = self.editor()
            body = {"message": f"Quiz for the {name} guide, from Newt" + (f" ({who})" if who != "Instructor" else ""),
                    "content": base64.b64encode(file_text(name, quiz).encode("utf-8")).decode("ascii")}
            if code == 200 and isinstance(data, dict) and data.get("sha"):
                body["sha"] = data["sha"]
            self._request("PUT", path, token, body, published)

        def published(code, data, problem):
            if code not in (200, 201):
                return done({"error": "token" if code == 401 else problem or self._say(code, data, LESSONS_REPO)})
            taken = [a for a in accepted or [] if isinstance(a, dict) and isinstance(a.get("number"), int)]
            for a in taken:
                self.close(a["number"], "completed", lambda _r: None)
            changes = quiz_changes(before, quiz)
            if changes or taken:
                rec = {"trace": "publish", "by": self.editor(), "guide": name, "changes": changes,
                       "taken": [{k: a.get(k) for k in ("number", "how", "by", "n")} for a in taken]}
                if len(json.dumps(rec)) > 50_000:          # a comment holds 65 536 characters
                    rec["changes"] = [{k: c[k] for k in ("what", "n")} for c in changes]
                words = f"{len(changes)} question{'s' * (len(changes) != 1)} changed" + (
                    f", {len(taken)} suggestion{'s' * (len(taken) != 1)} taken in" if taken else "")
                self.trace(rec, f"**{rec['by']}** published the **{name}** quiz: {words}.", None, lambda _r: None)
            done({"ok": True})

        self._request("GET", path, token, None, put)

    def publish_points(self, text: str, changes: list, done) -> None:
        """Put the points and rewards (pointsform.py) on the live site as points.json, where every Newt
        reading the lessons live fetches them, and trace what changed: changes [{what, from, to}]."""
        def traced():
            if changes:
                rec = {"trace": "points", "by": self.editor(), "changes": changes[:300]}
                n = len(changes)
                self.trace(rec, f"**{rec['by']}** published the points and rewards: {n} change{'s' * (n != 1)}.",
                           None, lambda _r: None)
        self._publish_file("points.json", text, "Points and rewards", traced, done)

    def publish_visibility(self, text: str, changes: list, done) -> None:
        """Put what students see (visibility.py) on the live site as visibility.json, which every Newt
        reads, and trace what changed: changes [{what, from, to}]."""
        def traced():
            if changes:
                rec = {"trace": "visibility", "by": self.editor(), "changes": changes[:300]}
                n = len(changes)
                self.trace(rec, f"**{rec['by']}** published what students see: {n} change{'s' * (n != 1)}.",
                           None, lambda _r: None)
        self._publish_file("visibility.json", text, "What students see", traced, done)

    def _publish_file(self, name: str, text: str, what: str, traced, done) -> None:
        """Put one file at the top of the live site (LESSONS_REPO) with the instructor's key."""
        if not self._admin():
            return done({"error": "only the instructor publishes"})
        token = str(self.main.settings.value(_key_name(self.main.settings), "") or "")
        if not token:
            return done({"error": "token"})
        path = f"/repos/{LESSONS_REPO}/contents/{name}"

        def put(code, data, problem):
            if code not in (200, 404):
                return done({"error": "token" if code == 401 else problem or self._say(code, data, LESSONS_REPO)})
            who = self.editor()
            body = {"message": f"{what}, from Newt" + (f" ({who})" if who != "Instructor" else ""),
                    "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}
            if code == 200 and isinstance(data, dict) and data.get("sha"):
                body["sha"] = data["sha"]
            self._request("PUT", path, token, body, published)

        def published(code, data, problem):
            if code not in (200, 201):
                return done({"error": "token" if code == 401 else problem or self._say(code, data, LESSONS_REPO)})
            traced()
            done({"ok": True})

        self._request("GET", path, token, None, put)

    def suggestions(self, name: str, done) -> None:
        """The suggestions waiting for one guide, oldest first."""
        token = app_token(self.main.settings)
        if not self._admin():
            return done({"error": "only the instructor sees suggestions"})
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})

        def got(code, data, problem):
            if code != 200 or not isinstance(data, list):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            items = []
            for issue in data:
                if not isinstance(issue, dict) or issue.get("pull_request") or not str(issue.get("title", "")).startswith(f"[{name}]"):
                    continue
                rec = _record(str(issue.get("body") or ""))
                if rec is None or not isinstance(rec.get("change"), dict):
                    continue
                items.append({"number": issue.get("number"), "qid": rec.get("qid"), "by": rec.get("by") or "someone",
                              "n": rec.get("n") if isinstance(rec.get("n"), int) else None,
                              "when": _age(str(issue.get("created_at", ""))), "why": rec.get("why") or "",
                              "base": rec.get("base") if isinstance(rec.get("base"), dict) else None,
                              "change": rec["change"]})
            items.reverse()
            self.waiting.emit(name, len(items))
            done({"items": items})

        self._request("GET", f"/repos/{SUGGEST_REPO}/issues?state=open&per_page=100&sort=created", token, None, got)

    def close(self, number: int, reason: str, done) -> None:
        """Take a suggestion off the list: "completed" (taken into the quiz) or "not_planned" (dismissed)."""
        token = app_token(self.main.settings)
        if not self._admin():
            return done({"error": "only the instructor answers suggestions"})
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})
        body = {"state": "closed", "state_reason": "completed" if reason == "completed" else "not_planned"}
        self._request("PATCH", f"/repos/{SUGGEST_REPO}/issues/{int(number)}", token, body,
                      lambda code, data, problem: done({"ok": True} if code == 200 else
                                                       {"error": problem or self._say(code, data, SUGGEST_REPO)}))

    def editor(self) -> str:
        """The name an edit is traced under."""
        return instructor_of(self.main.settings) or "Instructor"

    def answer(self, number: int, reason: str, how: str, about: dict, done) -> None:
        """Done or Dismiss, with how it was addressed: a comment on the suggestion (traced under
        the instructor's name), then the suggestion is closed. about: what the suggestion was."""
        token = app_token(self.main.settings)
        if not self._admin():
            return done({"error": "only the instructor answers suggestions"})
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})
        reason = "completed" if reason == "completed" else "not_planned"
        how = " ".join(str(how or "").split())[:_LONG]
        keep = ("kind", "type", "by", "text", "where", "picture", "guide", "qid", "n")
        rec = {"trace": "answer", "by": self.editor(), "number": int(number), "reason": reason, "how": how,
               "about": {k: about.get(k) for k in keep if isinstance(about, dict) and about.get(k) not in (None, "")}}
        verb = "Done" if reason == "completed" else "Dismissed"
        self.trace(rec, f"**{verb}** by {rec['by']}" + (f": {how}" if how else "."), int(number),
                   lambda r: done(r) if "error" in r else self.close(number, reason, done))

    def trace(self, rec: dict, words: str, number: int | None, done) -> None:
        """Add one entry to the trace: a comment on suggestion `number`, or on the Edit trace
        issue (made the first time). Comments are only added, so two instructors never overwrite each other."""
        token = app_token(self.main.settings)
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})
        body = words + "\n\n" + _hidden(rec, _TRACE)

        def post(n):
            if not n:
                return done({"error": "the edit trace couldn't be started on GitHub"})
            self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{int(n)}/comments", token, {"body": body},
                          lambda c, d, p: done({"ok": True} if c == 201 else {"error": p or self._say(c, d, SUGGEST_REPO)}))
        post(number) if number else self._trace_issue(token, post)

    def _trace_issue(self, token: str, done) -> None:
        """The Edit trace issue's number (kept in the roster file), made and closed the first time."""
        def roster(answer):
            if answer.get("trace"):
                return done(answer["trace"])
            if "error" in answer:
                return done(None)
            self._request("POST", f"/repos/{SUGGEST_REPO}/issues", token,
                          {"title": "[trace] Edit trace",
                           "body": "Every instructor's quiz edits, one comment each, written by Newt. "
                                   "Read them in Newt: the avatar menu, Edit Trace…"}, made)

        def made(code, data, problem):
            n = data.get("number") if code == 201 and isinstance(data, dict) else None
            if not n:
                return done(None)
            self._request("PATCH", f"/repos/{SUGGEST_REPO}/issues/{n}", token, {"state": "closed"}, lambda *_: None)
            self._change_roster(lambda r: r if r.get("trace") else {**r, "trace": n}, lambda _a: done(n))
        self.roster(roster)

    # -- the instructors ------------------------------------------------------------------------
    def roster(self, done) -> None:
        """The instructors, as every Newt sees them: {instructors: [{name, look}], trace, sha}."""
        token = app_token(self.main.settings)
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})

        def got(code, data, problem):
            if code == 404:
                return done({"instructors": [], "sha": ""})
            if code != 200 or not isinstance(data, dict):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            try:
                r = json.loads(base64.b64decode(data.get("content", "")).decode("utf-8"))
            except (ValueError, TypeError):
                r = {}
            r = r if isinstance(r, dict) else {}
            people = [p for p in r.get("instructors") or [] if isinstance(p, dict) and _text(p.get("name"))]
            done({**r, "instructors": people, "sha": data.get("sha", "")})
        self._request("GET", f"/repos/{SUGGEST_REPO}/contents/{ROSTER}", token, None, got)

    def _change_roster(self, change, done, tries: int = 3) -> None:
        """Read the roster, change it, write it back; again if someone else wrote it meanwhile."""
        token = app_token(self.main.settings)

        def got(r):
            if "error" in r:
                return done(r)
            sha = r.pop("sha", "")
            new = change(dict(r))
            if new == r:
                return done(new)
            body = {"message": "The instructors, from Newt",
                    "content": base64.b64encode((json.dumps(new, ensure_ascii=False, indent=1) + "\n").encode("utf-8")).decode("ascii")}
            if sha:
                body["sha"] = sha

            def put(code, data, problem):
                if code in (200, 201):
                    return done(new)
                if code in (409, 422) and tries > 1:
                    return self._change_roster(change, done, tries - 1)
                done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            self._request("PUT", f"/repos/{SUGGEST_REPO}/contents/{ROSTER}", token, body, put)
        self.roster(got)

    def add_instructor(self, name: str, look: dict, done) -> None:
        """Add me (or a new card for a name already there)."""
        if not self._admin():
            return done({"error": "only the instructor adds instructors"})
        name = " ".join(str(name or "").split())[:40]
        if not name:
            return done({"error": "Type your name first."})

        def change(r):
            people = [p for p in r.get("instructors", []) if p["name"].lower() != name.lower()]
            old = next((p for p in r.get("instructors", []) if p["name"].lower() == name.lower()), {})
            return {**r, "instructors": [*people, {**old, "name": old.get("name", name), "look": dict(look or {})}]}
        self._change_roster(change, done)

    def trace_list(self, page: int, done) -> None:
        """The trace, newest first, 100 comments a page: {entries: [...], more}."""
        token = app_token(self.main.settings)
        if not self._admin():
            return done({"error": "only instructors read the edit trace"})
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})

        def got(code, data, problem):
            if code != 200 or not isinstance(data, list):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            entries = []
            for c in data:
                rec = _record(str(c.get("body") or ""), _TRACE) if isinstance(c, dict) else None
                if rec and rec.get("trace") in ("publish", "points", "visibility", "answer") and _text(rec.get("by")):
                    entries.append({**rec, "at": str(c.get("created_at", "")), "url": c.get("html_url") or ""})
            done({"entries": entries, "more": len(data) == 100})
        self._request("GET", f"/repos/{SUGGEST_REPO}/issues/comments?sort=created&direction=desc&per_page=100"
                             f"&page={max(1, int(page))}", token, None, got)

    # -- anyone's -------------------------------------------------------------------------------
    def suggest(self, name: str, text: str, done) -> None:
        """Send a suggestion: {qid (None for a new question), n (its number on the page), base, change, why}."""
        token = app_token(self.main.settings)
        if not token:
            return done({"error": "Suggestions aren't set up in this copy of Newt."})
        if not _NAME.fullmatch(name or ""):
            return done({"error": "that isn't a guide"})
        try:
            s = json.loads(text)
        except ValueError:
            s = None
        if not isinstance(s, dict) or not isinstance(s.get("change"), dict):
            return done({"error": "that isn't a suggestion"})
        change, base = s["change"], s.get("base") if isinstance(s.get("base"), dict) else None
        qid = s.get("qid") if isinstance(s.get("qid"), str) and _ID.fullmatch(s["qid"]) else None
        if not _text(change.get("q")) or not all(_text(a) for a in change.get("a") or []) or not _text(s.get("why", ""), True):
            return done({"error": "the suggestion is empty, or too long"})
        who = str(getattr(self.main.settings, "user", "") or "someone")
        n = s.get("n") if isinstance(s.get("n"), int) else 0
        rec = {"guide": f"{name}.html", "qid": qid, "by": who, "why": s.get("why", ""), "base": base, "change": change}
        title = f"[{name}] " + (f"Question {n}" if qid else "A new question") + f", from {who}"
        body = "\n\n".join(x for x in (
            f"**From:** {who}  \n**Guide:** {name}.html" + (f", question {n}" if qid else ", a new question"),
            f"**Why:** {s['why']}" if s.get("why") else "",
            f"**As it was:**\n{_quoted(base)}" if base else "",
            f"**Suggested:**\n{_quoted(change)}",
            _hidden(rec)) if x)
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues", token, {"title": title[:200], "body": body},
                      lambda code, data, problem: done({"ok": True} if code == 201 else
                                                       {"error": problem or self._say(code, data, SUGGEST_REPO)}))

    def send_note(self, note: dict, png: bytes, done) -> None:
        """Leave a suggestion here…: put the picture in the repository, then open an issue with
        the note. note: {type, text, where, file}."""
        token = app_token(self.main.settings)
        if not token:
            return done({"error": "Suggestions aren't set up in this copy of Newt yet."})
        text = str(note.get("text") or "").strip()
        if not text or len(text) > 4 * _LONG:
            return done({"error": "Write the suggestion first." if not text else "That's too long for one suggestion."})
        from . import __version__
        who = str(getattr(self.main.settings, "user", "") or "a guest")
        now = datetime.now(timezone.utc)
        path = f"notes/{now:%Y-%m}/{now:%Y%m%d-%H%M%S}-{re.sub(r'[^a-z0-9]+', '-', who.lower()).strip('-') or 'guest'}-{os.urandom(2).hex()}.png"
        rec = {"note": True, "type": str(note.get("type") or ""), "by": who, "text": text,
               "where": str(note.get("where") or "")[:300], "file": str(note.get("file") or "")[:200],
               "version": __version__, "picture": path}
        kind = dict(NOTE_KINDS).get(rec["type"], "A suggestion")
        first = text.splitlines()[0]

        def issue(code, data, problem):
            if code not in (200, 201):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            body = "\n\n".join((
                f"**From:** {who}  \n**Where:** {rec['where']}" + (f"  \n**File:** {rec['file']}" if rec["file"] else "")
                + f"  \n**Newt:** {__version__}",
                f"**{kind}:** {text}",
                f"![The window, ringed where the suggestion was left](https://github.com/{SUGGEST_REPO}/blob/HEAD/{path}?raw=true)",
                _hidden(rec)))
            title = f"[newt] {kind}, from {who}: {first[:60]}" + ("…" if len(first) > 60 else "")
            self._request("POST", f"/repos/{SUGGEST_REPO}/issues", token, {"title": title[:200], "body": body},
                          lambda c, d, p: done({"ok": True} if c == 201 else {"error": p or self._say(c, d, SUGGEST_REPO)}))

        self._request("PUT", f"/repos/{SUGGEST_REPO}/contents/{path}", token,
                      {"message": f"The picture with a suggestion from {who}",
                       "content": base64.b64encode(png).decode("ascii")}, issue)

    def inbox(self, done) -> None:
        """Everything waiting for the instructor, newest first: notes from anywhere in Newt
        ("note") and the guides' quiz suggestions ("quiz")."""
        token = app_token(self.main.settings)
        if not self._admin():
            return done({"error": "only the instructor reads suggestions"})
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})

        def got(code, data, problem):
            if code != 200 or not isinstance(data, list):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            items = []
            for issue in data:
                if not isinstance(issue, dict) or issue.get("pull_request"):
                    continue
                rec = _record(str(issue.get("body") or ""))
                m = re.match(r"\[([a-z0-9-]{1,40})\]", str(issue.get("title", "")))
                if rec is None or not m:
                    continue
                item = {"number": issue.get("number"), "url": issue.get("html_url") or "",
                        "when": _age(str(issue.get("created_at", ""))), "by": str(rec.get("by") or "someone")}
                if m.group(1) == "newt" and rec.get("note"):
                    item.update(kind="note", type=str(rec.get("type") or ""), text=str(rec.get("text") or ""),
                                where=str(rec.get("where") or ""), file=str(rec.get("file") or ""),
                                version=str(rec.get("version") or ""), picture=str(rec.get("picture") or ""))
                elif isinstance(rec.get("change"), dict):
                    change = rec["change"]
                    item.update(kind="quiz", type="quiz", guide=m.group(1), qid=rec.get("qid"),
                                text=(str(rec.get("why") or "") + "\n\n" if rec.get("why") else "")
                                + "Suggested: " + str(change.get("q") or ""),
                                where=f"Guide: {m.group(1)}" + (f", question {issue.get('title', '').split('Question ')[-1].split(',')[0]}"
                                                                  if rec.get("qid") else ", a new question"),
                                file="", version="", picture="")
                else:
                    continue
                items.append(item)
            self.inbox_count = len(items)
            done({"items": items})

        self._request("GET", f"/repos/{SUGGEST_REPO}/issues?state=open&per_page=100&sort=created&direction=desc", token, None, got)

    def picture(self, path: str, done) -> None:
        """A note's picture, as PNG bytes (b"" if it can't be had)."""
        token = app_token(self.main.settings)
        if not (self._admin() and token and re.fullmatch(r"notes/[0-9-]+/[a-z0-9-]+\.png", path or "")):
            return done(b"")
        self._request("GET", f"/repos/{SUGGEST_REPO}/contents/{path}", token, None,
                      lambda code, data, problem: done(data if code == 200 and isinstance(data, bytes) else b""), raw=True)

    # -- GitHub ---------------------------------------------------------------------------------
    @staticmethod
    def _say(code: int, data, repo: str) -> str:
        if code == 401:
            return "GitHub refused the key: it may have expired"
        if code == 403:
            return f"GitHub refused: the key can't do that in {repo}"
        if code == 404:
            return f"GitHub can't find {repo}, or the key can't see it"
        message = data.get("message") if isinstance(data, dict) else ""
        return f"GitHub answered {code}" + (f": {message}" if message else "")

    def _request(self, method: str, path: str, token: str, body, done, raw: bool = False) -> None:
        """Ask GitHub; done(status, answer as JSON or None, a problem before any answer or "").
        raw: the answer is a file's bytes, as they are."""
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            return done(0, None, "this Newt can't reach the network")
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(API + path))
        req.setRawHeader(b"Accept", b"application/vnd.github.raw" if raw else b"application/vnd.github+json")
        req.setRawHeader(b"X-GitHub-Api-Version", b"2022-11-28")
        req.setRawHeader(b"User-Agent", b"Newt")
        req.setRawHeader(b"Authorization", b"Bearer " + token.encode("ascii", "ignore"))
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(15000)
        data = b""
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            req.setHeader(QtNetwork.QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        if method == "GET":
            reply = self._net.get(req)
        elif method == "POST":
            reply = self._net.post(req, data)
        elif method == "PUT":
            reply = self._net.put(req, data)
        else:
            reply = self._net.sendCustomRequest(req, method.encode("ascii"), data)

        def finished():
            reply.deleteLater()
            code = reply.attribute(QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
            data = bytes(reply.readAll())
            try:
                answer = data if raw else json.loads(data.decode("utf-8")) if data else None
            except ValueError:
                answer = None
            done(int(code), answer, "" if code else (reply.errorString() or "GitHub didn't answer"))

        reply.finished.connect(finished)
