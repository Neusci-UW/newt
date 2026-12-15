"""The charts Analysis has made: a list that is never on screen itself.

A chart is made here (add) and kept while the session is open. Single Plot (singleplot.py)
shows one at a time: it borrows the chart's widget and gives it back (hold). The DataPad
makes its Scatter, Groups and Histogram charts here too. The list saves and restores the
charts with their settings (app_state for a .newt file, undo_state for Undo), keeps charts
against the same axis zooming together, and passes on what changed: channels, units, the
stimulus, the theme.

This was an endless whiteboard once (canvas.py, `ChartCanvas`), with layouts, tools and a
figure export of its own. A .newt file still keeps the charts under "canvas", in the shape the
whiteboard wrote, so older files open.
"""
from __future__ import annotations

from pyqtgraph.Qt import QtWidgets

from . import style
from .plotzoom import AxisGroup
from .responsecharts import (FitChart, LoopChart, PhaseChart, PsthChart, ResponseChart, ResponseCycleChart,
                             SpikeCycleChart, StaChart, StimulusCycleChart)
from .padcharts import GroupsChart, HistogramChart, ScatterChart
from .spikecharts import IntervalsChart, PcaChart, RasterChart, RateChart, SizesChart, StimulusChart, WaveformsChart
from .waveformview import PhasePlotChart, SlopeChart, VoltsChart

CHARTS = (StimulusChart, RasterChart, RateChart, PcaChart, WaveformsChart, SizesChart, IntervalsChart,
          ScatterChart, GroupsChart, HistogramChart, ResponseChart, PsthChart, StaChart, StimulusCycleChart, ResponseCycleChart, SpikeCycleChart, PhaseChart,
          LoopChart, FitChart, PhasePlotChart, VoltsChart, SlopeChart)
KINDS = {c.kind: c for c in CHARTS}
KINDS["Bars"] = GroupsChart        # a session saved with the old Bars chart: Groups, shown as bars
# Single Plot's Quick charts menu offers only the basics: the recording itself and the DataPad's own charts
# (TOP, in the menu itself), then the two views a spike sort is checked with (GROUPS: a submenu
# each; a dict in one is a submenu of its own). The analyses (Raster, Rate, Intervals, the
# cycle and phase charts…) are no longer handed out: a student builds them in the DataPad, as a
# recipe. Their charts stay in KINDS, so a session saved with one opens as it was.
TOP = ("Response", "Stimulus", "Scatter", "Groups", "Histogram")
GROUPS = {"Check the spike sorting": ("Waveforms", "PCA map")}
BOARD = "Board"                    # the one layout a .newt file names (see app_state)
SIZE = {"Response": (560, 320)}     # (w, h) a chart is while nobody shows it; else 400 × 280


