// Calculated channels' kinds (channelcalc.py): each kind's label, its settings, and how they
// become a formula (dsp.js works it out); spec_of reads a formula back into a kind and settings.
import { g } from './num.js';

// setting: [label, default, unit shown, tooltip]
const LEVEL = ['level', ['Level', 0.5, '', "An event is each crossing of this level (in the source's units)"]];
const DIR = ['dir', ['Direction', 'above', '', 'Count crossings going above the level, or going below it']];
const DEAD = ['dead', ['Dead time', 1.0, 'ms', 'Ignore crossings this soon after an event (noise on the edge)']];
const order = (tip = '') => ['order', ['Order', 4, '', tip]];

// key: [menu label, group, [[setting key, [label, default, unit, tip]]], unit rule]
export const KINDS = {
  lowpass: ['Low-pass filter', 'Digital filter', [['hz', ['Cut-off', 100.0, 'Hz', 'Keeps slower than this']], order('Steeper roll-off when higher')], '{u}'],
  highpass: ['High-pass filter', 'Digital filter', [['hz', ['Cut-off', 100.0, 'Hz', 'Keeps faster than this']], order('Steeper roll-off when higher')], '{u}'],
  bandpass: ['Band-pass filter', 'Digital filter', [['lo', ['Low cut-off', 300.0, 'Hz', '']], ['hi', ['High cut-off', 3000.0, 'Hz', '']], order()], '{u}'],
  bandstop: ['Band-stop filter', 'Digital filter', [['lo', ['Low', 55.0, 'Hz', '']], ['hi', ['High', 65.0, 'Hz', '']], order()], '{u}'],
  notch: ['Notch (mains hum)', 'Digital filter', [['hz', ['Frequency', 60.0, 'Hz', '60 Hz in the US, 50 Hz in Europe']]], '{u}'],
  smooth: ['Smoothing (moving average)', 'Smoothing & shape', [['ms', ['Window', 1.0, 'ms', '']]], '{u}'],
  rms: ['RMS (moving)', 'Smoothing & shape', [['ms', ['Window', 10.0, 'ms', '']]], '{u}'],
  envelope: ['Rectify and smooth (envelope)', 'Smoothing & shape', [['ms', ['Window', 10.0, 'ms', '']]], '{u}'],
  abs: ['Absolute value (rectify)', 'Smoothing & shape', [], '{u}'],
  // worked out from the samples: differences between neighbours, and a running sum
  derivative: ['First derivative', 'Numerical calculus', [], '{u}/s'],
  derivative2: ['Second derivative', 'Numerical calculus', [], '{u}/s²'],
  integral: ['Integral', 'Numerical calculus', [], '{u}·s'],
  scale: ['Scale and offset', 'Arithmetic', [['a', ['Multiply by', 1.0, '', '']], ['b', ['Then add', 0.0, '', '']]], '{u}'],
  combine: ['With another channel (+ − × ÷)', 'Arithmetic', [['op', ['Operation', '−', '', '']], ['other', ['Other channel', '', '', '']]], '{u}'],
  rate: ['Rate meter', 'Cyclic measurements', [LEVEL, DIR, DEAD, ['per', ['Per', 'min', '', 'Events per minute (e.g. heart rate) or per second']]], '/{per}'],
  period: ['Period (time between events)', 'Cyclic measurements', [LEVEL, DIR, DEAD], 's'],
  height: ['Cyclic height (max − min per cycle)', 'Cyclic measurements', [LEVEL, DIR, DEAD], '{u}'],
  count: ['Event count', 'Cyclic measurements', [LEVEL, DIR, DEAD], ''],
  custom: ['Custom formula', 'Other', [['formula', ['Formula', '', '', '']]], '{u}'],
};
const NAMES = { lowpass: 'low-pass', highpass: 'high-pass', bandpass: 'band-pass', bandstop: 'band-stop', notch: 'no hum',
  smooth: 'smoothed', rms: 'RMS', envelope: 'envelope', abs: 'rectified', derivative: 'derivative',
  derivative2: '2nd derivative', integral: 'integral', scale: 'scaled', combine: '', rate: 'rate', period: 'period',
  height: 'cyclic height', count: 'count', custom: 'calc' };
export const FORMULA_HELP = 'Formulas use the channel names, numbers, + − × ÷ (+ - * /), ** and brackets, and:<br>'
  + '<b>lowpass</b>(x, Hz) · <b>highpass</b>(x, Hz) · <b>bandpass</b>(x, low, high) · '
  + '<b>bandstop</b>(x, low, high) · <b>notch</b>(x, Hz) · <b>smooth</b>(x, ms) · <b>rms</b>(x, ms) · '
  + '<b>envelope</b>(x, ms) · <b>derivative</b>(x) · <b>integral</b>(x) · abs, sqrt, exp, log, sin, cos, '
  + 'clip(x, lo, hi), max(a, b), min(a, b).<br>'
  + 'A name with spaces goes in quotes: lowpass("Channel 1", 100). Recordings are never changed: '
  + 'these are worked out for display and analysis. Recorded trials are filtered without delay; '
  + 'live, filters have the small delay any live filter has.';
const OPS = { '+': '+', '−': '-', '×': '*', '÷': '/' };

