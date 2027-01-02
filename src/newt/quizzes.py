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
lessonpage.LessonBridge. Nothing here waits on the network: each call answers through `done`,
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

from .lessonpage import LESSON_PAGES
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
_REPLY = "newt-reply"   # the instructor's reply to the student, in a comment (the student's Newt reads it)
_QUESTION = "newt-question"   # a student's question (Questions and answers: questions.py), in the issue
_ANSWER = "newt-answer"       # an answer to it, in a comment of its own, read by every Newt
_METOO = "newt-metoo"         # I have this question too (or taking it back), one comment each press
_HIDDEN = "newt-hidden"       # why an instructor hid a question (or, with "answer", one student answer)
STAFF = ("instructor", "ta")  # the roles whose answer counts as the answer; any other is a student's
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


def answerer_role(settings) -> str:
    """Who may answer students' questions, and the badge shown with the answer: "instructor" or "ta"
    (from the class list, roster.role_of), or "" for students and while previewing as a student."""
    from . import roster, visibility
    if visibility.preview:
        return ""
    role = roster.role_of(settings)
    return role if role in ("instructor", "ta") else ""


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
        from . import publishqueue
        queued = publishqueue.text_of(f"quiz:{name}") is not None      # the instructor sees their queued quiz
        return {"live": bool(getattr(self.main, "lessons_live", False)) and not queued, "local": load_local(name),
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
        from . import visibility
        if not (self._admin() or visibility.may_set()):
            return "only the instructor publishes"
        token = (token or "").strip()
        if not re.fullmatch(r"(github_pat_|ghp_)[A-Za-z0-9_]{20,}", token):
            return "that doesn't look like a GitHub key (they start github_pat_ or ghp_)"
        self.main.settings.setValue(_key_name(self.main.settings), token)
        return ""

    def publish(self, name: str, text: str, accepted: list, done) -> None:
        """Save, then put the quiz on the live site, then close the suggestions taken into it and
        trace it: what changed, word by word, and which suggestions were taken in, and how.
        accepted: [{number, how, by, n, reply}]."""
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
            for a in taken:                    # the reply to the student first, then closed as done
                self.reply_then(a["number"], str(a.get("by") or ""), str(a.get("reply") or ""),
                                lambda n=a["number"]: self.close(n, "completed", lambda _r: None), lambda _r: None)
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
        from . import visibility
        self._publish_file("visibility.json", text, "What students see", traced, done, allowed=visibility.may_set())

    def publish_defaults(self, page: str, text: str, done) -> None:
        """Put a lesson page's class defaults (its starting settings, lessons/floatbar.js) on the live
        site as defaults/<page>.json, which every copy reads when it opens the page."""
        if not re.fullmatch(r"[a-z0-9_-]{1,64}", page or ""):
            return done({"error": "that isn't a lesson page"})
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not (isinstance(data, dict) and data.get("newt") == "defaults" and isinstance(data.get("values"), dict)):
            return done({"error": "those aren't lesson settings"})
        text = json.dumps({"newt": "defaults", "values": data["values"]}, indent=1, ensure_ascii=False) + "\n"

        def traced():
            rec = {"trace": "defaults", "by": self.editor(), "page": page}
            self.trace(rec, f"**{rec['by']}** published the class defaults for **{page}**.", None, lambda _r: None)
        self._publish_file(f"defaults/{page}.json", text, f"Class defaults for {page}", traced, done)

    def publish_page(self, file: str, text: str, edits: int, done, base: str | None = None,
                     note: str = "") -> None:
        """Put a lesson page, its words changed with Edit text, on the live site as <file>.html, or the words
        of its quest's steps as quests/<page>.js. With `base` (the file as it was before the edits), only if
        the live one still reads so."""
        if not re.fullmatch(r"(?:quests/[A-Za-z0-9_-]{1,64}\.js|[A-Za-z0-9_-]{1,64}\.html)", file or ""):
            return done({"error": "that isn't a lesson page"})

        def traced():
            rec = {"trace": "page", "by": self.editor(), "page": file, "edits": edits}
            self.trace(rec, f"**{rec['by']}** published the text of **{file}**"
                       + (f": {edits} edit{'s' * (edits != 1)}." if edits else "."), None, lambda _r: None)
        self._publish_file(file, text, note or f"Text of {file}", traced, done, base)

    def page_history(self, file: str, done) -> None:
        """The versions of a page of the live site, newest first: {"versions": [{sha, when, what}]}."""
        def got(code, data, problem):
            if code != 200 or not isinstance(data, list):
                return done({"error": problem or self._say(code, data, LESSONS_REPO)})
            done({"versions": [{"sha": c["sha"], "when": c["commit"]["committer"]["date"], "what": c["commit"]["message"]}
                               for c in data]})
        self._request("GET", f"/repos/{LESSONS_REPO}/commits?path={file}&per_page=100", "", None, got)

    def page_version(self, file: str, sha: str, done) -> None:
        """A page of the live site as it was at one of its versions: {"text"}."""
        def got(code, data, problem):
            if code != 200 or not isinstance(data, bytes):
                return done({"error": problem or self._say(code, data, LESSONS_REPO)})
            done({"text": data.decode("utf-8", "replace")})
        self._request("GET", f"/repos/{LESSONS_REPO}/contents/{file}?ref={sha}", "", None, got, raw=True)

    def _publish_file(self, name: str, text: str, what: str, traced, done, base: str | None = None,
                      allowed: bool = False) -> None:
        """Put one file at the top of the live site (LESSONS_REPO) with the instructor's key. `allowed`: also
        when the instructor isn't signed in (the development branch's What Students See)."""
        if not (self._admin() or allowed):
            return done({"error": "only the instructor publishes"})
        token = str(self.main.settings.value(_key_name(self.main.settings), "") or "")
        if not token:
            return done({"error": "token"})
        path = f"/repos/{LESSONS_REPO}/contents/{name}"

        def put(code, data, problem):
            if code not in (200, 404):
                return done({"error": "token" if code == 401 else problem or self._say(code, data, LESSONS_REPO)})
            if code == 200 and base is not None:
                try:
                    there = base64.b64decode(data["content"]).decode("utf-8")
                except (KeyError, TypeError, ValueError):
                    there = None
                same = lambda t: t.replace("\r\n", "\n")
                if there is None or same(there) not in (same(base), same(text)):
                    return done({"error": "the live page has changed since this edit began. Publish all replaces it with yours"})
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
        """The name an edit or an answer is traced under: the instructor's, or a TA's from the class list."""
        name = instructor_of(self.main.settings)
        if not name and answerer_role(self.main.settings) == "ta":
            from . import roster
            who = str(getattr(self.main.settings, "user", "") or "")
            name = str(roster.entry(who).get("name") or who)
        if not name and not self._admin():       # the development branch, whoever is signed in
            name = str(getattr(self.main.settings, "user", "") or "")
        return name or "Instructor"

    def answer(self, number: int, reason: str, how: str, about: dict, done, reply: str = "") -> None:
        """Done or Dismiss: a comment on the suggestion (traced under the instructor's name; how it
        was addressed, or else the reply), the reply to the student (a comment of its own, which the
        student's Newt reads: mine()), and the closing, all sent at once. about: what the suggestion was."""
        token = app_token(self.main.settings)
        if not self._admin():
            return done({"error": "only the instructor answers suggestions"})
        if not token:
            return done({"error": "suggestions aren't set up in this copy of Newt"})
        reason = "completed" if reason == "completed" else "not_planned"
        reply = str(reply or "").strip()[:_LONG]
        how = " ".join(str(how or reply or "").split())[:_LONG]      # the reply is what the Edit Trace shows
        keep = ("kind", "type", "by", "text", "where", "picture", "guide", "qid", "n")
        rec = {"trace": "answer", "by": self.editor(), "number": int(number), "reason": reason, "how": how,
               "about": {k: about.get(k) for k in keep if isinstance(about, dict) and about.get(k) not in (None, "")}}
        verb = "Done" if reason == "completed" else "Dismissed"
        student = str(about.get("by") or "the student") if isinstance(about, dict) else "the student"
        one = self._together(3, done)       # trace, reply and closing don't wait on each other
        self.trace(rec, f"**{verb}** by {rec['by']}" + (f": {how}" if how else "."), int(number), one)
        self.reply_then(number, student, reply, lambda: one({"ok": True}), one)
        self.close(number, reason, one)

    def reply_then(self, number: int, student: str, reply: str, then, failed) -> None:
        """Post the instructor's reply to the student on suggestion number (a comment the student's
        Newt reads: mine()), then then(); no reply goes straight on. failed({error}) if GitHub refuses."""
        reply = str(reply or "").strip()[:_LONG]
        if not reply:
            return then()
        body = f"**Reply to {student or 'the student'}:** {reply}\n\n" + _hidden({"reply": reply, "by": self.editor()}, _REPLY)
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{int(number)}/comments", app_token(self.main.settings),
                      {"body": body}, lambda c, d, p: then() if c == 201
                      else failed({"error": p or self._say(c, d, SUGGEST_REPO)}))

    def mine(self, done) -> None:
        """This user's own suggestions (notes and quiz suggestions), newest first, each with its
        state (open, completed, not_planned) and the instructor's replies: done({items}) or done({error})."""
        token = app_token(self.main.settings)
        who = str(getattr(self.main.settings, "user", "") or "")
        if not token or not who:
            return done({"error": "suggestions aren't set up in this copy of Newt" if not token else "no one is signed in"})
        from urllib.parse import quote
        q = quote(f'repo:{SUGGEST_REPO} is:issue "{who}" in:body', safe="")

        def got(code, data, problem):
            found = data.get("items") if code == 200 and isinstance(data, dict) else None
            if not isinstance(found, list):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            items = []
            for issue in found:
                rec = _record(str(issue.get("body") or "")) if isinstance(issue, dict) else None
                m = re.match(r"\[([a-z0-9-]{1,40})\]", str(issue.get("title", ""))) if rec else None
                if not m or str(rec.get("by") or "") != who:
                    continue
                item = {"number": issue.get("number"), "when": _age(str(issue.get("created_at", ""))),
                        "state": "open" if issue.get("state") == "open" else (issue.get("state_reason") or "completed"),
                        "comments": int(issue.get("comments") or 0), "replies": []}
                if m.group(1) == "newt" and rec.get("note"):
                    item.update(type=str(rec.get("type") or ""), text=str(rec.get("text") or ""),
                                where=str(rec.get("where") or ""), picture=str(rec.get("picture") or ""))
                elif isinstance(rec.get("change"), dict):
                    item.update(type="quiz", text=str(rec.get("why") or "") or "Suggested: " + str(rec["change"].get("q") or ""),
                                where=f"Guide: {m.group(1)}", picture="")
                else:
                    continue
                items.append(item)
            self._mine_pictures = {i["picture"] for i in items if i["picture"]}
            ask = [i for i in items if i["comments"]]
            left = [len(ask)]
            if not ask:
                return done({"items": items})

            def comments(item):
                def back(code, data, problem):
                    for c in data if code == 200 and isinstance(data, list) else []:
                        r = _record(str(c.get("body") or ""), _REPLY) if isinstance(c, dict) else None
                        if r and r.get("reply"):
                            item["replies"].append({"id": c.get("id"), "text": str(r["reply"]),
                                                    "by": str(r.get("by") or "The instructor")})
                    left[0] -= 1
                    if not left[0]:
                        done({"items": items})
                return back
            for i in ask:
                self._request("GET", f"/repos/{SUGGEST_REPO}/issues/{int(i['number'])}/comments?per_page=100", token, None, comments(i))

        self._request("GET", f"/search/issues?q={q}&sort=created&order=desc&per_page=100", token, None, got)

    @staticmethod
    def _together(n: int, done):
        """For n requests sent at once: the callback each calls with {ok} or {error}; done() once, after
        the last, with the first error or {ok}. Codes from _request count as ok when 200 or 201."""
        left, errors = [n], []

        def one(*r):
            r = r[0] if len(r) == 1 else ({"ok": True} if r[0] in (200, 201) else {"error": r[2] or f"GitHub answered {r[0]}"})
            if isinstance(r, dict) and "error" in r:
                errors.append(r)
            left[0] -= 1
            if not left[0]:
                done(errors[0] if errors else {"ok": True})
        return one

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
                                   "Read them in Newt: the Instructor tab, Edit Trace"}, made)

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
                if rec and rec.get("trace") in ("publish", "points", "visibility", "answer", "question") and _text(rec.get("by")):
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

    def inbox(self, done, state: str = "open") -> None:
        """Everything waiting for the instructor, newest first: notes from anywhere in Newt
        ("note") and the guides' quiz suggestions ("quiz"). state="closed": the ones already answered
        instead, most recently closed first (the latest 100), each with its state (completed or
        not_planned), when it was closed, who answered it and how (the trace), and the replies sent."""
        closed = state == "closed"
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
                if closed:
                    item.update(state=issue.get("state_reason") or "completed", closed=_age(str(issue.get("closed_at", ""))),
                                closed_at=str(issue.get("closed_at") or ""), comments=int(issue.get("comments") or 0),
                                replies=[], answer=None)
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
            if not closed:
                self.inbox_count = len(items)
                return done({"items": items})
            items.sort(key=lambda i: i["closed_at"], reverse=True)
            self._answers(items, token, done)

        self._request("GET", f"/repos/{SUGGEST_REPO}/issues?state={'closed' if closed else 'open'}&per_page=100"
                      f"&sort={'updated' if closed else 'created'}&direction=desc", token, None, got)

    def _answers(self, items: list, token: str, done) -> None:
        """Fill in each answered suggestion's replies and its trace (who answered, and how) from its
        comments, then done({items}); a suggestion whose comments can't be read keeps none."""
        ask = [i for i in items if i["comments"]]
        left = [len(ask)]
        if not ask:
            return done({"items": items})

        def comments(item):
            def back(code, data, problem):
                for c in data if code == 200 and isinstance(data, list) else []:
                    if not isinstance(c, dict):
                        continue
                    body = str(c.get("body") or "")
                    r = _record(body, _REPLY)
                    if r and r.get("reply"):
                        item["replies"].append({"text": str(r["reply"]), "by": str(r.get("by") or "The instructor"),
                                                "when": _age(str(c.get("created_at", "")))})
                    t = _record(body, _TRACE)
                    if t and t.get("trace") == "answer":
                        item["answer"] = {"by": str(t.get("by") or ""), "how": str(t.get("how") or "")}
                left[0] -= 1
                if not left[0]:
                    done({"items": items})
            return back
        for i in ask:
            self._request("GET", f"/repos/{SUGGEST_REPO}/issues/{int(i['number'])}/comments?per_page=100", token, None, comments(i))

    # -- Questions and answers (questions.py) ----------------------------------------------------
    def ask(self, text: str, where: str, named: bool, done) -> None:
        """Ask a question every student can read: an issue "[qa] …". named: whether other students
        see the NetID (instructors always do)."""
        token = app_token(self.main.settings)
        who = str(getattr(self.main.settings, "user", "") or "")
        if not token:
            return done({"error": "Questions aren't set up in this copy of Newt yet."})
        text = str(text or "").strip()
        if not text or len(text) > _LONG:
            return done({"error": "Write the question first." if not text else "That's too long for one question."})
        from . import __version__
        where = str(where or "")[:200]
        rec = {"question": text, "by": who, "named": bool(named), "where": where, "version": __version__}
        first = text.splitlines()[0]
        title = f"[qa] {where}: {first[:70]}" + ("…" if len(first) > 70 else "")
        body = "\n\n".join((f"**From:** {who}" + ("" if named else " (other students see “A student”)")
                             + f"  \n**Where:** {where}  \n**Newt:** {__version__}",
                             f"**Question:** {text}", _hidden(rec, _QUESTION)))
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues", token, {"title": title[:200], "body": body},
                      lambda c, d, p: done({"ok": True, "number": d.get("number")} if c == 201 and isinstance(d, dict)
                                           else {"error": p or self._say(c, d, SUGGEST_REPO)}))

    def questions(self, done, page: int = 1, found: list | None = None) -> None:
        """Every question, newest first, with its answers and how many have it too:
        done({items}) or done({error}). The asker's NetID is left out ("") for other students
        unless they chose to show it. Also kept as self.qa_items."""
        token = app_token(self.main.settings)
        if not token:
            return done({"error": "questions aren't set up in this copy of Newt"})
        found = [] if found is None else found

        def got(code, data, problem):
            if code != 200 or not isinstance(data, list):
                return done({"error": problem or self._say(code, data, SUGGEST_REPO)})
            found.extend(i for i in data if isinstance(i, dict) and not i.get("pull_request")
                         and str(i.get("title", "")).startswith("[qa]"))
            if len(data) == 100 and page < 10:
                return self.questions(done, page + 1, found)
            self._question_items(found, token, done)
        self._request("GET", f"/repos/{SUGGEST_REPO}/issues?state=all&per_page=100&sort=created&direction=desc"
                             f"&page={page}", token, None, got)

    def _question_items(self, issues: list, token: str, done) -> None:
        me = str(getattr(self.main.settings, "user", "") or "")
        answerer = bool(answerer_role(self.main.settings))
        items = []
        for issue in issues:
            rec = _record(str(issue.get("body") or ""), _QUESTION)
            if not rec or not _text(rec.get("question")):
                continue
            by = str(rec.get("by") or "")
            mine = bool(me) and by == me
            closed = issue.get("state") != "open"
            items.append({"number": issue.get("number"), "url": issue.get("html_url") or "",
                          "at": str(issue.get("created_at", "")), "when": _age(str(issue.get("created_at", ""))),
                          "text": str(rec["question"]), "where": str(rec.get("where") or ""),
                          "by": by if (answerer or mine or rec.get("named")) else "", "named": bool(rec.get("named")),
                          "mine": mine, "version": str(rec.get("version") or ""),
                          "state": "hidden" if closed and issue.get("state_reason") == "not_planned" else "open",
                          "comments": int(issue.get("comments") or 0), "answers": [], "too": 0, "too_me": False, "why": ""})
        ask = [i for i in items if i["comments"]]
        left = [len(ask)]

        def finish():
            for i in items:
                if i["state"] != "hidden" and any(a["role"] in STAFF for a in i["answers"]):
                    i["state"] = "answered"
            self.qa_items = items
            done({"items": items})
        if not ask:
            return finish()

        def comments(item):
            def back(code, data, problem):
                last, gone = {}, {}
                for c in data if code == 200 and isinstance(data, list) else []:
                    body = str(c.get("body") or "") if isinstance(c, dict) else ""
                    a, t, h = _record(body, _ANSWER), _record(body, _METOO), _record(body, _HIDDEN)
                    if a and _text(a.get("answer")):
                        role = str(a.get("role") or "")
                        student = role not in STAFF
                        who = str(a.get("by") or "")
                        item["answers"].append({
                            "id": c.get("id"), "text": str(a["answer"]), "role": role if not student else "student",
                            "by": (who if (answerer or who == me or a.get("named")) else "") if student else (who or "The instructor"),
                            "mine": bool(me) and student and who == me, "named": bool(a.get("named")),
                            "when": _age(str(c.get("created_at", ""))), "hidden": False, "why": ""})
                    elif t and t.get("by"):
                        last[str(t["by"])] = bool(t.get("on"))
                    elif h and h.get("answer"):
                        gone[h["answer"]] = str(h.get("why") or "")
                    elif h:
                        item["why"] = str(h.get("why") or "")
                for a in item["answers"]:
                    if a["id"] in gone:
                        a["hidden"], a["why"] = True, gone[a["id"]]
                if not answerer:        # a hidden student answer is gone for students, but for the one who wrote it
                    item["answers"] = [a for a in item["answers"] if not a["hidden"] or a["mine"]]
                item["answers"].sort(key=lambda a: a["role"] not in STAFF)      # instructors' and TAs' first
                item["too"] = sum(1 for who, on in last.items() if on and who != item["by"])
                item["too_me"] = bool(last.get(me))
                left[0] -= 1
                if not left[0]:
                    finish()
            return back
        for i in ask:
            self._request("GET", f"/repos/{SUGGEST_REPO}/issues/{int(i['number'])}/comments?per_page=100", token, None, comments(i))

    def me_too(self, number: int, on: bool, done) -> None:
        """I have this question too (on), or take it back: one comment; each NetID's last one counts."""
        token = app_token(self.main.settings)
        who = str(getattr(self.main.settings, "user", "") or "")
        if not token or not who:
            return done({"error": "questions aren't set up in this copy of Newt" if not token else "no one is signed in"})
        body = ("I have this question too." if on else "Taken back.") + "\n\n" + _hidden({"by": who, "on": bool(on)}, _METOO)
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{int(number)}/comments", token, {"body": body},
                      lambda c, d, p: done({"ok": True} if c == 201 else {"error": p or self._say(c, d, SUGGEST_REPO)}))

    def student_answer(self, item: dict, text: str, named: bool, done) -> None:
        """A student's answer: shown to everyone as a student answer; the question stays waiting for
        the instructors. named: whether other students see the NetID."""
        token = app_token(self.main.settings)
        who = str(getattr(self.main.settings, "user", "") or "")
        if not token or not who:
            return done({"error": "Questions aren't set up in this copy of Newt." if not token else "Sign in with your NetID first."})
        if item.get("mine"):
            return done({"error": "You can't answer your own question."})
        text = str(text or "").strip()[:4 * _LONG]
        if not text:
            return done({"error": "Write the answer first."})
        body = ("**A student answer**" + ("" if named else " (other students see “A student”)") + f" from {who}:\n\n{text}\n\n"
                + _hidden({"answer": text, "by": who, "role": "student", "named": bool(named)}, _ANSWER))
        def posted(c, d, p):
            if c != 201:
                return done({"error": p or self._say(c, d, SUGGEST_REPO)})
            item.setdefault("answers", []).append({
                "id": d.get("id") if isinstance(d, dict) else None, "text": text, "role": "student", "by": who,
                "mine": True, "named": bool(named), "when": "just now", "hidden": False, "why": ""})
            done({"ok": True})
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{int(item['number'])}/comments", token, {"body": body}, posted)

    def hide_answer(self, item: dict, answer: dict, why: str, done) -> None:
        """Take one student answer off the board: why (the student who wrote it reads it), traced."""
        token = app_token(self.main.settings)
        role = answerer_role(self.main.settings)
        if not role:
            return done({"error": "only instructors hide answers"})
        if not token:
            return done({"error": "questions aren't set up in this copy of Newt"})
        n, me, why = int(item["number"]), self.editor(), " ".join(str(why or "").split())[:_LONG]
        rec = {"trace": "question", "by": me, "role": role, "number": n, "did": "hid_answer", "why": why,
               "answer": str(answer.get("text") or ""), "about": {**{k: item.get(k) for k in ("by", "where", "text")},
                                                                  "answerer": answer.get("by")}}

        def landed(r):
            if "error" not in r:
                answer["hidden"], answer["why"] = True, why
            done(r)
        one = self._together(2, landed)
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{n}/comments", token,
                      {"body": "A student answer hidden" + (f": {why}" if why else ".") + "\n\n"
                               + _hidden({"answer": answer.get("id"), "why": why, "by": me}, _HIDDEN)}, one)
        self.trace(rec, f"**Hid a student answer** ({me})" + (f": {why}" if why else "."), n, one)

    def answer_question(self, item: dict, text: str, done) -> None:
        """Post an answer (or change this answerer's own last one), trace it, and close the
        question as answered."""
        token = app_token(self.main.settings)
        role = answerer_role(self.main.settings)
        if not role:
            return done({"error": "only instructors answer questions"})
        if not token:
            return done({"error": "questions aren't set up in this copy of Newt"})
        text = str(text or "").strip()[:4 * _LONG]
        if not text:
            return done({"error": "Write the answer first."})
        n, me = int(item["number"]), self.editor()
        old = next((a for a in reversed(item.get("answers") or []) if a.get("by") == me and a.get("role") in STAFF), None)
        body = text + "\n\n" + _hidden({"answer": text, "by": me, "role": role}, _ANSWER)
        about = {k: item.get(k) for k in ("by", "where", "text")}
        rec = {"trace": "question", "by": me, "role": role, "number": n, "did": "changed" if old else "answered",
               "answer": text, "about": about}

        new = {"id": None, "text": text, "role": role, "by": me, "mine": False, "named": False,
               "when": "just now", "hidden": False, "why": ""}

        def landed(r):
            if "error" not in r:
                if old:
                    old["text"] = text
                else:
                    item.setdefault("answers", []).insert(0, new)
                if item.get("state") != "hidden":
                    item["state"] = "answered"
            done(r)
        one = self._together(3, landed)            # the answer, its trace and the closing, all at once

        def posted(c, d, p):
            if c in (200, 201) and isinstance(d, dict):
                new["id"] = d.get("id")
            one(c, d, p or ("" if c in (200, 201) else self._say(c, d, SUGGEST_REPO)))
        if old and old.get("id"):
            self._request("PATCH", f"/repos/{SUGGEST_REPO}/issues/comments/{int(old['id'])}", token, {"body": body}, posted)
        else:
            self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{n}/comments", token, {"body": body}, posted)
        self.trace(rec, f"**{'Changed the answer' if old else 'Answered'}** ({me}).", n, one)
        self._request("PATCH", f"/repos/{SUGGEST_REPO}/issues/{n}", token, {"state": "closed", "state_reason": "completed"}, one)

    def hide_question(self, item: dict, why: str, done) -> None:
        """Take a question off the board: why (the student who asked reads it), traced, closed as not planned."""
        token = app_token(self.main.settings)
        role = answerer_role(self.main.settings)
        if not role:
            return done({"error": "only instructors hide questions"})
        if not token:
            return done({"error": "questions aren't set up in this copy of Newt"})
        n, me, why = int(item["number"]), self.editor(), " ".join(str(why or "").split())[:_LONG]
        rec = {"trace": "question", "by": me, "role": role, "number": n, "did": "hid", "why": why,
               "about": {k: item.get(k) for k in ("by", "where", "text")}}

        def landed(r):
            if "error" not in r:
                item["state"], item["why"] = "hidden", why
            done(r)
        one = self._together(3, landed)            # the note, its trace and the closing, all at once
        self._request("POST", f"/repos/{SUGGEST_REPO}/issues/{n}/comments", token,
                      {"body": "Hidden from students" + (f": {why}" if why else ".") + "\n\n" + _hidden({"why": why, "by": me}, _HIDDEN)},
                      one)
        self.trace(rec, f"**Hidden** by {me}" + (f": {why}" if why else "."), n, one)
        self._request("PATCH", f"/repos/{SUGGEST_REPO}/issues/{n}", token, {"state": "closed", "state_reason": "not_planned"}, one)

    def picture(self, path: str, done) -> None:
        """A note's picture, as PNG bytes (b"" if it can't be had)."""
        token = app_token(self.main.settings)
        if not ((self._admin() or path in getattr(self, "_mine_pictures", ()))
                and token and re.fullmatch(r"notes/[0-9-]+/[a-z0-9-]+\.png", path or "")):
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
        if token:                               # (the lessons can be read without one)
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
