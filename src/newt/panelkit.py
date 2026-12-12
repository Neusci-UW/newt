"""Pieces for settings panels in the Lessons' manner (Single Plot's right side): a card that
folds, with a small-caps title, a dot when something in it isn't as it starts, and Reset;
a row of buttons for a short choice (one click, every option in view); a number box with
its caption above. Their look is in style.stylesheet, by object name (ps…)."""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets


class Card(QtWidgets.QFrame):
    """A section that folds: its title in small caps, its rows in `form` (a QFormLayout).
    on_reset: f(), when set, offers Reset on the title's right while the card is hovered."""

    def __init__(self, title: str, open_: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("psCard")
        self.title = title
        self.on_reset = None
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(head)
        h.setContentsMargins(6, 3, 8, 3)
        h.setSpacing(6)
        self.fold = QtWidgets.QToolButton(text=title.upper(), checkable=True, checked=open_)
        self.fold.setObjectName("psHead")
        self.fold.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.fold.setArrowType(QtCore.Qt.ArrowType.DownArrow if open_ else QtCore.Qt.ArrowType.RightArrow)
        self.fold.setAutoRaise(True)
        f = self.fold.font()
        f.setBold(True)
        f.setPointSizeF(max(8.0, f.pointSizeF() * 0.85))
        f.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, 107)
        self.fold.setFont(f)
        self.fold.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.dot = QtWidgets.QLabel()
        self.dot.setObjectName("psDot")
        self.dot.setFixedSize(7, 7)
        self.dot.setToolTip("Changed from how it starts")
        self.dot.hide()
        self.reset = QtWidgets.QToolButton(text="Reset")
        self.reset.setObjectName("psReset")
        self.reset.setAutoRaise(True)
        self.reset.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.reset.setToolTip(f"{title} as it starts")
        self.reset.clicked.connect(lambda: self.on_reset is not None and self.on_reset())
        self.reset.hide()
        h.addWidget(self.fold)
        h.addWidget(self.dot)
        h.addStretch(1)
        h.addWidget(self.reset)
        v.addWidget(head)
        self.body = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.body)
        self.form.setContentsMargins(12, 2, 12, 10)
        self.form.setHorizontalSpacing(10)
        self.form.setVerticalSpacing(7)
        self.form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.body.setVisible(open_)
        v.addWidget(self.body)
        self.fold.toggled.connect(self._folded)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)

    def _folded(self, on: bool) -> None:
        self.body.setVisible(on)
        self.fold.setArrowType(QtCore.Qt.ArrowType.DownArrow if on else QtCore.Qt.ArrowType.RightArrow)

    def set_open(self, on: bool) -> None:
        self.fold.setChecked(on)

    def set_changed(self, on: bool) -> None:
        self.dot.setVisible(on)

    def enterEvent(self, ev):
        self.reset.setVisible(self.on_reset is not None and self.dot.isVisible())
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.reset.hide()
        super().leaveEvent(ev)

    def words(self) -> str:
        """Everything it says (its title, row labels, choices), for Find a setting."""
        out = [self.title]
        for w in self.findChildren(QtWidgets.QWidget):
            for get in ("text", "toolTip", "placeholderText"):
                t = getattr(w, get, None)
                if callable(t):
                    try:
                        out.append(str(t()))
                    except TypeError:
                        pass
        return " ".join(out).lower()


