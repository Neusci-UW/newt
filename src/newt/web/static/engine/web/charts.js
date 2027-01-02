// The Analysis board's engine half (web/charts.py): the charts you add beside the Trials
// pane, and what each one draws, worked out here and sent to the page already shrunk
// (chartplan.envelope: two points per screen column), never the raw samples.
//
// The kinds: the trials over time (Response: each ticked group's average, with its ± SD or SEM
// shaded, and trials ticked on their own as traces), the stimulus over time (Stimulus), one
// number from each trial against the stimulus (a measure against the stimulus), and the spikes
// found (spikes.js): a raster, trial by trial, and each unit's waveforms. Every channel is
// read through trials.js (its gain, calculated channels).
//
// Saved with the session in analysis.json, under "board".
// Not as in the Python: the Fit measure isn't offered (datapad.NOT_HERE).
import * as A from '../analysis.js';
import * as analysisfile from '../analysisfile.js';
import * as chartplan from '../chartplan.js';
import * as colors from '../colors.js';
import * as D from '../datapad.js';
import * as grouping from '../grouping.js';
import * as SM from '../stimmeasures.js';
import { Rng, ValueError, breather, median, repr } from '../num.js';
import { stem } from '../store.js';

export const RESPONSE = 'Response', STIMULUS = 'Stimulus', MEASURE = 'Measure against stimulus';
export const RASTER = 'Raster', WAVEFORMS = 'Waveforms';
export const KINDS = { [RESPONSE]: 'Trials over time', [STIMULUS]: 'Stimulus over time', [MEASURE]: 'A measure against the stimulus',
  [RASTER]: 'Spikes, trial by trial', [WAVEFORMS]: "Each unit's spike shape" };
const MAX_WAVES = 150;                       // spikes of each unit drawn behind its average
const SERIES = ['', 'dV/dt', 'd²V/dt²'];       // a channel itself, its slope, its slope's slope
const FIELDS = {
  [RESPONSE]: { smooth: 0.2, bin: 0.0, layout: 'stacked', show_trials: false, show_average: true, threshold: false, dots: false, dot_size: 9 },
  [STIMULUS]: { bin: 0.0 },
  [MEASURE]: { x: '', channel: '', measure: '', window: 'stim', show_trials: true, show_average: true },
  [RASTER]: { dots: 3 },
  [WAVEFORMS]: { norm: false, show: 0, smooth: 0.1 },
};
const Y_MEASURES = Object.keys(D.MEASUREMENTS).filter((k) => !D.SPIKE_KEYS.includes(k) && k !== 'value' && !D.NOT_HERE.includes(k));
const WINDOWS = { stim: 'While the stimulus is on', trial: 'The whole trial' };
const SPREADS = ['', 'sd', 'sem'];
const BAND_ALPHA = 55 / 255;                 // a group's shaded spread
const BEHIND_ALPHA = 80 / 255;               // trials behind the averages, with Opacity on Auto
const DOT_ALPHA = 153 / 255, DOT_BEHIND = 102 / 255;      // a trial's dot on its own, or behind its group's average (Auto)
const KEEP = 600;                            // full-length traces and averages kept, newest used last

const { css, with_alpha } = colors;
const zeros = () => [new Float64Array(0)];
const finite = (a) => Float64Array.from(a, (v) => (Number.isFinite(v) ? v : 0));

/** [u32 header length][header JSON][padding to 8 bytes][f64 x][f32 each series], little-endian:
 * as {bytes, ctype}, an answer for the page. */
export function pack(head, arrays) {
  const h = new TextEncoder().encode(JSON.stringify(head));
  const pad = (8 - ((4 + h.length) % 8)) % 8, start = 4 + h.length + pad;
  const size = start + arrays.reduce((n, a, k) => n + a.length * (k === 0 ? 8 : 4), 0);
  const buf = new ArrayBuffer(size), u8 = new Uint8Array(buf);
  new DataView(buf).setUint32(0, h.length + pad, true);
  u8.set(h, 4);
  u8.fill(32, 4 + h.length, start);
  let at = start;
  arrays.forEach((a, k) => {
    if (k === 0) { new Float64Array(buf, at, a.length).set(a); at += 8 * a.length; }
    else { new Float32Array(buf, at, a.length).set(a); at += 4 * a.length; }
  });
  return { bytes: buf, ctype: 'application/octet-stream' };
}

