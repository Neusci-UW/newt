// Acquisition backends (backends.py) and the stimulus output (stimout.py). A backend makes
// Chunks and hands each to its subscribers; data is always raw volts, and per-channel scaling
// happens at display and export time, so a recorded trial keeps what was measured.
//
// The Python runs each backend on a thread of its own; here the engine is one Web Worker,
// so a backend makes its chunks on a timer, paced to real time, and a subscriber is a
// function called with each chunk as it's made.
//
// In the JavaScript engine so far: the simulated rig (a network of cells), and the NI DAQ
// over its bridge (a browser can't load NI's driver: `python -m newt.web.js --daq` runs the
// Python's NidaqmxBackend and NidaqmxOutput and serves them here, web/daqbridge.py). The
// breadboard and the bristle aren't simulated here yet.
import { Rng, interp, now } from './num.js';
import * as sim from './simulation.js';

export class Backend {
  constructor(cfg) {
    this.cfg = cfg;
    this.hardware_timed = true;
    this.actual_rate = cfg.sample_rate;
    this.error = null;
    this.running = false;
    this._subs = [];
  }

  /** `fn(chunk)` is called with every chunk from now on. Returns fn, to unsubscribe with. */
  subscribe(fn) {
    this._subs = [...this._subs, fn];          // replaced, not changed: _publish never sees it mid-change
    return fn;
  }

  unsubscribe(fn) { this._subs = this._subs.filter((s) => s !== fn); }

  start() {
    this.error = null;
    this.actual_rate = this.cfg.sample_rate;
    this._setup();
    this.running = true;
    this._begin();
  }

  stop() {
    this.running = false;
    this._end();
  }

  /** Each channel's input range, [lowest, highest] V; null for a device with no such limit. */
  limits() { return this.cfg.channels.map((c) => [...c.range]); }

  at_limit() { return []; }

  _publish(chunk) { for (const fn of this._subs) fn(chunk); }

  _setup() {}
  _begin() {}
  _end() {}
}

/** Fake recordings for developing and teaching without hardware: a small network of
 * integrate-and-fire cells, each input recording one of them (simulation.js). Settings
 * changed while running apply from the next chunk. */
export class SimulatedBackend extends Backend {
  constructor(cfg) {
    super(cfg);
    // Kept from run to run (Stop then Start), so the cells carry on where they were instead
    // of settling from rest again.
    this._rng = null;
    this._net = null;        // NetworkState, made on the first chunk
    this._net_cfg = null;    // the settings it was made from
    this._pending = null;    // [monitor input, waveform at the input rate, sample fired at, offset_s]
    this.stim_starts = [];   // where each waveform sent began in the stream (s): exact
    this._timer = null;
  }

  limits() { return null; }          // nothing here clips: a simulated trace goes as far as it goes

  _setup() {
    if (this._rng === null) this._rng = new Rng(0);
    if (this._net !== null) this._net.stim = [];       // a stimulus from the last run doesn't carry on
    this._pending = null;
    this._stim = null;             // [monitor input, waveform, position] being played
    this.stim_starts = [];
    this._tail = new Map();        // per input: spike samples past the last chunk
    this._spike_log = [];          // [time s, cell] of recent spikes
    this._time = 0.0;
    this._fs = this.cfg.sample_rate;
    this._cs = this.cfg.chunk_size;
    this._idx = 0;
    this._steps_done = 0;
    this._t0 = now();
  }

  /** Play a stimulus: `wave` appears on the `monitor` input, and is injected as a current
   * into the cells that the stimulus drives. `offset_s`: given for the first stretch played
   * of a waveform sent, how far into that waveform it starts (s): where the waveform began in
   * the stream is then kept in stim_starts. */
  inject(monitor, wave, rate, offset_s = null) {
    const fs = this.cfg.sample_rate;
    let w = Float64Array.from(wave);
    if (wave.length > 1) {
      const n = Math.ceil(wave.length / rate * fs - 1e-9);
      const t_ai = new Float64Array(n), t_in = new Float64Array(wave.length);
      for (let i = 0; i < n; i++) t_ai[i] = i / fs;
      for (let i = 0; i < wave.length; i++) t_in[i] = i / rate;
      w = interp(t_ai, t_in, wave);
    }
    // the sample this call lands on, not the next chunk's start
    const at = this.running ? Math.round((now() - this._t0) * fs) : null;
    this._pending = [monitor, w, at, offset_s];
  }

