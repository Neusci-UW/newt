// Protocols (protocols.py). So far, the part that turns each stimulus sent into a window of
// the recording: finding where the stimulus really started (the backend's own start, or the
// sent waveform matched against the recorded stimulus channel) and cutting the recording
// around it. Designing protocols (variables, orders, checks) is still to come here.
import { RingBuffer } from './ringbuffer.js';
import { correlateValid, median } from './num.js';

export const MATCH_THRESHOLD = 0.6;     // how closely the recorded stimulus must match the one sent (0–1)
export const SEND_MARGIN_S = 0.03;      // when a stimulus was sent is known to within a read of the input, and this much more
export const LAGS_KEPT = 9;             // the stimuli found whose send-to-start time lines up the ones that can't be

/** A protocol's settings (so far: those the capture reads). */
export function Protocol(o = {}) {
  return { name: 'Protocol', repeats: 3, order: 'blocked', gap_s: 2.0, rest_s: null,
    before_ms: 0.0,        // recording kept outside each stimulus, before and after it: none
    after_ms: 0.0,
    measure: 'p2p', measure_from_ms: 2.0, measure_to_ms: 15.0, measure_channel: '', ...o };
}

/** One trial of a protocol: n is 1-based, in the order they run. */
export const Trial = (n, rep, ia, ib, a, b) => ({ n, rep, ia, ib, a, b });

// ---------------------------------------------------------------- finding the stimulus
/** The sent waveform as the input would record it, with 0 V before and after it (so a
 * stimulus that starts straight away still has an edge to find). Returns [template, samples
 * of padding before the waveform]. */
export function template(wave, out_rate, in_rate, pad_s = 0.02) {
  const n = Math.ceil(wave.length / out_rate * in_rate - 1e-9);
  const pad = Math.max(1, Math.round(pad_s * in_rate));
  const out = new Float64Array(pad + n + pad);
  // zero-order hold: what the output really does between its samples
  for (let i = 0; i < n; i++) out[pad + i] = wave[Math.min(Math.trunc(i / in_rate * out_rate + 1e-9), wave.length - 1)];
  return [out, pad];
}

/** Where `tpl` best matches inside `x`: [index of the template's start, match 0–1].
 * Normalized cross-correlation, so it doesn't matter how strongly the stimulus was recorded,
 * or whether the input has an offset. */
export function find_stimulus(x, tpl) {
  const m = tpl.length, n = x.length;
  if (n < m || m < 2) return [0, 0.0];
  let mean = 0;
  for (let i = 0; i < m; i++) mean += tpl[i];
  mean /= m;
  const t = new Float64Array(m);
  let tn = 0;
  for (let i = 0; i < m; i++) { t[i] = tpl[i] - mean; tn += t[i] * t[i]; }
  tn = Math.sqrt(tn);
  if (tn === 0) return [0, 0.0];
  const num = correlateValid(x, t);
  const c1 = new Float64Array(n + 1), c2 = new Float64Array(n + 1);
  for (let i = 0; i < n; i++) { c1[i + 1] = c1[i] + x[i]; c2[i + 1] = c2[i] + x[i] * x[i]; }
  let best = 0, at = 0;
  const floor = 1e-12 * Math.max(1.0, tn);
  for (let k = 0; k < num.length; k++) {
    const s1 = c1[k + m] - c1[k], s2 = c2[k + m] - c2[k];
    const den = Math.sqrt(Math.max(s2 - s1 * s1 / m, 0.0)) * tn;
    const ncc = den > floor ? num[k] / den : 0.0;
    if (k === 0 || ncc > best) { best = ncc; at = k; }
  }
  return [at, best];
}

/** The window from `before_ms` before `t0` to `after_ms` after it, from every channel: [time
 * in ms relative to t0, a copy of each row]. null if the data doesn't cover it. */
export function cut(t, data, t0, before_ms, after_ms, rate) {
  const i0 = Math.round((t0 - t[0]) * rate);
  const lo = i0 - Math.round(before_ms / 1000.0 * rate);
  const hi = i0 + Math.round(after_ms / 1000.0 * rate) + 1;
  if (lo < 0 || hi > t.length) return null;
  const t_ms = new Float64Array(hi - lo);
  for (let i = 0; i < t_ms.length; i++) t_ms[i] = (lo - i0 + i) / rate * 1000.0;
  return [t_ms, data.map((row) => row.slice(lo, hi))];
}

// ---------------------------------------------------------------- capturing trials
/** What became of one stimulus sent: `raw` is what's saved as a trial (volts: the whole
 * stimulus and Before/After), `raw_before_s` where the stimulus's time 0 is in it. */
