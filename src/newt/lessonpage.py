"""The Membrane potential tab: an interactive particle simulation of ions crossing a
membrane, with the Nernst and GHK equations, a charge-density view and a GHK calculator.
The RC circuit tab uses the same class to show rc_membrane.html: a membrane's
equivalent circuit charging, then the same thing with ions when Na⁺ channels open.

The pages live in the Neusci-UW/lessons repo, a git submodule at lessons/ (clone Newt with
--recurse-submodules, or run `git submodule update --init`). The page itself is
lessons/membrane_potential.html (plain HTML and JavaScript). It is shown
in a QWebEngineView (PyQt6-WebEngine, which Newt installs: the DataPad charts use it too).
Where it can't load, the tab explains that and offers to open the page in the web browser instead.
The equations use MathJax: lessons/vendor/mathjax/tex-svg.js if present (see
lessons/tools/fetch_mathjax.py, for computers without internet), otherwise the online copy.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import codeview, style

# The lesson pages: the Neusci-UW/lessons submodule
LESSON_PAGES = Path(__file__).with_name("lessons")
PAGE = LESSON_PAGES / "membrane_potential.html"
# Time. The RC circuit page: a capacitor charging, then the same thing done by ions
RC_PAGE = LESSON_PAGES / "rc_membrane.html"
# Space. RC patches in a row (a cable), then joined ion-by-ion patches: λ and τ together
SPACE_PAGE = LESSON_PAGES / "passive_space.html"
# The Hodgkin–Huxley page: voltage-gated channels, ion by ion and in the circuit
HH_PAGE = LESSON_PAGES / "hodgkin_huxley.html"
# The action potential page: a spike travelling along an axon
AP_PAGE = LESSON_PAGES / "action_potential.html"
# The synapse page: a spike crossing a chemical synapse, vesicles, receptors and the synaptic current
SYN_PAGE = LESSON_PAGES / "synapse.html"
# The summation page: inputs adding up, voltage-gated channels, and where the spike starts
SUM_PAGE = LESSON_PAGES / "summation.html"
# The plasticity page: spines, NMDA receptors and Ca²⁺, LTP and LTD
PLAS_PAGE = LESSON_PAGES / "plasticity.html"

# QtWebEngine has to be imported before the QApplication exists. gui.py imports this
# module at the top, before run() makes the app, so importing it here is early enough.
try:
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWebChannel import QWebChannel
except Exception:   # not installed, or imported after the QApplication (as in some tests)
    QWebEngineView = None
    QWebEnginePage = None
    QWebEngineProfile = None
    QWebEngineSettings = None
    QWebEngineScript = None
    QWebChannel = None

# Lessons: questions placed on a simulation page and parts of it locked until they are
# answered (lessons/lesson.js). Each lesson is a file in lessons/questions; the page's lesson
# editor saves into it.
LESSONS = LESSON_PAGES / "questions"

# The course: every lesson page in order, and which ones students see. index.html and the
# Lessons tabs both follow lessons/course.js; its Choose lessons page (course.html) edits it.
COURSE = LESSON_PAGES / "course.js"
COURSE_PAGE = LESSON_PAGES / "course.html"
# The landing page: the neuron map and the list of the course's lessons
HOME_PAGE = LESSON_PAGES / "index.html"
# The same pages on the web (GitHub Pages). Newt shows these when it can reach them, so a
# lesson switched on there reaches every student at once; offline it shows its own copy.
LIVE_SITE = "https://neusci-uw.github.io/lessons/"
GUIDE_SITE = "https://neusci-uw.github.io/guides/"


def lesson_file(url) -> str:
    """The lesson page a URL points at, in Newt's copy or on the live site ("" if neither)."""
    if url.isLocalFile():
        target = Path(url.toLocalFile())
        return target.name if target.parent == LESSON_PAGES else ""
    rest = f"{url.scheme()}://{url.host()}{url.path()}"
    if not rest.startswith(LIVE_SITE):
        return ""
    rest = rest[len(LIVE_SITE):]
    return "" if "/" in rest else (rest or HOME_PAGE.name)
_COURSE_FALLBACK = [("membrane", "membrane_potential.html", "Membrane potential"),
                    ("rc", "rc_membrane.html", "Time"),
                    ("space", "passive_space.html", "Space"),
                    ("ap", "action_potential.html", "Action potential"),
                    ("hh", "hodgkin_huxley.html", "Hodgkin–Huxley"),
                    ("syn", "synapse.html", "Synapse"),
                    ("sum", "summation.html", "Summation"),
                    ("plas", "plasticity.html", "Plasticity")]


def parse_course(text: str) -> list[dict]:
    """The lesson list in a course.js file: `window.COURSE = [...]`, plain JSON inside the
    brackets. Raises ValueError if it isn't one."""
    start = text.index("[", text.index("window.COURSE"))
    items = json.loads(text[start:text.rindex("]") + 1])
    if not isinstance(items, list) or not all(isinstance(c, dict) and c.get("id") and c.get("file") for c in items):
        raise ValueError("each lesson needs an id and a file")
    for c in items:
        if not _LESSON_NAME.fullmatch(str(c["id"])) or "/" in c["file"] or not str(c["file"]).endswith(".html"):
            raise ValueError(f"bad lesson entry: {c['id']}")
    return items