  /** Each cell's firing rate over the last `window_s` seconds (spikes/s). */
  rates(window_s = 10.0) {
    const n = this.cfg.sim_network.cells.length;
    const span = Math.min(window_s, Math.max(this._time, 1e-9));
    const counts = new Array(n).fill(0);
    for (const [t, c] of this._spike_log) if (t >= this._time - window_s && c < n) counts[c] += 1;
    return counts.map((k) => k / span);
  }

  _network() {
    const net = this.cfg.sim_network;                 // may be replaced while running
    if (this._net === null) this._net = new sim.NetworkState(net, this._rng);
    else if (net !== this._net_cfg) this._net.configure(net);
    this._net_cfg = net;
    return this._net;
  }

  /** One input's trace for this chunk, from its cell's membrane potential (mV at the chunk's
   * samples) and spike times (s from the chunk's start). */
  _record(rec, cell, v_mv, spikes_s, t, fs) {
    const cs = t.length, y = new Float64Array(cs), rng = this._rng;
    if (rec.kind === 'intracellular') {
      const shape = sim.intracellular_ap(cell, fs);
      const trace = v_mv;
      const tail = this._tail.get(rec.physical);
      if (tail) trace.set(tail.subarray(0, Math.min(cs, tail.length)), 0);      // an action potential from the last chunk
      let nxt = null;
      for (const ts of spikes_s) {
        const i = Math.round(ts * fs), end = i + shape.length;
        if (end > cs) nxt = i < cs ? shape.subarray(cs - i) : shape;
        if (i < cs) trace.set(shape.subarray(0, Math.min(end, cs) - i), i);
      }
      this._tail.set(rec.physical, nxt);
      for (let i = 0; i < cs; i++) y[i] = rec.gain * trace[i] / 1000.0;
    } else {
      const [w, trough] = sim.spike_shape(cell, fs);
      const out = new Float64Array(cs + w.length);
      const tail = this._tail.get(rec.physical);
      if (tail) for (let i = 0; i < tail.length; i++) out[i] += tail[i];
      for (const ts of spikes_s) {
        const a = Math.round(ts * fs) - trough;
        for (let i = Math.max(-a, 0); i < w.length; i++) out[a + i] += w[i];
      }
      this._tail.set(rec.physical, out.slice(cs));
      y.set(out.subarray(0, cs));
    }
    const two_pi_f = 2 * Math.PI * rec.sine_hz;
    for (let i = 0; i < cs; i++) {
      y[i] += rec.noise_v * rng.normal();
      if (rec.sine_v) y[i] += rec.sine_v * Math.sin(two_pi_f * t[i]);
    }
    return y;
  }

  _begin() { this._tick(); }

  _end() {
    clearTimeout(this._timer);
    this._timer = null;
  }

  /** Make the chunks that are due (one, unless the timer came late), then wait for the next. */
  _tick() {
    if (!this.running) return;
    const fs = this._fs;
    try {
      let made = 0;
      while (this.running && now() >= this._t0 + this._idx / fs && made < 20) {
        this._chunk();
        made += 1;
      }
      const behind = now() - (this._t0 + this._idx / fs);
      if (behind > 1.0) this._t0 += behind;            // the computer stalled: carry on from now
    } catch (e) {                                       // surfaced to the page via .error
      this.error = e;
      this.running = false;
      return;
    }
    this._timer = setTimeout(() => this._tick(), Math.max(0, (this._t0 + this._idx / fs - now()) * 1000));
  }

