// Digital filters and channel arithmetic: calculated channels (dsp.py). A calculated
// channel is a formula over the recorded channels:
//
//     bandpass(Ch2, 300, 3000)          Ch1 - Ch2            2 * Ch1 + 0.5
//     rms(highpass(Ch2, 100), 10)       derivative(smooth(Ch1, 1))
//     lowpass("Channel 1", 100)         (a channel name with spaces goes in quotes)
//
// Worked out two ways, giving the same result apart from timing: offline, on a whole
// recorded trial (filters run forwards and backwards: no delay; windows are centered), and
// streaming, live, a chunk at a time (filters forwards only, windows trail, each keeping its
// state between chunks). The formula is parsed into a small tree: only numbers, channel
// names, the operators and the functions below are allowed.
//
// The filters are scipy's, made here: Butterworth designs as second-order sections
// (butter(..., output="sos")), iirnotch, sosfilt, sosfilt_zi and sosfiltfilt.
import { ValueError, commas, g, repr } from './num.js';
import { Calculation } from './config.js';

export { Calculation };

/** How channel names are matched in formulas: case, spaces, _ and - don't matter. */
const key = (name) => String(name).replace(/[\s_-]/g, '').toLowerCase();

// ---------------------------------------------------------------- filter design
const cx = {
  add: (a, b) => [a[0] + b[0], a[1] + b[1]],
  sub: (a, b) => [a[0] - b[0], a[1] - b[1]],
  mul: (a, b) => [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]],
  div: (a, b) => { const d = b[0] * b[0] + b[1] * b[1]; return [(a[0] * b[0] + a[1] * b[1]) / d, (a[1] * b[0] - a[0] * b[1]) / d]; },
  scale: (a, k) => [a[0] * k, a[1] * k],
  sqrt: (a) => {
    const r = Math.hypot(a[0], a[1]), re = Math.sqrt((r + a[0]) / 2), im = Math.sqrt(Math.max(0, (r - a[0]) / 2));
    return [re, a[1] < 0 ? -im : im];
  },
  prod: (list) => list.reduce((p, z) => cx.mul(p, z), [1, 0]),
};

/** Roots as second-order (or one first-order) real polynomials [1, c1, c2]: conjugate pairs
 * together, real roots two by two from opposite ends (so a band-pass's zeros at +1 and -1
 * share a section). */
function pair_up(roots) {
  const tol = 1e-9, out = [];
  const pairs = roots.filter((r) => r[1] > tol).sort((a, b) => Math.hypot(...a) - Math.hypot(...b));
  const reals = roots.filter((r) => Math.abs(r[1]) <= tol).map((r) => r[0]).sort((a, b) => a - b);
  for (const r of pairs) out.push([1, -2 * r[0], r[0] * r[0] + r[1] * r[1]]);
  while (reals.length > 1) {
    const a = reals.shift(), b = reals.pop();
    out.push([1, -(a + b), a * b]);
  }
  if (reals.length) out.push([1, -reals[0], 0]);
  return out;
}

/** Zeros, poles and gain in the z-plane as second-order sections [[b0, b1, b2, 1, a1, a2], …]. */
function zpk2sos(z, p, k) {
  const den = pair_up(p), num = pair_up(z);
  den.sort((a, b) => (a[2] === 0) - (b[2] === 0) || Math.abs(a[2]) - Math.abs(b[2]));     // nearest the circle last
  num.sort((a, b) => (a[2] === 0) - (b[2] === 0));
  const firsts = num.filter((s) => s[2] === 0 && s[1] !== 0), seconds = num.filter((s) => !(s[2] === 0 && s[1] !== 0));
  const sos = den.map((a) => {
    const first_order = a[2] === 0;
    const b = (first_order && firsts.length ? firsts.shift() : seconds.shift() || firsts.shift()) || [1, 0, 0];
    return [b[0], b[1], b[2], 1, a[1], a[2]];
  });
  if (!sos.length) return [[k, 0, 0, 1, 0, 0]];
  for (let i = 0; i < 3; i++) sos[0][i] *= k;
  return sos;
}