export class Charts {
  constructor(trials) {
    this.trials = trials;
    this._folder = null;
    this.board = { charts: [], spread: 'sd' };
    this._kept = new Map();              // what (as text) -> array: traces and averages worked out
  }

  // -- the board ---------------------------------------------------------------------------
  /** The board of the session open now (read again when another one is opened). */
  _sync() {
    const folder = this.trials.folder;
    if (folder === this._folder) return;
    this._folder = folder;
    const saved = folder ? analysisfile.read_state(folder)[analysisfile.BOARD] : null;
    const charts = [];
    for (const c of (saved || {}).charts || []) {
      if (c && typeof c === 'object' && c.kind in KINDS) charts.push({ ...c, fields: { ...FIELDS[c.kind], ...(c.fields || {}) } });
    }
    const spread = (saved || {}).spread ?? 'sd';
    this.board = { charts, spread: SPREADS.includes(spread) ? spread : 'sd' };
    this._kept.clear();
  }

  _save() {
    if (this._folder === null) return;
    let y = 0;
    const charts = this.board.charts.map((c) => {          // lined up down the board, as the page shows them
      const [w, h] = c.kind === MEASURE || c.kind === WAVEFORMS ? [420, 420] : [560, 320];
      const out = { ...c, place: [0, y, w, h] };
      y += h + 20;
      return out;
    });
    analysisfile.save_part(this._folder, analysisfile.BOARD, { ...this.board, charts });
  }

  async state() {
    this._sync();
    const v = await this.trials.view();
    this._sync();
    const names = this.trials.names(), units = this._units();
    return { folder: this._folder || '', charts: this.board.charts, spread: this.board.spread, kinds: KINDS, series: SERIES,
      how: v.how ?? '', channels: names.map((n) => ({ name: n, unit: units[n] ?? 'V' })),
      x_measures: Object.entries(SM.MEASURES).map(([k, [name, unit]]) => [k, name, unit.replace('u', units[v.how] ?? 'V')]),
      y_measures: Y_MEASURES.map((k) => [k, D.MEASUREMENTS[k][0], D.MEASUREMENTS[k][2]]),
      windows: WINDOWS };
  }

