"""Leave a suggestion here…: a right-click anywhere in Newt takes a picture of the window, ringed
where the click was, and sends it to the instructor with a note (a kind and the student's words).

The notes go to the private suggestions repository (quizzes.SUGGEST_REPO), the same place as the
guides' quiz suggestions. Only the instructor reads them, in the Instructor tab's
Suggestions (usageview.py): every note, newest first, with its picture; Done or Dismiss takes it off
the list, with an optional reply to the student.

The student's side: Your suggestions and replies (in every right-click menu) lists what they sent,
whether it was done, dismissed or is still waiting, and the instructor's replies; soon after Newt
opens, the bell in the corner (bell.py) counts the replies they haven't read.
"""
from __future__ import annotations

import json
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import codeview
from .quizzes import NOTE_KINDS, hub
from .users import is_admin, is_netid

ENTRY = "✎ Leave a suggestion here…"
MINE = "Your suggestions and replies"
SEEN = "suggest_replies_seen"   # settings: the replies this user has read (comment ids, as JSON)
PURPLE = "#7a4fd0"
WIDEST = 1600            # the picture sent, at most this many pixels across


def install() -> None:
    """Put Leave a suggestion here… in every right-click menu of Newt (once for the app)."""
    if all(text != ENTRY for text, _ in codeview._EXTRAS):
        codeview.add_menu_entry(ENTRY, lambda widget, point: leave(main_of(widget), widget, point))
        codeview.add_menu_entry(_mine_entry, lambda widget, point: open_mine(main_of(widget)))


def _mine_entry() -> str:
    main = main_of(None)
    if main is None or not is_netid(str(getattr(main.settings, "user", "") or "")):
        return ""
    n = len(unread(main))
    return f"{MINE} ({n} new)" if n else MINE


# -- the student's replies -------------------------------------------------------------------------
def _seen(main) -> set:
    try:
        return set(json.loads(str(main.settings.value(SEEN, "") or "[]")))
    except (ValueError, TypeError):
        return set()


def unread(main) -> list:
    """The replies not yet read, from the last time this user's suggestions were fetched."""
    seen = _seen(main)
    return [r for i in getattr(hub(main), "mine_items", []) for r in i["replies"] if r["id"] not in seen]


def mark_read(main) -> None:
    ids = _seen(main) | {r["id"] for i in getattr(hub(main), "mine_items", []) for r in i["replies"]}
    main.settings.setValue(SEEN, json.dumps(sorted(ids)))
    from . import bell
    bell.refresh(main)


def check_replies(main) -> None:
    """Soon after Newt opens: fetch this user's suggestions; unread replies show on the bell (bell.py)."""
    if not is_netid(str(getattr(main.settings, "user", "") or "")):
        return              # replies follow a NetID: not a guest, nor a card from before NetIDs

    def got(answer):
        if "error" in answer:
            return
        hub(main).mine_items = answer["items"]
        from . import bell
        bell.refresh(main)
    hub(main).mine(got)


def open_mine(main) -> None:
    if main is None:
        return
    MineDialog(main, main).exec()


def main_of(widget):
    """The Newt window a widget is in (a dialog's owner), else the one in front."""
    w = widget
    while w is not None:
        if isinstance(w, QtWidgets.QMainWindow) and hasattr(w, "settings"):
            return w
        w = w.parentWidget()
    shown = [w for w in QtWidgets.QApplication.topLevelWidgets()
             if isinstance(w, QtWidgets.QMainWindow) and hasattr(w, "settings") and w.isVisible()]
    return next((w for w in shown if w.isActiveWindow()), shown[0] if shown else None)


def waiting(main):
    """How many suggestions wait for the instructor, as last known; asks GitHub again for next time."""
    h = hub(main)
    if is_admin(main.settings):
        h.inbox(lambda answer: None)
    return h.inbox_count


def where_of(main, widget) -> tuple[str, str]:
    """Where a right-click was, in words (the tab, the guide or the window) and the Newt file behind it."""
    window = widget.window() if widget is not None else main
    words, w = "", widget
    pages = {id(p): pid for pid, p in getattr(getattr(main, "tabs", None), "pages", {}).items()}
    drawer = getattr(main, "guide_drawer", None)
    while w is not None and not words:
        if drawer is not None and w is drawer:
            words = f"Guide: {getattr(drawer, '_shown', '') or 'the guides'}"
        elif id(w) in pages:
            words = main.tabs.names.get(pages[id(w)], "")
        elif getattr(w, "what", None) and isinstance(w.what, str):
            words = w.what
        w = w.parentWidget()
    if window is not main:
        words = " · ".join(x for x in (window.windowTitle(), words) if x)
    found = codeview.classes_of(widget)
    file = f"{Path(found[0][1]).name}: {found[0][0]}" if found else ""
    return words or "The main window", file


