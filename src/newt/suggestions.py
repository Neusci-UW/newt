"""Leave a suggestion here…: a right-click anywhere in Newt takes a picture of the window, ringed
where the click was, and sends it to the instructor with a note (a kind and the student's words).

The notes go to the private suggestions repository (quizzes.SUGGEST_REPO), the same place as the
guides' quiz suggestions. Only the instructor reads them, in the Suggestions window (the avatar
menu's Suggestions…): every note, newest first, with its picture; Done or Dismiss takes it off
the list.
"""
from __future__ import annotations

from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import codeview
from .quizzes import NOTE_KINDS, hub
from .users import is_admin

ENTRY = "✎ Leave a suggestion here…"
PURPLE = "#7a4fd0"
WIDEST = 1600            # the picture sent, at most this many pixels across


def install() -> None:
    """Put Leave a suggestion here… in every right-click menu of Newt (once for the app)."""
    if all(text != ENTRY for text, _ in codeview._EXTRAS):
        codeview.add_menu_entry(ENTRY, lambda widget, point: leave(main_of(widget), widget, point))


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


class SuggestionsWindow(QtWidgets.QDialog):
    """Every suggestion waiting for the instructor: notes from anywhere in Newt and the guides'
    quiz suggestions, newest first. Done or Dismiss takes one off the list."""

    def __init__(self, main):
        super().__init__(main)
        self.main, self.items, self.shown, self.problem = main, [], None, ""
        self._pictures: dict[str, QtGui.QPixmap] = {}
        self.setWindowTitle("Suggestions")
        self.setObjectName("sugg")
        self.setStyleSheet(_STYLE + """
            #sugg QListWidget { border: 1px solid #d0d5dc; border-radius: 8px; background: #fff; color: #1f2328; }
            #sugg QListWidget::item { padding: 8px 6px; border-bottom: 1px solid #eef0f3; }
            #sugg QListWidget::item:selected { background: #f1ebfd; color: #1f2328; }""")
        self.resize(980, 640)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 14)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(_bold("Suggestions", 16))
        top.addSpacing(16)
        self.filters = QtWidgets.QButtonGroup(self)
        for key, text in (("all", "All"), ("note", "From Newt"), ("quiz", "Quiz")):
            b = QtWidgets.QPushButton(text)
            b.setObjectName("kind")
            b.setCheckable(True)
            b.setProperty("key", key)
            b.setChecked(key == "all")
            self.filters.addButton(b)
            top.addWidget(b)
        top.addStretch(1)
        self.count = QtWidgets.QLabel()
        self.count.setObjectName("sub")
        top.addWidget(self.count)
        refresh = QtWidgets.QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        top.addWidget(refresh)
        v.addLayout(top)
        split = QtWidgets.QHBoxLayout()
        self.list = QtWidgets.QListWidget()
        self.list.setFixedWidth(340)
        self.list.currentRowChanged.connect(self._show)
        split.addWidget(self.list)
        right = QtWidgets.QVBoxLayout()
        self.tag = QtWidgets.QLabel()
        self.head = QtWidgets.QLabel()
        self.head.setObjectName("sub")
        self.body = QtWidgets.QLabel()
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        f = self.body.font()
        f.setPointSizeF(f.pointSizeF() + 2)
        self.body.setFont(f)
        self.shot = QtWidgets.QLabel()
        self.shot.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.shot.setMinimumHeight(260)
        for w in (self.tag, self.head, self.body):
            right.addWidget(w)
        right.addWidget(self.shot, 1)
        acts = QtWidgets.QHBoxLayout()
        self.guide = QtWidgets.QPushButton("Open the guide in Edit")
        self.guide.clicked.connect(self._open_guide)
        self.github = QtWidgets.QPushButton("Open on GitHub")
        self.github.clicked.connect(lambda: self.shown and QtGui.QDesktopServices.openUrl(QtCore.QUrl(self.shown["url"])))
        self.dismiss = QtWidgets.QPushButton("Dismiss")
        self.dismiss.clicked.connect(lambda: self._close("not_planned"))
        self.done = QtWidgets.QPushButton("Done")
        self.done.setObjectName("send")
        self.done.clicked.connect(lambda: self._close("completed"))
        for b in (self.guide, self.github):
            acts.addWidget(b)
        acts.addStretch(1)
        acts.addWidget(self.dismiss)
        acts.addWidget(self.done)
        right.addLayout(acts)
        split.addLayout(right, 1)
        v.addLayout(split, 1)
        self.filters.buttonToggled.connect(lambda *_: self._fill())
        self.refresh()

    def refresh(self) -> None:
        self.count.setText("Asking GitHub…")
        hub(self.main).inbox(self._got)

    def _got(self, answer: dict) -> None:
        self.problem = answer.get("error", "")
        self.items = answer.get("items", [])
        self._fill()

    def _fill(self) -> None:
        key = self.filters.checkedButton().property("key")
        keep = self.shown["number"] if self.shown else None
        self.list.blockSignals(True)
        self.list.clear()
        self.visible = [i for i in self.items if key == "all" or i["kind"] == key]
        for item in self.visible:
            first = item["text"].strip().splitlines()[0] if item["text"].strip() else ""
            label = _KIND_TAG.get(item["type"], _KIND_TAG["idea"])[0]
            self.list.addItem(f"{label} · {item['by']} · {item['when']}\n{first[:70]}")
        self.list.blockSignals(False)
        self.count.setText(self.problem or f"{len(self.items)} waiting")
        row = next((n for n, i in enumerate(self.visible) if i["number"] == keep), 0 if self.visible else -1)
        self.list.setCurrentRow(row)
        self._show(row)

    def _show(self, row: int) -> None:
        self.shown = self.visible[row] if 0 <= row < len(self.visible) else None
        item = self.shown
        for w in (self.done, self.dismiss, self.github):
            w.setEnabled(item is not None)
        self.guide.setVisible(bool(item and item["kind"] == "quiz"))
        if item is None:
            for w in (self.tag, self.head, self.body, self.shot):
                w.clear()
            return
        text, ink, fill = _KIND_TAG.get(item["type"], _KIND_TAG["idea"])
        self.tag.setText(f'<span style="color:{ink};background:{fill};font-weight:600">&nbsp;{text}&nbsp;</span>')
        self.head.setText(" · ".join(x for x in (f"From {item['by']}", item["when"], item["where"], item["file"],
                                                  f"Newt {item['version']}" if item["version"] else "") if x))
        self.body.setText(item["text"])
        self.shot.clear()
        path = item.get("picture")
        if path in self._pictures:
            self._picture(path)
        elif path:
            self.shot.setText("Fetching the picture…")
            hub(self.main).picture(path, lambda data, path=path: self._fetched(path, data))

    def _fetched(self, path: str, data: bytes) -> None:
        pix = QtGui.QPixmap()
        if data and pix.loadFromData(data):
            self._pictures[path] = pix
        if self.shown and self.shown.get("picture") == path:
            self._picture(path) if path in self._pictures else self.shot.setText("The picture couldn't be fetched.")

    def _picture(self, path: str) -> None:
        self.shot.setPixmap(self._pictures[path].scaled(
            self.shot.width(), max(self.shot.height(), 260), QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation))

    def _close(self, reason: str) -> None:
        item = self.shown
        if item is None:
            return
        ask = AnswerDialog(item, reason, self)
        if ask.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        reason = ask.reason()
        for w in (self.done, self.dismiss):
            w.setEnabled(False)

        def closed(answer):
            if "error" in answer:
                self.count.setText(answer["error"])
                for w in (self.done, self.dismiss):
                    w.setEnabled(True)
                return
            self.items = [i for i in self.items if i["number"] != item["number"]]
            self.shown = None
            hub(self.main).inbox_count = len(self.items)
            self._fill()
        hub(self.main).answer(item["number"], reason, ask.how.toPlainText(), item, closed)

    def _open_guide(self) -> None:
        item = self.shown
        if not item or item["kind"] != "quiz":
            return
        self.main.open_guide(f"{item['guide']}.html")
        drawer = getattr(self.main, "guide_drawer", None)
        if drawer is not None:
            QtCore.QTimer.singleShot(400, lambda: drawer.set_mode("edit"))


class AnswerDialog(QtWidgets.QDialog):
    """Done or Dismiss, and how it was addressed (a line other instructors read in the Edit Trace)."""

    def __init__(self, item: dict, reason: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Answer the suggestion")
        self.setObjectName("sugg")
        self.setStyleSheet(_STYLE + """
            #sugg QPushButton#kind:checked { background: #e6f4ea; border-color: #1a7f37; color: #1a7f37; }""")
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
    """The avatar menu's Suggestions…: the instructor's only."""
    if not is_admin(main.settings):
        return
    win = getattr(main, "_suggestions_window", None)
    if win is None:
        win = main._suggestions_window = SuggestionsWindow(main)
    else:
        win.refresh()
    win.show()
    win.raise_()
    win.activateWindow()
