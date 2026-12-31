"""History, beside Edit text: the versions of a lesson, a lab or the Overview, and putting one back.

The live site is a GitHub repository (quizzes.LESSONS_REPO), so every publish is already a version there:
each save from Edit text, and each change pushed from a computer. This window lists them for one page,
newest first, shows the page as it was, and Restore publishes that version again. A restore is itself a
new version, so it can be undone the same way. Edits still waiting to be sent aren't in the list.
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


class HistoryDialog(QtWidgets.QDialog):
    def __init__(self, page):
        super().__init__(page.window())
        from .quizzes import hub
        self.page, self.hub, self.file = page, hub(page.main), page.page.name
        self.texts: dict[str, str] = {}          # versions already fetched, by commit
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
        split.addWidget(self.list)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        self.note = QtWidgets.QLabel("Getting the versions…")
        self.note.setWordWrap(True)
        self.b_restore = QtWidgets.QPushButton("Restore this version")
        self.b_restore.setToolTip("Put the whole page back as it was then, and publish it")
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
        self.hub.page_history(self.file, self._safe(self._listed))

    def _safe(self, fn):
        """An answer that comes after the window has closed goes nowhere."""
        def call(*a):
            try:
                self.isVisible()
            except RuntimeError:
                return
            fn(*a)
        return call

    def _listed(self, r: dict) -> None:
        if "error" in r:
            return self.note.setText(f"Couldn't get the versions: {r['error']}")
        for i, d in enumerate(r["versions"]):
            it = QtWidgets.QListWidgetItem(when_words(d["when"]) + ("  ·  live now" if i == 0 else "") + "\n" + what_words(d["what"]))
            it.setData(QtCore.Qt.ItemDataRole.UserRole, d["sha"])
            self.list.addItem(it)
        n = self.list.count()
        if n:
            self.list.setCurrentRow(0)
        self.note.setText("Pick a version to see it. Restoring puts back the whole page, its simulation included."
                          if n else "Nothing has been published for this page yet.")

    def _sha(self, row: int) -> str:
        it = self.list.item(row)
        return it.data(QtCore.Qt.ItemDataRole.UserRole) if it is not None else ""

    def _picked(self, row: int) -> None:
        self.b_restore.setEnabled(False)
        sha = self._sha(row)
        if sha in self.texts:
            return self._show(sha)
        if sha:
            self.hub.page_version(self.file, sha, self._safe(lambda r: self._fetched(sha, r)))

    def _fetched(self, sha: str, r: dict) -> None:
        if "error" in r:
            return self.note.setText(f"Couldn't get that version: {r['error']}")
        self.texts[sha] = r["text"]
        if self._sha(self.list.currentRow()) == sha:
            self._show(sha)

    def _show(self, sha: str) -> None:
        self.view.setHtml(self.texts[sha], QtCore.QUrl(LIVE_SITE + self.file))    # (its styles and scripts)
        self.b_restore.setEnabled(self.list.currentRow() > 0)

    def restore(self) -> None:
        row = self.list.currentRow()
        text = self.texts.get(self._sha(row))
        if row < 1 or text is None:
            return
        if publishqueue.get(f"page:{self.file}") is not None:
            QtWidgets.QMessageBox.information(self, "History", f"An edit to {self.page.what} is waiting in Instructor › "
                                              "To publish. Publish or discard it first, then restore.")
            return
        when = self.list.item(row).text().split("\n", 1)[0]
        if QtWidgets.QMessageBox.question(
                self, "Restore this version", f"Put {self.page.what} back to the version of {when}?\n\nIt goes to the live "
                "site now, and replaces this computer's copy. The version live now stays in the history.") \
                != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.b_restore.setEnabled(False)
        # what is live at this moment, so a change made since the list was read isn't written over
        self.hub.page_version(self.file, self._sha(0), self._safe(lambda r: self._restore(text, when, r)))

    def _restore(self, text: str, when: str, now: dict) -> None:
        if "error" in now:
            return self.note.setText(f"Not restored: {now['error']}")
        if text == now["text"]:
            return self.note.setText("That version is the same as the live one.")
        problem = self.page.restore(now["text"], text, when)
        if problem:
            return self.note.setText(f"Not restored: {problem}")
        self.close()
