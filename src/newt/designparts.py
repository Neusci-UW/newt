"""The parts of Acquisition › Complex Stimulus (complexstimpage.py), in the Simple Stimulus style:

- StimPicture: the whole stimulus drawn large, segment by segment (A, B, C…). Every trial
  is drawn faded and the one shown bold; the selected segment is shaded and its numbers
  written in orange. Click a segment to pick it.
- SegmentPanel: the picked segment's settings in big boxes, each level and duration with a
  dashed "per trial" box under it (blank: the same every trial; +0.5: added each trial;
  0.5, 1, 2: one value per trial).
- KindPicker: "+ Add segment"'s menu, a small picture of each kind.

Levels show in the stimulator's units (×scale); the Stimulus keeps volts at the output.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from pyqtgraph import arrayToQPath
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import stim as stimmod
from . import style
from .simplestimpage import DIM, _spin, _time_spin, level_families, level_spin, unit_spin
from .units import _converter
from .stimdesign import FIELDS, HINTS, KINDS, TRIAL_STOPS, icon_points, trial_rgb
from .stimdesign import dims as part_dims

# The kinds, their settings and words, where segments are, trial colors and a segment's
# numbers are plain Python, shared with the HTML front end (stimdesign.py).


# ---------------------------------------------------------------------------- icons
def kind_icon(kind: str, extra: dict, color: str, w: int = 64, h: int = 30) -> QtGui.QPixmap:
    """A small picture of a kind of segment, for the picker."""
    pts = icon_points(kind, extra)
    pix = QtGui.QPixmap(w * 2, h * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(color), 2))
    p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x * w / 64, y * h / 30) for x, y in pts]))
    p.end()
    return pix


class KindPicker(QtWidgets.QFrame):
    """A popup grid: a picture, the name and a few words for each kind."""

    picked = QtCore.Signal(str, dict)

    def __init__(self, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        self.setObjectName("kindPicker")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(10, 10, 10, 10)
        self.grid.setSpacing(6)
        self.buttons = []
        for i, (label, kind, extra, hint) in enumerate(KINDS):
            b = QtWidgets.QToolButton()
            b.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setText(f"{label}\n{hint}")
            b.setIconSize(QtCore.QSize(64, 30))
            b.setMinimumWidth(150)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, k=kind, e=extra: self._pick(k, e))
            self.buttons.append((b, kind, extra))
            self.grid.addWidget(b, i // 4, i % 4)
        self.apply_theme(style.LIGHT)

    def _pick(self, kind: str, extra: dict) -> None:
        self.hide()
        self.picked.emit(kind, dict(extra))

    def popup_under(self, w: QtWidgets.QWidget) -> None:
        self.adjustSize()
        pos = w.mapToGlobal(QtCore.QPoint(w.width() - self.width(), w.height() + 4))
        self.move(pos)
        self.show()

    def apply_theme(self, mode: str) -> None:
        t = style.tokens(mode)
        self.setStyleSheet(f"QFrame#kindPicker {{ background: {t['panel']}; border: 1px solid {t['field_border']};"
                           f" border-radius: 8px; }}"
                           f"QToolButton {{ border: 1px solid {t['line']}; border-radius: 6px; padding: 4px; }}"
                           f"QToolButton:hover {{ border-color: {t['focus']}; background: {t['selection']}; }}")
        for b, kind, extra in self.buttons:
            b.setIcon(QtGui.QIcon(kind_icon(kind, extra, t["focus"])))


# ---------------------------------------------------------------------------- the picture
def trial_color(f: float) -> QtGui.QColor:
    """The color for a trial at fraction f (0 = the first, 1 = the last)."""
    return QtGui.QColor(*trial_rgb(f))


class StimPicture(QtWidgets.QWidget):
    picked = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(230)
        self.setMouseTracking(True)
        self.waves: list[np.ndarray] = []      # every trial's waveform; the shown one last
        self.trial_ids: list[int] = []         # which trial each wave is (0 = the first)
        self.n_trials = 1
        self.spans: list[tuple[int, int]] = []
        self.names: list[str] = []
        self.sel = -1
        self.dims: list[str] = []
        self.rate = 1.0
        self.units = "V"
        self.k = 1.0
        self.colors = dict(wave="#1a5fd0", dim="#d9822b", text="#5c6370", ink="#1f2328", line="#d9dce1",
                           sel=QtGui.QColor(26, 95, 208, 20), axis="#c9ced6")
        self._hover = -1
        self.compact = False          # a small copy: just the traces, no letters, axis or numbers
        self._range = (0.0, 1.0)      # the waves' lowest and highest values
        self._paths: tuple | None = None   # (key, picture): the traces, kept until the data or size changes

    def set_data(self, waves, spans, names, sel, dims, rate, units, k, trial_ids=None, n_trials=1) -> None:
        self.waves, self.spans, self.names, self.sel, self.dims = waves, spans, names, sel, dims
        self.trial_ids = list(trial_ids) if trial_ids is not None else [0] * len(waves)
        self.n_trials = max(1, n_trials)
        self.rate, self.units, self.k = rate, units, k
        self._range = (min([0.0] + [float(w.min()) for w in waves if len(w)]),
                       max([0.0] + [float(w.max()) for w in waves if len(w)]))
        self._paths = None
        self.update()

    def _geom(self):
        # below the plot: the letters, the names, and (several trials) the trial colors' key
        below = 46 if self.n_trials <= 1 else 62
        L, R, T, B = ((4, self.width() - 4, 4, self.height() - 4) if self.compact
                      else (52, self.width() - 14, 30, self.height() - below))
        n = max((len(w) for w in self.waves), default=1)
        n = max(n, self.spans[-1][1] if self.spans else 1, 2)
        lo, hi = self._range
        if hi - lo < 1e-9:
            hi, lo = lo + 1.0, lo - 0.1
        pad = (hi - lo) * 0.08
        lo, hi = lo - pad, hi + pad
        X = lambda i: L + i / (n - 1) * (R - L)
        Y = lambda v: B - (v - lo) / (hi - lo) * (B - T)
        return L, R, T, B, X, Y, n, lo, hi

    def _band_at(self, x: float) -> int:
        if not self.spans:
            return -1
        L, R, T, B, X, Y, n, lo, hi = self._geom()
        for i, (a, b) in enumerate(self.spans):
            if X(a) <= x <= X(max(a + 1, b)):
                return i
        return -1

    def mouseMoveEvent(self, ev):
        if self.compact:
            return
        i = self._band_at(ev.position().x())
        if i != self._hover:
            self._hover = i
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if i >= 0 else QtCore.Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, ev):
        self._hover = -1
        self.update()

    def mousePressEvent(self, ev):
        if self.compact:
            return
        i = self._band_at(ev.position().x())
        if i >= 0:
            self.picked.emit(i)

    def _trace(self, w: np.ndarray, L, R, T, B, n, lo, hi) -> QtGui.QPainterPath:
        """The waveform as a path, at most two points per pixel (min and max), so noise
        and fast sines still show their full height. In numpy: this runs for every trial."""
        w = np.asarray(w, dtype=float)
        m = len(w)
        if m == 0:
            return QtGui.QPainterPath()
        cols = max(1, int(R - L))
        if m <= cols * 2:
            idx, ys = np.arange(m, dtype=float), w
        else:
            edges = np.linspace(0, m, cols + 1).astype(int)[:-1]
            mx, mn = np.maximum.reduceat(w, edges), np.minimum.reduceat(w, edges)
            ends = np.append(edges[1:], m)
            rising = w[edges] <= w[np.maximum(ends - 1, edges)]
            ys = np.column_stack([np.where(rising, mn, mx), np.where(rising, mx, mn)]).ravel()
            idx = np.repeat((edges + ends) / 2, 2)
        xs = L + idx / (n - 1) * (R - L)
        ys = B - (ys - lo) / (hi - lo) * (B - T)
        return arrayToQPath(xs, ys, connect="all")

    def paintEvent(self, ev):
        c = self.colors
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        L, R, T, B, X, Y, n, lo, hi = self._geom()
        if not self.waves and not self.compact:
            p.setPen(QtGui.QColor(c["text"]))
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter,
                       "No segments yet. + Add segment builds the stimulus, one piece at a time.")
            return
        small = QtGui.QFont(self.font())
        bold = QtGui.QFont(self.font())
        bold.setBold(True)
        # the segments: shaded when picked or under the mouse, dashed edges, letter and kind under
        for i, (a, b) in enumerate([] if self.compact else self.spans):
            x0, x1 = X(a), X(max(a + 1, b))
            r = QtCore.QRectF(x0, T - 22, x1 - x0, B - T + 22)
            if i == self.sel or i == self._hover:
                col = QtGui.QColor(c["sel"])
                if i != self.sel:
                    col.setAlpha(col.alpha() // 2)
                p.fillRect(r, col)
            pen = QtGui.QPen(QtGui.QColor(c["wave"] if i == self.sel else c["line"]), 1)
            if i != self.sel:
                pen.setStyle(QtCore.Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setFont(bold)
            p.setPen(QtGui.QColor(c["wave"] if i == self.sel else c["ink"]))
            if x1 - x0 >= 12 or i == self.sel:       # too narrow: no room for its letter
                p.drawText(QtCore.QRectF(x0 - 10, B + 4, x1 - x0 + 20, 16), QtCore.Qt.AlignmentFlag.AlignHCenter,
                           stimmod.letter(i))
            if x1 - x0 > 46 and i < len(self.names):
                p.setFont(small)
                p.setPen(QtGui.QColor(c["text"]))
                p.drawText(QtCore.QRectF(x0, B + 20, x1 - x0, 16), QtCore.Qt.AlignmentFlag.AlignHCenter,
                           p.fontMetrics().elidedText(self.names[i], QtCore.Qt.TextElideMode.ElideRight, int(x1 - x0) - 4))
        # 0 and the axis labels
        p.setFont(small)
        p.setPen(QtGui.QPen(QtGui.QColor(c["axis"]), 1))
        p.drawLine(QtCore.QPointF(L, Y(0)), QtCore.QPointF(R, Y(0)))
        p.setPen(QtGui.QColor(c["text"]))
        for v in () if self.compact else (hi, 0.0, lo):
            if v == 0.0 or abs(Y(v) - Y(0)) > 14:
                p.drawText(QtCore.QRectF(0, Y(v) - 8, L - 6, 16),
                           QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter,
                           f"{v * self.k:.3g} {self.units}")
        total_ms = n / self.rate * 1000
        if not self.compact:
            p.drawText(QtCore.QRectF(R - 120, B + 4, 120, 16), QtCore.Qt.AlignmentFlag.AlignRight, f"{total_ms:.4g} ms")
        # every trial in its color along the map, the shown one last and thickest
        many = self.n_trials > 1
        # drawn once into a picture, kept until the data, size or colors change: wide antialiased
        # pens are slow to stroke, and the quest's pulsing ring repaints this 20 times a second
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), self.compact, dpr, str(c))
        if self._paths is None or self._paths[0] != key:
            pm = QtGui.QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(QtCore.Qt.GlobalColor.transparent)
            q = QtGui.QPainter(pm)
            q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            for j, w in enumerate(self.waves):
                last = j == len(self.waves) - 1
                tid = self.trial_ids[j] if j < len(self.trial_ids) else 0
                col = trial_color(tid / (self.n_trials - 1)) if many else QtGui.QColor(c["wave"])
                if many and not last:
                    col.setAlpha(170)
                pen = QtGui.QPen(col, (3.2 if last else 2.0) if not self.compact else (2.2 if last else 1.4))
                pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin if last else QtCore.Qt.PenJoinStyle.BevelJoin)
                q.setPen(pen)
                q.drawPath(self._trace(w, L, R, T, B, n, lo, hi))
            q.end()
            self._paths = (key, pm)
        p.drawPixmap(0, 0, self._paths[1])
        # the map's key: trial 1 → n
        if many and not self.compact:
            kw, kh = 110, 8
            x0, y0 = R - kw - 40, B + 44              # its own row, under the segments' names
            grad = QtGui.QLinearGradient(x0, 0, x0 + kw, 0)
            for f, _ in TRIAL_STOPS:
                grad.setColorAt(f, trial_color(f))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QBrush(grad))
            p.drawRoundedRect(QtCore.QRectF(x0, y0, kw, kh), 3, 3)
            p.setFont(small)
            p.setPen(QtGui.QColor(c["text"]))
            p.drawText(QtCore.QRectF(x0 - 60, y0 - 4, 56, 16),
                       QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, "Trial 1")
            p.drawText(QtCore.QRectF(x0 + kw + 4, y0 - 4, 40, 16),
                       QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, str(self.n_trials))
        # the picked segment's numbers, in orange, above it
        if 0 <= self.sel < len(self.spans) and self.dims:
            a, b = self.spans[self.sel]
            p.setFont(bold)
            p.setPen(QtGui.QColor(c["dim"]))
            text = " · ".join(self.dims)
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(text) + 8
            cx = (X(a) + X(max(a + 1, b))) / 2
            x = min(max(L, cx - tw / 2), R - tw)
            p.drawText(QtCore.QRectF(x, T - 20, tw, 16), QtCore.Qt.AlignmentFlag.AlignHCenter, text)
        p.end()

    def apply_theme(self, mode: str) -> None:
        t = style.tokens(mode)
        sel = QtGui.QColor(t["focus"])
        sel.setAlpha(28)
        self.colors = dict(wave=t["focus"], dim=DIM[mode], text=t["subtle"], ink=t["ink"], line=t["line"],
                           sel=sel, axis=t["field_border"])
        self.update()


# ---------------------------------------------------------------------------- the editor
# How a setting changes from trial to trial: (mode, menu text, tooltip).
HOW = (("same", "Same", "The same {it} every trial"),
       ("add", "Add each", "Add this much to the {it} each trial"),
       ("span", "From–to", "Evenly spaced from the {it} above (trial 1) to this (the last trial)"),
       ("log", "Log", "Each trial × the same from the {it} above (trial 1) to this (the last trial): 1, 10, 100"),
       ("list", "List", "One {it} per trial, typed: 0.5, 1, 2"))


class SegmentPanel(QtWidgets.QFrame):
    """The picked segment's settings. `edited` gives the changed segment back; `list_typed`
    the length of a per-trial list that was typed (so there can be that many trials)."""

    edited = QtCore.Signal(dict)
    moved = QtCore.Signal(int)
    removed = QtCore.Signal()
    problem = QtCore.Signal(str)
    list_typed = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("segPanel")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self._mode = style.LIGHT
        self.part: dict = {}
        self.index = -1
        self.n_trials = 1
        self._hows: list[dict] = []                 # each setting's How it changes controls
        self.units, self.k = "V", 1.0
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 12)
        v.setSpacing(10)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        self.title = QtWidgets.QLabel()
        self.hint = QtWidgets.QLabel()
        self.hint.setWordWrap(True)
        self.btn_left = QtWidgets.QPushButton("◀")
        self.btn_left.setToolTip("Move this segment earlier")
        self.btn_right = QtWidgets.QPushButton("▶")
        self.btn_right.setToolTip("Move this segment later")
        self.btn_remove = QtWidgets.QPushButton("Remove")
        self.btn_remove.setToolTip("Take this segment out")
        head.addWidget(self.title)
        head.addWidget(self.hint, 1)
        for b in (self.btn_left, self.btn_right, self.btn_remove):
            b.setFlat(True)
            head.addWidget(b)
        v.addLayout(head)
        self.body = QtWidgets.QWidget()
        self.body_lay = QtWidgets.QHBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(16)
        v.addWidget(self.body)
        self.btn_left.clicked.connect(lambda: self.moved.emit(-1))
        self.btn_right.clicked.connect(lambda: self.moved.emit(1))
        self.btn_remove.clicked.connect(self.removed.emit)

    # -- building ------------------------------------------------------------------------
    def show_part(self, i: int, part: dict, units: str, k: float, n_parts: int, n_trials: int = 1) -> None:
        self.index, self.part, self.units, self.k = i, dict(part), units, k
        self.n_parts, self.n_trials = n_parts, max(1, int(n_trials))
        self._hows = []
        kind = part.get("kind", "step")
        name = "Train" if kind == "pulse" and int(part.get("count", 1)) > 1 else stimmod.SEG_KINDS.get(kind, kind)
        self.title.setText(f"<b>{stimmod.letter(i)} · {name}</b>")
        self.hint.setText(HINTS.get(kind, ""))
        self.btn_left.setEnabled(i > 0)
        self.btn_right.setEnabled(i < n_parts - 1)
        self.btn_remove.setEnabled(n_parts > 1)
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget()
            if w is not None:                    # hidden at once, not when Qt gets round to deleting it
                w.hide()
                w.deleteLater()
        for key, label, what, dkey in FIELDS.get(kind, []):
            self.body_lay.addWidget(self._field(key, label, what, dkey))
        extra = self._extras(kind)
        if extra is not None:
            self.body_lay.addWidget(extra)
        self.body_lay.addStretch(1)

    def _field(self, key, label, what, dkey) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lab = QtWidgets.QLabel(label if key == "offset" else f"<span style='color:{DIM[self._mode]}'>■</span> {label}")
        head = QtWidgets.QHBoxLayout()                  # the label, and How it changes on its right
        head.setSpacing(8)
        head.addWidget(lab)
        head.addStretch(1)
        lay.addLayout(head)
        val = self.part.get(key, 0)
        if what == "n":
            box = QtWidgets.QSpinBox(minimum=1, maximum=1000)
            box.setKeyboardTracking(False)
            box.setValue(int(val))
            box.setMinimumWidth(110)
            box.setToolTip(f"{label} of {stimmod.letter(self.index)}")
            box.valueChanged.connect(lambda v, key=key: self._set(key, int(v)))
        else:
            k = self.k if what == "level" else 1.0
            box = self._num_box(what, k, f"{label} of {stimmod.letter(self.index)}")
            box.setValue(float(val) * k)
            box.valueChanged.connect(lambda v, key=key, k=k: self._set(key, float(v) / k))
        if dkey:
            lay.addWidget(self._how(key, label, what, dkey, box, head))
        else:
            lay.addWidget(box)
        lay.addStretch(1)
        return w

    def _num_box(self, what: str, k: float, tip: str, signed: bool = False) -> QtWidgets.QAbstractSpinBox:
        """A number box for a setting measured as `what` (level: the page's units, k to a volt)."""
        return (level_spin(self.units, k, tip, top=1000) if what == "level" else
                _time_spin(-600000 if signed else 0, 600000, 3, "ms", tip) if what == "ms" else
                unit_spin(-100000 if signed else 0.001, 100000, 3, "Hz", tip) if what == "Hz" else
                _spin(-1000, 1000, 3, "×", tip))

    # -- How it changes from trial to trial ------------------------------------------------
    def _how(self, key: str, label: str, what: str, dkey: str, box: QtWidgets.QWidget,
             head: QtWidgets.QHBoxLayout) -> QtWidgets.QWidget:
        """How a setting changes from trial to trial: the same; an amount added each trial;
        an even (From–to) or Log span from the setting's box (the first trial) to a last value;
        or a list, one value per trial. The way is picked on the label's line; the setting's box
        and the second number sit side by side, captioned; under them, the trials' values."""
        k = self.k if what == "level" else 1.0
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        combo = QtWidgets.QComboBox()
        for mode, text, tip in HOW:
            combo.addItem(text, mode)
            combo.setItemData(combo.count() - 1, tip.format(it=label.lower()), QtCore.Qt.ItemDataRole.ToolTipRole)
        combo.setToolTip(f"How {label.lower()} changes from one trial to the next")
        head.addWidget(combo)
        first, second = QtWidgets.QLabel("First trial"), QtWidgets.QLabel()
        for x in (first, second):
            x.setObjectName("trialCap")
        to = QtWidgets.QLabel()                         # → for a span, + for Add
        to.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        to.setMinimumWidth(14)
        num = self._num_box(what, k, f"{label} of {stimmod.letter(self.index)}", signed=True)
        lst = QtWidgets.QLineEdit()
        lst.setObjectName("perTrial")
        lst.setPlaceholderText("0.5, 1, 2")
        lst.setToolTip("One value per trial. A unit may be typed: 1, 2, 5 ms")
        right = QtWidgets.QWidget()                     # the second number, or the list
        rl = QtWidgets.QHBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(num)
        rl.addWidget(lst)
        for x in (to, right):                           # hidden, they still hold their place: the box stays half wide
            sp = x.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            x.setSizePolicy(sp)
        g = QtWidgets.QGridLayout()
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(2)
        g.addWidget(first, 0, 0)
        g.addWidget(second, 0, 2)
        g.addWidget(box, 1, 0)
        g.addWidget(to, 1, 1)
        g.addWidget(right, 1, 2)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(2, 1)
        v.addLayout(g)
        prev = QtWidgets.QLabel()
        prev.setObjectName("trialValues")
        prev.setWordWrap(True)
        v.addWidget(prev)
        c = {"key": key, "dkey": dkey, "what": what, "k": k, "combo": combo, "to": to, "num": num,
             "lst": lst, "prev": prev, "first": first, "second": second, "right": right, "label": label}
        combo.setCurrentIndex(max(0, combo.findData(self._how_mode(key, dkey))))
        self._how_fill(c)
        convert = _converter(level_families(self.units, k) if what == "level" else [(
            {"ms": "ms", "Hz": "Hz"}.get(what, "×"), 1.0)])
        combo.currentIndexChanged.connect(lambda _i, c=c: self._how_picked(c))
        num.valueChanged.connect(lambda x, c=c: self._how_number(c, x))
        lst.editingFinished.connect(lambda lst=lst, dkey=dkey, k=k, cv=convert: self._per_trial(lst, dkey, k, cv))
        self._hows.append(c)
        return w

    def _how_mode(self, key: str, dkey: str) -> str:
        p = self.part
        if p.get("m_" + key) in stimmod.SPANS:
            return p["m_" + key]
        try:
            got = stimmod.parse_per_trial(p.get(dkey, ""))
        except ValueError:
            return "list"
        return "same" if got is None else "add" if got[0] == "step" else "list"

    def _how_values(self, c: dict) -> list[float]:
        """Each trial's value now, in the part's own units (as far as a short list goes)."""
        base, out = float(self.part.get(c["key"], 0) or 0), []
        for t in range(self.n_trials):
            try:
                out.append(stimmod.per_trial(base, self.part.get(c["dkey"], ""), t))
            except ValueError:
                break
        return out

    def _how_fill(self, c: dict) -> None:
        """Show the controls of the picked way, holding the part's values."""
        mode, p, key, k = c["combo"].currentData(), self.part, c["key"], c["k"]
        try:
            got = stimmod.parse_per_trial(p.get(c["dkey"], ""))
        except ValueError:
            got = None
        num = c["num"]
        num.blockSignals(True)
        if mode == "add":
            num.setValue((got[1] if got and got[0] == "step" else 0.0) * k)
        elif mode in stimmod.SPANS:
            num.setValue(float(p.get("e_" + key, p.get(key, 0)) or 0) * k)
        num.blockSignals(False)
        lst = c["lst"]
        if mode == "list":
            lst.setText(stimmod.format_per_trial(got, k) if got and got[0] == "list" else p.get(c["dkey"], ""))
            lst.setProperty("set", bool(lst.text()))
            lst.style().unpolish(lst)
            lst.style().polish(lst)
        span, it = mode in stimmod.SPANS, c["label"].lower()
        two = span or mode == "add"                     # the box and a second number, captioned
        c["to"].setText("→" if span else "+")
        c["to"].setVisible(two)
        c["first"].setVisible(two)
        c["second"].setVisible(two)
        c["second"].setText("Last trial" if span else "Added each trial")
        tip = (f"The last trial's {it}; the box on the left is the first trial's" if span else
               f"Added to {it} each trial after the first")
        for x in (c["to"], c["second"], num):
            x.setToolTip(tip)
        c["right"].setVisible(mode != "same")
        num.setVisible(two)
        lst.setVisible(mode == "list")
        self._how_preview(c)

    def _how_preview(self, c: dict) -> None:
        """The trials' values under the controls (not for Same, nor for a typed List)."""
        mode, lab, p, key = c["combo"].currentData(), c["prev"], self.part, c["key"]
        lab.setVisible(mode not in ("same", "list"))
        if mode in ("same", "list"):
            return
        base = float(p.get(key, 0) or 0)
        if mode == "log":
            try:
                stimmod.span_values(base, float(p.get("e_" + key, base) or 0), 2, "log")
            except ValueError:
                lab.setText("Log needs the first and last trials on the same side of 0, neither 0.")
                return
        unit = self.units if c["what"] == "level" else {"ms": "ms", "Hz": "Hz"}.get(c["what"], "×")
        nums = [f"{x * c['k']:.3g}".replace("-", "−") for x in self._how_values(c)]
        text = ", ".join(nums) if len(nums) <= 6 else ", ".join(nums[:3]) + " … " + ", ".join(nums[-2:])
        lab.setText(f"Trials: {text} {unit}")

    def _how_picked(self, c: dict) -> None:
        """A new way picked: start it from the values the trials have now."""
        mode, p, key, dkey, n = c["combo"].currentData(), self.part, c["key"], c["dkey"], self.n_trials
        base = float(p.get(key, 0) or 0)
        one = 1.0 / c["k"]                              # one of the box's units
        vals = self._how_values(c) or [base]
        last = vals[-1]
        p.pop("m_" + key, None)
        p.pop("e_" + key, None)
        if mode == "same":
            p[dkey] = ""
        elif mode == "add":
            p[dkey] = f"{(last - base) / (len(vals) - 1) if last != base else one:+.10g}"
        elif mode in stimmod.SPANS:
            end = last if last != base else base + one * (max(n, 2) - 1)
            p["m_" + key], p["e_" + key] = mode, end
            try:
                p[dkey] = stimmod.span_spec(base, end, n, mode)
            except ValueError:
                p[dkey] = ""
        else:
            vals = vals if len(vals) > 1 else vals * 2      # one number alone would be a step
            p[dkey] = ", ".join(f"{x:.10g}" for x in vals)
        self._how_fill(c)
        self.edited.emit(dict(p))

    def _how_number(self, c: dict, x: float) -> None:
        """The amount added each trial, or the last trial's value, typed."""
        mode, p, key = c["combo"].currentData(), self.part, c["key"]
        if mode == "add":
            p[c["dkey"]] = f"{x / c['k']:+.10g}"
        elif mode in stimmod.SPANS:
            p["e_" + key] = x / c["k"]
            try:
                p[c["dkey"]] = stimmod.span_spec(float(p.get(key, 0) or 0), x / c["k"], self.n_trials, mode)
            except ValueError:
                p[c["dkey"]] = ""
        else:
            return
        self._how_preview(c)
        self.edited.emit(dict(p))

    def set_part(self, part: dict, n_trials: int) -> None:
        """The segment as the page has it now (its spans spread over n_trials)."""
        self.part, self.n_trials = dict(part), max(1, int(n_trials))
        for c in self._hows:
            self._how_preview(c)

    def _extras(self, kind: str) -> QtWidgets.QWidget | None:
        p = self.part
        if kind == "pulse":
            cb = QtWidgets.QCheckBox("Biphasic")
            cb.setToolTip("Each pulse goes up, then down by as much")
            cb.setChecked(bool(p.get("biphasic")))
            cb.toggled.connect(lambda on: self._set("biphasic", bool(on)))
            return cb
        if kind == "chirp":
            return self._toggle("Sweep", ("Linear", "Log"), 1 if p.get("log") else 0, lambda i: self._set("log", i == 1))
        if kind == "noise":
            same = int(p.get("seed", 0)) != 0
            return self._toggle("Each trial", ("New noise", "Same noise"), 1 if same else 0,
                                lambda i: self._set("seed", 7 if i == 1 else 0))
        if kind == "points":
            return self._points()
        if kind == "file":
            w = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(QtWidgets.QLabel("File"))
            row = QtWidgets.QHBoxLayout()
            name = QtWidgets.QLabel(Path(p.get("file", "")).name or "(none)")
            b = QtWidgets.QPushButton("Choose…")
            b.clicked.connect(self._browse)
            row.addWidget(name)
            row.addWidget(b)
            lay.addLayout(row)
            tp = QtWidgets.QPushButton("Type points instead")
            tp.setFlat(True)
            tp.clicked.connect(lambda: self.edited.emit({**stimmod.new_part("points"), "level": 1.0}))
            lay.addWidget(tp)
            lay.addStretch(1)
            return w
        return None

    def _toggle(self, label, names, on, fn) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(QtWidgets.QLabel(label))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        group = QtWidgets.QButtonGroup(w)
        for i, n in enumerate(names):
            b = QtWidgets.QPushButton(n, checkable=True)
            b.setChecked(i == on)
            group.addButton(b, i)
            row.addWidget(b)
        group.idClicked.connect(fn)
        lay.addLayout(row)
        lay.addStretch(1)
        return w

    def _points(self) -> QtWidgets.QWidget:
        p = self.part
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(QtWidgets.QLabel(f"Points (time in ms, level in {self.units})"))
        table = QtWidgets.QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["time (ms)", f"level ({self.units})"])
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.setMinimumWidth(220)
        table.setMaximumHeight(170)
        for a, b in p.get("points") or []:
            r = table.rowCount()
            table.insertRow(r)
            table.setItem(r, 0, QtWidgets.QTableWidgetItem(f"{float(a):g}"))
            table.setItem(r, 1, QtWidgets.QTableWidgetItem(f"{float(b) * self.k:g}"))
        table.itemChanged.connect(lambda *_: self._points_edited(table))
        lay.addWidget(table)
        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("+ Point")
        rm = QtWidgets.QPushButton("− Last")

        def add_row():
            pts = p.get("points") or [[0.0, 0.0]]
            last = pts[-1]
            self._set_points(pts + [[float(last[0]) + 10.0, 0.0]], rebuild=True)
        add.clicked.connect(add_row)
        rm.clicked.connect(lambda: self._set_points((p.get("points") or [])[:-1], rebuild=True))
        row.addWidget(add)
        row.addWidget(rm)
        row.addWidget(self._toggle("", ("Lines", "Steps"), 1 if p.get("join") == "step" else 0,
                                   lambda i: self._set("join", "step" if i == 1 else "line")))
        frm = QtWidgets.QPushButton("From file…")
        frm.setToolTip("Use a waveform file instead (one column of volts, or time and volts)")
        frm.clicked.connect(self._browse)
        row.addWidget(frm)
        lay.addLayout(row)
        return w

    def _points_edited(self, table) -> None:
        pts = []
        for r in range(table.rowCount()):
            try:
                a = float(table.item(r, 0).text())
                b = float(table.item(r, 1).text()) / self.k
            except (AttributeError, ValueError):
                self.problem.emit(f"Row {r + 1}: type a number in both columns.")
                return
            pts.append([a, b])
        self._set_points(pts)

    def _set_points(self, pts, rebuild=False) -> None:
        if len(pts) < 2:
            self.problem.emit("Custom points need at least two points.")
            return
        self.part["points"] = pts
        self.part["dur"] = max(float(a) for a, _ in pts)
        self.edited.emit(dict(self.part))
        if rebuild:
            self.show_part(self.index, self.part, self.units, self.k, self.n_parts)

    def _browse(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Waveform file", "",
                                                        "Waveforms (*.csv *.txt *.tsv);;All files (*)")
        if path:
            self.edited.emit({**stimmod.new_part("file", 1.0), "file": path,
                              "d_level": self.part.get("d_level", "")})

    # -- edits ---------------------------------------------------------------------------
    def _set(self, key, value) -> None:
        self.part[key] = value
        self.edited.emit(dict(self.part))

    def _per_trial(self, box: QtWidgets.QLineEdit, dkey: str, k: float, convert=None) -> None:
        try:
            got = stimmod.parse_per_trial(box.text(), convert)
        except ValueError as e:
            self.problem.emit(f"{stimmod.letter(self.index)}: {e}")
            return
        text = stimmod.format_per_trial(got, 1.0 / k)
        if text == self.part.get(dkey, ""):
            return
        box.setProperty("set", bool(text))
        box.style().unpolish(box)
        box.style().polish(box)
        self.part[dkey] = text
        self.edited.emit(dict(self.part))
        if got and got[0] == "list":
            self.list_typed.emit(len(got[1]))

    def dims(self) -> list[str]:
        """The picked segment's main numbers, for the picture."""
        return part_dims(self.part, self.units, self.k)

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        t = style.tokens(mode)
        self.setStyleSheet(f"QFrame#segPanel {{ border: 1px solid {t['line']}; border-radius: 8px; }}"
                           f"QLabel#trialValues, QLabel#trialCap {{ color: {t['subtle']}; }}"
                           f"QLineEdit#perTrial {{ border: 1px dashed {t['field_border']}; }}"
                           f"QLineEdit#perTrial[set=\"true\"] {{ border: 1px solid {t['focus']};"
                           f" background: {t['selection']}; }}")
        self.hint.setStyleSheet(f"color: {t['subtle']}")