def course() -> list[dict]:
    """Every lesson page in course order (lessons/course.js), or the original eight if the
    file is missing or broken."""
    try:
        return parse_course(COURSE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [dict(id=i, file=f, tab=t, on=True) for i, f, t in _COURSE_FALLBACK]
_LESSON_NAME = re.compile(r"[a-z0-9_-]{1,64}")
_PAGE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.html")
# A lesson's quest (lessons/lessonquest.js): its steps' words, in quests/<page>.js, which Edit text also changes
_QUEST_NAME = re.compile(r"quests/[A-Za-z0-9_-]{1,64}\.js")
# Edit text: run into a lesson page when the instructor presses the button (pages don't load it)
TEXT_EDITOR = LESSON_PAGES / "textedit.js"


class LessonBridge(QtCore.QObject):
    """What a page can call in Argus (through Qt's web channel): its lesson editor saving a
    lesson file into the lessons folder and saying when it opens or closes, and its
    "Build on breadboard" buttons (lessons/breadboard.js) sending a circuit to the
    Breadboard simulator."""

    editing = QtCore.pyqtSignal(bool)

    _LIVE = ("lessons are coming from the live site; to change this computer's copy, "
             "untick Lessons from the live site on the Overview")

    def __init__(self, parent=None, main=None):
        super().__init__(parent)
        self.main = main

    def _live(self) -> bool:
        return bool(getattr(self.parent(), "live", False))

    @QtCore.pyqtSlot(result=bool)
    def hasBreadboard(self) -> bool:
        return self.main is not None and hasattr(self.main, "breadboard_page")

    @QtCore.pyqtSlot(str, result=str)
    def toBreadboard(self, spec: str) -> str:
        """Build the page's circuit on the Breadboard simulator (lessoncircuit.py) and show it.
        Returns "" when done, otherwise what went wrong."""
        if not self.hasBreadboard():
            return "the Breadboard simulator isn't available"
        import json
        try:
            err = self.main.breadboard_page.load_lesson_circuit(json.loads(spec))
        except ValueError as e:
            return str(e)
        if not err:
            self.main.tabs.show_tab("board")
        return err

    @QtCore.pyqtSlot(result=bool)
    def toBristle(self) -> bool:
        """Show the Bristle simulator (the touch bristle lesson's Record it in Newt button)."""
        if self.main is None or not hasattr(self.main, "bristle_page"):
            return False
        self.main.tabs.show_tab("bristle")
        return True

    @QtCore.pyqtSlot(bool)
    def setEditing(self, on: bool) -> None:
        self.editing.emit(on)

    @QtCore.pyqtSlot(str, str, int, int)
    def progress(self, lesson: str, title: str, done: int, total: int) -> None:
        """A lesson on the page: how many of its checkpoint questions this person has answered
        (for the quest journal, questbook.py)."""
        page = getattr(self.parent(), "page", None)
        if page is not None and self.main is not None and hasattr(self.main, "lesson_progress"):
            self.main.lesson_progress(page.name, lesson, title, done, total)

    @QtCore.pyqtSlot(str, str, result=str)
    def save(self, name: str, text: str) -> str:
        """Write lessons/<name>.js. Returns "" when saved, otherwise what went wrong."""
        if self._live():
            return self._LIVE
        if not _LESSON_NAME.fullmatch(name):
            return "the file name can only use lower-case letters, digits, - and _"
        if "ArgusLesson.define(" not in text:
            return "that isn't a lesson file"
        try:
            LESSONS.mkdir(exist_ok=True)
            (LESSONS / f"{name}.js").write_text(text, encoding="utf-8")
        except OSError as e:
            return str(e)
        return ""

    @QtCore.pyqtSlot(str, result=str)
    def saveCourse(self, text: str) -> str:
        """Write lessons/course.js from the Choose lessons page. Returns "" when saved,
        otherwise what went wrong. The Lessons tabs follow it straight away."""
        if self._live():
            return self._LIVE
        try:
            items = parse_course(text)
        except ValueError as e:
            return f"that isn't a course file ({e})"
        missing = [c["file"] for c in items if not (LESSON_PAGES / c["file"]).exists()]
        if missing:
            return "these lesson pages don't exist: " + ", ".join(missing)
        try:
            COURSE.write_text(text, encoding="utf-8")
        except OSError as e:
            return str(e)
        if hasattr(self.main, "reload_lessons"):
            QtCore.QTimer.singleShot(0, self.main.reload_lessons)   # after this call has answered the page
        return ""

    # -- Edit text (lessons/textedit.js): a lesson page's words, changed in place ------------------
    def _page_file(self, file: str):
        """A lesson page of Newt's own copy, by its file name, or a lesson's quest (quests/<page>.js).
        None if it is neither: no other file is read or written from a page."""
        if not (_PAGE_NAME.fullmatch(file or "") or _QUEST_NAME.fullmatch(file or "")):
            return None
        f = LESSON_PAGES / file
        return f if f.is_file() else None

    @QtCore.pyqtSlot(str, result=str)
    def pageSource(self, file: str) -> str:
        """The page's HTML (or its quest's file) as it is in the file, as JSON {text} or {error}."""
        f = self._page_file(file)
        if f is None:
            return json.dumps({"error": "not a lesson page of this computer's copy"})
        try:
            with open(f, encoding="utf-8", newline="") as fh:      # newline="": offsets match the file
                return json.dumps({"text": fh.read()})
        except OSError as e:
            return json.dumps({"error": str(e)})

    @QtCore.pyqtSlot(str, int, str, str, result=str)
    def savePageText(self, file: str, at: int, old: str, new: str) -> str:
        """Replace `old`, found at character `at` of the page's file (or its quest's), with `new`. Returns ""
        when saved, otherwise what went wrong (the file changed since the page read it, say)."""
        if self._live():
            return self._LIVE
        if not self.isInstructor():
            return "only the instructor edits a page's text; students suggest a change instead"
        f = self._page_file(file)
        if f is None:
            return "not a lesson page of this computer's copy"
        try:
            with open(f, encoding="utf-8", newline="") as fh:
                text = fh.read()
            if at < 0 or text[at:at + len(old)] != old:
                return "the file changed since this page read it; press Edit text again and retry"
            changed = text[:at] + new + text[at + len(old):]
            with open(f, "w", encoding="utf-8", newline="") as fh:
                fh.write(changed)
        except OSError as e:
            return str(e)
        from . import publishqueue               # sent to the live site at once (queued if it can't go)
        name = f.relative_to(LESSON_PAGES).as_posix()      # (a quest's file is in quests/)
        publishqueue.add_page(name, text, changed)
        page = self.parent()
        if publishqueue.get(f"page:{name}") is not None and hasattr(page, "page_sending"):
            page.page_sending()
            publishqueue.send_page(self.main, name)
        return ""

    # -- a guide's quiz (web/static/guides/quiz.js; quizzes.QuizHub does the work) ----------------
    quizReply = QtCore.pyqtSignal(str, str)      # the answer to a call that goes to GitHub: its tag, JSON

    def _quizzes(self):
        return getattr(self.main, "quizzes", None)

    def _answer(self, tag: str):
        return lambda result: self.quizReply.emit(tag, json.dumps(result))

    @QtCore.pyqtSlot(str, result=str)
    def quizSource(self, name: str) -> str:
        """What the page needs first: the quiz in Newt's copy, whether to read the live site's,
        who is signed in and in which mode."""
        hub = self._quizzes()
        return json.dumps(hub.source(name)) if hub is not None else ""

    @QtCore.pyqtSlot(str, str, result=str)
    def quizSave(self, name: str, text: str) -> str:
        hub = self._quizzes()
        return hub.save(name, text) if hub is not None else "quizzes are changed in the guide drawer"

    @QtCore.pyqtSlot(str, result=str)
    def quizSetToken(self, token: str) -> str:
        hub = self._quizzes()
        return hub.set_token(token) if hub is not None else "quizzes are changed in the guide drawer"

    @QtCore.pyqtSlot(str, str, str)
    def quizSuggest(self, name: str, text: str, tag: str) -> None:
        hub = self._quizzes()
        hub.suggest(name, text, self._answer(tag)) if hub is not None else self._answer(tag)({"error": "no quizzes here"})

    @QtCore.pyqtSlot(str, str)
    def quizSuggestions(self, name: str, tag: str) -> None:
        hub = self._quizzes()
        hub.suggestions(name, self._answer(tag)) if hub is not None else self._answer(tag)({"error": "no quizzes here"})

    @QtCore.pyqtSlot(int, str, str, str)
    def quizClose(self, number: int, reason: str, info: str, tag: str) -> None:
        """Dismiss a suggestion: info is {how (it was addressed), about (the suggestion), reply (to the student)}."""
        hub = self._quizzes()
        if hub is None:
            return self._answer(tag)({"error": "no quizzes here"})
        try:
            info = json.loads(info or "{}")
        except ValueError:
            info = {}
        info = info if isinstance(info, dict) else {}
        hub.answer(number, reason, str(info.get("how") or ""), info.get("about") or {}, self._answer(tag),
                   reply=str(info.get("reply") or ""))

    @QtCore.pyqtSlot(str, str, str, str)
    def quizPublish(self, name: str, text: str, accepted: str, tag: str) -> None:
        hub = self._quizzes()
        if hub is None:
            return self._answer(tag)({"error": "no quizzes here"})
        try:
            taken = [a for a in json.loads(accepted or "[]") if isinstance(a, dict)]
        except ValueError:
            taken = []
        problem = hub.save(name, text)            # kept on this computer; queued for every copy (publishqueue.py)
        if problem:
            return self._answer(tag)({"error": problem})
        from . import publishqueue
        n = len(taken)
        publishqueue.add(f"quiz:{name}", "quiz", f"Quiz · {name.replace('-', ' ').capitalize()}",
                         "Edited" + (f"; {n} suggestion{'s' * (n != 1)} taken in" if n else ""),
                         text, {"accepted": taken})
        self._answer(tag)({"ok": True, "queued": True})

    # -- a lesson page's class defaults (lessons/floatbar.js; quizzes.QuizHub publishes) -----------
    defaultsReply = QtCore.pyqtSignal(str, str)   # the answer to saveDefaults: its tag, JSON

    @QtCore.pyqtSlot(result=bool)
    def isInstructor(self) -> bool:
        """An instructor is signed in and not previewing as a student: the page offers Save as class defaults."""
        from . import visibility
        from .users import is_admin
        s = getattr(self.main, "settings", None)
        return s is not None and is_admin(s) and not visibility.preview

    @QtCore.pyqtSlot(str, str, str)
    def saveDefaults(self, page: str, text: str, tag: str) -> None:
        """Queue the page's settings as its class defaults (publishqueue.py): {values, summary, title}."""
        answer = lambda r: self.defaultsReply.emit(tag, json.dumps(r))
        if not self.isInstructor():
            return answer({"error": "only the instructor publishes"})
        if not re.fullmatch(r"[a-z0-9_-]{1,64}", page or ""):
            return answer({"error": "that isn't a lesson page"})
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not (isinstance(data, dict) and isinstance(data.get("values"), dict)):
            return answer({"error": "those aren't lesson settings"})
        from . import publishqueue
        body = json.dumps({"newt": "defaults", "values": data["values"]}, indent=1, ensure_ascii=False) + "\n"
        title = " ".join(str(data.get("title") or page).split())[:120]
        publishqueue.add(f"defaults:{page}", "defaults", f"Class defaults · {title}",
                         " ".join(str(data.get("summary") or "").split())[:300], body)
        answer({"ok": True, "queued": True})

    @QtCore.pyqtSlot(str, result=str)
    def queuedDefaults(self, page: str) -> str:
        """The page's class defaults waiting in the instructor's queue ("" if none): the instructor sees them."""
        from . import publishqueue
        return publishqueue.text_of(f"defaults:{page}") or ""

    @QtCore.pyqtSlot(str, result=str)
    def openLesson(self, file: str) -> str:
        """Choose lessons' Open button. A web view here has no new windows, so a plain link
        with target=_blank does nothing; Newt shows the lesson itself."""
        if not hasattr(self.main, "open_lesson"):
            return "can't open lessons here"
        return self.main.open_lesson(file)


def available() -> bool:
    """True if the page can be shown inside the app (PyQt6-WebEngine is installed)."""
    return QWebEngineView is not None


_PROFILES: dict = {}


def _profile(main):
    """Each signed-in person's own web storage (lesson answers, flashcard piles), so one
    student's answers don't show for the next; a guest's is kept in memory only. None (the
    shared storage) when nobody is signed in, as in tests."""
    name = getattr(getattr(main, "settings", None), "user", None)
    if name is None or QWebEngineProfile is None:
        return None
    if name not in _PROFILES:
        from .users import _slug
        app = QtWidgets.QApplication.instance()
        _PROFILES[name] = QWebEngineProfile(f"newt-user-{_slug(name)}", app) if name else QWebEngineProfile(app)
    return _PROFILES[name]


if QWebEnginePage is not None:
    class _LinkPage(QWebEnginePage):
        """A lesson page's web page. With `on_link`, links to other lesson pages are handed
        to Newt (which shows that lesson's tab) instead of being followed inside this view.
        Anything that isn't a lesson page opens in the web browser, so only lesson pages
        ever get the bridge into Newt."""

        def __init__(self, on_link, parent=None, profile=None):
            if profile is not None:
                super().__init__(profile, parent)
            else:
                super().__init__(parent)
            self._on_link = on_link

        on_guide = None        # a lab's page: called with a guide's file name (and #section) when its link is clicked

        def acceptNavigationRequest(self, url, kind, is_main_frame) -> bool:
            if (is_main_frame and self.on_guide is not None
                    and kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
                    and (url.toString().startswith(GUIDE_SITE)
                         or url.isLocalFile() and Path(url.toLocalFile()).parent.name == "guides")):
                self.on_guide(url.fileName() + (f"#{url.fragment()}" if url.hasFragment() else ""))
                return False
            if is_main_frame:
                name = lesson_file(url)
                # A link within the page itself (#theory) is the page's own to follow
                if (name and self._on_link is not None and name != lesson_file(self.url())
                        and kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
                        and self._on_link(name, url.fragment())):
                    return False
                if not name and url.scheme() in ("http", "https"):
                    QtGui.QDesktopServices.openUrl(url)
                    return False
            return super().acceptNavigationRequest(url, kind, is_main_frame)


class LessonPage(QtWidgets.QWidget):
    def __init__(self, main=None, page: Path = PAGE, what: str = "membrane potential", on_link=None):
        super().__init__()
        self.main = main
        self.page = page
        # Called with a lesson file name, and what follows # in the link, when a link to another
        # lesson page is clicked; True if Newt showed it
        self.on_link = on_link
        self.on_guide = None     # a lab's page (labpage.py): opens a guide it links to beside it
        self._parts = ([], {})   # the lesson's parts hidden, and outlined for the instructor (apply_parts)
        self._part = ""          # the landing page: the part of the neuron map to open at (show_part)
        self._tools = []         # widgets at the left of the top row (the Overview's live-site switch)
        self.what = what      # names the page in the messages shown without WebEngine
        self.live = False        # show the page from the live site (LIVE_SITE), not Newt's own copy
        self._fell_back = False  # the live page didn't load, so Newt's copy is showing
        self._mode = style.LIGHT
        self._loaded = False
        self._then_edit = False  # Newt's copy is loading to have its words edited (Edit text)
        self._getting = False    # asking the live site for its page, to edit it
        self._said = False       # beside Refresh: how the last save went, not the site's date
        self._changed = False    # its words were changed since Newt opened
        from . import publishqueue
        publishqueue.signals.changed.connect(self._queue_changed)
        publishqueue.signals.discarded.connect(self._discarded)
        publishqueue.signals.page_sent.connect(self._page_sent)
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self.view = None
        self._missing = None
        if not (available() and self.page.exists()):
            self._missing = self._fallback()
            self._lay.addWidget(self._missing)
        # Otherwise the web view is made the first time the tab is shown: starting
        # Chromium takes a moment and memory, so it waits until someone opens the page.

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.view is None and available() and (self.live or self.page.exists()):
            if self._missing is not None:   # a lesson only the live site has
                self._missing.setParent(None)
                self._missing = None
            self._make_view()

    def set_live(self, on: bool) -> None:
        """Show the page from the live site (falling back to Newt's copy if it can't be
        reached), or from Newt's copy. While a change to its words waits to be published, the
        instructor stays on Newt's copy, which has it."""
        self._set_live(on and not self._queued())

    def _set_live(self, on: bool) -> None:
        if on != self.live:
            self.live = on
            if self.view is not None:
                self._load()

    def add_tool(self, widget: QtWidgets.QWidget) -> None:
        """Put `widget` at the left of the page's top row (call before the page is first shown)."""
        self._tools.append(widget)

    def _load(self) -> None:
        self._fell_back = False
        self.view.setUrl(QtCore.QUrl(LIVE_SITE + self.page.name) if self.live
                         else QtCore.QUrl.fromLocalFile(str(self.page)))

    def open_at(self, page, part: str = "") -> None:
        """Show `page` at its section `part` (an id, "" for its top). A new page is loaded and
        goes there once loaded; the page already on show just goes there."""
        part = part if re.fullmatch(r"[a-z]{1,16}", part or "") else ""
        if page != self.page:
            self.page, self._part = page, part
            if self.view is not None:
                self._loaded = False
                self.apply_parts()
                self._load()
        elif part:
            self.show_part(part)

    def show_part(self, part: str) -> None:
        """The landing page: open the neuron map at one of its parts ("dend", "soma"), as a
        lesson page's strip asks with index.html#dend. Before the page has loaded, it waits."""
        if not re.fullmatch(r"[a-z]{1,16}", part or ""):
            return
        self._part = part
        if self.view is not None and self._loaded:
            self._open_part()

    def _open_part(self) -> None:
        part, self._part = self._part, ""
        self.view.page().runJavaScript(f"location.hash = '{part}'")

    def hide_lessons(self, ids) -> None:
        """Lessons students don't see yet (visibility.py): the page's course list marks them off
        before its own scripts read it. Reloads the page if the list changed."""
        ids = sorted(ids)
        if getattr(self, "_hidden_lessons", []) == ids:
            return
        self._hidden_lessons = ids
        if self.view is not None:
            self._inject_hidden()
            self.reload_fresh()

    def apply_parts(self) -> None:
        """Hide the parts of this lesson students don't see (visibility.py), on the page as it is now and
        each time it loads; the instructor sees them outlined instead. Nothing is reloaded."""
        if self.view is None:
            return
        from . import lessonparts, visibility
        course = getattr(self.main, "_course_all", None)
        lesson = next((c["id"] for c in course() if c["file"] == self.page.name), None) if course else None
        now = visibility.lesson_parts(lesson) if lesson else ([], {})
        if now == self._parts:
            return
        self._parts = now
        scripts = self.view.page().scripts()
        for old in scripts.find("newt-parts"):
            scripts.remove(old)
        code = lessonparts.script(*now)
        if now[0] or now[1]:
            sc = QWebEngineScript()
            sc.setName("newt-parts")
            sc.setSourceCode(code)
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)   # the page's own scripts have run
            sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            scripts.insert(sc)
        if self._loaded:
            self.view.page().runJavaScript(code)

    def _inject_hidden(self) -> None:
        ids = getattr(self, "_hidden_lessons", [])
        scripts = self.view.page().scripts()
        for old in scripts.find("newt-hidden"):
            scripts.remove(old)
        if ids:
            sc = QWebEngineScript()
            sc.setName("newt-hidden")
            sc.setSourceCode("(function(){var H=%s,c;Object.defineProperty(window,'COURSE',{configurable:true,"
                             "get:function(){return c;},set:function(v){c=Array.isArray(v)?v.map(function(x){"
                             "return x&&H.indexOf(x.id)>=0?Object.assign({},x,{on:false}):x;}):v;}});})();" % json.dumps(ids))
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            scripts.insert(sc)

    def hide_choose(self, on: bool) -> None:
        """The Overview's link to Choose lessons, the instructor's page: gone for students."""
        self._no_choose = on
        if self.view is not None:
            self._inject_choose()
            self.view.page().runJavaScript(self._choose_js())

    def _choose_js(self) -> str:
        return ("document.querySelectorAll('a[href=\"course.html\"]').forEach(function(a){a.style.display='%s';});"
                % ("none" if getattr(self, "_no_choose", False) else ""))

    def _inject_choose(self) -> None:
        scripts = self.view.page().scripts()
        for old in scripts.find("newt-choose"):
            scripts.remove(old)
        if getattr(self, "_no_choose", False):
            sc = QWebEngineScript()
            sc.setName("newt-choose")
            sc.setSourceCode(self._choose_js())
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
            sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            scripts.insert(sc)

    def reload_fresh(self) -> None:
        """Load the page again, past the browser cache (the course it lists has changed)."""
        if self.view is not None:
            self.view.triggerPageAction(QWebEnginePage.WebAction.ReloadAndBypassCache)

    def _make_view(self) -> None:
        self.view = QWebEngineView(self)
        codeview.web_view(self.view)              # Leave a suggestion / Show the Code, not Chromium's Back, Reload
        self.view.setPage(_LinkPage(self.on_link, self.view, _profile(self.main)))
        self.view.page().on_guide = self.on_guide
        if getattr(self, "_hidden_lessons", []):
            self._inject_hidden()
        self._inject_choose()
        s = self.view.settings()
        # The page is a local file; let it fetch fonts and MathJax online when it has to.
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        self.view.loadFinished.connect(self._on_loaded)
        self._connect_lessons()
        self.apply_parts()
        self._load()
        # For an instructor on the live site: when the site was last published (its Last-Modified, the same on every
        # file), so a push to the lessons repo can be seen to have arrived before pressing Refresh
        self.lbl_updated = QtWidgets.QLabel(objectName="note")
        self.lbl_updated.setToolTip("When the live lessons site was last published: a push to the lessons "
                                    "repository shows here once GitHub Pages has built it")
        self.lbl_updated.hide()
        self._net = None
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_refresh.setToolTip("Reload the simulation from the start, with every setting back to its default")
        self.btn_refresh.clicked.connect(lambda: self._load() if self._fell_back else self.view.reload())   # tries the live site again
        # Shown once the page turns out to have lessons (it loads lessons/lesson.js)
        self.btn_lesson = QtWidgets.QPushButton("Edit lesson")
        self.btn_lesson.setCheckable(True)
        self.btn_lesson.setToolTip("Write or change this page's lesson: right-click the page to insert a question "
                                   "or to make a part of it a region that stays locked until questions are answered")
        self.btn_lesson.toggled.connect(self._edit_lesson)
        self.btn_lesson.hide()
        self.btn_text = QtWidgets.QPushButton("Edit text")
        self.btn_text.setCheckable(True)
        self.btn_text.setToolTip("Change this page's words in place: click a paragraph, list item, heading or "
                                 "caption to edit its HTML. Save publishes it: students see it in a few minutes")
        self.btn_text.toggled.connect(self._edit_text)
        self.btn_text.hide()
        self.btn_history = QtWidgets.QPushButton("History")
        self.btn_history.setToolTip("Every published version of this page: see one, or put it back")
        self.btn_history.clicked.connect(self._open_history)
        self.btn_history.hide()
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(8, 6, 8, 0)
        for w in self._tools:
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.btn_history)
        row.addWidget(self.btn_text)
        row.addWidget(self.btn_lesson)
        row.addWidget(self.lbl_updated)
        row.addWidget(self.btn_refresh)
        self._lay.addLayout(row)
        if self._tools and hasattr(self.main, "_show_live_tick"):
            self.main._show_live_tick()         # the instructor's
        self._lay.addWidget(self.view, 1)

    def _fallback(self) -> QtWidgets.QWidget:
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(40, 40, 40, 40)
        v.addStretch(1)
        if not self.page.exists():
            text = f"The {self.what} page is missing:\n{self.page}"
        else:
            text = (f"The {self.what} simulation runs as a web page. To show it here, "
                    "install PyQt6-WebEngine:\n\n    pip install -e \".[web]\"\n\n"
                    "Then restart the app. Until then you can open it in your web browser.")
        label = QtWidgets.QLabel(text)
        label.setWordWrap(True)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(label)
        if self.page.exists():
            btn = QtWidgets.QPushButton("Open in web browser")
            btn.clicked.connect(self.open_in_browser)
            row = QtWidgets.QHBoxLayout()
            row.addStretch(1)
            row.addWidget(btn)
            row.addStretch(1)
            v.addLayout(row)
        v.addStretch(1)
        return box

    def open_in_browser(self) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.page)))

    def _connect_lessons(self) -> None:
        """Give the page's lesson editor a way to save lesson files (Qt's web channel)."""
        if QWebChannel is None:
            return
        script = QtCore.QFile(":/qtwebchannel/qwebchannel.js")   # the page side of the channel, built into Qt
        if not script.open(QtCore.QIODevice.OpenModeFlag.ReadOnly):
            return
        source = bytes(script.readAll()).decode("utf-8")
        script.close()
        inject = QWebEngineScript()
        inject.setName("qwebchannel")
        inject.setSourceCode(source)
        inject.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        inject.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        self.view.page().scripts().insert(inject)
        self._bridge = LessonBridge(self, self.main)
        self._bridge.editing.connect(self._show_editing)
        from . import visibility                 # previewing as a student hides Edit text
        visibility.signals.changed.connect(self._offer_text)
        self._channel = QWebChannel(self.view.page())
        self._channel.registerObject("argusLessons", self._bridge)
        self.view.page().setWebChannel(self._channel)

    def _edit_lesson(self, on: bool) -> None:
        if self.view is not None and self._loaded:
            self.view.page().runJavaScript(f"window.ArgusLesson && ArgusLesson.setEdit({'true' if on else 'false'});")

    # -- Edit text: from the live view as well. It first brings Newt's copy up to the live page, so
    # publishing can't put an old copy over a newer one, then edits that copy (LessonBridge.savePageText).
    def _own_page(self) -> bool:
        """A page of the lessons site (a lesson, a lab, the Overview), not a guide or the instructor's help."""
        return self.page.parent == LESSON_PAGES

    def text_files(self) -> list[str]:
        """The files Edit text changes for this page: the page, and its quest's steps if it has a quest
        (lessons/quests/<page>.js, named after the page)."""
        quest = f"quests/{self.page.stem}.js"
        has = self._own_page() and _QUEST_NAME.fullmatch(quest) and (LESSON_PAGES / quest).is_file()
        return [self.page.name, quest] if has else [self.page.name]

    def _queued(self) -> bool:
        """A change to this page's words (or its quest's) waits to be published, and the instructor is looking."""
        from . import publishqueue
        from .users import is_admin
        s = getattr(self.main, "settings", None)
        return (self._own_page() and s is not None and is_admin(s)
                and any(publishqueue.get(f"page:{n}") is not None for n in self.text_files()))

    def _queue_changed(self) -> None:
        self._changed = self._changed or self._queued()

    def _open_history(self) -> None:
        from .pagehistory import HistoryDialog
        HistoryDialog(self).show()

    def restore(self, live: str, text: str, when: str, file: str = "") -> str:
        """History: make `text`, an earlier version, Newt's copy, and publish it over `live`. `file`: the
        page's quest file, to put its steps back and not the page. Returns "" or what went wrong."""
        from . import publishqueue
        name = file or self.page.name
        if name not in self.text_files():
            return "that file isn't this page's"
        try:
            with open(LESSON_PAGES / name if file else self.page, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
        except OSError as e:
            return str(e)
        what = f"Quest steps of {self.what}" if file else self.what
        publishqueue.add_page(name, live, text, note=f"{what} put back to the version of {when}")
        if self.live:
            self._set_live(False)
        elif self.view is not None:
            self.view.reload()
        self.page_sending()
        publishqueue.send_page(self.main, name)
        return ""

    def _discarded(self, key: str) -> None:
        mine = key in [f"page:{n}" for n in self.text_files()]
        if mine and self._own_page() and self.view is not None and not self.live:
            self.view.reload()                  # Newt's copy is as it was

    def page_sending(self) -> None:
        self._say_sent("Publishing…")

    def _page_sent(self, file: str, problem: str) -> None:
        """An edit to a page's words (or its quest's) went to the live site, or didn't (publishqueue.send_page)."""
        if file in self.text_files() and self._own_page() and self.view is not None:
            why = "no GitHub key" if problem == "token" else problem
            self._say_sent("Published. Students see it in a few minutes." if not problem else
                           f"Not published: {why}. It waits in Instructor › To publish.", bool(problem))

    def _say_sent(self, text: str, bad: bool = False) -> None:
        self.lbl_updated.setText(text)
        self._said = True
        self.lbl_updated.setStyleSheet("color: #c92a2a;" if bad else "")
        self.lbl_updated.show()

    def _edit_text(self, on: bool) -> None:
        if on and self.live:
            self.btn_text.blockSignals(True)    # on once Newt's copy is showing
            self.btn_text.setChecked(False)
            self.btn_text.blockSignals(False)
            if not self._getting:
                self._get_live()
            return
        if self.view is None or not self._loaded:
            return
        if on:
            try:
                source = TEXT_EDITOR.read_text(encoding="utf-8")
            except OSError:
                self.btn_text.setChecked(False)
                return
            self.view.page().runJavaScript(source + "\nNewtTextEdit.set(true);")
        else:
            self.view.page().runJavaScript("window.NewtTextEdit && NewtTextEdit.set(false);")
            if getattr(self.main, "lessons_live", False) and not self._changed:
                self.set_live(True)             # nothing was changed: back to the live page

    def _get_live(self) -> None:
        """Ask the live site for the page as it is now, and for its quest's steps, which Edit text also
        changes; the answers come back on the event loop."""
        self._getting = True
        self._fetch_live(self.text_files(), {})

    def _fetch_live(self, files: list[str], got: dict) -> None:
        from PyQt6 import QtNetwork
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(LIVE_SITE + files[0]))
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(8000)
        reply = self._net.get(req)
        reply.finished.connect(lambda: self._live_arrived(reply, files, got))

    def _live_arrived(self, reply, files: list[str], got: dict) -> None:
        reply.deleteLater()
        err = reply.error()
        if err == reply.NetworkError.NoError:
            got[files[0]] = bytes(reply.readAll())
        elif err != reply.NetworkError.ContentNotFoundError:      # (not on the site yet: this copy is the lab)
            self._getting = False
            QtWidgets.QMessageBox.information(
                self, "Edit text", f"Newt couldn't reach the live site to get the latest {self.what}, so it can't be "
                "edited now. Try again when this computer is online.")
            return
        if files[1:]:
            return self._fetch_live(files[1:], got)
        self._getting = False
        if got and not self._take(got):
            return
        self._then_edit = True
        self._set_live(False)

    def _take(self, live: dict) -> bool:
        """Make this computer's copy the live page, and the same for its quest's steps (`live`: each file's
        bytes on the site). If they differ, ask which to edit: the copy may have changes that were never
        published. False: neither."""
        try:
            same = lambda a, b: a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")
            differ = {n: b for n, b in live.items() if not same((LESSON_PAGES / n).read_bytes(), b)}
            if not differ:
                return True
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Edit text")
            box.setText(f"{self.what} on this computer isn't the same as on the live site." if list(differ) == [self.page.name]
                        else f"{self.what} and its quest steps on this computer aren't the same as on the live site."
                        if self.page.name in differ
                        else f"The quest steps of {self.what} on this computer aren't the same as on the live site.")
            box.setInformativeText("Start from the live version, unless you have changes here that aren't on the site. "
                                   "The live version replaces this computer's copy. If you keep this copy, publishing "
                                   "it replaces the live version.")
            b_live = box.addButton("Start from live", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            b_here = box.addButton("Keep this copy", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(b_live)
            box.exec()
            if box.clickedButton() is b_live:
                for n, b in differ.items():
                    (LESSON_PAGES / n).write_bytes(b)
                return True
            return box.clickedButton() is b_here
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "Edit text", f"Newt couldn't update its copy of {self.what}: {e}")
            return False

    def _check_site_date(self) -> None:
        """Ask the live site when it was last published (a HEAD request, nothing waits for it) and show it
        beside Refresh, for an instructor viewing the live site; hidden otherwise."""
        from . import visibility
        from .users import is_admin
        s = getattr(self.main, "settings", None)
        if not (self.live and not self._fell_back and s is not None and is_admin(s) and not visibility.preview):
            self.lbl_updated.setVisible(self._said)      # (how the last save went stays up)
            return
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            return
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(LIVE_SITE + self.page.name))
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(8000)
        reply = self._net.head(req)
        reply.finished.connect(lambda: self._site_date_arrived(reply))

    def _site_date_arrived(self, reply) -> None:
        from email.utils import parsedate_to_datetime
        reply.deleteLater()
        raw = bytes(reply.rawHeader(b"Last-Modified")).decode("latin-1")
        try:
            when = parsedate_to_datetime(raw).astimezone()
        except (TypeError, ValueError):
            self.lbl_updated.hide()
            return
        self._said = False
        self.lbl_updated.setStyleSheet("")
        self.lbl_updated.setText(f"Live site updated {when:%b} {when.day}, "
                                 f"{when.hour % 12 or 12}:{when:%M} {when:%p}")
        self.lbl_updated.setVisible(self.live and not self._fell_back)

    def _show_editing(self, on: bool) -> None:
        """The page opened or closed its lesson editor itself: keep the button in step."""
        self.btn_lesson.blockSignals(True)
        self.btn_lesson.setChecked(on)
        self.btn_lesson.blockSignals(False)

    def _on_loaded(self, ok: bool) -> None:
        if not ok and self.live and not self._fell_back and self.page.exists():
            self._fell_back = True      # offline, or the site is down: Newt's own copy
            self.view.setUrl(QtCore.QUrl.fromLocalFile(str(self.page)))
            return
        self._loaded = ok
        self._check_site_date()
        self._push_theme()
        if ok and self._part:
            self._open_part()
        # A reload starts outside the editor; offer the button only on pages that have lessons
        self._show_editing(False)
        self.btn_text.blockSignals(True)
        self.btn_text.setChecked(False)
        self.btn_text.blockSignals(False)
        self._offer_text()
        if self._then_edit and not self.live:
            self._then_edit = False
            if ok:
                self.btn_text.setChecked(True)
        if ok:
            # ... and only on Newt's own copy: the editor saves into it
            self.view.page().runJavaScript("!!window.ArgusLesson",
                                           lambda has: self.btn_lesson.setVisible(bool(has) and not self.live))
        else:
            self.btn_lesson.hide()

    def _offer_text(self) -> None:
        """Edit text: for the instructor (not previewing as a student) on a page of the lessons site.
        Students suggest a change instead (suggestions.py)."""
        show = (self._loaded and self._own_page() and self.page.exists() and bool(lesson_file(self.view.url()))
                and TEXT_EDITOR.exists() and getattr(self, "_bridge", None) is not None
                and self._bridge.isInstructor())
        if not show and self.btn_text.isChecked():
            self.btn_text.setChecked(False)
        self.btn_text.setVisible(show)
        self.btn_history.setVisible(show)

    def apply_theme(self, mode: str) -> None:
        """Follow the app's light/dark mode (the page reads data-theme on its root)."""
        self._mode = mode
        self._push_theme()

    def _push_theme(self) -> None:
        if self.view is None or not self._loaded:
            return
        self.view.page().runJavaScript(style.web_theme(self._mode))
