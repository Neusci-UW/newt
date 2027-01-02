// The DataPad's engine half (web/pad.py): the table of measurements (padmodel.js does the
// measuring), worked out here and sent to the page as text, never the raw samples. Its rows
// follow the Trials pane (trials.js): its groups, their order and its ticks (an unticked
// trial's rows are listed, struck out, not measured).
//
// - the table: a row per trial (or segment, pulse, or stretch added by hand), a column per
//   measurement the student adds, with mean ± SEM rows of all rows, each group or each value
//   of a column;
// - the preview: a row's trial, stimulus over response, shrunk to two points per screen column
//   (chartplan.envelope), its segments, the picked column's stretch shaded with its value, and
//   the quick values of whatever was last clicked or dragged there;
// - charts of one column against another (Y against X), one dot per ticked row.
//
// Saved with the session in analysis.json: "pad" (padmodel's Pad.state), "baseline" and the
// charts under "pad_charts".
//
// The Python answers one request at a time behind a lock; here every answer waits its turn
// (_locked), and the table is worked out a few rows at a time so live frames keep flowing.
//
// Not here (nor in the Python half): spike measurements, stimulus time or phase on the
// preview, Bars charts, recipe files, CSV. Not here, but in the Python: Python columns and
// the Fit measure (padmodel.js says so on the column).
import * as analysisfile from '../analysisfile.js';
import * as chartplan from '../chartplan.js';
import * as D from '../datapad.js';
import { pyround } from '../analysis.js';
import { ValueError, breather, clone } from '../num.js';
import * as P from '../padmodel.js';
import { stem } from '../store.js';
import { pack } from './charts.js';

const PAD = 'pad', BASELINE = 'baseline', CHARTS = analysisfile.PAD_CHARTS;
const STIM_UNITS = ['V', 1.0];                // [unit, per volt] of a stimulus level: the stimulator's volts
const QUICK_KEYS = ['value', 'mean', 'max', 'min', 'p2p', 'slope', 'area'];
const QUICK_SHORT = { value: 'Value', mean: 'Mean', max: 'Max', min: 'Min', p2p: 'Peak-to-peak', slope: 'Slope', area: 'Sum' };
const SERIES = ['#0072B2', '#D55E00', '#009E73', '#CC79A7', '#E69F00', '#56B4E9'];       // a chart's Y columns, when several
const ROW_ORDER = '#row';                     // a chart's X: the rows in order
const FAINT = 30;                             // an average's own trials drawn faint behind it, at most
const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
const int = (v, otherwise = NaN) => (v === undefined || v === null ? otherwise : Math.trunc(Number(v)));

/** What + Column offers, grouped: [[group, [[kind, key, label, help]]]]; no spikes yet, and no
 * Python column (it needs Python). */
export function menu() {
  const out = P.GROUPS.filter(([name]) => name !== 'Spikes')
    .map(([name, keys]) => [name, keys.map((k) => ['measure', k, D.MEASUREMENTS[k][0], D.MEASUREMENTS[k][2]])]);
  out.push(['Stimulus', [['level', '', 'Level of a segment', 'Read from the stimulus that was sent'],
    ['duration', '', 'Length of a segment', 'How long it lasts, from the stimulus']]]);
  out.push(['Trial', Object.entries(P.INFO).map(([k, [lab]]) => ['info', k, lab, ''])]);
  out.push(['Work out', [['formula', '', 'Formula', 'One line of the other columns: = dV / I_B * 1000']]]);
  return out;
}

/** The session's trials as the Trials pane shows them, as the DataPad reads them. */
export class Source {
  constructor(pad) { this.pad = pad; }

  trials() {
    const v = this.pad.v, trials = v.blocks || [], seen = new Set(), out = [];
    for (const [, bl] of v.shown || []) {
      for (const i of bl) if (!seen.has(i) && i >= 0 && i < trials.length && trials[i] !== null) { seen.add(i); out.push(i); }
    }
    trials.forEach((b, i) => { if (b !== null && !seen.has(i)) out.push(i); });
    return out;
  }

  trace(i, channel) { return this.pad.trace(i, channel); }

  unit(channel) { return channel ? this.pad.units.get(channel) ?? 'V' : ''; }

  segments(i) { return this.pad.segments(i); }

  spikes() { return null; }

  spike_channel() { return ''; }

  group(i) { return this.pad.groups.get(i) ?? ['', 1]; }

  stim_units() { return STIM_UNITS; }

