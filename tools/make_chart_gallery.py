"""Write datapad_charts_mockup.html: every DataPad chart (Scatter, Groups as bars, box,
violin and dots, Histogram) drawn by the real renderer (web/static/padplot.js) from scenes the
real scene builders (newt/padscene.py) make, on numbers like the circuit quest's: 33 trials,
11 step sizes of current, R and C worked out from V_max and τ. One file, everything inlined.

    .venv/bin/python tools/make_chart_gallery.py
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np

from newt import chartstyle as CS
from newt import colors
from newt import padscene as PS

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "newt" / "web" / "static"


def quest_numbers(seed: int = 7) -> dict:
    """The circuit quest's family: B from −5 V to 5 V in 11 steps through 1 MΩ (so I from −5 µA
    to 5 µA), each 3 times; R ∥ C of 1 MΩ and 1 nF. V_max has 10 mV of noise, so R = V_max / I
    strays most where I is small, and is blank at I = 0."""
    rng = np.random.default_rng(seed)
    i = np.repeat(np.linspace(-5, 5, 11), 3)                       # µA
    r_true, c_true = 1.0, 1.0                                        # MΩ, nF
    v = i * r_true + rng.normal(0, 0.01, len(i))                     # V
    tau = r_true * c_true * (1 + rng.normal(0, 0.03, len(i)))       # ms
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(np.abs(i) > 1e-9, v / i, np.nan)
    c = tau / r
    return {"I": i, "V_max": v, "tau": tau, "R": r, "C": c}


def snap_of(cols: dict, groups: list[str], palette: dict) -> dict:
    n = len(next(iter(cols.values())))
    return {"rows": list(range(1, n + 1)), "groups": groups, "colors": palette, "alpha": 1.0,
            "cols": {k: [float(x) for x in v] for k, v in cols.items()},
            "units": {"I": "µA", "V_max": "V", "tau": "ms", "R": "MΩ", "C": "nF"}}


def main() -> None:
    q = quest_numbers()
    one = snap_of(q, [""] * len(q["I"]), {})
    # a second capacitor (2.2 nF) on the same circuit, for comparing groups
    q2 = quest_numbers(11)
    q2["C"] = q2["C"] * 2.2 * (1 + np.random.default_rng(3).normal(0, 0.02, len(q2["C"])))
    both = {k: np.concatenate([q[k], q2[k]]) for k in q}
    g = [colors.group_color(0), colors.group_color(1)]
    two = snap_of(both, ["C₁"] * len(q["I"]) + ["C₂"] * len(q2["I"]), {"C₁": g[0], "C₂": g[1]})
    shown = {k: k for k in q}
    look = CS.new_look()
    cards = []

    def card(section: str, caption: str, scene: dict, theme: str = "light", w: int = 380, h: int = 320,
             lk: dict | None = None) -> None:
        L = dict(look, **(lk or {}))
        cards.append({"section": section, "caption": caption, "scene": scene, "look": L, "w": w, "h": h,
                      "px": CS.screen_px(L, w, 72), "state": {"theme": theme, "picked": False,
                                                              "legend": PS.legend_entries(scene, L)}})

    sec = "Scatter: one point per row"
    s1 = PS.scatter_scene(one, x="I", ys=["V_max"], shown=shown, look=look, size=8)
    card(sec, "V_max against I · the quest's Plot V_max against I", s1, w=380, h=360, lk={"zero": True})
    typed = [{"x": 2.0, "y": 1.3, "col": "R", "xcol": "I"}]
    removed = [{"trial": 16, "col": "R", "y": 1.6, "x": 1.0, "xcol": "I"}]
    s2 = PS.scatter_scene(one, x="I", ys=["R"], shown=shown, look=look, size=8, typed=typed, removed=removed)
    card(sec, "R against I · a row left out (hollow) and a point typed in (◆)", s2, w=380, h=360)
    s3 = PS.scatter_scene(one, x="I", ys=["R", "C"], shown=shown, look=look, size=8)
    card(sec, "R and C against I · two columns, two colors, a legend", s3, w=380, h=360)
    by = []
    for k, cur in enumerate(np.unique(q["I"])):
        m = q["I"] == cur
        st = {c: (float(np.nanmean(q[c][m])), float(np.nanstd(q[c][m], ddof=1)), int(m.sum())) for c in q}
        by.append((f"{cur:g}", list(np.flatnonzero(m)), st))
    s4 = PS.scatter_groups_scene(by, spec={"by": "I", "center": "mean", "spread": "sd"}, x="I", ys=["V_max"],
                                 err="V_max", shown=shown, units=one["units"], look=look, size=8)
    card(sec, "V_max against I, each I's mean ± SD (Combine by I)", s4, w=380, h=360)

    sec = "One estimate, 30 trials: how R spreads, and how sure its mean is"
    for show, err, cap in (("bars", "sem", "Bars · mean ± SEM · each row"), ("box", "", "Box · quartiles, whiskers"),
                           ("violin", "", "Violin · smoothed spread"), ("dots", "ci95", "Dots · mean ± 95% CI")):
        s = PS.groups_scene(one, cols=["R"], show=show, error=err, each=True, shown=shown, look=look, size=7)
        card(sec, cap, s, w=300, h=320)
    hs = PS.histogram_scene(one, col="R", width=0.005, frac=False, shown=shown, look=look)
    card(sec, "Histogram · R in bins of 0.005 MΩ", hs, w=380, h=320)

    sec = "Comparing groups: C with two capacitors"
    for show, err, cap in (("bars", "ci95", "Bars · mean ± 95% CI · each row"), ("box", "", "Box"),
                           ("violin", "", "Violin"), ("dots", "sd", "Dots · mean ± SD")):
        s = PS.groups_scene(two, cols=["C"], show=show, error=err, each=True, shown=shown, look=look, size=7)
        card(sec, cap, s, w=300, h=320)
    hs2 = PS.histogram_scene(two, col="C", width=0.1, frac=True, shown=shown, look=look)
    card(sec, "Histogram · two groups · fraction of each group's rows", hs2, w=380, h=320)

    sec = "On a dark board"
    card(sec, "V_max against I", s1, "dark", w=380, h=360, lk={"zero": True})
    card(sec, "R and C against I", s3, "dark", w=380, h=360)
    card(sec, "C by group · violin", PS.groups_scene(two, cols=["C"], show="violin", error="", each=True, shown=shown,
                                                    look=look, size=7), "dark", w=300, h=320)
    card(sec, "C by group · histogram", hs2, "dark", w=380, h=320)

    sec = "Empty, until the student chooses"
    card(sec, "A new Groups chart", PS.prompt("Click this chart, then tick the columns to compare and choose "
                                              "Show as in its settings beside it", "groups"), w=300, h=240)

    def font(name: str) -> str:
        return base64.b64encode((STATIC / "fonts" / name).read_bytes()).decode()
    css = (STATIC / "padplot.css").read_text()
    for name in ("IBMPlexSans-400-latin.woff2", "IBMPlexSans-500-latin.woff2"):
        css = css.replace(f"url(fonts/{name})", f"url(data:font/woff2;base64,{font(name)})")
    page = PAGE.format(uplot_css=(STATIC / "vendor" / "uPlot.min.css").read_text(), css=css,
                       uplot=(STATIC / "vendor" / "uPlot.iife.min.js").read_text(),
                       js=(STATIC / "padplot.js").read_text(), cards=json.dumps(cards, allow_nan=False))
    out = ROOT / "datapad_charts_mockup.html"
    out.write_text(page)
    print(out)


PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>DataPad charts: mock-up</title>
<style>{uplot_css}</style>
<style>{css}</style>
<style>
body{{margin:0;background:#f3f4f1;color:#1c2220;font:15px/1.5 "IBM Plex Sans",system-ui,sans-serif;padding:28px 32px 48px}}
h1{{font-size:22px;font-weight:500;margin:0 0 4px}}
.lede{{color:#5b6662;margin:0 0 22px;max-width:60em}}
h2{{font-size:15px;font-weight:500;margin:26px 0 10px;color:#1c2220}}
.row{{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start}}
.card{{background:#fff;border:1px solid #d6dcd8;border-radius:12px;padding:6px;box-shadow:0 1px 2px rgba(0,0,0,.04)}}
.card.dark{{background:#000;border-color:#2b3431}}
.cap{{font-size:12.5px;color:#5b6662;padding:6px 6px 2px;max-width:100%}}
.card.dark .cap{{color:#97a39e}}
</style>
<script>{uplot}</script>
<script>{js}</script>
</head><body>
<h1>DataPad charts: Scatter, Groups and Histogram</h1>
<p class="lede">Drawn by the new renderer from the circuit quest's kind of numbers: 33 trials, I from −5 µA to 5 µA in 11
steps, R = V<sub>max</sub> / I and C = τ / R. Hover a point for its card; click a chart to pick it, then the wheel zooms, Ctrl/Cmd + drag zooms to a box,
double-click shows all; drag a legend onto the plot. Captions are for this page only.</p>
<div id="all"></div>
<script>
const CARDS = {cards};
const all = document.getElementById('all');
let row = null, section = null;
const plots = [];
for (const c of CARDS) {{
  if (c.section !== section) {{
    section = c.section;
    const h = document.createElement('h2'); h.textContent = section; all.appendChild(h);
    row = document.createElement('div'); row.className = 'row'; all.appendChild(row);
  }}
  const card = document.createElement('div'); card.className = 'card' + (c.state.theme === 'dark' ? ' dark' : '');
  const box = document.createElement('div'); box.style.width = c.w + 'px'; box.style.height = c.h + 'px';
  const cap = document.createElement('div'); cap.className = 'cap'; cap.style.width = c.w + 'px';
  cap.innerHTML = c.caption.replace(/V_max/g, 'V<sub>max</sub>');
  card.appendChild(box); card.appendChild(cap); row.appendChild(card);
  const p = new PadPlot(box, {{
    legend: (j) => {{ const d = JSON.parse(j); if (d.op === 'move') console.log('legend moved', d); }},
  }});
  p.draw(c.scene, c.look, c.px, c.state);
  plots.push(p);
  card.addEventListener('mousedown', () => {{ for (const q of plots) q.setState({{picked: q === p}}); }});
}}
</script>
</body></html>
"""

if __name__ == "__main__":
    main()
