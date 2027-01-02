"""Eft's drawer: the help chatbot (eft.py finds the answers), on the right of the window in the
guides' place. Opened by Ask Eft by the bell, or Learn › Ask Eft.

Students have it only once the instructor turns it on: What Students See › Controls › Eft
(control:eft, visibility.py), which starts hidden like everything else there.

Nothing typed here leaves the computer or is kept: the chat goes when Newt closes, or with Clear.
"""
from __future__ import annotations

import threading
from html import escape

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import eft, style, visibility

KEY = "eft"                       # its name in What Students See (control:eft)
NAME = "Eft, the help chatbot"
WIDTH = 370
TURNS = 40                        # the chat keeps this many questions
STARTERS = ("How do I save my recording?", "Why are there no trials in the list?", "How do I fit a line?")


def allowed() -> bool:
    return visibility.shown(f"control:{KEY}")


def _shown(p: eft.Passage) -> bool:
    """Not from a guide the instructor has hidden."""
    file = p.link.partition("#")[0]
    return not file.endswith(".html") or visibility.shown(f"guide:{file}")


class EftDrawer(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self._mode = style.LIGHT
        self.turns: list[tuple[str, eft.Answer]] = []
        self.setObjectName("eft")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(300)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(12, 6, 6, 6)
        head.setSpacing(8)
        face = QtWidgets.QLabel()
        face.setPixmap(icon().pixmap(QtCore.QSize(22, 22), self.devicePixelRatioF()))
        head.addWidget(face)
        head.addWidget(QtWidgets.QLabel("<b>Eft</b>"))
        head.addStretch(1)
        self.btn_clear = QtWidgets.QPushButton("Clear")
        self.btn_clear.setToolTip("Start the chat over")
        self.btn_clear.clicked.connect(self.clear)
        head.addWidget(self.btn_clear)
        close = QtWidgets.QToolButton(text="×")
        close.setToolTip("Close Eft")
        close.clicked.connect(self.hide)
        head.addWidget(close)
        v.addLayout(head)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setObjectName("eftLog")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.scroll, 1)

        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(8)
        self.box = QtWidgets.QLineEdit(placeholderText="Ask how to do something in Newt")
        self.box.setMaxLength(300)
        self.box.setToolTip("Type a question about using Newt, then press Enter")
        self.box.returnPressed.connect(self._send)
        row.addWidget(self.box, 1)
        go = QtWidgets.QPushButton("Ask", objectName="eftGo")
        go.clicked.connect(self._send)
        row.addWidget(go)
        v.addLayout(row)
        self._draw()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        threading.Thread(target=eft.warm, daemon=True).start()     # read the guides before the first question

    # -- asking ----------------------------------------------------------------------------------
    def _send(self) -> None:
        text = " ".join(self.box.text().split())
        if text:
            self.box.clear()
            self.ask(text)

    def ask(self, question: str) -> None:
        self.turns = [*self.turns, (question, eft.answer(question, _shown))][-TURNS:]
        self._draw()

    def clear(self) -> None:
        self.turns = []
        self._draw()
        self.box.setFocus()

    def _go(self, link: str) -> None:
        if link == "dictionary":
            self.main.open_dictionary()
        else:
            self.main.open_guide(link)

    def _question(self) -> None:
        from . import questions
        questions.ask(self.main)

    # -- the chat --------------------------------------------------------------------------------
    def _draw(self) -> None:
        """Draw the chat afresh (a few labels: also when the theme changes)."""
        t = style.tokens(self._mode)
        page = QtWidgets.QWidget(objectName="eftPage")
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(12, 14, 12, 14)
        v.setSpacing(6)
        last = None
        if not self.turns:
            v.addWidget(self._text("Hi, I’m Eft. Ask me how to do something in Newt."))
            for s in STARTERS:
                self._button(v, s, lambda _=False, s=s: self.ask(s))
        for question, a in self.turns:
            last = self._bubble(v, question)
            if a.kind == "found":
                for text in a.text:
                    v.addWidget(self._text(text))
                best = f"{escape(a.best.source)} › {escape(a.best.title)}"
                v.addWidget(self._text(f"<b>{self._link(a.best.link, best, t)}</b>" if a.best.link
                                       else f"<span style='color:{t['subtle']}'>{best}</span>"))
                if a.more:
                    v.addWidget(self._text(f"<span style='color:{t['subtle']}'>See also</span> " + " · ".join(
                        self._link(m.link, escape(m.title), t) for m in a.more)))
            elif a.kind == "hello":
                v.addWidget(self._text("Hi! Ask me how to do something in Newt, such as saving a recording."))
            elif a.kind == "science":
                v.addWidget(self._text("I only know how to use Newt. For the science, try a lesson, or ask your instructors."))
                row = QtWidgets.QHBoxLayout()
                if visibility.shown("page:lessonhome"):
                    self._button(row, "Lessons", lambda: self.main.tabs.show_tab("lessonhome"))
                self._button(row, "Ask a question…", self._question)
                row.addStretch(1)
                v.addLayout(row)
            else:
                v.addWidget(self._text("I couldn’t find that in Newt’s guides. Try other words, or ask your instructors."))
                self._button(v, "Ask a question…", self._question)
            v.addSpacing(12)
        v.addStretch(1)
        self.scroll.setWidget(page)
        self.btn_clear.setEnabled(bool(self.turns))
        if last is not None:            # the newest question at the top, so a long answer is read from its start
            QtCore.QTimer(page, singleShot=True, timeout=lambda: self._to(page, last)).start(0)

    def _to(self, page: QtWidgets.QWidget, bubble: QtWidgets.QWidget) -> None:
        if self.scroll.widget() is page:
            page.layout().activate()
            self.scroll.verticalScrollBar().setValue(max(0, bubble.y() - 10))

    @staticmethod
    def _link(to: str, words: str, t: dict) -> str:
        return f"<a href='{escape(to, quote=True)}' style='color:{t['link']}; text-decoration:none'>{words}</a>"

    def _text(self, html: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(html)
        lab.setTextFormat(QtCore.Qt.TextFormat.RichText)
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextBrowserInteraction)
        lab.linkActivated.connect(self._go)
        return lab

    def _bubble(self, v, question: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(question, objectName="eftAsked")
        lab.setTextFormat(QtCore.Qt.TextFormat.PlainText)        # typed by the student: never read as HTML
        lab.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        if lab.fontMetrics().horizontalAdvance(question) > 230:
            lab.setWordWrap(True)
            row.addWidget(lab, 6)
        else:
            row.addWidget(lab)
        v.addLayout(row)
        return lab

    def _button(self, to, text: str, do) -> None:
        b = QtWidgets.QPushButton(text)
        b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(do)
        to.addWidget(b, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"""
QWidget#eft, QWidget#eftPage, QScrollArea#eftLog {{ background: {t['panel']}; }}
QLabel#eftAsked {{ background: {t['selection']}; border-radius: 10px; padding: 7px 11px; }}
QPushButton#eftGo {{ background: {style.START}; color: white; font-weight: 600; }}
""")
        self._draw()


def icon() -> QtGui.QIcon:
    return QtGui.QIcon(str(style.ICON_DIR / "icon_128.png"))


class EftButton(QtWidgets.QPushButton):
    """Ask Eft, by the bell: opens the drawer, or closes it."""

    def __init__(self, main):
        super().__init__("Ask Eft")
        self.setIcon(icon())
        self.setIconSize(QtCore.QSize(20, 20))
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Ask Eft, the help chatbot, how to do something in Newt")
        self.clicked.connect(main.toggle_eft)
