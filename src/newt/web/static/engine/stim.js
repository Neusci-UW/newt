// Stimulus shapes for the analog outputs, and how they become a waveform (stim.py).
//
// A Stimulus describes one stimulus; waveform(s, rate) turns it into the voltages written
// to the output, one per output sample. Every waveform ends at 0 V, because the output
// keeps its last value after a stimulus finishes. A stimulus is plain data with the same
// keys as the Python's (so one saved by either reads in both); the functions here take it.
//
// Shapes: pulse, step, ramp, sine, custom and file are the older ones, kept so saved
// settings still describe themselves; "segments" is the one the Stimulator builds: a row of
// parts, left to right, each of whose settings can change from trial to trial ("+0.5" adds
// 0.5 each trial; "0.5, 1, 2" gives each trial its own value).
import { Rng, ValueError, arange, commas, concat, full, g, gSigned, interp, linspace, repr, searchsorted, zeros } from './num.js';

// USB-6003 analog output (NI spec): 2 channels, 16-bit, ±10 V, 5 kS/s.
export const AO_MAX_RATE = 5000.0;
export const AO_RANGE = [-10.0, 10.0];
export const AO_CHANNELS = ['ao0', 'ao1'];
export const MAX_DURATION_S = 60.0;

export const SHAPES = { pulse: 'Pulse / train', step: 'Step', ramp: 'Ramp', sine: 'Sine',
  custom: 'Custom segments', file: 'From file', segments: 'Segments' };

// A segment's kinds, in the order the Stimulator offers them.
export const SEG_KINDS = { base: 'Baseline', step: 'Step', ramp: 'Ramp', pulse: 'Pulse', sine: 'Sine',
  triangle: 'Triangle', square: 'Square', chirp: 'Chirp', noise: 'Noise', exp: 'Exponential',
  alpha: 'Alpha', points: 'Custom points', file: 'From file' };

const num = (v, d = 0.0) => { const x = Number(v ?? d); return Number.isNaN(x) ? d : x; };
const int = (v, d = 0) => Math.trunc(num(v, d));

/** Number of output samples for `ms` milliseconds, rounding halves up (0.3 ms at 5 kS/s -> 2). */
export const samples = (ms, rate) => Math.floor(ms * rate / 1000.0 + 0.5 + 1e-9);

/** Samples from `t0_ms` to `t0_ms + ms`, each end rounded on its own, so rounding never
 * piles up from one segment or pulse to the next. */
export const span = (t0_ms, ms, rate) => samples(t0_ms + ms, rate) - samples(t0_ms, rate);

/** `count` copies of `one`, each starting at t0 + i × interval on the sample grid. */
function train(one, count, interval_ms, t0_ms, rate) {
  const first = samples(t0_ms, rate);
  const starts = Array.from({ length: count }, (_, i) => samples(t0_ms + i * interval_ms, rate) - first);
  const out = zeros(starts[starts.length - 1] + one.length);
  for (const s0 of starts) out.set(one, s0);
  return out;
}

/** A segment of `kind` with sensible starting values (see stim.py's new_part for what each
 * kind's level and duration mean). */
export function new_part(kind, level = null, dur = null) {
  const p = { kind, level: 0.0, dur: 10.0, d_level: '', d_dur: '', offset: 0.0, ...({
    base: { dur: 100.0 },
    step: { level: 1.0, dur: 100.0 },
    ramp: { level: 1.0, dur: 20.0, start: 0.0 },
    pulse: { level: 1.0, dur: 1.0, count: 1, interval: 100.0, biphasic: false },
    sine: { level: 1.0, dur: 100.0, freq: 10.0, offset: 0.0 },
    triangle: { level: 1.0, dur: 100.0, freq: 10.0 },
    square: { level: 1.0, dur: 100.0, freq: 10.0 },
    chirp: { level: 1.0, level2: 1.0, dur: 200.0, freq: 5.0, freq2: 50.0, log: false },
    noise: { level: 0.2, dur: 100.0, seed: 0 },
    exp: { level: 1.0, dur: 50.0, tau: 10.0 },
    alpha: { level: 1.0, dur: 50.0, tau: 5.0 },
    points: { level: 1.0, dur: 40.0, points: [[0.0, 0.0], [10.0, 1.0], [20.0, -0.5], [40.0, 0.0]], join: 'line' },
    file: { level: 1.0, dur: 0.0, file: '', file_rate: 0.0 },
  }[kind] || {}) };
  if (level !== null) p.level = Number(level);
  if (dur !== null) p.dur = Number(dur);
  return p;
}

