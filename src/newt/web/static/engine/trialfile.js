// Reading and writing one trial (trialfile.py). The Python keeps each trial as an HDF5
// file; here it's a record in the store (store.js) with the same attributes, so what these
// functions give back has the same shape in both.
//
// A trial's attributes: sample_rate, hardware_timed, device, backend, terminal_config,
// start_time, label, channel_names, physical, units, scale, offset, colors, input_range
// (where the device has one), and, as JSON text as the files hold them, stimuli (what was
// sent), split_from and board.
import { PALETTE, normalize_color } from './colors.js';
import { g } from './num.js';
import { join, parent, stem, store } from './store.js';

export const EDITS = 'trial_edits.json';
export const LIMIT_EDGE = 0.01;       // a sample within this much of the input range's width of either end is at the limit
const KNOWN_RANGES = { nidaqmx: [-10.0, 10.0], multichannelio: [-10.0, 10.0], audio: [-1.0, 1.0] };

const entry_of = (path) => {
  const e = store.trials.get(path);
  if (!e) throw new Error(`${path.split('/').pop()} isn't there any more.`);
  return e;
};
const by_time = (comments) => [...comments].sort((a, b) => a.t - b.t);
const json = (text, otherwise) => { try { return JSON.parse(text); } catch (e) { return otherwise; } };

// -- edits kept beside the trials ----------------------------------------------------
const edits = (folder) => store.docs.get(join(folder, EDITS)) || {};

export function load_edits(folder) {
  const d = store.doc(join(folder, EDITS), {});
  return { comments: { ...(d.comments || {}) }, colors: { ...(d.colors || {}) } };
}

function save_edits(folder, d) {
  d = Object.fromEntries(Object.entries(d).filter(([, v]) => v && Object.keys(v).length));
  if (!Object.keys(d).length) store.delete_doc(join(folder, EDITS));
  else store.set_doc(join(folder, EDITS), d);
}

/** A trial as read (read_trial or trial_info), with its edited comments and colors. */
export function with_edits(path, trial) {
  const e = edits(parent(path));
  const comments = (e.comments || {})[stem(path)];
  const colors = (e.colors || {})[stem(path)];
  if (comments === undefined && !(colors && Object.keys(colors).length)) return trial;
  const out = { ...trial };
  if (comments !== undefined) {
    if ('comments' in out) out.comments = by_time(comments).map((c) => [Number(c.t), String(c.text)]);
    if ('n_comments' in out) out.n_comments = comments.length;
  }
  if (colors && Object.keys(colors).length) {
    out.colors = out.channel_names.map((n, i) => colors[n] ?? out.colors[i]);
  }
  return out;
}

// -- the input limit ------------------------------------------------------------------
/** Which channels of `volts` (a row each, as the device measured them) reach their input
 * limit: `limits` is each one's [lowest, highest] V. A device can't measure past its range,
 * so a trace that gets there is cut off flat (clipped). */
export function at_limit(volts, limits) {
  if (volts.length !== limits.length) return limits.map(() => false);
  return limits.map(([lo, hi], k) => {
    const row = volts[k], edge = LIMIT_EDGE * (hi - lo);
    if (!row.length) return false;
    let mn = Infinity, mx = -Infinity;
    for (let i = 0; i < row.length; i++) { const v = row[i]; if (v < mn) mn = v; if (v > mx) mx = v; }
    return mx >= hi - edge || mn <= lo + edge;
  });
}

/** For the status line: "Vm is at the ±10 V input limit: it may be clipped". `hits` is
 * [[channel, [lowest, highest] V]]; "" when there are none. */
export function limit_note(hits) {
  if (!hits.length) return '';
  const names = hits.map((h) => h[0]).join(', ');
  const ranges = new Set(hits.map((h) => JSON.stringify(h[1].map(Number))));
  const [lo, hi] = JSON.parse([...ranges][0]);
  const size = ranges.size > 1 ? '' : lo === -hi ? `±${g(hi)} V ` : `${g(lo)} to ${g(hi)} V `;
  return `${names} ${hits.length === 1 ? 'is' : 'are'} at the ${size}input limit: ${hits.length === 1 ? 'it' : 'they'} may be clipped`;
}

