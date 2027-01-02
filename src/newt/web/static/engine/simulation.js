// What the simulated rig records (simulation.py): a small network of 1–10 leaky
// integrate-and-fire cells. Each cell's membrane potential relaxes toward rest + drive with
// noise; at threshold it fires and is held at reset for its refractory period; each spike
// adds adaptation and gives the other cells a PSP a synaptic delay later; the stimulus is
// injected as a current into the cells it drives. Each input records one cell,
// intracellularly (its membrane potential × gain) or extracellularly (its spikes).
import { ValueError, g, interp, zeros } from './num.js';

export const MAX_CELLS = 10;
export const SIM_DT = 1e-4;            // s: the network is computed every 0.1 ms
export const AP_PEAK_MV = 30.0;        // intracellular action potential peak
export const NO_CELL = -1;             // an input that records no cell: just its noise and sine

export function Cell(o = {}) {
  return {
    rest_mv: -70.0, threshold_mv: -50.0, reset_mv: -65.0,
    tau_ms: 10.0,                 // membrane time constant
    refractory_ms: 2.0,
    drive_mv: 8.0,                // steady depolarization: with noise, sets the firing at rest
    noise_mv: 4.0,                // membrane potential fluctuation (SD)
    adapt_mv: 0.0,                // spike-frequency adaptation each spike adds; 0 = none
    adapt_tau_ms: 100.0,
    stimulus: 0.0,                // depolarization (mV) from a 1 V, 1 ms stimulus pulse; 0 = not driven
    spike_depth_v: 0.9,           // extracellular recordings: spike trough on the trace
    spike_width_ms: 0.55,         // extracellular: trough to repolarization peak
    synapses: [],                 // PSP (mV) this cell gives cell 1, 2, ...
    ...o,
  };
}
export const CELL_FIELDS = Object.keys(Cell());

export function Recording(physical, o = {}) {
  return {
    physical,                     // "ai0"...
    cell: 0,                      // index into Network.cells
    kind: 'intracellular',        // or "extracellular"
    gain: 10.0,                   // intracellular: trace V per V of membrane potential
    noise_v: 0.005,               // recording noise on the trace (RMS)
    sine_v: 0.0,                  // e.g. mains hum; 0 = none
    sine_hz: 60.0,
    ...o,
  };
}

export function Network(cells = [], o = {}) {
  return { cells, synapse_delay_ms: 2.0, synapse_tau_ms: 2.0, recordings: [], ...o };
}

/** synapses as an n×n matrix [pre][post] in mV; missing entries are 0 and a cell has no
 * synapse onto itself. */
export function weights(net) {
  const n = net.cells.length;
  return net.cells.map((c, i) => Array.from({ length: n }, (_, j) => (i === j ? 0 : Number(c.synapses[j] ?? 0))));
}

export function set_weights(net, w) {
  net.cells.forEach((c, i) => { c.synapses = w[i].map(Number); });
}

/** A chain: the stimulus drives cell 1, 1 excites 2, 2 excites 3, and 3 inhibits 1. Cells
 * differ in extracellular spike size, so they can be told apart. */
export function default_network(n = 3) {
  const sizes = [[0.4, 0.3], [0.9, 0.55], [1.6, 0.75]];
  const cells = Array.from({ length: n }, (_, i) => Cell({ spike_depth_v: sizes[i % 3][0], spike_width_ms: sizes[i % 3][1] }));
  const net = Network(cells);
  if (n) cells[0].stimulus = 25.0;
  const w = Array.from({ length: n }, () => new Array(n).fill(0));
  for (let i = 0; i < n - 1; i++) w[i][i + 1] = 15.0;
  if (n >= 3) w[n - 1][0] = -10.0;
  set_weights(net, w);
  return net;
}

