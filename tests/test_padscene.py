"""The DataPad charts' scenes (padscene.py): what Scatter, Groups and Histogram draw, worked out
in plain Python, with no Qt and no web page. The numbers are like the circuit quest's: 33
trials, I from -5 µA to 5 µA, R = V_max / I (blank at I = 0)."""
import numpy as np
import pytest

from newt import padscene as PS

I = np.repeat(np.linspace(-5, 5, 11), 3)
V = I + np.random.default_rng(7).normal(0, 0.01, len(I))
with np.errstate(all="ignore"):
    R = np.where(np.abs(I) > 1e-9, V / I, np.nan)
SHOWN = {"I": "I", "V_max": "V_max", "R": "R"}
LOOK = {"legend_marks": {}, "legend_order": [], "legend_hidden": [], "texts": {}}


def snap(groups=None, **cols):
    cols = cols or {"I": I, "V_max": V, "R": R}
    n = len(next(iter(cols.values())))
    groups = groups or [""] * n
    colors = {g: c for g, c in zip(dict.fromkeys(g for g in groups if g), ("#0072B2", "#D55E00"))}
    return {"rows": list(range(1, n + 1)), "groups": list(groups), "colors": colors, "alpha": 1.0,
            "cols": {k: [float(x) for x in v] for k, v in cols.items()},
            "units": {"I": "µA", "V_max": "V", "R": "MΩ"}}


def all_marks(S):
    return [(x, y, i) for m in S.get("marks", []) for x, y, i in zip(m["x"], m["y"], m["ids"])]


# -- numbers -------------------------------------------------------------------------------------
def test_error_bars_sd_sem_and_the_95_percent_interval():
    v = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    sd = np.std(v, ddof=1)
    assert PS.spread_of(v, "sd") == pytest.approx(sd)
    assert PS.spread_of(v, "sem") == pytest.approx(sd / np.sqrt(5))
    assert PS.spread_of(v, "ci95") == pytest.approx(2.776445 * sd / np.sqrt(5), rel=1e-5)   # t(0.975, 4)
    assert PS.spread_of(v, "") == 0 and PS.spread_of(v[:1], "sem") == 0


def test_box_whiskers_stop_at_one_and_a_half_quartile_ranges():
    v = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 40.0])
    st = PS.box_stats(v)
    assert (st["q1"], st["med"], st["q3"]) == (3.0, 5.0, 7.0)
    assert (st["lo"], st["hi"]) == (1.0, 8.0)
    assert list(st["out"]) == [40.0]


def test_dots_spread_the_same_way_each_time_and_stay_in_their_slot():
    v = np.random.default_rng(1).normal(0, 1, 40)
    a, b = PS.sina(v, 3.0, 0.3), PS.sina(v, 3.0, 0.3)
    assert np.array_equal(a, b)
    assert np.all(np.abs(a - 3.0) <= 0.3 + 1e-12)
    assert np.ptp(a) > 0.1                               # spread out, not on one line


# -- Scatter -------------------------------------------------------------------------------------
def test_scatter_a_point_per_row_each_clicking_to_its_trial():
    S = PS.scatter_scene(snap(), x="I", ys=["V_max"], shown=SHOWN, look=LOOK, size=8)
    assert S["kind"] == "scatter" and S["aspect"] == 1.0 and "empty" not in S
    assert S["xlabel"] == "I (µA)" and S["ylabel"] == "V_max (V)"
    pts = all_marks(S)
    assert len(pts) == 33
    for x, y, (kind, k, trial) in pts:                  # a click's id names the trial its hit is
        assert kind == "row" and S["hits"][k][0] == trial
    assert S["points"][0]["name"] == "Vₘₐₓ" and len(S["points"][0]["x"]) == 33
    assert [e["key"] for e in S["legend"]] == ["V_max"]


def test_scatter_leaves_out_blank_rows_and_draws_left_out_and_typed_points():
    removed = [{"trial": 4, "col": "R", "y": 1.6, "x": -3.0, "xcol": "I"}]
    typed = [{"x": 2.0, "y": 1.3, "col": "R", "xcol": "I"}]
    S = PS.scatter_scene(snap(), x="I", ys=["R"], shown=SHOWN, look=LOOK, size=8, typed=typed, removed=removed)
    ids = [i for _, _, i in all_marks(S)]
    assert sum(1 for i in ids if i[0] == "row") == 30   # R is blank at I = 0: 3 rows
    assert ["hollow", 0, 5] in ids and ["typed", 0] in ids
    assert [e["key"] for e in S["legend"]] == ["R", "typed in"]
    assert len(S["points"][0]["x"]) == 31               # a fit goes through the typed point too


def test_scatter_says_why_it_is_empty():
    S = PS.scatter_scene(snap(I=I, R=np.full(33, np.nan)), x="I", ys=["R"], shown=SHOWN, look=LOOK, size=8)
    assert "R is blank in every row" in S["empty"]
    S = PS.scatter_scene({**snap(), "rows": [], "groups": [], "cols": {"I": [], "R": []}}, x="I", ys=["R"],
                         shown=SHOWN, look=LOOK, size=8)
    assert "no rows are ticked" in S["empty"]