class ChartList(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__(page)
        self.hide()                               # never shown: it only holds the charts
        self.page = page
        self._charts: list = []
        self._axes: dict[str, AxisGroup] = {}     # charts against the same axis zoom together
        self.active = None                        # the chart picked: the one Single Plot shows
        self._made = 0
        self._mode = style.LIGHT
        self.options = QtWidgets.QStackedWidget(self)   # each chart's settings: Single Plot takes its cards from them
        self.options.hide()
        self.nothing = QtWidgets.QWidget()
        self.options.addWidget(self.nothing)
        # the whiteboard kept its charts here between changes: nothing reads it any more
        page.main.settings.remove(f"analysis/layout/{BOARD}")

    # -- the charts ----------------------------------------------------------------------------
    def charts(self) -> list:
        """Every chart made, oldest first."""
        return list(self._charts)

    def first(self, kind: str):
        return next((c for c in self._charts if c.kind == kind), None)

    def add(self, kind: str):
        """Make a chart of this kind, under a name no other chart has, and pick it."""
        name = self._free_name(kind)
        chart = self._make_chart(kind)
        chart.name = name
        self.hold(chart)
        chart.show_title()
        self.relink()
        self.select(chart)
        self.page.layout_changed()
        return chart

    def _make_chart(self, kind: str, cid: str | None = None):
        self._made += 1
        chart = KINDS[kind](self.page, cid or f"{kind} {self._made}")
        self._charts.append(chart)
        self.options.addWidget(chart.wrapped_options())
        chart.options_panel = self.options.widget(self.options.count() - 1)
        chart.channels_changed()
        chart.apply_theme(self._mode)
        chart.resize(*SIZE.get(kind, (400, 280)))
        return chart

    def hold(self, chart) -> None:
        """Keep a chart nobody is showing: a new one, or the one Single Plot gives back."""
        if chart not in self._charts:             # closed while it was shown
            return
        chart.setParent(self)
        chart.listed = True
        chart.show()                              # not hidden: it would draw if this list were ever on screen

    def _free_name(self, kind: str) -> str:
        names = {c.name for c in self._charts}
        return next(n for n in (kind if k == 1 else f"{kind} {k}" for k in range(1, 10000)) if n not in names)

    def close_chart(self, chart) -> None:
        single = getattr(self.page, "single_plot", None)
        if single is not None and single.focus_chart is chart:
            single.leave_focus(switch=False)      # back here first
        self._charts.remove(chart)
        self._forget(chart)
        self.relink()
        self.page.spikes.pins_changed()
        self.page.layout_changed()
        self.select(self.active)

    def clear_all(self) -> None:
        for c in self.charts():
            self.close_chart(c)

    def _forget(self, chart) -> None:
        """A chart no longer in the list: its settings and its widget go."""
        if self.page.repeats.parent() is chart.options:
            self.page.repeats.setParent(self.page)    # it's every phase chart's: it outlives this one
            self.page.repeats.hide()
        self.options.removeWidget(chart.options_panel)
        chart.options_panel.deleteLater()
        if self.active is chart:
            self.active = None
        chart.hide()
        chart.setParent(None)
        chart.deleteLater()

    def select(self, chart) -> None:
        """This chart is the one picked (Single Plot shows it), or none is."""
        self.active = chart = chart if chart in self._charts else None
        self.options.setCurrentWidget(chart.options_panel if chart is not None else self.nothing)
        if chart is not None and chart.help == "cycles":
            chart._side.insertWidget(2, self.page.repeats)
            self.page.repeats.show()
        for c in self._charts:                    # entries picked in a chart no longer picked: let go
            if c is not chart and getattr(c, "entry_picks", None):
                c.set_entry_picks([])

    # -- saving and bringing back --------------------------------------------------------------
    def _states(self) -> list[dict]:
        return [{"id": c.id, "kind": c.kind, **c.state()} for c in self._charts]

    def app_state(self) -> dict:
        """The charts, for a .newt file. In the shape the whiteboard wrote (its layouts, of which
        there is now one), so the file still opens in an older NEWT."""
        return {"layout": BOARD, "layouts": {BOARD: {"charts": self._states()}}, "own": [], "lock": False}

    def restore_app_state(self, s: dict) -> None:
        """A .newt file's charts, in place of the ones here. From a file the whiteboard saved:
        the charts of the layout it was showing (its other layouts are not opened)."""
        layouts = s.get("layouts") or {}
        state = layouts.get(s.get("layout")) or layouts.get(BOARD) or {}
        single = getattr(self.page, "single_plot", None)
        if single is not None and single.focus_chart is not None:
            single.leave_focus(switch=False)
        for c in self.charts():
            self._charts.remove(c)
            self._forget(c)
        self._axes = {}
        self._restore(state.get("charts", []))
        self.relink()
        self.select(None)
        self.page.layout_changed()

    def _restore(self, states: list[dict]) -> None:
        names = {s.get("name") for s in states}
        for s in states:
            if s["kind"] in ("Blocks", "Trials", "Traces"):
                s = self._as_response(s, names)
            if s["kind"] not in KINDS:
                continue
            chart = self._make_chart(s["kind"], s["id"])
            chart.restore(s)
            chart.channels_changed()
            self.hold(chart)
            chart.show_title()

    def _as_response(self, s: dict, names: set) -> dict:
        """Response, from what it was called before (Traces), and from the Trials chart (once
        Trials) it took over: its channel ticked, with the threshold and the spikes' dots."""
        old = s["kind"]
        name = s.get("name")
        if name in ("Traces", "Trials", "Blocks"):
            name = next(n for n in ("Response" if k == 1 else f"Response {k}" for k in range(1, 10000))
                        if n not in names)
            names.add(name)
        s = {**s, "kind": ResponseChart.kind, "name": name}
        if old == "Traces":
            return s
        fields = dict(s.get("fields", {}))
        channel = fields.pop("channel", "") or self.page.spikes.channel.currentText()
        size = fields.pop("dots", None)
        fields.update({"threshold": True, "dots": True, **({"dot_size": size} if size is not None else {})})
        return {**s, "fields": fields, "ticked": [[channel, 0]] if channel else [], "spikes_set": True}

    def undo_state(self) -> dict:
        """The charts with their settings, for Undo."""
        return {"charts": self._states()}

    def undo_put(self, s: dict) -> None:
        """The charts as `s` (an undo_state) has them: those since opened closed, those since
        closed opened again, the rest set back."""
        if not s:
            return
        single = self.page.single_plot
        want = {d["id"] for d in s["charts"]}
        for c in [c for c in self._charts if c.id not in want]:
            self.close_chart(c)
        have = {c.id: c for c in self._charts}
        added = []
        for d in s["charts"]:
            if d["kind"] not in KINDS:
                continue
            c = have.get(d["id"])
            if c is None:
                c = self._make_chart(d["kind"], d["id"])
                c.restore(d)
                c.channels_changed()
                self.hold(c)
                added.append(c)
            elif c.state() != {k: v for k, v in d.items() if k not in ("id", "kind")}:
                c.restore(d)
                c.refresh()
            c.show_title()
        self.relink()
        self.page.spikes.pins_changed()
        self.page.layout_changed()
        self.select(self.active)
        if single.focus_chart is not None:
            single.show_spec(single._live_spec(single.focus_chart), live=True)
        elif added:
            single.focus(added[0])

    # -- splitting entries off a chart (its right-click menu, padcharts.py) --------------------
    def entry_picked(self, chart, eid: str, add: bool) -> None:
        """A legend entry clicked: it alone is picked, or (add) it's picked too or let go.
        Entries are picked in one chart at a time."""
        for c in self._charts:
            if c is not chart and getattr(c, "entry_picks", None):
                c.set_entry_picks([])
        now = list(chart.entry_picks)
        if add:
            now = [i for i in now if i != eid] if eid in now else now + [eid]
        else:
            now = [] if now == [eid] else [eid]
        chart.set_entry_picks(now)

    def split_picked(self) -> None:
        """The legend entries picked in a chart move to a chart of their own."""
        chart = next((c for c in self._charts if getattr(c, "entry_picks", None)), None)
        if chart is None or chart.split_why(chart.entry_picks):
            return
        self._split_into(chart, *chart.split_states(chart.entry_picks))

    def split_axes(self, chart) -> None:
        """A chart with two Y axes becomes two: the left axis's columns stay, the right's move to a new chart."""
        if chart.split_axes_why():
            return
        if chart.entry_picks:
            chart.set_entry_picks([])
        self._split_into(chart, *chart.split_axes_states())

    def _split_into(self, chart, mine: dict, theirs: dict) -> None:
        chart.restore({**mine, "name": chart.name})
        chart.channels_changed()
        chart.refresh()
        new = self.add(chart.kind)
        new.restore({**theirs, "name": new.name})
        new.channels_changed()
        new.show_title()
        new.refresh()
        self.page.spikes.pins_changed()
        self.select(new)

    # -- zooming together ----------------------------------------------------------------------
    def relink(self) -> None:
        """Charts of a kind (against time, against phase) zoom together, unless unlinked. Again
        whenever a chart is made or closed, or its plots or its link change."""
        by_link: dict[str, list] = {}
        for c in self._charts:
            if c.link:
                by_link.setdefault(c.link, []).append(c)
        for link, charts in by_link.items():
            joined = [c for c in charts if c.linked and c.plots()]
            for c in charts:
                if c.plots():
                    root = joined[0].plots()[0] if joined and c in joined and c is not joined[0] else None
                    c.plots()[0].getPlotItem().setXLink(root)
            group = self._axes.setdefault(link, AxisGroup())
            group.set_plots([pw for c in joined for pw in c.plots()])

    # -- telling the charts --------------------------------------------------------------------
    def channels_changed(self) -> None:
        for c in self._charts:
            c.channels_changed()

    def refresh(self) -> None:
        for c in self._charts:
            c.refresh()

    def recolor(self) -> None:
        for c in self._charts:
            c.recolor()

    def refresh_cycles(self) -> None:
        for c in self._charts:
            if c.help == "cycles":
                c.refresh()

    def stimulus_changed(self) -> None:
        for c in self._charts:
            c.stimulus_changed()

    def events_changed(self) -> None:
        for c in self._charts:
            c.events_changed()

    def units_changed(self) -> None:
        for c in self._charts:
            c.units_changed()

    def current_changed(self) -> None:
        for c in self._charts:
            c.current_changed()

    def threshold_changed(self) -> None:
        for c in self._charts:
            c.threshold_changed()

    def rescale(self) -> None:
        for c in self._charts:
            c.rescale()

    def pinned_trials(self) -> list[int]:
        """The trials charts are pinned to."""
        return sorted({i for c in self._charts if c.pin is not None for i in c.trials()})

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        for c in self._charts:
            c.apply_theme(mode)
