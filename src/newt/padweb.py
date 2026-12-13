"""A DataPad chart's drawing on screen: web/static/padplot.html (uPlot) in a QWebEngineView.
Python makes the scene (padscene.py) and keeps the look; the page draws them and says what was
done on it (a point clicked, the view zoomed, text typed over, the legend moved) through Qt's
web channel, as the lessons' pages do (membranepage.py).

Every chart's view shares one profile, kept in memory only, so they share one renderer
process. The wheel goes to the board until the chart is picked there, as on the app's other
charts (plotzoom.ClickToScrollPlot): this view hands it on before the page sees it.
"""
from __future__ import annotations

import json
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import codeview, style, theme
from .membranepage import QWebChannel, QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineView

PAGE = Path(__file__).with_name("web") / "static" / "padplot.html"
_PROFILE = None


def available() -> bool:
    return QWebEngineView is not None


def _profile():
    """The charts' own web profile: in memory, with the page side of Qt's web channel put in
    every page before its own scripts run."""
    global _PROFILE
    if _PROFILE is None:
        _PROFILE = QWebEngineProfile(QtWidgets.QApplication.instance())      # no name: kept in memory only
        f = QtCore.QFile(":/qtwebchannel/qwebchannel.js")
        if f.open(QtCore.QIODevice.OpenModeFlag.ReadOnly):
            s = QWebEngineScript()
            s.setName("qwebchannel")
            s.setSourceCode(bytes(f.readAll()).decode("utf-8"))
            s.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            s.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            _PROFILE.scripts().insert(s)
            f.close()
    return _PROFILE


class _Bridge(QtCore.QObject):
    """What the page calls (padplot.js: this.call(name, …)). Each slot only passes it on."""

    got_ready = QtCore.pyqtSignal()
    got_click = QtCore.pyqtSignal(str, int)
    got_view = QtCore.pyqtSignal(float, float, float, float, bool)
    got_text = QtCore.pyqtSignal(str, str)
    got_legend = QtCore.pyqtSignal(dict)
    got_ticks = QtCore.pyqtSignal(dict)

    @QtCore.pyqtSlot()
    def ready(self) -> None:
        self.got_ready.emit()

    @QtCore.pyqtSlot(str, int)
    def clicked(self, kind: str, k: int) -> None:
        self.got_click.emit(kind, int(k))

    @QtCore.pyqtSlot(float, float, float, float, bool)
    def view(self, x0: float, x1: float, y0: float, y1: float, by_hand: bool) -> None:
        self.got_view.emit(x0, x1, y0, y1, by_hand)

    @QtCore.pyqtSlot(str, str)
    def text(self, key: str, value: str) -> None:
        self.got_text.emit(key, value)

    @QtCore.pyqtSlot(str)
    def legend(self, what: str) -> None:
        try:
            self.got_legend.emit(json.loads(what))
        except ValueError:
            pass

    @QtCore.pyqtSlot(str)
    def ticks(self, what: str) -> None:
        try:
            self.got_ticks.emit(json.loads(what))
        except ValueError:
            pass


def _js(v) -> str:
    """A value as JavaScript source: JSON, where NaN and ±Infinity are JavaScript's own."""
    return json.dumps(v, ensure_ascii=False, default=float)


