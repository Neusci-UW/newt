"""The guides' thumbnails: one small drawing per guide, 160 × 90, in the guides' colors.

One set of drawings for both fronts. The Qt Guide tab renders svg() here; the HTML index fills its cards from
web/static/guides/thumbs.js, which this module writes:  python -m newt.guidethumbs
The colors are read from web/static/newt.css as guides/guide.css sets them for the guides, so a thumbnail matches
the page it leads to. A thumbnail of a plot is drawn on a plot area, as the app's charts are."""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path

STATIC = Path(__file__).with_name("web") / "static"
JS = STATIC / "guides" / "thumbs.js"
W, H = 160, 90

# The marks' looks, as CSS: a color is a token in braces (newt.css's --ink, --accent, ...).
RULES = (
    ("k", "stroke:{ink};stroke-width:1.5;fill:none;stroke-linecap:round;stroke-linejoin:round"),
    ("k.mean", "stroke-width:2.4"),
    ("a", "stroke:{accent};stroke-width:2.2;fill:none;stroke-linecap:round;stroke-linejoin:round"),
    ("a.thin", "stroke-width:1.5"),
    ("a.thick", "stroke-width:2.6"),
    ("m", "stroke:{muted};stroke-width:1.1;fill:none;stroke-linejoin:round"),
    ("m.faint", "opacity:.55"),
    ("o", "stroke:{dim};stroke-width:2.2;fill:none;stroke-linecap:round;stroke-linejoin:round"),
    ("o.thin", "stroke-width:1.3"),
    ("rail", "stroke:{bad};stroke-width:1.2;fill:none"),
    ("dash", "stroke-dasharray:3 3"),
    ("board", "fill:{surface};stroke:{line};stroke-width:1.2"),
    ("hole", "fill:{muted};fill-opacity:.4"),
    ("res", "fill:{dim};fill-opacity:.35;stroke:{dim};stroke-width:1.2"),
    ("band", "stroke:{ink};stroke-width:1.3"),
    ("dot-a", "fill:{accent}"),
    ("dot-m", "fill:{muted}"),
    ("dot-o", "fill:{dim}"),
    ("fill-a", "fill:{accent};fill-opacity:.14"),
    ("bar-o", "fill:{dim};fill-opacity:.75"),
    ("rec", "fill:{bad}"),
    ("well", "fill:{well};stroke:{field};stroke-width:1"),
    ("grid", "stroke:{ink};stroke-opacity:.08;fill:none"),
    ("trial", "fill:{accent};fill-opacity:.35"),
    ("knob", "fill:{surface};stroke:{ink};stroke-width:1.5"),
    ("cell", "stroke:{ink};stroke-width:2;stroke-linecap:round;opacity:.55"),
    ("cell.h", "stroke:{muted};opacity:.9"),
    ("cell.a", "stroke:{accent};opacity:1"),
)
TEXT = "font-family:{font};font-size:9px;font-weight:600;fill:{muted}"
TOKENS = ("bg", "surface", "ink", "muted", "line", "accent", "bad", "dim", "well", "field")


# -- drawing --------------------------------------------------------------------------------------------------

def _P(pts) -> str:
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def _range(a: float, b: float, n: int) -> list[float]:
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def _band(xs, mid, half) -> str:
    """A shaded band, mid ± half, under a line of means."""
    w = half if callable(half) else (lambda x: half)
    top = _P([(x, mid(x) - w(x)) for x in xs])
    bottom = _P([(x, mid(x) + w(x)) for x in reversed(xs)])
    return f'<path d="{top} L{bottom[1:]} Z" class="fill-a"/>'


class _Rnd:
    """The same scatter every time."""

    def __init__(self, seed: int):
        self.s = seed

    def __call__(self) -> float:
        self.s = self.s * 16807 % 2147483647
        return self.s / 2147483647