const Result = (trial, found, o = {}) => ({ trial, found, match: 0.0, t0: NaN, t_ms: null, data: null, use: true,
  raw: null, raw_before_s: 0.0, known: false, ...o });

/** Keeps the last few seconds of the recording and turns each sent stimulus into a Result
 * once the data after it has arrived.
 *
 * Each stimulus is looked for between when it was sent and when the next one was: the next
 * is only sent once this one has finished, so it must be in between, however slow the
 * computer was. Looking any further could find the next trial's stimulus instead, which
 * matches just as well when only its size differs. */
export class Capture {
  /** `known`: a function giving the stream times (s) at which the waveforms sent began, in
   * the order sent, when the backend knows them exactly (the simulated one does). Each
   * stimulus is then lined up on its own, instead of looked for on `monitor_row`. */
  constructor(rate, monitor_row, to_units, keep_s, read_s = 0.05, known = null) {
    this.known = known;
    // Before and After count from the ends of what was sent, instead of from its time 0.
    this.after_from_end = false;
    this._began_last = -Infinity;          // the last of those taken by a stimulus
    this.rate = Number(rate);
    // 'When it was sent' is the newest recorded sample at the time, which can be up to one
    // read away from the real moment, either way.
    this.slack = read_s + SEND_MARGIN_S;
    this.monitor_row = monitor_row;
    this.to_units = to_units;              // rows of volts -> display units
    this.keep_s = keep_s;
    this._ring = null;                     // the newest keep_s of every channel
    this.pending = [];
    this.last_fire = null;                 // stream time of the last stimulus sent
    this.last_dur = 0.0;
    // For the last trial sent (no next one yet): how long after sending to look for it.
    this.SEARCH_AFTER_S = 0.25;
    // how long after being sent the stimuli found really started
    this.lags = [];
  }

  get t() { return this._ring ? this._ring.t : new Float64Array(0); }
  get data() { return this._ring ? this._ring.y : null; }
  get latest() { const t = this.t; return t.length ? t[t.length - 1] : 0.0; }

  add(t, data) {
    if (this._ring === null || this._ring.n !== data.length) {
      this._ring = new RingBuffer(data.length, Math.trunc(this.keep_s * this.rate));
    }
    this._ring.append(t, data);
  }

  /** A stimulus went out `late_s` before now: it's looked for from then, not from the newest sample. */
  sent(trial, wave, out_rate, delay_ms, late_s = 0.0) {
    const [tpl, pad] = template(wave, out_rate, this.rate);
    const at = this.latest - Math.max(0.0, late_s);
    const prev = this.pending[this.pending.length - 1];
    if (prev && prev.t_next === null) prev.t_next = at;
    this.pending.push({ trial, t_fire: at, tpl, pad, delay_s: delay_ms / 1000.0, dur_s: wave.length / out_rate,
      t_next: null, began: null, lag: null, any: tpl.some((v) => v !== 0) });
    this.last_fire = at;
    this.last_dur = wave.length / out_rate;
  }

  /** True once the recording itself has moved on far enough since the last stimulus. */
  can_send(gap_s) {
    if (this.last_fire === null) return true;
    return this.latest - this.last_fire >= Math.max(0.8 * gap_s, this.last_dur + 2 * this.slack + 0.05);
  }

  /** Where the stimulus can start (stream time, s). */
  _span(pd) {
    const lo = pd.t_fire - this.slack;
    const hi = pd.t_next !== null ? pd.t_next - this.slack : pd.t_fire + this.SEARCH_AFTER_S;
    return [lo, Math.max(hi, lo + 0.01)];
  }

  /** Results for sent stimuli whose data has all arrived (or all of them, when `force`). */
  resolve(p, force = false) {
    const done = [], keep = [];
    for (const pd of this.pending) {
      const ready = this._span(pd)[1] + pd.dur_s + p.after_ms / 1000.0 + 0.05;
      if (this.latest >= ready || force) { done.push(this._result(pd, p)); continue; }
      // Sooner, once it's found and the end of what's kept is in (only once the data reaches
      // past the latest it could have started, by a couple of reads).
      const early = pd.t_fire + pd.dur_s + p.after_ms / 1000.0 + 2 * this.slack + 0.05;
      if (this.latest >= early && this.pending.length === 1) {
        const r = this._result(pd, p);
        const end = r.found ? r.t0 + this._after_s(pd, p) : null;
        if (end !== null && this.latest >= end + 1.0 / this.rate) { done.push(r); continue; }
      }
      keep.push(pd);
    }
    this.pending = keep;
    return done;
  }