  duration(i) {
    const b = this.pad.v.blocks[i];
    return b !== null ? Number(b.duration_s) : 0.0;
  }
}

export class Pad {
  constructor(trials) {
    this.trials = trials;
    this._turn = Promise.resolve();           // the lock: one answer at a time
    this.pad = new P.Pad();
    this.src = new Source(this);
    this.v = {};                              // the Trials pane as last seen (Trials.view)
    this.units = new Map();
    this.groups = new Map();                  // trial: [its group, its place in it]
    this.colors = new Map();
    this._folder = null;
    this._seen = null;
    this._data = null;                        // what every measurement reads: when it changes, measure again
    this.tab = new P.Table([]);
    this._fresh = false;
    this.version = 0;                         // bumped each time the table is worked out
    this.by = 'all';                          // mean ± SEM rows of: null, "all", "group" or a column
    this.quick = null;                        // what was last clicked or dragged on the preview (a Selection)
    this.base_on = false;
    this.base_sel = null;
    this.charts = [];
  }

  /** work(), once whatever was asked before it is done. */
  _locked(work) {
    const run = this._turn.then(work);
    this._turn = run.catch(() => {});
    return run;
  }

  // -- keeping up with the Trials pane -------------------------------------------------------
  async _sync() {
    const v = await this.trials.view();
    const folder = v.folder ?? null;
    if (folder !== this._folder) {
      this._folder = folder;
      const st = folder ? analysisfile.read_state(folder) : {};
      this.pad.restore(st[PAD]);
      const b = st[BASELINE] || {};
      this.base_sel = b.sel && typeof b.sel === 'object' ? P.Selection.from_dict(b.sel) : null;
      this.base_on = Boolean(b.on) && this.base_sel !== null;
      const got = (st[CHARTS] || {}).charts || [];
      this.charts = got.filter((c) => c && typeof c === 'object' && c.kind === 'Scatter' && c.id);
      this.quick = null;
      this._fresh = false;
    }
    if (v !== this._seen) {
      this._seen = this.v = v;
      const good = (v.blocks || []).find((b) => b !== null);
      this.units = new Map(good ? good.channel_names.map((n, k) => [n, good.units[k]]) : []);
      this.groups = new Map();
      for (const [name, bl] of v.shown || []) bl.forEach((i, k) => this.groups.set(i, [name, k + 1]));
      this.colors = new Map((v.shown || []).map(([name], g) => [name, (v.colors || [])[g]]).filter(([, c]) => c !== undefined));
      this._data_changed();
      this._fresh = false;
    }
  }

  /** The stimulus channel, a gain or the baseline changed: measure everything again. */
  _data_changed() {
    const v = this.v, gains = Object.entries((v.looks || {}).gains || {}).sort((a, b) => (a[0] < b[0] ? -1 : 1));
    const sig = JSON.stringify([String(v.folder), v.how ?? null, gains, this.base_on, this.base_sel ? this.base_sel.to_dict() : null]);
    if (sig !== this._data) {
      this._data = sig;
      this.pad.data_changed();
      this._fresh = false;
    }
  }

  async table() {
    if (!this._fresh) {
      const breath = breather();
      P.retitle(this.pad.columns, this.src);
      for (const i of this.src.trials()) {                    // each trial's segments found once (kept with the trial)
        this.segments(i);
        await breath();
      }
      this.tab = await this.pad.compute(this.src, this.v.hidden || new Set(), breath);
      this._fresh = true;
      this.version += 1;
    }
    return this.tab;
  }

  // -- what the measurements read -------------------------------------------------------------
  _gain(ch) { return Number(((this.v.looks || {}).gains || {})[ch] ?? 1.0) || 1.0; }

  /** Trial i's channel with its amplifier gain taken off (no baseline), or null. */
  raw(i, ch) {
    const trials = this.v.blocks || [];
    const b = i >= 0 && i < trials.length ? trials[i] : null;
    if (b === null || b === undefined || !ch || !b.channel_names.includes(ch)) return null;
    return this.trials.recorded(i, ch);
  }

  /** [trial i's channel as every measurement reads it: gain and baseline off, its rate]. */
  trace(i, ch) {
    let y = this.raw(i, ch);
    if (y === null) return null;
    const fs = Number(this.v.blocks[i].sample_rate);
    const w = ch !== this.v.how ? this.baseline_window(i) : null;
    if (w !== null) {
      const i0 = Math.max(0, pyround(w[0] * fs)), i1 = Math.min(y.length, pyround(w[1] * fs));
      let sum = 0, n = 0;
      for (let k = i0; k < i1; k++) if (!Number.isNaN(y[k])) { sum += y[k]; n += 1; }
      if (i1 > i0) { const rest = n ? sum / n : NaN; y = y.map((v) => v - rest); }
    }
    return [y, fs];
  }

