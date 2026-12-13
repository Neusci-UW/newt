"""The panels beside the Analysis whiteboard.

Left, a strip of buttons that fold panels out: Trials (the Trials browser), Groups (which
groups every chart shows and how they're colored), Channels (the stimulus and analyzed
channels, gains, the stimulus fit) and Spikes (finding action potentials, and the units with
their colors). Right, the settings of the chart you picked: its Groups (the page's, or its
own), its Look (line thickness, grid lines and the axis ranges), then its own settings.
Pick several and the panel changes them together.
"""
from __future__ import annotations

import json

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import padmodel as P
from . import style
from .channels import ColorButton
from .unitbox import UnitSpinBox
from .viewkit import scroll_column, with_slider

PANELS = (("trials", "Trials", "Every trial, in its group: pick the ones the charts show"),
          ("groups", "Groups", "Which groups every chart shows, and their colors"),
          ("channels", "Channels", "The stimulus and analyzed channels, amplifier gains and the stimulus fit"),
          ("spikes", "Spikes", "Find action potentials, and tick and color the units"))


class NameBox(QtWidgets.QCheckBox):
    """A check box for a group: a long name is shortened with … to fit the panel, rather
    than widening it, and shows whole as a tooltip."""

    def __init__(self, name: str, tip: str = ""):
        super().__init__(name)
        self._name, self._tip = name, tip
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(60)
        self._fit()

    def _fit(self) -> None:
        opt = QtWidgets.QStyleOptionButton()
        self.initStyleOption(opt)
        label = self.style().subElementRect(QtWidgets.QStyle.SubElement.SE_CheckBoxContents, opt, self)
        room = label.width() - (self.iconSize().width() + 4 if not self.icon().isNull() else 0) - 2
        shown = QtGui.QFontMetrics(self.font()).elidedText(self._name, QtCore.Qt.TextElideMode.ElideRight,
                                                           max(room, 0))
        if shown != self.text():
            self.setText(shown)
        self.setToolTip(self._tip if shown == self._name else f"{self._name}\n{self._tip}".strip())

    def setIcon(self, icon) -> None:
        super().setIcon(icon)
        self._fit()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._fit()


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
                           f"#rail QToolButton:checked {{ background: {t['selection']}; color: {t['focus']}; "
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
            hidden, out = set(self.page.hidden_blocks()), []
            of, _ = self.page._series_map()
            for name, blocks in self.page.shown:
                if name in of and not all(b in hidden for b in blocks) and of[name] not in out:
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
                                   else C.page_color(g, series, page._looks), lambda c, n=name: page.set_page_color(n, c),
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
        out = page.hidden_blocks()
        for g, (name, blocks) in enumerate(page.shown):
            if name in hidden and all(b in out for b in blocks):
                continue                       # unticked in the Trials list: nothing of it is drawn
            row = _DragRow(name)
            h = QtWidgets.QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            label = QtWidgets.QLabel(name)
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
            label.setMinimumWidth(60)
            label.setToolTip(f"{name} ({len(blocks)} trial(s)). Drag to move it; tick or untick it in the Trials list")
            pick = ColorButton(page.group_color(g), lambda c, n=name: page.set_page_color(n, c),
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


class ChartGroups(QtWidgets.QGroupBox):
    """The picked charts' groups: the page's, or ticked for these charts alone."""

    def __init__(self, page):
        super().__init__("Groups")
        self.page = page
        self.charts: list = []
        lay = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        self.same = QtWidgets.QRadioButton("Same as the page")
        self.same.setToolTip("Show the groups ticked in Groups (left), and the trials picked in Trials")
        self.own = QtWidgets.QRadioButton("Choose")
        self.own.setToolTip("Show just the groups ticked here, whatever the page shows: say Group 3 here and "
                            "Group 5 on another chart, to compare")
        row.addWidget(self.same)
        row.addWidget(self.own)
        row.addStretch(1)
        lay.addLayout(row)
        self.mixed = QtWidgets.QLabel("Mixed: some of these follow the page, some choose their own.")
        self.mixed.setWordWrap(True)
        lay.addWidget(self.mixed)
        self.ticks = QtWidgets.QWidget()
        self._ticks = QtWidgets.QVBoxLayout(self.ticks)
        self._ticks.setContentsMargins(12, 0, 0, 0)
        self._ticks.setSpacing(1)
        lay.addWidget(self.ticks)
        self.same.toggled.connect(lambda on: self._mode(not on) if on else None)
        self.own.toggled.connect(lambda on: self._mode(True) if on else None)

    def show_for(self, charts: list) -> None:
        self.charts = [c for c in charts if c.uses_blocks]
        self.setVisible(bool(self.charts))
        if not self.charts:
            return
        own = [c.pin is not None for c in self.charts]
        for b, on in ((self.same, not any(own)), (self.own, all(own))):
            b.blockSignals(True)
            b.setAutoExclusive(False)
            b.setChecked(on)
            b.setAutoExclusive(True)
            b.blockSignals(False)
        self.mixed.setVisible(any(own) and not all(own))
        self._fill()

    def _fill(self) -> None:
        while self._ticks.count():
            w = self._ticks.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        own = all(c.pin is not None for c in self.charts)
        for g, (name, blocks) in enumerate(self.page.shown):
            box = NameBox(name)
            box.setIcon(style.dot_icon(self.page.group_color(g)))
            ticked = [name in c.pin.get("pages", []) for c in self.charts] if own else \
                [name not in self.page._looks["hidden_groups"]]
            box.setChecked(all(ticked))
            box.setEnabled(own)
            box.toggled.connect(lambda on, n=name: self._tick(n, on))
            self._ticks.addWidget(box)

    def _mode(self, own: bool) -> None:
        for c in self.charts:
            if own and c.pin is None:
                shown = [n for n, _ in self.page.shown if n not in self.page._looks["hidden_groups"]]
                c.set_own_groups(shown)
            elif not own and c.pin is not None:
                c.set_own_groups(None)
        self.show_for(self.charts)

    def _tick(self, name: str, on: bool) -> None:
        for c in self.charts:
            have = list(c.pin.get("pages", [])) if c.pin is not None else []
            names = [n for n, _ in self.page.shown if (n in have and n != name) or (n == name and on)]
            c.set_own_groups(names)


class ChartLook(QtWidgets.QGroupBox):
    """The picked charts' line thickness, grid lines and axis ranges. An edge on Auto follows
    the data; typing a value fixes it. Zooming or panning a chart fills the boxes in."""

    def __init__(self):
        super().__init__("Look")
        self.charts: list = []
        self._vb = None
        self._web = None                      # the first picked chart, if drawn in a web page
        form = QtWidgets.QFormLayout(self)
        self.thick = QtWidgets.QDoubleSpinBox(minimum=0.25, maximum=20.0, singleStep=0.25, decimals=2, suffix=" ×")
        self.thick.setToolTip("How thick the lines are: × 1 as drawn, × 2 twice as thick")
        self.thick.setKeyboardTracking(False)
        form.addRow("Line width", with_slider(self.thick))
        self.grid = QtWidgets.QCheckBox("Grid lines")
        self.grid.setToolTip("Show the chart's grid lines. Off for a cleaner figure")
        form.addRow(self.grid)
        self.edges: dict[tuple[str, int], tuple[UnitSpinBox, QtWidgets.QCheckBox]] = {}
        self.axis_rows: list[QtWidgets.QWidget] = []
        for axis in ("x", "y"):
            for end, word in ((0, "min"), (1, "max")):
                box = UnitSpinBox(-1e9, 1e9, "", decimals=6)
                box.setMinimumWidth(70)               # its range would size it for ±1,000,000,000.000000
                box.setToolTip(f"Where the {axis.upper()} axis {'starts' if end == 0 else 'ends'}. Typing a value "
                               f"turns Auto off")
                auto = QtWidgets.QCheckBox("Auto")
                auto.setToolTip("Follow the data (and zooming with the mouse)")
                row = QtWidgets.QWidget()
                h = QtWidgets.QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                h.addWidget(box, 1)
                h.addWidget(auto)
                form.addRow(f"{axis.upper()} {word}", row)
                self.axis_rows.append(row)
                self.edges[(axis, end)] = (box, auto)
                box.valueChanged.connect(lambda v, a=axis, e=end: self._typed(a, e, v))
                auto.toggled.connect(lambda on, a=axis, e=end: self._auto(a, e, on))
        self.thick.valueChanged.connect(lambda v: self._set("thick", v))
        self.grid.toggled.connect(lambda on: self._set("grid", on))

    def show_for(self, charts: list) -> None:
        self.charts = list(charts)
        self.setVisible(bool(self.charts))
        if self._vb is not None:
            try:
                self._vb.sigRangeChanged.disconnect(self._zoomed)
            except (TypeError, RuntimeError):
                pass
            self._vb = None
        if self._web is not None:
            try:
                self._web.view_moved.disconnect(self._zoomed)
            except (TypeError, RuntimeError):
                pass
            self._web = None
        if not self.charts:
            return
        first = self.charts[0]
        plots = first.plots()
        web = getattr(first, "web", False)        # drawn in a web page (padcharts): its view is its own
        for w in self.axis_rows:
            w.setVisible(bool(plots) or web)
        for w in (self.thick, self.grid, *[b for pair in self.edges.values() for b in pair]):
            w.blockSignals(True)
        self.thick.setValue(first.look["thick"])
        self.grid.setChecked(first.look["grid"])
        if plots:
            pi = plots[0].getPlotItem()
            for axis, side in (("x", "bottom"), ("y", "left")):
                unit = pi.getAxis(side).labelUnits or ""
                for end in (0, 1):
                    box, auto = self.edges[(axis, end)]
                    box.set_unit(unit)
                    auto.setChecked(first.look[axis][end] is None)
            self._vb = pi.vb
            self._vb.sigRangeChanged.connect(self._zoomed)
            self._zoomed()
        elif web:
            for axis in ("x", "y"):
                for end in (0, 1):
                    box, auto = self.edges[(axis, end)]
                    box.set_unit(first.axis_unit(axis))
                    auto.setChecked(first.look[axis][end] is None)
            self._web = first
            first.view_moved.connect(self._zoomed)
            self._zoomed()
        for w in (self.thick, self.grid, *[b for pair in self.edges.values() for b in pair]):
            w.blockSignals(False)

    def _zoomed(self, *_) -> None:
        """The boxes show where the first picked chart's axes are now."""
        if self._web is not None:
            v = self._web.view_range()
            if v is None:
                return
            ranges = [(v[0], v[1]), (v[2], v[3])]
        elif self._vb is None:
            return
        else:
            try:
                ranges = self._vb.viewRange()
            except RuntimeError:              # the chart was closed
                self._vb = None
                return
        for k, axis in enumerate(("x", "y")):
            for end in (0, 1):
                box = self.edges[(axis, end)][0]
                box.blockSignals(True)
                box.setValue(ranges[k][end])
                box.blockSignals(False)

    def _set(self, key: str, value) -> None:
        for c in self.charts:
            c.set_look(key, value)

    def _typed(self, axis: str, end: int, v: float) -> None:
        auto = self.edges[(axis, end)][1]
        auto.blockSignals(True)
        auto.setChecked(False)
        auto.blockSignals(False)
        self._edge(axis, end, v)

    def _auto(self, axis: str, end: int, on: bool) -> None:
        self._edge(axis, end, None if on else self.edges[(axis, end)][0].value())

    def _edge(self, axis: str, end: int, v) -> None:
        for c in self.charts:
            lohi = list(c.look[axis])
            lohi[end] = v
            if lohi[0] is None and lohi[1] is None:
                c.set_look(axis, lohi)
                c.auto_range(axis)
            else:
                c.set_look(axis, lohi)


class SettingsPanel(QtWidgets.QWidget):
    """Beside the board, on the right: the picked chart's settings, or several charts'."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("settingsPanel")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        self.heading = QtWidgets.QLabel()
        self.heading.setWordWrap(True)
        lay.addWidget(self.heading)
        self.look = ChartLook()
        lay.addWidget(self.look)
        self.multi = QtWidgets.QWidget()
        m = QtWidgets.QVBoxLayout(self.multi)
        m.setContentsMargins(0, 0, 0, 0)
        row = QtWidgets.QHBoxLayout()
        self.btn_size = QtWidgets.QPushButton("Same size")
        self.btn_size.setToolTip("Make them all the size of the first picked")
        self.btn_line = QtWidgets.QPushButton("Line up in a row")
        self.btn_line.setToolTip("Put them side by side, left to right, along the top one")
        row.addWidget(self.btn_size)
        row.addWidget(self.btn_line)
        m.addLayout(row)
        self.btn_remove = QtWidgets.QPushButton("Remove")
        m.addWidget(self.btn_remove)
        lay.addWidget(self.multi)
        lay.addWidget(page.canvas.options, 1)
        self.empty = QtWidgets.QLabel("Click a chart to see its settings here. Shift-click, or drag a box over "
                                      "empty space, to change several together.")
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        lay.addStretch(0)
        self.btn_size.clicked.connect(self._same_size)
        self.btn_line.clicked.connect(self._line_up)
        self.btn_remove.clicked.connect(page.canvas.close_picked)
        page.canvas.picked_changed.connect(self.update_for_picked)
        self.update_for_picked()

    def update_for_picked(self) -> None:
        charts = self.page.canvas.picked()
        n = len(charts)
        self.heading.setText(f"<b>{charts[0].name}</b>" if n == 1 else
                             f"<b>{n} charts picked</b><br>{', '.join(c.name for c in charts)}" if n else "")
        self.heading.setVisible(bool(n))
        self.look.show_for(charts)
        if getattr(self.page.single_plot, "focus_chart", None) is not None:
            self.look.hide()                      # in Single Plot, its Figure tab sets these
        self.multi.setVisible(n > 1)
        self.btn_remove.setText(f"Remove {n} charts")
        self.page.canvas.options.setVisible(n == 1)
        self.empty.setVisible(n == 0)

    def _same_size(self) -> None:
        charts = self.page.canvas.picked()
        if len(charts) > 1:
            size = charts[0].dock.place.size()
            for c in charts[1:]:
                c.dock.place.setSize(size)
            self.page.canvas.space.place_all()
            self.page.canvas.changed()

    def _line_up(self) -> None:
        charts = sorted(self.page.canvas.picked(), key=lambda c: c.dock.place.left())
        if len(charts) > 1:
            x, y = charts[0].dock.place.left(), min(c.dock.place.top() for c in charts)
            for c in charts:
                c.dock.place.moveTo(x, y)
                x += c.dock.place.width() + 2 * 20
            self.page.canvas.space.place_all()
            self.page.canvas.changed()

    def restyle(self, mode: str) -> None:
        t = style.tokens(mode)
        self.setStyleSheet(f"#settingsPanel {{ background: {t['panel']}; }}")


def drawer(widget: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
    """A panel as it folds out: scrolling up and down when it's taller than the window."""
    widget.setMaximumWidth(300)
    return scroll_column(widget)