class PadPlotView(QWebEngineView):
    """One DataPad chart's page. draw() and the other calls wait until the page is ready, and
    draws asked for in one turn of the event loop are drawn once."""

    clicked = QtCore.pyqtSignal(str, int)            # what was clicked (padscene's ids): its kind and number
    view_changed = QtCore.pyqtSignal(float, float, float, float, bool)   # x0, x1, y0, y1, moved by hand
    text_typed = QtCore.pyqtSignal(str, str)         # a title, label or legend entry typed over: key, text
    legend_edited = QtCore.pyqtSignal(dict)          # {op: mark | hide | order | move | cols, …}

    def __init__(self, parent=None, picked=lambda: True):
        super().__init__(parent)
        self._picked = picked                        # its chart is picked on the board (or not on one)
        self.setPage(QWebEnginePage(_profile(), self))
        codeview.web_view(self)                   # Leave a suggestion / Show the Code, not Chromium's menu
        self.menu_entries = lambda: []               # its chart's own: [(text, act, why not)], first in the menu
        self.customContextMenuRequested.disconnect()
        self.customContextMenuRequested.connect(self._menu)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setMinimumSize(80, 60)
        self.bridge = _Bridge(self)
        self.bridge.got_ready.connect(self._ready)
        self.bridge.got_click.connect(self.clicked)
        self.bridge.got_view.connect(self._viewed)
        self.bridge.got_text.connect(self.text_typed)
        self.bridge.got_legend.connect(self.legend_edited)
        self.bridge.got_ticks.connect(self._ticked)
        self._channel = QWebChannel(self.page())
        self._channel.registerObject("padBridge", self.bridge)
        self.page().setWebChannel(self._channel)
        self.loaded = False
        self.view = None                             # (x0, x1, y0, y1) as drawn now
        self.ticks: dict = {}                        # its tick numbers and sizes as drawn now (for its figure)
        self._draw: str | None = None                # the draw waiting to go
        self._calls: list[str] = []                  # calls after it, in order
        self._soon = QtCore.QTimer(self, singleShot=True, interval=0)
        self._soon.timeout.connect(self._flush)
        self._input = None
        self.set_theme(style.LIGHT)
        self.setUrl(QtCore.QUrl.fromLocalFile(str(PAGE)))

    def _menu(self, pos: QtCore.QPoint) -> None:
        """Its chart's entries (Split, Merge), then the ones every menu gets (added as it shows)."""
        entries = self.menu_entries()
        if not entries:
            codeview.offer(self, self.mapToGlobal(pos))
            return
        menu = QtWidgets.QMenu(self)
        menu.setToolTipsVisible(True)
        for text, act, why in entries:
            a = menu.addAction(text)
            a.setEnabled(act is not None and not why)
            a.setToolTip(why)
            if act is not None:
                a.triggered.connect(lambda _=False, f=act: QtCore.QTimer.singleShot(0, f))
        menu.exec(self.mapToGlobal(pos))

    # -- to the page ---------------------------------------------------------------------------
    def draw(self, scene: dict, look: dict, px: dict, state: dict) -> None:
        self._draw = f"pad.draw({_js(scene)}, {_js(look)}, {_js(px)}, {_js(state)})"
        self._calls.clear()                          # (a draw puts everything as it is now)
        self._soon.start()

    def call(self, js: str) -> None:
        self._calls.append(js)
        self._soon.start()

    def set_state(self, **state) -> None:
        self.call(f"pad.setState({_js(state)})")

    def set_fit(self, fit: dict | None) -> None:
        self.call(f"pad.setFit({_js(fit)})")

    def set_view(self, x0: float, x1: float, y0: float, y1: float) -> None:
        self.call(f"pad.setView({_js(x0)}, {_js(x1)}, {_js(y0)}, {_js(y1)})")

    def auto_range(self) -> None:
        self.call("pad.autoRange()")

    def set_theme(self, mode: str) -> None:
        th = theme.THEMES[theme.DARK if mode == style.DARK else theme.LIGHT]
        self.page().setBackgroundColor(QtGui.QColor(th.background))     # no white flash on a dark board

    def _flush(self) -> None:
        if not self.loaded:
            return
        js = ([self._draw] if self._draw else []) + self._calls
        self._draw, self._calls = None, []
        if js:
            self.page().runJavaScript(";\n".join(js))

    # -- from the page -------------------------------------------------------------------------
    def _ready(self) -> None:
        self.loaded = True
        self._flush()

    def _viewed(self, x0: float, x1: float, y0: float, y1: float, by_hand: bool) -> None:
        self.view = (x0, x1, y0, y1)
        self.view_changed.emit(x0, x1, y0, y1, by_hand)

    def _ticked(self, d: dict) -> None:
        self.ticks = d

    # -- the wheel: the board's until the chart is picked --------------------------------------
    def event(self, ev):
        if ev.type() == QtCore.QEvent.Type.ChildPolished:     # the page's own widget, which gets the input
            w = self.focusProxy()
            if w is not None and w is not self._input:
                self._input = w
                w.installEventFilter(self)
        return super().event(ev)

    def eventFilter(self, obj, ev) -> bool:
        if obj is self._input:
            t = ev.type()
            if t in (QtCore.QEvent.Type.Wheel, QtCore.QEvent.Type.NativeGesture) and not self._picked():
                if t == QtCore.QEvent.Type.Wheel and self.parentWidget() is not None:
                    QtWidgets.QApplication.sendEvent(self.parentWidget(), ev)    # the board scrolls
                return True                      # (so the page itself always takes it as picked)
        return False