  /** Trial i's segments: those of the stimuli it sent, lined up on the stimulus channel, else
   * read off that channel (padmodel.trial_segments). */
  segments(i) {
    const trials = this.v.blocks || [];
    if (!(i >= 0 && i < trials.length) || trials[i] === null) return [];
    const b = trials[i], how = this.v.how || '';
    const ch = b.channel_names.includes(how) ? how : '';
    const work = () => {
      const y = ch ? this.raw(i, ch) : null, fs = Number(b.sample_rate);
      return P.trial_segments(b.stimuli, P.send_onsets(b.stimuli, y, fs), y, fs);
    };
    return this.trials.store.memo(this.v.paths[i], JSON.stringify(['pad segments', ch, ch ? this._gain(ch) : 1.0]), work);
  }

  baseline_window(i) {
    if (!this.base_on || this.base_sel === null) return null;
    const w = P.sel_window(this.base_sel, this.segments(i));
    return w !== null && w[1] > w[0] ? w : null;
  }

  // -- the state the page shows ----------------------------------------------------------------
  state() {
    return this._locked(async () => {
      await this._sync();
      return this._state(await this.table());
    });
  }

  _state(tab) {
    const v = this.v, src = this.src, cols = this.pad.columns;
    const hidden = v.hidden || new Set(), stems = (v.paths || []).map(stem);
    const rows = [], seen = new Set();
    for (const r of tab.rows) {
      const [name, k] = src.group(r.trial);
      rows.push({ trial: r.trial, label: r.label, stem: r.trial < stems.length ? stems[r.trial] : '', group: name, n: k,
        color: this.colors.get(name) ?? '', off: hidden.has(r.trial), first: !seen.has(r.trial), t0: r.t0, t1: r.t1 });
      seen.add(r.trial);
    }
    const cells = cols.map((c) => {
      if (tab.text.has(c.name)) return tab.text.get(c.name).map((t, k) => (rows[k].off ? '' : t));
      return Array.from(tab.column(c.name), (x, k) => (rows[k].off ? '' : (c.fmt(x) || '—')));
    });
    const letters = [];
    for (const i of src.trials()) {
      for (const s of src.segments(i)) {
        const L = P.send_of(s[0])[1];          // B stands for B of every stimulus sent
        if (!letters.includes(L)) letters.push(L);
      }
    }
    return {
      folder: String(this._folder || ''), version: this.version, how: v.how || '',
      channels: [...this.units].map(([name, unit]) => ({ name, unit })),
      rows_mode: this.pad.rows_mode, rows_seg: this.pad.rows_seg,
      rows_modes: Object.fromEntries(Object.entries(P.ROWS).filter(([k]) => k !== 'bin')),       // no width box here yet
      letters, manual: this.pad.manual.length,
      columns: cols.map((c) => Pad._column(c, tab)), rows, cells,
      summary: this._summary(tab), by: this.by,
      baseline: { on: this.base_on, sel: this.base_sel ? this.base_sel.to_dict() : null, label: this.base_sel ? this.base_sel.label() : '' },
      quick: this.quick ? this.quick.to_dict() : null,
      quick_label: this.quick ? this.quick.label() : '',
      menu: menu(), measures: Object.fromEntries(Object.entries(D.MEASUREMENTS).map(([k, m]) => [k, [m[0], m[2]]])),
      info: Object.fromEntries(Object.entries(P.INFO).map(([k, [lab]]) => [k, lab])),
      funcs: P.FUNC_HELP, charts: this.charts,
    };
  }

  static _column(c, tab) {
    return { name: c.name, shown: c.shown(), title: c.title, title_auto: c.title_auto, kind: c.kind,
      key: c.key, channel: c.channel, over: c.over, sel: c.sel.to_dict(), where: c.sel.label(),
      expr: c.expr, scope: c.scope, own_unit: c.unit, unit: tab.units.get(c.name) ?? '',
      digits: c.digits, places: c.places, recipe: c.recipe(), error: tab.errors.get(c.name) ?? '',
      number: !tab.text.has(c.name) };
  }

