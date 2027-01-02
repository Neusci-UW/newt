// The DataPad's workings (padmodel.py), in the style of LabChart's DataPad: a table whose rows
// are stretches of the recording and whose columns are measurements of them.
//
// Rows (Pad.rows_mode): trial, segment, pulse, cycle, bin, spike, manual (rows added by hand).
// A column (Column) is one recipe: measure (a measurement, datapad.js, of a channel over the
// row's own stretch or its own window), duration and level (read from the stimulus that was
// sent), info (the trial's number, group…), formula (one line of the other columns).
// Text written in the fx bar is read back by parse_recipe: mean(Vm, B, last 50 ms),
// max(Vm, row), slope(Im, 100-200 ms), duration(B), else a formula (= dV / I_B).
//
// Where the Python has tuples and dicts: a segment is [letter, t0, t1, part], a window [t0, t1]
// or null, a Table's values, text, units, errors and windows are Maps by column name, and a
// Row's key() is text. compute() is async and takes `breath` (num.breather), so a long table
// lets the live view's frames through.
//
// Not yet here: the Fit measure (fitting.py: a Fit column says so), Python columns (they need
// Python: the column says so), the stimulus as a channel of its own (sent_trace, timing,
// timing_notice), combine (the Qt table's group rows), to_csv.
import * as A from './analysis.js';
import * as D from './datapad.js';
import { ValueError, commas, g, mean, median, minmax, nan_to_num, percentile, searchsorted, std } from './num.js';
import * as stimmod from './stim.js';
import * as SM from './stimmeasures.js';
import { symbols } from './units.js';

export const KINDS = { measure: 'Measure a channel', level: 'Stimulus level', duration: 'Segment duration',
  info: 'Trial info', formula: 'Formula', python: 'Python' };
export const SENT = 'Stimulus sent';
export const INFO = { trial: ['Trial', ''], group: ['Group', ''], n_in_group: ['Trial in group', ''], start: ['Row start', 'ms'],
  // the breadboard the trial was recorded from (its first part of that kind): nothing to type
  resistor: ['Board resistor', 'Ω'], capacitor: ['Board capacitor', 'F'] };
export const ROWS = { trial: 'Each trial', segment: 'Each segment', pulse: 'Each pulse', cycle: 'Each cycle',
  bin: 'Each time bin', spike: 'Each spike', manual: 'By hand' };
export const SEG_ROWS = ['segment', 'pulse', 'cycle', 'bin', 'spike'];       // the row kinds a segment letter narrows
export const MAX_ROWS = 20000;                 // more rows than this and the table drags
export const SPAN = '#span';                   // time-bin rows' "segment": a stretch of trial time dragged on the preview
export const DERIV_KEYS = ['mean', 'max', 'min', 'p2p', 'tmax', 'tmin'];
export const DERIV_NAMES = { 1: '1st derivative', 2: '2nd derivative' };
// the measurements, grouped as LabChart's column setup groups them
export const GROUPS = [['Statistics', ['mean', 'max', 'min', 'p2p', 'amp', 'start', 'end', 'sd', 'rms', 'area', 'absarea']],
  ['Timing', ['tmax', 'tmin', 'when']],
  ['Spikes', ['spikes', 'rate']],
  ['Frequency', ['freq']]];
export const NO_FIT = "The Fit measure isn't in the JavaScript version yet.";
export const NO_PYTHON = "Python columns need Python: they aren't in the JavaScript version.";

const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const WORD = '\\p{L}\\p{N}_';                  // what Python's \w takes (letters of any alphabet: τ is a name)

// ------------------------------------------------------------------------------- formulas
// What a formula is made of: names (columns, and the functions below), numbers, arithmetic,
// comparisons, calls of a name, and [ ] to pick rows. A column is a Float64Array, a column of
// comparisons a Uint8Array, and they work on whole columns at once, as numpy's do.
const fail = (name, message, more = {}) => Object.assign(new Error(message), { name, formula: true, ...more });
const syntax = () => fail('SyntaxError', 'invalid syntax', { lineno: 1, msg: 'invalid syntax' });
const ARITHMETIC = 'A formula is arithmetic on columns: numbers, + - * /, comparisons and the functions listed.';
const is_arr = (v) => v instanceof Float64Array || v instanceof Uint8Array;
const is_bool = (v) => typeof v === 'boolean' || v instanceof Uint8Array;

function number(v) {
  if (typeof v === 'function') throw fail('TypeError', "a function isn't a number: call it, like mean(x)");
  return v;
}

function map1(f, a) {
  number(a);
  return is_arr(a) ? Float64Array.from(a, f) : f(+a);
}

function map2(f, a, b, bool = false) {
  number(a); number(b);
  const aa = is_arr(a), ab = is_arr(b);
  if (!aa && !ab) { const v = f(+a, +b); return bool ? Boolean(v) : v; }
  let n = aa ? a.length : b.length;
  if (aa && ab && a.length !== b.length) {
    if (a.length === 1) n = b.length;
    else if (b.length === 1) n = a.length;
    else throw new ValueError(`operands could not be broadcast together with shapes (${a.length},) (${b.length},) `);
  }
  const out = bool ? new Uint8Array(n) : new Float64Array(n);
  const sa = aa ? (a.length === 1 ? a[0] : null) : +a, sb = ab ? (b.length === 1 ? b[0] : null) : +b;
  for (let i = 0; i < n; i++) out[i] = f(sa === null ? a[i] : sa, sb === null ? b[i] : sb);
  return out;
}

function truth(v) {
  if (is_arr(v)) {
    if (v.length > 1) throw new ValueError('The truth value of an array with more than one element is ambiguous. Use a.any() or a.all()');
    return v.length === 1 && v[0] !== 0;
  }
  return typeof v === 'function' || (v !== 0 && v !== false);          // (NaN is true, as in Python)
}

/** x as a column of numbers (one number: a column of one). */
function floats(x) {
  number(x);
  return is_arr(x) ? Float64Array.from(x) : Float64Array.of(+x);
}

const nan_stat = (f) => (x) => { const v = floats(x).filter(Number.isFinite); return v.length ? f(v) : NaN; };
const sum = (x) => { let s = 0; for (let i = 0; i < x.length; i++) s += x[i]; return s; };
const mod = (a, b) => { const r = a % b; return r !== 0 && (r < 0) !== (b < 0) ? r + b : r; };

export const FUNCS = {
  abs: (x) => map1(Math.abs, x), sqrt: (x) => map1(Math.sqrt, x), log: (x) => map1(Math.log, x),
  log10: (x) => map1(Math.log10, x), exp: (x) => map1(Math.exp, x), sin: (x) => map1(Math.sin, x),
  cos: (x) => map1(Math.cos, x), atan2: (y, x) => map2(Math.atan2, y, x),
  round: (x, d = 0) => { const k = 10 ** Math.trunc(+d); return map1((v) => A.pyround(v * k) / k, x); },
  mean: nan_stat(mean), median: nan_stat(median),
  sd: nan_stat((x) => (x.length > 1 ? std(x, 1) : NaN)),
  sem: nan_stat((x) => (x.length > 1 ? std(x, 1) / Math.sqrt(x.length) : NaN)),
  min: nan_stat((x) => minmax(x)[0]), max: nan_stat((x) => minmax(x)[1]), sum: nan_stat(sum),
  norm: (x) => {
    let top = NaN;
    for (const v of floats(x)) { const a = Math.abs(v); if (!Number.isNaN(a) && !(a <= top)) top = a; }
    return map1((v) => v / top, x);
  },
  first: (x) => {
    if (!is_arr(number(x)) || !x.length) throw fail('IndexError', 'first(x) needs a column with a row in it');
    return +x[0];
  },
  cumsum: (x) => { let s = 0; return floats(x).map((v) => (s += Number.isNaN(v) ? 0 : v)); },
  pi: Math.PI,
};
export const FUNC_HELP = {
  abs: 'abs(x): size without sign', sqrt: 'sqrt(x): square root', log: 'log(x): natural log',
  log10: 'log10(x): log base 10', exp: 'exp(x): e to the x', mean: "mean(x): the column's average",
  median: 'median(x)', sd: "sd(x): the column's standard deviation", sem: 'sem(x): standard error',
  min: "min(x): the column's smallest", max: "max(x): the column's largest",
  norm: 'norm(x): divided by the largest (largest becomes 1)', first: "first(x): the first row's value",
  cumsum: 'cumsum(x): running total', round: 'round(x)',
  prev: "prev(x): the row above's value, when that row is the same trial (blank on a trial's first row)",
  atan2: 'atan2(y, x): the angle of the point (x, y), in radians (−pi to pi)',
};

const KEYWORDS = new Set(['False', 'None', 'True', 'and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue',
  'def', 'del', 'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is', 'lambda',
  'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with', 'yield']);
const TOKEN = /\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)|([\p{L}_][\p{L}\p{N}_]*)|(\*\*|\/\/|<=|>=|==|!=|[-+*\/%()\[\],:<>&|^~.=])|(\S))/uy;
const COMPARE = { '<': (a, b) => a < b, '<=': (a, b) => a <= b, '>': (a, b) => a > b, '>=': (a, b) => a >= b,
  '==': (a, b) => a === b, '!=': (a, b) => a !== b };
const GLOBALS = new Map([['nan', NaN]]);

function tokens(text) {
  const out = [];
  let at = 0;
  while (/\S/.test(text.slice(at))) {
    TOKEN.lastIndex = at;
    const m = TOKEN.exec(text);
    if (!m) throw syntax();
    at = TOKEN.lastIndex;
    if (m[1] !== undefined) out.push({ t: 'num', v: Number(m[1]) });
    else if (m[2] !== undefined) { const id = m[2].normalize('NFKC'); out.push({ t: KEYWORDS.has(id) ? 'kw' : 'name', v: id }); }
    else if (m[3] !== undefined) out.push({ t: 'op', v: m[3] });
    else if ('"\''.includes(m[4])) throw new ValueError(ARITHMETIC);
    else throw syntax();
  }
  return out;
}

function lookup(names, id) {
  if (names.has(id)) return names.get(id);
  if (GLOBALS.has(id)) return GLOBALS.get(id);
  throw fail('NameError', `name '${id}' is not defined`);
}

