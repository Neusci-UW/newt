"""History, beside Edit text: the versions of a lesson, a lab or the Overview, and putting one back.

The live site is a GitHub repository (quizzes.LESSONS_REPO), so every publish is already a version there:
each save from Edit text, and each change pushed from a computer. This window lists them for one page,
newest first, shows the page as it was, and Restore publishes that version again. A restore is itself a
new version, so it can be undone the same way. Edits still waiting to be sent aren't in the list.

A lesson with a quest (lessons/lessonquest.js) keeps the quest's steps in a file of their own, with
versions of its own: a box over the list changes between the page and its quest steps, shown as a list.
"""
from __future__ import annotations

from datetime import datetime

from pyqtgraph.Qt import QtCore, QtWidgets

from . import publishqueue, style
from .lessonpage import LIVE_SITE, QWebEngineView


def when_words(iso: str) -> str:
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return iso
    year = "" if t.year == datetime.now().year else f", {t.year}"
    return f"{t:%b} {t.day}{year}, {t.hour % 12 or 12}:{t:%M} {t:%p}"


def what_words(message: str) -> str:
    """A version's line: what its commit says, or that it was an edit made in Newt."""
    line = message.strip().split("\n", 1)[0]
    return "Edited in Newt" if line.startswith("Text of ") and "from Newt" in line else line


# A version of a quest's file, shown: the quest's name and each step's title and words
_QUEST_VIEW = """<!doctype html><meta charset="utf-8"><style>
body{font:15px/1.5 'IBM Plex Sans',system-ui,sans-serif;max-width:640px;margin:28px auto;padding:0 20px;
color:var(--ink,#1c2421);background:var(--bg,#fff)} h1{font-size:20px;margin:0 0 14px}
h2{font-size:15px;margin:16px 0 2px} p{margin:0}</style><body><script>/*QUEST*/</script><script>
const q = window.LESSON_QUEST || {}, add = (tag, html) => { const e = document.createElement(tag); e.innerHTML = html; document.body.append(e); };
add('h1', q.title || 'Quest');
(q.steps || []).forEach((s, i) => { add('h2', (i + 1) + '. ' + s.title); add('p', s.say); });
</script>"""


