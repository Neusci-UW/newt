// The Trials pane's engine half (web/trials.py): a session's trials in their groups
// (grouping.js) with what you changed (groupsfile.js, pages.json), and the changes the page
// asks for, saved the same way.
//
// Every channel is read here (recorded, trace): divided by its amplifier gain; calculated
// channels (dsp.js, channelcalc.js) are worked out from them. Group alike stimuli joins
// stimuli close on a map of their measures (stimmeasures.alike_map) until Keep these groups.
//
// Not as in the Python: the stimulus fits (only Off is here); a deleted trial goes to a Trash
// folder in this browser's storage (data/trash), not the computer's Trash; the session open
// is remembered, since reloading the page starts the engine again. Reading each trial's
// stimulus is done a few trials at a time (_prepare), so the live view keeps drawing, which
// makes state() and view() promises.
import * as A from '../analysis.js';
import * as CC from '../channelcalc.js';
import * as chartplan from '../chartplan.js';
import * as colors from '../colors.js';
import * as dsp from '../dsp.js';
import * as grouping from '../grouping.js';
import * as groupsfile from '../groupsfile.js';
import * as session from '../session.js';
import * as SM from '../stimmeasures.js';
import { ValueError, mean, pause, repr } from '../num.js';
import { from_dict, repeat, waveform } from '../stim.js';
import { basename, join, read_settings, stem, store, update_settings } from '../store.js';
import { TrialStore } from '../trialstore.js';
import { pack } from './charts.js';
import { session_folders, session_name } from './record.js';
import { Spikes } from './spikes.js';

export const SPARK = 42;                      // columns in a trial's little stimulus picture
export const NONE_FOUND = 'No stimulus found';
const PICK_NAMES = { base_color: 'Color', light_color: 'Lightest', dark_color: 'Darkest', first_color: 'First', last_color: 'Last' };
const TRASH = 'trash';                        // under the data folder: where deleted trials go

// -- the stimulus channel, remembered for each session ---------------------------------------
/** The stimulus channel picked for this session ("" for none: the notes), or null if none was
 * ever picked. */
export const saved_stim_channel = (folder) => (read_settings().stim_channels || {})[`stim_channel/${folder}`] ?? null;

export function save_stim_channel(folder, name) {
  update_settings({ stim_channels: { ...(read_settings().stim_channels || {}), [`stim_channel/${folder}`]: name } });
}

const measure_name = (key) => (key === SM.SHAPE ? SM.SHAPE_NAME.split(' (')[0].toLowerCase() : key in SM.MEASURES ? SM.MEASURES[key][0] : '');
const sorted_gains = (gains) => JSON.stringify(Object.entries(gains).sort((a, b) => (a[0] < b[0] ? -1 : 1)));

export class Trials {
  constructor(data) {
    this.data = data;
    this.store = new TrialStore();
    this.folder = null;
    this.paths = [];
    this.trials = [];
    this.how = '';
    this.busy = '';                       // what's being worked on, for the page
    this.note = '';                       // a message for the page, shown once
    this.busy_path = () => null;          // the trial being recorded (Record's): never deleted
    this._state = null;                   // the last state, until something changes
    this._gen = 0;                        // counts those changes
    this._working = null;                 // the state being worked out
    this._opening = 0;
    this._view = {};                      // what the charts need of it (view())
    this._auto = null;                    // [how it was read, the stimulus groups]: grouping is the slow part
    this._looks = groupsfile.load(null);  // pages.json: gains and the stimulus fit are read from it
    this.calcs = Trials._read_calcs();    // the calculated channels (dsp.Calculation)
    this._chain = new dsp.Chain([], [], null);
    this._calcs = new Map();              // name -> [calculation, formula] of those these trials can have
    this._map = null;                     // Group alike stimuli's map
    this._shape_cache = [null, null];
    this._stim_label = new Map();
    this._kinds = {};
    this._averages = new Map();           // the preview's group averages
    this.spikes = new Spikes(this);
  }

  _stale() { this._state = null; this._gen++; }

  // -- opening -------------------------------------------------------------------
  async open(folder) {
    folder = String(folder);
    const turn = ++this._opening;
    this.busy = `Reading ${basename(folder)}…`;
    const paths = session.list_trials(folder), trials = [];
    let t0 = performance.now();
    for (const p of paths) {
      try { trials.push(await this.store.read(p)); } catch (e) { trials.push(null); }
      if (performance.now() - t0 > 15) { await pause(); t0 = performance.now(); }
    }
    if (turn !== this._opening) return;              // another one was opened meanwhile
    this.folder = folder;
    this.paths = paths;
    this.trials = trials;
    this._looks = groupsfile.load(folder);
    this._make_chain();
    this.how = this._remembered_how();
    this._auto = null;
    this._stale();
    this._averages.clear();
    this.busy = '';
    update_settings({ analysis_folder: folder });
    this.spikes.trials_changed();
  }

