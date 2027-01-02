// What Analysis keeps with a session (analysisfile.py): analysis.json (the board of charts,
// the spike settings) and the spikes found. Here both are documents in the browser's database
// beside the session's trials; the spikes are kept as they are (typed arrays), not as an .npz.
import { Events } from './analysis.js';
import { join, store } from './store.js';

export const FILE = 'analysis.json';
export const SPIKES = 'analysis_spikes';
export const BOARD = 'board';                 // the charts (web/charts.js)
export const PAD_CHARTS = 'pad_charts';

export const exists = (folder) => store.doc(join(folder, FILE)) !== null;

/** analysis.json as it's kept; {} if there's none. */
export function read_state(folder) {
  const state = folder ? store.doc(join(folder, FILE)) : null;
  return state && typeof state === 'object' && !Array.isArray(state) ? state : {};
}

export function save_part(folder, key, value) { save_parts(folder, { [key]: value }); }

export function save_parts(folder, parts) {
  store.set_doc(join(folder, FILE), { ...read_state(folder), ...JSON.parse(JSON.stringify(parts)) });
}

/** The spikes found (none: they go), each with its trial's file name. */
export function save_spikes(folder, events, stems) {
  const path = join(folder, SPIKES);
  if (events === null) { store.delete_doc(path); return; }
  const m = events.waves.length ? events.waves[0].length : 0, waves = new Float32Array(events.waves.length * m);
  events.waves.forEach((w, k) => waves.set(w, k * m));
  store.set_doc(path, { stem: Array.from(events.trial, (i) => stems[i]), t: events.t, unit: events.unit,
    amplitude: events.amplitude, waves, m, wave_t_ms: events.wave_t_ms, level: events.level,
    duration_s: events.duration_s, notes: events.notes });
}

/** [the settings, the spikes] saved in this folder, without any in trials that are gone. */
export function load(folder, stems) {
  const state = read_state(folder), d = store.doc(join(folder, SPIKES));
  if (!d) return [state, null];
  const where = new Map(stems.map((s, i) => [s, i])), keep = [];
  d.stem.forEach((s, k) => { if (where.has(s)) keep.push(k); });
  return [state, new Events(Int32Array.from(keep, (k) => where.get(d.stem[k])), Float64Array.from(keep, (k) => d.t[k]),
    Int32Array.from(keep, (k) => d.unit[k]), Float64Array.from(keep, (k) => d.amplitude[k]),
    keep.map((k) => d.waves.slice(k * d.m, (k + 1) * d.m)), Float64Array.from(d.wave_t_ms), Number(d.level),
    Number(d.duration_s), (d.notes || []).map(String))];
}
