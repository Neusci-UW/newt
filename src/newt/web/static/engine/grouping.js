// Sorting a session's trials into groups by their stimulus (grouping.py).
// Keys are arrays where the Python has tuples; equal ones are made the same array first
// (`same`), so a Map can hold them.
import * as A from './analysis.js';
import { PER_TRIAL, custom_name, from_dict, stimulus_name, to_dict, to_segments, waveform } from './stim.js';

/** JSON with every object's keys in order, so equal values give equal text. */
function stable(x) {
  if (Array.isArray(x)) return '[' + x.map(stable).join(',') + ']';
  if (x && typeof x === 'object') return '{' + Object.keys(x).sort().map((k) => JSON.stringify(k) + ':' + stable(x[k])).join(',') + '}';
  return JSON.stringify(x ?? null);
}

const is_sent = (k) => Array.isArray(k) && k[0] === 'sent';

/** Trials with the same stimulus together: [[label, trial indices]]. `how` is a stimulus
 * channel's name, "notes", "sent" (only what each saved it sent), or "" (no groups).
 * sig(i, trace, fs) reads a trial's stimulus (default: analysis.stimulus_signature, every
 * time). Trials that saved what they sent are named for it, in the stimulator's `units`
 * (volts × `scale`). Each series' trials (the Series name typed on the Record page) are groups
 * of their own, its name first: "Cell 1 · Step 5 V". */
export function group(trials, how, sig = null, units = 'V', scale = 1.0) {
  sig = sig || ((i, y, fs) => A.stimulus_signature(y, fs));
  if (!how) return [];
  const known = new Map();
  const same = (k) => { const s = stable(k); if (!known.has(s)) known.set(s, k); return known.get(s); };
  let keys = new Map(), labels = new Map();
  trials.forEach((b, i) => {
    if (b === null) return;
    let k = null;
    if (how === 'notes') {
      const notes = A.stimulus_notes(b.comments);
      if (notes.length) { k = same(notes); labels.set(k, notes.join(' · ')); }
    } else {
      // you said this channel is the stimulus: whatever it shows is the stimulus
      const at = b.channel_names.indexOf(how);
      k = at >= 0 ? sig(i, b.data[at], b.sample_rate) : null;
    }
    keys.set(i, k);
  });
  if (how !== 'notes') {
    // a trial whose channel shows nothing but noise had no stimulus (judged on its own)
    for (const [i, k] of keys) keys.set(i, k !== null && Math.abs(k[2]) > 0 ? k : null);
    // measured signatures jitter: trials with the same stimulus share the first one's
    const good = trials.filter((b) => b !== null);
    keys = A.cluster_signatures(keys, good.length ? good[0].sample_rate : 1.0);
    // Trials that saved what they sent group by exactly that: a measured shape can't tell
    // steps of 1 and 1.5 V apart reliably.
    trials.forEach((b, i) => { const k = sent_key(b); if (k !== null && keys.has(i)) keys.set(i, same(k)); });
    const with_ch = good.find((b) => b.channel_names.includes(how));
    const unit = with_ch ? with_ch.units[with_ch.channel_names.indexOf(how)] : 'V';
    const uniq = [...new Set(keys.values())];
    labels = A.unique_names(new Map(uniq.filter((k) => k !== null && !is_sent(k)).map((k) => [k, A.describe_signature(k, unit)])));
    for (const [k, name] of sent_names(keys, units, scale)) labels.set(k, name);
  }
  // the same stimulus in two series is two groups
  const split = new Map();
  for (const [i, k] of keys) split.set(i, k === null ? null : same([series_of(trials[i]), k]));
  const named = A.unique_names(new Map([...new Set(split.values())].filter((sk) => sk !== null)
    .map((sk) => [sk, sk[0] ? `${sk[0]} · ${labels.get(sk[1])}` : labels.get(sk[1])])));
  let out = A.group_trials(split, named);
  // one stimulus sent at several sizes (a Complex Stimulus family): its groups smallest first,
  // where the first of them was (the other groups keep their places)
  const fam = family_values(out, (i) => (is_sent(keys.get(i)) ? keys.get(i) : null));
  if (Object.keys(fam).length) {
    const members = out.filter((gr) => gr[0] in fam).sort((a, b) => fam[a[0]] - fam[b[0]]);
    out = out.map((gr) => (gr[0] in fam ? members.shift() : gr));
  }
  return out;
}

/** The series that splits a trial's group from another's; "" for an older trial, whose
 * stimulus's name already does. */
export const series_of = (b) => (b.old_names ? '' : b.series || '');

/** [its segments' kinds, each of their per-trial numbers in order] for a ['sent', …] key. */
export function sent_size(k) {
  const kinds = [], nums = [];
  for (const pair of sent_stimuli(k)) {
    for (const st of pair) {
      if (st === null) continue;
      for (const p of to_segments(st).parts) {
        kinds.push(String(p.kind));
        for (const f of PER_TRIAL) { const v = Number(p[f] ?? 0.0); nums.push(Number.isNaN(v) ? 0.0 : v); }
      }
    }
  }
  return [kinds, nums];
}