function subscript(v, idx) {
  if (!is_arr(number(v))) throw fail('IndexError', "one number has no rows to pick: [ ] goes after a column's name");
  const n = v.length, Kind = v.constructor, one = (k) => (v instanceof Uint8Array ? Boolean(v[k]) : v[k]);
  const at = (i) => {
    if (!Number.isInteger(i)) throw fail('IndexError', 'a row is picked by a whole number: x[0] is the first, x[-1] the last');
    const k = i < 0 ? i + n : i;
    if (k < 0 || k >= n) throw fail('IndexError', `index ${i} is out of bounds for axis 0 with size ${n}`);
    return k;
  };
  if (idx && Array.isArray(idx.slice)) {
    const [a, b, c] = idx.slice.map((x) => (x === null ? null : Math.trunc(+number(x)))), step = c === null ? 1 : c;
    if (step === 0) throw new ValueError('slice step cannot be zero');
    const fix = (x, lo, hi) => Math.min(hi, Math.max(lo, x < 0 ? x + n : x));
    const start = step > 0 ? (a === null ? 0 : fix(a, 0, n)) : (a === null ? n - 1 : fix(a, -1, n - 1));
    const stop = step > 0 ? (b === null ? n : fix(b, 0, n)) : (b === null ? -1 : fix(b, -1, n - 1));
    const out = [];
    for (let i = start; step > 0 ? i < stop : i > stop; i += step) out.push(v[i]);
    return Kind.from(out);
  }
  if (idx instanceof Uint8Array) {
    if (idx.length !== n) throw fail('IndexError', `boolean index did not match: the column has ${n} rows, the test ${idx.length}`);
    return v.filter((_, i) => idx[i]);
  }
  if (idx instanceof Float64Array) return Kind.from(idx, (i) => v[at(i)]);
  if (typeof idx === 'boolean') throw fail('IndexError', 'a row is picked by a whole number: x[0] is the first, x[-1] the last');
  return one(at(number(idx)));
}

/** A formula compiled, once it's seen to be arithmetic and nothing more: a function of the
 * names it can use (a Map, see formula_names), giving a number or a column. No dot after a
 * name, no name starting __, nothing called but a name. ValueError says which, in the column. */
export function formula_code(expr, name = 'formula') {
  const toks = tokens(String(expr || '').trim() || 'nan');
  let p = 0;
  const is = (v, t = 'op') => p < toks.length && toks[p].t === t && toks[p].v === v;
  const eat = (v, t = 'op') => { if (is(v, t)) { p++; return true; } return false; };
  const need = (v, t = 'op') => { if (!eat(v, t)) throw syntax(); };
  const list_of = (items) => (e) => Float64Array.from(items, (x) => {
    const v = number(x(e));
    if (is_arr(v)) throw new ValueError('A list in a formula is a list of numbers: [1, 2, 3]');
    return +v;
  });

  function ternary() {
    const a = or_();
    if (!eat('if', 'kw')) return a;
    const c = or_();
    need('else', 'kw');
    const b = ternary();
    return (e) => (truth(c(e)) ? a(e) : b(e));
  }
  function or_() {
    let a = and_();
    while (eat('or', 'kw')) { const l = a, r = and_(); a = (e) => { const v = l(e); return truth(v) ? v : r(e); }; }
    return a;
  }
  function and_() {
    let a = not_();
    while (eat('and', 'kw')) { const l = a, r = not_(); a = (e) => { const v = l(e); return truth(v) ? r(e) : v; }; }
    return a;
  }
  function not_() {
    if (!eat('not', 'kw')) return comparison();
    const a = not_();
    return (e) => !truth(a(e));
  }
  function comparison() {
    const first = bit_or(), ops = [], rest = [];
    for (;;) {
      const t = toks[p];
      if (t && t.t === 'op' && own(COMPARE, t.v)) { p++; ops.push(COMPARE[t.v]); rest.push(bit_or()); }
      else if (t && t.t === 'kw' && (t.v === 'in' || t.v === 'is')) throw new ValueError(ARITHMETIC);
      else break;
    }
    if (!ops.length) return first;
    return (e) => {                                   // a < b < c: a < b and b < c
      let left = first(e), out = true;
      for (let k = 0; k < ops.length; k++) {
        const right = rest[k](e);
        out = map2(ops[k], left, right, true);
        if (k < ops.length - 1 && !truth(out)) return out;
        left = right;
      }
      return out;
    };
  }
  const logical = (f, sign) => (a, b) => {
    if (!is_bool(a) || !is_bool(b)) throw fail('TypeError', `${sign} joins comparisons, in brackets: (x > 0) ${sign} (y > 0)`);
    return map2(f, a, b, true);
  };
  const chain = (next, ops) => function level() {
    let a = next();
    for (;;) {
      const t = toks[p];
      if (!t || t.t !== 'op' || !own(ops, t.v)) return a;
      p++;
      const l = a, r = next(), f = ops[t.v];
      a = (e) => f(l(e), r(e));
    }
  };
  const term = chain(factor, { '*': (a, b) => map2((x, y) => x * y, a, b), '/': (a, b) => map2((x, y) => x / y, a, b),
    '//': (a, b) => map2((x, y) => Math.floor(x / y), a, b), '%': (a, b) => map2(mod, a, b) });
  const arith = chain(term, { '+': (a, b) => map2((x, y) => x + y, a, b), '-': (a, b) => map2((x, y) => x - y, a, b) });
  const bit_and = chain(arith, { '&': logical((x, y) => x && y, '&') });
  const bit_xor = chain(bit_and, { '^': logical((x, y) => Boolean(x) !== Boolean(y), '^') });
  const bit_or = chain(bit_xor, { '|': logical((x, y) => x || y, '|') });
  function factor() {
    if (eat('-')) { const a = factor(); return (e) => map1((v) => -v, a(e)); }
    if (eat('+')) { const a = factor(); return (e) => map1((v) => +v, a(e)); }
    if (eat('~')) {
      const a = factor();
      return (e) => {
        const v = a(e);
        if (!is_bool(v)) throw fail('TypeError', '~ turns a comparison round: ~(x > 0)');
        return typeof v === 'boolean' ? !v : Uint8Array.from(v, (x) => !x);
      };
    }
    const a = postfix();
    if (!eat('**')) return a;
    const b = factor();
    return (e) => map2(Math.pow, a(e), b(e));
  }
  function postfix() {
    let a = atom();
    for (;;) {
      if (is('(')) {
        if (!a.id) throw new ValueError('A formula calls a function by its name, like mean(x).');
        p++;
        const args = [], callee = a, id = a.id;
        while (!is(')')) {
          args.push(ternary());
          if (is('=')) throw new ValueError(`Give ${id} its values by place, without a name: ${id}(x)`);
          if (!eat(',')) break;
        }
        need(')');
        a = (e) => {
          const fn = callee(e);
          if (typeof fn !== 'function') throw fail('TypeError', `${id} is a column of numbers, not a function`);
          return fn(...args.map((x) => x(e)));
        };
      } else if (is('[')) {
        p++;
        const part = () => (is(':') || is(']') ? null : ternary());
        const v = a, i0 = part();
        if (eat(':')) {
          const i1 = part(), i2 = eat(':') ? part() : null;
          need(']');
          a = (e) => subscript(v(e), { slice: [i0, i1, i2].map((x) => (x === null ? null : x(e))) });
        } else {
          if (i0 === null) throw syntax();
          need(']');
          a = (e) => subscript(v(e), i0(e));
        }
      } else if (is('.')) {
        const t = toks[p + 1];
        throw new ValueError(`A formula can't have a dot after a name (.${t ? t.v : ''}): use a function, like mean(x).`);
      } else return a;
    }
  }
  function atom() {
    const t = toks[p++];
    if (!t) throw syntax();
    if (t.t === 'num') return () => t.v;
    if (t.t === 'name') {
      if (t.v.startsWith('__')) throw new ValueError(`A formula can't use ${t.v}: names starting __ aren't columns.`);
      const f = (e) => lookup(e, t.v);
      f.id = t.v;
      return f;
    }
    if (t.t === 'kw') {
      if (t.v === 'True' || t.v === 'False') return () => t.v === 'True';
      if (['lambda', 'None', 'for', 'await', 'yield'].includes(t.v)) throw new ValueError(ARITHMETIC);
      throw syntax();
    }
    if (t.v === '(' || t.v === '[') {
      const close = t.v === '(' ? ')' : ']', items = [];
      let list = t.v === '[';
      while (!is(close)) {
        items.push(ternary());
        if (is('for', 'kw')) throw new ValueError(ARITHMETIC);
        if (!eat(',')) break;
        list = true;
      }
      need(close);
      if (!list && items.length === 1) return items[0];
      return list_of(items);
    }
    throw syntax();
  }

  const code = ternary();
  if (p < toks.length) throw toks[p].t === 'op' && toks[p].v === '=' ? new ValueError(ARITHMETIC) : syntax();
  return code;
}

/** The other ways a formula's box may write `name`: it turns tau into τ (units.symbols), and a u
 * after a bracket or slash into µ. As the formula reads them, which folds look-alike letters (µ, μ). */
export function spellings(name) {
  const out = new Set([symbols(name), symbols('(' + name).slice(1)].map((s) => s.normalize('NFKC')));
  out.delete(name);
  return out;
}

/** What a formula can name: `names` (a Map), by each one's other spellings too (τ for a column
 * tau, π for pi). A name as it is comes first; a spelling two of them share is left out, not guessed. */
export function formula_names(names) {
  const mine = new Map([...names].map(([n, v]) => [n.normalize('NFKC'), v])), more = new Map();
  for (const n of mine.keys()) for (const s of spellings(n)) more.set(s, [...(more.get(s) || []), n]);
  const out = new Map();
  for (const [s, ns] of more) if (ns.length === 1) out.set(s, mine.get(ns[0]));
  for (const [n, v] of mine) out.set(n, v);
  return out;
}

/** A formula's value as a column of n rows: one number fills it. */
function broadcast(v, n) {
  number(v);
  if (!is_arr(v)) return new Float64Array(n).fill(+v);
  if (v.length === n) return Float64Array.from(v);
  if (v.length === 1) return new Float64Array(n).fill(v[0]);
  throw new ValueError(`operands could not be broadcast together with remapped shapes [original->remapped]: (${v.length},)  and requested shape (${n},)`);
}

// ------------------------------------------------------------------------------- windows
/** Python's f"{x:.{d}f}": halves go to the even digit, where toFixed takes them up. */
function fixed(x, d) {
  const up = Number(x).toFixed(d);
  if (d + 20 > 100) return up;
  const long = Math.abs(x).toFixed(d + 20), cut = long.length - 20;
  if (long[cut] !== '5' || /[1-9]/.test(long.slice(cut + 1))) return up;
  const kept = long.slice(0, cut).replace(/\.$/, '');
  return '02468'.includes(kept[kept.length - 1]) ? (x < 0 ? '-' : '') + kept : up;
}

/** Python's round(v, dec), dec of either sign. */
function round_to(v, dec) {
  if (dec >= 0) return Number(fixed(v, dec));
  const p = 10 ** -dec;
  return A.pyround(v / p) * p;
}

/** A time in ms as a window's label writes it: to so many figures, and never in scientific
 * notation, which parse_selection can't read back (12345 ms, in a trial past 10 s, not 1.234e+04). */
function _ms(x, figures = 4) {
  const s = g(x, figures);
  return s.includes('e') ? fixed(x, 0) : s;
}

const SEL_FIELDS = ['first', 'last', 'mode', 'a_ms', 'b_ms', 't0', 't1', 'ph0', 'ph1'];

