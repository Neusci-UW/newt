// Every color the data is drawn in (colors.py): the channels' palette, and how a trace's
// color is adjusted to stay visible on a white or black plot. Plain "#rrggbb" strings.
import { ValueError, repr } from './num.js';

export const PALETTE = ['#FF8000', '#00BFFF', '#00FF00', '#FFFF00', '#FF0000', '#FF00FF', '#FFFFFF', '#0040FF'];
export const PALETTE_NAMES = ['Orange', 'Sky blue', 'Green', 'Yellow', 'Red', 'Magenta', 'White', 'Blue'];
export const CHOICES = [...PALETTE, '#000000'];
export const CHOICE_NAMES = [...PALETTE_NAMES, 'Black'];
export const GROUP_PALETTE = ['#0072B2', '#D55E00', '#009E73', '#CC79A7', '#E69F00', '#56B4E9', '#F0E442', '#999999'];

/** '#abc', 'abcdef' or '#ABCDEF' to '#abcdef'. */
export function normalize_color(c) {
  let h = String(c).trim().replace(/^#+/, '');
  if (h.length === 3) h = [...h].map((ch) => ch + ch).join('');
  if (h.length !== 6 || /[^0-9a-fA-F]/.test(h)) {
    throw new ValueError(`${repr(c)} isn't a color; use #rrggbb, e.g. #e69f00.`);
  }
  return '#' + h.toLowerCase();
}

/** 'orange' for palette colors, otherwise the hex code, for messages. */
export function color_label(c) {
  c = normalize_color(c);
  const i = CHOICES.findIndex((p) => normalize_color(p) === c);
  return i >= 0 ? CHOICE_NAMES[i].toLowerCase() : c;
}

/** First palette color not already used; cycles once all are taken. */
export function next_color(used) {
  const have = new Set([...used].filter(Boolean).map(normalize_color));
  for (const c of PALETTE) if (!have.has(normalize_color(c))) return normalize_color(c);
  return normalize_color(PALETTE[have.size % PALETTE.length]);
}

/** Give every channel without a color the next unused palette color, in order. */
export function fill_colors(channels) {
  for (const ch of channels) if (ch.color) ch.color = normalize_color(ch.color);
  for (const ch of channels) if (!ch.color) ch.color = next_color(channels.map((c) => c.color));
}

export const unit_color = (u) => PALETTE[u % PALETTE.length];
export const group_color = (k) => GROUP_PALETTE[k % GROUP_PALETTE.length];

// ---------------------------------------------------------------- a color as numbers
const rgb = (hex) => { const h = normalize_color(hex); return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255); };
const hex = (c) => '#' + c.map((v) => Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, '0')).join('');

function toHsv([r, g, b]) {
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h = 0;
  if (d) {
    if (mx === r) h = ((g - b) / d) % 6;
    else if (mx === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h = (h * 60 + 360) % 360;
  }
  return [h, mx ? d / mx : 0, mx];
}

function fromHsv([h, s, v]) {
  const c = v * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = v - c;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x]
    : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return [r + m, g + m, b + m];
}

/** As Qt's QColor.darker(factor) and lighter(factor): the value, in HSV, ÷ or × factor/100. */
const darker = (c, factor) => { const [h, s, v] = toHsv(c); return fromHsv([h, s, v * 100 / factor]); };
function lighter(c, factor) {
  let [h, s, v] = toHsv(c);
  v = v * factor / 100;
  if (v > 1) { s = Math.max(0, s - (v - 1)); v = 1; }
  return fromHsv([h, s, v]);
}
const lightness = (c) => (Math.max(...c) + Math.min(...c)) / 2 * 255;