  _summary(tab) {
    const by = this.by, cols = this.pad.columns;
    if (by === null || by === undefined || !cols.length || (by !== 'all' && by !== 'group' && this.pad.get(by) === null)) return [];
    const inc = tab.without(this.v.hidden || new Set());
    const sums = P.summarize(inc, this.src, by), keys = P.summary_keys(inc, this.src, by);
    return sums.map(([name, stats]) => {
      const trials = [...new Set(inc.rows.filter((r, k) => keys[k] === name).map((r) => r.trial))];
      let label, title;
      if (by === 'all') [label, title] = ['All rows', 'Average of all rows'];
      else if (by === 'group') [label, title] = [name || '(no group)', `Average of ${name || '(no group)'}`];
      else {
        const shown = this.pad.get(by).shown();
        [label, title] = [`${shown} = ${name}`, `Average where ${shown} = ${name}`];
      }
      const texts = [], ns = [];
      for (const c of cols) {
        const [m, s, n] = stats.get(c.name) ?? [NaN, NaN, 0];
        texts.push(n ? c.fmt(m) + (Number.isFinite(s) && s > 0 ? ` ± ${c.fmt(s)}` : '') : '');
        ns.push(n);
      }
      return { label, title: `${title} · ${trials.length} trial${trials.length === 1 ? '' : 's'}`, trials,
        color: by === 'group' ? this.colors.get(name) ?? '' : '', cells: texts, n: ns };
    });
  }

  // -- changes from the page ------------------------------------------------------------------
  /** Do what the page asked; {picked: k} when a column was added (the page picks it). */
  command(d) {
    return this._locked(async () => {
      await this._sync();
      if (this._folder === null) throw new ValueError('Open a session first: the DataPad is saved with it.');
      const cmd = String(d.cmd), out = {};
      if (cmd === 'add' || cmd === 'quick_add') out.picked = this._add(d);
      else if (cmd === 'segment' || cmd === 'point' || cmd === 'stretch') this._clicked(cmd, d);
      else if (cmd === 'baseline') {
        if (d.sel) this.base_sel = P.Selection.from_dict(d.sel);
        this.base_on = Boolean(d.on) && this.base_sel !== null;
        analysisfile.save_part(this._folder, BASELINE, { on: this.base_on, sel: this.base_sel ? this.base_sel.to_dict() : null });
        this._data_changed();
        return out;
      } else if (cmd === 'by') {
        this.by = d.by ?? null;
        this._fresh = false;
        return out;
      } else if (cmd.startsWith('chart_')) {
        this._chart_cmd(cmd, d);
        analysisfile.save_part(this._folder, CHARTS, { charts: this.charts });
        return out;
      } else this._change(cmd, d);
      this._fresh = false;
      P.retitle(this.pad.columns, this.src);
      analysisfile.save_part(this._folder, PAD, this.pad.state());
      return out;
    });
  }

  _col(d) {
    const k = d.k;
    if (!Number.isInteger(k) || !(k >= 0 && k < this.pad.columns.length)) throw new ValueError('That column is gone.');
    return this.pad.columns[k];
  }

  /** The segment a new column starts on: the second (the first is most often a baseline). */
  static _first_segment(segs) {
    return P.Selection.seg(segs.length > 1 ? segs[1][0] : (segs.length ? segs[0][0] : 'A'));
  }

  _add(d) {
    const names = this.pad.names(), q = this.quick;
    let c;
    if (d.cmd === 'quick_add') {
      if (q === null) throw new ValueError('Click the trace, a segment or drag a stretch on the preview first.');
      const ch = d.channel ?? '';
      c = P.quick_column(d.key, ch, this.src.unit(ch), q, names);
    } else {
      const segs = this.segments(int(d.trial, -1));
      const sel = q !== null && (!q.is_time() || q.is_point() || q.t1 > q.t0)
        ? P.Selection.from_dict(q.to_dict())                  // where you last clicked or dragged
        : Pad._first_segment(segs);
      const over = (q !== null && q.is_time()) || (this.pad.rows_mode === 'trial' && segs.length) ? 'window' : 'row';
      const ch = d.channel ?? '', kind = d.kind ?? 'measure';
      if (!own(P.KINDS, kind)) throw new ValueError(`No column kind '${kind}'`);
      if (kind === 'python') throw new ValueError(P.NO_PYTHON);
      c = P.new_column(kind, d.key ?? '', names, sel, over, ch, this.src.unit(ch), '', STIM_UNITS[0]);
    }
    this.pad.columns.push(c);
    return this.pad.columns.length - 1;
  }

