// Numbers for the JavaScript engine: what numpy and Python's own formatting give the Python
// one. Arrays are Float64Array (or Float32Array for recorded samples); nothing here copies
// more than it must.

/** An error whose message is for the person at the page (Python's ValueError). */
export class ValueError extends Error {
  constructor(message) { super(message); this.name = 'ValueError'; }
}

// ---------------------------------------------------------------- text, as Python writes it
/** Python's format(x, 'g') (or '.{p}g'): "0.5", "1e+06", "12.5". */
export function g(x, p = 6) {
  x = Number(x);
  if (!Number.isFinite(x)) return Number.isNaN(x) ? 'nan' : (x < 0 ? '-inf' : 'inf');
  if (x === 0) return Object.is(x, -0) ? '-0' : '0';
  const strip = (s) => (s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s);
  const [m, ex] = x.toExponential(p - 1).split('e');
  const e = Number(ex);
  if (e < -4 || e >= p) return strip(m) + 'e' + (e < 0 ? '-' : '+') + String(Math.abs(e)).padStart(2, '0');
  return strip(x.toFixed(Math.max(0, p - 1 - e)));
}

/** Python's f"{x:+g}". */
export const gSigned = (x, p = 6) => (x >= 0 && !Object.is(x, -0) ? '+' : '') + g(x, p);

/** Python's f"{x:,.0f}" and f"{n:,}". */
export const commas = (x) => Math.round(x).toLocaleString('en-US');

/** Python's f"{x:.{d}f}". */
export const fixed = (x, d) => Number(x).toFixed(d);

/** units.whole: 10000 Hz is "10 kHz", 44100 stays "44,100 Hz", 0.5 stays "0.5 Hz". */
export function whole(v, unit = 'Hz') {
  const isWhole = (x) => Math.abs(x - Math.round(x)) < 1e-9 * Math.max(1, Math.abs(x));
  let p = '', f = 1;
  for (const [q, k] of [['k', 1e3], ['M', 1e6]]) {
    if (Math.abs(v) >= k && isWhole(v / k)) { p = q; f = k; }
  }
  const x = v / f;
  if (isWhole(x)) return `${commas(x)} ${p}${unit}`;
  const s = g(x);
  const [int, frac] = s.split('.');
  return `${/e/.test(s) ? s : Number(int).toLocaleString('en-US') + (frac ? '.' + frac : '')} ${p}${unit}`;
}

