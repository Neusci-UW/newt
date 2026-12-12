"""Double-click text on a chart to edit or delete it: its title, an axis label, a legend entry, or
a note drawn on the plot. What you change is kept with the chart (in its look), and put back each
time the chart is drawn again; Restore text in the chart's settings undoes all of it.
"""
from __future__ import annotations

import re

import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets


class Element:
    """One piece of text on a plot. `key` names it across redraws; value None is the text as drawn,
    "" is deleted, anything else is what you wrote."""

    def __init__(self, key: str, text: str, rect, apply):
        self.key, self.text, self.rect, self.apply = key, text, rect, apply


def _axis(axis: pg.AxisItem):
    if not hasattr(axis, "_label_drawn"):               # its label, as it works itself out, kept to go back to
        axis._label_drawn, axis._label_text = axis.labelString, None

        def drawn() -> str:                             # your words, dressed as the label was (its colour)
            was = axis._label_drawn()
            if axis._label_text is None:
                return was
            m = re.match(r"(<span[^>]*>).*(</span>)$", was)
            return f"{m.group(1)}{axis._label_text}{m.group(2)}" if m else axis._label_text
        axis.labelString = drawn

    def apply(value):
        axis._label_text = value
        axis.showLabel(value != "")
        axis._updateLabel()
    return apply


def elements(pw: pg.PlotWidget, index: int) -> list[Element]:
    """The text showing on a plot: its title, axis labels, legend entries and notes."""
    pi = pw.getPlotItem()
    found = []
    title = pi.titleLabel
    if title.isVisible() and title.text:
        found.append(Element(f"{index}:title", title.text, title.sceneBoundingRect,
                             lambda v: pi.setTitle(v or None)))
    for side in ("left", "bottom"):
        axis = pi.getAxis(side)
        shown = axis.isVisible() and axis.label.isVisible() and axis.label.toPlainText()
        if shown:
            found.append(Element(f"{index}:{side}", shown, axis.label.sceneBoundingRect, _axis(axis)))
    legend = getattr(pi, "legend", None)
    for sample, label in (legend.items if legend is not None else []):
        if not label.isVisible():
            continue
        label._drawn = getattr(label, "_drawn", label.text)

        def apply(v, sample=sample, label=label):
            label.setText(label._drawn if v is None else _sub(v) if v else v)
            for w in (sample, label):
                w.setVisible(v != "")
        found.append(Element(f"{index}:legend:{label._drawn}", label.text, label.sceneBoundingRect, apply))
    notes = [it for it in pi.vb.allChildren() if isinstance(it, pg.TextItem)]
    for k, note in enumerate(notes):
        if note.isVisible() and note.toPlainText():
            note._drawn = getattr(note, "_drawn", note.toPlainText())

            def apply(v, note=note):
                note.setText(note._drawn if v is None else v)
                note.setVisible(v != "")
            found.append(Element(f"{index}:note:{k}", note.toPlainText(), note.sceneBoundingRect, apply))
    return found


def _sub(text: str) -> str:
    """Typed text for a legend entry: V_max with a true subscript."""
    from .chartstyle import html_sub
    return html_sub(text)


def apply_texts(chart) -> None:
    """Put the chart's edited text back on its plots."""
    edits = chart.look.get("texts") or {}
    if not edits:
        return
    for i, pw in enumerate(chart.plots()):
        for e in elements(pw, i):
            if e.key in edits:
                e.apply(edits[e.key])