  _result(pd, p) {
    const t = this.t, data = this.data;
    if (data === null || !t.length) return Result(pd.trial, false);
    const [s_lo, s_hi] = this._span(pd);
    const began = this._began(pd);
    let t0, match;
    if (began !== null) {
      t0 = began + pd.delay_s;
      match = 1.0;
    } else {
      const lo = Math.max(0, Math.trunc((s_lo - t[0]) * this.rate) - pd.pad);
      const hi = Math.min(t.length, Math.trunc((s_hi + pd.dur_s - t[0]) * this.rate) + pd.pad + 1);
      let k;
      [k, match] = find_stimulus(data[this.monitor_row].subarray(lo, hi), pd.tpl);
      if (match < MATCH_THRESHOLD) {
        // not lined up: still keep the window, from when it was sent and as late as the ones
        // found started after theirs (the middle of the last few), so nothing is lost
        const [raw, before_s] = this._saved(pd, p, pd.t_fire + pd.delay_s + this.typical_lag());
        return Result(pd.trial, false, { match, raw, raw_before_s: before_s });
      }
      t0 = t[lo + k + pd.pad] + pd.delay_s;
      if (pd.lag === null) {                  // once a stimulus (this can run again for it)
        pd.lag = Math.min(Math.max(t0 - pd.delay_s - pd.t_fire, -this.slack), 0.5);
        this.lags = [...this.lags, pd.lag].slice(-LAGS_KEPT);
      }
    }
    const got = this.after_from_end          // the whole stimulus, as saved: leading baseline to last sample
      ? cut(t, data, t0, pd.delay_s * 1000.0 + p.before_ms, this._after_s(pd, p) * 1000.0, this.rate)
      : cut(t, data, t0, p.before_ms, p.after_ms, this.rate);
    if (got === null) return Result(pd.trial, false, { match, t0 });
    const [saved, before_s] = this._saved(pd, p, t0);
    return Result(pd.trial, true, { match, t0, t_ms: got[0], data: this.to_units(got[1]), raw: saved,
      raw_before_s: before_s, known: began !== null });
  }

  /** The middle of the last few found stimuli's send-to-start times (0 before any is found). */
  typical_lag() { return this.lags.length ? median(this.lags) : 0.0; }

  /** Where the backend says pd's waveform began in the stream, or null: the first it gives
   * after the one the stimulus before took, between when this one was sent and when the next
   * was. (null too for one that's all 0 V: nothing went out.) */
  _began(pd) {
    if (this.known === null || !pd.any) return null;
    if (pd.began === null) {
      const lo = this._span(pd)[0];
      const hi = Math.min(pd.t_next !== null ? pd.t_next : pd.t_fire + this.SEARCH_AFTER_S, this.latest);
      const got = this.known().filter((t) => t > this._began_last && lo <= t && t < hi);
      if (got.length) pd.began = this._began_last = got[0];
    }
    return pd.began;
  }

  /** How long after the stimulus's time 0 is kept: to its last sample and, with
   * after_from_end, After more; else After from time 0, if that reaches further. */
  _after_s(pd, p) {
    const tail = pd.dur_s - pd.delay_s;
    return this.after_from_end ? tail + p.after_ms / 1000.0 : Math.max(p.after_ms / 1000.0, tail);
  }

  /** What's kept of one trial ([rows of raw volts, where t0 is in it]): the whole stimulus
   * sent, from its first sample (leading baselines too) to its last, with Before more ahead
   * of it and After more past it (after_from_end), or else widened to Before and After from
   * its time 0 if those reach further. As much of that as was recorded. */
  _saved(pd, p, t0) {
    const t = this.t, data = this.data;
    const before_ms = this.after_from_end ? pd.delay_s * 1000.0 + p.before_ms : Math.max(p.before_ms, pd.delay_s * 1000.0);
    const after_ms = this._after_s(pd, p) * 1000.0;
    if (data === null || !t.length) return [null, 0.0];
    const i0 = Math.round((t0 - t[0]) * this.rate);
    const lo = Math.max(0, i0 - Math.round(before_ms / 1000.0 * this.rate));
    const hi = Math.min(t.length, i0 + Math.round(after_ms / 1000.0 * this.rate) + 1);
    if (hi - lo < 2 || !(lo <= i0 && i0 < t.length)) return [null, 0.0];
    return [data.map((row) => row.slice(lo, hi)), (i0 - lo) / this.rate];
  }
}
