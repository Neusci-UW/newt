// Analysis (analysis.py), the parts Analysis's pages use so far: reading a trial's stimulus
// from its channel (signatures, and naming them), averages across trials, and finding and
// sorting action potentials. Signatures are arrays where the Python has tuples:
// ['pulse', per train, size, width ms, interval ms], ['wave' | 'burst', Hz, amplitude, offset, shape].
//
// Not yet here: the stimulus fits (fit_stimulus: only Off), repeats, rates and triggered
// averages, and parse_trials.
import { ValueError, Rng, argmax, concat, correlateValid, g, gradient, interp, linspace, mean, median, moving_average,
  nan_to_num, percentile, repr, runs, spectrum, std, eigh } from './num.js';
import { best_prefix, parse_quantity, same_kind } from './units.js';

export const POLARITIES = ['negative', 'positive', 'either'];

/** Python's round(): halves go to the even number. */
export const pyround = (x) => (Math.abs(x % 1) === 0.5 ? 2 * Math.round(x / 2) : Math.round(x));

/** Robust noise SD: median absolute deviation / 0.6745. */
export function noise_sd(y) {
  if (!y.length) return 0.0;
  const m = median(y), d = new Float64Array(y.length);
  for (let i = 0; i < y.length; i++) d[i] = Math.abs(y[i] - m);
  return median(d) / 0.6745;
}

/** Noise SD from the sample-to-sample steps: a slow wave or a long step, which spread the
 * samples themselves, leave it alone. */
export function step_noise(y) {
  if (y.length < 2) return 0.0;
  const steps = new Float64Array(y.length - 1);
  for (let i = 0; i < steps.length; i++) steps[i] = y[i + 1] - y[i];
  const m = median(steps);
  for (let i = 0; i < steps.length; i++) steps[i] = Math.abs(steps[i] - m);
  return median(steps) / 0.6745 / Math.SQRT2;
}

// -- comparing signals ---------------------------------------------------------------------
/** Moving average over `ms` (0 = none). */
export function smooth(y, fs, ms) {
  const n = pyround(ms / 1000 * fs);
  return n <= 1 ? Float64Array.from(y) : moving_average(y, n);
}

/** dV/dt (order 1) or d²V/dt² (order 2), per second. Differentiating amplifies noise, so the
 * trace can be smoothed first (and again between the two). */
export function derivative(y, fs, order = 1, smooth_ms = 0.0) {
  let d = smooth(y, fs, smooth_ms);
  for (let k = 0; k < order; k++) d = smooth(gradient(d, 1.0 / fs), fs, smooth_ms);
  return d;
}

/** Across trials (the rows; NaN, or past a row's end, where a trial has no value): [mean, SD,
 * SEM, n] at each point. SD is the sample SD (n − 1); SEM = SD / √n; both NaN where n < 2. */
export function mean_spread(rows) {
  const len = Math.max(0, ...rows.map((r) => r.length));
  const avg = new Float64Array(len), sd = new Float64Array(len), sem = new Float64Array(len), n = new Float64Array(len);
  for (const r of rows) for (let j = 0; j < r.length; j++) { const v = r[j]; if (v === v) { n[j]++; avg[j] += v; } }
  for (let j = 0; j < len; j++) avg[j] = n[j] ? avg[j] / n[j] : NaN;
  for (const r of rows) for (let j = 0; j < r.length; j++) { const v = r[j]; if (v === v) sd[j] += (v - avg[j]) * (v - avg[j]); }
  for (let j = 0; j < len; j++) {
    sd[j] = n[j] >= 2 ? Math.sqrt(sd[j] / (n[j] - 1)) : NaN;
    sem[j] = n[j] >= 2 ? sd[j] / Math.sqrt(n[j]) : NaN;
  }
  return [avg, sd, sem, n];
}

/** The trace averaged in bins bin_ms long, each bin's average held across it (steps), so it
 * keeps its length and timing. Missing samples are left out of their bin. 0 (or under two
 * samples): the trace as it is. */
export function bin_average(y, fs, bin_ms) {
  const n = pyround(bin_ms / 1000 * fs);
  if (n < 2 || y.length < 2) return y;
  const out = new Float64Array(y.length);
  for (let a = 0; a < y.length; a += n) {
    const b = Math.min(y.length, a + n);
    let k = 0, sum = 0;
    for (let i = a; i < b; i++) if (!Number.isNaN(y[i])) { k++; sum += y[i]; }
    out.fill(k ? sum / k : NaN, a, b);
  }
  return out;
}

// -- the stimulus a trial had ------------------------------------------------------------------
const TRIAL_NOTE = /^(?:Trial|Stimulus) \d+(?:\/\d+)?:\s*/;
const is_note = (text) => text.startsWith('Stim: ') || TRIAL_NOTE.test(text);

/** The stimuli a trial's notes say were sent (the app notes each one while recording):
 * "Stim: ..." and "Stimulus n/m: ..." without the number. Distinct, in order. */
export function stimulus_notes(comments) {
  const out = [];
  for (const [, text] of comments) {
    if (text.startsWith('Stim: ')) out.push(text.slice(6).trim());
    else if (TRIAL_NOTE.test(text)) out.push(text.replace(TRIAL_NOTE, '').trim());
  }
  return [...new Set(out)];
}

/** When the stimulus notes were made (s): close to, not exactly at, each stimulus. */
export const note_times = (comments) => comments.filter(([, text]) => is_note(text)).map(([t]) => t);

/** x to n significant figures, or one more where n would be over 2.5% off (1.25, not 1.3). */
export function sig(x, n = 2) {
  const r = Number(x.toPrecision(n));
  return x && Math.abs(r - x) > 0.025 * Math.abs(x) ? Number(x.toPrecision(n + 1)) : r;
}