def picture(window: QtWidgets.QWidget, point: QtCore.QPoint) -> QtGui.QImage:
    """The window as it looks, ringed in purple where `point` (screen coordinates) is."""
    shot = window.grab()
    at = QtCore.QPointF(window.mapFromGlobal(point))
    p = QtGui.QPainter(shot)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    for width, colour in ((7, "#ffffff"), (3.5, PURPLE)):
        p.setPen(QtGui.QPen(QtGui.QColor(colour), width))
        p.drawEllipse(at, 22, 22)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(PURPLE))
    p.drawEllipse(at, 3.5, 3.5)
    p.end()
    image = shot.toImage()
    if image.width() > WIDEST:
        image = image.scaledToWidth(WIDEST, QtCore.Qt.TransformationMode.SmoothTransformation)
    return image


def png_of(image: QtGui.QImage) -> bytes:
    data = QtCore.QByteArray()
    buf = QtCore.QBuffer(data)
    buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(data)


def leave(main, widget, point: QtCore.QPoint) -> None:
    """Take the picture once the menu has gone, then ask for the note."""
    if main is None:
        return
    window = widget.window() if widget is not None else main

    def ask():
        where, file = where_of(main, widget)
        SuggestDialog(main, picture(window, point), where, file, window).exec()
    QtCore.QTimer.singleShot(60, ask)


_STYLE = f"""
    #sugg {{ background: #ffffff; }}
    #sugg QLabel {{ color: #1f2328; background: transparent; }}
    #sugg QLabel#sub, #sugg QLabel#hint {{ color: #5c6370; }}
    #sugg QLabel#error {{ color: #b42318; }}
    #sugg QLabel#shot {{ border: 1px solid #d0d5dc; border-radius: 6px; }}
    #sugg QPlainTextEdit {{ background: #fff; color: #1f2328; border: 1px solid #c9ced6;
                            border-radius: 8px; padding: 6px 8px; }}
    #sugg QPlainTextEdit:focus {{ border-color: {PURPLE}; }}
    #sugg QPushButton {{ background: #e3e6ea; color: #1f2328; border: 0; border-radius: 8px; padding: 7px 16px; }}
    #sugg QPushButton#kind {{ background: #fff; border: 1px solid #c9ced6; border-radius: 15px; padding: 5px 14px; }}
    #sugg QPushButton#kind:checked {{ background: #f1ebfd; border-color: {PURPLE}; color: #4b2a96; font-weight: 600; }}
    #sugg QPushButton#send {{ background: {PURPLE}; color: #fff; font-weight: 600; }}
    #sugg QPushButton#send:disabled {{ background: #c8b8ec; }}"""


def _bold(text: str, size: float) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    f = label.font()
    f.setPointSizeF(size)
    f.setBold(True)
    label.setFont(f)
    return label


class SuggestDialog(QtWidgets.QDialog):
    """A suggestion for the instructor: the ringed picture, what kind it is, and the student's words."""

    def __init__(self, main, image: QtGui.QImage, where: str, file: str, parent=None):
        super().__init__(parent or main)
        self.main, self.image, self.where, self.file = main, image, where, file
        self.setWindowTitle("Leave a suggestion")
        self.setObjectName("sugg")
        self.setStyleSheet(_STYLE)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 16)
        v.setSpacing(8)
        v.addWidget(_bold("A suggestion for the instructor", 16))
        sub = QtWidgets.QLabel(f"On: {where}")
        sub.setObjectName("sub")
        v.addWidget(sub)
        shot = QtWidgets.QLabel()
        shot.setObjectName("shot")
        shot.setPixmap(QtGui.QPixmap.fromImage(image).scaled(
            520, 300, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation))
        shot.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        v.addWidget(shot)
        row = QtWidgets.QHBoxLayout()
        self.kinds = QtWidgets.QButtonGroup(self)
        for key, text in NOTE_KINDS:
            b = QtWidgets.QPushButton(text)
            b.setObjectName("kind")
            b.setCheckable(True)
            b.setProperty("key", key)
            self.kinds.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setPlaceholderText("What did you notice, or what would you change?")
        self.text.setFixedHeight(96)
        v.addWidget(self.text)
        hint = QtWidgets.QLabel("Sent with your name and this picture of the window, to the instructor only.")
        hint.setObjectName("hint")
        v.addWidget(hint)
        self.error = QtWidgets.QLabel()
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.error.hide()
        v.addWidget(self.error)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.send = QtWidgets.QPushButton("Send suggestion")
        self.send.setObjectName("send")
        self.send.setDefault(True)
        self.send.clicked.connect(self._send)
        buttons.addWidget(cancel)
        buttons.addWidget(self.send)
        v.addLayout(buttons)
        self.kinds.buttonToggled.connect(self._ready)
        self.text.textChanged.connect(self._ready)
        self._ready()
        self.text.setFocus()

    def _ready(self, *_) -> None:
        self.send.setEnabled(self.kinds.checkedButton() is not None and bool(self.text.toPlainText().strip()))

    def _send(self) -> None:
        self.send.setEnabled(False)
        self.send.setText("Sending…")
        self.error.hide()
        note = {"type": self.kinds.checkedButton().property("key"), "text": self.text.toPlainText().strip(),
                "where": self.where, "file": self.file}
        hub(self.main).send_note(note, png_of(self.image), self._sent)

    def _sent(self, answer: dict) -> None:
        if answer.get("ok"):
            bar = getattr(self.main, "statusBar", None)
            if bar:
                bar().showMessage("✓ Suggestion sent to the instructor", 6000)
            self.accept()
            return
        self.error.setText(answer.get("error") or "It couldn't be sent.")
        self.error.show()
        self.send.setText("Send suggestion")
        self._ready()


