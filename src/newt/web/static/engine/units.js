// Units with SI prefixes (units.py): reading a typed quantity, and showing a number with the
// prefix that suits it, and symbols, which writes Ohm as Ω, a u prefix as µ and tau as τ.
import { ValueError, repr } from './num.js';

const PREFIX = { p: 1e-12, n: 1e-9, u: 1e-6, 'µ': 1e-6, 'μ': 1e-6, m: 1e-3, k: 1e3, M: 1e6 };
const QUANTITY = /^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(\S*)\s*$/i;

/** 'mV' -> [0.001, 'v']; 'V' -> [1, 'v']. Bases compare without case. */
function split_unit(u) {
  if (u.length > 1 && u[0] in PREFIX) return [PREFIX[u[0]], u.slice(1).toLowerCase()];
  return [1.0, u.toLowerCase()];
}

/** How many `target` one `typed` is, if they're the same kind of unit with different SI
 * prefixes: unit_factor('s', 'ms') == 1000. null if they differ. */
export function unit_factor(typed, target) {
  if (typed === target) return 1.0;
  const [pt, bt] = split_unit(typed), [pg, bg] = split_unit(target);
  return bt === bg ? pt / pg : null;
}

/** convert(unit) -> factor to the base unit, for a field in `unit`: that unit with any SI
 * prefix (ms, s, µs), and a prefix alone is one of the field's own unit. */
export function same_kind(unit) {
  return (typed) => {
    const f = unit_factor(typed, unit);
    if (f !== null) return f;
    if (typed in PREFIX) {
      const base = unit.length > 1 && unit[0] in PREFIX ? unit.slice(1) : unit;
      return unit_factor(typed + base, unit);
    }
    return null;
  };
}

/** '500 mV' -> [the number in base units, 'mV'], using convert(unit) -> factor or null. A bare
 * number is in `default_unit` ('' = base units). Throws ValueError. */
export function parse_quantity(text, convert, default_unit = '') {
  const m = QUANTITY.exec(String(text).replace(/,/g, ''));
  if (!m) throw new ValueError(`${repr(String(text).trim())} isn't a number`);
  const unit = m[2] || default_unit;
  const factor = unit ? convert(unit) : 1.0;
  if (factor === null) throw new ValueError(`${repr(unit)} isn't a unit this field understands`);
  return [Number(m[1]) * factor, unit];
}

/** v (in `unit`, which may itself have a prefix) shown with the largest prefix that keeps it at
 * least 1: (0.0374, "V") -> [37.4, "mV"]. 0 stays as it is. */
export function best_prefix(v, unit, prefixes = ['µ', 'm', '']) {
  const base = unit.length > 1 && unit[0] in PREFIX ? unit.slice(1) : unit;
  const in_base = v * (unit_factor(unit, base) || 1.0);
  if (in_base === 0) return [v, unit];
  const factor = (p) => (p ? PREFIX[p] : 1.0);
  const fits = prefixes.filter((p) => Math.abs(in_base) >= factor(p) * (1 - 1e-9));
  const by = (a, b) => factor(a) - factor(b);
  const p = fits.length ? [...fits].sort(by).at(-1) : [...prefixes].sort(by)[0];
  return [in_base / factor(p), p + base];
}

// Ohm and Ohms written Ω (with any prefix: kOhm is kΩ), and Greek letters spelled out (tau, Delta,
// sigma) written as letters, wherever they're typed. A capital name gives the capital letter where it
// doesn't look like a Latin one (Delta Δ, Sigma Σ, Omega Ω); the rest give the small letter.
const OHM = '(?<![A-Za-z])([pnuµμmkMG]?)[Oo][Hh][Mm][Ss]?';
const GREEK = { alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ', iota: 'ι',
  kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', omicron: 'ο', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ', upsilon: 'υ',
  phi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω' };
const GREEK_CAPITAL = { Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω' };
const GREEK_NAME = '(?<![A-Za-z0-9_])(' + Object.keys(GREEK).map((n) => `[${n[0].toUpperCase()}${n[0]}]${n.slice(1)}`).join('|') + ')';
// a u written for µ: before a unit, at the start of a unit's word (uA, uF, us, uV/s, 10 uA)
const MICRO = '(?<![A-Za-z])u(?=(?:V|A|F|s|S|Ω|Hz|m|g|L|l|W|C|T|N|Pa|mol|[Oo]hm))';
// in any other text, a u only where it is plainly a prefix: after a number or opening a unit in
// brackets or after a slash, the unit a whole word: "use" stays "use"
const MICRO_TEXT = '(?:(?<=\\d)|(?<=\\d )|(?<=[(\\[/]))u(?=(?:V|A|F|s|S|Ω|Hz|m|g|L|l|W|C|T|N|Pa|mol|[Oo]hms?)(?![A-Za-z]))';

/** text with Ohm(s) as Ω, a Greek letter's name as the letter (tau τ, Delta Δ; whole words only)
 * and a u prefix as µ: in any text only a plain prefix (10 uA, 1uF, (us)); in a unit field (unit)
 * any u starting a unit. typing: only a word already ended (something typed after it). */
export function symbols(text, typing = false, unit = false) {
  const [end_ohm, end_greek] = typing ? ['(?=[^A-Za-z])', '(?=[^A-Za-z0-9])'] : ['(?![A-Za-z])', '(?![A-Za-z0-9])'];
  text = String(text).replace(new RegExp(OHM + end_ohm, 'g'), '$1Ω');
  const micro = unit ? MICRO : (typing ? MICRO_TEXT.replace('(?![A-Za-z])', '(?=[^A-Za-z])') : MICRO_TEXT);
  text = text.replace(new RegExp(micro, 'g'), 'µ');
  return text.replace(new RegExp(GREEK_NAME + end_greek, 'g'), (m, name) => GREEK_CAPITAL[name] || GREEK[name.toLowerCase()]);
}