/** Change the number of cells, keeping the settings of those that stay. */
export function resize(net, n) {
  n = Math.max(1, Math.min(MAX_CELLS, Math.trunc(n)));
  const w = weights(net);
  while (net.cells.length < n) {
    const k = net.cells.length;
    net.cells.push(default_network(k + 1).cells[k]);
  }
  net.cells.length = n;
  const fresh = Array.from({ length: n }, (_, i) => Array.from({ length: n }, (_, j) => (w[i]?.[j] ?? 0)));
  set_weights(net, fresh);
  for (const r of net.recordings) r.cell = Math.min(r.cell, n - 1);
}

/** An input records no cell until one is assigned (intracellular once it is). */
export const default_recording = (physical) => Recording(physical, { cell: NO_CELL });

export function recording_for(net, physical) {
  return net.recordings.find((r) => r.physical === physical) || default_recording(physical);
}

// ---------------------------------------------------------------- the network
/** Peak membrane PSP (mV) from a synaptic kick of 1, so a synapse of w mV kicks w / this. */
export function psp_scale(tau_ms, syn_tau_ms) {
  const a = Math.exp(-SIM_DT / (tau_ms / 1e3)), s = Math.exp(-SIM_DT / (syn_tau_ms / 1e3));
  const b = SIM_DT / (tau_ms / 1e3);
  const n = Math.trunc(20 * Math.max(tau_ms, syn_tau_ms) / 1e3 / SIM_DT) + 1;
  let v = 0, syn = 1, peak = 0;
  for (let i = 1; i < n; i++) {                   // short, and only when settings change
    v = a * v + b * syn;
    syn *= s;
    if (v > peak) peak = v;
  }
  return peak || 1.0;
}

/** The network running in time, SIM_DT per step. Used by the simulated backend. */
export class NetworkState {
  constructor(net, rng) {
    this.rng = rng;
    const n = net.cells.length;
    this.v = Float64Array.from(net.cells, (c) => c.rest_mv + c.drive_mv);
    this.syn = zeros(n);
    this.refr = zeros(n);
    this.adapt = zeros(n);              // mV of adaptation pull, per cell
    this.pending = new Map();           // step -> kicks arriving then
    this.stim = [];                     // [first step, volts per step] being injected
    this.step = 0;
    this.configure(net);
  }

  /** Take new settings (the same cells keep their potentials). */
  configure(net) {
    const c = net.cells, n = c.length;
    if (n !== this.v.length) {
      this.v = Float64Array.from(c, (x) => x.rest_mv + x.drive_mv);
      this.syn = zeros(n); this.refr = zeros(n); this.adapt = zeros(n);
      this.pending = new Map();
    }
    const arr = (f) => Float64Array.from(c, f);
    this.a = arr((x) => Math.exp(-SIM_DT / (x.tau_ms / 1e3)));
    this.b = arr((x) => SIM_DT / (x.tau_ms / 1e3));
    this.vinf = arr((x) => x.rest_mv + x.drive_mv);
    this.sigma = arr((x, i) => x.noise_mv * Math.sqrt(1 - this.a[i] ** 2));     // OU noise with stationary SD noise_mv
    this.thr = arr((x) => x.threshold_mv);
    this.reset = arr((x) => x.reset_mv);
    this.adapt_step = arr((x) => x.adapt_mv);
    this.adecay = arr((x) => Math.exp(-SIM_DT / (x.adapt_tau_ms / 1e3)));
    this.nrefr = arr((x) => Math.max(1, Math.round(x.refractory_ms / 1e3 / SIM_DT)));
    this.sdecay = Math.exp(-SIM_DT / (net.synapse_tau_ms / 1e3));
    const scale = c.map((x) => psp_scale(x.tau_ms, net.synapse_tau_ms));
    this.kick = weights(net).map((row) => Float64Array.from(row, (w, post) => w / scale[post]));   // [pre][post]
    // injected current: 1 V held gives stim_gain mV at steady state; 1 V for 1 ms gives `stimulus`
    this.inject = arr((x, i) => (1 - this.a[i]) * x.stimulus / (1 - Math.exp(-1e-3 / (x.tau_ms / 1e3))));
    this.delay = Math.max(1, Math.round(net.synapse_delay_ms / 1e3 / SIM_DT));
  }

