// Groups: named groups of a session's trials (groupsfile.py). What you change is kept with
// the session, as its pages.json (a document in the browser's database).
import { join, store } from './store.js';

export const FILE = 'pages.json';
export const ALL = 'All trials';              // the one group when there's nothing to group by
export const ALIKE = { feats: [], by: 'n', n: 0, close: 0 };
export const SORT_KEYS = ['first', 'shape'];
export const SHAPE_SAME = 0.05;               // shape measures this close (5%) count as the same
export const SHAPE_ORDER = ['named', 'pc1', 'freq', 'width', 'count', 'len', 'amp'];       // what "shape" sorts by, in turn
// what the Analysis page keeps as it's set and writes back; the rest is changed in the file itself
export const LOOKS = ['colors', 'page_map', 'trial_map', 'base_color', 'light_color', 'dark_color', 'first_color',
  'last_color', 'trial_opacity', 'gains', 'stim_fit', 'hidden_groups', 'hidden_trials', 'shown_trials', 'order',
  'sorts', 'alike', 'avg_each', 'color_by'];

/** A name for groups put together: "A + B", or "A + 2 more". */
export function joined_name(names) {
  names = [...new Set(names)];
  return names.length === 1 ? names[0] : names.length === 2 ? names.join(' + ') : `${names[0]} + ${names.length - 1} more`;
}

/** The stimulus groups as you named them, with those Group alike stimuli joins (merged) as
 * one: [[name, trial indices, the stimulus labels in it]], in the stimuli's order. */
export function entries(auto, d) {
  const renamed = d.renamed || {}, labels = new Set(auto.map(([label]) => label));
  const sets = (d.merged || []).map((m) => m.filter((x) => labels.has(x)));
  const where = new Map();
  sets.forEach((m, k) => { if (m.length > 1) for (const x of m) where.set(x, k); });
  const out = [], at = new Map();
  for (const [label, trials] of auto) {
    const k = where.get(label);
    if (k === undefined) out.push([renamed[label] ?? label, [...trials], [label]]);
    else if (at.has(k)) { out[at.get(k)][1].push(...trials); out[at.get(k)][2].push(label); }
    else { at.set(k, out.length); out.push(['', [...trials], [label]]); }
  }
  return out.map(([name, bl, ls]) => [ls.length > 1 ? joined_name(ls.map((x) => renamed[x] ?? x)) : name, bl.sort((a, b) => a - b), ls]);
}

/** The groups holding more than one stimulus: {name: "alike"} if Group alike stimuli joined
 * them (until Keep these groups), {name: "combined"} if you did. */
export function kinds(auto, d) {
  const count = new Map(), alike = new Set();
  for (const [name, , labels] of entries(auto, d)) {
    count.set(name, (count.get(name) || 0) + labels.length);
    if (labels.length > 1) alike.add(name);
  }
  return Object.fromEntries([...count].filter(([, n]) => n > 1).map(([name]) => [name, alike.has(name) ? 'alike' : 'combined']));
}

/** Trials just recorded start unticked in Analysis: students find and tick them. */
export function untick(folder, stems) {
  const d = load(folder);
  d.hidden_trials = [...d.hidden_trials.filter((s) => !stems.includes(s)), ...stems];
  d.shown_trials = d.shown_trials.filter((s) => !stems.includes(s));
  save(folder, d);
}

export function load(folder) {
  const out = { renamed: {}, moved: {}, colors: {}, page_map: '', trial_map: '', base_color: '', light_color: '',
    dark_color: '', first_color: '', last_color: '', trial_opacity: 0, gains: {}, stim_fit: '', hidden_groups: [],
    hidden_trials: [], shown_trials: [], order: [], sorts: [], alike: { ...ALIKE, feats: [] }, merged: [], avg_each: false,
    organize: '', color_by: '' };
  if (folder === null || folder === undefined) return out;
  try {
    const d = store.doc(join(folder, FILE));
    if (!d || typeof d !== 'object') return out;
    const strs = (o) => Object.fromEntries(Object.entries(o || {}).map(([k, v]) => [String(k), String(v)]));
    out.renamed = Object.fromEntries(Object.entries(d.renamed || {}).map(([k, v]) => [k === 'Blocks' ? ALL : String(k), String(v)]));
    out.moved = strs(d.moved);
    out.colors = strs(d.colors);
    out.page_map = String(d.page_map ?? '');
    out.trial_map = String(d.trial_map ?? '');
    for (const key of ['base_color', 'light_color', 'dark_color', 'first_color', 'last_color']) out[key] = String(d[key] ?? '');
    out.trial_opacity = Math.trunc(Number(d.trial_opacity) || 0);
    out.gains = Object.fromEntries(Object.entries(d.gains || {}).map(([k, v]) => [String(k), Number(v)]));
    out.stim_fit = String(d.stim_fit ?? '');
    for (const key of ['hidden_groups', 'hidden_trials', 'shown_trials', 'order']) out[key] = (d[key] || []).map(String);
    out.sorts = (d.sorts || []).filter(([k]) => SORT_KEYS.includes(k)).map(([k]) => [String(k), 1]).slice(0, 1);
    const a = d.alike || {};
    out.alike = { feats: (a.feats || []).map(String), by: a.by === 'close' ? 'close' : 'n', n: Math.trunc(Number(a.n) || 0), close: Math.trunc(Number(a.close) || 0) };
    out.merged = (d.merged || []).map((m) => m.map(String));
    out.avg_each = Boolean(d.avg_each);
    out.organize = d.organize === 'time' ? 'time' : '';
    out.color_by = d.color_by === 'series' ? 'series' : '';
  } catch (e) { /* as it is so far */ }
  return out;
}

