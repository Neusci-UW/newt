"""The getting started quest: a list of objectives, and a ring on the next button to press,
through a piece of work in the app. Each quest is a Level (see _make_levels):

1. Your first circuit: a Breadboard recording (a resistor and a capacitor, a probe, trials).
2. Sweep and I–V: quest 1's circuit kept, with a second resistor beside the capacitor (a path
   to ground, so a steady current flows); a set of input voltages from one Start, the current
   worked out in the DataPad, plotted against voltage and fitted, with standard errors and
   p-values, and the fit checked against the resistor.
3. Find R and C: the same circuit, repeats of one stimulus, V_max and τ measured, R and C
   solved for, then a second capacitor and a t-test and a rank test.

Trials recorded before a quest's own recording (another circuit) are asked to be unticked, so a
quest never needs a new file.

The quests ring buttons and say what a step is for; which measure, stretch, axis, curve or
test to choose is left to the student.

A step is done when the app's state says so, not when its button is clicked, so doing it
another way (dragging a part onto the board, say) counts too. A step whose button is on
another page rings the tab that leads there first.

Nothing is made or run until the quest is offered. While it is on, a 5 Hz timer reads a few
flags; while Acquisition runs, the window is not dimmed and the ring stays still.
"""

from __future__ import annotations

import math
import random
import sys
import traceback
from dataclasses import dataclass
from typing import Callable

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import breadboard as bb
from . import padmodel as P
from . import style
from .breadlayout import hole_xy
from .mainparts import LIVE

AMBER, NIGHT = "#f5a623", "#1d2330"
# Experience points: a quest gives its own (Level.xp) the first time it is finished. A rank is reached
# at so many points; the Start tab shows them along a line (reward_tree_mockup.html).
RANKS = (("Apprentice", 0), ("Builder", 150), ("Experimenter", 350), ("Investigator", 550), ("Electrophysiologist", 800))


def rank_of(xp: int) -> int:
    """Which of RANKS so many points have reached."""
    return max(i for i, (_, at) in enumerate(RANKS) if xp >= at)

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


