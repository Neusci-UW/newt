// What the Analysis charts draw (chartplan.py): the trials left out of everything
// (hidden_trials), which ticked trials show as their group's average and which on their own
// (ticked, plan), each trial's color (trial_colors), and a trace shrunk to two points per
// screen column, its min and max (envelope), so a page never gets the raw samples.
import * as colors from './colors.js';

/** The trials left out of everything (a Set): those of unticked groups, and those you
 * unticked, but not those you ticked yourself. shown: [[group name, its trials]]. */
export function hidden_trials(shown, stems, looks) {
  const out = new Set();
  for (const [name, trials] of shown) if (looks.hidden_groups.includes(name)) for (const i of trials) out.add(i);
  stems.forEach((s, i) => {
    if (looks.hidden_trials.includes(s)) out.add(i);
    else if (looks.shown_trials.includes(s)) out.delete(i);
  });
  return out;
}

/** [the trials ticked, the groups shown as averages], or [[], []] when everything is. */
export function ticked(shown, hidden, hidden_groups) {
  const every = shown.flatMap(([, trials]) => trials).sort((a, b) => a - b);
  const picked = every.filter((i) => !hidden.has(i));
  if (picked.length === every.length) return [[], []];
  return [picked, shown.filter(([n, trials]) => trials.length && (!trials.some((i) => hidden.has(i))
    || (!hidden_groups.includes(n) && trials.some((i) => !hidden.has(i))))).map(([n]) => n)];
}

/** What to draw of the chosen trials: [[[group number, name, its trials]] to average, the
 * trials to show on their own]. each(entry), when given, splits one group's entry into several. */
export function plan(shown, chosen, picked, groups_picked, each = null) {
  const wanted = new Set(chosen);
  let averaged = shown.map(([name, trials], g) => [g, name, trials.filter((i) => wanted.has(i))])
    .filter(([, name], g) => !picked.length || groups_picked.includes(name)).filter((a) => a[2].length);
  if (each !== null) averaged = averaged.flatMap(each);
  const done = new Set(averaged.flatMap((a) => a[2]));
  return [averaged, chosen.filter((i) => !done.has(i))];
}

/** How each of these trials is drawn (a Map, trial: {c, a}): in order within its group, by the
 * Trials setting `style`, from its group's color (group_color(g)). */
export function trial_colors(shown, trials, group_color, style, opacity) {
  const out = new Map();
  shown.forEach(([, members], g) => {
    const rows = trials.filter((i) => members.includes(i));
    colors.spread(style, group_color(g), rows.length, opacity).forEach((c, k) => out.set(rows[k], c));
  });
  const rest = trials.filter((i) => !out.has(i));
  colors.spread(style, group_color(0), rest.length, opacity).forEach((c, k) => out.set(rest[k], c));
  return out;
}

// ------------------------------------------------------------------------- shrinking traces
/** Where each screen column starts, in samples, for samples i0 to i1 on `cols` columns; null
 * when there are few enough samples to send them all. */
export function columns(i0, i1, cols) {
  const m = i1 - i0;
  if (m <= 2 * cols) return null;
  return Int32Array.from({ length: cols }, (_, k) => i0 + Math.floor(k * m / cols));
}

/** The times (s) of envelope()'s points: two per column, at its start and its middle. */
export function envelope_x(i0, i1, cols, fs) {
  const edges = columns(i0, i1, cols);
  if (edges === null) return Float64Array.from({ length: Math.max(0, i1 - i0) }, (_, k) => (i0 + k) / fs);
  const x = new Float64Array(2 * edges.length), half = Math.max(1, Math.floor(Math.floor((i1 - i0) / cols) / 2));
  edges.forEach((e, k) => { x[2 * k] = e / fs; x[2 * k + 1] = (e + half) / fs; });
  return x;
}

/** Samples i0 to i1 of y (NaN past its end) as two points per screen column (Float32Array).
 * how: "zigzag", the column's min and max, alternating so one line runs through every column;
 * "low" or "high", its min (or max) twice, for a band's edges. */
export function envelope(y, i0, i1, cols, how = 'zigzag') {
  const edges = columns(i0, i1, cols);
  if (edges === null) {
    const out = new Float32Array(Math.max(0, i1 - i0)).fill(NaN);
    for (let i = i0; i < Math.min(i1, y.length); i++) out[i - i0] = y[i];
    return out;
  }
  const out = new Float32Array(2 * edges.length).fill(NaN), end = Math.min(i1, y.length);
  for (let k = 0; k < edges.length && edges[k] < y.length; k++) {
    const b = k + 1 < edges.length && edges[k + 1] < y.length ? edges[k + 1] : end;
    let lo = NaN, hi = NaN;                       // (missing samples are left out, as fmin and fmax leave them)
    for (let i = edges[k]; i < b; i++) { const v = y[i]; if (!(v >= lo)) lo = v === v ? v : lo; if (!(v <= hi)) hi = v === v ? v : hi; }
    if (how === 'low') { out[2 * k] = out[2 * k + 1] = lo; } else if (how === 'high') { out[2 * k] = out[2 * k + 1] = hi; }
    else if (k % 2) { out[2 * k] = hi; out[2 * k + 1] = lo; }       // odd columns go max then min: one zigzag
    else { out[2 * k] = lo; out[2 * k + 1] = hi; }
  }
  return out;
}