export const TRAIN_GAP_MS = 100.0;             // pulses closer than this are one stimulus (a train)
export const FITS_ALL = ['Off', 'Known waveform', 'Piecewise linear', 'Smooth', 'Sine', 'Repeat average', 'Harmonics'];
export const FITS = ['Off'];                   // the ones here so far

/** y from its median: [d, |d|, the largest |d|]. */
function swing(y) {
  const med = median(y), n = y.length, d = new Float64Array(n), a = new Float64Array(n);
  let top = 0;
  for (let i = 0; i < n; i++) { d[i] = y[i] - med; a[i] = Math.abs(d[i]); if (a[i] > top) top = a[i]; }
  return [d, a, top];
}

function above_half(a, top) {
  const on = new Uint8Array(a.length);
  for (let i = 0; i < a.length; i++) on[i] = a[i] > 0.5 * top ? 1 : 0;
  return on;
}

/** One stimulus as a stimulus channel shows it: [pulses per train, size, width ms, interval
 * ms]. Pulses under TRAIN_GAP_MS apart make one train. null without pulses. */
export function pulse_signature(y, fs) {
  if (!y.length) return null;
  y = nan_to_num(y);
  const [d, a, top] = swing(y);
  if (top < 10 * Math.max(noise_sd(y), 1e-12)) return null;
  const [starts, ends] = runs(above_half(a, top));
  if (!starts.length) return null;
  const peaks = starts.map((s, k) => d[argmax(a, s, ends[k])]);
  const widths = starts.map((s, k) => (ends[k] - s) / fs * 1000);
  const gaps = starts.slice(1).map((s, k) => (s - starts[k]) / fs * 1000);
  const inside = gaps.filter((x) => x < TRAIN_GAP_MS);
  const trains = 1 + gaps.length - inside.length;
  return [pyround(starts.length / trains), median(peaks), median(widths), inside.length ? median(inside) : 0.0];
}

/** One frequency's size in x (its DFT, as long as x itself, at bin k). */
function bin_size(x, k) {
  const w = -2 * Math.PI * k / x.length, cw = Math.cos(w), sw = Math.sin(w);
  let c = 1, s = 0, re = 0, im = 0;
  for (let i = 0; i < x.length; i++) {
    re += x[i] * c; im += x[i] * s;
    const t = c * cw - s * sw;
    s = c * sw + s * cw;
    c = t;
  }
  return Math.hypot(re, im);
}

/** The bin (of x's own DFT, so bin k is k × fs / len(x) Hz) where x is largest, past bin 0,
 * moved between bins by a parabola through the peak: what numpy's rfft gives, found with one
 * FFT (a power of two long) and then the few bins around its peak. */
export function peak_bin(x) {
  const n = x.length, bins = Math.floor(n / 2) + 1;
  if (bins <= 2) return 1;
  const { mag, n: N } = spectrum(x);
  const near = argmax(mag, 1) * n / N, seen = new Map();
  const at = (k) => { if (!seen.has(k)) seen.set(k, bin_size(x, k)); return seen.get(k); };
  let best = -1;
  for (let k = Math.max(1, Math.floor(near) - 1); k <= Math.min(bins - 1, Math.ceil(near) + 1); k++) if (best < 0 || at(k) > at(best)) best = k;
  if (best < 1 || best >= bins - 1) return best;
  const a = at(best - 1), b = at(best), c = at(best + 1), den = a - 2 * b + c;
  return den ? best + 0.5 * (a - c) / den : best;
}

/** A stimulus that isn't brief pulses (a sine, a square wave, a long step...): ['wave', main
 * frequency Hz, amplitude, offset, shape]. Amplitude is half the peak-to-peak (2nd to 98th
 * percentile); shape is RMS / amplitude (sine 0.71, square 1, triangle 0.58). null if flat. */
export function wave_signature(y, fs) {
  y = nan_to_num(y);
  if (y.length < 4) return null;
  const [lo, hi] = percentile(y, [2, 98]), amp = (hi - lo) / 2;
  if (!(amp > 0)) return null;
  const mid = (hi + lo) / 2, d = new Float64Array(y.length);
  let sum = 0, ss = 0;
  for (let i = 0; i < y.length; i++) { d[i] = y[i] - mid; sum += d[i]; ss += d[i] * d[i]; }
  const m = sum / y.length, x = new Float64Array(y.length);
  for (let i = 0; i < y.length; i++) x[i] = d[i] - m;
  return ['wave', peak_bin(x) * fs / y.length, amp, mid, Math.sqrt(ss / y.length) / amp];
}

/** Whether a stimulus channel shows more than noise: its biggest swing from where it sits is
 * at least 10 times the noise (from sample-to-sample steps). Each trial is judged on its own. */
export function stimulus_present(y) {
  y = nan_to_num(y);
  if (y.length < 2) return false;
  return swing(y)[2] >= 10 * Math.max(step_noise(y), 1e-12);
}

/** What a channel you've said records the stimulus shows in a trial: pulses on a flat baseline
 * as ['pulse', ...pulse_signature], a wave switched on and off as ['burst', ...], anything
 * else as wave_signature. null when there's no samples, or nothing stands out from the noise. */
export function stimulus_signature(y, fs) {
  y = nan_to_num(y);
  if (!y.length || !stimulus_present(y)) return null;
  const [d, a, top] = swing(y), n = y.length;
  let up = true, down = true, high = 0;
  for (let i = 0; i < n; i++) if (a[i] > 0.5 * top) { high++; if (d[i] > 0) down = false; else up = false; }
  const ends_high = a[0] > 0.5 * top || a[n - 1] > 0.5 * top;
  const one_way = (up || down) && !ends_high, frac = high / n;
  const pulsy = top >= 10 * Math.max(median(a) / 0.6745, 1e-12) && (frac < 0.3 || (one_way && frac < 0.5));
  if (pulsy) {
    const burst = burst_signature(y, fs);
    if (burst !== null) return burst;
    const p = pulse_signature(y, fs);
    if (p !== null) return ['pulse', ...p];
  }
  return wave_signature(y, fs);
}

