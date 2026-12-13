// A DataPad chart, drawn from its scene (newt/padscene.py says what one holds). uPlot gives the
// scales, axes, ticks and grid; every mark is drawn here, in uPlot's draw hook, so the look is
// ours: thin lines, soft fills, dots ringed in the plot's own color. Text (the title, the axis
// labels, the legend) is HTML, so a subscript is a real one.
//
// In Newt (padweb.py) the page talks to Python through Qt's web channel: clicks, zooms, typed
// text and the legend's changes go there, and Python draws it again. Without one (the gallery)
// it just draws.
'use strict';

(function () {
const MARKS = ['o', 's', 't1', 'd'];                   // a legend swatch's clicks go round these
const DARK_STEP = {                                    // padscene.SERIES, stepped for a dark plot
  '#257de0': '#338ced', '#f47230': '#e76624', '#00b894': '#00a888', '#f2a600': '#d28e05',
  '#ee7fac': '#e24d8b', '#008a17': '#0aac23', '#6a4ce2': '#9887ef', '#ec4647': '#eb6263',
};
const SUP = {'0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '-': '⁻'};
const PAD = 0.08;                                      // room past the data, as a share of its span
const SNAP = 10;                                       // px: a legend this near an edge snaps to it

const minus = (s) => String(s).replace(/-/g, '−');
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
// plain text → HTML, a word with an underscore getting a true subscript (V_max → V<sub>max</sub>),
// as chartstyle.html_sub does it
const sub = (t) => esc(t || '').replace(/(^|[^\p{L}\p{N}_])(\p{L}+)_([\p{L}\p{N}]+)/gu, '$1$2<sub>$3</sub>');
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const finite = (v) => v != null && Number.isFinite(v);
const SLOT_PX = 220;                                 // the widest a group's slot is drawn on a Groups chart

// ------------------------------------------------------------------------------- colors
function hexRGB(hex) {
  const h = (hex || '').replace('#', '');
  const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h.slice(0, 6), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const toHex = (r, g, b) => '#' + [r, g, b].map((v) => clamp(Math.round(v), 0, 255).toString(16).padStart(2, '0')).join('');
function luminance([r, g, b]) {
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
// A group's color made to read on the plot (colors.display_color): on white, a too-light one is
// darkened to about 3:1; on black, a too-dark one lightened. The Scatter palette has its own steps.
function shown(color, dark) {
  if (!color || color[0] !== '#') return color;
  const key = color.toLowerCase();
  if (DARK_STEP[key]) return dark ? DARK_STEP[key] : key;
  let c = hexRGB(color);
  if (!dark) {
    for (let k = 0; k < 30 && luminance(c) > 0.30; k++) c = c.map((v) => v / 1.15);
  } else {
    for (let k = 0; k < 30 && luminance(c) < 0.02; k++) c = c.map((v) => (v ? v * 1.5 : 96));
  }
  return toHex(...c);
}
const LIGHT = 0.35;                 // a Light fill: this much of the drawn opacity (figspec.LIGHT)
function rgba(color, a) {
  if (!color) return 'rgba(0,0,0,0)';
  if (color.startsWith('rgb')) return color;
  const [r, g, b] = hexRGB(color);
  return `rgba(${r},${g},${b},${a})`;
}

// ------------------------------------------------------------------------------- numbers
function exp10(v) {                                    // 0.0002 → 2×10⁻⁴
  const [m, e] = v.toExponential(2).split('e');
  const mant = String(parseFloat(m));
  const pow = String(parseInt(e, 10)).split('').map((c) => SUP[c] || c).join('');
  return minus(mant === '1' ? `10${pow}` : `${mant}×10${pow}`);
}
// tick steps of 1, 2 or 5 × a power of ten: never 2.5, whose labels need a digit more
const INCRS = [];
for (let e = -15; e <= 15; e++) for (const m of [1, 2, 5]) INCRS.push(+(m * 10 ** e).toPrecision(1));
// a second Y axis (scene.y2: a right-axis value v is drawn at a·v + b): its ticks, round numbers in
// its own unit, about `space` px apart, at their places on the left axis's scale
function twinSplits(y2, lo, hi, px, space) {
  const r0 = (lo - y2.b) / y2.a, r1 = (hi - y2.b) / y2.a;
  const want = Math.max(1, px / space), raw = Math.abs(r1 - r0) / want;
  const inc = INCRS.find((v) => v >= raw) || raw;
  const out = [];
  for (let v = Math.ceil(Math.min(r0, r1) / inc) * inc; v <= Math.max(r0, r1) + inc * 1e-9; v += inc) {
    out.push(y2.a * +v.toPrecision(12) + y2.b);
  }
  return {splits: out, inc};
}

function tickText(splits, incr) {
  const vals = splits.filter(finite);
  if (!vals.length) return splits.map(() => '');
  const inc = Math.abs(incr || (vals.length > 1 ? vals[1] - vals[0] : 1)) || 1;
  const big = Math.max(...vals.map(Math.abs));
  if (big >= 1e5 || (big > 0 && big < 1e-3)) return splits.map((v) => (finite(v) ? (v === 0 ? '0' : exp10(v)) : ''));
  let dec = 0;                                       // as many decimals as the step needs (0.25: 2)
  while (dec < 10 && Math.abs(inc * 10 ** dec - Math.round(inc * 10 ** dec)) > 1e-6 * Math.max(1, inc * 10 ** dec)) dec++;
  return splits.map((v) => (finite(v) ? minus((Math.abs(v) < inc * 1e-6 ? 0 : v).toFixed(dec)) : ''));
}
// Number of ticks (chartstyle.nice_step): the round step (1, 2, 2.5 or 5 × 10^k) whose numbers
// from lo to hi come closest to n of them (a tie: the fewer), and those numbers
function niceTicks(lo, hi, n) {
  if (lo > hi) [lo, hi] = [hi, lo];
  const span = hi - lo;
  if (n < 2 || !(span > 0) || !finite(span)) return null;
  const p = 10 ** Math.floor(Math.log10(span / n));
  let best = null;
  for (const m of [0.5, 1, 2, 2.5, 5, 10, 20, 25, 50]) {
    const step = m * p, a = Math.ceil(lo / step - 1e-9), b = Math.floor(hi / step + 1e-9);
    const off = Math.abs(b - a + 1 - n);
    if (!best || off < best.off || (off === best.off && step > best.step)) best = {off, step, a, b};
  }
  const splits = [];
  for (let i = best.a; i <= best.b; i++) splits.push(i * best.step);
  return {splits, inc: best.step};
}
function logText(splits) {
  return splits.map((v) => {
    if (!(v > 0)) return '';
    const e = Math.log10(v);
    if (Math.abs(e - Math.round(e)) > 1e-6) return '';
    return Math.abs(e) <= 3 ? minus(String(+v.toPrecision(3))) : exp10(v);
  });
}

// ------------------------------------------------------------------------------- shapes
function symbol(ctx, s, x, y, r) {
  ctx.beginPath();
  if (s === 's') {
    const h = r * 0.886;
    ctx.rect(x - h, y - h, 2 * h, 2 * h);
  } else if (s === 't1' || s === 't') {
    const k = s === 't' ? -1 : 1, h = r * 1.25;
    ctx.moveTo(x, y - k * h);
    ctx.lineTo(x + h * 0.95, y + k * h * 0.6);
    ctx.lineTo(x - h * 0.95, y + k * h * 0.6);
    ctx.closePath();
  } else if (s === 'd') {
    const h = r * 1.2;
    ctx.moveTo(x, y - h); ctx.lineTo(x + h, y); ctx.lineTo(x, y + h); ctx.lineTo(x - h, y); ctx.closePath();
  } else {
    ctx.arc(x, y, r, 0, 2 * Math.PI);
  }
}
function swatchSVG(e, dark, ink, P = {}) {
  const c = shown(e.color || e.patch || e.line, dark);
  if (e.patch) {                                    // a bar's key: the shapes' Fill and Outline
    const sf = P.shape_fill || 'solid', se = P.shape_edge || 'none';
    const f = sf === 'none' ? 'none' : rgba(c, sf === 'light' ? LIGHT : 1);
    const st = se === 'dark' ? ink : c, sw = se !== 'none' ? Math.max(P.shape_edge_w || 1, 0.5) : (sf === 'none' ? 1.5 : 0);
    return `<svg class="sw line" viewBox="0 0 14 14"><rect x="1" y="2" width="12" height="10" rx="2.5" fill="${f}" stroke="${st}" stroke-width="${sw}"/></svg>`;
  }
  if (e.line) return `<svg class="sw line" viewBox="0 0 14 14"><line x1="0" y1="7" x2="14" y2="7" stroke="${c}" stroke-width="2" stroke-linecap="round"${e.dash ? ' stroke-dasharray="3 2.5"' : ''}/></svg>`;
  // Fill and Outline from Single Plot, as on the plot's markers
  const pFill = P.fill || 'solid', pEdge = P.edge === 'none' && pFill === 'none' ? 'same' : (P.edge || 'none');
  const fill = e.filled === false || pFill === 'none' ? 'none' : rgba(c, pFill === 'light' ? LIGHT : 1);
  const edge = pEdge === 'dark' ? ink : pEdge === 'same' ? c
    : e.edge === 'ink' ? ink : (e.edge ? shown(e.edge, dark) : 'none');
  // its size: Legend's Marker size, or the plot's markers' (P.lms), the shape 9.2 of the 14 across
  const d = P.lms || P.ms || 8, k = 9.2 / d, box = (14 / k).toFixed(1);
  const m = e.marker || 'o', at = 'fill="' + fill + '" stroke="' + edge + '" stroke-width="' + ((pEdge !== 'none' ? P.edge_w || 1.2 : 1.2) * k).toFixed(2) + '"';
  const shape = m === 's' ? `<rect x="2.6" y="2.6" width="8.8" height="8.8" ${at}/>`
    : m === 't1' ? `<path d="M7 1.4 L12.8 11.2 L1.2 11.2 Z" ${at}/>`
    : m === 'd' ? `<path d="M7 1 L13 7 L7 13 L1 7 Z" ${at}/>`
    : `<circle cx="7" cy="7" r="4.6" ${at}/>`;
  return `<svg class="sw" viewBox="0 0 14 14" style="width:${box}px;height:${box}px">${shape}</svg>`;
}

// ------------------------------------------------------------------------------- the chart
class PadPlot {
  constructor(root, bridge) {
    this.root = root;
    this.bridge = bridge || null;
    this.scene = null;
    this.look = {};
    this.px = {};
    this.state = {theme: 'light', picked: true, grab: false, tool: 'pan', editing: false, aspect: null, legend: null, fit: null};
    this.view = null;                                  // {x, y} zoomed by hand; null: the look's ranges, else the data's
    this.back = [];                                    // earlier views, for Ctrl/Cmd+click
    this.hits = [];
    this.hover = null;
    this.u = null;
    root.classList.add('pp');
    root.innerHTML =
      '<div class="pp-title" data-key="0:title"></div>' +
      '<div class="pp-ylab" data-key="0:left"></div>' +
      '<div class="pp-plot"><div class="pp-empty"><span></span></div><div class="pp-tip"></div><div class="pp-pin"></div>' +
      '<div class="pp-box"></div><div class="pp-guide gx"></div><div class="pp-guide gy"></div>' +
      '<div class="pp-btns"><button data-z="out" title="Zoom out">−</button><button data-z="in" title="Zoom in">+</button>' +
      '<button data-z="home" title="Show all the data">⟲</button></div></div>' +
      '<div class="pp-y2lab" data-key="0:right"></div>' +
      '<div class="pp-xlab" data-key="0:bottom"></div><div class="pp-legend"></div>';
    this.el = (s) => root.querySelector(s);
    this.plotEl = this.el('.pp-plot');
    this.legendEl = this.el('.pp-legend');
    this.tipEl = this.el('.pp-tip');
    this.pinEl = this.el('.pp-pin');                   // the point clicked: its info, kept up till another click
    this.pinned = null;                                // that point's key (_key), across redraws
    this._wire();
    new ResizeObserver(() => this._resizeSoon()).observe(this.plotEl);
  }

  call(name, ...args) {
    const b = this.bridge;
    if (b && typeof b[name] === 'function') b[name](...args);
  }

  // -- from Python ----------------------------------------------------------------------
  // scene: padscene's; look: chartstyle.LOOK; px: its sizes on screen (chartstyle.screen_px);
  // state: theme, picked, grab (chart focus), tool (in chart focus: select, pan or zoom: what a plain
  // drag on the plot does), editing (Edit points), aspect, legend (arranged), fit
  draw(scene, look, px, state) {
    const was = this.look || {};
    this.scene = scene;
    this.look = look || {};
    this.px = px || {};
    Object.assign(this.state, state || {});
    const ranges = (L) => JSON.stringify([L.x, L.y, L.xlog, L.ylog]);
    if (ranges(was) !== ranges(this.look) || (scene && was._kind !== scene.kind)) this.view = null;
    this.look._kind = scene ? scene.kind : '';
    this.render();
  }

  setState(partial) {
    const redraw = ['theme', 'aspect', 'legend'].some((k) => k in partial);
    Object.assign(this.state, partial);
    if ('picks' in partial) this._showPicks();
    if ('xpicks' in partial && this.u) this.u.redraw(false, false);
    if (redraw) this.render();
    else {
      this._chrome();
      if (this.u) this.u.redraw(false, false);
    }
  }

  setFit(fit) {
    this.state.fit = fit;
    this._fitText();
    if (this.u) this.u.redraw(false, false);
  }

  setView(x0, x1, y0, y1) {
    this.view = {x: [x0, x1], y: [y0, y1]};
    this._applyView(false);
  }

  autoRange() {
    this.view = null;
    this._applyView(true);
  }

  // -- drawing ---------------------------------------------------------------------------
  _colors() {
    const cs = getComputedStyle(this.root);
    const v = (n) => cs.getPropertyValue(n).trim();
    const dark = this.state.theme === 'dark';
    return {dark, bg: v('--bg'), ink: v('--ink'), ink2: v('--ink2'), ink3: v('--ink3'), axis: v('--axis'),
            grid: v('--grid'), markInk: v('--mark-ink'), hot: v('--hot')};
  }

  _color(c, C) {
    if (c === 'ink') return C.markInk;
    if (c === 'surface') return C.bg;
    return shown(c, C.dark);
  }

  _text(key, own) {
    const t = (this.look.texts || {})[key];
    if (t != null) return t;
    return own;
  }

  render() {
    const S = this.scene, L = this.look, P = this.px;
    const fig = L.fig || {};
    this.root.classList.toggle('dark', this.state.theme === 'dark');
    this.root.style.setProperty('--face', `${fig.family || 'Arial'}, "Helvetica Neue", sans-serif`);
    const bold = fig.bold || 'none';
    const title = this.el('.pp-title'), xl = this.el('.pp-xlab'), yl = this.el('.pp-ylab'), y2l = this.el('.pp-y2lab');
    title.style.fontSize = (P.title || 14) + 'px';
    xl.style.fontSize = yl.style.fontSize = y2l.style.fontSize = (P.lab || 13) + 'px';
    xl.style.fontWeight = yl.style.fontWeight = y2l.style.fontWeight = (bold === 'labels' || bold === 'all') ? '600' : '';
    this.legendEl.style.fontSize = (P.legend || Math.max(10, (P.lab || 13) - 1)) + 'px';
    if (this.u) { this.u.destroy(); this.u = null; }
    this.hits = [];
    this._hideTip();
    this.pinEl.style.display = 'none';
    const empty = this.el('.pp-empty');
    if (!S || S.empty) {
      empty.style.display = '';
      empty.firstChild.innerHTML = sub(S ? S.empty : '');
      for (const e of [title, xl, yl, y2l]) { e.innerHTML = ''; e.dataset.plain = ''; }
      this.legendEl.innerHTML = '';
      this.el('.pp-btns').classList.remove('on');
      return;
    }
    empty.style.display = 'none';
    const put = (e, key, own) => {
      const t = this._text(key, own);
      e.dataset.plain = t;
      e.innerHTML = sub(t);
    };
    put(title, '0:title', L.title || S.title || '');
    put(xl, '0:bottom', L.xlabel || S.xlabel || '');
    put(yl, '0:left', L.ylabel || S.ylabel || '');
    put(y2l, '0:right', S.y2 ? S.y2.label || '' : '');
    this._legend();
    this._make();
    this._chrome();
    this._fitText();
  }

  _chrome() {
    const t = this._tool();
    this.root.classList.toggle('typing', t === 'select');
    this.el('.pp-btns').classList.toggle('on', !!this.state.picked && !(this.scene || {}).empty);
    this.plotEl.classList.toggle('grab', t === 'pan');
    this.plotEl.classList.toggle('zoomtool', t === 'zoom');
    this.plotEl.classList.toggle('selecting', t === 'select');
  }

  // what a plain drag on the plot does: in chart focus, the tool picked; on the board, nothing
  _tool() { return this.state.grab ? (this.state.tool || 'pan') : ''; }

  _extent(axis) {
    const S = this.scene, out = [];
    const take = (v) => { if (finite(v)) out.push(v); };
    for (const r of S.rects || []) {
      (axis === 'x' ? [...r.x0, ...r.x1] : [...r.y0, ...r.y1]).forEach(take);
    }
    for (const p of S.polys || []) p[axis].forEach(take);
    for (const c of S.curves || []) c[axis].forEach(take);
    for (const m of S.marks || []) m[axis].forEach(take);
    for (const n of S.notes || []) take(n[axis]);       // a test's p over its bracket: room for it
    const log = axis === 'x' ? this.look.xlog : this.look.ylog;
    const vals = log ? out.filter((v) => v > 0) : out;
    if (!vals.length) return log ? [1, 10] : [0, 1];
    let lo = Infinity, hi = -Infinity;
    for (const v of vals) { if (v < lo) lo = v; if (v > hi) hi = v; }
    return [lo, hi];
  }

  _auto(axis) {
    const S = this.scene, log = axis === 'x' ? this.look.xlog : this.look.ylog;
    if (axis === 'x' && S.xcat) {
      const t = S.xticks && S.xticks.length ? S.xticks : [0];
      let lo = Math.min(...t) - 0.65, hi = Math.max(...t) + 0.65;
      // a group's slot at most SLOT_PX across: a lone box or violin on a wide chart keeps its shape
      const dpr = uPlot.pxRatio || devicePixelRatio;
      const w = this.u ? this.u.bbox.width / dpr : Math.max(0, this.plotEl.clientWidth - 60);
      const want = w / SLOT_PX;
      if (want > hi - lo) { const d = (want - (hi - lo)) / 2; lo -= d; hi += d; }
      return [lo, hi];
    }
    let [lo, hi] = this._extent(axis);
    if (log) {
      const a = Math.log10(lo), b = Math.log10(hi), span = (b - a) || 1;
      return [10 ** (a - PAD * span), 10 ** (b + PAD * span)];
    }
    const base = axis === 'y' && (S.ymin0 || (S.rects || []).length);
    if (base) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    let span = hi - lo;
    if (!(span > 0)) span = Math.abs(hi) * 0.2 || 1;
    return [base && lo === 0 ? 0 : lo - PAD * span, base && hi === 0 ? 0 : hi + PAD * span];
  }

  range(axis) {
    if (this.view && this.view[axis] && !(axis === 'x' && this.scene.xcat)) return this.view[axis].slice();
    const set = this.look[axis] || [null, null];
    const auto = (set[0] == null || set[1] == null) ? this._auto(axis) : [0, 1];
    return [set[0] != null ? set[0] : auto[0], set[1] != null ? set[1] : auto[1]];
  }

  _axisSize(self, values, i, cycle) {
    const axis = self.axes[i];
    if (cycle > 1) return axis._size;
    let size = axis.ticks.size + axis.gap + 2;
    const longest = (values || []).reduce((a, v) => (v && v.length > a.length ? v : a), '');
    if (longest) {
      self.ctx.font = axis.font[0];
      const w = self.ctx.measureText(longest).width / (uPlot.pxRatio || devicePixelRatio);
      const rot = i === 0 ? (this.px.xrot || 0) * Math.PI / 180 : 0;   // the x numbers turned: their reach down
      size += rot ? w * Math.sin(rot) + (this.px.tick || 11) * Math.cos(rot) + 2 : w;
    }
    return Math.ceil(size);
  }

  _make() {
    const S = this.scene, L = this.look, P = this.px, C = this._colors();
    const tickPx = P.tick || 11, face = getComputedStyle(this.root).getPropertyValue('--face');
    const font = `${tickPx}px ${face}`;
    const grid = L.grid !== false, tickLen = P.tick_len || 4, tickGap = P.tick_pad ?? 4.7, axW = P.axw || 1;
    // Number of ticks (Single Plot): about nticks along each axis (niceTicks), else as it likes
    const nt = P.nticks > 1 ? P.nticks : 0;
    const about = (axis) => {                          // its numbers, and their text by the step they keep
      let inc = 1;
      axis.splits = (u, i, lo, hi) => { const t = niceTicks(lo, hi, nt); inc = t ? t.inc : 1; return t ? t.splits : []; };
      axis.values = (u, s) => tickText(s, inc);
    };
    const xr = this.range('x'), yr = this.range('y');
    const box = this.plotEl.getBoundingClientRect();
    const xAxis = {
      scale: 'x', stroke: C.ink3, font, gap: tickGap, space: 64, ...(L.xlog ? {} : {incrs: INCRS}),
      ...(P.xrot ? {rotate: P.xrot} : {}),       // turned (uPlot ends each at its tick)
      ticks: {show: !S.xcat, stroke: C.axis, width: axW, size: tickLen},
      grid: {show: grid && S.grid !== 'y' && !S.xcat, stroke: C.grid, width: 1},
      values: S.xcat ? () => (S.xticks_text || []) : (L.xlog ? (u, s) => logText(s) : (u, s, a, sp, inc) => tickText(s, inc)),
      size: (self, values, i, cycle) => this._axisSize(self, values, i, cycle) - 2,
    };
    if (S.xcat) xAxis.splits = () => (S.xticks || []);
    const yAxis = {
      scale: 'y', stroke: C.ink3, font, gap: tickGap, space: 34, ...(L.ylog ? {} : {incrs: INCRS}),
      ticks: {show: true, stroke: C.axis, width: axW, size: tickLen},
      grid: {show: grid, stroke: C.grid, width: 1},
      values: L.ylog ? (u, s) => logText(s) : (u, s, a, sp, inc) => tickText(s, inc),
      size: (self, values, i, cycle) => this._axisSize(self, values, i, cycle),
    };
    if (nt && !L.xlog && !S.xcat) about(xAxis);
    if (nt && !L.ylog) about(yAxis);
    const axes = [xAxis, yAxis];
    if (S.y2) {                                        // a second unit, up the right
      let inc = 1;
      axes.push({
        scale: 'y', side: 1, stroke: C.ink3, font, gap: tickGap, space: 34,
        ticks: {show: true, stroke: C.axis, width: axW, size: tickLen},
        grid: {show: false},
        splits: (u, i, lo, hi) => {
          const t = twinSplits(S.y2, lo, hi, u.bbox.height / (uPlot.pxRatio || devicePixelRatio), 34);
          inc = t.inc;
          return t.splits;
        },
        values: (u, s) => tickText(s.map((v) => (v - S.y2.b) / S.y2.a), inc),
        size: (self, values, i, cycle) => this._axisSize(self, values, i, cycle),
      });
    }
    if (S.xcat) {                                      // long group names: as many as fit, the rest cut short
      xAxis.values = (u, splits) => {
        const names = S.xticks_text || [];
        if (P.xrot) return names.slice();               // turned: each runs down from its tick, never across a slot
        const each = (u.bbox.width / (uPlot.pxRatio || devicePixelRatio)) / Math.max(1, names.length);
        u.ctx.font = font;
        return names.map((t) => {
          let s = t;
          while (s.length > 3 && u.ctx.measureText(s).width / (uPlot.pxRatio || devicePixelRatio) > each - 8) s = s.slice(0, -1);
          return s === t ? t : s.slice(0, -1) + '…';
        });
      };
    }
    const self = this;
    const opts = {
      width: Math.max(60, Math.floor(box.width)), height: Math.max(60, Math.floor(box.height)),
      legend: {show: false},
      cursor: {show: false, drag: {x: false, y: false}, points: {show: false}},
      scales: {
        x: {time: false, distr: L.xlog ? 3 : 1, log: 10, range: () => self.range('x')},
        y: {distr: L.ylog ? 3 : 1, log: 10, range: () => self.range('y')},
      },
      axes,
      series: [{}, {stroke: 'transparent', points: {show: false}, paths: () => null}],
      padding: [6, 8, 0, 0],
      hooks: {draw: [(u) => this._paint(u), (u) => this._paintXPicks(u)]},
    };
    this.u = new uPlot(opts, [[xr[0], xr[1]], [yr[0], yr[1]]], this.plotEl);
    this.u.root.style.left = this.u.root.style.top = '0px';
    this.u.over.addEventListener('mousemove', (e) => this._move(e));
    this.u.over.addEventListener('mouseleave', () => { this.hover = null; this._hideTip(); this.u && this.u.redraw(false, false); });
    // once its axes know how wide they are (uPlot lays out on a microtask), and before the frame is
    // painted: a frame at the full box first, then its shape, jitters at every change of look
    const u = this.u;
    queueMicrotask(() => { if (this.u === u) this._layout(); });
  }

  // The plot box's shape: square on a Scatter, a shape picked in chart focus, else it fills. A
  // shaped plot is centred with its title, labels and legend round it (the chart's padding takes
  // the room left over).
  _layout() {
    const u = this.u;
    if (!u) return;
    const a = this.state.aspect != null ? this.state.aspect : this.scene.aspect;
    this.root.style.padding = '';
    const box = this.plotEl.getBoundingClientRect();
    const W = Math.max(60, Math.floor(box.width)), H = Math.max(60, Math.floor(box.height));
    let w = W, h = H;
    if (a) {
      const dpr = uPlot.pxRatio || devicePixelRatio;
      const ex = u.width - u.bbox.width / dpr, ey = u.height - u.bbox.height / dpr;
      const side = Math.max(30, Math.min(W - ex, (H - ey) / a));
      w = Math.floor(side + ex);
      h = Math.floor(side * a + ey);
      const cs = getComputedStyle(this.root), p = (k) => parseFloat(cs[k]) || 0;
      const dx = (W - w) / 2, dy = (H - h) / 2;
      this.root.style.padding = `${p('paddingTop') + dy}px ${p('paddingRight') + dx}px ` +
                                `${p('paddingBottom') + dy}px ${p('paddingLeft') + dx}px`;
    }
    if (u.width !== w || u.height !== h) {
      u.setSize({width: w, height: h});
      if (this.scene.xcat) this._applyView(false);     // its groups' slots, for the new width
    } else u.redraw(false, false);
  }

  _resizeSoon() {
    if (this._rs) return;
    this._rs = requestAnimationFrame(() => {
      this._rs = 0;
      this._layout();
    });
  }

  _paint(u) {
    const S = this.scene, L = this.look, P = this.px, C = this._colors();
    const ctx = u.ctx, dpr = uPlot.pxRatio || devicePixelRatio;
    const {left, top, width, height} = u.bbox;
    const X = (v) => u.valToPos(v, 'x', true), Y = (v) => u.valToPos(v, 'y', true);
    const lw = P.lw || 1;
    this.hits = [];
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, width, height);
    ctx.clip();
    ctx.lineJoin = ctx.lineCap = 'round';
    if (L.zero) {                                      // lines at zero
      ctx.strokeStyle = C.axis;
      ctx.lineWidth = dpr;
      ctx.beginPath();
      const y0 = Math.round(Y(0)) + 0.5;
      ctx.moveTo(left, y0); ctx.lineTo(left + width, y0);
      if (!S.xcat) { const x0 = Math.round(X(0)) + 0.5; ctx.moveTo(x0, top); ctx.lineTo(x0, top + height); }
      ctx.stroke();
    }
    for (const r of S.rects || []) this._rects(ctx, r, X, Y, C, dpr);
    for (const p of S.polys || []) {
      ctx.beginPath();
      p.x.forEach((v, i) => (i ? ctx.lineTo(X(v), Y(p.y[i])) : ctx.moveTo(X(v), Y(p.y[i]))));
      ctx.closePath();
      const sp = this._shapePaint(p, C, dpr);
      if (sp.fill) { ctx.fillStyle = sp.fill; ctx.fill(); }
      if (sp.stroke) {                                // Outline from Single Plot, as the figure draws it
        ctx.strokeStyle = sp.stroke;
        ctx.lineWidth = sp.width;
        ctx.stroke();
      } else if (p.edge && p.width) {
        ctx.strokeStyle = this._color(p.edge, C);
        ctx.lineWidth = p.width * lw * dpr;
        ctx.stroke();
      }
    }
    for (const c of S.curves || []) this._curve(ctx, c, X, Y, C, dpr, lw);
    for (const n of S.notes || []) {                 // words on the plot (a test's p, over its bracket)
      const tick = (this.px.tick || 11) * dpr;
      ctx.font = `${tick}px ${getComputedStyle(this.root).getPropertyValue('--face')}`;
      ctx.fillStyle = this._color(n.color || 'ink', C);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(n.text, X(n.x), Y(n.y) - 3 * dpr);
    }
    const fit = this.state.fit;
    if (fit && fit.x && fit.x.length) this._curve(ctx, fit, X, Y, C, dpr, 1);
    const ms = P.ms;
    // Fill and Outline from Single Plot (as the figure paints them): none keeps each as drawn
    const pFill = P.fill || 'solid', pEdge = P.edge === 'none' && pFill === 'none' ? 'same' : (P.edge || 'none');
    const pEdgeW = (P.edge_w || 1) * dpr;
    for (const m of S.marks || []) {
      const r = ((ms || m.size || 8) / 2) * dpr;
      for (let i = 0; i < m.x.length; i++) {
        const x = X(m.x[i]), y = Y(m.y[i]);
        if (!finite(x) || !finite(y)) continue;
        const filled = (m.filled ? m.filled[i] !== false : true) && pFill !== 'none';
        const color = this._color(m.colors[i] || (m.edges && m.edges[i]) || 'ink', C);
        const edge = pEdge === 'dark' ? C.markInk : pEdge === 'same' ? color
          : (m.edges && m.edges[i] ? this._color(m.edges[i], C) : '');
        const s = (m.symbols && m.symbols[i]) || 'o';
        if (filled && m.ring !== false) {              // a ring in the plot's own color: overlaps stay readable
          symbol(ctx, s, x, y, r);
          ctx.strokeStyle = C.bg;
          ctx.lineWidth = 3 * dpr;
          ctx.stroke();
        }
        symbol(ctx, s, x, y, r);
        if (filled) {
          ctx.fillStyle = rgba(color, (m.alpha ? m.alpha[i] : 1) * (pFill === 'light' ? LIGHT : 1));
          ctx.fill();
        } else {
          ctx.fillStyle = rgba(C.bg, 0.6);
          ctx.fill();
        }
        if (edge || !filled) {
          ctx.strokeStyle = edge || color;
          ctx.lineWidth = pEdge !== 'none' ? pEdgeW : (filled ? 1 : 1.5) * dpr;
          ctx.stroke();
        }
        if (m.tips && m.tips[i]) {
          this.hits.push({x: x / dpr - left / dpr, y: y / dpr - top / dpr, r: r / dpr + 4, tip: m.tips[i],
                          id: m.ids ? m.ids[i] : null, color: edge && !filled ? edge : color, s, cx: x, cy: y, rr: r});
        }
      }
    }
    const pin = this.pinned ? this.hits.find((q) => this._key(q) === this.pinned) : null;
    if (pin && pin.rr) {                               // the point clicked: a ring round it
      symbol(ctx, pin.s, pin.cx, pin.cy, pin.rr + 3 * dpr);
      ctx.strokeStyle = C.markInk;
      ctx.lineWidth = 2 * dpr;
      ctx.stroke();
    }
    const h = this.hover;
    if (h && h.rr && h !== pin) {                      // the point under the mouse
      symbol(ctx, h.s, h.cx, h.cy, h.rr + 3 * dpr);
      ctx.strokeStyle = h.color;
      ctx.lineWidth = 2 * dpr;
      ctx.stroke();
    }
    ctx.restore();
    // the axes' lines: left and bottom (all four once the look turns despine off)
    ctx.save();
    ctx.strokeStyle = C.axis;
    ctx.lineWidth = (P.axw || 1) * dpr;                // Axis width (Single Plot)
    ctx.beginPath();
    const l = Math.round(left) + 0.5 * dpr, b = Math.round(top + height) - 0.5 * dpr;
    ctx.moveTo(l, top); ctx.lineTo(l, b); ctx.lineTo(left + width, b);
    if (L.despine === false) { ctx.lineTo(left + width, top); ctx.lineTo(l, top); }
    else if (S.y2) { const r = Math.round(left + width) - 0.5 * dpr; ctx.moveTo(r, b); ctx.lineTo(r, top); }
    ctx.stroke();
    ctx.restore();
    this._fitText();
    this._legendPlace();
    this._placePin(pin);
    this._report();
  }

  // a bar's, band's, box's or violin's inside and outline, as Single Plot's Bars and shapes say
  // (figspec.paint, shape=True): Solid opaque, Light LIGHT; a washed one keeps its own opacity
  _shapePaint(r, C, dpr) {
    const P = this.px || {}, color = this._color(r.color, C);
    const sf = P.shape_fill || 'solid', se = sf === 'none' && (P.shape_edge || 'none') === 'none' ? 'same' : (P.shape_edge || 'none');
    const a = r.wash ? (r.alpha != null ? r.alpha : 0.85) : 1;
    return {color, fill: sf === 'none' ? '' : rgba(color, a * (sf === 'light' ? LIGHT : 1)),
            stroke: se === 'none' ? '' : se === 'dark' ? C.markInk : this._color(r.edge || r.color, C),
            width: (P.shape_edge_w || 1) * dpr};
  }

  _rects(ctx, r, X, Y, C, dpr) {
    const sp = this._shapePaint(r, C, dpr), color = sp.color;
    ctx.fillStyle = sp.fill;
    for (let i = 0; i < r.x0.length; i++) {
      if (!finite(r.y1[i]) || r.y1[i] === r.y0[i]) continue;
      let x0 = X(r.x0[i]), x1 = X(r.x1[i]);
      const gap = (r.gap || 0) * dpr / 2;
      x0 += gap; x1 -= gap;
      if (r.cap_px && x1 - x0 > r.cap_px * dpr) {      // a bar no wider than this: the rest is air
        const mid = (x0 + x1) / 2;
        x0 = mid - r.cap_px * dpr / 2; x1 = mid + r.cap_px * dpr / 2;
      }
      if (x1 - x0 < dpr) continue;
      const ya = Y(r.y0[i]), yb = Y(r.y1[i]);
      const top = Math.min(ya, yb), h = Math.abs(yb - ya);
      const rad = Math.min((r.radius || 0) * dpr, h, (x1 - x0) / 2);
      const up = r.y1[i] >= r.y0[i];                   // round the end away from the baseline
      ctx.beginPath();
      if (up) {
        ctx.moveTo(x0, top + h); ctx.lineTo(x0, top + rad); ctx.arcTo(x0, top, x0 + rad, top, rad);
        ctx.lineTo(x1 - rad, top); ctx.arcTo(x1, top, x1, top + rad, rad); ctx.lineTo(x1, top + h);
      } else {
        ctx.moveTo(x0, top); ctx.lineTo(x0, top + h - rad); ctx.arcTo(x0, top + h, x0 + rad, top + h, rad);
        ctx.lineTo(x1 - rad, top + h); ctx.arcTo(x1, top + h, x1, top + h - rad, rad); ctx.lineTo(x1, top);
      }
      ctx.closePath();
      if (sp.fill) ctx.fill();
      if (sp.stroke) { ctx.strokeStyle = sp.stroke; ctx.lineWidth = sp.width; ctx.stroke(); }
      if (r.tips && r.tips[i]) {
        const dprL = this.u.bbox.left, dprT = this.u.bbox.top;
        this.hits.push({box: [(x0 - dprL) / dpr, (top - dprT) / dpr, (x1 - x0) / dpr, h / dpr], tip: r.tips[i], id: null,
                        color});
      }
    }
  }

  _curve(ctx, c, X, Y, C, dpr, lw) {
    ctx.strokeStyle = rgba(this._color(c.color, C), c.alpha != null ? c.alpha : 1);
    ctx.lineWidth = (c.width_px || 1.5) * lw * dpr;
    const lwd = ctx.lineWidth;                         // dashes as the figure's (matplotlib's: 3.7, 1.6 × the width)
    ctx.setLineDash(c.dash ? [Math.max(5 * dpr, 3.7 * lwd), Math.max(4 * dpr, 1.6 * lwd)] : []);
    ctx.beginPath();
    let pen = false;
    for (let i = 0; i < c.x.length; i++) {
      const xv = c.x[i], yv = c.y[i];
      if (!finite(xv) || !finite(yv)) { pen = false; continue; }
      const x = X(xv), y = Y(yv);
      if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      pen = true;
    }
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // what it shows, for Python: the view (Single Plot's undo, the look panel's ranges) and the ticks (its figure)
  _report() {
    if (this._rep) return;
    this._rep = requestAnimationFrame(() => {
      this._rep = 0;
      const u = this.u;
      if (!u) return;
      const x = u.scales.x, y = u.scales.y;
      if ([x.min, x.max, y.min, y.max].every(finite)) this.call('view', x.min, x.max, y.min, y.max, !!this._byHand);
      this._byHand = false;
      const sp = (i) => (u.axes[i]._splits || []).filter(finite);
      const cs = getComputedStyle(this.root), p = (k) => parseFloat(cs[k]) || 0;
      const y2 = this.scene.y2;
      this.call('ticks', JSON.stringify({x: this.scene.xcat ? [] : sp(0), y: sp(1),
                                         y2: y2 ? sp(2).map((v) => +((v - y2.b) / y2.a).toPrecision(12)) : [],
                                         w: u.width, h: u.height, bw: u.bbox.width / (uPlot.pxRatio || devicePixelRatio),
                                         bh: u.bbox.height / (uPlot.pxRatio || devicePixelRatio),
                                         // the chart without the room that centres a shaped plot: its figure's size
                                         cw: this.root.clientWidth - p('paddingLeft') - p('paddingRight') + 16,
                                         ch: this.root.clientHeight - p('paddingTop') - p('paddingBottom') + 14}));
    });
  }

  _fitText() {
    let t = this.plotEl.querySelector('.pp-fit');
    const f = this.state.fit;
    if (!f || !f.html || !this.u) { if (t) t.remove(); return; }
    if (!t) { t = document.createElement('div'); t.className = 'pp-fit'; this.plotEl.appendChild(t); }
    t.innerHTML = f.html;
    t.style.color = shown(f.color, this.state.theme === 'dark');
    const b = this._bbox(), w = f.where || 'tl';
    t.style.left = t.style.right = t.style.top = t.style.bottom = '';
    if (w === 'custom' && (f.pos || []).length === 2) {          // dragged: its top left, as shares of the plot
      t.style.left = (b.left + f.pos[0] * b.width) + 'px';
      t.style.top = (b.top + f.pos[1] * b.height) + 'px';
      return;
    }
    const box = this.plotEl.getBoundingClientRect();
    if (w.includes('r')) t.style.right = (box.width - (b.left + b.width) + 6) + 'px'; else t.style.left = (b.left + 6) + 'px';
    if (w.includes('b')) t.style.bottom = (box.height - (b.top + b.height) + 6) + 'px'; else t.style.top = (b.top + 6) + 'px';
  }

  // the plot box, in px within .pp-plot
  _bbox() {
    const u = this.u, dpr = uPlot.pxRatio || devicePixelRatio;
    const ox = parseFloat(u.root.style.left) || 0, oy = parseFloat(u.root.style.top) || 0;
    const over = u.over.getBoundingClientRect(), box = this.plotEl.getBoundingClientRect();
    return {left: over.left - box.left, top: over.top - box.top, width: u.bbox.width / dpr, height: u.bbox.height / dpr,
            ox, oy};
  }

  // -- the legend ------------------------------------------------------------------------
  _entries() {
    return this.state.legend || (this.scene && this.scene.legend) || [];
  }

  _legend() {
    const el = this.legendEl, L = this.look, where = L.legend || 'best';
    const items = this._entries();
    const C = this._colors();
    if (where === 'off' || !items.length) { el.innerHTML = ''; el.className = 'pp-legend'; this.root.appendChild(el); return; }
    const cols = clamp(parseInt(L.legend_cols || 1, 10), 1, Math.min(3, items.length));
    const per = Math.ceil(items.length / cols);
    el.style.gridTemplateRows = `repeat(${per}, auto)`;
    el.style.gridAutoFlow = 'column';
    el.innerHTML = items.map((e) =>
      `<div class="e" data-k="${esc(e.key)}">${swatchSVG(e, C.dark, C.markInk, this.px)}` +
      `<span class="nm" data-key="0:legend:${esc(e.key)}" data-plain="${esc(e.name)}">${sub(e.name)}</span>` +
      `<span class="x" title="Take this entry off the legend">×</span></div>`).join('') +
      '<div class="grip" title="Drag sideways for more or fewer columns"></div>';
    const inside = where !== 'best' && where !== 'outside';
    el.className = 'pp-legend ' + (inside ? 'in' : 'out') + ((L.fig || {}).legend_frame ? ' frame' : '');
    (inside ? this.plotEl : this.root).appendChild(el);
    this._showPicks();
  }

  // a group under the X axis (Groups, one column), picked on the board: a box round its name
  _paintXPicks(u) {
    const S = this.scene, ids = S && S.xpick, on = new Set(this.state.xpicks || []);
    if (!ids || !on.size) return;
    const ctx = u.ctx, dpr = uPlot.pxRatio || devicePixelRatio, {top, height, width} = u.bbox;
    const slot = width / Math.max(1, ids.length), hot = getComputedStyle(this.root).getPropertyValue('--hot').trim() || '#378add';
    ctx.save();
    ids.forEach((id, i) => {
      if (!on.has(id)) return;
      const x = u.valToPos(S.xticks[i], 'x', true);
      ctx.globalAlpha = 0.16; ctx.fillStyle = hot;
      ctx.fillRect(x - slot / 2 + 3 * dpr, top + height + 2 * dpr, slot - 6 * dpr, 20 * dpr);
      ctx.globalAlpha = 1; ctx.strokeStyle = hot; ctx.lineWidth = 1.5 * dpr;
      ctx.strokeRect(x - slot / 2 + 3 * dpr, top + height + 2 * dpr, slot - 6 * dpr, 20 * dpr);
    });
    ctx.restore();
  }

  _xPickClick(e) {                                     // a click on a group's name under the X axis
    const S = this.scene;
    if (!this.u || this.state.grab || !S || !S.xpick || !S.xpick.length) return;
    const [x, y, o] = this._plotXY(e);
    if (y < o.height || y > o.height + 26) return;
    const slot = o.width / S.xpick.length;
    const i = S.xpick.findIndex((_, k) => Math.abs(this.u.valToPos(S.xticks[k], 'x') - x) <= slot / 2);
    if (i >= 0) this.call('legend', JSON.stringify({op: 'pick', id: S.xpick[i], add: e.shiftKey || e.metaKey}));
  }

  // the entries picked on the board, to split off to a chart of their own
  _showPicks() {
    const on = new Set(this.state.picks || []);
    this.legendEl.querySelectorAll('.e').forEach((d) => d.classList.toggle('on', on.has(d.dataset.k)));
  }

  _legendPlace() {
    const el = this.legendEl, L = this.look, where = L.legend || 'best';
    if (!el.classList.contains('in') || !this.u) return;
    const b = this._bbox(), w = el.offsetWidth, h = el.offsetHeight, pad = 6;
    let x, y;
    if (where === 'custom' && (L.legend_pos || []).length === 2) {
      x = b.left + L.legend_pos[0] * b.width;
      y = b.top + L.legend_pos[1] * b.height;
    } else {
      x = where.includes('left') ? b.left + pad : b.left + b.width - w - pad;
      y = where.includes('lower') ? b.top + b.height - h - pad : b.top + pad;
    }
    el.style.left = clamp(x, b.left, b.left + b.width - w) + 'px';
    el.style.top = clamp(y, b.top, b.top + b.height - h) + 'px';
  }

  // -- the mouse -------------------------------------------------------------------------
  _wire() {
    const root = this.root;
    this.plotEl.addEventListener('wheel', (e) => this._wheel(e), {passive: false});
    this.plotEl.addEventListener('mousedown', (e) => this._down(e));
    window.addEventListener('mousemove', (e) => this._drag(e));
    window.addEventListener('mouseup', (e) => this._up(e));
    this.plotEl.addEventListener('dblclick', (e) => {
      if (e.target.closest('.pp-legend, .pp-btns')) return;
      this.view = null;
      this._applyView(true);
    });
    this.el('.pp-btns').addEventListener('click', (e) => {
      const z = e.target.dataset.z;
      if (!z) return;
      if (z === 'home') { this.view = null; this._applyView(true); return; }
      this._zoomBy(z === 'in' ? 0.8 : 1.25, null, 'xy');
    });
    root.addEventListener('click', (e) => {         // in chart focus (Select), a click on text types over it
      if (this._tool() !== 'select' || this._legendDragged || this._fitDragged) return;
      const t = e.target.closest('[data-key]');
      if (!t || t.isContentEditable) return;
      this._edit(t);
    });
    this.legendEl.addEventListener('mousedown', (e) => this._legendDown(e));
    this.plotEl.addEventListener('mousedown', (e) => { if (e.target.closest('.pp-fit')) this._fitDown(e); });
    this.legendEl.addEventListener('click', (e) => this._legendClick(e));
    this.plotEl.addEventListener('click', (e) => this._xPickClick(e));
  }

  _plotXY(e) {                                         // the mouse, in px within the plot box
    const o = this.u.over.getBoundingClientRect();
    return [e.clientX - o.left, e.clientY - o.top, o];
  }

  _wheel(e) {
    if (!this.u || !this.state.picked || this.scene.empty) return;   // not picked: the board scrolls
    e.preventDefault();
    const [x, y, o] = this._plotXY(e);
    let axes = 'xy';
    if (x < 0) axes = 'y';
    else if (y > o.height) axes = 'x';
    if (this.scene.xcat) axes = 'y';
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {     // sideways: move across
      if (this.scene.xcat) return;
      const d = (e.deltaX || e.deltaY) / o.width;
      this._pan(d, 0);
      return;
    }
    const k = Math.exp(clamp(e.deltaY, -60, 60) * (e.ctrlKey ? 0.01 : 0.0025));
    this._zoomBy(k, [x, y], axes);
  }

  _toVal(axis, px) { return this.u.posToVal(px, axis); }

  _zoomBy(k, at, axes) {
    const u = this.u;
    if (!u) return;
    const v = this._current();
    const o = u.over.getBoundingClientRect();
    const [px, py] = at || [o.width / 2, o.height / 2];
    const zoom = (axis, p) => {
      const log = axis === 'x' ? this.look.xlog : this.look.ylog;
      const f = log ? Math.log10 : (t) => t, g = log ? (t) => 10 ** t : (t) => t;
      const c = f(this._toVal(axis, p));
      const [a, b] = v[axis].map(f);
      return [g(c + (a - c) * k), g(c + (b - c) * k)];
    };
    if (axes.includes('x') && !this.scene.xcat) v.x = zoom('x', px);
    if (axes.includes('y')) v.y = zoom('y', py);
    this.view = v;
    this._byHand = true;
    this._applyView(false);
  }

  _pan(dx, dy) {
    const v = this._current();
    const move = (axis, d) => {
      const log = axis === 'x' ? this.look.xlog : this.look.ylog;
      const f = log ? Math.log10 : (t) => t, g = log ? (t) => 10 ** t : (t) => t;
      const [a, b] = v[axis].map(f);
      return [g(a + d * (b - a)), g(b + d * (b - a))];
    };
    if (dx && !this.scene.xcat) v.x = move('x', dx);
    if (dy) v.y = move('y', dy);
    this.view = v;
    this._byHand = true;
    this._applyView(false);
  }

  _current() {
    const u = this.u;
    return {x: [u.scales.x.min, u.scales.x.max], y: [u.scales.y.min, u.scales.y.max]};
  }

  _applyView(byHand) {
    if (!this.u) return;
    if (byHand) this._byHand = true;
    const xr = this.range('x'), yr = this.range('y');
    this.u.batch(() => {
      this.u.setScale('x', {min: xr[0], max: xr[1]});
      this.u.setScale('y', {min: yr[0], max: yr[1]});
    });
  }

  _down(e) {
    if (!this.u || e.button !== 0 || e.target.closest('.pp-legend, .pp-btns, .pp-fit, .pp-pin')) return;
    const [x, y, o] = this._plotXY(e);
    if (x < 0 || y < 0 || x > o.width || y > o.height) return;
    const tool = this._tool();
    const zoomKey = e.ctrlKey || e.metaKey || tool === 'zoom';
    this._press = {x, y, cx: e.clientX, cy: e.clientY, zoomKey, pan: !zoomKey && tool === 'pan',
                   moved: false, start: this._current()};
    if (zoomKey) this.plotEl.classList.add('boxing');
    else if (this._press.pan) this.plotEl.classList.add('grabbing');
  }

  _drag(e) {
    const p = this._press;
    if (!p || !this.u) return;
    const dx = e.clientX - p.cx, dy = e.clientY - p.cy;
    if (!p.moved && Math.hypot(dx, dy) < 3) return;
    p.moved = true;
    const o = this.u.over.getBoundingClientRect();
    if (p.zoomKey) {                                   // Ctrl/Cmd+drag: a box to zoom to
      const b = this.el('.pp-box'), bb = this._bbox();
      const x1 = clamp(e.clientX - o.left, 0, o.width), y1 = clamp(e.clientY - o.top, 0, o.height);
      const l = Math.min(p.x, x1), t = this.scene.xcat ? 0 : Math.min(p.y, y1);
      Object.assign(b.style, {display: 'block', left: bb.left + (this.scene.xcat ? 0 : l) + 'px', top: bb.top + Math.min(p.y, y1) + 'px',
                              width: (this.scene.xcat ? o.width : Math.abs(x1 - p.x)) + 'px', height: Math.abs(y1 - p.y) + 'px'});
      p.box = [l, t, x1, y1];
    } else if (p.pan) {                                // chart focus, Pan: grab and move it
      const v = {x: p.start.x.slice(), y: p.start.y.slice()};
      const shift = (axis, d, len) => {
        const log = axis === 'x' ? this.look.xlog : this.look.ylog;
        const f = log ? Math.log10 : (t) => t, g = log ? (t) => 10 ** t : (t) => t;
        const [a, b] = v[axis].map(f), s = (b - a) * d / len;
        return [g(a - s), g(b - s)];
      };
      if (!this.scene.xcat) v.x = shift('x', dx, o.width);
      v.y = shift('y', -dy, o.height);
      this.view = v;
      this._byHand = true;
      this._applyView(false);
    }
  }

  _up(e) {
    const p = this._press;
    this._press = null;
    this.plotEl.classList.remove('boxing', 'grabbing');
    if (!p || !this.u) return;
    this.el('.pp-box').style.display = 'none';
    if (p.zoomKey && p.moved && p.box) {
      const [l, t, r, b] = p.box;
      if (Math.abs(r - l) > 4 || Math.abs(b - p.y) > 4) {
        this.back.push(this._current());
        const v = this._current();
        if (!this.scene.xcat) v.x = [this._toVal('x', Math.min(l, r)), this._toVal('x', Math.max(l, r))];
        v.y = [this._toVal('y', Math.max(p.y, b)), this._toVal('y', Math.min(p.y, b))];
        this.view = v;
        this._byHand = true;
        this._applyView(false);
      }
      return;
    }
    if (p.moved) return;
    if (p.zoomKey && (e.ctrlKey || e.metaKey)) {      // Ctrl/Cmd+click: back a zoom
      if (this.back.length) { this.view = this.back.pop(); this._byHand = true; this._applyView(false); }
      return;
    }
    const h = this._hit(p.x, p.y);
    if (h && h.id && this.state.editing) { this.call('clicked', h.id[0], h.id[1]); return; }
    this._pin(h);                                      // a point: its info stays up; elsewhere: it goes
  }

  _key(h) { return (h.id ? h.id.join('|') : '') + '\n' + h.tip; }

  _pin(h) {
    this.pinned = h ? this._key(h) : null;
    this._hideTip();
    if (this.u) this.u.redraw(false, false);
  }

  // the clicked point's card: what its tip says, and what it can do (show its trial…), beside it
  _placePin(h) {
    const el = this.pinEl;
    if (!h) { el.style.display = 'none'; return; }
    const lines = h.tip.split('\n'), act = this._pinAction(h.id);
    el.innerHTML = '<button class="x" title="Close">×</button>' + `<b>${sub(lines[0])}</b>` +
      lines.slice(1).map((l) => `<div>${sub(l)}</div>`).join('') +
      (act ? `<button class="go">${esc(act)}</button>` : '');
    el.style.setProperty('--swatch', h.color);
    el.style.display = 'block';
    el.querySelector('.x').onclick = () => this._pin(null);
    const go = el.querySelector('.go');
    if (go) go.onclick = () => { const id = h.id; this._pin(null); this.call('clicked', id[0], id[1]); };
    const o = this.u.over.getBoundingClientRect(), b = this.plotEl.getBoundingClientRect();
    const [px, py] = h.box ? [h.box[0] + h.box[2] / 2, h.box[1]] : [h.x, h.y];
    const ax = o.left - b.left + px, ay = o.top - b.top + py, gap = (h.r || 6) + 4;
    const w = el.offsetWidth, ht = el.offsetHeight;
    let left = ax + gap, top = ay - ht / 2;
    if (left + w > b.width - 4) left = ax - gap - w;
    top = Math.min(Math.max(4, top), b.height - ht - 4);
    el.style.left = Math.max(4, left) + 'px';
    el.style.top = top + 'px';
  }

  _pinAction(id) {
    if (!id) return '';
    if (id[0] === 'row') return `Show trial ${id[2]}`;
    if (id[0] === 'hollow') return 'Put it back';
    return '';
  }

  _hit(x, y) {
    let best = null, bd = Infinity;
    for (const h of this.hits) {
      if (h.box) {
        const [l, t, w, hh] = h.box;
        if (x >= l && x <= l + w && y >= t && y <= t + hh && !best) best = h;
        continue;
      }
      const d = Math.hypot(h.x - x, h.y - y);
      if (d <= h.r && d < bd) { best = h; bd = d; }
    }
    return best;
  }

  _move(e) {
    if (this._press && this._press.moved) return;
    const [x, y] = this._plotXY(e);
    const h = this._hit(x, y);
    if (h !== this.hover) {
      const had = this.hover && this.hover.rr, has = h && h.rr;
      this.hover = h;
      if (had || has) this.u.redraw(false, false);
    }
    this.plotEl.classList.toggle('hot', !!(h && h.id));
    if (!h || (this.pinned && this._key(h) === this.pinned)) { this._hideTip(); return; }
    const act = this._action(h.id);
    const lines = h.tip.split('\n');
    this.tipEl.innerHTML = `<b>${sub(lines[0])}</b>` + lines.slice(1).map((l) => `<div>${sub(l)}</div>`).join('') +
      (act ? `<div class="act">${esc(act)}</div>` : '');
    this.tipEl.style.setProperty('--swatch', h.color);
    this.tipEl.style.display = 'block';
    const box = this.plotEl.getBoundingClientRect(), tw = this.tipEl.offsetWidth, th = this.tipEl.offsetHeight;
    let left = e.clientX - box.left + 14, top = e.clientY - box.top + 12;
    if (left + tw > box.width - 4) left = e.clientX - box.left - tw - 14;
    if (top + th > box.height - 4) top = e.clientY - box.top - th - 12;
    this.tipEl.style.left = Math.max(4, left) + 'px';
    this.tipEl.style.top = Math.max(4, top) + 'px';
  }

  _action(id) {
    if (!id) return '';
    const ed = this.state.editing;
    if (id[0] === 'row') return ed ? `Click to leave trial ${id[2]} out` : 'Click for its details';
    if (id[0] === 'hollow') return ed ? 'Click to put it back' : 'Click for its details';
    if (id[0] === 'typed') return ed ? 'Click to delete it' : 'Turn on Edit points to delete it';
    return '';
  }

  _hideTip() { this.tipEl.style.display = 'none'; }

  // -- typing over its text (chart focus) ---------------------------------------------------
  _edit(t) {
    const key = t.dataset.key, was = t.dataset.plain || '';
    t.textContent = was;
    t.contentEditable = 'true';
    t.focus();
    const range = document.createRange();
    range.selectNodeContents(t);
    const sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    let done = false;
    const finish = (keep) => {
      if (done) return;
      done = true;
      t.contentEditable = 'false';
      const now = t.textContent.replace(/\s+/g, ' ').trim();
      t.innerHTML = sub(keep ? now : was);
      t.dataset.plain = keep ? now : was;
      if (keep && now !== was) this.call('text', key, now);
    };
    t.addEventListener('keydown', function k(e) {
      if (e.key === 'Enter') { e.preventDefault(); t.removeEventListener('keydown', k); finish(true); }
      else if (e.key === 'Escape') { e.preventDefault(); t.removeEventListener('keydown', k); finish(false); }
      e.stopPropagation();
    });
    t.addEventListener('blur', () => finish(true), {once: true});
  }

  // -- arranging the legend -------------------------------------------------------------------
  _legendClick(e) {
    const entry = e.target.closest('.e');
    if (!entry || this._legendDragged) return;
    const key = entry.dataset.k;
    if (e.target.closest('.x')) { this.call('legend', JSON.stringify({op: 'hide', key})); return; }
    if (!this.state.grab && !e.target.closest('.sw')) {      // on the board: pick it (Split off)
      this.call('legend', JSON.stringify({op: 'pick', key, add: e.shiftKey || e.metaKey}));
      return;
    }
    if (e.target.closest('.sw') && !e.target.closest('.sw.line')) {
      const item = this._entries().find((i) => i.key === key);
      if (!item || item.patch || item.line) return;
      const next = MARKS[(MARKS.indexOf(item.marker || 'o') + 1) % MARKS.length];
      this.call('legend', JSON.stringify({op: 'mark', key, mark: next}));
    }
  }

  // the fit's numbers, dragged (Select): they stay where dropped (Position: Custom)
  _fitDown(e) {
    if (e.button !== 0 || this._tool() !== 'select') return;
    e.stopPropagation();
    e.preventDefault();
    const t = this.plotEl.querySelector('.pp-fit'), box = this.plotEl.getBoundingClientRect();
    const r = t.getBoundingClientRect(), start = {x: e.clientX, y: e.clientY, l: r.left - box.left, t: r.top - box.top};
    this._fitDragged = false;
    const move = (ev) => {
      const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
      if (!this._fitDragged && Math.hypot(dx, dy) < 4) return;
      this._fitDragged = true;
      Object.assign(t.style, {left: start.l + dx + 'px', top: start.t + dy + 'px', right: '', bottom: ''});
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      if (this._fitDragged) {
        const b = this._bbox(), q = t.getBoundingClientRect();
        const pos = [(q.left - box.left - b.left) / b.width, (q.top - box.top - b.top) / b.height];
        if (this.state.fit) Object.assign(this.state.fit, {where: 'custom', pos});
        this._fitText();
        this.call('legend', JSON.stringify({op: 'fit', where: 'custom', pos}));
      }
      setTimeout(() => { this._fitDragged = false; }, 0);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  }

  _legendDown(e) {
    if (e.button !== 0 || e.target.closest('.x') || e.target.closest('[contenteditable=true]')) return;
    if (this.state.grab && this._tool() !== 'select') return;     // chart focus: the legend moves with Select
    e.stopPropagation();
    const el = this.legendEl, entry = e.target.closest('.e');
    const grip = e.target.closest('.grip');
    const box = this.plotEl.getBoundingClientRect(), r = el.getBoundingClientRect();
    const start = {x: e.clientX, y: e.clientY, l: r.left - box.left, t: r.top - box.top, w: r.width, h: r.height,
                   cols: clamp(parseInt(this.look.legend_cols || 1, 10), 1, 3)};
    let mode = grip ? 'cols' : null, order = null;
    this._legendDragged = false;
    const gx = this.el('.pp-guide.gx'), gy = this.el('.pp-guide.gy');
    const move = (ev) => {
      const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
      if (!mode) {
        if (Math.hypot(dx, dy) < 4) return;
        mode = entry && this._entries().length > 1 && Math.abs(dy) > Math.abs(dx) * 1.5 ? 'order' : 'move';
        if (mode === 'move' && !el.classList.contains('in')) {   // off its column, onto the plot
          el.className = el.className.replace(' out', ' in');
          this.plotEl.appendChild(el);
        }
        if (mode === 'order') entry.classList.add('drag');
      }
      this._legendDragged = true;
      if (mode === 'cols') {
        const n = clamp(start.cols + Math.round(dx / 70), 1, Math.min(3, this._entries().length));
        if (n !== start.n) { start.n = n; el.style.gridTemplateRows = `repeat(${Math.ceil(this._entries().length / n)}, auto)`; }
        return;
      }
      if (mode === 'order') {
        const rows = [...el.querySelectorAll('.e')];
        const at = rows.findIndex((row) => { const b = row.getBoundingClientRect(); return ev.clientY < b.top + b.height / 2; });
        order = rows.map((row) => row.dataset.k).filter((k) => k !== entry.dataset.k);
        order.splice(at < 0 ? order.length : Math.min(at, order.length), 0, entry.dataset.k);
        return;
      }
      const b = this._bbox();
      let x = start.l + dx, y = start.t + dy;
      const w = el.offsetWidth, h = el.offsetHeight;
      let sx = '', sy = '';
      if (Math.abs(x - (b.left + 6)) < SNAP) { x = b.left + 6; sx = 'left'; }
      if (Math.abs(x + w - (b.left + b.width - 6)) < SNAP) { x = b.left + b.width - w - 6; sx = 'right'; }
      if (Math.abs(y - (b.top + 6)) < SNAP) { y = b.top + 6; sy = 'upper'; }
      if (Math.abs(y + h - (b.top + b.height - 6)) < SNAP) { y = b.top + b.height - h - 6; sy = 'lower'; }
      const outside = ev.clientX - box.left > b.left + b.width + 12;
      el.style.left = (outside ? x : clamp(x, b.left, b.left + b.width - w)) + 'px';
      el.style.top = clamp(y, b.top, b.top + b.height - h) + 'px';
      gx.style.display = sx && !outside ? 'block' : 'none';
      gy.style.display = sy && !outside ? 'block' : 'none';
      if (sx) Object.assign(gx.style, {left: (sx === 'left' ? b.left : b.left + b.width) + 'px', top: b.top + 'px', height: b.height + 'px', width: 0, borderLeftWidth: '1px'});
      if (sy) Object.assign(gy.style, {top: (sy === 'upper' ? b.top : b.top + b.height) + 'px', left: b.left + 'px', width: b.width + 'px', height: 0, borderTopWidth: '1px'});
      start.where = outside ? 'outside' : (sx && sy ? `${sy} ${sx}` : 'custom');
      start.pos = [(clamp(x, b.left, b.left + b.width) - b.left) / b.width, (clamp(y, b.top, b.top + b.height) - b.top) / b.height];
    };
    const up = () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mouseup', up);
      gx.style.display = gy.style.display = 'none';
      if (entry) entry.classList.remove('drag');
      if (mode === 'cols' && start.n && start.n !== start.cols) this.call('legend', JSON.stringify({op: 'cols', n: start.n}));
      else if (mode === 'order' && order) this.call('legend', JSON.stringify({op: 'order', keys: order}));
      else if (mode === 'move' && start.where) {
        this.look.legend = start.where;
        this.look.legend_pos = start.where === 'custom' ? start.pos : [];
        this.call('legend', JSON.stringify({op: 'move', where: start.where, pos: this.look.legend_pos}));
        if (start.where === 'outside') this._legend();
      }
      setTimeout(() => { this._legendDragged = false; }, 0);
    };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  }
}

PadPlot.boot = function (el) {
  const start = (bridge) => {
    window.pad = new PadPlot(el, bridge);
    if (bridge && bridge.ready) bridge.ready();
  };
  if (window.qt && window.qt.webChannelTransport && window.QWebChannel) {
    new QWebChannel(window.qt.webChannelTransport, (ch) => start(ch.objects.padBridge));
  } else {
    start(null);
  }
};

window.PadPlot = PadPlot;
})();