  /** Record added trials to `folder`: read again if it's the one open (or none is), and the
   * list of sessions made again. */
  async added(folder) {
    const again = this.folder === null || this.folder === folder;
    this._stale();
    if (again) await this.open(folder);
  }

  /** Nothing open (File > New). */
  clear() {
    this._opening++;
    this.folder = null;
    this.paths = [];
    this.trials = [];
    this.how = '';
    this.busy = '';
    this._auto = null;
    this._stale();
    update_settings({ analysis_folder: '' });
    this.spikes.trials_changed();
  }

  _good() { return this.trials.find((b) => b !== null) ?? null; }

  recorded_names() { const good = this._good(); return good ? [...good.channel_names] : []; }

  /** The recorded channels, then the calculated ones. */
  names() { return [...this.recorded_names(), ...this._calcs.keys()]; }

  /** As the Qt app opens a session: the stimulus channel picked for it, else one called Stim;
   * with none, what each trial saved it sent, else the notes. */
  _remembered_how() {
    const names = this.recorded_names();
    const saved = this.folder ? saved_stim_channel(this.folder) : null;
    const ch = saved !== null ? saved : names.find((n) => n.toLowerCase().includes('stim')) ?? '';
    if (names.includes(ch)) return ch;
    if (this.trials.some((b) => grouping.sent_key(b))) return 'sent';
    return this.trials.some((b) => b !== null && A.stimulus_notes(b.comments).length) ? 'notes' : '';
  }

  // -- reading a channel, as every analysis sees it ------------------------------------
  static _read_calcs() {
    const out = [];
    for (const c of read_settings().calculations || []) {
      if (!c || c.name === undefined || c.formula === undefined) continue;
      out.push(new dsp.Calculation(String(c.name).trim(), String(c.formula).trim(), String(c.unit ?? '')));
    }
    return out;
  }

  _make_chain() {
    const good = this._good();
    this._chain = new dsp.Chain(this.calcs, good ? [...good.channel_names] : [], good ? good.sample_rate : null);
    this._calcs = new Map();
    this._chain.calcs.forEach((c, k) => { if (this._chain.formulas[k] !== null) this._calcs.set(c.name, [c, this._chain.formulas[k]]); });
  }

  /** Whether trial b has the recorded channels a calculated one needs. */
  _can(b, name) { return [...(this._chain.needs.get(name) || [''])].every((n) => b.channel_names.includes(n)); }

  has(i, name) {
    const b = this.trials[i] ?? null;
    if (b === null) return false;
    return b.channel_names.includes(name) || (this._calcs.has(name) && this._can(b, name));
  }

  gain_of(name) { return Number(this._looks.gains[name] ?? 1.0) || 1.0; }

  fit() {
    const f = this._looks.stim_fit || '';
    return f === 'Off' || !A.FITS.includes(f) ? '' : f;
  }

  /** What changes how a channel reads: for the charts' kept traces. */
  tag(name) {
    if (this._calcs.has(name)) return ['calc', this._chain.key(), sorted_gains(this._looks.gains)];
    return [this.gain_of(name), name === this.how ? this.fit() : ''];
  }

  unit_of(name) {
    if (this._calcs.has(name)) return this._calcs.get(name)[0].unit;
    for (const b of this.trials) if (b !== null && b.channel_names.includes(name)) return b.units[b.channel_names.indexOf(name)];
    return 'V';
  }

  /** A channel of trial i with its gain, before any stimulus fit. */
  recorded(i, name) {
    const b = this.trials[i] ?? null;
    if (b === null) return null;
    const at = b.channel_names.indexOf(name), gains = this._looks.gains;
    if (at >= 0) {
      const gain = this.gain_of(name);
      return gain === 1 ? b.data[at] : this.store.memo(this.paths[i], `gain ${name} ${gain}`, () => b.data[at].map((v) => v / gain));
    }
    if (!this._calcs.has(name) || !this._can(b, name)) return null;
    const chain = this._chain;
    const ys = this.store.memo(this.paths[i], `calcs ${chain.key()} ${sorted_gains(gains)}`, () => {
      const env = {};
      b.channel_names.forEach((n, k) => { const gain = Number(gains[n] ?? 1.0) || 1.0; env[n] = gain === 1 ? b.data[k] : b.data[k].map((v) => v / gain); });
      return chain.offline(env, b.sample_rate);
    });
    return ys[chain.calcs.findIndex((c) => c.name === name)];
  }