class Quest(QtCore.QObject):
    moved = QtCore.Signal()                     # the state, the quest or the step changed (the Start page's cards)

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self._told: tuple = ()                  # what `moved` last told of
        self.state = "off"                      # "off" | "offer" | "on" | "done"
        self.step = 0
        self.hidden = False                     # the list, folded to a pill
        self._flags: set[str] = set()           # things seen since the quest began (Start pressed, say)
        self._base: dict = {}                   # how things stood when it began (columns, tests run…)
        self._zeroed: set[int] = set()          # the steps whose boxes have been emptied, this time through
        self._blank: dict = {}                  # emptied boxes still to show blank: {box: the value under it}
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
        def vcol() -> int:
            v = has("vin")
            return 4 if v is None else col(v.b if row(v.a) in bb.RAILS else v.a)

        def rcol() -> int:
            r = has("resistor")
            if r is None:
                return min(bb.COLS, vcol() + 7)
            return col(r.b) if col(r.a) == vcol() else col(r.a)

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

        live = lambda: m.mode == LIVE
        own = lambda: m._live_state is not None and m.review_dir == m._live_state[0]   # this session's own trials
        R = S                                   # Start and Record work from a saved trial too

        first = [
            S(0, lambda: m.cfg.backend == "simulated", "acq", lambda: w(m.btn_input_mode),
              "Press Switch to Simulated cells", "The breadboard needs no hardware."),
            S(1, lambda: tabs.is_visible("board"), "board"),
            S(2, lambda: not parts(), "board", lambda: w(bp.btn_clear),
              "Clear the board", "The example goes, so you can build your own."),
            S(3, lambda: picked("vin"), "board", lambda: w(bp.tool_buttons["vin"]),
              "Pick Input voltage", "It plays whatever the stimulator sends."),
            S(3, lambda: placing("vin"), "board", lambda: hole("a4"),
              "Click a hole for its + end", "Any hole works. In a column, a–e are joined, and so are f–j."),
            S(3, lambda: placed("vin"), "board", lambda: hole(f"t-{pend(4)}"),
              "Click a − rail for its − end", "The − rails are ground."),
            S(4, lambda: picked("resistor"), "board", lambda: w(bp.tool_buttons["resistor"]), "Pick Resistor"),
            S(4, lambda: placing("resistor"), "board", lambda: hole(f"b{vcol()}"),
              "First end: the input’s column", "Same column as the + end, so the two are joined."),
            S(4, lambda: placed("resistor"), "board", lambda: hole(far()), "Second end: a column of its own"),
            S(5, lambda: picked("capacitor"), "board", lambda: w(bp.tool_buttons["capacitor"]), "Pick Capacitor"),
            S(5, lambda: placing("capacitor"), "board", lambda: hole(f"a{rcol()}"),
              "First end: the resistor’s far column"),
            S(5, lambda: placed("capacitor"), "board", lambda: hole(f"t-{pend(rcol())}"), "Second end: a − rail"),
            S(6, lambda: picked("probe"), "board", lambda: w(bp.tool_buttons["probe"]),
              "Pick Probe", "A probe is a recording site."),
            S(6, lambda: placed("probe"), "board", lambda: hole(f"d{rcol()}"),
              "Click the hole to record from", "Between the resistor and the capacitor."),
            S(6, lambda: any(p.kind == "probe" and p.input for p in parts()), "board", probe_target,
              probe_title, "Record shows this point of the circuit on that input."),
            # Simple Stimulus's pulse starts out far shorter than a capacitor takes to charge
            S(7, lambda: m.simple_page.width.value() >= max(1.0, 3000 * tau()), "simple",
              lambda: w(m.simple_page.width), "Set the pulse’s Width",
              "Long enough for the capacitor to finish charging. The Breadboard page gives your circuit’s time constant.",
              zero=lambda: [m.simple_page.width]),
            # Start runs the stimulus picked on the run bar: Simple repeats Simple Stimulus's
            R(8, lambda: m.stim_out is None or m.settings.value("record_stim", "simple") == "simple", "acq",
              lambda: w(m.stim_mode_buttons["simple"]), "Pick the Simple stimulus",
              "Start then sends Simple Stimulus’s stimulus to your board."),
            R(8, lambda: m.btn_rec.isChecked(), "acq", lambda: w(m.btn_rec),
              "Turn Record on", "What you record is then kept as trials."),
            R(9, lambda: self._seen("ran", m.btn_run.isChecked()), "acq", lambda: w(m.btn_run),
              "Press Start", "It acquires, and sends the stimulus."),
            R(10, lambda: "ran" in self._flags and not m.btn_run.isChecked(), "acq", lambda: w(m.btn_run),
              "Press Stop", "Once you have watched the capacitor charge at a stimulus or two."),
        ]
        sp, ap = m.simple_page, m.analysis_page
        pv, plot = ap.pad_view, ap.single_plot
        running = lambda: m.btn_run.isChecked()
        runs = lambda: self._runs
        count = lambda kind: sum(c.kind == kind for c in pv.pad.columns)
        added = lambda *kinds: sum(count(k) - self._first(f"n_{k}", count(k)) for k in kinds)
        tests = lambda: pv.tests_run - self._first("tests", set(pv.tests_run))
        go = lambda: "Wait for it to stop" if running() else "Press Start"
        asked = lambda label: (lambda: f"ask:{label}" in self._flags)
        simple_on = lambda: m.stim_out is None or m.settings.value("record_stim", "simple") == "simple"
        # "Save: Each stimulus" is on the run bar, beside Record; Simple Stimulus's hidden box holds it
        each_saved = lambda: sp.windows.isChecked() or m.stim_out is None

        # the circuit of quests 2 and 3: the input, R1 to the probe's column, and from there to ground R2 (and a capacitor)
        cap = lambda: has("capacitor")
        res = lambda: [x for x in parts() if x.kind == "resistor"]
        railed = lambda x: row(x.a) in bb.RAILS or row(x.b) in bb.RAILS
        r1 = lambda: next((x for x in res() if not railed(x)), None)
        r2 = lambda: next((x for x in res() if railed(x)), None)
        used = lambda: {h for x in parts() for h in (x.a, x.b) if h}

        def ohms(x) -> str:                     # " (10 kΩ on your board)"; nothing without the part
            if x is None:
                return ""
            v, unit = next(((x.value / f, u) for f, u in ((1e6, "MΩ"), (1e3, "kΩ")) if x.value >= f), (x.value, "Ω"))
            return f" ({v:g} {unit} on your board)"

        def node_hole() -> str:                 # a free hole joined to the probe's column
            c = rcol()
            return next((f"{r}{c}" for r in "acebd" if f"{r}{c}" not in used()), f"a{c}")

        def rail_hole() -> str:                 # a free hole on the − rail, by the end just placed
            c = pend(rcol())
            return next((f"t-{k}" for k in range(c, bb.COLS + 1) if f"t-{k}" not in used()), f"t-{c}")

        def r2_steps(o: int, why: str) -> list:
            return [
                S(o, lambda: view.tool == "resistor" or r2() is not None, "board",
                  lambda: w(bp.tool_buttons["resistor"]), "Pick Resistor", why),
                S(o, lambda: (view.tool == "resistor" and view.pending is not None) or r2() is not None, "board",
                  lambda: hole(node_hole()), "First end: the probe’s column"),
                S(o, lambda: r2() is not None, "board", lambda: hole(rail_hole()), "Second end: a − rail",
                  "With the input on, one current now runs through R<sub>1</sub>, then R<sub>2</sub>, to ground."),
            ]

        # the voltages Start would send, as Simple Stimulus's boxes stand
        def volts() -> list[float]:
            a, by, to = sp.level.value(), sp.ramp_by.value(), sp.ramp_to.value()
            if not sp.ramp.isChecked() or not by or (to - a) / by < 0:
                return [a]
            return [a + k * by for k in range(int((to - a) / by + 1e-9) + 1)]

        def plan() -> str:
            v, u = volts(), m.cfg.stim_units or "V"
            return (f"{len(v)} {'stimulus' if len(v) == 1 else 'stimuli'}, {v[0]:g} {u} to {v[-1]:g} {u}, "
                    f"about {len(v) * sp.spacing_s():.0f} s")

        # the trials of this quest's own recording, and those there before it (another circuit: not for its table)
        n_trials = lambda: len(m.analysis_blocks())

        def old() -> int:                       # how many of them were there before
            n = n_trials()
            if "old" not in self._base and not (live() or own()):
                return n                        # an opened file's: they go at Back to Live, so not counted yet
            if live() and n < self._base.get("old", 0):
                self._base["old"] = n           # a new session since, or earlier trials deleted
            return self._first("old", n)

        swept = lambda: (live() or own()) and n_trials() - old() >= 3 and not running()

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
        good = lambda *kinds: [c for c in cols(*kinds) if len(nums(c)) >= 3]
        # the stimulus is a channel like the probe's: the one made from what was sent, or one that recorded it
        stim_chs = lambda: {P.SENT, ap.stim_channel.currentData() or P.SENT}
        sent_cols = lambda: [c for c in cols("measure") if c.channel in stim_chs()]
        probe_cols = lambda: [c for c in cols("measure") if c.channel not in stim_chs()]
        levels = lambda: [c for c in sent_cols() if len({round(x, 6) for x in nums(c)}) >= 3]
        probed = lambda: [c for c in probe_cols() if len(nums(c)) >= 3]
        told = lambda ask, short, have, ok: (lambda: short if have() and not ok() else ask)   # as said(), by columns

        def said(ask, empty: str, ok, *kinds) -> Callable[[], str]:
            """A column step's callout: what to add, or (once one is there) why it isn't enough yet."""
            return lambda: empty if cols(*kinds) and not ok() else (ask() if callable(ask) else ask)

        def new_group() -> bool:                # a group made since this was first asked, with trials to compare
            before = self._first("groups", {name for name, _ in ap.shown})
            return any(name not in before and len(blocks) >= 2 for name, blocks in ap.shown)

        def scatters() -> int:                  # charts of one column against another
            return sum(1 for c in ap.canvas.every() if hasattr(c, "xs") and hasattr(c, "columns")
                       and c.xs.currentData() not in (None, "", "#row") and c.columns.ticked())

        def fit_tab() -> tuple:
            bar = plot.right.tabBar()
            i = next(k for k in range(bar.count()) if bar.tabText(k) == "Fit")
            return bar, bar.tabRect(i), False

        fit_open = lambda: plot.right.tabText(plot.right.currentIndex()) == "Fit"
        fit_on = lambda: bool(plot.fit.currentData())

        def std_board(n: int) -> bb.Board:      # quest 1's circuit where its rings put it; from quest 2 on, R2 as well
            board = bb.Board()
            for kind, a, b in (("vin", "a4", "t-4"), ("resistor", "b4", "b11"), ("capacitor", "a11", "t-11"),
                               ("probe", "d11", ""), ("resistor", "c11", "t-12"))[:4 if n < 2 else 5]:
                board.parts.append(bb.new_part(kind, a, b))
            return board

        def start_from(n: int) -> None:
            """Quest n + 1 begins as quest n leaves the app, whatever has been done since (or was
            never done): stopped, on the simulated input, quest n's circuit on the breadboard with
            its probe recorded, the pulse long enough, Simple stimulus on the run bar, Record on.
            The student's own circuit is kept when it is that circuit."""
            if m.trials_page.running:
                return
            if m.btn_run.isChecked():
                m.btn_run.click()
            if m.cfg.backend != "simulated":
                m.switch_input("simulated")
            board, changed = bb.copy_board(m.cfg.sim_breadboard), False
            mine = [x for x in board.parts if not (n == 1 and x.kind == "resistor" and railed(x))]   # quest 2 adds R2 itself
            core = [x for x in mine if not (x.kind == "resistor" and railed(x))]
            if sorted(x.kind for x in core) != ["capacitor", "probe", "resistor", "vin"]:
                board, changed = std_board(n), True
            elif len(mine) != len(board.parts):
                board.parts[:] = mine
                changed = True
            inputs = [c.physical for c in bp._inputs()]
            probe = next(x for x in board.parts if x.kind == "probe")
            if inputs and probe.input not in inputs:
                probe.input, changed = inputs[0], True
            if changed:
                bp._apply(board, keep_sel=False)
            need = max(20.0, math.ceil(500 * tau()) * 10.0)      # five time constants, in ms, to the next 10
            if sp.width.value() < need:
                sp.width.setValue(need)
            if n == 1:                          # quest 2's own steps set these
                sp.ramp.setChecked(False)
                sp.windows.setChecked(False)
            m.set_record_stim("simple")
            if not m.btn_rec.isChecked():
                m.btn_rec.setChecked(True)

        simulated = lambda o: S(o, lambda: m.cfg.backend == "simulated", "acq", lambda: w(m.btn_input_mode),
                                "Press Switch to Simulated cells", "The breadboard needs no hardware.")

        second = [
            simulated(0),
            *r2_steps(0, "A second resistor, R<sub>2</sub>, beside the capacitor: a path to ground, so a steady "
                         "current can flow. Your first one is R<sub>1</sub>."),
            S(1, lambda: sp.width.value() >= max(20.0, 5000 * tau()), "simple", lambda: w(sp.width),
              "Set the pulse’s Width", "Long enough for the capacitor to finish charging, with time left to read the "
              "settled voltage. The Breadboard page gives your circuit’s time constant.", zero=lambda: [sp.width]),
            S(1, lambda: sp.ramp.isChecked(), "simple", lambda: w(sp.ramp), "Tick this",
              "Each stimulus is then bigger than the last: one Start sends a set of input voltages, V<sub>in</sub>."),
            # the three boxes of the set of voltages: emptied, then typed one at a time
            S(1, lambda: sp.level.value() != 0, "simple", lambda: w(sp.level), "Type your first voltage",
              "Amplitude: the first input voltage sent. Press Return when it is in."),
            S(1, lambda: sp.ramp_by.value() != 0, "simple", lambda: w(sp.ramp_by), "Type the step between voltages",
              "Each stimulus is this much bigger than the one before."),
            S(1, lambda: 3 <= len(volts()) <= 15, "simple", lambda: w(sp.ramp_to), "Type the last voltage",
              lambda: f"Choose 3 to 15 voltages in all. As the boxes stand: {plan()}."),
            R(2, lambda: old() >= 0 and simple_on(), "acq", lambda: w(m.stim_mode_buttons["simple"]),
              "Pick the Simple stimulus", "Start then sends Simple Stimulus’s stimuli to your board."),
            R(2, lambda: each_saved() or swept(), "acq", lambda: w(m.save_buttons["each"]),
              "Set Save to “Each stimulus”", "Each stimulus is then saved as a trial of its own, with a little before and after it."),
            R(2, lambda: m.btn_rec.isChecked() or swept(), "acq", lambda: w(m.btn_rec),
              "Turn Record on", "Each stimulus is then kept as a trial."),
            R(2, swept, "acq", lambda: w(m.btn_run), go,
              lambda: "It stops by itself after the last voltage." if running() else
                      f"It sends {plan()}, and stops by itself."),
            S(3, lambda: tabs.is_visible("analysis"), "analysis"),
            stale_step(3),
            S(4, lambda: bool(levels()), "analysis", lambda: w(pv.btn_col), "Add a column: the voltage sent",
              told(f"+ Column ▸ Measure. What was sent is a channel too: set the column’s Channel to {P.SENT} in "
                   "the window that opens. Which measure, over which stretch, gives each pulse’s voltage?",
                   "Your column needs three or more different voltages in it. Does it measure over the pulse?",
                   sent_cols, levels)),
            S(5, lambda: bool(probed()), "analysis", lambda: w(pv.btn_col), "Add a column: the probe’s voltage",
              told("+ Column ▸ Measure, on the probe’s channel this time. Which measure, over which stretch of the "
                   "trace, gives the voltage the probe settles at? Formulas use the name in a column’s header.",
                   "Your column has no numbers yet: check its channel and its stretch, in its settings.",
                   probe_cols, probed)),
            S(6, lambda: bool(good("formula", "python")), "analysis", lambda: w(pv.btn_col), "Add a column: the current",
              said(lambda: "+ Column ▸ Formula. The current through R<sub>1</sub> is the voltage across it ÷ its "
                           f"resistance{ohms(r1())}. Write it with the names in your column headers.",
                   "Your formula gives no numbers yet: are its names the ones in the column headers?",
                   lambda: good("formula", "python"), "formula", "python")),
            S(7, lambda: scatters() >= 1, "analysis", lambda: w(pv.btn_plot), "Press Plot…",
              "A dialog opens: choose the Kind, X and Y yourself, then Open chart. You want the current, against "
              "the voltage across R<sub>2</sub>."),
            S(8, lambda: fit_open() or fit_on(), "singleplot", fit_tab, "Open the Fit tab"),
            S(8, fit_on, "singleplot", lambda: w(plot.fit), "Choose the curve to fit",
              "What shape should current against voltage have, for a resistor?"),
            S(8, lambda: plot.fit_show["coef"].isChecked(), "singleplot", lambda: w(plot.fit_show["coef"]),
              "Tick Coefficients", "Each is written ± its standard error: that is your error estimate."),
            S(8, lambda: plot.fit_show["p"].isChecked(), "singleplot", lambda: w(plot.fit_show["p"]),
              "Tick p-values", "Each p asks: could this number really be 0? Which of yours should be?"),
            S(9, asked("I’ve checked"), "singleplot", lambda: w(self.log.ask), "Check your fit against R<sub>2</sub>",
              lambda: f"From Ohm’s law, what should the slope be for R<sub>2</sub>{ohms(r2())}? Mind your columns’ "
                      "units. Does yours agree, within a few of its standard errors? If not: had the capacitor "
                      "finished charging, over the stretch your voltage column reads?", ask="I’ve checked"),
        ]

        cap_value = lambda: cap().value if cap() is not None else None

        def cap_target() -> tuple:
            if bp.farads.isVisible():
                return w(bp.farads)
            return w(bp.tool_buttons["select"]) if view.tool != "select" or cap() is None else hole(cap().a)

        def cap_title() -> str:
            if bp.farads.isVisible():
                return "Change the capacitance"
            return "Pick Select" if view.tool != "select" else "Click the capacitor to select it"

        third = [
            simulated(0),
            *r2_steps(0, "This quest needs R<sub>2</sub> too: a resistor from the probe’s column to ground."),
            S(0, lambda: picked("capacitor"), "board", lambda: w(bp.tool_buttons["capacitor"]), "Pick Capacitor",
              "This quest needs the capacitor too, beside R<sub>2</sub>."),
            S(0, lambda: placing("capacitor"), "board", lambda: hole(node_hole()), "First end: the probe’s column"),
            S(0, lambda: placed("capacitor"), "board", lambda: hole(rail_hole()), "Second end: a − rail"),
            S(1, lambda: not sp.ramp.isChecked(), "simple", lambda: w(sp.ramp),
              "Untick the sweep", "Every stimulus the same now: repeats of one measurement."),
            R(2, lambda: simple_on() or runs() >= 1, "acq", lambda: w(m.stim_mode_buttons["simple"]),
              "Pick the Simple stimulus", "Start then sends Simple Stimulus’s stimuli to your board."),
            R(2, lambda: each_saved() or runs() >= 1, "acq", lambda: w(m.save_buttons["each"]),
              "Set Save to “Each stimulus”", "Each repeat is then saved as a trial of its own."),
            R(2, lambda: old() >= 0 and (m.btn_rec.isChecked() or runs() >= 1), "acq", lambda: w(m.btn_rec),
              "Turn Record on", "Each repeat is then kept as a trial."),
            R(2, lambda: runs() >= 5, "acq", lambda: w(m.btn_run),
              lambda: f"Press Start 5 times or more ({runs()} so far)",
              "Each Start sends one pulse and stops by itself: one trial, one estimate. "
              "More trials, a smaller standard error."),
            stale_step(3),
            S(3, lambda: added("measure") >= 1, "analysis", lambda: w(pv.btn_col), "Measure V<sub>max</sub>",
              "+ Column ▸ Measure. Which measure, over which stretch, gives the voltage the capacitor settles at?"),
            S(4, lambda: any(c.kind == "measure" and c.key == "tau" for c in pv.pad.columns), "analysis",
              lambda: w(pv.btn_col), "Measure τ",
              "+ Column ▸ Measure ▸ Timing ▸ Time constant (τ). Give it a stretch of the charging only: "
              "from where it starts, to before the pulse ends."),
            S(5, lambda: added("formula", "python") >= 2, "analysis", lambda: w(pv.btn_col),
              lambda: "Add a Formula column for C" if added("formula", "python") else "Add a Formula column for R",
              "V<sub>max</sub> is set by the two resistors as a divider. τ is C times the two resistors in parallel. "
              "Solve for R<sub>2</sub>, then for C."),
            S(6, lambda: cap_value() != self._first("cap", cap_value()), "board", cap_target, cap_title,
              "A second condition. Does τ follow C?"),
            R(7, lambda: runs() >= 2, "acq", lambda: w(m.btn_run), go, "The same repeats, with the new capacitor."),
            S(8, new_group, "analysis", lambda: w(ap.blocks_panel),
              "Give the new trials a group of their own",
              "Right-click one, then Move to group ▸ New group… Move the others to it the same way."),
            S(9, lambda: pv.summary.currentData() == "group", "analysis", lambda: w(pv.summary),
              "Choose group", "Under the table: each group’s mean ± SEM. That is your error on τ, R and C."),
            S(10, lambda: bool(tests() & {"welch", "student", "paired"}), "analysis", lambda: w(pv.btn_compare),
              "Press Compare… and run a t-test",
              "Is τ different between the two groups? Choose the column, the groups and the test yourself."),
            S(11, lambda: bool(tests() & {"mwu", "wilcoxon"}), "analysis", lambda: w(pv.btn_compare),
              "Press Compare… and run a rank test",
              "The same question, without assuming a normal distribution. Do the two tests agree?"),
        ]
        return [
            Level("Your first circuit",
                  "Build a resistor and a capacitor on the breadboard, probe it,<br>"
                  "and record what a stimulus does to it.",
                  "You built a circuit, probed it and recorded it as trials.",
                  ("Switch to Simulated cells", "Open the Breadboard simulator", "Clear the board",
                   "Place an input voltage", "Add a resistor", "Add a capacitor", "Probe the capacitor",
                   "Make the pulse long enough", "Turn Record on", "Press Start", "Stop the recording"), first,
                  xp=100),
            Level("Sweep and I–V",
                  "On the circuit of Your first circuit: add a second resistor beside the capacitor, send a set<br>"
                  "of input voltages, and plot the current against the voltage, with a fit and its errors.",
                  "You sent a set of voltages, worked out the current, and fitted an I–V curve with its errors.",
                  ("Add R<sub>2</sub>, beside the capacitor", "Choose the voltages to send", "Record them",
                   "Open the DataPad", "Column: the voltage sent", "Column: the probe’s voltage",
                   "Column: the current", "Plot current against voltage", "Fit a curve, with its errors",
                   "Check the fit against R<sub>2</sub>"), second,
                  start=lambda: start_from(1), empty=lambda: [sp.level, sp.ramp_by, sp.ramp_to], xp=150),
            Level("Find R and C",
                  "On the circuit of Sweep and I–V: measure V<sub>max</sub> and τ over repeats, solve for<br>"
                  "R<sub>2</sub> and the capacitor, then test whether a new capacitor changes τ.",
                  "You measured V<sub>max</sub> and τ, solved for R and C with their errors, and tested a difference two ways.",
                  ("R<sub>2</sub> and the capacitor, in place", "Set up repeats of one stimulus", "Record the repeats", "Measure V<sub>max</sub>", "Measure τ",
                   "Solve for R and C", "Change the capacitor", "Record the repeats again",
                   "Give the new trials their own group", "Mean ± SEM by group", "Run a t-test",
                   "Run a rank test"), third,
                  start=lambda: start_from(2), xp=200),
        ]

    # -- starting and stopping ---------------------------------------------------------
    def _build(self) -> None:
        if self._built:
            return
        self._built = True
        m = self.main
        self.overlay = _Overlay(m)
        self.log = _Log(m, self)
        self.pill = QtWidgets.QPushButton(m)
        self.pill.setObjectName("questPill")
        self.pill.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.pill.setStyleSheet(f"#questPill {{ background: {NIGHT}; color: #ffffff; border: none; "
                                "border-radius: 14px; padding: 6px 13px; }")
        self.pill.clicked.connect(self.unfold)
        self.card = _Card(m, self)
        self.party = _Party(m)
        for x in (self.overlay, self.log, self.pill, self.card, self.party):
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

    def done_levels(self) -> set[int]:
        """The quests finished on this computer (kept between starts)."""
        raw = str(self.main.settings.value("quests_done", "") or "")
        return {int(x) for x in raw.split(",") if x.strip().isdigit()}

    def xp(self, done: set[int] | None = None) -> int:
        """Experience points: those of every quest finished (playing one again adds none)."""
        done = self.done_levels() if done is None else done
        return sum(lv.xp for i, lv in enumerate(self.levels) if i in done)

    def begin(self) -> None:
        self._build()
        self.state, self.step, self.hidden, self._key = "on", 0, False, None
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
                    self.step += 1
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
                    was, now_ = self.xp(before), self.xp(before | {self.level})
                    self.gained = (now_ - was, RANKS[rank_of(now_)][0] if rank_of(now_) > rank_of(was) else "")
                    self.main.settings.setValue(
                        "quests_done", ",".join(str(i) for i in sorted(before | {self.level})))
            self.refresh()
        except Exception:
            self._fail()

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
        st, tabs = self.steps[self.step], self.main.tabs
        if st.page and not tabs.is_visible(st.page):
            pane = tabs.panes[0]
            gi = next(i for i, g in enumerate(pane.groups) if g[0] == pane.group_of[st.page])
            name = pane.names[st.page]
            if pane.bar.currentIndex() != gi:
                return (pane.bar, pane.bar.tabRect(gi), False), f"Open {pane.groups[gi][1]}", f"{name} is on this tab."
            kids = pane.groups[gi][2]
            return (pane.sub_bar, pane.sub_bar.tabRect(kids.index(st.page)), False), f"Open {name}", ""
        if st.target is None:
            return None, "", ""
        said = lambda x: x() if callable(x) else x
        return st.target(), said(st.title), said(st.text)

    def _ring(self, target: tuple) -> QtCore.QRect | None:
        """The target's rectangle in the window, or None while it can't be seen."""
        w, r, rnd = target
        r = w.rect() if r is None else r
        if not w.isVisible() or not w.visibleRegion().intersects(r):
            return None
        r = QtCore.QRect(w.mapTo(self.main, r.topLeft()), r.size())
        return r if rnd else r.adjusted(-5, -5, 5, 5)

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
            key = (target[0], target[1]) if target else None
            if key != self._key:
                self._key = key
                if target:
                    self._reveal(target[0])
                    self._soon()                # placed again once the page has scrolled
            st = self.steps[self.step]
            o, running = st.obj, m.btn_run.isChecked()
            ask = st.ask if not st.page or m.tabs.is_visible(st.page) else ""
            if ask:
                self.hidden = False             # its button is in the list
            self.log.show_progress(self.lv, o, mode, ask)
            self.pill.setText(f"◆  Quest: {o} of {n}")
            self.pill.adjustSize()
            self._place()                       # the list first: the callout keeps clear of it
            self.overlay.show_step(self._ring(target) if target else None, bool(target and target[2]),
                                   (f"Quest · {o + 1} of {n}", title, text), dim=not running and not ask,
                                   pulse=not running, avoid=(self.pill if self.hidden else self.log).geometry())
        elif card:
            self.overlay.show_veil()
            self.card.show_kind(self.state, mode)
        else:
            self.overlay.beat.stop()
        self._place()
        self.overlay.setVisible(on or card)
        self.log.setVisible(on and not self.hidden)
        self.pill.setVisible(on and self.hidden)
        self.card.setVisible(card)
        for x in (self.overlay, self.log, self.pill, self.card):
            x.raise_()
        if self.state == "done":                # its parts dance on the card
            self.party.show_for(self.level, self.card.geometry(), m.rect())
            self.party.raise_()
        else:
            self.party.stop()

    def _place(self) -> None:
        """The list (or its pill) in the bottom right corner, the card in the middle."""
        m = self.main
        bar = m.findChild(QtWidgets.QStatusBar)
        bottom = m.height() - 14 - (bar.height() if bar is not None and bar.isVisible() else 0)
        self.log.move(m.width() - self.log.width() - 14, bottom - self.log.height())
        self.pill.move(m.width() - self.pill.width() - 14, bottom - self.pill.height())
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
        self.phase = 0.0
        self.beat = QtCore.QTimer(self)
        self.beat.setInterval(50)
        self.beat.timeout.connect(self._beat)

    def show_step(self, ring, rnd: bool, lines: tuple, dim: bool, pulse: bool,
                  avoid: QtCore.QRect | None = None) -> None:
        new = (ring, rnd, lines, dim, False, avoid)
        changed = new != (self.ring, self.round, self.lines, self.dim, self.veil, self.avoid)
        self.ring, self.round, self.lines, self.dim, self.veil, self.avoid = new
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
        h = 9 + int(sum(st.size().height() + gap for _, _, st, gap in self.texts)) + 10
        w, r, a = wide + 24, self.ring, self.avoid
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
        v.addLayout(self.box)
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

    def show_progress(self, level: Level, o: int, mode: str, ask: str = "") -> None:
        if (level.title, o, mode, ask) == self._shown:
            return
        self._shown = (level.title, o, mode, ask)
        self.ask.setText(ask)
        self.ask.setVisible(bool(ask))
        t, objectives = style.tokens(mode), level.objectives
        while len(self.rows) < len(objectives):
            self.rows.append(QtWidgets.QLabel())
            self.box.addWidget(self.rows[-1])
        for i, lab in enumerate(self.rows):
            lab.setVisible(i < len(objectives))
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
        for i, (lab, text) in enumerate(zip(self.rows, objectives)):
            if i < o:
                lab.setText(f"<span style='color:#2f9a5d'>✓</span>&nbsp; <span style='color:{t['subtle']}'>{text}</span>")
            elif i == o:
                lab.setText(f"<span style='color:{AMBER}'>▸</span>&nbsp; <b>{text}</b>")
            else:
                lab.setText(f"<span style='color:{t['subtle']}'>○&nbsp; {text}</span>")
        self.bar.setValue(o)
        self.count.setText(f"<span style='color:{t['muted']}'>{o} of {len(objectives)} done</span>")
        self.adjustSize()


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
