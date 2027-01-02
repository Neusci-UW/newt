"""Setup ▸ Stimulus units…: a tick turns conversion on; then a formula in V (the stimulator's
output, in volts) and variables (Gain G, Resistance R, and custom ones the student adds) give
the stimulus in units of the student's choosing: a gain, an isolator's µA per volt, or a current
by Ohm's law (stimunits.py). R can be imported from the Breadboard simulator's Input voltage (its
series resistance). Done sets [stimulator] units and scale for the whole app (stimcontrol.stim_units_dialog, once it has closed);
levels are still sent and saved in volts."""
from __future__ import annotations

import html
import math

from pyqtgraph.Qt import QtCore, QtWidgets

from . import stimunits as SU
from . import style
from .unitbox import symbol_field

GREEN = "#2f9a5d"
FIXED = ("G", "R")


def plain(x: float) -> str:
    """A number to four figures, never as 1e+04."""
    d = max(0, 3 - math.floor(math.log10(abs(x)))) if x else 0
    s = f"{x:,.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def board_input(cfg):
    """The breadboard's Input voltage with a series resistance (the stimulator's first), or None."""
    vins = [p for p in cfg.sim_breadboard.parts if p.kind == "vin" and p.r_s > 0]
    return next((p for p in vins if p.source == "stim"), vins[0] if vins else None)


