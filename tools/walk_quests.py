"""Walk every quest (Record a real signal, then the eight of the main quest, Build and record to
The whole story) in a real Newt window, each step done through the app's own methods and passed
by the quest's own checks, then save the session as a .newt file: everything a student has at the
end. The main quest runs on the simulator. Record a real signal needs a DAQ: it gets the stand-in
driver in tests/fake_nidaqmx, never a real device.

    .venv/bin/python tools/walk_quests.py data/main_quest_done.newt

WALK_FROM and WALK_TO pick the quests (0 to 9 is all of them; 1 to 9 the main quest alone). Record a
real signal's recording is a session of its own, saved beside the other as …_real_signal.newt.
Runs offscreen in a throwaway folder: your own settings and data are not touched.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg  # noqa: E402
from pyqtgraph.Qt import QtCore, QtWidgets  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests" / "fake_nidaqmx"))   # ahead of NI's own: the walk never drives a real DAQ

from newt import breadboard as bb, config  # noqa: E402
from newt.breadpage import placed_part  # noqa: E402
from newt.gui import MainWindow  # noqa: E402  (QtWebEngine before the QApplication)

app = pg.mkQApp()
TMP = Path(tempfile.mkdtemp(prefix="newt_walk_", dir=os.environ.get("WALK_TMP")))


def pump(s: float = 0.05) -> None:
    end = time.time() + s
    while True:
        app.processEvents()
        if time.time() >= end:
            return
        time.sleep(0.005)


def wait(cond, s: float = 30.0, what: str = "") -> None:
    end = time.time() + s
    while not cond():
        if time.time() > end:
            raise TimeoutError(what or "waiting")
        pump(0.05)


def make_window():
    for cls, names in ((QtWidgets.QMessageBox, ("information", "warning", "critical", "question")),):
        for n in names:
            setattr(cls, n, staticmethod(lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes))
    MainWindow._ask_unsaved_analysis = lambda self: "discard"
    MainWindow._ask_unsaved_file = lambda self: "discard"
    MainWindow._confirm_new_session = lambda self, what: True   # (its box is Ok / Cancel, not Yes / No)
    text = (ROOT / "config.toml").read_text(encoding="utf-8")
    (TMP / "config.toml").write_text(text, encoding="utf-8")
    cfg = config.load(TMP / "config.toml")
    cfg.data_dir = str(TMP / "data")
    cfg.backend = "simulated"
    st = QtCore.QSettings(str(TMP / "s.ini"), QtCore.QSettings.Format.IniFormat)
    w = MainWindow(cfg, settings=st, config_path=TMP / "config.toml")
    w._ask_unsaved = lambda: "discard"
    w.resize(1600, 1000)
    w.show()
    pump(0.5)
    return w


# ----------------------------------------------------------------------------- the walker
class Walker:
    def __init__(self, m):
        self.m = m
        self.q = m.quest
        self.bp = m.breadboard_page
        self.view = self.bp.view

    # -- helpers
    def part(self, kind):
        return next((p for p in self.m.cfg.sim_breadboard.parts if p.kind == kind), None)

    def part_index(self, kind) -> int:
        return next(i for i, p in enumerate(self.view.board.parts) if p.kind == kind)

    def place(self, kind, a, b=None):
        self.bp.tool_buttons[kind].click()
        pump()
        if b is None:
            self.view._add(bb.new_part(kind, a))
        else:
            self.view.pending = a
            pump()
            self.view._add(placed_part(kind, a, b))
            self.view.pending = None
        pump()
        self.bp.tool_buttons["select"].click()
        pump()

    def select(self, kind):
        self.bp.tool_buttons["select"].click()
        self.view.select(self.part_index(kind))
        pump()

    def strip_of(self, phys):
        return next(s for s in self.m.strips if hasattr(s, "units") and s.row.ch.physical == phys)

    # -- the quests
    def walk(self, levels=range(9)) -> None:
        for lv in levels:
            self.q.start(lv)
            pump(0.2)
            stuck, last = 0, None
            while self.q.state == "on":
                k = self.q.step
                st = self.q.steps[k]
                g = self.goal(lv, st.obj)
                if st.done():
                    self.q.next()
                    pump(0.05)
                    if self.q.step == k and self.q.state == "on":
                        self.q.tick()
                    continue
                key = (lv, k)
                stuck = stuck + 1 if key == last else 0
                last = key
                if stuck > 3:
                    try:
                        ap = self.ap
                        hid = ap.hidden_trials()
                        print("series:", [(i, self.pv.src.series(i), i in hid) for i in range(len(ap.trials))], flush=True)
                        print("stimulus name:", self.m.stimulus.name, "board:", self.board_name(), flush=True)
                        pc = ap.figure_canvas
                        for a in pc.artboards():
                            print("artboard", a.sceneBoundingRect(), "holds", len(pc.contents(a)), flush=True)
                        for p in pc.panels:
                            print("panel", (p.data or {}).get("chart"), p.spec.get("kind"), p.sceneBoundingRect(), flush=True)
                    except Exception as e:
                        print("debug failed", e)
                    raise RuntimeError(f"stuck: quest {lv} step {k} (objective {g}) "
                                       f"{self.say(st.title)!r}: {self.say(st.text)!r}")
                fn = getattr(self, g if isinstance(g, str) else f"o{g}", None)
                if fn is None:
                    raise RuntimeError(f"no handler for objective {g}: {self.say(st.title)!r}: {self.say(st.text)!r}")
                print(f"quest {lv} step {k} objective {g}: {self.say(st.title)}  [unticked {len(self.ap.hidden_trials())}/{len(self.ap.trials)}]", flush=True)
                fn(st)
                pump(0.3)
                self.q.tick()
            print(f"quest {lv} done: {self.q.levels[lv].title}", flush=True)

    @staticmethod
    def say(x):
        return x() if callable(x) else x

    def goal(self, lv, obj) -> int | str:
        """The handler of a quest's objective: the main quest's are numbered through (o0–o46),
        Record a real signal's, ahead of it, are z0–z4."""
        if lv == 0:
            return f"z{obj}"
        starts = (0, 10, 16, 23, 29, 34, 42, 44)
        return starts[lv - 1] + obj

    # -- Record a real signal (z0–z4): the DAQ is the stand-in, a sine on every input
    def z0(self, st):
        m = self.m
        m.tabs.pick("acq")
        if m.cfg.backend == "simulated":
            m.btn_input_mode.click()
            pump(0.5)

    def z1(self, st):
        m = self.m
        ss = [s for s in m.strips if hasattr(s, "units")]
        had = self.__dict__.setdefault("fg_had", [s.row.ch.physical for s in ss])
        new = [s for s in ss if s.row.ch.physical not in had]
        if not new:
            m.add_channel()
        elif new[-1].row.ch.name != "Generator":
            m._channel_edited(new[-1], "name", "Generator")

    def z2(self, st):       # plugging the generator in: nothing to press
        pass

    def z3(self, st):
        m = self.m
        if m.stim_out is not None and m.settings.value("record_stim", "none") != "none":
            m.stim_mode_buttons["none"].click()
        elif not m.btn_run.isChecked():
            m.btn_run.setChecked(True)

    def z4(self, st):
        m = self.m
        if not m.btn_rec.isChecked():
            m.btn_rec.setChecked(True)
        elif not m.btn_run.isChecked():
            m.btn_run.setChecked(True)
        else:
            pump(3.0)
            m.btn_run.setChecked(False)
            pump(0.5)

    # -- Build and record (0–9)
    def o0(self, st):
        m = self.m
        if m.cfg.backend != "simulated":
            m.btn_input_mode.click()
        m.tabs.pick("board")
        pump(0.3)
        if self.m.cfg.sim_breadboard.parts:
            self.bp.btn_clear.click()

    def o1(self, st):
        if self.part("vin") is None:
            self.place("vin", "a4", "t-4")

    def o2(self, st):
        if self.part("resistor") is None:
            self.place("resistor", "b4", "b8")

    def o4(self, st):       # series resistance, once the parts are on the board
        self.select("vin")
        self.bp.r_s.setValue(1e6)

    def o3(self, st):
        if self.part("capacitor") is None:
            self.place("capacitor", "c4", "c8")
        if self.part("wire") is None:
            self.place("wire", "a8", "t-8")

    def o5(self, st):
        m = self.m
        if self.part("probe") is None:
            self.place("probe", "d4")
        p = self.part("probe")
        if not p.input:
            if not m.cfg.channels:              # none yet: + Add channel
                m.add_channel()
                pump(0.3)
            self.select("probe")
            box = self.bp.probe_input
            box.setCurrentIndex(box.findData(m.cfg.channels[0].physical))
            pump()
        p = self.part("probe")
        s = self.strip_of(p.input)
        if s.row.ch.units != "mV":
            m._channel_edited(s, "units", "mV")
            pump()
        s = self.strip_of(p.input)
        if abs(s.row.ch.scale - 1000) > 1e-6:
            m._channel_edited(s, "scale", 1000.0)

    def o6(self, st):
        r = self.part("vin").r_s
        self.m.set_stim_units("µA", 1.0 / (r * 1e-6), "V / R",
                              [{"name": "Resistance", "sym": "R", "value": r, "unit": "Ω"}], True, "µA")

    def o7(self, st):
        sp = self.m.simple_page
        sp.level.setValue(10 * (self.m.cfg.stim_scale or 1.0))
        sp.width.setValue(1000.0)
        sp.pre.setValue(1000.0)
        pump()

    def o8(self, st):
        m = self.m
        m.set_record_stim("simple")
        pump()
        probe = self.part("probe").input
        if not any(hasattr(s, "stim") and s.row.ch.physical != probe for s in m.strips):   # only the probe's: + Add channel
            m.add_channel()
            pump(0.3)
        s = next(s for s in m.strips if hasattr(s, "stim") and s.row.ch.physical != probe)
        if not s.row.ch.enabled:
            m._channel_edited(s, "enabled", True)
            pump()
            s = self.strip_of(s.row.ch.physical)
        m._channel_stim_ticked(s, True)

    def o9(self, st):
        m = self.m
        m.tabs.pick("acq")
        pump(0.2)
        m.btn_rec.setChecked(True)
        pump(0.2)
        n0 = len(m.analysis_trials())
        for _ in range(3):
            m.btn_run.setChecked(True)
            pump(0.3)
            wait(lambda: not m.btn_run.isChecked(), 30, "a Simple pulse to stop")
            pump(0.3)
        print("trials:", n0, "->", len(m.analysis_trials()), flush=True)


    # -- Solve R and C (10–15)
    @property
    def ap(self):
        return self.m.analysis_page

    @property
    def pv(self):
        return self.ap.pad_view

    def to_pad(self):
        self.m.tabs.pick("analysis")
        pump(0.3)

    def tick_all(self):
        self.to_pad()
        self.ap.trials_panel.btn_select.click()
        pump(0.5)

    def probe_ch(self) -> str:
        phys = self.part("probe").input
        return self.strip_of(phys).row.ch.name

    def stim_ch(self) -> str:
        return self.ap.stim_channel.currentData() or self.m.monitor_name()

    def col(self, name):
        return next((c for c in self.pv.pad.columns if c.name == name), None)

    def add_col(self, c):
        from newt import padmodel as P  # noqa: F401
        old = self.col(c.name)
        if old is not None:
            self.pv.pad.columns.remove(old)
        self.pv.pad.columns.append(c)
        self.pv.column_edited()
        self.settle()

    def settle(self, s: float = 0.6):
        pump(s)
        wait(lambda: not self.pv._stale, 20, "the DataPad table")
        pump(0.1)

    def unit_of(self, name):
        return self.pv._included_table().units.get(name, "")

    def width_ms(self) -> float:
        return self.m.simple_page.width.value()

    def o10(self, st):
        self.tick_all()

    def o11(self, st):
        from newt import padmodel as P
        self.to_pad()
        sel = P.Selection("B", "B", "last", a_ms=0.25 * self.width_ms())
        self.add_col(P.Column("V_max", "measure", "mean", self.probe_ch(), sel, title="Max Voltage",
                              title_auto=False))

    def o12(self, st):
        from newt import padmodel as P
        self.to_pad()
        sel = P.Selection("B", "B", "last", a_ms=0.5 * self.width_ms())
        self.add_col(P.Column("I_max", "measure", "mean", self.stim_ch(), sel, title="Max Current",
                              title_auto=False))

    def o14(self, st):
        from newt import padmodel as P
        self.to_pad()
        self.add_col(P.Column("τ", "measure", "fit", self.probe_ch(), P.Selection("B", "B", "all"),
                              fit="exp", fit_get="τ", title="Time Constant", title_auto=False))

    R_UNITS = {("mV", "µA"): "kΩ", ("V", "µA"): "MΩ", ("mV", "mA"): "Ω", ("V", "A"): "Ω", ("mV", "nA"): "MΩ"}
    C_UNITS = {("ms", "kΩ"): "µF", ("s", "kΩ"): "mF", ("s", "Ω"): "F", ("ms", "Ω"): "mF", ("s", "MΩ"): "µF",
               ("ms", "MΩ"): "nF"}

    def o13(self, st):
        from newt import padmodel as P
        self.to_pad()
        u = self.R_UNITS[(self.unit_of("V_max"), self.unit_of("I_max"))]
        self.add_col(P.Column("R", "formula", expr="V_max / I_max", unit=u, title="Resistance", title_auto=False))

    def o15(self, st):
        from newt import padmodel as P
        self.to_pad()
        u = self.C_UNITS[(self.unit_of("τ"), self.col("R").unit)]
        self.add_col(P.Column("C", "formula", expr="τ / R", unit=u, title="Capacitance", title_auto=False))


    # -- Sweep the current (16–22)
    def board_name(self) -> str:
        def typed(v, unit):
            f, pre = next(((f, p) for f, p in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"),
                                               (1e-9, "n")) if abs(v) >= f), (1e-12, "p"))
            return f"{v / f:.3g}{pre}{unit}"
        return f"{typed(self.part('resistor').value, 'Ohm')} {typed(self.part('capacitor').value, 'F')}"

    def family(self, st=None):
        from newt import stim as S
        m, spg, sp = self.m, self.m.complex_page, self.m.simple_page
        m.tabs.pick("stim")
        pump(0.2)
        spg.n_trials.setValue(11)
        pump()
        step = S.new_part("step", level=-5.0, dur=sp.width.value())
        step.update({"m_level": "span", "e_level": 5.0})
        parts = [S.new_part("base", dur=sp.pre.value()), step, S.new_part("base", dur=sp.post.value())]
        spg._push_stimulus(S.Stimulus(shape="segments", parts=parts, name=S.to_segments(m.stimulus).name))
        pump()
        spg.refresh()
        m.protocol_runner.repeats.setValue(3)
        self.name_series()

    def name_series(self) -> None:
        """Series name, above Trials on the Record page: the circuit on the board (10kOhm 1uF)."""
        self.m.tabs.pick("acq")
        pump(0.2)
        box = self.m.trials_panel.label_box
        box.setText(self.board_name())
        box.editingFinished.emit()
        pump(0.2)

    o16 = o17 = o18 = o19 = family

    def o20(self, st):
        self.m.set_record_stim("complex")

    def run_family(self, st=None):
        m, tr = self.m, self.m.protocol_runner
        m.tabs.pick("acq")
        pump(0.2)
        n0 = len(m.analysis_trials())
        m.btn_rec.setChecked(True)
        pump(0.2)
        m.btn_run.setChecked(True)
        pump(1.0)
        wait(lambda: len(m.analysis_trials()) - n0 >= 33 and not tr.running, 600, "the family of 33")
        pump(0.5)
        if m.btn_run.isChecked():
            m.btn_run.setChecked(False)
        pump(0.5)
        print("trials:", n0, "->", len(m.analysis_trials()), flush=True)

    o21 = run_family

    def o22(self, st):
        self.tick_all()


    # -- R from every trial (23–28)
    @property
    def one(self):
        return self.ap.single_plot

    def open_chart(self, kind, *chosen):
        self.to_pad()
        self.pv._open_chart(kind, *chosen)
        pump(0.8)
        return self.one.focus_chart

    def scatter(self, y, group: str = ""):
        return self.open_chart("Scatter", "I_max", [y], group)

    def o23(self, st):
        self.scatter("V_max")

    def vfig(self):
        from newt.padcharts import ScatterChart
        return next(ch for ch in self.ap.chart_list.charts() if isinstance(ch, ScatterChart) and not ch.group
                    and ch.xs.currentData() == "I_max" and "V_max" in ch.columns.ticked())

    def o24(self, st):
        ch = self.vfig()
        self.one.focus(ch)
        pump(0.3)
        self.one.fit.setCurrentIndex(self.one.fit.findData("line"))
        pump(0.3)

    def o25(self, st):
        ch = self.vfig()
        self.one.focus(ch)
        pump(0.3)
        orig = QtWidgets.QInputDialog.getText
        QtWidgets.QInputDialog.getText = staticmethod(lambda *a, **k: ("Notebook", True))
        try:
            self.one._save_style()
        finally:
            QtWidgets.QInputDialog.getText = orig

    def o26(self, st):
        self.scatter("R")

    def o27(self, st):
        self.scatter("C")

    def o28(self, st):
        from newt import padmodel as P
        self.to_pad()
        if self.col("I_size") is None:
            self.add_col(P.Column("I_size", "formula", expr="abs(I_max)", unit=self.unit_of("I_max"),
                                  title="Current Size", title_auto=False))
        top = max(abs(v) for v in self.pv._included_table().values["I_max"] if v == v)
        self.pv.filters = [["I_size", ">", f"{0.05 * top:g}"]]
        self.pv._filters_edited()
        self.settle()


    # -- How sure are you? (29–33)
    @staticmethod
    def pick(box, data):
        k = box.findData(data)
        if k < 0:
            raise RuntimeError(f"no {data!r} in {[box.itemData(i) for i in range(box.count())]}")
        box.setCurrentIndex(k)
        pump(0.3)

    def rows(self, show, by=None):
        self.to_pad()
        self.pv._rows_set("show", show)
        if by is not None:
            self.pv._rows_set("by", by)
        self.settle()

    def charts(self, cls):
        return [ch for ch in self.ap.chart_list.charts() if isinstance(ch, cls)]

    def histogram(self, y, n=8):
        from newt.padcharts import HistogramChart
        ch = next((c for c in self.charts(HistogramChart) if c.xs.currentData() == y), None)
        if ch is None:
            ch = self.open_chart("Histogram", y, "count")
        self.one.focus(ch)
        pump(0.3)
        self.pick(ch.bins, "count")
        ch.nbins.setText(str(n))
        ch.nbins.editingFinished.emit()
        pump(0.5)
        return ch

    def pooled(self, y, show="bars", error="ci95"):
        from newt import padmodel as P
        from newt.padcharts import GroupsChart
        if self.pv.pad.combine["show"] == "trials" or self.pv.pad.combine["by"] != P.ALL_ROWS:
            self.rows("means", P.ALL_ROWS)
        ch = next((c for c in self.charts(GroupsChart) if c.group and json.loads(c.group).get("by") == P.ALL_ROWS
                   and y in c.columns.ticked()), None)
        if ch is None:
            ch = self.open_chart("Groups", [y], "", self.pv.combine_spec())
        self.one.focus(ch)
        pump(0.3)
        self.pick(ch.show_as, show)
        self.pick(ch.error, error)
        return ch

    def o29(self, st):
        self.histogram("R")

    def o30(self, st):
        self.pooled("R")

    def o31(self, st):
        self.histogram("C")
        self.pooled("C")

    def o32(self, st):
        ch = self.pooled("R")
        for how in ("bars", "box", "violin", "dots", "bars"):
            self.pick(ch.show_as, how)
            self.q.tick()

    def o33(self, st):
        self.rows("means", "group")
        if "point per group" in self.say(st.title):
            self.scatter("V_max", self.pv.combine_spec())


    # -- Two more circuits (34–41)
    def o34(self, st):
        if "resistor" in self.say(st.title).lower():
            self.m.tabs.pick("board")
            pump(0.2)
            self.select("resistor")
            r = self.part("resistor").value
            self.bp.ohms.setValue(r * 2)
            pump(0.3)
        else:
            self.name_series()
            pump(0.3)

    o35 = run_family

    def o36(self, st):
        self.tick_all()

    def o37(self, st):
        if "capacitor" in self.say(st.title).lower():
            self.m.tabs.pick("board")
            pump(0.2)
            self.select("capacitor")
            self.bp.farads.setValue(self.part("capacitor").value / 2)
            pump(0.3)
        else:
            self.o34(st)

    o38 = run_family

    def o39(self, st):
        self.tick_all()

    def o40(self, st):
        from newt import padmodel as P
        title = self.say(st.title)
        if "row per trial" in title:
            self.rows("trials")
        elif "series for each" in title.lower():
            self.pv.sort_rows([(self.pv.SORT_SERIES, False)])
            self.settle()
        else:
            if not any(f[0] == self.pv.SORT_SERIES for f in self.pv.filters):
                self.pv.filters.append([self.pv.SORT_SERIES, "≠", P.NO_SERIES])
            self.pv._filters_edited()
            self.settle()

    def by_group(self):
        from newt.padcharts import ScatterChart
        return next(ch for ch in self.charts(ScatterChart) if ch.group and json.loads(ch.group).get("by") == "group"
                    and "V_max" in ch.columns.ticked())

    def o41(self, st):
        self.rows("means", "group")
        self.one.focus(self.by_group())
        pump(0.5)

    # -- Is it different? (42–43)
    def rb(self, y):
        from newt.padcharts import GroupsChart
        return next((ch for ch in self.charts(GroupsChart) if ch.group and json.loads(ch.group).get("by") == "series"
                     and y in ch.columns.ticked()), None)

    def tested(self, y):
        self.rows("means", "series")
        ch = self.rb(y) or self.open_chart("Groups", [y], "", self.pv.combine_spec())
        self.one.focus(ch)
        self.m.tabs.pick("singleplot")          # where its settings are: a chart is drawn, and its test run, once it is seen
        pump(0.3)
        self.pick(ch.show_as, "bars")
        self.pick(ch.error, "ci95")
        self.pick(ch.test, "welch")
        pump(0.8)

    def o42(self, st):
        self.tested("R")

    def o43(self, st):
        if "which" in self.say(st.title).lower():
            self.q._flags.add("ask:I can say which")
            return
        self.tested("C")

    # -- The whole story (44–46)
    def send(self, ch):
        self.one.focus(ch)
        pump(0.5)
        self.one._chart_to_canvas()
        pump(0.8)

    def o44(self, st):
        from newt.padcharts import HistogramChart
        pc = self.ap.figure_canvas
        if pc.panels:
            return
        self.m.tabs.pick("singleplot")
        pump(0.3)
        self.one.open_quick("Response", new=True)
        pump(1.0)
        self.one._chart_to_canvas()
        pump(0.8)
        self.send(self.vfig())
        self.send(next(c for c in self.charts(HistogramChart) if c.xs.currentData() == "R"))
        self.send(self.by_group())
        self.send(self.rb("R"))
        self.send(self.rb("C"))

    def o45(self, st):
        from newt.figurecanvas import PX
        pc = self.ap.figure_canvas
        self.m.tabs.pick("plotcanvas")
        pump(0.3)
        panels = list(pc.panels)                  # sent in reading order: raw, per trial, summaries, compared
        x0 = y0 = 10.0
        x, y, row_h, gap = x0, y0, 0.0, 6.0
        for k, p in enumerate(panels):
            r = p.sceneBoundingRect()
            w, h = r.width() / PX, r.height() / PX
            if k in (2,):                          # row 2: the summaries and the circuits compared
                x, y, row_h = x0, y + row_h + gap, 0.0
            p.setPos(QtCore.QPointF(x * PX, y * PX))
            x += w + gap
            row_h = max(row_h, h)
        pump(0.2)
        box = QtCore.QRectF()
        for p in panels:
            box = box.united(p.sceneBoundingRect())
        box = box.adjusted(-4 * PX, -4 * PX, 4 * PX, 4 * PX)
        if not pc.artboards():
            pc.set_tool("artboard")
            pc.start_drawing("artboard", box.topLeft())
            pc.end_drawing(box.bottomRight())
            pump(0.3)
        else:                                     # Send to Canvas made one: make it hold every figure
            pc.artboards()[0].set_rect_mm(box.x() / PX, box.y() / PX, box.width() / PX, box.height() / PX)
            pump(0.3)
        pc.changed()

    def o46(self, st):
        pc = self.ap.figure_canvas
        a = pc.artboards()[0]
        pc.scene.clearSelection()
        a.setSelected(True)
        out = str(TMP / "whole_story.pdf")
        orig = QtWidgets.QFileDialog.getSaveFileName
        QtWidgets.QFileDialog.getSaveFileName = staticmethod(lambda *a_, **k: (out, "PDF (*.pdf)"))
        try:
            pc.export("board")
        finally:
            QtWidgets.QFileDialog.getSaveFileName = orig
        self.exported = out


