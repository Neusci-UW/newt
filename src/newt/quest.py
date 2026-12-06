"""The getting started quest: a list of objectives, and a ring on the next button to press,
through a piece of work in the app. Each quest is a Level (see _make_levels); for now there is
one, to be split into three:

1. Your first circuit: a resistor and a capacitor side by side on the Breadboard, fed by an input
   with a 1 MΩ series resistance (a near-constant current, I = V / R_s), probed and recorded;
   the stimulus shown as a current; V_max measured on the flat top of the pulse, I measured on
   Stimulus sent (what was delivered, not worked out from the Level) and τ found; then
   R = V_max / I and C = τ / R worked out in the DataPad, each checked against the part on the board.
   Then a family of 33 trials from Complex Stimulus: plotted a point per trial, the no-current rows
   filtered out, R and C pooled (a Histogram, or Combine by All rows) for their spread and best value,
   one Groups chart switched between Bars, Box, Violin and Dots, and V_max against I a point per group
   (Combine by Group). Per trial or per group is made in the DataPad, never a chart's setting.
   Figures laid out on an artboard, raw → per trial → summary, and one exported. Then a second
   resistor, on the student's own (objectives only, back to earlier steps for how): renamed for the
   new parts, the family recorded again (the columns measure it as they are), Group ▾ with the
   stimulus name (Stimulus shape) as the series (V_max against I, a line for each circuit),
   R and C combined by the board's resistor on Groups charts with a test of each difference, and the
   comparison laid out on an artboard.

Trials recorded before a quest's own recording (another circuit) are asked to be unticked, so a
quest never needs a new file.

The quests ring buttons and say what a step is for; which measure, stretch, axis, curve or
test to choose is left to the student, except quest 1's V_max: a stretch dragged on the flat
top of the pulse, after the charging, not all of B.

A step is done when the app's state says so, not when its button is clicked, so doing it
another way (dragging a part onto the board, say) counts too. A step whose button is on
another page rings the tab that leads there first.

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
from dataclasses import dataclass, field
from typing import Callable

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import breadboard as bb
from . import padmodel as P
from . import simplestimulus as SS
from . import stimunits as SU
from . import figspec as F
from . import style
from .breadlayout import hole_xy
from .mainparts import LIVE
from .padcharts import GroupsChart, HistogramChart, ScatterChart
from .padscene import SHOWS as PS_SHOWS
from .stim import Stimulus
from .ranks import QUEST_XP, RANKS, done_levels, save_done, guides_read, rank_of, xp_of

AMBER, NIGHT = "#f5a623", "#1d2330"
# Experience points: a quest gives its own (Level.xp, from ranks.QUESTS) the first time it is finished,
# and a guide read to its end gives GUIDE_XP; ranks.py works out the points and the rank.

_Flag = QtCore.Qt.WidgetAttribute


@dataclass
class Step:
    obj: int                                    # index into its level's objectives
    done: Callable[[], bool]
    page: str = ""                              # the page its button is on
    target: Callable[[], tuple] | None = None   # (widget, QRect in it or None for all of it, round)
    title: str | Callable[[], str] = ""       # rich text: <sub> works
    text: str | Callable[[], str] = ""
    ask: str = ""                               # nothing to press, a thought: the list's button of this name ends it
    zero: Callable[[], list] | None = None      # its number boxes: emptied when it is ringed, so what goes in is typed
    menu: tuple = ()                            # (menu, action) names on the window: marked ● while it is shown


@dataclass
class Level:
    title: str
    blurb: str                                  # on the card that offers it
    reward: str                                 # on the card when it is done
    objectives: tuple
    steps: list
    start: Callable[[], None] | None = None     # run as it begins: the app put as the quest before leaves it
    empty: Callable[[], list] | None = None     # the number boxes it asks for: emptied as it begins
    xp: int = 0                                 # experience points for finishing it (once)
    help: dict = field(default_factory=dict)    # objective: ((kind, "guide.html#section", what it explains), …)
    key: str = ""                               # its name in ranks.QUESTS: points, logo, saved as finished


# Quest 1's help, by objective: the guide sections the step needs right then, the idea behind it
# and how the feature works (just in time: a section goes where it is first needed)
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
_ROWS = ("How to", "recipes.html#rows", "Sorting, filtering and combining rows")
FIRST_HELP = {
    1: (("How to", "breadboard.html#idea", "What the Breadboard simulator is"),),
    3: (_PARTS, _HOLES),
    4: (_CURRENT, ("How to", "breadboard.html#settings", "A part’s settings")),
    5: (_PARTS, _HOLES),
    6: (_SIDE, _HOLES),
    7: (("How to", "breadboard.html#probes", "Probes, and recording them"),),
    8: (_CURRENT,),
    9: (_TAU, ("How to", "recording.html#stimulating", "Simple Stimulus"),
        ("How to", "breadboard.html#settings", "The page’s time constant")),
    10: (_WHICH,),
    11: (("How to", "breadboard.html#probes", "Record the stimulus too"),),
    12: (_IDLE,), 13: (_IDLE,), 14: (_IDLE,),
    15: (_TICK,),
    16: (("Idea", "circuits.html#charging", "Why the voltage levels off, and what V<sub>max</sub> is"),
         _MEASURES, _FORMULA),
    17: (_CURRENT, _MEASURES, _FORMULA),
    18: (_TAU, _MEASURES),
    19: (("Idea", "circuits.html#charging", "On the flat top, all the current goes through R"),
         _OHM, _FORMULA),
    20: (_TAU, _FORMULA, ("How to", "recipes.html#problems", "When a column is blank or wrong")),
    21: (_COMPLEX,), 22: (_COMPLEX,), 23: (_COMPLEX,), 24: (_COMPLEX,), 25: (_COMPLEX,),
    26: (_WHICH,),
    27: (_IDLE, ("How to", "recording.html#stimulating", "Each stimulus saved as its own trial")),
    28: (_TICK,),
    29: (_OHM, _SCATTER, _PLOT, ("How to", "plots.html#kinds", "Which chart for which question")),
    30: (("Idea", "plots.html#good", "What makes a good figure"),),
    31: (_OHM, _SCATTER, _PLOT),
    32: (_TAU, _SCATTER, _PLOT),
    33: (_OHM, _ROWS),
    34: (("Idea", "plots.html#spread", "Seeing a spread: histograms, boxes and violins"), _PLOT),
    35: (_ROWS, ("Idea", "plots.html#sure", "SD, SEM and the 95% confidence interval"), _PLOT),
    36: (("Idea", "plots.html#spread", "Seeing a spread: histograms, boxes and violins"),
         ("Idea", "plots.html#sure", "SD, SEM and the 95% confidence interval")),
    37: (("Idea", "plots.html#spread", "Seeing a spread: histograms, boxes and violins"),
         ("Idea", "plots.html#kinds", "Which chart for which question")),
    38: (_ROWS, _SCATTER, _PLOT),
    44: (("How to", "recipes.html#groups", "Groups and series"),),
    45: (("How to", "recipes.html#groups", "Groups and series"), _SCATTER),
    46: (("Idea", "stats-groups.html#question", "The question a test asks"),
         ("How to", "stats-groups.html#which", "Which test?")),
    47: (("Idea", "stats-tests.html#misread", "Common mistakes: what a big p doesn’t say"),),
}


class Quest(QtCore.QObject):
    moved = QtCore.Signal()                     # the state, the quest or the step changed (the Start page's cards)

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
        self._review = None                     # an earlier objective clicked in the list, shown again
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
        view = self.main.board_page.view
        s, ox, oy = view._scale()
        x, y = hole_xy(hole)
        return view, QtCore.QRect(round(ox + x * s) - 12, round(oy + y * s) - 12, 24, 24), True

    def _make_levels(self) -> list[Level]:
        m = self.main
        bp, tabs = m.board_page, m.tabs
        view = bp.view
        parts = lambda: m.cfg.sim_breadboard.parts
        has = lambda k: next((p for p in parts() if p.kind == k), None)
        placed = lambda k: has(k) is not None
        picked = lambda k: view.tool == k or placed(k)
        placing = lambda k: (view.tool == k and view.pending is not None) or placed(k)
        row, col = (lambda h: bb.parse_hole(h)[0]), (lambda h: bb.parse_hole(h)[1])
        pend = lambda d: col(view.pending) if view.pending else d
        w = lambda widget: (widget, None, False)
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

        def place(o: int, kind: str, t1: str, x1: str, t2: str, x2: str) -> list:
            """The two ends of a part, each in its hole: the step after waits till they're right."""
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
                  lambda: "Not that hole" if wrong_first() else t1,
                  lambda: "Press Esc, then click the ringed hole." if wrong_first() else x1),
                S(o, lambda: ok(kind), "board", second_target,
                  lambda: "Move it to the ringed hole" if misplaced() else t2,
                  lambda: fix if misplaced() else x2),
            ]

        def far() -> str:                       # the resistor's second end: along the row from its first
            r = row(view.pending) if view.pending else "b"
            return f"{r if r in bb.ROWS else 'b'}{min(bb.COLS, pend(vcol()) + 7)}"

        def probe_target() -> tuple:
            if bp.probe_input.isVisible():
                return w(bp.probe_input)
            return w(bp.tool_buttons["select"]) if view.tool != "select" else hole(has("probe").a)

        def probe_title() -> str:
            if bp.probe_input.isVisible():
                return "Give the probe an input"
            return "Pick Select" if view.tool != "select" else "Click your probe to select it"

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
            return w(s.units) if s.row.ch.units != "mV" else w(s.per_volt)

        def mv_title() -> str:
            s = probe_strip()
            if s is None:
                return "Add a channel"
            if not s.units.isVisible():
                return "Point at this channel to open it"
            return "Set its Unit to mV" if s.row.ch.units != "mV" else "Set its Per volt"

        def mv_text() -> str:
            s = probe_strip()
            name = s.row.ch.name if s is not None else "the probe’s channel"
            return (f"The probe records on {name}, in volts at the input. Give {name} the Unit mV, and as Per volt "
                    "how many mV one volt makes. Newt then shows it in mV everywhere: live, in your recordings "
                    "and in the DataPad.")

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
            if s is None:
                return "Add a channel"
            if not s.row.ch.enabled:
                return "Switch this channel on"
            return "Tick ⚡ Stimulus" if s.stim.isVisible() else "Point at this channel to open it"

        # the input's series resistance: far above the parts', so it sends a near-constant current
        RS = 1e6
        rs_ok = lambda: has("vin") is not None and abs(has("vin").r_s - RS) <= 0.01 * RS

        def rs_target() -> tuple:
            if bp.r_s.isVisible():
                return w(bp.r_s)
            return w(bp.tool_buttons["select"]) if view.tool != "select" else hole(has("vin").a)

        def rs_title() -> str:
            if bp.r_s.isVisible():
                return "Set its Series resistance to 1 MΩ"
            return "Pick Select" if view.tool != "select" else "Click your input to select it"

        def at(kind: str, end: str, suggest):   # a part's end where it went, once placed; till then the hole suggested
            def target() -> tuple:
                h = getattr(has(kind), end, None)
                return hole(h) if h else suggest()
            return target

        def width_text() -> str:                # how many τ the Width is, and how charged that leaves the capacitor
            t, ms = tau(), m.simple_page.width.value()
            say = ("Long enough for the capacitor to finish charging, then sit there a while: you will measure "
                   "V<sub>max</sub> on that flat part. In each τ (about R C) the capacitor charges 63% of the rest "
                   "of the way: 95% by 3 τ, 99% by 5 τ.")
            if t <= 0:
                return say + " The Breadboard page gives your circuit’s time constant."
            say += f" Your circuit’s τ is {si(t, 's')} (the Breadboard page gives it too)."
            if ms > 0:
                n = ms / 1000 / t
                pct = "over 99%" if n >= 5 else f"{100 * (1 - math.exp(-n)):.0f}%"
                say += f" Your Width is {n:.2g} τ: the capacitor is {pct} charged when the pulse ends."
                if n < 6:
                    say += " How many τ should it be, to charge and then stay flat a while?"
            return say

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
            return w(m.simple_page.level)           # (a Mac's menu bar is outside the window): where the units show

        first = [
            S(0, lambda: m.cfg.backend == "simulated", "acq", lambda: w(m.btn_input_mode),
              "Press Switch to Simulated cells", "The breadboard needs no hardware."),
            S(1, lambda: tabs.is_visible("board"), "board"),
            S(2, lambda: not parts(), "board", lambda: w(bp.btn_clear),
              "Clear the board", "The example goes, so you can build your own."),
            S(3, lambda: picked("vin"), "board", lambda: w(bp.tool_buttons["vin"]),
              "Pick Input voltage", "It plays whatever the stimulator sends."),
            *place(3, "vin", "Click a hole in row a for its + end",
                   "Any column with room for four more after it. In a column, a–e are joined, and so are f–j.",
                   "Click the − rail above it for its − end", "The − rails are ground."),
            S(4, rs_ok, "board", rs_target, rs_title,
              "Far more than the parts you will add, so they barely change the current it sends: "
              "I = V / R<sub>s</sub>, its voltage over its series resistance."),
            S(5, lambda: picked("resistor"), "board", lambda: w(bp.tool_buttons["resistor"]), "Pick Resistor"),
            *place(5, "resistor", "First end: row b, the input’s column", "Same column as the + end, so the two are joined.",
                   "Second end: row b, four columns over", "Along the row, in a column of its own."),
            S(6, lambda: picked("capacitor"), "board", lambda: w(bp.tool_buttons["capacitor"]), "Pick Capacitor"),
            *place(6, "capacitor", "First end: row c, the input’s column too", "Joined to the + end and the resistor.",
                   "Second end: row c, the resistor’s far column",
                   "Beside the resistor, joined to it at both ends: the two are in parallel."),
            S(6, lambda: picked("wire"), "board", lambda: w(bp.tool_buttons["wire"]), "Pick Wire"),
            *place(6, "wire", "First end: row a, the parts’ far column", "Where the resistor and the capacitor both end.",
                   "Second end: the − rail above it", "The current now has a path to ground, through either part."),
            S(7, lambda: picked("probe"), "board", lambda: w(bp.tool_buttons["probe"]),
              "Pick Probe", "A probe is a recording site."),
            S(7, lambda: placed("probe"), "board", at("probe", "a", lambda: hole(f"d{vcol()}")),
              "Click the hole to record from", "The input’s column: the voltage across the resistor and the capacitor."),
            S(7, lambda: any(p.kind == "probe" and p.input for p in parts()), "board", probe_target,
              probe_title, "Record shows this point of the circuit on that input."),
            S(7, in_mv, "acq", mv_target, mv_title, mv_text),
            S(8, current_from_rs, "simple", setup_target, "Show the stimulus as a current",
              "Before you set the pulse. Setup ▸ Stimulus units…: tick Convert the stimulus, use <code>V / R</code> "
              "in µA, and Import from breadboard for Resistance (R), your input’s series resistance. The pulse’s "
              "Level is then typed in µA, the current the input sends (I = V / R<sub>s</sub>), and Stimulus sent "
              "reads in amperes.", menu=("setup_menu", "act_stim_units")),
            S(9, lambda: abs(volts(m.simple_page.level.value()) - 10) < 1e-6, "simple",
              lambda: w(m.simple_page.level), lambda: f"Set the pulse’s Level to {in_units(10)}",
              "Through 1 MΩ, a current you can see across your parts.", zero=lambda: [m.simple_page.level]),
            # Simple Stimulus's pulse starts out far shorter than a capacitor takes to charge
            S(9, lambda: m.simple_page.width.value() >= max(1.0, 6000 * tau()), "simple",
              lambda: w(m.simple_page.width), "Set the pulse’s Width",
              width_text, zero=lambda: [m.simple_page.width]),
            # Start sends the stimulator picked on the run bar; the quest begins with None picked
            S(10, lambda: m.stim_out is None or m.settings.value("record_stim", "none") == "simple", "acq",
              lambda: w(m.stim_mode_buttons["simple"]), "Pick the Simple stimulus",
              "Start then sends the pulse you just set to your board, again and again until you press Stop."),
            S(11, stim_on, "acq", stim_target, stim_title,
              "On a channel other than the probe’s. It then records what the stimulator sends, so each "
              "trial carries its own stimulus: when it came, and how big it was."),
            # old() >= 0: the trials there before this recording are counted now, not after it
            R(12, lambda: old() >= 0 and m.btn_rec.isChecked(), "acq", lambda: w(m.btn_rec),
              "Turn Record on", "What you record is then kept as trials."),
            R(13, lambda: self._seen("ran", m.btn_run.isChecked()), "acq", lambda: w(m.btn_run),
              "Press Start", "It acquires, and sends the stimulus."),
            # three stimuli watched (three trials kept) before Stop counts
            R(14, lambda: "ran" in self._flags and n_trials() - old() >= 3 and not m.btn_run.isChecked(), "acq",
              lambda: w(m.btn_run),
              lambda: "Press Stop" if n_trials() - old() >= 3 else f"Watch 3 stimuli: {max(0, n_trials() - old())} so far",
              lambda: ("Three trials kept." if n_trials() - old() >= 3 else
                       "Watch the capacitor charge each time. Stop once three have gone out"
                       + ("." if m.btn_run.isChecked() else ": press Start again, Record on, for the rest."))),
        ]
        sp, ap = m.simple_page, m.analysis_page
        pv = ap.pad_view
        res = lambda: has("resistor")
        cap = lambda: has("capacitor")

        def si(v: float, unit: str) -> str:     # 10000, "Ω": "10 kΩ"
            f, pre = next(((f, p) for f, p in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "µ"),
                                               (1e-9, "n")) if abs(v) >= f), (1e-12, "p"))
            return f"{v / f:.3g} {pre}{unit}"

        def typed(v: float, unit: str) -> str:  # as a student types it: 10000, "Ω": "10 kOhm"; 1e-6, "F": "1uF"
            t = si(v, unit).replace("Ω", "Ohm")
            return t.replace(" µ", "u") if unit == "F" else t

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
        n_trials = lambda: len(m.analysis_blocks())

        def old() -> int:                       # how many of them were there before
            n = n_trials()
            if "old" not in self._base and not (live() or own()):
                return n                        # an opened file's: they go at Back to Live, so not counted yet
            if live() and n < self._base.get("old", 0):
                self._base["old"] = n           # a new session since, or earlier trials deleted
            return self._first("old", n)

        def stale() -> list[int]:               # earlier trials still ticked
            hid = ap.hidden_blocks()
            return [i for i in range(min(old(), len(ap.blocks))) if i not in hid]

        def stale_item() -> tuple:              # (the row of the Trials list to untick, what it is)
            tree, left, n0 = ap.blocks_panel.tree, set(stale()), old()
            for g in range(tree.topLevelItemCount()):
                head = tree.topLevelItem(g)
                rows = [(it, it.data(0, QtCore.Qt.ItemDataRole.UserRole))
                        for it in (head.child(k) for k in range(head.childCount()))]
                rows = [(it, d[1]) for it, d in rows if isinstance(d, tuple) and d[0] == "block"]
                mine = [it for it, i in rows if i in left]
                if not mine:
                    continue
                if len(mine) == len(rows) and all(i < n0 for _, i in rows):
                    return head, "group"       # all earlier trials, all ticked: its own box unticks them at once
                return (mine[0], "trial") if head.isExpanded() else (head, "fold")
            return None, ""

        def stale_target() -> tuple:
            tree, item = ap.blocks_panel.tree, stale_item()[0]
            if item is None:
                return w(ap.blocks_panel)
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
        is_when = lambda c: c.kind == "measure" and c.key == "when"     # a Time to reach value column
        editing = lambda: getattr(pv, "_editor", None) is not None and pv._editor.isVisible()   # a column's settings open
        # the stimulus is a channel like the probe's: the one made from what was sent, or one that recorded it
        stim_chs = lambda: {P.SENT, ap.stim_channel.currentData() or P.SENT}
        probe_cols = lambda: [c for c in cols("measure") if c.channel not in stim_chs()]
        def plus() -> tuple:
            """The table's last column name, +: where a column is added."""
            k, hd = pv.first_col + len(pv.pad.columns), pv.header
            return hd.viewport(), QtCore.QRect(hd.sectionViewportPosition(k), 0, hd.sectionSize(k), hd.height()), False

        def head(c) -> tuple:
            """Column c's header on the table (+ while it has none)."""
            if c is None or c not in pv.pad.columns:
                return plus()
            k, hd = pv.pad.columns.index(c) + pv.first_col, pv.header
            return hd.viewport(), QtCore.QRect(hd.sectionViewportPosition(k), 0, hd.sectionSize(k), hd.height()), False

        def flat_why(sel, over: str = "window") -> str:
            """Why a stretch of the preview's trial isn't the flat top of the pulse, where the capacitor
            has charged (4 τ on, 98%): "none" (no stretch chosen yet), "all" (the charging too), "early",
            "late" (past the pulse's end), "off" (not on the pulse); "" when it is, or when it can't be told."""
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

        v_cols = lambda: [c for c in probe_cols() if not is_when(c)]
        flat_cols = lambda: [c for c in v_cols() if not flat_why(c.sel, c.over)]
        dragged_flat = lambda: (pv.quick_sel is not None and pv.quick_sel.is_time()
                                and not pv.quick_sel.is_point() and not flat_why(pv.quick_sel))

        def flat_text() -> str:
            bad = next((flat_why(c.sel, c.over) for c in reversed(v_cols()) if flat_why(c.sel, c.over)), "")
            why = {"none": "Your column has nowhere to measure yet. ",
                   "all": "Your column measures from where the pulse starts, the charging too, so it comes out "
                          "below V<sub>max</sub>. ",
                   "early": "Your column’s stretch starts while the capacitor is still charging. ",
                   "late": "Your column’s stretch runs past the pulse’s end, where the capacitor discharges. ",
                   "off": "Your column’s stretch is not on the pulse. "}.get(bad, "")
            return (why + "On the trace above, drag across the flat top: after the capacitor has finished "
                    "charging, before the pulse ends." + (" To give your column that stretch, open its ▾ and press Set window on the preview first."
                                                          if bad else ""))

        def flat_target() -> tuple:
            return w(pv.preview.glw) if pv.preview.glw.isVisible() else w(pv.preview.btn_fold)

        flat_title = lambda: "Drag across the flat top" if pv.preview.glw.isVisible() else "Open the preview"

        vmax_col = lambda: next((c for c in reversed(flat_cols()) if c.kind == "measure"),
                                next((c for c in reversed(pv.pad.columns) if c.kind == "measure" and not is_when(c)), None))
        uses_vmax = lambda c: re.search(r"\bV_max\b", c.expr or "") is not None
        # τ: a Time to reach value column with V_max in its Value, timed over segment B (the pulse) from its start
        tau_cols = lambda: [c for c in pv.pad.columns if is_when(c) and uses_vmax(c) and nums(c)]
        on_b = lambda c: (c.over != "row" and c.sel.first == "B" and c.sel.last == "B"
                          and c.sel.mode in ("all", "first"))
        off_b = lambda: next((c for c in reversed(tau_cols()) if not on_b(c)), None) \
            if not any(on_b(c) for c in tau_cols()) else None
        tau_target = lambda: head(off_b()) if off_b() is not None and not editing() else plus()
        tau_col = lambda: next((c for c in reversed(tau_cols()) if on_b(c)), None)

        def tau_text() -> str:
            c = off_b()
            if c is None:
                return ("+ (the table’s last column name) ▸ Measure ▸ Timing ▸ Time to reach value. τ is when the capacitor has charged 63% of "
                        "the way to V<sub>max</sub>: give that as its Value, a formula with <code>V_max</code> in it. "
                        "With Window at A stretch of each trial, click segment B under Segments: the pulse, where the charging starts. "
                        "Press Done when it’s set.")
            why = ("it times from the row’s stretch" if c.over == "row" else
                   "its Part starts after B does" if c.sel.first == "B" == c.sel.last else
                   "it isn’t timed over segment B")
            return (("" if editing() else "Double-click its header to open its settings. ")
                    + f"Not yet: {why}. τ is timed from where the charging starts, at the start of the pulse: "
                    "set Window to A stretch of each trial, click B under Segments, and keep Part at Whole (or First). "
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
        i_col = lambda: next((c for c in pv.pad.columns if c.name == "I" and nums(c)), None)
        uses_i = lambda c: re.search(r"\bI\b", c.expr or "") is not None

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
            if why == "pick":
                return ("Under Trials, set Stimulus channel to the channel that recorded the stimulus: it then "
                        "reads in amperes.")
            if why == "sent":
                return (f"Your <code>I</code> column measures {P.SENT}: the current you asked for. Pick {rec} in "
                        "its ▾: the current the input really sent, as recorded. Press Done when it’s set.")
            if why == "channel":
                return (f"Your <code>I</code> column measures {c.channel}. Pick {rec} in its ▾: the channel that "
                        "recorded the stimulus. Press Done when it’s set.")
            if why == "volts":
                return (f"{rec} reads in volts: the stimulus isn’t converted. Setup ▸ Stimulus units…: tick Convert "
                        "the stimulus, and it reads in amperes.")
            if why == "off":
                unit = pv._included_table().units.get(c.name, "")
                return (f"Your <code>I</code> column comes out at {value_of(c):.3g} {unit}; the pulse sent "
                        f"{pulse_i():.3g} {m.cfg.stim_units}. Measure it while the pulse is on, where the current "
                        "flows. Press Done when it’s set.")
            return (f"+ (the table’s last column name) ▸ Measure, on {rec}, the channel that recorded the stimulus: the current the input "
                    "sent while the pulse was on, measured, not worked out. Set its Variable name to <code>I</code>. "
                    "Press Done when it’s set.")

        named = lambda c, name: c is not None and c.name == name           # its Variable name
        titled = lambda c, title: c is not None and c.title.strip().lower() == title   # its Name (any case)
        r_one = lambda: next((c for c in formulas() if uses_i(c) and res() is not None and res().value > 0
                              and abs(si_of(c) / res().value - 1) <= 0.1), None)

        def r_text() -> str:
            c = solved(res(), 0.1)
            hint = (f" Your <code>{c.name}</code> column comes out right, but with a number for the current: use "
                    "<code>I</code>, the current you measured." if c is not None and not uses_i(c)
                    else off(res(), "Ω", 0.1))
            return ("+ (the table’s last column name) ▸ Formula. Once the capacitor has charged, all of I flows through the resistor, so "
                    "V<sub>max</sub> = I R. Solve for R with <code>V_max</code> and <code>I</code>, and give the column "
                    f"its Unit: {unit_of('V_max', 'V')} over {unit_of('I', 'A')} makes what?" + hint + " Press Done when it’s set.")

        # trials to tick: from `since()` on, those still unticked (new trials start unticked)
        def unticked(since) -> list[int]:
            hid = ap.hidden_blocks()
            return [i for i in range(min(since(), len(ap.blocks)), len(ap.blocks)) if i in hid]

        def tick_item(since) -> tuple:          # (the row of the Trials list to tick, what it is)
            tree, left = ap.blocks_panel.tree, set(unticked(since))
            for g in range(tree.topLevelItemCount()):
                head_ = tree.topLevelItem(g)
                rows = [(it, it.data(0, QtCore.Qt.ItemDataRole.UserRole))
                        for it in (head_.child(k) for k in range(head_.childCount()))]
                rows = [(it, d[1]) for it, d in rows if isinstance(d, tuple) and d[0] == "block"]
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
            if some_ticked(o, since) and ap.blocks_panel.btn_select.isVisible():
                return w(ap.blocks_panel.btn_select)
            tree, item = ap.blocks_panel.tree, tick_item(since)[0]
            if item is None:
                return w(ap.blocks_panel)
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
                return f"New trials start unticked: {n} of them {'is' if n == 1 else 'are'} not yet. " + why
            return S(o, lambda: not unticked(since), "analysis", lambda: tick_target(o, since),
                     lambda: tick_title(o, since), text)

        first += [
            S(15, lambda: tabs.is_visible("analysis"), "analysis"),
            stale_step(15),
            tick_step(15, old, "The DataPad measures the ticked ones."),
            S(16, lambda: bool(flat_cols()) or dragged_flat(), "analysis", flat_target, flat_title, flat_text),
            S(16, lambda: bool(flat_cols()), "analysis", lambda: plus(),
              "Measure V<sub>max</sub> there",
              "+ (the table’s last column name), then Measure, on the probe’s channel: which measure of that stretch gives the voltage "
              "the capacitor settles at?"),
            S(16, lambda: any(c.name == "V_max" for c in flat_cols()),
              "analysis", lambda: head(vmax_col()), "Set its Variable name to <code>V_max</code>",
              "In its settings (double-click its header to open them again). A formula calls a column by its "
              "Variable name: the next steps use this one."),
            S(16, lambda: any(c.name == "V_max" and c.title.strip().lower() == "max voltage" for c in flat_cols()),
              "analysis", lambda: head(vmax_col()), "Set its Name to Max Voltage",
              "The Name is what the table and your figures show; the Variable name is what formulas call it."),
            S(17, lambda: i_why() == "" and not editing(), "analysis", lambda: head(i_col()),
              "Add a column for I", i_text),
            S(17, lambda: i_col() is not None and i_col().title.strip().lower() == "max current" and not editing(),
              "analysis", lambda: head(i_col()), "Set its Name to Max Current",
              "What the table and your figures show; its Variable name stays <code>I</code> for the formulas."),
            S(18, lambda: any(on_b(c) for c in tau_cols()) and not editing(), "analysis", tau_target,
              lambda: "Click segment B" if off_b() is not None else "Find τ", tau_text),
            S(18, lambda: any(c.name in ("τ", "tau") for c in tau_cols() if on_b(c)) and not editing(),
              "analysis", lambda: head(tau_col()), "Set its Variable name to <code>τ</code>",
              "In its settings (double-click its header to open them again): type tau and it becomes τ. "
              "The formula for C calls τ by this name."),
            S(18, lambda: titled(tau_col(), "time constant") and not editing(), "analysis", lambda: head(tau_col()),
              "Set its Name to Time Constant", "What the table and your figures show; formulas still call it τ."),
            S(19, lambda: r_one() is not None and not editing(), "analysis", lambda: head(solved(res(), 0.1)),
              "Add a Formula column for R", r_text),
            S(19, lambda: named(r_one(), "R") and not editing(), "analysis", lambda: head(r_one()),
              "Set its Variable name to <code>R</code>", "The formula for C calls your resistance by this name."),
            S(19, lambda: named(r_one(), "R") and titled(r_one(), "resistance") and not editing(), "analysis",
              lambda: head(r_one()), "Set its Name to Resistance", "What the table and your figures show."),
            S(20, lambda: solved(cap(), 0.2) is not None and not editing(), "analysis", lambda: plus(),
              "Add a Formula column for C",
              lambda: "+ (the table’s last column name) ▸ Formula. τ is R times C. Solve for C with <code>τ</code> and your R "
                      "column’s Variable name, and give the column its Unit: "
                      f"{unit_of(getattr(tau_col(), 'name', 'τ'), 's')} over {r_unit()} makes what?"
                      + off(cap(), "F", 0.2, solved(res(), 0.1)) + " Press Done when it’s set."),
            S(20, lambda: named(solved(cap(), 0.2), "C") and not editing(), "analysis",
              lambda: head(solved(cap(), 0.2)), "Set its Variable name to <code>C</code>",
              "What formulas call it, as R and τ are called."),
            S(20, lambda: named(solved(cap(), 0.2), "C") and titled(solved(cap(), 0.2), "capacitance") and not editing(),
              "analysis", lambda: head(solved(cap(), 0.2)), "Set its Name to Capacitance",
              "What the table and your figures show."),
        ]

        # -- a family of steps from Complex Stimulus: −5 V to +5 V, 11 trials (1 V apart), 3 of each ---------------
        spg, tr = m.stimulus_page, m.trials_page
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
            return " and ".join(bad)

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
        r_col = lambda: r_all() or solved(res(), 0.1)
        c_col = lambda: c_all() or solved(cap(), 0.2)

        def scatter_of(y, by: str = ""):        # the Scatter of column y and I (either on X), on the whiteboard, or None:
            col = y()                           # a point per trial, or (by "group") per group of Combine by
            name = col if isinstance(col, str) else getattr(col, "name", None)
            return next((ch for ch in ap.canvas.every() if name is not None and isinstance(ch, ScatterChart)
                         and ((ch.xs.currentData() == "I" and name in ch.columns.ticked())       # either way round:
                              or (ch.xs.currentData() == name and "I" in ch.columns.ticked()))   # which goes on X is theirs
                         and (json.loads(ch.group).get("by") if ch.group else "") == by), None)

        plotted = lambda y: scatter_of(y) is not None

        def name_of(y):                         # a column (a Formula column, or its name) as the DataPad names it
            col = y()
            return col if isinstance(col, str) else getattr(col, "name", None)

        # every trial one estimate: a Groups chart plotted while the DataPad combined All rows pools them
        pooled = lambda ch: isinstance(ch, GroupsChart) and bool(ch.group) and json.loads(ch.group).get("by") == P.ALL_ROWS

        def spread_shown(y) -> bool:            # its spread: a Histogram of it in bins, or pooled as a box, violin or dots
            name = name_of(y)
            return name is not None and any(
                (isinstance(ch, HistogramChart) and ch.xs.currentData() == name and (ch.bin.value() or 0) > 0)
                or (pooled(ch) and name in ch.columns.ticked() and ch.show_as.currentData() in ("box", "violin", "dots"))
                for ch in ap.canvas.every())

        def sure_shown(y) -> bool:              # its mean, ± how sure of it: the SEM or the 95% CI (the SD is its spread)
            name = name_of(y)
            return name is not None and any(
                pooled(ch) and name in ch.columns.ticked()
                and ch.show_as.currentData() in ("bars", "dots") and ch.error.currentData() in ("sem", "ci95")
                for ch in ap.canvas.every())

        # rows where no current flowed: V_max and I are both noise there, so R = V_max / I is noise over noise
        def near_zero() -> int:
            try:
                i = [abs(float(v)) for v in pv._included_table().values.get("I", ()) if math.isfinite(v)]
            except Exception:
                return 0
            top = max(i, default=0.0)
            return sum(1 for v in i if v < 0.05 * top) if top > 0 else 0

        def zero_text() -> str:
            k = near_zero()
            return ((f"{k} of your rows have next to no current. " if k else "Those rows are out of the table now. ")
                    + "What is R = V<sub>max</sub> / I worth where I is 0? Filter: show only the rows you can trust. "
                    "Nothing is deleted, and every chart follows the rows the table shows.")

        all_rows = lambda: pv.pad.combine.get("by") == P.ALL_ROWS

        # -- a Groups chart of R or C shown as bars, a box, a violin and dots: the ways seen, kept
        def groups_of_rc() -> list:
            names = {name_of(r_col), name_of(c_col)} - {None}
            return [ch for ch in ap.canvas.every() if isinstance(ch, GroupsChart) and names & set(ch.columns.ticked())]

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
                return w(one)
            if not ch.show_as.isVisible():
                k = next((i for i in range(one.right.count()) if one.right.tabText(i) == "Chart"), 0)
                return one.right.tabBar(), one.right.tabBar().tabRect(k), False
            return w(ch.show_as)

        def show_title() -> str:
            ch = show_chart()
            if ch is None:
                return "Bring back a Groups chart of R or C"
            return "Change its Show as" if ch.show_as.isVisible() else "Open its Chart tab"

        def show_text() -> str:
            seen = [PS_SHOWS[k] for k in PS_SHOWS if k in shows_seen()]
            say = ("The same estimates, drawn other ways: on one chart, try three of Bars, Box, Violin and Dots. "
                   + (f"Seen so far: {', '.join(seen)}. " if seen else "")
                   + "Which shows where most of them fall? Which shows every trial? Which hides how many there are?")
            if show_chart() is None:
                say = "Pick your Groups chart of R or C to show it here. " + say
            return say

        hist_of = lambda y: name_of(y) is not None and any(
            isinstance(ch, HistogramChart) and ch.xs.currentData() == name_of(y) and (ch.bin.value() or 0) > 0
            for ch in ap.canvas.every())

        # -- the V_max figure made readable: its Figure tab, labels, a look, no key, lines at zero ------
        one = ap.single_plot
        pc = ap.plot_canvas
        fam2 = lambda: self._first("fam2", n_trials())    # trials there before the second family
        rb_col = lambda: next((c for c in pv.pad.columns if c.kind == "info" and c.key == "resistor"), None)
        by_rb = lambda: rb_col() is not None and pv.pad.combine.get("by") == rb_col().name

        def r_target() -> tuple:                # the resistor's Resistance box, once it's selected
            if bp.ohms.isVisible():
                return w(bp.ohms)
            return w(bp.tool_buttons["select"]) if view.tool != "select" else hole(res().a)

        r_title = lambda: ("Give it another value" if bp.ohms.isVisible() else
                           "Pick Select" if view.tool != "select" else "Click the resistor to select it")

        def group_head() -> tuple:              # the DataPad table's Group ▾ heading
            hd = pv.header
            return hd, QtCore.QRect(hd.sectionViewportPosition(1), 0, hd.sectionSize(1), hd.height()), False

        def rb_chart(col: str):                 # a Groups chart of this column, one group per board resistor
            if rb_col() is None:
                return None
            return next((ch for ch in ap.canvas.every() if isinstance(ch, GroupsChart) and ch.group
                         and json.loads(ch.group).get("by") == rb_col().name and col in ch.columns.ticked()), None)

        def tested(col: str):                   # that chart, with a test run on it
            ch = rb_chart(col)
            return ch if ch is not None and ch.test.currentData() and ch.show_as.currentData() \
                and (ch.scene or {}).get("notes") else None

        def test_target(col: str) -> tuple:
            ch = rb_chart(col)
            if ch is None:
                return w(pv.btn_plot)
            return w(ch.test) if ch.test.isVisible() else w(ch)

        def comparing(q) -> bool:               # a Canvas figure of the two resistors compared
            name = (q.data or {}).get("chart")
            ch = next((c for c in ap.canvas.every() if getattr(c, "name", None) == name), None) if name else None
            return ch is not None and (ch is scatter_of(lambda: "V_max", "group") or ch in (rb_chart("R"), rb_chart("C")))
        canvas_charts = lambda: [q for q in pc.panels if q.spec.get("kind") != "image"]

        def rank(q) -> int | None:              # a Canvas figure: 0 raw traces, 1 a point per trial, 2 a summary
            name = (q.data or {}).get("chart")
            ch = next((c for c in ap.canvas.every() if getattr(c, "name", None) == name), None) if name else None
            if ch is None:
                return None
            if isinstance(ch, (GroupsChart, HistogramChart)) or (isinstance(ch, ScatterChart) and ch.group):
                return 2
            return 1 if isinstance(ch, ScatterChart) else 0

        sent = lambda r: any(rank(q) == r for q in canvas_charts())

        def raw_to_summary(a) -> bool:          # an artboard reading raw → per trial → summary, left to right
            ranks = [rank(q) for q in pc.contents(a)]
            return (len(ranks) >= 3 and None not in ranks and ranks == sorted(ranks)
                    and ranks[0] == 0 and ranks[-1] == 2 and 1 in ranks)

        laid_out = lambda: any(raw_to_summary(a) for a in pc.artboards())

        def layout_text() -> str:
            a = next(iter(pc.artboards()), None)
            ranks = [rank(q) for q in pc.contents(a)] if a is not None else []
            words = {0: "raw", 1: "per trial", 2: "summary", None: "?"}
            now = (" Now, left to right: " + " → ".join(words[r] for r in ranks) + ".") if ranks else ""
            return ("Drag figures into the artboard, in reading order: the raw traces first, then a point per trial, "
                    "then the summary. A reader follows the data from what you recorded to what you concluded." + now)

        def send_target() -> tuple:             # Single Plot's (first) Send to Canvas button (no page of its own:
                                                # once sent, the Canvas shows, and the step waits for Next there)
            b = one._canvas_btns.itemAt(0)
            return w(b.widget()) if b is not None and b.widget() is not None else w(one)
        vfig = lambda: scatter_of(lambda: "V_max")
        vlook = lambda: getattr(vfig(), "look", {}) or {}
        on_fig = lambda: (vfig() is not None and one.focus_chart is vfig()
                          and one.right.tabText(one.right.currentIndex()) == "Figure")
        unit_said = lambda text: bool(re.search(r"\(\s*\S+\s*\)", text or ""))
        # the Figure tab, once opened, stays done: leaving it (Send to Canvas goes to the Canvas) undoes nothing
        fig_seen = lambda: self._seen("fig_tab", on_fig())
        labelled = lambda: fig_seen() and unit_said(vlook().get("xlabel")) and unit_said(vlook().get("ylabel"))
        sized = lambda: any(vlook().get("font") == p["font"] and vlook().get("font_ticks") == p["font_ticks"]
                            for p in F.PRESETS.values())

        first += [
            S(21, lambda: tabs.is_visible("stim"), "stim"),
            S(22, lambda: kinds()[:1] == ["base"], "stim", lambda: w(spg.btn_add), "Add a Baseline", build_text),
            S(22, lambda: kinds()[:2] == ["base", "step"], "stim", lambda: w(spg.btn_add), "Add a Step after it",
              build_text),
            S(22, lambda: kinds() == ["base", "step", "base"], "stim", lambda: w(spg.btn_add),
              "Add a Baseline after the step", build_text),
            S(23, lambda: off_simple() == "", "stim", lambda: w(spg.picture), "Time it as Simple Stimulus’s pulse",
              lambda: "A, B and C are timed as Simple Stimulus’s pulse: every trial lines up with the ones you "
                      "measured." if off_simple() == "" else f"Not yet: {off_simple()}. Give each segment the timing of the pulse you sent from Simple "
                      "Stimulus (B, the step, as long as the pulse), so every trial lines up with the ones you "
                      "measured: your V<sub>max</sub> and I stretches then fit them too. Click a segment on the "
                      "picture to set it."),
            S(24, lambda: spg.n_trials.value() == 11, "stim", lambda: w(spg.n_trials), "Make 11 trials",
              "How many different stimuli: here, eleven step sizes."),
            S(24, family_ok, "stim", lambda: w(spg.picture),
              lambda: f"Run B from {in_units(-5)} to {in_units(5)}",
              lambda: f"Trial 1 at the bottom, trial 11 at the top, evenly spaced. Click B on the picture and set "
              f"its Level to {in_units(-5)}. Under it, pick From–to and put {in_units(5)} in its to box."),
            S(25, lambda: tr.repeats.value() == 3, "stim", lambda: w(tr.repeats), "Repeat each 3 times",
              "Three of each size: 33 trials, so each size has a spread to see."),
            S(25, lambda: names_board(m.stimulus.name), "stim", lambda: w(spg.name),
              lambda: f"Name it {board_name()}",
              lambda: f"Type <code>{board_name()}</code> in Name, for the circuit these trials go through (Ohm "
                      "becomes Ω, u becomes µ). Every trial of the family takes the name, and the DataPad makes each "
                      "name a series: a second circuit, named for its parts, is then a series of its own."),
            R(26, lambda: fam() >= 0 and (m.stim_out is None or m.settings.value("record_stim", "none") == "complex"),
              "acq", lambda: w(m.stim_mode_buttons["complex"]), "Pick the Complex stimulus",
              "Start then runs Complex Stimulus’s trials."),
            R(27, lambda: fam() >= 0 and m.btn_rec.isChecked(), "acq", lambda: w(m.btn_rec), "Turn Record on",
              "Each stimulus is kept as a trial of its own."),
            R(27, lambda: self._seen("family", tr.running), "acq", lambda: w(m.btn_run), "Press Start",
              "It runs all 33 trials."),
            R(27, lambda: "family" in self._flags and not tr.running and not m.btn_run.isChecked(), "acq",
              lambda: w(m.run_plan) if tr.running else w(m.btn_run),
              lambda: "Let all 33 go out" if tr.running else "Press Stop",
              lambda: "The run bar counts them." if tr.running else "The family is recorded."),
            S(28, lambda: tabs.is_visible("analysis"), "analysis"),
            tick_step(28, fam, "Tick the family’s: the DataPad’s columns then cover every trial."),
            S(29, lambda: plotted(lambda: "V_max"), "analysis", lambda: w(pv.btn_plot),
              "Plot V<sub>max</sub> against I", "Plot…, a point for each trial. What should it look like, if the "
              "resistor obeys Ohm’s law?"),
            S(30, fig_seen, "singleplot", lambda: w(one.right), "Open its Figure tab",
              "Beside the chart: how it looks in a report."),
            S(30, labelled, "singleplot", lambda: w(one.t_y), "Say what each axis shows",
              "Type a Y label and an X label, each with its units in brackets. A reader shouldn’t need the "
              "DataPad to read it; V_max gets a true subscript."),
            S(30, lambda: labelled() and sized(), "singleplot", lambda: w(one.preset_box), "Size it for where it goes",
              "Paper, Poster, Slide or Notebook sets its text, lines and points together."),
            S(30, lambda: labelled() and sized() and vlook().get("legend") == "off", "singleplot",
              lambda: w(one.legend), "Take away the legend", "One series needs no legend: set its Position to None."),
            S(30, lambda: labelled() and sized() and vlook().get("legend") == "off" and bool(vlook().get("zero")),
              "singleplot", lambda: w(one.zero), "Add zero lines",
              "Does the line pass through 0 V at 0 A, as Ohm’s law says it should?"),
            # the finished figure onto the Figure Canvas, where figures are laid out together
            S(30, lambda: any(getattr(vfig(), "name", None) and (q.data or {}).get("chart") == vfig().name
                              for q in ap.plot_canvas.panels), "", send_target, "Send it to the Canvas",
              "The Figure Canvas lays your figures out together, as a page of a paper or a poster. What you send is "
              "kept as it looks now."),
            S(31, lambda: plotted(r_col), "analysis", lambda: w(pv.btn_plot), "Plot R against I",
              "Does the resistance depend on the current?"),
            S(32, lambda: plotted(c_col), "analysis", lambda: w(pv.btn_plot), "Plot C against I",
              "And the capacitance? If some points are off, look at which ones: what is different about them?"),
            # -- summing up: every trial an estimate of one resistor and one capacitor ----------------
            S(33, lambda: near_zero() == 0 and len(nums(i_col())) >= 10 if i_col() else False, "analysis",
              lambda: w(pv.btn_filter), "Leave out the rows with no current", zero_text),
            S(34, lambda: spread_shown(r_col), "analysis", lambda: w(pv.btn_plot), "Show how your R values spread",
              "Every trial left is one estimate of one resistor: where do most of them fall, and how far do the rest "
              "stray? Plot… a chart that shows how one column’s values spread, over all of them at once."),
            S(35, all_rows, "analysis", lambda: w(pv.btn_combine), "Combine all the rows",
              "Combine by ▸ All rows: the table becomes one row, each column’s mean and its spread over every trial "
              "left. A chart plotted now pools them too."),
            S(35, lambda: sure_shown(r_col), "analysis", lambda: w(pv.btn_plot),
              "Show your best R, and how sure of it you are",
              "Your best guess at R is the mean of your estimates. Plot… it from the combined table: which error bar "
              "says how far the true mean could be from yours?"),
            S(36, lambda: spread_shown(c_col), "analysis", lambda: w(pv.btn_plot), "Show how your C values spread",
              "Now the capacitor: do the estimates of C spread more than those of R, or less? Why might they?"),
            S(36, lambda: sure_shown(c_col), "analysis", lambda: w(pv.btn_plot),
              "Show your best C, and how sure of it you are",
              "Your best C, with the error bar that says how sure of it you can be."),
            # -- the same numbers, other charts: a chart's type changed, a histogram, a point per group --------
            S(37, lambda: len(shows_seen()) >= 3, "singleplot", show_target, show_title, show_text),
            S(37, lambda: hist_of(r_col) or hist_of(c_col), "analysis", lambda: w(pv.btn_plot),
              "Count them in bins", "Plot… ▸ Histogram of R (or C), then type a bin width in its settings. "
              "How does it show the spread that a box doesn’t?"),
            S(38, lambda: pv.pad.combine.get("by") == "group", "analysis", lambda: w(pv.btn_combine),
              "Combine the rows by group",
              "Combine by ▸ Group: the table then shows each group’s mean and spread, one row per step size, where "
              "it showed one row per trial."),
            S(38, lambda: scatter_of(lambda: "V_max", "group") is not None, "analysis", lambda: w(pv.btn_plot),
              "Plot V<sub>max</sub> against I, a point per group",
              "Plot… from the combined table: one point per step size, ± its spread. Put it beside your plot of a "
              "point per trial: what does each show that the other hides?"),
            # -- related figures on one artboard of the Figure Canvas, raw → per trial → summary; then exported ----
            S(39, lambda: sent(0), "analysis", lambda: w(ap.canvas.floating.btn_add), "Send a figure of the raw traces",
              "+ Add chart ▸ Response shows the trials you recorded. Double-click it to open it in Single Plot, give it "
              "labels, then Send to Canvas."),
            S(39, lambda: sent(0) and sent(1) and sent(2), "analysis", lambda: w(ap.canvas),
              "Send a summary figure too",
              "Your Groups chart, a Histogram or the point per group: open it in Single Plot and Send to Canvas. "
              "Your V<sub>max</sub> against I, a point per trial, is there already."),
            S(39, lambda: bool(pc.artboards()), "plotcanvas", lambda: w(pc._tool_btn["artboard"]), "Draw an artboard",
              "Artboard, then drag a wide box on the page: one panel of related figures, in real millimetres. Pick it "
              "and type x, y, w and h to set it exactly. Figures in it move with it."),
            S(39, laid_out, "plotcanvas", lambda: w(pc.view), "Raw to summary, left to right", layout_text),
            S(40, lambda: pc.boards_exported > self._first("boards_exported", pc.boards_exported), "plotcanvas",
              lambda: w(pc.btn_export), "Export one artboard",
              "Click an artboard’s dashed edge to pick it, then Export…: the file is that artboard alone, at its size."),
            # -- a second resistor: the family again, then the two compared, with a test of each difference ----
            # Done once already, so no pointing the way: what to do, and the earlier steps to look back at.
            S(41, lambda: (fam2(), res() is not None
                           and abs(res().value / self._first("r_first", res().value) - 1) > 0.2)[1],
              "", None, "On your own: change the resistor",
              lambda: f"Give the resistor another value, half or twice "
                      f"{si(self._first('r_first', res().value if res() else 0), 'Ω')}, say, and leave everything "
                      "else as it is. You've done each part of this before: click back to an earlier step in the "
                      "list to see how it was done."),
            S(41, lambda: names_board(m.stimulus.name),
              "", None, "On your own: name the stimulus for the new circuit",
              "As you named the first family, for the parts on the board now. Click back to “Repeat each 3 times, "
              "and name it” to see how."),
            R(42, lambda: n_trials() - fam2() >= 33 and not tr.running and not m.btn_run.isChecked(), "", None,
              "On your own: record the same family",
              lambda: f"The same 33 trials, through the new circuit, each kept: {max(0, n_trials() - fam2())} of 33 so "
                      "far. Click back to “Record the family” to see how it was done."),
            S(43, lambda: not unticked(fam2), "", None, "On your own: tick the new family",
              "Your columns then measure the new trials as they did the first: nothing to build again. Click back to "
              "“Tick the family” to see how."),
            # -- new from here (series, comparing them, tests): guided in full again, as the first time ----------
            S(44, lambda: {"shape", "list"} <= set(pv.pad.group_from) and pv.pad.series_from == "shape",
              "analysis", group_head, "A series for each circuit, a group for each step",
              "Click the table’s Group ▾. Groups come from the Trials list (one step size of one stimulus) and "
              "Stimulus shape, the name you gave it; Series is Stimulus shape: each circuit you named is a series, "
              "its steps the groups in it. Tick and pick them if they aren't already."),
            S(45, lambda: pv.pad.combine.get("by") == "group" and one.focus_chart is scatter_of(lambda: "V_max", "group")
              and one.focus_chart is not None, "analysis",
              lambda: w(pv.btn_combine) if pv.pad.combine.get("by") != "group" else w(ap.canvas),
              "See both resistors in one figure",
              "With Combine by Group, double-click your V<sub>max</sub> against I, a point per group, to open it: a line "
              "for each resistor now. Which line is steeper, and by how much should it be?"),
            S(46, lambda: rb_col() is not None, "analysis", lambda: plus(), "Add a column for the board’s resistor",
              "+ (the table’s last column name) ▸ Trial ▸ Board resistor: each trial’s own, from the breadboard it was "
              "recorded from. Nothing to type."),
            S(46, lambda: by_rb(), "analysis", lambda: w(pv.btn_combine), "Combine by Board resistor",
              "Combine by ▸ Board resistor: one row for each resistor, every trial of it pooled."),
            S(46, lambda: tested("R") is not None, "analysis", lambda: test_target("R"), "Is R different? Test it",
              lambda: ("Plot… a Groups chart of R from the combined table: a bar, box or violin for each resistor. "
                       if rb_chart("R") is None else
                       "In its settings, pick a Test. Welch’s t-test compares the means without assuming the spreads "
                       "are equal; Mann–Whitney U compares ranks. ")
                      + "Does p say the two resistors differ? Does the difference match the parts you put on the board?"),
            S(47, lambda: tested("C") is not None, "analysis", lambda: test_target("C"), "And C? Test it too",
              "The same for C: a Groups chart of C from the combined table, with a Test. You didn’t change the "
              "capacitor. What should p be, and what does a big p not prove?"),
            S(48, lambda: any(sum(1 for q in pc.contents(a) if comparing(q)) >= 2 for a in pc.artboards()),
              "plotcanvas", lambda: w(pc._tool_btn["artboard"]), "Lay out the comparison",
              "Send the two-line V<sub>max</sub> against I and your tested Groups charts to the Canvas, then draw an "
              "artboard round them (or drag them into a new one): one panel that compares the two resistors."),
        ]

        def one_pulse() -> None:
            """Quest 1 sends one stimulus: Simple Stimulus at its defaults (a single pulse), keeping
            how trials are saved. None is picked on the run bar and no channel is ticked ⚡ Stimulus:
            the student picks Simple and ticks one."""
            keep = {k: sp.values()[k] for k in ("windows", "before", "after")}
            sp.halt()
            sp._set_values({**SS.DEFAULTS, **keep})
            sp._changed()
            if not m.btn_run.isChecked():
                m.set_record_stim("none")
            if not tr.running:                  # Complex Stimulus: no segments yet, one trial, one of each
                m.set_stimulus(Stimulus(shape="segments", parts=[]))
                spg.n_trials.setValue(1)
                tr.repeats.setValue(1)
                spg.refresh()
            if m.cfg.stim_monitor and not m.btn_run.isChecked() and not m.recorder.recording:
                m._stim_monitor_moved("")

        return [
            Level("Your first circuit",
                  "Build a resistor and a capacitor side by side on the breadboard, fed a near-constant current,<br>"
                  "probe them, record what a pulse does, and work out R and C.",
                  "You built a circuit, probed it, recorded it, worked out R and C from V<sub>max</sub>, the current you "
                  "measured and τ, showed how your estimates spread and how sure of them you can be, drew them in other kinds "
                  "of chart, plotted a point per trial and a point per group, laid out your figures, and compared a "
                  "second resistor with the first, testing each difference.",
                  ("Switch to Simulated cells", "Open the Breadboard simulator", "Clear the board",
                   "Place an input voltage", "Give it a series resistance", "Add a resistor",
                   "Add a capacitor beside it, and ground them", "Probe them", "Show the stimulus as a current", "Set the pulse", "Pick the Simple stimulus", "Record the stimulus too",
                   "Turn Record on", "Press Start", "Stop the recording", "Tick your trials",
                   "Measure V<sub>max</sub>", "Measure I", "Find τ",
                   "Solve for R", "Solve for C", "Open Complex Stimulus", "Build baseline, step, baseline",
                   "Time it as Simple Stimulus’s", "Make a family of 11", "Repeat each 3 times, and name it",
                   "Pick the Complex stimulus", "Record the family", "Tick the family", "Plot V<sub>max</sub> against I",
                   "Make the figure readable", "Plot R against I", "Plot C against I",
                   "Leave out the rows with no current", "Show how R spreads", "Show your best R, and how sure", "The same for C",
                   "Show it other ways", "A point per trial, a point per group",
                   "Lay out raw to summary", "Export an artboard",
                   "Change the resistor, and rename", "Record the family again", "Tick the new family",
                   "A series for each circuit", "See both resistors in one figure", "Is R different?",
                   "Is C different?", "Lay out the comparison"), first,
                  start=one_pulse, xp=QUEST_XP["circuit"], help=FIRST_HELP, key="circuit"),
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
        for x in (self.overlay, self.foot, self.log, self.pill, self.card, self.party):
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
        """Begin a quest straight away (the Start page's card has already said what it is)."""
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
        """A guide read to its end: (its points the first time, else 0; a rank it reached, or "")."""
        have = guides_read(self.main.settings)
        if file in have:
            return 0, ""
        was = self.xp()
        self.main.settings.setValue("guides_read", ",".join(sorted(have | {file})))
        now_ = self.xp()
        self.moved.emit()
        return now_ - was, RANKS[rank_of(now_)][0] if rank_of(now_) > rank_of(was) else ""

    def begin(self) -> None:
        self._build()
        self.state, self.step, self.hidden, self._key, self._go, self._review = "on", 0, True, None, -1, None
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
                if self.step < len(s):
                    st = s[self.step]            # a number box about to be ringed is emptied, once
                    if st.zero is not None and self.step not in self._zeroed and not now:
                        self._zeroed.add(self.step)
                        self._empty(st.zero())
                    self._keep_blank()
                if self.step >= len(s):
                    self.state = "done"
                    self.timer.stop()
                    self._unblank()
                    before = self.done_levels()
                    after = before | {self.levels[self.level].key}
                    was, now_ = self.xp(before), self.xp(after)
                    self.gained = (now_ - was, RANKS[rank_of(now_)][0] if rank_of(now_) > rank_of(was) else "")
                    save_done(self.main.settings, after)
            self.refresh()
        except Exception:
            self._fail()

    def _ends_objective(self, k: int) -> bool:
        """Step k is its objective's last and rings something: once done, it waits for Next."""
        s = self.steps
        return s[k].target is not None and (k + 1 >= len(s) or s[k + 1].obj != s[k].obj)

    def review(self, o: int) -> None:
        """An objective clicked in the list. An earlier one is shown again, as done: its callout and
        help, where its button is. The one under way (or Back to current) returns to it."""
        if self.state != "on" or self.step >= len(self.steps) or o > self.steps[self.step].obj:
            return
        if o != self.steps[self.step].obj and not self.reviewable(o):
            return
        self._review = None if o == self.steps[self.step].obj else o
        self._key = None
        self.refresh()

    def reviewable(self, o: int) -> bool:
        """Every objective can be shown again: the button it rang, the page it opened (its tab), or
        else its own row in the list."""
        return any(st.obj == o for st in self.steps)

    def _shown_step(self) -> Step:
        """The step the callout is about: the one under way, or an earlier objective's last."""
        if self._review is None:
            return self.steps[self.step]
        k = [i for i, st in enumerate(self.steps) if st.obj == self._review]
        return self.steps[([i for i in k if self.steps[i].target is not None] or k)[-1]]

    def next(self) -> None:
        """The callout's Next: on to the next objective, once this one is done (from an earlier
        objective shown again: back to the one under way)."""
        if self._review is not None:
            self.review(self.steps[self.step].obj)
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
        self.state = "off"
        self.timer.stop()
        self._blank.clear()
        try:
            self._track(None)
        except Exception:
            pass
        if self._built:
            self.party.stop()
            for x in (self.overlay, self.log, self.pill, self.card):
                x.hide()

    def answer(self) -> None:
        """The list's own button: a step that asks for a thought, not a press, is done."""
        if self.state == "on" and self.step < len(self.steps) and self.steps[self.step].ask:
            self._flags.add(f"ask:{self.steps[self.step].ask}")
            self.tick()

    def _target(self) -> tuple:
        """What to ring now: (target or None, title, text). The step's own button, or the
        tab that leads to its page."""
        st, tabs = self._shown_step(), self.main.tabs
        if st.page and not tabs.is_visible(st.page):
            pane = tabs.panes[0]
            gi = next(i for i, g in enumerate(pane.groups) if g[0] == pane.group_of[st.page])
            name = pane.names[st.page]
            if pane.bar.currentIndex() != gi:
                return (pane.bar, pane.bar.tabRect(gi), False), f"Open {pane.groups[gi][1]}", f"{name} is on this tab."
            kids = pane.groups[gi][2]
            return (pane.sub_bar, pane.sub_bar.tabRect(kids.index(st.page)), False), f"Open {name}", ""
        if st.target is None and self._review is not None and st.page:
            pane = tabs.panes[0]                # an objective that opened a page: ring its tab
            gi = next(i for i, g in enumerate(pane.groups) if g[0] == pane.group_of[st.page])
            name = pane.names[st.page]
            kids = pane.groups[gi][2]
            if len(kids) > 1 and pane.sub_bar.isVisible():
                return (pane.sub_bar, pane.sub_bar.tabRect(kids.index(st.page)), False), name, f"{name} is on this tab."
            return (pane.bar, pane.bar.tabRect(gi), False), pane.groups[gi][1], f"{name} is on this tab."
        said = lambda x: x() if callable(x) else x
        if self._review is None:
            return (st.target(), said(st.title), said(st.text)) if st.target is not None else (None, "", "")
        row = (self.log.rows[st.obj], None, False), said(st.title) or self.lv.objectives[st.obj], said(st.text)
        if st.target is None:                   # nothing it rang: its row in the list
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

    def _reveal(self, w: QtWidgets.QWidget) -> None:
        p = w.parentWidget()
        while p is not None and p is not self.main:
            if isinstance(p, QtWidgets.QScrollArea):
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
            target, title, text = self._target()
            self._track(target[0] if target else None)
            key = (target[0], target[1]) if target else None
            if key != self._key:
                self._key = key
                if target:
                    self._reveal(target[0])
                    self._soon()                # placed again once the page has scrolled
            st, back = self._shown_step(), self._review is not None
            self._mark(st.menu)
            o, live, running = st.obj, self.steps[self.step].obj, m.btn_run.isChecked()
            ask = st.ask if not back and (not st.page or m.tabs.is_visible(st.page)) else ""
            if ask:
                self.hidden = False             # its button is in the list
            self.log.show_progress(self.lv, live, mode, ask, self._review)
            self.pill.setText(f"◆  Quest: {live} of {n}")
            self.pill.adjustSize()
            held = back or (self._ends_objective(self.step) and st.done())
            self.foot.set(self.lv.help.get(o, ()), held, back)
            ring = self._ring(target) if target else None
            self._place(ring)                   # the list first, clear of the ring: the callout keeps clear of both
            self.overlay.show_step(ring, bool(target and target[2]),
                                   (f"Quest · {o + 1} of {n}", title, text), dim=not running and not ask,
                                   pulse=not running and not held, avoid=(self.pill if self.hidden else self.log).geometry(),
                                   foot=self.foot.key)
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
        self.log.setVisible(on and not self.hidden)
        self.pill.setVisible(on and self.hidden)
        self.card.setVisible(card)
        for x in (self.overlay, self.foot, self.log, self.pill, self.card):
            x.raise_()
        if self.state == "done":                # its parts dance on the card
            self.party.show_for(self.level, self.card.geometry(), m.rect())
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
        it there; the card in the middle."""
        m = self.main
        bar = m.findChild(QtWidgets.QStatusBar)
        bottom = m.height() - 14 - (bar.height() if bar is not None and bar.isVisible() else 0)
        for x in (self.log, self.pill):
            right = QtCore.QRect(m.width() - x.width() - 14, bottom - x.height(), x.width(), x.height())
            left = right.translated(14 - right.x(), 0)
            x.move((left if ring is not None and right.intersects(ring) and not left.intersects(ring)
                    else right).topLeft())
        self.card.move((m.width() - self.card.width()) // 2, (m.height() - self.card.height()) // 2)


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
        self.phase = 0.0
        self.beat = QtCore.QTimer(self)
        self.beat.setInterval(50)
        self.beat.timeout.connect(self._beat)

    def show_step(self, ring, rnd: bool, lines: tuple, dim: bool, pulse: bool,
                  avoid: QtCore.QRect | None = None, foot: str = "") -> None:
        new = (ring, rnd, lines, dim, False, avoid, foot)
        changed = new != (self.ring, self.round, self.lines, self.dim, self.veil, self.avoid, self.foot_key)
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
        x, y = min(spots, key=cost)             # (the first of the best)
        self.box = QtCore.QRect(max(8, min(self.width() - w - 8, x)), max(8, min(self.height() - h - 8, y)), w, h)
        if fh:
            self.foot.setGeometry(self.box.x(), self.box.y() + h - fh, w, fh)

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
    """The bottom of the callout, over it (the overlay is deaf to the mouse): the objective's help,
    each link a guide at its section, then Next, grey until the objective is done."""

    def __init__(self, main, quest):
        super().__init__(main)
        self.key = ""
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(12, 4, 12, 10)
        v.setSpacing(7)
        self.rule = QtWidgets.QFrame()
        self.rule.setFixedHeight(1)
        self.rule.setStyleSheet("background: #343c4d;")
        v.addWidget(self.rule)
        self.links = QtWidgets.QLabel()
        self.links.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.links.setWordWrap(True)
        self.links.linkActivated.connect(quest.open_help)
        v.addWidget(self.links)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.state = QtWidgets.QLabel()
        self.next = QtWidgets.QPushButton("Next ›")
        self.next.setObjectName("questNext")
        self.next.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.next.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)    # a number box being typed in keeps its focus
        self.next.clicked.connect(quest.next)
        self.next.setStyleSheet(f"#questNext {{ background: {AMBER}; color: {NIGHT}; border: none; border-radius: 11px; "
                                "padding: 3px 13px; font-weight: 600; } "
                                "#questNext:disabled { background: #353c4c; color: #717b8f; }")
        row.addWidget(self.state)
        row.addStretch(1)
        row.addWidget(self.next)
        v.addLayout(row)
        for lab in (self.links, self.state):
            f = lab.font()
            if f.pointSizeF() > 0:
                f.setPointSizeF(f.pointSizeF() * 0.92)
            lab.setFont(f)

    def set(self, links: tuple, done: bool, back: bool = False) -> None:
        """back: an earlier objective shown again, done before; its button returns to the one under way."""
        html = "<br>".join(f"<a href='{href}' style='color:#ffd68a; text-decoration:none'>"
                           f"<span style='color:#8c96a8'>{kind}</span>&nbsp;&nbsp;{what} ›</a>"
                           for kind, href, what in links)
        if html != self.key:
            self.key = html
            self.links.setText(html)
            self.links.setVisible(bool(links))
            self.rule.setVisible(bool(links))
        self.state.setText("✓ Done earlier" if back else "✓ Done" if done else "Not done yet")
        self.state.setStyleSheet(f"color: {'#8fd19e' if done else '#8c96a8'};")
        self.next.setText("Back to current ›" if back else "Next ›")
        self.next.setEnabled(done)

    def height_for(self, w: int) -> int:
        lay = self.layout()
        lay.activate()
        return lay.totalHeightForWidth(w) if lay.hasHeightForWidth() else lay.totalSizeHint().height()


class _Party(QtWidgets.QWidget):
    """A quest done: its parts dance on the "Quest complete" card, more of them and more to it
    with each level (quest_celebration_mockup.html). The breadboard's own symbols, standing on
    their two leads. Over the card and transparent to the mouse; just the space around the card,
    so little of the window is drawn again. It runs for LAST seconds, then they stand still."""
    LAST = (10.0, 16.0, 24.0)                   # s of dancing, by level
    COL = {"R": "#d9952b", "C": "#2aa7cc"}      # the board's part colours, a shade brighter for the veil
    BITS = (AMBER, "#d9952b", "#2aa7cc", "#7c4dff", "#43a047", "#c2185b")

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(_Flag.WA_NoSystemBackground, True)
        self.setAttribute(_Flag.WA_TransparentForMouseEvents, True)
        self.level: int | None = None           # which dance is going (None: none)
        self.card = QtCore.QRect()              # the card, in this widget
        self.t = 0.0
        self.clock = QtCore.QElapsedTimer()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._step)
        self.bits: list = []                    # confetti: [x, y, vx, vy, w, h, turn, spin, colour, age]
        self.charges: list = []                 # + and − let go by a capacitor: [x, y, vx, vy, sign, age]
        self._beat = self._bar = -1
        self._rng = random.Random()

    def show_for(self, level: int, card: QtCore.QRect, window: QtCore.QRect) -> None:
        """Dance for quest `level` (0-based) on `card` (in the window); again each time the card comes up."""
        box = card.adjusted(-210, -300, 210, 80).intersected(window)
        if box != self.geometry():
            self.setGeometry(box)
        self.card = card.translated(-box.topLeft())
        if self.level is None:
            self.level = min(level, len(self.LAST) - 1)
            self.t, self.bits, self.charges, self._beat, self._bar = 0.0, [], [], -1, -1
            self.clock.start()
            self.timer.start()
        self.show()

    def stop(self) -> None:
        self.timer.stop()
        self.level, self.bits, self.charges = None, [], []
        self.hide()

    # -- time ---------------------------------------------------------------------------
    def _step(self) -> None:
        t = self.clock.elapsed() / 1000.0
        dt, self.t = min(0.05, t - self.t), t
        self._events(t)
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
        if t >= self.LAST[self.level or 0] and not self.bits and not self.charges:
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

    def _events(self, t: float) -> None:
        """What happens on a beat or a bar (120 beats a minute, four to the bar)."""
        p = t / 0.5
        beat, bar, first = math.floor(p), math.floor(p / 4), self._bar < 0
        left, wide, floor, live = self.card.left(), self.card.width(), self.card.top() + 1, t < self.LAST[self.level]
        if self.level == 0:
            if live and beat != self._beat and t < 8 and beat % 2 == 0:
                self._charge(left + wide * 0.64 - 6, floor - 52, 1)
                self._charge(left + wide * 0.64 + 6, floor - 52, -1)
        elif self.level == 1:
            if first:
                self._burst(70, left + wide / 2, floor - 30, 1.9, 520)
        elif bar != self._bar and live:
            if first:
                self._burst(90, left + wide / 2, floor - 40, 2.2, 640)
                self._burst(40, left - 96, self.card.top() + 40, 1.4, 520)
                self._burst(40, left + wide + 96, self.card.top() + 40, 1.4, 520)
            else:                               # the top of the curve: the capacitors let their charges go
                for i in (1, 3):
                    for n in range(5):
                        self._charge(left + wide * (0.1 + 0.2 * i) + (n - 2) * 5, floor - 50, 1 if n % 2 else -1)
                if bar % 2 == 0:
                    self._burst(26, left - 20, floor - 20, 1.2, 460)
                    self._burst(26, left + wide + 20, floor - 20, 1.2, 460)
        self._beat, self._bar = beat, bar

    # -- drawing ------------------------------------------------------------------------
    def _part(self, q: QtGui.QPainter, kind: str, x: float, y: float, s: float, up: float = 0.0, lean: float = 0.0,
              kl: float = 0.0, kr: float = 0.0, squash: float = 0.0, glow: float = 0.0, t: float = 0.0,
              label: tuple = ()) -> QtCore.QPointF:
        """A resistor ("R") or capacitor ("C") standing on its two leads, (x, y) the floor under its
        middle, s its size. up: px off the floor; lean: rad; kl, kr: its left and right foot kicked
        out (0 to 1); squash: −1 to 1; glow: a capacitor's charge (0 to 1). Returns where its head is."""
        P_, Pen = QtCore.QPointF, QtGui.QPen
        half, hip, reach = 24 * s, 30 * s, 7 * s
        cx, cy, c, n = x, y - hip - up, math.cos(lean), math.sin(lean)
        lift = max(0.0, up - reach)             # the leads stretch a little, then the feet leave the floor
        body, plates, feet = QtGui.QPainterPath(), QtGui.QPainterPath(), []
        for k, sign in enumerate((-1, 1)):
            hx, hy = cx + sign * half * c, cy + sign * half * n
            a = (kr if k else kl) * 1.25 * -sign           # a kick swings the lead outward about its hip
            dx, dy = x + sign * (half + 3 * s) - hx, y - lift - hy
            foot = P_(hx + dx * math.cos(a) - dy * math.sin(a), hy + dx * math.sin(a) + dy * math.cos(a))
            feet.append(foot)
            body.moveTo(hx, hy)
            body.lineTo(foot)
        at = lambda u, v: P_(cx + u * c - v * n, cy + u * n + v * c)      # in the body's own frame
        if kind == "R":                         # a zig-zag, as on the board
            amp = (6 + 2.5 * squash) * s
            body.moveTo(at(-half, 0))
            for k in range(6):
                body.lineTo(at(-half + 2 * half * (k + 0.5) / 6, amp if k % 2 else -amp))
            body.lineTo(at(half, 0))
        else:                                   # two plates
            gap, tall = (4 + 1.5 * squash) * s, 11 * s
            for sign in (-1, 1):
                body.moveTo(at(sign * half, 0))
                body.lineTo(at(sign * gap, 0))
                plates.moveTo(at(sign * gap, -tall))
                plates.lineTo(at(sign * gap, tall))
            if glow > 0.02:                     # charged: the gap lights up
                lit = QtGui.QColor(AMBER)
                lit.setAlphaF(min(1.0, 0.25 + 0.6 * glow))
                pen = Pen(lit, max(1.0, 2 * gap - 3 * s))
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
        blink = (t % 3.1) < 0.12                # its eyes
        q.setPen(QtCore.Qt.PenStyle.NoPen)
        for u in (-5.5 * s, 5.5 * s):
            eye = at(u, -(13 if kind == "R" else 16) * s)
            q.setBrush(QtGui.QColor("#ffffff"))
            q.drawEllipse(eye, 3 * s, 3 * s)
            q.setBrush(QtGui.QColor(NIGHT))
            q.drawEllipse(eye, 1.6 * s, (0.4 if blink else 1.6) * s)
        if label:                               # R with a real subscript, over its head
            big, small = QtGui.QFont(self.font()), QtGui.QFont(self.font())
            big.setBold(True)
            small.setBold(True)
            big.setPixelSize(12)
            small.setPixelSize(9)
            w0 = QtGui.QFontMetricsF(big).horizontalAdvance(label[0])
            w1 = QtGui.QFontMetricsF(small).horizontalAdvance(label[1]) if len(label) > 1 else 0.0
            lx, ly = x - (w0 + w1) / 2, cy - 26 * s
            q.setPen(QtGui.QColor(255, 255, 255, 230))
            q.setFont(big)
            q.drawText(P_(lx, ly), label[0])
            if len(label) > 1:
                q.setFont(small)
                q.drawText(P_(lx + w0, ly + 3), label[1])
        return P_(cx, cy - 20 * s)

    def paintEvent(self, e) -> None:
        if self.level is None:
            return
        q = QtGui.QPainter(self)
        q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        P_, Pen, white = QtCore.QPointF, QtGui.QPen, QtGui.QColor("#ffffff")
        t, last = self.t, self.LAST[self.level]
        still = t >= last
        e_ = 0.0 if still else min(1.0, (last - t) / 1.5)        # how much they move: easing to rest at the end
        p = t / 0.5
        beat = math.floor(p)
        hop = lambda v: abs(math.sin(math.pi * v))
        left, top, wide, tall = self.card.left(), self.card.top(), self.card.width(), self.card.height()
        floor = top + 1

        if self.level == 0:                     # a two-step: the resistor and the capacitor
            for i, (kind, x) in enumerate((("R", left + wide * 0.36), ("C", left + wide * 0.64))):
                v = p + i * 0.5
                side, kick = math.floor(v) % 2, 0.55 * hop(v) * e_
                self._part(q, kind, x, floor, 1.15, 9 * hop(v) * e_, 0.13 * math.sin(math.pi * v) * (-1 if i else 1) * e_,
                           0 if side else kick, kick if side else 0, math.cos(2 * math.pi * v) * e_, t=t + i)

        elif self.level == 1:                   # the sweep: one after another, each jump higher than the last
            k = 8.0 if still else p % 8         # behind them: five points, one a beat, then the line fitted to them
            x0, y0, x1, y1 = left + 60, floor - 16, left + wide - 60, floor - 150
            q.setPen(Pen(QtGui.QColor(255, 255, 255, 90), 1))
            q.drawPolyline(QtGui.QPolygonF([P_(x0 - 16, y0 - 150), P_(x0 - 16, y0 + 4), P_(x1 + 16, y0 + 4)]))
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(QtGui.QColor(AMBER))
            for i in range(5):
                if i <= k:
                    u, r = (i + 0.5) / 5, 4.5 * min(1.0, (k - i) * 3)
                    q.drawEllipse(P_(x0 + (x1 - x0) * u, y0 + (y1 - y0) * u + (5, -6, 4, -3, 6)[i]), r, r)
            if k > 5:
                u = min(1.0, (k - 5) / 1.2)
                q.setPen(Pen(white, 2))
                q.drawLine(P_(x0, y0), P_(x0 + (x1 - x0) * u, y0 + (y1 - y0) * u))
            for i, (kind, label) in enumerate((("R", ("R", "1")), ("C", ("C",)), ("R", ("R", "2")))):
                v = p / 2 - i * 0.3
                jumping = v > 0 and v % 2 < 1
                step = max(0.0, math.sin(math.pi * (v % 2)))
                up = (14 + 9 * (math.floor(v / 2 + 8) % 4)) * step * step if jumping else 3 * hop(p)
                kick = 0.5 * step * e_ if jumping else 0.0
                self._part(q, kind, left + wide * (0.25 + 0.25 * i), floor, 1.1, up * e_,
                           0.1 * math.sin(math.pi * p / 2 + i) * e_, kick, kick, math.cos(math.pi * p) * e_,
                           t=t + i, label=label)

        else:                                   # the whole circuit: a chorus line, a probe, a charging curve
            u = 1.0 if still else (p % 4) / 4   # over them: the curve, drawn again each bar
            x0, x1, yb, high = left - 70, left + wide + 70, floor - 86, 120
            charged = lambda x: 1 - math.exp(-4.2 * x)
            dash = Pen(QtGui.QColor(255, 255, 255, 76), 1)
            dash.setDashPattern([4, 5])
            q.setPen(dash)
            q.drawLine(P_(x0, yb - high), P_(x1, yb - high))
            pen = Pen(QtGui.QColor(AMBER), 3)
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
            q.setPen(pen)
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            q.drawPolyline(QtGui.QPolygonF([P_(x0 + (x1 - x0) * u * i / 60, yb - high * charged(u * i / 60))
                                            for i in range(61)]))
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(white)
            q.drawEllipse(P_(x0 + (x1 - x0) * u, yb - high * charged(u)), 4.5, 4.5)
            glow, jump, heads = charged(u), (26 * hop(p) if beat % 4 == 3 else 0.0), []
            for i, kind in enumerate("RCRCR"):
                side, kick = (beat + i) % 2, 0.85 * hop(p) * e_
                heads.append(self._part(q, kind, left + wide * (0.1 + 0.2 * i), floor, 0.95, (5 * hop(p) + jump) * e_,
                                        0.09 * math.sin(math.pi * p) * (1 if side else -1) * e_, 0 if side else kick,
                                        kick if side else 0, math.cos(2 * math.pi * p) * e_,
                                        glow if kind == "C" else 0.0, t + i))
            if still:                           # the probe, bouncing from head to head (at rest: on the middle one)
                ball = heads[2] + P_(0, -8)
            else:
                a = heads[beat % 4 if beat % 8 < 4 else 4 - beat % 4]
                b = heads[(beat + 1) % 4 if (beat + 1) % 8 < 4 else 4 - (beat + 1) % 4]
                f = p - beat
                ball = a + (b - a) * f + P_(0, -34 * math.sin(math.pi * f) * e_ - 8)
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            for color, width in ((white, 4.5), (QtGui.QColor("#43a047"), 2.4)):
                q.setPen(Pen(color, width))
                q.drawEllipse(ball, 7, 7)
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(QtGui.QColor("#43a047"))
            q.drawEllipse(ball, 2.6, 2.6)
            for kind, x, d in (("R", left - 96, -1), ("C", left + wide + 96, 1)):     # two bigger ones, at the sides
                kick = 0.7 * hop(p / 2) * e_
                self._part(q, kind, x, top + tall, 1.7, (12 * hop(p / 2) + jump * 0.6) * e_,
                           0.3 * math.sin(math.pi * p / 2) * d * e_, kick if d < 0 else 0, kick if d > 0 else 0,
                           math.cos(math.pi * p) * e_, glow if kind == "C" else 0.0, t + d)

        h, w_ = self.height(), self.width()     # confetti and charges, fading at the widget's edges
        for x, y, _, _, bw, bh, turn, _, color, age in self.bits:
            edge = min(1.0, max(0.0, y / 30), max(0.0, (h - y) / 40), max(0.0, x / 30), max(0.0, (w_ - x) / 30))
            alpha = edge * (1.0 if age < 1.8 else max(0.0, 1 - (age - 1.8) / 0.8))
            if alpha <= 0.01:
                continue
            c = QtGui.QColor(color)
            c.setAlphaF(alpha)
            flat = bh * abs(math.cos(turn * 1.7)) + 0.6
            q.save()
            q.translate(x, y)
            q.rotate(math.degrees(turn))
            q.fillRect(QtCore.QRectF(-bw / 2, -flat / 2, bw, flat), c)
            q.restore()
        for x, y, _, _, sign, age in self.charges:
            c = QtGui.QColor(white)
            c.setAlphaF(max(0.0, 1 - age / 1.6))
            pen = Pen(c, 1.8)
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            q.setPen(pen)
            q.drawLine(P_(x - 3.5, y), P_(x + 3.5, y))
            if sign > 0:
                q.drawLine(P_(x, y - 3.5), P_(x, y + 3.5))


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
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(11, 7, 6, 7)
        self.title = QtWidgets.QLabel()
        hl.addWidget(self.title, 1)
        fold = QtWidgets.QToolButton()
        fold.setText("–")
        fold.setToolTip("Hide the list")
        fold.clicked.connect(quest.fold)
        hl.addWidget(fold)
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
        foot.addWidget(self.count, 1)
        foot.addWidget(stop)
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
                    "The quests are always on the Start tab.")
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
