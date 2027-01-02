// The Spikes panel's engine half (web/spikes.py): finding the action potentials every chart
// shares and sorting them into units (analysis.js).
//
// Its settings, and the spikes found, are kept with the session (analysisfile.js). Searching
// runs between the engine's other work (a trial at a time: the page asks how it's going);
// each trial's noise and events are kept between searches, so a new threshold is quick.
// Sorting the spikes into units is one piece of work at the end: on a long recording the live
// view can pause for a moment while it's done.
import * as A from '../analysis.js';
import * as analysisfile from '../analysisfile.js';
import * as colors from '../colors.js';
import { ValueError, breather, g, repr } from '../num.js';
import { stem } from '../store.js';
import { best_prefix } from '../units.js';

export const DEFAULTS = { channel: '', method: 0, threshold: '5 SD', polarity: 'negative', biphasic: false, bip_frac: 0.3,
  bip_ms: 1.0, dead: 1.0, pre: 1.0, post: 2.0, units: 0, unticked: [], identify: false, colors: {}, opacity: {} };
const NUMBERS = { bip_frac: [0.05, 1.0], bip_ms: [0.1, 20.0], dead: [0.1, 100.0], pre: [0.1, 50.0], post: [0.1, 50.0] };
const SAVED = 'saved';                 // _done before the first look: whatever the saved spikes covered
const same_set = (a, b) => a instanceof Set && b instanceof Set && a.size === b.size && [...a].every((x) => b.has(x));

export class Spikes {
  constructor(trials) {
    this.trials = trials;
    this._folder = null;
    this._stems = [];
    this.s = structuredClone(DEFAULTS);
    this.events = null;
    this._last = null;               // the last spikes found, to keep their units' numbers
    this._memo = new Map();          // each trial's noise and events, kept between searches
    this._fresh = false;             // Find again: everything over again
    this._done = new Set();          // the trials the spikes found are from
    this._on = null;                 // [channel, how it was read] they were found on, as text
    this._gen = 0;                   // bumped by every change: a search from before is dropped
    this._worker = null;
    this._again = false;
    this.busy = '';
    this.message = '';
    this.error = false;
    this.version = 0;                // bumped whenever the spikes change (the charts redraw)
  }

  // -- what the trials are now ------------------------------------------------------------
  async _snapshot() {
    const t = this.trials;
    const v = t.folder !== null ? await t.view() : {};
    return { folder: t.folder, paths: t.paths, stems: t.paths.map(stem), names: t.names().filter((n) => n !== t.how),
      hidden: v.hidden || new Set(), blocks: t.trials };
  }

  /** The channel searched: the one picked, else the first (never the stimulus). */
  _channel(snap) {
    const ch = this.s.channel;
    return snap.names.includes(ch) ? ch : snap.names[0] ?? '';
  }

  /** The ticked trials that have this channel at the first trial's rate. */
  _searched(snap) {
    const ch = this._channel(snap), trials = snap.blocks, t = this.trials;
    const good = trials.find((b) => b !== null), fs = good ? good.sample_rate : 0;
    return trials.map((_, i) => i).filter((i) => !snap.hidden.has(i) && t.has(i, ch) && trials[i].sample_rate === fs);
  }

  /** The spikes of the session open now: read from its folder when another is opened, and
   * kept by trial name when trials are added or deleted. */
  _sync(snap) {
    if (snap.folder !== this._folder) {
      this._folder = snap.folder;
      this._stems = snap.stems;
      this._load();
    } else if (JSON.stringify(snap.stems) !== JSON.stringify(this._stems)) {
      const where = new Map(snap.stems.map((s, i) => [s, i])), old = this._stems;
      const to = new Map(old.map((s, i) => [i, where.get(s)]).filter(([, at]) => at !== undefined));
      this._stems = snap.stems;
      const moved = (ev) => (ev === null ? null : ev.only((k) => to.has(ev.trial[k]), to));
      const same = this._last === this.events;
      this.events = moved(this.events);
      this._last = same ? this.events : moved(this._last);
      if (this._done instanceof Set) this._done = new Set([...this._done].filter((i) => to.has(i)).map((i) => to.get(i)));
      this.version++;
    }
  }

  _load() {
    this.s = structuredClone(DEFAULTS);
    this.events = this._last = null;
    this._memo = new Map();
    this._done = new Set();
    this._on = null;
    this.message = '';
    this.error = false;
    this._gen++;
    this.version++;
    const folder = this._folder;
    const saved = folder !== null ? analysisfile.read_state(folder).spikes : null;
    if (!saved || typeof saved !== 'object') return;
    let ev = null;
    try { ev = analysisfile.load(folder, this._stems)[1]; } catch (e) { ev = null; }
    for (const k of Object.keys(DEFAULTS)) if (k in saved) this.s[k] = saved[k];
    this.s.identify = Boolean(saved.identify ?? ev !== null);
    this.events = this._last = ev;
    this._done = ev !== null ? SAVED : new Set();
  }

