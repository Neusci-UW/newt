// Sessions (session.py). A session is a folder of numbered trials, trial_001.h5,
// trial_002.h5, ..., one per Record press, with what's kept beside them (pages.json for the
// groups, trial_edits.json for edited comments and colors). These find the trials and check
// whether a session can be appended to with the current setup; trialfile.js reads and
// writes one trial. A trial recorded before December 2026 is named block_NNN.h5 and is
// listed with the rest by number.
import { g, reprList } from './num.js';
import { basename, join, store } from './store.js';
import { trial_info } from './trialfile.js';

const TRIAL_RE = /^(?:trial|block)_(\d+)\.h5$/;
const RATE_TOLERANCE = 0.005;          // device-coerced rates differ slightly from the requested rate

const trial_number = (path) => { const m = TRIAL_RE.exec(basename(path)); return m ? Number(m[1]) : null; };

/** Trials in a session folder, in trial-number order. */
export function list_trials(folder) {
  return store.in_folder(folder).filter((p) => trial_number(p) !== null)
    .sort((a, b) => trial_number(a) - trial_number(b) || (basename(a) < basename(b) ? -1 : 1));
}

export const is_session = (folder) => list_trials(folder).length > 0;

const claimed = new Map();             // folder -> the highest trial number handed out

/** The name of trial number n, as new trials are named. */
export const trial_name = (n) => `trial_${String(n).padStart(3, '0')}.h5`;

/** Path for the next trial. Never reuses a number, even if trials were deleted, nor one
 * already handed out (claim) whose trial isn't written yet. claim = false only looks. */
export function next_trial_path(folder, claim = true) {
  const nums = list_trials(folder).map(trial_number);
  const n = Math.max(0, claimed.get(folder) || 0, ...nums) + 1;
  if (claim) claimed.set(folder, n);
  return join(folder, trial_name(n));
}

const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const close = (a, b) => Math.abs(a - b) <= 1e-8 + 1e-5 * Math.abs(b);

/** Can new trials recorded with `cfg` be added to this session? Returns [problems,
 * warnings]. Problems block appending, because the session would no longer export as one
 * consistent file. Warnings are allowed but worth confirming, e.g. a changed amplifier scale. */
export function append_check(folder, cfg) {
  const trials = list_trials(folder);
  if (!trials.length) return [[`${folder} has no trial_NNN.h5 files, so it isn't a session.`], []];
  const info = trial_info(trials[trials.length - 1]);
  const problems = [], warnings = [];
  const have_phys = cfg.channels.map((c) => c.physical);
  const known = info.physical.some(Boolean);             // imported recordings don't say which input
  if (known && !same(info.physical, have_phys)) {
    problems.push(`Input channels differ: session uses ${reprList(info.physical)}, config uses ${reprList(have_phys)}.`);
  }
  const have_names = cfg.channels.map((c) => c.name);
  if (!same(info.channel_names, have_names)) {
    problems.push(`Channel names differ: session has ${reprList(info.channel_names)}, config has ${reprList(have_names)}.`);
  }
  const have_units = cfg.channels.map((c) => c.units);
  if (!same(info.units, have_units)) {
    problems.push(`Units differ: session has ${reprList(info.units)}, config has ${reprList(have_units)}.`);
  }
  const fs = info.sample_rate;
  if (!Number.isFinite(fs) || Math.abs(fs - cfg.sample_rate) > RATE_TOLERANCE * cfg.sample_rate) {
    problems.push(`Sample rate differs: session recorded at ${g(fs)} Hz, config asks for ${g(cfg.sample_rate)} Hz.`);
  }
  if (info.terminal_config && info.terminal_config !== cfg.terminal_config) {
    problems.push(`Wiring differs: session recorded in ${info.terminal_config} mode, config uses ${cfg.terminal_config}.`);
  }
  if (!problems.length) {
    cfg.channels.forEach((c, i) => {
      const s = info.scale[i], o = info.offset[i];
      if (s === undefined) return;
      if (!close(c.scale, s) || !close(c.offset, o)) {
        warnings.push(`${c.name}: scale/offset changed from ${g(s)}/${g(o)} to ${g(c.scale)}/${g(c.offset)}. `
          + 'Did the amplifier gain change?');
      }
    });
  }
  return [problems, warnings];
}

/** Channel name -> color, as last used in this session (later trials win). */
export function session_colors(folder) {
  const out = {};
  for (const b of list_trials(folder)) {
    let info;
    try { info = trial_info(b); } catch (e) { continue; }
    info.channel_names.forEach((n, i) => { out[n] = info.colors[i]; });
  }
  return out;
}

/** When a session was last added to (ms), for listing the newest first. */
export const session_mtime = (folder) => Math.max(0, ...list_trials(folder).map((p) => store.trials.get(p).mtime || 0));
