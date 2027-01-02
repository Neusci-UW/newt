// The live acquisition view's engine half (web/live.py): the input, a ring buffer, and
// frames for the page.
//
// Each chunk the backend makes is kept (the newest seconds), the calculated channels are
// worked out for it (dsp.Chain, a chunk at a time), and the window on screen is turned into
// a min/max envelope (two points per screen column) and handed to the pages that are
// listening, as it arrives.
//
// The setup is a Config: the simulated rig below, to start with (Set up can move it to the NI
// DAQ, where Newt was started with its DAQ bridge). The page changes it through rig.js,
// which changes this Config in place, so the stimulators keep theirs.
import * as backends from '../backends.js';
import * as colors from '../colors.js';
import * as config from '../config.js';
import * as dsp from '../dsp.js';
import { ValueError } from '../num.js';
import { RingBuffer } from '../ringbuffer.js';
import * as sim from '../simulation.js';
import { read_settings, update_settings } from '../store.js';
import { Review } from './review.js';
import { Rig } from './rig.js';

export const HELD_S = 10.0;                   // seconds kept, at least (more when the window is longer)
export const MAX_WINDOW_S = 60.0;
export const WINDOWS = [0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 60.0];

// [input, name, units, displayed = volts * scale, what it records: [cell, kind] or null]
const INPUTS = [['ai0', 'Cell 1 (inside)', 'mV', 100.0, [0, 'intracellular']],
  ['ai1', 'Cell 2 (inside)', 'mV', 100.0, [1, 'intracellular']],
  ['ai2', 'Cell 3 (outside)', 'V', 1.0, [2, 'extracellular']],
  ['ai3', 'Stimulus', 'V', 1.0, null]];

/** The simulated rig: the default three-cell chain (the stimulus drives cell 1, 1 excites 2,
 * 2 excites 3, 3 inhibits 1), two cells recorded from inside, one from outside, and the
 * stimulus wired back to ai3. */
export function make_cfg() {
  const net = sim.default_network();
  net.recordings = INPUTS.filter((r) => r[4]).map(([phys, , , , rec]) => sim.Recording(phys, { cell: rec[0], kind: rec[1] }));
  const chans = INPUTS.map(([phys, name, units, scale]) => new config.Channel(phys, name, { units, scale, width: 1.25 }));
  colors.fill_colors(chans);
  const rate = 20000.0;
  return new config.Config({ backend: 'simulated', sample_rate: rate, chunk_size: config.auto_chunk_size(rate),
    channels: chans, stim_monitor: 'ai3', sim_network: net, window_s: 5.0 });
}

export class Live {
  constructor(cfg = null) {
    this.cfg = cfg || make_cfg();
    this.config_path = null;
    this.backend = backends.make_backend(this.cfg);
    this.output = backends.make_output(this.cfg, this.backend);
    this._sub = this.backend.subscribe((c) => this._chunk(c));
    this._sim_backend = null;        // kept while another input is used: its cells carry on
    this.window_s = Math.min(MAX_WINDOW_S, Math.max(0.01, Number(this.cfg.window_s)));
    this.cols = 1200;                // screen columns the page draws (it tells us)
    this.last_stim = '';             // what the Stimulator sent last
    this.recording = null;           // Record (record.js), once it's made
    const saved = read_settings().y_ranges || {};
    this.y_ranges = Object.fromEntries(Object.entries(saved).filter(([, v]) => Array.isArray(v) && v.length === 2));
    this.ring = null;
    this._ring_fs = 0.0;
    this._newest_wall = 0.0;         // wall time (ms) the newest chunk reached us
    this._frame = null;
    this._frame_id = 0;
    this._listeners = new Set();     // fn(frame): the pages' streams
    this._soon = null;
    this.relayout();
    this.rig = new Rig(this);
    this.review = new Review(this);
  }