  /** The trials were read again or ticked otherwise, or the stimulus channel changed: search
   * those not searched yet. The caller (a request, or Record saving a trial) never waits. */
  trials_changed() {
    this._trials_changed().catch((e) => { this.message = `Couldn't search: ${e.message || e}`; this.error = true; });
  }

  async _trials_changed() {
    const snap = await this._snapshot();
    this._sync(snap);
    const ch = this._channel(snap), on = JSON.stringify([ch, this.trials.tag(ch)]);
    if (this._done === SAVED) {
      this._done = new Set(this._searched(snap));
      this._on = on;
      return;
    }
    if (!this.s.identify) return;
    if (on !== this._on || !same_set(new Set(this._searched(snap)), this._done)) {
      this._gen++;
      this._kick();
    }
  }

  // -- what the page and the charts see ------------------------------------------------------
  color_of(u) { return this.s.colors[String(u)] ?? colors.unit_color(u); }

  opacity_of(u) { return Number(this.s.opacity[String(u)] ?? 1.0); }

  shown_units() {
    const n = this.events !== null ? this.events.n_units : 0;
    return new Set(Array.from({ length: n }, (_, u) => u).filter((u) => !this.s.unticked.includes(u)));
  }

  _fmt(v, unit) {
    const [n, u] = best_prefix(v, unit);
    return `${g(n, 3)} ${u}`;
  }

  /** What the spike charts draw: the spikes found, the units ticked, their colors. */
  async view() {
    const snap = await this._snapshot();
    this._sync(snap);
    const ch = this._channel(snap), n = this.events ? this.events.n_units : 0;
    const each = (fn) => Object.fromEntries(Array.from({ length: n }, (_, u) => [u, fn(u)]));
    return { events: this.events, shown: this.shown_units(), channel: ch, unit: ch ? this.trials.unit_of(ch) : 'V',
      version: this.version, color: each((u) => this.color_of(u)), opacity: each((u) => this.opacity_of(u)) };
  }

  async state() {
    const snap = await this._snapshot();
    this._sync(snap);
    const ch = this._channel(snap), unit = ch ? this.trials.unit_of(ch) : 'V';
    const ev = this.events, rows = [];
    let message = this.message;
    if (ev !== null) {
      for (const s of ev.summary()) {
        const u = s.unit - 1;
        rows.push({ unit: s.unit, count: s.count, rate: Math.round(s.rate * 100) / 100, size: this._fmt(s.amplitude, unit),
          width: Math.round(s.width_ms * 100) / 100, color: this.color_of(u), opacity: this.opacity_of(u), on: !this.s.unticked.includes(u) });
      }
      if (!this.error) {
        const n = ev.t.length;
        message = [n ? `${n} event(s) in ${new Set(ev.trial).size} trial(s), ${ev.n_units} unit(s); threshold ${this._fmt(ev.level, unit)} from the baseline.`
          : `No events past the threshold (${this._fmt(ev.level, unit)}): try a lower one.`, ...ev.notes].join(' ');
      }
    }
    return { folder: this._folder || '', settings: { ...this.s, channel: ch }, channels: snap.names, unit, units: rows,
      message, error: this.error, busy: this._worker !== null ? this.busy : '', searching: this._worker !== null,
      version: this.version, polarities: [['negative', 'Negative (extracellular)'], ['positive', 'Positive (intracellular)'], ['either', 'Either']] };
  }

  // -- changes from the page ------------------------------------------------------------------
  async command(c) {
    const snap = await this._snapshot();
    this._sync(snap);
    if (this._folder === null) throw new ValueError('Open a session first.');
    const cmd = c.cmd;
    if (cmd === 'set') {
      this._set({ ...(c.values || {}) }, snap);
    } else if (cmd === 'identify') {
      this._gen++;
      if (c.on) {
        this._fresh = true;
        this.s.identify = true;
        this._kick();
      } else {
        this.s.identify = false;
        this.events = null;
        this.message = '';
        this.error = false;
        this.version++;
        this._save(true);
      }
    } else if (cmd === 'find') {
      this._fresh = true;
      this._gen++;
      this._kick();
    } else if (cmd === 'clear') {
      this._gen++;
      this.s.identify = false;
      this.events = this._last = null;
      this.s.unticked = [];
      this.message = 'Cleared. Press Find again to search again.';
      this.error = false;
      this.version++;
      this._save(true);
    } else if (cmd === 'unit') {                   // a unit ticked into the charts, or out
      const u = Math.trunc(Number(c.u)), left = this.s.unticked.filter((x) => x !== u);
      this.s.unticked = (c.on ? left : [...left, u]).sort((a, b) => a - b);
      this.version++;
      this._save(false);
    } else if (cmd === 'unit_color') {
      this.s.colors = { ...this.s.colors, [String(Math.trunc(Number(c.u)))]: String(c.color) };
      this.version++;
      this._save(false);
    } else if (cmd === 'unit_opacity') {
      this.s.opacity = { ...this.s.opacity, [String(Math.trunc(Number(c.u)))]: Math.max(0.05, Math.min(1.0, Number(c.opacity))) };
      this.version++;
      this._save(false);
    } else {
      throw new ValueError(`Unknown command ${repr(cmd)}`);
    }
  }