def _breadboard() -> str:
    s = '<rect x="12" y="14" width="136" height="62" rx="5" class="board"/>'
    for y in (25, 31, 37, 53, 59, 65):
        s += "".join(f'<circle cx="{20 + c * 8}" cy="{y}" r="1.4" class="hole"/>' for c in range(16))
    return s + ('<path d="M36 31 H48 M68 31 H76" class="k"/><rect x="48" y="27" width="20" height="8" rx="3" class="res"/>'
                '<path d="M53 27v8M58 27v8M63 27v8" class="band"/>'
                '<path d="M84 31 C84 47 108 41 108 59" class="o"/>'
                '<path d="M124 59 L138 84" class="a"/><circle cx="124" cy="59" r="2.8" class="dot-a"/>')


def _electricity() -> str:
    """Two resistors in series, and two in parallel."""
    def zig(x0: float, x1: float, y: float) -> str:
        pts = [(x0, y)] + [(x0 + 3 + i * (x1 - x0 - 6) / 5, y + (-6 if i % 2 else 6)) for i in range(6)] + [(x1, y)]
        return f'<path d="{_P(pts)}" class="k"/>'
    s = '<path d="M8 45 H16 M44 45 H52 M80 45 H86" class="k"/>' + zig(16, 44, 45) + zig(52, 80, 45)
    s += '<path d="M90 45 H100 M100 26 V64 M148 26 V64 M148 45 H156 M100 26 H108 M140 26 H148 M100 64 H108 M140 64 H148" class="k"/>'
    return s + zig(108, 140, 26) + zig(108, 140, 64)


def _circuits() -> str:
    s = '<path d="M18 18 H66 M18 72 H66" class="k"/>'
    z = [(30, 18), (30, 32)] + [(24 if i % 2 else 36, 34 + i * 4.3) for i in range(6)] + [(30, 58), (30, 72)]
    s += f'<path d="{_P(z)}" class="k"/>'                                   # R
    s += '<path d="M56 18 V42 M47 42 H65 M47 48 H65 M56 48 V72" class="k"/>'  # C
    s += '<path d="M84 16 V72 H150" class="m"/>'
    tau = 18
    f = lambda x: 72 - 48 * (1 - math.exp(-(x - 84) / tau))               # charging, and τ marked
    s += f'<path d="{_P([(x, f(x)) for x in _range(84, 150, 40)])}" class="a"/>'
    return s + f'<path d="M{84 + tau} 72 V{f(84 + tau):.1f} H84" class="m dash"/>'


def _amplifiers() -> str:
    def knob(cx: float, cy: float, deg: float) -> str:
        t = ""
        for i in range(7):
            a = math.radians(-135 + i * 45)
            sn, cs = math.sin(a), math.cos(a)
            t += f'<path d="M{cx + 14 * sn:.1f} {cy - 14 * cs:.1f} L{cx + 17 * sn:.1f} {cy - 17 * cs:.1f}" class="m"/>'
        a = math.radians(deg)
        return (t + f'<circle cx="{cx}" cy="{cy}" r="10" class="knob"/>'
                f'<path d="M{cx} {cy} L{cx + 8 * math.sin(a):.1f} {cy - 8 * math.cos(a):.1f}" class="a"/>')

    s = '<rect x="14" y="16" width="132" height="58" rx="5" class="board"/>' + knob(40, 46, -45) + knob(76, 46, 60)
    s += '<rect x="100" y="28" width="34" height="18" rx="2" class="board"/>'
    s += f'<path d="{_P([(x, 37 - 5 * math.sin(2 * math.pi * (x - 103) / 14)) for x in _range(103, 131, 24)])}" class="a thin"/>'
    for x in (108, 126):
        s += f'<circle cx="{x}" cy="62" r="4.5" class="k"/><circle cx="{x}" cy="62" r="1.3" class="dot-m"/>'
    return s


