"""The panels left of the DataPad on Analysis.

A strip of buttons that fold panels out: Trials (the Trials browser), Groups (which
groups every chart shows and how they're colored), Channels (the stimulus and analyzed
channels, gains, the stimulus fit) and Spikes (finding action potentials, and the units with
their colors).
"""
from __future__ import annotations

import json

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import padmodel as P
from . import style
from .channels import ColorButton
from .viewkit import scroll_column

PANELS = (("trials", "Trials", "Every trial, in its group: pick the ones the charts show"),
          ("groups", "Groups", "Which groups every chart shows, and their colors"),
          ("channels", "Channels", "The stimulus and analyzed channels, amplifier gains and the stimulus fit"),
          ("spikes", "Spikes", "Find action potentials, and tick and color the units"))


class Rail(QtWidgets.QWidget):
    """The tabs over the left panels; each shows its panel. ◂ (or the open tab, clicked
    again) minimizes the panels to a strip (MinStrip)."""
    picked = QtCore.Signal(str)               # a panel's key, or "" for none

    def __init__(self):
        super().__init__()
        self.setObjectName("rail")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        self.buttons: dict[str, QtWidgets.QToolButton] = {}
        for key, text, tip in PANELS:
            b = QtWidgets.QToolButton(text=text, checkable=True, autoRaise=True)
            b.setToolTip(tip)
            b.clicked.connect(lambda on, k=key: self._clicked(k, on))
            lay.addWidget(b)
            self.buttons[key] = b
        lay.addStretch(1)
        self.btn_min = QtWidgets.QToolButton(text="◂", autoRaise=True)
        self.btn_min.setToolTip("Minimize the panels to a strip at the left: the preview takes the width")
        self.btn_min.clicked.connect(lambda: self._clicked("", False))
        lay.addWidget(self.btn_min)

    def _clicked(self, key: str, on: bool) -> None:
        for k, b in self.buttons.items():
            if k != key:
                b.setChecked(False)
        self.picked.emit(key if on else "")

    def set_open(self, key: str) -> None:
        for k, b in self.buttons.items():
            b.setChecked(k == key)

    def restyle(self, mode: str) -> None:
        t = style.tokens(mode)
        self.setStyleSheet(f"#rail {{ background: {t['panel']}; border-bottom: 1px solid {t['line']}; }}"
                           f"#rail QToolButton {{ padding: 5px 6px; color: {t['ink']}; }}"
                           f"#rail QToolButton:checked {{ background: {t['selection']}; color: {t['picked']}; "
                           f"border-radius: 6px; }}")


class MinStrip(QtWidgets.QWidget):
    """What is left of the left panels while they are minimized: a slim strip, and ▸ to
    bring them back."""
    clicked = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("minStrip")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2, 4, 2, 4)
        self.btn = QtWidgets.QToolButton(text="▸", autoRaise=True)
        self.btn.setToolTip("Show the Trials, Groups, Channels and Spikes panels again")
        self.btn.clicked.connect(self.clicked.emit)
        lay.addWidget(self.btn)
        lay.addStretch(1)

    def restyle(self, mode: str) -> None:
        t = style.tokens(mode)
        self.setStyleSheet(f"#minStrip {{ background: {t['panel']}; border-right: 1px solid {t['line']}; }}"
                           f"#minStrip QToolButton {{ padding: 5px 4px; color: {t['ink']}; }}")