  /** Inject a stimulus waveform (volts sampled at fs) starting start_s from now. */
  stimulate(wave, fs, start_s = 0.0) {
    if (!wave.length) return;
    const n = Math.ceil(wave.length / fs / SIM_DT);
    const t = new Float64Array(n), tw = new Float64Array(wave.length);
    for (let i = 0; i < n; i++) t[i] = i * SIM_DT;
    for (let i = 0; i < wave.length; i++) tw[i] = i / fs;
    this.stim.push([this.step + Math.round(start_s / SIM_DT), interp(t, tw, wave, 0.0)]);
  }

  /** The stimulus (V) at each of the next `steps` steps; forgets finished ones. */
  _drive(steps) {
    const out = zeros(steps), keep = [];
    for (const [first, w] of this.stim) {
      const a = Math.max(first, this.step), b = Math.min(first + w.length, this.step + steps);
      for (let i = a; i < b; i++) out[i - this.step] += w[i - first];
      if (first + w.length > this.step + steps) keep.push([first, w]);
    }
    this.stim = keep;
    return out;
  }

  /** Advance `steps`. Returns the membrane potential (row k is step k: out[k * n + cell], mV,
   * held at reset while refractory) and the spikes as [step within this run, cell]. */
  run(steps) {
    const n = this.v.length, out = new Float64Array(steps * n), spikes = [];
    const drive = this._drive(steps);
    const { v, syn, refr, adapt, a, b, vinf, sigma, thr, reset, nrefr, adapt_step, adecay, inject, rng } = this;
    const adapting = adapt_step.some((x) => x !== 0);
    for (let k = 0; k < steps; k++) {
      const arriving = this.pending.get(this.step);
      if (arriving) this.pending.delete(this.step);
      const d = drive[k];
      for (let i = 0; i < n; i++) {
        let s = syn[i] * this.sdecay;
        if (arriving) s += arriving[i];
        syn[i] = s;
        let target = vinf[i];
        if (adapting) { target -= adapt[i]; adapt[i] *= adecay[i]; }
        let x = target + (v[i] - target) * a[i] + b[i] * s + rng.normal() * sigma[i];
        if (d) x += inject[i] * d;
        refr[i] -= 1;
        if (refr[i] > 0) {
          x = reset[i];
        } else if (x >= thr[i]) {
          spikes.push([k, i]);
          const at = this.step + this.delay;
          let kicks = this.pending.get(at);
          if (!kicks) { kicks = zeros(n); this.pending.set(at, kicks); }
          const row = this.kick[i];
          for (let j = 0; j < n; j++) kicks[j] += row[j];
          x = reset[i];
          refr[i] = nrefr[i];
          if (adapting) adapt[i] += adapt_step[i];
        }
        v[i] = x;
        out[k * n + i] = x;
      }
      this.step += 1;
    }
    return { v: out, spikes };
  }
}

// ---------------------------------------------------------------- what an input sees
/** mV from the spike on: threshold up to AP_PEAK_MV in 0.25 ms, down to 5 mV below reset by
 * 1 ms (the afterhyperpolarization), then back to reset by 1.4 ms. */
export function intracellular_ap(cell, fs) {
  const n = Math.round(1.4e-3 * fs) + 1, out = new Float64Array(n);
  const clip = (x) => Math.min(1, Math.max(0, x));
  const ahp = cell.reset_mv - 5.0;
  for (let i = 0; i < n; i++) {
    const t = i / fs * 1e3;
    if (t < 0.25) out[i] = cell.threshold_mv + (AP_PEAK_MV - cell.threshold_mv) * Math.sin(Math.PI / 2 * clip(t / 0.25)) ** 2;
    else if (t < 1.0) out[i] = AP_PEAK_MV + (ahp - AP_PEAK_MV) * Math.sin(Math.PI / 2 * clip((t - 0.25) / 0.75)) ** 2;
    else out[i] = ahp + (cell.reset_mv - ahp) * clip((t - 1.0) / 0.4);
  }
  return out;
}