const default_parts = () => [new_part('base', null, 10.0), new_part('pulse'), new_part('base', null, 30.0)];
const default_segments = () => [
  { duration_ms: 10.0, start_v: 0.0, end_v: 1.0 },
  { duration_ms: 10.0, start_v: 1.0, end_v: 1.0 },
  { duration_ms: 10.0, start_v: 1.0, end_v: 0.0 }];

/** A segment's name: A, B, … Z, AA, AB … */
export function letter(i) {
  let out = '';
  i += 1;
  while (i) {
    const r = (i - 1) % 26;
    i = Math.floor((i - 1) / 26);
    out = String.fromCharCode(65 + r) + out;
  }
  return out;
}

// The settings a segment's "per trial" box can change from trial to trial; the box is
// "d_" + the setting (d_level, d_freq…).
export const PER_TRIAL = ['level', 'dur', 'start', 'level2', 'freq', 'freq2', 'count', 'interval', 'tau', 'offset'];
export const PER_TRIAL_WORDS = { level: 'level', dur: 'duration', start: 'start', level2: 'end amplitude',
  freq: 'frequency', freq2: 'end frequency', count: 'number of pulses', interval: 'interval', tau: 'τ', offset: 'offset' };

const PER_TRIAL_BIT = /([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-zµμΩ×]+)?/g;
const FLOAT = /^[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$/;

/** A "per trial" box: null when blank, ["step", 0.5] for "+0.5" (added each trial),
 * ["list", [0.5, 1, 2]] for "0.5, 1, 2" (one value per trial). With `convert` (unit -> how
 * many of the box's own unit), a number may carry a unit: "+500 mV" in a V box is a step of
 * 0.5, and "1, 2, 5 ms" puts the last's unit on them all. Raises ValueError. */
export function parse_per_trial(text, convert = null) {
  const t = String(text || '').trim().replace(/−/g, '-');
  if (!t) return null;
  const bad = () => new ValueError(`"${String(text).trim()}" isn't a step like +0.5 or a list like 0.5, 1, 2.`);
  let nums;
  if (convert === null) {
    const bits = t.split(/[,;\s]+/).filter(Boolean);
    if (!bits.every((b) => FLOAT.test(b))) throw bad();
    nums = bits.map(Number);
  } else {
    const found = [...t.matchAll(PER_TRIAL_BIT)];
    if (!found.length || t.replace(PER_TRIAL_BIT, '').replace(/[\s,;]/g, '')) throw bad();
    let units = found.map((m) => m[2] || '');
    if (units[units.length - 1] && !units.slice(0, -1).some(Boolean)) units = units.map(() => units[units.length - 1]);
    nums = found.map((m, i) => {
      const f = units[i] ? convert(units[i]) : 1.0;
      if (f === null || f === undefined) throw new ValueError(`"${units[i]}" isn't a unit this box understands.`);
      return Number(m[1]) * f;
    });
  }
  return nums.length === 1 ? ['step', nums[0]] : ['list', nums];
}

/** The value for trial t (0 = the first): base, base + t × step, or the list's t-th. */
export function per_trial(base, spec, t) {
  const got = parse_per_trial(spec);
  if (got === null) return Number(base);
  const [kind, v] = got;
  if (kind === 'step') return Number(base) + v * t;
  if (t >= v.length) throw new ValueError(`its list has ${v.length} values, so there's no value for trial ${t + 1}.`);
  return Number(v[t]);
}

/** The per-trial box's text for a parsed value, each number × k. */
export function format_per_trial(got, k = 1.0) {
  if (got === null) return '';
  const [kind, v] = got;
  return kind === 'step' ? gSigned(v * k) : v.map((x) => g(x * k)).join(', ');
}

// A From–to or Log span: part["m_<key>"] is "span" or "log" and part["e_<key>"] the last
// trial's value; the segment's own value is the first trial's.
export const SPANS = ['span', 'log'];

/** n values (2 at least) from a to b: evenly spaced ("span"), or each the last × the same ("log"). */
export function span_values(a, b, n, mode) {
  n = Math.max(Math.trunc(n), 2);
  if (mode === 'log') {
    if (a === 0 || b === 0 || (a > 0) !== (b > 0)) {
      throw new ValueError('a log span needs its first and last values on the same side of 0, neither 0.');
    }
    const r = (b / a) ** (1 / (n - 1));
    return Array.from({ length: n }, (_, t) => a * r ** t);
  }
  return Array.from({ length: n }, (_, t) => a + (b - a) * t / (n - 1));
}

/** The per-trial box for a span from a to b over n trials. Raises ValueError. */
export function span_spec(a, b, n, mode) {
  if (mode === 'log') return span_values(a, b, n, mode).map((x) => g(x, 10)).join(', ');
  return gSigned((b - a) / (Math.max(Math.trunc(n), 2) - 1), 10);
}

/** s with each From–to and Log span spread over n trials. */
export function respread(s, n) {
  if (s.shape !== 'segments') return s;
  let changed = false;
  const parts = s.parts.map((p) => {
    const q = { ...p };
    for (const key of PER_TRIAL) {
      const mode = p['m_' + key];
      if (!SPANS.includes(mode)) continue;
      const a = num(p[key] ?? (key === 'level2' ? p.level : 0.0));
      let text = '';
      try { text = span_spec(a, num(p['e_' + key] ?? a, a), n, mode); } catch (e) { if (!(e instanceof ValueError)) throw e; }
      if ((q['d_' + key] ?? '') !== text) { q['d_' + key] = text; changed = true; }
    }
    return q;
  });
  return changed ? { ...s, parts } : s;
}

const FIELDS = ['shape', 'delay_ms', 'amplitude_v', 'width_ms', 'count', 'interval_ms', 'biphasic', 'duration_ms',
  'start_v', 'end_v', 'offset_v', 'freq_hz', 'segments', 'file', 'file_rate', 'parts', 'name'];

/** A stimulus: the Python dataclass's fields and defaults, with `o` put over them. */
export function Stimulus(o = {}) {
  return {
    shape: 'segments',
    delay_ms: 0.0,           // 0 V before the stimulus starts
    amplitude_v: 1.0,        // pulse, step, sine
    width_ms: 1.0,           // pulse
    count: 1,                // pulse: number of pulses
    interval_ms: 100.0,      // pulse: start of one pulse to start of the next
    biphasic: false,         // pulse: +A for width, then -A for width
    duration_ms: 100.0,      // step, ramp, sine
    start_v: 0.0,            // ramp
    end_v: 1.0,              // ramp
    offset_v: 0.0,           // sine; segments: the whole stimulus sits on it
    freq_hz: 10.0,           // sine
    segments: o.segments ? undefined : default_segments(),   // custom
    file: '',                // file
    file_rate: 0.0,          // file: rate of a one-column file (0 = output rate)
    parts: o.parts ? undefined : default_parts(),           // segments: see new_part
    name: '',                // your name for it: its trials' group takes it
    ...o,
  };
}

export const to_dict = (s) => JSON.parse(JSON.stringify(Object.fromEntries(FIELDS.map((k) => [k, s[k]]))));

/** A saved stimulus. The older shapes (pulse, step…) come back as segments. Settings saved
 * before shapes existed are pulses. */
export function from_dict(d) {
  const known = Object.fromEntries(Object.entries(d).filter(([k]) => FIELDS.includes(k)));
  return to_segments(Stimulus({ shape: 'pulse', ...JSON.parse(JSON.stringify(known)) }));
}

function need(ms, what, dt_ms, rate) {
  if (ms * rate / 1000.0 < 1 - 1e-9) {
    throw new ValueError(`${what} is shorter than one output sample (${g(dt_ms)} ms at ${commas(rate)} S/s).`);
  }
  return samples(ms, rate);
}

/** Voltages, one per output sample at `rate`, ending at 0 V. Raises ValueError. */
export function waveform(s, rate) {
  if (!(rate > 0 && rate <= AO_MAX_RATE)) {
    throw new ValueError(`Output rate must be between 0 and ${commas(AO_MAX_RATE)} S/s (USB-6003 limit).`);
  }
  if (!(s.shape in SHAPES)) throw new ValueError(`Unknown stimulus shape ${repr(s.shape)}.`);
  if (s.delay_ms < 0) throw new ValueError("Delay can't be negative.");
  let parts = [zeros(samples(s.delay_ms, rate))];
  const dt_ms = 1000.0 / rate;

  if (s.shape === 'pulse') {
    const w = samples(s.width_ms, rate);
    if (s.width_ms * rate / 1000.0 < 1 - 1e-9) {          // never stretch a pulse that's too short
      throw new ValueError(`Pulse width ${g(s.width_ms)} ms is shorter than one output sample `
        + `(${g(dt_ms)} ms at ${commas(rate)} S/s). Let the stimulus isolator set short widths, or use a wider pulse.`);
    }
    if (s.count < 1) throw new ValueError('Number of pulses must be at least 1.');
    let one = full(w, Number(s.amplitude_v));
    if (s.biphasic) one = concat([one, one.map((v) => -v)]);
    const gap = samples(s.interval_ms, rate) - one.length;
    if (s.count > 1 && (gap < 0 || s.interval_ms * rate / 1000.0 < one.length - 1e-9)) {
      throw new ValueError(`Interval ${g(s.interval_ms)} ms is shorter than one pulse `
        + `(${g(one.length * dt_ms)} ms). Use a longer interval.`);
    }
    parts.push(train(one, s.count, s.interval_ms, s.delay_ms, rate));
  } else if (s.shape === 'step') {
    parts.push(full(need(s.duration_ms, 'Duration', dt_ms, rate), Number(s.amplitude_v)));
  } else if (s.shape === 'ramp') {
    parts.push(linspace(s.start_v, s.end_v, need(s.duration_ms, 'Duration', dt_ms, rate)));
  } else if (s.shape === 'sine') {
    const k = need(s.duration_ms, 'Duration', dt_ms, rate);
    if (s.freq_hz <= 0 || s.freq_hz > rate / 2) {
      throw new ValueError(`Frequency must be between 0 and ${commas(rate / 2)} Hz `
        + '(half the output rate) to be drawn correctly.');
    }
    parts.push(arange(k).map((i) => s.offset_v + s.amplitude_v * Math.sin(2 * Math.PI * s.freq_hz * i / rate)));
  } else if (s.shape === 'segments') {
    const parts_ = at_trial(s, 0).parts;
    if (!parts_.length) throw new ValueError('Add at least one segment.');
    let t0 = s.delay_ms;
    parts_.forEach((p, i) => {
      try {
        const w = part_wave(p, rate, t0);
        parts.push(w);
        t0 += p.kind === 'file' ? w.length * 1000.0 / rate : part_ms(p);
      } catch (e) {
        if (!(e instanceof ValueError)) throw e;
        throw new ValueError(`${letter(i)} (${SEG_KINDS[p.kind] ?? '?'}): ${e.message}`);
      }
    });
    if (s.offset_v) parts = parts.map((w) => w.map((v) => v + s.offset_v));     // the whole stimulus, baselines too
  } else if (s.shape === 'custom') {
    if (!s.segments.length) throw new ValueError('Add at least one segment.');
    let t0 = s.delay_ms;
    s.segments.forEach((seg, i) => {
      const dur = Number(seg.duration_ms), k = span(t0, dur, rate);
      t0 += dur;
      if (dur * rate / 1000.0 < 1 - 1e-9) {
        throw new ValueError(`Segment ${i + 1} is shorter than one output sample (${g(dt_ms)} ms).`);
      }
      parts.push(seg.start_v !== seg.end_v ? linspace(Number(seg.start_v), Number(seg.end_v), k, false)
        : full(k, Number(seg.start_v)));
    });
  } else {
    parts.push(load_wave_file(s.file, rate, s.file_rate || rate));
  }
  const wave = concat([...parts, zeros(1)]);       // always end at 0 V
  if (wave.length / rate > MAX_DURATION_S) {
    throw new ValueError(`Stimulus is ${(wave.length / rate).toFixed(1)} s long; the limit is ${g(MAX_DURATION_S)} s.`);
  }
  return wave;
}

/** Whether any segment changes from trial to trial. */
export const steps = (s) => s.shape === 'segments' && s.parts.some((p) => PER_TRIAL.some((f) => p['d_' + f]));

/** How many values each per-trial list has (lists can't run past their end). */
export function list_lengths(s) {
  const out = [];
  for (const p of s.shape === 'segments' ? s.parts : []) {
    for (const f of PER_TRIAL) {
      let got;
      try { got = parse_per_trial(p['d_' + f] ?? ''); } catch (e) { if (e instanceof ValueError) continue; throw e; }
      if (got && got[0] === 'list') out.push(got[1].length);
    }
  }
  return out;
}

/** This stimulus as trial t sends it (0 = the first): each segment's per-trial change
 * applied. Raises ValueError, naming the segment. */
export function at_trial(s, t) {
  if (s.shape !== 'segments') return s;
  const parts = s.parts.map((p, i) => {
    const q = { ...p };
    for (const key of PER_TRIAL) {
      delete q['m_' + key];
      delete q['e_' + key];
      const dk = 'd_' + key;
      if (key !== 'level' && key !== 'dur' && !p[dk]) continue;
      const base = p[key] ?? (key === 'level2' ? (p.level ?? 0.0) : 0.0);
      let v;
      try {
        v = per_trial(num(base || 0.0), p[dk] ?? '', t);
      } catch (e) {
        if (!(e instanceof ValueError)) throw e;
        throw new ValueError(`${letter(i)}: ${e.message}`);
      }
      if (key === 'count') {
        if (v < 1 - 1e-9 || Math.abs(v - Math.round(v)) > 1e-9) {
          throw new ValueError(`${letter(i)}: trial ${t + 1} would have ${g(v)} pulses; it needs a whole number, 1 or more.`);
        }
        v = Math.round(v);
      }
      q[key] = v;
      q[dk] = '';
    }
    return q;
  });
  return { ...s, parts };
}

/** Output samples before the stimulus starts: the delay, or the leading baselines. Time 0 of
 * a protocol's trial is here. */
export function onset_samples(s, rate) {
  if (s.shape !== 'segments') return samples(s.delay_ms, rate);
  let ms = 0.0;
  for (const p of s.parts) {
    if (p.kind !== 'base') break;
    ms += num(p.dur);
  }
  return samples(s.delay_ms + ms, rate);
}

/** How it repeats: [one repeat in s, where the first starts in s, how many]. No repeats: all 0. */
export function repeat(s) {
  if (s.shape === 'segments') {
    let parts;
    try { parts = at_trial(s, 0).parts; } catch (e) { if (e instanceof ValueError) return [0.0, 0.0, 0]; throw e; }
    let t0 = 0.0;
    for (const p of parts) {
      if (p.kind === 'pulse' && int(p.count, 1) > 1) return [num(p.interval) / 1000, t0 / 1000, int(p.count)];
      if (p.kind === 'sine' && num(p.freq) > 0) return [1 / num(p.freq), t0 / 1000, Math.trunc(num(p.dur) / 1000 * num(p.freq))];
      t0 += part_ms(p);
    }
    return [0.0, 0.0, 0];
  }
  if (s.shape === 'sine' && s.freq_hz > 0) return [1 / s.freq_hz, s.delay_ms / 1000, Math.trunc(s.duration_ms / 1000 * s.freq_hz)];
  if (s.shape === 'pulse' && s.count > 1) return [s.interval_ms / 1000, s.delay_ms / 1000, s.count];
  return [0.0, 0.0, 0];
}

/** How long a segment lasts, in ms (a file's length isn't known without reading it). */
export function part_ms(p) {
  const dur = num(p.dur);
  if (p.kind === 'pulse') {
    const one = dur * (p.biphasic ? 2 : 1), n = int(p.count, 1);
    return n > 1 ? (n - 1) * num(p.interval) + one : one;
  }
  return p.kind === 'file' ? 0.0 : dur;
}

/** One segment's samples, for a segment starting `t0_ms` into the output (its edges land on
 * the sample nearest their true time), shifted by its `offset` V. Raises ValueError. */
export function part_wave(p, rate, t0_ms = 0.0) {
  const w = part_shape(p, rate, t0_ms), off = num(p.offset || 0.0);
  return off ? w.map((v) => v + off) : w;
}

const freq_error = (rate) => new ValueError(`the frequency must be between 0 and ${commas(rate / 2)} Hz (half the output rate).`);

/** A segment's samples before its offset. */
function part_shape(p, rate, t0_ms = 0.0) {
  const kind = p.kind, dt_ms = 1000.0 / rate;
  const level = num(p.level), dur = num(p.dur);
  if (kind !== 'file') {
    if (dur < 0) throw new ValueError("its duration can't be negative.");
    if (dur * rate / 1000.0 > 0 && dur * rate / 1000.0 < 1 - 1e-9) {
      throw new ValueError(`${g(dur)} ms is shorter than one output sample (${g(dt_ms)} ms at ${commas(rate)} S/s).`);
    }
  }
  let k = span(t0_ms, dur, rate);
  if (kind === 'base') return zeros(k);
  if (kind === 'step') return full(k, level);
  if (kind === 'ramp') return linspace(num(p.start), level, k);
  if (kind === 'sine') {
    const freq = num(p.freq);
    if (freq <= 0 || freq > rate / 2) throw freq_error(rate);
    return arange(k).map((i) => Math.abs(level) * Math.sin(2 * Math.PI * freq * i / rate));
  }
  if (kind === 'pulse') {
    k = samples(dur, rate);                        // every pulse the same width
    if (k === 0) throw new ValueError('a pulse needs a width.');
    const count = int(p.count, 1);
    if (count < 1) throw new ValueError('the number of pulses must be at least 1.');
    let one = full(k, level);
    if (p.biphasic) one = concat([one, one.map((v) => -v)]);
    const interval = num(p.interval);
    if (count > 1 && interval * rate / 1000.0 < one.length - 1e-9) {
      throw new ValueError(`pulses ${g(interval)} ms apart are closer than one pulse (${g(one.length * dt_ms)} ms).`);
    }
    const out = train(one, count, interval, t0_ms, rate);
    const end = span(t0_ms, part_ms(p), rate);          // end on the grid too
    return end > out.length ? concat([out, zeros(end - out.length)]) : out.slice(0, end);
  }
  if (kind === 'file') return load_wave_file(p.file ?? '', rate, num(p.file_rate) || rate).map((v) => v * level);
  const t = arange(k, 1 / rate);                                 // s, from the segment's start
  if (kind === 'triangle' || kind === 'square') {
    const freq = num(p.freq);
    if (freq <= 0 || freq > rate / 2) throw freq_error(rate);
    return t.map((x) => {
      const f = (freq * x) % 1.0;
      if (kind === 'square') return f < 0.5 ? level : 0.0;
      return level * (f < 0.25 ? 4 * f : f < 0.75 ? 2 - 4 * f : 4 * f - 4);
    });
  }
  if (kind === 'chirp') {
    const f0 = num(p.freq), f1 = num(p.freq2), T = dur / 1000.0;
    if (Math.min(f0, f1) <= 0 || Math.max(f0, f1) > rate / 2) {
      throw new ValueError(`both frequencies must be between 0 and ${commas(rate / 2)} Hz (half the output rate).`);
    }
    if (T <= 0) return zeros(k);
    const end = num(p.level2 ?? level, level), r = f1 / f0;
    return t.map((x) => {
      const phase = p.log && f0 !== f1 ? 2 * Math.PI * f0 * T / Math.log(r) * (r ** (x / T) - 1)
        : 2 * Math.PI * (f0 * x + (f1 - f0) * x * x / (2 * T));
      return (level + (end - level) * x / T) * Math.sin(phase);
    });
  }
  if (kind === 'noise') {
    const seed = int(p.seed);
    return new Rng(seed || undefined).normals(k, Math.abs(level));
  }
  if (kind === 'exp' || kind === 'alpha') {
    const tau = num(p.tau) / 1000.0;
    if (tau <= 0) throw new ValueError('τ must be more than 0.');
    return kind === 'exp' ? t.map((x) => level * Math.exp(-x / tau)) : t.map((x) => level * (x / tau) * Math.exp(1 - x / tau));
  }
  if (kind === 'points') {
    const pts = (p.points || []).map(([a, b]) => [Number(a), Number(b)]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    if (pts.length < 2) throw new ValueError('custom points need at least two points.');
    const tp = Float64Array.from(pts, (x) => x[0] / 1000.0), vp = Float64Array.from(pts, (x) => x[1] * level);
    if (p.join === 'step') return t.map((x) => vp[Math.min(vp.length - 1, Math.max(0, searchsorted(tp, x, 'right') - 1))]);
    return interp(t, tp, vp);
  }
  throw new ValueError(`unknown kind of segment ${repr(kind)}.`);
}

/** An older shape as segments: a baseline for its delay, then the shape. */
export function to_segments(s) {
  if (s.shape === 'segments') return s;
  const parts = [new_part('base', null, s.delay_ms)];
  if (s.shape === 'pulse') {
    parts.push({ ...new_part('pulse', s.amplitude_v, s.width_ms), count: Math.trunc(s.count),
      interval: Number(s.interval_ms), biphasic: Boolean(s.biphasic) });
  } else if (s.shape === 'step') {
    parts.push(new_part('step', s.amplitude_v, s.duration_ms));
  } else if (s.shape === 'ramp') {
    parts.push({ ...new_part('ramp', s.end_v, s.duration_ms), start: Number(s.start_v) });
  } else if (s.shape === 'sine') {
    parts.push({ ...new_part('sine', Math.abs(s.amplitude_v), s.duration_ms), freq: Number(s.freq_hz), offset: Number(s.offset_v) });
  } else if (s.shape === 'custom') {
    for (const seg of s.segments) {
      const a = Number(seg.start_v), b = Number(seg.end_v);
      parts.push(a === b ? new_part('step', a, seg.duration_ms) : { ...new_part('ramp', b, seg.duration_ms), start: a });
    }
  } else if (s.shape === 'file') {
    parts.push({ ...new_part('file', 1.0), file: s.file, file_rate: Number(s.file_rate) });
  }
  return Stimulus({ shape: 'segments', parts, name: s.name });
}

/** The analog output that isn't `ch`: where a second stimulus goes. */
export const other_output = (ch) => (ch === AO_CHANNELS[0] ? AO_CHANNELS[1] : AO_CHANNELS[0]);

/** Refuse waveforms beyond the configured safety limit. */
export function check_limit(wave, max_v) {
  let peak = 0.0;
  for (let i = 0; i < wave.length; i++) { const a = Math.abs(wave[i]); if (a > peak) peak = a; }
  if (peak > max_v + 1e-9) {
    throw new ValueError(`Stimulus reaches ${g(peak)} V, above the ${g(max_v)} V limit set in the config `
      + '([stimulator] max_voltage). Lower the amplitude, or ask an instructor to raise the limit.');
  }
}

// Waveform files picked on a page are handed to the engine as text, kept here by name.
export const wave_files = new Map();

/** A waveform file's numbers, resampled to `rate`. One column: volts, one per sample at
 * `file_rate`. Two columns: time (s) and volts; any spacing. Lines that aren't numbers
 * (headers, comments) are skipped. */
export function load_wave_file(path, rate, file_rate) {
  if (!path) throw new ValueError('Choose a waveform file.');
  const name = String(path).split(/[\\/]/).pop();
  if (!wave_files.has(path)) throw new ValueError(`${name} not found.`);
  let rows = [];
  for (const line of wave_files.get(path).split(/\r?\n/)) {
    const cells = line.trim().split(/[,;\t ]+/).filter(Boolean);
    if (cells.length && cells.every((c) => FLOAT.test(c))) rows.push(cells.map(Number));
  }
  if (!rows.length) throw new ValueError(`${name} has no numbers in it.`);
  const width = rows[0].length;
  if (rows.some((r) => r.length !== width) || width > 2) {
    throw new ValueError(`${name}: every line needs the same 1 or 2 columns (volts, or time and volts).`);
  }
  let t, v;
  if (width === 1) {
    v = Float64Array.from(rows, (r) => r[0]);
    if (file_rate <= 0) throw new ValueError("Give the file's sample rate for a one-column file.");
    t = arange(v.length, 1 / file_rate);
  } else {
    t = Float64Array.from(rows, (r) => r[0] - rows[0][0]);
    v = Float64Array.from(rows, (r) => r[1]);
    for (let i = 1; i < t.length; i++) {
      if (t[i] <= t[i - 1]) throw new ValueError(`${name}: times in the first column must increase.`);
    }
  }
  if (v.length === 1) return v;
  const n = Math.ceil((t[t.length - 1] + 0.5 / rate) * rate - 1e-9);
  return interp(arange(n, 1 / rate), t, v);
}

// -- what a stimulus is called -----------------------------------------------------------
const file_name = (path) => String(path || '').split(/[\\/]/).pop() || '(none)';

export function describe_part(p, units, scale) {
  const lv = (v) => g(Number(v) * scale), num = (v, d = 0) => Number(v ?? d);
  const kind = p.kind, dur = num(p.dur);
  let s;
  if (kind === 'base') s = `Baseline ${g(dur)} ms`;
  else if (kind === 'step') s = `Step ${lv(p.level)} ${units} for ${g(dur)} ms`;
  else if (kind === 'ramp') s = `Ramp ${lv(p.start ?? 0)}→${lv(p.level)} ${units} over ${g(dur)} ms`;
  else if (kind === 'pulse') {
    s = `${p.biphasic ? 'Biphasic pulse' : 'Pulse'} ${lv(p.level)} ${units}, ${g(dur)} ms`;
    if (Math.trunc(num(p.count, 1)) > 1) s += ` ×${Math.trunc(p.count)} every ${g(num(p.interval))} ms`;
  } else if (kind === 'sine') s = `Sine ${lv(Math.abs(num(p.level)))} ${units}, ${g(num(p.freq))} Hz for ${g(dur)} ms`;
  else if (kind === 'triangle' || kind === 'square') s = `${SEG_KINDS[kind]} ${lv(p.level)} ${units}, ${g(num(p.freq))} Hz for ${g(dur)} ms`;
  else if (kind === 'chirp') {
    const a0 = num(p.level), a1 = num(p.level2, p.level);
    s = `Chirp ${a0 === a1 ? lv(a0) : `${lv(a0)}→${lv(a1)}`} ${units}, ${g(num(p.freq))}→${g(num(p.freq2))} Hz${p.log ? ' (log)' : ''} over ${g(dur)} ms`;
  } else if (kind === 'noise') s = `Noise SD ${lv(Math.abs(num(p.level)))} ${units} for ${g(dur)} ms` + (Math.trunc(num(p.seed)) ? ' (same each time)' : '');
  else if (kind === 'exp') s = `Exponential ${lv(p.level)} ${units}, τ ${g(num(p.tau))} ms, for ${g(dur)} ms`;
  else if (kind === 'alpha') s = `Alpha ${lv(p.level)} ${units}, peak at ${g(num(p.tau))} ms, for ${g(dur)} ms`;
  else if (kind === 'points') s = `Custom ${(p.points || []).length} points, ${g(dur)} ms`;
  else if (kind === 'file') s = `File ${file_name(p.file)}` + (num(p.level, 1) !== 1 ? ` ×${g(num(p.level))}` : '');
  else s = '?';
  const off = num(p.offset) || 0.0;
  if (off) s += `, offset ${lv(off)} ${units}`;
  const changes = PER_TRIAL.filter((f) => p['d_' + f]).map((f) => PER_TRIAL_WORDS[f]);
  return s + (changes.length ? ` (${changes.join(' and ')} change per trial)` : '');
}

/** v to 3 significant figures, never in e-notation: −0.556, 12.5, 1250. */
function sig3(v) {
  if (!v || !Number.isFinite(v)) return g(v);
  const d = Math.max(0, 2 - Math.floor(Math.log10(Math.abs(v))));
  return d ? v.toFixed(d).replace(/0+$/, '').replace(/\.$/, '') : String(Math.round(v));
}

export function short_part(p, units, scale) {
  const lv = (v) => `${sig3(Number(v) * scale)} ${units}`, hz = (f) => `${g(Math.round(Number(f ?? 0) * 1e6) / 1e6)} Hz`;
  const kind = p.kind;
  if (kind === 'pulse') {
    const name = p.biphasic ? 'Biphasic pulse' : 'Pulse', n = Math.trunc(Number(p.count ?? 1));
    return n <= 1 ? `${name} ${lv(p.level)}` : `${n} ${name.toLowerCase()}s ${lv(p.level)}`;
  }
  if (kind === 'ramp') {
    const start = Number(p.start ?? 0.0);
    return start ? `Ramp ${lv(start)} to ${lv(p.level)}` : `Ramp to ${lv(p.level)}`;
  }
  if (['sine', 'triangle', 'square'].includes(kind)) return `${SEG_KINDS[kind]} ${hz(p.freq)} ${lv(Math.abs(Number(p.level)))}`;
  if (kind === 'chirp') return `Chirp ${hz(p.freq)} to ${hz(p.freq2)}`;
  if (['step', 'noise', 'exp', 'alpha'].includes(kind)) return `${SEG_KINDS[kind]} ${lv(kind === 'noise' ? Math.abs(Number(p.level)) : p.level)}`;
  if (kind === 'file') return `File ${file_name(p.file)}`;
  return SEG_KINDS[kind] ?? '?';
}

/** A segment's name less its kind: "Step 5 V" is "5 V". */
function without_kind(name) {
  for (const kind of ['Biphasic pulse', 'File', ...Object.values(SEG_KINDS)]) {
    if (name === kind || name.startsWith(kind + ' ')) return name.slice(kind.length).trim();
  }
  return name;
}

/** As stimulus_name, with the custom name typed for it in place of the kinds of its segments:
 * "Step 5 V" named Big is "Big 5 V". With no custom name, stimulus_name's. */
export function custom_name(s, units = 'V', scale = 1.0, long = false) {
  const own = String(s.name || '').trim();
  if (!own) return stimulus_name(s, units, scale, long);
  if (to_segments(s).parts.every((p) => p.kind === 'base')) return own;
  const sizes = stimulus_name(s, units, scale, long).split(' + ').map(without_kind).filter(Boolean);
  return `${own} ${sizes.join(' + ')}`.trim();
}

/** What a stimulus is, to name the group of its trials: "Pulse 5 V", "5 pulses 2 V", "Sine
 * 10 Hz 1 V"; its segments after each other with " + " (baselines left out). long: with widths
 * and durations, to tell apart two that share the short name. */
export function stimulus_name(s, units = 'V', scale = 1.0, long = false) {
  const parts = to_segments(s).parts.filter((p) => p.kind !== 'base');
  if (!parts.length) return 'Baseline only';
  const r6 = (v) => g(Math.round(v * 1e6) / 1e6);
  if (parts.length > 2 && parts.every((p) => p.kind === 'ramp')) {       // a triangle wave, as ramps
    const top = Math.max(...parts.map((p) => Math.abs(Number(p.level))));
    const period = parts.slice(0, 3).reduce((t, p) => t + Number(p.dur ?? 0), 0);
    const name = (period > 0 ? `Triangle ${r6(1000.0 / period)} Hz` : 'Triangle') + ` ${r6(top * scale)} ${units}`;
    return name + (long ? `, ${g(parts.reduce((t, p) => t + Number(p.dur ?? 0), 0))} ms` : '');
  }
  const names = parts.map((p) => (long ? describe_part(p, units, scale) : short_part(p, units, scale)));
  return (names.length <= 3 ? names : [...names.slice(0, 2), '…']).join(' + ');
}