  /** A channel of trial i as every analysis sees it: with its gain and, on the stimulus
   * channel, the stimulus fit. */
  trace(i, name) {
    const y = this.recorded(i, name), fit = this.fit();
    if (y === null || !fit || name !== this.how) return y;
    return this.store.memo(this.paths[i], JSON.stringify(['fit', name, fit, this.gain_of(name)]),
      () => A.fit_stimulus(y, this.trials[i].sample_rate, fit));
  }

  /** The stimuli sent during trial i, from the settings saved with it. */
  sent(i) {
    return this.store.memo(this.paths[i], 'sent', () => {
      const out = [];
      for (const s of this.trials[i].stimuli || []) {
        try {
          const stimulus = from_dict(s.settings);
          out.push(A.Sent(s.t, waveform(stimulus, s.rate), s.rate, ...repeat(stimulus)));
        } catch (e) { continue; }
      }
      return out;
    });
  }

  // -- what the page shows ----------------------------------------------------------
  async state() {
    await this._ready();
    const note = this.note;
    this.note = '';
    return { ...this._state, busy: this.busy, note };
  }

  /** What the charts draw from (charts.js), as the pane shows it now: the trials, their groups
   * [[name, trials]], each group's color, the trials left out, and the looks. */
  async view() {
    await this._ready();
    return this._view;
  }

  async _ready() {
    while (this._state === null) {
      if (!this._working) {
        this._working = (async () => {
          const gen = this._gen;
          await this._prepare();
          if (gen === this._gen && this._state === null) this._state = this._work_out();
        })().finally(() => { this._working = null; });
      }
      await this._working;
    }
  }

  /** Each trial's stimulus read (its signature, measures and little picture), a few trials at
   * a time: _work_out then has them all at hand. */
  async _prepare() {
    const how = this.how, gen = this._gen;
    let t0 = performance.now();
    for (let i = 0; i < this.trials.length; i++) {
      const b = this.trials[i];
      if (b === null) continue;
      try {
        const at = b.channel_names.indexOf(how);
        if (at >= 0) this._sig(i, b.data[at], b.sample_rate);
        this._measures(i);
        this._spark(i);
      } catch (e) { /* _work_out says what's wrong */ }
      if (performance.now() - t0 > 15) {
        await pause();
        if (gen !== this._gen) return;
        t0 = performance.now();
      }
    }
  }

  /** Trial i's stimulus, read through the stimulus fit when one is chosen (and the gain). */
  _sig(i, y, fs) {
    const fit = this.fit(), how = this.how;
    if (!fit || how === 'notes') return this.store.memo(this.paths[i], `stimulus ${how}`, () => A.stimulus_signature(y, fs));
    return this.store.memo(this.paths[i], JSON.stringify(['stimulus', how, 'fit', fit, this.gain_of(how)]),
      () => A.stimulus_signature(this.trace(i, how), fs));
  }

  _measures(i) {
    return this.store.memo(this.paths[i], `stim measures ${this.how}`, () => {
      const w = grouping.stim_wave(this.trials[i], this.how);
      return w !== null ? SM.measure(w[0], w[1]) : null;
    });
  }

  _mean_measures(trials) {
    const ms = trials.map((i) => this._measures(i)).filter(Boolean);
    return ms.length ? Object.fromEntries(Object.keys(SM.MEASURES).map((k) => [k, mean(ms.map((m) => m[k]))])) : null;
  }

  /** A group's measures, to sort and color by: its trials' stimulus measures, averaged;
   * "trials", how many it has; "pc1", where it sits along the map. */
  _group_measure(trials) {
    const out = { ...(this._mean_measures(trials) || {}) };
    out.trials = trials.length;
    const m = this._map;
    if (m !== null) {
      const at = new Map(m.labels.map((label, k) => [label, k]));
      const xs = trials.filter((i) => at.has(this._stim_label.get(i))).map((i) => m.X[at.get(this._stim_label.get(i))][0]);
      if (xs.length) out.pc1 = mean(xs);
    }
    return out;
  }