/** One extracellular action potential sampled at `fs`, as recorded near a cell body: a small
 * positive bump, a sharp negative trough (`spike_depth_v`) that falls faster than it
 * recovers, then a slower positive repolarization peak `spike_width_ms` later. Returns
 * [the samples, the index of the trough]. */
export function spike_shape(cell, fs) {
  const k0 = -Math.ceil(1.0e-3 * fs), k1 = Math.ceil(3.0e-3 * fs);
  const w = new Float64Array(k1 - k0 + 1);
  const b = Math.max(cell.spike_width_ms, 0.05) / 0.55;                  // 1 = a medium cell
  const bt = 0.6 + 0.4 * b;                 // trough width varies less than the peak's timing
  const ratio = 0.55 - 0.3 * Math.min(1.0, Math.max(0.0, (cell.spike_width_ms - 0.3) / 0.45));   // broad: smaller peak
  for (let i = 0; i < w.length; i++) {
    const t = (k0 + i) / fs * 1e3;                                        // ms from the trough
    const pre = 0.08 * Math.exp(-(((t + 0.3 * b) / (0.12 * b)) ** 2));
    const trough = -Math.exp(-((t / (t < 0 ? 0.11 * bt : 0.19 * bt)) ** 2));
    const tp = t - cell.spike_width_ms;
    const peak = ratio * Math.exp(-((tp / (tp < 0 ? 0.25 * b : 0.6 * b)) ** 2));
    w[i] = pre + trough + peak;
  }
  const i0 = -k0, k = cell.spike_depth_v / -w[i0];
  for (let i = 0; i < w.length; i++) w[i] *= k;
  return [w, i0];
}

// ---------------------------------------------------------------- config
const CELL_KEYS = { rest_mv: 'rest', threshold_mv: 'threshold', reset_mv: 'reset', tau_ms: 'tau_ms',
  refractory_ms: 'refractory_ms', adapt_mv: 'adaptation', adapt_tau_ms: 'adaptation_tau_ms',
  drive_mv: 'drive', noise_mv: 'noise', stimulus: 'stimulus', spike_depth_v: 'spike_depth',
  spike_width_ms: 'spike_width_ms' };
const REC_KEYS = { gain: 'gain', noise_v: 'noise', sine_v: 'sine_amplitude', sine_hz: 'sine_frequency' };

export function to_toml_lines(net) {
  const lines = [`synapse_delay_ms = ${g(net.synapse_delay_ms)}`, `synapse_tau_ms = ${g(net.synapse_tau_ms)}`];
  const w = weights(net);
  net.cells.forEach((c, i) => {
    lines.push('', '[[simulated.cells]]');
    for (const [attr, key] of Object.entries(CELL_KEYS)) lines.push(`${key} = ${g(c[attr])}`);
    lines.push('synapses = [' + w[i].map((v) => g(v)).join(', ') + ']   # mV onto cell 1, 2, ...');
  });
  for (const r of net.recordings) {
    lines.push('', '[[simulated.inputs]]', `physical = "${r.physical}"`, `cell = ${r.cell + 1}`, `recording = "${r.kind}"`);
    for (const [attr, key] of Object.entries(REC_KEYS)) lines.push(`${key} = ${g(r[attr])}`);
  }
  return lines;
}