class _Dialog(QtWidgets.QDialog):
    def __init__(self, text: str, edited: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit text")
        self.result_value: str | None = None             # "" is delete; None, back to what was drawn
        lay = QtWidgets.QVBoxLayout(self)
        self.line = QtWidgets.QLineEdit(text)
        self.line.setMinimumWidth(320)
        lay.addWidget(self.line)
        row = QtWidgets.QHBoxLayout()
        lay.addLayout(row)
        delete = QtWidgets.QPushButton("Delete")
        delete.setToolTip("Take this text off the chart")
        delete.clicked.connect(lambda: self._done(""))
        row.addWidget(delete)
        if edited:
            back = QtWidgets.QPushButton("Restore")
            back.setToolTip("Put back the text the chart draws")
            back.clicked.connect(lambda: self._done(None))
            row.addWidget(back)
        row.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QtWidgets.QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(lambda: self._done(self.line.text()))
        row.addWidget(cancel)
        row.addWidget(ok)
        self.line.selectAll()

    def _done(self, value) -> None:
        self.result_value = value
        self.accept()


def _plain(text: str) -> str:
    """The text to type over: as it reads, its sub- and superscripts written I_R and x^2."""
    text = re.sub(r"<sub>(.*?)</sub>", r"_\1", text or "")
    text = re.sub(r"<sup>(.*?)</sup>", r"^\1", text)
    return re.sub(r"<[^>]+>", "", text).replace("&nbsp;", " ").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


class _Esc(QtCore.QObject):
    def __init__(self, box, close):
        super().__init__(box)
        self.close = close

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.KeyPress and ev.key() == QtCore.Qt.Key.Key_Escape:
            self.close()
            return True
        return False


class TextEditor(QtCore.QObject):
    """Watches a chart's plots for a double-click on text."""

    def __init__(self, chart):
        super().__init__(chart)
        self.chart = chart
        self.direct = False            # one click on a piece of text, and it's typed over where it is (Single Plot)
        self.on_edit = None            # f(key, value) -> True if it took the change itself (a title the Figure tab has)
        self._down = None              # where the button went down: a click is a press and release in one place
        self._box: QtWidgets.QLineEdit | None = None

    def watch(self, pw: pg.PlotWidget) -> None:
        if not getattr(pw, "_text_watched", False):
            pw._text_watched = True
            pw.viewport().installEventFilter(self)

    def eventFilter(self, obj, ev):
        T = QtCore.QEvent.Type
        if self.direct and ev.type() in (T.MouseButtonPress, T.MouseButtonRelease):
            if ev.button() != QtCore.Qt.MouseButton.LeftButton:
                return False
            if ev.type() == T.MouseButtonPress:
                self._down = ev.position()
                return False
            down, self._down = self._down, None
            if down is None or (ev.position() - down).manhattanLength() > 4:
                return False                              # a drag (the plot grabbed and moved), not a click
            hit, pw = self._hit(obj, ev)
            if hit is not None:
                self.edit_here(pw, hit)
            return False
        if ev.type() != T.MouseButtonDblClick or ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return False
        hit, pw = self._hit(obj, ev)
        if hit is None:
            return False
        if self.direct:
            return True                                   # (its first click opened it already)
        if ":legend:" in hit.key:                         # a legend entry: renamed where it is
            self.edit_here(pw, hit)
        else:
            self.edit(hit)
        return True

    def _hit(self, obj, ev):
        pw = obj.parent()
        plots = self.chart.plots()
        if pw not in plots:
            return None, pw
        at = pw.mapToScene(ev.position().toPoint())
        return next((e for e in elements(pw, plots.index(pw)) if e.rect().contains(at)), None), pw

    def edit_here(self, pw: pg.PlotWidget, e: Element) -> None:
        """A box over the text, to type in: Return (or a click elsewhere) keeps it, Esc leaves it as it
        was, and nothing in the box takes the text off the chart."""
        self.close_box()
        r = pw.mapFromScene(e.rect()).boundingRect()
        box = self._box = QtWidgets.QLineEdit(_plain(e.text), pw)
        box.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        box.setStyleSheet("QLineEdit { background: white; color: black; border: 1px solid #1a73e8; border-radius: 3px; padding: 1px 4px; }")
        w = min(pw.width() - 8, max(160, box.fontMetrics().horizontalAdvance(box.text()) + 40))
        h = box.sizeHint().height()
        x = min(max(4, r.center().x() - w // 2), pw.width() - w - 4)
        y = min(max(4, r.center().y() - h // 2), pw.height() - h - 4)
        box.setGeometry(int(x), int(y), int(w), int(h))
        box._was, box._key, box._apply = box.text(), e.key, e.apply
        box.installEventFilter(_Esc(box, self.close_box))
        box.editingFinished.connect(self._keep)
        box.show()
        box.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
        box.selectAll()

    def close_box(self) -> None:
        box, self._box = self._box, None
        if box is not None:
            box.blockSignals(True)
            box.hide()
            box.deleteLater()

    def _keep(self) -> None:
        box = self._box
        if box is None:
            return
        value, was, key, apply = box.text(), box._was, box._key, box._apply
        self.close_box()
        if value == was:
            return
        texts = self.chart.look.setdefault("texts", {})
        if value and self.on_edit is not None and self.on_edit(key, value):
            texts.pop(key, None)                          # the Figure tab's own title or label: kept there
        elif value.strip() and key == f"{self.chart.main_plot()}:title":
            texts.pop(key, None)                          # its title is its name: renamed
            self.chart.rename(value)
        else:
            texts[key] = value
            apply(value)
        self._legend(key)
        self.chart.saved()
        self.chart.texts_changed()

    def _legend(self, key: str) -> None:
        """A legend entry's text changed: the legend fitted round it again."""
        fit = getattr(self.chart, "legend_changed", None)
        if fit is not None and ":legend:" in key:
            fit()

    def edit(self, e: Element) -> None:
        texts = self.chart.look.setdefault("texts", {})
        dlg = _Dialog(e.text, e.key in texts, self.chart.window())
        if not dlg.exec():
            return
        if dlg.result_value is None:                      # back to what the chart draws: draw it again
            texts.pop(e.key, None)
            self.chart.refresh()
        else:
            texts[e.key] = dlg.result_value
            e.apply(dlg.result_value)
            self._legend(e.key)
        self.chart.saved()
        self.chart.texts_changed()
