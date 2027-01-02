"""Questions and answers: students ask, instructors answer, and every student reads both.

Like a suggestion (suggestions.py), a question is an issue in the private suggestions repository
(quizzes.SUGGEST_REPO), "[qa] …", sent with the app's key; each answer is a comment of its own
(quizzes.QuizHub.ask, questions, answer_question, hide_question, me_too). Unlike a suggestion it
sends no picture of the window, and everyone reads it:

  Ask a question here…        in every right-click menu: records where (the tab or guide).
                              The student picks whether other students see their NetID or
                              "A student"; instructors always see it.
  Questions and answers       in every right-click menu and the Learn menu: the board, newest first,
                              with I have this question too on the ones still waiting.
  Answer it…                  on the board: a student's answer, marked STUDENT ANSWER (grey, after the
                              instructors' and TAs'); the question still waits for the instructors.
  the bell (bell.py)          an answer to one of your own questions; for instructors, how many wait.
  Instructor tab › Questions  QuestionsSection: waiting (most shared first), answered, hidden;
                              Post answer or Hide from students, each traced in the Edit Trace;
                              Hide… on a student answer.

Who may answer is quizzes.answerer_role (the instructor for now; TAs later).
"""
from __future__ import annotations

import json

from pyqtgraph.Qt import QtCore, QtWidgets

from . import lightdark, codeview
from .style import PURPLE
from .quizzes import STAFF, answerer_role, hub
from .suggestions import _bold, _esc, main_of, where_of
from .users import is_netid

ASK = "? Ask a question here…"
BOARD = "Questions and answers"
SEEN = "qa_answers_seen"     # settings: the answers to this user's questions already read (comment ids, JSON)
TEAL, TEAL_FILL = "#0f766e", "#e6f4f2"
_ROLE = {"instructor": ("INSTRUCTOR", PURPLE, "#ede5fc"), "ta": ("TA", "#1a5fd0", "#e5eefc"),
         "student": ("STUDENT ANSWER", "#5c6370", "#e6e8eb")}

_STYLE = f"""
    #qa {{ background: #ffffff; }}
    #qa QMessageBox, #qa QInputDialog {{ background: #ffffff; }}
    #qa QLabel {{ color: #1f2328; background: transparent; }}
    #qa QLabel#hint, #qa QLabel#sub {{ color: #5c6370; }}
    #qa QLabel#error {{ color: #b42318; }}
    #qa QLabel#answer {{ background: #f6f2fe; border-radius: 6px; padding: 8px 10px; }}
    #qa QFrame#sanswer {{ background: #f4f5f7; border: 1px solid #e1e4e8; border-radius: 6px; }}
    #qa QFrame#item {{ border-top: 1px solid #eceef1; }}
    #qa QFrame#mini {{ border: 1px solid #eceef1; border-radius: 8px; background: #fafbfc; }}
    #qa QPlainTextEdit, #qa QLineEdit {{ background: #fff; color: #1f2328; border: 1px solid #c9ced6;
                                         border-radius: 8px; padding: 6px 8px; }}
    #qa QPlainTextEdit:focus, #qa QLineEdit:focus {{ border-color: {PURPLE}; }}
    #qa QCheckBox {{ color: #1f2328; }}
    #qa QPushButton {{ background: #e3e6ea; color: #1f2328; border: 0; border-radius: 8px; padding: 7px 16px; }}
    #qa QPushButton#chip {{ background: #fff; border: 1px solid #c9ced6; border-radius: 13px; padding: 4px 12px; }}
    #qa QPushButton#chip:checked {{ background: #f1ebfd; border-color: {PURPLE}; color: #4b2a96; font-weight: 600; }}
    #qa QPushButton#go {{ background: {PURPLE}; color: #fff; font-weight: 600; }}
    #qa QPushButton#go:disabled {{ background: #c8b8ec; }}
    #qa QPushButton#danger {{ background: #fff; border: 1px solid #d6dcd8; color: #b42318; }}
    #qa QListWidget {{ border: 0; border-right: 1px solid #e4e6ea; background: #ffffff; color: #1f2328; }}
    #qa QListWidget::item {{ padding: 8px 10px; border-bottom: 1px solid #f1f2f4; }}
    #qa QListWidget::item:selected {{ background: #f8f5fe; color: #1f2328; }}
    #qa QScrollArea {{ border: 0; background: #ffffff; }}"""