/** scipy.signal.butter(order, freqs, kind, fs=fs, output="sos"). */
function butter(order, freqs, kind, fs) {
  // the analog low-pass prototype: poles on the left half of the unit circle
  let p = [], z = [], k = 1;
  for (let m = -order + 1; m < order; m += 2) {
    const th = Math.PI * m / (2 * order);
    p.push([-Math.cos(th), -Math.sin(th)]);
  }
  const fs2 = 4.0;                                                   // (scipy works at fs = 2: 2 * fs)
  const warped = freqs.map((f) => fs2 * Math.tan(Math.PI * (f / (fs / 2)) / 2));
  const degree = p.length - z.length;
  const neg_prod = (list) => cx.prod(list.map((v) => cx.scale(v, -1)));
  if (kind === 'lowpass') {
    const wo = warped[0];
    p = p.map((v) => cx.scale(v, wo));
    k *= wo ** degree;
  } else if (kind === 'highpass') {
    const wo = warped[0];
    k *= cx.div(neg_prod(z), neg_prod(p))[0];
    p = p.map((v) => cx.div([wo, 0], v));
    z = Array.from({ length: degree }, () => [0, 0]);
  } else {
    const bw = warped[1] - warped[0], wo = Math.sqrt(warped[0] * warped[1]);
    const split = (list) => list.flatMap((v) => {
      const r = cx.sqrt(cx.sub(cx.mul(v, v), [wo * wo, 0]));
      return [cx.add(v, r), cx.sub(v, r)];
    });
    if (kind === 'bandpass') {
      p = split(p.map((v) => cx.scale(v, bw / 2)));
      z = Array.from({ length: degree }, () => [0, 0]);
      k *= bw ** degree;
    } else {                                                         // bandstop
      k *= cx.div(neg_prod(z), neg_prod(p))[0];
      p = split(p.map((v) => cx.div([bw / 2, 0], v)));
      z = [...Array.from({ length: degree }, () => [0, wo]), ...Array.from({ length: degree }, () => [0, -wo])];
    }
  }
  // the bilinear transform to the z-plane
  const deg = p.length - z.length;
  const kz = k * cx.div(cx.prod(z.map((v) => cx.sub([fs2, 0], v))), cx.prod(p.map((v) => cx.sub([fs2, 0], v))))[0];
  const bil = (v) => cx.div(cx.add([fs2, 0], v), cx.sub([fs2, 0], v));
  const zz = [...z.map(bil), ...Array.from({ length: deg }, () => [-1, 0])];
  return zpk2sos(zz, p.map(bil), kz);
}

/** scipy.signal.iirnotch(f, q, fs), as one second-order section. */
function iirnotch(f, q, fs) {
  const w0 = 2 * f / fs * Math.PI, bw = w0 / q;
  const gain = 1 / (1 + Math.tan(bw / 2));
  return [[gain, -2 * gain * Math.cos(w0), gain, 1, -2 * gain * Math.cos(w0), 2 * gain - 1]];
}

/** Second-order sections for a Butterworth filter (or a notch). Raises ValueError. */
export function design(kind, freqs, fs, order = 4, q = 30.0) {
  const nyq = fs / 2;
  for (const f of freqs) {
    if (!(f > 0 && f < nyq)) {
      throw new ValueError(`${g(f)} Hz is outside what a ${commas(fs)} Hz recording can show (0 to ${commas(nyq)} Hz).`);
    }
  }
  if (kind === 'notch') return iirnotch(freqs[0], q, fs);
  if ((kind === 'bandpass' || kind === 'bandstop') && !(freqs[0] < freqs[1])) {
    throw new ValueError(`${kind}: the low frequency must be below the high one.`);
  }
  if (!(order >= 1 && order <= 10)) throw new ValueError('Filter order must be 1 to 10.');
  return butter(order, freqs, kind, fs);
}

/** scipy.signal.sosfilt: x through the sections, from state zi (two numbers a section),
 * which is changed to the state at the end. */