  /** Trial i's stimulus as SPARK columns of [min, max], in volts (null: no stimulus). */
  _spark(i) {
    return this.store.memo(this.paths[i], `spark ${this.how} ${SPARK}`, () => {
      const w = grouping.stim_wave(this.trials[i], this.how);
      if (w === null || !w[0].length) return null;
      const y = w[0], lo = new Float64Array(SPARK), hi = new Float64Array(SPARK);
      const edge = (k) => Math.trunc(k * y.length / SPARK);
      for (let k = 0; k < SPARK; k++) {
        const a = edge(k), b = Math.max(a + 1, k + 1 < SPARK ? edge(k + 1) : y.length);
        let mn = y[a], mx = y[a];
        for (let j = a + 1; j < b && j < y.length; j++) { if (y[j] < mn) mn = y[j]; if (y[j] > mx) mx = y[j]; }
        lo[k] = mn; hi[k] = mx;
      }
      return [lo, hi];
    });
  }

  /** The stimulus groups (grouping.group), worked out again only when the stimulus is read
   * another way (another channel, fit or gain). */
  auto() {
    const key = JSON.stringify([this.how, this.fit(), this.gain_of(this.how)]);
    if (this._auto === null || this._auto[0] !== key) {
      this._auto = [key, this.how ? grouping.group(this.trials, this.how, (i, y, fs) => this._sig(i, y, fs)) : []];
    }
    return this._auto[1];
  }

  _work_out() {
    let d = groupsfile.load(this.folder);
    this._looks = d;
    const stems = this.paths.map(stem);
    const auto = this.auto();
    this._stim_label = new Map(auto.flatMap(([label, bl]) => bl.map((i) => [i, label])));
    d = this._alike_groups(auto, d);
    this._looks = d;
    const kinds = this._kinds = groupsfile.kinds(auto, d);
    const shown = stems.length ? groupsfile.arrange(groupsfile.apply(auto, stems, d), d, (trials) => this._group_measure(trials)) : [];
    const names = shown.map(([n]) => n);
    const hidden = chartplan.hidden_trials(shown, stems, d);
    const sparks = new Map(shown.flatMap(([, bl]) => bl.map((i) => [i, this._spark(i)])));
    let top = 0;
    for (const s of sparks.values()) if (s) for (const row of s) for (const v of row) if (Math.abs(v) > top) top = Math.abs(v);
    top = top || 1.0;
    const r3 = (row) => Array.from(row, (v) => Math.round(v / top * 1000) / 1000);
    const groups = shown.map(([name, bl], g) => ({
      name, color: this.group_color(g, names, d), own: name in d.colors, kind: kinds[name] ?? '', hidden: d.hidden_groups.includes(name),
      trials: bl.map((i) => {
        const b = this.trials[i], s = sparks.get(i);
        return { i, stem: stems[i], dur: b ? Math.round(b.duration_s * 100) / 100 : null,
          note: [...grouping.stimuli_note(b), ...this._label(i)].join(' · '), off: hidden.has(i), spark: s ? [r3(s[0]), r3(s[1])] : null };
      }),
    }));
    this._view = { folder: this.folder, paths: [...this.paths], blocks: [...this.trials], how: this.how, shown,
      colors: groups.map((g) => g.color), hidden, looks: d, kinds: { ...kinds }, stim_label: new Map(this._stim_label) };
    const n = names.filter((x) => x !== NONE_FOUND).length;
    const recorded = this.recorded_names();
    return {
      folder: this.folder || '', name: this.folder ? basename(this.folder) : '',
      sessions: session_folders(this.data).map((p) => ({ path: p, name: session_name(p, this.data) })),
      how: this.how, channels: recorded,
      can_sent: this.trials.some((b) => grouping.sent_key(b)),
      can_notes: this.trials.some((b) => b !== null && A.stimulus_notes(b.comments).length > 0),
      groups, n_trials: this.paths.length, n_stimuli: n,
      sorts: d.sorts, organize: d.organize,
      measures: [...Object.entries(SM.MEASURES).map(([k, [name]]) => [k, name]), ['trials', 'Number of trials'],
        ...(this._map !== null ? [['pc1', 'Place along the map']] : [])],
      looks: Object.fromEntries(['page_map', 'trial_map', 'trial_opacity', 'base_color', 'light_color', 'dark_color',
        'first_color', 'last_color', 'avg_each'].map((k) => [k, d[k]])),
      page_styles: [...colors.GROUP_STYLES], trial_styles: [...colors.TRIAL_STYLES],
      picks: (colors.PICKS[d.page_map] || []).map((k) => [k, PICK_NAMES[k], colors.picked(d, k)]),
      changed: Boolean(Object.keys(d.moved).length || Object.keys(d.renamed).length),
      alike: this._alike_view(shown, auto, d, groups.map((g) => g.color)),
      // Channels: gains, the stimulus fit, calculated channels
      recorded: recorded.map((nm) => ({ name: nm, unit: this.unit_of(nm), gain: this.gain_of(nm) })),
      fits: [...A.FITS], stim_fit: this.fit() || 'Off',
      calcs: this._chain.calcs.map((c, k) => ({ name: c.name, formula: c.formula, unit: c.unit, problem: this._chain.problems[k], spec: CC.spec_of(c.formula) })),
      calc_kinds: Object.entries(CC.KINDS).map(([k, [label, grp, sets]]) => [k, label, grp, sets.map(([s, v]) => [s, ...v])]),
      formula_help: CC.FORMULA_HELP,
    };
  }

