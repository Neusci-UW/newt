// DataPad measurements (datapad.py): numbers measured from a time window of a trace. Each
// takes the window's samples y (and their times t, in seconds from the trial's start) and
// returns one number. Units follow the trace's unit u.
//
// Not yet here: "fit" (a curve fitted through the window: NaN), and the DataPad itself.
import { peak_bin } from './analysis.js';
import { gradient, median, searchsorted } from './num.js';

// key: [label, unit from the trace's unit u, help]
export const MEASUREMENTS = {
  mean: ['Mean', '{u}', 'Average value'],
  max: ['Maximum', '{u}', 'Largest value'],
  min: ['Minimum', '{u}', 'Smallest value'],
  p2p: ['Peak-to-peak', '{u}', 'Maximum − minimum'],
  amp: ['Peak amplitude (from window start)', '{u}', "Largest departure from the value at the window's start (signed). The start is one sample, so noise is in it"],
  sd: ['SD', '{u}', 'Standard deviation of the samples'],
  rms: ['RMS', '{u}', 'Root mean square'],
  area: ['Sum', '{u}·ms', 'The trace summed over the window, each sample times its ms: the area under the curve (from zero)'],
  absarea: ['Absolute sum', '{u}·ms', '|trace| summed over the window, each sample times its ms: the area between the curve and zero'],
  slope: ['Slope', '{u}/ms', 'Straight-line fit: the change per ms (mV/ms is V/s)'],
  tmax: ['Time of maximum', 'ms', "Time of the largest value, from the trial's start (measured by phase: from each cycle's start)"],
  tmin: ['Time of minimum', 'ms', "Time of the smallest value, from the trial's start (measured by phase: from each cycle's start)"],
  when: ['Time to reach value', 'ms', "Time from the window's start until the trace reaches the value you give "
    + "(a number, or a formula of the columns to its left: 0.63 * V_max). Noise can't set it off early: like a Schmitt "
    + 'trigger, it waits until the trace is well past the value'],
  rise: ['Max rate of rise', '{u}/ms', 'Largest rate of change (dV/dt on a voltage channel), sample to sample, per ms'],
  fall: ['Max rate of fall', '{u}/ms', 'Most negative rate of change (dV/dt on a voltage channel), sample to sample, per ms'],
  freq: ['Dominant frequency', 'Hz', 'Frequency of the largest peak in the spectrum'],
  value: ['Value', '{u}', 'The value at a point (a window of one moment: its sample)'],
  start: ['Value at start', '{u}', 'The first sample in the window'],
  end: ['Value at end', '{u}', 'The last sample in the window'],
  spikes: ['Spike count', '', 'The action potentials found, in the window'],
  rate: ['Spike rate', 'spikes/s', 'The firing rate: spike count ÷ window length'],
  fit: ['Fit', '{u}', "A curve fitted through the window's samples (the models of Single Plot's Fit), and one of its numbers"],
};
export const SPIKE_KEYS = ['spikes', 'rate'];
export const TIME_KEYS = ['tmax', 'tmin'];          // measurements that are a moment in the trial (ms)
export const NOT_HERE = ['fit'];                    // not in the JavaScript version yet

export const unit_of = (key, u) => MEASUREMENTS[key][1].replace('{u}', u);

/** [slope, intercept] of the straight line through y(t) by least squares. */
function line(t, y) {
  const n = y.length;
  let st = 0, sy = 0;
  for (let i = 0; i < n; i++) { st += t[i]; sy += y[i]; }
  const mt = st / n, my = sy / n;
  let stt = 0, sty = 0;
  for (let i = 0; i < n; i++) { stt += (t[i] - mt) ** 2; sty += (t[i] - mt) * (y[i] - my); }
  const slope = sty / stt;
  return [slope, my - slope * mt];
}

/** One measurement of the samples y at times t (s). spike_times: the spikes' times (s, same
 * clock as t) for the spike measurements; NaN without them. value: the level "when" times the
 * trace to (in the trace's unit). */