export function sosfilt(sos, x, zi) {
  let y = Float64Array.from(x);
  sos.forEach(([b0, b1, b2, , a1, a2], s) => {
    let z0 = zi ? zi[2 * s] : 0, z1 = zi ? zi[2 * s + 1] : 0;
    for (let i = 0; i < y.length; i++) {
      const v = y[i], out = b0 * v + z0;
      z0 = b1 * v - a1 * out + z1;
      z1 = b2 * v - a2 * out;
      y[i] = out;
    }
    if (zi) { zi[2 * s] = z0; zi[2 * s + 1] = z1; }
  });
  return y;
}

/** scipy.signal.sosfilt_zi: the state of a filter that has settled on a steady input of 1. */
export function sosfilt_zi(sos) {
  const zi = new Float64Array(2 * sos.length);
  let scale = 1.0;
  sos.forEach(([b0, b1, b2, , a1, a2], s) => {
    const B0 = b1 - a1 * b0, B1 = b2 - a2 * b0, det = 1 + a1 + a2;
    zi[2 * s] = scale * (B0 + B1) / det;
    zi[2 * s + 1] = scale * ((1 + a1) * B1 - a2 * B0) / det;
    scale *= (b0 + b1 + b2) / (1 + a1 + a2);
  });
  return zi;
}

/** Forwards and backwards (no delay). The ends are padded by `settle` samples (about three
 * times how long the filter takes to settle), so a trial's edges don't wobble. */
function filter_offline(sos, x, settle = 0) {
  const n = x.length, pad = Math.min(n - 1, Math.max(settle, 3 * (2 * sos.length + 1)));
  if (pad < 1) return sosfilt(sos, x);                       // too short for forwards-and-backwards
  const ext = new Float64Array(n + 2 * pad);
  for (let i = 0; i < pad; i++) {
    ext[i] = 2 * x[0] - x[pad - i];
    ext[pad + n + i] = 2 * x[n - 1] - x[n - 2 - i];
  }
  ext.set(x, pad);
  const zi = sosfilt_zi(sos);
  const fwd = sosfilt(sos, ext, zi.map((v) => v * ext[0])).reverse();
  const back = sosfilt(sos, fwd, zi.map((v) => v * fwd[0])).reverse();
  return back.slice(pad, pad + n);
}

// ---------------------------------------------------------------- the functions
const clamp0 = (v) => Math.max(v, 0);
const POINTWISE = {
  abs: Math.abs, sqrt: (v) => Math.sqrt(clamp0(v)), exp: Math.exp,
  log: (v) => Math.log(Math.max(v, 1e-300)), log10: (v) => Math.log10(Math.max(v, 1e-300)),
  sin: Math.sin, cos: Math.cos, tan: Math.tan, sign: Math.sign,
};
const FILTERS = { lowpass: [1, 'lowpass'], highpass: [1, 'highpass'], bandpass: [2, 'bandpass'], bandstop: [2, 'bandstop'] };
const WINDOWED = new Set(['smooth', 'rms', 'envelope']);
const CYCLIC = new Set(['rate', 'period', 'height', 'count']);
export const FUNCTIONS = [...Object.keys(POINTWISE), ...Object.keys(FILTERS), ...WINDOWED, ...CYCLIC,
  'notch', 'derivative', 'integral', 'clip', 'max', 'min'].sort();

const is_arr = (v) => typeof v !== 'number';
const map1 = (f, a) => (is_arr(a) ? Float64Array.from(a, f) : f(a));
function map2(f, a, b) {
  if (!is_arr(a) && !is_arr(b)) return f(a, b);
  const n = is_arr(a) && is_arr(b) ? Math.max(a.length, b.length) : (is_arr(a) ? a.length : b.length);
  const out = new Float64Array(n);
  const at = (v, i) => (is_arr(v) ? (v.length === 1 ? v[0] : v[i]) : v);
  for (let i = 0; i < n; i++) out[i] = f(at(a, i), at(b, i));
  return out;
}

/** Mean of each n samples: centered (offline), or the n ending at each sample, using `tail`
 * (the previous chunk's last n - 1 samples) to carry on from a previous chunk. */