export class Selection {
  constructor(first = '', last = '', mode = 'all', a_ms = 50.0, b_ms = 100.0, t0 = 0.0, t1 = 0.0, ph0 = 0.0, ph1 = 360.0) {
    this.first = first;            // a segment's letter; "" for a stretch of time
    this.last = last;              // the last segment of a run (same as first for one)
    this.mode = mode;              // all | first | last | range | phase (degrees ph0–ph1 of every cycle) | point
    this.a_ms = a_ms;              // first/last: how long; range: from the start + a_ms …
    this.b_ms = b_ms;              // … to the start + b_ms
    this.t0 = t0;                  // time window, s from the trial's start
    this.t1 = t1;
    this.ph0 = ph0;                // phase: from this many degrees of each cycle …
    this.ph1 = ph1;                // … to this many (the same: a point, at that phase)
  }

  static time(t0, t1) { return new Selection('', '', 'all', 50.0, 100.0, Math.min(t0, t1), Math.max(t0, t1)); }

  /** Part of every cycle of a periodic segment (B, 0–90°), measured cycle by cycle and averaged. */
  static phase(first, last, ph0, ph1) {
    return new Selection(first, last || first, 'phase', 50.0, 100.0, 0.0, 0.0, Math.min(ph0, ph1), Math.max(ph0, ph1));
  }

  is_phase() { return !this.is_time() && this.mode === 'phase'; }

  /** One moment: what the trace is at t (s). */
  static point(t) { return new Selection('', '', 'point', 50.0, 100.0, t, t); }

  is_point() { return this.is_time() && this.mode === 'point'; }

  static seg(first, last = null) { return new Selection(first, last || first); }

  is_time() { return !this.first; }

  /** Nowhere yet: a new column's window, until its segments are ticked or it's set on the preview. */
  is_unset() { return this.is_time() && !this.is_point() && this.t1 <= this.t0; }

  letters(order) {
    if (this.is_time() || !order.includes(this.first) || !order.includes(this.last)) return [];
    const i = order.indexOf(this.first), j = order.indexOf(this.last);
    return order.slice(Math.min(i, j), Math.max(i, j) + 1);
  }

  label() {
    if (this.is_unset()) return '?';
    if (this.is_point()) return `at ${_ms(this.t0 * 1000)} ms`;
    if (this.is_time()) return `${_ms(this.t0 * 1000)}-${_ms(this.t1 * 1000)} ms`;
    let s = this.first === this.last ? this.first : `${this.first}-${this.last}`;
    if (this.mode === 'first') s += `, first ${_ms(this.a_ms, 6)} ms`;
    else if (this.mode === 'last') s += `, last ${_ms(this.a_ms, 6)} ms`;
    else if (this.mode === 'range') s += `, +${_ms(this.a_ms, 6)} to +${_ms(this.b_ms, 6)} ms`;
    else if (this.mode === 'phase') s += this.ph0 === this.ph1 ? `, at ${g(this.ph0, 4)}°` : `, ${g(this.ph0, 4)}-${g(this.ph1, 4)}°`;
    return s;
  }

  /** The stretch [t0, t1] (s) this is, in a trial whose segments are `segs` (a Map, letter:
   * [t0, t1]) in `order`; null when it has none there. */
  window(segs, order) {
    if (this.is_point()) return [this.t0, this.t0];
    if (this.is_time()) return this.t1 > this.t0 ? [this.t0, this.t1] : null;
    const got = this.letters(order);              // phase: the whole of its segments (the cycles are inside)
    if (!got.length) return null;
    let a = segs.get(got[0])[0], b = segs.get(got[got.length - 1])[1];
    if (this.mode === 'first') b = Math.min(b, a + this.a_ms / 1000);
    else if (this.mode === 'last') a = Math.max(a, b - this.a_ms / 1000);
    else if (this.mode === 'range') [a, b] = [a + this.a_ms / 1000, Math.min(b, a + this.b_ms / 1000)];
    return b > a ? [a, b] : null;
  }

  to_dict() { return Object.fromEntries(SEL_FIELDS.map((k) => [k, this[k]])); }

  static from_dict(d) {
    const s = new Selection();
    for (const k of SEL_FIELDS) if (d && own(d, k)) s[k] = d[k];
    return s;
  }
}

const spans_of = (segs) => new Map(segs.map((s) => [s[0], [s[1], s[2]]]));
const order_of = (segs) => segs.map((s) => s[0]);
/** sel's stretch among these segments ([letter, t0, t1, part]), or null. */
export const sel_window = (sel, segs) => sel.window(spans_of(segs), order_of(segs));

// ------------------------------------------------------------------------------- columns
const COL_FIELDS = { name: '', kind: 'measure', key: 'mean', channel: '', sel: null, expr: '', scope: 'row', unit: '',
  over: 'window', title: '', title_auto: true, units: null, digits: 4, places: false, deriv: 0, smooth_ms: 0.0,
  fit: 'exp', fit_degree: 1, fit_get: 'τ', fit_x: '', fit_y: '' };

export class Column {
  /** name: what formulas call it, an identifier (Vrest, I_B). kind, key (measure: datapad key;
   * info: INFO key), channel, sel (where), expr (a formula), unit (the unit shown; blank: worked
   * out), over ("window", its own, or "row", the row's stretch), title (the name shown) and
   * title_auto (the title follows what it measures until you name it), digits and places (how
   * its numbers show), deriv and smooth_ms (measure: of the trace's 1st or 2nd derivative). */
  constructor(fields = {}) {
    Object.assign(this, COL_FIELDS, fields);
    if (!(this.sel instanceof Selection)) this.sel = new Selection();
  }

  /** A Fit through the table's own columns (a point per row): one number for them all, and no window. */
  fits_columns() { return this.kind === 'measure' && this.key === 'fit' && Boolean(this.fit_y); }

  fmt(v) {
    if (this.kind === 'measure' && this.key === 'spikes' && !this.places && Number.isInteger(v)) return String(v);       // a count: 8, not 8.000
    return fmt(v, this.digits, this.places);
  }

  shown() { return this.title || this.name; }

  /** The column as the fx bar writes it (parse_recipe reads it back). */
  recipe() {
    if (this.kind === 'measure') {
      const where = this.over === 'row' ? 'row' : this.sel.label();
      if (D.SPIKE_KEYS.includes(this.key)) {
        const who = this.units === null ? '' : (this.units.length === 1 && this.units[0] === -1 ? ', all units'
          : `, unit ${this.units.map((u) => u + 1).join(', ')}`);
        return `${this.key}(${where}${who})`;
      }
      if (this.key === 'when') return `when(${this.channel}, ${where}, value=${this.expr})`;
      if (this.key === 'fit') {
        const deg = this.fit === 'poly' ? `, degree=${this.fit_degree}` : '', against = this.fit_x ? `, x=${this.fit_x}` : '';
        const what = this.fit_y ? `y=${this.fit_y}${against}` : `${this.channel}, ${where}${against}`;
        return `fit(${what}, model=${this.fit}${deg}, gives=${this.fit_get})`;
      }
      return `${this.key}(${this.channel}, ${where})`;
    }
    if (this.kind === 'level') return `level(${this.sel.first || '?'})`;
    if (this.kind === 'duration') return `duration(${this.sel.label()})`;
    if (this.kind === 'info') return `info(${this.key})`;
    if (this.kind === 'formula') return '= ' + this.expr;
    const lines = this.expr.trim().split(/\r?\n/);
    return 'python: ' + lines[lines.length - 1];
  }

  to_dict() {
    const d = Object.fromEntries(Object.keys(COL_FIELDS).map((k) => [k, this[k]]));
    d.sel = this.sel.to_dict();
    d.units = this.units === null ? null : [...this.units];
    return d;
  }

  static from_dict(d) {
    d = { ...d };
    if (!own(d, 'name')) throw new TypeError('a column needs a name');
    d.sel = Selection.from_dict(d.sel);
    if (!own(d, 'title_auto')) d.title_auto = !d.title;                   // saved before titles followed: a title given was yours
    if (d.kind === 'measure' && d.key === 'tau') { d.key = 'when'; d.expr = ''; }       // the fitted τ is gone: find when, value to give
    if (d.kind === 'measure' && d.key === 'value') {                      // Value is gone: at a moment, the mean
      d.key = d.sel.is_point() || (d.over ?? 'window') !== 'window' ? 'mean' : 'start';
    }
    return new Column(Object.fromEntries(Object.keys(COL_FIELDS).filter((k) => own(d, k)).map((k) => [k, d[k]])));
  }
}

export const NAME_RE = new RegExp(`^[\\p{L}_][${WORD}]*$`, 'u');
const SEL_RE = new RegExp('^(?:(?<a>\\d*[A-Z]{1,2})(?:\\s*[-–]\\s*(?<b>\\d*[A-Z]{1,2}))?'
  + '(?:\\s*,\\s*(?<m>first|last)\\s+(?<ms>[\\d.]+)\\s*ms'
  + '|\\s*,\\s*\\+(?<ra>[\\d.]+)\\s*to\\s*\\+(?<rb>[\\d.]+)\\s*ms'
  + '|\\s*,\\s*(?<p0>[\\d.]+)\\s*[-–]\\s*(?<p1>[\\d.]+)\\s*°'
  + '|\\s*,\\s*at\\s+(?<pat>[\\d.]+)\\s*°)?'
  + '|(?<t0>[\\d.]+)\\s*[-–]\\s*(?<t1>[\\d.]+)\\s*ms'
  + '|at\\s+(?<at>[\\d.]+)\\s*ms)$');

/** A number typed in a window (Python's float()): ValueError when it isn't one. */
function float(text) {
  const v = Number(text);
  if (text === '' || Number.isNaN(v)) throw new ValueError(`could not convert string to float: '${text}'`);
  return v;
}

export function parse_selection(text) {
  const m = SEL_RE.exec(text.trim());
  if (!m) throw new ValueError(`Can't read “${text}”: try B, B-D, B, last 50 ms, B, +5 to +25 ms, 100-200 ms or at 120 ms`);
  const q = m.groups;
  if (q.at !== undefined) return Selection.point(float(q.at) / 1000);
  if (q.t0 !== undefined) return Selection.time(float(q.t0) / 1000, float(q.t1) / 1000);
  let s = Selection.seg(q.a, q.b);
  if (q.m) { s.mode = q.m; s.a_ms = float(q.ms); }
  else if (q.ra) { s.mode = 'range'; s.a_ms = float(q.ra); s.b_ms = float(q.rb); }
  else if (q.p0) s = Selection.phase(s.first, s.last, float(q.p0), float(q.p1));
  else if (q.pat) s = Selection.phase(s.first, s.last, float(q.pat), float(q.pat));
  return s;
}

// the fx bar's argument names, and other names students may reach for
const ARG = { channel: 'channel', ch: 'channel', of: 'channel',
  window: 'window', over: 'window', where: 'window', in: 'window', segment: 'window',
  seg: 'window', part: 'part', units: 'units', unit: 'units', which: 'which', value: 'value',
  model: 'model', gives: 'gives', degree: 'degree', x: 'x', y: 'y' };