  // -- the setup ------------------------------------------------------------------
  /** After the channels, rate or calculations changed: the rings, scaling, colors and
   * calculations for the channels on now. Kept data stays if the inputs did. */
  relayout() {
    const cfg = this.cfg, chans = cfg.channels, fs = Number(cfg.sample_rate);
    const cap = Math.trunc(Math.max(HELD_S, this.window_s) * fs * 1.05) + 2 * cfg.chunk_size;
    if (this.ring === null || this.ring.n !== chans.length || this._ring_fs !== fs) {
      this.ring = new RingBuffer(chans.length, cap);
      this._ring_fs = fs;
    } else if (this.ring.cap < cap) {
      this.ring.resize(cap);
    }
    this.scale = chans.map((c) => c.scale);
    this.offset = chans.map((c) => c.offset);
    this.chain = new dsp.Chain(cfg.calculations, chans.map((c) => c.name), fs);
    const k = this.chain.calcs.length;
    this.calc_colors = Array.from({ length: k }, (_, j) => colors.PALETTE[(chans.length + j) % colors.PALETTE.length]);
    this.calc_ring = new RingBuffer(k, this.ring.cap);
    if (k && this.ring.length) {            // the calculations over what's held
      this.chain.reset();
      this.calc_ring.append(this.ring.t, this._calc(this.ring.y));
    }
    this.touch();
  }

  /** The calculated channels for samples of the channels (raw volts, a row each). */
  _calc(y_raw) {
    const k = this.chain.calcs.length, m = y_raw.length ? y_raw[0].length : 0;
    if (!k) return [];
    const env = {};
    this.cfg.channels.forEach((ch, i) => {
      const sc = this.scale[i], off = this.offset[i], row = y_raw[i], out = new Float64Array(m);
      for (let j = 0; j < m; j++) out[j] = row[j] * sc + off;
      env[ch.name] = out;
    });
    return this.chain.stream(env, this.cfg.sample_rate)
      .map((y) => (y === null ? new Float32Array(m).fill(NaN) : Float32Array.from(y)));
  }

  /** Swap the input device under everything that reads it (acquiring is stopped). */
  use_backend(backend, device = '') {
    const cfg = this.cfg, old = this.backend, was = cfg.backend;
    cfg.backend = backend;
    let made = backend === 'simulated' ? this._sim_backend : null;
    try {
      made = made || backends.make_backend(cfg);
    } catch (e) {                          // (an input that isn't here: nothing changes)
      cfg.backend = was;
      throw e;
    }
    cfg.audio_device = device;
    old.stop();
    old.unsubscribe(this._sub);
    if (this.output !== null && this.output.busy) this.output.stop();
    if (old instanceof backends.SimulatedBackend) this._sim_backend = old;
    this.backend = made;
    this.backend.subscribe(this._sub);          // the same function: it keeps reading
    if ('on_fail' in made) made.on_fail = () => this._failed();
    if (this.recording !== null) this.recording.rec.rebind(this.backend);
    this.output = backends.make_output(cfg, this.backend);
    this.touch();
  }

  /** Acquiring ended by itself (the NI DAQ unplugged, its bridge gone; the status line says
   * which): as Stop, so the trial being recorded is saved with what came in. */
  _failed() {
    if (this.recording !== null) this.recording.run_stopping();
    if (this.output !== null) this.output.stop();
    this.touch();
  }

  // -- commands from the page -----------------------------------------------------
  async run(on) {
    const rec = this.recording;
    if (on && !this.backend.running) {
      this.ring.clear();
      this.calc_ring.clear();
      this.chain.reset();
      await this.backend.start();                      // (the NI DAQ answers that it has; a setup it refuses throws)
      if (rec !== null) await rec.run_started();       // with Record on, a trial starts with the run
    } else if (!on && this.backend.running) {
      if (rec !== null) rec.run_stopping();            // the trial ends; Record stays on for the next Run
      if (this.output !== null) this.output.stop();
      this.backend.stop();
    }
    this.touch();
  }

  set_window(s) {
    s = Number(s);
    if (!(s > 0)) throw new ValueError('The window is a number of seconds, more than 0.');
    this.window_s = this.cfg.window_s = Math.min(MAX_WINDOW_S, Math.max(0.01, s));
    this.relayout();                       // (holds more, if it's longer)
  }