class StimUnitsDialog(QtWidgets.QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Stimulus units")
        cfg = main.cfg
        t = style.tokens(main._app_mode()) if hasattr(main, "_app_mode") else style.tokens(style.LIGHT)
        self._t = t
        self._board = board_input(cfg)
        v = QtWidgets.QVBoxLayout(self)

        self.convert = QtWidgets.QCheckBox("Convert the stimulus to other units")
        font = self.convert.font()
        font.setBold(True)
        self.convert.setFont(font)
        v.addWidget(self.convert)

        self.inner = QtWidgets.QWidget()
        iv = QtWidgets.QVBoxLayout(self.inner)
        iv.setContentsMargins(22, 2, 0, 0)
        iv.setSpacing(6)
        self.formula = symbol_field(QtWidgets.QLineEdit(cfg.stim_formula or SU.DEFAULT_FORMULA))
        self.unit = QtWidgets.QComboBox()
        self.unit.setEditable(True)
        symbol_field(self.unit.lineEdit(), unit=True)
        self.unit.addItems(SU.SUGGESTED)
        self.unit.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)   # a typed unit isn't added to the list
        self.unit.completer().setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseSensitive)   # Pa stays Pa, not pA
        self.unit.setMinimumWidth(80)
        self.unit.setToolTip("Pick or type any units. V is volts and Ω is ohms: an answer that is a voltage, or a "
                             "current (an Ω in it), is converted to a unit of its kind (V / R in µA); otherwise it "
                             "is taken in your units as it is (V × 10 in µA: 10 µA per volt)")
        row = QtWidgets.QHBoxLayout()
        left = QtWidgets.QWidget()              # Formula ⓘ: what can go in it
        left.setMinimumWidth(104)
        h = QtWidgets.QHBoxLayout(left)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        h.addWidget(QtWidgets.QLabel("Formula"))
        self.info = QtWidgets.QToolButton(text="ⓘ", objectName="formulaInfo")
        self.info.setAutoRaise(True)
        self.info.setAccessibleName("What can go in the formula")
        self.info.clicked.connect(lambda: QtWidgets.QToolTip.showText(
            self.info.mapToGlobal(self.info.rect().bottomLeft()), self.info.toolTip(), self.info))
        h.addWidget(self.info)
        h.addStretch(1)
        row.addWidget(left)
        row.addWidget(self.formula, 1)
        row.addWidget(QtWidgets.QLabel("in"))
        row.addWidget(self.unit)
        iv.addLayout(row)
        sect = self._muted("<b>VARIABLES</b>")
        sect.setContentsMargins(0, 6, 0, 0)
        iv.addWidget(sect)
        self.vgrid = QtWidgets.QGridLayout()
        self.vgrid.setHorizontalSpacing(6)
        self.vgrid.setVerticalSpacing(6)
        self.vgrid.setColumnMinimumWidth(0, 104)
        self.vgrid.setColumnStretch(5, 1)
        iv.addLayout(self.vgrid)
        self.btn_add = QtWidgets.QPushButton("+ Add custom variable")
        self.btn_add.setToolTip("A value of your own, with a name and a symbol to use in the formula")
        row = QtWidgets.QHBoxLayout()
        row.addSpacing(110)
        row.addWidget(self.btn_add)
        row.addStretch(1)
        iv.addLayout(row)
        v.addWidget(self.inner)

        self.live = QtWidgets.QLabel()
        self.live.setWordWrap(True)
        self.live.setMinimumHeight(44)
        self.btn_missing = QtWidgets.QPushButton()
        self.btn_missing.hide()
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.addWidget(self.live, 1)
        row.addWidget(self.btn_missing, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        v.addLayout(row)
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                                  | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText("Done")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)
        self.setMinimumWidth(520)

        # the variables: Gain and Resistance first (always there), then the student's own
        saved = {x["sym"]: x for x in cfg.stim_vars}
        self.vars = []                          # R starts at 1 Ω: Import from breadboard puts the input's in
        for d in SU.default_vars(1.0):
            self.vars.append(self._model({**d, **saved.get(d["sym"], {}), "name": d["name"]}, fixed=True))
        self.vars += [self._model(x) for x in cfg.stim_vars if x["sym"] not in FIXED]

        self.convert.setChecked(cfg.stim_convert)
        self.unit.setCurrentText(cfg.stim_formula_unit or (cfg.stim_units if cfg.stim_convert else "µA"))
        self.convert.toggled.connect(lambda *_: self._show())
        self.formula.textChanged.connect(lambda *_: self._show())
        self.unit.currentTextChanged.connect(lambda *_: self._show())
        self.btn_add.clicked.connect(lambda: self.add_var())
        self.btn_missing.clicked.connect(lambda: self.add_var(self.btn_missing.property("sym")))
        self._build_rows()

    def _muted(self, text: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(text)
        lab.setWordWrap(True)
        lab.setStyleSheet(f"color: {self._t['muted']}")
        return lab

    @staticmethod
    def _model(d: dict, fixed: bool = False) -> dict:
        return {"name": d.get("name", ""), "sym": d.get("sym", ""), "text": f"{float(d.get('value', 0)):g}"
                if d.get("value", "") != "" else "", "unit": d.get("unit", ""), "fixed": fixed, "note": ""}

    # -- the variables' rows -------------------------------------------------------------
    def _build_rows(self) -> None:
        while self.vgrid.count():
            w = self.vgrid.takeAt(0).widget()
            if w is not None:                   # (hidden, not unparented: a widget without a parent is a window,
                w.hide()                        # and Import, just clicked, is one of these)
                w.deleteLater()
        for i, x in enumerate(self.vars):
            self._add_row(i, x)
        self._show()

    def _add_row(self, i: int, x: dict) -> None:
        if x["fixed"]:
            self.vgrid.addWidget(QtWidgets.QLabel(f"{x['name']} (<b>{x['sym']}</b>)"), i, 0)
        else:
            left = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(left)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(3)
            name = QtWidgets.QLineEdit(x["name"], placeholderText="Name")
            name.setFixedWidth(70)
            sym = symbol_field(QtWidgets.QLineEdit(x["sym"], maxLength=3))   # tau as τ, as in the formula
            sym.setFixedWidth(34)
            sym.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            sym.setToolTip("Its symbol in the formula")
            for w in (name, QtWidgets.QLabel("("), sym, QtWidgets.QLabel(")")):
                h.addWidget(w)
            name.textChanged.connect(lambda s, x=x: (x.update(name=s), self._show()))
            sym.textChanged.connect(lambda s, x=x: (x.update(sym=s.strip()), self._show()))
            x["_name"] = name
            self.vgrid.addWidget(left, i, 0)
        val = QtWidgets.QLineEdit(x["text"], placeholderText="value")
        val.setFixedWidth(80)
        val.textEdited.connect(lambda s, x=x: (x.update(text=s, note=""), self._show()))
        self.vgrid.addWidget(val, i, 1)
        if x["sym"] != "G" or not x["fixed"]:
            unit = QtWidgets.QComboBox()
            units = [u for u, _ in SU.OHMS] if x["fixed"] else ["—"] + [u for u, _ in SU.OHMS]
            unit.addItems(units)
            unit.setCurrentText(x["unit"] or "—")
            unit.currentTextChanged.connect(lambda s, x=x: (x.update(unit="" if s == "—" else s, note=""),
                                                             self._show()))
            self.vgrid.addWidget(unit, i, 2)
        if x["fixed"] and x["sym"] == "R":
            imp = QtWidgets.QPushButton("Import from breadboard")
            imp.setEnabled(self._board is not None)
            imp.setToolTip("Use the series resistance of the breadboard's Input voltage" if self._board is not None
                           else "The breadboard has no Input voltage with a series resistance")
            imp.clicked.connect(lambda *_, x=x: self.import_from_board(x))
            self.vgrid.addWidget(imp, i, 3)
        elif not x["fixed"]:
            rm = QtWidgets.QToolButton(text="✕", objectName="remove", toolTip="Remove this variable")
            rm.clicked.connect(lambda *_, x=x: self.remove_var(x))
            self.vgrid.addWidget(rm, i, 3)
        x["_note"] = QtWidgets.QLabel()
        self.vgrid.addWidget(x["_note"], i, 4)

    def _can_use(self) -> str:
        """What the formula can have in it, the student's own variables too (the ⓘ beside it)."""
        rows = [("V", "the stimulator’s output, in volts")] + [
            (x["sym"], (x["name"] or "your variable").lower() if x["fixed"] else x["name"] or "your variable")
            for x in self.vars if x["sym"]]
        rows += [("+ − × ÷ ( )", "arithmetic"), ("10k, 1 MΩ", "numbers, with a prefix or Ω if you like")]
        return "<table cellspacing='3'>" + "".join(
            f"<tr><td><b>{html.escape(a)}</b>&nbsp;&nbsp;</td><td>{html.escape(b)}</td></tr>" for a, b in rows) + "</table>"

    def add_var(self, sym: str | None = None) -> None:
        taken = {x["sym"] for x in self.vars} | {"V"}
        sym = sym or next(s for s in "KABCDEFHJLMNPQSTUWXYZ" if s not in taken)
        self.vars.append(self._model({"sym": sym}))
        self._build_rows()
        self.vars[-1]["_name"].setFocus()

    def remove_var(self, x: dict) -> None:
        self.vars.remove(x)
        self._build_rows()

    def import_from_board(self, x: dict) -> None:
        p = board_input(self.main.cfg)
        if p is None:
            return
        o = SU.ohms(p.r_s)
        x.update(text=f"{o['value']:g}", unit=o["unit"],
                 note=f"<span style='color:{GREEN}'>✓ the breadboard’s, at {p.a}</span>")
        self._build_rows()

    # -- what Done would set ---------------------------------------------------------------
    def _values(self, strict: bool) -> list[dict]:
        """The variables as stimunits takes them. Strict: a variable the formula uses must have a
        number (ValueError); otherwise one that hasn't counts as 0."""
        used, out = SU.symbols(self.formula.text()), []
        for x in self.vars:
            try:
                value = SU.number(x["text"])
            except ValueError:
                if strict and x["sym"] in used:
                    raise ValueError(f"Give {x['name'] or x['sym']} ({x['sym']}) a value") from None
                value = 0.0
            out.append({"name": x["name"], "sym": x["sym"], "value": value, "unit": x["unit"]})
        return out

    def result_units(self) -> tuple[str, float]:
        """(units, units per volt) Done would set. Raises ValueError while the formula is wrong."""
        if not self.convert.isChecked():
            return "V", 1.0
        unit = self.unit.currentText().strip()
        return unit, SU.per_volt(self.formula.text().strip(), self._values(strict=True), unit)

    def _show(self) -> None:
        on = self.convert.isChecked()
        self.inner.setEnabled(on)
        used = SU.symbols(self.formula.text())
        self.info.setToolTip(self._can_use())
        for x in self.vars:
            note = x["note"] or (f"<span style='color:{self._t['muted']}'>not in formula</span>"
                                 if x["fixed"] and x["sym"] not in used else "")
            x["_note"].setText(note)
        self.btn_missing.hide()
        ok = True
        if not on:
            self.live.setText("Levels are shown and typed in <b>V</b>, as they are sent.")
            self.live.setStyleSheet(f"color: {self._t['muted']}")
        else:
            try:
                unit, k = self.result_units()
                self.live.setText(f"<b>1 V → {plain(k)} {unit}</b><br>"
                                  f"So an Amplitude of 10 {unit} sends {plain(10 / k)} V.")
                self.live.setStyleSheet("")
            except ValueError as e:
                ok = False
                self.live.setText(str(e))
                self.live.setStyleSheet(f"color: {self._t['error']}")
                if isinstance(e, SU.Unknown):
                    self.btn_missing.setText(f"Add {e.sym}")
                    self.btn_missing.setProperty("sym", e.sym)
                    self.btn_missing.show()
        self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def event(self, e) -> bool:
        """Always wide and tall enough for the variables' rows (Import from breadboard and its note), which
        come and go: measured once the new ones are laid out. The height is worked out here because Qt
        doesn't hold a window to it when its text wraps: the rows would overlap instead."""
        done = super().event(e)
        if e.type() in (QtCore.QEvent.Type.LayoutRequest, QtCore.QEvent.Type.Show) and self.layout() is not None:
            need = max(520, self.layout().minimumSize().width())
            if need != self.minimumWidth():
                self.setMinimumWidth(need)
            tall = self.layout().minimumHeightForWidth(max(need, self.width()))
            if tall != self.minimumHeight():
                self.setMinimumHeight(tall)
        return done

    def accept(self) -> None:
        try:
            units, k = self.result_units()
        except ValueError:
            return
        self.picked = (units, k, self.formula.text().strip(), self._values(strict=False),
                       self.convert.isChecked(), self.unit.currentText().strip())
        super().accept()