# -- Groups --------------------------------------------------------------------------------------
@pytest.mark.parametrize("show", sorted(PS.SHOWS))
def test_groups_each_view_of_two_groups(show):
    g = ["C₁"] * 15 + ["C₂"] * 18
    S = PS.groups_scene(snap(g), cols=["R"], show=show, error="sem", each=True, shown=SHOWN, look=LOOK, size=7)
    assert S["kind"] == "groups" and S["xcat"] and "empty" not in S
    assert S["xticks_text"] == ["C₁", "C₂"] and S["title"] == "R by group"
    rows = [i for _, _, i in all_marks(S) if i and i[0] == "row"]
    assert len(rows) == 30                               # every row with an R, as a dot
    if show == "bars":
        assert len(S["rects"]) == 2 and all(min(r["y0"][0], r["y1"][0]) == 0 for r in S["rects"])   # from zero
    if show in ("box", "violin"):
        assert len(S["polys"]) >= 2 and not S["rects"]


def test_groups_bars_mean_and_its_error_bar():
    v = np.array([1.0, 2.0, 3.0, 6.0])
    S = PS.groups_scene(snap(R=v), cols=["R"], show="bars", error="sd", each=False, shown=SHOWN, look=LOOK, size=7)
    assert S["rects"][0]["y1"] == [3.0]                  # the mean
    err = [c for c in S["curves"] if c["color"] == "ink"][0]
    ys = [y for y in err["y"] if y is not None]
    assert min(ys) == pytest.approx(3 - np.std(v, ddof=1)) and max(ys) == pytest.approx(3 + np.std(v, ddof=1))
    assert not all_marks(S)                              # Show each row off: no dots
    assert S["title"] == "R"                             # no groups: not "by group"


def test_groups_box_without_each_row_shows_only_the_points_past_the_whiskers():
    v = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 40.0])
    S = PS.groups_scene(snap(R=v), cols=["R"], show="box", error="", each=False, shown=SHOWN, look=LOOK, size=7)
    pts = all_marks(S)
    assert [y for _, y, _ in pts] == [40.0]
    assert S["marks"][0]["filled"] == [False]            # an open circle


def test_groups_a_typed_value_counts_in_its_group():
    v = np.array([1.0, 2.0, 3.0])
    typed = [{"col": "R", "group": "", "y": 6.0}]
    S = PS.groups_scene(snap(R=v), cols=["R"], show="bars", error="", each=True, shown=SHOWN, look=LOOK, size=7,
                        typed=typed)
    assert S["rects"][0]["y1"] == [3.0]                  # (1 + 2 + 3 + 6) / 4
    assert ["typed", 0] in [i for _, _, i in all_marks(S)]


def test_groups_with_nothing_to_show_says_why():
    S = PS.groups_scene(snap(R=np.full(4, np.nan)), cols=["R"], show="violin", error="", each=True, shown=SHOWN,
                        look=LOOK, size=7)
    assert "R is blank in every row" in S["empty"]


# -- Histogram -----------------------------------------------------------------------------------
def test_histogram_counts_every_row_once():
    S = PS.histogram_scene(snap(), col="R", bins=("width", 0.005), stat="count", shown=SHOWN, look=LOOK)
    assert S["kind"] == "histogram" and S["ymin0"]
    r = S["rects"][0]
    assert sum(r["y1"]) == 30
    assert all(abs(round(x / 0.005) * 0.005 - x) < 1e-9 for x in r["x0"])    # bins start at whole widths
    assert S["title"] == "R in bins of 0.005 MΩ"


def test_histogram_fractions_of_each_group_and_too_many_bins():
    g = ["C₁"] * 15 + ["C₂"] * 18
    S = PS.histogram_scene(snap(g), col="R", bins=("width", 0.005), stat="fraction", shown=SHOWN, look=LOOK)
    assert len(S["rects"]) == 2 and all(sum(r["y1"]) == pytest.approx(1.0) for r in S["rects"])
    assert [e["key"] for e in S["legend"]] == ["C₁", "C₂"]
    S = PS.histogram_scene(snap(), col="R", bins=("width", 1e-9), stat="count", shown=SHOWN, look=LOOK)
    assert "bins" in S["empty"] and "wider" in S["empty"]


# -- the legend ----------------------------------------------------------------------------------
def test_the_legend_as_arranged_on_the_chart():
    S = {"legend": [{"key": k, "name": k} for k in ("a", "b", "c", "d")]}
    look = {"legend_order": ["c", "a"], "legend_hidden": ["b"], "texts": {"0:legend:d": "", "0:legend:a": "first"}}
    assert [(e["key"], e["name"]) for e in PS.legend_entries(S, look)] == [("c", "c"), ("a", "first")]