  /** A click or drag on the preview: the quick values measure there, and the picked column (k,
   * if one is) measures there in every trial. */
  _clicked(cmd, d) {
    const trial = int(d.trial, -1), cols = this.pad.columns;
    let c = Number.isInteger(d.k) && d.k >= 0 && d.k < cols.length ? cols[d.k] : null;
    c = c !== null && ['measure', 'level', 'duration'].includes(c.kind) ? c : null;
    const segs = this.segments(trial);
    if (cmd === 'segment') {
      const letter = String(d.letter), extend = Boolean(d.extend), q = this.quick;
      if (extend && q !== null && !q.is_time()) {
        const order = segs.map((s) => s[0]);
        let a = q.first, b = letter;
        if (order.includes(a) && order.includes(b) && order.indexOf(b) < order.indexOf(a)) [a, b] = [b, a];
        this.quick = new P.Selection(a, b);
      } else this.quick = P.Selection.seg(letter);
      if (c !== null) P.window_to_segment(c, letter, extend, segs);
    } else if (cmd === 'point') {
      const trials = this.v.blocks || [];
      const fs = trial >= 0 && trial < trials.length && trials[trial] ? Number(trials[trial].sample_rate) : 1000.0;
      const t = Math.max(0.0, pyround(Number(d.t) * fs) / fs);       // on a sample
      this.quick = P.Selection.point(t);
      if (c !== null) P.window_to_point(c, t);
    } else {
      const [t0, t1] = [Math.max(0.0, Number(d.t0)), Math.max(0.0, Number(d.t1))].sort((a, b) => a - b);
      if (t1 - t0 > 1e-4) this.quick = P.Selection.time(t0, t1);
      if (this.pad.rows_mode === 'manual' && (d.k === null || d.k === undefined)) return;       // waits for Add as a row
      if (c !== null) P.window_to_time(c, t0, t1);
    }
  }

  _change(cmd, d) {
    const cols = this.pad.columns;
    if (cmd === 'set') {
      const c = this._col(d);
      for (const [k, val] of Object.entries(d.set || {})) {
        if (k === 'title') { c.title = String(val).trim(); c.title_auto = !c.title; }
        else if (k === 'sel') c.sel = P.Selection.from_dict(val);
        else if (['unit', 'channel', 'over', 'expr', 'scope'].includes(k)) c[k] = String(val);
        else if (k === 'key' && (own(D.MEASUREMENTS, val) || own(P.INFO, val))) c.key = val;
        else if (k === 'digits') c.digits = Math.max(0, Math.min(12, int(val, 0) || 0));
        else if (k === 'places') { c.places = Boolean(val); c.digits = Math.max(c.digits, c.places ? 0 : 1); }
      }
    } else if (cmd === 'what') {                  // what a column is: a measurement, a stimulus value, info…
      const c = this._col(d), kind = d.kind, key = d.key || '';
      if (!own(P.KINDS, kind ?? '')) throw new ValueError(`No column kind '${kind}'`);
      if (kind === 'python') throw new ValueError(P.NO_PYTHON);
      c.kind = kind;
      if (kind === 'measure' && !c.channel) c.channel = d.channel ?? '';
      if (['measure', 'level', 'duration'].includes(kind) && c.sel.is_time() && c.sel.t1 <= c.sel.t0 && !c.sel.is_point()) {
        c.sel = Pad._first_segment(this.segments(int(d.trial, -1)));
      }
      if (kind === 'measure') c.key = own(D.MEASUREMENTS, key) ? key : (own(D.MEASUREMENTS, c.key) ? c.key : 'mean');
      else if (kind === 'info') c.key = own(P.INFO, key) ? key : (own(P.INFO, c.key) ? c.key : 'trial');
    } else if (cmd === 'name') {
      const c = this._col(d), name = String(d.name).trim();
      if (name !== c.name) {
        const why = P.check_name(name, this.pad.names().filter((n) => n !== c.name));
        if (why) throw new ValueError(why);
        this.pad.rename(c, name);
      }
    } else if (cmd === 'fx') {
      const c = this._col(d);
      cols[cols.indexOf(c)] = P.parse_recipe(String(d.text), c, [...this.units.keys()]);
    } else if (cmd === 'move') {
      const c = this._col(d), k = cols.indexOf(c), to = k + int(d.by, 0);
      if (to >= 0 && to < cols.length) [cols[k], cols[to]] = [cols[to], cols[k]];
    } else if (cmd === 'remove') {
      cols.splice(cols.indexOf(this._col(d)), 1);
    } else if (cmd === 'clear') {
      this.pad.columns = [];
    } else if (cmd === 'rows') {
      if (own(P.ROWS, d.mode ?? '')) this.pad.rows_mode = d.mode;
      this.pad.rows_seg = String(d.seg || '');
    } else if (cmd === 'add_row') {
      const [t0, t1] = [Number(d.t0), Number(d.t1)].sort((a, b) => a - b);
      if (![t0, t1].every(Number.isFinite) || !Number.isInteger(int(d.trial))) throw new ValueError('Drag a stretch on the preview first.');
      this.pad.manual.push({ trial: int(d.trial), t0, t1 });
    } else if (cmd === 'clear_rows') {
      this.pad.manual = [];
    } else throw new ValueError(`Unknown command '${cmd}'`);
  }