/** Relative luminance (0 = black, 1 = white), as used for contrast ratios. */
function luminance(c) {
  const lin = (v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
}

const shown = new Map();

/** The color to draw a trace in. On white, too-light colors are darkened until they reach
 * about 3:1 contrast; on black, too-dark ones are lightened. */
export function display_color(color, mode) {
  const key = mode + color;
  if (shown.has(key)) return shown.get(key);
  let c = rgb(color);
  if (mode === 'light') {
    while (luminance(c) > 0.30) c = darker(c, 115);
  } else {
    while (luminance(c) < 0.02 && lightness(c) < 250) c = lightness(c) ? lighter(c, 150) : rgb('#606060');
  }
  const out = hex(c);
  shown.set(key, out);
  return out;
}

// -- color maps ------------------------------------------------------------------------
// Colors here are [r, g, b] (0 to 1), or {c: [r, g, b], a: 0 to 1} where one has an opacity;
// css() writes either for a page.
export const MAPS = {
  Viridis: ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'],
  Plasma: ['#0d0887', '#7e03a8', '#cc4778', '#f89540', '#f0f921'],
  Cividis: ['#00224e', '#434e6c', '#7d7c78', '#bcaf6f', '#fee838'],
};
export const SOLID = 'Solid', OPACITY = 'Opacity', SHADES_T = 'Shades';
export const TRIAL_STYLES = [SOLID, OPACITY, SHADES_T, ...Object.keys(MAPS)];
export const PALETTE_STYLE = 'Palette', ONE = 'One color', SHADES = 'Shades of one color', TWO = 'From one color to another';
export const GROUP_STYLES = [PALETTE_STYLE, ONE, SHADES, TWO, ...Object.keys(MAPS)];
// the colors a Groups setting is made from (saved under these keys), until you pick them
export const PICKED = { base_color: '#0072B2', first_color: '#0072B2', last_color: '#D55E00' };
export const PICKS = { [ONE]: ['base_color'], [SHADES]: ['base_color', 'light_color', 'dark_color'], [TWO]: ['first_color', 'last_color'] };
// Shades of one color: its two ends, made from the color (shade) until you pick them yourself
export const SHADE_ENDS = { light_color: 0.0, dark_color: 1.0 };
export const LEVELS = 12;
export const START = 0.12;                    // where a map starts

const clamp = (f) => Math.min(1.0, Math.max(0.0, f));
const pyround = (x) => (Math.abs(x % 1) === 0.5 ? 2 * Math.round(x / 2) : Math.round(x));     // Python's round(): halves to even
const bytes = (c) => c.map((v) => Math.round(clamp(v) * 255));

/** The color f (0 to 1) of the way from a to b (hex), as [r, g, b]. */
function mix(a, b, f) {
  const x = bytes(rgb(a)), y = bytes(rgb(b));
  return x.map((v, i) => pyround(v + (y[i] - v) * f) / 255);
}

function toHsl([r, g, b]) {
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
  if (!d) return [0, 0, l];
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h / 6, s, l];
}

function fromHsl([h, s, l]) {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(((h * 6) % 2) - 1)), m = l - c / 2, k = Math.floor(h * 6) % 6;
  const [r, g, b] = [[c, x, 0], [x, c, 0], [0, c, x], [0, x, c], [x, 0, c], [c, 0, x]][k];
  return [r + m, g + m, b + m];
}

/** Color at f (0 to 1) along its shades: pale and greyish (0) to full and deep (1), the same hue. */
export function shade(color, f) {
  const [h, s] = toHsl(rgb(color));
  f = clamp(f);
  return fromHsl([h, 0.18 + (Math.max(s, 0.55) - 0.18) * f, 0.78 - 0.42 * f]);
}

/** Map `name` at f (0 to 1). */
export function sample(name, f) {
  const stops = MAPS[name], k = (START + (1 - START) * clamp(f)) * (stops.length - 1);
  const i = Math.min(Math.trunc(k), stops.length - 2);
  return mix(stops[i], stops[i + 1], k - i);
}

/** The color you picked for a Groups setting (PICKS' keys), or its default: a shade's end
 * (SHADE_ENDS) is made from the color until it's picked. */
export function picked(looks, key) {
  if (key in SHADE_ENDS) return looks[key] || hex(shade(picked(looks, 'base_color'), SHADE_ENDS[key]));
  return looks[key] || PICKED[key];
}

