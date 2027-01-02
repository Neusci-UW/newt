"""The bell in the corner box: one place for what's unread, with a count, and a list under it.

It gathers what Newt already keeps track of: answers to your questions (questions.py), replies to your suggestions (suggestions.py), things
newly shown by the instructor (whatsnew.py) and, for the instructor, suggestions waiting for an
answer and questions waiting (instructorpage.py, questions.py). Each source tells the bell to look again (refresh) when it changes.
Clicking a row opens it; Mark all read clears the replies and What's New. The instructor's
waiting suggestions stay until they're answered.
"""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import lightdark
from .style import PURPLE

_TAGS = {"enroll": ("CLASS LIST", "#0f766e", "#e6f4f1"),
         "reply": ("REPLY", PURPLE, "#f1ebfd"), "suggest": ("SUGGESTION", "#a15c00", "#fff3e0"),
         "answer": ("ANSWER", "#0f766e", "#e6f4f2"), "question": ("QUESTION", "#a15c00", "#fff3e0")}
_STYLE = """
    #bellPop { background: #ffffff; border: 1px solid #e4e6ea; border-radius: 12px; }
    #bellPop QLabel { color: #1c2220; background: transparent; }
    #bellPop QLabel#head { font-size: 15px; font-weight: 600; }
    #bellPop QLabel#dim { color: #6b726f; font-size: 12px; }
    #bellPop QPushButton#link { color: #1a5fd0; border: 0; background: transparent; font-size: 12px; }
    #bellPop QFrame#row { border-top: 1px solid #f1f2f4; background: #ffffff; }
    #bellPop QFrame#row[new="true"] { background: #f8f5fe; }
    #bellPop QFrame#row:hover { background: #f3f5f8; }
"""


def _bell_icon(ink: str, size: int = 32) -> QtGui.QIcon:
    scale = 2.0
    pix = QtGui.QPixmap(int(size * scale), int(size * scale))
    pix.setDevicePixelRatio(scale)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(ink))
    s = size / 32
    path = QtGui.QPainterPath()
    path.moveTo(16 * s, 5 * s)
    path.cubicTo(10 * s, 5 * s, 8.5 * s, 9.5 * s, 8.5 * s, 14 * s)
    path.lineTo(8.5 * s, 19 * s)
    path.lineTo(6 * s, 23 * s)
    path.lineTo(26 * s, 23 * s)
    path.lineTo(23.5 * s, 19 * s)
    path.lineTo(23.5 * s, 14 * s)
    path.cubicTo(23.5 * s, 9.5 * s, 22 * s, 5 * s, 16 * s, 5 * s)
    p.drawPath(path)
    p.drawEllipse(QtCore.QPointF(16 * s, 25.5 * s), 3 * s, 2.6 * s)
    p.drawEllipse(QtCore.QPointF(16 * s, 4.5 * s), 1.6 * s, 1.6 * s)
    p.end()
    return QtGui.QIcon(pix)


