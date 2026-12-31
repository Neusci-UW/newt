"""The Labs tab: the course's lab handouts, a page each (visibility.LABS lists them).

A lab is a page of the lessons site, lessons/<id>.html, shown and changed as a lesson is: every copy of
Newt reads it from the live site (its own copy when offline), the instructor changes its words with Edit
text, and the change waits in the publish queue. tools/make_lab_page.py starts a new one from its Word
handout. A link to a guide opens it in the drawer on the right, beside the lab.

Edit text works from the live view too. It first brings this computer's copy up to the live page, so
publishing can't put an old copy over a newer one, then edits that copy. While a change waits to be
published, the instructor sees this computer's copy, which has it.
"""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtWidgets

from . import publishqueue
from .lessonpage import LESSON_PAGES, LIVE_SITE, TEXT_EDITOR, LessonPage
from .users import is_admin
from .visibility import LABS


class LabPage(LessonPage):
    def __init__(self, main, lab: str, title: str):
        super().__init__(main, page=LESSON_PAGES / f"{lab}.html", what=title.partition(":")[0])
        self.on_guide = main.open_guide
        self._then_edit = False                 # this computer's copy is loading to be edited
        self._getting = False                   # asking the live site for its page
        self._waits = self._queued()
        publishqueue.signals.changed.connect(self._queue_changed)

    def _queued(self) -> bool:
        """A change to this lab waits to be published, and the instructor is looking."""
        return is_admin(self.main.settings) and publishqueue.get(f"page:{self.page.name}") is not None

    def _queue_changed(self) -> None:
        was, self._waits = self._waits, self._queued()
        if was and not self._waits and self.view is not None and not self.live:
            self.view.reload()                  # discarded: the copy is as it was

    def set_live(self, on: bool) -> None:
        super().set_live(on and not self._queued())

    def _make_view(self) -> None:
        super()._make_view()
        self.btn_refresh.setToolTip("Load the lab again")

    def _offer_text(self) -> None:
        """Edit text: for the instructor (not previewing as a student), from the live view as well."""
        bridge = getattr(self, "_bridge", None)
        show = self._loaded and TEXT_EDITOR.exists() and self.page.exists() and bridge is not None and bridge.isInstructor()
        if not show and self.btn_text.isChecked():
            self.btn_text.setChecked(False)
        self.btn_text.setVisible(show)

    def _edit_text(self, on: bool) -> None:
        if not (on and self.live):
            return super()._edit_text(on)
        self.btn_text.blockSignals(True)        # on once this computer's copy is showing
        self.btn_text.setChecked(False)
        self.btn_text.blockSignals(False)
        if not self._getting:
            self._get_live()

    def _get_live(self) -> None:
        """Ask the live site for the page as it is now; the answer comes back on the event loop."""
        from PyQt6 import QtNetwork
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(LIVE_SITE + self.page.name))
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(8000)
        self._getting = True
        reply = self._net.get(req)
        reply.finished.connect(lambda: self._live_arrived(reply))

    def _live_arrived(self, reply) -> None:
        reply.deleteLater()
        self._getting = False
        err = reply.error()
        if err == reply.NetworkError.NoError:
            if not self._take(bytes(reply.readAll())):
                return
        elif err != reply.NetworkError.ContentNotFoundError:      # (not on the site yet: this copy is the lab)
            QtWidgets.QMessageBox.information(
                self, "Edit text", f"Newt couldn't reach the live site to get the latest {self.what}, so it can't be "
                "edited now. Try again when this computer is online.")
            return
        self._then_edit = True
        super().set_live(False)

    def _take(self, live: bytes) -> bool:
        """Make this computer's copy the live page. If the two differ, ask which to edit: the copy may
        have changes that were never published. False: neither."""
        try:
            here = self.page.read_bytes()
            if here.replace(b"\r\n", b"\n") == live.replace(b"\r\n", b"\n"):
                return True
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Edit text")
            box.setText(f"{self.what} on this computer isn't the same as on the live site.")
            box.setInformativeText("Start from the live version, unless you have changes here that aren't on the site. "
                                   "The live version replaces this computer's copy. If you keep this copy, publishing "
                                   "it replaces the live version.")
            b_live = box.addButton("Start from live", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            b_here = box.addButton("Keep this copy", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(b_live)
            box.exec()
            if box.clickedButton() is b_live:
                self.page.write_bytes(live)
                return True
            return box.clickedButton() is b_here
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "Edit text", f"Newt couldn't update its copy of {self.what}: {e}")
            return False

    def _on_loaded(self, ok: bool) -> None:
        super()._on_loaded(ok)
        if self._then_edit and not self.live:
            self._then_edit = False
            if ok:
                self.btn_text.setChecked(True)


def lab_tabs(main) -> list[tuple[str, str, LabPage]]:
    """The Labs tab's pages, as TabArea wants them: [(id, "Lab 0", page)]."""
    return [(lab, title.partition(":")[0], LabPage(main, lab, title)) for lab, title, _ in LABS]