export function validate(net) {
  if (!(net.cells.length >= 1 && net.cells.length <= MAX_CELLS)) {
    throw new ValueError(`[simulated] needs 1 to ${MAX_CELLS} cells.`);
  }
  if (net.synapse_delay_ms < 0 || net.synapse_tau_ms <= 0) {
    throw new ValueError("[simulated] synapse delay can't be negative and its time constant must be positive.");
  }
  net.cells.forEach((c, k) => {
    const n = k + 1;
    if (c.tau_ms <= 0 || c.refractory_ms < 0 || c.noise_mv < 0) {
      throw new ValueError(`[simulated] cell ${n}: time constant must be positive; refractory `
        + "period and noise can't be negative.");
    }
    if (c.adapt_mv < 0 || c.adapt_tau_ms <= 0) {
      throw new ValueError(`[simulated] cell ${n}: adaptation can't be negative and its time `
        + 'constant must be positive.');
    }
    if (c.reset_mv >= c.threshold_mv) throw new ValueError(`[simulated] cell ${n}: reset must be below threshold.`);
    if (c.spike_depth_v < 0 || c.spike_width_ms <= 0) {
      throw new ValueError(`[simulated] cell ${n}: spike size can't be negative and width must be positive.`);
    }
  });
  for (const r of net.recordings) {
    if (!(r.cell >= NO_CELL && r.cell < net.cells.length)) {
      throw new ValueError(`[simulated] ${r.physical}: there is no cell ${r.cell + 1}.`);
    }
    if (!['intracellular', 'extracellular'].includes(r.kind)) {
      throw new ValueError(`[simulated] ${r.physical}: recording must be intracellular or extracellular.`);
    }
    if (r.noise_v < 0 || r.sine_v < 0 || r.sine_hz < 0) {
      throw new ValueError(`[simulated] ${r.physical}: noise and sine can't be negative.`);
    }
  }
}

export const copy_network = (net) => JSON.parse(JSON.stringify(net));
export const network_from_dict = (d) => Network(d.cells.map((c) => Cell(c)),
  { synapse_delay_ms: d.synapse_delay_ms, synapse_tau_ms: d.synapse_tau_ms,
    recordings: d.recordings.map((r) => Recording(r.physical, r)) });

// ---------------------------------------------------------------- what the Neural network simulator page shows
// Cells table: [heading, Cell field, unit, tooltip]
export const CELL_COLUMNS = [
  ['Rest', 'rest_mv', 'mV', 'Resting membrane potential'],
  ['Threshold', 'threshold_mv', 'mV', 'The cell fires when its membrane potential reaches this'],
  ['Reset', 'reset_mv', 'mV', 'Where the membrane potential goes after a spike (below threshold)'],
  ['Time const.', 'tau_ms', 'ms', 'Membrane time constant: how quickly PSPs fade'],
  ['Refractory', 'refractory_ms', 'ms', 'No spikes for this long after one'],
  ['Adaptation', 'adapt_mv', 'mV', 'Spike-frequency adaptation: each spike pulls the cell this much further '
    + 'from threshold, so a steady drive makes it fire fast at first, then slow down; 0 = none'],
  ['Adapt. time', 'adapt_tau_ms', 'ms', 'How long the adaptation from a spike takes to wear off'],
  ['Drive', 'drive_mv', 'mV', 'Steady depolarization above rest; with noise, sets how often it fires on its own'],
  ['Noise', 'noise_mv', 'mV', 'Membrane potential fluctuation (SD)'],
  ['Stimulus', 'stimulus', 'mV', 'How strongly the stimulus drives this cell: the depolarization from a 1 V, '
    + '1 ms pulse. The stimulus is injected as a current, so longer or stronger pulses depolarize more; 0 = not driven'],
  ['Spike size', 'spike_depth_v', 'V', "Extracellular recordings: depth of this cell's spike trough"],
  ['Spike width', 'spike_width_ms', 'ms', 'Extracellular recordings: spike trough to repolarization peak'],
];
// Recordings table: [heading, Recording field, unit, tooltip]
export const REC_COLUMNS = [
  ['Cell', 'cell', '', 'Which cell this input records'],
  ['Recording', 'kind', '', 'Intracellular: membrane potential with PSPs and action potentials. '
    + 'Extracellular: just the spikes'],
  ['Gain', 'gain', '', 'Intracellular: trace V per V of membrane potential (10 shows -70 mV as -0.7 V)'],
  ['Noise', 'noise_v', 'V', 'Recording noise on the trace (RMS)'],
  ['Sine', 'sine_v', 'V', 'Amplitude of a sine added to the trace, e.g. mains hum; 0 = none'],
  ['Sine freq.', 'sine_hz', 'Hz', 'Frequency of that sine'],
];
export const KINDS = [['Intracellular', 'intracellular'], ['Extracellular', 'extracellular']];