  set_cols(n) {
    this.cols = Math.max(50, Math.min(4000, Math.trunc(n)));
    this.touch();
  }

  /** A channel's Y range, kept from launch to launch; null for Auto (fit the trace). */
  set_yrange(name, lo, hi) {
    if (lo === null || lo === undefined || hi === null || hi === undefined) {
      delete this.y_ranges[name];
    } else {
      lo = Number(lo); hi = Number(hi);
      if (!(Number.isFinite(lo) && Number.isFinite(hi)) || lo === hi) {
        throw new ValueError('The top and bottom of the plot need two different numbers.');
      }
      this.y_ranges[name] = [Math.min(lo, hi), Math.max(lo, hi)];
    }
    update_settings({ y_ranges: this.y_ranges });
  }

  /** A stimulator just sent `stimulus` (described as `desc`, as `wave`). */
  sent(desc, stimulus = null, wave = null) {
    this.last_stim = desc;
    if (this.recording !== null) this.recording.sent(desc, stimulus, wave);
  }

  /** Each channel's cell's firing rate (spikes/s) on the simulated rig; null elsewhere. */
  _rates() {
    const cfg = this.cfg;
    if (!(this.backend.running && typeof this.backend.rates === 'function')) return cfg.channels.map(() => null);
    const rates = this.backend.rates(10.0);
    return cfg.channels.map((c) => {
      const r = c.physical === cfg.stim_monitor ? null : sim.recording_for(cfg.sim_network, c.physical);
      return r !== null && r.cell >= 0 && r.cell < rates.length ? rates[r.cell] : null;
    });
  }

  state() {
    const cfg = this.cfg, rates = this._rates();
    const shown = (col) => ({ light: colors.display_color(col, 'light'), dark: colors.display_color(col, 'dark') });
    const chans = cfg.channels.map((c, i) => ({ name: c.name, units: c.units, ...shown(c.color), rate: rates[i],
      width: c.width, y: this.y_ranges[c.name] ?? null, stim: c.physical === cfg.stim_monitor }));
    this.chain.calcs.forEach((c, j) => chans.push({ name: c.name, units: c.unit, ...shown(this.calc_colors[j]),
      rate: null, width: 1.0, calc: true, formula: c.formula, problem: this.chain.problems[j],
      y: this.y_ranges[c.name] ?? null }));
    const err = this.backend.error;
    return {
      channels: chans,
      running: this.backend.running,
      error: err ? String(err.message || err) : '',
      window_s: this.window_s, windows: WINDOWS, max_window: MAX_WINDOW_S,
      fs: this.backend.actual_rate, chunk_ms: 1000 * cfg.chunk_size / cfg.sample_rate,
      stim_busy: Boolean(this.output !== null && this.output.busy), last_stim: this.last_stim,
      can_stim: this.output !== null,
      record: this.recording !== null ? this.recording.state() : null,
      setup: this.rig.state(), review: this.review.state(),
    };
  }

  close() { return this.run(false); }

  // -- frames ---------------------------------------------------------------------
  /** `fn(frame)` gets the newest frame now (if there is one) and every one after it. */
  listen(fn) {
    this._listeners.add(fn);
    if (this._frame !== null) fn(this._frame);
    else this.touch();
    return () => this._listeners.delete(fn);
  }

  /** Make a frame even without new data (the window changed...). */
  touch() {
    if (this._soon !== null) return;
    this._soon = setTimeout(() => { this._soon = null; this._emit(); }, 0);
  }

  _chunk(c) {
    if (c.data.length !== this.ring.n) return;       // (one from before the channels changed)
    this.ring.append(c.t, c.data);
    if (this.calc_ring.n) this.calc_ring.append(c.t, this._calc(c.data));
    this._newest_wall = Date.now();
    this._emit();
  }

  _emit() {
    if (this.ring === null || this.rig === undefined) return;
    this._frame = this._build();
    this._frame_id += 1;
    for (const fn of this._listeners) fn(this._frame);
  }