/** A wave on in bursts, on a flat baseline: ['burst', frequency Hz, amplitude, offset, shape]
 * of the wave while it's on, or null if the channel's pulses don't swing both ways. */
export function burst_signature(y, fs) {
  const [d, a, top] = swing(y);
  const [starts, ends] = runs(above_half(a, top));
  if (starts.length < 4) return null;
  const up = starts.filter((s, k) => d[argmax(a, s, ends[k])] > 0).length / starts.length;
  if (!(up >= 0.25 && up <= 0.75)) return null;
  const apart = starts.slice(1).map((s, k) => s - starts[k]);
  const pad = Math.floor(Math.trunc(median(apart)) / 2);
  const cut = apart.flatMap((x, k) => (x / fs * 1000 >= TRAIN_GAP_MS ? [k] : []));
  const firsts = [starts[0], ...cut.map((k) => starts[k + 1])], lasts = [...cut.map((k) => ends[k]), ends[ends.length - 1]];
  const w = wave_signature(concat(firsts.map((s, k) => y.subarray(Math.max(0, s - pad), Math.min(y.length, lasts[k] + pad)))), fs);
  if (w === null) return null;
  // the bursts' joins blur the spectrum: the frequency is from the swings, two per cycle
  const swings = apart.map((x) => x / fs * 1000).filter((x) => x < TRAIN_GAP_MS);
  return ['burst', swings.length ? 500 / mean(swings) : w[1], ...w.slice(2)];
}

/** Whether two signatures are the same stimulus. Pulses: the same pulses per train, size within
 * 5%, width and interval within 10% or 2 samples. Waves (or bursts): frequency within 3% (or
 * 0.6 Hz), amplitude within 5%, offset within 5% of the amplitude, and the same shape. */
export function same_stimulus(a, b, fs) {
  const near = (x, y, rel, floor) => Math.abs(x - y) <= Math.max(rel * Math.max(Math.abs(x), Math.abs(y)), floor);
  if (typeof a[0] === 'string' || typeof b[0] === 'string') {
    if (a[0] !== b[0]) return false;
    if (a[0] === 'pulse') return same_stimulus(a.slice(1), b.slice(1), fs);
    const [, fa, aa, oa, sa] = a, [, fb, ab, ob, sb] = b;
    return near(fa, fb, 0.03, 0.6) && near(aa, ab, 0.05, 0.0) && Math.abs(oa - ob) <= 0.05 * Math.max(aa, ab) && Math.abs(sa - sb) <= 0.08;
  }
  if (a[0] !== b[0]) return false;
  const sample_ms = 2000.0 / fs;
  return near(a[1], b[1], 0.05, 0.0) && near(a[2], b[2], 0.10, sample_ms) && near(a[3], b[3], 0.10, sample_ms);
}

/** Each trial's signature (a Map, trial: signature or null) replaced by the first one it
 * matches (same_stimulus), so trials with the same stimulus share one key (the same array). */
export function cluster_signatures(sigs, fs) {
  const reps = [], out = new Map();
  for (const [b, s] of sigs) {
    if (s === null) { out.set(b, null); continue; }
    let rep = reps.find((r) => same_stimulus(r, s, fs));
    if (rep === undefined) { reps.push(s); rep = s; }
    out.set(b, rep);
  }
  return out;
}

export function describe_signature(s, unit = 'V') {
  if (s[0] === 'pulse') s = s.slice(1);
  else if (s[0] === 'wave' || s[0] === 'burst') {
    const [what, freq, amp, , shape] = s;
    const kind = Math.abs(shape - 0.707) < 0.06 ? '' : shape > 0.9 ? 'Square ' : Math.abs(shape - 0.577) < 0.05 ? 'Triangle ' : 'Wave ';
    const [v, u] = best_prefix(sig(amp), unit);
    return `${kind}${g(sig(freq))}Hz ${g(sig(v))}${u}${what === 'burst' ? ' bursts' : ''}`;
  }
  // to 0.1 ms: finer than that is a sample's jitter, not a different stimulus
  const n = s[0], width = Math.round(s[2] * 10) / 10, gap = Math.round(s[3] * 10) / 10;
  const [v, u] = best_prefix(sig(s[1]), unit);
  if (n === 1) return `Pulse of ${g(sig(v))} ${u}, ${g(width)} ms`;
  return `Train of ${n} pulses of ${g(sig(v))} ${u}, ${g(width)} ms, every ${g(gap)} ms`;
}

/** Different stimuli that round to the same name get (2), (3)... after it. labels: a Map. */
export function unique_names(labels) {
  const out = new Map(), seen = new Map();
  for (const [k, name] of labels) {
    seen.set(name, (seen.get(name) || 0) + 1);
    out.set(k, seen.get(name) === 1 ? name : `${name} (${seen.get(name)})`);
  }
  return out;
}

/** Trials with the same key together: [[label, trials]], in the order each key first appears,
 * with trials that have no stimulus (key null) last. keys: a Map, trial: key. */
export function group_trials(keys, labels) {
  const groups = new Map();
  for (const [b, k] of keys) { if (!groups.has(k)) groups.set(k, []); groups.get(k).push(b); }
  const order = [...groups.keys()].filter((k) => k !== null);
  const out = order.map((k) => [labels.get(k) ?? 'No stimulus found', groups.get(k)]);
  if (groups.has(null)) out.push(['No stimulus found', groups.get(null)]);
  return out;
}