def install() -> None:
    """Put Ask a question here… and Questions and answers in every right-click menu (once for the app)."""
    if all(text != ASK for text, _ in codeview._EXTRAS):
        codeview.add_menu_entry(ASK, lambda widget, point: ask(main_of(widget), widget))
        codeview.add_menu_entry(_board_entry, lambda widget, point: open_board(main_of(widget), widget))


def _board_entry() -> str:
    main = main_of(None)
    n = len(unread(main)) if main is not None else 0
    return f"{BOARD} ({n} new)" if n else BOARD


# -- what's new for this user ----------------------------------------------------------------------
def _seen(main) -> set:
    try:
        return set(json.loads(str(main.settings.value(SEEN, "") or "[]")))
    except (ValueError, TypeError):
        return set()


def unread(main) -> list:
    """(answer, question) for each answer to this user's own questions not yet read."""
    seen = _seen(main)
    return [(a, q) for q in getattr(hub(main), "qa_items", []) if q["mine"] for a in q["answers"]
            if a["id"] not in seen and not a.get("hidden")]


def mark_read(main) -> None:
    ids = _seen(main) | {a["id"] for q in getattr(hub(main), "qa_items", []) if q["mine"] for a in q["answers"]}
    main.settings.setValue(SEEN, json.dumps(sorted(ids)))
    from . import bell
    bell.refresh(main)


def waiting(items: list) -> int:
    return sum(1 for q in items if q["state"] == "open")


def _got_items(main, items: list) -> None:
    """Every fetch: the bell, and for an answerer the Instructor tab's count."""
    if answerer_role(main.settings) and hasattr(main, "_questions_waiting"):
        main._questions_waiting(waiting(items))
    from . import bell
    bell.refresh(main)


def check(main) -> None:
    """Soon after Newt opens: fetch the questions once, for the bell and the counts."""
    def got(answer):
        if "error" not in answer:
            _got_items(main, answer["items"])
    hub(main).questions(got)


def here(main, widget=None) -> str:
    """Where a question is asked from, in words: the right-clicked place, else the tab in front."""
    if widget is not None:
        return where_of(main, widget)[0]
    tabs = getattr(main, "tabs", None)
    shown = tabs.visible() if tabs is not None else []
    return tabs.names.get(shown[0], "") if shown else ""


def ask(main, widget=None) -> None:
    if main is None:
        return
    where = here(main, widget)
    QtCore.QTimer.singleShot(60, lambda: AskDialog(main, where, widget.window() if widget is not None else main).exec())


def open_board(main, widget=None) -> None:
    if main is None:
        return
    BoardDialog(main, here(main, widget), widget.window() if widget is not None else main).exec()


# -- pieces both views use ---------------------------------------------------------------------------
def _where_tag(where: str) -> str:
    return (f'<span style="color:{TEAL};background-color:{TEAL_FILL};font-weight:600;font-size:11px">'
            f'&nbsp;{_esc(where or "Newt")}&nbsp;</span>')


def _role_tag(role: str) -> str:
    if role not in _ROLE:
        return ""
    text, ink, fill = _ROLE[role]
    return f' <span style="color:{ink};background-color:{fill};font-weight:700;font-size:10px">&nbsp;{text}&nbsp;</span>'