class _DragRow(QtWidgets.QWidget):
    """One group's row in GroupColors: drag it by its name to move the group."""
    MIME = "application/x-newt-group"

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self._press = None
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, e) -> None:
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._press is None or (e.position().toPoint() - self._press).manhattanLength() \
                < QtWidgets.QApplication.startDragDistance():
            return
        self._press = None
        drag = QtGui.QDrag(self)
        mime = QtCore.QMimeData()
        mime.setData(self.MIME, self.name.encode())
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(QtCore.QPoint(10, self.height() // 2))
        drag.exec(QtCore.Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, e) -> None:
        self._press = None
        super().mouseReleaseEvent(e)


class GroupColors(QtWidgets.QWidget):
    """The color of each group ticked in the Trials list (click to change); drag a row to
    reorder the groups (the same order as the Trials list's)."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 28)       # room under the last row to drop a group last
        self.lay.setSpacing(2)
        self.rows: list[tuple[QtWidgets.QWidget, int]] = []   # (row, its place in page.shown)
        self.on_title = None                                    # f(title): the card it sits in
        self.setAcceptDrops(True)
        self.mark = QtWidgets.QFrame(self)                      # where a dragged row will land
        self.mark.setFixedHeight(2)
        self.mark.setStyleSheet("background: palette(highlight);")
        self.mark.hide()

    def _target(self, y: float) -> tuple[int, int]:
        """(place in page.shown to insert before, y of the line) for a drop at y."""
        for row, g in self.rows:
            if y < row.geometry().center().y():
                return g, row.geometry().top() - 1
        if not self.rows:
            return len(self.page.shown), 0
        last = self.rows[-1][0].geometry()
        return len(self.page.shown), last.bottom() + 1

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(_DragRow.MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if not e.mimeData().hasFormat(_DragRow.MIME):
            return
        _, y = self._target(e.position().y())
        self.mark.setGeometry(0, max(0, y), self.width(), 2)
        self.mark.show()
        self.mark.raise_()
        e.acceptProposedAction()

    def dragLeaveEvent(self, e) -> None:
        self.mark.hide()

    def dropEvent(self, e) -> None:
        self.mark.hide()
        if not e.mimeData().hasFormat(_DragRow.MIME):
            return
        name = bytes(e.mimeData().data(_DragRow.MIME)).decode()
        at, _ = self._target(e.position().y())
        e.acceptProposedAction()
        names = [n for n, _ in self.page.shown]
        if name in names and at not in (names.index(name), names.index(name) + 1):
            QtCore.QTimer.singleShot(0, lambda: self.page.move_group(name, at))   # after the drag ends

    def _series_shown(self) -> list[str]:
        """The series (or a column's words) the chart open in Single Plot groups its rows by, in
        order; [] when it groups by the Trials list's groups, or no DataPad chart is open."""
        if self.page._looks.get("color_by") == "series":   # Color by Series: every chart's colors are theirs
            hidden, out = set(self.page.hidden_trials()), []
            of, _ = self.page._series_map()
            for name, trials in self.page.shown:
                if name in of and not all(b in hidden for b in trials) and of[name] not in out:
                    out.append(of[name])
            return out
        chart = getattr(getattr(self.page, "single_plot", None), "focus_chart", None)
        if getattr(chart, "_series_order", None):        # a Scatter of groups, a line per series
            return list(chart._series_order)
        spec = getattr(chart, "group", "") if chart is not None and hasattr(chart, "_groups") else ""
        try:
            by = json.loads(spec).get("by") if spec else None
        except (ValueError, AttributeError):
            by = None
        if by not in ("series", "key", P.ALL_ROWS):
            return []
        return [g for g in chart._groups() if g]

    def refill_if_changed(self) -> None:
        """Fill again only when what the list should show changed (a chart redraws often)."""
        now = self._series_shown()
        if now != getattr(self, "_last_series", None):
            self._last_series = now
            self.fill()

    def fill(self) -> None:
        self._last_series = self._series_shown()
        self.rows = []
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        page = self.page
        series = self._series_shown()
        if self.on_title is not None:                  # its card: Each series, or Each group
            self.on_title("Each series" if series else "Each group")
        if series:                             # the focused chart groups by Series (or a column's words)
            from . import colors as C
            for g, name in enumerate(series):
                row = QtWidgets.QWidget()
                h = QtWidgets.QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                label = QtWidgets.QLabel(name)
                label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
                label.setMinimumWidth(60)
                pick = ColorButton(page.series_color(name) if hasattr(page, "series_color") and name in page.series_order()
                                   else C.group_map_color(g, series, page._looks), lambda c, n=name: page.set_group_color(n, c),
                                   f"Pick {name}'s color, used in every chart")
                pick.setFixedWidth(34)
                h.addWidget(label, 1)
                h.addWidget(pick)
                self.lay.addWidget(row)
            return
        hidden = set(page._looks["hidden_groups"])
        if not page.shown:
            note = QtWidgets.QLabel("No groups yet: pick the stimulus channel in Channels.")
            note.setWordWrap(True)
            self.lay.addWidget(note)
            return
        out = page.hidden_trials()
        for g, (name, trials) in enumerate(page.shown):
            if name in hidden and all(b in out for b in trials):
                continue                       # unticked in the Trials list: nothing of it is drawn
            row = _DragRow(name)
            h = QtWidgets.QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            label = QtWidgets.QLabel(name)
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
            label.setMinimumWidth(60)
            label.setToolTip(f"{name} ({len(trials)} trial(s)). Drag to move it; tick or untick it in the Trials list")
            pick = ColorButton(page.group_color(g), lambda c, n=name: page.set_group_color(n, c),
                               f"Pick {name}'s color, used in every chart")
            pick.setFixedWidth(34)
            h.addWidget(label, 1)
            h.addWidget(pick)
            self.lay.addWidget(row)
            self.rows.append((row, g))
        if not self.lay.count():
            note = QtWidgets.QLabel("No groups are ticked: tick some in the Trials list.")
            note.setWordWrap(True)
            self.lay.addWidget(note)


def drawer(widget: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
    """A panel as it folds out: scrolling up and down when it's taller than the window."""
    widget.setMaximumWidth(300)
    return scroll_column(widget)