function moving_mean(x, n, centered, tail) {
  const m = x.length;
  if (n <= 1) return [Float64Array.from(x), new Float64Array(0)];
  let full;
  if (centered) {
    const left = n >> 1, right = n - 1 - left;
    full = new Float64Array(m + n - 1);
    full.fill(m ? x[0] : 0, 0, left);
    full.set(x, left);
    full.fill(m ? x[m - 1] : 0, left + m, left + m + right);
  } else {
    full = new Float64Array(m + n - 1);
    if (tail && tail.length === n - 1) full.set(tail, 0); else full.fill(m ? x[0] : 0, 0, n - 1);
    full.set(x, n - 1);
  }
  const out = new Float64Array(m);
  let sum = 0;
  for (let i = 0; i < n - 1; i++) sum += full[i];
  for (let i = 0; i < m; i++) {
    sum += full[i + n - 1];
    out[i] = sum / n;
    sum -= full[i];
  }
  return [out, centered ? null : full.slice(full.length - (n - 1))];
}

/** A cyclic measurement of x: an event is each rise through `level`, at least `dead` samples
 * after the last; the value is held until the next event. Carries on from st (updated). */
function cyclic(kind, x, level, dead, fs, st) {
  const m = x.length, out = new Float64Array(m);
  if (!m) return out;
  let prev = 'above' in st ? st.above : x[0] >= level;
  const n0 = st.n ?? 0;
  let last = st.last ?? null;
  let held = 'held' in st ? st.held : (kind === 'count' ? 0.0 : NaN);
  let count = st.count ?? 0;
  let lo = st.lo ?? Infinity, hi = st.hi ?? -Infinity;
  const fill = (a, b) => {                 // samples a..b-1 hold the value; rate/period follow the gap
    for (let i = a; i < b; i++) {
      if (last !== null && (kind === 'rate' || kind === 'period')) {
        const gap = (n0 + i - last) / fs;
        out[i] = kind === 'rate' ? (Number.isNaN(held) ? 1 / gap : Math.min(held, 1 / gap))
          : (Number.isNaN(held) ? gap : Math.max(held, gap));
        if (Number.isNaN(held)) out[i] = NaN;        // (numpy: a minimum with nan is nan)
      } else {
        out[i] = held;
      }
    }
  };
  let pos = 0, any = false;
  for (let i = 0; i < m; i++) {
    const above = x[i] >= level, rising = above && !prev;
    prev = above;
    if (!rising) continue;
    any = true;
    const at = n0 + i;
    if (last !== null && at - last < dead) continue;
    fill(pos, i);
    for (let j = pos; j < i; j++) { if (x[j] < lo) lo = x[j]; if (x[j] > hi) hi = x[j]; }
    if (last !== null) {
      held = { rate: fs / (at - last), period: (at - last) / fs, height: hi - lo, count: held }[kind];
    }
    count += 1;
    if (kind === 'count') held = count;
    lo = Infinity; hi = -Infinity;
    last = at; pos = i;
  }
  fill(pos, m);
  for (let j = pos; j < m; j++) { if (x[j] < lo) lo = x[j]; if (x[j] > hi) hi = x[j]; }
  if (kind === 'count' && !any && last === null) out.fill(held);
  Object.assign(st, { above: prev, n: n0 + m, last, held, count, lo, hi });
  return out;
}

// ---------------------------------------------------------------- the tree
// Each node's run(env, fs, state): env maps channel names to arrays; state is null offline,
// else a Map kept between chunks (each node keeps its own entry). Gives a number or an array.
const Const = (v) => ({ run: () => v });
const Chan = (name) => ({ run: (env) => env[name] });
const OPS = { '+': (a, b) => a + b, '-': (a, b) => a - b, '*': (a, b) => a * b, '/': (a, b) => a / b, '**': (a, b) => a ** b };
const Bin = (op, a, b) => ({ a, b, run: (env, fs, st) => map2(OPS[op], a.run(env, fs, st), b.run(env, fs, st)) });
const Neg = (a) => ({ a, run: (env, fs, st) => map1((v) => -v, a.run(env, fs, st)) });