  /** One frame: the window on screen, channels then calculated channels, in display units. */
  _build() {
    const t0 = performance.now();
    const n_win = Math.max(1, Math.round(this.window_s * this.backend.actual_rate));
    const held = this.ring.length, from = Math.max(0, held - n_win);
    const t = this.ring.t.subarray(from);
    const y = this.ring.y.map((r) => r.subarray(from));
    let { x, ys, newest } = envelope(t, y, this.cols, this.scale, this.offset);
    const k = this.calc_ring.n;
    if (k) {
      if (this.calc_ring.length === held) {
        const got = envelope(t, this.calc_ring.y.map((r) => r.subarray(from)), this.cols);
        ys = [...ys, ...got.ys];
        newest = [...newest, ...got.newest];
      } else {
        for (let j = 0; j < k; j++) { ys.push(new Float32Array(x.length).fill(NaN)); newest.push(NaN); }
      }
    }
    return pack(this._newest_wall, t.length ? t[t.length - 1] : 0.0, this.window_s, performance.now() - t0, x, newest, ys);
  }
}

/** {x, ys, newest}: `y` (a row per channel) as two points per screen column (its min and
 * max, alternating so the line zigzags through every column), or every sample if there are
 * few; scaled (y * scale + offset) if given. */
export function envelope(t, y, cols, scale = null, offset = null) {
  const n = y.length, m = t.length;
  const sc = (i) => (scale ? [scale[i], offset[i]] : [1, 0]);
  const newest = y.map((row, i) => { const [a, b] = sc(i); return m ? row[m - 1] * a + b : NaN; });
  if (m <= 2 * cols) {
    const ys = y.map((row, i) => {
      const [a, b] = sc(i), out = new Float32Array(m);
      for (let j = 0; j < m; j++) out[j] = row[j] * a + b;
      return out;
    });
    return { x: Float64Array.from(t), ys, newest };
  }
  const x = new Float64Array(2 * cols), half = Math.max(1, Math.floor(Math.floor(m / cols) / 2));
  const edges = new Int32Array(cols + 1);
  for (let c = 0; c < cols; c++) {
    edges[c] = Math.floor(c * m / cols);
    x[2 * c] = t[edges[c]];
    x[2 * c + 1] = t[Math.min(edges[c] + half, m - 1)];
  }
  edges[cols] = m;
  const ys = [];
  for (let i = 0; i < n; i++) {
    const row = y[i], [a, b] = sc(i), out = new Float32Array(2 * cols);
    for (let c = 0; c < cols; c++) {
      let lo = Infinity, hi = -Infinity;
      for (let j = edges[c]; j < edges[c + 1]; j++) { const v = row[j]; if (v < lo) lo = v; if (v > hi) hi = v; }
      if (lo > hi) lo = hi = NaN;                       // (all NaN: a calculation that can't be made)
      lo = lo * a + b; hi = hi * a + b;
      if (c % 2) { out[2 * c] = hi; out[2 * c + 1] = lo; }      // odd columns go max then min: one zigzag
      else { out[2 * c] = lo; out[2 * c + 1] = hi; }
    }
    ys.push(out);
  }
  return { x, ys, newest };
}

/** A frame as the page reads it (little-endian): f64 wall ms the newest chunk arrived, f64
 * time of the right edge (s), f32 window (s), f32 ms this took, u32 rows, u32 points m,
 * f64[m] times, f32[rows] newest values, f32[rows * m] values. */
export function pack(wall, t_end, window, build_ms, x, newest, ys) {
  const n = newest.length, m = x.length;
  const buf = new ArrayBuffer(32 + 8 * m + 4 * n + 4 * n * m), view = new DataView(buf);
  view.setFloat64(0, wall, true);
  view.setFloat64(8, t_end, true);
  view.setFloat32(16, window, true);
  view.setFloat32(20, build_ms, true);
  view.setUint32(24, n, true);
  view.setUint32(28, m, true);
  new Float64Array(buf, 32, m).set(x);
  const f = new Float32Array(buf, 32 + 8 * m, n + n * m);
  f.set(newest, 0);
  ys.forEach((row, i) => f.set(row, n + i * m));
  return buf;
}