/** What was sent during a trial, for the fits: here only to be rebuilt by trials.sent(). */
export const Sent = (t, wave, rate, length_s, start_s, repeats) => ({ t, wave, rate, length_s, start_s, repeats });

export function fit_stimulus(y, fs, kind) {
  if (!kind || kind === 'Off') return y;
  throw new ValueError(`The stimulus fit ${repr(kind)} isn't in the JavaScript version yet.`);
}

// -- finding and sorting action potentials ---------------------------------------------------------
/** A threshold as typed: ['sd', 5.0] for "5", "5 SD" or "5 σ"; ['level', value in the trace's
 * `unit`] for "50 mV" or "0.05 V". Throws ValueError with a message. */
export function parse_threshold(text, unit) {
  const t = String(text).trim();
  const m = /^([-+]?(?:\d+\.?\d*|\.\d+))\s*(sds?|σ|x\s*sd|× ?sd)?$/i.exec(t);
  if (m) return ['sd', Math.abs(Number(m[1]))];
  try {
    return ['level', Math.abs(parse_quantity(t, same_kind(unit))[0])];
  } catch (e) {
    throw new ValueError(`Threshold ${repr(t)}: type a number of noise SDs (e.g. 5 SD) or a level`
      + (unit ? ` in ${unit} with any prefix (e.g. 50 m${unit}).` : '.'));
  }
}

/** The trace from its median, turned so that events go up. */
function turned(y, polarity) {
  const med = median(y), out = new Float64Array(y.length);
  for (let i = 0; i < y.length; i++) {
    const d = y[i] - med;
    out[i] = polarity === 'negative' ? -d : polarity === 'positive' ? d : Math.abs(d);
  }
  return out;
}

/** scipy.signal.find_peaks(x, height, distance): the local maxima at least `height` high, the
 * highest kept of any closer than `distance` samples. */
function find_peaks(x, height, distance) {
  const peaks = [], n = x.length;
  for (let i = 1; i < n - 1; i++) {
    if (!(x[i - 1] < x[i])) continue;
    let ahead = i + 1;
    while (ahead < n - 1 && x[ahead] === x[i]) ahead++;
    if (x[ahead] < x[i]) { const at = (i + ahead - 1) >> 1; if (x[at] >= height) peaks.push(at); i = ahead; }
  }
  const order = peaks.map((_, k) => k).sort((a, b) => x[peaks[a]] - x[peaks[b]]), keep = new Uint8Array(peaks.length).fill(1);
  for (let q = order.length - 1; q >= 0; q--) {
    const j = order[q];
    if (!keep[j]) continue;
    for (let k = j - 1; k >= 0 && peaks[j] - peaks[k] < distance; k--) keep[k] = 0;
    for (let k = j + 1; k < peaks.length && peaks[k] - peaks[j] < distance; k++) keep[k] = 0;
  }
  return peaks.filter((_, k) => keep[k]);
}

/** [threshold, note] from the sizes of every peak in `traces`: two Gaussians fitted to
 * log(peak size) by EM; the threshold is where the bigger one (the spikes) becomes the more
 * likely. [null, why] if the sizes don't form two groups. */
export function bimodal_level(traces, fs, polarity = 'negative', dead_ms = 1.0) {
  const dist = Math.max(1, pyround(dead_ms / 1000 * fs)), sizes = [];
  for (const y of traces) {
    const s = turned(y, polarity);
    for (const i of find_peaks(s, noise_sd(y), dist)) if (s[i] > 0) sizes.push(Math.log(s[i]));
  }
  if (sizes.length < 30) return [null, 'Too few peaks to see two groups'];
  const x = Float64Array.from(sizes), n = x.length, half = std(x) / 2 + 1e-6;
  let mu = percentile(x, [30, 99.5]), sd = [half, half], w = [0.95, 0.05];     // spikes are the rare, big ones
  const r = [new Float64Array(n), new Float64Array(n)];
  const dens = (k, v) => w[k] / sd[k] * Math.exp(-0.5 * ((v - mu[k]) / sd[k]) ** 2);
  for (let it = 0; it < 300; it++) {
    for (let i = 0; i < n; i++) {
      const p0 = dens(0, x[i]), p1 = dens(1, x[i]), tot = Math.max((p0 + p1) / Math.sqrt(2 * Math.PI), 1e-300) * Math.sqrt(2 * Math.PI);
      r[0][i] = p0 / tot; r[1][i] = p1 / tot;
    }
    const nk = r.map((rk) => rk.reduce((s, v) => s + v, 0) + 1e-12);
    const next = r.map((rk, k) => { let s = 0; for (let i = 0; i < n; i++) s += rk[i] * x[i]; return s / nk[k]; });
    sd = r.map((rk, k) => { let s = 0; for (let i = 0; i < n; i++) s += rk[i] * (x[i] - next[k]) ** 2; return Math.sqrt(s / nk[k]) + 1e-3; });
    w = nk.map((v) => v / (nk[0] + nk[1]));
    const settled = next.every((v, k) => Math.abs(v - mu[k]) <= 1e-6 + 1e-5 * Math.abs(mu[k]));
    mu = next;
    if (settled) break;
  }
  const lo = mu[0] <= mu[1] ? 0 : 1, hi = 1 - lo;
  const separation = Math.SQRT2 * Math.abs(mu[hi] - mu[lo]) / Math.sqrt(sd[lo] ** 2 + sd[hi] ** 2);      // Ashman's D
  const n_big = pyround(w[hi] * n);
  if (separation < 2 || n_big < 5) {
    return [null, `The peak sizes don't form two clear groups (separation ${separation.toFixed(1)}, needs 2)`];
  }
  const grid = linspace(mu[lo], mu[hi], 2000);
  let cross = grid[0];
  for (const v of grid) if (dens(hi, v) >= dens(lo, v)) { cross = v; break; }
  return [Math.exp(cross), `Bimodal: ${n_big} big peaks apart from ${n - n_big} small ones (separation ${separation.toFixed(1)})`];
}