class Call {
  constructor(name, args, consts) {
    this.name = name; this.args = args; this.consts = consts;
    this._sos = null;                // designed once per sample rate
  }

  _get_sos(fs) {
    if (this._sos === null || this._sos[0] !== fs) {
      const c = this.consts;
      let sos;
      if (this.name === 'notch') {
        sos = design('notch', [c[0]], fs, 4, c.length > 1 ? c[1] : 30.0);
      } else {
        const [n_freq, kind] = FILTERS[this.name];
        sos = design(kind, c.slice(0, n_freq), fs, c.length > n_freq ? Math.trunc(c[n_freq]) : 4);
      }
      this._sos = [fs, sos];
    }
    return this._sos[1];
  }

  /** Samples for three settling times: a notch ~Q/(π f), a Butterworth ~order/(2π f). */
  _settle(fs) {
    const c = this.consts;
    let tau;
    if (this.name === 'notch') {
      tau = (c.length > 1 ? c[1] : 30.0) / (Math.PI * c[0]);
    } else {
      const n_freq = FILTERS[this.name][0];
      tau = (c.length > n_freq ? c[n_freq] : 4) / (2 * Math.PI * Math.min(...c.slice(0, n_freq)));
    }
    return Math.trunc(3 * tau * fs);
  }

  run(env, fs, state) {
    const name = this.name, c = this.consts;
    const vals = this.args.map((a) => a.run(env, fs, state));
    let mine = null;
    if (state) {
      mine = state.get(this);
      if (!mine) { mine = {}; state.set(this, mine); }
    }
    if (name in POINTWISE) return map1(POINTWISE[name], vals[0]);
    if (name === 'max' || name === 'min') return map2(name === 'max' ? Math.max : Math.min, vals[0], vals[1]);
    if (name === 'clip') return map1((v) => Math.min(c[1], Math.max(c[0], v)), vals[0]);
    const x = is_arr(vals[0]) ? vals[0] : Float64Array.of(vals[0]);       // a constant here acts as a flat trace
    const m = x.length;
    if (name in FILTERS || name === 'notch') {
      const sos = this._get_sos(fs);
      if (mine === null) return filter_offline(sos, x, this._settle(fs));
      if (!mine.zi) mine.zi = sosfilt_zi(sos).map((v) => v * (m ? x[0] : 0.0));
      return sosfilt(sos, x, mine.zi);
    }
    if (WINDOWED.has(name)) {
      const n = Math.max(1, Math.round(c[0] / 1000 * fs));
      const src = name === 'rms' ? x.map((v) => v * v) : name === 'envelope' ? x.map(Math.abs) : x;
      const [mean, tail] = moving_mean(src, n, mine === null, mine === null ? null : mine.tail);
      if (mine !== null) mine.tail = tail;
      return name === 'rms' ? mean.map((v) => Math.sqrt(clamp0(v))) : mean;
    }
    if (name === 'derivative') {
      const d = new Float64Array(m);
      if (mine === null) {                                      // np.gradient
        if (m > 1) {
          d[0] = (x[1] - x[0]) * fs;
          d[m - 1] = (x[m - 1] - x[m - 2]) * fs;
          for (let i = 1; i < m - 1; i++) d[i] = (x[i + 1] - x[i - 1]) * fs / 2;
        }
        return d;
      }
      let prev = 'prev' in mine ? mine.prev : (m ? x[0] : 0.0);
      for (let i = 0; i < m; i++) { d[i] = (x[i] - prev) * fs; prev = x[i]; }
      if (m) mine.prev = x[m - 1];
      return d;
    }
    if (CYCLIC.has(name)) {
      const dead = Math.round((c.length > 1 ? c[1] : 1.0) / 1000 * fs);
      return cyclic(name, x, c[0], Math.max(1, dead), fs, mine === null ? {} : mine);
    }
    if (name === 'integral') {
      const out = new Float64Array(m);
      let sum = mine === null ? 0.0 : (mine.sum ?? 0.0), acc = 0;
      for (let i = 0; i < m; i++) { acc += x[i]; out[i] = sum + acc / fs; }
      if (mine !== null && m) mine.sum = out[m - 1];
      return out;
    }
    throw new ValueError(`Unknown function ${name}`);
  }
}

