// The acquisition setup (config.py): the channels, the rate, the stimulator's output. The
// same names as the Python, so a setup reads the same in both.
import { ValueError, commas, g, repr, whole } from './num.js';
import * as simulation from './simulation.js';

// USB-6003 limits (NI spec): one multiplexed ADC, 100 kS/s aggregate, 8 single-ended /
// 4 differential inputs, fixed ±10 V range.
export const USB6003_MAX_AGGREGATE_RATE = 100000;
export const USB6003_RANGE = [-10.0, 10.0];
export const RATE_PRESETS = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 25000, 50000, 100000];
export const READ_INTERVAL_S = 0.05;

/** Samples per channel per read for ~50 ms display latency at `rate`. */
export const auto_chunk_size = (rate) => Math.max(1, Math.round(rate * READ_INTERVAL_S));

/** Highest per-channel rate the USB-6003 allows with this many channels on. */
export const max_rate = (n_channels) => Math.floor(USB6003_MAX_AGGREGATE_RATE / Math.max(1, n_channels));

export class Channel {
  constructor(physical, name = '', o = {}) {
    this.physical = physical;             // e.g. "ai0"
    this.name = name;
    this.units = o.units ?? 'V';
    this.scale = o.scale ?? 1.0;          // displayed = volts * scale + offset
    this.offset = o.offset ?? 0.0;
    this.range = o.range ? [...o.range] : [...USB6003_RANGE];
    this.enabled = o.enabled ?? true;
    this.color = o.color ?? '';           // "#rrggbb"; empty = next palette color
    this.width = o.width ?? 5.0;          // trace thickness in px (display only)
  }

  copy() { return new Channel(this.physical, this.name, this); }

  static from(d) { return new Channel(d.physical, d.name ?? '', d); }
}

/** A calculated channel: its name, formula, unit, line thickness and color (dsp.Calculation). */
export class Calculation {
  constructor(name, formula, unit = '', width = 1.0, color = '') {
    Object.assign(this, { name, formula, unit, width, color });
  }
}

export class Config {
  constructor(o = {}) {
    Object.assign(this, {
      backend: 'simulated',          // "nidaqmx" | "multichannelio" | "simulated" | "audio"
      audio_device: '',
      device: 'Dev1',
      sample_rate: 20000.0,          // per channel
      chunk_size: 1000,              // samples per channel per read (50 ms at 20 kHz)
      terminal_config: 'RSE',        // "RSE" | "DIFF"
      channels: [],                  // switched on: acquired and shown
      spare_channels: [],            // switched off: kept so they can be switched back on
      window_s: 10.0,
      data_dir: 'data',
      stim_output: 'ao0',
      stim_rate: 5000.0,             // output samples per second (USB-6003 max 5,000)
      stim_max_v: 10.0,              // safety limit: stimuli above this are refused
      stim_monitor: '',              // input that records the stimulus, or ""
      stim_units: 'V',
      stim_scale: 1.0,
      stim_convert: false,
      stim_formula: '',
      stim_vars: [],
      stim_formula_unit: '',
      sim_network: null,
      calculations: [],
    }, o);
    if (this.sim_network === null) this.sim_network = simulation.default_network();
  }

  get aggregate_rate() { return this.sample_rate * this.channels.length; }

  /** A copy with a new channel list (on and off), plus any other field changes. */
  with_channels(all_channels, changes = {}) {
    const c = new Config({ ...this });
    Object.assign(c, changes, {
      channels: all_channels.filter((ch) => ch.enabled),
      spare_channels: all_channels.filter((ch) => !ch.enabled),
    });
    return c;
  }
}

/** Inputs available in the current wiring mode: in DIFF, ai4–ai7 are the minus inputs of ai0–ai3. */
export function valid_inputs(cfg) {
  return Array.from({ length: cfg.terminal_config === 'DIFF' ? 4 : 8 }, (_, i) => `ai${i}`);
}