/** Sample indices of events: where y − median(y) goes past `level` (> 0) in the `polarity`
 * direction, each marked at its peak within the dead time. With `biphasic` (a fraction), an
 * event must also go the other way by at least biphasic × level, and by 3 noise SDs, within
 * biphasic_ms of its peak. */
export function detect(y, fs, level, polarity = 'negative', dead_ms = 1.0, biphasic = null, biphasic_ms = 1.0) {
  const n = y.length;
  if (!n || !(level > 0)) return [];
  const med = median(y), s = turned(y, polarity);
  const dead = Math.max(1, pyround(dead_ms / 1000 * fs));
  const other_min = biphasic ? Math.max(biphasic * level, 3 * noise_sd(y)) : 0.0;
  const w = Math.max(1, pyround(biphasic_ms / 1000 * fs));
  const out = [];
  let last = -1e12;
  for (let i = 0; i < n; i++) {
    if (!(s[i] > level) || (i > 0 && s[i - 1] > level)) continue;        // a crossing starts here
    if (i - last < dead) continue;
    const peak = argmax(s, i, Math.min(n, i + dead));
    last = peak;
    if (biphasic) {
      let top = -Infinity, bottom = Infinity;
      for (let j = Math.max(0, peak - w); j < Math.min(n, peak + w + 1); j++) { const d = y[j] - med; if (d > top) top = d; if (d < bottom) bottom = d; }
      if ((y[peak] - med < 0 ? top : -bottom) < other_min) continue;      // the opposite phase's size
    }
    out.push(peak);
  }
  return out;
}

/** [waveforms (a Float32Array each, the baseline taken off), the indices kept]: events too
 * close to the ends are left out. */
export function waveforms(y, idx, fs, pre_ms, post_ms) {
  const pre = pyround(pre_ms / 1000 * fs), post = pyround(post_ms / 1000 * fs);
  const keep = idx.filter((i) => i - pre >= 0 && i + post < y.length), med = keep.length ? median(y) : 0;
  return [keep.map((i) => Float32Array.from(y.subarray(i - pre, i + post + 1), (v) => v - med)), keep];
}

const dist2 = (a, b) => { let s = 0; for (let i = 0; i < a.length; i++) s += (a[i] - b[i]) ** 2; return s; };

/** k-means with k-means++ starts; the best of n_init runs. Returns labels. */
function kmeans(X, k, rng, n_init = 5, iters = 60) {
  const n = X.length, dim = n ? X[0].length : 0;
  let best = null, best_cost = Infinity;
  for (let run = 0; run < n_init; run++) {
    let c = [X[Math.floor(rng.random() * n)]];
    for (let j = 1; j < k; j++) {
      const d2 = X.map((x) => Math.min(...c.map((m) => dist2(x, m)))), total = d2.reduce((s, v) => s + v, 0);
      let pick = Math.floor(rng.random() * n);
      if (total > 0) {
        let at = rng.random() * total;
        pick = n - 1;
        for (let i = 0; i < n; i++) { at -= d2[i]; if (at < 0) { pick = i; break; } }
      }
      c.push(X[pick]);
    }
    const labels = new Int32Array(n);
    for (let it = 0; it < iters; it++) {
      for (let i = 0; i < n; i++) { let at = 0, d = Infinity; for (let j = 0; j < k; j++) { const v = dist2(X[i], c[j]); if (v < d) { d = v; at = j; } } labels[i] = at; }
      const sums = Array.from({ length: k }, () => new Float64Array(dim)), counts = new Int32Array(k);
      for (let i = 0; i < n; i++) { counts[labels[i]]++; for (let q = 0; q < dim; q++) sums[labels[i]][q] += X[i][q]; }
      const next = sums.map((s, j) => (counts[j] ? s.map((v) => v / counts[j]) : c[j]));
      const same = next.every((m, j) => m.every((v, q) => Math.abs(v - c[j][q]) <= 1e-8 + 1e-5 * Math.abs(c[j][q])));
      c = next;
      if (same) break;
    }
    let cost = 0;
    for (let i = 0; i < n; i++) cost += dist2(X[i], c[labels[i]]);
    if (cost < best_cost) { best = labels; best_cost = cost; }
  }
  return best;
}

function silhouette(X, labels) {
  const ks = [...new Set(labels)], n = X.length;
  if (ks.length < 2) return -1.0;
  let total = 0;
  const sum = new Map(), count = new Map();
  for (let i = 0; i < n; i++) {
    for (const k of ks) { sum.set(k, 0); count.set(k, 0); }
    for (let j = 0; j < n; j++) { sum.set(labels[j], sum.get(labels[j]) + Math.sqrt(dist2(X[i], X[j]))); count.set(labels[j], count.get(labels[j]) + 1); }
    const a = sum.get(labels[i]) / Math.max(1, count.get(labels[i]) - 1);
    const b = Math.min(...ks.filter((k) => k !== labels[i]).map((k) => sum.get(k) / count.get(k)));
    total += Math.max(a, b) > 0 ? (b - a) / Math.max(a, b) : 0;
  }
  return total / n;
}

/** Waveforms (rows of w) as points on their first n principal components, and the share of the
 * differences between them that each component holds. */