  // -- the preview ----------------------------------------------------------------------------
  /** A row's trial (or a summary row's trials, averaged), stimulus over response, the times x0
   * to x1 (s; none: all of it) on `cols` screen columns, packed as charts.pack packs a chart,
   * with its segments, the picked column's stretch and value, the baseline and the quick values
   * in the header: {bytes, ctype}. */
  preview(d) {
    return this._locked(async () => {
      await this._sync();
      const [head, arrays] = this._preview(d, await this.table());
      return pack(head, arrays);
    });
  }

  _preview(d, tab) {
    const v = this.v, blocks = v.blocks || [], none = [new Float64Array(0)];
    if (!v.folder) return [{ note: 'Open a session' }, none];
    const ok = (i) => Number.isInteger(i) && i >= 0 && i < blocks.length && blocks[i] !== null;
    const chans = [d.stim, d.resp].filter((ch) => this.units.has(ch));
    const avg = (d.avg || []).map((i) => int(i)).filter(ok);
    const trial = int(d.trial, -1);
    let trials = avg.length ? avg : (ok(trial) ? [trial] : []);
    if (!trials.length || !chans.length) return [{ note: !trials.length ? 'Pick a row of the table to see its trial' : 'Pick the channels' }, none];
    const fs = Number(blocks[trials[0]].sample_rate);
    trials = trials.filter((i) => Number(blocks[i].sample_rate) === fs);
    const n = Math.max(...trials.map((i) => blocks[i].data[0].length));
    const cols = Math.max(50, Math.min(4000, int(d.cols, 800) || 800));
    let x0 = d.x0 ?? null, x1 = d.x1 ?? null;
    if (x0 === null || x1 === null || !(Number(x1) > Number(x0))) [x0, x1] = [0.0, n / fs];
    const i0 = Math.max(0, Math.min(n - 1, Math.floor(Number(x0) * fs)));
    const i1 = Math.max(i0 + 2, Math.min(n, Math.ceil(Number(x1) * fs) + 1));
    const arrays = [chartplan.envelope_x(i0, i1, cols, fs)], plots = [];
    for (const ch of chans) {
      const series = [], ys = trials.map((i) => this.trace(i, ch)).filter((got) => got !== null).map(([y]) => y);
      let lo = Infinity, hi = -Infinity;
      const add = (y, kind) => {
        const e = chartplan.envelope(y, i0, i1, cols);
        for (const u of e) if (Number.isFinite(u)) { if (u < lo) lo = u; if (u > hi) hi = u; }
        arrays.push(e);
        series.push(kind);
      };
      if (ys.length > 1) {
        for (const y of ys.slice(0, FAINT)) add(y, 'faint');
        const m = Math.max(...ys.map((y) => y.length)), sum = new Float64Array(m), count = new Float64Array(m);
        for (const y of ys) for (let k = 0; k < y.length; k++) if (!Number.isNaN(y[k])) { sum[k] += y[k]; count[k] += 1; }
        add(sum.map((s, k) => (count[k] ? s / count[k] : NaN)), 'bold');       // (NaN past a shorter trial's end)
      } else if (ys.length) add(ys[0], 'bold');
      plots.push({ label: ch, unit: this.units.get(ch) ?? 'V', series, yr: hi >= lo ? [lo, hi] : null, stim: ch === v.how });
    }
    const head = { n: arrays[0].length, end: n / fs, x0: i0 / fs, x1: (i1 - 1) / fs, plots, fs, avg: Boolean(avg.length) };
    const segs = this.segments(trials[0]);
    head.segs = segs.map((s) => [s[0], s[1], s[2], String(s[3].kind ?? '')]);
    head.base = this.baseline_window(trials[0]);
    if (avg.length) return [{ ...head, win: null, lit: [], value: '', quick: null, label: d.title || 'Average' }, arrays];
    Object.assign(head, this._window_of(d, tab, trial, segs));
    head.quick = this._quick_values(trial, segs);
    return [head, arrays];
  }

