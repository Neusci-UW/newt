"""The Instructor tab's Usage and Suggestions sections (instructorpage.py): the usage Sheet
(usage.py, tools/usage_sheet.gs), the suggestions waiting (quizzes.QuizHub.inbox, suggestions.py),
and those already answered (Done or Dismissed, with the replies sent), fetched when the page asks.

Newt asks the Apps Script for every row of All usage, with this computer's key, and hands them
to web/static/usage.html, which draws the students, the Newt map, time by day and who's doing
what. Nothing is downloaded or kept: the rows live only in the view while Newt is open.
The page asks for things by setting its title to "newt:" and JSON ({"what": "reload"}, "suggestions"
(with "state": "closed" for the answered ones), "picture", "answer", "guide", "github"); the view
answers through window.Usage.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import usage
from .quizzes import hub

PAGE = Path(__file__).with_name("web") / "static" / "usage.html"


class UsageView(QtWidgets.QWidget):
    """One web page for both sections; the Instructor tab's sidebar picks which it shows."""
    count = QtCore.pyqtSignal(int)           # suggestions waiting, whenever that's known again

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main, self.loaded, self._net, self._reply = main, False, None, None
        self.tab, self.items, self.answered = "usage", [], []
        self._mode = "light"
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        try:
            from PyQt6.QtWebEngineWidgets import QWebEngineView
        except ImportError:
            v.addWidget(QtWidgets.QLabel("This Newt can't show web pages (PyQt6-WebEngine is missing)."))
            self.view = None
            return
        self.view = QWebEngineView(self)
        v.addWidget(self.view)
        self.view.loadFinished.connect(self._page_ready)
        self.view.titleChanged.connect(self._title)
        self.view.setUrl(QtCore.QUrl.fromLocalFile(str(PAGE)))

    def _page_ready(self, ok: bool) -> None:
        self.loaded = ok
        if ok:
            if self.view is not None:
                self.view.page().runJavaScript("window.Usage && Usage.embed()")
                self.apply_theme(self._mode)
            self.show_tab(self.tab)
            self.fetch()
            self.fetch_suggestions()

    def apply_theme(self, mode: str) -> None:
        """Follow the app's light/dark mode (the page reads data-theme on its root)."""
        self._mode = mode
        if self.view is not None and self.loaded:
            self.view.page().runJavaScript(f"document.documentElement.setAttribute('data-theme', '{mode}');")

    def show_tab(self, tab: str) -> None:
        self.tab = tab
        if self.loaded:
            self._js("tab", tab)

    def _title(self, title: str) -> None:
        if not title.startswith("newt:"):
            return
        try:
            ask = json.loads(title[5:])
        except ValueError:
            return
        what = ask.get("what")
        item = next((i for i in self.items if i.get("number") == ask.get("number")), None)
        seen = item or next((i for i in self.answered if i.get("number") == ask.get("number")), None)
        if what == "reload":
            self.fetch()
        elif what == "suggestions":
            self.fetch_answered() if ask.get("state") == "closed" else self.fetch_suggestions()
        elif what == "picture":
            path = str(ask.get("path", ""))
            hub(self.main).picture(path, lambda data: self._js2(
                "picture", path, "data:image/png;base64," + base64.b64encode(data).decode("ascii") if data else ""))
        elif what == "answer" and item is not None:
            self._answer(item, "completed" if ask.get("reason") == "completed" else "not_planned", str(ask.get("reply") or ""))
        elif what == "github" and seen is not None and seen.get("url"):
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(seen["url"]))
        elif what == "guide" and seen is not None and seen.get("kind") == "quiz":
            self.main.open_guide(f"{seen['guide']}.html")
            drawer = getattr(self.main, "guide_drawer", None)
            if drawer is not None:
                QtCore.QTimer.singleShot(400, lambda: drawer.set_mode("edit"))

    # -- suggestions ------------------------------------------------------------------------------
    def fetch_suggestions(self) -> None:
        hub(self.main).inbox(self._got_suggestions)

    def _got_suggestions(self, answer: dict) -> None:
        self.items = answer.get("items", [])
        self._js("suggestions", {"items": self.items, "error": answer.get("error", "")})
        if "error" not in answer:
            self.count.emit(len(self.items))

    def fetch_answered(self) -> None:
        def got(answer: dict) -> None:
            self.answered = answer.get("items", [])
            self._js("answeredList", {"items": self.answered, "error": answer.get("error", "")})
        hub(self.main).inbox(got, state="closed")

    def _answer(self, item: dict, reason: str, reply: str = "") -> None:
        """Done or Dismiss (with the reply typed on the suggestion): how it was addressed (suggestions.AnswerDialog), then closed on GitHub."""
        from .suggestions import AnswerDialog
        ask = AnswerDialog(item, reason, self, reply=reply)
        if ask.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return

        def gone(items):
            self.items = items
            hub(self.main).inbox_count = len(self.items)
            self.count.emit(len(self.items))

        # Off the list at once; back on it, with what went wrong, if GitHub refuses.
        before = list(self.items)
        gone([i for i in self.items if i["number"] != item["number"]])
        self._js("answered", item["number"])

        def closed(answer):
            if "error" in answer:
                kept = {i["number"] for i in self.items}
                gone([i for i in before if i["number"] in kept or i["number"] == item["number"]])
                self._js("suggestions", {"items": self.items, "error": answer["error"]})
        hub(self.main).answer(item["number"], ask.reason(), "", item, closed,
                                reply=reply)

    def _js(self, call: str, arg) -> None:
        if self.view is not None:
            self.view.page().runJavaScript(f"window.Usage && Usage.{call}({json.dumps(arg)})")

    def _js2(self, call: str, a, b) -> None:
        if self.view is not None:
            self.view.page().runJavaScript(f"window.Usage && Usage.{call}({json.dumps(a)}, {json.dumps(b)})")

    def fetch(self) -> None:
        """Ask the Apps Script for every row; the page draws them, or says what went wrong."""
        if self._reply is not None:
            return
        url, key = usage.endpoint(self.main.settings)
        if not url:
            return self._js("problem", "This copy of Newt has no usage Sheet set up "
                                       "(usage_endpoint; see docs/usage-tracking.md).")
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            return self._js("problem", "This Newt can't reach the network.")
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(url))
        req.setHeader(QtNetwork.QNetworkRequest.KnownHeaders.ContentTypeHeader, "text/plain")
        req.setRawHeader(b"User-Agent", b"Newt")
        req.setTransferTimeout(90_000)
        if self.view is not None:
            self.view.page().runJavaScript("window.Usage && Usage.loading()")
        self._reply = self._net.post(req, json.dumps({"key": key, "action": "read"}).encode("utf-8"))
        self._reply.finished.connect(self._answered)

    def _answered(self) -> None:
        from PyQt6 import QtNetwork
        reply, self._reply = self._reply, None
        status = reply.attribute(QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        error = reply.errorString() if reply.error() != QtNetwork.QNetworkReply.NetworkError.NoError else ""
        text = bytes(reply.readAll()).decode("utf-8", "replace")
        reply.deleteLater()
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            why = error or f"the Sheet answered {status} without data"
            return self._js("problem", f"Couldn't load the usage Sheet: {why}.")
        if data.get("error") == "key":
            return self._js("problem", "The usage Sheet refused this computer's key: USAGE_KEY in the "
                                       "Apps Script's Script Properties must match usage_endpoint.")
        if "columns" not in data:
            return self._js("problem", "The Apps Script is an older version that can't be read from. Paste in "
                                       "tools/usage_sheet.gs, then Deploy → Manage deployments → edit → "
                                       "Version: New version.")
        self._js("load", data)
