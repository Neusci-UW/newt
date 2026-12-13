"""The Analysis tab: every trial of the session, the action potentials in them, and how
the channels respond, on a whiteboard of charts that you put there (see canvas.py, board.py).

Left of the board, a strip folds out what every chart shares (sidepanels.py): Trials, which
picks the trials to analyze, with a check box to leave any out of everything; Groups,
which groups every chart shows and their colors (and Spread, the SD or SEM shaded round
averages); Channels (the stimulus and analyzed channels, gains and the stimulus fit); and
Spikes (threshold or bimodal, sorted into units, see analysis.py, run again whenever its
settings change until you Clear, with the units found, whose ticks decide what the charts
show). The middle is the DataPad (padpage.py), with the whiteboard's charts folded into it
as quick charts; a chart's settings show in Single Plot's chart focus (singleplot.py).

The trials are the ones being reviewed, or those recorded so far in live mode.
"""
from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import analysis as A
from . import analysisfile, chartplan
from . import colors
from . import dsp
from . import groupsfile
from . import padmodel
from . import grouping
from . import stimmeasures as SM
from . import style
from .alikepanel import AlikePanel
from .trialsbrowser import TrialsBrowser
from .canvas import ChartCanvas
from .padpage import PadView
from .plotcanvas import PlotCanvasPage
from .singleplot import SinglePlotPage
from .sidepanels import GroupColors, MinStrip, Rail, SettingsPanel, drawer
from .stim import Stimulus
from .repeatfinder import RepeatFinder
from .spikefinder import SpikeFinder
from .viewkit import scroll_column
from .units import whole