def _answer_label(a: dict, hide=None) -> QtWidgets.QWidget:
    """An answer: an instructor's or TA's in purple; a student's in a grey box, marked STUDENT ANSWER
    and not checked by an instructor. hide: for instructors, a Hide… button on a student's."""
    words = _esc(a["text"]).replace("\n", "<br>")
    if a.get("role") in STAFF:
        label = QtWidgets.QLabel(f'<b style="color:{PURPLE}">{_esc(a["by"])}</b>{_role_tag(a["role"])}'
                                 f'<span style="color:#5c6370"> · {_esc(a.get("when", ""))}</span><br>' + words, objectName="answer")
        label.setWordWrap(True)
        label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        return label
    f = QtWidgets.QFrame(objectName="sanswer")
    f.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
    v = QtWidgets.QVBoxLayout(f)
    v.setContentsMargins(10, 8, 10, 8)
    v.setSpacing(3)
    who = "You" if a.get("mine") else (a.get("by") or "A student")
    text = QtWidgets.QLabel(f'<b>{_esc(who)}</b>{_role_tag("student")}<span style="color:#5c6370"> · {_esc(a.get("when", ""))}</span><br>'
                            + words)
    text.setWordWrap(True)
    text.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
    v.addWidget(text)
    if a.get("hidden"):
        v.addWidget(_hint("Hidden from students" + (f": {a['why']}" if a.get("why") else ".")))
    else:
        note = QtWidgets.QLabel("Not checked by an instructor yet.")
        note.setStyleSheet("color: #9a6700; font-size: 11px;")
        v.addWidget(note)
        if hide is not None:
            b = QtWidgets.QPushButton("Hide…", objectName="chip")
            b.clicked.connect(lambda: hide(a))
            v.addWidget(b, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
    return f


def _asker(q: dict) -> str:
    return "You" if q["mine"] else (q["by"] or "A student")


def _hint(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text, objectName="hint")
    label.setWordWrap(True)
    return label


# -- the student's ask -----------------------------------------------------------------------------
class AskDialog(QtWidgets.QDialog):
    """A question for the instructors: the words, whether to show the NetID, and what's already been
    asked about the same place."""

    def __init__(self, main, where: str, parent=None):
        super().__init__(parent or main)
        self.main, self.where = main, where
        self.setWindowTitle("Ask a question")
        self.setObjectName("qa")
        self.setStyleSheet(_STYLE)
        lightdark.follow(self)
        self.setMinimumWidth(500)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(8)
        v.addWidget(_bold("A question for the instructors", 16))
        v.addWidget(QtWidgets.QLabel(f'<span style="color:#5c6370">On:</span> {_where_tag(where)}'))
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setPlaceholderText("What would you like to know?")
        self.text.setFixedHeight(96)
        v.addWidget(self.text)
        self.named = QtWidgets.QCheckBox("Show my NetID with the question")
        v.addWidget(self.named)
        v.addWidget(_hint("Every student in the course can read your question and its answer. Unless you tick "
                          "the box, they see “A student”, not your NetID. Instructors always see who asked."))
        same = [q for q in getattr(hub(main), "qa_items", []) if q["where"] == where and q["state"] != "hidden"]
        same.sort(key=lambda q: q["state"] != "answered")
        if same:
            v.addSpacing(4)
            v.addWidget(_bold(f"Already asked about {where}", 10))
            for q in same[:4]:
                v.addWidget(self._mini(q))
        self.error = QtWidgets.QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        v.addWidget(self.error)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.send = QtWidgets.QPushButton("Ask", objectName="go")
        self.send.setDefault(True)
        self.send.clicked.connect(self._send)
        row.addWidget(cancel)
        row.addWidget(self.send)
        v.addLayout(row)
        if not is_netid(str(getattr(main.settings, "user", "") or "")):
            self.text.setEnabled(False)
            self.named.setEnabled(False)
            self.error.setText("Sign in with your NetID to ask a question, so the answer can find you.")
            self.error.show()
        self.text.textChanged.connect(self._ready)
        self._ready()
        self.text.setFocus()

    def _mini(self, q: dict) -> QtWidgets.QFrame:
        f = QtWidgets.QFrame(objectName="mini")
        f.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QtWidgets.QVBoxLayout(f)
        col.setContentsMargins(10, 7, 10, 7)
        col.setSpacing(2)
        words = q["text"].strip()
        said = QtWidgets.QLabel(f"<b>{_esc(words[:160])}{'…' if len(words) > 160 else ''}</b>")
        said.setWordWrap(True)
        col.addWidget(said)
        a = q["answers"][-1] if q["answers"] else None
        col.addWidget(QtWidgets.QLabel(f'Answered by {_esc(a["by"])}{_role_tag(a.get("role", ""))} · {_esc(a["when"])}'
                                       if a else "Waiting for an answer", objectName="hint"))
        return f

    def _ready(self, *_) -> None:
        self.send.setEnabled(self.text.isEnabled() and bool(self.text.toPlainText().strip()))

    def _send(self) -> None:
        self.send.setEnabled(False)
        self.send.setText("Sending…")
        self.error.hide()
        hub(self.main).ask(self.text.toPlainText(), self.where, self.named.isChecked(), self._sent)

    def _sent(self, answer: dict) -> None:
        try:
            if answer.get("ok"):
                bar = getattr(self.main, "statusBar", None)
                if bar:
                    bar().showMessage("✓ Question sent: everyone can read it once it's in Questions and answers", 6000)
                check(self.main)
                return self.accept()
            self.error.setText(answer.get("error") or "It couldn't be sent.")
            self.error.show()
            self.send.setText("Ask")
            self._ready()
        except RuntimeError:            # closed before GitHub answered
            pass


# -- the board everyone reads -------------------------------------------------------------------------
class BoardDialog(QtWidgets.QDialog):
    """Questions and answers: every question, newest first; All, this place, or Yours; a search.
    Opening it marks the answers to your own questions read."""

    def __init__(self, main, where: str = "", parent=None):
        super().__init__(parent or main)
        self.main, self.where = main, where
        self.items = list(getattr(hub(main), "qa_items", []))
        self.setWindowTitle(BOARD)
        self.setObjectName("qa")
        self.setStyleSheet(_STYLE)
        lightdark.follow(self)
        self.resize(660, 640)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 14)
        v.addWidget(_bold(BOARD, 15))
        row = QtWidgets.QHBoxLayout()
        self.filter = QtWidgets.QButtonGroup(self)
        for key, text in (("all", "All"), ("here", where), ("mine", "Yours")):
            if not text:
                continue
            b = QtWidgets.QPushButton(text, objectName="chip")
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.setProperty("key", key)
            self.filter.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setFixedWidth(180)
        row.addWidget(self.search)
        v.addLayout(row)
        self.status = QtWidgets.QLabel("Asking GitHub…", objectName="hint")
        v.addWidget(self.status)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        v.addWidget(self.scroll, 1)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        new = QtWidgets.QPushButton("Ask a question…")
        new.clicked.connect(self._ask)
        close = QtWidgets.QPushButton("Close", objectName="go")
        close.clicked.connect(self.accept)
        buttons.addWidget(new)
        buttons.addWidget(close)
        v.addLayout(buttons)
        self.filter.buttonToggled.connect(lambda *_: self._fill())
        self.search.textChanged.connect(lambda *_: self._fill())
        self._seen = _seen(main)
        self._fill()
        hub(main).questions(self._got)

    def _got(self, answer: dict) -> None:
        try:
            if "error" in answer:
                return self.status.setText(f"Couldn't fetch the questions: {answer['error']}")
            self.items = answer["items"]
            self._fill()
            _got_items(self.main, self.items)
            mark_read(self.main)
        except RuntimeError:
            pass

    def _ask(self) -> None:
        AskDialog(self.main, self.where, self).exec()
        self.items = list(getattr(hub(self.main), "qa_items", self.items))
        self._fill()

    def _fill(self) -> None:
        key = self.filter.checkedButton().property("key") if self.filter.checkedButton() else "all"
        words = self.search.text().strip().lower()
        shown = [q for q in self.items
                 if (q["state"] != "hidden" or q["mine"])
                 and (key == "all" or (key == "here" and q["where"] == self.where) or (key == "mine" and q["mine"]))
                 and (not words or words in (q["text"] + " " + " ".join(a["text"] for a in q["answers"])).lower())]
        visible = [q for q in self.items if q["state"] != "hidden"]
        if self.items or "Asking" not in self.status.text():
            answered = sum(q["state"] == "answered" for q in visible)
            self.status.setText(f"{len(visible)} question{'s' * (len(visible) != 1)} · {answered} answered"
                                if visible else "No questions yet: ask the first one.")
        body = QtWidgets.QWidget(objectName="qa")
        col = QtWidgets.QVBoxLayout(body)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(0)
        for q in shown:
            col.addWidget(self._row(q))
        if not shown and self.items:
            col.addWidget(_hint("Nothing here matches."))
        col.addStretch(1)
        self.scroll.setWidget(body)

    def _row(self, q: dict) -> QtWidgets.QFrame:
        f = QtWidgets.QFrame(objectName="item")
        v = QtWidgets.QVBoxLayout(f)
        v.setContentsMargins(0, 11, 0, 11)
        v.setSpacing(5)
        new = q["mine"] and any(a["id"] not in self._seen for a in q["answers"])
        state = {"open": ('<span style="color:#9a6700;font-weight:600">Waiting for an instructor</span>'),
                 "hidden": ('<span style="color:#5c6370;font-weight:600">Hidden by the instructors</span>')}.get(q["state"], "")
        you = ('<span style="background-color:#eceef1;font-weight:600;font-size:11px">&nbsp;You&nbsp;</span>'
               if q["mine"] else f'<span style="color:#5c6370">{_esc(_asker(q))}</span>')
        head = QtWidgets.QLabel((f'<span style="color:{PURPLE}">●</span> ' if new else "")
                                + f'{_where_tag(q["where"])} {you}<span style="color:#5c6370"> · {_esc(q["when"])}</span>'
                                + (f"&nbsp;&nbsp; {state}" if state else ""))
        v.addWidget(head)
        said = QtWidgets.QLabel(f"<b>{_esc(q['text']).replace(chr(10), '<br>')}</b>")
        said.setWordWrap(True)
        said.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(said)
        if q["state"] == "hidden" and q["why"]:
            v.addWidget(_hint(f"Why: {q['why']}"))
        for a in q["answers"]:
            v.addWidget(_answer_label(a))
        student = not q["mine"] and q["state"] != "hidden" and not answerer_role(self.main.settings) \
            and is_netid(str(getattr(self.main.settings, "user", "") or ""))
        if student:
            row = QtWidgets.QHBoxLayout()
            if q["state"] == "open":
                too = QtWidgets.QPushButton(objectName="chip")
                too.setCheckable(True)
                too.setChecked(q["too_me"])
                self._too_text(too, q)
                too.clicked.connect(lambda on, q=q, b=too: self._too(q, b, on))
                row.addWidget(too)
            reply = QtWidgets.QPushButton("Answer it…", objectName="chip")
            reply.clicked.connect(lambda _=False, q=q: self._answer(q))
            row.addWidget(reply)
            row.addStretch(1)
            v.addLayout(row)
        if q["too"] and not (student and q["state"] == "open"):
            v.addWidget(_hint(f"✋ {q['too']} other{'s' * (q['too'] != 1)} had this question too"))
        return f

    def _answer(self, q: dict) -> None:
        if StudentAnswerDialog(self.main, q, self).exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._fill()                    # the answer is already on q (quizzes.student_answer): no fetch

    @staticmethod
    def _too_text(b: QtWidgets.QPushButton, q: dict) -> None:
        b.setText("✋ I have this question too" + (f" · {q['too']}" if q["too"] else ""))
        b.setToolTip("Press again to take it back" if q["too_me"] else
                     "Instructors answer the questions most students share first")

    def _too(self, q: dict, b: QtWidgets.QPushButton, on: bool) -> None:
        b.setEnabled(False)

        def done(answer):
            try:
                b.setEnabled(True)
                if "error" in answer:
                    b.setChecked(not on)
                    return self.status.setText(f"Couldn't send that: {answer['error']}")
                q["too_me"], q["too"] = on, max(0, q["too"] + (1 if on else -1))
                self._too_text(b, q)
            except RuntimeError:
                pass
        hub(self.main).me_too(q["number"], on, done)