/** Python's repr of a string, for messages: 'ai0'. */
export const repr = (s) => "'" + String(s).replace(/\\/g, '\\\\').replace(/'/g, "\\'") + "'";

/** Python's str(list of strings): ['ai0', 'ai1']. */
export const reprList = (a) => '[' + a.map(repr).join(', ') + ']';

// ---------------------------------------------------------------- random numbers
/** A seeded generator (xoshiro128**), with normal deviates. Not numpy's stream: the same
 * seed gives the same numbers here every time, but not the numbers Python draws. */
export class Rng {
  constructor(seed) {
    let s = seed === undefined || seed === null
      ? (Math.random() * 2 ** 32) >>> 0
      : Number(seed) >>> 0;
    const mix = () => {                 // splitmix32, to fill the state
      s = (s + 0x9e3779b9) >>> 0;
      let z = s;
      z = Math.imul(z ^ (z >>> 16), 0x85ebca6b);
      z = Math.imul(z ^ (z >>> 13), 0xc2b2ae35);
      return (z ^ (z >>> 16)) >>> 0;
    };
    this.a = mix(); this.b = mix(); this.c = mix(); this.d = mix();
    this._spare = null;
  }

  /** A whole number, 0 to 2**32 - 1. */
  u32() {
    const r = Math.imul(this.b, 5);
    const out = Math.imul(((r << 7) | (r >>> 25)), 9) >>> 0;
    const t = this.b << 9;
    this.c ^= this.a; this.d ^= this.b; this.b ^= this.c; this.a ^= this.d;
    this.c ^= t;
    this.d = (this.d << 11) | (this.d >>> 21);
    return out;
  }

  /** Evenly from 0 (included) to 1 (not). */
  random() { return this.u32() / 4294967296; }

  /** One standard normal deviate (Marsaglia's polar method, two at a time). */
  normal() {
    if (this._spare !== null) { const v = this._spare; this._spare = null; return v; }
    let u, v, s;
    do {
      u = this.random() * 2 - 1;
      v = this.random() * 2 - 1;
      s = u * u + v * v;
    } while (s >= 1 || s === 0);
    const k = Math.sqrt(-2 * Math.log(s) / s);
    this._spare = v * k;
    return u * k;
  }

  /** n standard normal deviates, each × scale. */
  normals(n, scale = 1) {
    const out = new Float64Array(n);
    for (let i = 0; i < n; i++) out[i] = this.normal() * scale;
    return out;
  }
}

// ---------------------------------------------------------------- arrays
export const zeros = (n) => new Float64Array(Math.max(0, n));
export const full = (n, v) => new Float64Array(Math.max(0, n)).fill(v);

/** np.arange(n) * step + start. */
export function arange(n, step = 1, start = 0) {
  const out = new Float64Array(Math.max(0, n));
  for (let i = 0; i < out.length; i++) out[i] = start + i * step;
  return out;
}

/** np.linspace(a, b, n), the last one at b (or, endpoint false, a step short of it). */
export function linspace(a, b, n, endpoint = true) {
  const out = new Float64Array(Math.max(0, n));
  const d = endpoint ? n - 1 : n;
  for (let i = 0; i < n; i++) out[i] = d > 0 ? a + (b - a) * i / d : a;
  if (endpoint && n > 1) out[n - 1] = b;
  return out;
}

/** Arrays end to end (as Float64Array, unless `Type` says otherwise). */
export function concat(arrays, Type = Float64Array) {
  let n = 0;
  for (const a of arrays) n += a.length;
  const out = new Type(n);
  let at = 0;
  for (const a of arrays) { out.set(a, at); at += a.length; }
  return out;
}

/** np.searchsorted(a, v, side): where v goes in sorted a. */
export function searchsorted(a, v, side = 'left') {
  let lo = 0, hi = a.length;
  if (side === 'left') {
    while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < v) lo = m + 1; else hi = m; }
  } else {
    while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] <= v) lo = m + 1; else hi = m; }
  }
  return lo;
}

/** np.interp(x, xp, fp): straight lines through (xp, fp), held flat past the ends (or, past
 * the right end, at `right`). x must go up (every use here does). */
export function interp(x, xp, fp, right) {
  const n = xp.length, out = new Float64Array(x.length);
  if (!n) return out;
  const last = right === undefined ? fp[n - 1] : right;
  let j = 0;
  for (let i = 0; i < x.length; i++) {
    const v = x[i];
    if (v <= xp[0]) { out[i] = fp[0]; continue; }
    if (v > xp[n - 1]) { out[i] = last; continue; }
    if (v === xp[n - 1]) { out[i] = fp[n - 1]; continue; }
    if (xp[j] > v) j = 0;                          // (x went back: start again)
    while (j < n - 2 && xp[j + 1] <= v) j++;
    const x0 = xp[j], x1 = xp[j + 1];
    out[i] = fp[j] + (fp[j + 1] - fp[j]) * (v - x0) / (x1 - x0);
  }
  return out;
}

/** The k-th smallest of `a`, which it reorders so that nothing before k is larger (quickselect). */
export function select(a, k) {
  let lo = 0, hi = a.length - 1;
  while (hi > lo) {
    const p = a[(lo + hi) >> 1];
    let i = lo, j = hi;
    while (i <= j) {
      while (a[i] < p) i++;
      while (a[j] > p) j--;
      if (i <= j) { const t = a[i]; a[i] = a[j]; a[j] = t; i++; j--; }
    }
    if (k <= j) hi = j; else if (k >= i) lo = i; else break;
  }
  return a[k];
}

export function median(a) {
  const n = a.length;
  if (!n) return NaN;
  const s = Float64Array.from(a), m = n >> 1, hi = select(s, m);
  if (n % 2) return hi;
  let lo = -Infinity;
  for (let i = 0; i < m; i++) if (s[i] > lo) lo = s[i];
  return (lo + hi) / 2;
}

export function minmax(a, lo = 0, hi = a.length) {
  let mn = Infinity, mx = -Infinity;
  for (let i = lo; i < hi; i++) { const v = a[i]; if (v < mn) mn = v; if (v > mx) mx = v; }
  return [mn, mx];
}

