"""Quick charts of DataPad columns, linked to the DataPad: change a column there and these
follow. Rows are as the DataPad makes them (each trial, segment, pulse…), ticked rows only.

  Scatter    Y against X, one point per row: one or more Y columns, X a column or the row order.
             Its series are its Y columns, each in its own color under its DataPad name (not the
             Trials list's groups: the rows are only numbers here).
  Groups     each group's values of one or more columns, side by side, shown as bars (the mean ±
             an error bar), boxes (the quartiles), violins (the smoothed spread) or the dots alone.
             A layout saved with the old Bars chart opens as Groups shown as bars.
  Histogram  how one column's values are spread: the rows in each bin, group by group.

What each draws is worked out in padscene.py (a scene) and drawn by web/static/padplot.js in a
web view (padweb.py); its figure on the Figure Canvas is drawn from the same scene (scene_figure).

They start empty: the student chooses what to plot (nothing is picked for them). The
DataPad's Plot… opens these, on the columns chosen there, big in chart focus.

Exclude points: with it on, a click on a row's dot leaves that row out (its tick in the
DataPad, so its trial leaves Analysis too); it stays as a hollow circle, and a click puts it
back. Add a point… types in a point by hand (a ◆, kept with the chart; Groups count it in its
group); with Exclude points on, a click deletes it.
"""
from __future__ import annotations

import copy
import json
import re

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import chartstyle as CS
from . import colors
from . import padmodel as P
from . import padscene as PS
from . import style
from .chartbase import Chart, dot_size
from .padscene import MAX_BINS, NO_GROUP, ROW_ORDER, plain_name  # noqa: F401  (kept here for older imports)
from .helpview import guide_button, guide_label
from .padweb import PadPlotView


def _number(text: str):
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


class NumberBox(QtWidgets.QLineEdit):
    """A number typed in, blank until it is (value() is None while it's blank): a chart setting
    that is the student's to choose, kept with the chart like its other settings."""

    valueChanged = QtCore.Signal()

    def __init__(self, hint: str, tip: str):
        super().__init__()
        self.setPlaceholderText(hint)
        self.setToolTip(tip)
        self.editingFinished.connect(self.valueChanged.emit)

    def value(self):
        return _number(self.text())

    def setValue(self, v) -> None:
        self.setText(f"{float(v):g}" if isinstance(v, (int, float)) else "")


class EdgesBox(QtWidgets.QLineEdit):
    """A histogram's own bin edges, typed: numbers apart by commas or spaces (a point for decimals)."""

    valueChanged = QtCore.Signal()

    def __init__(self):
        super().__init__()
        self.setPlaceholderText("e.g. 0, 5, 10, 20")
        self.setToolTip("Each bin's edges, in the column's own unit, apart by commas or spaces: 0, 5, 10, 20 makes "
                        "three bins, 0 to 5, 5 to 10 and 10 to 20. Bins can differ in width; values outside the "
                        "first and last edge aren't counted (the title says how many)")
        self.editingFinished.connect(self.valueChanged.emit)

    def numbers(self) -> list[float]:
        out = []
        for t in re.split(r"[,;\s]+", self.text().strip()):
            try:
                out.append(float(t.replace("−", "-")))
            except ValueError:
                pass
        return out

    def value(self) -> str:
        return self.text()

    def setValue(self, v) -> None:
        self.setText(v if isinstance(v, str) else "")


class ColumnList(QtWidgets.QListWidget):
    """The DataPad's number columns, each with a tick: the ones to plot."""

    changed = QtCore.Signal()

    def __init__(self, tip: str):
        super().__init__()
        self.setToolTip(tip)
        self.setMaximumHeight(130)
        self.itemChanged.connect(lambda *_: self.changed.emit())

    def ticked(self) -> list[str]:
        return [self.item(k).data(QtCore.Qt.ItemDataRole.UserRole) for k in range(self.count())
                if self.item(k).checkState() == QtCore.Qt.CheckState.Checked]

    def show_columns(self, names: list[str], shown: dict[str, str], ticked: list[str]) -> None:
        self.blockSignals(True)
        self.clear()
        for n in names:
            it = QtWidgets.QListWidgetItem(shown.get(n, n))
            it.setData(QtCore.Qt.ItemDataRole.UserRole, n)
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Checked if n in ticked else QtCore.Qt.CheckState.Unchecked)
            self.addItem(it)
        if not names:
            it = QtWidgets.QListWidgetItem("No DataPad columns yet")
            it.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            self.addItem(it)
        self.blockSignals(False)


OWN_SPREAD = "own"                # a Scatter of Combine by's groups: each Y column's own spread in each group