export function principal_components(w, n = 3) {
  const m = w.length ? w[0].length : 0, avg = new Float64Array(m);
  for (const row of w) for (let j = 0; j < m; j++) avg[j] += row[j] / w.length;
  const cov = Array.from({ length: m }, () => new Float64Array(m)), c = new Float64Array(m);
  for (const row of w) {
    for (let j = 0; j < m; j++) c[j] = row[j] - avg[j];
    for (let p = 0; p < m; p++) { const cp = c[p], r = cov[p]; for (let q = p; q < m; q++) r[q] += cp * c[q]; }
  }
  for (let p = 0; p < m; p++) for (let q = 0; q < p; q++) cov[p][q] = cov[q][p];
  const { values, vectors } = eigh(cov);
  const power = values.map((v) => Math.max(0, v)), total = power.reduce((s, v) => s + v, 0);
  const k = Math.min(n, m);
  const X = w.map((row) => Float64Array.from({ length: k }, (_, a) => { let s = 0; for (let j = 0; j < m; j++) s += (row[j] - avg[j]) * vectors[a][j]; return s; }));
  return [X, power.slice(0, k).map((v) => (total ? v / total : v))];
}

/** Unit label (0 = the smallest unit) for each waveform (rows of w). n_units null picks the
 * number by silhouette score. (Its random picks aren't numpy's, so now and then it can sort a
 * borderline recording differently from the Python.) */
export function sort_spikes(w, n_units = null, max_units = 6, seed = 0) {
  const n = w.length;
  if (n === 0) return new Int32Array(0);
  if (n < 3 || n_units === 1) return new Int32Array(n);
  const rng = new Rng(seed);
  let [X] = principal_components(w);
  // One scale for all three: scaling each to the same spread would blow the weak, mostly-noise
  // components up and split cells on noise.
  const scale = std(X.map((x) => x[0])) || 1.0;
  X = X.map((x) => x.map((v) => v / scale));
  if (n_units === null) {
    const all = Array.from({ length: n }, (_, i) => i), size = Math.min(n, 600);
    for (let i = 0; i < size; i++) { const j = i + Math.floor(rng.random() * (n - i)); [all[i], all[j]] = [all[j], all[i]]; }
    const sub = all.slice(0, size).map((i) => X[i]);          // silhouette is n²; a sample will do
    const good = [];
    for (let k = 2; k <= Math.min(max_units, n - 1); k++) { const s = silhouette(sub, kmeans(sub, k, rng)); if (s >= 0.5) good.push([k, s]); }
    const best = Math.max(...good.map(([, s]) => s));           // below 0.5, call it one unit
    // the fewest units that separate (almost) as well as the best
    n_units = good.length ? Math.min(...good.filter(([, s]) => s >= best - 0.02).map(([k]) => k)) : 1;
  }
  let labels = n_units > 1 ? kmeans(X, Math.min(n_units, n), rng) : new Int32Array(n);
  // A few odd events (two spikes overlapping, an artifact) can get a unit of their own; fold
  // units smaller than 1% (and at least 3) into the nearest real one.
  const small = Math.max(3, Math.trunc(0.01 * n)), counts = [];
  for (const l of labels) counts[l] = (counts[l] || 0) + 1;
  const big = counts.flatMap((c, j) => (c >= small ? [j] : []));
  if (big.length > 0 && big.length < counts.length) {
    const centers = big.map((j) => { const rows = X.filter((_, i) => labels[i] === j); return rows[0].map((_, q) => mean(rows.map((r) => r[q]))); });
    labels = labels.map((l, i) => ((counts[l] || 0) < small ? big[argmax(centers.map((c) => -dist2(X[i], c)))] : l));
  }
  const used = [...new Set(labels)].sort((a, b) => a - b);
  // number units by size, smallest first
  const size = used.map((j) => mean(w.filter((_, i) => labels[i] === j).map((row) => row.reduce((m, v) => Math.max(m, Math.abs(v)), 0))));
  const order = used.map((_, k) => k).sort((a, b) => size[a] - size[b]), rank = new Map();
  order.forEach((k, place) => rank.set(used[k], place));
  return Int32Array.from(labels, (l) => rank.get(l));
}

/** What was found in a set of trials: each event's trial (index into the session's trials),
 * t (s from its trial's start), unit (0-based), amplitude (peak, from the baseline, in trace
 * units) and waveform (waves: a Float32Array each, baseline taken off); wave_t_ms, the time of
 * each waveform sample from the peak; level, the threshold used; duration_s, the time searched. */
export class Events {
  constructor(trial, t, unit, amplitude, waves, wave_t_ms, level, duration_s, notes = []) {
    Object.assign(this, { trial, t, unit, amplitude, waves, wave_t_ms, level, duration_s, notes });
  }

  get n_units() { let m = -1; for (const u of this.unit) if (u > m) m = u; return m + 1; }

  /** Only the events `keep(i)` says to, with trial numbers through `to` (old: new) if given. */
  only(keep, to = null) {
    const idx = [];
    for (let i = 0; i < this.t.length; i++) if (keep(i)) idx.push(i);
    return new Events(Int32Array.from(idx, (i) => (to ? to.get(this.trial[i]) : this.trial[i])), Float64Array.from(idx, (i) => this.t[i]),
      Int32Array.from(idx, (i) => this.unit[i]), Float64Array.from(idx, (i) => this.amplitude[i]), idx.map((i) => this.waves[i]),
      this.wave_t_ms, this.level, this.duration_s, this.notes);
  }

  /** The average waveform of unit u (null if it has no events). */
  mean_wave(u) {
    const rows = this.waves.filter((_, i) => this.unit[i] === u);
    if (!rows.length) return null;
    const out = new Float64Array(rows[0].length);
    for (const r of rows) for (let j = 0; j < out.length; j++) out[j] += r[j] / rows.length;
    return out;
  }

