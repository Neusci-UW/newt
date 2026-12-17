"""Tie parentless widgets (and other Qt objects) to the widget that made them, so they are deleted with it.

A widget made without a parent is a window of its own that nothing deletes: when its owner
goes, it stays, and any signal it has connected to a lambda keeps the owner's Python object
(and every plot under it) alive too. own() gives it the owner as parent but keeps it a
separate window, so it looks and behaves exactly as before: hidden until shown, never drawn
inside the owner. Adding it to a layout later reparents it as usual.
"""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtWidgets


def own(owner: QtWidgets.QWidget, *widgets) -> None:
    """Give each of `widgets` that has no parent `owner` as its parent (anything else is skipped).
    Other Qt objects (timers, signal holders, media players) are owned the same way."""
    for w in widgets:
        if w is owner or not isinstance(w, QtCore.QObject) or isinstance(w, QtWidgets.QLayout) \
                or w.parent() is not None:
            continue
        if isinstance(w, QtWidgets.QWidget):
            w.setParent(owner, w.windowFlags() | QtCore.Qt.WindowType.Window)
        else:
            w.setParent(owner)


def own_attributes(owner: QtWidgets.QWidget) -> None:
    """own() every widget kept as an attribute of `owner` (call at the end of its __init__)."""
    own(owner, *vars(owner).values())