/** Each channel's input range in V: what the trial says, else its device's when that's
 * known; null when it isn't (an imported or simulated trial). */
function limits_of(attrs, n) {
  if ('input_range' in attrs) {
    const lim = attrs.input_range;
    return Array.isArray(lim) && lim.length === n && lim.every((r) => r.length === 2) ? lim : null;
  }
  const known = KNOWN_RANGES[attrs.backend ?? ''];
  return known ? Array.from({ length: n }, () => [...known]) : null;
}

// -- reading --------------------------------------------------------------------------
/** Saved trace colors, or palette colors for trials recorded before colors were saved. */
function colors_of(attrs, n) {
  const saved = attrs.colors || [];
  return Array.from({ length: n }, (_, i) => {
    try { return normalize_color(saved[i]); } catch (e) { return normalize_color(PALETTE[i % PALETTE.length]); }
  });
}

/** A trial's series, from its attributes: the Series name typed on the Record page ("Cell
 * 1"). Trials from before that existed have no label: the name typed for their stimulus was it. */
export function series_name(a, stimuli = null) {
  if ('label' in a) return String(a.label).trim();
  if (stimuli === null) stimuli = json(a.stimuli ?? '[]', []);
  for (const s of stimuli) {
    const n = String((s.settings || {}).name ?? '').trim();
    if (n) return n;
  }
  return '';
}

/** What the trial says of itself, without its samples (no edits). */
export function file_info(path) {
  const e = entry_of(path), a = e.attrs, fs = Number(a.sample_rate);
  return {
    channel_names: a.channel_names.map(String),
    physical: a.physical.map(String),
    units: a.units.map(String),
    scale: a.scale.map(Number),
    offset: a.offset.map(Number),
    colors: colors_of(a, a.channel_names.length),
    sample_rate: fs,
    n_samples: e.n,
    duration_s: fs > 0 ? e.n / fs : NaN,
    n_comments: e.comments.length,
    start_time: String(a.start_time),
    device: String(a.device),
    backend: String(a.backend),
    terminal_config: 'terminal_config' in a ? String(a.terminal_config) : null,
    label: 'label' in a ? String(a.label) : '',          // the Series name, e.g. "Cell 1" (Record page)
    series: series_name(a),
    board: 'board' in a ? json(a.board, []) : [],
  };
}

/** Metadata of one trial, without loading its samples, with your edits. */
export const trial_info = (path) => with_edits(path, file_info(path));

/** How many stimuli were sent during a trial (0 if it can't be read). */
export function stimuli_count(path) {
  const e = store.trials.get(path);
  return e ? (json(e.attrs.stimuli ?? '[]', [])).length : 0;
}

/** One trial as it was recorded, scaled, as float32 to keep memory down (no edits). */
export async function read_file(path) {
  const e = await store.load(path), a = e.attrs, fs = Number(a.sample_rate);
  const n = e.t ? Math.min(e.n, e.t.length) : e.n;
  const data = e.raw.map((row, k) => {
    const sc = Number(a.scale[k]), off = Number(a.offset[k]), out = new Float32Array(n);
    for (let i = 0; i < n; i++) out[i] = row[i] * sc + off;
    return out;
  });
  let t = e.t ? e.t.subarray(0, n) : null;
  if (t === null) {
    t = new Float64Array(n);
    for (let i = 0; i < n; i++) t[i] = i / fs;
  }
  const lim = limits_of(a, e.raw.length);
  const hits = lim ? at_limit(e.raw, lim) : [];
  return {
    t, data, comments: e.comments.map((c) => [Number(c.t), String(c.text)]), sample_rate: fs,
    channel_names: a.channel_names.map(String),
    units: a.units.map(String),
    scale: a.scale.map(Number),
    backend: 'backend' in a ? String(a.backend) : '',
    colors: colors_of(a, a.channel_names.length),
    terminal_config: 'terminal_config' in a ? String(a.terminal_config) : null,
    duration_s: n ? t[n - 1] : 0.0,
    stimuli: json(a.stimuli ?? '[]', []),        // what was sent (Recorder.add_stimulus)
    series: series_name(a),
    old_names: !('label' in a),                  // an older trial: its stimulus's name was its series
    board: json(a.board ?? '[]', []),
    // channels that reach their input limit, [[name, [lowest, highest] V]]: see limit_note
    at_limit: hits.flatMap((hit, k) => (hit ? [[String(a.channel_names[k]), lim[k].map(Number)]] : [])),
  };
}