class Segmented(QtWidgets.QWidget):
    """A short choice as a row of buttons, one pressed. It answers as a QComboBox does
    (addItem, currentData, findData, setCurrentIndex, currentIndexChanged…), so code written
    for a combo box works with it unchanged."""

    currentIndexChanged = QtCore.Signal(int)

    def __init__(self, items=(), tip: str = "", parent=None):
        super().__init__(parent)
        self._lay = QtWidgets.QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idToggled.connect(self._toggled)
        self._data: list = []
        self._index = -1
        for label, key in items:
            self.addItem(label, key)
        if tip:
            self.setToolTip(tip)

    def addItem(self, label: str, key=None) -> None:
        b = QtWidgets.QPushButton(label)
        b.setObjectName("psSeg")
        b.setCheckable(True)
        b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        b.setMinimumWidth(10)
        n = len(self._data)
        self._group.addButton(b, n)
        self._lay.addWidget(b)
        self._data.append(key)
        self._place()
        if self._index < 0:
            self.setCurrentIndex(0)

    def _place(self) -> None:
        """Which end of the row each button is (its rounded corners)."""
        bs = self._group.buttons()
        for k, b in enumerate(bs):
            b.setProperty("pos", "only" if len(bs) == 1 else "first" if k == 0 else
                          "last" if k == len(bs) - 1 else "mid")
            b.style().unpolish(b)
            b.style().polish(b)

    def setItemVisible(self, i: int, on: bool) -> None:
        b = self._group.button(i)
        if b is not None:
            b.setVisible(on)

    def setItemToolTip(self, i: int, tip: str) -> None:
        self._group.button(i).setToolTip(tip)

    def setToolTip(self, tip: str) -> None:
        super().setToolTip(tip)
        for b in self._group.buttons():
            if not b.toolTip():
                b.setToolTip(tip)

    def clear(self) -> None:
        for b in self._group.buttons():
            self._group.removeButton(b)
            b.deleteLater()
        self._data, self._index = [], -1

    def _toggled(self, i: int, on: bool) -> None:
        if on and i != self._index:
            self._index = i
            if not self.signalsBlocked():
                self.currentIndexChanged.emit(i)

    def count(self) -> int:
        return len(self._data)

    def currentIndex(self) -> int:
        return self._index

    def currentData(self):
        return self._data[self._index] if 0 <= self._index < len(self._data) else None

    def itemData(self, i: int):
        return self._data[i] if 0 <= i < len(self._data) else None

    def findData(self, key) -> int:
        return self._data.index(key) if key in self._data else -1

    def setCurrentIndex(self, i: int) -> None:
        if not 0 <= i < len(self._data) or i == self._index:
            return
        b = self._group.button(i)
        quiet = self.signalsBlocked()
        self._group.blockSignals(True)
        b.setChecked(True)
        self._group.blockSignals(False)
        self._index = i
        if not quiet:
            self.currentIndexChanged.emit(i)


def toggle(label: str, tip: str = "") -> QtWidgets.QPushButton:
    """One of a row of buttons that each turn on or off (Write: equation, R²…)."""
    b = QtWidgets.QPushButton(label)
    b.setObjectName("psSeg")
    b.setCheckable(True)
    b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
    b.setMinimumWidth(10)
    if tip:
        b.setToolTip(tip)
    return b


def toggles_row(buttons: list) -> QtWidgets.QWidget:
    row = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for k, b in enumerate(buttons):
        b.setProperty("pos", "only" if len(buttons) == 1 else "first" if k == 0 else
                      "last" if k == len(buttons) - 1 else "mid")
        lay.addWidget(b)
    return row


def cell(caption: str, box: QtWidgets.QWidget) -> QtWidgets.QWidget:
    """A number box with its caption small above it (two to a row, in grid())."""
    w = QtWidgets.QWidget()
    v = QtWidgets.QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(2)
    lab = QtWidgets.QLabel(caption)
    lab.setObjectName("psCaption")
    lab.setToolTip(box.toolTip())
    v.addWidget(lab)
    v.addWidget(box)
    box.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
    return w


def grid(*cells: QtWidgets.QWidget) -> QtWidgets.QWidget:
    """Cells two to a row."""
    w = QtWidgets.QWidget()
    g = QtWidgets.QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(10)
    g.setVerticalSpacing(6)
    for k, c in enumerate(cells):
        g.addWidget(c, k // 2, k % 2)
    g.setColumnStretch(0, 1)
    g.setColumnStretch(1, 1)
    return w


def link_button(text: str, tip: str = "") -> QtWidgets.QToolButton:
    """A quiet action written as a link (Use the x-axis range, Copy)."""
    b = QtWidgets.QToolButton(text=text)
    b.setObjectName("psLink")
    b.setAutoRaise(True)
    b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    return b


class FlowLayout(QtWidgets.QLayout):
    """Lays its widgets left to right, wrapping to a new line when the width runs out; each line's
    widgets centered on it."""

    def __init__(self, parent: QtWidgets.QWidget | None, gap: int):
        super().__init__(parent)
        self.items: list[QtWidgets.QLayoutItem] = []
        self.gap = gap
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self.items.append(item)

    def count(self) -> int:
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self._place(QtCore.QRect(0, 0, w, 0), False)

    def setGeometry(self, r) -> None:
        super().setGeometry(r)
        self._place(r, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QtCore.QSize()
        for it in self.items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _place(self, r: QtCore.QRect, move: bool) -> int:
        lines, row, x = [], [], r.x()
        for it in self.items:
            hint = it.sizeHint()
            if row and x + hint.width() > r.right() + 1:
                lines.append(row)
                row, x = [], r.x()
            row.append((it, x, hint))
            x += hint.width() + self.gap
        if row:
            lines.append(row)
        y = r.y()
        for row in lines:
            line = max(h.height() for _, _, h in row)
            if move:
                for it, x, h in row:
                    it.setGeometry(QtCore.QRect(QtCore.QPoint(x, y + (line - h.height()) // 2), h))
            y += line + self.gap
        return max(0, y - self.gap - r.y())