  /** The picked column's stretch in this row, the segments it measures, its value; with none,
   * the quick values' own. */
  _window_of(d, tab, i, segs) {
    const k = d.row;
    const row = Number.isInteger(k) && k >= 0 && k < tab.rows.length && tab.rows[k].trial === i ? tab.rows[k] : null;
    const cols = this.pad.columns;
    const c = Number.isInteger(d.col) && d.col >= 0 && d.col < cols.length ? cols[d.col] : null;
    const order = segs.map((s) => s[0]);
    const send = row !== null ? P.send_at(segs, row.t0) : 1;
    const seen = P.scoped(segs, send);                // the column's B is B of the row's own stimulus
    const seen_order = seen.map((s) => s[0]);
    let letters = new Set(), w = null, value = '';
    if (c !== null) {
      if (['measure', 'level', 'duration'].includes(c.kind) && !(c.kind === 'measure' && c.over === 'row')) {
        letters = new Set(c.sel.letters(seen_order).map((L) => (send === 1 || P.send_of(L)[0] > 1 ? L : `${send}${L}`)));
      }
      const wins = tab.windows.get(c.name) ?? null;
      if (wins !== null && row !== null && k < wins.length) w = wins[k];
      else if (c.kind === 'level' || c.kind === 'duration') w = P.sel_window(c.sel, seen);
      if (row !== null && tab.values.has(c.name) && !(this.v.hidden || new Set()).has(row.trial)) {
        const text = tab.text.has(c.name) ? tab.text.get(c.name)[k] : (c.fmt(tab.values.get(c.name)[k]) || '—');
        value = `${text} ${tab.units.get(c.name) ?? ''}`.trim();
      }
    }
    if (row !== null && row.t0 !== null && !letters.size && ['segment', 'pulse'].includes(this.pad.rows_mode)) {
      letters = new Set([row.label.split('·')[0]]);
    }
    if (c === null || !letters.size) {                // nothing of a column's: the quick values' own
      const q = this.quick;
      if (q !== null && !q.is_time()) letters = new Set(q.letters(order));
      if (q !== null && w === null && c === null) w = P.sel_window(q, segs);
    }
    if (w !== null && !Number.isFinite(w[1])) w = [w[0], this.src.duration(i)];
    let label = `Trial ${i + 1}` + (row !== null && row.label ? ` · row ${row.label}` : '');
    const [name, k_in] = this.src.group(i);
    if (name) label += ` · ${name}, trial ${k_in} of the group`;
    return { win: w !== null ? [...w] : null, lit: [...letters].sort(), value,
      vname: c !== null && value ? c.shown() : '', label, recipe: c !== null ? c.recipe() : '' };
  }

  /** The common measurements of what was last clicked or dragged, in this trial, on every
   * channel: each one, clicked, becomes a column. */
  _quick_values(i, segs) {
    const q = this.quick;
    if (q === null) return null;
    const w = P.sel_window(q, segs);
    if (w === null) return { where: q.label(), missing: true, lines: [] };
    const point = q.is_point() || (q.is_phase() && q.ph0 === q.ph1);
    const keys = point ? ['value'] : QUICK_KEYS.filter((k) => k !== 'value');
    const lines = [];
    for (const [ch, u] of this.units) {
      if (this.raw(i, ch) === null) continue;
      lines.push([ch, keys.map((key) => {
        const x = P.measure_sel(this.src, i, ch, key, q, segs);
        return [key, QUICK_SHORT[key], Number.isFinite(x) ? `${P.fmt(x, 3)} ${D.unit_of(key, u)}`.trim() : '—', D.MEASUREMENTS[key][0]];
      })]);
    }
    return { where: q.label(), missing: false, lines };
  }

  // -- for figures (not here yet) ----------------------------------------------------------------
  /** The numbers a figure plots: these columns of the ticked rows, their groups and the groups' colors. */
  snapshot(cols) {
    return this._locked(async () => {
      await this._sync();
      const inc = (await this.table()).without(this.v.hidden || new Set());
      return { rows: inc.rows.map((r) => r.trial + 1), groups: inc.rows.map((r) => this.src.group(r.trial)[0]),
        colors: Object.fromEntries(this.colors),
        cols: Object.fromEntries(cols.filter((c) => inc.values.has(c)).map((c) => [c, Array.from(inc.column(c))])),
        units: Object.fromEntries(cols.map((c) => [c, inc.units.get(c) ?? ''])) };
    });
  }

