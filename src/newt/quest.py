"""The getting started quests: a list of objectives, and a ring on the next button to press,
through a piece of work in the app. Each quest is a Level (see _make_levels). Quest 0, Record a real
signal, stands alone: a channel on the DAQ, for a function generator. The other eight are one
ladder on one circuit, cut from what was one long quest so that each ends on something to show:

1 Build and record · 2 Solve R and C · 3 Sweep the current · 4 R from every trial ·
5 How sure are you? · 6 Two more circuits · 7 Is it different? · 8 The whole story

Each later quest opens with a check that what the quests before it made is there (in another file it
may not be). It passes at once when it is; when it isn't, it asks again for the earlier step, or says
which quest makes it.

Along the ladder: a resistor and a capacitor side by side on the Breadboard, fed by an input
   with a 1 MΩ series resistance (a near-constant current, I = V / R_s), probed and recorded;
   the stimulus shown as a current; V_max measured on the flat top of the pulse,
   I_max measured on the channel that recorded the stimulus (not worked out from the Level), and
   τ found by an exponential fitted over the pulse; then R = V_max / I_max and C = τ / R worked out in the DataPad, each checked against the
   part on the board. Each column named in one step: its Name, then its Variable name.
   Then a family of 33 trials from Complex Stimulus: plotted a point per trial, a straight line
   fitted (its slope a second R), the no-current rows filtered out, R's spread shown (a Histogram,
   its bins set by hand), R and C pooled (the table's a group is: all rows (one group)) for their best
   value ± SEM or CI, one Groups chart switched between Bars, Box, Violin and Dots, and V_max
   against I<sub>max</sub> a point per group (the table's Rows: each group). Per trial or per
   group is made in the DataPad, never a chart's setting.
   Then two more circuits, one part changed at a time, on the student's own (objectives only, back
   to earlier steps for how): the resistor doubled, renamed for the new parts and the family recorded
   again (the columns measure it as they are); then the capacitor halved, the doubled resistor kept,
   renamed and recorded a third time. Each stimulus is 1 s of baseline, a 1 s pulse, 1 s of baseline.
   The table's Series (each circuit's name) sorted by and the unnamed pulses filtered out (V_max
   against I<sub>max</sub>, a line for each circuit), R and C grouped by Series on Groups charts with
   one test of the three circuits each (ANOVA or Kruskal–Wallis: p says some differ, the student says
   which). Last, big picture and no statistics: the whole story on one artboard of the Figure Canvas,
   in reading order (the raw traces, a point per trial, the summaries, the circuits compared), then
   exported: the series ends on a finished figure.

Trials recorded before a quest's own recording (another circuit) are asked to be unticked, so a
quest never needs a new file.

The quests ring buttons and say what a step is for; which measure, stretch, axis, curve or
test to choose is left to the student, except quest 1's V_max: a stretch dragged on the flat
top of the pulse, after the charging.

Guidance fades: an action's first time is ringed and explained, its second is an objective and a
reminder, and from its third on the objective alone. Such a step (again(), in _make_levels) holds the
ringed steps it stands for (Step.how), and the callout's Show me brings them back for anyone stuck.

A step is done when the app's state says so, not when its button is clicked, so doing it
another way (dragging a part onto the board, say) counts too. A step whose button is on
another page rings the tab that leads there first. A step with nothing to ring (on your own, or
a thought asked for with the list's button) shows its callout by the list, unfolded.

Nothing is made or run until the quest is offered. While it is on, a 5 Hz timer reads a few
flags; while Acquisition runs, the window is not dimmed and the ring stays still.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
import traceback
from dataclasses import dataclass, field, replace
from typing import Callable

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import breadboard as bb
from . import padmodel as P
from . import simplestimulus as SS
from . import stimunits as SU
from . import style
from .config import valid_inputs
from .breadlayout import hole_xy
from .mainparts import LIVE
from .padcharts import GroupsChart, HistogramChart, ScatterChart
from .padscene import SHOWS as PS_SHOWS
from .stim import Stimulus
from .ranks import done_levels, guides_read, points, rank_name, rank_of, save_done, xp_of

AMBER, NIGHT = "#f5a623", "#1d2330"
# Experience points: a quest gives its own (Level.xp, from ranks.points()) the first time it is finished,
# and a guide whose end quiz is all right gives points().guide; ranks.py works out the points and the rank.

_Flag = QtCore.Qt.WidgetAttribute


@dataclass
class Step:
    obj: int                                    # index into its level's objectives
    done: Callable[[], bool]
    page: str | Callable[[], str] = ""          # the page its button is on (callable: it moves, as a chart opens)
    target: Callable[[], tuple] | None = None   # (widget, QRect in it or None for all of it, round)
    title: str | Callable[[], str] = ""       # rich text: <sub> works
    text: str | Callable[[], str] = ""
    ask: str = ""                               # nothing to press, a thought: the list's button of this name ends it
    zero: Callable[[], list] | None = None      # its number boxes: emptied when it is ringed, so what goes in is typed
    menu: tuple = ()                            # (menu, action) names on the window: marked ● while it is shown
    wipes: bool = False                         # its button undoes work: shown again, its row in the list is ringed instead
    dim: bool = True                            # the window dimmed around its ring; False: left bright, for editing around it
    how: tuple = ()                             # an action met before: the ringed steps it stands for (Show me)
    opens: str = ""                             # said while another tab is in front, on the callout that asks for its page

    def where(self) -> str:
        return self.page() if callable(self.page) else self.page


@dataclass
class Level:
    title: str
    blurb: str                                  # on the card that offers it
    reward: str                                 # on the card when it is done
    objectives: tuple
    steps: list
    start: Callable[[], None] | None = None     # run as it begins: the app put as the quest before leaves it
    empty: Callable[[], list] | None = None     # the number boxes it asks for: emptied as it begins
    help: dict = field(default_factory=dict)    # objective: ((kind, "guide.html#section", what it explains), …)
    key: str = ""                               # its name in ranks.QUESTS: points, saved as finished
    dance: int = 0                              # which of _Party's dances its done card gets (one a quest)
    keeps: tuple = ()                           # its _base values the quests after it go on from (saved when done)

    @property
    def xp(self) -> int:
        """Experience points for finishing it (once): the instructor may change them (ranks.points())."""
        return points().quests.get(self.key, 0)


# The ladder's help, by objective of the whole ladder (each quest takes its own, numbered from 0): the
# guide sections the step needs right then, the idea behind it and how the feature works (just in time:
# a section goes where it is first needed)
_IDLE = ("How to", "recording.html#idea", "Start shows, Record keeps")
_HOLES = ("How to", "breadboard.html#holes", "Holes, strips and rails")
_PARTS = ("How to", "breadboard.html#parts", "Placing and removing parts")
_SIDE = ("Idea", "circuits.html#parallel", "A resistor and a capacitor side by side")
_OHM = ("Idea", "circuits.html#ohm", "Ohm’s law: current, voltage and resistance")
_CURRENT = ("Idea", "circuits.html#current", "Why a big series resistance sends a near-constant current")
_TAU = ("Idea", "circuits.html#tau", "The time constant τ = R C")
_FORMULA = ("How to", "recipes.html#formulas", "Formula columns and Variable names")
_MEASURES = ("How to", "recipes.html#measures", "The measurements, and the stretch you drag")
_TICK = ("How to", "recipes.html#idea", "The DataPad measures the ticked trials")
_COMPLEX = ("How to", "recording.html#stimulating", "Complex Stimulus: segments that change from trial to trial")
_WHICH = ("How to", "recording.html#stimulating", "None, Simple, Complex: which stimulator Start sends")
_SCATTER = ("Idea", "stats-relationships.html#scatter", "Scatter plots: one thing against another")
_PLOT = ("How to", "plots.html#tutorial", "Opening a chart from the DataPad")
_ROWS = ("How to", "recipes.html#rows", "Rows, series and groups")
_CANVAS = ("How to", "plots.html#canvas", "Laying out figures on the Figure Canvas")
# What a tab is for, on the callout that asks for it
PAGE_SAYS = {
    "acq": "You send a stimulus and watch your circuit’s recording here.",
    "simple": "You set the shape and size of a single pulse here.",
    "stim": "You build stimuli that change from trial to trial here.",
    "board": "You build and wire your circuit here.",
    "singleplot": "You make and style one chart here.",
    "analysis": "You measure and compare your trials here.",
    "plotcanvas": "You lay out your charts as a figure here.",
}
LADDER_HELP = {
    0: (("How to", "breadboard.html#idea", "What the Breadboard simulator is"),),
    1: (_PARTS, _HOLES),
    2: (_PARTS,),
    3: (_SIDE,),
    4: (_CURRENT, ("How to", "breadboard.html#settings", "A part’s settings")),
    5: (("How to", "breadboard.html#probes", "Probes, and recording them"),),
    6: (_CURRENT,),
    7: (_TAU, ("How to", "recording.html#stimulating", "Simple Stimulus")),
    8: (_WHICH, ("How to", "breadboard.html#probes", "Record the stimulus too")),
    9: (_IDLE,),
    10: (_TICK,),
    11: (("Idea", "circuits.html#charging", "Why the voltage levels off, and what V<sub>max</sub> is"),
         _MEASURES, ("Idea", "windows.html#levels", "Levels: wait for the flat part"), _FORMULA),
    12: (_CURRENT, _MEASURES, _FORMULA),
    13: (("Idea", "circuits.html#charging", "On the flat top, all the current goes through R"),
         _OHM, _FORMULA),
    14: (_TAU, _MEASURES, ("Idea", "windows.html#timing", "Timings: when the trace gets there")),
    15: (_TAU, _FORMULA, ("How to", "recipes.html#problems", "When a column is blank or wrong")),
    16: (_COMPLEX,), 17: (_COMPLEX,), 18: (_COMPLEX,), 19: (_COMPLEX,),
    20: (_WHICH,),
    21: (_IDLE, ("How to", "recording.html#stimulating", "Each stimulus saved as its own trial")),
    22: (_TICK,),
    23: (_OHM, _SCATTER, _PLOT, ("How to", "plots.html#kinds", "Which chart for which question")),
    24: (_OHM, ("How to", "plots.html#fits", "Fitting curves")),
    25: (("Idea", "plots.html#good", "What makes a good figure"),),
    26: (_OHM, _SCATTER, _PLOT),
    27: (_TAU, _SCATTER, _PLOT),
    28: (_OHM, _ROWS),
    29: (("Idea", "plots.html#spread", "Seeing a spread: histograms, boxes and violins"), _PLOT),
    30: (_ROWS, ("Idea", "plots.html#sure", "SD, SEM and the 95% confidence interval"), _PLOT),
    31: (("Idea", "plots.html#spread", "Seeing a spread: histograms, boxes and violins"),
         ("Idea", "plots.html#sure", "SD, SEM and the 95% confidence interval")),
    32: (("Idea", "plots.html#spread", "Seeing a spread: histograms, boxes and violins"),
         ("Idea", "plots.html#kinds", "Which chart for which question")),
    33: (_ROWS, _SCATTER, _PLOT),
    # done before, in an earlier quest: the guides say how again
    34: (_TAU, ("How to", "breadboard.html#settings", "A part’s settings"), _COMPLEX),
    35: (_IDLE, ("How to", "recording.html#stimulating", "Each stimulus saved as its own trial")),
    36: (_TICK,),
    37: (_TAU, ("How to", "breadboard.html#settings", "A part’s settings"), _COMPLEX),
    38: (_IDLE, ("How to", "recording.html#stimulating", "Each stimulus saved as its own trial")),
    39: (_TICK,),
    40: (_ROWS,),
    41: (_ROWS, _SCATTER),
    42: (("Idea", "stats-groups.html#question", "The question a test asks"),
         ("How to", "stats-groups.html#which", "Which test?")),
    43: (("Idea", "stats-tests.html#misread", "Common mistakes: what a big p doesn’t say"),),
    44: (_CANVAS,),
    45: (_CANVAS, ("Idea", "plots.html#good", "What makes a good figure")),
    46: (_CANVAS,),
}


class Quest(QtCore.QObject):
    moved = QtCore.Signal()                     # the state, the quest or the step changed (the Guide tab's cards)

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self._told: tuple = ()                  # what `moved` last told of
        self.state = "off"                      # "off" | "offer" | "on" | "done"
        self.step = 0
        self.hidden = True                      # the list, folded to a pill (folded at the start)
        self._flags: set[str] = set()           # things seen since the quest began (Start pressed, say)
        self._base: dict = {}                   # how things stood when it began (columns, tests run…)
        self._zeroed: set[int] = set()          # the steps whose boxes have been emptied, this time through
        self._blank: dict = {}                  # emptied boxes still to show blank: {box: the value under it}
        self._tracking = None                   # (the number box ringed, its own keyboard tracking)
        self._go = -1                           # the step whose Next was just pressed
        self._review = None                     # an earlier step (its index) shown again: Back, or its objective clicked
        self._helped: set[int] = set()          # the steps whose Show me was pressed
        self._met = set()                       # the steps shown so far: Back skips any that were done already
        self._runs = 0                          # recordings ended since it began
        self._was_running = False
        self.gained: tuple = (0, "")            # (points, a rank just reached or "") from the quest just finished
        self._tau: tuple = (None, 0.0)          # (the board it was worked out for, its time constant)
        self._key = None                        # the target last ringed
        self._built = False
        self.levels = self._make_levels()
        self.level = 0
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.tick)

    @property
    def lv(self) -> Level:
        return self.levels[self.level]

    @property
    def steps(self) -> list:
        return self.lv.steps

    def _seen(self, flag: str, now: bool) -> bool:
        """True once `now` has been true since the quest began."""
        if now:
            self._flags.add(flag)
        return flag in self._flags

    def _first(self, name: str, value):
        """`value` as it was the first time this was asked, since the quest began."""
        return self._base.setdefault(name, value)

    # -- the steps ---------------------------------------------------------------------
    def _hole(self, hole: str) -> tuple:
        view = self.main.breadboard_page.view
        s, ox, oy = view._scale()
        x, y = hole_xy(hole)
        return view, QtCore.QRect(round(ox + x * s) - 12, round(oy + y * s) - 12, 24, 24), True

    def _make_levels(self) -> list[Level]:
        m = self.main
        bp, tabs = m.breadboard_page, m.tabs
        view = bp.view
        parts = lambda: m.cfg.sim_breadboard.parts
        has = lambda k: next((p for p in parts() if p.kind == k), None)
        placed = lambda k: has(k) is not None
        picked = lambda k: view.tool == k or placed(k)
        row, col = (lambda h: bb.parse_hole(h)[0]), (lambda h: bb.parse_hole(h)[1])
        pend = lambda d: col(view.pending) if view.pending else d
        w = lambda widget: (widget, None, False)

        def span(*ws) -> tuple:
            """One ring round the widgets a step has you use (those shown), so its callout covers none of them."""
            ws = [x for x in ws if x.isVisible()] or list(ws[:1])
            p = ws[0].parentWidget()
            while p is not None and not all(p.isAncestorOf(x) for x in ws):
                p = p.parentWidget()
            r = QtCore.QRect()
            for x in ws:
                r = r.united(QtCore.QRect(x.mapTo(p, QtCore.QPoint(0, 0)), x.size()))
            return p, r, False
        hole = self._hole

        # the holes suggested follow where the parts went
        # the circuit's holes are set by where the input's + end went (row a, any column with room after it):
        # the resistor along row b and the capacitor along row c, 4 columns, a wire from row a there to the − rail
        def vcol() -> int:
            v = has("vin")
            if v is not None:
                return col(v.a)
            return col(view.pending) if view.tool == "vin" and view.pending else 4

        def rcol() -> int:
            return vcol() + 4

        def vin_first_ok(h: str | None) -> bool:     # a fit hole for the input's + end
            return bool(h) and row(h) == "a" and col(h) + 4 <= bb.COLS

        def ok(kind: str) -> bool:              # this part in its holes (either way round)
            p = has(kind)
            if p is None:
                return False
            if kind == "vin":
                return vin_first_ok(p.a) and p.b == f"t-{col(p.a)}"
            return {p.a, p.b} == set(holes_of(kind))

        def holes_of(kind: str) -> tuple:       # (first hole, second hole) it belongs in
            return {"vin": (f"a{vcol()}", f"t-{vcol()}"), "resistor": (f"b{vcol()}", f"b{rcol()}"),
                    "capacitor": (f"c{vcol()}", f"c{rcol()}"), "wire": (f"a{rcol()}", f"t-{rcol()}")}[kind]

        def hole_name(h: str) -> str:           # as the board labels it: "b8", or the top − rail over its column
            return f"the − rail above a{col(h)}" if h.startswith("t-") else h

        def place(o: int, kind: str, name: str, x1: str, x2: str, ends=("one end", "the other end")) -> list:
            """The two ends of a part, each in its hole, named: the step after waits till they're right."""
            said = lambda x: x() if callable(x) else x
            at = lambda i: f"{name}: put {ends[i]} in {hole_name(holes_of(kind)[i])}"
            first_ok = (lambda: vin_first_ok(view.pending)) if kind == "vin" else \
                (lambda: view.pending == holes_of(kind)[0])
            wrong_first = lambda: view.tool == kind and view.pending is not None and not first_ok()
            misplaced = lambda: placed(kind) and not ok(kind)

            def second_target() -> tuple:
                p = has(kind)
                if p is not None:               # placed: ring a hole it should be in and isn't
                    return hole(next((h for h in holes_of(kind) if h not in (p.a, p.b)), holes_of(kind)[1]))
                return hole(holes_of(kind)[1])
            fix = ("Pick Select, then drag its end that's out of place onto the ringed hole (or select the part and "
                   "press Delete to place it again).")
            return [
                S(o, lambda: ok(kind) or misplaced() or (view.tool == kind and first_ok()), "board",
                  lambda: hole(holes_of(kind)[0]),
                  lambda: "Not that hole" if wrong_first() else at(0),
                  lambda: "Press Esc, then click the ringed hole." if wrong_first() else said(x1)),
                S(o, lambda: ok(kind), "board", second_target,
                  lambda: "Move it to the ringed hole" if misplaced() else at(1),
                  lambda: fix if misplaced() else said(x2)),
            ]

        def far() -> str:                       # the resistor's second end: along the row from its first
            r = row(view.pending) if view.pending else "b"
            return f"{r if r in bb.ROWS else 'b'}{min(bb.COLS, pend(vcol()) + 7)}"

        def probe_ok() -> bool:                 # in the input's column, rows a–e: joined to its + end
            p = has("probe")
            try:
                return p is not None and row(p.a) in bb.ROWS[:5] and col(p.a) == vcol()
            except ValueError:
                return False

        def probe_target() -> tuple:
            if bp.probe_input.isVisible():
                return w(bp.probe_input)
            return w(bp.tool_buttons["select"]) if view.tool != "select" else hole(has("probe").a)

        def probe_title() -> str:
            if bp.probe_input.isVisible():
                return "Pick a channel in Records on"
            return "Pick Select" if view.tool != "select" else "Click your probe to select it"

        def probe_text() -> str:
            return ("The probe’s recording appears on this channel in Acquisition." if bp.probe_input.isVisible() else
                    "Its settings open on the right, under Selected part.")

        # the probe's channel, in mV: set once on its strip, every part of Newt shows it so
        def probe_strip():
            ins = {p.input for p in parts() if p.kind == "probe" and p.input}
            return next((s for s in m.strips if hasattr(s, "units") and s.row.ch.physical in ins), None)

        def in_mv() -> bool:
            s = probe_strip()
            return s is not None and s.row.ch.units == "mV" and abs(s.row.ch.scale - 1000) < 1e-6

        def mv_target() -> tuple:
            s = probe_strip()
            if s is None:
                return w(m.btn_add_ch)
            if not s.units.isVisible():
                return w(s)
            # mV sets Per volt itself (channels.py): only a Gain that isn't 1, the box in its place, puts it off
            return w(s.units) if s.row.ch.units != "mV" else w(s.gain if s.gain.isVisible() else s.per_volt)

        def mv_title() -> str:
            s = probe_strip()
            if in_mv():                         # done: says so, not what to open
                return f"{s.row.ch.name} reads in mV"
            if s is None:
                return "Add a channel"
            if not s.units.isVisible():
                return "Point at this channel to open it"
            return "Set its Unit to mV" if s.row.ch.units != "mV" else "Set its Gain to 1"

        def mv_text() -> str:
            s, r = probe_strip(), has("resistor")
            small = f"about {si(10 / RS * r.value, 'V')}" if r is not None and r.value > 0 else "a fraction of a volt"
            return (f"The channel starts in volts, but this voltage will be only {small}."
                    + (" Gain is an amplifier’s: there is none here, so it stays 1."
                       if s is not None and s.row.ch.units == "mV" and not in_mv() else ""))

        def tau() -> float:                     # the circuit's slowest time constant (s); 0 with none
            board = m.cfg.sim_breadboard
            if self._tau[0] is not board:
                try:
                    taus = bb.time_constants(board)
                except ValueError:
                    taus = []
                self._tau = (board, taus[0] if taus else 0.0)
            return self._tau[1]

        S = Step
        volts = lambda x: x / (m.cfg.stim_scale or 1.0)          # a level box's value, in volts at the output
        # 10 V, said in the stimulator's units too when they aren't volts (Setup ▸ Stimulus units)
        in_units = lambda v: (f"{v:g} V" if (m.cfg.stim_units or "V") == "V" and m.cfg.stim_scale == 1 else
                              f"{v * m.cfg.stim_scale:.4g} {m.cfg.stim_units} ({v:g} V)")

        live = lambda: m.mode == LIVE
        own = lambda: m._live_state is not None and m.review_dir == m._live_state[0]   # this session's own trials
        R = S                                   # Start and Record work from a saved trial too

        # the channel to record the stimulus on: not the probe's, the one ticked if any, else one called Stim
        def stim_strip():
            probe = {p.input for p in parts() if p.kind == "probe" and p.input}
            ss = [s for s in m.strips if hasattr(s, "stim") and s.row.ch.physical not in probe]
            return (next((s for s in ss if s.row.ch.physical == m.cfg.stim_monitor), None)
                    or next((s for s in ss if s.row.ch.name == "Stim"), None)
                    or next((s for s in ss if s.row.ch.enabled), None) or (ss[0] if ss else None))

        def stim_on() -> bool:
            s = stim_strip()
            return s is not None and s.row.ch.enabled and m.cfg.stim_monitor == s.row.ch.physical

        def stim_target() -> tuple:
            s = stim_strip()
            if s is None:
                return w(m.btn_add_ch)
            if not s.row.ch.enabled:
                return w(s.on)
            return w(s.stim) if s.stim.isVisible() else w(s)

        def stim_title() -> str:
            s = stim_strip()
            if stim_on():
                return f"{s.row.ch.name} records the stimulus"
            if s is None:
                return "Add a channel"
            if not s.row.ch.enabled:
                return "Switch this channel on"
            return "Tick ⚡ Stimulus" if s.stim.isVisible() else "Point at this channel to open it"

        # the input's series resistance: far above the parts', so it sends a near-constant current
        RS = 1e6
        rs_ok = lambda: has("vin") is not None and abs(has("vin").r_s - RS) <= 0.01 * RS

        def si(v: float, unit: str) -> str:     # 10000, "Ω": "10 kΩ"
            f, pre = next(((f, p) for f, p in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "µ"),
                                               (1e-9, "n")) if abs(v) >= f), (1e-12, "p"))
            return f"{v / f:.3g} {pre}{unit}"

        as_placed = lambda kind: si(bb.DEFAULT_VALUE[kind], bb.UNITS[kind])     # a new part's value: "10 kΩ"

        def rs_text() -> str:                   # why 1 MΩ: so many times the resistor now on the board
            if not bp.r_s.isVisible():
                return "Its settings open on the right, under Selected part."
            r = has("resistor")
            times = (f"{RS / r.value:.3g} times your {si(r.value, 'Ω')} resistor" if r is not None and r.value > 0
                     else "far more than your parts")
            return (f"This resistance (R<sub>s</sub>) is {times}, so it sets almost all of the current: "
                    "I = V / R<sub>s</sub>. Your resistor and capacitor barely change it.")

        def level_text() -> str:                # the current sent, and the voltage that makes across the resistor
            r = has("resistor")
            i = si(10 / RS, "A")
            return (f"{i} through your {si(r.value, 'Ω')} resistor makes about {si(10 / RS * r.value, 'V')}."
                    if r is not None and r.value > 0 else f"10 V over {si(RS, 'Ω')} is {i}.")

        def rs_target() -> tuple:
            if bp.r_s.isVisible():
                return w(bp.r_s)
            return w(bp.tool_buttons["select"]) if view.tool != "select" else hole(has("vin").a)

        def rs_title() -> str:
            if bp.r_s.isVisible():
                return "Set its Series resistance to 1 MΩ"
            return "Pick Select" if view.tool != "select" else "Click the input voltage to select it"

        def not_1s(box) -> str:                 # a time box set to something else: what it reads, and the unit to type
            v = box.value()                     # (a number typed alone into an emptied box is in ms: 1 is 1 ms)
            return (f" It reads {box.text()} now: type the unit with the number, 1000 ms or 1 s."
                    if v > 0 and abs(v - 1000) > 1e-6 else "")

        WIDTH_SAY = "One second gives the capacitor time to charge fully and leaves a flat stretch to measure."

        # the stimulus shown as a current (Setup ▸ Stimulus units), before the pulse is set: its Level is then
        # typed in µA, and Stimulus sent reads in amperes (I is measured on it later)
        def current_from_rs() -> bool:          # a current, worked out with the input's own series resistance
            k, vin = dict(SU.CURRENT).get(m.cfg.stim_units or "V"), has("vin")
            return (k is not None and vin is not None and vin.r_s > 0
                    and abs(m.cfg.stim_scale * vin.r_s * k - 1) < 1e-3)

        def setup_target() -> tuple:            # Setup ▸ Stimulus units… (the menu bar's, when in the window)
            bar = m.menuBar()
            if not bar.isNativeMenuBar() and bar.isVisible():
                return bar, bar.actionGeometry(m.setup_menu.menuAction()), False
            # a Mac's menu bar is outside the window: the window's top edge, under it (not the Level box,
            # which looks like the thing to change)
            return m, QtCore.QRect(m.width() // 2 - 110, 0, 220, 3), False

        # Setup ▸ Stimulus units…, one thing at a time while it is open: tick, units, Import, Done
        def units_at() -> str:
            from .stimunitsdialog import StimUnitsDialog
            d = QtWidgets.QApplication.activeModalWidget()
            if not isinstance(d, StimUnitsDialog):
                return ""
            if not d.convert.isChecked():
                return "tick"
            k, vin = dict(SU.CURRENT).get(d.unit.currentText().strip()), has("vin")
            try:
                scale = d.result_units()[1]
            except Exception:
                return "unit"                   # the formula isn't one yet
            if k is None or "".join(d.formula.text().split()).replace("÷", "/") != "V/R":
                return "unit"
            return "ok" if vin is not None and vin.r_s > 0 and abs(scale * vin.r_s * k - 1) < 1e-3 else "import"

        UNITS_SAY = {
            "": (lambda: "Open Setup ▸ Stimulus units…, in the menu bar at the top of your screen"
                 if m.menuBar().isNativeMenuBar() else "Open Setup ▸ Stimulus units…",
                 lambda: ("Setup is marked ● in the menu bar, above this window. " if m.menuBar().isNativeMenuBar() else "")
                 + "You set the stimulator in volts, but R<sub>s</sub> turns those volts into a current. Here you’ll "
                 "make Newt show the stimulus as that current, in µA."),
            "tick": ("Tick Convert the stimulus",
                     "You can then choose the units."),
            "unit": ("Pick V / R, in µA",
                     "This is Ohm’s law: I = V / R."),
            "import": ("Press Import from breadboard",
                       f"This fills in R with your {si(RS, 'Ω')} series resistance."),
            "ok": ("Press Done", "The stimulus now shows in µA."),
        }

        def units_say(i: int) -> str:
            x = UNITS_SAY[units_at()][i]
            return x() if callable(x) else x

        def again(*how, title=None, text=None) -> Step:
            """An action met before, as an objective with nothing ringed: `how`, its ringed steps, is what
            Show me brings back. The second time, text is a reminder; from the third on it says only
            what the step is for, never how. Neither given: the (one) step's own words."""
            def boxes() -> list:                # the number boxes still to fill, emptied as it begins
                return [b for x in how if x.zero is not None and not x.done() for b in x.zero()]
            return Step(how[0].obj, lambda: all(x.done() for x in how), "", None,
                        how[0].title if title is None else title, how[0].text if text is None else text,
                        zero=boxes if any(x.zero is not None for x in how) else None, how=how)

        def put(kind: str, say: str) -> Callable:       # a part placed without rings: what it's for, or that it's off
            return lambda: (say() if callable(say) else say) + (
                " It isn’t in those holes yet: Show me rings where it goes." if placed(kind) and not ok(kind) else "")

        first = [
            S(0, lambda: m.cfg.backend == "simulated", "acq", lambda: w(m.btn_input_mode),
              "Press Switch to simulated cells", "The breadboard needs no hardware."),
            S(0, lambda: tabs.is_visible("board"), "board"),
            S(0, lambda: not parts(), "board", lambda: w(bp.btn_clear),
              "Start with an empty board",
              lambda: ("Press Clear board: the parts on it go, so you can build your own."
                       if parts() and self._review is None else
                       "You start from an empty board, to build your own circuit on." if self._review is not None else
                       "It’s empty now, ready for your own circuit. Press Next."), wipes=True),
            S(1, lambda: picked("vin"), "board", lambda: w(bp.tool_buttons["vin"]),
              "Pick Input voltage", "This part sends your stimulus into the circuit. You’ll set the stimulus later in "
              "this quest."),
            *place(1, "vin", "Input voltage",
                   lambda: "The five holes a–e in a column are connected, so anything else you put in column "
                           f"{vcol()} joins this end.",
                   "The − rail is ground: the 0 V point that other voltages are measured against.",
                   ends=("the + end", "the − end")),
            # the second part, then the third on: no rings (again)
            again(S(2, lambda: picked("resistor"), "board", lambda: w(bp.tool_buttons["resistor"]), "Pick Resistor"),
                  *place(2, "resistor", "Resistor", lambda: f"Column {vcol()} connects it to the input voltage.",
                         f"A new resistor is {as_placed('resistor')}."),
                  title=lambda: f"Add a resistor from b{vcol()} to b{rcol()}",
                  text=put("resistor", lambda: "Pick it, then click a hole for each end, as you did for the input "
                           f"voltage. Column {vcol()} connects the two. A new resistor is {as_placed('resistor')}.")),
            again(S(3, lambda: picked("capacitor"), "board", lambda: w(bp.tool_buttons["capacitor"]), "Pick Capacitor"),
                  *place(3, "capacitor", "Capacitor", "The same column as the input voltage and the resistor.",
                         "It now shares both columns with the resistor, so the two are in parallel. A new capacitor is "
                         f"{as_placed('capacitor')}."),
                  title=lambda: f"Add a capacitor from c{vcol()} to c{rcol()}",
                  text=put("capacitor", "It shares both columns with the resistor, so the two are in parallel. A new "
                           f"capacitor is {as_placed('capacitor')}.")),
            again(S(3, lambda: picked("wire"), "board", lambda: w(bp.tool_buttons["wire"]), "Pick Wire"),
                  *place(3, "wire", "Wire", "The resistor and the capacitor both end in this column.",
                         "This completes the circuit: current can flow through the resistor or the capacitor to ground."),
                  title=lambda: f"Ground them: a wire from a{rcol()} to {hole_name(f't-{rcol()}')}",
                  text=put("wire", "This completes the circuit: current can flow through the resistor or the capacitor "
                           "to ground.")),
            # after the parts: 1 MΩ then has something to be compared with, the resistor on the board
            S(4, rs_ok, "board", rs_target, rs_title, rs_text),
            again(S(5, lambda: picked("probe"), "board", lambda: w(bp.tool_buttons["probe"]),
              "Pick Probe", "A probe records the voltage where you place it."),
              # anywhere else it records ground (the far column) or nothing joined (rows f–j)
            S(5, probe_ok, "board", lambda: hole(f"d{vcol()}"),
              lambda: "Move the probe to the ringed hole" if placed("probe") else f"Probe: put it in d{vcol()}",
              lambda: ("Where it is, it isn’t joined to the input voltage’s + end, so it won’t see the voltage across your "
                       "parts. Pick Select and drag it onto the ringed hole (or select it and press Delete to place "
                       "it again)." if placed("probe") else
                       f"Column {vcol()} connects it to the resistor and the capacitor, so it records the voltage "
                       "across both.")),
              title=lambda: f"Put a probe in d{vcol()}",
              text=lambda: "A probe records the voltage where you place it: here, across the resistor and the capacitor."
              + (" Where it is now, it isn’t joined to them." if placed("probe") and not probe_ok() else "")),
            S(5, lambda: any(p.kind == "probe" and p.input for p in parts()), "board", probe_target,
              probe_title, probe_text),
            S(5, in_mv, "acq", mv_target, mv_title, mv_text, opens="Your probe’s channel is here."),
            S(6, current_from_rs, "simple", setup_target, lambda: units_say(0), lambda: units_say(1), menu=("setup_menu", "act_stim_units")),
            S(7, lambda: abs(volts(m.simple_page.level.value()) - 10) < 1e-6, "simple",
              lambda: w(m.simple_page.level), lambda: f"Set the pulse’s Amplitude to {in_units(10)}",
              level_text, zero=lambda: [m.simple_page.level]),
            # every quest's stimulus: 1 s of baseline, a 1 s pulse, 1 s of baseline (Complex Stimulus copies it)
            again(S(7, lambda: abs(m.simple_page.width.value() - 1000) < 1e-6, "simple",
              lambda: w(m.simple_page.width), "Set the pulse’s Width to 1000 ms",
              lambda: WIDTH_SAY + not_1s(m.simple_page.width), zero=lambda: [m.simple_page.width]),
            S(7, lambda: abs(m.simple_page.pre.value() - 1000) < 1e-6, "simple",
              lambda: w(m.simple_page.pre), "Set Pre/Post stim to 1000 ms",
              lambda: "This records one second before the pulse and one second after it." + not_1s(m.simple_page.pre),
              zero=lambda: [m.simple_page.pre]),
              title="Set its Width and its Pre/Post stim to 1000 ms each",
              text=lambda: WIDTH_SAY + " Pre/Post stim records as long again before the pulse and after it."
              + (not_1s(m.simple_page.width) and " Width:" + not_1s(m.simple_page.width))
              + (not_1s(m.simple_page.pre) and " Pre/Post stim:" + not_1s(m.simple_page.pre))),
            # Start sends the stimulator picked on the run bar; the quest begins with None picked
            S(8, lambda: m.stim_out is None or m.settings.value("record_stim", "none") == "simple", "acq",
              lambda: w(m.stim_mode_buttons["simple"]), "Pick the Simple stimulus",
              "Each time you press Start, Newt sends the pulse you just set."),
            S(8, stim_on, "acq", stim_target, stim_title,
              "This channel records the stimulus, so every trial shows when it came and how big it was."),
            # old() >= 0: the trials there before this recording are counted now, not after it
            R(9, lambda: old() >= 0 and (m.btn_rec.isChecked() or n_trials() - old() >= 10), "acq",
              lambda: w(m.btn_rec), "Turn Record on", "Newt keeps each recording as a trial."),
            R(9, lambda: self._seen("ran", m.btn_run.isChecked() or n_trials() - old() >= 10), "acq", lambda: w(m.btn_run),
              "Press Start", "Newt sends one pulse, records it, then stops."),
            # Simple Stimulus's single pulse: each Start sends it once, then stops by itself; ten kept
            R(9, lambda: "ran" in self._flags and n_trials() - old() >= 10 and not m.btn_run.isChecked(), "acq",
              lambda: w(m.btn_run),
              lambda: ("Wait for it to stop" if m.btn_run.isChecked() and n_trials() - old() >= 10
                       else "Ten pulses recorded" if n_trials() - old() >= 10
                       else f"Record 10 pulses: {max(0, n_trials() - old())} so far"),
              lambda: ("Ten trials kept." if n_trials() - old() >= 10 else
                       "Watch the capacitor charge during each pulse." + (
                           "" if m.btn_run.isChecked() else
                           " Keep Record on and press Start again until you have ten trials: no two come out exactly "
                           "alike."))),
        ]
        sp, ap = m.simple_page, m.analysis_page
        pv = ap.pad_view
        res = lambda: has("resistor")
        cap = lambda: has("capacitor")

        def typed(v: float, unit: str) -> str:  # as a student types it: 10000, "Ω": "10kOhm"; 1e-6, "F": "1uF"
            return si(v, unit).replace("Ω", "Ohm").replace(" µ", "u").replace(" ", "")

        def board_name() -> str:                # the name for the circuit on the board now: "10 kOhm 1uF"
            r, c = res(), cap()
            return f"{typed(r.value, 'Ω')} {typed(c.value, 'F')}" if r is not None and c is not None else ""

        def names_board(name: str) -> bool:     # the name gives the board's resistor and capacitor (within 2%)
            r, c = res(), cap()
            if r is None or c is None or not name:
                return False
            from .units import symbols
            mult = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "μ": 1e-6, "u": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6}
            got = {u: float(x) * mult[pre] for x, pre, u in
                   re.findall(r"(\d+(?:\.\d+)?)\s*([pnuµμmkM]?)(Ω|F)", symbols(name, unit=True))}
            close = lambda a, b: b != 0 and abs(a / b - 1) < 0.02
            return close(got.get("Ω", 0.0), r.value) and close(got.get("F", 0.0), c.value)

        # the trials of this quest's own recording, and those there before it (another circuit: not for its table)
        n_trials = lambda: len(m.analysis_trials())

        def old() -> int:                       # how many of them were there before
            n = n_trials()
            if "old" not in self._base and not (live() or own()):
                return n                        # an opened file's: they go at Back to Live, so not counted yet
            if live() and n < self._base.get("old", 0):
                self._base["old"] = n           # a new session since, or earlier trials deleted
            return self._first("old", n)

        def stale() -> list[int]:               # earlier trials still ticked
            hid = ap.hidden_trials()
            return [i for i in range(min(old(), len(ap.trials))) if i not in hid]

        def stale_item() -> tuple:              # (the row of the Trials list to untick, what it is)
            tree, left, n0 = ap.trials_panel.tree, set(stale()), old()
            for g in range(tree.topLevelItemCount()):
                head = tree.topLevelItem(g)
                rows = [(it, it.data(0, QtCore.Qt.ItemDataRole.UserRole))
                        for it in (head.child(k) for k in range(head.childCount()))]
                rows = [(it, d[1]) for it, d in rows if isinstance(d, tuple) and d[0] == "trial"]
                mine = [it for it, i in rows if i in left]
                if not mine:
                    continue
                if len(mine) == len(rows) and all(i < n0 for _, i in rows):
                    return head, "group"       # all earlier trials, all ticked: its own box unticks them at once
                return (mine[0], "trial") if head.isExpanded() else (head, "fold")
            return None, ""

        def stale_target() -> tuple:
            tree, item = ap.trials_panel.tree, stale_item()[0]
            if item is None:
                return w(ap.trials_panel)
            if not tree.viewport().rect().intersects(tree.visualItemRect(item)):
                tree.scrollToItem(item)
            return tree.viewport(), tree.visualItemRect(item), False

        stale_title = lambda: {"group": "Untick this group", "trial": "Untick this trial",
                               "fold": "Open this group"}.get(stale_item()[1], "Untick the earlier trials")

        def stale_text() -> str:
            n = len(stale())
            return (f"{n} trial{' from before this recording is' if n == 1 else 's from before this recording are'} "
                    "still ticked. They are of another circuit, so they are not for this table.")

        stale_step = lambda o: S(o, lambda: not stale(), "analysis", stale_target, stale_title, stale_text)

        # DataPad columns that have numbers in them, over the ticked trials
        def nums(c) -> list[float]:
            try:
                return [float(x) for x in pv._included_table().values.get(c.name, ()) if math.isfinite(x)]
            except Exception:
                return []

        cols = lambda *kinds: [c for c in pv.pad.columns if c.kind in kinds]
        is_when = lambda c: c.kind == "measure" and c.key in ("when", "fit")    # a timing or Fit column: not a level
        editing = lambda: getattr(pv, "_editor", None) is not None and pv._editor.isVisible()   # a column's settings open
        # the stimulus is a channel like the probe's: the one made from what was sent, or one that recorded it
        stim_chs = lambda: {P.SENT, ap.stim_channel.currentData() or P.SENT}
        probe_cols = lambda: [c for c in cols("measure") if c.channel not in stim_chs()]
        def plus() -> tuple:
            """+ Column, over the table: where a column is added."""
            return pv.btn_col, None, False

        def head(c) -> tuple:
            """Column c's header on the table (+ while it has none)."""
            if c is None or c not in pv.pad.columns:
                return plus()
            k, hd = pv.pad.columns.index(c) + pv.first_col, pv.header
            return hd.viewport(), QtCore.QRect(hd.sectionViewportPosition(k), 0, hd.sectionSize(k), hd.height()), False

        # each trial's pulses, kept: a trial's segments don't change (asked 5 times a second, for every column)
        def flat_why(sel, over: str = "window") -> str:
            """Why a column's window isn't the flat top of the pulse, where the capacitor has charged
            (4 τ on, 98%): "none" (no window chosen yet), "all" (the charging too), "early", "late" (past the
            pulse's end), "off" (not on the pulse); "" when it is, or when it can't be told."""
            try:
                if over != "row" and sel is not None and sel.is_unset():
                    return "none"                # a new column, before its window is chosen: it measures nothing
                segs, t = pv.src.segments(pv.preview_trial()), tau()
                pulses = [(a, b) for _, a, b, part in segs if abs(float((part or {}).get("level") or 0)) > 0]
                if not pulses or t <= 0:
                    return ""
                if over == "row":
                    return "all"
                win = sel.window({L: (a, b) for L, a, b, _ in segs}, [x[0] for x in segs]) if sel else None
                if win is None or win[1] - win[0] <= 1e-4:
                    return "" if win is None else "off"
                (t0, t1), mid = win, sum(win) / 2
                a, b = next(((a, b) for a, b in pulses if a <= mid <= b), (None, None))
                if a is None:
                    return "off"
                if t0 < a + 0.98 * 4 * t:
                    return "all" if t0 <= a + 1e-3 else "early"
                return "late" if t1 > b + 1e-3 else ""
            except Exception:
                return ""

        # measures that don't give the level the voltage sits at: how it varies, adds up, or when
        not_level = {"p2p", "sd", "area", "absarea", "tmax", "tmin", "when", "fit", "spikes", "rate", "freq"}
        v_cols = lambda: [c for c in probe_cols() if c.key not in not_level]

        def vmax_text() -> str:
            say = ("+ Column ▸ Measure, on the probe’s channel: which measure gives "
                   "the voltage the capacitor settles at, once it has charged?")
            c = next((c for c in reversed(probe_cols()) if c.key in not_level and not is_when(c)), None)
            if c is not None and not v_cols():
                say += (f" Your <code>{c.name}</code> column gives how the voltage varies or adds up, not the "
                        "level it sits at: double-click its header and pick another measure.")
            return say
        flat_cols = lambda: [c for c in v_cols() if not flat_why(c.sel, c.over)]
        v_fix = lambda: next(reversed(v_cols()), None)      # the voltage column to put on the flat top

        def flat_text() -> str:
            c = v_fix()
            bad = flat_why(c.sel, c.over) if c is not None else ""
            why = {"none": "It has nowhere to measure yet. ",
                   "all": "It takes in where the pulse starts, the charging too, so it comes out below V<sub>max</sub>. ",
                   "early": "It starts while the capacitor is still charging. ",
                   "late": "It runs past the pulse’s end, where the capacitor discharges. ",
                   "off": "It isn’t on the pulse. "}.get(bad, "")
            return (("" if editing() else "Double-click its header to open its settings. ") + why
                    + "With its settings open, drag across the flat top on the preview: after the capacitor has "
                    "finished charging, before the pulse ends. Press Done when it’s set.")

        # first a stretch dragged on the preview, then + measures V_max there (a column already off the flat top: fix it)
        dragged_flat = lambda: (pv.quick_sel is not None and pv.quick_sel.is_time()
                                and not pv.quick_sel.is_point() and not flat_why(pv.quick_sel))
        bad_v = lambda: v_fix() if v_fix() is not None and flat_why(v_fix().sel, v_fix().over) else None
        drag_target = lambda: w(pv.preview.glw) if pv.preview.glw.isVisible() else w(pv.preview.btn_fold)
        drag_title = lambda: "Drag across the flat top" if pv.preview.glw.isVisible() else "Open the preview"
        drag_text = ("On the trace above, drag across the flat top: after the capacitor has finished charging, "
                     "before the pulse ends.")
        there_target = lambda: head(bad_v()) if bad_v() is not None and not editing() else plus()
        there_title = lambda: "Only the flat top" if bad_v() is not None else "Measure V<sub>max</sub> there"
        there_text = lambda: flat_text() if bad_v() is not None else vmax_text()

        vmax_col = lambda: next((c for c in reversed(flat_cols()) if c.kind == "measure"),
                                next((c for c in reversed(pv.pad.columns) if c.kind == "measure" and not is_when(c)), None))
        # τ: a Fit column, an exponential giving τ, fitted over segment B (the pulse: where the capacitor charges)
        is_fit = lambda c: c.kind == "measure" and c.key == "fit"
        is_tau_fit = lambda c: is_fit(c) and c.fit == "exp" and c.fit_get == "τ" and not c.fit_x and not c.fit_y
        tau_cols = lambda: [c for c in pv.pad.columns if is_tau_fit(c) and c.channel not in stim_chs() and nums(c)]
        on_b = lambda c: (c.over != "row" and c.sel.first == "B" and c.sel.last == "B" and c.sel.mode == "all")
        off_b = lambda: next((c for c in reversed(tau_cols()) if not on_b(c)), None) \
            if not any(on_b(c) for c in tau_cols()) else None
        tau_col = lambda: next((c for c in reversed(tau_cols()) if on_b(c)), None)
        # a Fit column that isn't an exponential giving τ
        wrong_fit = lambda: None if tau_col() is not None or off_b() is not None else next(
            (c for c in reversed(pv.pad.columns) if is_fit(c) and not is_tau_fit(c)), None)
        # a new column takes the channel of the one picked last: after I_max, the stimulus's
        tau_on_stim = lambda: None if tau_col() is not None or off_b() is not None else next(
            (c for c in reversed(pv.pad.columns) if is_tau_fit(c) and c.channel in stim_chs()), None)
        tau_fix = lambda: off_b() or tau_on_stim() or wrong_fit()
        # the column whose settings are open, if any
        edited = lambda: (pv.pad.columns[pv._editor.k]
                          if editing() and 0 <= pv._editor.k < len(pv.pad.columns) else None)
        # its settings open on the probe's exponential fit, not yet fitted over all of B: click B
        need_b = lambda: (edited() is not None and is_tau_fit(edited()) and not on_b(edited())
                          and edited().channel not in stim_chs())

        def seg_b() -> tuple | None:
            """Segment B on the strip under the preview: a click there fits the column over the pulse."""
            st = pv.preview.strip
            s = next((s for s in st.segs if s[0] == "B"), None)
            if s is None or not st.isVisible():
                return None
            x0, x1 = max(0.0, st._x(s[1])), min(float(st.width()), st._x(s[2]))
            if x1 <= x0:
                return None
            return st, QtCore.QRect(int(x0), 0, int(x1 - x0), st.height()), False

        def tau_target() -> tuple:
            if need_b() and seg_b() is not None:
                return seg_b()
            return head(tau_fix()) if tau_fix() is not None and not editing() else plus()

        def tau_title() -> str:
            if off_b() is not None or need_b():
                return "Click segment B"
            if tau_on_stim() is not None:
                return "Pick the probe’s channel"
            if wrong_fit() is not None:
                return "Fit an exponential"
            return "Find τ"

        def tau_text() -> str:
            if need_b() and off_b() is None:
                return ("Now click B on the strip under the preview: the strip cuts each trial into A (before the pulse), "
                        "B (the pulse, where the capacitor charges) and C (after it). "
                        "The curve is fitted through B’s samples. Press Done when it’s set.")
            if tau_on_stim() is not None:
                c, s_ = tau_on_stim(), probe_strip()
                return ((("" if editing() else "Double-click its header to open its settings. ")
                         + f"Your <code>{c.name}</code> column fits {c.channel}, the stimulus: a new column takes "
                         "the channel of the one picked before it. τ is the capacitor’s: pick the probe’s channel, "
                         f"{s_.row.ch.name if s_ is not None else 'the one your probe records on'}, in its ▾. "
                         "Press Done when it’s set."))
            if wrong_fit() is not None:
                c = wrong_fit()
                return ((("" if editing() else "Double-click its header to open its settings. ")
                         + f"Your <code>{c.name}</code> column fits another curve. The capacitor charges "
                         "exponentially: set Y to the probe’s channel, X to Time, Model to Exponential decay/rise and Gives to time constant (τ). "
                         "Press Done when it’s set."))
            c = off_b()
            if c is None:
                return ("τ, the time constant: how long the capacitor takes to charge 63% of the way (95% by 3 τ, "
                        "99% by 5 τ). Fit it: + Column ▸ Fit ▸ Exponential decay/rise ▸ time constant (τ), "
                        "on the probe’s channel. With its settings open, click B on the strip under the preview: "
                        "the strip cuts each trial into A (before the pulse), B (the pulse, where the capacitor "
                        "charges) and C (after it). Press Done when it’s set.")
            why = ("it fits the whole trial" if c.over == "row" else
                   "it fits only part of B" if c.sel.first == "B" == c.sel.last else
                   "it isn’t fitted over segment B")
            return (("" if editing() else "Double-click its header to open its settings. ")
                    + f"Not yet: {why}. The charging is the pulse, all of it: "
                    "with its settings open, click segment B under the preview. "
                    "Press Done when it’s set.")
        # Formula columns, and the one (if any) whose numbers come out at a part's value
        formulas = lambda: [c for c in cols("formula", "python") if nums(c)]
        value_of = lambda c: sorted(nums(c))[len(nums(c)) // 2]
        prefix = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "μ": 1e-6, "u": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3,
                  "M": 1e6, "G": 1e9}

        def k_of(c) -> float:                   # the column's Unit, as so many Ω or F: "MΩ" 1e6, "µF" 1e-6
            u = (c.unit or "").strip().replace("ohm", "Ω").replace("Ohm", "Ω")
            for base in ("Ω", "F"):
                if u.endswith(base) and u[:-len(base)] in prefix:
                    return prefix[u[:-len(base)]]
            return 1.0

        si_of = lambda c: value_of(c) * k_of(c)  # a formula column's value in Ω or F, by the Unit it was given

        def solved(x, tol: float):
            if x is None or x.value <= 0:
                return None
            return next((c for c in formulas() if abs(si_of(c) / x.value - 1) <= tol), None)

        def off(x, unit: str, tol: float, other=None) -> str:   # what the newest other Formula column gives, if not x
            c = next((c for c in reversed(formulas()) if c is not other), None)
            if c is None or x is None or solved(x, tol) is not None:
                return ""
            v = value_of(c)
            if not (c.unit or "").strip() and any(abs(v * f / x.value - 1) <= tol for f in prefix.values()):
                return (f" Your <code>{c.name}</code> column comes out at {v:.3g}, with no Unit: {v:.3g} what? The "
                        f"part on your board is {si(x.value, unit)}. Give the column its Unit (double-click its "
                        f"header), or work it out in {unit}.")
            return (f" Your <code>{c.name}</code> column comes out at {v:.3g}"
                    + (f" {c.unit.strip()}" if (c.unit or "").strip() else "")
                    + f"; the part on your board is {si(x.value, unit)}. Mind the units.")

        def unit_of(name: str, base: str) -> str:   # a column's unit as the table shows it
            try:
                return pv._included_table().units.get(name, "") or base
            except Exception:
                return base

        r_unit = lambda: ((solved(res(), 0.1).unit or "").strip() if solved(res(), 0.1) is not None else "") or "Ω"
        # the current's Variable name: I_max (a DataPad made before the quest asked for I_max says I: still fine)
        i_name = lambda: "I" if (any(c.name == "I" for c in pv.pad.columns)
                                 and not any(c.name == "I_max" for c in pv.pad.columns)) else "I_max"
        i_col = lambda: next((c for c in pv.pad.columns if c.name == i_name() and nums(c)), None)
        uses_i = lambda c: re.search(r"\b" + i_name() + r"\b", c.expr or "") is not None

        def pulse_i() -> float:                 # the preview trial's pulse, in the stimulus's units
            try:
                lv = [float((part or {}).get("level") or 0) for *_, part in pv.src.segments(pv.preview_trial())]
                return max(lv, key=abs, default=0.0) * (m.cfg.stim_scale or 1.0)
            except Exception:
                return 0.0

        rec_stim = lambda: ap.stim_channel.currentData() or m.monitor_name()   # the session's Stimulus channel

        def i_why() -> str:                     # why the I column isn't the current sent while the pulse is on
            c = i_col()
            if c is None or c.kind != "measure" or is_when(c):
                return "none"
            rec = rec_stim()                    # the channel that recorded the stimulus: what was really sent
            if c.channel == P.SENT:
                return "sent"
            if not rec:
                return "pick"
            if c.channel != rec:
                return "channel"
            if not ap.converts(c.channel):
                return "volts"                  # the stimulus isn't converted: it reads in volts
            want = pulse_i()
            return "" if (abs(value_of(c) / want - 1) <= 0.1 if want else value_of(c) != 0) else "off"

        def i_text() -> str:
            c, why = i_col(), i_why()
            rec = rec_stim() or "the channel that recorded the stimulus"
            t = next((x for x in pv.pad.columns if titled(x, "max current")), None)
            if c is None and t is not None:
                return (f"Your Max Current column’s Variable name is <code>{t.name}</code>; formulas will call it "
                        "<code>I_max</code>. Double-click its header and set it. Press Done when it’s set.")
            if why == "" and titled(c, "max current"):
                return "It measures the current as it was recorded, trial by trial."
            if why == "" and not titled(c, "max current"):
                return ("It measures the current sent. Now its Name, Max Current: what the table and your figures "
                        "show (formulas still call it <code>I_max</code>). Double-click its header if its settings "
                        "are closed. Press Done when it’s set.")
            if why == "pick":
                return ("Under Trials, set Stimulus channel to the channel that recorded the stimulus: it then "
                        "reads in amperes.")
            if why == "sent":
                return (f"Your <code>I_max</code> column measures {P.SENT}: the current you asked for. Pick {rec} in "
                        "its ▾: the stimulus as it was recorded, with each trial. Press Done when it’s set.")
            if why == "channel":
                return (f"Your <code>I_max</code> column measures {c.channel}. Pick {rec} in its ▾: the channel that "
                        "recorded the stimulus. Press Done when it’s set.")
            if why == "volts":
                return (f"{rec} reads in volts: the stimulus isn’t converted. Setup ▸ Stimulus units…: tick Convert "
                        "the stimulus, and it reads in amperes.")
            if why == "off":
                unit = pv._included_table().units.get(c.name, "")
                return (f"Your <code>I_max</code> column comes out at {value_of(c):.3g} {unit}; the pulse sent "
                        f"{pulse_i():.3g} {m.cfg.stim_units}. Measure it while the pulse is on, where the current "
                        "flows. Press Done when it’s set.")
            on = f"{rec_stim()}, the channel that recorded the stimulus" if rec_stim() else rec   # said once, named or not
            return (f"+ Column ▸ Measure, on {on}, "
                    "over the same flat top as V<sub>max</sub>: "
                    "the current sent while the pulse was on, as recorded, not worked out from the Amplitude you typed. Name it "
                    "Max Current, with the Variable name <code>I_max</code>. Press Done when it’s set.")

        titled = lambda c, title: c is not None and c.title.strip().lower() == title   # its Name (any case)
        r_one = lambda: next((c for c in formulas() if uses_i(c) and res() is not None and res().value > 0
                              and abs(si_of(c) / res().value - 1) <= 0.1), None)

        def r_text() -> str:
            c = solved(res(), 0.1)
            hint = (f" Your <code>{c.name}</code> column comes out right, but with a number for the current: use "
                    "<code>I_max</code>, the current you measured." if c is not None and not uses_i(c)
                    else off(res(), "Ω", 0.1))
            return ("+ Column ▸ Formula. Once the capacitor has charged, all of I<sub>max</sub> flows through the resistor, so "
                    "V<sub>max</sub> = I<sub>max</sub> R. Solve for R with <code>V_max</code> and <code>I_max</code>, and give the column "
                    f"its Unit: {unit_of('V_max', 'V')} over {unit_of(i_name(), 'A')} makes what?" + hint + " Press Done when it’s set.")

        # trials to tick: from `since()` on, those still unticked (new trials start unticked)
        def unticked(since) -> list[int]:
            """Also the trials recorded that Analysis hasn't loaded yet (it does as it's shown): they
            come in unticked, so a tick step can't pass from another page before they're there."""
            hid, have = ap.hidden_trials(), len(ap.trials)
            return ([i for i in range(min(since(), have), have) if i in hid]
                    + list(range(max(since(), have), n_trials())))

        def tick_item(since) -> tuple:          # (the row of the Trials list to tick, what it is)
            tree, left = ap.trials_panel.tree, set(unticked(since))
            for g in range(tree.topLevelItemCount()):
                head_ = tree.topLevelItem(g)
                rows = [(it, it.data(0, QtCore.Qt.ItemDataRole.UserRole))
                        for it in (head_.child(k) for k in range(head_.childCount()))]
                rows = [(it, d[1]) for it, d in rows if isinstance(d, tuple) and d[0] == "trial"]
                mine = [it for it, i in rows if i in left]
                if not mine:
                    continue
                if len(mine) == len(rows):
                    return head_, "group"      # none of the group ticked: its own box ticks them all
                return (mine[0], "trial") if head_.isExpanded() else (head_, "fold")
            return None, ""

        # after one or two ticked by hand, the rest in one go: Tick all
        some_ticked = lambda o, since: 0 < len(unticked(since)) < self._first(f"unticked{o}", len(unticked(since)))

        def tick_target(o, since) -> tuple:
            if some_ticked(o, since) and ap.trials_panel.btn_select.isVisible():
                return w(ap.trials_panel.btn_select)
            tree, item = ap.trials_panel.tree, tick_item(since)[0]
            if item is None:
                return w(ap.trials_panel)
            if not tree.viewport().rect().intersects(tree.visualItemRect(item)):
                tree.scrollToItem(item)
            return tree.viewport(), tree.visualItemRect(item), False

        tick_title = lambda o, since: "Now press Tick all" if some_ticked(o, since) else {"group": "Tick this group", "trial": "Tick this trial",
                                    "fold": "Open this group"}.get(tick_item(since)[1], "Tick the new trials")

        def tick_step(o, since, why: str):
            def text() -> str:
                n = len(unticked(since))
                if not n:
                    return "All of them are ticked. " + why
                return f"{n} of your trials {'is' if n == 1 else 'are'} still unticked: new trials start that way. " + why
            return S(o, lambda: not unticked(since), "analysis", lambda: tick_target(o, since),
                     lambda: tick_title(o, since), text)

        # a column's Name (what the table and figures show) and Variable name (what formulas call it): one
        # step, both in its settings, always in that order
        def name_step(o: int, col, title: str, var: str, why: str, also: tuple = (), lead=None):
            named_ok = lambda: col() is not None and col().name in (var, *also)
            titled_ok = lambda: titled(col(), title.lower())

            def text() -> str:
                left = [x for x, ok in (("its Name", titled_ok()), ("its Variable name", named_ok())) if not ok]
                return ((lead() if lead else "") + "In its settings (double-click its header to open them again): Name "
                        + title + ", what "
                        "the table and your figures show; Variable name <code>" + var + "</code>, what formulas "
                        "call it. " + why + (f" Still to set: {' and '.join(left)}." if left and col() else "")
                        + " Press Done when it’s set.")
            return S(o, lambda: named_ok() and titled_ok() and not editing(), "analysis", lambda: head(col()),
                     f"Name it {title}, <code>{var}</code>", text)

        def beside(col, part, what: str):
            """A solved column's value, said beside the part it measures (`lead` of its name_step)."""
            def say() -> str:
                c, x = col(), part()
                if c is None or x is None or not nums(c):
                    return ""
                unit = bb.UNITS[x.kind]
                return f"It comes out at {si(si_of(c), unit)}; the {what} on your board is {si(x.value, unit)}. "
            return say

        vmax_named = lambda: next((c for c in flat_cols() if c.name == "V_max"), None) or vmax_col()

        first += [
            S(10, lambda: tabs.is_visible("analysis"), "analysis"),
            stale_step(10),
            tick_step(10, old, "The DataPad measures the ticked ones."),
            S(11, lambda: bool(flat_cols()) or dragged_flat(), "analysis", drag_target, drag_title, drag_text),
            S(11, lambda: bool(flat_cols()) and not editing(), "analysis", there_target, there_title, there_text),
            name_step(11, vmax_named, "Max Voltage", "V_max", "The next steps use it."),
            again(S(12, lambda: i_why() == "" and titled(i_col(), "max current") and not editing(), "analysis",
              lambda: head(i_col() or next((c for c in pv.pad.columns if titled(c, "max current")), None)),
              "Add a column for I<sub>max</sub>", i_text),
              text=lambda: i_text() if i_col() is not None
              or any(titled(c, "max current") for c in pv.pad.columns) else
              f"The current sent while the pulse was on, measured on {rec_stim() or 'the channel that recorded the stimulus'} "
              "over the same flat top as V<sub>max</sub>. Name it Max Current, with the Variable name <code>I_max</code>."),
            # R straight after its two ingredients, then τ and C: each formula follows what it is made of
            S(13, lambda: r_one() is not None and not editing(), "analysis", lambda: head(solved(res(), 0.1)),
              "Add a Formula column for R", r_text),
            again(name_step(13, r_one, "Resistance", "R", "The formula for C calls your resistance by this name.",
                            lead=beside(r_one, res, "resistor")),
                  text=lambda: beside(r_one, res, "resistor")() + "The formula for C calls it <code>R</code>."),
            S(14, lambda: tau_col() is not None and not editing(), "analysis", tau_target, tau_title, tau_text),
            again(name_step(14, tau_col, "Time Constant", "τ",
                      "Type tau and it becomes τ. The formula for C calls it by this name.", also=("tau",)),
                  text="Type tau and it becomes τ."),
            again(S(15, lambda: solved(cap(), 0.2) is not None and not editing(), "analysis", lambda: plus(),
              "Add a Formula column for C",
              lambda: "+ Column ▸ Formula. τ is R times C. Solve for C with <code>τ</code> and your R "
                      "column’s Variable name, and give the column its Unit: "
                      f"{unit_of(getattr(tau_col(), 'name', 'τ'), 's')} over {r_unit()} makes what?"
                      + off(cap(), "F", 0.2, solved(res(), 0.1)) + " Press Done when it’s set."),
            name_step(15, lambda: solved(cap(), 0.2), "Capacitance", "C", "Your later steps call it by this name.",
                      lead=beside(lambda: solved(cap(), 0.2), cap, "capacitor")),
              title="Solve for C, in a column named Capacitance, <code>C</code>",
              text=lambda: beside(lambda: solved(cap(), 0.2), cap, "capacitor")() + "τ is R times C. Write the formula with "
              "your columns’ Variable names, and work out its Unit." + off(cap(), "F", 0.2, solved(res(), 0.1))),
        ]

        # -- a family of steps from Complex Stimulus: −5 V to +5 V, 11 trials (1 V apart), 3 of each ---------------
        spg, tr = m.complex_page, m.protocol_runner
        cstim = lambda: spg._stimulus()
        kinds = lambda: [q.get("kind") for q in cstim().parts]
        near = lambda x, y: abs(float(x) - float(y)) <= max(0.01, 1e-3 * abs(float(y)))   # ms
        fam = lambda: self._first("fam", n_trials())      # trials there before the family

        def build_text() -> str:
            k = kinds()
            if k[:len(k)] != ["base", "step", "base"][:len(k)] or len(k) > 3:
                return ("Not yet in that order: pick a segment on the picture and Delete it, then + Add segment "
                        "again. A new segment goes after the one picked.")
            return ["+ Add segment ▸ Baseline: the level the recording starts at, before the step.",
                    "Pick A, then + Add segment ▸ Step: one level held for its whole length, the current you inject.",
                    "Pick B, then + Add segment ▸ Baseline: the recording goes on after the step ends."][min(len(k), 2)]

        def off_simple() -> str:                # which segment isn't timed as Simple Stimulus's pulse
            q = cstim().parts
            if len(q) != 3:
                return "the segments"
            bad = [L for L, part, want in (("A", q[0], sp.pre.value()), ("B", q[1], sp.width.value()),
                                           ("C", q[2], sp.post.value())) if not near(part.get("dur", 0), want)]
            return " and ".join(bad) if len(bad) < 3 else "A, B and C"

        def levels() -> list[float]:            # B's level in each trial, in volts
            try:
                s = cstim()
                return [float(s.at_trial(t).parts[1]["level"]) for t in range(spg.n_trials.value())]
            except Exception:
                return []

        def family_ok() -> bool:
            v = levels()
            return (len(v) == 11 and abs(v[0] + 5) < 0.02 and abs(v[-1] - 5) < 0.02
                    and all(b > a for a, b in zip(v, v[1:])))

        every_row = lambda c, x, tol: (x is not None and x.value > 0 and len(nums(c)) > 1
                                       and all(abs(v * k_of(c) / x.value - 1) <= tol for v in nums(c)))
        r_all = lambda: next((c for c in formulas() if uses_i(c) and every_row(c, res(), 0.1)), None)
        c_all = lambda: next((c for c in formulas() if every_row(c, cap(), 0.2)), None)
        # R and C: the right size, or else the column named for it a few objectives back (its numbers can
        # stray past the tolerance once more trials are in: the no-current rows, till they are filtered out)
        mine = lambda name: next((c for c in reversed(formulas()) if c.name == name), None)
        r_col = lambda: r_all() or solved(res(), 0.1) or mine("R")
        c_col = lambda: c_all() or solved(cap(), 0.2) or mine("C")

        def menu_btn(text: str) -> tuple:       # Single Plot's Quick charts ▾ or Active charts ▾ (the pair in view):
            b = next((b for b in one.findChildren(QtWidgets.QPushButton)   # charts open there; the chart list is never on screen
                      if b.text() == text and b.isVisible()), None)
            return w(b) if b is not None else w(one)

        def scatter_of(y, by: str = ""):        # the Scatter of column y and I_max (either on X), in the chart list, or None:
            col = y()                           # a point per trial, or (by "group") per group of the table
            name = col if isinstance(col, str) else getattr(col, "name", None)
            return next((ch for ch in ap.chart_list.charts() if name is not None and isinstance(ch, ScatterChart)
                         and ((ch.xs.currentData() == i_name() and name in ch.columns.ticked())     # either way round:
                              or (ch.xs.currentData() == name and i_name() in ch.columns.ticked()))  # which goes on X is theirs
                         and (json.loads(ch.group).get("by") if ch.group else "") == by), None)

        plotted = lambda y: scatter_of(y) is not None

        def name_of(y):                         # a column (a Formula column, or its name) as the DataPad names it
            col = y()
            return col if isinstance(col, str) else getattr(col, "name", None)

        # every trial one estimate: a Groups chart plotted while the DataPad combined All rows pools them
        pooled = lambda ch: isinstance(ch, GroupsChart) and bool(ch.group) and json.loads(ch.group).get("by") == P.ALL_ROWS

        def spread_shown(y) -> bool:            # its spread: a Histogram of it (Auto bins too), or pooled as a box, violin or dots
            name = name_of(y)                   # (once seen: the same chart may then become the bars of the next step)
            return name is not None and self._seen(f"spread:{name}", any(
                (isinstance(ch, HistogramChart) and ch.xs.currentData() == name and isinstance(ch.bin_spec(), tuple))
                or (pooled(ch) and name in ch.columns.ticked() and ch.show_as.currentData() in ("box", "violin", "dots"))
                for ch in ap.chart_list.charts()))

        def sure_shown(y) -> bool:              # its mean, ± how sure of it: the SEM or the 95% CI (the SD is its spread)
            name = name_of(y)
            return name is not None and any(
                pooled(ch) and name in ch.columns.ticked()
                and ch.show_as.currentData() and ch.error.currentData() in ("sem", "ci95")
                for ch in ap.chart_list.charts())

        # rows where no current flowed: V_max and I_max are both noise there, so R = V_max / I_max is noise over noise
        def near_zero() -> int:
            try:
                i = [abs(float(v)) for v in pv._included_table().values.get(i_name(), ()) if math.isfinite(v)]
            except Exception:
                return 0
            top = max(i, default=0.0)
            return sum(1 for v in i if v < 0.05 * top) if top > 0 else 0

        def negatives_gone() -> bool:           # the family sent negative currents, and none are left in the table
            try:
                i = [float(v) for v in pv._included_table().values.get(i_name(), ()) if math.isfinite(v)]
            except Exception:
                return False
            return bool(i) and any(v < 0 for v in levels()) and not any(v < 0 for v in i)

        def zero_text() -> str:
            k = near_zero()
            say = ((f"{k} of your rows have next to no current. " if k else "Those rows are out of the table now. ")
                   + "What is R = V<sub>max</sub> / I<sub>max</sub> worth where I<sub>max</sub> is 0? Filter: show "
                   "only the rows you can trust. Nothing is deleted, and every chart follows the rows the table shows.")
            if negatives_gone():                # passes, but says so: half the family gone for nothing
                say += (" Your filter leaves out the negative currents too, though those rows are as good as the "
                        "positive ones: Ohm’s law holds both ways. To keep them, filter on the current’s size: a "
                        "Formula column of <code>abs(I_max)</code> gives it without its sign.")
            return say

        asked = lambda name: lambda: f"ask:{name}" in self._flags      # a thought: the list's button pressed
        WHICH = "I can say which"

        def c_test_text() -> str:
            return test_text("C") + "You changed the capacitor in your third circuit only. What should p be?"

        def which_text() -> str:                # one test of three groups: p says some differ, not which
            return ("One test of all three circuits: a small p says at least one circuit differs from the others, "
                    "not which. Look at your Groups charts of R and C: which circuit differs in each, and is it the "
                    "one whose part you changed?")

        cb = lambda: pv.pad.combine
        grouped = lambda by: cb()["show"] != "trials" and cb()["by"] == by     # the table shows groups made so
        all_rows = lambda: grouped(P.ALL_ROWS)

        # -- a Groups chart of R or C shown as bars, a box, a violin and dots: the ways seen, kept
        def groups_of_rc() -> list:
            names = {name_of(r_col), name_of(c_col)} - {None}
            return [ch for ch in ap.chart_list.charts() if isinstance(ch, GroupsChart) and names & set(ch.columns.ticked())]

        def shows_seen() -> set[str]:           # the ways one chart was shown, since this step began (asked only then)
            seen: dict[int, set] = {}
            for ch in groups_of_rc():
                if ch.show_as.currentData():
                    self._flags.add(f"show:{id(ch)}:{ch.show_as.currentData()}")
            for f in self._flags:
                if f.startswith("show:"):
                    _, cid, how = f.split(":")
                    seen.setdefault(int(cid), set()).add(how)
            ch = show_chart()                   # the one in focus, else the one changed most
            return seen.get(id(ch), set()) if ch is not None else max(seen.values(), key=len, default=set())

        def show_chart():                       # the Groups chart of R or C in focus, or None
            ch = one.focus_chart
            return ch if ch in groups_of_rc() else None

        def show_target() -> tuple:
            ch = show_chart()
            if ch is None:
                return menu_btn("Active charts")
            if not ch.show_as.isVisible():
                k = next((i for i in range(one.right.count()) if one.right.tabText(i) == "Data"), 0)
                return one.right.tabBar(), one.right.tabBar().tabRect(k), False
            return w(ch.show_as)

        def show_title() -> str:
            ch = show_chart()
            if ch is None:
                return "Bring back a Groups chart of R or C"
            return "Change its Show as" if ch.show_as.isVisible() else "Open its Data tab"

        def show_text() -> str:
            seen = [PS_SHOWS[k] for k in PS_SHOWS if k in shows_seen()]
            say = ("The same estimates, drawn other ways: on one chart, try three of Bars, Box, Violin and Dots. "
                   + (f"Seen so far: {', '.join(seen)}. " if seen else "")
                   + "Which shows where most of them fall? Which shows every trial? Which hides how many there are?")
            if show_chart() is None:
                say = "Active charts ▾: pick your Groups chart of R or C to open it here. " + say
            return say

        hist_of = lambda y: name_of(y) is not None and any(
            isinstance(ch, HistogramChart) and ch.xs.currentData() == name_of(y)
            and isinstance(ch.bin_spec(), tuple) and ch.bin_spec()[0] != "auto"     # its bins set by the student
            for ch in ap.chart_list.charts())

        # -- the V_max figure made readable: its Figure tab, labels, a look, no key, lines at zero ------
        one = ap.single_plot
        pc = ap.figure_canvas
        # trials there before the second family: counted once the new circuit is named (its recording begins), so
        # any recorded before that, under the old name, aren't its
        fam2 = lambda: self._first("fam2", n_trials())
        fam3 = lambda: self._first("fam3", n_trials())       # … and the third (counted once it is named)
        by_series = lambda: grouped("series")
        unnamed = lambda: any(pv.src.series(r.trial) == P.NO_SERIES for r in pv.tab.rows)

        def r_target() -> tuple:                # the resistor's Resistance box, once it's selected
            if bp.ohms.isVisible():
                return w(bp.ohms)
            return w(bp.tool_buttons["select"]) if view.tool != "select" else hole(res().a)

        def series_head() -> tuple:             # the DataPad table's Series heading
            hd = pv.header
            return hd, QtCore.QRect(hd.sectionViewportPosition(1), 0, hd.sectionSize(1), hd.height()), False

        def rb_chart(col: str):                 # a Groups chart of this column, one group per series (circuit)
            return next((ch for ch in ap.chart_list.charts() if isinstance(ch, GroupsChart) and ch.group
                         and json.loads(ch.group).get("by") == "series" and col in ch.columns.ticked()), None)

        def tested(col: str):                   # that chart, with a test run on it
            ch = rb_chart(col)
            return ch if ch is not None and ch.test.currentData() and ch.show_as.currentData() \
                and (ch.scene or {}).get("notes") else None

        def test_target(col: str) -> tuple:     # its Show as (none is picked for you), then its Test
            ch = rb_chart(col)
            return setting(ch, ch.test if ch.show_as.currentData() else ch.show_as) if ch is not None \
                else w(pv.btn_plot)

        def test_text(col: str) -> str:
            ch = rb_chart(col)
            if ch is not None and not ch.show_as.currentData():
                return "In its settings, Show as: a bar, box or violin for each circuit. Then a Test. "
            return ("In its settings, pick a Test. With three circuits it tests them all at once: a t-test becomes "
                    "a one-way ANOVA (means), Mann–Whitney U a Kruskal–Wallis test (ranks). ")

        def comparing(q) -> bool:               # a Canvas figure of the circuits compared
            name = (q.data or {}).get("chart")
            ch = next((c for c in ap.chart_list.charts() if getattr(c, "name", None) == name), None) if name else None
            return ch is not None and (ch is scatter_of(lambda: "V_max", "group") or ch in (rb_chart("R"), rb_chart("C")))
        canvas_charts = lambda: [q for q in pc.panels if q.spec.get("kind") != "image"]

        def rank(q) -> int | None:              # a Canvas figure: 0 raw traces, 1 a point per trial, 2 a summary
            name = (q.data or {}).get("chart")
            ch = next((c for c in ap.chart_list.charts() if getattr(c, "name", None) == name), None) if name else None
            if ch is None:
                return None
            if isinstance(ch, (GroupsChart, HistogramChart)) or (isinstance(ch, ScatterChart) and ch.group):
                return 2
            return 1 if isinstance(ch, ScatterChart) else 0

        sent = lambda r: any(rank(q) == r for q in canvas_charts())

        def reading(a) -> list:                 # an artboard's figures in reading order: rows top to bottom, each left to right
            rows: list = []                     # [the row's lowest bottom, its figures]
            for q in sorted(pc.contents(a), key=lambda q: q.sceneBoundingRect().top()):
                r = q.sceneBoundingRect()
                if rows and r.center().y() < rows[-1][0]:
                    rows[-1][0] = max(rows[-1][0], r.bottom())
                    rows[-1][1].append(q)
                else:
                    rows.append([r.bottom(), [q]])
            return [q for _, row in rows for q in sorted(row, key=lambda q: q.sceneBoundingRect().left())]

        def whole_story(a) -> bool:             # raw → per trial → summaries, in reading order, the circuits compared
            figs = reading(a)
            ranks = [rank(q) for q in figs]
            return (len(ranks) >= 4 and None not in ranks and ranks == sorted(ranks) and ranks[0] == 0
                    and 1 in ranks and sum(1 for q in figs if comparing(q)) >= 2)

        laid_out = lambda: any(whole_story(a) for a in pc.artboards())

        def layout_text() -> str:
            a = max(pc.artboards(), key=lambda a: len(pc.contents(a)), default=None)
            figs = reading(a) if a is not None else []
            word = lambda q: ("compared" if comparing(q) else
                              {0: "raw", 1: "per trial", 2: "summary"}.get(rank(q), "?"))
            now = (" Now, in reading order: " + " → ".join(word(q) for q in figs) + ".") if figs else ""
            return ("Drag every figure into the artboard, in reading order, rows top to bottom and each row left to "
                    "right: the raw traces first, then a point per trial, then the summaries and your three circuits "
                    "compared. A reader follows the data from what you recorded to what you concluded." + now)

        vfig = lambda: scatter_of(lambda: "V_max")
        vlook = lambda: getattr(vfig(), "look", {}) or {}

        # -- a line fitted through V_max against I_max (Single Plot's Fit tab): its slope is R --------
        def fit_set() -> bool:
            look = vlook()
            return look.get("fit") == "line" or (look.get("fit") == "poly" and int(look.get("fit_degree") or 1) == 1)

        not_vfig = lambda: vfig() is None or one.focus_chart is not vfig()
        on_fit = lambda: one.right.tabText(one.right.currentIndex()) == "Fit"

        def fit_target() -> tuple:
            if not_vfig():
                return menu_btn("Active charts")
            if not on_fit():
                k = next((i for i in range(one.right.count()) if one.right.tabText(i) == "Fit"), 0)
                return one.right.tabBar(), one.right.tabBar().tabRect(k), False
            return w(one.fit)

        on_figure = lambda: one.right.tabText(one.right.currentIndex()) == "Style"

        def style_target() -> tuple:
            if not_vfig():
                return menu_btn("Active charts")
            if not on_figure():
                k = next((i for i in range(one.right.count()) if one.right.tabText(i) == "Style"), 0)
                return one.right.tabBar(), one.right.tabBar().tabRect(k), False
            return w(one.btn_style_menu)

        style_title = lambda: ("Open your V<sub>max</sub> chart here" if not_vfig() else
                               "Make it readable, then save its style")
        style_text = lambda: ("Single Plot shows another chart. Active charts ▾: pick your V<sub>max</sub> against "
                              "I<sub>max</sub> chart to open it here." if not_vfig() else
                              "In its Data and Style tabs: what would a reader need to follow it without the DataPad? "
                              "Then ⋯ ▸ Save style… keeps its look under a name, for your other figures.")

        fit_title = lambda: ("Open your V<sub>max</sub> chart here" if not_vfig() else
                             "Open its Fit tab" if not on_fit() and not fit_set() else "Fit a straight line")

        def fit_text() -> str:
            if not_vfig():
                return ("Single Plot shows another chart. Active charts ▾: pick your V<sub>max</sub> against "
                        "I<sub>max</sub> chart to open it here.")
            say = ("Pick the Model for a straight line. Ohm’s law says V = I R: with I<sub>max</sub> on X, what does "
                   "the slope stand for? The Fit tab gives it ± its standard error, in "
                   f"{unit_of('V_max', 'V')} per {unit_of(i_name(), 'A')}: what unit is that? Compare it with your "
                   "R column. Which estimate leans less on the trials with next to no current?")
            if fit_set() and vfig().xs.currentData() != i_name():
                say += " Your X is V<sub>max</sub>, so this slope is I over V: what is R, then?"
            return say

        # -- the spread of R: what to say of a Groups chart that splits it, and the histogram's bins ------
        def spread_text() -> str:
            say = ("Every trial left is one estimate of one resistor: where do most of them fall, and how far do "
                   "the rest stray? Plot a chart that shows how one column’s values spread, over all of them at once.")
            if any(isinstance(ch, GroupsChart) and not pooled(ch) and name_of(r_col) in ch.columns.ticked()
                   for ch in ap.chart_list.charts()):
                say += (" Your Groups chart splits R by the Trials list’s groups. For all of them at once here, a "
                        "chart that counts the values in bins.")
            return say

        hist_chart = lambda y: next((ch for ch in ap.chart_list.charts() if isinstance(ch, HistogramChart)
                                     and name_of(y) is not None and ch.xs.currentData() == name_of(y)), None)

        def chart_tab() -> tuple:               # Single Plot's Chart tab: the chart's own settings
            k = next((i for i in range(one.right.count()) if one.right.tabText(i) == "Data"), 0)
            return one.right.tabBar(), one.right.tabBar().tabRect(k), False

        def setting(ch, box) -> tuple:          # a box in a chart's settings: the chart opened here, its Chart tab, the box
            if ch is None:
                return w(pv.btn_plot)
            if one.focus_chart is not ch:
                return menu_btn("Active charts")
            return w(box) if box.isVisible() else chart_tab()

        # a chart's settings are in Single Plot: a step finished there moves there once its chart is made
        follows = lambda chart: (lambda: "singleplot" if chart() is not None else "analysis")
        pooled_of = lambda y: next((ch for ch in reversed(list(ap.chart_list.charts()))
                                    if pooled(ch) and name_of(y) in ch.columns.ticked()), None)

        def sure_target(y) -> tuple:            # the pooled chart's Show as (each shows a mean), then its Error bar
            ch = pooled_of(y)
            return setting(ch, ch.error if ch.show_as.currentData() else ch.show_as) \
                if ch is not None else w(pv.btn_plot)

        def sure_text(y, say: str) -> str:
            ch = pooled_of(y)
            if ch is None:
                return say + " Plot a Groups chart of it from the grouped table."
            if not ch.show_as.currentData():
                return say + " In its settings, choose how to Show it."
            return say + " Which Error bar says how far the true mean could be from yours?"

        def hist_target() -> tuple:             # Bins, and the box it asks for (how many, the width or the edges)
            ch = hist_chart(r_col)
            if ch is None:
                return w(pv.btn_plot)
            t = setting(ch, ch.bins)
            return span(ch.bins, ch.nbins, ch.bin, ch.edges) if t[0] is ch.bins else t

        # -- the second resistor, against the first; then the second capacitor, against the first
        r_first = lambda: self._first("r_first", res().value if res() is not None else 0.0)
        r_ratio = lambda: res().value / r_first() if res() is not None and r_first() > 0 else 1.0
        c_first = lambda: self._first("c_first", cap().value if cap() is not None else 0.0)
        c_ratio = lambda: cap().value / c_first() if cap() is not None and c_first() > 0 else 1.0
        doubled = lambda: 1.9 <= r_ratio() <= 2.1

        first += [
            S(16, lambda: tabs.is_visible("stim"), "stim"),
            S(16, lambda: kinds()[:1] == ["base"], "stim", lambda: w(spg.btn_add), "Add a Baseline", build_text),
            again(S(16, lambda: kinds()[:2] == ["base", "step"], "stim", lambda: w(spg.btn_add), "Add a Step after it",
              build_text),
            S(16, lambda: kinds() == ["base", "step", "base"], "stim", lambda: w(spg.btn_add),
              "Add a Baseline after the step", build_text),
              title="Now a Step, then another Baseline",
              text=lambda: build_text() if kinds() != ["base", "step", "base"][:len(kinds())] else
              "The step is the current you inject; the recording goes on after it ends."),
            S(17, lambda: off_simple() == "", "stim", lambda: span(spg.picture, spg.panel), "Give A, B and C the pulse’s timing",
              lambda: "A, B and C are timed as Simple Stimulus’s pulse: every trial lines up with the ones you "
                      "measured." if off_simple() == "" else f"Not yet: {off_simple()}. Simple Stimulus sent "
                      f"{sp.pre.value():g} ms before the pulse (its Pre/Post stim), the pulse for "
                      f"{sp.width.value():g} ms, and "
                      f"{sp.post.value():g} ms after it: give A, B and C those lengths, so every trial lines up with "
                      "the ones you measured. "
                      "Click a segment on the picture to set it."),
            S(18, lambda: spg.n_trials.value() == 11, "stim", lambda: w(spg.n_trials), "Make 11 step sizes",
              "How many: 11. Complex Stimulus calls each different stimulus of the family a trial: here, one for each "
              "step size."),
            S(18, family_ok, "stim", lambda: span(spg.picture, spg.panel),
              lambda: f"Run B from {in_units(-5)} to {in_units(5)}",
              lambda: f"Trial 1 at the bottom, trial 11 at the top, evenly spaced. Click B on the picture, pick "
              f"From–to beside Level, then put {in_units(-5)} in First trial and {in_units(5)} in Last trial."),
            S(19, lambda: tr.repeats.value() == 3, "stim", lambda: w(tr.repeats), "Repeat each 3 times",
              "Three recordings of each size, 33 in all, so each size has a spread to see."),
            R(19, lambda: names_board(m.trial_label), "acq", lambda: w(m.trials_panel.label_box),
              lambda: f"Name the series {board_name()}",
              lambda: f"Type <code>{board_name()}</code> in Series name, above Trials, for the circuit these trials "
                      "go through (Ohm becomes Ω, u becomes µ). Every trial recorded from now on takes the name, and the "
                      "DataPad makes each name a series: a second circuit, named for its parts, is then a series of its own."),
            again(R(20, lambda: fam() >= 0 and (m.stim_out is None or m.settings.value("record_stim", "none") == "complex"),
              "acq", lambda: w(m.stim_mode_buttons["complex"]), "Pick the Complex stimulus",
              "Start then runs Complex Stimulus’s trials."),
              title="Make Start send your family",
              text="You picked the Simple stimulus on the run bar last time. This family is a Complex one."),
            again(R(21, lambda: fam() >= 0 and (m.btn_rec.isChecked() or n_trials() - fam() >= 33), "acq",
              lambda: w(m.btn_rec), "Turn Record on",
              "Each stimulus is kept as a trial of its own."),
            R(21, lambda: self._seen("family", tr.running or n_trials() - fam() >= 33), "acq", lambda: w(m.btn_run), "Press Start",
              "It runs all 33 trials."),
            # all 33 in: stopped part way, the family is short of step sizes (Start runs it again)
            R(21, lambda: "family" in self._flags and n_trials() - fam() >= 33 and not tr.running
              and not m.btn_run.isChecked(), "acq",
              lambda: w(m.run_plan) if tr.running else w(m.btn_run),
              lambda: ("Let all 33 go out" if tr.running else "Press Stop" if m.btn_run.isChecked()
                       else "All 33 recorded" if n_trials() - fam() >= 33
                       else f"Stopped at {max(0, n_trials() - fam())} of 33"),
              lambda: ("The run bar counts them." if tr.running else "The family is in: Stop ends the run."
                       if m.btn_run.isChecked() else "Newt stopped once the last trial was in."
                       if n_trials() - fam() >= 33 else
                       "Some step sizes never went out. Press Start, Record on, to run the family again.")),
              title="Record all 33 trials",
              text=lambda: "Each stimulus kept as a trial of its own, recorded as you recorded your ten pulses. "
              f"{max(0, n_trials() - fam())} of 33 so far."
              + (" The family is in: stop the run." if n_trials() - fam() >= 33 and m.btn_run.isChecked() else
                 " It stopped early, so some step sizes never went out: run the family again."
                 if "family" in self._flags and not tr.running and n_trials() - fam() < 33 else "")),
            S(22, lambda: tabs.is_visible("analysis"), "analysis"),
            again(tick_step(22, fam, "Tick the family’s: your columns then measure every trial, with no new work. Your ten single "
                      "pulses can stay ticked: the same circuit, at a bigger current."),
                  title="Tick the new family",
                  text="New trials start unticked. Your columns then measure every trial, with no new work. Your ten "
                  "single pulses can stay ticked: the same circuit, at a bigger current."),
            S(23, lambda: plotted(lambda: "V_max"), "analysis", lambda: w(pv.btn_plot),
              "Plot V<sub>max</sub> against I<sub>max</sub>", "Plot, a point for each trial. What should it look like, if the "
              "resistor obeys Ohm’s law?"),
            # a straight line through it: its slope is a second estimate of R, from every trial at once
            S(24, fit_set, "singleplot", fit_target, fit_title, fit_text),
            # readable is theirs to judge: saving its look as a style ends it, a look for their other figures too
            S(25, lambda: type(one).styles_saved > self._first("styles_saved", type(one).styles_saved), "singleplot",
              style_target, style_title, style_text, dim=False),
            again(S(26, lambda: plotted(r_col), "analysis", lambda: w(pv.btn_plot), "Plot R against I<sub>max</sub>",
              "Does the resistance depend on the current?")),
            again(S(27, lambda: plotted(c_col), "analysis", lambda: w(pv.btn_plot), "Plot C against I<sub>max</sub>",
              "And the capacitance? If some points are off, look at which ones: what is different about them?")),
            # -- summing up: every trial an estimate of one resistor and one capacitor ----------------
            S(28, lambda: near_zero() == 0 and len(nums(i_col())) >= 10 if i_col() else False, "analysis",
              lambda: w(pv.btn_filter), "Leave out the rows with no current", zero_text),
            again(S(29, lambda: spread_shown(r_col), "analysis", lambda: w(pv.btn_plot), "Show how your R values spread",
              spread_text)),
            S(29, lambda: hist_of(r_col), follows(lambda: hist_chart(r_col)), hist_target,
              lambda: "Set its bins yourself" if hist_chart(r_col) is not None else "Plot a Histogram of R",
              "Its bins start on Auto: in its settings, Bins: a number of them, a width, or your own edges. Does the "
              "shape change with them? With too few bins, what do you lose? With too many?"),
            S(30, lambda: cb()["show"] != "trials", "analysis", lambda: w(pv.rows_show), "Show the groups",
              "Over the table, Rows: each group. The table then shows each column’s mean and its spread, "
              "a row for each group in place of a row per trial."),
            S(30, all_rows, "analysis", lambda: w(pv.rows_by), "Make every row one group",
              "Then a group is: all rows (one group). The table becomes one row, each column’s mean and its spread over "
              "every trial left. A chart plotted now pools them too."),
            S(30, lambda: sure_shown(r_col), follows(lambda: pooled_of(r_col)), lambda: sure_target(r_col),
              "Show your best R, and how sure of it you are",
              lambda: sure_text(r_col, "Your best guess at R is the mean of your estimates.")),
            again(S(31, lambda: spread_shown(c_col), lambda: "singleplot" if pooled_of(c_col) is not None
              and hist_chart(c_col) is None else "analysis",
              lambda: setting(pooled_of(c_col), pooled_of(c_col).show_as) if pooled_of(c_col) is not None
              and hist_chart(c_col) is None else w(pv.btn_plot), "Show how your C values spread",
              "Now the capacitor: do the estimates of C spread more than those of R, or less? Why might they?")),
            again(S(31, lambda: sure_shown(c_col), follows(lambda: pooled_of(c_col)), lambda: sure_target(c_col),
              "Show your best C, and how sure of it you are",
              lambda: sure_text(c_col, "Your best C, with the error bar that says how sure of it you can be.")),
              text="One chart, as you made for R."),
            # -- the same numbers, other charts: a chart's type changed, a histogram, a point per group --------
            S(32, lambda: len(shows_seen()) >= 3, "singleplot", show_target, show_title, show_text),
            again(S(33, lambda: grouped("group"), "analysis",
              lambda: w(pv.rows_by) if cb()["show"] != "trials" else w(pv.rows_show),
              "Group the rows by stimulus",
              "Over the table, Rows: each group, and a group is: each Stimulus in each Series. The table then shows "
              "each step size’s mean and spread, one row each, where it showed one row per trial. Try each trial "
              "and its group too: the trials, with their mean under them."),
              text="One row for each step size, with its mean and spread, where the table had one row for everything. "
              "Try each trial and its group too: the trials, with their mean under them."),
            again(S(33, lambda: scatter_of(lambda: "V_max", "group") is not None, "analysis", lambda: w(pv.btn_plot),
              "Plot V<sub>max</sub> against I<sub>max</sub>, a point per group",
              "Plot from the grouped table: one point per step size, ± its spread. Put it beside your plot of a "
              "point per trial: what does each show that the other hides?")),
            # -- a second resistor: the family again, then the two compared, with a test of each difference ----
            # Done once already, so no pointing the way: what to do, and the quest that did it (its help says how).
            # one part at a time: twice the resistor (τ doubles; the 1 s pulse still charges it), then half the
            # capacitor with the new resistor kept
            S(34, doubled, "", None,
              lambda: "On your own: double the resistor",
              lambda: (f"Give the resistor twice its {si(r_first(), 'Ω')}: {si(2 * r_first(), 'Ω')}, and leave "
                       "everything else as it is. You set a part’s value in Build and record, when you gave the "
                       "source its series resistance."
                       + (f" It is {si(res().value, 'Ω')} now." if res() is not None and abs(r_ratio() - 1) > 0.02
                          else ""))),
            S(34, lambda: names_board(m.trial_label),
              "", None, "On your own: name the series for the new circuit",
              "As you named the first family, for the parts on the board now, before you record: each trial keeps "
              "the name it was recorded under. You named the first family in Sweep the current."),
            R(35, lambda: n_trials() - fam2() >= 33 and not tr.running and not m.btn_run.isChecked(), "", None,
              "On your own: record the same family",
              lambda: f"The same 33 trials, through the new circuit, each kept: {max(0, n_trials() - fam2())} of 33 so "
                      "far, as you recorded the first family in Sweep the current."),
            S(36, lambda: not unticked(fam2), "", None, "On your own: tick the new family",
              "Your columns then measure the new trials as they did the first: nothing to build again."),
            # the third circuit: the capacitor halved, the doubled resistor kept
            S(37, lambda: 0.48 <= c_ratio() <= 0.52 and doubled(), "", None,
              lambda: "Keep the resistor" if not doubled() else "On your own: halve the capacitor",
              lambda: (f"Leave the resistor at {si(2 * r_first(), 'Ω')}: change one part at a time." if not doubled()
                       else f"Give the capacitor half its {si(c_first(), 'F')}: {si(c_first() / 2, 'F')}, and leave "
                       "everything else as it is, as you changed the resistor."
                       + (f" It is {si(cap().value, 'F')} now." if cap() is not None and abs(c_ratio() - 1) > 0.02
                          else ""))),
            S(37, lambda: names_board(m.trial_label),
              "", None, "On your own: name the series for the third circuit",
              "For the parts on the board now, before you record: a third series."),
            R(38, lambda: n_trials() - fam3() >= 33 and not tr.running and not m.btn_run.isChecked(), "", None,
              "On your own: record the family a third time",
              lambda: f"The same 33 trials, through the third circuit, each kept: {max(0, n_trials() - fam3())} of "
                      "33 so far."),
            S(39, lambda: not unticked(fam3), "", None, "On your own: tick the third family",
              "Your columns measure it as they did the others."),
            # -- new from here (series, comparing them, tests): what is new is ringed, what isn't is an objective --
            again(S(40, lambda: cb()["show"] == "trials", "analysis", lambda: w(pv.rows_show), "Back to a row per trial",
              "Over the table, Rows: each trial."), text=""),
            S(40, lambda: bool(pv.sort_by) and pv.sort_by[0][0] == pv.SORT_SERIES, "analysis", series_head,
              "A series for each circuit, a group for each step",
              "The table’s Series is the Series name you typed for each circuit, Stimulus its step size: each circuit is a "
              "series, its steps the groups in it. Right-click Series ▸ Sort ascending, so each circuit’s trials sit "
              "together."),
            again(S(40, lambda: not unnamed(), "analysis", lambda: w(pv.btn_filter), "Leave out the trials with no name",
              f"Your first pulses were recorded before you typed a Series name: their Series is {P.NO_SERIES}. Filter ▸ "
              f"Series ≠ {P.NO_SERIES} (add it to the filter you have), so each series is one circuit."),
              text=f"Your first pulses were recorded before you typed a Series name: their Series is {P.NO_SERIES}. Add that to "
              "the filter you have, so each series is one circuit."),
            again(S(41, lambda: grouped("group"), "analysis", lambda: w(pv.rows_show) if cb()["show"] == "trials"
              else w(pv.rows_by), "A point per group again",
              "Over the table, Rows: each group, and a group is: each Stimulus in each Series."),
              text="The table grouped as before: each stimulus in each series."),
            S(41, lambda: one.focus_chart is not None and one.focus_chart is scatter_of(lambda: "V_max", "group"),
              "singleplot", lambda: menu_btn("Active charts"), "See all three circuits in one figure",
              "Active charts ▾: your V<sub>max</sub> against I<sub>max</sub>, a point per group. It follows the table: "
              "a line for each circuit now. Which lines are steeper, and by how much should they be?"),
            again(S(42, by_series, "analysis", lambda: w(pv.rows_by), "Group by Series",
              "Over the table, a group is: each Series (stimuli pooled). One row for each circuit, every trial of it "
              "pooled."),
              title="One row for each circuit", text="Every trial of a circuit pooled, whatever its stimulus."),
            again(S(42, lambda: rb_chart("R") is not None, "analysis", lambda: w(pv.btn_plot), "Plot R for each circuit",
              "Plot a Groups chart of R from the grouped table: a group for each circuit."),
              text="A Groups chart, a group for each circuit."),
            S(42, lambda: tested("R") is not None, follows(lambda: rb_chart("R")), lambda: test_target("R"),
              "Is R different? Test it",
              lambda: test_text("R") + "Does p say the resistors differ? Does that match the parts you put on the "
                                       "board?"),
            again(S(43, lambda: rb_chart("C") is not None, "analysis", lambda: w(pv.btn_plot), "And C? Plot it too",
              "The same for C: a Groups chart of C from the grouped table."), text=""),
            again(S(43, lambda: tested("C") is not None, follows(lambda: rb_chart("C")), lambda: test_target("C"),
              "Test C too", c_test_text),
              text="You changed the capacitor in your third circuit only. What should p be?"),
            # one test of three groups says that some differ, not which: the student reads the charts for it
            S(43, asked(WHICH), follows(lambda: rb_chart("C")),
              lambda: w(self.log.ask), "Which circuit differs?", which_text, ask=WHICH),
            # -- the whole story: every figure of the series on one artboard of the Figure Canvas, then exported --
            # Big picture, no statistics: what was recorded, what was measured, what the three circuits showed.
            S(44, lambda: sent(0), "singleplot", lambda: menu_btn("Quick charts"), "Send a figure of the raw traces",
              "Quick charts ▸ Response shows the trials you recorded, every circuit, here in Single Plot. Send to "
              "Canvas: the Figure Canvas lays your figures out together, as a page of a paper or a poster. What you "
              "send is kept as it looks now."),
            again(S(44, lambda: sent(0) and sent(1) and sent(2), "singleplot", lambda: menu_btn("Active charts"),
              lambda: "Send a summary figure too" if sent(1) else "Send a point per trial, and a summary",
              lambda: ("Active charts ▾: your Groups chart, a Histogram or the point per group. Open it here and Send "
                       "to Canvas." if sent(1) else
                       "Active charts ▾: open your V<sub>max</sub> against I<sub>max</sub>, a point per trial, here and "
                       "Send to Canvas. Then a summary: your Groups chart, a Histogram or the point per group.")),
              text=lambda: ("Your Groups chart, a Histogram or the point per group." if sent(1) else
                            "Your V<sub>max</sub> against I<sub>max</sub>, a point per trial. Then a summary: your Groups chart, a "
                            "Histogram or the point per group.")),
            again(S(44, lambda: sum(1 for q in canvas_charts() if comparing(q)) >= 2, "singleplot",
              lambda: menu_btn("Active charts"), "Send the three circuits compared",
              "Active charts ▾: your V<sub>max</sub> against I<sub>max</sub> with a line for each circuit, and your "
              "Groups charts of R and C for each circuit. Open each here and Send to Canvas."),
              text="Two or more of them: V<sub>max</sub> against I<sub>max</sub> with a line for each circuit, and R and C for "
              "each circuit."),
            S(45, laid_out, "plotcanvas", lambda: w(pc.view), "The whole story, in reading order", layout_text),
            S(46, lambda: pc.boards_exported > self._first("boards_exported", pc.boards_exported), "plotcanvas",
              lambda: w(pc.btn_export), "Export the finished figure",
              "Click the artboard’s dashed edge to pick it, then Export ▸ The picked artboard…: the file is that artboard alone, at its size."),
        ]

        def one_pulse() -> None:
            """Build and record sends one stimulus: Simple Stimulus at its defaults (a single pulse),
            keeping the buffer before and after. Simple on the run bar saves each pulse as a trial that
            starts the buffer ahead of it, as Complex Stimulus's do, so the single pulses sit where the
            family's steps do. None is picked on the run bar and no channel is ticked ⚡ Stimulus:
            the student picks Simple and ticks one."""
            keep = {k: sp.values()[k] for k in ("before", "after")}
            sp.halt()
            sp._set_values({**SS.DEFAULTS, **keep})
            sp._changed()
            if not m.btn_run.isChecked():
                m.set_record_stim("none")
            if m.cfg.stim_monitor and not m.btn_run.isChecked() and not m.recorder.recording:
                m._stim_monitor_moved("")

        def from_build() -> None:
            """Solve R and C measures Build and record's pulses: the trials there before them, as that
            quest counted them. Not played here, or a count past the trials there now (another file):
            0, every trial there is this circuit's."""
            n, v = n_trials(), self._carry().get("old")
            self._base["old"] = v if isinstance(v, int) and 0 <= v <= n else 0

        def no_family() -> None:
            """Sweep the current builds its family from nothing: Complex Stimulus with no segments yet,
            one trial, one of each (left alone while it runs)."""
            if not tr.running:
                m.set_stimulus(Stimulus(shape="segments", parts=[]))
                spg.n_trials.setValue(1)
                tr.repeats.setValue(1)
                spg.refresh()

        # -- the eight quests: the steps above, cut by objective ----------------------------------------
        objectives = (
            "Open an empty Breadboard", "Place an input voltage", "Add a resistor",
            "Add a capacitor beside it, and ground them", "Give the input voltage a series resistance", "Probe them",
            "Show the stimulus as a current", "Set the pulse", "Pick the Simple stimulus, and a channel for it",
            "Record ten pulses",                                                                            # 0–9
            "Tick your trials", "Measure V<sub>max</sub>", "Measure I<sub>max</sub>", "Solve for R", "Find τ",
            "Solve for C",                                                                                  # 10–15
            "Build baseline, step, baseline", "Give A, B and C the pulse’s timing", "Make a family of 11",
            "Repeat each 3 times, and name it", "Pick the Complex stimulus", "Record the family",
            "Tick the family",                                                                              # 16–22
            "Plot V<sub>max</sub> against I<sub>max</sub>", "Fit a line: its slope is R",
            "Make the figure readable", "Plot R against I<sub>max</sub>", "Plot C against I<sub>max</sub>",
            "The rows you can’t trust",                                                                     # 23–28
            "Show how R spreads", "Show your best R, and how sure", "The same for C",
            "Show it other ways", "A point per trial, a point per group",                                   # 29–33
            "Double the resistor, and rename", "Record the family again", "Tick the new family",            # 34–36
            "Halve the capacitor, and rename", "Record the family a third time", "Tick the third family",   # 37–39
            "A series for each circuit", "See all three circuits in one figure",                            # 40–41
            "Is R different?", "Is C different?",                                                           # 42–43
            "Send your figures to the Canvas", "Lay out the whole story", "Export it")                      # 44–46
        of = lambda o: [st for st in first if st.obj == o]      # an objective's steps, to ask for again

        def need(ok, title: str, text: str, pad: bool = False) -> Step:
            """What an earlier quest made, missing (another file, say), with no one button that makes it:
            nothing to ring, the quest that makes it named. pad: it reads the DataPad's table, worked out
            only while the DataPad is shown, so the DataPad is opened first, and once passed it stays passed
            (the table read on another page later can't take it back)."""
            if not pad:
                return S(0, ok, "", None, title, text)
            ready = lambda: not pv._stale       # the table worked out (said nothing of till then)
            return S(0, lambda: self._seen(f"need:{title}", ready() and ok()), "analysis", None,
                     lambda: title if ready() else "", lambda: text if ready() else "")

        # the family: what the quests after Sweep the current go on from (checked first, so a quest without it
        # says so, not ring a step that can't work yet)
        family = need(lambda: i_col() is not None and len(nums(i_col())) >= 20, "First: your family",
                      "This quest goes on from the 33 trials Sweep the current recorded. Finish that quest first, or "
                      "open the file you recorded them in, with the family ticked.", pad=True)

        def three_series() -> bool:             # the ticked trials come from three named circuits, or more
            hid = ap.hidden_trials()
            return len({pv.src.series(i) for i in range(len(ap.trials)) if i not in hid} - {P.NO_SERIES}) >= 3
        all3 = need(three_series, "First: your three circuits",
                    "This quest goes on from the three circuits Two more circuits recorded, each a series of its "
                    "own. Finish that quest first, or open the file you recorded them in, with every family ticked.")

        def quest(key: str, title: str, blurb: str, reward: str, a: int, b: int, lead: tuple = (), **kw) -> Level:
            """Objectives a to b − 1 of the ladder, numbered from 0. `lead`: checks first, under its first
            objective, that what the quests before made is there (each passes at once when it is)."""
            steps = [replace(st, obj=0) for st in lead] + [replace(st, obj=st.obj - a) for st in first
                                                           if a <= st.obj < b]
            return Level(title, blurb, reward, objectives[a:b], steps, key=key,
                         help={o - a: h for o, h in LADDER_HELP.items() if a <= o < b}, **kw)

        # -- quest 0: a channel on the real DAQ, for a function generator's output. On its own: nothing on
        # the ladder needs it, and it needs the DAQ plugged in, so the series' badge doesn't count it -----
        on_daq = lambda: m.cfg.backend not in ("simulated", "audio")

        def fg_strip():                         # the channel added in this quest (every input in use: the last one)
            ss = [s for s in m.strips if hasattr(s, "units")]
            had = self._first("fg_had", [s.row.ch.physical for s in ss])
            new = [s for s in ss if s.row.ch.physical not in had]
            return new[-1] if new else ss[-1] if ss and len(ss) >= len(valid_inputs(m.cfg)) else None

        def fg_named() -> bool:
            s = fg_strip()
            return s is not None and bool(s.row.ch.name.strip()) and \
                s.row.ch.name != self._first("fg_name", s.row.ch.name)

        def fg_part(part: str) -> tuple:        # a control on its strip, or the strip while it is folded
            s = fg_strip()
            if s is None:
                return w(m.btn_add_ch)
            x = getattr(s, part)
            return w(x if x.isVisible() else s)

        def fg_title(part: str, say) -> str:
            s = fg_strip()
            if s is None:
                return "Add a channel"
            return say(s.row.ch) if getattr(s, part).isVisible() else "Point at this channel to open it"

        def fg_wiring() -> str:
            s = fg_strip()
            at = s.row.ch.physical if s is not None else "ai0"
            shield = f"ai{int(at[2:]) + 4}" if m.cfg.terminal_config == "DIFF" and at[2:].isdigit() else "AI GND"
            return ("Set the function generator to a sine wave, 10 Hz, 2 V peak to peak. Run a BNC cable from its output to "
                    f"{at} on the DAQ: the center goes to {at} and the shield to {shield}. If you plug it in somewhere "
                    "else, pick that input here. Keep the output within ±10 V, the most the DAQ can measure.")

        got = lambda: n_trials() - old() >= 1
        zero_steps = [
            S(0, on_daq, "acq", lambda: setup_target() if m.cfg.backend == "audio" else w(m.btn_input_mode),
              lambda: ("Newt is reading the DAQ" if on_daq() else "Pick the NI DAQ in Setup ▸ Input device"
                       if m.cfg.backend == "audio" else "Press Switch to live recording mode"),
              "Plug the DAQ into the computer’s USB port. Newt then reads its real inputs, not the simulated cells."),
            S(1, lambda: fg_strip() is not None, "acq", lambda: w(m.btn_add_ch), "Press + Add channel",
              "A channel is one input Newt records. The new one takes the first free input on the DAQ."),
            S(1, fg_named, "acq", lambda: fg_part("name"),
              lambda: fg_title("name", lambda ch: f"{ch.name} is ready" if fg_named() else f"Rename {ch.name}"),
              "Give it a short name that says what it records, such as Generator, and press Enter."),
            S(2, lambda: fg_strip() is not None, "acq", lambda: fg_part("input"),
              lambda: fg_title("input", lambda ch: f"Plug the function generator into {ch.physical}"), fg_wiring),
            S(3, lambda: m.stim_out is None or m.settings.value("record_stim", "none") == "none", "acq",
              lambda: w(m.stim_mode_buttons["none"]), "Pick None for the stimulus",
              "The function generator makes the signal, so Newt only has to record."),
            S(3, lambda: m.btn_run.isChecked(), "acq", lambda: w(m.btn_run),
              lambda: "Find your sine wave" if m.btn_run.isChecked() else "Press Start",
              lambda: ("Turn the generator’s amplitude and frequency and watch the trace follow. Window, at the bottom right, "
                       "sets how many seconds you see. If the trace is flat, check the cable and that the generator’s output is "
                       "on. A channel with nothing plugged in can show noise or a faint copy of your signal: ignore it, or "
                       "switch it off." if m.btn_run.isChecked() else
                       "Newt shows the signal live. Nothing is saved yet.")),
            S(4, lambda: old() >= 0 and (m.btn_rec.isChecked() or got()), "acq", lambda: w(m.btn_rec),
              "Turn Record on", "Start shows the signal; Record keeps it as a trial."),
            again(S(4, lambda: m.btn_run.isChecked() or got(), "acq", lambda: w(m.btn_run), "Press Start",
              "Newt records until you press Stop."),
            S(4, lambda: got() and not m.btn_run.isChecked(), "acq", lambda: w(m.btn_run),
              lambda: "Trial recorded" if got() and not m.btn_run.isChecked() else "Press Stop after a few seconds",
              lambda: ("It is in the Trials list on the left. Record stays on until you click it."
                       if got() and not m.btn_run.isChecked() else "Stopping ends the trial and keeps it.")),
              title="Record a few seconds, then stop",
              text="Stopping ends the trial and keeps it, in the Trials list on the left."),
        ]

        def just_watch() -> None:
            """Quest 0 starts with no stimulus and Record off (left alone while it runs)."""
            if not m.btn_run.isChecked():
                m.set_record_stim("none")
                m.btn_rec.setChecked(False)

        zero = Level("Record a real signal",
                     "Open a channel on the DAQ, plug in a function generator,<br>watch its signal live, and record it.",
                     "You opened a channel, connected a function generator to it, and recorded its signal.",
                     ("Switch to live recording", "Add a channel and name it", "Plug in the function generator",
                      "Watch the signal live", "Record a trial"),
                     zero_steps, key="channel", start=just_watch, dance=0,
                     help={1: (("How to", "recording.html#tutorial", "Setting up the channels"),),
                           2: (("How to", "signal-size.html#wiring", "Getting the signal into the DAQ cleanly"),),
                           3: (_IDLE, ("Idea", "sampling.html#nyquist", "How fast to sample")),
                           4: (_IDLE,)})

        return [
            zero,
            quest("circuit", "Build and record",
                  "Build a resistor and a capacitor side by side on the breadboard, fed a near-constant current,<br>"
                  "probe them, and record what a pulse does.",
                  "You built a circuit, fed it a near-constant current through a 1 MΩ series resistance, probed it, "
                  "and recorded ten pulses.",
                  0, 10, start=one_pulse, keeps=("old",), dance=0),
            quest("measure", "Solve R and C",
                  "Measure V<sub>max</sub> and I<sub>max</sub> on your ten pulses in the DataPad and work out R;<br>"
                  "then find τ, and work out C.",
                  "You measured V<sub>max</sub>, the current you sent and τ, and worked out R and C, each close to the "
                  "part on your board.",
                  10, 16, (need(lambda: n_trials() >= 10 and res() is not None and cap() is not None,
                                "First: your ten pulses",
                                "This quest measures the ten pulses Build and record kept, through the circuit still "
                                "on the board. Finish that quest first, or open the file you recorded them in."),),
                  start=from_build, dance=1),
            quest("sweep", "Sweep the current",
                  "One current gave you one R. Is it the same R at other currents?<br>"
                  "Build a family of 11 current steps in Complex Stimulus, three of each, and record all 33.",
                  "You built a family of current steps, named it for your circuit, and recorded 33 trials.",
                  16, 23, (need(lambda: r_col() is not None and c_col() is not None, "First: your R and C columns",
                                "The family is measured by the columns Solve R and C made in the DataPad. Finish that "
                                "quest first, or open the file you made them in.", pad=True),),
                  start=no_family, dance=2),
            quest("fit", "R from every trial",
                  "Plot V<sub>max</sub> against I<sub>max</sub>, fit a line whose slope is R, make the figure "
                  "readable,<br>and sort out the rows you can’t trust.",
                  "You fitted a line through every trial (its slope a second R, ± its standard error), saved a style "
                  "for your figures, plotted R and C against the current, and left out the rows with no current.",
                  23, 29, (family,), dance=3),
            quest("sure", "How sure are you?",
                  "Show how your estimates of R and C spread, give your best value of each with how sure of it you "
                  "can be,<br>and draw them other ways, a point per trial and a point per group.",
                  "You showed how R and C spread, gave your best R and C, each with an error bar that says how sure "
                  "of it you can be, and drew the same numbers several ways, a point per trial and a point per group.",
                  29, 34, (family, *of(28)[:1]), dance=4),
            quest("second", "Two more circuits",
                  "Double the resistor and record the family again; then halve the capacitor and record it a third "
                  "time,<br>and see all three circuits in one figure.",
                  "You changed one part at a time, recorded the family through each new circuit, and plotted all "
                  "three circuits in one figure, a line each.",
                  34, 42, (family, *of(18), *of(19)[:1]), dance=5),
            quest("compare", "Is it different?",
                  "Test whether R and C differ between your three circuits.",
                  "You tested R and C across three circuits, and asked what p does and doesn’t say.",
                  42, 44, (all3,), dance=6),
            quest("story", "The whole story",
                  "Lay out every figure of the series on one artboard, from the raw traces to the three circuits "
                  "compared,<br>and export the finished figure.",
                  "You told the whole story in one figure, from the traces you recorded to the three circuits compared, "
                  "and exported it: the series ends on a finished figure.",
                  44, 47, (all3, need(lambda: rb_chart("R") is not None and rb_chart("C") is not None,
                                      "First: R and C for each circuit",
                                      "This quest lays out the figures Is it different? made: a Groups chart of R and "
                                      "one of C, a group for each circuit. Finish that quest first, or open the file "
                                      "you made them in.")),
                  dance=7),
        ]

    # -- starting and stopping ---------------------------------------------------------
    def _build(self) -> None:
        if self._built:
            return
        self._built = True
        m = self.main
        self.overlay = _Overlay(m)
        self.foot = self.overlay.foot = _Foot(m, self)
        self.log = _Log(m, self)
        self.pill = QtWidgets.QPushButton(m)
        self.pill.setObjectName("questPill")
        self.pill.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.pill.setStyleSheet(f"#questPill {{ background: {NIGHT}; color: #ffffff; border: none; "
                                "border-radius: 14px; padding: 6px 13px; }")
        self.pill.clicked.connect(self.unfold)
        self.card = _Card(m, self)
        self.party = _Party(m)
        self.grip = self.overlay.grip = QtWidgets.QWidget(m)   # over the callout's text, to drag it by
        self.grip.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self._at: dict = {}                     # where the student dragged the list and the card
        self._drags = [_Drag((self.log,), self.log.pos, lambda p: self._drag(self.log, p)),
                       _Drag((self.pill,), self.pill.pos, lambda p: self._drag(self.pill, p)),
                       _Drag((self.card,), self.card.pos, lambda p: self._drag(self.card, p)),
                       _Drag((self.grip, self.foot), lambda: self.overlay.box.topLeft(), self.overlay.pin_to)]
        for x in (self.overlay, self.grip, self.foot, self.log, self.pill, self.card, self.party):
            x.hide()
        m.installEventFilter(self)
        m.tabs.changed.connect(self._soon)

    def offer(self, level: int = 0) -> None:
        """The card that offers a quest."""
        self._build()
        self.timer.stop()
        self.level = level if 0 <= level < len(self.levels) else 0
        self.state = "offer"
        self.refresh()

    def start(self, level: int) -> None:
        """Begin a quest straight away (the Guide tab's card has already said what it is)."""
        self._build()
        self.level = level if 0 <= level < len(self.levels) else 0
        self.begin()

    def done_levels(self) -> set[str]:
        """The quests finished on this computer (kept between starts)."""
        return done_levels(self.main.settings)

    def xp(self, done: set[str] | None = None) -> int:
        """Experience points: every quest finished (playing one again adds none) and every guide read."""
        return xp_of(self.main.settings, done)

    def read_guide(self, file: str) -> tuple[int, str]:
        """A guide whose quiz is all right: (its points the first time, else 0; a rank it reached, or "")."""
        have = guides_read(self.main.settings)
        if file in have:
            return 0, ""
        was = self.xp()
        self.main.settings.setValue("guides_passed", ",".join(sorted(have | {file})))
        now_ = self.xp()
        self.moved.emit()
        return now_ - was, rank_name(rank_of(now_)) if rank_of(now_) > rank_of(was) else ""

    def begin(self) -> None:
        self._build()
        self.state, self.step, self.hidden, self._key, self._go, self._review = "on", 0, True, None, -1, None
        self._met = set()
        self._helped.clear()
        self._flags.clear()
        self._base.clear()
        self._zeroed.clear()
        self._unblank()
        try:                                    # the quest starts the same however the app was left
            if self.lv.start is not None:
                self.lv.start()
            if self.lv.empty is not None:
                self._empty(self.lv.empty())
        except Exception:
            traceback.print_exc(file=sys.stderr)
        self._runs, self._was_running = 0, self.main.btn_run.isChecked()
        self.timer.start()
        self.tick()

    def resume(self, level: int, step: int, flags, base: dict) -> None:
        """Instructor's testing (questtest): carry on from a step saved earlier, the app already put
        back as it stood then. Nothing is reset, as begin() would."""
        self._build()
        self.level = level if 0 <= level < len(self.levels) else 0
        step = max(0, min(int(step), len(self.steps) - 1))
        self.state, self.step, self.hidden, self._key, self._go, self._review = "on", step, True, None, -1, None
        self._met = set(range(step))
        self._helped.clear()
        self._flags.clear()
        self._flags.update(flags)
        self._base.clear()
        self._base.update(base)
        self._zeroed = set(range(step))         # earlier steps' boxes aren't emptied again
        self._unblank()
        self._runs, self._was_running = 0, self.main.btn_run.isChecked()
        self.timer.start()
        self.tick()

    def quit(self) -> None:
        self.state = "off"
        self.timer.stop()
        self._unblank()
        self.refresh()

    def fold(self) -> None:
        self.hidden = True
        self.refresh()

    def unfold(self) -> None:
        self.hidden = False
        self.refresh()

    def _soon(self) -> None:
        QtCore.QTimer.singleShot(0, self.refresh)

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.main and ev.type() == QtCore.QEvent.Type.Resize and self.state != "off":
            self._soon()
        return False

    # -- following what the student does -----------------------------------------------
    def tick(self) -> None:
        try:
            if self.state == "on":
                s, now = self.steps, self.main.btn_run.isChecked()
                if self._was_running and not now:
                    self._runs += 1              # a recording ended
                self._was_running = now
                # a step undone within its objective (another part picked, say) is asked for again
                while self.step > 0 and s[self.step - 1].obj == s[self.step].obj and not s[self.step - 1].done():
                    self.step -= 1
                while self.step < len(s) and s[self.step].done():
                    if self._ends_objective(self.step) and self._go != self.step:
                        break                    # done: waits for Next, so its callout and help stay up
                    self.step += 1
                self._go = -1
                if self._review is not None and self._review >= self.step:
                    self._review = None          # undone while shown again: it is the one under way now
                if self.step < len(s):
                    st = s[self.step]            # a number box about to be ringed is emptied, once
                    if st.zero is not None and self.step not in self._zeroed and not now:
                        self._zeroed.add(self.step)
                        if not st.done():        # one that already passes, and only waits for Next, is right as it stands
                            self._empty(st.zero())
                    self._keep_blank()
                if self.step >= len(s):
                    self.state = "done"
                    self.timer.stop()
                    self._unblank()
                    before = self.done_levels()
                    after = before | {self.levels[self.level].key}
                    was, now_ = self.xp(before), self.xp(after)
                    self.gained = (now_ - was, rank_name(rank_of(now_)) if rank_of(now_) > rank_of(was) else "")
                    save_done(self.main.settings, after)
                    kept = {k: self._base[k] for k in self.lv.keeps if k in self._base}
                    if kept:                     # for the quests after it, whenever they are played
                        self.main.settings.setValue("quest_carry", json.dumps({**self._carry(), **kept}))
            self.refresh()
        except Exception:
            self._fail()

    def _carry(self) -> dict:
        """What finished quests left for the ones after them (Level.keeps), kept between starts."""
        try:
            v = json.loads(str(self.main.settings.value("quest_carry", "") or "{}"))
            return v if isinstance(v, dict) else {}
        except ValueError:
            return {}

    def _ends_objective(self, k: int) -> bool:
        """Step k is its objective's last and rings something: once done, it waits for Next."""
        s = self.steps
        return s[k].target is not None and (k + 1 >= len(s) or s[k + 1].obj != s[k].obj)

    def review(self, o: int) -> None:
        """An objective clicked in the list. An earlier one is shown again, as done: its callout and
        help, where its button is. The one under way returns to it."""
        if self.state != "on" or self.step >= len(self.steps) or o > self.steps[self.step].obj:
            return
        if o != self.steps[self.step].obj and not self.reviewable(o):
            return
        self._review = None if o == self.steps[self.step].obj else self._last_of(o)
        self._key = None
        self.refresh()

    def reviewable(self, o: int) -> bool:
        """Every objective can be shown again: the button it rang, the page it opened (its tab), or
        else its own row in the list."""
        return any(st.obj == o for st in self.steps)

    def _shown_step(self) -> Step:
        """The step the callout is about: the one under way, or an earlier one shown again."""
        if self._review is not None:
            return self.steps[self._review]
        st = self.steps[self.step]
        if st.how and self.step in self._helped:    # Show me: the first of its ringed steps still to do
            return next((x for x in st.how if not x.done()), st.how[-1])
        return st

    def show_me(self) -> None:
        """The callout's Show me: an action met before, ringed and explained as it was the first time."""
        if self.state == "on" and self._review is None and self.step < len(self.steps) and self.steps[self.step].how:
            self._helped.add(self.step)
            self._key = None
            self.refresh()

    def _stops(self) -> list[int]:
        """The steps before the one under way that Back and Next stop at: those the student was shown
        that ring something (or did once), or an objective's last where none of its steps do."""
        s = self.steps
        rung = {st.obj for st in s if st.target is not None or st.how}
        return [i for i in range(min(self.step, len(s))) if i in self._met and (s[i].target is not None or s[i].how
                or (s[i].obj not in rung and (i + 1 >= len(s) or s[i + 1].obj != s[i].obj)))]

    def _part_of(self) -> str:
        """Which of its objective's callouts the one shown is: " · 2 of 4"; "" where it has only one."""
        at = self.step if self._review is None else self._review
        k = [i for i, s in enumerate(self.steps) if s.obj == self.steps[at].obj and (i >= at or i in self._met)
             and (s.target is not None or s.title or s.page)]      # (one already done when it came is not counted)
        return f" · {k.index(at) + 1} of {len(k)}" if len(k) > 1 and at in k else ""

    def _last_of(self, o: int) -> int:
        """Where an objective clicked in the list is shown again: its last step that rings something."""
        k = [i for i, st in enumerate(self.steps) if st.obj == o]
        return ([i for i in k if self.steps[i].target is not None or self.steps[i].how] or k)[-1]

    def _show_again(self, k: int | None) -> None:
        self._review, self._key = k, None
        self.refresh()

    def back(self) -> None:
        """The callout's Back: the step before the one shown, shown again, one at a time."""
        if self.state != "on" or self.step >= len(self.steps):
            return
        at = self.step if self._review is None else self._review
        before = [i for i in self._stops() if i < at]
        if before:
            self._show_again(before[-1])

    def next(self) -> None:
        """The callout's Next: on to the next objective, once this one is done (from an earlier
        step shown again: the one after it, until the one under way)."""
        if self._review is not None:
            self._show_again(next((i for i in self._stops() if i > self._review), None))
            return
        if self.state == "on" and self.step < len(self.steps) and self.steps[self.step].done():
            self._go = self.step
            self.tick()

    def open_help(self, href: str) -> None:
        """A help link on the callout: the guide, in the drawer on the right, at its section."""
        self.main.open_guide(href)

    def _empty(self, boxes: list) -> None:
        """Empty number boxes the quest asks for, so the number that goes in is one the student
        typed: 0 underneath (or the least the box takes), and shown blank until then."""
        for box in boxes:
            v = min(max(0, box.minimum()), box.maximum())
            box.setValue(v)
            box.clear()
            self._blank[box] = v

    def _keep_blank(self) -> None:
        """An emptied box stays blank until a number is typed into it (leaving it untouched, or
        the page showing its values again, would write its 0 back)."""
        for box, v in list(self._blank.items()):
            if box.value() != v:
                del self._blank[box]             # filled in
            elif not box.hasFocus() and box.cleanText():
                box.clear()

    def _unblank(self) -> None:
        """The quest is over: boxes still blank show the number they hold."""
        for box in self._blank:
            box.setValue(box.value())
        self._blank.clear()

    def _fail(self) -> None:
        """The quest must never take the app down with it: on any error it says so and ends."""
        traceback.print_exc(file=sys.stderr)
        try:                                    # on screen too: a run from the Dock has no terminal to read
            e = sys.exc_info()[1]
            where = traceback.extract_tb(e.__traceback__)[-1] if e is not None and e.__traceback__ else None
            self.main.statusBar().showMessage(
                f"The quest stopped on an error: {type(e).__name__}: {e}"
                + (f" ({where.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{where.lineno})" if where else ""), 60000)
        except Exception:
            pass
        self.state = "off"
        self.timer.stop()
        self._blank.clear()
        try:
            self._track(None)
        except Exception:
            pass
        if self._built:
            self.party.stop()
            for x in (self.overlay, self.grip, self.foot, self.log, self.pill, self.card):
                x.hide()

    def answer(self) -> None:
        """The list's own button: a step that asks for a thought, not a press, is done."""
        if self.state == "on" and self.step < len(self.steps) and self.steps[self.step].ask:
            self._flags.add(f"ask:{self.steps[self.step].ask}")
            self.tick()

    def _by_list(self, st: Step) -> bool:
        """The callout goes beside the list, not by a button: a step with nothing to ring (on your
        own, or a thought asked for), or one done and waiting for Next whose button can't be seen
        now (its result opened another page, say): its Next is then still at hand."""
        if self._review is not None:
            return False
        if st.target is None:
            return bool(st.title)
        if not (self._ends_objective(self.step) and st.done()):
            return False
        if st.where() and not self.main.tabs.is_visible(st.where()):
            return True
        try:
            return self._ring(st.target()) is None
        except Exception:
            return True

    def _target(self, by_list: bool = False) -> tuple:
        """What to ring now: (target or None, title, text). The step's own button, or the
        tab that leads to its page; by_list (see _by_list), its row in the list."""
        st, tabs = self._shown_step(), self.main.tabs
        said = lambda x: x() if callable(x) else x
        page = st.where()
        if by_list and st.obj < len(self.log.rows):
            return (self.log.rows[st.obj], None, False), said(st.title), said(st.text)
        if page and not tabs.is_visible(page):
            pane = tabs.pane
            gi = next(i for i, g in enumerate(pane.groups) if g[0] == pane.group_of[page])
            name = pane.names[page]
            if pane.bar.currentIndex() != gi:
                return (pane.bar, pane.bar.tabRect(gi), False), f"Open {pane.groups[gi][1]}", st.opens or PAGE_SAYS.get(page, f"{name} is on this tab.")
            kids = pane.groups[gi][2]
            then = said(st.title) or self.lv.objectives[st.obj]     # a step that only opens the page: its objective
            return ((pane.sub_bar, pane.sub_bar.tabRect(kids.index(page)), False), f"Open {name}",
                    f"Then: {then}." if then else "")
        if st.target is None and self._review is not None and page:
            pane = tabs.pane                # an objective that opened a page: ring its tab
            gi = next(i for i, g in enumerate(pane.groups) if g[0] == pane.group_of[page])
            name = pane.names[page]
            kids = pane.groups[gi][2]
            if len(kids) > 1 and pane.sub_bar.isVisible():
                return (pane.sub_bar, pane.sub_bar.tabRect(kids.index(page)), False), name, f"{name} is on this tab."
            return (pane.bar, pane.bar.tabRect(gi), False), pane.groups[gi][1], f"{name} is on this tab."
        if self._review is None:
            return (st.target(), said(st.title), said(st.text)) if st.target is not None else (None, "", "")
        row = (self.log.rows[st.obj], None, False), said(st.title) or self.lv.objectives[st.obj], said(st.text)
        if st.target is None or st.wipes:       # nothing it rang, or nothing to press again: its row in the list
            return row
        try:                                    # an earlier step: what it rang may have gone since
            return st.target(), said(st.title), said(st.text)
        except Exception:
            return row

    def _ring(self, target: tuple) -> QtCore.QRect | None:
        """The target's rectangle in the window, or None while it can't be seen."""
        w, r, rnd = target
        r = w.rect() if r is None else r
        if not w.isVisible() or not self._seen_region(w).intersects(r):
            return None
        r = QtCore.QRect(w.mapTo(self.main, r.topLeft()), r.size())
        return r if rnd else r.adjusted(-5, -5, 5, 5)

    def _track(self, w) -> None:
        """A number box the quest rings takes a number as it is typed (keyboard tracking on), so its
        step passes without Return or clicking away; it goes back to how it was when the ring moves on."""
        box = w if isinstance(w, QtWidgets.QAbstractSpinBox) else None
        if self._tracking is not None and self._tracking[0] is box:
            return
        if self._tracking is not None:
            try:
                self._tracking[0].setKeyboardTracking(self._tracking[1])
            except RuntimeError:                # the box is gone
                pass
        self._tracking = None
        if box is not None:
            self._tracking = (box, box.keyboardTracking())
            box.setKeyboardTracking(True)

    @staticmethod
    def _seen_region(w: QtWidgets.QWidget) -> QtGui.QRegion:
        """What of w can be seen, its own children's share included: a scroll area or a plot's
        viewport covers all of it, so w's own visible region alone can be empty."""
        seen = w.visibleRegion()
        if seen.isEmpty():
            for c in w.findChildren(QtWidgets.QWidget):
                if c.isVisible() and not c.isWindow():
                    seen = seen.united(c.visibleRegion().translated(c.mapTo(w, QtCore.QPoint(0, 0))))
        return seen

    def _reveal(self, w: QtWidgets.QWidget, r: QtCore.QRect | None = None) -> None:
        """Scrolls w into view, or only r in it when given (a ring on a part of a larger widget)."""
        p = w.parentWidget()
        while p is not None and p is not self.main:
            if isinstance(p, QtWidgets.QScrollArea):
                if r is not None and p.widget() is not None and (w is p.widget() or p.widget().isAncestorOf(w)):
                    c = w.mapTo(p.widget(), r.center())
                    p.ensureVisible(c.x(), c.y(), r.width() // 2 + 30, r.height() // 2 + 30)
                else:
                    p.ensureWidgetVisible(w, 30, 30)
            p = p.parentWidget()

    def refresh(self) -> None:
        try:
            self._show()
        except Exception:
            self._fail()

    def _show(self) -> None:
        told = (self.state, self.level, self.step)
        if told != self._told:
            self._told = told
            self.moved.emit()
        if not self._built:
            return
        m, n = self.main, len(self.lv.objectives)
        on, card = self.state == "on", self.state in ("offer", "done")
        mode = m._app_mode()
        self.overlay.setGeometry(m.rect())
        if on:
            self._met.add(self.step)
            own = self._by_list(self._shown_step())   # its callout by the list, unfolded
            if own:
                self.hidden = False
            target, title, text = self._target(own)
            if target and self.log.isAncestorOf(target[0]):
                self.hidden = False             # its callout is by the list
            self._track(target[0] if target else None)
            key = (target[0], target[1]) if target else None
            if key != self._key:
                self._key = key
                if target:
                    self._reveal(target[0], target[1])
                    self._soon()                # placed again once the page has scrolled
            st, back = self._shown_step(), self._review is not None
            self._mark(st.menu)
            o, live, running = st.obj, self.steps[self.step].obj, m.btn_run.isChecked()
            ask = st.ask if not back and (not st.where() or m.tabs.is_visible(st.where())) else ""
            if ask:
                self.hidden = False             # its button is in the list
            self.log.show_progress(self.lv, live, mode, ask, o if back and o != live else None)
            self.pill.setText(f"◆  Quest: {live} of {n} done")
            self.pill.adjustSize()
            held = back or (self._ends_objective(self.step) and st.done())
            self.foot.set(self.lv.help.get(o, ()), held, back,
                          can_back=any(i < (self._review if back else self.step) for i in self._stops()),
                          can_show=not back and bool(self.steps[self.step].how) and self.step not in self._helped)
            ring = self._ring(target) if target else None
            # the list first, clear of the ring: the callout keeps clear of both. A ring on the list's
            # own row moves with it, so the list stays put (else it flips sides on every refresh)
            mine = target is not None and (target[0] is self.log or self.log.isAncestorOf(target[0]))
            self._place(None if mine else ring)
            self.overlay.show_step(ring, bool(target and target[2]),
                                   (f"Step {o + 1} of {n}{self._part_of()}", title, text), dim=st.dim and not running and not ask and not own,
                                   pulse=not running and not held and not own, avoid=(self.pill if self.hidden else self.log).geometry(),
                                   foot=self.foot.key, step=st)
        elif card:
            self.overlay.show_veil()
            self.card.show_kind(self.state, mode)
        else:
            self.overlay.beat.stop()
        if not on:
            self._track(None)
            self._mark(())
            self._place()
        self.overlay.setVisible(on or card)
        self.foot.setVisible(on and self.overlay.box is not None)
        self.grip.setVisible(on and self.overlay.box is not None)
        self.log.setVisible(on and not self.hidden)
        self.pill.setVisible(on and self.hidden)
        self.card.setVisible(card)
        for x in (self.overlay, self.grip, self.foot, self.log, self.pill, self.card):
            x.raise_()
        if self.state == "done":                # its parts dance on the card
            self.party.show_for(self.lv.dance, self.card.geometry(), m.rect(), [lv.title for lv in self.levels[1:]])   # (the ladder's)
            self.party.raise_()
        else:
            self.party.stop()

    def _mark(self, names: tuple) -> None:
        """A menu the step's text sends to, and the item in it, marked ● while the step is shown: a
        Mac's menu bar is outside the window, where the ring can't go. Put back as they were after."""
        if names == getattr(self, "_marked", ()):
            return
        for x, text in getattr(self, "_marks", ()):
            try:
                x.setTitle(text) if isinstance(x, QtWidgets.QMenu) else x.setText(text)
            except RuntimeError:                # gone
                pass
        self._marked, self._marks = names, []
        for x in (getattr(self.main, n, None) for n in names):
            if isinstance(x, QtWidgets.QMenu):
                self._marks.append((x, x.title()))
                x.setTitle("● " + x.title())
            elif x is not None:
                self._marks.append((x, x.text()))
                x.setText("● " + x.text())

    def _place(self, ring: QtCore.QRect | None = None) -> None:
        """The list (or its pill) in the bottom right corner, or the bottom left when the ring is under
        it there; the card in the middle. Either, once the student has dragged it, where it was left."""
        m = self.main
        bar = m.findChild(QtWidgets.QStatusBar)
        bottom = m.height() - 14 - (bar.height() if bar is not None and bar.isVisible() else 0)
        room, corner, at = m.rect().adjusted(4, 4, -4, -4), self._at.get("list"), self._at.get("card")
        for x in (self.log, self.pill):
            if corner is not None:              # its bottom right corner, which the two share
                x.move(_inside(QtCore.QRect(corner.x() - x.width(), corner.y() - x.height(), x.width(), x.height()), room))
                continue
            right = QtCore.QRect(m.width() - x.width() - 14, bottom - x.height(), x.width(), x.height())
            left = right.translated(14 - right.x(), 0)
            x.move((left if ring is not None and right.intersects(ring) and not left.intersects(ring)
                    else right).topLeft())
        if at is not None:
            self.card.move(_inside(QtCore.QRect(at, self.card.size()), room))
        else:
            self.card.move((m.width() - self.card.width()) // 2, (m.height() - self.card.height()) // 2)

    def _drag(self, w: QtWidgets.QWidget, p: QtCore.QPoint) -> None:
        """A window the student drags, kept in the main window and left where it is let go: the card
        by its top left, the list and its pill by their bottom right corner."""
        p = _inside(QtCore.QRect(p, w.size()), self.main.rect().adjusted(4, 4, -4, -4))
        w.move(p)
        if w is self.card:
            self._at["card"] = p
        else:
            self._at["list"] = p + QtCore.QPoint(w.width(), w.height())


def _inside(r: QtCore.QRect, room: QtCore.QRect) -> QtCore.QPoint:
    """r's top left, moved as little as puts r inside room."""
    return QtCore.QPoint(max(room.left(), min(r.x(), room.right() + 1 - r.width())),
                         max(room.top(), min(r.y(), room.bottom() + 1 - r.height())))


class _Drag(QtCore.QObject):
    """Click and drag a quest window to move it: pressed anywhere on its handles but on a button or
    a box to type in (a handle that is itself a button is dragged too), and moved past the drag
    distance. moved() gets the top left it is dragged to; a drag that moved clicks nothing."""

    _KEEP = (QtWidgets.QAbstractButton, QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox,
             QtWidgets.QComboBox, QtWidgets.QTextEdit, QtWidgets.QAbstractSlider)

    def __init__(self, handles: tuple, where: Callable, moved: Callable):
        super().__init__(handles[0])
        self.handles, self.where, self.moved = handles, where, moved
        self.start: tuple | None = None         # the press, on the screen, and the top left then
        self.going = False
        for h in handles:
            self._watch(h)

    def _watch(self, w: QtWidgets.QWidget) -> None:
        w.installEventFilter(self)              # (once only, however often)
        for c in w.findChildren(QtWidgets.QWidget):
            c.installEventFilter(self)

    def _stop(self) -> None:
        if self.going:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.start, self.going = None, False

    def eventFilter(self, obj, ev) -> bool:
        t, E, left = ev.type(), QtCore.QEvent.Type, QtCore.Qt.MouseButton.LeftButton
        if t == E.ChildAdded:                   # the list's rows come and go
            if ev.child().isWidgetType():
                self._watch(ev.child())
        elif t == E.MouseButtonPress:
            self._stop()
            if ev.button() == left and (obj in self.handles or not isinstance(obj, self._KEEP)):
                self.start = (ev.globalPosition().toPoint(), self.where())
                # taken here (a press on the window itself, or passed up by a label), so the moves come
                return obj in self.handles and not isinstance(obj, QtWidgets.QAbstractButton)
        elif t == E.MouseMove and self.start is not None:
            if not ev.buttons() & left:
                self._stop()
                return False
            d = ev.globalPosition().toPoint() - self.start[0]
            if not self.going:
                if d.manhattanLength() < QtWidgets.QApplication.startDragDistance():
                    return False
                self.going = True
                QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
                if isinstance(obj, QtWidgets.QAbstractButton):
                    obj.setDown(False)          # so letting go doesn't click it
            self.moved(self.start[1] + d)
            return True
        elif t == E.MouseButtonRelease and self.start is not None:
            went = self.going
            self._stop()
            return went and not isinstance(obj, QtWidgets.QAbstractButton)   # a button, no longer down, clicks nothing
        return False


class _Overlay(QtWidgets.QWidget):
    """Over the whole window, and transparent to the mouse: the dimming, the ring on the
    target and the callout beside it. With a card up, a veil that takes the clicks instead."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(_Flag.WA_NoSystemBackground, True)
        self.setAttribute(_Flag.WA_TransparentForMouseEvents, True)
        self.ring: QtCore.QRect | None = None
        self.round, self.dim, self.veil = False, True, False
        self.lines = ("", "", "")
        self.box: QtCore.QRect | None = None    # the callout
        self.avoid: QtCore.QRect | None = None  # the quest list, which it keeps clear of
        self.texts: list = []
        self.foot = None                        # the callout's links and Next (a widget: this layer is deaf to clicks)
        self.foot_key = ""
        self.grip = None                        # over the rest of the callout, to drag it by
        self.pin: QtCore.QPoint | None = None   # where the student dragged the callout, kept for its step
        self.step = None
        self._fh = 0
        self.phase = 0.0
        self.beat = QtCore.QTimer(self)
        self.beat.setInterval(50)
        self.beat.timeout.connect(self._beat)

    def show_step(self, ring, rnd: bool, lines: tuple, dim: bool, pulse: bool,
                  avoid: QtCore.QRect | None = None, foot: str = "", step=None) -> None:
        new = (ring, rnd, lines, dim, False, avoid, foot)
        changed = new != (self.ring, self.round, self.lines, self.dim, self.veil, self.avoid, self.foot_key)
        if step is not self.step:               # a new step's callout goes by its ring again
            self.step, self.pin, changed = step, None, True
        self.ring, self.round, self.lines, self.dim, self.veil, self.avoid, self.foot_key = new
        self.setAttribute(_Flag.WA_TransparentForMouseEvents, True)
        if pulse and ring is not None:
            if not self.beat.isActive():
                self.beat.start()
        else:
            self.beat.stop()
            self.phase = 0.0
        if changed:
            self._lay()
            self.update()

    def show_veil(self) -> None:
        self.beat.stop()
        self.ring, self.veil = None, True
        self.setAttribute(_Flag.WA_TransparentForMouseEvents, False)
        self.update()

    def _beat(self) -> None:
        self.phase = (self.phase + 0.05) % 1.0
        if self.ring is not None:
            self.update(self.ring.adjusted(-18, -18, 18, 18))      # only the ring is drawn again

    def _fonts(self) -> tuple:
        f = QtGui.QFont(self.font())
        small, bold = QtGui.QFont(f), QtGui.QFont(f)
        if f.pointSizeF() > 0:
            small.setPointSizeF(f.pointSizeF() * 0.82)
        small.setCapitalization(QtGui.QFont.Capitalization.AllUppercase)
        small.setLetterSpacing(QtGui.QFont.SpacingType.AbsoluteSpacing, 0.6)
        bold.setBold(True)
        return small, bold, f

    def _lay(self) -> None:
        """Where the callout goes: under the ring; else over it, or beside it; else beside or over
        the quest list. The first of these that is all in the window and clear of the list."""
        self.box, self.texts = None, []
        if self.ring is None or not self.lines[1]:
            return
        wide = 228
        wrap = QtGui.QTextOption()
        wrap.setWrapMode(QtGui.QTextOption.WrapMode.WordWrap)
        rich, plain = QtCore.Qt.TextFormat.RichText, QtCore.Qt.TextFormat.PlainText
        for font, color, text, how, gap in zip(self._fonts(), (AMBER, "#ffffff", "#cfd4de"), self.lines,
                                               (plain, rich, rich), (3, 4, 0)):
            if not text:
                continue
            st = QtGui.QStaticText(text)
            st.setTextFormat(how)
            st.setTextOption(wrap)
            st.setTextWidth(wide)
            st.prepare(QtGui.QTransform(), font)
            self.texts.append((font, color, st, gap))
        w, r, a = wide + 24, self.ring, self.avoid
        fh = self.foot.height_for(w) if self.foot is not None else 0
        h = 9 + int(sum(st.size().height() + gap for _, _, st, gap in self.texts)) + (fh or 10)
        room = self.rect().adjusted(8, 8, -8, -8)
        cx = max(room.left(), min(room.right() - w, r.center().x() - w // 2))
        cy = max(room.top(), min(room.bottom() - h, r.center().y() - h // 2))
        spots = [(cx, r.bottom() + 12), (cx, r.top() - 12 - h), (r.left() - 12 - w, cy), (r.right() + 12, cy)]
        if a is not None:
            spots += [(a.left() - 12 - w, cy), (cx, a.top() - 12 - h)]
        area = lambda q: max(0, q.width()) * max(0, q.height())

        def cost(spot: tuple) -> int:           # how much of it would be off the window, or over the list or ring
            box = QtCore.QRect(spot[0], spot[1], w, h)
            c = w * h - area(box.intersected(room)) + 4 * area(box.intersected(r.adjusted(-6, -6, 6, 6)))
            return c + (area(box.intersected(a.adjusted(-8, -8, 8, 8))) if a is not None else 0)
        x, y = min(spots, key=cost) if self.pin is None else (self.pin.x(), self.pin.y())   # (the first of the best)
        self.box, self._fh = QtCore.QRect(x, y, w, h), fh
        self._fit()

    def _fit(self) -> None:
        """The callout kept in the window, and its foot and grip on it."""
        b = self.box
        b.moveTo(max(8, min(self.width() - b.width() - 8, b.x())), max(8, min(self.height() - b.height() - 8, b.y())))
        if self._fh:
            self.foot.setGeometry(b.x(), b.y() + b.height() - self._fh, b.width(), self._fh)
        if self.grip is not None:
            self.grip.setGeometry(b)

    def pin_to(self, p: QtCore.QPoint) -> None:
        """The callout dragged: it stays there till the step changes."""
        if self.box is None:
            return
        old = QtCore.QRect(self.box)
        self.box.moveTo(p)
        self._fit()
        self.pin = self.box.topLeft()
        self.update(old.united(self.box))

    def resizeEvent(self, e) -> None:
        self._lay()

    def paintEvent(self, e) -> None:
        q = QtGui.QPainter(self)
        if self.veil:
            q.fillRect(self.rect(), QtGui.QColor(20, 24, 34, 115))
            return
        if self.ring is None:
            return
        q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.ring)
        rad = r.width() / 2 if self.round else 9.0
        if self.dim:
            path = QtGui.QPainterPath()         # odd-even fill: the window, less the ring's inside
            path.addRect(QtCore.QRectF(self.rect()))
            path.addRoundedRect(r, rad, rad)
            q.fillPath(path, QtGui.QColor(20, 24, 34, 95))
        q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        if self.beat.isActive():
            g, c = 13 * self.phase, QtGui.QColor(AMBER)
            c.setAlphaF(0.75 * (1 - self.phase))
            q.setPen(QtGui.QPen(c, 2))
            q.drawRoundedRect(r.adjusted(-g, -g, g, g), rad + g, rad + g)
        q.setPen(QtGui.QPen(QtGui.QColor(AMBER), 2.5))
        q.drawRoundedRect(r, rad, rad)
        if self.box is None:
            return
        q.setPen(QtCore.Qt.PenStyle.NoPen)
        q.setBrush(QtGui.QColor(NIGHT))
        q.drawRoundedRect(QtCore.QRectF(self.box), 9, 9)
        x, y = self.box.x() + 12, float(self.box.y() + 9)
        for font, color, st, gap in self.texts:
            q.setFont(font)
            q.setPen(QtGui.QColor(color))
            q.drawStaticText(QtCore.QPointF(x, y), st)
            y += st.size().height() + gap


class _Foot(QtWidgets.QWidget):
    """The bottom of the callout, over it (the overlay is deaf to the mouse): ⓘ, a menu of the objective's
    help (each a guide at its section), then Back (the step before, shown again) and Next, grey until the
    objective is done."""

    def __init__(self, main, quest):
        super().__init__(main)
        self.key = ""
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(12, 6, 12, 10)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self._help = quest.open_help
        self.menu = QtWidgets.QMenu(self)
        self.info = QtWidgets.QToolButton(text="ⓘ", objectName="questInfo")
        self.info.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.info.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.info.setToolTip("Guides for this step")
        self.info.setAccessibleName("Guides for this step")
        self.info.setMenu(self.menu)
        self.info.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.info.setStyleSheet("#questInfo { background: transparent; color: #8c96a8; border: none; padding: 0; "
                                "font-size: 17px; } #questInfo:hover { color: #ffffff; } "
                                "#questInfo::menu-indicator { image: none; width: 0; }")
        self.back = QtWidgets.QPushButton("‹ Back")
        self.back.setObjectName("questBack")
        self.back.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.back.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.back.setToolTip("The step before, shown again")
        self.back.clicked.connect(quest.back)
        self.back.setStyleSheet("#questBack { background: transparent; color: #cfd4de; border: 1px solid #4a5366; "
                                "border-radius: 11px; padding: 3px 9px; } #questBack:hover { color: #ffffff; "
                                "border-color: #8c96a8; }")
        self.help = QtWidgets.QPushButton("Show me")
        self.help.setObjectName("questShow")
        self.help.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.help.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.help.setToolTip("Ring each button, as the first time")
        self.help.clicked.connect(quest.show_me)
        self.help.setStyleSheet(self.back.styleSheet().replace("questBack", "questShow"))
        self.next = QtWidgets.QPushButton("Next ›")
        self.next.setObjectName("questNext")
        self.next.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.next.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)    # a number box being typed in keeps its focus
        self.next.clicked.connect(quest.next)
        self.next.setStyleSheet(f"#questNext {{ background: {AMBER}; color: {NIGHT}; border: none; border-radius: 11px; "
                                "padding: 3px 13px; font-weight: 600; } "
                                "#questNext:disabled { background: #353c4c; color: #717b8f; }")
        row.addWidget(self.info)
        row.addStretch(1)
        row.addWidget(self.back)
        row.addWidget(self.help)
        row.addWidget(self.next)
        v.addLayout(row)

    def set(self, links: tuple, done: bool, back: bool = False, can_back: bool = False,
            can_show: bool = False) -> None:
        """back: an earlier step shown again, done before; Next goes on to the one after it.
        can_back: there is a step before this one to show again. can_show: an objective with no ring,
        which moves on by itself once done: Show me takes Next's place."""
        key = "|".join(href for _, href, _ in links)
        if key != self.key:
            self.key = key
            self.menu.clear()
            for kind, href, what in links:      # (a menu's text is plain: V<sub>max</sub> as Vmax)
                act = self.menu.addAction(f"{kind}: {re.sub('<[^>]+>', '', what)}")
                act.triggered.connect(lambda _=False, h=href: self._help(h))
            self.info.setVisible(bool(links))
        self.next.setText("Next ›")
        self.next.setEnabled(done)
        self.next.setVisible(not can_show)
        self.help.setVisible(can_show)
        self.back.setVisible(can_back)

    def height_for(self, w: int) -> int:
        lay = self.layout()
        lay.activate()
        return lay.totalHeightForWidth(w) if lay.hasHeightForWidth() else lay.totalSizeHint().height()


def _hop(v: float) -> float:
    return abs(math.sin(math.pi * v))


def _ease(f: float) -> float:
    return f * f * (3 - 2 * f)


def _clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return min(b, max(a, x))


def _jit(k: float) -> float:
    """A fixed scatter, −0.5 to 0.5, the same each time: where a dance's points and dots sit."""
    x = math.sin(k * 127.1 + 311.7) * 43758.5453
    return x - math.floor(x) - 0.5


def _kick(i: int, v: float, amp: float) -> dict:
    """A kick line: dancer i kicks its left foot out on one beat and its right on the next."""
    side, h = (math.floor(v) + i) % 2, _hop(v)
    return {"kl": 0.0 if side else amp * h, "kr": amp * h if side else 0.0}


def _flip(f: float, high: float, turn: int = 1) -> dict:
    """A somersault over one beat (f, 0 to 1), the leads held to the body."""
    return {"up": high * _hop(f), "lean": turn * 2 * math.pi * _ease(f), "rigid": True}


def _finale(fb: float, m: dict, turn: int) -> dict:
    """The last bar of the last dance, in beats (fb, 0 to 4): crouch, flip, land, bow."""
    if fb < 1:
        n = {"up": -5 * _ease(fb), "squash": _ease(fb)}
    elif fb < 2:
        n = _flip(fb - 1, 58, turn)
    elif fb < 3:
        n = {"up": 4 * _hop(fb), "squash": 0.6 * (3 - fb)}
    else:
        n = {"up": -7 * _ease(_clamp((fb - 3) * 2)), "squash": 1.0}
    return {**n, "t": m["t"], "glow": m.get("glow", 0.0)}


def _drops() -> list[tuple[int, int]]:
    """How sure are you?'s histogram, in the order its estimates fall: (bin, height in it)."""
    d = []
    for b, n in enumerate((1, 2, 4, 6, 8, 6, 4, 2, 1)):
        for _ in range(n):
            d.append((_jit(len(d) + 50), b))
    d.sort()
    high = [0] * 9
    out = []
    for _, b in d:
        out.append((b, high[b]))
        high[b] += 1
    return out


class _Now:
    """Where a dance is this frame: its time (s), beats and bars (120 beats a minute, four to the bar),
    the card's edges, and what happens now. tb and pb are held at the dance's end, for what's drawn
    behind the dancers; a beat, a bar or a moment (crossed) counts once, from the frame before."""

    def __init__(self, card: QtCore.QRect, t: float, prev: float, last: float, first: bool, live: bool):
        self.t, self.prev, self.last, self.first, self.live = t, prev, last, first, live
        self.p = t / 0.5
        self.beat, self.bar = math.floor(self.p), math.floor(self.p / 4)
        self.tb, self.pb = min(t, last), min(self.p, last / 0.5 - 0.001)
        self.left, self.wide, self.top = card.left(), card.width(), card.top()
        self.floor, self.bottom = card.top() + 1, card.top() + card.height()
        self.new_beat = live and self.beat != math.floor(prev / 0.5)
        self.new_bar = live and self.bar != math.floor(prev / 2)

    def crossed(self, x: float) -> bool:
        return self.live and self.prev < x <= self.t


class _Party(QtWidgets.QWidget):
    """A quest done: its parts dance on the "Quest complete" card, a dance for each quest, each bigger
    than the one before, the last (The whole story) the biggest: the finished figure built, a parade of
    every dance before it, the Night newt and fireworks (quest_celebration_mockup.html). The breadboard's
    own symbols, standing on their two leads. Over the card and transparent to the mouse; just the space
    around the card (210 px either side, 300 above, 80 below), so little of the window is drawn again.
    Each dances for its LAST seconds, then they come to stand still."""
    LAST = (8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 32.0)     # s of dancing, by Level.dance
    COL = {"R": "#d9952b", "r": "#d9952b", "C": "#2aa7cc"}     # the board's part colours; r: the halved resistor
    BITS = (AMBER, "#d9952b", "#2aa7cc", "#7c4dff", "#43a047", "#c2185b")
    VIOLET = "#b39dff"                                          # the second circuit (the first: AMBER)
    LINE7 = "RCrCRCr"                                           # a chorus line, both circuits mixed
    # The whole story: the figure built and exported (0 to P0 s), a parade of the dances before it, each
    # for PL s from a second of it worth seeing, (dance, from), then the Night newt, fireworks and the bow.
    PARADE = ((0, 0.0), (1, 3.0), (2, 4.0), (3, 10.0), (4, 4.5), (5, 5.0), (6, 4.0))
    P0, PL = 6.0, 2.0
    F0 = P0 + len(PARADE) * PL
    DROPS = _drops()

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(_Flag.WA_NoSystemBackground, True)
        self.setAttribute(_Flag.WA_TransparentForMouseEvents, True)
        self.level: int | None = None           # which dance is going (None: none)
        self.card = QtCore.QRect()              # the card, in this widget
        self.titles: tuple = ()                 # the quests' titles, for the parade
        self.t = 0.0
        self._pt = -1.0                         # the time last drawn: what happens is counted from there
        self._E = 1.0                           # how much they move: 1, falling to 0 once the dance is over
        self.clock = QtCore.QElapsedTimer()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._step)
        self.bits: list = []                    # confetti: [x, y, vx, vy, w, h, turn, spin, colour, age]
        self.charges: list = []                 # + and − let go by a capacitor: [x, y, vx, vy, sign, age]
        self.rockets: list = []                 # fireworks going up: [x, from y, to y, launched at t]
        self._rng = random.Random()

    def show_for(self, level: int, card: QtCore.QRect, window: QtCore.QRect, titles=()) -> None:
        """Dance `level` (Level.dance, 0-based: bigger up the ladder) on `card` (in the window); again
        each time the card comes up. titles: the quests', in order, named in the last dance's parade."""
        box = card.adjusted(-210, -300, 210, 80).intersected(window)
        if box != self.geometry():
            self.setGeometry(box)
        self.card = card.translated(-box.topLeft())
        self.titles = tuple(titles)
        if self.level is None:
            self.level = min(level, len(self.LAST) - 1)
            self.t, self._pt, self._E, self.bits, self.charges, self.rockets = 0.0, -1.0, 1.0, [], [], []
            self.clock.start()
            self.timer.start()
        self.show()

    def stop(self) -> None:
        self.timer.stop()
        self.level, self.bits, self.charges, self.rockets = None, [], [], []
        self.hide()

    # -- time ---------------------------------------------------------------------------
    def _step(self) -> None:
        t = self.clock.elapsed() / 1000.0
        dt, self.t = min(0.05, t - self.t), t
        g = 520.0
        for b in self.bits:
            b[9] += dt
            b[3] += g * dt
            b[2] *= 1 - 0.9 * dt
            b[3] *= 1 - 0.9 * dt
            b[0] += b[2] * dt
            b[1] += b[3] * dt
            b[6] += b[7] * dt
        self.bits = [b for b in self.bits if b[9] < 2.6 and b[1] < self.height() + 10]
        for c in self.charges:
            c[5] += dt
            c[0] += c[2] * dt
            c[1] += c[3] * dt
        self.charges = [c for c in self.charges if c[5] < 1.6]
        if t >= self.LAST[self.level or 0] + 0.8 and not (self.bits or self.charges or self.rockets):
            self.timer.stop()                   # they stand still from here
        self.update()

    def _burst(self, n: int, x: float, y: float, spread: float, power: float) -> None:
        r = self._rng
        for i in range(n):
            a, v = -math.pi / 2 + (r.random() - 0.5) * spread, power * (0.45 + 0.55 * r.random())
            self.bits.append([x, y, math.cos(a) * v, math.sin(a) * v, 4 + r.random() * 5, 3 + r.random() * 3,
                              r.random() * 6, (r.random() - 0.5) * 12, self.BITS[i % len(self.BITS)], 0.0])

    def _charge(self, x: float, y: float, sign: int) -> None:
        r = self._rng
        self.charges.append([x, y, (r.random() - 0.5) * 26, -30 - r.random() * 30, sign, 0.0])

    # -- drawing: lines, dots and words --------------------------------------------------
    @staticmethod
    def _color(c, a: float = 1.0) -> QtGui.QColor:
        c = QtGui.QColor(c)
        c.setAlphaF(c.alphaF() * a)
        return c

    def _line(self, q: QtGui.QPainter, pts, color, width: float, dash=None) -> None:
        pen = QtGui.QPen(self._color(color), width)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap if not dash else QtCore.Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        if dash:
            pen.setDashPattern([d / width for d in dash])         # in px, as the mock-up's
        q.setPen(pen)
        q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        q.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in pts]))

    def _dot(self, q: QtGui.QPainter, x: float, y: float, r: float, color) -> None:
        if r > 0:
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(self._color(color))
            q.drawEllipse(QtCore.QPointF(x, y), r, r)

    def _axes(self, q: QtGui.QPainter, x0: float, yb: float, x1: float, yt: float) -> None:
        self._line(q, [(x0, yt), (x0, yb), (x1, yb)], QtGui.QColor(255, 255, 255, 76), 1)

    def _text(self, q: QtGui.QPainter, main: str, sub: str, x: float, y: float, color, size: int = 12) -> None:
        """Words centred on x, their baseline at y, a real subscript after them (never an underscore)."""
        big, small = QtGui.QFont(self.font()), QtGui.QFont(self.font())
        big.setBold(True)
        small.setBold(True)
        big.setPixelSize(size)
        small.setPixelSize(round(size * 0.75))
        w0 = QtGui.QFontMetricsF(big).horizontalAdvance(main)
        w1 = QtGui.QFontMetricsF(small).horizontalAdvance(sub) if sub else 0.0
        lx = x - (w0 + w1) / 2
        q.setPen(self._color(color))
        q.setFont(big)
        q.drawText(QtCore.QPointF(lx, y), main)
        if sub:
            q.setFont(small)
            q.drawText(QtCore.QPointF(lx + w0, y + size * 0.25), sub)

    # -- drawing: a part, standing on its two leads ---------------------------------------
    def _part(self, q: QtGui.QPainter, kind: str, x: float, y: float, s: float, m: dict,
              label: tuple = ()) -> QtCore.QPointF:
        """A resistor ("R"; "r", the halved one, shorter) or capacitor ("C") standing on its two leads, (x, y)
        the floor under its middle, s its size. m, its move: up (px off the floor), lean (rad), kl and kr (its
        left and right foot kicked out, 0 to 1), squash (−1 to 1), glow (a capacitor's charge, 0 to 1), t (for
        its blinks), rigid (its leads held to the body, for a flip). label: (words, subscript, colour) over its
        head. Every move is scaled by _E, so they come to stand still. Returns where its head is."""
        P_, Pen, E = QtCore.QPointF, QtGui.QPen, self._E
        up, lean, kl, kr, squash = (m.get(key, 0.0) * E for key in ("up", "lean", "kl", "kr", "squash"))
        glow = m.get("glow", 0.0)
        half, hip, reach = (15 if kind == "r" else 24) * s, 30 * s, 7 * s
        cx, cy, c, n = x, y - hip - up, math.cos(lean), math.sin(lean)
        at = lambda u, v: P_(cx + u * c - v * n, cy + u * n + v * c)      # in the body's own frame
        lift = max(0.0, up - reach)             # the leads stretch a little, then the feet leave the floor
        body, plates, feet = QtGui.QPainterPath(), QtGui.QPainterPath(), []
        for k, sign in enumerate((-1, 1)):
            hp, out = at(sign * half, 0), sign * (half + 3 * s)
            rest = at(out, hip * 0.8) if m.get("rigid") else P_(x + out, y - lift)
            a = (kr if k else kl) * 1.25 * -sign           # a kick swings the lead outward about its hip
            dx, dy = rest.x() - hp.x(), rest.y() - hp.y()
            foot = P_(hp.x() + dx * math.cos(a) - dy * math.sin(a), hp.y() + dx * math.sin(a) + dy * math.cos(a))
            feet.append(foot)
            body.moveTo(hp)
            body.lineTo(foot)
        if kind != "C":                         # a zig-zag, as on the board
            amp, z = (6 + 2.5 * squash) * s, 4 if kind == "r" else 6
            body.moveTo(at(-half, 0))
            for k in range(z):
                body.lineTo(at(-half + 2 * half * (k + 0.5) / z, amp if k % 2 else -amp))
            body.lineTo(at(half, 0))
        else:                                   # two plates
            gap, tall = (4 + 1.5 * squash) * s, 11 * s
            for sign in (-1, 1):
                body.moveTo(at(sign * half, 0))
                body.lineTo(at(sign * gap, 0))
                plates.moveTo(at(sign * gap, -tall))
                plates.lineTo(at(sign * gap, tall))
            if glow > 0.02:                     # charged: the gap lights up
                pen = Pen(self._color(AMBER, min(1.0, 0.25 + 0.6 * glow)), max(1.0, 2 * gap - 3 * s))
                pen.setCapStyle(QtCore.Qt.PenCapStyle.FlatCap)
                q.setPen(pen)
                q.drawLine(at(0, -tall + 2), at(0, tall - 2))
        for color, extra in ((QtGui.QColor(255, 255, 255, 235), 3.5), (QtGui.QColor(self.COL[kind]), 0.0)):
            pen = Pen(color, 2.4 * s + extra)   # a white edge, then the colour: it reads on any page
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            q.setPen(pen)
            q.drawPath(body)
            pen.setWidthF(3.4 * s + extra)
            q.setPen(pen)
            q.drawPath(plates)
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(color)
            for foot in feet:
                q.drawEllipse(foot, 3.2 * s + extra / 2, 3.2 * s + extra / 2)
        blink = (m.get("t", 0.0) % 3.1) < 0.12  # its eyes
        q.setPen(QtCore.Qt.PenStyle.NoPen)
        for u in (-5.5 * s, 5.5 * s):
            eye = at(u, -(16 if kind == "C" else 13) * s)
            q.setBrush(QtGui.QColor("#ffffff"))
            q.drawEllipse(eye, 3 * s, 3 * s)
            q.setBrush(QtGui.QColor(NIGHT))
            q.drawEllipse(eye, 1.6 * s, (0.4 if blink else 1.6) * s)
        if label:
            self._text(q, label[0], label[1] if len(label) > 1 else "", x, cy - 26 * s,
                       label[2] if len(label) > 2 else QtGui.QColor(255, 255, 255, 235))
        return P_(cx, cy - 20 * s)

    # -- the dances, one a quest -------------------------------------------------------------
    def _d1(self, q, k: _Now) -> None:          # Build and record: a two-step
        for i, (kind, fx) in enumerate((("R", 0.36), ("C", 0.64))):
            v = k.p + i * 0.5
            side, h = math.floor(v) % 2, _hop(v)
            self._part(q, kind, k.left + k.wide * fx, k.floor, 1.15,
                       {"t": k.t + i, "up": 9 * h, "lean": 0.13 * math.sin(math.pi * v) * (-1 if i else 1),
                        "kl": 0 if side else 0.55 * h, "kr": 0.55 * h if side else 0, "squash": math.cos(2 * math.pi * v)})
        if k.new_beat and k.beat % 2 == 0:
            x = k.left + k.wide * 0.64
            self._charge(x - 6, k.floor - 52, 1)
            self._charge(x + 6, k.floor - 52, -1)

    def _d2(self, q, k: _Now) -> None:          # Solve R and C: a charging curve, τ and V_max marked
        x0, x1, yb, hc = k.left + 40, k.left + k.wide - 40, k.floor - 80, 118
        v = lambda s: 1 - math.exp(-4 * s)
        X, Y = (lambda s: x0 + (x1 - x0) * s), (lambda val: yb - hc * val)
        cyc = k.pb % 10
        u = min(1.0, cyc / 8)                   # drawn over four bars' worth of beats, then held
        self._axes(q, x0, yb, x1, yb - hc - 12)
        if u > 0.25:
            q.setOpacity(_clamp((u - 0.25) * 8))
            self._line(q, [(X(.25), yb), (X(.25), Y(v(.25)))], QtGui.QColor(255, 255, 255, 178), 1.2, [2, 3])
            self._text(q, "τ", "", X(.25) + 9, yb - 8, "#ffffff", 13)
        if u > 0.85:
            q.setOpacity(_clamp((u - 0.85) * 6))
            self._line(q, [(x0, Y(1)), (x1, Y(1))], QtGui.QColor(255, 255, 255, 153), 1, [4, 5])
            self._text(q, "V", "max", x1 - 26, Y(1) - 7, "#ffffff", 12)
        q.setOpacity(1.0)
        self._line(q, [(X(u * i / 50), Y(v(u * i / 50))) for i in range(51)], AMBER, 3)
        self._dot(q, X(u), Y(v(u)), 4.5, "#ffffff")
        glow = v(u) if cyc < 8 else v(1) * (1 - (cyc - 8) / 2)
        for i, (kind, fx) in enumerate((("R", 0.36), ("C", 0.64))):
            w = k.p + i * 0.5
            h, side = _hop(w), math.floor(w) % 2
            self._part(q, kind, k.left + k.wide * fx, k.floor, 1.15,
                       {"t": k.t + i, "up": 13 * h, "lean": 0.2 * math.sin(math.pi * w) * (-1 if i else 1),
                        "kl": 0 if side else 0.75 * h, "kr": 0.75 * h if side else 0,
                        "squash": math.cos(2 * math.pi * w), "glow": glow if kind == "C" else 0.0},
                       (kind,) if k.tb > 4.2 else ())          # solved: their names
        if k.new_beat and k.beat % 10 == 8:     # the top of the curve: the capacitor lets its charges go
            for n in range(6):
                self._charge(k.left + k.wide * 0.64 + (n - 2.5) * 4, k.floor - 55, 1 if n % 2 else -1)
        if k.first:
            self._burst(24, k.left + k.wide / 2, k.floor - 20, 1.6, 420)

    def _d3(self, q, k: _Now) -> None:          # Sweep the current: 11 steps stack up, a step a beat
        x0, x1, yb = k.left - 40, k.left + k.wide + 40, k.floor - 82
        xa, xb = x0 + 0.22 * (x1 - x0), x0 + 0.72 * (x1 - x0)
        for i in range(11):
            if i > k.pb:
                break
            h, newest = 10.5 * (i + 1) * _clamp((k.pb - i) * 4), i == math.floor(k.pb)
            self._line(q, [(x0, yb), (xa, yb), (xa, yb - h), (xb, yb - h), (xb, yb), (x1, yb)],
                       "#ffffff" if newest else self._color(AMBER, 0.3 + 0.6 * i / 10), 1.6)
        for i, (kind, label) in enumerate((("R", ("R", "s")), ("R", ("R",)), ("C", ("C",)))):
            v = k.p / 2 - i * 0.3               # one after another …
            step = max(0.0, math.sin(math.pi * (v % 2)))
            tall, going = 14 + 9 * (math.floor(v / 2 + 8) % 4), v > 0 and v % 2 < 1     # … higher each time round
            self._part(q, kind, k.left + k.wide * (0.25 + 0.25 * i), k.floor, 1.1,
                       {"t": k.t + i, "up": tall * step * step if going else 3 * _hop(k.p),
                        "lean": 0.1 * math.sin(math.pi * k.p / 2 + i), "kl": 0.5 * step if going else 0,
                        "kr": 0.5 * step if going else 0, "squash": math.cos(math.pi * k.p)}, label)
        if k.first:
            self._burst(70, k.left + k.wide / 2, k.floor - 30, 1.9, 520)

    def _d4(self, q, k: _Now) -> None:          # R from every trial: 33 points, the fit, a climb up its slope
        x0, x1, yb, yt = k.left - 30, k.left + k.wide + 30, k.floor - 80, k.floor - 268
        X, Y, fit = (lambda s: x0 + (x1 - x0) * s), (lambda v: yb + (yt - yb) * v), (lambda s: 0.06 + 0.84 * s)
        self._axes(q, x0, yb, x1, yt)
        for n in range(33):
            s = (n // 3 + 0.5) / 11
            self._dot(q, X(s), Y(fit(s) + 0.07 * _jit(n)), 3.6 * _clamp((k.pb - n / 3) * 4), AMBER)
        f = _clamp((k.pb - 11) / 1.5)
        if f > 0:
            self._line(q, [(X(0), Y(fit(0))), (X(f), Y(fit(f)))], "#ffffff", 2)
        if k.pb > 12.5:
            q.setOpacity(_clamp((k.pb - 12.5) * 2))
            self._line(q, [(X(.45), Y(fit(.45))), (X(.75), Y(fit(.45))), (X(.75), Y(fit(.75)))],
                       QtGui.QColor(255, 255, 255, 191), 1.2, [3, 3])
            self._text(q, "R", "", X(.75) + 12, (Y(fit(.45)) + Y(fit(.75))) / 2 + 5, "#ffffff", 15)
            q.setOpacity(1.0)
        if k.pb >= 13:                          # a small R hops up the line
            s = 0.05 + 0.88 * _clamp((k.pb - 13) / 8)
            ang = math.atan2(Y(fit(1)) - Y(fit(0)), X(1) - X(0))
            self._part(q, "R", X(s), Y(fit(s)), 0.62, {"t": k.t + 5, "up": 10 * _hop(k.p), "lean": ang * 0.5,
                                                       **_kick(0, k.p, 0.6), "squash": math.cos(2 * math.pi * k.p)})
            if k.new_beat and k.beat == 21:
                self._burst(60, X(s), Y(fit(s)) - 30, 2.0, 480)
        for i, kind in enumerate("RRC"):
            m = {"t": k.t + i, "up": 6 * _hop(k.p), "lean": 0.1 * math.sin(math.pi * k.p) * (1 if i % 2 else -1),
                 **_kick(i, k.p, 0.8), "squash": math.cos(2 * math.pi * k.p)}
            if i == 1 and k.beat % 4 == 3:
                m = {"t": k.t, **_flip(k.p - k.beat, 36)}
            self._part(q, kind, k.left + k.wide * (0.22 + 0.28 * i), k.floor, 1.05, m)
        if k.first:
            self._burst(60, k.left + k.wide / 2, k.floor - 30, 1.9, 520)

    def _d5(self, q, k: _Now) -> None:          # How sure are you?: a histogram, then the best value ± its error
        cx, bw, r, yb, ytop = k.left + k.wide / 2, 22, 5.5, k.floor - 96, k.floor - 292
        t0, dt, fall = 0.3, 0.13, 0.45
        te, ym = t0 + len(self.DROPS) * dt + fall + 0.2, k.floor - 208
        a = _ease(_clamp((k.tb - te) / 0.4))
        self._line(q, [(cx - 5 * bw, yb), (cx + 5 * bw, yb)], QtGui.QColor(255, 255, 255, 76), 1)
        if a > 0:
            self._line(q, [(cx, ym), (cx, yb)], QtGui.QColor(255, 255, 255, 128), 1, [3, 4])
        for n, (b, j) in enumerate(self.DROPS):
            ts = t0 + n * dt
            if k.tb < ts:
                continue
            f, ys = min(1.0, (k.tb - ts) / fall), yb - r - 1 - j * (2 * r + 0.6)
            self._dot(q, cx + (b - 4) * bw, ytop + (ys - ytop) * f * f, r, "#ffffff" if f < 1 else AMBER)
        if a > 0:
            w = 1.5 * bw * a
            for pts in (((cx - w, ym), (cx + w, ym)), ((cx - w, ym - 6), (cx - w, ym + 6)), ((cx + w, ym - 6), (cx + w, ym + 6))):
                self._line(q, pts, "#ffffff", 2)
            self._dot(q, cx, ym, 5.5 * a, "#ffffff")
        if k.crossed(te):
            self._burst(50, cx, ym, 2.0, 500)
        together = k.beat % 4 == 3
        for i, kind in enumerate("RCRC"):
            v = k.p - i * 0.25                  # the wave: each a quarter beat behind the last
            h, side = _hop(v), math.floor(v) % 2
            m = {"t": k.t + i, "up": 26 * _hop(k.p) if together else 7 * h, "lean": 0.12 * math.sin(math.pi * v),
                 "kl": 0 if side else 0.8 * h, "kr": 0.8 * h if side else 0, "squash": math.cos(2 * math.pi * v)}
            if together and k.bar % 2 == 1 and i in (0, 3):
                m = {"t": k.t, **_flip(k.p - k.beat, 34, 1 if i else -1)}
            self._part(q, kind, k.left + k.wide * (0.14 + 0.24 * i), k.floor, 1.0, m)
        if k.first:
            self._burst(60, cx, k.floor - 30, 1.9, 520)

    def _d6(self, q, k: _Now) -> None:          # Two more circuits: two troupes, call and response
        x0, x1, yb, yt = k.left - 40, k.left + k.wide + 40, k.floor - 82, k.floor - 270
        X, Y = (lambda s: x0 + (x1 - x0) * s), (lambda v: yb + (yt - yb) * v)
        self._axes(q, x0, yb, x1, yt)
        for c, (sl, col) in enumerate(((0.88, AMBER), (0.44, self.VIOLET))):   # each circuit's points, a bar each
            for n in range(11):
                s = (n + 0.6) / 11.5
                self._dot(q, X(s), Y(0.03 + sl * s + 0.05 * _jit(n + 11 * c)),
                          3.4 * _clamp((k.pb - 4 * c - n * 4 / 11) * 4), col)
            f = _clamp((k.pb - 8 - 2 * c) / 1.6)           # then a line each
            if f > 0:
                self._line(q, [(X(0), Y(0.03)), (X(f), Y(0.03 + sl * f))], col, 2)
        phase = k.bar % 4
        together, on = phase == 3, (phase in (0, 2), phase == 1)
        for i, (kind, fx, tr, label) in enumerate((("R", 0.12, 0, ("R", "", AMBER)), ("C", 0.32, 0, ()),
                                                   ("r", 0.68, 1, ("½R", "", self.VIOLET)), ("C", 0.88, 1, ()))):
            h, v = _hop(k.p), k.p + (i % 2) * 0.5
            if together:                        # a split jump, all four
                m = {"t": k.t + i, "up": 30 * h, "kl": 0.9 * h, "kr": 0.9 * h, "squash": math.cos(2 * math.pi * k.p)}
            elif on[tr]:
                m = {"t": k.t + i, "up": 12 * _hop(v), "lean": 0.16 * math.sin(math.pi * v), **_kick(i, v, 0.85),
                     "squash": math.cos(2 * math.pi * v)}
            else:                               # waiting their turn
                m = {"t": k.t + i, "up": 2 * _hop(k.p / 2), "lean": 0.06 * math.sin(math.pi * k.p / 2)}
            self._part(q, kind, k.left + k.wide * fx, k.floor, 1.0, m, label)
        e = _clamp((k.tb - 8) / 0.3)            # two big ones join at the sides after four bars
        if e > 0:
            for kind, x, d in (("R", k.left - 96, -1), ("r", k.left + k.wide + 96, 1)):
                kick = 0.7 * _hop(k.p / 2)
                self._part(q, kind, x, k.bottom, 1.6 * _ease(e),
                           {"t": k.t + d, "up": 12 * _hop(k.p / 2), "lean": 0.3 * math.sin(math.pi * k.p / 2) * d,
                            "kl": kick if d < 0 else 0, "kr": kick if d > 0 else 0, "squash": math.cos(math.pi * k.p)})
        if k.crossed(8):
            self._burst(30, k.left - 96, k.bottom - 60, 1.4, 480)
            self._burst(30, k.left + k.wide + 96, k.bottom - 60, 1.4, 480)
        if k.new_bar and together:
            self._burst(36, k.left + 10, k.floor - 20, 1.3, 520)
            self._burst(36, k.left + k.wide - 10, k.floor - 20, 1.3, 520)
        if k.first:
            self._burst(60, k.left + k.wide / 2, k.floor - 30, 1.9, 520)

    def _xs7(self, k: _Now) -> list[float]:
        return [k.left + k.wide * (0.05 + 0.15 * i) for i in range(len(self.LINE7))]

    def _chorus(self, q, k: _Now, glow: float, move=None) -> list:
        """Seven in a line on the card, kicking; all jump on the fourth beat. move(m, i): one's own move."""
        jump, h, heads = (26 * _hop(k.p) if k.beat % 4 == 3 else 0.0), _hop(k.p), []
        for i, (kind, x) in enumerate(zip(self.LINE7, self._xs7(k))):
            side = (k.beat + i) % 2
            m = {"t": k.t + i, "up": 5 * h + jump, "lean": 0.09 * math.sin(math.pi * k.p) * (1 if side else -1),
                 "kl": 0 if side else 0.85 * h, "kr": 0.85 * h if side else 0, "squash": math.cos(2 * math.pi * k.p),
                 "glow": glow if kind == "C" else 0.0}
            heads.append(self._part(q, kind, x, k.floor, 0.82, move(m, i) if move else m))
        return heads

    def _probe(self, q, k: _Now, heads: list) -> None:
        """The probe, bouncing from head to head and back."""
        idx = lambda b: b % 12 if b % 12 < 6 else 12 - b % 12
        f, a, b = k.p - k.beat, heads[idx(k.beat)], heads[idx(k.beat + 1)]
        ball = a + (b - a) * f + QtCore.QPointF(0, -34 * math.sin(math.pi * f) - 8)
        q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        for color, width in ((QtGui.QColor("#ffffff"), 4.5), (QtGui.QColor("#43a047"), 2.4)):
            q.setPen(QtGui.QPen(color, width))
            q.drawEllipse(ball, 7, 7)
        self._dot(q, ball.x(), ball.y(), 2.6, "#43a047")

    def _bigs(self, q, k: _Now, who, move=None) -> None:
        """Big ones at the sides, on the card's own floor: (kind, x, side −1 or 1, size). move(m, side)."""
        jump = 26 * _hop(k.p) if k.beat % 4 == 3 else 0.0
        for i, (kind, x, d, s) in enumerate(who):
            kick = 0.7 * _hop(k.p / 2)
            m = {"t": k.t + d + i, "up": 12 * _hop(k.p / 2) + jump * 0.6, "lean": 0.3 * math.sin(math.pi * k.p / 2) * d,
                 "kl": kick if d < 0 else 0, "kr": kick if d > 0 else 0, "squash": math.cos(math.pi * k.p)}
            self._part(q, kind, x, k.bottom, s, move(m, d) if move else m)

    def _d7(self, q, k: _Now) -> None:          # Is it different?: two charging curves race, the probe bouncing
        x0, x1, yb, hc = k.left - 70, k.left + k.wide + 70, k.floor - 92, 120
        u, X = (k.pb % 4) / 4, (lambda s: x0 + (x1 - x0) * s)
        v1, v2 = (lambda s: 1 - math.exp(-4.2 * s)), (lambda s: 1 - math.exp(-8.4 * s))   # the second: half the τ
        self._line(q, [(x0, yb - hc), (x1, yb - hc)], QtGui.QColor(255, 255, 255, 76), 1, [4, 5])
        for v, col in ((v1, AMBER), (v2, self.VIOLET)):
            self._line(q, [(X(u * i / 60), yb - hc * v(u * i / 60)) for i in range(61)], col, 3)
            self._dot(q, X(u), yb - hc * v(u), 4.5, "#ffffff")
        heads = self._chorus(q, k, v1(u))
        if k.live:
            self._probe(q, k, heads)
        self._bigs(q, k, (("R", k.left - 96, -1, 1.7), ("r", k.left + k.wide + 96, 1, 1.7)))
        if k.first:
            self._burst(90, k.left + k.wide / 2, k.floor - 40, 2.2, 640)
            self._burst(40, k.left - 96, k.top + 40, 1.4, 520)
            self._burst(40, k.left + k.wide + 96, k.top + 40, 1.4, 520)
        elif k.new_bar:                         # the top of each curve: the capacitors let their charges go
            for x, kind in zip(self._xs7(k), self.LINE7):
                if kind == "C":
                    for n in range(5):
                        self._charge(x + (n - 2) * 5, k.floor - 46, 1 if n % 2 else -1)
            if k.bar % 2 == 0:
                self._burst(26, k.left - 20, k.floor - 20, 1.2, 460)
                self._burst(26, k.left + k.wide + 20, k.floor - 20, 1.2, 460)

    # -- the last dance: the whole story -------------------------------------------------------
    def _panel(self, q, kp: int, px: float, py: float, pw: float, ph: float) -> None:
        """The finished figure's panels in reading order: raw traces, a point per trial, a point per group
        with its band, the summary, a line for each circuit, R and C for each circuit."""
        X, Y = (lambda s: px + pw * s), (lambda v: py + ph * (0.9 - 0.8 * v))
        means, gx = (0.42, 0.55, 0.64), (0.25, 0.5, 0.75)
        if kp == 0:
            top = 1 - math.exp(-0.4 * 14)
            for j, a in enumerate((1.0, 0.7, 0.45)):
                amp, pts = 0.6 + 0.13 * j, []
                for i in range(41):
                    s = i / 40
                    v = (0.0 if s < 0.2 else amp * (1 - math.exp(-(s - 0.2) * 14)) if s < 0.6
                         else amp * top * math.exp(-(s - 0.6) * 14))
                    pts.append((X(0.05 + 0.9 * s), Y(v)))
                self._line(q, pts, self._color(AMBER, a), 1.6)
        elif kp == 1:
            for gi, x in enumerate(gx):
                for n in range(7):
                    self._dot(q, X(x + 0.12 * _jit(gi * 7 + n)), Y(means[gi] + 0.24 * _jit(gi * 7 + n + 30)), 2.6, "#ffffff")
        elif kp == 2:                           # a line of group means: its spread a band, not error bars
            band = ([QtCore.QPointF(X(x), Y(means[gi] + 0.1)) for gi, x in enumerate(gx)]
                    + [QtCore.QPointF(X(gx[gi]), Y(means[gi] - 0.1)) for gi in (2, 1, 0)])
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(self._color(AMBER, 0.3))
            q.drawPolygon(QtGui.QPolygonF(band))
            self._line(q, [(X(x), Y(means[gi])) for gi, x in enumerate(gx)], AMBER, 2)
            for gi, x in enumerate(gx):
                self._dot(q, X(x), Y(means[gi]), 3.5, AMBER)
        elif kp == 3:                           # the summary: one value with its error bar
            self._line(q, [(X(.15), Y(.55)), (X(.85), Y(.55))], QtGui.QColor(255, 255, 255, 102), 1, [3, 4])
            for pts in (((X(.5), Y(.42)), (X(.5), Y(.68))), ((X(.44), Y(.42)), (X(.56), Y(.42))),
                        ((X(.44), Y(.68)), (X(.56), Y(.68)))):
                self._line(q, pts, "#ffffff", 2)
            self._dot(q, X(.5), Y(.55), 5, "#ffffff")
        elif kp == 4:                           # V_max against I_max, a line for each circuit
            self._axes(q, X(.08), Y(0), X(.95), Y(1.02))
            for c, (sl, col) in enumerate(((0.9, AMBER), (0.45, self.VIOLET))):
                self._line(q, [(X(.08), Y(0.02)), (X(.95), Y(0.02 + sl * 0.87))], col, 1.6)
                for n in range(6):
                    s = 0.15 + 0.14 * n
                    self._dot(q, X(s), Y(0.02 + sl * (s - 0.08) + 0.04 * _jit(n + 9 * c)), 2.4, col)
        else:                                   # R and C for each circuit: a point ± its error bar
            for x, v, col in ((0.2, 0.7, AMBER), (0.38, 0.38, self.VIOLET), (0.62, 0.55, AMBER), (0.8, 0.56, self.VIOLET)):
                for pts in (((X(x), Y(v - 0.08)), (X(x), Y(v + 0.08))), ((X(x - .04), Y(v - 0.08)), (X(x + .04), Y(v - 0.08))),
                            ((X(x - .04), Y(v + 0.08)), (X(x + .04), Y(v + 0.08)))):
                    self._line(q, pts, col, 1.6)
                self._dot(q, X(x), Y(v), 3.5, col)
            self._line(q, [(X(.5), py + 4), (X(.5), py + ph - 4)], QtGui.QColor(255, 255, 255, 76), 1, [2, 3])
            self._text(q, "R", "", X(.29), py + ph - 3, QtGui.QColor(255, 255, 255, 178), 10)
            self._text(q, "C", "", X(.71), py + ph - 3, QtGui.QColor(255, 255, 255, 178), 10)

    def _board(self, q, k: _Now) -> None:       # the finished figure builds itself, a panel a beat, then is exported
        ax0, ax1, ay0, ay1, gap = k.left - 150, k.left + k.wide + 150, k.floor - 294, k.floor - 94, 10
        pw, ph, fade = (ax1 - ax0 - 4 * gap) / 3, (ay1 - ay0 - 3 * gap) / 2, _clamp((self.P0 - k.tb) / 0.6)
        art = QtCore.QRectF(ax0, ay0, ax1 - ax0, ay1 - ay0)
        col = lambda kp: ax0 + gap + (kp % 3) * (pw + gap) + pw / 2
        q.setOpacity(fade)                      # it fades as the parade comes on
        q.fillRect(art, QtGui.QColor(255, 255, 255, 18))
        q.setPen(QtGui.QPen(QtGui.QColor(AMBER) if k.tb >= 4 else QtGui.QColor(255, 255, 255, 140), 1.5))
        q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        q.drawRect(art)
        for kp in range(6):
            if k.pb < kp:
                continue
            a, r = _clamp((k.pb - kp) / 0.4), _clamp((k.pb - kp) / 1.5)
            box = QtCore.QRectF(col(kp) - pw / 2, ay0 + gap + (kp // 3) * (ph + gap), pw, ph)
            q.fillRect(box, QtGui.QColor(255, 255, 255, round(25 * a)))
            q.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, round(102 * a)), 1))
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            q.drawRect(box)
            q.save()
            q.setClipRect(QtCore.QRectF(box.x(), box.y(), pw * r, ph))      # drawn left to right
            self._panel(q, kp, box.x(), box.y(), pw, ph)
            q.restore()
        if 4 <= k.tb < 4.6:                     # exported: a flash
            q.fillRect(art, QtGui.QColor(255, 255, 255, round(191 * (1 - (k.tb - 4) / 0.6))))
        q.setOpacity(1.0)
        if k.crossed(4):
            for x, y in ((ax0, ay0), (ax1, ay0), (ax0, ay1), (ax1, ay1)):
                self._burst(30, x, y, 1.8, 460)
        xs = self._xs7(k)
        under = [min(range(len(xs)), key=lambda i: abs(xs[i] - col(kp))) for kp in range(6)]
        flips = lambda m, i: ({"t": m["t"], **_flip(k.p - k.beat, 40, -1 if i < 3 else 1)}
                              if k.live and k.beat < 6 and under[k.beat] == i else m)  # whoever is under a new panel
        self._chorus(q, k, 0.5 + 0.5 * math.sin(math.pi * k.p / 2), flips)
        if k.first:
            self._burst(90, k.left + k.wide / 2, k.floor - 30, 2.0, 560)

    def _parade(self, q, k: _Now) -> None:      # each dance before it again, a bar each, its quest named over it
        i = min(len(self.PARADE) - 1, math.floor((k.tb - self.P0) / self.PL))
        d, start = self.PARADE[i]
        s0 = self.P0 + i * self.PL
        shift = start - s0
        self.DANCES[d](self, q, _Now(self.card, k.t + shift, k.prev + shift, self.LAST[d], k.crossed(s0), k.live))
        if d < len(self.titles):
            q.setOpacity(_clamp((k.tb - s0) / 0.25) * _clamp((s0 + self.PL - k.tb) / 0.25))
            self._text(q, f"{d + 1} · {self.titles[d]}", "", k.left + k.wide / 2, k.top - 276, "#ffffff", 15)
            q.setOpacity(1.0)

    def _end(self, q, k: _Now) -> None:        # the Night newt, fireworks, and everyone's bow
        cx, cy = k.left + k.wide / 2, k.top - 160 - 8 * _hop(k.p) * self._E
        size = 150 * _ease(_clamp((k.tb - self.F0) / 1.2))
        if k.new_beat and k.tb < k.last - 2:    # a rocket a beat, bursting into a ring
            r = self._rng
            self.rockets.append([k.left - 170 + r.random() * (k.wide + 340), k.top - 20, k.top - 260 + r.random() * 90, k.t])
        going = []
        for rk in self.rockets:
            f = (k.t - rk[3]) / 0.6
            if f >= 1:
                self._burst(34, rk[0], rk[2], 2 * math.pi, 300)
                continue
            y = rk[1] + (rk[2] - rk[1]) * _ease(f)
            self._line(q, [(rk[0], y), (rk[0], y + 14)], QtGui.QColor(255, 255, 255, 204), 2)
            self._dot(q, rk[0], y, 2.5, AMBER)
            going.append(rk)
        self.rockets = going
        if size > 1:                            # the series' reward rises over the card, and dances to the beat
            from .questbook import logo_pixmap  # (here: questbook needs this module first)
            pm = logo_pixmap("night", 150, self.devicePixelRatioF())
            h = size * pm.height() / max(1, pm.width())
            q.save()
            q.translate(cx, cy)
            q.rotate(math.degrees(0.08 * math.sin(math.pi * k.p / 2) * self._E))
            q.setOpacity(0.35 + 0.3 * _hop(k.p) * self._E)
            q.setPen(QtGui.QPen(QtGui.QColor(AMBER), 3))
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            ring = size * 0.6 + 4 * _hop(k.p) * self._E
            q.drawEllipse(QtCore.QPointF(0, 0), ring, ring)
            q.setOpacity(1.0)
            q.drawPixmap(QtCore.QRectF(-size / 2, -h / 2, size, h), pm, QtCore.QRectF(pm.rect()))
            q.restore()
        fb = (k.t - (k.last - 2)) / 0.5         # the last bar, in beats
        fin = fb >= 0 and k.live
        self._chorus(q, k, 0.5 + 0.5 * math.sin(math.pi * k.p / 2),
                     (lambda m, i: _finale(fb, m, -1 if i < 3 else 1)) if fin else None)
        self._bigs(q, k, (("R", k.left - 80, -1, 1.5), ("C", k.left - 172, -1, 1.2),
                          ("r", k.left + k.wide + 80, 1, 1.5), ("C", k.left + k.wide + 172, 1, 1.2)),
                   (lambda m, d: _finale(fb, m, d)) if fin else None)
        if k.crossed(self.F0):
            self._burst(120, cx, cy, 2 * math.pi, 380)
            for n in range(12):
                self._charge(cx + 70 * math.cos(n / 2), cy + 70 * math.sin(n / 2), 1 if n % 2 else -1)
        if k.new_bar and not fin and k.bar % 2 == 0:
            self._burst(30, k.left - 20, k.floor - 20, 1.3, 500)
            self._burst(30, k.left + k.wide + 20, k.floor - 20, 1.3, 500)
        if k.crossed(k.last - 2 + 0.75):        # the top of everyone's flip: the biggest burst of the series
            self._burst(170, cx, k.floor - 60, 2.9, 780)
            self._burst(80, k.left - 120, k.top + 20, 1.7, 640)
            self._burst(80, k.left + k.wide + 120, k.top + 20, 1.7, 640)
            for n in range(6):
                self._burst(30, k.left - 150 + n * (k.wide + 300) / 5, k.top - 220 + 40 * _jit(n), 2 * math.pi, 320)
            for x, kind in zip(self._xs7(k), self.LINE7):
                if kind == "C":
                    for n in range(8):
                        self._charge(x + (n - 3.5) * 4, k.floor - 70, 1 if n % 2 else -1)

    def _d8(self, q, k: _Now) -> None:          # The whole story
        if k.tb < self.P0:
            self._board(q, k)
        elif k.tb < self.F0:
            self._parade(q, k)
        else:
            self._end(q, k)

    DANCES = (_d1, _d2, _d3, _d4, _d5, _d6, _d7, _d8)

    def paintEvent(self, e) -> None:
        if self.level is None:
            return
        q = QtGui.QPainter(self)
        q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        t, last = self.t, self.LAST[self.level]
        self._E = 1.0 if t < last else max(0.0, 1 - (t - last) / 0.8)
        k = _Now(self.card, t, self._pt, last, self._pt < 0, t < last)
        self._pt = t
        self.DANCES[self.level](self, q, k)

        h, w_ = self.height(), self.width()     # confetti and charges, fading at the widget's edges
        for x, y, _, _, bw, bh, turn, _, color, age in self.bits:
            edge = min(1.0, max(0.0, y / 30), max(0.0, (h - y) / 40), max(0.0, x / 30), max(0.0, (w_ - x) / 30))
            alpha = edge * (1.0 if age < 1.8 else max(0.0, 1 - (age - 1.8) / 0.8))
            if alpha <= 0.01:
                continue
            flat = bh * abs(math.cos(turn * 1.7)) + 0.6
            q.save()
            q.translate(x, y)
            q.rotate(math.degrees(turn))
            q.fillRect(QtCore.QRectF(-bw / 2, -flat / 2, bw, flat), self._color(color, alpha))
            q.restore()
        for x, y, _, _, sign, age in self.charges:
            pen = QtGui.QPen(self._color("#ffffff", max(0.0, 1 - age / 1.6)), 1.8)
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            q.setPen(pen)
            q.drawLine(QtCore.QPointF(x - 3.5, y), QtCore.QPointF(x + 3.5, y))
            if sign > 0:
                q.drawLine(QtCore.QPointF(x, y - 3.5), QtCore.QPointF(x, y + 3.5))


