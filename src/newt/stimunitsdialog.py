"""Setup ▸ Stimulus units…: show the stimulus as a voltage, or as a current worked out by
Ohm's law from a formula in V and R (stimunits.py). R can be imported from the Breadboard
simulator's Input voltage (its series resistance). OK sets [stimulator] units and scale
for the whole app (main.set_stim_units); levels are still sent and saved in volts."""
from __future__ import annotations

from pyqtgraph.Qt import QtWidgets

from . import stimunits as SU
from . import style
from .unitbox import UnitSpinBox

OHMS = [("Ω", 1.0), ("kΩ", 1e3), ("MΩ", 1e6)]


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
        v = QtWidgets.QVBoxLayout(self)
        g = QtWidgets.QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)

        self.btn_v = QtWidgets.QPushButton("Voltage", checkable=True)
        self.btn_i = QtWidgets.QPushButton("Current", checkable=True)
        group = QtWidgets.QButtonGroup(self)
        seg = QtWidgets.QHBoxLayout()
        seg.setSpacing(2)
        for b in (self.btn_v, self.btn_i):
            group.addButton(b)
            seg.addWidget(b)
        seg.addStretch(1)
        g.addWidget(QtWidgets.QLabel("Show it as"), 0, 0)
        g.addLayout(seg, 0, 1)

        self.formula = QtWidgets.QLineEdit(cfg.stim_formula or SU.DEFAULT_FORMULA)
        self.formula.setToolTip("V is the stimulator's output, in volts. Use V, R, numbers (10k, 1M), "
                                "+ − × ÷ and brackets")
        self.unit = QtWidgets.QComboBox()
        for u, _ in SU.CURRENT:
            self.unit.addItem(u)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("<b>I =</b>"))
        row.addWidget(self.formula, 1)
        row.addWidget(self.unit)
        g.addWidget(QtWidgets.QLabel("Formula"), 1, 0)
        g.addLayout(row, 1, 1)

        self.r = UnitSpinBox(0, 1e12, "Ω", families=OHMS, step=1)
        self.r.setMinimumWidth(110)
        self.r.setToolTip("The resistance the current goes through: your own value, or the breadboard's")
        self.btn_import = QtWidgets.QPushButton("Import from breadboard")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.r)
        row.addWidget(self.btn_import)
        row.addStretch(1)
        g.addWidget(QtWidgets.QLabel("R"), 2, 0)
        g.addLayout(row, 2, 1)
        self.r_from = QtWidgets.QLabel("The resistance the current goes through. Your own value, or the breadboard's.")
        self.r_from.setWordWrap(True)
        g.addWidget(self.r_from, 3, 1)
        v.addLayout(g)

        self.live = QtWidgets.QLabel()
        self.live.setWordWrap(True)
        self.live.setMinimumHeight(44)
        v.addWidget(self.live)
        hint = QtWidgets.QLabel("A formula must be a straight line through 0: so many units per volt. Levels are "
                                "still sent and saved in volts; Simple and Complex Stimulus, the run bar and the "
                                "DataPad show them in these units.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['muted']}")
        v.addWidget(hint)
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                                  | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        v.addWidget(self.buttons)
        self.setMinimumWidth(480)

        current = cfg.stim_units in dict(SU.CURRENT)
        (self.btn_i if current else self.btn_v).setChecked(True)
        if current:
            self.unit.setCurrentText(cfg.stim_units)
        else:
            self.unit.setCurrentText("µA")
        p = board_input(cfg)
        self.r.setValue(cfg.stim_r if cfg.stim_r > 0 else (p.r_s if p is not None else 1e6))
        self.btn_import.setEnabled(p is not None)
        self.btn_import.setToolTip("Use the series resistance of the breadboard's Input voltage" if p is not None
                                   else "The breadboard has no Input voltage with a series resistance")
        group.buttonClicked.connect(lambda *_: self._show())
        self.formula.textChanged.connect(lambda *_: self._show())
        self.unit.currentIndexChanged.connect(lambda *_: self._show())
        self.r.valueChanged.connect(self._r_typed)
        self.btn_import.clicked.connect(self.import_from_board)
        self._show()

    # -- what OK would set ---------------------------------------------------------------
    def result_units(self) -> tuple[str, float, str, float]:
        """(units, units per volt, formula, R). Raises ValueError while the formula is wrong."""
        if self.btn_v.isChecked():
            return "V", 1.0, "", 0.0
        f, unit, r = self.formula.text().strip(), self.unit.currentText(), self.r.value()
        return unit, SU.scale_for(f, r, unit), f, r if SU.uses_r(f) else 0.0

    def import_from_board(self) -> None:
        p = board_input(self.main.cfg)
        if p is None:
            return
        self.r.blockSignals(True)
        self.r.setValue(p.r_s)
        self.r.blockSignals(False)
        self.r_from.setText(f"<span style='color:#2f9a5d'>✓ From the breadboard’s Input voltage at {p.a}: "
                            f"{self.r.text()} series resistance.</span>")
        self._show()

    def _r_typed(self, *_):
        self.r_from.setText("Your own value.")
        self._show()

    def _show(self) -> None:
        current = self.btn_i.isChecked()
        for w in (self.formula, self.unit, self.r, self.btn_import):
            w.setEnabled(current and (w is not self.btn_import or board_input(self.main.cfg) is not None))
        t, ok = self._t, True
        if not current:
            self.live.setText("Levels are shown and typed in <b>V</b>.")
            self.live.setStyleSheet("")
        else:
            try:
                unit, k, _, _ = self.result_units()
                self.live.setText(f"<b>1 V → {k:.4g} {unit}</b> &nbsp;·&nbsp; 10 V → {10 * k:.4g} {unit}<br>"
                                  f"So an Amplitude of 10 {unit} sends {10 / k:.4g} V.")
                self.live.setStyleSheet("")
            except ValueError as e:
                ok = False
                self.live.setText(str(e))
                self.live.setStyleSheet(f"color: {t['error']}")
        self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def accept(self) -> None:
        try:
            units, k, formula, r = self.result_units()
        except ValueError:
            return
        self.main.set_stim_units(units, k, formula, r)
        super().accept()
