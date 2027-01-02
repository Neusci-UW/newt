// Simple Stimulus's stimulus (simplestimulus.py): the pulse types, their settings, and the
// Stimulus each sends (volts at the output).
import { g } from './num.js';
import { Stimulus, new_part, to_segments } from './stim.js';

export const MODES = [['single', 'Single pulse'], ['pair', 'Pulse pair'], ['train', 'Train'],
  ['sine', 'Sine wave'], ['triangle', 'Triangle wave']];
export const WAVES = ['sine', 'triangle'];
// "pre" is Pre/Post stim: the time before the stimulus and, the same again, after it ("post"
// follows it, and isn't shown). Each stimulus is saved as a trial of exactly that long.
export const FIELDS = { single: ['pre', 'level', 'width', 'offset'],
  pair: ['pre', 'level', 'width', 'interval', 'offset'],
  train: ['pre', 'level', 'width', 'rate', 'count', 'offset'],
  sine: ['pre', 'level', 'freq', 'dur', 'offset'],
  triangle: ['pre', 'level', 'freq', 'dur', 'offset'] };
export const MARKED = { single: ['level', 'width'], pair: ['level', 'interval'], train: ['level', 'rate', 'count'],
  sine: ['level', 'freq', 'dur'], triangle: ['level', 'freq', 'dur'] };
export const NAMES = { level: 'Amplitude', width: 'Width', interval: 'Interval', rate: 'Rate', count: 'Pulses',
  freq: 'Frequency', dur: 'Duration', offset: 'Offset', pre: 'Pre/Post stim', post: 'Post-stim' };
export const MAX_CYCLES = 500;         // a triangle wave is made of ramps: 3 per cycle
export const DELAY_MS = 2.0;           // the default pre-stim: 0 V before the first pulse
// A pulse is 1 s wide to begin with, so a pair's Interval, a train's Rate and Every start slow
// enough for pulses that long.
export const DEFAULTS = { mode: 'single', level: 1.0, width: 1000.0, interval: 2000.0, rate: 0.5, count: 5,
  every: 10.0, freq: 10.0, dur: 500.0, offset: 0.0,
  windows: true, before: 0.0, after: 0.0, repeats: 0, pre: 1000.0, post: 1000.0, name: '' };

/** A triangle wave around 0 V as ramp segments: up to +amp, down to −amp, back to 0, for as
 * many whole cycles as fit in `dur_ms` (at least one). */
export function triangle_parts(amp_v, freq_hz, dur_ms, pre_ms = DELAY_MS) {
  const period = 1000.0 / freq_hz;
  const cycles = Math.max(1, Math.min(MAX_CYCLES, pyRound(dur_ms / period)));
  const ramp = (a, b, ms) => ({ kind: 'ramp', start: a, level: b, dur: ms, d_level: '', d_dur: '' });
  const parts = [{ kind: 'base', level: 0.0, dur: pre_ms, d_level: '', d_dur: '' }];
  for (let i = 0; i < cycles; i++) {
    parts.push(ramp(0.0, amp_v, period / 4), ramp(amp_v, -amp_v, period / 2), ramp(-amp_v, 0.0, period / 4));
  }
  return parts;
}

/** Python's round(): halves go to the even number. */
function pyRound(x) {
  const f = Math.floor(x), d = x - f;
  if (d === 0.5) return f % 2 === 0 ? f : f + 1;
  return Math.round(x);
}

/** A pulse, two, a train, or a wave, before the offset (`v`: DEFAULTS' keys; levels in the
 * stimulator's units, `scale` of them to a volt). */
export function shape(v, scale = 1.0) {
  const mode = v.mode, amp = v.level / scale, freq = v.freq, dur = v.dur;
  const pre = Number(v.pre ?? DELAY_MS);
  if (mode === 'sine') return Stimulus({ shape: 'sine', delay_ms: pre, amplitude_v: amp, freq_hz: freq, duration_ms: dur });
  if (mode === 'triangle') return Stimulus({ shape: 'segments', parts: triangle_parts(amp, freq, dur, pre) });
  const count = { single: 1, pair: 2 }[mode] ?? Math.trunc(v.count);
  const interval = { single: 100.0, pair: v.interval }[mode] ?? 1000.0 / v.rate;
  return Stimulus({ shape: 'pulse', delay_ms: pre, amplitude_v: amp, width_ms: v.width, count, interval_ms: interval });
}

/** What Stimulate sends, in volts at the output, on its offset (from the first sample to
 * the last, pre-stim and post-stim included; the output goes back to 0 V after). */
export function stimulus(v, scale = 1.0) {
  let s = to_segments(shape(v, scale));
  const post = Number(v.post ?? 0.0);
  const parts = s.parts.filter((p) => !(p.kind === 'base' && !p.dur));        // a 0 ms pre-stim
  if (post > 0) parts.push(new_part('base', null, post));
  s = { ...s, parts, name: String(v.name ?? '').trim() };
  const off = v.offset / scale;
  return off ? { ...s, parts: s.parts.map((p) => ({ ...p, offset: off })) } : s;
}

/** A time in ms as the stimulator's boxes show it: "0.2 ms", "500 ms", "10 s". */
export const time_text = (ms) => (Math.abs(ms) >= 1000 * (1 - 1e-9) ? `${g(ms / 1000)} s` : `${g(ms)} ms`);

export function describe(v, units = 'V') {
  const mode = v.mode;
  let off = v.offset ? ` · offset ${g(v.offset)} ${units}` : '';
  const pre = Number(v.pre ?? DELAY_MS), post = Number(v.post ?? 0.0);
  if (pre === post) off += ` · pre/post ${time_text(pre)}`;
  else if (pre !== DELAY_MS || post) off += ` · pre ${time_text(pre)} · post ${time_text(post)}`;   // (saved before Pre/Post stim was one setting)
  if (WAVES.includes(mode)) {
    return `${mode === 'sine' ? 'Sine' : 'Triangle'} ${g(v.level)} ${units} · ${g(v.freq)} Hz · ${time_text(v.dur)}` + off;
  }
  let s = `${g(v.level)} ${units} · ${time_text(v.width)}`;
  if (mode === 'pair') s += ` · pair ${time_text(v.interval)} apart`;
  else if (mode === 'train') s += ` · ${Math.trunc(v.count)} at ${g(v.rate)} Hz`;
  return s + off;
}