class AnalysisPage(QtWidgets.QWidget):
    """The container: loads the blocks, owns the highlighted block, holds the canvas."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self._mode = style.LIGHT
        self._paths: list[Path] = []
        self.blocks: list[dict | None] = []
        self._dirty = True
        self._analysis_from = None                # the session whose saved analysis is loaded
        self._saved: str | None = None            # what was last saved or loaded (_digest)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)

        top = QtWidgets.QHBoxLayout()
        self.source = _flexible_label()
        self.block_bar = QtWidgets.QWidget()      # the highlighted trial
        bar = QtWidgets.QHBoxLayout(self.block_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(QtWidgets.QLabel("Trial"))
        self.btn_prev = QtWidgets.QToolButton(text="◀", autoRaise=True)
        self.btn_prev.setToolTip("Previous trial (←)")
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal, minimum=1, maximum=1)
        self.slider.setMinimumWidth(120)
        self.slider.setToolTip("Drag to flip through the trials; ← and → step one at a time")
        self.btn_next = QtWidgets.QToolButton(text="▶", autoRaise=True)
        self.btn_next.setToolTip("Next trial (→)")
        self.current = QtWidgets.QSpinBox(minimum=1, maximum=1)
        self.current.setToolTip("The highlighted trial")
        self.n_label = QtWidgets.QLabel()
        for w in (self.current, self.n_label):
            bar.addWidget(w)
        self.btn_prev.hide()                      # kept, unseen: ← and → still step through the trials
        self.btn_next.hide()
        self.slider.hide()                        # kept, unseen: the spin box and the arrows move through the trials
        lay.addLayout(top)

        # The Blocks panel: pick the blocks to analyze, and how.
        self.blocks_panel = TrialsBrowser(for_analysis=True)
        self.blocks_panel.selection.connect(self._blocks_picked)
        self.blocks_panel.step_requested.connect(self.step_list)
        self.blocks_panel.step_extend_requested.connect(lambda d: self.step_list(d, extend=True))
        self.blocks_panel.activated.connect(self._block_clicked)
        self.blocks_panel.organize_picked.connect(lambda k: self.main.set_organize(k, self._folder()))
        self.blocks_panel.delete_requested.connect(
            lambda idx: self.main.delete_trials([p for i, p in enumerate(self._paths) if i in idx]))
        self.blocks_panel.split_requested.connect(
            lambda idx: self.main.split_trials([p for i, p in enumerate(self._paths) if i in idx]))
        self.blocks_panel.split_rest_requested.connect(
            lambda idx: self.main.split_at_rest_dialog([p for i, p in enumerate(self._paths) if i in idx]))
        self.blocks_panel.stimuli_of = lambda i: (len(self.blocks[i].get("stimuli") or [])
                                                  if 0 <= i < len(self.blocks) and self.blocks[i] is not None else 0)
        self.blocks_panel.tick_highlighted.connect(self.tick_highlighted)
        self.blocks_panel.show_highlighted.connect(self._show_highlighted)
        self.blocks_panel.btn_select.clicked.connect(self.show_all)
        self.blocks_panel.btn_deselect.clicked.connect(self.hide_all)
        self.blocks_panel.hide_changed.connect(self.set_hidden)
        self.blocks_panel.group_moved.connect(self.move_group)
        self.blocks_panel.sort_picked.connect(self.sort_groups)
        self.blocks_panel.combine_requested.connect(self.combine_pages)
        self.blocks_panel.split_page_requested.connect(self.split_page)
        self._auto: list[tuple[str, list[int]]] = []   # the stimulus groups, before names and moves
        self._stim_label: dict[int, str] = {}          # block -> its stimulus group's label
        self._kinds: dict[str, str] = {}               # groups holding several stimuli: "alike" or "combined"
        self._map: dict | None = None                  # Group alike stimuli's map (stimmeasures.alike_map)
        self._family: dict[str, float] = {}            # a sent family's groups: their size (grouping.family_values)
        self._shape_cache: tuple = (None, None)        # (the stimuli compared, how alike in shape)
        self.blocks_panel.rename_requested.connect(self.main._rename_dialog)
        self.blocks_panel.move_requested.connect(
            lambda i, page: self.main.move_block(i, page) if page else self.main._new_page_dialog(i))
        self.blocks_panel.reset_requested.connect(self.main._reset_pages_dialog)
        self.picked: list[int] = []               # the blocks selected; none means all of them
        self.picked_pages: list[str] = []         # the pages ticked whole: their averages are shown
        self._highlighted: tuple[list[int], list[str]] = ([], [])   # in the Trials list: just where you're looking
        self._avg_shown: str | None = None      # a group whose Average is highlighted (the preview shows it)
        self.shown: list[tuple[str, list[int]]] = []   # the pages of the Blocks panel
        self._looks = groupsfile.load(None)            # the colors saved with the session
        self.stim_channel = self.blocks_panel.stim_ch
        self.stim_channel.setToolTip("The channel that recorded the stimulus, if one did; you can set it any "
                                     "time after recording. Its pulses give exact stimulus times, and trials "
                                     "with the same stimulus are grouped. With None, the notes the app made as "
                                     "it sent each stimulus are used. Remembered for this session")
        self.group_note = _flexible_label()
        self.blocks_panel.layout().addWidget(self.group_note)
        self.spread_box = QtWidgets.QComboBox()
        for label, key in (("None", ""), ("± SD", "sd"), ("± SEM", "sem")):
            self.spread_box.addItem(label, key)
        self.spread_box.setToolTip("Shade every average with its standard deviation or standard error "
                                   "across the trials (trials or stimuli) it's made of")
        self.spread_box.currentIndexChanged.connect(lambda *_: self.spread_changed())
        self.page_map = QtWidgets.QComboBox()
        self.page_map.addItems(colors.PAGE_STYLES)
        self.page_map.setToolTip("Colors every group at once. Palette: a different color each; One color: all "
                                 "the same (Color… picks it); Shades of one color: pale to deep, first group to "
                                 "last (Lightest… and Darkest… set the two ends); From one color to another: first group in one color (First…), last in "
                                 "another (Last…), the ones between in shades of both; a color map: across its "
                                 "colors. A color you give a group (right-click it) stays. Saved with the session")
        self.trial_map = QtWidgets.QComboBox()
        self.trial_map.addItems(colors.TRIAL_STYLES)
        self.trial_map.setToolTip("How a group's trials are drawn. Solid: all in the group's color; Shades: "
                                  "pale to deep shades of it, first to last; Opacity: "
                                  "faint to solid, first to last; a color map: across its colors, first to "
                                  "last. Saved with the session")
        self.page_map.currentTextChanged.connect(lambda v: self._set_look("page_map", v))
        # what a color stands for in every chart: the group (one stimulus of one series), or its series
        self.color_by = QtWidgets.QComboBox()
        self.color_by.addItem("Group", "")
        self.color_by.addItem("Series", "series")
        self.color_by.setToolTip("What each color stands for, in every chart. Group: each group its own color; "
                                 "Series: every group of a series in that series' color (pick it below). Saved with the session")
        self.color_by.currentIndexChanged.connect(lambda *_: self._set_look("color_by", self.color_by.currentData() or ""))
        # the colors the Groups setting is made from (colors.PICKS), under it: key: (button, what it's for)
        self.color_btns = QtWidgets.QWidget()
        cbl = QtWidgets.QGridLayout(self.color_btns)       # Color… across; a pair of ends side by side
        cbl.setContentsMargins(0, 0, 0, 0)
        self._pick_btns: dict[str, tuple[QtWidgets.QPushButton, str]] = {}
        for key, text, what, tip in (
                ("base_color", "Color…", "The groups' color",
                 "The color every group shares (One color), or whose shades they take (picking it "
                 "makes the lightest and darkest shade from it again)"),
                ("light_color", "Lightest…", "The lightest shade",
                 "The first group's shade; the groups after it blend toward Darkest"),
                ("dark_color", "Darkest…", "The darkest shade",
                 "The last group's shade; the groups before it blend back toward Lightest"),
                ("first_color", "First…", "The first group's color",
                 "The first group's color; the groups after it blend toward Last"),
                ("last_color", "Last…", "The last group's color",
                 "The last group's color; the groups before it blend back toward First")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self._pick_look_color(k))
            n = len(self._pick_btns)                        # Color…: row 0; then a row for each pair
            cbl.addWidget(b, *((0, 0, 1, 2) if not n else ((n + 1) // 2, (n + 1) % 2)))
            self._pick_btns[key] = (b, what)
        self.page_map.currentTextChanged.connect(lambda *_: self._show_color_btns())
        self._show_color_btns()
        self.trial_map.currentTextChanged.connect(lambda v: self._set_look("trial_map", v))
        self.groups: list[tuple[str, list[int]]] = []
        self.stim_channel.currentIndexChanged.connect(lambda *_: self._stim_channel_picked())

        self.gain_channel = QtWidgets.QComboBox()
        self.gain_channel.setToolTip("The channel to correct")
        self.gain = QtWidgets.QDoubleSpinBox(decimals=4, minimum=0.0001, maximum=1000000, value=1, prefix="÷ ")
        self.gain.setKeyboardTracking(False)
        self.gain.setMinimumWidth(56)                # the Blocks panel is narrow
        self.gain_channel.setMinimumWidth(50)
        self.gain.setToolTip("Divides this channel by the amplifier's gain in every analysis and analysis export, to give "
                             "the signal before the amplifier. The recorded trials never change. Saved with the session")
        self.gain_channel.currentIndexChanged.connect(lambda *_: self._show_gain())
        self.gain.valueChanged.connect(self._gain_edited)
        self.gain_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.gain_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(self.gain_channel, 1)
        row.addWidget(self.gain, 1)
        self.fit_box = QtWidgets.QComboBox()
        self.fit_box.addItems(A.FITS)
        self.fit_box.setToolTip("Removes sampling noise and coarse voltage steps from the stimulus channel. Piecewise "
                                "linear: pulses, steps, ramps, custom shapes. Smooth: other shapes, without shifting "
                                "timing. Sine: a sine. Repeat average, Harmonics: anything that repeats. The recorded "
                                "trials never change. Saved with the session")
        self.fit_box.currentTextChanged.connect(self._fit_picked)

        self.raw = SpikeFinder(self)
        self.repeats = RepeatFinder(self)
        self.canvas = ChartCanvas(self)
        self.btn_save = QtWidgets.QPushButton("Save")
        self.btn_save.setToolTip("Save everything in one .newt file: the recordings, the spikes found and units, "
                                 "the DataPad, figures, and how NEWT looks now, so it all comes back when it's opened")
        self.btn_save.clicked.connect(self.main.save)
        self.canvas.layouts.hide()                # the layout picker: kept, unseen
        # The DataPad in the middle. The whiteboard holds the charts, unseen: each opens in
        # Single Plot, and Figure Canvas is a tab of its own beside it.
        self.pad_view = PadView(self)
        held = QtWidgets.QWidget(self)
        hl = QtWidgets.QVBoxLayout(held)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.canvas.toolbar)
        hl.addWidget(self.canvas, 1)
        held.hide()
        self.single_plot = SinglePlotPage(self)
        self._baseline_boxes: list = []
        self.baseline_on, self.baseline_sel = False, None
        self.plot_canvas = PlotCanvasPage(self)
        self.pad_view.table_changed.connect(self.single_plot.data_changed)
        self.pad_view.table_changed.connect(self.plot_canvas.data_changed)
        self.canvas.focus_requested.connect(lambda c: self.single_plot.focus(c))
        top.addWidget(self.btn_save)
        top.addWidget(self.baseline_box())
        self.btn_gains = QtWidgets.QPushButton("Amplifier gain…")
        self.btn_gains.setToolTip("The gain of the amplifier on each channel: every analysis divides the channel by "
                                  "it, to give the voltage before the amplifier. The recordings never change")
        self.btn_gains.clicked.connect(self.gains_dialog)
        top.addWidget(self.btn_gains)
        self.block_bar.hide()                     # the Trials list picks the trial now: kept, unseen
        top.addWidget(self.block_bar)
        top.addWidget(self.source, 1)
        self.blocks_panel.add_setting("Analyze", self.raw.channel)
        self.blocks_panel.add_group_setting("Spread", self.spread_box)
        # how solid trials are drawn: Auto (by the Trials style) or a level you set
        op = QtWidgets.QWidget()
        opl = QtWidgets.QHBoxLayout(op)
        opl.setContentsMargins(0, 0, 0, 0)
        self.opacity_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal, minimum=0, maximum=100)
        self.opacity_slider.setToolTip("How solid each trial is drawn. All the way left: Auto (fainter the more "
                                       "trials there are, as the Trials style sets). Averages shown without their "
                                       "trials take it too. Saved with the session")
        self.opacity_label = QtWidgets.QLabel("Auto")
        self.opacity_label.setMinimumWidth(34)
        opl.addWidget(self.opacity_slider, 1)
        opl.addWidget(self.opacity_label)
        self._opacity_timer = QtCore.QTimer(self, singleShot=True, interval=150)    # redraw once you stop
        self._opacity_timer.timeout.connect(self._opacity_set)
        self.opacity_slider.valueChanged.connect(self._opacity_moved)
        self.blocks_panel.add_setting("Amplifier Gain", self.gain_row)
        self.blocks_panel.add_setting("Stim fit", self.fit_box)
        # the channels the DataPad's preview draws: picked here, with the other channels
        self.blocks_panel.settings.addRow(QtWidgets.QLabel("<b>DataPad preview</b>"))
        for label, box in (("Stimulus plot", self.pad_view.preview.stim_ch),
                           ("Response plot", self.pad_view.preview.resp_ch)):
            self.blocks_panel.add_setting(label, box)
            box.show()
        self.blocks_panel.color_requested.connect(self.pick_color)
        self.blocks_panel.color_cleared.connect(lambda name: self.set_page_color(name, None))
        # left: the tabs and the panel they show (or its strip, minimized); right: the DataPad
        self.group_colors = GroupColors(self)
        self.alike = AlikePanel()
        extras = self.blocks_panel.group_extras.layout()
        extras.insertWidget(extras.indexOf(self.blocks_panel.btn_reset), self.alike)
        self.alike.changed.connect(self.set_alike)
        self.alike.keep_requested.connect(self.keep_alike)
        self.alike.avg_each_picked.connect(lambda v: self._set_look("avg_each", v))
        # every way of coloring the groups: in Single Plot's Colors tab (one place)
        self.single_plot.add_colors_tab([("Color by", self.color_by), ("Groups", self.page_map), ("", self.color_btns),
                                         ("Trials", self.trial_map),
                                         ("Opacity", op)], self.group_colors)
        self.blocks_panel.btn_groups.clicked.connect(lambda: self.open_panel("groups"))
        self.rail = Rail()
        self.drawer = QtWidgets.QWidget()            # one panel shows at a time; the hidden ones take no room
        drawer_row = QtWidgets.QHBoxLayout(self.drawer)
        drawer_row.setContentsMargins(0, 0, 0, 0)
        self.blocks_panel.setMinimumWidth(260)        # as wide as the other panels: the names and buttons fit
        self.panels = {"trials": self.blocks_panel, "groups": drawer(self.blocks_panel.group_extras),
                       "channels": drawer(self.blocks_panel.extras), "spikes": drawer(self.raw)}
        for w in self.panels.values():
            drawer_row.addWidget(w)
            w.hide()
        self.rail.picked.connect(self.open_panel)
        self.side_box = QtWidgets.QWidget()          # the tabs, over the panel that is open
        sv = QtWidgets.QVBoxLayout(self.side_box)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        sv.addWidget(self.rail)
        sv.addWidget(self.drawer, 1)
        self.side_min = MinStrip()                   # shown instead while the panels are minimized
        self.side_min.clicked.connect(
            lambda: self.open_panel(self.main.settings.value("analysis/panel_last", "trials") or "trials"))
        self.side = SettingsPanel(self)
        self.side_scroll = scroll_column(self.side)
        self.side_scroll.setMinimumWidth(300)         # the settings fit without cutting off their right
        self.side_scroll.setMaximumWidth(340)
        self.body = QtWidgets.QHBoxLayout()
        self.body.setSpacing(0)
        # the panels are a column of their own, the full height of the page: the DataPad (preview
        # over table) is to their right, and its own left margin is the gap between them
        self.body.setContentsMargins(10, 6, 0, 6)
        self.body.addWidget(self.side_min)
        self.body.addWidget(self.side_box)
        self.blocks_panel.preview.wanted = False      # the DataPad's preview is right beside the list
        self.body.addWidget(self.pad_view, 1)
        self.side_scroll.hide()                       # shown in Single Plot's chart focus, where charts change
        lay.addLayout(self.body, 1)
        self.open_panel(self.main.settings.value("analysis/panel", "trials"))
        self._fit_side()

        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next.clicked.connect(lambda: self.step(1))
        self.slider.valueChanged.connect(self.current.setValue)
        self.current.valueChanged.connect(self._current_changed)
        self.canvas.start()

    def show_sub(self, pid: str) -> None:
        self.main.tabs.show_tab(pid)

    # -- the highlighted block -----------------------------------------------------------
    def index(self) -> int:
        return self.current.value() - 1

    def highlighted(self) -> list[int]:
        """The trials highlighted in the Trials list."""
        return list(self._highlighted[0])

    def step(self, d: int) -> None:
        self.current.setValue(self.current.value() + d)          # the spin box keeps it in range

    def step_list(self, d: int, extend: bool = False) -> None:
        """Up and Down: on to the entry before or after in the Trials list (each group's Average,
        then its trials), highlighting just it, opening its group and closing the one left. With
        Shift (extend): on to the next trial, keeping the ones highlighted."""
        stops = []
        for name, blocks in self.shown:
            if len(blocks) >= 2 and not extend:
                stops.append(("avg", name))
            stops += [("block", i) for i in blocks]
        if not stops:
            return
        here = ("avg", self._avg_shown) if self._avg_shown else ("block", self.index())
        pos = stops.index(here) if here in stops else (0 if d > 0 else len(stops) - 1) - d
        new = stops[max(0, min(len(stops) - 1, pos + d))]
        if extend:
            picked = sorted(set(self._highlighted[0]) | ({here[1]} if here[0] == "block" else set()) | {new[1]})
            self.highlight_trials(picked, new[1])
            return
        self._highlighted = ([new[1]], []) if new[0] == "block" else ([], [new[1]])
        self._show_entry(new)
        self.pad_view.highlight_changed()
        self.blocks_panel.reveal(new, here if here != new else None)

    def highlight_trials(self, picked: list[int], current: int) -> None:
        """Highlight these trials in the Trials list, looking at `current` (Shift ↑ ↓ there, or
        rows selected in the DataPad): the DataPad's preview draws them all, under current."""
        moved = self.index() != current
        self._highlighted = (picked, [])               # before the move: the DataPad's preview draws them all
        self._show_entry(("block", current))
        if not moved:                                  # a move redrew it already (current_changed)
            self.pad_view.highlight_changed()
        self.blocks_panel.select(picked)
        self.blocks_panel.mark(("block", current), picked)

    def _show_entry(self, entry) -> None:
        """Look at a Trials list entry: a trial, or ("avg", group) the group's average."""
        if entry[0] == "avg":
            self._avg_shown = entry[1]
            self.update_preview()
            return
        self._avg_shown = None
        if self.index() == entry[1]:
            self.update_preview()
        else:
            self.current.setValue(entry[1] + 1)

    def _current_changed(self, v: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)
        self.raw.current_changed()
        self.canvas.current_changed()
        self.pad_view.current_changed()
        self.update_preview()

    def update_preview(self) -> None:
        """The Trials list's preview: every recorded channel of the highlighted trial (or of the
        group's average, with its Average highlighted). Not drawn while it isn't wanted."""
        if not self.blocks_panel.preview.wanted:
            return
        if self._avg_shown:
            self._preview_average(self._avg_shown)
            return
        i = self.index()
        b = self.blocks[i] if 0 <= i < len(self.blocks) else None
        if b is None:
            self.blocks_panel.preview.show_trial("", [])
            return
        names = list(b["channel_names"])
        title, color = self._paths[i].stem, None
        for g, (name, blocks) in enumerate(self.shown):
            if i in blocks:                       # the trial's name in its group, and the group's color
                title, color = f"{name} {blocks.index(i) + 1}", self.group_color(g)
                break
        self.blocks_panel.preview.show_trial(
            title, [(n, self._shown_recorded(i, n), b["sample_rate"]) for n in names], color)

    def _preview_average(self, name: str) -> None:
        """Every recorded channel averaged sample by sample over the group's trials, each from
        its start: the average stimulus and response."""
        groups = dict(self.shown)
        idx = [i for i in groups.get(name, []) if 0 <= i < len(self.blocks) and self.blocks[i] is not None]
        ticked = [i for i in idx if i not in self.hidden_blocks()]
        idx = ticked if ticked else idx           # the trials unticked are left out (all unticked: all)
        if len(idx) < 2:
            self.blocks_panel.preview.show_trial("", [])
            return
        first = self.blocks[idx[0]]
        fs = first["sample_rate"]
        idx = [i for i in idx if self.blocks[i]["sample_rate"] == fs]
        chans = []
        for n in first["channel_names"]:
            rows = [np.asarray(self._shown_recorded(i, n), float) for i in idx if n in self.blocks[i]["channel_names"]]
            if not rows:
                continue
            Y = np.full((len(rows), max(len(r) for r in rows)), np.nan)
            for r, y in enumerate(rows):
                Y[r, :len(y)] = y
            with np.errstate(all="ignore"), warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                chans.append((n, np.nanmean(Y, axis=0), fs))
        g = next((k for k, (nm, _) in enumerate(self.shown) if nm == name), 0)
        self.blocks_panel.preview.show_trial(f"{name} · average of {len(idx)}", chans, self.group_color(g))

    # -- the blocks --------------------------------------------------------------------------
    @property
    def events(self) -> A.Events | None:
        return self.raw.events

    def clear_charts(self) -> None:
        """A new session or a file opened: every active chart closed, without asking (a .newt
        file then puts back its own)."""
        sp = getattr(self, "single_plot", None)
        if sp is not None and sp.focus_chart is not None:
            sp.leave_focus(switch=False)
        self.canvas.clear_all()

    def source_changed(self) -> None:
        """The session or its blocks changed: reload when next shown."""
        self._dirty = True
        sp = getattr(self, "single_plot", None)
        if self.isVisible() or (sp is not None and sp.isVisible()):     # Single Plot shows this page's charts
            self.refresh()

    def catch_up(self) -> None:
        """Read the blocks again if they've changed."""
        if self._dirty or self._paths != self.main.analysis_blocks():
            self.refresh()

    def hasHeightForWidth(self) -> bool:
        """No: the tab's scroll area would lay a page that says yes out as tall as its parts
        would like to be, past the bottom of the window. This page fills the room it is given
        (and scrolls only when the window is smaller than it can be)."""
        return False

    def showEvent(self, ev):
        super().showEvent(ev)
        self.catch_up()

    def open_panel(self, key: str) -> None:
        """Show one of the left panels (Trials, Groups, Channels, Spikes) under its tab, or
        none (""): the panels minimized to their strip, which opens the last one again."""
        key = key if key in self.panels else ""
        self.rail.set_open(key)
        self.side_box.setVisible(bool(key))
        self.side_min.setVisible(not key)
        self.drawer.setVisible(bool(key))
        for k, w in self.panels.items():
            w.setVisible(k == key)
        self.main.settings.setValue("analysis/panel", key)
        if key:
            self.main.settings.setValue("analysis/panel_last", key)

    def _fit_side(self) -> None:
        """The Trials panel is as wide as the tabs over it (never under 260): no blank strip beside it."""
        w = max(260, self.rail.sizeHint().width())
        self.blocks_panel.setMinimumWidth(w)
        self.blocks_panel.setMaximumWidth(w)

    def panel(self) -> str:
        """The left panel folded out, or ""."""
        if not self.drawer.isVisibleTo(self):
            return ""
        return next(k for k, w in self.panels.items() if w.isVisibleTo(self.drawer))

    def _read(self, path: Path) -> dict:
        return self.main.store.read(path)            # shared with review and the Blocks panel

    def _signature_of(self, paths: list[Path], how: str, gain: float = 1.0):
        """sig(i, trace, fs): block i's stimulus on channel `how` (with its gain), worked out once per file."""
        store = self.main.store
        return lambda i, y, fs: store.memo(paths[i], ("stimulus", how, gain),
                                           lambda: A.stimulus_signature(y if gain == 1 else y / gain, fs))

    def _fitted_signature_of(self, paths: list[Path], how: str, blocks: list | None = None, looks: dict | None = None):
        """Like _signature_of, but reading the stimulus fit when one is chosen (and the gain).
        blocks and looks: a list of blocks that isn't this tab's (the Acquisition Blocks panel's,
        which can be ahead of it) and the looks saved with them."""
        looks = self._looks if looks is None else looks
        fit, gain = looks["stim_fit"], looks["gains"].get(how, 1.0)
        if not fit or fit == "Off" or how == "notes":
            return self._signature_of(paths, how, gain)       # no fit: as recorded, with its gain all the same
        hand, store = self.repeats.setting(), self.main.store
        if blocks is None:
            return lambda i, y, fs: store.memo(
                paths[i], ("stimulus", how, "fit", fit, gain, hand),
                lambda: A.stimulus_signature(self.trace(i, how), fs))
        return lambda i, y, fs: store.memo(
            paths[i], ("stimulus", how, "fit", fit, gain, hand),
            lambda: A.stimulus_signature(self._fitted(paths[i], blocks[i], how, fit, gain, hand), fs))

    def _fitted(self, path: Path, b: dict, name: str, fit: str, gain: float, hand: tuple) -> np.ndarray:
        """A block's stimulus channel with its gain and fit, as trace() reads it (and kept under the
        same name, so each is worked out once), for blocks that aren't this tab's."""
        def work():
            y = b["data"][b["channel_names"].index(name)]
            return A.fit_stimulus(y if gain == 1 else y / gain, b["sample_rate"], fit, *hand,
                                  sent=self._sent_of(path, b))
        return self.main.store.memo(path, ("fit", name, fit, gain, hand), work)

    def refresh(self) -> None:
        self._dirty = False
        old, self._paths = self._paths, list(self.main.analysis_blocks())
        if self._paths[:len(old)] != old:
            self.picked, self.picked_pages = [], []    # other blocks: the selection meant something else
        self.blocks = []
        for p in self._paths:
            try:
                self.blocks.append(self._read(p))
            except Exception:
                self.blocks.append(None)
        good = [b for b in self.blocks if b is not None]
        n = len(self.blocks)
        if not good:
            self.source.setText("No trials yet. Record some, or open a session or .mat file (File menu).")
        else:
            durs = [b["duration_s"] for b in good]
            src = self.main.review_dir.name if self.main.review_dir else "this session"
            lo, hi = f"{min(durs):.3g}", f"{max(durs):.3g}"
            self.source.setText(f"<b>{src}</b>: {n} trial(s), {lo if lo == hi else lo + '–' + hi} s each, "
                                f"{whole(good[0]['sample_rate'])}")
        for w in (self.current, self.slider):
            w.blockSignals(True)
            w.setMaximum(max(1, n))
            w.blockSignals(False)
        self.n_label.setText(f"of {n}")
        self.picked = [i for i in self.picked if i < n]
        recorded = good[0]["channel_names"] if good else []
        self._chain = dsp.Chain(self.main.cfg.calculations, recorded, good[0]["sample_rate"] if good else None)
        # calculated channels these blocks can have (each may use the ones above it)
        self._calcs = {c.name: (c, f) for c, f in zip(self._chain.calcs, self._chain.formulas) if f is not None}
        names = self.names()
        self.canvas.channels_changed()
        self._fill_stim_channel(recorded)             # the stimulus is a recorded channel
        self.raw.set_channels([n for n in names if n != padmodel.SENT])    # (no spikes to sort on what was sent)
        keep = self.gain_channel.currentText()
        self.gain_channel.blockSignals(True)
        self.gain_channel.clear()
        self.gain_channel.addItems(recorded)
        self.gain_channel.setCurrentIndex(max(0, self.gain_channel.findText(keep)))
        self.gain_channel.blockSignals(False)
        self._show_gain()
        self.repeats.stimulus_channel_changed()
        self._load_analysis()
        self.raw.trials_changed()                     # find the spikes in trials not searched yet
        self.pad_view.trials_changed()

    # -- saving ---------------------------------------------------------------------------------
    def _stems(self) -> list[str]:
        return [p.stem for p in self._paths]

    def _analysis_state(self) -> dict:
        return {"spikes": self.raw.state(), "pad": self.pad_view.pad.state(),
                "recipe": self.pad_view.recipe_state(),       # what Open recipe… takes from this session's .newt
                "figure": getattr(self, "_web_figure", None), "plot_canvas": self.plot_canvas.state(),
                "baseline": {"on": self.baseline_on,
                             "sel": self.baseline_sel.to_dict() if self.baseline_sel is not None else None}}

    def _digest(self) -> str:
        """What there is to save, as one string, to tell if it's changed. A column's automatic
        title is left out: it follows what the column measures, and is only filled in when
        the DataPad works out its table (so it changes just by opening a session)."""
        ev = self.raw.events
        spikes = (ev.t.tobytes() + ev.unit.tobytes()) if ev is not None else b""
        state = self._analysis_state()
        for part in (state["pad"], state["recipe"] or {}):
            if "columns" in part:
                part["columns"] = [{**c, "title": ""} if c.get("title_auto") else c for c in part["columns"]]
        return hashlib.sha1(json.dumps(state, sort_keys=True).encode() + spikes).hexdigest()

    def save_analysis(self) -> bool:
        """Save the analysis in the session's folder, beside its recordings. False if there's no
        session to save it in."""
        folder = self._folder()
        if folder is None:
            self.main.statusBar().showMessage("Record a trial or open a session first: analysis is saved with it.", 8000)
            return False
        if self.raw._find_timer.isActive():       # a search waiting to run again: run it now, so it's saved
            self.raw._find_timer.stop()
            self.raw._find_again()
        analysisfile.save(folder, self._analysis_state(), self.raw.events, self._stems())
        self._saved = self._digest()
        return True

    def _load_analysis(self) -> None:
        """Bring back what was saved with this session, the first time it's opened."""
        folder = self._folder()
        if folder == self._analysis_from:
            return
        self._analysis_from = folder
        self._web_figure = None
        if folder is not None and analysisfile.exists(folder):
            try:
                state, events = analysisfile.load(folder, self._stems())
                if "spikes" in state:             # (not when only the HTML front end's charts were saved)
                    self.raw.restore(state["spikes"], events)
                try:
                    self.pad_view.pad.restore(state.get("pad"))
                finally:
                    self.pad_view.hold_code()     # the file's Python columns wait for a yes (asked once it's open)
                self.plot_canvas.restore(state.get("plot_canvas"))
                b = state.get("baseline") or {}
                from .padmodel import Selection
                self.baseline_sel = Selection.from_dict(b["sel"]) if b.get("sel") else None
                self.set_baseline_on(bool(b.get("on")) and self.baseline_sel is not None, refresh=False)
                self._web_figure = state.get("figure")    # the HTML front end's Single Plot figure: kept as it was
                self.pad_view.restored()
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.main.statusBar().showMessage(f"Couldn't read the saved analysis: {e}", 10000)
        self._saved = self._digest()

    def app_state(self) -> dict:
        """What Analysis shows, for a .newt file."""
        stems = self._stems()
        return {"stim_channel": self.stim_channel.currentData() or "", "current": self.index(),
                "picked": [stems[i] for i in self.picked if i < len(stems)], "picked_pages": list(self.picked_pages),
                "panel": self.panel(), "canvas": self.canvas.app_state()}

    def restore_app_state(self, s: dict) -> None:
        self.catch_up()
        i = self.stim_channel.findData(s["stim_channel"])
        if i >= 0 and i != self.stim_channel.currentIndex():
            self.stim_channel.setCurrentIndex(i)
        self.canvas.restore_app_state(s["canvas"])
        self.groups_changed()                     # the ticks were saved beside the trials
        self.current.setValue(s["current"] + 1)
        self._analysis_from = None                # picking the blocks cleared the spikes: as saved again
        self._load_analysis()
        self.open_panel(s.get("panel", "trials"))

    def has_unsaved_analysis(self) -> bool:
        """Whether there's analysis that would be lost."""
        folder = self._folder()
        if folder is None or self._saved is None:
            return False
        anything = self.raw.events is not None or bool(self.pad_view.pad.columns) or analysisfile.exists(folder)
        return bool(anything) and self._digest() != self._saved

    def resolve_unsaved(self) -> bool:
        """True if it's OK to leave this session's analysis."""
        if not self.has_unsaved_analysis():
            return True
        choice = self.main._ask_unsaved_analysis()
        if choice == "save":
            return self.save_analysis()
        return choice == "discard"

    def names(self) -> list[str]:
        """The recorded channels, then the calculated ones, then the stimulus as it was sent
        (padmodel.SENT), when trials saved theirs: a channel to plot and measure like the others."""
        good = [b for b in self.blocks if b is not None]
        out = (list(good[0]["channel_names"]) if good else []) + list(getattr(self, "_calcs", {}))
        if padmodel.SENT not in out and any(b.get("stimuli") for b in good):
            out.append(padmodel.SENT)
        return out

    def _sent_trace(self, i: int) -> np.ndarray | None:
        """What block i saved it sent, as a channel, lined up as its segments are."""
        b, cfg = self.blocks[i], self.main.cfg
        if not b.get("stimuli"):
            return None
        n = len(b["data"][0]) if len(b["data"]) else int(round(b["duration_s"] * b["sample_rate"]))
        return self.main.store.memo(
            self._paths[i], ("sent trace", self.stim_channel.currentData() or "", cfg.stim_scale),
            lambda: padmodel.sent_trace(b["stimuli"], self.send_onsets(i), n, float(b["sample_rate"]), cfg.stim_scale))

    def has(self, i: int, name: str) -> bool:
        b = self.blocks[i] if 0 <= i < len(self.blocks) else None
        if b is None:
            return False
        if name == padmodel.SENT and name not in b["channel_names"]:
            return bool(b.get("stimuli"))
        calc = getattr(self, "_calcs", {}).get(name)
        return name in b["channel_names"] or (calc is not None and
                                              self._chain.needs.get(name, {""}) <= set(b["channel_names"]))

    def gain_of(self, name: str) -> float:
        return self._looks["gains"].get(name, 1.0)

    def _shown_recorded(self, i: int, name: str) -> np.ndarray | None:
        """recorded, with the stimulus's channel in the stimulus's units (shown_k)."""
        y, k = self.recorded(i, name), self.shown_k(name)
        return y * k if y is not None and k != 1 else y

    def recorded(self, i: int, name: str) -> np.ndarray | None:
        """A channel of block i with its gain, before any stimulus fit."""
        b = self.blocks[i] if 0 <= i < len(self.blocks) else None
        if b is None:
            return None
        if name in b["channel_names"]:
            y = b["data"][b["channel_names"].index(name)]
            g = self.gain_of(name)
            return y if g == 1 else y / g
        if name == padmodel.SENT:
            return self._sent_trace(i)
        calc = getattr(self, "_calcs", {}).get(name)
        if calc is None or not self._chain.needs.get(name, {""}) <= set(b["channel_names"]):
            return None
        gains = self._looks["gains"]
        env = {n: y / gains.get(n, 1.0) for n, y in zip(b["channel_names"], b["data"])}
        # worked out once per block file (zero-phase), shared with the Acquisition tab
        key = ("calcs", self._chain.key()) if not gains else ("calcs", self._chain.key(), tuple(sorted(gains.items())))
        ys = self.main.store.memo(self._paths[i], key, lambda: self._chain.offline(env, b["sample_rate"]))
        return ys[[c.name for c in self._chain.calcs].index(name)]

    # -- a baseline taken off every chart -----------------------------------------------------
    def baseline_box(self) -> QtWidgets.QWidget:
        """Baseline: off ▾ — one menu: subtract each trial's mean over a segment, over the stretch
        selected on the DataPad's preview, or over the first 50 ms; or off (one wherever charts are)."""
        b = QtWidgets.QPushButton()                  # a button like Amplifier gain…, opening its menu
        b.setToolTip("Baseline correction: each trial's mean over the window you pick is taken off its traces, "
                     "in the quick charts, the DataPad's preview and its measurements (the stimulus "
                     "channel too). The recordings never change")
        menu = QtWidgets.QMenu(b)
        menu.aboutToShow.connect(lambda m=menu: self._fill_baseline_menu(m))
        b.setMenu(menu)
        self._baseline_boxes.append(b)
        self._show_baseline()
        return b

    def _fill_baseline_menu(self, menu: QtWidgets.QMenu) -> None:
        from .padmodel import Selection, send_of
        menu.clear()
        head = menu.addAction("Subtract each trial's mean over:")
        head.setEnabled(False)
        cur = self.baseline_sel if self.baseline_on else None

        def item(text: str, sel) -> None:
            a = menu.addAction(text, lambda: self._baseline_to(sel))
            a.setCheckable(True)
            a.setChecked(cur is not None and sel is not None and cur.to_dict() == sel.to_dict())
        i = self.index()
        segs = self.pad_view.src.segments(i) if 0 <= i < len(self.blocks) else []
        for letter, t0, t1, part in segs:
            if send_of(letter)[0] != 1:            # one baseline per trial: the first stimulus's segments
                continue
            item(f"Segment {letter}  ·  {str(part.get('kind', '')).capitalize()} {(t1 - t0) * 1000:.4g} ms",
                 Selection.seg(letter))
        q = self.pad_view.quick_sel
        if q is not None and q.is_time() and not q.is_point() and q.t1 > q.t0:
            item(f"The stretch selected on the preview ({q.label()})", Selection.from_dict(q.to_dict()))
        item("The first 50 ms", Selection.time(0.0, 0.05))
        if cur is not None and not any(a.isChecked() for a in menu.actions()):
            item(f"{cur.label()} (set before)", cur)
        menu.addSeparator()
        off = menu.addAction("Off: no baseline", lambda: self.set_baseline_on(False))
        off.setCheckable(True)
        off.setChecked(not self.baseline_on)
        if not segs:
            note = menu.addAction("Drag across the DataPad's preview to pick a stretch of your own")
            note.setEnabled(False)

    def _baseline_to(self, sel) -> None:
        self.baseline_sel = sel
        self.set_baseline_on(True)

    def _show_baseline(self) -> None:
        sel = self.baseline_sel
        text = f"Baseline: {sel.label()}" if self.baseline_on and sel is not None else "Baseline: off"
        for b in self._baseline_boxes:
            b.setText(text + "…")

    def set_baseline_from_selection(self) -> None:
        pv = self.pad_view
        sel = pv.quick_sel or pv._view_base()
        if sel is None or sel.is_point() or sel.is_phase():
            self.main.statusBar().showMessage("Pick the baseline first: click a segment (A, say) or drag a stretch "
                                              "on the DataPad's preview, then Set baseline", 8000)
            return
        from .padmodel import Selection
        self.baseline_sel = Selection.from_dict(sel.to_dict())
        self.set_baseline_on(True)

    def set_baseline_on(self, on: bool, refresh: bool = True) -> None:
        if on and self.baseline_sel is None:      # nothing set yet: the first segment, else the first 50 ms
            from .padmodel import Selection
            i = self.index()
            segs = self.pad_view.src.segments(i) if 0 <= i < len(self.blocks) else []
            self.baseline_sel = Selection.seg(segs[0][0]) if segs else Selection.time(0.0, 0.05)
        self.baseline_on = on
        self._show_baseline()
        if refresh:
            self.canvas.refresh()
            self.pad_view.data_changed()          # the DataPad measures without the baseline too

    def baseline_window(self, i: int) -> tuple[float, float] | None:
        if not self.baseline_on or self.baseline_sel is None:
            return None
        segs = self.pad_view.src.segments(i)
        w = self.baseline_sel.window({s[0]: (s[1], s[2]) for s in segs}, [s[0] for s in segs])
        return w if w is not None and w[1] > w[0] else None

    def baseline_offset(self, i: int, name: str) -> float:
        """What the baseline takes off trial i's channel (0 when it's off)."""
        w = self.baseline_window(i) if 0 <= i < len(self.blocks) and self.blocks[i] is not None else None
        if w is None:
            return 0.0
        y = self.trace(i, name)
        if y is None:
            return 0.0
        fs = self.blocks[i]["sample_rate"]
        part = y[max(0, int(round(w[0] * fs))):int(round(w[1] * fs))]
        return float(np.nanmean(part)) if len(part) else 0.0

    def _less_baseline(self, i: int, name: str, y):
        """y with trial i's mean over the baseline window taken off (the stimulus channel too)."""
        w = self.baseline_window(i)
        if y is None or w is None:
            return y
        fs = self.blocks[i]["sample_rate"]
        part = y[max(0, int(round(w[0] * fs))):int(round(w[1] * fs))]
        if not len(part):
            return y
        return y - float(np.nanmean(part))

    def chart_trace(self, i: int, name: str) -> np.ndarray | None:
        """trace(), as the charts see it: less the baseline, and the stimulus's channel in the
        stimulus's units (shown_k; label it with shown_unit)."""
        return self._in_shown(name, self._less_baseline(i, name, self.trace(i, name)))

    def chart_recorded(self, i: int, name: str) -> np.ndarray | None:
        return self._in_shown(name, self.recorded(i, name))

    def _in_shown(self, name: str, y: np.ndarray | None) -> np.ndarray | None:
        k = self.shown_k(name)
        return y * k if y is not None and k != 1 else y

    def shown_unit(self, name: str) -> str:
        """The unit the charts show channel `name` in: the stimulus's units for the channel that
        recorded it (converts), else its own."""
        return (self.main.cfg.stim_units or "V") if self.converts(name) else self.unit_of(name)

    def trace(self, i: int, name: str) -> np.ndarray | None:
        """A channel of block i as every analysis sees it: with its gain and, on the
        stimulus channel, the stimulus fit."""
        y = self.recorded(i, name)
        fit = self._looks["stim_fit"]
        if y is None or not fit or fit == "Off" or name != self.stim_channel.currentData():
            return y
        hand = self.repeats.setting()
        return self.main.store.memo(
            self._paths[i], ("fit", name, fit, self.gain_of(name), hand),
            lambda: A.fit_stimulus(y, self.blocks[i]["sample_rate"], fit, *hand, sent=self.sent(i)))

    def sent(self, i: int) -> tuple[A.Sent, ...]:
        """The stimuli sent during block i, from the settings saved with it. A stimulus from a
        file that's gone is left out."""
        return self._sent_of(self._paths[i], self.blocks[i])

    def _sent_of(self, path: Path, b: dict) -> tuple[A.Sent, ...]:
        def rebuild():
            out = []
            for s in b.get("stimuli", ()):
                try:
                    stimulus = Stimulus.from_dict(s["settings"])
                    out.append(A.Sent(s["t"], stimulus.waveform(s["rate"]), s["rate"], *stimulus.repeat()))
                except (ValueError, KeyError, TypeError, OSError):
                    continue
            return tuple(out)
        return self.main.store.memo(path, ("sent",), rebuild)

    def send_onsets(self, i: int) -> list[float | None]:
        """Where each stimulus sent during block i really started (s), found on the stimulus
        channel: its note can be up to A.SEARCH_S off. None for one not found there, or for
        all of them without a stimulus channel (their notes are used)."""
        name = self.stim_channel.currentData() or ""
        y = self.recorded(i, name) if name else None
        return padmodel.send_onsets(self.blocks[i].get("stimuli"), y, float(self.blocks[i]["sample_rate"]))

    def _show_gain(self) -> None:
        self.gain.blockSignals(True)
        self.gain.setValue(self.gain_of(self.gain_channel.currentText()))
        self.gain.blockSignals(False)

    def gains_dialog(self) -> None:
        """Every recorded channel's amplifier gain in one box: each channel is divided by it in
        every analysis (1 = no amplifier)."""
        good = [b for b in self.blocks if b is not None]
        names = list(good[0]["channel_names"]) if good else []
        if not names:
            QtWidgets.QMessageBox.information(self, "Amplifier gain", "Open or record some trials first.")
            return
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Amplifier gain")
        lay = QtWidgets.QVBoxLayout(dlg)
        note = QtWidgets.QLabel("The gain of the amplifier on each channel. NEWT divides the channel by it in every "
                                "analysis, so the numbers are the voltage before the amplifier (×100 amplifier: "
                                "100). 1 means no amplifier. The recordings themselves never change.")
        note.setWordWrap(True)
        note.setMaximumWidth(420)
        lay.addWidget(note)
        form = QtWidgets.QFormLayout()
        boxes = {}
        for n in names:
            box = QtWidgets.QDoubleSpinBox(decimals=4, minimum=0.0001, maximum=1000000, value=self.gain_of(n))
            box.setPrefix("÷ ")
            box.setKeyboardTracking(False)
            box.setMinimumWidth(140)
            stim = " (stimulus)" if n == self.stim_channel.currentData() else ""
            form.addRow(f"{n}{stim}", box)
            boxes[n] = box
        lay.addLayout(form)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if not dlg.exec():
            return
        gains = {**self._looks["gains"], **{n: b.value() for n, b in boxes.items()}}
        self._looks = {**self._looks, "gains": {k: g for k, g in gains.items() if g != 1}}
        self._show_gain()
        self._data_changed()

    def _gain_edited(self, v: float) -> None:
        gains = {**self._looks["gains"], self.gain_channel.currentText(): v}
        self._looks = {**self._looks, "gains": {k: g for k, g in gains.items() if g != 1}}
        self._data_changed()

    def _fit_picked(self, kind: str) -> None:
        self._looks = {**self._looks, "stim_fit": "" if kind == "Off" else kind}
        self._data_changed()

    def _data_changed(self) -> None:
        """A gain or fit changes what every analysis reads."""
        self._save_looks()
        self.pad_view.data_changed()

    def converts(self, name: str) -> bool:
        """Whether channel `name` is shown in the stimulus's units (Setup ▸ Stimulus units): the
        session's Stimulus channel (else the live one recording it), recorded in volts, while the
        stimulus converts. Not "shown_k != 1": V / R over 1 MΩ is exactly 1 µA a volt."""
        cfg = self.main.cfg
        if (cfg.stim_units == "V" and cfg.stim_scale == 1) or not name or name == padmodel.SENT:
            return False
        pick = getattr(self, "stim_channel", None)
        if name != ((pick.currentData() if pick is not None else "") or self.main.monitor_name()):
            return False
        recorded = next((b["units"][b["channel_names"].index(name)] for b in self.blocks
                         if b is not None and name in b["channel_names"]), None)
        return recorded == "V"

    def shown_k(self, name: str) -> float:
        """The channel that recorded the stimulus is shown and measured in the stimulus's units
        (converts): so many of them to a volt; 1 for any other channel, and while nothing
        converts. Lining stimuli up, fitting and grouping them stay in volts."""
        return (self.main.cfg.stim_scale or 1.0) if self.converts(name) else 1.0

    def unit_of(self, name: str) -> str:
        calc = getattr(self, "_calcs", {}).get(name)
        if calc is not None:
            return calc[0].unit
        for b in self.blocks:
            if b is not None and name in b["channel_names"]:
                return b["units"][b["channel_names"].index(name)]
        if name == padmodel.SENT:
            return self.main.cfg.stim_units or "V"
        return "V"

    # -- stimulus groups ------------------------------------------------------------------
    def _settings_key(self) -> str | None:
        where = self.main.review_dir if self.main.mode == "review" else self.main.session_dir
        return f"stim_channel/{Path(where).resolve()}" if where else None

    def _fill_stim_channel(self, names: list[str]) -> None:
        """None and each channel; this session's saved choice, else the Record on channel (or Stim)."""
        key = self._settings_key()
        saved = self.main.settings.value(key) if key else None
        keep = saved if saved is not None else self.main.default_stim_channel(names)
        self.stim_channel.blockSignals(True)
        self.stim_channel.clear()
        self.stim_channel.addItem("None (use the notes)", "")
        for name in names:
            self.stim_channel.addItem(name, name)
        self.stim_channel.setCurrentIndex(max(0, self.stim_channel.findData(keep)))
        self.stim_channel.blockSignals(False)
        self._compute_groups()

    def _stim_channel_picked(self) -> None:
        key = self._settings_key()
        if key:
            self.main.settings.setValue(key, self.stim_channel.currentData() or "")
        # every trial's stimulus is read (and fitted) here: a second or two for a long session
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            self.main._fill_recorded()              # the Acquisition Blocks panel groups the same way
            self.raw.set_channels([n for n in self.names() if n != padmodel.SENT])
            self.repeats.stimulus_channel_changed()
            self._compute_groups()
            self.groups_changed()
            self.pad_view.trials_changed()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def how(self) -> str:
        """Where stimuli come from: a channel name, "sent" (what each trial saved it sent), "notes", or "" (nowhere)."""
        ch = self.stim_channel.currentData()
        if ch:
            return ch
        if any(self._sent_key(b) for b in self.blocks):        # exact, and named for what was sent
            return "sent"
        return "notes" if any(b is not None and A.stimulus_notes(b["comments"]) for b in self.blocks) else ""

    # sorting trials into groups lives in grouping.py, shared with the HTML front end
    _group = staticmethod(grouping.group)
    _sent_key = staticmethod(grouping.sent_key)
    _sent_stimuli = staticmethod(grouping.sent_stimuli)
    _sent_names = staticmethod(grouping.sent_names)
    _stimuli_note = staticmethod(grouping.stimuli_note)
    _stim_wave = staticmethod(grouping.stim_wave)

    def stimulus_groups_of(self, paths: list[Path], where: Path | None) -> list[tuple[str, list[int]]]:
        """The stimulus groups of any session's blocks (for the Acquisition Blocks panel),
        the same way this tab would group them, without changing what it shows: the
        session's saved Stimulus channel, else one called Stim, else the notes; read with
        the gain and stimulus fit saved with the session, so both lists give a group one name
        (and each trial's stimulus is read once, not once for each list)."""
        blocks = []
        for p in paths:
            try:
                blocks.append(self._read(p))
            except Exception:
                blocks.append(None)
        how = self.stimulus_source(paths, where)
        looks = groupsfile.load(where) if where is not None else self._looks
        sig = self._fitted_signature_of(list(paths), how, blocks, looks)
        return self._group(blocks, how, sig, *self._stim_units())

    def stimulus_source(self, paths: list[Path], where: Path | None) -> str:
        """Where any session's stimuli come from (as how): its saved Stimulus channel, else one
        called Stim, else the notes."""
        good = []
        for p in paths:
            try:
                good.append(self._read(p))
            except Exception:
                pass
        names = good[0]["channel_names"] if good else []
        saved = self.main.settings.value(f"stim_channel/{Path(where).resolve()}") if where else None
        ch = saved if saved is not None else self.main.default_stim_channel(names)
        how = ch if ch in names else ""
        if not how and any(self._sent_key(b) for b in good):
            how = "sent"
        if not how and any(A.stimulus_notes(b["comments"]) for b in good):
            how = "notes"
        return how

    def _stim_units(self) -> tuple[str, float]:
        """The stimulator's units, and how many of them a volt out is."""
        cfg = self.main.cfg
        return cfg.stim_units or "V", cfg.stim_scale or 1.0

    def group_of_stems(self, folder) -> dict[str, str]:
        """{trial file stem: its group's name}, as the Trials list shows them, when this page
        shows the session in `folder` ({} otherwise, or before it's been grouped)."""
        if folder is None or self._folder() is None or Path(self._folder()) != Path(folder):
            return {}
        return {self._paths[i].stem: name for name, blocks in getattr(self, "shown", []) for i in blocks
                if i < len(self._paths)}

    def _compute_groups(self) -> None:
        """Group the blocks by their stimulus (see Stimulus channel) and list the groups."""
        how = self.how()
        self._show_looks(groupsfile.load(self._folder()))     # the stimulus fit is one of them
        d = self._looks                               # the file's, or (with no session yet) as set here
        self.blocks_panel.set_organize(d["organize"], self._folder() is not None)
        auto = self._group(self.blocks, how, self._fitted_signature_of(self._paths, how), *self._stim_units())
        self._auto = auto
        self._stim_label = {i: label for label, blocks in auto for i in blocks}
        d = self._alike_groups(auto, how, d)          # the stimuli Group alike stimuli joins
        self._looks = {**self._looks, "merged": d["merged"]}
        self._kinds = groupsfile.kinds(auto, d)
        # the pages of the Blocks panel: your names, and blocks you moved
        changed = d["moved"] or d["renamed"]
        stems = [p.stem for p in self._paths]
        shown = self.arranged(groupsfile.apply(auto, stems, d), self._paths, how, d) if stems else []
        self.groups = shown if auto or changed else []
        self.shown = shown
        self._family = self.family_of(shown, self.blocks)
        labels = {i: (stem, f"{b['duration_s']:.1f} s" if b is not None else "?", *self._stimuli_note(b),
                      *self._label_note(i))
                  for i, (stem, b) in enumerate(zip(stems, self.blocks))}
        self._listed = (auto, d, bool(changed), how, labels)
        self._list_groups()

    def _list_groups(self) -> None:
        """Fill the Trials list with the groups as last worked out (_compute_groups) and what's
        ticked now: all a tick needs, with no sorting of the trials into groups again."""
        auto, d, changed, how, labels = self._listed
        shown = self.shown
        self.blocks_panel.page_kinds = self._kinds
        self.picked, self.picked_pages = self._ticked()
        self.blocks_panel.populate(None, shown, [self.group_color(g) for g in range(max(1, len(shown)))], labels,
                                   lambda i: groupsfile.auto_page(auto, i, d), bool(changed), False,
                                   self._looks["hidden_groups"], self.hidden_blocks())
        self.blocks_panel.sort_box.set_sorts(d["sorts"])
        self._show_alike(shown, how)
        self.blocks_panel.select(*self._highlighted)
        self.update_preview()
        n = len([g for g in self.groups if g[0] != "No stimulus found"])
        none = sum(len(b) for name, b in self.groups if name == "No stimulus found")
        self.group_note.setText(
            "No stimulus channel or notes: pick the channel that recorded the stimulus" if not how else
            f"{n} different stimul{'us' if n == 1 else 'i'}" + (" (from the notes)" if how == "notes" else
                                                                 " (as saved when sent)" if how == "sent" else "")
            + (f", and {none} trial{'' if none == 1 else 's'} with none" if none else "")
            + ": tick a group to see just its trials" if n else
            f"No stimulus pulses found on {how}: is it the right channel?" if how != "notes" else
            "No stimuli in the notes")
        if hasattr(self, "side"):                 # the group lists beside the board
            self.group_colors.fill()


    def _label_note(self, i: int) -> tuple:
        """("Cell 1",) for a trial recorded with a label (Record page's Trial label)."""
        try:
            label = self.main.store.info(self._paths[i]).get("label", "")
        except Exception:
            label = ""
        return (label,) if label else ()

    def arranged(self, shown: list, paths: list[Path], how: str, d: dict) -> list:
        """The pages in the order asked for (`how`: as for _group)."""
        return groupsfile.arrange(shown, d, self._page_measures(paths, how))

    # -- what each stimulus is like: sorting, coloring, Group alike stimuli -------------------
    def _block_measures(self, path: Path, how: str) -> dict | None:
        """A trial's stimulus measures (stimmeasures.MEASURES), worked out once per file."""
        def work():
            try:
                w = self._stim_wave(self._read(path), how)
            except Exception:
                return None
            return SM.measure(*w) if w is not None else None
        return self.main.store.memo(path, ("stim measures", how), work)

    def _mean_measures(self, blocks: list[int], paths: list[Path], how: str) -> dict | None:
        """These trials' stimulus measures, averaged; None if none has a stimulus."""
        ms = [m for m in (self._block_measures(paths[i], how) for i in blocks if i < len(paths)) if m]
        return {k: float(np.mean([m[k] for m in ms])) for k in SM.MEASURES} if ms else None

    def _page_measures(self, paths: list[Path], how: str):
        """measure(blocks): a page's measures, to sort and color by: its trials' stimulus
        measures, averaged; "trials", how many it has; "pc1", where it sits along the map."""
        here = self._map is not None and list(paths) == list(self._paths)
        at = {label: k for k, label in enumerate(self._map["labels"])} if here else {}

        same = list(paths) == list(self._paths)

        def stim_name(i: int) -> str:
            b = self.blocks[i] if same and 0 <= i < len(self.blocks) else None
            return next((n for s in (b or {}).get("stimuli") or ()
                         if (n := str((s.get("settings") or {}).get("name", "")).strip())), "")
        named = list(dict.fromkeys(n for i in range(len(paths)) if (n := stim_name(i))))   # in the order first sent

        def measure(blocks: list[int]) -> dict:
            m = dict(self._mean_measures(blocks, paths, how) or {})
            ns = [stim_name(i) for i in blocks if stim_name(i)]
            if ns:
                m["named"] = float(named.index(ns[0]))
            m["trials"] = float(len(blocks))
            m["first"] = float(min(blocks)) if blocks else float("nan")
            xs = [self._map["X"][at[self._stim_label[i]], 0] for i in blocks if self._stim_label.get(i) in at]
            if xs:
                m["pc1"] = float(np.mean(xs))
            return m
        return measure

    def _shapes(self, points: list, how: str) -> np.ndarray:
        """How alike in shape each stimulus group is (its first trial's), worked out again only
        when the stimuli change."""
        key = (tuple(str(self._paths[blocks[0]]) for _, blocks in points), how)
        if self._shape_cache[0] != key:
            waves = []
            for _, blocks in points:
                try:
                    waves.append(self._stim_wave(self._read(self._paths[blocks[0]]), how))
                except Exception:
                    waves.append(None)
            self._shape_cache = (key, SM.shape_alike(waves))
        return self._shape_cache[1]

    def _alike_groups(self, auto: list, how: str, d: dict) -> dict:
        """Group alike stimuli: the map of the stimulus groups by the measures ticked
        (self._map), and the ones it joins now, saved (d["merged"]) when they change."""
        a = d["alike"]
        points = [(label, blocks) for label, blocks in auto if label != NO_STIMULUS]
        self._map = None
        merged = []
        if a["feats"] and len(points) >= 2 and how and how != "notes":
            meas = [self._mean_measures(blocks, self._paths, how) for _, blocks in points]
            shape = self._shapes(points, how) if SM.SHAPE in a["feats"] else None
            m = SM.alike_map(meas, a["feats"], shape)
            if m is not None:
                m["labels"] = [label for label, _ in points]
                self._map = m
                if a["by"] == "close":
                    groups = SM.cut(m["D"], close=a["close"] / 100 * float(m["D"].max()))
                else:
                    groups = SM.cut(m["D"], groups=a["n"] if 0 < a["n"] < len(points) else None)
                merged = [[m["labels"][k] for k in g] for g in groups if len(g) > 1]
        if merged != d["merged"]:
            d = {**d, "merged": merged}
            if self._folder() is not None:
                groupsfile.save(self._folder(), d)
        return d

    def _show_alike(self, shown: list, how: str) -> None:
        """Group alike stimuli's panel, as things are now."""
        a, m = self._looks["alike"], self._map
        n = len([label for label, _ in self._auto if label != NO_STIMULUS])
        page_of = {i: g for g, (_, blocks) in enumerate(shown) for i in blocks}
        drawn = None
        if m is not None:
            points, joined = [], {}
            for k, label in enumerate(m["labels"]):
                blocks = next((b for lab, b in self._auto if lab == label), [])
                g = next((page_of[i] for i in blocks if i in page_of), None)
                points.append((float(m["X"][k, 0]), float(m["X"][k, 1]),
                               self.group_color(g) if g is not None else "#888888", label))
                if g is not None:
                    joined.setdefault(g, []).append(k)
            drawn = {"points": points, "joined": list(joined.values()), "share": m["share"], "mostly": m["mostly"]}
        why = ("" if m is not None else
               "Pick the stimulus channel (in Channels) to compare the stimuli" if not how or how == "notes" else
               "Needs two different stimuli or more" if n < 2 else
               "Tick a measure to place each stimulus on a map" if not a["feats"] else
               "The measures ticked are the same for every stimulus")
        self.alike.show_state({"feats": a["feats"], "by": a["by"], "n": a["n"], "close": a["close"], "stimuli": n,
                               "map": drawn, "why": why,
                               "avg_each": bool(self._looks.get("avg_each")),
                               "can_keep": "alike" in self._kinds.values()})

    def set_alike(self, change: dict) -> None:
        """Change Group alike stimuli's setting (feats, by, n, close): the groups follow."""
        self._looks = {**self._looks, "alike": {**self._looks["alike"], **change}}
        self._save_looks()

    def _edit_groups(self, change) -> None:
        """Change the session's groups (pages.json) and show them."""
        folder = self._folder()
        if folder is None:
            return
        groupsfile.save(folder, change(groupsfile.load(folder)))
        self.main._fill_recorded()
        self.source_changed()

    def combine_pages(self, names: list[str]) -> None:
        """Make these groups one; Split puts them back."""
        if len(set(names)) >= 2:
            self._edit_groups(lambda d: groupsfile.combine(self._auto, d, names))

    def split_page(self, name: str) -> None:
        """A group you combined back into its stimuli."""
        self._edit_groups(lambda d: groupsfile.split(self._auto, d, name))

    def keep_alike(self) -> None:
        """Keep the groups the map joined as ordinary groups."""
        self._edit_groups(lambda d: groupsfile.keep(self._auto, d))

    def hidden_blocks(self) -> set[int]:
        """The blocks left out of everything: those of unticked pages, and those you unticked,
        but not those you ticked yourself."""
        return chartplan.hidden_blocks(self.shown, [p.stem for p in self._paths], self._looks)

    def set_hidden(self, item: tuple, hidden: bool) -> None:
        """Leave a page ("page", name) or block ("block", i) out of everything, or put it back.
        A page takes its blocks with it, except any you set yourself; those keep your choice,
        unless none of its blocks is ticked (new trials start unticked): then ticking the page
        ticks them all."""
        looks = dict(self._looks)
        if item[0] == "page":
            blocks = next((b for n, b in self.shown if n == item[1]), [])
            hid = self.hidden_blocks()
            if not hidden and blocks and all(i in hid for i in blocks):
                stems = {self._paths[i].stem for i in blocks if i < len(self._paths)}
                looks["hidden_trials"] = [s for s in looks["hidden_trials"] if s not in stems]
            looks["hidden_groups"] = [n for n in looks["hidden_groups"] if n != item[1]] + ([item[1]] if hidden else [])
        else:
            stem = self._paths[item[1]].stem
            for key in ("hidden_trials", "shown_trials"):
                looks[key] = [n for n in looks[key] if n != stem]
            looks["hidden_trials" if hidden else "shown_trials"].append(stem)
        self._looks = looks
        self._save_looks(ticks_only=True)

    def show_all(self) -> None:
        """Tick everything, forgetting what you set."""
        self._looks = {**self._looks, "hidden_groups": [], "hidden_trials": [], "shown_trials": []}
        self._save_looks(ticks_only=True)

    def hide_all(self) -> None:
        """Untick everything, forgetting what you set."""
        self._looks = {**self._looks, "hidden_groups": [n for n, _ in self.shown], "hidden_trials": [],
                       "shown_trials": []}
        self._save_looks(ticks_only=True)

    def move_group(self, name: str, row: int) -> None:
        """Put a page at this row, as your order."""
        names = [n for n, _ in self.shown]
        at = names.index(name)
        names.pop(at)
        names.insert(row - 1 if at < row else row, name)
        self._looks = {**self._looks, "order": names, "sorts": []}
        self._save_looks()

    def sort_groups(self, sorts: list) -> None:
        """Keep the groups sorted: [[measure, 1 smallest first or -1]...], the first first; [] your order."""
        self._looks = {**self._looks, "sorts": [list(x) for x in sorts]}
        self._save_looks()

    def _folder(self):
        return self.main.review_dir if self.main.mode == "review" else self.main.session_dir

    def _show_looks(self, d: dict) -> None:
        """Use the colors saved with this session, if it has any yet."""
        if self._folder() is not None:
            self._looks = d
        for box, key in ((self.page_map, "page_map"), (self.trial_map, "trial_map"), (self.fit_box, "stim_fit")):
            box.blockSignals(True)
            box.setCurrentIndex(max(0, box.findText(self._looks.get(key, ""))))
            box.blockSignals(False)
        self.color_by.blockSignals(True)
        self.color_by.setCurrentIndex(max(0, self.color_by.findData(self._looks.get("color_by") or "")))
        self.color_by.blockSignals(False)
        self._show_color_btns()
        self.opacity_slider.blockSignals(True)
        self.opacity_slider.setValue(int(self._looks.get("trial_opacity", 0) or 0))
        self.opacity_label.setText("Auto" if not self.opacity_slider.value() else f"{self.opacity_slider.value()}%")
        self.opacity_slider.blockSignals(False)
        self._show_gain()

    def _show_color_btns(self) -> None:
        """The buttons for the colors the Groups setting is made from, each with its swatch."""
        uses = colors.PICKS.get(self.page_map.currentText(), ())
        for key, (btn, _) in self._pick_btns.items():
            btn.setVisible(key in uses)
            btn.setIcon(style.dot_icon(colors.picked(self._looks, key), square=True, size=14))
        self.color_btns.setVisible(bool(uses))

    def _pick_look_color(self, key: str) -> None:
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(colors.picked(self._looks, key)), self,
                                            self._pick_btns[key][1])
        if c.isValid():
            self._looks = {**self._looks, **colors.pick(self._looks, key, c.name())}
            self._save_looks()
            self._show_color_btns()

    def _save_looks(self, ticks_only: bool = False) -> None:
        """Keep the looks and show them. ticks_only: just what's ticked changed, so the groups
        stand as they are (a tick in a long session is slow otherwise: every trial was sorted
        into its group again, here and for the Acquisition list, which shows no ticks)."""
        folder = self._folder()
        if folder is not None:
            d = groupsfile.load(folder)
            groupsfile.save(folder, {**d, **{k: self._looks.get(k, "") for k in groupsfile.LOOKS}})
        if ticks_only and getattr(self, "_listed", None) is not None:
            self._list_groups()
        else:
            self._compute_groups()
            self.main._fill_recorded()              # the Acquisition Blocks panel shows them too
        self.groups_changed()

    def _set_look(self, key: str, value: str) -> None:
        self._looks = {**self._looks, key: value}
        self._save_looks()

    def set_page_color(self, name: str, color: str | None) -> None:
        """Give a page its own color; None goes back to the default."""
        colors = {k: v for k, v in self._looks["colors"].items() if k != name}
        if color:
            colors[name] = color
        self._looks = {**self._looks, "colors": colors}
        self._save_looks()

    def pick_color(self, name: str) -> None:
        g = next((k for k, (n, _) in enumerate(self.shown) if n == name), 0)
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.group_color(g)), self, f"Color of {name}")
        if c.isValid():
            self.set_page_color(name, c.name())

    def group_color(self, g: int, names: list[str] | None = None, looks: dict | None = None,
                    family: dict | None = None) -> str:
        """Page g's color (of `names`; default the pages here): see colors.page_color, which the
        HTML front end colors groups with too."""
        names = [n for n, _ in self.shown] if names is None else names
        looks = self._looks if looks is None else looks
        if looks.get("color_by") == "series" and g < len(names):    # Color by Series: its series' color
            of, order = self._series_map()
            if names[g] in of:
                return self.series_color(of[names[g]], looks)
        if looks.get("page_map"):                 # a Groups setting you picked
            values = {}
        else:                                       # neither: a sent family along its size
            values = self._family if family is None else family
        return colors.page_color(g, names, looks, values)

    def _series_map(self) -> tuple[dict[str, str], list[str]]:
        """({group: its series}, the series in the groups' order): a group is one stimulus of one
        series, so its first trial says which. Kept until the groups or the loaded trials change."""
        src = getattr(getattr(self, "pad_view", None), "src", None)
        if src is None:
            return {}, []
        key = (id(self.shown), len(self.shown), sum(b is not None for b in self.blocks))
        cached = getattr(self, "_series_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        of = {name: src.series(bl[0]) for name, bl in self.shown if bl}
        order = list(dict.fromkeys(of.values()))
        self._series_cache = (key, of, order)
        return of, order

    def series_order(self) -> list[str]:
        """The series of the groups here, in the groups' order, each once."""
        return self._series_map()[1]

    def series_color(self, name: str, looks: dict | None = None) -> str:
        """A series' color: the one you gave it, else along the Groups setting, else the palette,
        by its place among the series (colors.page_color, as groups are colored)."""
        order = list(self.series_order())
        if name not in order:
            order.append(name)
        return colors.page_color(order.index(name), order, self._looks if looks is None else looks)

    def family_of(self, groups: list, blocks: list) -> dict[str, float]:
        """{group: its size} when groups hold one stimulus sent at several sizes (grouping.family_values):
        until a Groups setting is picked, they're colored along it, smallest to largest."""
        return grouping.family_values(groups, lambda i: self._sent_key(blocks[i]) if i < len(blocks) else None)

    def plan(self, chosen: list[int], picked: list[int] | None = None, pages_picked: list[str] | None = None
             ) -> tuple[list[tuple[int, str, list[int]]], list[int]]:
        """What to draw of the chosen blocks: ([(page number, name, its blocks)] to average,
        the blocks to show as trials). A page picked in the Blocks panel (or when a chart was
        pinned: `picked`, `pages_picked`) shows its average, a block picked on its own its
        trial, and with nothing picked every page's average."""
        picked = self.picked if picked is None else picked
        pages_picked = self.picked_pages if pages_picked is None else pages_picked
        each = self._each_stimulus if self._looks.get("avg_each") else None   # a combined group: by stimulus
        return chartplan.plan(self.shown, chosen, picked, pages_picked, each)

    def _each_stimulus(self, entry: tuple) -> list[tuple]:
        """A combined group's (page number, name, blocks) as one for each stimulus in it."""
        g, name, blocks = entry
        if name not in self._kinds:
            return [entry]
        parts: dict[str, list[int]] = {}
        for i in blocks:
            parts.setdefault(self._stim_label.get(i, name), []).append(i)
        return [(g, f"{name}: {label}", bl) for label, bl in parts.items()] if len(parts) > 1 else [entry]

    def averages(self, chosen: list[int], Y: np.ndarray, averaged: list):
        """[(page number, label, mean, SD, SEM, n blocks)]: each of these pages (as from plan)
        across the chosen blocks (rows of Y)."""
        rows = {i: r for r, i in enumerate(chosen)}
        out = []
        for g, label, blocks in averaged:
            picked = [rows[i] for i in blocks]
            mean, sd, sem, _ = A.mean_spread(Y[picked])
            out.append((g, label, mean, sd, sem, len(picked)))
        return out

    def trial_opacity(self) -> float | None:
        """How solid trials are drawn, 0–1, as set on the Opacity slider; None: automatic."""
        v = int(self._looks.get("trial_opacity", 0) or 0)
        return v / 100 if v > 0 else None

    def average_color(self, g: int) -> QtGui.QColor:
        """Group g's average, as drawn: its color, as solid as the Opacity says (Auto: solid)."""
        c = QtGui.QColor(self.group_color(g))
        if self.trial_opacity() is not None:
            c.setAlpha(int(colors.alpha(self.trial_opacity())))
        return c

    def _opacity_moved(self, v: int) -> None:
        self.opacity_label.setText("Auto" if v == 0 else f"{v}%")
        self._opacity_timer.start()

    def _opacity_set(self) -> None:
        """Keep the Opacity and recolor the charts in place: the groups don't change, so nothing
        is sorted again and no chart is rebuilt (that made the view jump and lag)."""
        self._looks = {**self._looks, "trial_opacity": self.opacity_slider.value()}
        folder = self._folder()
        if folder is not None:
            groupsfile.save(folder, {**groupsfile.load(folder), "trial_opacity": self._looks["trial_opacity"]})
        self.canvas.recolor()

    def trial_colors(self, blocks: list[int]) -> dict[int, QtGui.QColor]:
        """How each of these trials is drawn: in order within its page, by the Trials setting."""
        return chartplan.trial_colors(self.shown, blocks, self.group_color, self._looks["trial_map"] or colors.SOLID,
                                      self.trial_opacity())

    def in_browser_order(self, blocks) -> list[int]:
        """These trials as the Trials browser lists them: group by group, in the groups' order
        (yours, or sorted), each group's trials as listed; any not in a group after, in order.
        Every chart that stacks trials (rows, a y axis by trial) uses this order."""
        listed = dict.fromkeys(b for _, bl in (self.shown or []) for b in bl)
        at = {b: k for k, b in enumerate(listed)}
        return sorted(blocks, key=lambda b: (at.get(b, len(at)), b))

    def group_of(self, i: int) -> int | None:
        return next((g for g, (_, blocks) in enumerate(self.groups) if i in blocks), None)

    def group_blocks(self) -> list[int] | None:
        """The blocks ticked in the Trials list, or None for all of them."""
        return self.picked or None

    def _ticked(self) -> tuple[list[int], list[str]]:
        """(the trials ticked, the groups shown as averages), or ([], []) when everything is: a
        group ticked shows its average of the trials still ticked in it (unticking a trial leaves
        it out of the average, not the average out), as does one whose trials are all ticked; a
        trial ticked on its own, in a group left unticked, shows its trace."""
        blocks, pages = self._highlighted
        if self.blocks_panel.chk_show_hl.isChecked() and (blocks or pages):
            looks = self._only_looks(blocks, pages)    # as Only highlighted would tick, without ticking
            hidden = chartplan.hidden_blocks(self.shown, [p.stem for p in self._paths], looks)
            return chartplan.ticked(self.shown, hidden, looks["hidden_groups"])
        return chartplan.ticked(self.shown, self.hidden_blocks(), self._looks["hidden_groups"])

    def _show_highlighted(self, on: bool) -> None:
        self.groups_changed()

    def _blocks_picked(self, picked: list[int]) -> None:
        """Highlighting in the Trials list: just the trial you're looking at (ticks choose what's
        analyzed)."""
        before = self._highlighted
        self._highlighted = (picked, self.blocks_panel.selected_pages())
        if picked and self.index() not in picked:
            self.current.setValue(picked[0] + 1)
        self.pad_view.highlight_changed()
        if self.blocks_panel.chk_show_hl.isChecked() and self._highlighted != before:
            self.groups_changed()

    def tick_highlighted(self, blocks: list[int], pages: list[str], only: bool) -> None:
        """Tick the highlighted trials and groups; with `only`, untick everything else. A trial
        you unticked stays unticked when just its group is ticked."""
        looks = dict(self._looks)
        stems = {self._paths[i].stem for i in blocks if i < len(self._paths)}
        whole = set(pages)
        if only:
            looks = self._only_looks(blocks, pages)
        else:
            looks["hidden_groups"] = [n for n in looks["hidden_groups"] if n not in whole]
            looks["hidden_trials"] = [s for s in looks["hidden_trials"] if s not in stems]
            looks["shown_trials"] = sorted(set(looks["shown_trials"]) | stems)
        self._looks = looks
        self._save_looks(ticks_only=True)

    def _only_looks(self, blocks: list[int], pages: list[str]) -> dict:
        """The looks with just these trials and groups ticked."""
        stems = {self._paths[i].stem for i in blocks if i < len(self._paths)}
        return {**self._looks, "hidden_groups": [n for n, _ in self.shown if n not in set(pages)],
                "hidden_trials": [s for s in self._looks["hidden_trials"] if s not in stems],
                "shown_trials": sorted(stems)}

    def _block_clicked(self, data) -> None:
        if isinstance(data, tuple) and data[0] in ("block", "avg"):
            self._show_entry(data)

    def select_blocks(self, blocks: list[int]) -> None:
        """Analyze just these blocks, ticking only them (none: tick all of them)."""
        if blocks:
            self.tick_highlighted(sorted(blocks), [], True)
        else:
            self.show_all()

    def show_trial(self, i: int) -> None:
        """Look at block i, highlighted in the Trials list, as Up and Down do (a chart's dot clicked)."""
        here = ("avg", self._avg_shown) if self._avg_shown else ("block", self.index())
        self._highlighted = ([i], [])
        self._show_entry(("block", i))
        self.pad_view.highlight_changed()
        self.blocks_panel.reveal(("block", i), here if here != ("block", i) else None)

    def select_pages(self, names: list[str]) -> None:
        """Show these pages' averages, ticking only them."""
        self.tick_highlighted([], list(names), True)

    def onsets(self, i: int) -> np.ndarray | None:
        """When each stimulus started in block i (s): the first pulse of each train on the
        stimulus channel (exact), or the notes' times (close). None when not grouping."""
        how = self.how()
        b = self.blocks[i] if 0 <= i < len(self.blocks) else None
        if b is None or not how:
            return None
        if how == "notes":
            return A.note_times(b["comments"])
        if how == "sent":                          # as saved: each stimulus's own time 0
            out = []
            for sent in b.get("stimuli") or ():
                try:
                    st, rate = Stimulus.from_dict(sent["settings"]), float(sent["rate"])
                    out.append(float(sent.get("t", 0.0)) + st.onset_samples(rate) / rate)
                except (ValueError, KeyError, TypeError):
                    continue
            return np.array(out)
        y = self.trace(i, how)
        if y is None:
            return None
        sig = self.main.store.memo(self._paths[i], ("as read", how, self.gain_of(how), self._looks["stim_fit"]),
                                   lambda: A.stimulus_signature(y, b["sample_rate"]))
        if sig is not None and sig[0] == "wave":
            # a wave starts where the channel first leaves its middle level
            moved = np.flatnonzero(np.abs(np.nan_to_num(y) - sig[3]) > 0.1 * sig[2])
            return np.array([moved[0] / b["sample_rate"]]) if len(moved) else np.empty(0)
        return A.train_starts(A.stimulus_times(y, b["sample_rate"]))

    def spread(self) -> str:
        """"" (none), "sd" or "sem": the spread shown around averages."""
        return self.spread_box.currentData() or ""

    def spread_changed(self) -> None:
        self.canvas.refresh()

    def groups_changed(self) -> None:
        self.picked, self.picked_pages = self._ticked()
        if self.picked and self.index() not in self.picked:
            self.current.setValue(self.picked[0] + 1)     # the highlighted block is one of them
        self.raw.settings_changed()
        self.pad_view.refresh()

    def events_changed(self) -> None:
        self.canvas.events_changed()
        self.pad_view.spikes_changed()

    # -- the canvas ---------------------------------------------------------------------------
    def chart(self, kind: str):
        """The first chart of this kind on the canvas."""
        return self.canvas.first(kind)

    def show_layout(self, name: str) -> None:
        self.canvas.show_layout(name)

    def layout_changed(self) -> None:
        """Other charts are showing."""
        self.repeats.listen()

    # -- looks ----------------------------------------------------------------------------
    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        self.blocks_panel.preview.apply_theme(mode)   # the Trials list's preview, light or dark too
        self.raw.apply_theme(mode)
        self.canvas.apply_theme(mode)
        self.plot_canvas.apply_theme(mode)
        self.pad_view.apply_theme(mode)
        self.pad_view.refresh()
        self.rail.restyle(mode)
        self.side_min.restyle(mode)
        self._fit_side()
        self.side.restyle(mode)


NO_STIMULUS = "No stimulus found"           # analysis.group_blocks's group of trials without one


def _flexible_label() -> QtWidgets.QLabel:
    """A message that wraps to whatever width is left, rather than setting the window's
    minimum width (one long message made the window 1,150 px wide)."""
    lbl = QtWidgets.QLabel()
    lbl.setWordWrap(True)
    lbl.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
    return lbl
