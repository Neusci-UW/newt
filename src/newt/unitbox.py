"""A number box with units: it shows its value with whichever prefix keeps the number
between 1 and 999 ("10 s", not "10000 ms"), takes typed units, and steps in the unit shown.
Every settings panel uses it (the arithmetic of units is in units.py, without Qt)."""
from __future__ import annotations

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from .units import _PREFIX, _converter, _tidy_unit, parse_quantity, symbols, unit_factor


def symbol_field(edit: QtWidgets.QLineEdit, unit: bool = False) -> QtWidgets.QLineEdit:
    """Ohm(s) becomes Ω and a Greek letter's name the letter (tau τ, Delta Δ) in `edit` (units.symbols), and with unit (a field for a unit)
    a u prefix µ: each word once something is typed after it, the rest when you leave the
    field. Wrap a field when it's made, so this runs before its own editingFinished handlers."""
    def typed(text: str) -> None:
        new = symbols(text, typing=True, unit=unit)
        if new != text:
            at = len(symbols(text[:edit.cursorPosition()], typing=True, unit=unit))
            edit.setText(new)
            edit.setCursorPosition(at)

    def left() -> None:
        new = symbols(edit.text(), unit=unit)
        if new != edit.text():
            edit.setText(new)
    edit.textEdited.connect(typed)
    edit.editingFinished.connect(left)
    return edit


class WrapEdit(QtWidgets.QPlainTextEdit):
    """A one-line field for something long (a formula, a recipe): it wraps, and grows to show all of
    it, but holds one line of text, so Return means done, as in a QLineEdit. It has the parts of
    QLineEdit that symbol_field and its users need; changed(text) is its textChanged."""

    textEdited = QtCore.Signal(str)                   # by you, not by setText
    changed = QtCore.Signal(str)
    returnPressed = QtCore.Signal()
    editingFinished = QtCore.Signal()
    grew = QtCore.Signal()                            # taller or shorter: what holds it may need to fit again

    def __init__(self, text: str = ""):
        super().__init__()
        self._setting = False
        self.setObjectName("wrapEdit")
        self.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        self.setWordWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0)
        self.setFixedHeight(28)
        super().textChanged.connect(self._changed)
        self.setText(text)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        if text == self.toPlainText():
            return
        self._setting = True
        self.setPlainText(" ".join(text.splitlines()))
        self._setting = False

    def insert(self, text: str) -> None:
        self.insertPlainText(text)

    def cursorPosition(self) -> int:
        return self.textCursor().position()

    def setCursorPosition(self, at: int) -> None:
        cur = self.textCursor()
        cur.setPosition(max(0, min(at, len(self.toPlainText()))))
        self.setTextCursor(cur)

    def insertFromMimeData(self, source) -> None:     # pasted lines join up
        self.insertPlainText(" ".join(source.text().split("\n")).replace("\r", ""))

    def keyPressEvent(self, e) -> None:
        if e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            self.editingFinished.emit()               # (as QLineEdit: finished, then Return)
            self.returnPressed.emit()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        if e.reason() != QtCore.Qt.FocusReason.PopupFocusReason:
            self.editingFinished.emit()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _changed(self) -> None:
        self._fit()
        text = self.toPlainText()
        if not self._setting:
            self.textEdited.emit(text)
            text = self.toPlainText()                 # (a symbol may have been put in: tau, τ)
        self.changed.emit(text)

    def _fit(self) -> None:
        """As tall as its lines, as wrapped at its width."""
        lines = max(1, round(self.document().size().height()))
        h = max(28, lines * self.fontMetrics().lineSpacing() + 12)
        if h != self.height():
            self.setFixedHeight(h)
            self.verticalScrollBar().setValue(0)
            self.grew.emit()


# Prefixes a field may show, by base unit, smallest first. Others get µ, m and none.
# Units that take SI prefixes; any other (mmHg, a.u., %, °C) is shown as typed, never prefixed.
_SI = {"V", "A", "Ω", "Hz", "F", "S", "s", "m", "g", "N", "Pa", "W", "J", "C", "T", "H", "L", "M", "mol", "K"}
_SHOW_PREFIXES = {"Hz": ("", "k"), "A": ("p", "n", "µ", "m", ""), "Ω": ("", "k", "M"), "F": ("p", "n", "µ", "m", ""),
                  "×": ("",), "": ("",)}