  _set(values, snap) {
    const s = { ...this.s };
    for (const [k, v] of Object.entries(values)) {
      if (k === 'channel') s[k] = String(v);
      else if (k === 'threshold') {
        A.parse_threshold(String(v), this.trials.unit_of(this._channel(snap)) || 'V');       // throws: shown
        s[k] = String(v).trim();
      } else if (k === 'method') s[k] = v ? 1 : 0;
      else if (k === 'polarity') {
        if (!A.POLARITIES.includes(v)) throw new ValueError(`No direction called ${repr(v)}`);
        s[k] = v;
      } else if (k === 'biphasic') s[k] = Boolean(v);
      else if (k === 'units') s[k] = Math.max(0, Math.min(8, Math.trunc(Number(v)) || 0));
      else if (k in NUMBERS) {
        const [lo, hi] = NUMBERS[k], x = Number(v);
        if (Number.isNaN(x)) throw new ValueError(`${repr(v)} isn't a number`);
        s[k] = Math.max(lo, Math.min(hi, x));
      }
    }
    const changed = JSON.stringify(s) !== JSON.stringify(this.s);
    this.s = s;
    this.message = '';
    this.error = false;
    if (!changed) return;
    this._gen++;
    if (this.s.identify) this._kick();              // the spikes shown stay until the new ones are found
    else { this.events = null; this.version++; }
    this._save(!this.s.identify);
  }

  // -- searching ----------------------------------------------------------------------------------
  /** Search now, or once more when the search going on is done. */
  _kick() {
    if (this._worker !== null) { this._again = true; return; }
    this._again = false;
    this.busy = 'Searching…';
    this._worker = this._run();
  }

  async _run() {
    for (;;) {
      try {
        await this._find_once();
      } catch (e) {
        this.message = e instanceof ValueError ? e.message : `Couldn't search: ${e.message || e}`;
        this.error = true;
      }
      if (!this._again) { this._worker = null; this.busy = ''; return; }
      this._again = false;
    }
  }

  async _find_once() {
    const snap = await this._snapshot();
    this._sync(snap);
    const s = { ...this.s }, gen = this._gen;
    const before = this.events !== null ? this.events : this._last;
    if (this._fresh || this._memo.size > 20000) { this._memo = new Map(); this._fresh = false; }
    const memo = this._memo, t = this.trials;
    const ch = this._channel(snap), chosen = this._searched(snap);
    if (!chosen.length) throw new ValueError('No trials to search: tick some in Trials, and check the Channel.');
    this.busy = `Searching ${chosen.length} trial(s)…`;
    let [kind, v] = A.parse_threshold(s.threshold, t.unit_of(ch));
    if (s.method && kind === 'level') [kind, v] = ['sd', 5.0];            // bimodal's fallback is in SDs
    const tag = t.tag(ch), breath = breather(), traces = [];
    for (const i of chosen) {                        // (a calculated channel is worked out here, a trial at a time)
      traces.push([i, Float64Array.from(t.trace(i, ch)), snap.blocks[i].sample_rate]);
      await breath();
      if (gen !== this._gen) return;
    }
    const ev = await A.find_events(traces, { threshold: v, fixed: kind === 'level', bimodal: Boolean(s.method),
      biphasic: s.biphasic ? s.bip_frac : null, biphasic_ms: s.bip_ms, polarity: s.polarity, dead_ms: s.dead,
      pre_ms: s.pre, post_ms: s.post, n_units: s.units || null, memo,
      keys: chosen.map((i) => JSON.stringify([snap.paths[i], ch, ...tag])),
      progress: async (done, total) => {
        if (total > 4) this.busy = `Finding action potentials: ${done} of ${total} trials…`;
        await breath();
      } });
    if (before !== null) ev.unit = A.match_units(before, ev);        // the same unit keeps its number, so its color
    if (gen !== this._gen || snap.paths !== t.paths) return;         // changed meanwhile: searched again
    this.events = this._last = ev;
    this._done = new Set(chosen);
    this._on = JSON.stringify([ch, tag]);
    this.s.channel = ch;                          // as searched
    this.s.identify = true;
    this.message = '';
    this.error = false;
    this.version++;
    this._save(true);
  }

  /** Kept with the session: analysis.json's "spikes", and the spikes found (none: they go). */
  _save(with_events) {
    const folder = this._folder;
    if (folder === null) return;
    try {
      analysisfile.save_part(folder, 'spikes', { ...this.s });
      if (with_events) analysisfile.save_spikes(folder, this.events, this._stems);
    } catch (e) {
      this.message = `Couldn't save the spikes: ${e.message || e}`;
      this.error = true;
    }
  }
}