// ---------------------------------------------------------------- Fourier transform
/** In place, radix 2: re and im (length a power of 2). */
export function fft(re, im, inverse = false) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      let t = re[i]; re[i] = re[j]; re[j] = t;
      t = im[i]; im[i] = im[j]; im[j] = t;
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = 2 * Math.PI / len * (inverse ? 1 : -1);
    const wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const a = i + k, b = a + len / 2;
        const xr = re[b] * cr - im[b] * ci, xi = re[b] * ci + im[b] * cr;
        re[b] = re[a] - xr; im[b] = im[a] - xi;
        re[a] += xr; im[a] += xi;
        const t = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = t;
      }
    }
  }
  if (inverse) for (let i = 0; i < n; i++) { re[i] /= n; im[i] /= n; }
}

/** scipy.signal.correlate(x, t, mode="valid"): out[k] = sum of x[k + i] * t[i]. */
export function correlateValid(x, t) {
  const n = x.length, m = t.length;
  if (n < m || !m) return new Float64Array(0);
  const out = new Float64Array(n - m + 1);
  if (n * m < 200000) {
    for (let k = 0; k < out.length; k++) {
      let s = 0;
      for (let i = 0; i < m; i++) s += x[k + i] * t[i];
      out[k] = s;
    }
    return out;
  }
  let size = 1;
  while (size < n + m) size <<= 1;
  const ar = new Float64Array(size), ai = new Float64Array(size);
  const br = new Float64Array(size), bi = new Float64Array(size);
  ar.set(x);
  for (let i = 0; i < m; i++) br[i] = t[m - 1 - i];          // the template backwards: a convolution
  fft(ar, ai); fft(br, bi);
  for (let i = 0; i < size; i++) {
    const r = ar[i] * br[i] - ai[i] * bi[i];
    ai[i] = ar[i] * bi[i] + ai[i] * br[i];
    ar[i] = r;
  }
  fft(ar, ai, true);
  for (let k = 0; k < out.length; k++) out[k] = ar[k + m - 1];
  return out;
}

/** Seconds on a clock that only goes forwards (Python's time.perf_counter / monotonic). */
export const now = () => performance.now() / 1000;

/** A copy of plain data (dicts, lists, numbers, text). */
export const clone = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));

// -- more of numpy, for Analysis -------------------------------------------------------
/** np.percentile(a, qs): each q (0 to 100) between the sorted values, linearly. */
export function percentile(a, qs) {
  const s = Float64Array.from(a).sort(), n = s.length;
  return qs.map((q) => {
    if (!n) return NaN;
    const at = q / 100 * (n - 1), i = Math.floor(at);
    return i + 1 < n ? s[i] + (s[i + 1] - s[i]) * (at - i) : s[n - 1];
  });
}

export function mean(a) {
  let sum = 0;
  for (let i = 0; i < a.length; i++) sum += a[i];
  return a.length ? sum / a.length : NaN;
}

/** The SD of `a` (ddof 0, as numpy's std; 1 for the sample SD). */
export function std(a, ddof = 0) {
  const n = a.length, m = mean(a);
  if (n - ddof <= 0) return NaN;
  let ss = 0;
  for (let i = 0; i < n; i++) ss += (a[i] - m) * (a[i] - m);
  return Math.sqrt(ss / (n - ddof));
}

/** `a` as a Float64Array with its missing samples (NaN) as 0. */
export function nan_to_num(a) {
  const out = Float64Array.from(a);
  for (let i = 0; i < out.length; i++) if (!Number.isFinite(out[i])) out[i] = Number.isNaN(out[i]) ? 0 : (out[i] > 0 ? Number.MAX_VALUE : -Number.MAX_VALUE);
  return out;
}

/** np.gradient(y, dx): the slope at each sample (central differences; one-sided at the ends). */
export function gradient(y, dx) {
  const n = y.length, out = new Float64Array(n);
  if (n < 2) return out;
  out[0] = (y[1] - y[0]) / dx;
  out[n - 1] = (y[n - 1] - y[n - 2]) / dx;
  for (let i = 1; i < n - 1; i++) out[i] = (y[i + 1] - y[i - 1]) / (2 * dx);
  return out;
}

