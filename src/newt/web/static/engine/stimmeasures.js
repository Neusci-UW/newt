// What a stimulus is like, measured from its trace, and how alike stimuli are
// (stimmeasures.py): measure (a trial's stimulus: its size, how long it lasts, its pulses...),
// shape_alike (how alike each pair is in shape, by cross-correlation), alike_map (the stimuli
// placed on a map by the measures ticked) and cut (joined into groups, closest first).
import { eigh, fft, interp, mean, median, std } from './num.js';

// key: [name, unit]: "u" is the stimulus channel's unit
export const MEASURES = {
  amp: ['Amplitude', 'u'],
  p2p: ['Max−min', 'u'],
  var: ['Variance', 'u²'],
  len: ['Window length', 'ms'],
  freq: ['Frequency', 'Hz'],
  width: ['Pulse width', 'ms'],
  count: ['Pulses per train', ''],
  area: ['Area (charge)', 'u·ms'],
};
export const SHAPE = 'shape';
export const SHAPE_NAME = 'Shape (cross-correlation)';
export const ON = 0.05;               // on: further from rest than this share of the biggest swing
export const MAX_POINTS = 2000;       // shapes are compared at most this many samples long

/** Where a stimulus channel rests: the level it sits at most. null if it's flat. */
export function rest_level(y) {
  let lo = Infinity, hi = -Infinity, n = 0;
  for (let i = 0; i < y.length; i++) { const v = y[i]; if (Number.isFinite(v)) { n++; if (v < lo) lo = v; if (v > hi) hi = v; } }
  if (n < 2 || !(hi > lo)) return null;
  const counts = new Int32Array(200), bin = (v) => Math.min(199, Math.floor((v - lo) / (hi - lo) * 200));
  for (let i = 0; i < y.length; i++) if (Number.isFinite(y[i])) counts[bin(y[i])]++;
  let k = 0;
  for (let b = 1; b < 200; b++) if (counts[b] > counts[k]) k = b;
  const inside = [];
  for (let i = 0; i < y.length; i++) if (Number.isFinite(y[i]) && bin(y[i]) === k) inside.push(y[i]);
  return median(inside);
}

/** [the stimulus as a swing from rest, its first and last sample on]; null if it's flat. */
function on(y) {
  const rest = rest_level(y);
  if (rest === null) return null;
  const d = new Float64Array(y.length);
  let big = 0;
  for (let i = 0; i < y.length; i++) { const v = y[i] - rest; d[i] = Number.isFinite(v) ? v : 0; if (Math.abs(d[i]) > big) big = Math.abs(d[i]); }
  if (!(big > 0)) return null;
  let first = -1, last = -1;
  for (let i = 0; i < d.length; i++) if (Math.abs(d[i]) > ON * big) { if (first < 0) first = i; last = i; }
  return [d, first, last];
}

/** The stimulus as a swing from rest, first to last sample it's on; null if it's flat. */
export function window(y, fs) {
  const got = on(y);
  return got === null ? null : got[0].subarray(got[1], got[2] + 1);
}

/** When the stimulus is on, [first, just after the last sample on] in s; null if it's flat. */
export function on_span(y, fs) {
  const got = on(y);
  return got === null ? null : [got[1] / fs, (got[2] + 1) / fs];
}

/** [starts, ends] of the swings the same way as the first: gaps of a sample or two (noise at
 * the edge) don't split one, and one-sample blips don't count. */
function pushes(w) {
  let big = 0;
  for (let i = 0; i < w.length; i++) if (Math.abs(w[i]) > big) big = Math.abs(w[i]);
  const thr = ON * big, way = Math.sign(w[0]);
  let starts = [], ends = [], inside = false;
  for (let i = 0; i < w.length; i++) {
    const up = way * w[i] > thr;
    if (up && !inside) starts.push(i);
    if (!up && inside) ends.push(i);
    inside = up;
  }
  if (inside) ends.push(w.length);
  if (starts.length > 1) {
    const apart = starts.slice(1).map((s, k) => s - ends[k] > 2);
    starts = starts.filter((_, k) => k === 0 || apart[k - 1]);
    ends = ends.filter((_, k) => k === ends.length - 1 || apart[k]);
  }
  const long = starts.map((s, k) => ends[k] - s > 1);
  if (long.some(Boolean)) { starts = starts.filter((_, k) => long[k]); ends = ends.filter((_, k) => long[k]); }
  return [starts, ends];
}