// ---------------------------------------------------------------- parsing
// name: [number of trace arguments, numbers needed, numbers allowed]
const SIGNATURES = {
  ...Object.fromEntries(Object.keys(POINTWISE).map((f) => [f, [1, 0, 0]])),
  lowpass: [1, 1, 2], highpass: [1, 1, 2], bandpass: [1, 2, 3], bandstop: [1, 2, 3],
  notch: [1, 1, 2], smooth: [1, 1, 1], rms: [1, 1, 1], envelope: [1, 1, 1],
  derivative: [1, 0, 0], integral: [1, 0, 0], clip: [1, 2, 2], max: [2, 0, 0], min: [2, 0, 0],
  ...Object.fromEntries([...CYCLIC].map((f) => [f, [1, 1, 2]])),
};
const USAGE = {
  lowpass: 'lowpass(x, Hz)', highpass: 'highpass(x, Hz)', bandpass: 'bandpass(x, low Hz, high Hz)',
  bandstop: 'bandstop(x, low Hz, high Hz)', notch: 'notch(x, Hz)', smooth: 'smooth(x, ms)',
  rms: 'rms(x, ms)', envelope: 'envelope(x, ms)', clip: 'clip(x, low, high)', max: 'max(a, b)', min: 'min(a, b)',
  ...Object.fromEntries([...CYCLIC].map((f) => [f, `${f}(x, level[, dead ms])`])),
};
const usage = (name) => USAGE[name] || name + '(x)';
const ONLY = "The formula can only use numbers, channel names, + - * / **, brackets and "
  + `the functions (${FUNCTIONS.join(', ')}).`;

const TOKEN = /\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)|([\p{L}_][\p{L}\p{N}_]*)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(\*\*|[-+*/(),=]))/uy;

function tokens(text) {
  const out = [];
  TOKEN.lastIndex = 0;
  let at = 0;
  while (at < text.length) {
    if (!text.slice(at).trim()) break;
    TOKEN.lastIndex = at;
    const m = TOKEN.exec(text);
    if (!m) {
      const where = at + text.slice(at).search(/\S/) + 1;
      throw new ValueError(`Can't read the formula: invalid syntax (at character ${where}).`);
    }
    const pos = m.index + m[0].length - (m[1] ?? m[2] ?? m[3] ?? m[4]).length + 1;
    if (m[1] !== undefined) out.push({ t: 'num', v: Number(m[1]), pos });
    else if (m[2] !== undefined) out.push({ t: 'name', v: m[2], pos });
    else if (m[3] !== undefined) out.push({ t: 'str', v: m[3].slice(1, -1).replace(/\\(.)/g, '$1'), pos });
    else out.push({ t: m[4], pos });
    at = TOKEN.lastIndex;
  }
  out.push({ t: 'end', pos: text.length + 1 });
  return out;
}

/** A parsed calculated-channel formula over `channels` (their names). */
export class Formula {
  constructor(text, channels) {
    this.text = String(text).trim();
    if (!this.text) throw new ValueError('The formula is empty.');
    this._names = new Map(channels.map((c) => [key(c), c]));
    this.refs = new Set();
    this._tok = tokens(this.text);
    this._i = 0;
    this.root = this._expr();
    if (this._peek().t !== 'end') this._bad();
    if (!this.refs.size) throw new ValueError("The formula doesn't use any channel.");
    this.state = new Map();
  }

  _peek() { return this._tok[this._i]; }
  _take(t) {
    if (this._peek().t === t) return this._tok[this._i++];
    return null;
  }
  _bad() {
    const k = this._peek();
    throw new ValueError(`Can't read the formula: ${k.t === 'end' ? "'(' was never closed or the formula stops early"
      : 'invalid syntax'} (at character ${k.pos}).`);
  }

  _channel(name) {
    const real = this._names.get(key(name));
    if (real === undefined) {
      const have = [...this._names.values()].sort().join(', ') || 'none';
      throw new ValueError(`There's no channel called ${repr(name)} (channels: ${have}).`);
    }
    this.refs.add(real);
    return Chan(real);
  }