export const quote = (name) => (/^[A-Za-z_]\w*$/.test(name) ? name : `"${name}"`);
const int = (v) => Math.trunc(Number(v));

/** The formula for a kind of calculation of channel `src` with settings v. */
export function formula_of(kind, src, v) {
  const q = quote(src);
  if (kind === 'lowpass' || kind === 'highpass') return `${kind}(${q}, ${g(v.hz)}` + (int(v.order) !== 4 ? `, ${int(v.order)})` : ')');
  if (kind === 'bandpass' || kind === 'bandstop') return `${kind}(${q}, ${g(v.lo)}, ${g(v.hi)}` + (int(v.order) !== 4 ? `, ${int(v.order)})` : ')');
  if (kind === 'notch') return `notch(${q}, ${g(v.hz)})`;
  if (['smooth', 'rms', 'envelope'].includes(kind)) return `${kind}(${q}, ${g(v.ms)})`;
  if (['abs', 'derivative', 'integral'].includes(kind)) return `${kind}(${q})`;
  if (kind === 'derivative2') return `derivative(derivative(${q}))`;
  if (kind === 'scale') {
    const a = Number(v.a), b = Number(v.b), out = a === 1 ? q : `${g(a)} * ${q}`;
    return b === 0 ? out : `${out} ${b > 0 ? '+' : '-'} ${g(Math.abs(b))}`;
  }
  if (kind === 'combine') return `${q} ${OPS[v.op] ?? v.op} ${quote(v.other)}`;
  if (['rate', 'period', 'height', 'count'].includes(kind)) {
    const [x, level] = v.dir === 'above' ? [q, Number(v.level)] : [`-${q}`, -Number(v.level)];
    const dead = Number(v.dead) === 1 ? '' : `, ${g(v.dead)}`;
    const body = `${kind}(${x}, ${g(level)}${dead})`;
    return kind === 'rate' && v.per === 'min' ? `60 * ${body}` : body;
  }
  return v.formula ?? '';
}

const NUM = '(-?[\\d.]+(?:e-?\\d+)?)', SRC = '("[^"]+"|[A-Za-z_]\\w*)';
const full = (pattern, text) => new RegExp(`^(?:${pattern})$`).exec(text);

/** [kind, source, settings] for a formula the dialog writes; null for others. */
export function spec_of(formula) {
  const f = formula.trim(), unq = (s) => (s.startsWith('"') ? s.slice(1, -1) : s);
  let m = full(`(lowpass|highpass)\\(${SRC}, ${NUM}(?:, (\\d+))?\\)`, f);
  if (m) return [m[1], unq(m[2]), { hz: Number(m[3]), order: int(m[4] || 4) }];
  m = full(`(bandpass|bandstop)\\(${SRC}, ${NUM}, ${NUM}(?:, (\\d+))?\\)`, f);
  if (m) return [m[1], unq(m[2]), { lo: Number(m[3]), hi: Number(m[4]), order: int(m[5] || 4) }];
  m = full(`notch\\(${SRC}, ${NUM}\\)`, f);
  if (m) return ['notch', unq(m[1]), { hz: Number(m[2]) }];
  m = full(`(smooth|rms|envelope)\\(${SRC}, ${NUM}\\)`, f);
  if (m) return [m[1], unq(m[2]), { ms: Number(m[3]) }];
  m = full(`derivative\\(derivative\\(${SRC}\\)\\)`, f);
  if (m) return ['derivative2', unq(m[1]), {}];
  m = full(`(abs|derivative|integral)\\(${SRC}\\)`, f);
  if (m) return [m[1], unq(m[2]), {}];
  m = full(`(60 \\* )?(rate|period|height|count)\\((-?)${SRC}, ${NUM}(?:, ${NUM})?\\)`, f);
  if (m && (!m[1] || m[2] === 'rate')) {
    const below = m[3] === '-';
    const v = { level: below ? -Number(m[5]) : Number(m[5]), dir: below ? 'below' : 'above', dead: Number(m[6] || 1) };
    if (m[2] === 'rate') v.per = m[1] ? 'min' : 's';
    return [m[2], unq(m[4]), v];
  }
  m = full(`(?:${NUM} \\* )?${SRC}(?: ([+-]) ${NUM})?`, f);
  if (m) {                                            // a plain copy is a scale of 1
    const b = m[3] ? Number(m[4]) * (m[3] === '+' ? 1 : -1) : 0.0;
    return ['scale', unq(m[2]), { a: Number(m[1] || 1), b }];
  }
  m = full(`${SRC} ([-+*/]) ${SRC}`, f);
  if (m) return ['combine', unq(m[1]), { op: Object.keys(OPS).find((k) => OPS[k] === m[2]), other: unq(m[3]) }];
  return null;
}

export const unit_for = (kind, src_unit, v) => KINDS[kind][3].replace('{u}', src_unit).replace('{per}', v.per ?? 's');

/** The name a new channel gets until you type one: "Ch1 band-pass", "Ch1 band-pass 2"... */
export function auto_name(kind, src, v, taken) {
  const base = (kind === 'combine' ? `${src} ${v.op ?? ''} ${v.other ?? ''}` : `${src} ${NAMES[kind]}`).trim();
  let name = base, n = 2;
  while (taken.includes(name)) { name = `${base} ${n}`; n++; }
  return name;
}