  _chunk() {
    const cfg = this.cfg, fs = this._fs, cs = this._cs, rng = this._rng, idx = this._idx;
    const net_cfg = cfg.sim_network;
    const state = this._network();
    const t = new Float64Array(cs);
    for (let i = 0; i < cs; i++) t[i] = (idx + i) / fs;
    if (this._pending !== null) {
      const [monitor, w0, at, offset] = this._pending;
      this._pending = null;
      // chunks are made one chunk ahead of real time: a fixed one-chunk delay puts the
      // stimulus mid-chunk, at the sample it was fired, instead of snapping to a chunk
      const lead = at !== null && at + cs > idx ? Math.min(at + cs - idx, cs) : 0;
      if (offset !== null) {
        this.stim_starts.push((idx + lead) / fs - offset);
        if (this.stim_starts.length > 64) this.stim_starts.splice(0, this.stim_starts.length - 64);
      }
      let w = w0;
      if (lead) { w = new Float64Array(lead + w0.length); w.set(w0, lead); }
      this._stim = [monitor, w, 0];
      state.stim = [];                    // a new stimulus (or Stop) replaces the one playing
      state.stimulate(w, fs);
    }
    // run the network up to the end of this chunk
    const steps = Math.max(Math.round((idx + cs) / fs / sim.SIM_DT) - this._steps_done, 0);
    const { v, spikes } = state.run(steps);
    const n_cells = state.v.length, steps_done = this._steps_done;
    this._steps_done += steps;
    const chunk_start = idx / fs;
    const by_cell = new Map();
    for (const [k, c] of spikes) {
      const ts = (steps_done + k) * sim.SIM_DT;
      if (!by_cell.has(c)) by_cell.set(c, []);
      by_cell.get(c).push(ts - chunk_start);
      this._spike_log.push([ts, c]);
    }
    this._time = (idx + cs) / fs;
    while (this._spike_log.length && this._spike_log[0][0] < this._time - 30) this._spike_log.shift();
    const stim = new Float64Array(cs);
    if (this._stim !== null) {
      const [monitor, w, pos] = this._stim;
      stim.set(w.subarray(pos, pos + cs));
      this._stim = pos + cs >= w.length ? null : [monitor, w, pos + cs];
    }
    let t_net = null;
    const data = cfg.channels.map((ch) => {
      const row = new Float32Array(cs);
      if (ch.physical === cfg.stim_monitor) {                 // a clean wire
        for (let i = 0; i < cs; i++) row[i] = 0.002 * rng.normal() + stim[i];
        return row;
      }
      const rec = sim.recording_for(net_cfg, ch.physical);
      if (rec.cell < 0) {                                     // no cell assigned
        for (let i = 0; i < cs; i++) {
          row[i] = rec.noise_v * rng.normal() + (rec.sine_v ? rec.sine_v * Math.sin(2 * Math.PI * rec.sine_hz * t[i]) : 0);
        }
        return row;
      }
      const c = Math.min(rec.cell, net_cfg.cells.length - 1);
      let v_mv;
      if (steps) {
        if (t_net === null) {
          t_net = new Float64Array(steps);
          for (let k = 0; k < steps; k++) t_net[k] = (steps_done + k) * sim.SIM_DT;
        }
        const col = new Float64Array(steps);
        for (let k = 0; k < steps; k++) col[k] = v[k * n_cells + c];
        v_mv = interp(t, t_net, col);
      } else {
        v_mv = new Float64Array(cs).fill(state.v[c]);
      }
      row.set(this._record(rec, net_cfg.cells[c], v_mv, by_cell.get(c) || [], t, fs));
      return row;
    });
    this._idx = idx + cs;
    this._publish({ data, t, start_index: idx });
  }
}

// ---------------------------------------------------------------- the NI DAQ, over its bridge
const NO_BRIDGE = "Newt was started without its NI DAQ bridge. To use the DAQ, start Newt with --daq on the computer it's "
  + 'plugged into (python -m newt.web.js --daq).';
const LOST_BRIDGE = 'Lost the NI DAQ: is python -m newt.web.js --daq still running?';
const READ_HEAD = 20;            // a read's u32 run, u32 channels, u32 samples per channel, f64 first index

/** The engine's end of the DAQ bridge (web/daqbridge.py says what goes over it): a WebSocket
 * to the server the pages came from. Questions are answered in the order asked, so a stop
 * sent before a start is done before it. */
class Bridge {
  constructor() {
    this.ws = null;
    this.why = NO_BRIDGE;        // why there's no bridge, in plain words
    this.found = null;           // the NI DAQs plugged in (names); null while NI's driver loads
    this.use = 'Dev1';           // the one the bridge uses
    this.driver = '';            // why NI's driver didn't load, if it didn't
    this.on_read = null;         // fn(ArrayBuffer): a read of the inputs
    this.on_stim = null;         // fn(event): about the stimulus going out
    this.on_ai = null;           // fn(event): acquiring ended by itself
    this._calls = new Map();     // a question's id: [answered, failed]
    this._next = 1;
    this._opening = null;
    this._looking = null;
    this._looked = 0;
  }