/** One trial for review, with your edits. */
export const read_trial = async (path) => with_edits(path, await read_file(path));

/** A trial's comments as [{t, sample_index, text}], in time order, with your edits. */
export function read_comments(path) {
  const edited = (edits(parent(path)).comments || {})[stem(path)];
  return by_time(edited !== undefined ? edited : entry_of(path).comments).map((c) => ({ ...c }));
}

// -- changing (beside the trial) ------------------------------------------------------
/** Set a trial's comments. The trial keeps the ones typed while recording; these are kept
 * beside it, in trial_edits.json. */
export function write_comments(path, comments) {
  const d = load_edits(parent(path));
  d.comments[stem(path)] = by_time(comments).map((c) => ({ t: Number(c.t), sample_index: Math.trunc(c.sample_index), text: String(c.text) }));
  save_edits(parent(path), d);
}

/** Set the color of channels (by name) of these trials, beside them. Returns the trials
 * that couldn't be read. */
export function recolor_trials(trials, colors) {
  const failed = [], by_folder = new Map();
  for (const b of trials) {
    let names;
    try { names = file_info(b).channel_names; } catch (e) { failed.push(b); continue; }
    if (!by_folder.has(parent(b))) by_folder.set(parent(b), load_edits(parent(b)));
    const d = by_folder.get(parent(b));
    const mine = { ...(d.colors[stem(b)] || {}) };
    for (const n of names) if (n in colors) mine[n] = normalize_color(colors[n]);
    d.colors[stem(b)] = mine;
  }
  for (const [folder, d] of by_folder) save_edits(folder, d);
  return failed;
}

/** Give channel `name` of these trials a new unit and scale (units per volt at the input),
 * in the trials themselves: the recorded volts stay as they were. Its offset follows the
 * scale. Returns the trials that couldn't be changed. */
export function rescale_trials(trials, name, units, scale) {
  const failed = [];
  for (const b of trials) {
    const e = store.trials.get(b);
    if (!e) { failed.push(b); continue; }
    const a = e.attrs, k = a.channel_names.indexOf(name);
    if (k < 0) continue;
    if (a.scale[k]) a.offset[k] *= scale / a.scale[k];
    a.scale[k] = Number(scale);
    a.units[k] = units;
    store.touch_trial(b);
  }
  return failed;
}

// -- writing ---------------------------------------------------------------------------
/** A new trial of samples lo:hi of trial `src`, as recorded: its attributes with `attrs` put
 * over them, and `comments` ({t, sample_index, text}, from the window's start). For
 * splitting a trial into a trial per stimulus; `src` doesn't change. */
export async function write_window(src, dest, lo, hi, attrs, comments) {
  const e = await store.load(src);
  const t = e.t ? e.t.slice(lo, hi) : null;
  if (t && t.length) { const t0 = t[0]; for (let i = 0; i < t.length; i++) t[i] -= t0; }
  store.put_trial(dest, { attrs: { ...structuredClone(e.attrs), ...attrs }, comments: by_time(comments),
    raw: e.raw.map((row) => row.slice(lo, hi)), t });
  return dest;
}

/** One whole trial at once (imports), with the data already in its units. */
export function write_trial(path, data, rate, names, units, colors, comments, start_time, attrs = {}) {
  const n = names.length;
  store.put_trial(path, {
    attrs: { sample_rate: rate, hardware_timed: true, device: '', backend: 'imported', start_time,
      channel_names: names, physical: names.map(() => ''), units, scale: new Array(n).fill(1.0),
      offset: new Array(n).fill(0.0), colors, ...attrs },
    comments: comments.map(([t, text]) => ({ t: Number(t), sample_index: Math.round(t * rate), text })),
    raw: data.map((row) => Float32Array.from(row)), t: null,
  });
}