class HistoryDialog(QtWidgets.QDialog):
    def __init__(self, page):
        super().__init__(page.window())
        from .quizzes import hub
        self.page, self.hub, self.file = page, hub(page.main), page.page.name
        self.texts: dict[tuple, str] = {}        # versions already fetched, by file and commit
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"History · {page.what}")
        self.resize(1080, 720)
        self.list = QtWidgets.QListWidget()
        self.list.setMinimumWidth(270)
        self.list.setWordWrap(True)
        self.list.setSpacing(4)
        self.list.currentRowChanged.connect(self._picked)
        self.view = QWebEngineView(self)
        self.view.loadFinished.connect(lambda _ok: self.view.page().runJavaScript(style.web_theme(page._mode)))
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        files, left = page.text_files(), self.list
        if len(files) > 1:                       # a lesson with a quest: its steps have versions of their own
            self.pick = QtWidgets.QComboBox()
            self.pick.addItem("The page", files[0])
            self.pick.addItem("Quest steps", files[1])
            self.pick.currentIndexChanged.connect(self._switch)
            left = QtWidgets.QWidget()
            lv = QtWidgets.QVBoxLayout(left)
            lv.setContentsMargins(0, 0, 0, 0)
            lv.addWidget(self.pick)
            lv.addWidget(self.list, 1)
        split.addWidget(left)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        self.note = QtWidgets.QLabel("Getting the versions…")
        self.note.setWordWrap(True)
        self.b_restore = QtWidgets.QPushButton("Restore this version")
        self.b_restore.setToolTip("Put it back as it was then, and publish it")
        self.b_restore.setEnabled(False)
        self.b_restore.clicked.connect(self.restore)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        foot = QtWidgets.QHBoxLayout()
        foot.addWidget(self.note, 1)
        foot.addWidget(self.b_restore)
        foot.addWidget(close)
        v = QtWidgets.QVBoxLayout(self)
        v.addWidget(split, 1)
        v.addLayout(foot)
        self._ask()

    def _quest(self) -> bool:
        return self.file != self.page.page.name

    def _what(self) -> str:
        return f"the quest steps of {self.page.what}" if self._quest() else self.page.what

    def _ask(self) -> None:
        file = self.file
        self.hub.page_history(file, self._safe(lambda r: self._listed(file, r)))

    def _switch(self) -> None:
        """The page's versions, or its quest steps'."""
        self.file = self.pick.currentData()
        self.list.clear()
        self.b_restore.setEnabled(False)
        self.note.setText("Getting the versions…")
        self._ask()

    def _safe(self, fn):
        """An answer that comes after the window has closed goes nowhere."""
        def call(*a):
            try:
                self.isVisible()
            except RuntimeError:
                return
            fn(*a)
        return call

    def _listed(self, file: str, r: dict) -> None:
        if file != self.file:                    # (an answer for the one switched away from)
            return
        if "error" in r:
            return self.note.setText(f"Couldn't get the versions: {r['error']}")
        for i, d in enumerate(r["versions"]):
            it = QtWidgets.QListWidgetItem(when_words(d["when"]) + ("  ·  live now" if i == 0 else "") + "\n" + what_words(d["what"]))
            it.setData(QtCore.Qt.ItemDataRole.UserRole, d["sha"])
            self.list.addItem(it)
        n = self.list.count()
        if n:
            self.list.setCurrentRow(0)
        self.note.setText("Nothing has been published for this yet." if not n else
                          "Pick a version to see its steps. Restoring puts back every step's words as they were then."
                          if self._quest() else
                          "Pick a version to see it. Restoring puts back the whole page, its simulation included.")

    def _sha(self, row: int) -> str:
        it = self.list.item(row)
        return it.data(QtCore.Qt.ItemDataRole.UserRole) if it is not None else ""

    def _picked(self, row: int) -> None:
        self.b_restore.setEnabled(False)
        sha, file = self._sha(row), self.file
        if (file, sha) in self.texts:
            return self._show(sha)
        if sha:
            self.hub.page_version(file, sha, self._safe(lambda r: self._fetched(file, sha, r)))

    def _fetched(self, file: str, sha: str, r: dict) -> None:
        if "error" in r:
            return self.note.setText(f"Couldn't get that version: {r['error']}")
        self.texts[(file, sha)] = r["text"]
        if file == self.file and self._sha(self.list.currentRow()) == sha:
            self._show(sha)

    def _show(self, sha: str) -> None:
        text = self.texts[(self.file, sha)]
        if self._quest():                        # (</ can't end the script the file is shown from)
            self.view.setHtml(_QUEST_VIEW.replace("/*QUEST*/", text.replace("</", "<\\/")), QtCore.QUrl(LIVE_SITE))
        else:
            self.view.setHtml(text, QtCore.QUrl(LIVE_SITE + self.file))    # (its styles and scripts)
        self.b_restore.setEnabled(self.list.currentRow() > 0)

    def restore(self) -> None:
        row = self.list.currentRow()
        text, file = self.texts.get((self.file, self._sha(row))), self.file
        if row < 1 or text is None:
            return
        if publishqueue.get(f"page:{file}") is not None:
            QtWidgets.QMessageBox.information(self, "History", f"An edit to {self._what()} is waiting in Instructor › "
                                              "To publish. Publish or discard it first, then restore.")
            return
        when = self.list.item(row).text().split("\n", 1)[0]
        if QtWidgets.QMessageBox.question(
                self, "Restore this version", f"Put {self._what()} back to the version of {when}?\n\nIt goes to the live "
                "site now, and replaces this computer's copy. The version live now stays in the history.") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.b_restore.setEnabled(False)
        # what is live at this moment, so a change made since the list was read isn't written over
        self.hub.page_version(file, self._sha(0), self._safe(lambda r: self._restore(file, text, when, r)))

    def _restore(self, file: str, text: str, when: str, now: dict) -> None:
        if file != self.file:                    # (switched away while it was asked for)
            return
        if "error" in now:
            return self.note.setText(f"Not restored: {now['error']}")
        if text == now["text"]:
            return self.note.setText("That version is the same as the live one.")
        problem = self.page.restore(now["text"], text, when, file if self._quest() else "")
        if problem:
            return self.note.setText(f"Not restored: {problem}")
        self.close()
