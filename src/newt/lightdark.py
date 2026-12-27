"""Panels written in light colors, in dark mode too. The Instructor tab, the sign-in windows, the bell's
list and the suggestion and question windows carry their own stylesheets and colored words; follow() turns those to the app's mode, and keeps up as rows
and dialogs are added. Colors the app's own stylesheet draws (style.py) aren't touched."""
from __future__ import annotations

import colorsys
import re
import weakref

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import style

# Only light fills, dark words and light edges change, and what they become is never one of those
# again: so a sheet can be converted twice without harm.
_FILLS = {"#f3f4f1": "#1b1d22", "#ffffff": "#202328", "#fafbfa": "#1f2126"}    # page, card, sidebar
_DECL = re.compile(r"(?<![-\w])((?:selection-)?background(?:-color)?|border(?:-[a-z]+)*|(?:selection-)?color)"
                   r"(\s*:\s*)([^;}\"']*)")
_HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_back: dict[tuple[str, str], str] = {}      # (kind, dark color) -> the light one it came from


def _dark(kind: str, color: str) -> str:
    c = color.lower()
    if len(c) == 4:
        c = "#" + "".join(ch * 2 for ch in c[1:])
    if (kind, c) in _back:
        return color                        # already dark
    rgb = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    hue, lum, sat = colorsys.rgb_to_hls(*rgb)
    grey = max(rgb) - min(rgb) < 0.07
    if kind == "fill":
        if lum < 0.8:
            return color                    # a strong color, with white words on it
        lum, sat = 0.14 + (1 - lum) * 0.6 + (0 if grey else 0.04), 0.4
    elif kind == "edge":
        if lum < 0.7:
            return color
        lum, sat = 0.2 + (1 - lum) * 0.45, 0.4
    else:
        if lum >= 0.62:
            return color
        lum, sat = (min(0.92, max(0.64, 1.03 - 0.92 * lum)), 0) if grey else (0.74, min(sat, 0.8))
    if grey:
        hue, sat = 0.6, 0.1
    out = _FILLS.get(c) if kind == "fill" else None
    if out is None:
        out = "#" + "".join(f"{round(x * 255):02x}" for x in colorsys.hls_to_rgb(hue, lum, sat))
    _back[(kind, out)] = color
    return out


def convert(css: str, mode: str) -> str:
    """A stylesheet (or a label's rich text) in the mode's colors, whichever mode it's in now."""
    def decl(m):
        prop = m[1]
        kind = "fill" if "background" in prop else "edge" if prop.startswith("border") else "ink"
        if mode == style.DARK:
            value = _HEX.sub(lambda h: _dark(kind, h[0]), m[3])
        else:
            value = _HEX.sub(lambda h: _back.get((kind, h[0].lower()), h[0]), m[3])
        return prop + m[2] + value
    return _DECL.sub(decl, css)


def color(kind: str, light: str) -> QtGui.QColor:
    """A painted color for the mode in use: kind is "fill", "edge" or "ink"."""
    return QtGui.QColor(_dark(kind, light) if style.current() == style.DARK else light)


_followers: weakref.WeakSet = weakref.WeakSet()


class _Follower(QtCore.QObject):
    """Converts everything in `root`, and again (once, soon) when something in it is added or changed."""

    def __init__(self, root: QtWidgets.QWidget):
        super().__init__(root)
        self.root = root
        self.soon = QtCore.QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.setInterval(0)
        self.soon.timeout.connect(self.run)
        _followers.add(self)
        self.run()

    def run(self) -> None:
        self.soon.stop()
        mode = style.current()
        for w in (self.root, *self.root.findChildren(QtWidgets.QWidget)):
            w.installEventFilter(self)      # (again is harmless: Qt keeps one)
            css = w.styleSheet()
            if css:
                new = convert(css, mode)
                if new != css:
                    w.setStyleSheet(new)
            if isinstance(w, QtWidgets.QLabel) and "color:" in w.text():
                new = convert(w.text(), mode)
                if new != w.text():
                    w.setText(new)

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QtCore.QEvent.Type.Show and obj is self.root:
            self.run()                      # before it's first drawn
        elif kind in (QtCore.QEvent.Type.ChildAdded, QtCore.QEvent.Type.LayoutRequest) \
                and not self.soon.isActive():
            self.soon.start()
        return False


def follow(root: QtWidgets.QWidget) -> None:
    """Keep `root` and everything in it in the app's mode from now on."""
    _Follower(root)


def refresh() -> None:
    """The mode changed (style.apply)."""
    for f in list(_followers):
        try:
            f.run()
        except RuntimeError:                # its window is gone
            _followers.discard(f)