  get open() { return this.ws !== null && this.ws.readyState === 1; }

  /** Reach the bridge, if it isn't reached: true if it's there. Never throws: `why` says why not. */
  connect() {
    if (this.open) return Promise.resolve(true);
    if (this._opening === null) this._opening = this._open().finally(() => { this._opening = null; });
    return this._opening;
  }

  async _open() {
    let there = false;               // asked first: a socket that can't open is an error in the console
    try {
      const r = await fetch(new URL('daq.json', import.meta.url), { cache: 'no-store' });
      there = r.ok && Boolean((await r.json()).bridge);
    } catch (e) {                    // (Newt's server has stopped; or it isn't Newt's, and says something else)
      this.why = e instanceof TypeError ? LOST_BRIDGE : NO_BRIDGE;
      return false;
    }
    if (!there) { this.why = NO_BRIDGE; return false; }
    const ws = new WebSocket(`${self.location.protocol === 'https:' ? 'wss' : 'ws'}://${self.location.host}/daq`);
    ws.binaryType = 'arraybuffer';
    const ok = await new Promise((done) => {
      ws.onopen = () => done(true);
      ws.onerror = ws.onclose = () => done(false);
    });
    if (!ok) { this.why = LOST_BRIDGE; return false; }
    ws.onerror = null;
    ws.onmessage = (e) => this._message(e.data);
    ws.onclose = () => { if (this.ws === ws) this._lost(); };
    this.ws = ws;
    this.why = '';
    await this.look().catch(() => {});
    return true;
  }

  /** Ask a question; its answer, or an Error saying what the bridge said was wrong. `bytes`
   * (an ArrayBuffer) goes with it, as the message after. */
  call(cmd, more = {}, bytes = null) {
    if (!this.open) return Promise.reject(new Error(this.why || LOST_BRIDGE));
    const id = this._next++;
    return new Promise((done, fail) => {
      this._calls.set(id, [done, fail]);
      this.ws.send(JSON.stringify({ id, cmd, ...more }));
      if (bytes !== null) this.ws.send(bytes);
    });
  }

  /** Which NI DAQs are plugged in, asked again. */
  look() {
    if (this._looking === null) {
      this._looked = now();
      this._looking = this.call('devices').then((d) => {
        this.found = d.devices ?? null;
        this.use = d.use || 'Dev1';
        this.driver = d.error || '';
      }).finally(() => { this._looking = null; });
    }
    return this._looking;
  }

  /** The same, while NI's driver is still loading (it takes a few seconds): now and then. */
  look_soon() {
    if (this.open && this.found === null && now() - this._looked > 0.5) this.look().catch(() => {});
  }

  _message(data) {
    if (typeof data !== 'string') {
      if (this.on_read !== null) this.on_read(data);
      return;
    }
    const m = JSON.parse(data);
    if (m.event) {
      const fn = m.event === 'ai_error' ? this.on_ai : this.on_stim;
      if (fn !== null) fn(m);
      return;
    }
    const c = this._calls.get(m.id);
    if (!c) return;
    this._calls.delete(m.id);
    if (m.problem) c[1](new Error(m.problem)); else c[0](m);
  }

  _lost() {
    this.ws = null;
    this.why = LOST_BRIDGE;
    const calls = [...this._calls.values()];
    this._calls.clear();
    for (const [, fail] of calls) fail(new Error(LOST_BRIDGE));
    const m = { event: 'lost', error: LOST_BRIDGE };
    if (this.on_ai !== null) this.on_ai(m);
    if (this.on_stim !== null) this.on_stim(m);
  }
}

export const bridge = new Bridge();

/** The NI DAQ (the Python's NidaqmxBackend, which is what runs, in the bridge): every input
 * in one task on the device's clock, each read passed on as it's made. Starting asks the
 * device, so start() is a promise here: a setup the device refuses is thrown from it. */
export class BridgeBackend extends Backend {
  constructor(cfg) {
    super(cfg);
    this.on_fail = null;         // fn(): acquiring ended by itself (.error says why)
    this._run = 0;               // the bridge's number for this run: a read says which it's from
    this._gen = 0;               // counts start() and stop(), so a start stopped before it's answered stays stopped
    this._starting = null;
  }

