"""A chart on the Analysis canvas. Any chart can be open more than once. What every copy
shares is on the page (the recordings, gain, stimulus fit, the spikes found, the repeats);
what's set per copy is on the chart: its name, spike units, pinned blocks, zoom link, its
look (line thickness, grid lines, axis ranges) and the settings it adds with field().

A chart only draws while it can be seen: refresh() marks it stale, and it catches up when
it's shown.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtGui, QtWidgets

from . import analysis as A
from . import style, theme
from .charttext import TextEditor, apply_texts
from .helpview import add_help, guide_button
from .plotzoom import add_buttons
from .viewkit import View, show_scale_bar, shrink_combos, style_plot, with_slider
from . import chartstyle as CS
from . import livefig as LF
from .chartstyle import LOOK  # noqa: F401  (its look: one record, read by the chart and its figure)


def _family(item, family: str = CS.FAMILY) -> None:
    """A text item in the figure's face (Font in Single Plot; Arial), at the size it has."""
    if item is None:
        return
    f = item.font()
    if f.family() != family:
        f.setFamily(family)
        item.setFont(f)



def _smooth_lines(pi, L: dict) -> None:
    """Smoothing (Single Plot's card, in its look's figure keys) on the lines drawn now, as the
    figure draws them: each line's own samples kept (_smooth_raw), the smoothed ones shown. New
    data drawn since replaces what's kept; Off puts the samples back. Live streams stay as they are."""
    from . import figspec as F
    fig = L.get("fig") or {}
    ax = pi.getAxis("bottom")
    text, units = (ax.labelText or "").strip(), (ax.labelUnits or "").strip()
    xlabel = L.get("xlabel") or (f"{text} ({units})" if units else text)
    method = fig.get("smooth_method", "mean")
    for it in pi.listDataItems():
        if not isinstance(it, pg.PlotDataItem) or getattr(it, "_stream", None) is not None:
            continue
        pen = it.opts.get("pen")
        if pen is None or pg.mkPen(pen).style() == pg.QtCore.Qt.PenStyle.NoPen:
            continue                              # points on their own stay where they are
        many = hasattr(it, "set_traces")
        try:
            x, y = it.getOriginalDataset()
        except Exception:
            continue
        if x is None or y is None:
            continue
        raw = getattr(it, "_smooth_raw", None)
        if raw is None or y is not getattr(it, "_smooth_out", None):
            raw = it._smooth_raw = (x, y, getattr(it, "_fs", None))     # drawn afresh: these are its samples
            it._smooth_key = None
        n = F.smooth_points(fig, raw[0], xlabel)
        key = (n, method) if n >= 3 else None
        if key == getattr(it, "_smooth_key", None):
            continue
        rx, ry, fs = raw
        if key is None:
            out = ry
        elif many:
            out = np.array([F.smoothed(r, n, method) for r in np.atleast_2d(ry)])
        else:
            out = F.smoothed(ry, n, method)
        if many:
            it.set_traces(out, fs)
            out = it._Y
        else:
            it.setData(rx, out)
            out = it.getOriginalDataset()[1]
        it._smooth_out, it._smooth_key = out, key
        if key is None:
            it._smooth_raw = it._smooth_out = None