def _recording() -> str:
    rnd, pts = _Rnd(7), []
    for x in range(12, 151):
        y = 52 + (rnd() - .5) * 1.8
        for c in (50, 92, 128):                                             # up, down past the baseline, back
            d = x - c
            if 0 <= d < 3:
                y = 52 - 30 * d / 3
            elif 3 <= d < 6:
                y = 22 + 38 * (d - 3) / 3
            elif 6 <= d < 14:
                y = 60 - 8 * (d - 6) / 8
        pts.append((x, y))
    return ('<circle cx="20" cy="18" r="4" class="rec"/>' + f'<path d="{_P(pts)}" class="a thin"/>'
            '<rect x="40" y="72" width="40" height="5" rx="2.5" class="trial"/>'
            '<rect x="88" y="72" width="54" height="5" rx="2.5" class="trial"/>')


def _sampling() -> str:
    """Sampled a little slower than the wave: a slow wave that isn't there."""
    f = lambda x: 45 - 24 * math.sin(2 * math.pi * (x - 10) / 22)
    xs = [10 + 24.5 * i for i in range(6)]
    return (f'<path d="{_P([(x, f(x)) for x in _range(10, 150, 160)])}" class="m"/>'
            f'<path d="{_P([(x, f(x)) for x in xs])}" class="o"/>'
            + "".join(f'<circle cx="{x:g}" cy="{f(x):.1f}" r="3" class="dot-a"/>' for x in xs))


def _signal_size() -> str:
    """A tiny signal, then too much gain: cut off at the DAQ's range."""
    big = lambda x: max(17, min(73, 45 - 42 * math.sin(2 * math.pi * (x - 90) / 30)))
    return ('<path d="M8 17 H152 M8 73 H152" class="rail dash"/>'
            f'<path d="{_P([(x, 45 - 3.5 * math.sin(2 * math.pi * (x - 12) / 18)) for x in _range(12, 66, 60)])}" class="a thin"/>'
            '<path d="M72 45 H82 M78 41 L82 45 L78 49" class="k"/>'
            f'<path d="{_P([(x, big(x)) for x in _range(90, 150, 120)])}" class="a"/>')


def _filtering() -> str:
    rnd = _Rnd(11)
    base = lambda x: 46 - 18 * math.sin(2 * math.pi * (x - 10) / 64)
    return (f'<path d="{_P([(x, base(x) + (rnd() - .5) * 16) for x in _range(10, 150, 140)])}" class="m"/>'
            f'<path d="{_P([(x, base(x)) for x in _range(10, 150, 80)])}" class="a thick"/>')


def _spikes() -> str:
    """A trace crossing a threshold; beside it the cut-out shapes, two units."""
    rnd = _Rnd(13)
    shape = lambda t, a: -a * math.exp(-((t / .14) ** 2)) + a * .3 * math.exp(-(((t - .32) / .2) ** 2))
    sp = ((24, 32, "a"), (44, 18, "o"), (64, 30, "a"), (82, 19, "o"))
    trace = []
    for x in _range(10, 94, 170):
        y = 52 + (rnd() - .5) * 3
        for c, a, _ in sp:
            if abs(x - c) < 7:
                y += shape((x - c) / 7, a)
        trace.append((x, y))
    s = '<path d="M10 40 H94" class="o thin dash"/>' + f'<path d="{_P(trace)}" class="a thin"/>'
    s += "".join(f'<circle cx="{c}" cy="{52 - a - 7}" r="2.4" class="dot-{u}"/>' for c, a, u in sp)
    s += '<rect x="104" y="14" width="46" height="62" rx="4" class="board"/>'
    for a, u in ((30, "a"), (33, "a"), (27, "a"), (17, "o"), (19, "o"), (15, "o")):
        s += f'<path d="{_P([(127 + t * 19, 54 + shape(t, a)) for t in _range(-1, 1, 40)])}" class="{u} thin"/>'
    return s


