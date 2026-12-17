"""What the parts of the main window share (see gui.py): its modes, and the small widgets
of its toolbar and plots."""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtWidgets

from .plotzoom import WheelViewBox

LIVE, REVIEW = "live", "review"
_SI_BASE = {"V", "A", "s", "Hz", "Ω", "ohm", "N", "Pa", "W", "m", "g", "T"}


WINDOW_MAX = 600.0


class WindowBox(QtWidgets.QDoubleSpinBox):
    """Window length in seconds, shown as "10 s" rather than "10.00 s"."""

    def textFromValue(self, v: float) -> str:
        return f"{v:g}"

    def sizeHint(self) -> QtCore.QSize:
        # Qt sizes the box for "600.00 s" (the maximum, with every decimal); size it for
        # what's actually typed, like "600 s", so the toolbar fits on a laptop.
        h = super().sizeHint()
        return QtCore.QSize(min(h.width(), 76), h.height())

    def minimumSizeHint(self) -> QtCore.QSize:
        return self.sizeHint()


class _TraceViewBox(WheelViewBox):
    """The app's wheel rules (see plotzoom), except that time zoom and pan go through
    Window and the main window, so every acquisition plot follows and live mode keeps
    the newest data at the right edge."""

    y_room = 1.0              # zoom out in y to 3x the data's range, and always to 0
    drag_pans_time = True     # grab the traces and drag: every channel pans in time together

    def __init__(self, zoom_time, pan_time, zoom_to=None, autoscale=None, **kw):
        super().__init__(**kw)
        self.zoom_time, self.pan_time = zoom_time, pan_time
        self._zoom_to = zoom_to
        # Right-click: Newt's own menu, not pyqtgraph's (View All, X/Y axis, Mouse Mode, Plot
        # Options, Export...: the library's names, and they went round Window and drag-to-pan)
        self.own_menu = QtWidgets.QMenu()
        self.destroyed.connect(self.own_menu.deleteLater)   # a view box can't be its parent: it goes with it
        if autoscale is not None:                       # fit y to the data, as Setup › Display › Auto-scale does
            self.own_menu.addAction("Auto-scale this channel", lambda: autoscale(self))

    def raiseContextMenu(self, ev):
        if self.own_menu.actions():
            self.own_menu.popup(ev.screenPos().toPoint())

    def getContextMenus(self, event):
        return self.own_menu.actions()

    on_zoomed = None          # f(vb): a box zoom happened here (the time bar's Back undoes it)

    def zoom_box(self, x0, x1, y0, y1) -> None:
        super().zoom_box(x0, x1, y0, y1)
        if self.on_zoomed is not None:
            self.on_zoomed(self)

    def set_time_range(self, x0: float, x1: float) -> None:
        if self._zoom_to is not None:
            self._zoom_to(x0, x1)
        else:
            super().set_time_range(x0, x1)


class PlotArea(QtWidgets.QWidget):
    """Holds the channel rows; says when its height changes, so the rows' settings can
    fold up when they don't all fit."""

    resized = QtCore.Signal()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.resized.emit()


class _CommentEdit(QtWidgets.QLineEdit):
    """Asks the toolbar for little width, so nothing gets pushed into its overflow
    menu on a narrow screen; it still grows into any free space."""

    def sizeHint(self) -> QtCore.QSize:
        h = super().sizeHint()
        return QtCore.QSize(90, h.height())