  _expr() {
    let node = this._term();
    for (;;) {
      const op = this._take('+') || this._take('-');
      if (!op) return node;
      node = Bin(op.t, node, this._term());
    }
  }

  _term() {
    let node = this._factor();
    for (;;) {
      const op = this._take('*') || this._take('/');
      if (!op) return node;
      node = Bin(op.t, node, this._factor());
    }
  }

  _factor() {
    if (this._take('-')) return Neg(this._factor());
    if (this._take('+')) return this._factor();
    const base = this._atom();
    return this._take('**') ? Bin('**', base, this._factor()) : base;
  }

  /** A number argument of a function (a filter's frequency…): a number, maybe with a minus. */
  _number(what) {
    let sign = 1;
    while (this._peek().t === '-' || this._peek().t === '+') sign *= this._tok[this._i++].t === '-' ? -1 : 1;
    const k = this._take('num');
    const after = this._peek().t;
    if (!k || (after !== ',' && after !== ')')) throw new ValueError(`${what} must be a number.`);
    return sign * k.v;
  }

  _atom() {
    const k = this._peek();
    if (this._take('num')) return Const(k.v);
    if (this._take('str')) return this._channel(k.v);
    if (this._take('(')) {
      const node = this._expr();
      if (!this._take(')')) this._bad();
      return node;
    }
    if (!this._take('name')) {
      if (k.t === 'end' || k.t === ')' || k.t === ',' || k.t === '=') this._bad();
      throw new ValueError(ONLY);
    }
    const name = k.v;
    if (!this._take('(')) {
      if (name in SIGNATURES) throw new ValueError(`${name} is a function: write ${usage(name)}.`);
      return this._channel(name);
    }
    if (!(name in SIGNATURES)) throw new ValueError(`Unknown function ${name}(). Available: ${FUNCTIONS.join(', ')}.`);
    const [n_tr, need, allow] = SIGNATURES[name];
    // how many arguments there are, before reading them as traces or numbers
    let depth = 0, count = this._peek().t === ')' ? 0 : 1;
    for (let j = this._i; j < this._tok.length; j++) {
      const t = this._tok[j].t;
      if (t === 'end') break;
      if (t === '(') depth++;
      else if (t === ')') { if (depth === 0) break; depth--; }
      else if (t === ',' && depth === 0) count++;
      else if (t === '=' && depth === 0) {
        throw new ValueError(`${name}(): give the values in order, e.g. ${usage(name)}.`);
      }
    }
    if (!(count >= n_tr + need && count <= n_tr + allow)) throw new ValueError(`${name}() takes ${usage(name)}.`);
    const traces = [], consts = [];
    for (let a = 0; a < count; a++) {
      if (a && !this._take(',')) this._bad();
      if (a < n_tr) traces.push(this._expr());
      else consts.push(this._number(`${name}()'s settings`));
    }
    if (!this._take(')')) this._bad();
    return new Call(name, traces, consts);
  }

  /** Raise ValueError if a filter can't be made at this sample rate. */
  check(fs) {
    for (const node of walk(this.root)) {
      if (node instanceof Call && (node.name in FILTERS || node.name === 'notch')) node._get_sos(fs);
    }
  }

  _spread(out, env) {
    const n = env[this.refs.values().next().value].length;
    if (is_arr(out) && out.length === n) return out instanceof Float64Array ? out : Float64Array.from(out);
    return new Float64Array(n).fill(is_arr(out) ? out[0] : out);
  }

  /** The calculated trace of a whole recorded trial (zero-phase filters). */
  offline(env, fs) { return this._spread(this.root.run(env, fs, null), env); }

  /** The next chunk of a live calculation; state carries over to the next chunk. */
  stream(env, fs) { return this._spread(this.root.run(env, fs, this.state), env); }

  /** Start the live calculation afresh (filters settle, integrals restart). */
  reset() { this.state = new Map(); }
}

function* walk(node) {
  yield node;
  for (const attr of ['a', 'b']) if (node[attr]) yield* walk(node[attr]);
  for (const child of node.args || []) yield* walk(child);
}