  start() {
    if (this._starting === null) this._starting = this._start().finally(() => { this._starting = null; });
    return this._starting;
  }

  async _start() {
    const cfg = this.cfg, gen = ++this._gen;
    this.error = null;
    this.actual_rate = cfg.sample_rate;
    if (!(await bridge.connect())) throw new Error(bridge.why);
    const got = await bridge.call('start', { cfg: {
      sample_rate: cfg.sample_rate, chunk_size: cfg.chunk_size, terminal_config: cfg.terminal_config,
      channels: cfg.channels.map((c) => ({ physical: c.physical, name: c.name, range: [...c.range] })) } });
    if (gen !== this._gen) return;                 // (stopped meanwhile: its stop is on its way)
    cfg.device = got.device;                       // the one it's recording from, as the trials say
    this.actual_rate = got.actual_rate;            // the device may coerce it
    this._run = got.run;
    bridge.on_read = (buf) => this._read(buf);
    bridge.on_ai = (m) => this._ended(m);
    this.running = true;
  }

  stop() {
    this._gen += 1;
    this.running = false;
    this._run = 0;
    if (bridge.open) bridge.call('stop').catch(() => {});
  }

  /** A read from the bridge, as a chunk: its rows are views of the message, not copies. */
  _read(buf) {
    const head = new DataView(buf);
    if (!this.running || head.getUint32(0, true) !== this._run) return;       // (from a run that's over)
    const n_ch = head.getUint32(4, true), n = head.getUint32(8, true), idx = head.getFloat64(12, true);
    const data = Array.from({ length: n_ch }, (_, k) => new Float32Array(buf, READ_HEAD + 4 * k * n, n));
    const t = new Float64Array(n), fs = this.actual_rate;
    for (let i = 0; i < n; i++) t[i] = (idx + i) / fs;
    try {
      this._publish({ data, t, start_index: idx });
    } catch (e) {                                   // surfaced to the page via .error
      this._ended({ event: 'failed', error: String(e && e.message || e) });
      if (bridge.open) bridge.call('stop').catch(() => {});
    }
  }

  /** Acquiring ended by itself: the device said so, or the bridge went. */
  _ended(m) {
    if (!this.running || (m.event === 'ai_error' && m.run !== this._run)) return;
    this.error = new Error(m.error);
    this.running = false;
    this._run = 0;
    if (this.on_fail !== null) this.on_fail();
  }
}

export function make_backend(cfg) {
  if (cfg.backend === 'simulated') return new SimulatedBackend(cfg);
  if (cfg.backend === 'nidaqmx') return new BridgeBackend(cfg);
  throw new Error(`The ${cfg.backend} input isn't in the JavaScript version yet.`);
}

// ---------------------------------------------------------------- the stimulus output
/** For the simulated rig: the waveform appears on the monitor input of the recording, and is
 * injected into the cells the stimulus drives. Played against this output's own clock, as
 * hardware would: each stretch that isn't 0 V goes in when its time comes (a whole protocol
 * is mostly 0 V between stimuli, and acquiring may stop in between). */
export class SimulatedOutput {
  constructor(cfg, backend) {
    this.cfg = cfg;
    this.backend = backend;
    this.error = null;
    this.fired = 0;                 // stimuli started
    this.started_at = null;         // when the last one's output clock started (s, now())
    this.last_channels = [];        // the outputs the last stimulus went to
    this.busy = false;
    this._timers = [];
    this._rate = cfg.stim_rate;
  }