class _Log(QtWidgets.QFrame):
    """The quest's objectives, ticked off as they are done, at the window's bottom right."""

    def __init__(self, parent, quest: Quest):
        super().__init__(parent)
        self.setObjectName("questLog")
        self.setAttribute(_Flag.WA_StyledBackground, True)
        self.setFixedWidth(264)
        self.setToolTip("Click a step done to see it again")
        self.quest = quest
        self._shown = None
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(1, 1, 1, 8)
        v.setSpacing(0)
        head = QtWidgets.QFrame()
        head.setObjectName("questHead")
        head.setAttribute(_Flag.WA_StyledBackground, True)
        head.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)   # the list is dragged by it (or anywhere)
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(11, 7, 6, 7)
        self.title = QtWidgets.QLabel()
        hl.addWidget(self.title, 1)
        v.addWidget(head)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        v.addWidget(self.bar)
        self.box = QtWidgets.QVBoxLayout()
        self.box.setContentsMargins(12, 9, 12, 2)
        self.box.setSpacing(5)
        self.rows: list[QtWidgets.QLabel] = []
        self._all = False                       # every objective listed, or a few round the one under way
        self.more = [QtWidgets.QLabel(), QtWidgets.QLabel()]   # the objectives above and below those shown
        for lab in self.more:
            lab.linkActivated.connect(self._show_all)
        self.box.addWidget(self.more[0])
        v.addLayout(self.box)
        v.addWidget(self.more[1])
        self.more[1].setContentsMargins(12, 2, 12, 0)
        self.ask = QtWidgets.QPushButton()      # for a step that asks for a thought (Step.ask)
        self.ask.setObjectName("questAsk")
        self.ask.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.ask.clicked.connect(quest.answer)
        self.ask.hide()
        hold = QtWidgets.QHBoxLayout()
        hold.setContentsMargins(12, 0, 12, 0)
        hold.addWidget(self.ask)
        v.addLayout(hold)
        foot = QtWidgets.QHBoxLayout()
        foot.setContentsMargins(12, 6, 8, 0)
        self.count = QtWidgets.QLabel()
        stop = QtWidgets.QPushButton("Quit quest")
        stop.setObjectName("questQuit")
        stop.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        stop.clicked.connect(quest.quit)
        fold = QtWidgets.QToolButton()          # bottom right, where the pill it folds to sits
        fold.setText("–")
        fold.setToolTip("Hide the list")
        fold.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        fold.clicked.connect(quest.fold)
        foot.addWidget(self.count, 1)
        foot.addWidget(stop)
        foot.addWidget(fold)
        v.addLayout(foot)

    def show_progress(self, level: Level, o: int, mode: str, ask: str = "", review: int | None = None) -> None:
        """o: the objective under way; review: an earlier one shown again. Those done, and the one under
        way, are links: clicked, the callout goes to them."""
        if (level.title, o, mode, ask, review, self._all) == self._shown:
            return
        self._shown = (level.title, o, mode, ask, review, self._all)
        self.ask.setText(ask)
        self.ask.setVisible(bool(ask))
        t, objectives = style.tokens(mode), level.objectives
        while len(self.rows) < len(objectives):
            lab = QtWidgets.QLabel()
            lab.linkActivated.connect(lambda href: self.quest.review(int(href)))
            self.rows.append(lab)
            self.box.addWidget(lab)
        n = len(objectives)                     # a long quest lists a few round the one under way (or shown again)
        at = o if review is None else review
        lo = 0 if self._all or n <= self.FEW else max(0, min(at - 4, n - self.FEW))
        hi = n if self._all or n <= self.FEW else lo + self.FEW
        for i, lab in enumerate(self.rows):
            lab.setVisible(lo <= i < hi)
        more = lambda k, what: (f"<a href='all' style='color:{t['muted']}; text-decoration:none'>⋯ {k} {what}</a>"
                                if k else "")
        fewer = (f"<a href='few' style='color:{t['muted']}; text-decoration:none'>Show fewer</a>"
                 if self._all and n > self.FEW else "")
        self.more[0].setText(more(lo, "done above"))
        self.more[1].setText(more(n - hi, "more below") or fewer)
        for lab in self.more:
            lab.setVisible(bool(lab.text()))
        self.title.setText(f"<span style='color:{AMBER}'>◆</span>&nbsp; <b>Quest: {level.title}</b>")
        self.bar.setRange(0, len(objectives))
        self.setStyleSheet(
            f"#questLog {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px; }}"
            f"#questLog QLabel {{ background: transparent; color: {t['ink']}; }}"
            f"#questHead {{ background: {NIGHT}; border-top-left-radius: 9px; border-top-right-radius: 9px; }}"
            "#questHead QLabel { color: #ffffff; }"
            "#questHead QToolButton { color: #cfd4de; background: transparent; border: none; padding: 0 6px; }"
            f"#questLog QProgressBar {{ border: none; background: {t['line']}; }}"
            f"#questLog QProgressBar::chunk {{ background: {AMBER}; }}"
            f"#questAsk {{ background: {AMBER}; color: {NIGHT}; border: none; border-radius: 6px; "
            "padding: 6px 10px; margin-top: 8px; font-weight: bold; }"
            f"#questQuit {{ border: none; background: transparent; color: {t['muted']}; "
            "text-decoration: underline; padding: 2px 4px; }")
        link = lambda i, color, text: f"<a href='{i}' style='color:{color}; text-decoration:none'>{text}</a>"
        for i, (lab, text) in enumerate(zip(self.rows, objectives)):
            if i == review:
                lab.setText(f"<span style='color:{AMBER}'>↺</span>&nbsp; {link(i, t['ink'], f'<b>{text}</b>')}")
            elif i < o:
                text = link(i, t['subtle'], text) if self.quest.reviewable(i) else f"<span style='color:{t['subtle']}'>{text}</span>"
                lab.setText(f"<span style='color:#2f9a5d'>✓</span>&nbsp; {text}")
            elif i == o:
                lab.setText(f"<span style='color:{AMBER}'>▸</span>&nbsp; "
                            + link(i, t['ink'], text if review is not None else f"<b>{text}</b>"))
            else:
                lab.setText(f"<span style='color:{t['subtle']}'>○&nbsp; {text}</span>")
        self.bar.setValue(o)
        self.count.setText(f"<span style='color:{t['muted']}'>{o} of {len(objectives)} done</span>")
        self.adjustSize()

    FEW = 12                                    # objectives listed at once, unless all are asked for

    def _show_all(self, href: str) -> None:
        self._all = href == "all"
        self.quest.refresh()