def _responses() -> str:
    """Faint trials, their average with a band, time 0 dashed."""
    rnd = _Rnd(17)
    r = lambda x: 0 if x < 40 else 60 * (math.exp(-(x - 40) / 22) - math.exp(-(x - 40) / 5))
    xs = _range(12, 150, 70)
    s = '<path d="M40 12 V80" class="m dash"/>'
    for k in range(4):
        g = .7 + .15 * k
        s += f'<path d="{_P([(x, 58 - g * r(x) + (rnd() - .5) * 10) for x in xs])}" class="m faint"/>'
    s += _band(xs, lambda x: 58 - r(x), 4)
    return s + f'<path d="{_P([(x, 58 - r(x)) for x in xs])}" class="a"/>'


def _recipes() -> str:
    """A table, its measured column picked out."""
    s = ('<rect x="16" y="14" width="128" height="62" rx="4" class="board"/>'
         '<rect x="102" y="15" width="41" height="60" class="fill-a"/>'
         '<path d="M16 26 H144 M16 38.5 H144 M16 51 H144 M16 63.5 H144 M58 14 V76 M102 14 V76" class="m"/>')
    for r, row in enumerate(((14, 18, 16), (22, 14, 20), (17, 24, 12), (25, 12, 22), (12, 20, 26))):
        y = 20 if r == 0 else 32.2 + (r - 1) * 12.5
        for c, w in enumerate(row):
            cls = "cell h" if r == 0 else "cell a" if c == 2 else "cell"
            s += f'<path d="M{(22, 64, 108)[c]} {y:g} h{w}" class="{cls}"/>'
    return s


def _windows() -> str:
    """A step settling: the baseline before it and its flat part shaded, each one's mean drawn over it."""
    rnd = _Rnd(19)

    def v(x: float) -> float:
        if x < 50:
            return 26
        if x < 134:
            return 26 + 36 * (1 - math.exp(-(x - 50) / 11))
        return 26 + 36 * math.exp(-(x - 134) / 6)

    pts = [(x, v(x) + (rnd() - .5) * 3.2) for x in _range(10, 150, 141)]
    return ('<rect x="24" y="12" width="24" height="66" class="fill-a"/>'
            '<rect x="102" y="12" width="30" height="66" class="fill-a"/>'
            f'<path d="{_P(pts)}" class="m"/>'
            '<path d="M24 26 H48 M102 62 H132" class="a thick"/>')


def _plots() -> str:
    """A figure: A, points and a fitted curve; B, means with a band."""
    rnd = _Rnd(5)
    s = '<text x="12" y="14">A</text><text x="88" y="14">B</text><path d="M18 18 V74 H76 M94 18 V74 H152" class="m"/>'
    f = lambda x: 72 - 46 * (1 - math.exp(-(x - 18) / 16))
    s += f'<path d="{_P([(x, f(x)) for x in _range(18, 74, 40)])}" class="a"/>'
    s += "".join(f'<circle cx="{x}" cy="{f(x) + (rnd() - .5) * 9:.1f}" r="2.4" class="dot-m"/>' for x in range(24, 73, 8))
    xs = _range(98, 148, 6)
    m = lambda x: 64 - .62 * (x - 98) + 6 * math.sin((x - 98) / 9)
    s += _band(xs, m, lambda x: 6 + (x - 98) * .09)
    return s + f'<path d="{_P([(x, m(x)) for x in xs])}" class="o"/>'


def _stats_groups() -> str:
    rnd = _Rnd(3)

    def group(cx: float, cy: float, cls: str) -> str:
        dots = "".join(f'<circle cx="{cx + (rnd() - .5) * 22:.1f}" cy="{cy + (rnd() - .5) * 28:.1f}" r="2.6" class="{cls}"/>'
                       for _ in range(9))
        return dots + f'<path d="M{cx - 16} {cy} H{cx + 16}" class="k mean"/>'

    return ('<path d="M22 78 H138" class="m"/>' + group(52, 57, "dot-m") + group(108, 38, "dot-o")
            + '<path d="M52 18 V13 H108 V18" class="k"/>')