  _label(i) {
    try {
      const label = this.store.info(this.paths[i]).label || '';
      return label ? [label] : [];
    } catch (e) { return []; }
  }

  group_color(g, names, looks, values = null) { return colors.group_map_color(g, names, looks, values); }

  // -- Group alike stimuli ----------------------------------------------------------------
  _shapes(points) {
    const key = JSON.stringify([points.map(([, trials]) => this.paths[trials[0]]), this.how]);
    if (this._shape_cache[0] !== key) {
      const waves = points.map(([, trials]) => { try { return grouping.stim_wave(this.trials[trials[0]], this.how); } catch (e) { return null; } });
      this._shape_cache = [key, SM.shape_alike(waves)];
    }
    return this._shape_cache[1];
  }

  /** The map of the stimulus groups by the measures ticked (this._map), and the ones it joins
   * now, saved (d.merged) when they change. */
  _alike_groups(auto, d) {
    const a = d.alike, how = this.how;
    const points = auto.filter(([label]) => label !== NONE_FOUND);
    this._map = null;
    let merged = [];
    if (a.feats.length && points.length >= 2 && how && how !== 'notes') {
      const meas = points.map(([, trials]) => this._mean_measures(trials));
      const shape = a.feats.includes(SM.SHAPE) ? this._shapes(points) : null;
      const m = SM.alike_map(meas, a.feats, shape);
      if (m !== null) {
        m.labels = points.map(([label]) => label);
        this._map = m;
        const far = Math.max(...m.D.map((row) => Math.max(...row)));
        const groups = a.by === 'close' ? SM.cut(m.D, null, a.close / 100 * far)
          : SM.cut(m.D, a.n > 0 && a.n < points.length ? a.n : null);
        merged = groups.filter((g) => g.length > 1).map((g) => g.map((k) => m.labels[k]));
      }
    }
    if (JSON.stringify(merged) !== JSON.stringify(d.merged)) {
      d = { ...d, merged };
      if (this.folder !== null) groupsfile.save(this.folder, d);
    }
    return d;
  }

  _alike_view(shown, auto, d, group_colors) {
    const a = d.alike, m = this._map, how = this.how;
    const n = auto.filter(([label]) => label !== NONE_FOUND).length;
    const group_of = new Map(shown.flatMap(([, trials], g) => trials.map((i) => [i, g])));
    let drawn = null;
    if (m !== null) {
      const points = [], joined = new Map();
      m.labels.forEach((label, k) => {
        const trials = (auto.find(([lab]) => lab === label) || [null, []])[1];
        const first = trials.find((i) => group_of.has(i));
        const g = first === undefined ? null : group_of.get(first);
        points.push([m.X[k][0], m.X[k][1], g !== null && g < group_colors.length ? group_colors[g] : '#888888', label]);
        if (g !== null) { if (!joined.has(g)) joined.set(g, []); joined.get(g).push(k); }
      });
      const axes = [0, 1].map((k) => ({ share: Math.round(100 * m.share[k]), mostly: measure_name(m.mostly[k]), measure: m.mostly[k] in SM.MEASURES }));
      drawn = { points, joined: [...joined.values()], axes };
    }
    const why = m !== null ? ''
      : !how || how === 'notes' ? 'Pick the stimulus channel (in the Trials pane) to compare the stimuli'
        : n < 2 ? 'Needs two different stimuli or more'
          : !a.feats.length ? 'Tick a measure to place each stimulus on a map'
            : 'The measures ticked are the same for every stimulus';
    return { feats: a.feats, by: a.by, n: a.n, close: a.close, stimuli: n, map: drawn, why, avg_each: Boolean(d.avg_each),
      can_keep: Object.values(this._kinds).includes('alike'),
      ticks: [[SM.SHAPE, SM.SHAPE_NAME], ...Object.entries(SM.MEASURES).map(([k, [name]]) => [k, name])] };
  }