export function validate(cfg) {
  if (!cfg.channels.length) {
    throw new ValueError(cfg.spare_channels.length ? 'At least one channel must be on.' : 'Config has no [[channels]].');
  }
  if (!['nidaqmx', 'multichannelio', 'simulated', 'audio'].includes(cfg.backend)) {
    throw new ValueError(`Unknown backend ${repr(cfg.backend)}`);
  }
  if (!['RSE', 'DIFF'].includes(cfg.terminal_config)) {
    throw new ValueError('terminal_config must be RSE or DIFF (USB-600x has no NRSE).');
  }
  if (!['ao0', 'ao1'].includes(cfg.stim_output)) throw new ValueError('[stimulator] output must be ao0 or ao1.');
  if (!(cfg.stim_rate > 0 && cfg.stim_rate <= 5000)) {
    throw new ValueError('[stimulator] rate must be between 0 and 5,000 S/s (USB-6003 limit).');
  }
  if (!(cfg.stim_max_v > 0 && cfg.stim_max_v <= 10)) {
    throw new ValueError('[stimulator] max_voltage must be between 0 and 10 V.');
  }
  if (!(cfg.stim_scale > 0)) throw new ValueError('[stimulator] scale must be positive (units per volt).');
  if (cfg.sample_rate <= 0) throw new ValueError('Sample rate must be positive.');
  if (cfg.backend !== 'audio' && cfg.aggregate_rate > USB6003_MAX_AGGREGATE_RATE) {
    const n = cfg.channels.length;
    throw new ValueError(
      `${n} ch × ${whole(cfg.sample_rate)} = ${commas(cfg.aggregate_rate)} S/s, over the USB-6003's `
      + `${commas(USB6003_MAX_AGGREGATE_RATE)} S/s limit. With ${n} channel(s), use at most `
      + `${whole(max_rate(n))} per channel.`);
  }
  const allowed = valid_inputs(cfg);
  const seen = new Map(), names = new Set();
  for (const ch of cfg.channels) {
    if (!allowed.includes(ch.physical)) {
      throw new ValueError(`${ch.name}: ${ch.physical} isn't available; use ${allowed[0]}–${allowed[allowed.length - 1]}`
        + (cfg.backend === 'audio' ? '.' : ` in ${cfg.terminal_config} mode.`));
    }
    if (seen.has(ch.physical)) {
      throw new ValueError(`${seen.get(ch.physical)} and ${ch.name} both use ${ch.physical}. `
        + 'Each input can only be one channel.');
    }
    if (!(Number(ch.width) >= 0.5 && Number(ch.width) <= 20)) {
      throw new ValueError(`${ch.name}: line width must be between 0.5 and 20 px.`);
    }
    if (!ch.name.trim()) throw new ValueError('Every channel needs a name.');
    if (names.has(ch.name)) throw new ValueError(`Two channels are named ${repr(ch.name)}; give each its own name.`);
    seen.set(ch.physical, ch.name);
    names.add(ch.name);
  }
  simulation.validate(cfg.sim_network);
  const seen_calc = new Set();
  for (const c of cfg.calculations) {
    if (!c.name || !c.formula) throw new ValueError('Every calculated channel needs a name and a formula.');
    if (names.has(c.name) || seen_calc.has(c.name)) {
      throw new ValueError(`${repr(c.name)} is already a channel's name: give the calculation another.`);
    }
    seen_calc.add(c.name);
  }
}

const q = (x) => JSON.stringify(String(x));       // JSON strings are valid TOML basic strings

/** The config as TOML that the Python's config.load reads back, switched-off channels included. */
export function dumps(cfg) {
  const lines = [
    '[device]',
    `backend = ${q(cfg.backend)}`,
    ...(cfg.audio_device ? [`audio_device = ${q(cfg.audio_device)}`] : []),
    `device = ${q(cfg.device)}`,
    `sample_rate = ${g(cfg.sample_rate)}`,
    `chunk_size = ${cfg.chunk_size}`,
    `terminal_config = ${q(cfg.terminal_config)}`,
    '',
    '[display]',
    `window_s = ${g(cfg.window_s)}`,
    '',
    '[recording]',
    `directory = ${q(cfg.data_dir)}`,
    '',
    '[stimulator]',
    `output = ${q(cfg.stim_output)}`,
    `rate = ${g(cfg.stim_rate)}`,
    `max_voltage = ${g(cfg.stim_max_v)}`,
    `monitor = ${q(cfg.stim_monitor)}`,
  ];
  if (cfg.stim_units !== 'V' || cfg.stim_scale !== 1.0) {
    lines.push(`units = ${q(cfg.stim_units)}`, `scale = ${g(cfg.stim_scale, 10)}`);
  }
  for (const c of cfg.calculations) {
    lines.push('', '[[calculations]]', `name = ${q(c.name)}`, `formula = ${q(c.formula)}`, `unit = ${q(c.unit)}`,
      `width = ${g(Number(c.width))}`, ...(c.color ? [`color = ${q(c.color)}`] : []));
  }
  if (JSON.stringify(cfg.sim_network) !== JSON.stringify(simulation.default_network())) {
    lines.push('', '[simulated]', ...simulation.to_toml_lines(cfg.sim_network));
  }
  for (const c of [...cfg.channels, ...cfg.spare_channels]) {
    lines.push('', '[[channels]]', `physical = ${q(c.physical)}`, `name = ${q(c.name)}`, `units = ${q(c.units)}`,
      `scale = ${g(c.scale)}`);
    if (c.offset) lines.push(`offset = ${g(c.offset)}`);
    if (c.range[0] !== USB6003_RANGE[0] || c.range[1] !== USB6003_RANGE[1]) {
      lines.push(`range = [${g(c.range[0])}, ${g(c.range[1])}]`);
    }
    if (c.color) lines.push(`color = ${q(c.color)}`);
    if (c.width !== 1.0) lines.push(`width = ${g(c.width)}`);
    if (!c.enabled) lines.push('enabled = false');
  }
  return lines.join('\n') + '\n';
}