export function measure(key, t, y, fs, spike_times = null, value = null) {
  if (!(key in MEASUREMENTS)) throw new Error(`No measurement called ${key}`);
  if (SPIKE_KEYS.includes(key)) {
    if (spike_times === null || !t.length) return NaN;
    let n = 0;
    for (const s of spike_times) if (s >= t[0] && s <= t[t.length - 1]) n++;
    return key === 'spikes' ? n : n / Math.max(t[t.length - 1] - t[0] + 1 / fs, 1e-12);
  }
  let whole = true;
  for (let i = 0; i < y.length; i++) if (!Number.isFinite(y[i])) { whole = false; break; }
  if (!whole) {
    const keep = [];
    for (let i = 0; i < y.length; i++) if (Number.isFinite(y[i])) keep.push(i);
    y = Float64Array.from(keep, (i) => y[i]);
    t = Float64Array.from(keep, (i) => t[i]);
  }
  const n = y.length;
  if (!n) return NaN;
  let mn = Infinity, mx = -Infinity, at_mn = 0, at_mx = 0, sum = 0, ss = 0;
  for (let i = 0; i < n; i++) { const v = y[i]; if (v < mn) { mn = v; at_mn = i; } if (v > mx) { mx = v; at_mx = i; } sum += v; ss += v * v; }
  const avg = sum / n;
  if (key === 'mean') return avg;
  if (key === 'max') return mx;
  if (key === 'min') return mn;
  if (key === 'p2p') return mx - mn;
  if (key === 'amp') return Math.abs(mx - y[0]) >= Math.abs(mn - y[0]) && !(Math.abs(mn - y[0]) === Math.abs(mx - y[0]) && at_mn < at_mx) ? mx - y[0] : mn - y[0];
  if (key === 'sd') {
    if (n < 2) return NaN;
    let d2 = 0;
    for (let i = 0; i < n; i++) d2 += (y[i] - avg) ** 2;
    return Math.sqrt(d2 / (n - 1));
  }
  if (key === 'rms') return Math.sqrt(ss / n);
  if (key === 'area' || key === 'absarea') {
    if (n < 2) return 0.0;
    const f = key === 'area' ? (v) => v : Math.abs;
    let area = 0;
    for (let i = 1; i < n; i++) area += (f(y[i]) + f(y[i - 1])) / 2 * (t[i] - t[i - 1]);
    return area * 1000;                               // t is in s; the area is per ms
  }
  if (key === 'slope') return n > 1 ? line(t, y)[0] / 1000 : NaN;
  if (key === 'tmax') return t[at_mx] * 1000;
  if (key === 'tmin') return t[at_mn] * 1000;
  if (key === 'when') return when(t, y, value) * 1000;
  if (key === 'rise' || key === 'fall') {
    if (n < 2) return NaN;
    const d = gradient(y, 1000 / fs);                   // per ms
    let best = d[0];
    for (let i = 1; i < n; i++) if (key === 'rise' ? d[i] > best : d[i] < best) best = d[i];
    return best;
  }
  if (key === 'freq') {
    if (n < 4) return NaN;
    return peak_bin(Float64Array.from(y, (v) => v - avg)) * fs / n;
  }
  if (key === 'fit') return NaN;
  if (key === 'start' || key === 'value') return y[0];
  return y[n - 1];                                      // end
}

/** The time (s) from the first sample until y reaches value, found as a Schmitt trigger finds
 * it, so noise can't set it off early: it counts once y is past value by a band of 3× the
 * noise (worked out from the sample-to-sample steps), and the crossing is where a line fitted
 * through the samples since y was last short of value by the band meets value. NaN if it never
 * gets past, or there is no value. */
export function when(t, y, value) {
  if (value === null || value === undefined || !Number.isFinite(value) || y.length < 2) return NaN;
  const start = median(y.subarray(0, Math.max(1, Math.min(Math.floor(y.length / 20), 25))));
  const side = Math.sign(value - start);
  if (side === 0) return 0.0;
  const d = Float64Array.from(y, (v) => side * (v - value));            // below 0 short of the value, above 0 past it
  const steps = new Float64Array(y.length - 1);
  for (let i = 0; i < steps.length; i++) steps[i] = Math.abs(y[i + 1] - y[i]);
  const noise = median(steps) / (0.6745 * Math.SQRT2);                  // the steps' MAD, as an SD
  const band = Math.min(3 * noise, 0.5 * Math.abs(value - start));
  let k = -1;
  for (let i = 0; i < d.length; i++) if (d[i] >= band) { k = i; break; }
  if (k < 0) return NaN;                                // never past it by the band
  if (k === 0) return 0.0;
  let j = 0;
  for (let i = k - 1; i >= 0; i--) if (d[i] <= -band) { j = i; break; }     // armed: the last sample short of it by the band
  let tc = NaN;
  if (k - j >= 2) {
    const ts = Float64Array.from({ length: k - j + 1 }, (_, i) => t[j + i] - t[j]);
    const [slope, at0] = line(ts, y.subarray(j, k + 1));
    if (side * slope > 0) tc = t[j] + (value - at0) / slope;
  }
  if (!Number.isFinite(tc)) tc = t[j] + d[j] / (d[j] - d[k]) * (t[k] - t[j]);       // two samples, or a line going the wrong way
  return Math.min(Math.max(tc, t[j]), t[k]) - t[0];
}

/** The samples of t (sorted, s) from start to end (null: the trial's start/end), as [i0, i1]. */
export function window(t, start, end) {
  const i0 = start === null ? 0 : searchsorted(t, start, 'left');
  const i1 = end === null ? t.length : searchsorted(t, end, 'right');
  return [i0, Math.max(i0, i1)];
}