  /** Per unit: count, rate (/s), mean amplitude, and the mean waveform's trough to peak time (ms). */
  summary() {
    const out = [];
    for (let u = 0; u < this.n_units; u++) {
      const avg = this.mean_wave(u), amps = [];
      for (let i = 0; i < this.unit.length; i++) if (this.unit[i] === u) amps.push(this.amplitude[i]);
      let width = NaN;
      if (avg) { const lo = argmax(avg.map((v) => -v)), hi = argmax(avg); width = Math.abs(this.wave_t_ms[Math.max(lo, hi)] - this.wave_t_ms[Math.min(lo, hi)]); }
      out.push({ unit: u + 1, count: amps.length, rate: amps.length / Math.max(this.duration_s, 1e-9), amplitude: mean(amps), width_ms: width });
    }
    return out;
  }
}

/** Detect and sort events in `trials`: [trial index, trace, sample rate] each. The threshold
 * is in noise SDs (the median noise of the trials), or with fixed a level in trace units from
 * the baseline, or with bimodal found from the peak sizes (falling back to `threshold` SDs,
 * with a note). With `memo` (a Map kept between searches) and `keys` (a string per trial,
 * naming what its trace is), each trial's noise and events are kept, so searching again only
 * looks through the new trials; sorting into units is always done over them all.
 * progress(done, total) is called after each trial, and awaited: the engine's other work
 * (the live view's frames) goes on between trials. */
export async function find_events(trials, { threshold = 5.0, fixed = false, bimodal = false, polarity = 'negative',
  dead_ms = 1.0, biphasic = null, biphasic_ms = 1.0, pre_ms = 1.0, post_ms = 2.0, n_units = null, memo = null,
  keys = null, progress = null } = {}) {
  if (!trials.length) throw new ValueError('No trials to search.');
  const fs = trials[0][2];
  if (trials.some((b) => b[2] !== fs)) throw new ValueError('These trials were recorded at different sample rates; search them separately.');
  const notes = [];
  let level = null;
  if (bimodal) {
    let note;
    [level, note] = bimodal_level(trials.map((b) => b[1]), fs, polarity, dead_ms);
    notes.push(note + (level !== null ? '' : `; used ${g(Math.abs(threshold))} noise SDs instead`) + '.');
  }
  memo = memo || new Map();
  keys = keys || trials.map((_, k) => `#${k}:${Math.random()}`);          // nothing to remember
  if (level === null) {
    const noise = trials.map(([, y], k) => {
      if (fixed) return 0.0;
      if (!memo.has('noise ' + keys[k])) memo.set('noise ' + keys[k], noise_sd(y));
      return memo.get('noise ' + keys[k]);
    });
    level = fixed ? Math.abs(threshold) : Math.abs(threshold) * median(noise);
  }
  if (!(level > 0)) throw new ValueError('The threshold is 0: these trials look flat.');
  const how = JSON.stringify([level, polarity, dead_ms, biphasic, biphasic_ms, pre_ms, post_ms]);
  const bi = [], ts = [], amps = [], waves = [];
  for (let k = 0; k < trials.length; k++) {
    const [b, y] = trials[k], at = `events ${keys[k]} ${how}`;
    let found = memo.get(at);
    if (found === undefined) {
      const [w, keep] = waveforms(y, detect(y, fs, level, polarity, dead_ms, biphasic, biphasic_ms), fs, pre_ms, post_ms);
      const med = keep.length ? median(y) : 0;
      found = [keep.map((i) => i / fs), keep.map((i) => y[i] - med), w];
      memo.set(at, found);
    }
    for (let i = 0; i < found[0].length; i++) { bi.push(b); ts.push(found[0][i]); amps.push(found[1][i]); waves.push(found[2][i]); }
    if (progress !== null) await progress(k + 1, trials.length);
  }
  const pre = pyround(pre_ms / 1000 * fs), m = waves.length ? waves[0].length : 0;
  const ev = new Events(Int32Array.from(bi), Float64Array.from(ts), new Int32Array(0), Float64Array.from(amps), waves,
    Float64Array.from({ length: m }, (_, j) => (j - pre) / fs * 1000), level, trials.reduce((s, [, y]) => s + y.length / fs, 0), notes);
  ev.unit = sort_spikes(waves, n_units);
  if (waves.length < 3 && waves.length) ev.notes.push('Too few events to sort into units.');
  return ev;
}

/** after's unit numbers, changed so each unit that looks like one of before's (by its mean
 * waveform) has that one's number: searching more trials sorts the units again, and the same
 * unit should keep its number, and so its color. New units take the numbers left. */
export function match_units(before, after) {
  const len = (ev) => (ev.waves.length ? ev.waves[0].length : 0);
  if (!before.unit.length || !after.unit.length || len(before) !== len(after)) return after.unit;
  const means = (ev) => new Map([...new Set(ev.unit)].filter((u) => u >= 0).sort((a, b) => a - b).map((u) => [u, ev.mean_wave(u)]));
  const old = means(before), fresh = means(after), pairs = [];
  for (const [n, a] of fresh) for (const [o, b] of old) pairs.push([Math.sqrt(dist2(a, b)), n, o]);
  pairs.sort((p, q) => p[0] - q[0] || p[1] - q[1] || p[2] - q[2]);
  const to = new Map(), taken = new Set();
  for (const [, n, o] of pairs) if (!to.has(n) && !taken.has(o)) { to.set(n, o); taken.add(o); }          // closest first
  let free = 0;
  for (const n of fresh.keys()) {
    if (to.has(n)) continue;
    while (taken.has(free)) free++;
    to.set(n, free);
    taken.add(free);
  }
  let out = Int32Array.from(after.unit, (u) => to.get(u) ?? u);
  const used = [...new Set(out)].filter((u) => u !== -1).sort((a, b) => a - b);
  if (used.some((u, k) => u !== k)) out = out.map((u) => (u >= 0 ? used.indexOf(u) : u));       // a unit went: close the gap
  return out;
}

// -- cycles, and where a stimulus that was sent really started (for the DataPad's segments) ------
export const MIN_MATCH = 0.7;                 // how alike a repeat and the template must be (correlation)
export const SEARCH_S = 1.0;                  // a stimulus sent is within this long of its note
export const EARLY_S = 0.1;                   // a stimulus sent starts at most this long before its note

