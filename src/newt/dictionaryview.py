"""Learn › Newt Dictionary: each word Newt uses, what it means, and what other software and
textbooks call it (dictionary.py), with a search box and a filter for Newt's own words."""
from __future__ import annotations

from html import escape

from pyqtgraph.Qt import QtWidgets, QtGui

from .dictionary import ENTRIES, matches

FILTERS = (("all", "All"), ("newt", "Newt's own words"), ("std", "Same as elsewhere"))


class DictionaryWindow(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Newt Dictionary")
        self.kind = "all"
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(8)
        v.addWidget(QtWidgets.QLabel(
            "What each word in Newt means, and what LabChart, pCLAMP/Clampfit, Spike2 "
            "and textbooks call the same thing."))
        row = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit(placeholderText="Search a word: sweep, PSTH, gain…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.draw)
        row.addWidget(self.search, 1)
        group = QtWidgets.QButtonGroup(self)
        for key, text in FILTERS:
            b = QtWidgets.QToolButton(text=text, checkable=True, checked=key == "all")
            b.clicked.connect(lambda _=False, key=key: self.set_kind(key))
            group.addButton(b)
            row.addWidget(b)
        v.addLayout(row)
        self.view = QtWidgets.QTextBrowser()
        self.view.setOpenLinks(False)
        v.addWidget(self.view, 1)
        self.resize(720, 640)
        self.draw()

    def set_kind(self, key: str) -> None:
        self.kind = key
        self.draw()

    def draw(self) -> None:
        pal = self.palette()
        muted = pal.color(QtGui.QPalette.ColorRole.PlaceholderText).name()
        accent = pal.color(QtGui.QPalette.ColorRole.Highlight).name()
        rows = [e for e in ENTRIES if matches(e, self.search.text(), self.kind)]
        if not rows:
            self.view.setHtml(f"<p style='color:{muted}'>No word matches.</p>")
            return
        out = []
        for word, where, kind, aka, meaning in rows:
            tag = "Newt's word" if kind == "newt" else "standard"
            names = ", ".join(
                f"<span style='color:{accent}'>{escape(a)}</span>"
                + (f" <span style='color:{muted}'>({escape(who)})</span>" if who else "")
                for a, who in aka)
            out.append(
                f"<p style='margin:10px 0 2px'><b>{escape(word)}</b>"
                f" &nbsp;<span style='color:{muted}; font-size:small'>{tag} · {escape(where)}</span></p>"
                f"<p style='margin:0'>{escape(meaning)}</p>"
                f"<p style='margin:2px 0 8px'><span style='color:{muted}; font-size:small'>ALSO CALLED</span>"
                f" &nbsp;{names}</p>")
        self.view.setHtml("".join(out))