  /** Start sending `wave`: one array for one output, or a row per output in `channels`. */
  fire(wave, rate, channels = null) {
    if (this.busy) throw new Error('The previous stimulus is still running.');
    channels = [...(channels || [this.cfg.stim_output])];
    const rows = Array.isArray(wave);
    if (rows !== (channels.length > 1) || (rows && wave.length !== channels.length)) {
      throw new Error('One row of the waveform per output.');
    }
    if (rows) {                      // the network takes one stimulus: the configured output's
      const row = channels.indexOf(this.cfg.stim_output);
      wave = wave[row >= 0 ? row : 0];
    }
    this.error = null;
    this.fired += 1;
    this.last_channels = channels;
    this.busy = true;
    this._rate = rate;
    const start = this.started_at = now();
    const at = (s, fn) => this._timers.push(setTimeout(() => {
      try { fn(); } catch (e) { this.error = e; this._done(); }
    }, Math.max(0, (start + s - now()) * 1000)));
    // the stretches that aren't 0 V (gaps under 50 ms don't split one)
    const gap = Math.max(1, Math.trunc(0.05 * rate));
    const stretches = [];
    let first = -1, last = -1;
    for (let i = 0; i < wave.length; i++) {
      if (wave[i] === 0) continue;
      if (first < 0) first = i;
      else if (i - last > gap) { stretches.push([first, last + 1]); first = i; }
      last = i;
    }
    if (first >= 0) stretches.push([first, last + 1]);
    stretches.forEach(([a, b], k) => at(a / rate, () => {
      if (this.backend.running) {                // whole, as hardware plays it (a moment late at most)
        this.backend.inject(this.cfg.stim_monitor, wave.subarray(a, b), rate, k === 0 ? a / rate : null);
      }
    }));
    at(wave.length / rate, () => this._done());
  }

  _done() {
    for (const t of this._timers) clearTimeout(t);
    this._timers = [];
    this.busy = false;
  }

  /** Stop the current stimulus (if any) and set the output to 0 V. */
  stop() {
    if (this.busy) {
      this._done();
      this.backend.inject(this.cfg.stim_monitor, new Float64Array(1), this._rate);
    }
  }

  zero() {}
}

/** The NI DAQ's outputs (the Python's NidaqmxOutput, in the bridge): each stimulus is one
 * finite, hardware-timed task, and with two outputs both play from the one clock. The
 * waveform always ends at 0 V (stim.js), and Stop, an error and the page closing all leave
 * the outputs at 0 V. A whole protocol goes as one waveform the same way: started_at is when
 * its clock started (null while it's still being written to the device). */
export class BridgeOutput {
  constructor(cfg) {
    this.cfg = cfg;
    this.error = null;
    this.fired = 0;                 // stimuli started
    this.started_at = null;         // when the last one's output clock started (s, now())
    this.last_channels = [];        // the outputs the last stimulus went to
    this.busy = false;
    this._seq = 0;                  // which stimulus what the bridge says is about
    bridge.on_stim = (m) => this._event(m);
  }

  /** Start sending `wave`: one array for one output, or a row per output in `channels`. */
  fire(wave, rate, channels = null) {
    if (this.busy) throw new Error('The previous stimulus is still running.');
    channels = [...(channels || [this.cfg.stim_output])];
    const rows = Array.isArray(wave);
    if (rows !== (channels.length > 1) || (rows && wave.length !== channels.length)) {
      throw new Error('One row of the waveform per output.');
    }
    const n = rows ? wave[0].length : wave.length;
    const samples = new Float32Array(channels.length * n);
    (rows ? wave : [wave]).forEach((w, k) => samples.set(w, k * n));
    this.error = null;
    this.started_at = null;
    this.fired += 1;
    this.last_channels = channels;
    this.busy = true;
    const seq = ++this._seq;
    bridge.call('fire', { seq, rate, channels, n }, samples.buffer).catch((e) => {
      if (seq !== this._seq) return;
      this.error = e;
      this.busy = false;
    });
  }

  _event(m) {
    if (m.event === 'lost') {
      if (this.busy) { this.error = new Error(m.error); this.busy = false; }
    } else if (m.fire !== this._seq) {
      /* (about one that was stopped) */
    } else if (m.event === 'stim_started') {
      this.started_at = now() - m.ago;
    } else if (m.event === 'stim_done') {
      this.busy = false;
      if (m.error) this.error = new Error(m.error);
    }
  }

  /** Stop the current stimulus (if any) and set the outputs to 0 V. */
  stop() {
    this._seq += 1;
    this.busy = false;
    if (bridge.open) bridge.call('stim_stop').catch((e) => { this.error = e; });
  }

  zero() {
    if (bridge.open) bridge.call('zero').catch((e) => { this.error = e; });
  }
}

/** The output for this backend, or null if it can't send stimuli. */
export function make_output(cfg, backend) {
  if (cfg.backend === 'nidaqmx') return new BridgeOutput(cfg);
  return cfg.backend === 'simulated' ? new SimulatedOutput(cfg, backend) : null;
}