class Bell(QtWidgets.QToolButton):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.n = 0
        self.ink = "#000000"
        self.pop = None
        self.setAutoRaise(True)
        self.setIconSize(QtCore.QSize(28, 28))
        self.setFixedSize(40, 40)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QToolButton { border: 0; background: transparent; padding: 0; }")
        self.clicked.connect(self.open)
        self.refresh()

    def set_ink(self, ink: str) -> None:
        self.ink = ink
        self.setIcon(_bell_icon(ink))
        self.update()

    # -- what's unread ---------------------------------------------------------------------------
    def items(self) -> list[tuple]:
        """(kind, title, detail, new, go) for each row, newest kinds first."""
        from . import suggestions
        from .suggestions import hub
        out = []
        n = getattr(self.main, "_suggest_waiting", 0)
        if n:
            out.append(("suggest", f"{n} suggestion{'s' * (n != 1)} waiting", "Instructor tab", True,
                        lambda: self.main.open_instructor("suggest")))
        n = getattr(self.main, "_questions_open", 0)
        if n:
            out.append(("question", f"{n} question{'s' * (n != 1)} waiting", "Instructor tab", True,
                        lambda: self.main.open_instructor("questions")))
        n = len(getattr(self.main, "_unlisted", []))
        if n:
            out.append(("enroll", f"{n} NetID{'s' * (n != 1)} not on the class list",
                        "Confirm or refuse · Instructor tab, Users", True, lambda: self.main.open_instructor("users")))
        from . import questions
        for a, q in questions.unread(self.main)[:8]:
            words = q["text"].strip()
            out.append(("answer", "A student answered your question" if a.get("role") == "student" else "Your question was answered", f"“{words[:50]}{'…' if len(words) > 50 else ''}” · {a['when']}",
                        True, lambda: questions.open_board(self.main)))
        wn = getattr(self.main, "whats_new", None)
        for key, (kind, title, go) in (wn.items() if wn is not None else []):
            out.append((kind, f"{title} is open", "What's New", True,
                        None if go is None else (lambda key=key, go=go: (wn.drop(key), go()))))
        seen = suggestions._seen(self.main)
        replies = [(r, i) for i in getattr(hub(self.main), "mine_items", []) for r in i["replies"]]
        replies.sort(key=lambda ri: ri[0]["id"] in seen)          # unread first
        for r, i in replies[:8]:
            words = i["text"].strip()
            out.append(("reply", f"{r['by']} replied to your suggestion",
                        f"“{words[:50]}{'…' if len(words) > 50 else ''}” · {i['when']}",
                        r["id"] not in seen, lambda: suggestions.open_mine(self.main)))
        return out

    def refresh(self) -> None:
        self.n = sum(1 for it in self.items() if it[3])
        self.setToolTip(f"{self.n} unread" if self.n else "Notifications")
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.n:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        text = str(self.n) if self.n < 10 else "9+"
        f = p.font()
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        w = max(17, QtGui.QFontMetrics(f).horizontalAdvance(text) + 10)
        r = QtCore.QRectF(self.width() - w, 1, w, 17)
        p.setPen(QtGui.QPen(QtGui.QColor(self.parentWidget().palette().window().color()), 2))
        p.setBrush(QtGui.QColor(PURPLE))
        p.drawRoundedRect(r, 8.5, 8.5)
        p.setPen(QtGui.QColor("#ffffff"))
        p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    # -- the list ------------------------------------------------------------------------------
    def open(self) -> None:
        if self.pop is not None:                 # (kept when it closes, so self.pop is never a deleted widget)
            self.pop.close()
            self.pop.deleteLater()
        self.pop = pop = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        pop.setObjectName("bellPop")
        pop.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        pop.setStyleSheet(_STYLE)
        lightdark.follow(pop)
        pop.setFixedWidth(360)
        v = QtWidgets.QVBoxLayout(pop)
        v.setContentsMargins(0, 0, 0, 6)
        v.setSpacing(0)
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(14, 12, 10, 10)
        head.addWidget(QtWidgets.QLabel("Notifications", objectName="head"), 1)
        items = self.items()
        if any(it[3] and it[0] not in ("suggest", "question") for it in items):
            mark = QtWidgets.QPushButton("Mark all read", objectName="link")
            mark.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            mark.clicked.connect(self.mark_all_read)
            head.addWidget(mark)
        v.addLayout(head)
        if not items:
            empty = QtWidgets.QLabel("You're all caught up.", objectName="dim")
            empty.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, 20, 0, 22)
            v.addWidget(empty)
        for kind, title, detail, new, go in items:
            v.addWidget(self._row(kind, title, detail, new, go))
        pop.adjustSize()
        at = self.mapToGlobal(QtCore.QPoint(self.width() - pop.width(), self.height() + 6))
        pop.move(max(0, at.x()), at.y())
        pop.show()

    def _row(self, kind, title, detail, new, go) -> QtWidgets.QFrame:
        from .whatsnew import _TAGS as WN_TAGS
        f = QtWidgets.QFrame(objectName="row")
        f.setProperty("new", new)
        f.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        f.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        h = QtWidgets.QHBoxLayout(f)
        h.setContentsMargins(12, 10, 14, 10)
        h.setSpacing(9)
        dot = QtWidgets.QLabel("●" if new else "")
        dot.setFixedWidth(9)
        dot.setStyleSheet(f"color:{PURPLE}; font-size:9px;")
        h.addWidget(dot, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(2)
        text, ink, fill = _TAGS.get(kind) or WN_TAGS.get(kind, ("NEW", PURPLE, "#f1ebfd"))
        name = QtWidgets.QLabel(f'<span style="color:{ink};background-color:{fill};font-size:10px;'
                                f'font-weight:700">&nbsp;{text}&nbsp;</span>&nbsp; <b>{_esc(title)}</b>')
        name.setWordWrap(True)
        col.addWidget(name)
        col.addWidget(QtWidgets.QLabel(_esc(detail), objectName="dim"))
        h.addLayout(col, 1)
        if go is not None:
            h.addWidget(QtWidgets.QLabel('<span style="color:#1a5fd0">Open →</span>'), 0,
                        QtCore.Qt.AlignmentFlag.AlignVCenter)

            def press(e, go=go):
                if e.button() == QtCore.Qt.MouseButton.LeftButton:
                    self.pop.close()
                    go()
                    self.refresh()
            f.mousePressEvent = press
        return f

    def mark_all_read(self) -> None:
        from . import questions, suggestions
        suggestions.mark_read(self.main)
        questions.mark_read(self.main)
        wn = getattr(self.main, "whats_new", None)
        if wn is not None:
            wn.done()
        if self.pop is not None:
            self.pop.close()
        self.refresh()


def refresh(main) -> None:
    b = getattr(main, "bell", None)
    if b is not None:
        b.refresh()


def _esc(text: str) -> str:
    import html
    return html.escape(str(text))