  /** The table's version, worked out again first if the Trials pane or a column changed. */
  fresh_version() {
    return this._locked(async () => {
      await this._sync();
      await this.table();
      return this.version;
    });
  }

  /** The columns of numbers a figure can plot: name, shown name, unit. */
  numbers() {
    return this._locked(async () => {
      await this._sync();
      const tab = await this.table();
      return this.pad.columns.filter((c) => !tab.text.has(c.name)).map((c) => ({ name: c.name, shown: c.shown(), unit: tab.units.get(c.name) ?? '' }));
    });
  }

  /** The DataPad's charts (Y against X), as their settings. */
  chart_specs() {
    return this._locked(async () => {
      await this._sync();
      return clone(this.charts);
    });
  }

  // -- charts of one column against another -----------------------------------------------------
  _chart_cmd(cmd, d) {
    if (cmd === 'chart_add') {
      const taken = new Set(this.charts.map((c) => c.id));
      let k = 1;
      while (taken.has(`Scatter ${k}`)) k += 1;
      this.charts.push({ id: `Scatter ${k}`, kind: 'Scatter', name: `Scatter ${k}`, fields: { x: null, y: [] }, look: {}, typed: [], removed: [] });
      return;
    }
    const chart = this.charts.find((c) => c.id === d.id);
    if (!chart) throw new ValueError('That chart is gone.');
    if (cmd === 'chart_remove') this.charts.splice(this.charts.indexOf(chart), 1);
    else if (cmd === 'chart_set') {
      const f = chart.fields = chart.fields || {};
      if (own(d, 'x')) f.x = d.x || null;
      if (own(d, 'y')) f.y = (d.y || []).map(String);
      for (const k of ['xlog', 'ylog']) if (own(d, k)) (chart.look = chart.look || {})[k] = Boolean(d[k]);
    } else throw new ValueError(`Unknown command '${cmd}'`);
  }

  /** What a chart draws: one dot per ticked row, Y against X (a column, or the rows in order);
   * with one Y each dot in its group's color, with several each Y in its own. */
  chart(d) {
    return this._locked(async () => {
      await this._sync();
      const tab = await this.table();
      const chart = this.charts.find((c) => c.id === d.id);
      if (!chart) return { note: 'That chart is gone' };
      const f = chart.fields || {}, look = chart.look || {};
      const numbers = this.pad.columns.map((c) => c.name).filter((name) => tab.values.has(name) && !tab.text.has(name));
      const xk = f.x, ys = (f.y || []).filter((y) => numbers.includes(y));
      if (!numbers.length) return { note: 'Add columns to the DataPad, then choose Y and X here' };
      if (!xk || !ys.length || (xk !== ROW_ORDER && !numbers.includes(xk))) return { note: 'Choose what runs up (Y) and what runs across (X)' };
      const inc = tab.without(this.v.hidden || new Set());
      const k_of = new Map(tab.rows.map((r, k) => [r.key(), k]));
      const x = xk === ROW_ORDER ? Float64Array.from(inc.rows, (_, k) => k + 1) : inc.column(xk);
      const shown = new Map(this.pad.columns.map((c) => [c.name, c.shown()]));
      const points = [], series = [];
      ys.forEach((yk, j) => {
        const y = inc.column(yk), color = SERIES[j % SERIES.length];
        series.push({ name: shown.get(yk) ?? yk, unit: inc.units.get(yk) ?? '', color });
        inc.rows.forEach((row, r) => {
          if (!Number.isFinite(x[r]) || !Number.isFinite(y[r]) || (look.xlog && !(x[r] > 0)) || (look.ylog && !(y[r] > 0))) return;
          const group = this.src.group(row.trial)[0];
          points.push([x[r], y[r], ys.length === 1 ? this.colors.get(group) ?? color : color, k_of.get(row.key()) ?? -1, row.trial,
            `Trial ${row.trial + 1}` + (row.label ? ` · ${row.label}` : '') + (group ? ` · ${group}` : '')]);
        });
      });
      return { x: { name: xk === ROW_ORDER ? 'Row' : shown.get(xk) ?? xk, unit: xk === ROW_ORDER ? '' : inc.units.get(xk) ?? '', sub: xk !== ROW_ORDER },
        ys: series, points, xlog: Boolean(look.xlog), ylog: Boolean(look.ylog),
        left: ys.length === 1 ? inc.rows.length - new Set(points.map((p) => p[3])).size : 0 };
    });
  }
}