/** The calculated channels in order: each can use the recorded channels and the calculated
 * ones above it. Broken ones (and those using them) give null. */
export class Chain {
  constructor(calcs, channels, fs = null) {
    this.calcs = [...calcs];
    this.formulas = [];
    this.problems = [];
    this.needs = new Map();            // name -> the recorded channels it needs
    const known = [...channels], broken = new Set();
    for (const c of this.calcs) {
      let f = null, why = '';
      try {
        f = new Formula(c.formula, known);
        if (fs) f.check(fs);
        const bad = [...f.refs].filter((r) => broken.has(r)).sort();
        if (bad.length) {
          why = `uses ${bad[0]}, which can't be calculated`;
          f = null;
        }
      } catch (e) {
        if (!(e instanceof ValueError)) throw e;
        why = e.message;
        f = null;
      }
      if (f === null) {
        broken.add(c.name);
      } else {
        const need = new Set();
        for (const r of f.refs) for (const x of this.needs.get(r) || [r]) need.add(x);
        this.needs.set(c.name, need);
      }
      this.formulas.push(f);
      this.problems.push(why);
      known.push(c.name);
    }
  }

  key() { return JSON.stringify(this.calcs.map((c) => [c.name, c.formula])); }

  _run(env, fs, live) {
    env = { ...env };
    return this.calcs.map((c, i) => {
      const f = this.formulas[i];
      if (f === null || ![...f.refs].every((r) => r in env)) return null;
      const y = live ? f.stream(env, fs) : f.offline(env, fs);
      env[c.name] = y;
      return y;
    });
  }

  /** Each calculated trace of a whole trial (null where it can't be). */
  offline(env, fs) { return this._run(env, fs, false); }
  stream(env, fs) { return this._run(env, fs, true); }
  reset() { for (const f of this.formulas) if (f !== null) f.reset(); }
}

export const PRESETS = [
  // [menu text, name pattern, formula pattern, unit pattern]; {ch} is the channel
  ['Band-pass filter (spikes: 300–3000 Hz)', '{ch} band-pass', 'bandpass({q}, 300, 3000)', '{u}'],
  ['Low-pass filter (100 Hz)', '{ch} low-pass', 'lowpass({q}, 100)', '{u}'],
  ['High-pass filter (100 Hz)', '{ch} high-pass', 'highpass({q}, 100)', '{u}'],
  ['Notch out mains hum (60 Hz)', '{ch} no hum', 'notch({q}, 60)', '{u}'],
  ['Notch out mains hum (50 Hz)', '{ch} no hum', 'notch({q}, 50)', '{u}'],
  ['Smoothed (1 ms average)', '{ch} smoothed', 'smooth({q}, 1)', '{u}'],
  ['RMS envelope (10 ms)', '{ch} RMS', 'rms({q}, 10)', '{u}'],
  ['Derivative (dV/dt)', 'd{ch}/dt', 'derivative({q})', '{u}/s'],
  ['Integral', '∫{ch}', 'integral({q})', '{u}·s'],
  ['Difference of two channels', '{ch} − {ch2}', '{q} - {q2}', '{u}'],
  ['Rate meter (events/min above 50% of 1 V)', '{ch} rate', '60 * rate({q}, 0.5)', '/min'],
  ['Cyclic height', '{ch} cyclic height', 'height({q}, 0.5)', '{u}'],
];

/** [name, formula, unit] for preset i using the first channel(s). */
export function preset(i, channels, units) {
  const [, name, formula, unit] = PRESETS[i];
  const ch = channels.length ? channels[0] : 'Ch1';
  const ch2 = channels.length > 1 ? channels[1] : ch;
  const quote = (c) => (/^[A-Za-z_]\w*$/.test(c) ? c : `"${c}"`);
  const fillers = { ch, ch2, q: quote(ch), q2: quote(ch2), u: units[ch] ?? 'V' };
  const fill = (s) => s.replace(/\{(\w+)\}/g, (_, k) => fillers[k]);
  return [fill(name), fill(formula), fill(unit)];
}