class UnitSpinBox(QtWidgets.QDoubleSpinBox):
    """A number box whose value is in a base unit (`unit`) but which shows it with
    whichever prefix keeps the number between 1 and 999: 10000 ms shows as "10 s",
    0.5 V as "500 mV". Typed units are converted ("1 s" in a ms box: value() is 1000)
    and the kind of unit typed is kept (mV vs µA when both are accepted). A bare
    number is in the unit shown (or in `bare`, when set), and the arrows step in it.
    `families` lists other units it takes: [(unit, how many base units one is)]."""

    def __init__(self, lo, hi, unit, families=None, decimals=4, step=1.0):
        super().__init__(minimum=lo, maximum=hi, decimals=decimals, singleStep=step)
        self.setKeyboardTracking(False)       # update when you finish typing, not on every digit
        self.unit = ""
        self.bare = ""                        # a bare number's unit, whatever is shown ("" = the unit shown)
        self.set_unit(unit, families)

    def set_unit(self, unit: str, families=None) -> None:
        """Base unit and accepted units. Shows the base unit again."""
        self.unit = unit
        self._families = families or [(unit, 1.0)]
        self._convert = _converter(self._families)
        self.shown = unit
        self.lineEdit().setText(self.textFromValue(self.value()))

    def _shown_factor(self) -> float:
        convert = getattr(self, "_convert", None)    # Qt asks for text before __init__ finishes
        return (convert(self.shown) if convert else None) or 1.0

    def _tidy(self, typed: str) -> str:
        for fam, _ in self._families:
            if unit_factor(typed, fam) is not None:
                return _tidy_unit(typed, fam)
        return typed

    def _best_unit(self, v: float) -> str:
        """The unit to show v in: same kind as the unit shown now, with the largest
        prefix that keeps the number at least 1 (so under 1000)."""
        fam = next((f for f, _ in self._families if unit_factor(self.shown, f) is not None), None)
        if fam is None or v == 0:
            return self.shown
        base = fam[1:] if len(fam) > 1 and fam[0] in _PREFIX else fam
        if base not in _SI and base not in _SHOW_PREFIXES:
            if fam not in _SI and fam not in _SHOW_PREFIXES:
                return self.shown             # mmHg isn't milli-mHg; a.u. takes no prefix
            base = fam
        options = [u for u in (p + base for p in _SHOW_PREFIXES.get(base, ("µ", "m", ""))) if self._convert(u)]
        if not options:                       # a unit without prefixes (mmHg, /min, none)
            return self.shown
        best = options[0]
        for u in options:
            if abs(v) >= self._convert(u) * (1 - 1e-9):
                best = u
        # Above the base unit (k, M), only a prefix that gives a whole number: 10000 Hz is
        # "10 kHz" but 2500 Hz stays "2500 Hz" rather than "2.5 kHz".
        base_f = self._convert(base) or 1.0
        while self._convert(best) > base_f * (1 + 1e-9):
            x = v / self._convert(best)
            if abs(x - round(x)) < 1e-9 * max(1.0, abs(x)):
                break
            best = options[options.index(best) - 1]
        return best

    def textFromValue(self, v: float) -> str:
        if not hasattr(self, "shown"):
            return f"{v:g}"
        unit = self._best_unit(v)
        # Qt also asks for the text of the least and the most the box takes, to size it: only the
        # box's own value changes the unit shown (else a 0 after that read "0 mA" in a µA box)
        if v == self.value():
            self.shown = unit
        factor = self._convert(unit) or 1.0
        shown = v / factor
        # as many decimals as the box keeps in base units, in the unit shown
        dec = max(0, self.decimals() + round(np.log10(factor)))
        return f"{round(shown, dec):.10g} {unit}".rstrip()

    def valueFromText(self, text: str) -> float:
        if not hasattr(self, "_convert"):            # still in __init__
            return super().valueFromText(text)
        if self.specialValueText() and text == self.specialValueText():
            return self.minimum()
        try:
            v, unit = parse_quantity(text, self._convert, self.bare or self.shown)
        except ValueError:
            return self.value()
        self.shown = self._tidy(unit)          # show what was typed from now on
        return v

    def validate(self, text: str, pos: int):
        S = QtGui.QValidator.State
        if not hasattr(self, "_convert"):            # still in __init__
            return S.Intermediate, text, pos
        if self.specialValueText() and text == self.specialValueText():
            return S.Acceptable, text, pos
        try:
            v, _ = parse_quantity(text, self._convert, self.bare or self.shown)
        except ValueError:
            return S.Intermediate, text, pos   # still typing; Qt puts the old value back if left like this
        ok = self.minimum() - 1e-9 <= v <= self.maximum() + 1e-9
        return (S.Acceptable if ok else S.Intermediate), text, pos

    def fixup(self, text: str) -> str:
        return self.textFromValue(self.value())

    def stepBy(self, steps: int) -> None:
        # The step is set for the base unit (0.2 ms); in seconds that's 0.2 s.
        base = self.singleStep()
        self.setSingleStep(base * self._shown_factor() / (self._convert(self.unit) or 1.0))
        try:
            super().stepBy(steps)
        finally:
            self.setSingleStep(base)