# -- the instructor's list -------------------------------------------------------------------------
_KIND_TAG = {"wrong": ("Something’s wrong", "#b42318", "#fdecea"),
             "confusion": ("Confusion point", "#9a6700", "#fff4d6"),
             "idea": ("An idea", "#1a7f37", "#e6f4ea"),
             "quiz": ("Quiz", PURPLE, "#f1ebfd")}


class AnswerDialog(QtWidgets.QDialog):
    """Done or Dismiss, and how it was addressed (a line other instructors read in the Edit Trace)."""

    def __init__(self, item: dict, reason: str, parent=None, reply: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Answer the suggestion")
        self.setObjectName("sugg")
        self.setStyleSheet(_STYLE + """
            #sugg QPushButton#kind:checked { background: #e6f4ea; border-color: #1a7f37; color: #1a7f37; }
            #sugg QLabel#reply { background: #f6f2fe; border-radius: 6px; padding: 7px 10px; }""")
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 14)
        v.setSpacing(8)
        text, ink, fill = _KIND_TAG.get(item["type"], _KIND_TAG["idea"])
        head = QtWidgets.QLabel(f'<span style="color:{ink};background-color:{fill};font-weight:600">&nbsp;{text}&nbsp;</span>'
                                f'&nbsp; <span style="color:#5c6370">from {item["by"]} · {item["where"]} · {item["when"]}</span>')
        v.addWidget(head)
        words = item["text"].strip()
        said = QtWidgets.QLabel(f"“{words[:400]}{'…' if len(words) > 400 else ''}”")
        said.setWordWrap(True)
        said.setMaximumWidth(460)
        v.addWidget(said)
        row = QtWidgets.QHBoxLayout()
        self.choice = QtWidgets.QButtonGroup(self)
        for key, label in (("completed", "✓ Done"), ("not_planned", "Dismiss")):
            b = QtWidgets.QPushButton(label, objectName="kind")
            b.setCheckable(True)
            b.setChecked(key == reason)
            b.setProperty("key", key)
            self.choice.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        student = item.get("by") or "the student"
        if reply.strip():                       # typed on the suggestion itself (usage.html); shown, not edited here
            v.addWidget(_bold(f"Your reply to {student}", 10))
            sent = QtWidgets.QLabel(reply.strip(), objectName="reply")
            sent.setWordWrap(True)
            sent.setMaximumWidth(460)
            v.addWidget(sent)
        else:
            hint = QtWidgets.QLabel(f"No reply: {student} sees only whether it was done or dismissed.", objectName="hint")
            hint.setWordWrap(True)
            v.addWidget(hint)
        v.addSpacing(6)
        v.addWidget(_bold("How it was addressed", 10))
        self.how = QtWidgets.QPlainTextEdit()
        self.how.setPlaceholderText("How it was addressed")
        self.how.setFixedHeight(64)
        v.addWidget(self.how)
        hint = QtWidgets.QLabel(f"Optional, one or two lines. {item['by']} doesn’t see it; "
                                "other instructors do, in the Edit Trace.", objectName="hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QtWidgets.QPushButton(objectName="send")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        v.addLayout(buttons)
        self.choice.buttonToggled.connect(lambda *_: self.ok.setText("Mark done" if self.reason() == "completed" else "Dismiss"))
        self.ok.setText("Mark done" if reason == "completed" else "Dismiss")
        self.how.setFocus()

    def reason(self) -> str:
        return self.choice.checkedButton().property("key")


def open_window(main) -> None:
    """The Instructor tab's Suggestions (instructorpage.py, usageview.py)."""
    main.open_instructor("suggest")


_STATE = {"open": ("Waiting", "#9a6700"), "completed": ("✓ Done", "#1a7f37"), "not_planned": ("Dismissed", "#5c6370")}


class MineDialog(QtWidgets.QDialog):
    """Your suggestions and replies: what this user sent, newest first, its state and the instructor's replies.
    Opening it marks every reply read."""

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.setWindowTitle(MINE)
        self.setObjectName("sugg")
        self.setStyleSheet(_STYLE + f"""
            #sugg QLabel#reply {{ background: #f6f2fe; border-radius: 6px; padding: 7px 10px; }}
            #sugg QFrame#item {{ border-top: 1px solid #eceef1; }}""")
        self.resize(600, 560)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 14)
        v.addWidget(_bold(MINE, 15))
        self.status = QtWidgets.QLabel("Asking GitHub…", objectName="hint")
        v.addWidget(self.status)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        body = QtWidgets.QWidget(objectName="sugg")
        self.list = QtWidgets.QVBoxLayout(body)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.addStretch(1)
        scroll.setWidget(body)
        v.addWidget(scroll, 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        close = QtWidgets.QPushButton("Close", objectName="send")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)
        self._seen = _seen(main)
        if getattr(hub(main), "mine_items", None):
            self._fill(hub(main).mine_items)
        hub(main).mine(self._got)

    def _got(self, answer: dict) -> None:
        try:
            if "error" in answer:
                return self.status.setText(f"Couldn't fetch your suggestions: {answer['error']}")
            hub(self.main).mine_items = answer["items"]
            self._fill(answer["items"])
            mark_read(self.main)
        except RuntimeError:            # closed before GitHub answered
            pass

    def _fill(self, items: list) -> None:
        while self.list.count() > 1:
            w = self.list.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        n = sum(len(i["replies"]) for i in items)
        self.status.setText("You haven't left a suggestion yet: right-click anywhere in Newt, then "
                            "Leave a suggestion here…" if not items else
                            f"{len(items)} suggestion{'s' * (len(items) != 1)}, {n} repl{'ies' if n != 1 else 'y'}")
        for i, item in enumerate(items):
            self.list.insertWidget(i, self._row(item))

    def _row(self, item: dict) -> QtWidgets.QWidget:
        f = QtWidgets.QFrame(objectName="item")
        h = QtWidgets.QHBoxLayout(f)
        h.setContentsMargins(0, 10, 0, 10)
        h.setSpacing(12)
        if item["picture"]:
            thumb = QtWidgets.QLabel(objectName="shot")
            thumb.setFixedSize(110, 70)
            thumb.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            h.addWidget(thumb, 0, QtCore.Qt.AlignmentFlag.AlignTop)

            def shown(png, thumb=thumb):
                try:
                    pix = QtGui.QPixmap()
                    if png and pix.loadFromData(png):
                        thumb.setPixmap(pix.scaled(108, 68, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                                   QtCore.Qt.TransformationMode.SmoothTransformation))
                except RuntimeError:
                    pass
            hub(self.main).picture(item["picture"], shown)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(5)
        text, ink, fill = _KIND_TAG.get(item["type"], _KIND_TAG["idea"])
        state, sink = _STATE.get(item["state"], _STATE["completed"])
        new = any(r["id"] not in self._seen for r in item["replies"])
        head = QtWidgets.QLabel(
            (f'<span style="color:{PURPLE}">●</span> ' if new else "")
            + f'<span style="color:{ink};background-color:{fill};font-weight:600">&nbsp;{text}&nbsp;</span>'
            f'&nbsp; <span style="color:#5c6370">{_esc(item["where"])} · {item["when"]}</span>'
            f'&nbsp; <span style="color:{sink};font-weight:600">{state}</span>')
        col.addWidget(head)
        words = item["text"].strip()
        said = QtWidgets.QLabel(f"“{words[:400]}{'…' if len(words) > 400 else ''}”")
        said.setWordWrap(True)
        said.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        col.addWidget(said)
        for r in item["replies"]:
            rep = QtWidgets.QLabel(f'<b style="color:{PURPLE}">{_esc(r["by"])}:</b> {_esc(r["text"])}', objectName="reply")
            rep.setWordWrap(True)
            rep.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            col.addWidget(rep)
        h.addLayout(col, 1)
        return f


def _esc(text: str) -> str:
    import html
    return html.escape(str(text))