class StudentAnswerDialog(QtWidgets.QDialog):
    """A student's answer to someone else's question: the words and whether to show the NetID."""

    def __init__(self, main, q: dict, parent=None):
        super().__init__(parent or main)
        self.main, self.q = main, q
        self.setWindowTitle("Answer a question")
        self.setObjectName("qa")
        self.setStyleSheet(_STYLE)
        lightdark.follow(self)
        self.setMinimumWidth(500)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(8)
        v.addWidget(QtWidgets.QLabel(f'{_where_tag(q["where"])} <span style="color:#5c6370">{_esc(_asker(q))} · {_esc(q["when"])}</span>'))
        said = QtWidgets.QLabel(f"<b>{_esc(q['text']).replace(chr(10), '<br>')}</b>")
        said.setWordWrap(True)
        v.addWidget(said)
        v.addWidget(_bold("Your answer", 10))
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setFixedHeight(96)
        v.addWidget(self.text)
        self.named = QtWidgets.QCheckBox("Show my NetID with the answer")
        v.addWidget(self.named)
        v.addWidget(_hint("Everyone can read it, marked as a student answer. An instructor or TA may still "
                          "answer, or hide it."))
        self.error = QtWidgets.QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        v.addWidget(self.error)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.send = QtWidgets.QPushButton("Post answer", objectName="go")
        self.send.setDefault(True)
        self.send.clicked.connect(self._send)
        row.addWidget(cancel)
        row.addWidget(self.send)
        v.addLayout(row)
        self.text.textChanged.connect(lambda: self.send.setEnabled(bool(self.text.toPlainText().strip())))
        self.send.setEnabled(False)
        self.text.setFocus()

    def _send(self) -> None:
        self.send.setEnabled(False)
        self.send.setText("Sending…")
        hub(self.main).student_answer(self.q, self.text.toPlainText(), self.named.isChecked(), self._sent)

    def _sent(self, answer: dict) -> None:
        try:
            if answer.get("ok"):
                return self.accept()
            self.error.setText(answer.get("error") or "It couldn't be sent.")
            self.error.show()
            self.send.setText("Post answer")
            self.send.setEnabled(True)
        except RuntimeError:
            pass