/** The stimulus's MEASURES; null if the trace is flat. Max−min and Variance count rest as part
 * of the stimulus (Variance is about rest, so a square pulse has one). */
export function measure(y, fs) {
  const w = window(y, fs);
  if (w === null) return null;
  const [starts, ends] = pushes(w), n = starts.length;
  let top = -Infinity, low = Infinity, big = 0, ss = 0, area = 0;
  for (let i = 0; i < w.length; i++) { const v = w[i]; if (v > top) top = v; if (v < low) low = v; ss += v * v; area += Math.abs(v); }
  big = Math.max(Math.abs(top), Math.abs(low));
  return {
    amp: big,
    p2p: Math.max(top, 0.0) - Math.min(low, 0.0),
    var: ss / w.length,
    len: w.length / fs * 1000,
    freq: n > 1 && starts[n - 1] > starts[0] ? (n - 1) / ((starts[n - 1] - starts[0]) / fs) : 0.0,
    width: n ? (ends[0] - starts[0]) / fs * 1000 : 0.0,
    count: n,
    area: area / fs * 1000,
  };
}

/** n × n, 0 to 1: how alike each pair of stimuli ([trace, sample rate], or null) is in shape,
 * whatever their size: the best match of the two lined up any way, as a share of a perfect one
 * (normalized cross-correlation, found with FFTs). Rows of a Float64Array each. */
export function shape_alike(waves) {
  const n = waves.length, out = Array.from({ length: n }, (_, i) => { const r = new Float64Array(n); r[i] = 1; return r; });
  const parts = waves.map((w) => (w !== null ? [window(w[0], w[1]), Number(w[1])] : [null, 1.0]));
  const have = parts.filter(([w]) => w !== null);
  if (have.length < 2) return out;
  const longest = Math.max(...have.map(([w, fs]) => w.length / fs));
  const dt = Math.max(1 / Math.max(...have.map(([, fs]) => fs)), longest / MAX_POINTS);     // all at one rate, not too long
  const even = parts.map(([w, fs]) => {
    if (w === null) return null;
    const t = Float64Array.from(w, (_, i) => i / fs), end = t[t.length - 1] + dt / 2;
    const x = Float64Array.from({ length: Math.max(1, Math.ceil(end / dt)) }, (_, i) => i * dt);
    const e = interp(x, t, w);
    let ss = 0;
    for (let i = 0; i < e.length; i++) ss += e[i] * e[i];
    return ss > 0 ? [e, Math.sqrt(ss)] : null;
  });
  const size = 1 << Math.ceil(Math.log2(2 * Math.max(1, ...even.filter(Boolean).map((x) => x[0].length)) + 1));
  const spectra = even.map((x) => {
    if (x === null) return null;
    const re = new Float64Array(size), im = new Float64Array(size);
    re.set(x[0]);
    fft(re, im);
    return [re, im];
  });
  const re = new Float64Array(size), im = new Float64Array(size);
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (even[i] === null || even[j] === null) continue;
      const [ar, ai] = spectra[i], [br, bi] = spectra[j];
      for (let k = 0; k < size; k++) { re[k] = ar[k] * br[k] + ai[k] * bi[k]; im[k] = ai[k] * br[k] - ar[k] * bi[k]; }
      fft(re, im, true);
      let top = -Infinity;
      for (let k = 0; k < size; k++) if (re[k] > top) top = re[k];
      out[i][j] = out[j][i] = Math.min(1.0, Math.max(0.0, top / (even[i][1] * even[j][1])));
    }
  }
  return out;
}

const corr = (a, b) => {
  const ma = mean(a), mb = mean(b);
  let sab = 0, saa = 0, sbb = 0;
  for (let i = 0; i < a.length; i++) { sab += (a[i] - ma) * (b[i] - mb); saa += (a[i] - ma) ** 2; sbb += (b[i] - mb) ** 2; }
  return sab / Math.sqrt(saa * sbb);
};