/** {group: its size} for the groups that are one stimulus Newt sent at different sizes: 3 or
 * more groups of the same segments, apart in a number (the first that differs). key_of(i):
 * trial i's ['sent', …] key, or null. {} if none. */
export function family_values(groups, key_of) {
  const alike = new Map();
  for (const [name, trials] of groups) {
    const ks = new Set(trials.map(key_of));
    const k = ks.size === 1 ? [...ks][0] : null;
    if (!is_sent(k)) continue;
    let size;
    try { size = sent_size(k); } catch (e) { continue; }
    const at = stable([size[0], size[1].length]);
    if (!alike.has(at)) alike.set(at, []);
    alike.get(at).push([name, size[1]]);
  }
  const best = [...alike.values()].reduce((a, b) => (b.length > a.length ? b : a), []);
  if (best.length < 3) return {};
  const at = best[0][1].findIndex((_, j) => new Set(best.map(([, nums]) => nums[j])).size > 1);
  return at < 0 ? {} : Object.fromEntries(best.map(([name, nums]) => [name, nums[at]]));
}

/** ['sent', what was sent] for a trial that saved the stimuli it sent (on one output or two):
 * the different ones, in the order sent, each as segments. null if none. */
export function sent_key(b) {
  if (b === null) return null;
  const what = [];
  for (const sent of b.stimuli || []) {
    if (!sent.settings) continue;
    let st;
    try { st = to_dict(to_segments(from_dict(sent.settings))); } catch (e) { continue; }
    const item = stable([st, (sent.second || {}).settings ?? null]);
    if (!what.includes(item)) what.push(item);
  }
  // (an older trial's stimulus name is its series, not what to call the stimulus: see sent_names)
  return what.length ? ['sent', JSON.stringify(what), ...(b.old_names && b.series ? ['old'] : [])] : null;
}

/** The stimuli (and what went to the other output) a ['sent', ...] key stands for. */
export function sent_stimuli(k) {
  return JSON.parse(k[1]).map((item) => {
    const [st, second] = JSON.parse(item);
    return [from_dict(st), second ? from_dict(second) : null];
  });
}

/** Groups of trials that saved what they sent, named for it: "Pulse 5 V". Two different
 * stimuli with the same short name get the long one (with widths and durations), then (2),
 * (3)... A custom name replaces the kind: "Big 5 V". A Map, key: name. */
export function sent_names(keys, units, scale) {
  const own_names = (k) => (k[2] === 'old' ? sent_stimuli(k).map(([s]) => String(s.name || '').trim()).filter(Boolean) : []);
  const run = (ns) => (ns.length === 1 ? ns[0] : `${ns[0]} to ${ns[ns.length - 1]}`);       // several: a run not split
  const name = (k, long) => {
    const own = own_names(k);
    if (own.length) return new Set(own).size === 1 ? own[0] : `${own[0]} to ${own[own.length - 1]}`;
    return run(sent_stimuli(k).map(([s, s2]) => custom_name(s, units, scale, long) + (s2 ? ` & ${stimulus_name(s2, units, scale, long)}` : '')));
  };
  const sent = [...new Set(keys.values())].filter(is_sent);
  const short = new Map(sent.map((k) => [k, name(k, false)])), taken = [...short.values()];
  const auto = (k) => run(sent_stimuli(k).map(([s]) => stimulus_name(s, units, scale)));
  // one name on several stimuli (a family sent at several sizes): the name, then what each is
  return A.unique_names(new Map(sent.map((k) => [k, taken.filter((t) => t === short.get(k)).length > 1
    ? (own_names(k).length ? `${short.get(k)} · ${auto(k)}` : name(k, true)) : short.get(k)])));
}

/** ["20 stimuli"] for a trial that holds several. */
export function stimuli_note(b) {
  const n = b !== null ? A.note_times(b.comments).length : 0;
  return n > 1 ? [`${n} stimuli`] : [];
}

/** [trace, sample rate] of a trial's stimulus: the stimulus channel as recorded, or (with none)
 * the first stimulus it saved it sent, with rest around it. null if neither. */
export function stim_wave(b, how) {
  if (b === null) return null;
  const at = b.channel_names.indexOf(how);
  if (at >= 0) return [b.data[at], Number(b.sample_rate)];
  for (const sent of b.stimuli || []) {
    try {
      const rate = Number(sent.rate), w = waveform(from_dict(sent.settings), rate);
      if (!(rate > 0)) continue;
      const out = new Float64Array(3 * w.length);
      out.set(w, w.length);
      return [out, rate];
    } catch (e) { continue; }
  }
  return null;
}