# -- the Instructor tab's Questions ---------------------------------------------------------------------
class QuestionsSection(QtWidgets.QWidget):
    """Waiting (most shared first), Answered and Hidden; the question picked, with who asked
    (instructors only), the answer to post or change, and Hide from students."""
    count = QtCore.pyqtSignal(int)          # questions waiting, whenever that's known again

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main, self.items, self.current = main, [], None
        self.setObjectName("qa")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(_STYLE)
        lightdark.follow(self)
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        left = QtWidgets.QVBoxLayout()
        left.setContentsMargins(12, 12, 0, 0)
        top = QtWidgets.QHBoxLayout()
        self.filter = QtWidgets.QButtonGroup(self)
        self.chips = {}
        for key, text in (("open", "Waiting"), ("answered", "Answered"), ("hidden", "Hidden")):
            b = QtWidgets.QPushButton(text, objectName="chip")
            b.setCheckable(True)
            b.setChecked(key == "open")
            b.setProperty("key", key)
            self.filter.addButton(b)
            self.chips[key] = b
            top.addWidget(b)
        top.addStretch(1)
        left.addLayout(top)
        self.status = QtWidgets.QLabel("Asking GitHub…", objectName="hint")
        left.addWidget(self.status)
        self.list = QtWidgets.QListWidget()
        self.list.setWordWrap(True)
        self.list.setFixedWidth(330)
        self.list.currentRowChanged.connect(self._pick)
        left.addWidget(self.list, 1)
        h.addLayout(left)
        self.detail = QtWidgets.QWidget()
        d = QtWidgets.QVBoxLayout(self.detail)
        d.setContentsMargins(22, 18, 22, 14)
        d.setSpacing(8)
        head = QtWidgets.QHBoxLayout()
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        head.addWidget(self.head, 1)
        refresh = QtWidgets.QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        head.addWidget(refresh, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        d.addLayout(head)
        self.said = QtWidgets.QLabel()
        self.said.setWordWrap(True)
        self.said.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        d.addWidget(self.said)
        self.too = QtWidgets.QLabel(objectName="sub")
        d.addWidget(self.too)
        self.answers = QtWidgets.QVBoxLayout()
        d.addLayout(self.answers)
        d.addSpacing(6)
        self.your = _bold("Your answer", 10)
        d.addWidget(self.your)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setPlaceholderText("What every student will read")
        self.text.setMinimumHeight(120)
        d.addWidget(self.text)
        self.hint = _hint("")
        d.addWidget(self.hint)
        self.error = QtWidgets.QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        d.addWidget(self.error)
        row = QtWidgets.QHBoxLayout()
        self.hide_btn = QtWidgets.QPushButton("Hide from students…", objectName="danger")
        self.hide_btn.clicked.connect(self._hide)
        row.addWidget(self.hide_btn)
        row.addStretch(1)
        self.post = QtWidgets.QPushButton("Post answer", objectName="go")
        self.post.clicked.connect(self._post)
        row.addWidget(self.post)
        d.addLayout(row)
        d.addStretch(1)
        h.addWidget(self.detail, 1)
        self.filter.buttonToggled.connect(lambda *_: self._fill())
        self.text.textChanged.connect(self._ready)
        self._pick(-1)
        self.refresh()

    def refresh(self) -> None:
        self.status.setText("Asking GitHub…")
        hub(self.main).questions(self._got)

    def _got(self, answer: dict) -> None:
        try:
            if "error" in answer:
                return self.status.setText(answer["error"])
            self.items = answer["items"]
            self.status.setText("")
            n = waiting(self.items)
            self.count.emit(n)
            for key, text in (("open", "Waiting"), ("answered", "Answered"), ("hidden", "Hidden")):
                k = sum(q["state"] == key for q in self.items)
                self.chips[key].setText(f"{text} ({k})" if k else text)
            self._fill()
        except RuntimeError:
            pass

    def _shown(self) -> list:
        key = self.filter.checkedButton().property("key")
        shown = [q for q in self.items if q["state"] == key]
        if key == "open":
            shown.sort(key=lambda q: -q["too"])          # most shared first, newest first among equals
        return shown

    def _fill(self) -> None:
        keep = self.current["number"] if self.current else None
        self.shown = self._shown()
        self.list.blockSignals(True)
        self.list.clear()
        for q in self.shown:
            words = q["text"].strip().replace("\n", " ")
            too = f"✋ {q['too']}   " if q["too"] else ""
            self.list.addItem(f"{too}{q['where'] or 'Newt'} · {q['by'] or '?'} · {q['when']}\n"
                              f"{words[:110]}{'…' if len(words) > 110 else ''}")
        self.list.blockSignals(False)
        row = next((i for i, q in enumerate(self.shown) if q["number"] == keep), 0 if self.shown else -1)
        self.list.setCurrentRow(row)
        self._pick(row)
        if not self.shown and not self.status.text():
            self.status.setText("Nothing here.")

    def _pick(self, row: int) -> None:
        q = self.current = self.shown[row] if 0 <= row < len(getattr(self, "shown", [])) else None
        for w in (self.head, self.said, self.too, self.your, self.text, self.hint, self.hide_btn, self.post):
            w.setVisible(q is not None)
        self.error.hide()
        while self.answers.count():
            w = self.answers.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        if q is None:
            return
        named = ("students see their NetID" if q["named"] else "asked without their NetID: students see “A student”")
        self.head.setText(f'{_where_tag(q["where"])} <span style="color:#5c6370">from</span> <b>{_esc(q["by"])}</b>'
                          f' <span style="color:#5c6370;font-size:11px">🔒 {named}</span>'
                          f'<span style="color:#5c6370"> · {_esc(q["when"])}'
                          + (f' · Newt {_esc(q["version"])}' if q["version"] else "") + "</span>")
        self.said.setText(f'<span style="font-size:15px;font-weight:600">“{_esc(q["text"]).replace(chr(10), "<br>")}”</span>')
        self.too.setText(f"✋ {q['too']} other student{'s' * (q['too'] != 1)} "
                         f"{'have' if q['too'] != 1 else 'has'} this question too" if q["too"] else "")
        self.too.setVisible(bool(q["too"]))
        if q["state"] == "hidden":
            self.answers.addWidget(_hint("Hidden from students" + (f": {q['why']}" if q["why"] else ".")))
        for a in q["answers"]:
            self.answers.addWidget(_answer_label(a, self._hide_answer))
        me = hub(self.main).editor()
        own = next((a for a in reversed(q["answers"]) if a["by"] == me and a["role"] in STAFF), None)
        self.text.setPlainText(own["text"] if own else "")
        self.post.setText("Change answer" if own else "Post answer")
        role = answerer_role(self.main.settings)
        self.hint.setText(f"Every student sees this, under your name: {me}"
                          f" ({_ROLE.get(role, (role,))[0].title()}). You can change it later.")
        self.hide_btn.setVisible(q["state"] != "hidden")
        self._ready()

    def _hide_answer(self, a: dict) -> None:
        why, ok = QtWidgets.QInputDialog.getText(
            self, "Hide a student answer", "Why? (wrong, off topic…)\nThe student who wrote it reads this; "
                                           "other instructors see it in the Edit Trace.")
        if ok:
            hub(self.main).hide_answer(self.current, a, why, self._done)

    def _ready(self, *_) -> None:
        self.post.setEnabled(self.current is not None and bool(self.text.toPlainText().strip()))

    def _post(self) -> None:
        q = self.current
        self.post.setEnabled(False)
        self.post.setText("Posting…")
        hub(self.main).answer_question(q, self.text.toPlainText(), self._done)

    def _hide(self) -> None:
        q = self.current
        why, ok = QtWidgets.QInputDialog.getText(
            self, "Hide from students", "Why? (a repeat, off topic, private…)\nThe student who asked reads this; "
                                        "other instructors see it in the Edit Trace.")
        if not ok:
            return
        self.hide_btn.setEnabled(False)
        hub(self.main).hide_question(q, why, self._done)

    def _done(self, answer: dict) -> None:
        try:
            self.hide_btn.setEnabled(True)
            if "error" in answer:
                self.error.setText(answer["error"])
                self.error.show()
                return self._ready()
            self._got({"items": self.items})        # already updated in place (quizzes.py): no fetch
        except RuntimeError:
            pass