  command(c) {
    this._sync();
    if (this._folder === null) throw new ValueError('Open a session first: charts are saved with it.');
    const cmd = c.cmd, charts = this.board.charts;
    if (cmd === 'add') {
      const kind = c.kind;
      if (!(kind in KINDS)) throw new ValueError(`No chart called ${repr(kind)}`);
      const taken = charts.map((x) => x.id), names = charts.map((x) => x.name);
      let k = 1, j = 1;
      while (taken.includes(`${kind} ${k}`)) k++;
      const named = (n) => (n === 1 ? kind : `${kind} ${n}`);
      while (names.includes(named(j))) j++;
      charts.push({ id: `${kind} ${k}`, kind, name: named(j), pin: null, linked: true, auto_hide: false,
        fields: { ...FIELDS[kind] }, look: {}, units: null, ...(kind === RESPONSE ? { ticked: [], spikes_set: false } : {}) });
    } else if (cmd === 'remove') {
      this.board.charts = charts.filter((x) => x.id !== c.id);
    } else if (cmd === 'set') {
      const chart = this._chart(c.id);
      for (const [k, val] of Object.entries(c.fields || {})) if (k in FIELDS[chart.kind]) chart.fields[k] = val;
      if ('ticked' in c && chart.kind === RESPONSE) {
        chart.ticked = c.ticked.map(([n, s]) => [String(n), Math.trunc(Number(s))]).filter(([, s]) => s >= 0 && s < SERIES.length)
          .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1]));
      }
    } else if (cmd === 'move') {                       // up or down the board
      const chart = this._chart(c.id), at = charts.indexOf(chart);
      const to = Math.max(0, Math.min(charts.length - 1, at + Math.trunc(Number(c.by))));
      charts.splice(to, 0, charts.splice(at, 1)[0]);
    } else if (cmd === 'spread') {
      if (!SPREADS.includes(c.spread)) throw new ValueError(`No spread called ${repr(c.spread)}`);
      this.board.spread = c.spread;
    } else {
      throw new ValueError(`Unknown command ${repr(cmd)}`);
    }
    this._save();
  }

  _chart(cid) {
    const chart = this.board.charts.find((x) => x.id === cid);
    if (!chart) throw new ValueError('That chart is gone.');
    return chart;
  }

  // -- what a chart draws ------------------------------------------------------------------
  /** What chart c.id draws: a time chart as {bytes, ctype} (see pack), the times x0 to x1 (s;
   * none: all of it) on `cols` screen columns; the other charts as {json}. */
  async data(c) {
    this._sync();
    const v = await this.trials.view();
    this._sync();
    const chart = structuredClone(this._chart(c.id)), spread = this.board.spread;
    if (!v.folder) return { json: { note: 'Open a session' } };
    if (chart.kind === MEASURE) return { json: await this._measure_chart(chart, v, spread) };
    if (chart.kind === RASTER) return { json: await this._raster(chart, v) };
    if (chart.kind === WAVEFORMS) return { json: await this._waveforms(chart, v, spread) };
    const cols = Math.max(50, Math.min(4000, Math.trunc(Number(c.cols ?? 800)) || 800));
    const [head, arrays] = await this._time_chart(chart, v, spread, c.x0 ?? null, c.x1 ?? null, cols);
    return pack(head, arrays);
  }

  _units() { return Object.fromEntries(this.trials.names().map((n) => [n, this.trials.unit_of(n)])); }

  /** [the sample rate, the trials ticked that have these channels at the first trial's rate],
   * as the Trials pane lists them. */
  _chosen(v, names) {
    const trials = v.blocks, good = trials.find((b) => b !== null);
    if (!good) return [0.0, []];
    const fs = Number(good.sample_rate), at = new Map();
    for (const [, bl] of v.shown) for (const i of bl) if (!at.has(i)) at.set(i, at.size);
    const ok = trials.map((_, i) => i).filter((i) => trials[i] !== null && !v.hidden.has(i) && trials[i].sample_rate === fs
      && names.every((n) => this.trials.has(i, n)));
    return [fs, ok.sort((a, b) => (at.get(a) ?? at.size) - (at.get(b) ?? at.size) || a - b)];
  }

  _plan(v, chosen) {
    const [picked, groups] = chartplan.ticked(v.shown, v.hidden, v.looks.hidden_groups);
    const kinds = v.kinds || {}, label = v.stim_label || new Map();
    const each = ([g, name, trials]) => {               // a combined group: an average for each stimulus in it
      if (!(name in kinds)) return [[g, name, trials]];
      const parts = new Map();
      for (const i of trials) { const lab = label.get(i) ?? name; if (!parts.has(lab)) parts.set(lab, []); parts.get(lab).push(i); }
      return parts.size > 1 ? [...parts].map(([lab, bl]) => [g, `${name}: ${lab}`, bl]) : [[g, name, trials]];
    };
    return chartplan.plan(v.shown, chosen, picked, groups, v.looks.avg_each ? each : null);
  }

  _opacity(v) {
    const o = Math.trunc(Number(v.looks.trial_opacity) || 0);
    return o > 0 ? o / 100 : null;
  }

  _trial_colors(v, trials) {
    const color = (g) => (g < v.colors.length ? v.colors[g] : colors.group_color(g));
    return chartplan.trial_colors(v.shown, trials, color, v.looks.trial_map || colors.SOLID, this._opacity(v));
  }

  _keep(key, make) {
    const kept = this._kept;
    if (kept.has(key)) {
      const out = kept.get(key);
      kept.delete(key);
      kept.set(key, out);
      return out;
    }
    const out = make();
    kept.set(key, out);
    while (kept.size > KEEP) kept.delete(kept.keys().next().value);
    return out;
  }

  /** Trial i's channel as every analysis reads it (trials.trace: its gain), and for series 1
   * or 2 its d/dt, averaged in bins. */
  _trace(v, i, name, series, fs, bin_ms, smooth) {
    if (!series && !(bin_ms > 0)) return this.trials.trace(i, name);          // as it is: nothing to keep
    return this._keep(JSON.stringify(['trace', v.paths[i], name, this.trials.tag(name), series, bin_ms, series ? smooth : 0]), () => {
      let out = this.trials.trace(i, name);
      if (series) out = A.derivative(out, fs, series, smooth);
      return Float32Array.from(A.bin_average(out, fs, bin_ms));
    });
  }

  /** [mean, SD, SEM] of these trials' traces at each sample (A.mean_spread). */
  _average(v, trials, name, series, fs, bin_ms, smooth) {
    return this._keep(JSON.stringify(['mean', trials.map((i) => v.paths[i]), name, this.trials.tag(name), series, bin_ms, series ? smooth : 0]),
      () => A.mean_spread(trials.map((i) => this._trace(v, i, name, series, fs, bin_ms, smooth))).slice(0, 3).map((a) => Float32Array.from(a)));
  }

  /** [header, [x, each series]] for a Response or Stimulus chart. */
  async _time_chart(chart, v, spread, x0, x1, cols) {
    const f = chart.fields, names = this.trials.names(), units = this._units(), how = v.how;
    let keys, show_trials, show_avg;
    if (chart.kind === STIMULUS) {
      if (!names.includes(how)) {
        return [{ note: !how ? 'Pick the stimulus channel in the Trials pane'
          : "This session's stimulus isn't a recorded channel: pick the one that recorded it, if any" }, zeros()];
      }
      [keys, show_trials, show_avg] = [[[how, 0]], true, false];
    } else {
      keys = (chart.ticked || []).filter(([n]) => names.includes(n) && n !== how)
        .sort((a, b) => names.indexOf(a[0]) - names.indexOf(b[0]) || a[1] - b[1]);
      if (!keys.length) return [{ note: 'Tick a channel to plot, above' }, zeros()];
      show_trials = Boolean(f.show_trials);
      show_avg = Boolean(f.show_average ?? true);
      if (!(show_trials || show_avg)) show_avg = true;
    }
    const [fs, chosen] = this._chosen(v, keys.map((k) => k[0]));
    if (!chosen.length) return [{ note: 'No trials ticked: tick some in the Trials pane' }, zeros()];
    const n = Math.max(...chosen.map((i) => v.blocks[i].data[0].length));
    const bin_ms = Number(f.bin || 0), smooth = Number(f.smooth || 0);
    if (x0 === null || x1 === null || !(Number(x1) > Number(x0))) [x0, x1] = [0.0, n / fs];
    const i0 = Math.max(0, Math.min(n - 1, Math.floor(Number(x0) * fs)));
    const i1 = Math.max(i0 + 2, Math.min(n, Math.ceil(Number(x1) * fs) + 1));
    const x = chartplan.envelope_x(i0, i1, cols, fs);
    const arrays = [x], plots = [];
    const [averaged, alone] = this._plan(v, chosen);
    const opacity = this._opacity(v), stems = v.paths.map(stem), breath = breather();
    for (const [name, s] of keys) {
      let unit = units[name] ?? 'V';
      unit = !s ? unit : s === 1 ? `${unit}/s` : `${unit}/s²`;
      const series = [], bands = [];
      let lo = Infinity, hi = -Infinity;
      const add = (y, color, width, k, label, way = 'zigzag') => {
        const e = chartplan.envelope(y, i0, i1, cols, way);
        for (let j = 0; j < e.length; j++) { const val = e[j]; if (val < lo) lo = val; if (val > hi) hi = val; }
        arrays.push(e);
        series.push({ c: color, w: width, k, g: label });
        return series.length;                    // its place among the plot's series (x is 0)
      };
      const tr = (i) => this._trace(v, i, name, s, fs, bin_ms, smooth);
      if (chart.kind === STIMULUS) {             // each group's trials in its color; trials alone in theirs
        for (const [g, gname, trials] of averaged) {
          const c = opacity !== null ? with_alpha(v.colors[g], Math.min(1.0, Math.max(0.02, opacity))) : v.colors[g];
          for (const i of trials) { add(tr(i), c, 1.2, 'trial', `${gname} · ${stems[i]}`); await breath(); }
        }
      } else if (show_trials) {                  // every trial of a group, faint behind its average
        for (const [, gname, trials] of averaged) {
          for (const [i, c] of this._trial_colors(v, trials)) {
            if (show_avg && opacity === null) c.a = Math.min(c.a, BEHIND_ALPHA);
            add(tr(i), css(c), 1, 'trial', `${gname} · ${stems[i]}`);
            await breath();
          }
        }
      }
      for (const [i, c] of this._trial_colors(v, alone)) {
        add(tr(i), css(c), chart.kind === RESPONSE ? 1 : 1.2, 'trial', stems[i]);
        await breath();
      }
      if (show_avg) {
        for (const [g, gname, trials] of averaged) {
          const color = v.colors[g];
          for (const i of trials) { tr(i); await breath(); }       // (read a trial at a time: the average is then quick)
          const [avg, sd, sem] = this._average(v, trials, name, s, fs, bin_ms, smooth);
          if (spread && trials.length > 1) {
            const sp = spread === 'sd' ? sd : sem;
            const a = add(avg.map((m, j) => m + (sp[j] || 0)), color, 0, 'hi', gname, 'high');
            const b = add(avg.map((m, j) => m - (sp[j] || 0)), color, 0, 'lo', gname, 'low');
            bands.push([a, b, with_alpha(color, BAND_ALPHA)]);
          }
          add(avg, color, 2, 'mean', `${gname}: average of ${trials.length}`);
          await breath();
        }
      }
      plots.push({ label: !s ? name : `${name} ${SERIES[s]}`, unit, series, bands, yr: hi >= lo ? [lo, hi] : null });
    }
    return [{ n: x.length, end: n / fs, x0: i0 / fs, x1: (i1 - 1) / fs, plots, trials: chosen.length }, arrays];
  }

  // -- a measure against the stimulus ---------------------------------------------------------
  async _measure_chart(chart, v, spread) {
    const f = chart.fields, names = this.trials.names(), units = this._units(), how = v.how;
    const xk = f.x, ch = f.channel, yk = f.measure;
    if (!how) return { note: 'Pick the stimulus channel in the Trials pane' };
    if (!(xk in SM.MEASURES) || !names.includes(ch) || !Y_MEASURES.includes(yk)) {
      return { note: 'Choose what to plot: a measure of a channel (Y) against a measure of the stimulus (X)' };
    }
    const [fs, chosen] = this._chosen(v, [ch]);
    if (!chosen.length) return { note: 'No trials ticked: tick some in the Trials pane' };
    const stim_unit = names.includes(how) ? units[how] ?? 'V' : 'V';
    const xs = new Map(), ys = new Map(), breath = breather();
    for (const i of chosen) {
      xs.set(i, this._stim_measure(v, i, xk));
      ys.set(i, this._response_measure(v, i, ch, yk, f.window ?? 'stim', fs));
      await breath();
    }
    const [averaged, alone] = this._plan(v, chosen);
    const stems = v.paths.map(stem);
    let points = [];
    const groups = [];
    const show_trials = Boolean(f.show_trials ?? true);
    let show_avg = Boolean(f.show_average ?? true);
    if (!(show_trials || show_avg)) show_avg = true;
    const auto = this._opacity(v) === null;
    const dot = (i, c, gname, behind = false) => {       // a dot is small: with Opacity on Auto, never very faint
      if (auto) c.a = behind ? DOT_BEHIND : Math.max(c.a, DOT_ALPHA);
      points.push([xs.get(i), ys.get(i), css(c), `${gname}${stems[i]}`]);
    };
    if (show_trials) {
      for (const [, gname, trials] of averaged) for (const [i, c] of this._trial_colors(v, trials)) dot(i, c, `${gname} · `, show_avg);
    }
    for (const [i, c] of this._trial_colors(v, alone)) dot(i, c, '');
    if (show_avg) {
      for (const [g, gname, trials] of averaged) {
        const ok = trials.filter((i) => Number.isFinite(xs.get(i)) && Number.isFinite(ys.get(i)));
        if (!ok.length) continue;
        const [mx, sx, ex] = A.mean_spread(ok.map((i) => [xs.get(i)])), [my, sy, ey] = A.mean_spread(ok.map((i) => [ys.get(i)]));
        const pick = (sd, sem) => (spread ? (spread === 'sd' ? sd : sem)[0] || 0 : 0.0);
        groups.push({ x: mx[0], y: my[0], ex: pick(sx, ex), ey: pick(sy, ey), c: v.colors[g], name: gname, n: ok.length });
      }
    }
    points = points.filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]));
    const when = { stim: 'while the stimulus is on', trial: 'through the trial' }[f.window] ?? '';
    return { x: { label: `Stimulus ${SM.MEASURES[xk][0].toLowerCase()}`, unit: SM.MEASURES[xk][1].replace('u', stim_unit) },
      y: { label: `${D.MEASUREMENTS[yk][0]} of ${ch}`, unit: D.unit_of(yk, units[ch] ?? 'V'), when },
      points, groups, spread,
      missing: chosen.filter((i) => !(Number.isFinite(xs.get(i)) && Number.isFinite(ys.get(i)))).length };
  }

  /** [trial i's stimulus with its gain, its rate], or null (grouping.stim_wave). */
  _stim_wave(v, i) {
    const w = grouping.stim_wave(v.blocks[i], v.how);
    if (w === null) return null;
    const gain = Number((v.looks.gains || {})[v.how] ?? 1.0) || 1.0;
    return [gain !== 1 ? w[0].map((y) => y / gain) : w[0], w[1]];
  }

  _stim_measure(v, i, key) {
    const gain = (v.looks.gains || {})[v.how] ?? 1.0;
    const m = this.trials.store.memo(v.paths[i], JSON.stringify(['stim measures', v.how, gain]), () => {
      const w = this._stim_wave(v, i);
      return w !== null ? SM.measure(w[0], w[1]) : null;
    });
    return m && key in m ? Number(m[key]) : NaN;
  }

  _response_measure(v, i, ch, key, when, fs) {
    return this._keep(JSON.stringify(['measure', v.paths[i], ch, key, when, v.how, this.trials.tag(ch)]), () => {
      const y = this._trace(v, i, ch, 0, fs, 0.0, 0.0);
      let t0 = 0.0, t1 = y.length / fs;
      if (when === 'stim') {
        const w = v.blocks[i].channel_names.includes(v.how) ? this._stim_wave(v, i) : null;
        const span = w !== null ? SM.on_span(w[0], w[1]) : null;
        if (span === null) return NaN;
        [t0, t1] = span;
      }
      const a = A.pyround(t0 * fs), b = Math.min(y.length, A.pyround(t1 * fs));
      if (b - a < 1) return NaN;
      return D.measure(key, Float64Array.from({ length: b - a }, (_, k) => (a + k) / fs), y.subarray(a, b), fs);
    });
  }

  // -- the spikes found (spikes.js) --------------------------------------------------------------
  /** [what spikes.js found, the trials ticked that were searched, in the Trials pane's order,
   * ''], or a note to show instead (last). */
  async _spikes(v) {
    const sp = await this.trials.spikes.view(), ev = sp.events, ch = sp.channel;
    if (!ch) return [null, null, 'No channel to find spikes on'];
    if (ev === null) return [null, null, 'No spikes found yet: tick Identify spikes in the Spikes panel'];
    const [, chosen] = this._chosen(v, [ch]);
    if (!chosen.length) return [null, null, 'No trials ticked: tick some in the Trials pane'];
    return [sp, chosen, ''];
  }

  /** Every spike of the units ticked, at its time in its trial, a row per trial ticked, each
   * row marked in its group's color. */
  async _raster(chart, v) {
    const [sp, chosen, note] = await this._spikes(v);
    if (note) return { note };
    const ev = sp.events, rows = new Map(chosen.map((i, r) => [i, r]));
    const group = new Map(v.shown.flatMap(([, bl], g) => bl.map((i) => [i, g])));
    const stems = v.paths.map(stem), t = [], r = [], u = [];
    for (let k = 0; k < ev.t.length; k++) {
      if (!sp.shown.has(ev.unit[k]) || !rows.has(ev.trial[k])) continue;
      t.push(Math.round(ev.t[k] * 1e5) / 1e5);
      r.push(rows.get(ev.trial[k]));
      u.push(ev.unit[k]);
    }
    return { rows: chosen.map((i) => ({ i, stem: stems[i], c: group.has(i) && group.get(i) < v.colors.length ? v.colors[group.get(i)] : null })),
      t, r, u, colors: Object.fromEntries(Object.keys(sp.color).map((k) => [k, with_alpha(sp.color[k], sp.opacity[k])])),
      end: Math.max(...chosen.map((i) => Number(v.blocks[i].duration_s))), dots: Math.trunc(Number(chart.fields.dots ?? 3)) };
  }

  /** Each unit's spikes (up to MAX_WAVES, faint) behind their average, with its spread: the
   * voltage, or its first or second d/dt; normalized to the unit's average peak if asked.
   * (Which spikes are drawn behind is a random pick, not the Python's.) */
  async _waveforms(chart, v, spread) {
    const [sp, chosen, note] = await this._spikes(v);
    if (note) return { note };
    const ev = sp.events, f = chart.fields, mine = new Set(chosen);
    if (!Array.from(ev.trial).some((b) => mine.has(b))) return { note: 'No spikes in the trials ticked' };
    const order = Math.trunc(Number(f.show || 0)), norm = Boolean(f.norm), smooth = Number(f.smooth || 0);
    const tms = ev.wave_t_ms;
    const fs = tms.length > 1 ? 1000 / median(Float64Array.from({ length: tms.length - 1 }, (_, k) => tms[k + 1] - tms[k])) : 1.0;
    const deriv = (w) => w.map((row) => A.derivative(row, fs, order, smooth));
    let peak = 0;
    for (let k = 1; k < tms.length; k++) if (Math.abs(tms[k]) < Math.abs(tms[peak])) peak = k;
    const rng = new Rng(0), list = (a) => Array.from(a, (x) => (Number.isFinite(x) ? Math.fround(x) : null));
    const mean_of = (w) => { const out = new Float64Array(w[0].length); for (const row of w) for (let j = 0; j < out.length; j++) out[j] += row[j] / w.length; return out; };
    const out = [];
    for (const u of [...sp.shown].sort((a, b) => a - b)) {
      let w = ev.waves.filter((_, k) => mine.has(ev.trial[k]) && ev.unit[k] === u);
      if (!w.length) continue;
      if (norm) {
        const size = w.reduce((sum, row) => sum + Math.abs(row[peak]), 0) / w.length;
        if (size > 0) w = w.map((row) => row.map((x) => x / size));
      }
      const idx = w.map((_, k) => k), count = Math.min(MAX_WAVES, w.length);
      for (let k = 0; k < count; k++) { const j = k + Math.floor(rng.random() * (idx.length - k)); [idx[k], idx[j]] = [idx[j], idx[k]]; }
      const shown = idx.slice(0, count);
      let avg = mean_of(w), each = shown.map((k) => w[k]);
      if (order) {
        avg = A.derivative(avg, fs, order, smooth);
        each = deriv(each);
        if (spread) w = deriv(w);
      }
      let band = null;
      if (spread) {
        const [, sd, sem] = A.mean_spread(w);
        band = list(finite(spread === 'sd' ? sd : sem));
      }
      out.push({ u, n: w.length, c: sp.color[u], a: sp.opacity[u], mean: list(avg), band, each: each.map(list) });
    }
    const unit = sp.unit, what = ['V', 'dV/dt', 'd²V/dt²'][order];
    return { t: list(tms), units: out, spread,
      y: { label: norm ? (!order ? "÷ the unit's average peak" : `${what}, ÷ the unit's average peak`) : !order ? sp.channel : what,
        unit: norm ? '' : !order ? unit : order === 1 ? `${unit}/s` : `${unit}/s²` } };
  }
}