export function save(folder, d) { store.set_doc(join(folder, FILE), JSON.parse(JSON.stringify(d))); }

/** The groups: [[name, trial indices]], from the stimulus groups (`auto`; empty when there's
 * nothing to group by, which makes one group) and what you changed. Stimulus groups keep their
 * order; groups you made come after; empty ones go. */
export function apply(auto, stems, d) {
  if (!auto.length || d.organize === 'time') auto = [[ALL, stems.map((_, i) => i)]];     // by start time: all in one group
  const moved = d.moved || {}, groups = new Map();
  const into = (name) => { if (!groups.has(name)) groups.set(name, []); return groups.get(name); };
  for (const [name, trials] of entries(auto, d)) into(name).push(...trials.filter((i) => !(stems[i] in moved)));
  stems.forEach((stem, i) => { if (stem in moved) into(moved[stem]).push(i); });
  return [...groups].filter(([, trials]) => trials.length).map(([name, trials]) => [name, trials.sort((a, b) => a - b)]);
}

/** The groups in the order asked for: sorted, if `sorts` says so, by measure(trials) (an
 * object of measures), ties by the next sort, groups without that measure last; otherwise your
 * order, and any you haven't placed after those. */
export function arrange(shown, d, measure) {
  const sorts = d.sorts || [];
  const keep = (cmp) => shown.map((gr, k) => [gr, k]).sort((a, b) => cmp(a[0], b[0]) || a[1] - b[1]).map(([gr]) => gr);
  if (sorts.length) {
    const values = new Map(shown.map(([name, trials]) => [name, measure(trials) || {}]));
    return keep((a, b) => {
      for (const [k, way] of sorts) {
        const shape = k === 'shape';
        for (const sub of shape ? SHAPE_ORDER : [k]) {
          let va = values.get(a[0])[sub], vb = values.get(b[0])[sub];
          const ma = va === null || va === undefined || Number.isNaN(va), mb = vb === null || vb === undefined || Number.isNaN(vb);
          if (ma || mb) {
            if (ma !== mb) return ma ? 1 : -1;                    // without that measure: last
            continue;
          }
          va = Number(va); vb = Number(vb);
          if (shape && Math.abs(va - vb) <= SHAPE_SAME * Math.max(Math.abs(va), Math.abs(vb))) continue;   // the same shape, but for noise
          if (va !== vb) return va < vb ? -way : way;
        }
      }
      return 0;
    });
  }
  const order = new Map((d.order || []).map((name, r) => [name, r]));
  return keep((a, b) => (order.get(a[0]) ?? order.size) - (order.get(b[0]) ?? order.size));
}

/** The name of trial i's stimulus group (where it goes if it isn't moved). */
export function auto_group(auto, i, d) {
  const hit = entries(auto, d).find(([, trials]) => trials.includes(i));
  return hit ? hit[0] : (d.renamed || {})[ALL] ?? ALL;
}

/** Rename group `old` to `fresh`: its stimulus group's name, and any trials moved into it. */
export function rename(auto, d, old, fresh) {
  fresh = fresh.trim();
  if (!fresh || fresh === old) return d;
  const renamed = { ...(d.renamed || {}) };
  for (const [name, , labels] of entries(auto.length ? auto : [[ALL, []]], d)) if (name === old) for (const label of labels) renamed[label] = fresh;
  const swap = (n) => (n === old ? fresh : n);
  return { ...d, renamed, moved: Object.fromEntries(Object.entries(d.moved || {}).map(([stem, gr]) => [stem, swap(gr)])),
    colors: Object.fromEntries(Object.entries(d.colors || {}).map(([gr, c]) => [swap(gr), c])),
    order: (d.order || []).map(swap), hidden_groups: (d.hidden_groups || []).map(swap) };
}

/** Put trial i in `group` (an existing group's name or a new one). Back on its stimulus group,
 * it's no longer counted as moved. */
export function move(auto, stems, d, i, group) {
  group = group.trim();
  const moved = { ...(d.moved || {}) };
  if (!group || group === auto_group(auto, i, d)) delete moved[stems[i]];
  else moved[stems[i]] = group;
  return { ...d, renamed: { ...(d.renamed || {}) }, moved };
}

/** Make these groups one, named `fresh` (or after them all). Split puts them back. */
export function combine(auto, d, names, fresh = '') {
  names = [...new Set(names)];
  if (names.length < 2) return d;
  fresh = fresh.trim() || joined_name(names);
  for (const name of names) d = rename(auto, d, name, fresh);
  return d;
}

/** A group you combined back into its stimuli, each under its stimulus's own name. */
export function split(auto, d, name) {
  const labels = entries(auto, d).filter(([n, , ls]) => n === name && ls.length === 1).map(([, , ls]) => ls[0]);
  if (labels.length < 2) return d;
  return { ...d, renamed: Object.fromEntries(Object.entries(d.renamed || {}).filter(([k]) => !labels.includes(k))) };
}

/** The groups Group alike stimuli made, kept as groups you made, and the map joins nothing
 * more for now. */
export function keep(auto, d) {
  const renamed = { ...(d.renamed || {}) };
  for (const [name, , labels] of entries(auto, d)) if (labels.length > 1) for (const label of labels) renamed[label] = name;
  return { ...d, renamed, merged: [], alike: { ...ALIKE, ...(d.alike || {}), n: 0, close: 0 } };
}