/** np.convolve(y, ones(n) / n, "same"): a moving average, zeros past the ends. */
export function moving_average(y, n) {
  const N = y.length, out = new Float64Array(N), back = Math.ceil((n - 1) / 2), fwd = Math.floor((n - 1) / 2);
  const sum = new Float64Array(N + 1);
  for (let i = 0; i < N; i++) sum[i + 1] = sum[i] + y[i];
  for (let i = 0; i < N; i++) out[i] = (sum[Math.min(N, i + fwd + 1)] - sum[Math.max(0, i - back)]) / n;
  return out;
}

/** {mag, n}: the size of each frequency in x, 0 to half the sampling rate (bin k is k × fs / n),
 * from an FFT n long: x with zeros after it up to a power of two (numpy's rfft is as long as x
 * itself, so its bins sit elsewhere; a peak found between bins comes out the same frequency). */
export function spectrum(x, size = 0) {
  let n = 1;
  while (n < Math.max(x.length, size, 2)) n <<= 1;
  const re = new Float64Array(n), im = new Float64Array(n);
  re.set(x);
  fft(re, im);
  const mag = new Float64Array(n / 2 + 1);
  for (let k = 0; k <= n / 2; k++) mag[k] = Math.hypot(re[k], im[k]);
  return { mag, n };
}

export function argmax(a, lo = 0, hi = a.length) {
  let at = lo;
  for (let i = lo + 1; i < hi; i++) if (a[i] > a[at]) at = i;
  return at;
}

/** Where the stretches of true (truthy) values in `on` start and end: [starts, ends], each end
 * just past its stretch's last sample. */
export function runs(on) {
  const starts = [], ends = [];
  let inside = false;
  for (let i = 0; i < on.length; i++) {
    if (on[i] && !inside) { starts.push(i); inside = true; }
    else if (!on[i] && inside) { ends.push(i); inside = false; }
  }
  if (inside) ends.push(on.length);
  return [starts, ends];
}

/** The eigenvalues and eigenvectors of the symmetric matrix `a` (rows of numbers), largest
 * eigenvalue first: {values, vectors} with vectors[k] the k-th, by Jacobi rotations. */
export function eigh(a) {
  const n = a.length, A = a.map((r) => Float64Array.from(r));
  const V = A.map((_, i) => { const r = new Float64Array(n); r[i] = 1; return r; });
  for (let sweep = 0; sweep < 60; sweep++) {
    let off = 0;
    for (let p = 0; p < n; p++) for (let q = p + 1; q < n; q++) off += A[p][q] * A[p][q];
    if (off < 1e-22) break;
    for (let p = 0; p < n; p++) {
      for (let q = p + 1; q < n; q++) {
        if (Math.abs(A[p][q]) < 1e-300) continue;
        const theta = (A[q][q] - A[p][p]) / (2 * A[p][q]);
        const t = Math.sign(theta || 1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1));
        const c = 1 / Math.sqrt(t * t + 1), s = t * c;
        for (let k = 0; k < n; k++) {
          const akp = A[k][p], akq = A[k][q];
          A[k][p] = c * akp - s * akq; A[k][q] = s * akp + c * akq;
        }
        for (let k = 0; k < n; k++) {
          const apk = A[p][k], aqk = A[q][k];
          A[p][k] = c * apk - s * aqk; A[q][k] = s * apk + c * aqk;
        }
        for (let k = 0; k < n; k++) {
          const vkp = V[k][p], vkq = V[k][q];
          V[k][p] = c * vkp - s * vkq; V[k][q] = s * vkp + c * vkq;
        }
      }
    }
  }
  const order = A.map((_, i) => i).sort((i, j) => A[j][j] - A[i][i]);
  return { values: order.map((i) => A[i][i]), vectors: order.map((i) => Float64Array.from(V, (row) => row[i])) };
}

/** Let the engine's other work (the live view's frames) go on: awaited in long loops. */
export const pause = () => new Promise((done) => setTimeout(done, 0));

/** breath = breather(): `await breath()` in a long loop pauses whenever `ms` have gone by. */
export function breather(ms = 15) {
  let t0 = performance.now();
  return async () => {
    if (performance.now() - t0 > ms) { await pause(); t0 = performance.now(); }
  };
}