/** Where each full cycle of a repeating stimulus starts and ends: [[start, end]], in samples (a
 * fraction when it falls between two). A cycle starts where the channel rises through its
 * middle level, and it has to swing well past the middle both ways, so noise on the way through
 * doesn't start another. Cycles under half or over twice the usual length (the gap between two
 * bursts) are left out, and so are the unfinished ones at the ends. */
export function cycle_bounds(y) {
  const none = [], n = y.length, finite = [];
  for (let i = 0; i < n; i++) if (Number.isFinite(y[i])) finite.push(y[i]);
  if (n < 4 || !finite.length) return none;
  const [lo, hi] = percentile(finite, [2, 98]);
  const mid = (hi + lo) / 2, swing = (hi - lo) / 4;
  if (swing <= 0) return none;
  const up = [], under = [];              // where it comes up past the middle, and the last sample at or under the middle before
  let last = 0, below = -1, first = true, any_below = -1;
  for (let i = 0; i < n; i++) {
    const v = y[i], side = v > mid + swing ? 1 : (v < mid - swing ? -1 : 0);
    if (side) {
      if ((last === -1 && side === 1) || (first && side === 1 && y[0] <= mid)) { up.push(i); under.push(below); }
      last = side;
      first = false;
    }
    if (v <= mid) { below = i; any_below = i; }
  }
  if (up.length < 2) return none;
  const starts = up.map((_, j) => { const k = under[j] < 0 ? any_below : under[j]; return k + (mid - y[k]) / (y[k + 1] - y[k]); });
  const length = starts.slice(1).map((s, j) => s - starts[j]);
  const usual = median(length);
  // noise crosses too, but a stimulus's cycles are fast enough to see and each like the last
  if (usual < 8 || median(length.slice(1).map((v, j) => Math.abs(v - length[j]))) > 0.2 * usual) return none;
  const out = [];
  length.forEach((len, j) => { if (len > usual / 2 && len < usual * 2) out.push([starts[j], starts[j + 1]]); });
  return out;
}

/** Where a stimulus that was sent is on the trace that recorded it: [first sample, size,
 * offset], with only its timing and size fitted. null if it isn't there. It's looked for within
 * SEARCH_S of its note, or with `within`, starting between those times (s). */
export function line_up(y, fs, sent, within = null) {
  const wave = sent.wave, rate = sent.rate, m = Math.trunc(wave.length / rate * fs), n = y.length;
  const w = interp(Float64Array.from({ length: m }, (_, i) => i / fs), Float64Array.from(wave, (_, i) => i / rate), wave);
  let w_lo = Infinity, w_hi = -Infinity;
  for (let i = 0; i < m; i++) { if (w[i] < w_lo) w_lo = w[i]; if (w[i] > w_hi) w_hi = w[i]; }
  if (m < 4 || n < 4 || w_hi === w_lo) return null;
  const my = mean(y), mw = mean(w);
  const padded = new Float64Array(n + 2 * (m - 1));            // every lag, the ends hanging off included
  for (let i = 0; i < n; i++) padded[m - 1 + i] = y[i] - my;
  const scores = correlateValid(padded, Float64Array.from(w, (v) => v - mw));
  let at = null, best = -Infinity;
  for (let k = 0; k < scores.length; k++) {
    const lag = k - (m - 1), t = lag / fs;
    const near = within === null ? Math.abs(t - sent.t) <= SEARCH_S : (t >= within[0] && t <= within[1]);
    if (near && scores[k] > best) { best = scores[k]; at = lag; }
  }
  if (at === null) return null;
  const i = Math.max(0, at), j = Math.min(n, at + m), c = j - i;
  if (c < 4) return null;
  let sx = 0, sy = 0, p_lo = Infinity, p_hi = -Infinity, y_lo = Infinity, y_hi = -Infinity;
  for (let k = 0; k < c; k++) {
    const a = w[i - at + k], b = y[i + k];
    sx += a; sy += b;
    if (a < p_lo) p_lo = a; if (a > p_hi) p_hi = a; if (b < y_lo) y_lo = b; if (b > y_hi) y_hi = b;
  }
  if (p_hi === p_lo || y_hi === y_lo) return null;
  const mx = sx / c, myy = sy / c;
  let sxx = 0, syy = 0, sxy = 0;
  for (let k = 0; k < c; k++) { const a = w[i - at + k] - mx, b = y[i + k] - myy; sxx += a * a; syy += b * b; sxy += a * b; }
  if (!(sxy / Math.sqrt(sxx * syy) >= MIN_MATCH)) return null;
  const size = sxy / sxx;
  return [at, size, myy - size * mx];
}

/** Where a stimulus sent really starts on the trace that recorded it (s), or null if it isn't
 * found there. Its note is written as it goes out, so it starts near the note, mostly after:
 * it's looked for from EARLY_S before the note to SEARCH_S after, and not past the next
 * stimulus's note, so a repeat sent soon after (or a bigger one) isn't taken for it. */
export function sent_onset(y, fs, sent, next_note = null) {
  const lo = sent.t - EARLY_S;
  const hi = next_note === null ? sent.t + SEARCH_S : Math.min(sent.t + SEARCH_S, next_note - EARLY_S);
  if (hi < lo) return null;
  const a = Math.max(0, Math.floor(lo * fs));
  const b = Math.min(y.length, Math.ceil(hi * fs) + Math.trunc(sent.wave.length / sent.rate * fs) + 1);
  const got = line_up(y.subarray(a, Math.max(a, b)), fs, sent, [lo - a / fs, hi - a / fs]);
  return got === null ? null : (a + got[0]) / fs;
}