  // -- the preview: every recorded channel of a trial, or of a group's average -------------------
  async preview(c) {
    const cols = Math.max(50, Math.min(2000, Math.trunc(Number(c.cols ?? 300)) || 300));
    await this._ready();
    const shown = this._view.shown || [], colors_ = this._view.colors || [];
    const got = c.avg !== undefined && c.avg !== null ? this._average(String(c.avg), shown, colors_) : this._one(Math.trunc(Number(c.i ?? -1)), shown, colors_);
    if (got === null) return pack({ note: 'Nothing to preview' }, [new Float64Array(0)]);
    const [title, color, fs, chans] = got;
    const n = Math.max(...chans.map(([, , y]) => y.length));
    const x = chartplan.envelope_x(0, n, cols, fs);
    const arrays = [x], plots = [];
    for (const [name, unit, y] of chans) {
      const e = chartplan.envelope(y, 0, n, cols);
      let lo = Infinity, hi = -Infinity;
      for (const v of e) if (Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
      plots.push({ label: name, unit, yr: hi >= lo ? [lo, hi] : null });
      arrays.push(e);
    }
    return pack({ title, color, n: x.length, end: n / fs, plots }, arrays);
  }

  _one(i, shown, colors_) {
    const b = this.trials[i] ?? null;
    if (b === null) return null;
    let title = stem(this.paths[i]), color = null;
    for (let g = 0; g < shown.length; g++) {
      const [name, trials] = shown[g];
      if (trials.includes(i)) {                     // the trial's name in its group, and the group's color
        title = `${name} ${trials.indexOf(i) + 1}`;
        color = g < colors_.length ? colors_[g] : null;
        break;
      }
    }
    return [title, color, Number(b.sample_rate), b.channel_names.map((n, k) => [n, b.units[k], this.recorded(i, n)])];
  }

  /** Every recorded channel averaged sample by sample over the group's trials ticked (all of
   * them if none is), each from its start. */
  _average(name, shown, colors_) {
    const g = shown.findIndex(([nm]) => nm === name);
    if (g < 0) return null;
    let idx = shown[g][1].filter((i) => (this.trials[i] ?? null) !== null);
    const hidden = this._view.hidden || new Set(), ticked = idx.filter((i) => !hidden.has(i));
    idx = ticked.length ? ticked : idx;
    if (idx.length < 2) return null;
    const first = this.trials[idx[0]], fs = first.sample_rate;
    idx = idx.filter((i) => this.trials[i].sample_rate === fs);
    const key = JSON.stringify([idx.map((i) => this.paths[i]), sorted_gains(this._looks.gains)]);
    let chans = this._averages.get(key);
    if (chans === undefined) {
      chans = [];
      first.channel_names.forEach((n, k) => {
        const rows = idx.filter((i) => this.trials[i].channel_names.includes(n)).map((i) => this.recorded(i, n));
        if (rows.length) chans.push([n, first.units[k] ?? 'V', A.mean_spread(rows)[0]]);
      });
      this._averages.set(key, chans);
      while (this._averages.size > 12) this._averages.delete(this._averages.keys().next().value);
    }
    return [`${name} · average of ${idx.length}`, g < colors_.length ? colors_[g] : null, Number(fs), chans];
  }

  // -- calculated channels ---------------------------------------------------------------------
  /** A calculated channel as the form has it: its formula, name and unit (made up until typed),
   * and why it can't be made, if it can't. */
  calc_check(c) {
    const old = String(c.old || '');
    let above = this.calcs.map((x) => x.name);
    if (above.includes(old)) above = above.slice(0, above.indexOf(old));
    const sources = [...this.recorded_names(), ...above];
    const kind = String(c.kind ?? ''), src = String(c.source ?? ''), v = { ...(c.values || {}) };
    if (!(kind in CC.KINDS)) return { why: 'Pick a calculation.' };
    const taken = this.calcs.map((x) => x.name).filter((n) => n !== old);
    const formula = kind !== 'custom' ? CC.formula_of(kind, src, v) : String(v.formula ?? '').trim();
    const name = String(c.name || '').trim() || CC.auto_name(kind, src, v, [...taken, ...sources]);
    const unit = c.unit !== undefined && c.unit !== null ? String(c.unit).trim() : CC.unit_for(kind, this.unit_of(src), v);
    const good = this._good();
    let why = '';
    if (!name) why = 'Give it a name.';
    else if (taken.includes(name) || sources.includes(name)) why = `${repr(name)} is already used: give it another name.`;
    else {
      try {
        new dsp.Formula(formula, sources).check(good ? Number(good.sample_rate) : 1000.0);
      } catch (e) {
        if (!(e instanceof ValueError)) throw e;
        why = e.message;
      }
    }
    return { formula, name, unit, why, sources };
  }

  _save_calcs(calcs) {
    this.calcs = calcs;
    update_settings({ calculations: calcs.map((x) => ({ name: x.name, formula: x.formula, unit: x.unit })) });
    this._make_chain();
  }

  // -- changes from the page --------------------------------------------------------
  async command(c) {
    const cmd = c.cmd;
    if (cmd === 'open') return this.open(c.folder);
    if (cmd === 'calc') return this._calc(c);                   // make, change or delete a calculated channel
    if (this.folder === null) throw new ValueError('Open a session first.');
    if (cmd === 'channel') {
      this.how = String(c.how);
      save_stim_channel(this.folder, this.recorded_names().includes(this.how) ? this.how : '');
      this._stale();
      this._averages.clear();
    } else if (cmd === 'delete') {
      await this._delete((c.blocks || []).map((i) => Math.trunc(Number(i))));
      return undefined;
    } else {
      await this._ready();                                      // (each trial's stimulus is read by now)
      let d = groupsfile.load(this.folder);
      const stems = this.paths.map(stem), auto = this.auto();
      const shown = groupsfile.arrange(groupsfile.apply(auto, stems, d), d, (trials) => this._group_measure(trials)).map(([n]) => n);
      d = Trials._change(cmd, c, d, auto, stems, shown);
      groupsfile.save(this.folder, d);
      this._looks = d;
      this._stale();
      if (cmd === 'gain') this._averages.clear();
    }
    this.spikes.trials_changed();
    return undefined;
  }

  _calc(c) {
    const old = String(c.old || ''), calcs = [...this.calcs];
    const at = calcs.findIndex((x) => x.name === old);
    if (c.delete) {
      if (at >= 0) calcs.splice(at, 1);
    } else {
      const got = this.calc_check(c);
      if (got.why) throw new ValueError(got.why);
      const fresh = new dsp.Calculation(got.name, got.formula, got.unit);
      if (at < 0) calcs.push(fresh); else calcs[at] = fresh;
    }
    this._save_calcs(calcs);
    this._stale();
  }

  /** Move these trials to the Trash folder in this browser's storage (the page asked first).
   * Not the one being recorded. */
  async _delete(trials) {
    const busy = this.busy_path();
    const paths = [...new Set(trials)].sort((a, b) => a - b).filter((i) => i >= 0 && i < this.paths.length).map((i) => this.paths[i]);
    const left = paths.filter((p) => p !== busy && store.trials.has(p));
    if (!left.length) {
      this.note = paths.length ? 'That trial is being recorded: stop recording to delete it' : '';
      return;
    }
    const gone = [], failed = [], to = join(this.data, TRASH, basename(this.folder));
    for (const p of left) {
      try {
        let name = basename(p), k = 2;
        while (store.trials.has(join(to, name))) name = `${stem(p)} (${k++}).h5`;
        await store.move_trial(p, join(to, name));
        this.store.forget(p);
        gone.push(p);
      } catch (e) { failed.push(basename(p)); }
    }
    const folder = this.folder;
    if (session.list_trials(folder).length) await this.open(folder);
    else this.clear();
    const one = gone.length === 1;
    this.note = `Took ${gone.length} trial${one ? '' : 's'} out of the session. ${one ? "It's" : "They're"} kept in this browser `
      + "(a Trash folder); putting a trial back isn't in the JavaScript version yet";
    if (failed.length) this.note += `; couldn't move ${failed.join(', ')}`;
  }

  static _change(cmd, c, d, auto, stems, shown) {
    const drop = (xs, x) => xs.filter((n) => n !== x);
    if (cmd === 'tick') {                        // a group, or a trial; a group takes its trials,
      if (c.kind === 'page') {                   // except those you set yourself
        d.hidden_groups = [...drop(d.hidden_groups, c.name), ...(c.on ? [] : [c.name])];
      } else {
        const s = stems[Math.trunc(Number(c.i))];
        d.hidden_trials = drop(d.hidden_trials, s);
        d.shown_trials = drop(d.shown_trials, s);
        d[c.on ? 'shown_trials' : 'hidden_trials'].push(s);
      }
    } else if (cmd === 'tick_all') {
      Object.assign(d, { hidden_groups: c.on ? [] : [...shown], hidden_trials: [], shown_trials: [] });
    } else if (cmd === 'tick_lit') {            // Only these (only) / tick the highlighted
      const ss = new Set((c.blocks || []).map((i) => stems[Math.trunc(Number(i))])), groups = new Set(c.pages || []);
      if (c.only) {
        Object.assign(d, { hidden_groups: shown.filter((n) => !groups.has(n)), hidden_trials: [], shown_trials: [...ss].sort() });
      } else {
        d.hidden_groups = d.hidden_groups.filter((n) => !groups.has(n));
        d.hidden_trials = d.hidden_trials.filter((s) => !ss.has(s));
        d.shown_trials = [...new Set([...d.shown_trials, ...ss])].sort();
      }
    } else if (cmd === 'rename') {
      d = groupsfile.rename(auto, d, String(c.old), String(c.new));
    } else if (cmd === 'move_group') {           // your order: this group at this row
      const names = [...shown], at = names.indexOf(c.name), row = Math.trunc(Number(c.row));
      if (at < 0) throw new ValueError(`No group called ${repr(c.name)}`);
      names.splice(at < row ? row - 1 : row, 0, names.splice(at, 1)[0]);
      Object.assign(d, { order: names, sorts: [] });
    } else if (cmd === 'sorts') {
      d.sorts = c.sorts.map(([k, w]) => [String(k), w === -1 ? -1 : 1]);
    } else if (cmd === 'organize') {
      d.organize = c.key === 'time' ? 'time' : '';
    } else if (cmd === 'combine') {
      d = groupsfile.combine(auto, d, [...c.names]);
    } else if (cmd === 'split') {
      d = groupsfile.split(auto, d, c.name);
    } else if (cmd === 'move') {                 // trials to a group (an existing one or a new name)
      for (const i of c.blocks) d = groupsfile.move(auto, stems, d, Math.trunc(Number(i)), String(c.page));
    } else if (cmd === 'color') {                // a group's own color; null: back to the setting
      d.colors = Object.fromEntries(Object.entries(d.colors).filter(([k]) => k !== c.name));
      if (c.color) d.colors[c.name] = c.color;
    } else if (cmd === 'looks') {
      for (const k of ['page_map', 'trial_map']) if (k in c) d[k] = String(c[k]);
      for (const k of Object.keys(PICK_NAMES)) if (k in c) Object.assign(d, colors.pick(d, k, String(c[k])));     // a color the Groups setting is made from
      if ('trial_opacity' in c) d.trial_opacity = Math.trunc(Number(c.trial_opacity));
      if ('avg_each' in c) d.avg_each = Boolean(c.avg_each);
    } else if (cmd === 'gain') {                 // a channel's amplifier gain (1: none)
      const gain = Number(c.gain);
      if (!(gain > 0)) throw new ValueError('A gain is a number above 0 (1 means no amplifier).');
      d.gains = Object.fromEntries(Object.entries({ ...d.gains, [String(c.name)]: gain }).filter(([, v]) => v !== 1));
    } else if (cmd === 'fit') {
      const kind = String(c.kind);
      if (!A.FITS.includes(kind)) {
        throw new ValueError(A.FITS_ALL.includes(kind) ? `The stimulus fit ${repr(kind)} isn't in the JavaScript version yet.` : `No stimulus fit called ${repr(kind)}`);
      }
      d.stim_fit = kind === 'Off' ? '' : kind;
    } else if (cmd === 'alike') {                // Group alike stimuli's setting: the groups follow
      for (const k of ['feats', 'by', 'n', 'close']) if (k in c) d.alike = { ...d.alike, [k]: c[k] };
    } else if (cmd === 'keep_alike') {           // the groups the map joined, kept as ordinary groups
      d = groupsfile.keep(auto, d);
    } else if (cmd === 'reset') {
      Object.assign(d, { renamed: {}, moved: {} });
    } else {
      throw new ValueError(`Unknown command ${repr(cmd)}`);
    }
    return d;
  }
}