class _Card(QtWidgets.QFrame):
    """The quest offered, or done: a card in the middle of the window, over the veil."""

    def __init__(self, parent, quest: Quest):
        super().__init__(parent)
        self.quest, self.kind = quest, "offer"
        self.setObjectName("questCard")
        self.setAttribute(_Flag.WA_StyledBackground, True)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 16)
        v.setSpacing(7)
        self.small, self.head, self.body, self.note = (QtWidgets.QLabel() for _ in range(4))
        f = self.head.font()
        f.setBold(True)
        if f.pointSizeF() > 0:
            f.setPointSizeF(f.pointSizeF() * 1.55)
        self.head.setFont(f)
        for lab in (self.small, self.head, self.body, self.note):
            v.addWidget(lab)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.addStretch(1)
        self.left, self.right = QtWidgets.QPushButton(), QtWidgets.QPushButton()
        self.right.setObjectName("questGo")
        self.left.clicked.connect(self._left)
        self.right.clicked.connect(self._right)
        row.addWidget(self.left)
        row.addWidget(self.right)
        v.addLayout(row)

    def _more(self) -> bool:
        return self.quest.level + 1 < len(self.quest.levels)

    def _left(self) -> None:
        q = self.quest
        q.quit() if self.kind == "offer" or self._more() else q.begin()

    def _right(self) -> None:
        q = self.quest
        if self.kind == "offer":
            q.begin()
        elif self._more():
            q.offer(q.level + 1)
        else:
            q.quit()

    def show_kind(self, kind: str, mode: str) -> None:
        self.kind = kind
        t, lv = style.tokens(mode), self.quest.lv
        if kind == "offer":
            small, body, left, right = "NEW QUEST", lv.blurb, "Not now", "Begin quest"
            note = (f"{len(lv.objectives)} objectives. The quest rings the next button and follows what you do.<br>"
                    "The quests are always on the Guide tab.")
        else:
            small, body, (got, rank) = "QUEST COMPLETE", lv.reward, self.quest.gained
            note = (f"<b style='color:{AMBER if mode == style.DARK else '#b97a0c'}'>+{got} XP</b>"
                    + (f" · New rank: <b style='color:{t['ink']}'>{rank}</b>" if rank else "")) if got else ""
            left, right = ("Close", "Next quest") if self._more() else ("Replay", "Close")
        self.head.setText(lv.title)
        self.setStyleSheet(
            f"#questCard {{ background: {t['panel']}; border: 1px solid {t['line']}; "
            f"border-top: 4px solid {AMBER}; border-radius: 12px; }}"
            f"#questCard QLabel {{ background: transparent; color: {t['ink']}; }}"
            f"#questGo {{ background: {NIGHT}; color: #ffffff; border: 1px solid {t['line']}; "
            "border-radius: 6px; padding: 6px 14px; }")
        self.small.setText(f"<span style='color:#b97a0c'><b>{small}</b></span>")
        self.body.setText(body)
        self.note.setText(f"<span style='color:{t['muted']}'>{note}</span>")
        self.note.setVisible(bool(note))
        self.left.setText(left)
        self.right.setText(right)
        self.adjustSize()