def _stats_relationships() -> str:
    rnd = _Rnd(9)
    s = '<path d="M18 14 V76 H150" class="m"/>'
    for i in range(14):
        x = 26 + i * 8.6
        s += f'<circle cx="{x:.1f}" cy="{68 - .38 * (x - 26) + (rnd() - .5) * 18:.1f}" r="2.6" class="dot-m"/>'
    return s + '<path d="M22 70 L146 22" class="a"/>'


def _stats_tests() -> str:
    """A bell curve, or ranks."""
    bell = [(x, 70 - 44 * math.exp(-((x - 44) ** 2) / (2 * 11 ** 2))) for x in _range(12, 76, 60)]
    s = f'<path d="{_P(bell)} L76 70 L12 70 Z" class="fill-a"/><path d="{_P(bell)}" class="a"/>'
    s += '<path d="M8 70 H80 M88 70 H152" class="m"/><path d="M84 22 V66" class="m dash"/>'
    for i in range(6):
        h = 8 + i * 8.5
        s += f'<rect x="{92 + i * 10}" y="{70 - h:g}" width="7" height="{h:g}" rx="1.5" class="bar-o"/>'
    return s


def _sample_size() -> str:
    """Estimates from bigger and bigger samples closing in on the population's value: the √n funnel."""
    rnd = _Rnd(5)
    mid, half = 45, (lambda x: min(36.0, 30 / math.sqrt((x - 8) / 12)))
    s = _band(_range(16, 152, 40), lambda x: mid, half) + f'<path d="M10 {mid} H152" class="k"/>'
    for x in (20, 40, 64, 94, 126, 148):
        for _ in range(5):
            y = mid + (rnd() + rnd() + rnd() - 1.5) * half(x) * 1.1
            s += f'<circle cx="{x + (rnd() - .5) * 6:.1f}" cy="{max(8, min(82, y)):.1f}" r="2.4" class="dot-a"/>'
    return s


def _experiment() -> str:
    """The loop: preparation, amplifier and digitizer along the top; actuator back along the bottom."""
    s = '<rect x="10" y="33" width="30" height="24" rx="9" class="fill-a"/><rect x="10" y="33" width="30" height="24" rx="9" class="m"/>'
    for x in (58, 106):
        s += f'<rect x="{x}" y="12" width="36" height="20" rx="3" class="board"/>'
    s += '<rect x="122" y="58" width="30" height="20" rx="3" class="board"/><rect x="66" y="58" width="36" height="20" rx="3" class="board"/>'
    s += '<path d="M40 40 L56 24 M94 22 H104 M142 32 L137 56" class="a"/>'
    s += '<path d="M120 68 H104 M64 68 L42 52" class="o"/>'
    s += f'<path d="{_P([(61 + i * 1.5, 22 - 5 * math.sin(i / 2.2)) for i in range(21)])}" class="a thin"/>'
    return s + '<circle cx="84" cy="68" r="4" class="dot-o"/>'


DRAW = {                                    # by guide file, without .html
    "electricity": _electricity, "breadboard": _breadboard, "circuits": _circuits, "amplifiers": _amplifiers,
    "experiment": _experiment, "recording": _recording, "sampling": _sampling, "signal-size": _signal_size,
    "filtering": _filtering, "spikes": _spikes, "responses": _responses,
    "recipes": _recipes, "windows": _windows, "plots": _plots,
    "sample-size": _sample_size,
    "stats-groups": _stats_groups, "stats-relationships": _stats_relationships, "stats-tests": _stats_tests,
}