class Chart(View):
    kind = ""                      # its name in Add chart (its heading there is in canvas.GROUPS)
    y = ""                         # what runs up its y axis, shown beside its name there
    tip = ""                       # the question it answers
    counts_spikes = False          # a Measure window dragged across it counts spikes
    link = ""                      # the charts it zooms with: "time", "phase", or none
    measure = None                 # what a Measure window on it is, (kind, on) as in measure.py; None: by its link
    help = ""                      # its help topic, or a guide's section ("plots.html#kinds": help_what names it)
    help_what = ""
    uses_units = True              # can show its own units
    uses_blocks = True             # can be pinned to chosen blocks

    def __init__(self, page, cid: str = ""):
        super().__init__(page)
        self._mode = page._mode
        self.id = cid
        self.name = self.kind
        self.dock = None
        self.pin: dict | None = None          # {"stems": blocks, "picked": those of them, "pages": names}
        self.own_units: set[int] | None = None
        self.linked = True
        self.look = CS.new_look()
        self.look_hooks: list = []            # called after its look is put on (Single Plot's fitted curve)
        self.stale = True
        self.auto_hide = False                # from a built-in layout: gives up its room when empty
        self.collapsed = False                # nothing to show: its dock gives up its room
        self._fields: dict[str, QtWidgets.QWidget] = {}
        self._wanted: dict[str, object] = {}  # saved choices for channels not listed yet
        self.body = QtWidgets.QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(2)
        self._texts = TextEditor(self)
        self.options = self._make_options()
        self._fill_units()
        if type(self).scale_bars is not Chart.scale_bars:        # a chart that can swap its axes for scale bars
            self.bars = QtWidgets.QCheckBox("Scale bars")
            self.bars.setToolTip("Swap the axes of this chart's plots against time for small scale bars, as in a "
                                 "published figure. Drag a bar to move it; its numbers follow the zoom")
            self.field("bars", "", self.bars, self.show_bars)
            if self.time_bars:                                    # stacked plots: which of them say how long
                self.bar_time = QtWidgets.QComboBox()
                for label, key in (("On the bottom plot", "last"), ("On every plot", "each"), ("On none", "none")):
                    self.bar_time.addItem(label, key)
                self.bar_time.setToolTip("Which plots' scale bars have a time bar too: the bottom one (they share "
                                         "their time), every one, or none")
                self.field("bar_time", "Time bar", self.bar_time, self.show_bars)
                self.bar_time.setEnabled(False)

    # -- its settings ---------------------------------------------------------------------
    def _make_options(self) -> QtWidgets.QWidget:
        side = QtWidgets.QWidget()
        self._side = QtWidgets.QVBoxLayout(side)
        self._side.setContentsMargins(0, 0, 0, 0)
        self._side.setSpacing(8)
        self.heading = QtWidgets.QLabel()
        self.heading.hide()                   # the settings panel above names the chart already (it said it twice)
        self._side.addWidget(self.heading)    # (kept in place: other parts insert after it by position)
        # its name is its title (above it, centered): set in Labels, or by double-clicking the title
        self.texts_btn = QtWidgets.QPushButton("Restore edited text")
        self.texts_btn.setToolTip("Put back any title, label or note you changed or deleted by double-clicking it")
        self.texts_btn.clicked.connect(self._restore_texts)
        self.texts_btn.hide()
        self._side.addWidget(self.texts_btn)
        # the spike units it shows: the Spikes panel's, or chosen here (laid out like its Groups)
        self.units_group = QtWidgets.QGroupBox("Spike units")
        ul = QtWidgets.QVBoxLayout(self.units_group)
        self.units_same = QtWidgets.QRadioButton("Same as the Spikes panel")
        self.units_same.setToolTip("Show the units ticked in the Units table of Spikes")
        self.units_own = QtWidgets.QRadioButton("Choose")
        self.units_own.setToolTip("Show just the units ticked here, whatever Spikes shows: say Unit 1 here and "
                                  "Unit 2 on another chart")
        self.units_same.setChecked(True)
        ul.addWidget(self.units_same)
        ul.addWidget(self.units_own)
        self.unit_ticks = QtWidgets.QWidget()
        self._ticks = QtWidgets.QVBoxLayout(self.unit_ticks)
        self._ticks.setContentsMargins(12, 0, 0, 0)
        self._ticks.setSpacing(2)
        ul.addWidget(self.unit_ticks)
        self.units_own.toggled.connect(lambda *_: self._units_mode_changed())
        self.pin_box = QtWidgets.QCheckBox("Pin to these trials")
        self.pin_box.setToolTip("Keep this chart on the trials selected now, while the others follow the selection")
        self.pin_box.toggled.connect(self.set_pinned)
        self.pin_note = QtWidgets.QLabel()
        self.pin_note.setWordWrap(True)
        self.link_box = QtWidgets.QCheckBox("Zoom with the others")
        self.link_box.setChecked(True)
        self.link_box.setToolTip("Zoom and pan with the other charts against time, or against phase. Off: on its own")
        self.link_box.toggled.connect(self._link_toggled)
        # a chart's own trials are its own Groups, set with the Groups of the settings panel
        self.pin_box.hide()
        self.pin_note.hide()
        self.follow_box = QtWidgets.QCheckBox("Keep its Canvas figures up to date")
        self.follow_box.setToolTip("On: this chart's figures on the Figure Canvas are drawn again from it whenever you "
                                   "open the Canvas (its trials, its view, its look). Off: they stay as you sent them")
        self.follow_box.toggled.connect(self._follow_toggled)
        # zoom linking, Canvas follow and chart-own spike units: no longer offered (always linked,
        # figures stay as sent, units as the Spikes panel's); the widgets stay unshown for the code that sets them
        self.units_group.hide()
        self.settings_box = QtWidgets.QGroupBox("Settings")
        self.form = QtWidgets.QFormLayout(self.settings_box)
        self.settings_box.hide()
        self._side.addWidget(self.settings_box)
        if ".html" in self.help:
            guide_button(self.settings_box, lambda page: self.page.main.open_guide(page), self.help,
                         self.help_what, corner=True)
            self.settings_box.show()
        elif self.help:
            add_help(self.settings_box, self.help)
            self.settings_box.show()
        self._side.addStretch(1)
        return side

    def field(self, key: str, label: str, widget: QtWidgets.QWidget, then=None,
              form: QtWidgets.QFormLayout | None = None) -> QtWidgets.QWidget:
        """A setting of this copy: shown with the chart's settings (or in `form`, a section of
        its own) and saved with the layout. Changing it calls then() (default: draw again)."""
        self._fields[key] = widget
        form = self.form if form is None else form           # (an empty layout is falsy)
        if form is self.form and not getattr(self, "hide_settings", False):
            self.settings_box.show()
        shown = with_slider(widget) if isinstance(widget, QtWidgets.QAbstractSpinBox) else widget
        if label:
            form.addRow(label, shown)
        else:
            form.addRow(shown)
        changed = {QtWidgets.QCheckBox: "toggled", QtWidgets.QComboBox: "currentIndexChanged"}
        signal = next((getattr(widget, s) for t, s in changed.items() if isinstance(widget, t)), None) \
            or widget.valueChanged
        signal.connect(lambda *_: self._setting_changed(then))
        return widget

    def _setting_changed(self, then) -> None:
        (then or self.refresh)()
        self.saved()

    def saved(self) -> None:
        """Something the layout remembers changed."""
        self.page.canvas.changed()

    follow = False                    # its figures on the Figure Canvas are drawn again from it (Keep … up to date)

    def _follow_toggled(self, on: bool) -> None:
        self.follow = bool(on)
        self.saved()

    def state(self) -> dict:
        """What's set on this copy, as plain values."""
        fields = {}
        for key, w in self._fields.items():
            if isinstance(w, QtWidgets.QCheckBox):
                fields[key] = w.isChecked()
            elif isinstance(w, QtWidgets.QComboBox):
                fields[key] = w.currentData() if w.currentData() is not None else w.currentText()
            else:
                fields[key] = w.value()
        return {"name": self.name, "pin": self.pin, "linked": self.linked, "auto_hide": self.auto_hide,
                "follow": self.follow,
                "fields": {**self._wanted, **fields}, "look": self.look,
                "units": None if self.own_units is None else sorted(self.own_units)}

    def restore(self, state: dict) -> None:
        self.name = state.get("name", self.name)
        self.pin = state.get("pin")
        self.linked = True                     # no longer a choice (saved "linked" ignored)
        self.auto_hide = state.get("auto_hide", False)
        self.follow = False                    # no longer a choice (saved "follow" ignored)
        self.follow_box.blockSignals(True)
        self.follow_box.setChecked(self.follow)
        self.follow_box.blockSignals(False)
        look = state.get("look", {})
        self.look = CS.restore(look)
        if str(self.look.get("title") or "").strip():   # a title set before name and title were one wins
            self.name = str(self.look["title"]).strip()
        self.show_title()
        self.own_units = None                  # always the Spikes panel's units (saved "units" ignored)
        for b in (self.units_same, self.units_own):
            b.blockSignals(True)
        (self.units_same if self.own_units is None else self.units_own).setChecked(True)
        for b in (self.units_same, self.units_own):
            b.blockSignals(False)
        self._fill_units()
        for w, on in ((self.pin_box, self.pin is not None), (self.link_box, self.linked)):
            w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(False)
        self._wanted = dict(state.get("fields", {}))
        self._apply_wanted()
        self._show_pin()
        self.texts_changed()

    def _apply_wanted(self) -> None:
        for key, value in list(self._wanted.items()):
            w = self._fields.get(key)
            if w is None:
                continue
            w.blockSignals(True)
            if isinstance(w, QtWidgets.QCheckBox):
                w.setChecked(bool(value))
                self._wanted.pop(key)
            elif isinstance(w, QtWidgets.QComboBox):
                i = w.findData(value)
                i = i if i >= 0 else w.findText(str(value))
                if i >= 0:
                    w.setCurrentIndex(i)
                    self._wanted.pop(key)
            else:
                w.setValue(value)
                self._wanted.pop(key)
            w.blockSignals(False)

    def fill(self, combo: QtWidgets.QComboBox, names: list[str], first: tuple[str, object] | None = None,
             default: str | None = None) -> None:
        """List these channels (after `first`), keeping the choice, else `default`."""
        keep = combo.currentData() if combo.currentData() is not None else combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        if first:
            combo.addItem(*first)
        for n in names:
            combo.addItem(n, n)
        i = combo.findData(keep) if combo.count() else -1
        if i < 0 and default is not None:
            i = combo.findData(default)
        combo.setCurrentIndex(max(0, i))
        combo.blockSignals(False)
        self._apply_wanted()

    def channels_changed(self) -> None:
        """The session's channels changed: list them in this chart's settings."""

    def stimulus_changed(self) -> None:
        """Another channel is the stimulus."""

    def _link_toggled(self, on: bool) -> None:
        self.linked = on
        self.page.canvas.link_changed(self)

    def rename(self, name: str) -> None:
        name = name.strip()
        if name and name != self.name:
            self.name = name
            self.show_title()
            self.apply_look()
            if self.page.canvas.active is self:
                self.page.side.update_for_picked()
            self.saved()

    def show_title(self) -> None:
        self.look["title"] = self.name               # one thing: its name is the title drawn above it
        self.heading.setText(f"<b>{self.name}</b>")
        if self.dock is not None:
            self.dock.setWindowTitle(self.name)
            self.dock.show_title(self.name, self.tag(), self.pin is not None)

    def tag(self) -> str:
        """What this copy has of its own, for its title bar."""
        parts = []
        if self.own_units is not None:
            parts.append(", ".join(f"Unit {u + 1}" for u in sorted(self.own_units)) or "no units")
        if self.pin is not None:
            parts.append(", ".join(self.pin["pages"]) or (f"{len(self.pin['stems'])} trial(s)" if self.pin["stems"]
                                                          else "no groups"))
        return " · ".join(parts)

    # -- what it shows -------------------------------------------------------------------------
    @property
    def finder(self):
        return self.page.raw

    @property
    def data(self):
        return self.page.blocks

    def blocks(self) -> list[int]:
        """The blocks it shows: those it's pinned to (ticked or not: a pin stays put whatever
        is ticked), or those chosen; in the Trials browser's order, so any chart that stacks
        trials stacks them as the browser lists them."""
        if self.pin is None:
            chosen = self.finder.chosen_or_none()
        else:
            where = {p.stem: i for i, p in enumerate(self.page._paths)}
            chosen = self.finder.usable([where[s] for s in self.pin["stems"] if s in where], True)
        order = getattr(self.page, "in_browser_order", None)
        return order(chosen) if order is not None else chosen

    def plan(self, chosen: list[int]):
        """Which of these to average and which to show as trials (see AnalysisPage.plan)."""
        if self.pin is None:
            return self.page.plan(chosen)
        where = {p.stem: i for i, p in enumerate(self.page._paths)}
        return self.page.plan(chosen, [where[s] for s in self.pin["picked"] if s in where], self.pin["pages"])

    def set_pinned(self, on: bool) -> None:
        """Hold on to the blocks selected now, or follow the selection again."""
        if on:
            stems = [self.page._paths[i].stem for i in self.finder.chosen_or_none()]
            self.pin = {"stems": stems, "pages": list(self.page.picked_pages),
                        "picked": [self.page._paths[i].stem for i in self.page.picked]}
        else:
            self.pin = None
        self.pin_box.blockSignals(True)
        self.pin_box.setChecked(on)
        self.pin_box.blockSignals(False)
        self._show_pin()
        self.show_title()
        self.saved()
        self.page.raw.pins_changed()
        self.refresh()

    def set_own_groups(self, names: list[str] | None) -> None:
        """Show just these groups, whatever the page shows (they're its own), or follow the
        page again (None)."""
        if names is None:
            self.pin = None
        else:
            page = self.page
            stems = [page._paths[i].stem for n, blocks in page.shown if n in names for i in blocks]
            self.pin = {"stems": stems, "pages": list(names), "picked": stems, "own": True}
        self.pin_box.blockSignals(True)
        self.pin_box.setChecked(self.pin is not None)
        self.pin_box.blockSignals(False)
        self._show_pin()
        self.show_title()
        self.saved()
        self.page.raw.pins_changed()
        self.refresh()

    def _show_pin(self) -> None:
        self.pin_note.setVisible(self.pin is not None)
        if self.pin is not None:
            self.pin_note.setText(f"{len(self.pin['stems'])} trial(s). Stays put when the selection changes")

    def units(self) -> set[int]:
        """The units it shows (0-based)."""
        if self.own_units is None:
            return self.finder.shown_units()
        ev = self.page.events
        return self.own_units & set(range(ev.n_units if ev is not None else 0))

    def events(self) -> A.Events | None:
        """The spikes found, in the blocks it shows."""
        ev = self.page.events
        if ev is None:
            return None
        return replace_events(ev, np.isin(ev.block, self.blocks()))

    def _units_mode_changed(self) -> None:
        on = self.units_own.isChecked()
        if on == (self.own_units is not None):
            return
        self.own_units = (set(self.finder.shown_units()) if on else None)
        self._fill_units()
        self.show_title()
        self.saved()
        self.units_changed()

    def _fill_units(self) -> None:
        """A tick for each unit: grayed out, showing the Spikes panel's, unless it chooses its own."""
        while self._ticks.count():
            self._ticks.takeAt(0).widget().deleteLater()
        ev = self.page.events
        if ev is None:
            note = QtWidgets.QLabel("No spikes found yet")
            note.setEnabled(False)
            self._ticks.addWidget(note)
            return
        own = self.own_units is not None
        shown = self.own_units if own else self.finder.shown_units()
        for u in range(ev.n_units):
            box = QtWidgets.QCheckBox(f"Unit {u + 1}")
            box.setToolTip("Show this unit on this chart")
            box.setIcon(style.dot_icon(self.finder.color_of(u)))
            box.setChecked(u in shown)
            box.setEnabled(own)
            box.toggled.connect(lambda on, u=u: self.show_unit(u, on))
            self._ticks.addWidget(box)

    def show_unit(self, u: int, on: bool) -> None:
        self.own_units = (self.own_units or set()) | {u} if on else (self.own_units or set()) - {u}
        self.show_title()
        self.saved()
        self.units_changed()

    # -- drawing ---------------------------------------------------------------------------------
    def plots(self) -> list:
        """Its plot widgets. The first is the one it zooms with the others by."""
        return []

    def draw(self) -> None:
        raise NotImplementedError

    # -- its view, for Single Plot and the Look panel (a chart drawn in a web page has its own) ---
    def _main_vb(self):
        plots = self.plots()
        if not plots:
            return None
        p = plots[min(self.main_plot(), len(plots) - 1)]
        return (p.getPlotItem() if hasattr(p, "getPlotItem") else p).vb

    def view_range(self) -> tuple | None:
        """(x0, x1, y0, y1) of its main plot as shown now, or None."""
        vb = self._main_vb()
        if vb is None:
            return None
        (x0, x1), (y0, y1) = vb.viewRange()
        return x0, x1, y0, y1

    def set_view_range(self, x0: float, x1: float, y0: float, y1: float) -> None:
        vb = self._main_vb()
        if vb is not None:
            vb.setRange(xRange=(x0, x1), yRange=(y0, y1), padding=0)

    def auto_range(self, axis: str | None = None) -> None:
        """Follow the data again (that axis only, if given)."""
        for pw in self.plots()[:1]:
            pw.getPlotItem().enableAutoRange(axis=axis)

    def empty(self) -> bool:
        """Nothing to show, so its dock gives up its room."""
        return False

    def refresh(self) -> None:
        """What it shows has changed: draw it now if it can be seen, else when it next can."""
        self.stale = True
        self.collapse()
        if self.isVisible():
            self.redraw()

    def recolor(self) -> None:
        """The trial colors changed (the Opacity): charts that can, recolor what's drawn in place."""
        self.refresh()

    def redraw(self) -> None:
        self.stale = False
        self.draw()
        self.show_bars()
        for pw in self.plots():
            add_buttons(pw)
            self._texts.watch(pw)
        self.apply_look()

    # -- its look --------------------------------------------------------------------------------
    def set_look(self, key: str, value) -> None:
        """Change one setting of its look (chartstyle.LOOK): thickness, grid, an axis range,
        fonts, ticks, labels… The chart and its figure both read it from here."""
        before = self.look.get(key)
        self.look[key] = list(value) if isinstance(value, (list, tuple)) else value
        if key == "grid" and value or key in ("title", "xlabel", "ylabel") and before and not value \
                or key in ("x", "y") and not any(v is not None for v in self.look[key]):
            self.refresh()                    # its own grid, labels or view, drawn again
        self.apply_look()
        self.saved()

    def main_plot(self) -> int:
        """Which of its plots its look's title, y label and ranges go on, and its figure shows:
        the channel with the spikes, else the first."""
        keys = list(getattr(self, "_plot_keys", []) or [])
        spiked = (getattr(self, "_spike_channel", ""), 0)
        return keys.index(spiked) if spiked in keys and keys.index(spiked) < len(self.plots()) else 0

    def px_per_pt(self) -> float:
        """Screen px per pt of its figure (Single Plot previews the print at this scale)."""
        plots = self.plots()
        w = plots[self.main_plot()] if plots else None
        return CS.px_per_pt(self.look, w.width()) if w is not None and hasattr(w, "width") else CS.PT_PX

    def apply_look(self) -> None:
        """Its look on what's drawn now: line thickness, grid, ranges, and (once set) fonts, ticks,
        labels, title, the box, log axes, lines at zero, marker size."""
        plots = self.plots()
        L = self.look
        k = float(L["thick"])
        pis = [pw.getPlotItem() if hasattr(pw, "getPlotItem") else pw for pw in plots]
        m = self.main_plot() if pis else 0
        main_w = plots[m] if plots else None
        scale = CS.screen_scale(L, main_w.width(), main_w.logicalDpiX()) \
            if main_w is not None and hasattr(main_w, "logicalDpiX") else 1.0
        preview = bool(getattr(self, "print_preview", False))     # in Single Plot: drawn as it prints
        lab_pt, tick_pt, title_pt = CS.fonts(L, scale, preview)
        if preview and main_w is not None and hasattr(main_w, "logicalDpiX"):
            k = k * CS.LINE_PT * scale * main_w.logicalDpiX() / 72.0     # a plain line: Lines pt on the figure
        fig = L.get("fig") or {}                  # the figure's own look (Single Plot), drawn here too
        fam, bold = fig.get("family") or CS.FAMILY, fig.get("bold") or "none"
        px_pt = scale * main_w.logicalDpiX() / 72.0 if preview and main_w is not None \
            and hasattr(main_w, "logicalDpiX") else CS.PT_PX      # screen px per pt of the figure
        P = CS.fig_px(L, px_pt)
        grid_px = max(1.0, LF.GRID_PT * px_pt)    # the grid's own width, as the figure's
        ink = QtGui.QColor(pis[m].getAxis("left").textPen().color()) if pis else QtGui.QColor("#333")
        tf = QtGui.QFont(main_w.font()) if main_w is not None and hasattr(main_w, "font") else QtGui.QFont()
        tf.setFamily(fam)                         # the figure's face, so text keeps its proportions
        if tick_pt:
            tf.setPointSizeF(tick_pt)
        mpx = CS.marker_px(L)
        for n, pi in enumerate(pis):
            if not L["grid"]:
                pi.showGrid(x=False, y=False)     # on: the chart draws its own grid
            lined = []                            # its lines, each with the width its chart drew it
            for item in pi.listDataItems():
                pen = item.opts.get("pen") if isinstance(item, pg.PlotDataItem) else None
                if pen is None or getattr(item, "_own_width", False):    # (Single Plot's fit: its own pt)
                    continue
                pen = pg.mkPen(pen)
                if pen.style() == pg.QtCore.Qt.PenStyle.NoPen:
                    continue
                base = getattr(item, "_base_width", None)
                if base is None or getattr(item, "_set_width", None) != pen.widthF():   # drawn again since
                    base = item._base_width = pen.widthF() or 1.0
                lined.append((item, pen, base))
            # Line width is what a plain line prints at (the most common width here, as on the Canvas:
            # figspec._base_px); lines the chart drew thicker keep their ratio to it
            plain = float(np.median([b_ for _, _, b_ in lined])) if lined else 1.0
            for item, pen, base in lined:
                item._pt_width = base / plain * float(L["thick"]) * CS.LINE_PT   # its width on the figure, in pt
                want = base / plain * k if preview else base * k
                if pen.widthF() == want and getattr(item, "_set_width", None) == pen.widthF():
                    continue                      # as it is: no restyle (a repaint of every trace)
                pen.setWidthF(want)
                item._set_width = pen.widthF()
                item.setPen(pen)
            for side in ("left", "bottom"):
                ax = pi.getAxis(side)
                want = {"tickLength": CS.tick_px(L), "tickTextOffset": CS.tick_pad_px(L), "tickFont": tf}
                if any(ax.style.get(a) != b for a, b in want.items()):      # only what changed (no relayout)
                    ax.setStyle(**want)
                text, units = ax.labelText, ax.labelUnits
                if side == "left" and n == m and L.get("ylabel"):
                    text, units = CS.html_sub(L["ylabel"]), ""
                if side == "bottom" and n == len(pis) - 1 and L.get("xlabel"):
                    text, units = CS.html_sub(L["xlabel"]), ""
                if (text or units) and (lab_pt or text != ax.labelText or units != ax.labelUnits):
                    ax.setLabel(text, units, **({"font-size": f"{lab_pt}pt"} if lab_pt else {}))
                _family(ax.label, fam)
                LF.label_bold(ax, bold == "labels")
                LF.axis_pen(ax, P["axw"], fig.get("box") == "none", grid_px)   # Frame None: no lines, the values stay
                LF.axis_numbers(ax, P["nticks"], P["xrot"] if side == "bottom" else 0.0)
            for side in ("top", "right"):
                if L.get("despine", True):
                    pi.hideAxis(side)
                else:
                    pi.showAxis(side)
                    pi.getAxis(side).setStyle(showValues=False)
                    LF.axis_pen(pi.getAxis(side), P["axw"], False)
            if bool(L.get("xlog")) != pi.ctrl.logXCheck.isChecked() or bool(L.get("ylog")) != pi.ctrl.logYCheck.isChecked():
                pi.setLogMode(x=bool(L.get("xlog")), y=bool(L.get("ylog")))
            zero = getattr(pi, "_look_zero", None)
            if zero is not None and (not L.get("zero") or zero[0] not in pi.items):
                for ln in zero:
                    if ln in pi.items:
                        pi.removeItem(ln)
                pi._look_zero = zero = None
            if L.get("zero") and zero is None:
                pi._look_zero = [pg.InfiniteLine(0, angle=a, pen=pg.mkPen("#888", width=1)) for a in (0, 90)]
                for ln in pi._look_zero:
                    pi.addItem(ln, ignoreBounds=True)
            _smooth_lines(pi, L)
            if mpx:
                for it in pi.items:
                    if isinstance(it, pg.ScatterPlotItem) and len(it.data):
                        it.setSize(mpx)
            LF.paint_points(pi, P["fill"], P["edge"], P["edge_w"], ink)
            bg = main_w.backgroundBrush().color() if hasattr(main_w, "backgroundBrush") else QtGui.QColor("white")
            LF.legend_frame(pi, bool(fig.get("legend_frame")), ink, bg)
        if pis and L.get("title"):
            pis[m].setTitle(CS.html_sub(L["title"]), **({"size": f"{title_pt}pt"} if title_pt else {}))
        if pis and (fig.get("colorbar") or "off") != "off" or getattr(pis[m] if pis else None, "_color_key", None):
            from .figspec import _chart_key
            kf = QtGui.QFont(tf)
            if lab_pt:
                kf.setPointSizeF(lab_pt * 0.85)
            LF.color_bar(pis[m], fig, _chart_key(self) if (fig.get("colorbar") or "off") != "off" else [],
                         kf, ink, P["axw"])
        if lab_pt:                                # every other text on it follows the size too
            lf = QtGui.QFont()
            lf.setPointSizeF(lab_pt * 0.85)
            dpi = main_w.logicalDpiY() if main_w is not None and hasattr(main_w, "logicalDpiY") else 72
            for pi in pis:
                t = pi.titleLabel.text if getattr(pi, "titleLabel", None) is not None else ""
                if t and not (pi is pis[m] and L.get("title")):
                    pi.titleLabel.setText(t, size=f"{title_pt}pt")
                if t or (pi is pis[m] and L.get("title")):    # its row grows with it, clear of the plot
                    row = int(title_pt * dpi / 72 * 1.5) + 4
                    pi.titleLabel.setMaximumHeight(row)
                    pi.layout.setRowFixedHeight(0, row)
                bar = getattr(pi, "_scale_bar", None)
                if bar is not None:
                    bar.font_px = lab_pt * 0.85 * dpi / 72
                    bar.refresh()
                for it in pi.items:
                    texts = [it] if isinstance(it, pg.TextItem) else \
                        [c for c in it.childItems() if isinstance(c, pg.TextItem)] if isinstance(it, pg.InfiniteLine) else []
                    for t_ in texts:
                        t_.setFont(lf)
        leg_pt = float(fig.get("font_legend") or 0) * scale or (lab_pt * 0.85 if lab_pt else 0)
        for pi in pis:                            # every text in the figure's face (Arial unless you pick one)
            if getattr(pi, "titleLabel", None) is not None:
                tb = bold in ("title", "labels")  # Bold: Title, or All
                if pi.titleLabel.text and pi.titleLabel.opts.get("bold", False) != tb:
                    pi.titleLabel.setText(pi.titleLabel.text, bold=tb)
                _family(pi.titleLabel.item, fam)
            for it in pi.items:
                for t_ in [it] if isinstance(it, pg.TextItem) else \
                        [c for c in it.childItems() if isinstance(c, pg.TextItem)] if isinstance(it, pg.InfiniteLine) else []:
                    _family(t_.textItem, fam)
            leg = getattr(pi, "legend", None)
            for _, lab in (getattr(leg, "items", []) if leg is not None else []):
                if leg_pt and lab.opts.get("size") != f"{leg_pt}pt":    # Legend text size, else the labels'
                    lab.setText(lab.text, size=f"{leg_pt}pt")
                _family(lab.item, fam)
        if plots:
            self._apply_ranges(pis[m].vb)
        apply_texts(self)
        for hook in list(self.look_hooks):
            hook()

    def texts_changed(self) -> None:
        self.texts_btn.setVisible(bool(self.look.get("texts")))

    def _restore_texts(self) -> None:
        self.look["texts"] = {}
        self.texts_changed()
        self.saved()
        self.refresh()

    def _apply_ranges(self, vb) -> None:
        for k, axis in enumerate(("x", "y")):
            lo, hi = self.look[axis]
            if lo is None and hi is None:
                continue
            data = vb.childrenBounds()[k]
            now = vb.viewRange()[k]
            a = lo if lo is not None else (data[0] if data is not None else now[0])
            b = hi if hi is not None else (data[1] if data is not None else now[1])
            if b > a:
                if hasattr(vb, "_refresh_limits"):       # a range you typed may go past the data
                    if axis == "y":
                        vb.y_free = True
                    else:
                        d = data or (a, b)
                        vb.bounds[0] = (min(a, d[0]), max(b, d[1]))
                    vb._refresh_limits()
                (vb.setXRange if axis == "x" else vb.setYRange)(a, b, padding=0)

    def measure_channel(self, k: int) -> str:
        """The channel a window dragged across plot k measures: the one the spikes are found on."""
        return self.page.raw.channel.currentText()

    def collapse(self, always: bool = False) -> None:
        """Give up its dock's room while it has nothing to show, unless you opened it: a chart
        you asked for stays, and says why it's empty."""
        empty = self.auto_hide and self.empty()
        if self.dock is not None and (always or empty != self.collapsed):
            self.collapsed = empty
            self.dock.setVisible(not empty)

    def showEvent(self, ev):
        super().showEvent(ev)
        if self.stale:
            self.redraw()

    def events_changed(self) -> None:
        """Other spikes were found."""
        self._fill_units()
        self.refresh()

    def units_changed(self) -> None:
        """Other units are ticked, or their colors changed."""
        if self.own_units is None:
            self._fill_units()
        self.refresh()

    def current_changed(self) -> None:
        """Another block is highlighted."""

    def threshold_changed(self) -> None:
        """The threshold moved."""

    def rescale(self) -> None:
        """Fit its y axis to its data again."""
        for pw in self.plots():
            pw.getPlotItem().enableAutoRange(axis="y")
            pw.getPlotItem().vb.updateAutoRange()     # now: a chart off screen on the board isn't painted
        self.apply_look()                             # an axis range you set stays
    def listen_for_mark(self, on_drag) -> None:
        """Dragging across this chart marks one repeat, if it's a trace of the stimulus."""

    def scale_bars(self) -> list[tuple]:
        """(plot, y unit, x unit) for each of its plots that can swap its axes for a scale bar."""
        return []

    time_bars = False                 # its scale bars come with a choice of which plots get the time bar

    def show_bars(self) -> None:
        if getattr(self, "bar_time", None) is not None:
            self.bar_time.setEnabled(self.bars.isChecked())
        for pw, y_unit, x_unit in self.scale_bars():
            show_scale_bar(pw, self.bars.isChecked(), self._fg(), y_unit, x_unit)

    def time_range(self, end: float) -> None:
        """Its plot runs from 0 to `end` (s); a new end shows all of it."""
        for pw in self.plots():
            pw.getPlotItem().vb.bounds[0] = (0.0, end) if end else None
        if end and end != getattr(self, "_end", None):
            self.plots()[0].getPlotItem().setXRange(0, end, padding=0)
        self._end = end

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        th = theme.THEMES[theme.DARK if mode == style.DARK else theme.LIGHT]
        for pw in self.plots():
            style_plot(pw, th)
        self.show_bars()

    def wrapped_options(self) -> QtWidgets.QWidget:
        """Its settings, for the settings window."""
        self.show_title()
        self._show_pin()
        shrink_combos(self.options)
        return self.options

    def faded(self, color, alpha: int) -> QtGui.QColor:
        """`color` this much see-through (0 to 255), on top of its own opacity."""
        c = QtGui.QColor(color)
        c.setAlpha(round(alpha * c.alphaF()))
        return c


def replace_events(ev: A.Events, keep: np.ndarray) -> A.Events:
    """The same search, with only these spikes."""
    if keep.all():
        return ev
    return replace(ev, block=ev.block[keep], t=ev.t[keep], unit=ev.unit[keep], amplitude=ev.amplitude[keep],
                   waves=ev.waves[keep])


def dot_size(settings, key: str, default: int, top: int, tip: str) -> QtWidgets.QSpinBox:
    """A dot size, starting from the last one used."""
    box = QtWidgets.QSpinBox(minimum=1, maximum=top)
    box.setValue(settings.value(key, default, type=int))
    box.setToolTip(tip)
    box.valueChanged.connect(lambda v: settings.setValue(key, v))
    return box