const unquote = (s) => s.replace(/^["']+|["']+$/g, '');
const NAMED = new RegExp(`^([${WORD}]+)\\s*=\\s*(.*)$`, 'u');

/** Split "Vm, B, part=last 50 ms" into positional and named arguments ([list, Map]). Commas
 * inside quotes or brackets stay; quotes round a value come off. */
function _args(body) {
  const parts = [];
  let depth = 0, cur = '', quote = '';
  for (const ch of body) {
    if (quote) { cur += ch; if (ch === quote) quote = ''; }
    else if (ch === '"' || ch === "'") { quote = ch; cur += ch; }
    else if (ch === '(' || ch === '[') { depth++; cur += ch; }
    else if (ch === ')' || ch === ']') { depth--; cur += ch; }
    else if (ch === ',' && depth === 0) { parts.push(cur); cur = ''; }
    else cur += ch;
  }
  if (cur.trim()) parts.push(cur);
  const pos = [], named = new Map();
  for (const p of parts.map((x) => x.trim())) {
    const m = NAMED.exec(p);
    if (m && !/^\d/.test(m[1])) {
      const key = own(ARG, m[1].toLowerCase()) ? ARG[m[1].toLowerCase()] : null;
      if (key === null) {
        throw new ValueError(`Unknown argument ${m[1]}=: use channel=, window=, part=, units=, value=, model=, degree=, gives=, x= or y=`);
      }
      if (named.has(key)) throw new ValueError(`${m[1]}= is given twice`);
      named.set(key, unquote(m[2].trim()));
    } else {
      if (named.size) throw new ValueError('Positional arguments go before named ones: mean(Vm, B, part=last 50 ms)');
      pos.push(unquote(p));
    }
  }
  return [pos, named];
}

/** Positional arguments in `order`, then the named ones; each given once (a Map). */
function _bind(fn, pos, named, order) {
  if (pos.length > order.length) throw new ValueError(`${fn} takes at most ${order.length} arguments (${order.join(', ')})`);
  const got = new Map(pos.map((v, k) => [order[k], v]));
  for (const [k, v] of named) {
    if (!order.includes(k)) throw new ValueError(`${fn} has no ${k}=; it takes ${order.join(', ')}`);
    if (got.has(k)) throw new ValueError(`${k} is given twice (by place and by name)`);
    got.set(k, v);
  }
  return got;
}

function _where(out, window, part) {
  if (window === 'row') {
    if (part) throw new ValueError('part= needs segments: mean(Vm, B, part=last 50 ms)');
    out.over = 'row';
    return;
  }
  out.over = 'window';
  out.sel = parse_selection(window + (part ? `, ${part}` : ''));
}

function _units(text) {
  if (!text || text === 'ticked' || text === 'shown') return null;
  if (text.startsWith('all')) return [-1];
  const got = (text.match(/\d+/g) || []).map((x) => Number(x) - 1);
  if (!got.length) throw new ValueError(`Can't read units “${text}”: try units=2, units=all or units=ticked`);
  return got;
}

/** The fx bar's text as a column (a copy of c, changed). Throws ValueError, saying why.
 * Arguments go by place or by name:
 * mean(Vm, B, last 50 ms) = mean(channel=Vm, window=B, part=last 50 ms) = mean(Vm, window=B-D). */
export function parse_recipe(text, c, channels) {
  const out = Column.from_dict(c.to_dict());
  const t = text.trim();
  if (t.startsWith('python:')) return out;
  const m = new RegExp(`^([${WORD}]+)\\s*\\((.*)\\)$`, 'u').exec(t);
  const formula = () => { out.kind = 'formula'; out.expr = t.replace(/^=+/, '').trim(); return out; };
  if (m === null || t.startsWith('=')) return formula();               // = …: a formula of the columns, mean(dV) included
  const fn = m[1] === 'length' ? 'duration' : m[1];                    // (a segment's duration was once written length(B))
  if (!own(D.MEASUREMENTS, fn) && !['level', 'duration', 'info'].includes(fn)) return formula();
  if (fn === 'fit') throw new ValueError(NO_FIT);
  let [pos, named] = _args(m[2]);
  if (own(FUNCS, fn) && pos.length === 1 && !named.size && !channels.includes(pos[0])) {
    out.kind = 'formula';                       // mean(dV): the column's mean, not a measurement
    out.expr = t;
    return out;
  }
  // an old-style part after the window, written without part= ("B, last 50 ms")
  if (pos.length >= 2 && /^(first|last)\s|^\+|^(at\s+)?[\d.]+\s*([-–]\s*[\d.]+\s*)?°/.test(pos[pos.length - 1]) && !named.has('part')) {
    named.set('part', pos.pop());
  }
  if (D.SPIKE_KEYS.includes(fn)) {              // spikes(B), rate(row, units=2): from the spike sorter
    if (pos.length && channels.includes(pos[0])) pos = pos.slice(1);       // the channel is the spike sorter's anyway
    named.delete('channel');
    if (pos.length && /^(units?\b|all units)/.test(pos[pos.length - 1])) {
      const units = pos.pop().replace(/^units?\s*/, '');
      if (!named.has('units')) named.set('units', units);
    }
    const got = _bind(fn, pos, named, ['window', 'part', 'units']);
    if (!got.has('window')) throw new ValueError(`${fn} needs where: ${fn}(B), ${fn}(row) or ${fn}(window=B-D)`);
    out.kind = 'measure'; out.key = fn; out.units = _units(got.get('units'));
    _where(out, got.get('window'), got.get('part'));
    return out;
  }
  if (own(D.MEASUREMENTS, fn)) {
    const got = _bind(fn, pos, named, fn === 'when' ? ['channel', 'window', 'value'] : ['channel', 'window', 'part']);
    if (!got.has('channel') || !got.has('window')) {
      const ex = channels.length ? channels[0] : 'Vm';
      throw new ValueError(`${fn} needs a channel and where: ${fn}(${ex}, B) or ${fn}(channel=${ex}, window=B)`);
    }
    if (!channels.includes(got.get('channel'))) {
      throw new ValueError(`No channel called ${got.get('channel')}; the channels are ${channels.join(', ')}`);
    }
    out.kind = 'measure'; out.key = fn; out.channel = got.get('channel');
    if (fn === 'when') out.expr = (got.get('value') || '').trim();
    _where(out, got.get('window'), got.get('part'));
    return out;
  }
  if (fn === 'level') {
    const got = _bind(fn, pos, named, ['window']);
    if (!got.has('window')) throw new ValueError('level needs a segment: level(B) or level(window=B)');
    out.kind = 'level'; out.sel = Selection.seg(got.get('window'));
    return out;
  }
  if (fn === 'duration') {
    const got = _bind(fn, pos, named, ['window', 'part']);
    if (!got.has('window')) throw new ValueError('duration needs where: duration(B) or duration(window=B, part=first 20 ms)');
    out.kind = 'duration';
    out.sel = parse_selection(got.get('window') + (got.get('part') ? `, ${got.get('part')}` : ''));
    return out;
  }
  const got = _bind(fn, pos, named, ['which']);                         // info
  if (!own(INFO, got.get('which') ?? '')) throw new ValueError(`info takes one of ${Object.keys(INFO).join(', ')}`);
  out.kind = 'info'; out.key = got.get('which');
  return out;
}

const TAKEN = ['row', 'col', 'trace', 'seg', 'time', 'np', 'level', 'length', 'duration', 'info', 'prev'];

export function check_name(name, taken) {
  if (!NAME_RE.test(name || '')) return 'Formula names start with a letter and have only letters, digits and _ (I_B, dV, R2).';
  if (KEYWORDS.has(name) || own(FUNCS, name) || own(D.MEASUREMENTS, name) || TAKEN.includes(name)) return `“${name}” is taken by NEWT; try another.`;
  if (taken.includes(name)) return `There's already a column called ${name}.`;
  return '';
}

export function free_name(base, taken) {
  base = base.replace(new RegExp(`[^${WORD}]`, 'gu'), '_') || 'c';
  if (!NAME_RE.test(base)) base = 'c' + base;
  if (!taken.includes(base) && !check_name(base, [])) return base;
  let k = 2;
  while (taken.includes(`${base}${k}`)) k++;
  return `${base}${k}`;
}

const WORDS = { value: '', mean: 'Mean', max: 'Max', min: 'Min', p2p: 'Peak-to-Peak', amp: 'Peak Amplitude of',
  start: 'Starting', end: 'Ending', sd: 'SD of', rms: 'RMS', area: 'Sum of', absarea: 'Absolute Sum of', slope: 'Slope of',
  rise: 'Max Rise of', fall: 'Max Fall of', tmax: 'Time of Max', tmin: 'Time of Min', freq: 'Dominant Frequency of' };

/** What a channel records, in words, from its unit: Voltage, Current, else its name. */
export function quantity(channel, unit) {
  const u = (unit || '').trim();
  if (u.endsWith('V') && u.length <= 2) return 'Voltage';
  if (u.endsWith('A') && u.length <= 2) return 'Current';
  return channel;
}

/** A plain-words name for what a column measures: Mean Voltage, Total Spikes, Stimulus Level.
 * `unit` is the unit of its channel. Formulas keep their formula name. */
export function auto_title(c, unit) {
  if (c.kind === 'measure') {
    if (c.key === 'spikes') return 'Total Spikes';
    if (c.key === 'rate') return 'Spike Rate';
    if (c.key === 'when') return c.expr ? `Time to ${c.expr}` : 'Time to Value';
    let q = quantity(c.channel, unit);
    if (c.deriv) {                                    // Max dV/dt, Mean d²V/dt²
      const sym = (q === 'Voltage' || q === 'Current' ? q[0] : 'y').replace('C', 'I');
      q = c.deriv === 1 ? `d${sym}/dt` : `d²${sym}/dt²`;
    }
    if ((c.key === 'value' || c.key === 'mean') && c.over === 'window' && c.sel.is_point()) return `${q} ${c.sel.label()}`;     // a moment's mean is its value: V at 5 ms
    if (c.key === 'value') return q;
    if (c.key === 'fit') return `${c.fit_get} of ${c.fit_y || c.fit_x ? `${c.fit_y || c.channel} against ${c.fit_x || '…'}` : q} (${c.fit} fit)`;
    return `${own(WORDS, c.key) ? WORDS[c.key] : D.MEASUREMENTS[c.key][0]} ${q}`.trim();
  }
  if (c.kind === 'level') return 'Stimulus Level';
  if (c.kind === 'duration') return 'Segment Duration';
  if (c.kind === 'info') return { trial: 'Trial', group: 'Group', n_in_group: 'Trial in Group', start: 'Row Start' }[c.key] ?? c.key;
  return '';
}

/** A name with what follows its first _ as a true subscript: I_B → I<sub>B</sub>. */
export function html_name(name) {
  const at = name.indexOf('_'), sub = at < 0 ? '' : name.slice(at + 1);
  return sub ? `${name.slice(0, at)}<sub>${sub}</sub>` : (at < 0 ? name : name.slice(0, at));
}

/** A formula with the name `old` written `new_`. */
export function rename_in(expr, old, new_) {
  const esc = old.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return expr.replace(new RegExp(`(?<![${WORD}.])${esc}(?![${WORD}])`, 'gu'), () => new_);
}

/** Columns not named by hand take a name from what they measure; two the same get where they
 * measure added (Mean Voltage (B)). */
export function retitle(columns, src) {
  const used = new Map();
  for (const c of columns) {
    if (!c.title_auto) continue;
    const ch = c.kind === 'measure' && D.SPIKE_KEYS.includes(c.key) ? src.spike_channel() : c.channel;
    let t = auto_title(c, ch ? src.unit(ch) : '');
    if (t && ['measure', 'duration', 'level'].includes(c.kind) && !(c.kind === 'measure' && c.over === 'row')
        && !c.sel.is_point() && !c.fits_columns()) {
      const same = columns.some((o) => o !== c && o.title_auto && o.kind === c.kind && auto_title(o, o.channel ? src.unit(o.channel) : '') === t);
      if (same) t += ` (${c.sel.label()})`;
    }
    if (t && used.has(t)) {                   // (none at all, a Formula's: it shows its Variable name)
      const k = used.get(t) + 1;
      used.set(t, k);
      t += ` ${k}`;
    } else used.set(t, 1);
    c.title = t;
  }
}

export const MEASURE_DIGITS = 2;               // a new measurement shows this many significant figures

/** A column added from the + Column menu, named for what it measures (V, n, I_B, t_B…).
 * sel: where it measures; channel and unit: the response channel's. */
export function new_column(kind, key, taken, sel, over, channel = '', unit = '', spike_channel = '', stim_unit = '') {
  if (kind === 'measure') {
    key = key || 'mean';
    const spiky = D.SPIKE_KEYS.includes(key);
    const base = spiky ? (key === 'rate' ? 'rate' : 'n') : key === 'when' ? 't' : key === 'fit' ? 'tau' : (unit === 'V' || unit === 'mV' ? 'V' : 'y');
    return new Column({ name: free_name(base, taken), kind: 'measure', key, channel: spiky ? spike_channel : channel, sel, over, digits: MEASURE_DIGITS });
  }
  if (kind === 'level') {
    const base = stim_unit.endsWith('A') ? 'I' : 'L';
    return new Column({ name: free_name(`${base}_${sel.first || 'A'}`, taken), kind: 'level', sel: Selection.seg(sel.first || 'A') });
  }
  if (kind === 'duration') return new Column({ name: free_name(`t_${sel.first || 'x'}`, taken), kind: 'duration', sel });
  if (kind === 'info') {
    key = key || 'trial';
    return new Column({ name: free_name({ start: 't_start', resistor: 'R_board', capacitor: 'C_board' }[key] ?? key, taken), kind: 'info', key });
  }
  if (kind === 'python') return new Column({ name: free_name('p', taken), kind: 'python' });
  return new Column({ name: free_name('f', taken), kind: 'formula' });
}

/** A column of one of the quick values (a measurement of what was clicked or dragged on the
 * preview), measured over the same place in every trial. */
export function quick_column(key, channel, unit, q, taken) {
  const base = { spikes: 'n', slope: 'slope', area: 'area', p2p: 'pp' }[key] ?? (unit === 'V' || unit === 'mV' ? 'V' : 'y');
  const where = !q.is_time() ? (q.first === q.last ? q.first : `${q.first}${q.last}`) : '';
  const name = free_name(where ? `${base}_${where}` : base, taken);
  return new Column({ name, kind: 'measure', key, channel, sel: Selection.from_dict(q.to_dict()), over: 'window', digits: MEASURE_DIGITS });
}

/** Column c measures over segment `letter` (extend: from its first segment to it, B–D), all of
 * it, as highlighted (a phase picked in phase view stays); a point's value becomes the mean. */
export function window_to_segment(c, letter, extend, segs) {
  if (c.kind === 'level') c.sel = Selection.seg(letter);
  else if (extend && !c.sel.is_time()) {
    const order = order_of(segs);
    let a = c.sel.first, b = letter;
    if (order.includes(a) && order.includes(b) && order.indexOf(b) < order.indexOf(a)) [a, b] = [b, a];       // B–D, however you clicked them
    c.sel = new Selection(a, b);
  } else {
    const old = c.sel;
    c.sel = new Selection(letter, letter, old.is_phase() ? 'phase' : 'all', old.a_ms, old.b_ms, 0.0, 0.0, old.ph0, old.ph1);
    if (c.sel.is_phase() && !cycles(c.sel, segs)) c.sel.mode = 'all';       // this segment doesn't repeat: all of it
  }
  if (c.sel.first !== c.sel.last && c.sel.mode === 'range') c.sel.mode = 'all';
  if (c.kind === 'measure') {
    c.over = 'window';
    if (c.key === 'value') c.key = 'mean';        // a point's value, now over a stretch: its mean
  }
}

/** A measurement column becomes the value at moment t (s) in every trial. false: c isn't one. */
export function window_to_point(c, t) {
  if (c.kind !== 'measure') return false;
  c.sel = Selection.point(t);
  c.over = 'window';
  if (D.SPIKE_KEYS.includes(c.key) || !['mean', 'start', 'end'].includes(c.key)) c.key = 'mean';       // over one moment: its value
  return true;
}

/** Column c measures over t0 to t1 (s). false: it can't (a level, or no stretch). */
export function window_to_time(c, t0, t1) {
  if (c.kind === 'level' || t1 - t0 <= 1e-4) return false;
  c.sel = Selection.time(t0, t1);
  if (c.kind === 'measure') {
    c.over = 'window';
    if (c.key === 'value') c.key = 'mean';
  }
  return true;
}

// ------------------------------------------------------------------------------- the trials
// What the table reads from the trials (a Source, web/pad.js): trials() -> [i], trace(i,
// channel) -> [y, fs] or null, unit(channel), segments(i) -> [[letter, t0, t1, part]],
// spikes(i, units) -> times (s) or null, spike_channel(), group(i) -> [name, place in it],
// stim_units() -> [unit, per volt], duration(i).

/** The segments of every stimulus sent in a trial: [[name, start, end, part]], s from the
 * trial's start. A Simple Stimulus (or any older shape) is the Complex Stimulus it makes: a
 * baseline for its delay, then its shape. The first stimulus's segments are A, B, …; when more
 * were sent, the second's are 2A, 2B, … `onsets`: where each one really started (s), lined up
 * with the recording, null to go by its note. [] when nothing was sent. */
export function sent_segments(stimuli, onsets = null) {
  const out = [];
  let n_sent = 0;
  (stimuli || []).forEach((sent, k) => {
    const st = sent.settings;
    if (!st || !Object.keys(st).length) return;
    let s, rate;
    try {
      s = stimmod.to_segments(stimmod.from_dict(st));
      rate = Number(sent.rate);
      if (sent.rate === undefined || sent.rate === null || Number.isNaN(rate)) return;
    } catch (e) { return; }
    n_sent += 1;
    const prefix = n_sent === 1 ? '' : String(n_sent);
    const onset = onsets !== null && k < onsets.length ? onsets[k] : null;
    const start = onset === null ? Number(sent.t ?? 0.0) : onset;
    let t0 = s.delay_ms, at = stimmod.samples(s.delay_ms, rate);
    s.parts.forEach((p, j) => {
      let n;
      try { n = stimmod.part_wave(p, rate, t0).length; } catch (e) { n = stimmod.span(t0, stimmod.part_ms(p), rate); }
      out.push([prefix + stimmod.letter(j), start + at / rate, start + (at + n) / rate, p]);
      at += n;
      t0 += p.kind === 'file' ? n * 1000.0 / rate : stimmod.part_ms(p);
    });
  });
  return out;
}

/** Segments read off a stimulus channel, for a trial that didn't save what it sent: its steps
 * (_found_steps), or, when it never jumps, the stretches where it repeats, a sine say
 * (_found_cycles): [[A, start, end, part], [B, …]…] in s, as sent_segments. [] if it does neither. */
export function found_segments(y, fs, min_ms = 1.0) {
  y = nan_to_num(y);
  const steps = _found_steps(y, fs, min_ms);
  return steps.length ? steps : _found_cycles(y, fs);
}

/** Each stretch of a stimulus channel that repeats (a recorded sine or triangle), as a segment
 * of whole cycles: it starts where a cycle does (analysis.cycle_bounds) and its part says how
 * often it repeats ("freq"), so Each cycle rows and Phase windows work as on a sine that was
 * sent. A whole period before the first cycle found or after the last, swinging as far both
 * ways, is a cycle too: the first and last of a burst that starts and ends at the middle. */
function _found_cycles(y, fs) {
  const cb = A.cycle_bounds(y);
  if (!cb.length) return [];
  const [lo, hi] = percentile(y, [2, 98]);              // as cycle_bounds: how far a cycle swings
  const mid = (hi + lo) / 2, swing = (hi - lo) / 4;
  const cycle = (a, b) => {
    if (a < -1 || b > y.length) return false;           // all of it recorded (to a sample: edges fall between two)
    const i0 = Math.max(0, Math.ceil(a)), i1 = Math.min(y.length, Math.floor(b) + 1);
    if (i1 <= i0) return false;
    const [mn, mx] = minmax(y, i0, i1);
    return mx > mid + swing && mn < mid - swing;
  };
  const out = [], runs = [[cb[0]]];
  for (let k = 1; k < cb.length; k++) {                 // cycles in a row share their edge
    if (cb[k][0] !== cb[k - 1][1]) runs.push([]);
    runs[runs.length - 1].push(cb[k]);
  }
  for (const run of runs) {
    let a = run[0][0], b = run[run.length - 1][1], n = run.length;
    const period = (b - a) / n;
    while (cycle(a - period, a)) { a -= period; n += 1; }
    while (cycle(b, b + period)) { b += period; n += 1; }
    a = Math.max(a, 0.0);
    b = Math.min(b, y.length - 1.0);
    out.push([stimmod.letter(out.length), a / fs, b / fs, { kind: 'cycles', freq: fs * n / (b - a), dur: (b - a) / fs * 1000, found: true }]);
  }
  return out;
}

/** The trace cut wherever it jumps (by more than a third of its biggest swing from rest), each
 * stretch a base where it sits at rest, else a step at its level. Jumps within min_ms are one
 * edge; neighbours at the same level are one segment. [] if it never jumps. */
function _found_steps(y, fs, min_ms = 1.0) {
  const rest = SM.rest_level(y);
  if (rest === null || y.length < 3) return [];
  let swing = 0;
  for (let i = 0; i < y.length; i++) swing = Math.max(swing, Math.abs(y[i] - rest));
  if (!(swing > 0)) return [];
  const near = Math.max(1, A.pyround(min_ms / 1000 * fs)), cuts = [];
  for (let j = 1; j < y.length; j++) {                  // an edge over a few samples: one cut, where it ends
    if (!(Math.abs(y[j] - y[j - 1]) > swing / 3)) continue;
    if (cuts.length && j - cuts[cuts.length - 1] <= near) cuts[cuts.length - 1] = j;
    else cuts.push(j);
  }
  if (!cuts.length) return [];
  const edges = [0, ...cuts, y.length], stretches = [];     // [start, end, level], same-level neighbours joined
  for (let k = 0; k + 1 < edges.length; k++) {
    const a = edges[k], b = edges[k + 1];
    if (b <= a) continue;
    const level = median(y.subarray(a, b)), last = stretches[stretches.length - 1];
    if (last && Math.abs(level - last[2]) < 0.05 * swing) stretches[stretches.length - 1] = [last[0], b, median(y.subarray(last[0], b))];
    else stretches.push([a, b, level]);
  }
  if (stretches.length < 2) return [];
  return stretches.map(([a, b, level], k) => {
    const at_rest = Math.abs(level - rest) < 0.05 * swing;
    return [stimmod.letter(k), a / fs, b / fs, { kind: at_rest ? 'base' : 'step', level: at_rest ? 0.0 : round_to(level, 6),
      dur: (b - a) / fs * 1000, found: true }];
  });
}

/** Where each stimulus sent during a trial really started (s), found on the stimulus channel
 * y: its note can be up to analysis.SEARCH_S off. null for one not found there, or for all of
 * them with no stimulus channel (y null: their notes are used). */
export function send_onsets(stimuli, y, fs) {
  stimuli = stimuli || [];
  if (y === null) return stimuli.map(() => null);
  const notes = stimuli.map((s) => Number(s.t ?? 0.0));
  return stimuli.map((s, k) => {
    let sent;
    try {
      sent = A.Sent(notes[k], stimmod.waveform(stimmod.from_dict(s.settings), s.rate), s.rate);
    } catch (e) { return null; }
    return A.sent_onset(y, fs, sent, k + 1 < notes.length ? notes[k + 1] : null);
  });
}

/** A trial's segments: those of the stimuli it saved it sent (sent_segments), else, with none
 * saved, read off its stimulus channel y (found_segments; null: no channel). */
export function trial_segments(stimuli, onsets, y, fs) {
  const got = sent_segments(stimuli, onsets);
  return got.length || y === null ? got : found_segments(y, fs);
}

const SENT_KEY = /^(\d+)([A-Z]+)$/;

/** [which stimulus sent, the segment's letter] a segment's name stands for: B is the first
 * stimulus's B, 3B the third's. */
export function send_of(name) {
  const m = SENT_KEY.exec(name);
  return m ? [Number(m[1]), m[2]] : [1, name];
}

/** Which stimulus sent a row starting at t (s) belongs to: the last one started by then (the
 * first, for a whole trial). */
export function send_at(segs, t) {
  let out = 1;
  if (t === null || t === undefined) return out;
  for (const [name, t0] of segs) {
    const n = send_of(name)[0];
    if (n > out && t0 <= t + 1e-9) out = n;
  }
  return out;
}

/** The segments as a row of stimulus `send` sees them: a plain letter (B) is that stimulus's
 * own segment, a numbered one (3B) the one it names. */
export function scoped(segs, send) {
  if (send <= 1) return segs;
  const mine = segs.filter((s) => send_of(s[0])[0] === send).map((s) => [send_of(s[0])[1], ...s.slice(1)]);
  return [...mine, ...segs.filter((s) => send_of(s[0])[0] !== 1)];
}

/** The segments as row r sees them (see scoped). */
export const row_segments = (segs, r) => scoped(segs, send_at(segs, r.t0));

export class Row {
  /** trial; t0 and t1: the row's stretch, s (null: the whole trial); label: B, B·3 (the third pulse), … */
  constructor(trial, t0 = null, t1 = null, label = '') {
    this.trial = trial; this.t0 = t0; this.t1 = t1; this.label = label;
  }

  key() { return JSON.stringify([this.trial, this.t0, this.t1, this.label]); }
}

/** The pulses of a pulse (or train) segment, each from its start to the next one's. */
export function pulses(letter, t0, t1, part) {
  if (part.kind !== 'pulse') return [];
  const n = Math.max(1, Math.trunc(part.count ?? 1));
  const every = n > 1 ? Number(part.interval ?? 0.0) / 1000 : (t1 - t0), out = [];
  for (let k = 0; k < n; k++) {
    const a = t0 + k * every, b = k < n - 1 ? Math.min(t1, a + every) : t1;
    if (b > a) out.push(new Row(-1, a, b, n > 1 ? `${letter}·${k + 1}` : letter));
  }
  return out;
}

/** A formula's prev(x): each row's value of x on the row above, when that row is the same
 * trial; NaN on a trial's first row, so an interval never runs from one trial into the next. */
export function prev_in_trial(x, rows) {
  x = broadcast(x, rows.length);
  const out = new Float64Array(rows.length).fill(NaN);
  for (let k = 1; k < rows.length; k++) if (rows[k].trial === rows[k - 1].trial) out[k] = x[k - 1];
  return out;
}

// ------------------------------------------------------------------------------- the table
/** The worked-out table: rows, and each column's values, unit and error (Maps by column name). */
export class Table {
  constructor(rows) {
    this.rows = rows;
    this.values = new Map();
    this.text = new Map();
    this.units = new Map();
    this.errors = new Map();
    this.windows = new Map();                    // measure columns: the stretch each row measured
    this.skipped = rows.map(() => false);        // rows of unticked trials: listed, not measured
  }

  column(name) { return this.values.get(name) ?? new Float64Array(this.rows.length).fill(NaN); }

  trials() { return this.rows.map((r) => r.trial); }

  /** The table without the rows of these trials (a Set: the unticked ones). */
  without(trials) {
    const keep = [];
    this.rows.forEach((r, k) => { if (!trials.has(r.trial)) keep.push(k); });
    return this.take(keep);
  }

  /** These rows, in this order: the same values, just fewer or in another order. */
  take(keep) {
    const out = new Table(keep.map((k) => this.rows[k])), n = this.rows.length;
    for (const [name, v] of this.values) out.values.set(name, Float64Array.from(keep, (k) => v[k]));
    for (const [name, v] of this.text) out.text.set(name, keep.map((k) => v[k]));
    out.units = new Map(this.units);
    out.errors = new Map(this.errors);
    for (const [name, v] of this.windows) if (v.length === n) out.windows.set(name, keep.map((k) => v[k]));
    out.skipped = this.skipped.length === n ? keep.map((k) => this.skipped[k]) : keep.map(() => false);
    return out;
  }
}

/** A Source that reads each trial's trace once while a table is worked out: a table of spike or
 * time-bin rows asked for the same trace for every cell. Only the last few are kept. */
function _Traces(src) {
  const kept = new Map(), out = Object.create(src);
  out.trace = (i, channel) => {
    const key = JSON.stringify([i, channel]);
    if (!kept.has(key)) {
      if (kept.size >= 4) kept.delete(kept.keys().next().value);
      kept.set(key, src.trace(i, channel));
    }
    return kept.get(key);
  };
  return out;
}

const r6 = (x) => Math.round(x * 1e6) / 1e6;

/** The DataPad's rows, columns and how to work them out. */
export class Pad {
  constructor() {
    this.columns = [];
    this.rows_mode = 'trial';
    this.rows_seg = '';                      // segment rows: one letter, or "" for every segment
    this.rows_bin = 0.0;                     // time-bin rows: the bin's width, ms (0: not chosen yet)
    this.rows_span = null;                   // time-bin rows over a dragged stretch (rows_seg SPAN): [t0, t1], s
    this.rows_note = '';                     // why the rows are missing or cut short (set by rows())
    this.manual = [];                        // by-hand rows: {trial, t0, t1}
    // how the Qt table's rows show (the sentence over it): kept as it's saved, not used here
    this.combine = { show: 'trials', by: 'group', center: 'mean', spread: 'sd' };
    this.version = 0;                        // bumped when the recordings change (gain, fit, baseline)
    this.spike_version = 0;                  // bumped when the spikes found, or the units ticked, change
    this._skip = new Set();
    this._cache = new Map();
    // one measured cell: (version, trial, channel, measure, window) -> its value, so ticking a
    // trial, or putting the rows in another order, measures only what wasn't measured yet
    this._cells = new Map();
  }

  names() { return this.columns.map((c) => c.name); }

  get(name) { return this.columns.find((c) => c.name === name) ?? null; }

  data_changed() {
    this.version += 1;
    this._cells.clear();
  }

  /** Only the spikes changed: the spike columns are counted again; what was measured from the
   * traces themselves is kept. */
  spikes_changed() { this.spike_version += 1; }

  /** Give column c the formula name `new_`, in the formulas that use it too. */
  rename(c, new_) {
    const old = c.name;
    c.name = new_;
    for (const other of this.columns) {
      if (other.kind === 'formula' || other.kind === 'python' || (other.kind === 'measure' && other.key === 'when')) {
        other.expr = rename_in(other.expr, old, new_);
        if (other.kind !== 'python') {           // a formula may have it as τ, its name being tau
          const names = this.names();
          for (const s of spellings(old)) if (s !== new_ && !names.includes(s)) other.expr = rename_in(other.expr, s, new_);
        }
      }
      if (other.fits_columns()) {
        other.fit_x = other.fit_x === old ? new_ : other.fit_x;
        other.fit_y = other.fit_y === old ? new_ : other.fit_y;
      }
    }
    this._cache.delete(old);
  }

  // -- the recipe -----------------------------------------------------------------------
  state() {
    return { columns: this.columns.map((c) => c.to_dict()), rows: this.rows_mode, rows_seg: this.rows_seg,
      rows_bin: this.rows_bin, rows_span: this.rows_span, manual: [...this.manual], combine: { ...this.combine } };
  }

  restore(state) {
    state = state || {};
    this.columns = [];
    for (const d of state.columns || []) {
      try { this.columns.push(Column.from_dict(d)); } catch (e) { continue; }
    }
    this.rows_mode = own(ROWS, state.rows ?? '') ? state.rows : 'trial';
    this.rows_seg = state.rows_seg ?? '';
    const bin = Number(state.rows_bin || 0.0);
    this.rows_bin = Number.isNaN(bin) ? 0.0 : Math.max(0.0, bin);
    const span = Array.isArray(state.rows_span) && state.rows_span.length === 2 ? state.rows_span.map(Number) : null;
    this.rows_span = span && span[1] > span[0] ? span : null;
    this.manual = [...(state.manual || [])];
    const cb = state.combine || {};
    const by_ok = ['group', 'series', ALL_ROWS].includes(cb.by);
    this.combine = { show: own(SHOWS, cb.show ?? '') ? cb.show : (cb.by === null || cb.by === undefined || !by_ok ? 'trials' : 'means'),
      by: by_ok ? cb.by : 'group', center: cb.center === 'median' ? 'median' : 'mean',
      spread: own(SPREADS, cb.spread ?? '') ? cb.spread : 'sd' };
    this._cache.clear();
    this._cells.clear();
  }

  // -- rows ---------------------------------------------------------------------------
  /** The rows. A cycle is one period of a repeating segment, a time bin one width of the chosen
   * segment (or the whole trial), whole ones only; a spike is a moment (t0 = t1). */
  rows(src) {
    const trials = [...src.trials()];
    this.rows_note = '';
    if (this.rows_mode === 'manual') {
      const ok = new Set(trials), out = [];
      this.manual.forEach((m, k) => { if (ok.has(Math.trunc(m.trial))) out.push(new Row(Math.trunc(m.trial), Number(m.t0), Number(m.t1), `${k + 1}`)); });
      return out;
    }
    if (this.rows_mode === 'trial') return trials.map((i) => new Row(i));
    const mode = this.rows_mode, out = [], width = this.rows_bin / 1000;
    if (mode === 'bin' && !(width > 0)) {
      this.rows_note = 'Each time bin needs a width: type one (ms) beside Rows';
      return out;
    }
    const seg = mode === 'bin' || this.rows_seg !== SPAN ? this.rows_seg : '';       // (a stretch is the bins' alone)
    if (seg === SPAN && !this.rows_span) {
      this.rows_note = 'Drag across the preview: the time bins cover that stretch of every trial';
      return out;
    }
    let found = false;                           // spike rows: has the spike sorter found any yet?
    for (const i of trials) {
      let spans = src.segments(i).filter((s) => !seg || send_of(s[0])[1] === seg);       // B: B of every stimulus sent
      if (seg === SPAN) spans = [['', this.rows_span[0], Math.min(this.rows_span[1], src.duration(i)), {}]];       // the dragged stretch
      else if ((mode === 'bin' || mode === 'spike') && !seg) spans = [['', 0.0, mode === 'spike' ? Infinity : src.duration(i), {}]];       // the whole trial
      let st = mode === 'spike' ? src.spikes(i) : null;
      found = found || st !== null;
      st = st !== null ? Float64Array.from(st).sort() : null;
      for (const [letter, t0, t1, part] of spans) {
        const tag = letter ? `${letter}·` : '', room = MAX_ROWS - out.length;
        if (mode === 'segment') out.push(new Row(i, t0, t1, letter));
        else if (mode === 'pulse') for (const r of pulses(letter, t0, t1, part)) out.push(new Row(i, r.t0, r.t1, r.label));
        else if (mode === 'cycle' || mode === 'bin') {
          const step = mode === 'cycle' ? cycle_period(part) : width;
          const n = step ? Math.floor((t1 - t0) / step + 1e-6) : 0;       // whole ones only
          for (let k = 0; k < Math.max(0, Math.min(n, room)); k++) out.push(new Row(i, t0 + k * step, t0 + (k + 1) * step, `${tag}${k + 1}`));
        } else if (mode === 'spike' && st !== null) {
          Array.from(st).filter((t) => t >= t0 && t < t1).slice(0, Math.max(0, room)).forEach((t, k) => out.push(new Row(i, t, t, `${tag}${k + 1}`)));
        }
      }
      if (['cycle', 'bin', 'spike'].includes(mode) && out.length >= MAX_ROWS) {
        this.rows_note = `Only the first ${commas(MAX_ROWS)} rows are shown: pick one segment` + (mode === 'bin' ? ' or a wider bin' : '');
        break;
      }
    }
    if (mode === 'spike' && trials.length && !found) this.rows_note = 'No spikes found yet: find them in the Spikes panel (the rail on the left)';
    else if (mode === 'cycle' && trials.length && !out.length) this.rows_note = 'Nothing here repeats: Each cycle needs a sine, square, triangle or pulse train';
    return out;
  }

  // -- working it out ---------------------------------------------------------------------
  /** The table. Rows of the trials in `skip` (a Set: unticked) are listed but not measured.
   * breath: awaited between rows (num.breather). */
  async compute(src, skip = null, breath = null) {
    const rows = this.rows(src);
    src = _Traces(src);
    const tab = new Table(rows);
    skip = this._skip = new Set(skip || []);
    tab.skipped = rows.map((r) => skip.has(r.trial));
    let sig = JSON.stringify(rows.map((r) => [r.trial, r.t0, r.t1, r.label])) + `|${this.version}|${[...skip].sort((a, b) => a - b)}`;
    const segs = new Map();
    for (const r of rows) if (!segs.has(r.trial)) segs.set(r.trial, src.segments(r.trial));
    // where each stimulus was found on the stimulus channel moves its segments
    sig += JSON.stringify([...segs.keys()].sort((a, b) => a - b).map((i) => segs.get(i).map((s) => [s[0], r6(s[1]), r6(s[2])])));
    const live = new Set();
    for (const c of this.columns) {
      let key = JSON.stringify(c.to_dict()) + sig;
      if (c.kind === 'measure' && D.SPIKE_KEYS.includes(c.key)) key += `|spikes ${this.spike_version}`;
      const cached = this._cache.get(c.name);
      live.add(c.name);
      try {
        if (['measure', 'level', 'duration', 'info'].includes(c.kind) && cached && cached[0] === key
            && c.key !== 'when' && !c.fits_columns()) {                 // these can follow other columns: always worked out
          const [, values, text, unit, wins] = cached;
          tab.values.set(c.name, values);
          if (text !== null) tab.text.set(c.name, text);
          tab.units.set(c.name, unit);
          if (wins !== null) tab.windows.set(c.name, wins);
        } else {
          await this._compute(c, src, tab, segs, breath);
          this._cache.set(c.name, [key, tab.values.get(c.name), tab.text.get(c.name) ?? null, tab.units.get(c.name) ?? '',
            tab.windows.get(c.name) ?? null]);
        }
      } catch (e) {                               // a student's formula: the column says why
        if (!(e instanceof ValueError) && !(e && e.formula)) console.error(e);
        tab.values.set(c.name, new Float64Array(rows.length).fill(NaN));
        tab.errors.set(c.name, _why(e));
        this._cache.delete(c.name);
      }
      if (c.unit) tab.units.set(c.name, c.unit);
      if (!tab.units.has(c.name)) tab.units.set(c.name, '');
    }
    for (const k of [...this._cache.keys()]) if (!live.has(k)) this._cache.delete(k);
    return tab;
  }

  _window(c, r, segs) {
    if (c.over === 'row') return r.t0 !== null ? [r.t0, r.t1] : [0.0, Infinity];
    return sel_window(c.sel, segs);
  }

  async _compute(c, src, tab, segs, breath = null) {
    const rows = tab.rows, skip = this._skip;
    let out = new Float64Array(rows.length).fill(NaN);
    if (c.fits_columns() || (c.kind === 'measure' && c.key === 'fit')) throw new ValueError(NO_FIT);
    if (c.kind === 'measure' && c.deriv && !D.SPIKE_KEYS.includes(c.key)) src = DerivSource(src, c.deriv, c.smooth_ms);       // the same measures, of the derivative
    if (c.kind === 'measure') {
      const wins = [], spiky = D.SPIKE_KEYS.includes(c.key), channel = spiky ? src.spike_channel() : c.channel;
      let found = false, used = 0;
      const sts = new Map(), when = c.key === 'when';       // each trial's spikes, asked for once
      const vals = when ? this._when_values(c, tab) : null;
      for (let k = 0; k < rows.length; k++) {
        const r = rows[k], seen = row_segments(segs.get(r.trial), r), w = this._window(c, r, seen);
        wins.push(w);
        if (skip.has(r.trial)) continue;
        used += 1;
        if (spiky && !sts.has(r.trial)) sts.set(r.trial, src.spikes(r.trial, c.units));
        const st = sts.get(r.trial) ?? null;
        found = found || st !== null;
        const v = when && Number.isFinite(vals[k]) ? vals[k] : null;
        if (c.over === 'window' && c.sel.is_phase()) out[k] = measure_phase(src, r.trial, channel, c.key, c.sel, seen, st, v);
        else if (st !== null) out[k] = measure_window(src, r.trial, channel, c.key, w, st);       // (spikes can be found again: not kept)
        else {
          const cell = JSON.stringify([this.version, r.trial, channel, c.key, w, v, c.deriv, c.smooth_ms]);
          if (!this._cells.has(cell)) {
            if (this._cells.size > 500000) this._cells.clear();
            this._cells.set(cell, measure_window(src, r.trial, channel, c.key, w, st, v));
          }
          out[k] = this._cells.get(cell);
        }
        if (breath) await breath();
      }
      if (spiky && used && !found) throw new ValueError('No spikes found yet: find them in the Spikes panel (the rail on the left)');
      let missing = 0;
      rows.forEach((r, k) => { if (wins[k] === null && !skip.has(r.trial)) missing += 1; });
      if (used && missing === used) throw new ValueError(_no_window(c));
      if (used && !spiky && !out.some(Number.isFinite) && !rows.some((r) => !skip.has(r.trial) && src.trace(r.trial, channel) !== null)) {
        throw new ValueError(channel ? `These trials have no channel named ${channel}. Pick the channel again in this column's ▾.`
          : "No channel is picked: pick one in this column's ▾.");
      }
      if (missing) tab.errors.set(c.name, `${missing} row(s) have no ${c.sel.label()}: ` + _no_window(c));
      tab.windows.set(c.name, wins);
      tab.units.set(c.name, channel ? deriv_unit(D.unit_of(c.key, src.unit(channel)), c) : '');
    } else if (c.kind === 'level' || c.kind === 'duration') {
      const [units, per_v] = src.stim_units();
      rows.forEach((r, k) => {
        if (skip.has(r.trial)) return;
        const sg = row_segments(segs.get(r.trial), r);
        if (c.kind === 'level') {
          const got = c.sel.letters(order_of(sg));
          if (got.length) out[k] = Number(sg.find((s) => s[0] === got[0])[3].level ?? 0.0) * per_v;
        } else {
          const w = sel_window(c.sel, sg);
          out[k] = w ? (w[1] - w[0]) * 1000 : NaN;
        }
      });
      tab.units.set(c.name, c.kind === 'level' ? units : 'ms');
    } else if (c.kind === 'info') {
      if (c.key === 'group') tab.text.set(c.name, rows.map((r) => src.group(r.trial)[0]));
      rows.forEach((r, k) => {
        if (skip.has(r.trial)) return;
        if (c.key === 'trial') out[k] = r.trial + 1;
        else if (c.key === 'n_in_group') out[k] = src.group(r.trial)[1];
        else if (c.key === 'start') out[k] = (r.t0 || 0.0) * 1000;
        else if (c.key === 'resistor' || c.key === 'capacitor') out[k] = src.board_value ? src.board_value(r.trial, c.key) : NaN;
      });
      tab.units.set(c.name, (INFO[c.key] ?? ['', ''])[1]);
    } else if (c.kind === 'formula') {
      out = this._formula(c, tab);
    } else if (c.kind === 'python') {
      throw new ValueError(NO_PYTHON);
    }
    if (skip.size) rows.forEach((r, k) => { if (skip.has(r.trial)) out[k] = NaN; });       // unticked trials aren't analyzed
    tab.values.set(c.name, out);
  }

  /** A formula's value in each row, from the columns to its left. */
  _formula(c, tab) {
    const rows = tab.rows, env = new Map(Object.entries(FUNCS));
    env.set('prev', (x) => prev_in_trial(x, rows));
    for (const [name, v] of tab.values) env.set(name, v);
    return broadcast(formula_code(c.expr, c.name)(formula_names(env)), rows.length);
  }

  /** Time to reach value's value in each row: a number, or a formula of the columns to its left. */
  _when_values(c, tab) {
    if (!c.expr.trim()) {
      throw new ValueError("Type in Formula the level the trace has to reach, in the channel's unit: a number, "
        + 'or a formula using the columns to the left of this one');
    }
    return this._formula(c, tab);
  }
}

/** How long one cycle of a segment lasts (s): a sine's, triangle's or square's 1/freq (and that
 * of cycles found on the stimulus channel), a pulse train's interval. null for segments that
 * don't repeat. */
export function cycle_period(part) {
  const kind = part.kind;
  if (['sine', 'triangle', 'square', 'cycles'].includes(kind) && Number(part.freq || 0) > 0) return 1.0 / Number(part.freq);
  if (kind === 'pulse' && Math.trunc(part.count ?? 1) > 1 && Number(part.interval || 0) > 0) return Number(part.interval) / 1000;
  return null;
}

/** [the start of every whole cycle, the period] of the segment(s) `sel` names, or null. */
export function cycles(sel, segs) {
  const got = sel.letters(order_of(segs));
  if (!got.length) return null;
  const first = segs.find((s) => s[0] === got[0]), period = cycle_period(first[3]);
  if (period === null) return null;
  const a = first[1], b = segs.find((s) => s[0] === got[got.length - 1])[2];
  const n = Math.floor((b - a) / period + 1e-6);
  return [Array.from({ length: Math.max(0, n) }, (_, k) => a + k * period), period];
}

/** A measurement of the same part of every cycle (degrees ph0–ph1), averaged over the cycles.
 * A time (of the maximum, of the minimum) is counted from its own cycle's start. */
export function measure_phase(src, i, channel, key, sel, segs, spike_times = null, value = null) {
  const got = cycles(sel, segs);
  if (got === null) return NaN;
  const [starts, period] = got;
  let total = 0, n = 0, any = false;
  for (const s0 of starts) {
    const a = s0 + sel.ph0 / 360 * period, b = s0 + sel.ph1 / 360 * period;
    let v = measure_window(src, i, channel, key, [a, b], spike_times, value);
    if (D.TIME_KEYS.includes(key)) v -= s0 * 1000;
    if (Number.isNaN(v)) continue;
    total += v; n += 1;
    any = any || Number.isFinite(v);
  }
  return any ? total / n : NaN;
}

/** A measurement over a selection in trial i: a window, a point or a phase of every cycle. */
export function measure_sel(src, i, channel, key, sel, segs, spike_times = null, value = null) {
  if (sel.is_phase()) return measure_phase(src, i, channel, key, sel, segs, spike_times, value);
  return measure_window(src, i, channel, key, sel_window(sel, segs), spike_times, value);
}

/** y's 1st or 2nd derivative, per ms (per ms²), after a moving average smooth_ms long (0: none).
 * Noise grows with each derivative: smoothing first keeps a spike's rise from drowning in it. */
export function derivative(y, fs, order, smooth_ms = 0.0) {
  let d = Float64Array.from(y);
  const n = A.pyround(smooth_ms * fs / 1000), N = d.length;
  if (n > 1 && N > n) {                          // mirrored past the ends, so they keep their slope
    const left = Math.floor(n / 2), pad = new Float64Array(N + n - 1);
    for (let i = 0; i < pad.length; i++) {
      const j = i - left;
      pad[i] = j < 0 ? 2 * d[0] - d[-j] : (j >= N ? 2 * d[N - 1] - d[2 * (N - 1) - j] : d[j]);
    }
    const sums = new Float64Array(pad.length + 1);
    for (let i = 0; i < pad.length; i++) sums[i + 1] = sums[i] + pad[i];
    d = Float64Array.from({ length: N }, (_, i) => (sums[i + n] - sums[i]) / n);
  }
  const dt = 1000.0 / fs;                        // ms per sample
  for (let k = 0; k < Math.max(1, Math.min(2, order)); k++) {
    if (d.length > 1) {
      const out = new Float64Array(d.length), m = d.length;
      out[0] = (d[1] - d[0]) / dt;
      out[m - 1] = (d[m - 1] - d[m - 2]) / dt;
      for (let i = 1; i < m - 1; i++) out[i] = (d[i + 1] - d[i - 1]) / (2 * dt);
      d = out;
    } else d = new Float64Array(d.length).fill(NaN);
  }
  return d;
}

/** A derivative column's unit: the trace's per ms (per ms²); a time stays in ms. */
export function deriv_unit(unit, c) {
  if (!c.deriv || D.TIME_KEYS.includes(c.key) || !unit) return unit;
  return c.deriv === 1 ? `${unit}/ms` : `${unit}/ms²`;
}

/** A Source whose traces are the 1st or 2nd derivative of the real one's (each worked out once
 * per trial and channel); the rest as the real one. */
export function DerivSource(src, order, smooth_ms) {
  const made = new Map(), out = Object.create(src);
  out.trace = (i, channel) => {
    const key = JSON.stringify([i, channel]);
    if (!made.has(key)) {
      const got = src.trace(i, channel);
      made.set(key, got === null ? null : [derivative(got[0], got[1], order, smooth_ms), got[1]]);
    }
    return made.get(key);
  };
  return out;
}

export function measure_window(src, i, channel, key, w, spike_times = null, value = null) {
  if (w === null) return NaN;
  const got = src.trace(i, channel);
  if (got === null) return NaN;
  const [y, fs] = got;
  if (w[1] === w[0]) {                           // a point: the sample there
    const k = A.pyround(w[0] * fs);
    return k >= 0 && k < y.length && !D.SPIKE_KEYS.includes(key) && key !== 'when' ? y[k] : NaN;
  }
  const n = y.length;
  if (!n) return NaN;
  // half-open: the next segment's first sample isn't in it. A sample a rounding error before
  // the start is in it (or a bin one sample wide, its edge worked out as start + k × width,
  // could miss its only sample)
  const i0 = _sample(w[0] - 1e-9, fs, n, 'left');
  const i1 = Math.max(i0, _sample(Math.min(w[1], (n - 1) / fs + 1 / fs) - 0.5 / fs, fs, n, 'right'));
  if (i1 - i0 < 1) return NaN;
  const t = new Float64Array(i1 - i0);
  for (let k = 0; k < t.length; k++) t[k] = (i0 + k) / fs;
  return D.measure(key, t, y.subarray(i0, i1), fs, spike_times, value);
}

/** searchsorted(arange(n) / fs, x, side) without making all n times. */
function _sample(x, fs, n, side) {
  if (!Number.isFinite(x)) return x < 0 ? 0 : n;
  const k0 = Math.trunc(Math.min(Math.max(Math.floor(x * fs) - 2, 0), n));
  const near = Float64Array.from({ length: Math.max(0, Math.min(n, k0 + 5) - k0) }, (_, j) => (k0 + j) / fs);
  return k0 + searchsorted(near, x, side);
}

function _no_window(c) {
  if (c.sel.is_unset()) {
    return "Nowhere to measure yet. In this column's ▾, click its segments, or press Set window on the preview and click or drag there.";
  }
  if (c.sel.is_time()) return 'The window is past the end of the trial. Set it again on the preview.';
  return `Segment ${c.sel.first} isn't in these trials (they weren't sent from Complex Stimulus). `
    + 'Measure over the row (the whole trial), or set a stretch of time on the preview.';
}

function _why(e) {
  if (e && e.name === 'NameError') {
    const msg = String(e.message).replace(/name /g, '');
    return msg.slice(0, 1).toUpperCase() + msg.slice(1) + ' (check the column names)';
  }
  if (e && e.name === 'SyntaxError' && e.formula) return `Can't read line ${e.lineno}: ${e.msg}`;
  if (e instanceof ValueError) return e.message;             // NEWT's own messages say what to do
  return `${(e && e.name) || 'Error'}: ${(e && e.message) || e}`;
}

export const ALL_ROWS = '(all)';               // every row at once: one combined row (never a column's name)
export const ALL_ROWS_NAME = 'All rows';
export const NO_SERIES = '(no name)';          // the Series of a trial recorded with no Series name
export const SHOWS = { trials: 'each trial', means: 'each group', both: 'each trial and its group' };
export const GROUP_BY = { group: 'each Stimulus in each Series', series: 'each Series (stimuli pooled)', [ALL_ROWS]: 'all rows (one group)' };
export const CENTERS = { mean: 'mean', median: 'median' };
export const SPREADS = { sd: 'SD', sem: 'SEM', ci95: '95% CI', mad: 'MAD' };

// ------------------------------------------------------------------------------- summaries
/** Which summary row each row counts in (see summarize). */
export function summary_keys(tab, src, by) {
  if (by === 'group') return tab.rows.map((r) => src.group(r.trial)[0]);
  if (by === 'series' && src.series) return tab.rows.map((r) => src.series(r.trial));
  if (tab.values.has(by)) return Array.from(tab.values.get(by), (v) => fmt(v));
  if (tab.text.has(by)) return [...tab.text.get(by)];
  return tab.rows.map(() => 'all');
}

/** Mean, SEM and n of every number column, for all rows ("all"), each group ("group") or each
 * value of a column (its name: "I_B" gives the I–V points): [[key, Map(column: [mean, SEM, n])]]. */
export function summarize(tab, src, by) {
  const keys = summary_keys(tab, src, by), names = [...new Set(keys)];
  if (tab.values.has(by)) names.sort((a, b) => (a ? Number(a) : Infinity) - (b ? Number(b) : Infinity));
  return names.map((name) => {
    const stats = new Map();
    for (const [c, v] of tab.values) {
      const x = v.filter((u, k) => keys[k] === name && Number.isFinite(u)), n = x.length;
      let sem = n > 1 ? std(x, 1) / Math.sqrt(n) : NaN;
      if (n > 1 && Math.abs(sem) <= 1e-9 * Math.max(1e-300, Math.abs(mean(x)))) sem = 0.0;
      stats.set(c, [n ? mean(x) : NaN, sem, n]);
    }
    return [name, stats];
  });
}

/** Python's f"{v:.{d}e}": 1.23e+06. */
const exponent = (v, d) => v.toExponential(d).replace(/e([+-])(\d)$/, 'e$10$2');

/** A number for the table: `digits` significant figures (written out in full, so 0.0500 keeps
 * its zeros), or with places, `digits` decimal places. Very big or small numbers go in
 * scientific notation. */
export function fmt(v, digits = 4, places = false) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '';
  digits = Math.max(places ? 0 : 1, Math.trunc(digits));
  if (places) return fixed(v, digits);
  const a = Math.abs(v);
  if (a && (a >= 1e6 || a < 1e-4)) return exponent(v, digits - 1);
  if (a === 0) return digits === 1 ? '0' : '0.' + '0'.repeat(digits - 1);
  const size = (x) => Number(Math.abs(x).toExponential().split('e')[1]);       // floor(log10(|x|)), exactly
  const exp = size(a);
  let dec = digits - 1 - exp;                    // negative: round to tens, hundreds… (108 to 2 → 110)
  let r = round_to(v, dec);
  if (r && size(r) > exp) {                      // 9.99 to 2 rounds up to 10: one place fewer
    dec -= 1;
    r = round_to(v, dec);
  }
  return fixed(r, Math.max(0, dec));
}

/** A number as an export writes it: every figure that means anything (10), not the few its
 * column shows. */
export const full = (v) => (v === null || v === undefined || !Number.isFinite(v) ? '' : g(v, 10));