/** The stimuli (their measures, objects or null) on a map, by the measures `feats` (and SHAPE,
 * from shape_alike), each counting the same: {X: n places [x, y], share: how much of the
 * differences each direction holds, D: n × n distances, mostly: the measure each direction
 * follows most (it grows right, and up), or SHAPE, or null}. null with fewer than two stimuli,
 * or nothing ticked that tells them apart. */
export function alike_map(meas, feats, shape = null) {
  const n = meas.length;
  if (n < 2) return null;
  const d2 = Array.from({ length: n }, () => new Float64Array(n));
  const column = (f) => meas.map((m) => (m && f in m ? Number(m[f]) : NaN));
  let used = 0;
  for (const f of feats) {
    if (f === SHAPE) {
      if (shape === null) continue;
      let sum = 0;
      for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) if (i !== j) sum += 1 - shape[i][j];
      const avg = sum / (n * (n - 1));
      if (avg > 0) {                             // scaled to count like one measure
        for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) d2[i][j] += 2 * (1 - shape[i][j]) / avg;
        used++;
      }
      continue;
    }
    let v = column(f);
    const ok = v.filter(Number.isFinite);
    if (!ok.length) continue;
    const fill = mean(ok);
    v = v.map((x) => (Number.isFinite(x) ? x : fill));
    const sd = std(v), m = mean(v);
    if (sd > 0) {
      for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) d2[i][j] += ((v[i] - v[j]) / sd) ** 2;
      used++;
    }
  }
  if (!used) return null;
  // −½ J d² J, with J = I − 1/n (double centering)
  const row = d2.map((r) => mean(r)), all = mean(row);
  const B = d2.map((r, i) => Float64Array.from(r, (v, j) => -0.5 * (v - row[i] - row[j] + all)));
  const { values, vectors } = eigh(B);
  const vals = values.map((v) => Math.max(0, v)), k = Math.min(2, n);
  const X = Array.from({ length: n }, (_, i) => [0, 1].map((a) => (a < k ? vectors[a][i] * Math.sqrt(vals[a]) : 0)));
  const total = vals.reduce((s, v) => s + v, 0);
  const share = [0, 1].map((a) => (total > 0 && a < k ? vals[a] / total : 0.0));
  const mostly = [];
  for (let a = 0; a < 2; a++) {
    let best = null, r_best = 0.0;
    for (const f of feats) {
      if (f === SHAPE) continue;
      const v = column(f), rows = v.map((x, i) => i).filter((i) => Number.isFinite(v[i]));
      const vs = rows.map((i) => v[i]), xs = rows.map((i) => X[i][a]);
      if (rows.length > 2 && std(vs) > 0 && std(xs) > 0) {
        const r = corr(vs, xs);
        if (Math.abs(r) > Math.abs(r_best)) { best = f; r_best = r; }
      }
    }
    if (r_best < 0) for (const x of X) x[a] = -x[a];          // that measure grows to the right (and up)
    mostly.push(Math.abs(r_best) > 0.5 ? best : feats.includes(SHAPE) && share[a] > 0 ? SHAPE : null);
  }
  return { X, share, D: d2.map((r) => r.map((v) => Math.sqrt(Math.max(0, v)))), mostly };
}

/** The stimuli joined into groups, the two closest groups first (by their average distance),
 * until there are `groups` of them, or until the closest are farther apart than `close`.
 * Neither: each stimulus its own group. */
export function cut(D, groups = null, close = null) {
  const out = D.map((_, i) => [i]);
  if (groups === null && !close) return out;
  while (out.length > 1 && (groups === null || out.length > groups)) {
    let best = Infinity, pair = [0, 1];
    for (let a = 0; a < out.length; a++) {
      for (let b = a + 1; b < out.length; b++) {
        let sum = 0;
        for (const i of out[a]) for (const j of out[b]) sum += D[i][j];
        const d = sum / (out[a].length * out[b].length);
        if (d < best) { best = d; pair = [a, b]; }
      }
    }
    if (groups === null && best > close) break;
    const [a, b] = pair;
    out[a] = [...out[a], ...out[b]].sort((x, y) => x - y);
    out.splice(b, 1);
  }
  return out;
}