/** What picking a Groups setting's color changes, {key: value}: the color itself, and for the
 * groups' color, its shades' two ends go back to being made from it. */
export const pick = (looks, key, color) => ({ [key]: color, ...(key === 'base_color' ? { light_color: '', dark_color: '' } : {}) });

/** A group's color f (0 to 1) of the way along a Groups setting. */
export function along(style, f, looks) {
  if (style === SHADES) {
    if (!Object.keys(SHADE_ENDS).some((k) => looks[k])) return shade(picked(looks, 'base_color'), f);
    return mix(picked(looks, 'light_color'), picked(looks, 'dark_color'), clamp(f));
  }
  if (style === TWO) return mix(picked(looks, 'first_color'), picked(looks, 'last_color'), clamp(f));
  return sample(style in MAPS ? style : 'Viridis', f);
}

/** Group g's color ("#rrggbb") among `names`, the groups in order: the one you gave it; else
 * along the Groups setting, by `values` ({group: its value}) or by its place among the groups
 * left showing; else (Palette) from the groups' palette. `looks` is the session's
 * (groupsfile.load). */
export function group_map_color(g, names, looks, values = null) {
  const name = g < names.length ? names[g] : null;
  if (name !== null && looks.colors[name]) return looks.colors[name];
  const way = looks.page_map;
  values = values || {};
  if (name !== null && name in values) {                    // along a value (a sent family's size)
    let left = names.filter((n) => n in values && !looks.hidden_groups.includes(n));
    if (!left.length) left = [name];
    const lo = Math.min(...left.map((n) => values[n])), hi = Math.max(...left.map((n) => values[n]));
    return hex(along(way, hi > lo ? (values[name] - lo) / (hi - lo) : 0.5, looks));
  }
  if (way === ONE) return picked(looks, 'base_color');
  if (way in MAPS || way === SHADES || way === TWO) {      // first group left showing to last
    const left = names.filter((n) => !looks.hidden_groups.includes(n));
    const place = left.includes(name) ? left.indexOf(name) : g;
    return hex(along(way, way === SHADES && left.length < 2 ? 1.0 : place / Math.max(1, left.length - 1), looks));
  }
  return group_color(g);
}

/** How solid (0 to 255) the Opacity setting (0 to 1) draws, never quite invisible. */
export const alpha = (opacity) => 255 * Math.min(1.0, Math.max(0.02, opacity));

/** How n trials in order are drawn ({c, a}, a from 0 to 1), in a group of this color. opacity
 * (0–1), when given, sets how solid they are (Opacity: the last; the first fades from a
 * seventh of it). */
export function spread(style, color, n, opacity = null) {
  const out = [];
  for (let k = 0; k < n; k++) {
    const f = Math.round(k / Math.max(1, n - 1) * (LEVELS - 1)) / (LEVELS - 1);
    const c = style in MAPS ? sample(style, f) : style === SHADES_T ? shade(color, f) : rgb(color);
    let a = 255;
    if (opacity !== null) {
      const top = alpha(opacity);
      a = Math.trunc(style === OPACITY && n > 1 ? top * (0.14 + 0.86 * f) : top);
    } else if (style === OPACITY) a = n > 1 ? Math.trunc(35 + 220 * f) : 255;
    else if (style === SOLID) a = Math.trunc(Math.max(35, 255 / n ** 0.5));        // fainter the more of them there are
    out.push({ c, a: a / 255 });
  }
  return out;
}

/** A color ({c, a}, [r, g, b] or a hex string) as CSS. */
export function css(color) {
  if (typeof color === 'string') return color;
  const [r, g, b] = bytes(color.c || color);
  return `rgba(${r},${g},${b},${(color.a ?? 1).toFixed(3)})`;
}

export function with_alpha(color, a) {
  const [r, g, b] = bytes(rgb(color));
  return `rgba(${r},${g},${b},${a.toFixed(3)})`;
}