def _instructor() -> str:
    """What students see: a list, each row with a switch, one switched off."""
    s = '<rect x="16" y="12" width="128" height="66" rx="4" class="board"/>'
    for r, (w, on) in enumerate(((52, True), (38, False), (60, True))):
        y = 25 + r * 20
        s += f'<path d="M28 {y} h{w}" class="{"cell" if on else "cell h"}"/>'
        s += f'<rect x="108" y="{y - 5}" width="22" height="10" rx="5" class="{"fill-a" if on else "board"}"/>'
        s += f'<circle cx="{125 if on else 113}" cy="{y}" r="3.4" class="{"dot-a" if on else "dot-m"}"/>'
    return s


OWN = {"instructor-guide": _instructor}     # Newt's own pages, not the guides' site: left out of thumbs.js


PLOTS = {"recording", "sampling", "signal-size", "filtering", "spikes", "responses", "plots",
         "sample-size", "stats-groups", "stats-relationships", "stats-tests"}          # the guides whose thumbnail is a plot


def _area() -> str:
    """The plot area the app's charts draw on: a well with a frame and a light grid."""
    grid = "".join(f"M{W * k / 4:g} .5 V{H - .5:g}" for k in (1, 2, 3)) + "".join(f"M.5 {H * k / 3:g} H{W - .5:g}" for k in (1, 2))
    return f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" class="well"/><path d="{grid}" class="grid"/>'


@lru_cache(maxsize=None)
def body(name: str) -> str:
    """The drawing's marks, without the <svg> around them; "" for a guide with none."""
    key = name.removesuffix(".html")
    draw = DRAW.get(key) or OWN.get(key)
    return ((_area() if key in PLOTS else "") + draw()) if draw else ""


# -- colors and output ----------------------------------------------------------------------------------------

@lru_cache(maxsize=None)
def palette(dark: bool = False) -> dict:
    """The guides' colors and body font, light or dark: newt.css's, as guide.css sets them for the guides."""
    sheets = [(STATIC / f).read_text(encoding="utf-8") for f in ("newt.css", "guides/guide.css")]

    def block(css: str, selector: str) -> dict:
        i = css.index("{", css.index(selector))
        return {k: v.strip() for k, v in re.findall(r"--([\w-]+):\s*([^;]+);", css[i:css.index("}", i)])}

    p = {}
    for css in sheets:
        p.update(block(css, ":root{"))
    if dark:
        for css in sheets:
            p.update(block(css, ':root[data-theme="dark"]{'))
    out = {k: p[k] for k in TOKENS}
    out["font"] = p["font-body"]
    return out


def _style(values: dict, scope: str = "") -> str:
    rules = "".join(f"{scope}.{sel}{{{props.format(**values)}}}" for sel, props in RULES)
    return rules + f"{scope}text{{{TEXT.format(**values)}}}"


def svg(name: str, dark: bool = False) -> bytes:
    """A guide's thumbnail as a whole SVG, its colors filled in: for Qt."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}"><style>{_style(palette(dark))}</style>'
            f'{body(name)}</svg>').encode()


def write_js() -> Path:
    """thumbs.js for the HTML index: the drawings, and their looks in the page's own colors."""
    css = _style({**{k: f"var(--{k})" for k in TOKENS}, "font": "var(--font-body)"}, ".gthumb ")
    thumbs = ",\n".join(f"    {json.dumps(n)}: {json.dumps(body(n))}" for n in DRAW)
    JS.write_text(f"""/* The index's thumbnails, one per guide (guide.css, .gthumb). Made by src/newt/guidethumbs.py, which the
   Qt Guide tab draws from too: edit the drawings there, then run  python -m newt.guidethumbs  */
'use strict';
(function () {{
  const CSS = {json.dumps(css)};
  const THUMBS = {{
{thumbs},
  }};
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.append(style);
  for (const t of document.querySelectorAll('.gthumb[data-draw]')) {{
    const marks = THUMBS[t.dataset.draw];
    if (marks) t.innerHTML = `<svg viewBox="0 0 {W} {H}" aria-hidden="true">${{marks}}</svg>`;
  }}
}})();
""", encoding="utf-8")
    return JS


if __name__ == "__main__":
    print(write_js())