def check(path: Path) -> bool:
    """Open the file in a fresh window and run every quest's opening "First: …" checks on it."""
    m = make_window()
    m.open_file(path)
    pump(2.0)
    wk = Walker(m)
    wk.to_pad()
    wk.settle(1.0)
    ok = True
    q = m.quest
    q._build()
    for lv in q.levels:
        leads = [st for st in lv.steps if str(wk.say(st.title) or "").startswith("First:")]
        for st in leads:
            q._flags.clear()
            got = bool(st.done())
            ok &= got
            print(f"  {lv.title}: {wk.say(st.title)}: {'yes' if got else 'NO'}", flush=True)
    n = len(m.analysis_trials())
    print(f"  trials: {n}, unticked: {len(m.analysis_page.hidden_trials())}, "
          f"charts: {len(list(m.analysis_page.chart_list.charts()))}, canvas figures: {len(m.analysis_page.figure_canvas.panels)}, "
          f"artboards: {len(m.analysis_page.figure_canvas.artboards())}", flush=True)
    return ok


def main(out: str) -> int:
    m = make_window()
    wk = Walker(m)
    levels = range(int(os.environ.get("WALK_FROM", 0)), int(os.environ.get("WALK_TO", 9)))
    if 0 in levels:
        # Record a real signal's trial is in volts on the DAQ's channel; Build and record sets that
        # channel to mV, which starts a new session. So its session is saved first, beside the other.
        wk.walk([0])
        first = Path(out).with_name(Path(out).stem + "_real_signal.newt")
        print("saved:", m.save_newt(first), flush=True)
        levels = [lv for lv in levels if lv]
    wk.walk(levels)
    m.tabs.pick("analysis")
    pump(0.5)
    path = m.save_newt(out)
    print("saved:", path, flush=True)
    if getattr(wk, "exported", None):
        pdf = Path(out).with_suffix(".pdf")
        shutil.copy(wk.exported, pdf)
        print("exported figure:", pdf, flush=True)
    print("checking it opens as it should:", flush=True)
    ok = check(Path(out))
    print("all quests' opening checks pass" if ok else "SOME OPENING CHECKS FAIL", flush=True)
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data" / "main_quest_done.newt")))