class PadChart(Chart):
    """What the DataPad charts share: following the DataPad, a ticked list of its columns
    (saved as the field `list_key`), its drawing in a web view, hover and click on a row's dot."""
    uses_units = False
    uses_blocks = False
    list_key = "y"
    web = True                                       # drawn in a web page, not by pyqtgraph: no plots()
    scene_kind = "scatter"
    view_moved = QtCore.Signal(bool)                 # its view zoomed or panned (True: by hand, on it)

    def __init__(self, page, cid: str = ""):
        super().__init__(page, cid)
        self.plotview = PadPlotView(self, picked=self._picked)
        self.plotview.menu_entries = self.menu_entries
        self.plotview.bridge.got_ticks.connect(self._ticked_preview)
        self.plotview.clicked.connect(self._clicked)
        self.plotview.view_changed.connect(lambda *v: self.view_moved.emit(bool(v[4])))
        self.plotview.text_typed.connect(self._typed_text)
        self.plotview.legend_edited.connect(self._legend_edited)
        self.body.addWidget(self.plotview, 1)
        self.scene: dict = PS.prompt("", self.scene_kind)
        self._hits: list = []                            # each row's dot: [trial from 1, column]
        self.typed: list[dict] = []                      # points typed in by hand, kept with the chart
        self.removed: list[dict] = []                    # rows left out from here: hollow, a click puts them back
        self._aspect = None                              # the plot's shape picked in chart focus (None: its own)
        self._grabbed = False                            # held in chart focus: a drag does what _tool says
        self._tool = "pan"                               # Single Plot's tool: select, pan or zoom
        self._fit = None                                 # Single Plot's fitted curve over it
        self._hooked = False
        self.skip: list[str] = []                        # legend entries (ids) split off to another chart
        self.entry_picks: list[str] = []                 # entries picked on the board, to split off

    def plots(self) -> list:
        return []                                        # (nothing of pyqtgraph's: see view_range and scene_figure)

    def _picked(self) -> bool:
        """Its frame is picked on the board (or it isn't on the board: in chart focus)."""
        w = self.parentWidget()
        while w is not None:
            if hasattr(w, "board") and hasattr(w, "picked"):
                return bool(w.picked)
            w = w.parentWidget()
        return True

    # -- what it draws, on screen ------------------------------------------------------------------
    def _set_scene(self, scene: dict) -> None:
        self.scene = scene
        self._hits = list(scene.get("hits") or [])

    def _prompt(self, text: str) -> None:
        self._set_scene(PS.prompt(text, self.scene_kind))

    def _send(self) -> None:
        v, L = self.plotview, self.look
        state = {"theme": "dark" if self._mode == style.DARK else "light", "editing": self.editing(),
                 "grab": self._grabbed, "tool": self._tool, "aspect": self._aspect, "picked": True, "fit": self._fit,   # (the view holds the wheel back)
                 "legend": PS.legend_entries(self.scene, L), "picks": self._pick_keys(),
                 "xpicks": list(self.entry_picks)}
        from . import figspec as F
        base = F._base_px({"curves": (self.scene or {}).get("curves") or []})    # a plain line's width
        self._sent_w = self.fig_wpx()
        v.draw(self.scene, L, CS.screen_px(L, self._sent_w, v.logicalDpiX(),
                                           bool(getattr(self, "print_preview", False)), base), state)

    def fig_wpx(self) -> float:
        """How wide its figure is on screen: the chart without the room round a shaped plot
        (as scene_figure measures it)."""
        v = self.plotview
        return float((v.ticks or {}).get("cw") or v.width())

    def px_per_pt(self) -> float:
        """Screen px per pt of its figure (Single Plot previews the print at this scale)."""
        return CS.px_per_pt(self.look, self.fig_wpx())

    def _ticked_preview(self, _d: dict) -> None:
        """Drawn: if its figure's width on screen came out other than it was drawn for, its
        print preview (sizes in pt) again at the width it has."""
        if getattr(self, "print_preview", False):
            was, now = getattr(self, "_sent_w", 0.0), self.fig_wpx()
            if was and abs(now - was) > 0.02 * was:
                self._send()

    def apply_look(self) -> None:
        """Its look (chartstyle.LOOK) on what it draws: the page draws both again."""
        self._send()
        for hook in list(self.look_hooks):
            hook()

    def apply_theme(self, mode: str) -> None:
        self._mode = mode
        self.plotview.set_theme(mode)
        self._send()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if getattr(self, "print_preview", False) or self.look.get("font") or self.look.get("font_ticks") \
                or self.look.get("font_title"):
            self._send()                                 # text set in pt on its figure: bigger as it grows

    # -- its view: Single Plot and the Look panel read and set it here ------------------------------
    def view_range(self) -> tuple | None:
        return self.plotview.view

    def set_view_range(self, x0: float, x1: float, y0: float, y1: float) -> None:
        self.plotview.view = (x0, x1, y0, y1)
        self.plotview.set_view(x0, x1, y0, y1)

    def auto_range(self, axis: str | None = None) -> None:
        self.plotview.auto_range()

    def rescale(self) -> None:
        self.auto_range()

    def axis_unit(self, axis: str) -> str:
        return ""                                        # (its units are in its axis labels)

    def set_plot_aspect(self, aspect) -> None:
        """The plot's shape (height / width) picked in chart focus; None: its own (Scatter's square)."""
        if aspect != self._aspect:
            self._aspect = aspect
            self.plotview.set_state(aspect=aspect)

    def set_grab(self, on: bool, tool: str = "pan") -> None:
        """In chart focus (on) a plain drag does what Single Plot's tool says: select, pan or zoom."""
        if (on, tool) != (self._grabbed, self._tool):
            self._grabbed, self._tool = on, tool
            self.plotview.set_state(grab=on, tool=tool)

    def show_fit(self, fit: dict | None) -> None:
        """Single Plot's fitted curve over it: {x, y, color, width_px, dash, html, where}, or None."""
        self._fit = fit
        self.plotview.set_fit(fit)

    def fit_sets(self) -> list[tuple[str, np.ndarray, np.ndarray]]:
        """What Single Plot's Fit can go through: [(name, x, y)] (none for groups or bins)."""
        return [(p["name"], np.asarray(p["x"], float), np.asarray(p["y"], float))
                for p in self.scene.get("points") or []]

    # -- its figure --------------------------------------------------------------------------------
    def scene_figure(self, view: bool = True) -> tuple[dict, dict]:
        """(spec, data) for figspec: the chart as it looks now, drawn by matplotlib from the same
        scene (box plots and violins too), over the same view, in its look."""
        from . import figspec as F
        S, L, v = self.scene, self.look, self.plotview
        if not S or S.get("empty"):
            raise ValueError("this chart has nothing to make a figure of")
        t = v.ticks or {}
        dpi = float(v.logicalDpiX() or 72.0)
        wpx, hpx = float(t.get("cw") or v.width()), float(t.get("ch") or v.height())
        texts = L.get("texts") or {}
        spec = F.new_spec(kind="curves")
        spec["title"] = texts.get("0:title") or ""         # its own title only if you typed one on it
        w_fig = CS.fig_mm(L)                                  # the width Single Plot previews it at
        if wpx > 50 and hpx > 50:
            spec["w0_mm"] = wpx / dpi * 25.4                 # drawn at its size on screen…
            spec["w_mm"] = w_fig                              # …shown at this width, everything scaled with it
            spec["h_mm"] = round(w_fig * hpx / wpx, 1)
        k = 72.0 / dpi                                        # a CSS px in pt
        back = float(spec["w0_mm"]) / w_fig if spec.get("w0_mm") else 1.0     # (figspec.on_page undoes it)
        spec["font"], spec["font_ticks"], spec["font_title"] = (v * back for v in CS.fonts(L, 1.0, True))
        rng = v.view if view else None
        if rng:
            spec["xlim"], spec["ylim"] = [rng[0], rng[1]], [rng[2], rng[3]]
        spec["lw"] = 1.2
        keys = CS.figure_keys(L)
        if spec.get("w0_mm"):                                 # text sizes you set are pt on the figure at its width
            w_fig = float(keys.get("w_mm") or spec["w_mm"])
            for key in ("font", "font_ticks", "font_title"):
                if key in keys:
                    keys[key] = keys[key] * float(spec["w0_mm"]) / w_fig
        spec.update(keys)
        if spec.get("grid") is True and S.get("grid") == "y":
            spec["grid"] = "y"                                # a chart of groups or bins: lines across only
        if wpx > 50 and hpx > 50:
            spec["h_mm"] = round(float(spec["w_mm"]) * hpx / wpx, 1)
        if not spec.get("w0_mm"):
            spec["w0_mm"] = None
        data = {"rects": S.get("rects") or [], "polys": S.get("polys") or [], "curves": S.get("curves") or [],
                "notes": S.get("notes") or [],
                "marks": [dict(m, size=CS.print_ms(L) * CS.px_per_pt(L, wpx)) for m in S.get("marks") or []],
                "lines": [], "fills": [], "bands": [],      # (markers: their pt on the figure, as Single Plot shows)
                "xlabel": texts.get("0:bottom", S.get("xlabel", "")), "ylabel": texts.get("0:left", S.get("ylabel", "")),
                "chart": self.name, "kx": 1.0, "ky": 1.0, "plot": 0, "pt_px": k, "lw0": 1.2,
                "lw0_by": back,
                "legend": PS.legend_entries(S, L), "ymin0": bool(S.get("ymin0")), "own_labels": True}
        if S.get("xcat"):
            data["xticks"], data["xticks_text"] = list(S.get("xticks") or []), list(S.get("xticks_text") or [])
        elif t.get("x"):
            data["xticks"] = list(t["x"])
        if t.get("y"):
            data["yticks"] = list(t["y"])
        if S.get("y2"):                                       # a second unit, up the right
            data["y2"] = {**S["y2"], "label": texts.get("0:right", S["y2"].get("label", "")),
                          "ticks": list(t.get("y2") or [])}
        if S.get("points"):
            data["points"] = [dict(p) for p in S["points"]]
        # a plain line prints at Lines pt (as Single Plot previews it): figspec.on_page makes its
        # width base · pt_px · lw / lw0 · (w_mm / w0_mm), so lw0 is what turns that into lw
        data["lw0"] = F._base_px(data) * k / data.pop("lw0_by")
        return spec, data

    # -- the DataPad -----------------------------------------------------------------------------
    def _hook_pad(self) -> None:
        """Follow the DataPad (made after the board: a chart put back with the board waits for it)."""
        pad = getattr(self.page, "pad_view", None)
        if pad is None:
            QtCore.QTimer.singleShot(0, self._hook_pad)
            return
        if not self._hooked:
            self._hooked = True
            pad.columns_changed.connect(self.pad_changed)
            pad.table_changed.connect(self.pad_changed)
            pad.went_stale.connect(self.refresh)         # trials regrouped: draw again (from a fresh table)
        self.pad_changed()

    def _pad_ready(self) -> bool:
        """The DataPad's table is up to date (worked out now if it was waiting). False: it was
        just worked out, and that draws this again."""
        pad = getattr(self.page, "pad_view", None)
        if pad is None:
            return False
        if pad._stale:
            pad.fresh()
            return False
        return True

    def pad_changed(self) -> None:
        """The DataPad changed: its columns, or their numbers."""
        self._fill_columns()
        self.refresh()

    def _numeric(self) -> list[str]:
        pad = getattr(self.page, "pad_view", None)
        return [] if pad is None else [c.name for c in pad.pad.columns if c.name not in pad.tab.text]

    def _choices(self) -> list[str]:
        """What can be plotted: each row's Trial, Series and Stimulus, then the columns of numbers."""
        return list(PS.INFO_KEYS) + self._numeric()

    def _shown(self, names) -> dict[str, str]:
        pad = getattr(self.page, "pad_view", None)
        return {n: PS.INFO_KEYS.get(n) or pad._shown_name(n) for n in names} if pad is not None else {}

    def _fill_columns(self) -> None:
        names = self._choices()
        want = self._wanted.pop(self.list_key, None)     # ticked when saved, listed now
        ticked = [want] if isinstance(want, str) else list(want) if want else self.columns.ticked()
        self.columns.show_columns(names, self._shown(names), ticked)
        if want and not set(ticked) <= set(names):
            self._wanted[self.list_key] = want           # not all there yet: keep waiting for them
        self._apply_wanted()

    def state(self) -> dict:
        s = super().state()
        if self.list_key not in self._wanted:
            s["fields"][self.list_key] = self.columns.ticked()
        s["typed"] = [dict(t) for t in self.typed]
        s["removed"] = [dict(r) for r in self.removed]
        s["skip"] = list(self.skip)
        return s

    def restore(self, state: dict) -> None:
        super().restore(state)
        self.skip = list(state.get("skip") or [])
        self.entry_picks = []
        self.typed = [dict(t) for t in state.get("typed", [])]
        self.removed = [dict(r) for r in state.get("removed", [])]
        self._fill_columns()
        self.refresh()

    def column_renamed(self, old: str, new: str) -> None:
        """A DataPad column got a new name: keep plotting it (the DataPad lists its columns
        again right after, and _fill_columns ticks these)."""
        want = self._wanted.get(self.list_key)
        ticked = [want] if isinstance(want, str) else list(want) if want else self.columns.ticked()
        if old in ticked:
            self._wanted[self.list_key] = [new if n == old else n for n in ticked]
        for e in self.typed + self.removed:
            for k in ("col", "xcol"):
                if e.get(k) == old:
                    e[k] = new

    def tick(self, names: list[str]) -> None:
        self._wanted.pop(self.list_key, None)
        self.columns.show_columns(self._choices(), self._shown(self._choices()), list(names))

    # -- its text and legend, edited on it ------------------------------------------------------
    def _typed_text(self, key: str, value: str) -> None:
        """A title, axis label or legend entry typed over on the chart (in chart focus)."""
        texts = self.look.setdefault("texts", {})
        ed = self._texts
        if value and ed.on_edit is not None and ed.on_edit(key, value):
            texts.pop(key, None)                         # the Figure tab's own title or label: kept there
        else:
            texts[key] = value
        self.saved()
        self.texts_changed()
        self.apply_look()

    def _legend_edited(self, d: dict) -> None:
        """The legend changed on the chart: an entry's marker, taken off, the order, its columns, its place."""
        L, op = self.look, d.get("op")
        if op == "mark" and d.get("key"):
            L.setdefault("legend_marks", {})[d["key"]] = d.get("mark") or "o"
            self.refresh()                               # (the points take the marker too)
        elif op == "hide" and d.get("key"):
            L["legend_hidden"] = list(dict.fromkeys([*(L.get("legend_hidden") or []), d["key"]]))
        elif op == "order":
            L["legend_order"] = [str(k) for k in d.get("keys") or []]
        elif op == "cols":
            L["legend_cols"] = max(1, min(3, int(d.get("n") or 1)))
        elif op == "pick":                               # picked on the board, to split off
            eid = d.get("id") if d.get("id") in self.drawn_ids() else \
                next((e.get("id") for e in self.scene.get("legend") or [] if e["key"] == d.get("key")), None)
            canvas = getattr(self.page, "canvas", None)
            if eid is not None and canvas is not None:
                canvas.entry_picked(self, eid, bool(d.get("add")))
            return
        elif op == "fit":                                # the fit's numbers, dragged to another corner
            sp = getattr(self.page, "single_plot", None)
            if sp is not None and getattr(sp, "focus_chart", None) is self and d.get("where"):
                sp.fit_moved(str(d["where"]), d.get("pos"))
            return
        elif op == "move":
            L["legend"] = d.get("where") or "best"
            L["legend_pos"] = list(d.get("pos") or []) if L["legend"] == "custom" else []
            sp = getattr(self.page, "single_plot", None)
            if sp is not None and getattr(sp, "focus_chart", None) is self:
                sp.legend_moved()                        # the Figure tab's legend Position
        else:
            return
        self.saved()
        self.apply_look()

    def legend_put_back(self) -> None:
        """The legend as the chart draws it: its place, order, entries, names, markers, one column."""
        L = self.look
        L.update(legend="best", legend_pos=[], legend_order=[], legend_hidden=[], legend_marks={}, legend_cols=1)
        L["texts"] = {k: v for k, v in (L.get("texts") or {}).items() if ":legend:" not in k}
        self.texts_changed()
        self.saved()
        self.refresh()

    def _guide(self, page: str) -> None:
        """Open a guide's section in the drawer beside the window."""
        self.page.main.open_guide(page)

    # -- merging charts, and splitting entries off -------------------------------------------------
    # Two charts of one kind that plot the same thing against the same axes merge into one: the
    # second's entries join the first's. Entries picked in a legend split off to a chart of their
    # own, and the rest stay. An entry is a legend line: a ticked column, a series of one (Scatter
    # by group: its id is column SEP series) or a group (Groups, Histogram); one left out is in skip.
    per_column = False                                   # Scatter: each entry belongs to a ticked column

    def drawn_ids(self) -> list[str]:
        """The entries it draws now (ids, padscene's)."""
        return list(self.scene.get("ids") or [])

    def _col_of(self, eid: str):
        return eid.split(PS.SEP)[0] if self.per_column else None

    def merge_key(self):
        """What must match for two of these charts to merge, or why this one can't (a str)."""
        return "Choose what it plots first"

    def y_units(self) -> set[str]:
        """The units up its Y axis: charts merge when they have two at most (the second up a
        right axis)."""
        pad = getattr(self.page, "pad_view", None)
        ticked = self.state()["fields"].get(self.list_key)
        if pad is None or not isinstance(ticked, list):
            return set()
        return {pad.tab.units.get(c, "") for c in ticked}

    def merge_why(self, other) -> str:
        """Why `other` can't merge into this chart ("": it can)."""
        if other.kind != self.kind:
            return f"Only charts of one kind merge: this is {self.kind}, that is {other.kind}"
        for c in (self, other):
            k = c.merge_key()
            if isinstance(k, str):
                return f"{c.name}: {k}"
            if not c.drawn_ids():
                return f"{c.name} draws nothing yet"
        if self.merge_key() != other.merge_key():
            return self.merge_unlike
        units = self.y_units() | other.y_units()
        if len(units) > 2:
            return "Their Y axes have three units or more: a chart has two at most, one up each side"
        if len(units) == 2 and (self.look.get("ylog") or other.look.get("ylog")):
            return "Their Y axes have different units: a second axis needs Y on a linear scale, not log"
        return ""

    merge_unlike = "They don't plot the same thing against the same X"

    def merged_state(self, other, s: dict | None = None, drawn: set | None = None) -> dict:
        """This chart's state (or `s`, one already merged, drawing `drawn`) with `other`'s entries
        joined to its own."""
        s = copy.deepcopy(s) if s is not None else self.state()
        drawn = set(self.drawn_ids()) if drawn is None else set(drawn)
        o, k = other.state(), self.list_key
        if isinstance(s["fields"].get(k), list) and isinstance(o["fields"].get(k), list):
            s["fields"][k] = list(dict.fromkeys(s["fields"][k] + o["fields"][k]))
        drawn |= set(other.drawn_ids())
        s["skip"] = sorted((set(s.get("skip") or []) | set(other.skip)) - drawn)
        for key in ("typed", "removed"):
            if key in s:
                s[key] += [t for t in o.get(key) or [] if t not in s[key]]
        return s

    def split_why(self, ids: list[str]) -> str:
        """Why these entries can't split off ("": they can)."""
        drawn = self.drawn_ids()
        picked = [i for i in ids if i in drawn]
        if not picked:
            return "Click entries in a chart's legend, or a Groups chart's group names, to split them off"
        if set(drawn) <= set(picked):
            return "Nothing would stay behind: leave at least one entry unpicked"
        return ""

    def split_states(self, ids: list[str]) -> tuple[dict, dict]:
        """(this chart's state without these entries, a new chart's with only them)."""
        drawn, k = self.drawn_ids(), self.list_key
        picked = {i for i in ids if i in drawn}
        mine = self.state()
        new = copy.deepcopy(mine)
        skip = set(self.skip)
        if not self.per_column:
            new["skip"] = sorted(skip | (set(drawn) - picked))
            mine["skip"] = sorted(skip | picked)
            return mine, new
        col = self._col_of
        ticked = list(mine["fields"].get(k) or [])
        taken = [c for c in ticked if any(col(i) == c for i in picked)]
        new["fields"][k] = taken
        new["skip"] = sorted(i for i in skip | (set(drawn) - picked) if col(i) in taken)
        left = skip | picked
        gone = {c for c in taken if all(i in left for i in drawn if col(i) == c)}
        mine["fields"][k] = [c for c in ticked if c not in gone]
        mine["skip"] = sorted(i for i in left if col(i) not in gone)
        for key in ("typed", "removed"):
            new[key] = [t for t in new.get(key) or [] if t.get("col") in taken]
            mine[key] = [t for t in mine.get(key) or [] if t.get("col") not in gone]
        return mine, new

    def _sides(self) -> tuple[list[str], list[str]]:
        """(the ticked columns up the left Y axis, those up the right): right empty with one axis."""
        pad = getattr(self.page, "pad_view", None)
        ticked = self.state()["fields"].get(self.list_key)
        if pad is None or not isinstance(ticked, list) or not self.scene.get("y2"):
            return list(ticked or []), []
        return PS.twin_split(ticked, pad.tab.units, bool(self.look.get("ylog")))

    def split_axes_why(self) -> str:
        """Why its two Y axes can't split into two charts ("": they can)."""
        left, right = self._sides()
        return "" if left and right else "It has one Y axis: there's nothing to split by axis"

    def split_axes_states(self) -> tuple[dict, dict]:
        """(this chart's state keeping its left-axis columns, a new chart's with the right-axis ones)."""
        left, right = self._sides()
        k = self.list_key
        mine = self.state()
        new = copy.deepcopy(mine)
        mine["fields"][k], new["fields"][k] = left, right
        for s, cols in ((mine, set(left)), (new, set(right))):
            if self.per_column:
                s["skip"] = sorted(i for i in s.get("skip") or [] if self._col_of(i) in cols)
            for key in ("typed", "removed"):
                if key in s:
                    s[key] = [t for t in s[key] or [] if t.get("col") in cols]
        return mine, new

    def menu_entries(self) -> list[tuple[str, object, str]]:
        """Its right-click menu: (text, act, why not: "" when it can)."""
        canvas = getattr(self.page, "canvas", None)
        if canvas is None or self not in canvas.here():
            return []
        out = []
        if self.entry_picks:
            out.append(("Split off picked entries", lambda: canvas.split_picked(),
                        self.split_why(self.entry_picks)))
        if self.scene.get("y2"):
            out.append(("Split the two Y axes into two charts", lambda: canvas.split_axes(self),
                        self.split_axes_why()))
        if not out:
            out.append(("Split off…", None, "Click entries in its legend (shift-click for more) to split "
                                            "them off; a chart with two Y axes splits into two"))
        why = canvas._merge_why()
        out.append((f"Merge {len(canvas.picked())} picked charts" if not why else "Merge picked charts",
                    lambda: canvas.merge_picked(), why))
        return out

    def _pick_keys(self) -> list[str]:
        on = set(self.entry_picks)
        return [e["key"] for e in self.scene.get("legend") or [] if e.get("id") in on]

    def set_entry_picks(self, ids: list[str]) -> None:
        self.entry_picks = list(ids)
        self.plotview.set_state(picks=self._pick_keys(), xpicks=list(self.entry_picks))

    # -- editing the points ----------------------------------------------------------------------
    def add_edit_controls(self) -> None:
        """Exclude points and Add a point…, last in its settings."""
        self.edit_box = QtWidgets.QCheckBox("Exclude points")
        self.edit_box.setToolTip("Click a dot to leave its row out (unticked in the DataPad, so its trial leaves "
                                 "Analysis too); click a hollow one to put it back; click a ◆ you typed to delete it")
        self.edit_box.toggled.connect(lambda on: self.plotview.set_state(editing=on))
        add = QtWidgets.QPushButton("Add a point…")
        add.setToolTip("Type in a point by hand (from a paper, say): drawn as a ◆ and kept with this chart")
        add.clicked.connect(self.add_point)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.edit_box)
        row.addWidget(add)
        row.addWidget(guide_button(self, self._guide, "plots.html#points", "Leaving points out, and adding them"))
        row.addStretch(1)
        self.form.addRow(row)

    def editing(self) -> bool:
        return getattr(self, "edit_box", None) is not None and self.edit_box.isChecked()

    def _removed_entry(self, row: int, col: str, x: float, y: float) -> dict:
        return {"trial": row - 1, "col": col, "y": float(y)}

    def leave_out(self, trial: int) -> None:
        """Leave this trial's row out (its DataPad tick), keeping its dots here, hollow, to put back."""
        for m in self.scene.get("marks") or []:
            for x, y, id_ in zip(m["x"], m["y"], m.get("ids") or []):
                if id_ and id_[0] == "row" and id_[2] == trial + 1 and 0 <= id_[1] < len(self._hits):
                    self.removed.append(self._removed_entry(trial + 1, self._hits[id_[1]][1], x, y))
        self.saved()
        self.page.set_hidden(("block", trial), True)

    def put_back(self, trial: int) -> None:
        self.removed = [e for e in self.removed if e["trial"] != trial]
        self.saved()
        self.page.set_hidden(("block", trial), False)

    def _still_out(self) -> list[dict]:
        """The rows left out from here that are still out (one put back elsewhere is forgotten)."""
        out = self.page.pad_view.excluded()
        self.removed = [e for e in self.removed if e["trial"] in out]
        return self.removed

    def _clicked(self, kind: str, k: int) -> None:
        """A point clicked (padscene's ids): a row's dot shows its trial, or leaves it out (Edit
        points); a hollow one is put back; a ◆ typed in is deleted (Exclude points)."""
        if kind == "row" and 0 <= k < len(self._hits):
            row = int(self._hits[k][0])
            if self.editing():
                self.leave_out(row - 1)
            else:
                self.page.show_trial(row - 1)
        elif kind == "hollow" and 0 <= k < len(self.removed):
            self.put_back(self.removed[k]["trial"])
        elif kind == "typed" and self.editing() and 0 <= k < len(self.typed):
            self.typed.pop(k)
            self.saved()
            self.refresh()

    def _number_box(self) -> QtWidgets.QLineEdit:
        box = QtWidgets.QLineEdit()
        box.setValidator(QtGui.QDoubleValidator())
        box.setPlaceholderText("a number")
        return box

    def _ask(self, title: str, rows: list[tuple[str, QtWidgets.QWidget]], numbers: list) -> bool:
        """A small dialog: these rows, OK once every number box holds a number."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(title)
        f = QtWidgets.QFormLayout(dlg)
        for label, w in rows:
            f.addRow(label, w)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        ok = bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        ok.setText("Add")

        def ready(*_) -> None:
            ok.setEnabled(all(_number(b.text()) is not None for b in numbers))
        for b in numbers:
            b.textChanged.connect(ready)
        ready()
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        return bool(dlg.exec())


class ScatterChart(PadChart):
    kind = "Scatter"
    y = "DataPad columns"
    tip = "Plot DataPad columns against another: one point per row, or per group when the DataPad combines them"
    scene_kind = "scatter"
    help, help_what = "plots.html#kinds", "Which chart for which question"
    per_column = True

    def __init__(self, page, cid: str = ""):
        super().__init__(page, cid)
        self.columns = ColumnList("Tick the DataPad columns that run up: one or more")
        self.columns.changed.connect(lambda: (self.refresh(), self.saved()))
        self.form.addRow("Y", self.columns)
        self.xs = QtWidgets.QComboBox()
        self.xs.setToolTip("The DataPad column that runs across (or the rows in order)")
        self.xs.setPlaceholderText("Choose…")            # nothing picked for you
        self.field("x", "X", self.xs)
        # a point per row, or (plotted while the DataPad combined its rows) per group of Combine by as it
        # was then, ± each Y's own spread there: made in the DataPad, never a setting of the chart
        self.group = ""
        swap = QtWidgets.QPushButton("Swap X and Y")
        swap.setToolTip("With one Y ticked: it runs across, X runs up")
        swap.clicked.connect(self._swap)
        self.form.addRow(swap)
        self.logs = {}
        for key, text in (("xlog", "Log X"), ("ylog", "Log Y")):
            b = QtWidgets.QCheckBox(text)
            b.setToolTip("A log scale (leaves out rows at zero or below)")
            b.toggled.connect(lambda on, key=key: (self.set_look(key, on), self.refresh()))
            self.logs[key] = b
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.logs["xlog"])
        row.addWidget(self.logs["ylog"])
        row.addStretch(1)
        self.form.addRow(row)
        self.look_hooks.append(self._show_logs)
        self.point_size = dot_size(self.main.settings, "scatter_point_size", 8, 20, "The size of the dots")
        self.field("dots", "Dot size", self.point_size)
        self.add_edit_controls()
        self._hook_pad()
        self.apply_theme(self._mode)

    def _fill_columns(self) -> None:
        names = self._numeric()
        keep = self.xs.currentData()
        self.xs.blockSignals(True)
        self.xs.clear()
        self.xs.addItem("Row order", ROW_ORDER)
        for n, s in self._shown(self._choices()).items():
            self.xs.addItem(s, n)
        self.xs.setCurrentIndex(self.xs.findData(keep) if keep is not None else -1)
        self.xs.blockSignals(False)
        super()._fill_columns()

    def state(self) -> dict:
        s = super().state()
        s["fields"]["points"] = self.group
        return s

    def restore(self, state: dict) -> None:
        self.group = (state.get("fields") or {}).get("points") or ""
        super().restore(state)

    def merge_key(self):
        x, ys = self.xs.currentData(), self.columns.ticked()
        if x is None or not ys:
            return "choose its X and Y first"
        return (x, self.group)

    def column_renamed(self, old: str, new: str) -> None:
        super().column_renamed(old, new)
        if self._wanted.get("x", self.xs.currentData()) == old:
            self._wanted["x"] = new                      # picked again once the X list holds the new name

    def choose(self, x: str, ys, group: str = "") -> None:
        """Plot these columns (the ones the student chose in the DataPad): a point per row, or
        per group of Combine by (group: its combine_spec), each ± its own spread there."""
        self.group = group
        self._fill_columns()
        self.xs.blockSignals(True)
        self.xs.setCurrentIndex(self.xs.findData(x or ROW_ORDER))
        self.xs.blockSignals(False)
        self.tick([ys] if isinstance(ys, str) else ys)
        self.refresh()
        self.saved()

    def _swap(self) -> None:
        x, ys = self.xs.currentData(), self.columns.ticked()
        if x in (None, ROW_ORDER) or len(ys) != 1:
            return                                       # the row order can't run up
        self.look["xlog"], self.look["ylog"] = self.look["ylog"], self.look["xlog"]
        self.choose(ys[0], [x], self.group)

    def _removed_entry(self, row: int, col: str, x: float, y: float) -> dict:
        return {"trial": row - 1, "col": col, "y": float(y), "x": float(x), "xcol": self.xs.currentData()}

    def add_point(self) -> None:
        """Type in a point: X, Y (and which Y column, with several)."""
        xk, ys = self.xs.currentData(), self.columns.ticked()
        if xk is None or xk in (PS.SERIES_KEY, PS.STIM_KEY) or not ys:
            return                                       # (names across: no X to type)
        xb, yb = self._number_box(), self._number_box()
        col = QtWidgets.QComboBox()
        for c in ys:
            col.addItem(self._shown([c]).get(c, c), c)
        rows = [("X: " + ("row" if xk == ROW_ORDER else plain_name(self._shown([xk]).get(xk, xk))), xb)]
        rows += [("Column", col)] if len(ys) > 1 else []
        rows += [("Y", yb)]
        if self._ask("Add a point", rows, [xb, yb]):
            self.typed.append({"x": _number(xb.text()), "y": _number(yb.text()), "col": col.currentData(),
                               "xcol": xk})
            self.saved()
            self.refresh()

    def _show_logs(self) -> None:
        for key, b in self.logs.items():
            b.blockSignals(True)
            b.setChecked(bool(self.look.get(key)))
            b.blockSignals(False)

    def draw(self) -> None:
        xk, ys = self.xs.currentData(), self.columns.ticked()
        if xk is not None and ys and not self._pad_ready():
            return
        if xk is None or not ys or getattr(self.page, "pad_view", None) is None:
            self._prompt("Click this chart, then choose Y and X in its settings beside it" if self._choices()
                         else "Add columns to the DataPad, then choose Y and X")
            return
        pad = self.page.pad_view
        size = float(self.point_size.value())
        if self.group:
            spec = json.loads(self.group)
            names = list(dict.fromkeys(ys + [xk, spec.get("by", "")]))
            rows = pad.combined_rows(spec)
            series = pad.series_of([g for g, _n, _s in rows]) if spec.get("by") == "group" else None
            # one Y: its series take the session's group colors, listed (and picked) in the Colors tab
            order = [s for s in dict.fromkeys(series or []) if s] if len(ys) == 1 else []
            looks = getattr(self.page, "_looks", None)
            self._series_order = order
            tint = ({s: self.page.series_color(s) for s in order} if hasattr(self.page, "series_color")
                    else {s: colors.page_color(j, order, looks) for j, s in enumerate(order)}) if looks else None
            self._set_scene(PS.scatter_groups_scene(rows, spec=spec, x=xk, ys=ys,
                                                    err=OWN_SPREAD, shown=self._shown(names),
                                                    units=pad.tab.units, look=self.look, size=size, series=series,
                                                    skip=self.skip, series_colors=tint))
            return
        self._series_order = []
        # its colors: the groups' (or, Color by Series in the Colors tab, their series'), as every chart's
        snap = pad.snapshot([c for c in ys + [xk] if c != ROW_ORDER])
        self._set_scene(PS.scatter_scene(snap, x=xk, ys=ys, shown=self._shown(ys + [xk]), look=self.look, size=size,
                                         typed=self.typed, removed=self._still_out()))


class GroupsChart(PadChart):
    kind = "Groups"
    y = "DataPad columns"
    tip = "Compare the groups, or show how one column's values spread: as bars, boxes, violins or dots"
    list_key = "cols"
    scene_kind = "groups"
    help, help_what = "plots.html#spread", "Seeing a spread: histograms, boxes and violins"

    def __init__(self, page, cid: str = ""):
        super().__init__(page, cid)
        self.group = ""            # Combine by as it was when plotted (a combine_spec): All rows or a column groups
        self.columns = ColumnList("Tick the DataPad columns to show for each group")
        self.columns.changed.connect(lambda: (self.refresh(), self.saved()))
        self.form.addRow("Columns", self.columns)
        self.show_as = QtWidgets.QComboBox()
        for key, text in PS.SHOWS.items():
            self.show_as.addItem(text, key)
        self.show_as.setPlaceholderText("Choose…")       # nothing picked for you
        self.show_as.setCurrentIndex(-1)
        self.show_as.setToolTip("Bars: each group's mean, with an error bar. Box: its median and quartiles, with "
                                "whiskers to the furthest value within 1.5 × the box's height (the interquartile "
                                "range). Violin: the shape of its spread, beside its dots. Dots: every row. Beside a box or "
                                "the dots: the mean and its error bar")
        self.field("show", "Show as", self.show_as, self._show_changed)
        self.kernel = NumberBox("Auto", "How wide each value's bump is in a violin, in the column's own unit (the "
                                "SD of a Gaussian round each value). Wider: smoother; narrower: every bump shows. "
                                "Blank: Silverman's rule picks it from each group's values (the median dot's tip "
                                "says what it picked)")
        self.field("kernel", "Kernel width", self.kernel)
        self.error = QtWidgets.QComboBox()
        for key, text in PS.ERRORS.items():
            self.error.addItem(text, key)
        self.error.setToolTip("The error bar round each mean: the standard error of the mean, the standard "
                              "deviation, the 95% confidence interval, or none (a box or violin then has no "
                              "mean beside it)")
        self.field("error", guide_label("Error bars", self._guide, "plots.html#sure",
                                        "SD, SEM and the 95% confidence interval"), self.error)
        self.each = QtWidgets.QCheckBox("Show data points")
        self.each.setChecked(True)
        self.each.setToolTip("Each row's value as a dot over its group's bar, box or violin")
        self.field("each", "", self.each)
        self.point_size = dot_size(self.main.settings, "bars_point_size", 7, 20, "The size of the dots")
        self.field("dots", "Dot size", self.point_size)
        # a significance test of the groups: a bracket with p over them, and the result in words below
        self.test = QtWidgets.QComboBox()
        for key, text in (("", "None"), ("welch", "Welch's t-test"), ("student", "Student's t-test"),
                          ("mwu", "Mann–Whitney U test")):
            self.test.addItem(text, key)
        self.test.setToolTip("Are the groups' values different? Two groups: the test chosen. Three or more: "
                             "one-way ANOVA for a t-test, Kruskal–Wallis for Mann–Whitney, all at once")
        self.field("test", guide_label("Test", self._guide, "stats-groups.html#which", "Which test?"), self.test)
        self.test_said = QtWidgets.QLabel()
        self.test_said.setWordWrap(True)
        self.test_said.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.form.addRow(self.test_said)
        self.test_said.hide()
        self.add_edit_controls()
        self._show_changed(draw=False)
        self._hook_pad()
        self.apply_theme(self._mode)

    def state(self) -> dict:
        s = super().state()
        s["fields"]["points"] = self.group
        return s

    def restore(self, state: dict) -> None:
        fields = state.get("fields") or {}
        self.group = fields.get("points") or ""
        if "show" not in fields:                         # saved by the old Bars chart: its bars
            state = {**state, "fields": {**fields, "show": "bars"}}
        super().restore(state)
        self._show_changed(draw=False)

    merge_unlike = "They don't group the rows the same way, or show them the same way"

    def merge_key(self):
        if not self.columns.ticked() or not self.show_as.currentData():
            return "tick its columns and choose Show as first"
        return (self.group, self.show_as.currentData())

    def _show_changed(self, draw: bool = True) -> None:
        how = self.show_as.currentData()
        self.error.setEnabled(bool(how) and how != "violin")      # a violin draws no mean or error bar
        self.form.setRowVisible(self.kernel, how == "violin")
        self.each.setEnabled(how in ("bars", "box", "violin"))
        if draw:
            self.refresh()

    def choose(self, cols, show: str = "", group: str = "") -> None:
        """Show these columns (the ones the student chose in the DataPad), and how, if chosen there;
        grouped as Combine by grouped the rows then (group: its combine_spec; "": the Trials list's groups)."""
        self.group = group
        self._fill_columns()
        if show:
            self.show_as.blockSignals(True)
            self.show_as.setCurrentIndex(self.show_as.findData(show))
            self.show_as.blockSignals(False)
            self._show_changed(draw=False)
        self.tick([cols] if isinstance(cols, str) else cols)
        self.refresh()
        self.saved()

    def _removed_entry(self, row: int, col: str, x: float, y: float) -> dict:
        snap = self.page.pad_view.snapshot([], self.group)
        g = next((g for r, g in zip(snap["rows"], snap["groups"]) if r == row), "")
        return {"trial": row - 1, "col": col, "y": float(y), "group": g}

    def _groups(self) -> list[str]:
        return PS.group_order(self.page.pad_view.snapshot([], self.group))

    def add_point(self) -> None:
        """Type in a value: its column and group (it counts in that group)."""
        cols = self.columns.ticked()
        if not cols or getattr(self.page, "pad_view", None) is None:
            return
        col, grp, vb = QtWidgets.QComboBox(), QtWidgets.QComboBox(), self._number_box()
        for c in cols:
            col.addItem(self._shown([c]).get(c, c), c)
        for g in self._groups():
            grp.addItem(g or NO_GROUP, g)
        rows = ([("Column", col)] if len(cols) > 1 else []) + [("Group", grp), ("Value", vb)]
        if self._ask("Add a point", rows, [vb]):
            self.typed.append({"col": col.currentData(), "group": grp.currentData(), "y": _number(vb.text())})
            self.saved()
            self.refresh()

    def draw(self) -> None:
        cols, how = self.columns.ticked(), self.show_as.currentData()
        if cols and how and not self._pad_ready():
            return
        if not cols or not how or getattr(self.page, "pad_view", None) is None:
            self._prompt("Add columns to the DataPad, then tick them here" if not self._choices() else
                         "Click this chart, then tick the columns to show and choose Show as in its settings "
                         "beside it" if not cols and not how else
                         "Click this chart, then choose Show as in its settings beside it" if not how else
                         "Click this chart, then tick the columns to show in its settings beside it")
            return
        snap = PS.without_groups(self.page.pad_view.snapshot(cols, self.group), self.skip)
        self._set_scene(PS.groups_scene(snap, cols=cols, show=how, error=self.error.currentData() or "",
                                        each=self.each.isChecked(), shown=self._shown(cols), look=self.look,
                                        size=float(self.point_size.value()), typed=self.typed,
                                        removed=self._still_out(), test=self.test.currentData() or "",
                                        kernel=self.kernel.value()))
        said = self.scene.get("test") or []
        self.test_said.setText("\n".join(said))
        self.test_said.setVisible(bool(said))


SPLIT_SERIES, SPLIT_STIM = "(series)", "(stimulus)"   # Split by's Series and Stimulus (never a column's name)


class HistogramChart(PadChart):
    kind = "Histogram"
    y = "A DataPad column"
    tip = "How one DataPad column's values are spread: how many rows fall in each bin, split by the column you choose"
    scene_kind = "histogram"
    help, help_what = "plots.html#spread", "Seeing a spread: histograms, boxes and violins"

    def __init__(self, page, cid: str = ""):
        super().__init__(page, cid)
        self.xs = QtWidgets.QComboBox()
        self.xs.setToolTip("The DataPad column whose values are counted")
        self.xs.setPlaceholderText("Choose…")            # nothing picked for you
        self.field("x", "Column", self.xs, then=lambda: (self._show_bin_box(), self.refresh()))
        self.split = QtWidgets.QComboBox()
        self.split.setToolTip("The DataPad column whose words split the rows into series, each with its own bars: "
                              "Series (the name typed in Complex Stimulus), Stimulus, or a text column of yours. "
                              "Nothing: every row in one set of bars")
        self.field("split", "Split by", self.split)
        self.bins = QtWidgets.QComboBox()
        for text, mode in (("Auto", "auto"), ("Number of bins", "count"), ("Bin width", "width"), ("Edges", "edges")):
            self.bins.addItem(text, mode)
        self.bins.setToolTip("How the values are split into bins. Auto: a round width worked out from the values "
                             "(numpy's auto rule). Number of bins: that many, equally wide, from the least value to "
                             "the most. Bin width: bins starting at whole multiples of it. Edges: your own")
        self.field("bins", "Bins", self.bins, then=self._bins_changed)
        self.nbins = NumberBox("Type how many", "How many bins, equally wide, from the least value to the most")
        self.field("nbins", "Number", self.nbins)
        self.bin = NumberBox("Type a width", "How wide each bin is, in the column's own unit. Bins start at "
                                               "whole multiples of it (0, 1 width, 2 widths…)")
        self.field("bin", "Bin width", self.bin)
        self.edges = EdgesBox()
        self.field("edges", "Edges", self.edges)
        self.show_as = QtWidgets.QComboBox()
        self.show_as.addItem("Count", "count")
        self.show_as.addItem("Percent", "percent")
        self.show_as.addItem("Probability", "fraction")
        self.show_as.setToolTip("Count: how many rows fall in each bin. Percent: what % of the group's rows do. "
                                "Probability: that share as 0 to 1 (the bars add up to 1). Percent and "
                                "Probability compare groups of different sizes")
        self.field("show", "Show", self.show_as)
        self._hook_pad()
        self.apply_theme(self._mode)
        self._show_bin_box()

    def _show_bin_box(self) -> None:
        """Only the box Bins asks for: how many, the width or the edges (Auto: none)."""
        mode = self.bins.currentData()
        names = self.xs.currentData() in (PS.SERIES_KEY, PS.STIM_KEY)    # a bar for each name: no bins
        self.form.setRowVisible(self.bins, not names)
        for box, m in ((self.nbins, "count"), (self.bin, "width"), (self.edges, "edges")):
            self.form.setRowVisible(box, mode == m and not names)

    def _bins_changed(self) -> None:
        self._show_bin_box()
        self.refresh()

    def restore(self, state: dict) -> None:
        f = state.get("fields") or {}
        if "bins" not in f and isinstance(f.get("bin"), (int, float)) and f["bin"] > 0:
            state = {**state, "fields": {**f, "bins": "width"}}     # from before Bins: its width kept
        super().restore(state)
        self._show_bin_box()

    def _fill_columns(self) -> None:
        names = self._numeric()
        keep = self.xs.currentData()
        self.xs.blockSignals(True)
        self.xs.clear()
        for n, s in self._shown(self._choices()).items():
            self.xs.addItem(s, n)
        self.xs.setCurrentIndex(self.xs.findData(keep) if keep is not None else -1)
        self.xs.blockSignals(False)
        self._show_bin_box()
        pad = getattr(self.page, "pad_view", None)
        words = [n for n in (pad.tab.text if pad is not None else {})]      # the text columns, now
        keep = self.split.currentData() or SPLIT_SERIES
        self.split.blockSignals(True)
        self.split.clear()
        for name, key in (("Series", SPLIT_SERIES), ("Stimulus", SPLIT_STIM), *((s, n) for n, s in self._shown(words).items()),
                          ("Nothing: one set of bars", P.ALL_ROWS)):
            self.split.addItem(name, key)
        self.split.setCurrentIndex(max(self.split.findData(keep), 0))      # (its column gone: Series)
        self.split.blockSignals(False)
        self._apply_wanted()

    def state(self) -> dict:
        s = Chart.state(self)                           # one column (the field x): no ticked list, no typed points
        s["skip"] = list(self.skip)
        return s

    merge_unlike = "They don't count the same column in the same bins, split the same way"

    def merge_key(self):
        f = Chart.state(self)["fields"]
        if self.xs.currentData() is None or (isinstance(self.bin_spec(), str)
                                             and self.xs.currentData() not in (PS.SERIES_KEY, PS.STIM_KEY)):
            return "choose its column and bins first"
        return tuple(str(f.get(k)) for k in ("x", "split", "bins", "nbins", "bin", "edges", "show"))

    def column_renamed(self, old: str, new: str) -> None:
        if self._wanted.get("x", self.xs.currentData()) == old:
            self._wanted["x"] = new                      # picked again once the list holds the new name
        if self._wanted.get("split", self.split.currentData()) == old:
            self._wanted["split"] = new

    def choose(self, col: str, show: str = "") -> None:
        """Count this column (the one the student chose in the DataPad), shown as they chose:
        count, percent or fraction (probability)."""
        self._fill_columns()
        if self.show_as.findData(show) >= 0:
            self.show_as.setCurrentIndex(self.show_as.findData(show))
        self.xs.blockSignals(True)
        self.xs.setCurrentIndex(self.xs.findData(col))
        self.xs.blockSignals(False)
        self.refresh()
        self.saved()

    def editing(self) -> bool:
        return False

    def add_point(self) -> None:
        pass

    def bin_spec(self):
        """Bins as histogram_scene takes them, or what's still to type (a str)."""
        mode = self.bins.currentData() or "auto"
        if mode == "count":
            n = self.nbins.value()
            return ("count", n) if n and n >= 1 else "No bins yet: type how many in its settings beside it"
        if mode == "width":
            w = self.bin.value()
            return ("width", w) if w and w > 0 else "No bins yet: type a bin width in its settings beside it"
        if mode == "edges":
            e = self.edges.numbers()
            return ("edges", e) if len(e) >= 2 else ("No bins yet: type two edges or more in its settings beside "
                                                     "it (e.g. 0, 5, 10)")
        return ("auto", None)

    def draw(self) -> None:
        c, bins = self.xs.currentData(), self.bin_spec()
        if c is not None and not self._pad_ready():
            return
        if c is None or getattr(self.page, "pad_view", None) is None:
            self._prompt("Click this chart, then choose its column in its settings beside it"
                         if self._choices() else "Add columns to the DataPad, then choose one here")
            return
        if isinstance(bins, str) and c not in (PS.SERIES_KEY, PS.STIM_KEY):
            self._prompt(bins)
            return
        pad = self.page.pad_view
        split = self.split.currentData() or SPLIT_SERIES
        key = {SPLIT_SERIES: pad.SORT_SERIES, SPLIT_STIM: pad.SORT_STIM}.get(split, split)
        snap = pad.snapshot([c], json.dumps({"by": P.ALL_ROWS} if split == P.ALL_ROWS else {"by": "key", "key": key}))
        snap = PS.without_groups(snap, self.skip)
        self._set_scene(PS.histogram_scene(snap, col=c, bins=bins, stat=self.show_as.currentData() or "count",
                                           shown=self._shown([c]), look=self.look))


BarsChart = GroupsChart                              # (the old name)
