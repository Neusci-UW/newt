// The Stimulator's engine half (web/stimulator.py): Simple Stimulus's settings, shared by
// the Stimulator tab and the stimulator docked on Record (change one, the other follows),
// and sending them: once, or every few seconds until Stop. The stimulus itself is
// simplestimulus.js's. Settings and presets are kept with the engine's settings.
import { ValueError, g, repr } from '../num.js';
import * as SS from '../simplestimulus.js';
import * as stim from '../stim.js';
import { read_settings, update_settings } from '../store.js';

const INTS = ['count', 'repeats'];
const BOOLS = ['windows'];

const clock = () => { const d = new Date(), p = (v) => String(v).padStart(2, '0'); return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`; };

export class Stimulator {
  constructor(live) {
    this.live = live;
    this.cfg = live.cfg;
    const saved = read_settings();
    this.values = { ...SS.DEFAULTS };
    for (const [k, v] of Object.entries(saved.simple_stim || {})) if (k in SS.DEFAULTS) this.values[k] = v;
    this.presets = [...(saved.simple_stim_presets || [])];
    this.log = [];                   // what was sent, newest first
    this.sent = 0;
    this.message = '';
    this.error = false;
    this.repeating = false;
    this.rep_sent = 0;
    this._timer = null;
    this.design = null;              // Stimulus Design: its saved designs, if it's running
  }

  _save() { update_settings({ simple_stim: this.values, simple_stim_presets: this.presets }); }

  _say(text, error = false) { this.message = text; this.error = error; }

  // -- settings ---------------------------------------------------------------------
  set(changes) {
    const modes = SS.MODES.map((m) => m[0]);
    for (const [k, v] of Object.entries(changes)) {
      if (!(k in SS.DEFAULTS)) continue;
      const num = Number(v);
      if (k === 'mode') this.values[k] = modes.includes(v) ? v : 'single';
      else if (k === 'name') this.values[k] = String(v);
      else if (BOOLS.includes(k)) this.values[k] = Boolean(v);
      else if (Number.isNaN(num)) throw new ValueError(`${SS.NAMES[k] ?? k} needs a number.`);
      else if (INTS.includes(k)) this.values[k] = Math.max(k === 'repeats' ? 0 : 1, Math.trunc(num));
      else if (k === 'before' || k === 'after') this.values[k] = Math.max(0.0, num);          // save just around each stimulus (ms)
      else this.values[k] = num;
    }
    this._save();
  }

  // -- sending ------------------------------------------------------------------------
  /** Send the stimulus once (starting acquiring first, if it isn't). */
  async fire() {
    const out = this.live.output;
    if (out === null) { this._say('No stimulator: it needs the simulated (or nidaqmx) backend.', true); return false; }
    if (this.design !== null && this.design.running) {
      this._say('Stimulus Design is running its trials: stop them there first.', true);
      return false;
    }
    if (out.busy || this._starting) { this._say('The previous stimulus is still running.', true); return false; }
    const s = SS.stimulus(this.values, this.cfg.stim_scale || 1.0);
    let wave;
    try {
      wave = stim.waveform(s, this.cfg.stim_rate);
      stim.check_limit(wave, this.cfg.stim_max_v);
    } catch (e) {
      if (!(e instanceof ValueError)) throw e;
      this._say(e.message, true);
      return false;
    }
    if (!this.live.backend.running) {
      this._starting = true;
      try { await this.live.run(true); } finally { this._starting = false; }
    }
    out.fire(wave, this.cfg.stim_rate);
    const desc = SS.describe(this.values, this.cfg.stim_units || 'V');
    this.sent += 1;
    this.log.unshift(`#${this.sent}  ${desc}  ${clock()}`);
    this.log.length = Math.min(this.log.length, 200);
    this.live.sent(desc, s, wave);
    this._say('');
    if (this.repeating) this.rep_sent += 1;
    return true;
  }

  async start_repeat() {
    if (this.repeating) return;
    this.repeating = true;
    this.rep_sent = 0;
    let sent = false;
    try { sent = await this.fire(); } finally { if (!sent) this.repeating = false; }
    if (sent && !this._all_sent() && this.repeating) this._next();
  }

  _next() {
    this._timer = setTimeout(() => this._tick(), Math.max(0.05, Number(this.values.every)) * 1000);
  }

  async _tick() {
    if (!this.repeating) return;
    if (this.live.output !== null && this.live.output.busy) {
      this._say('Skipped one: the previous stimulus was still running. Send them further apart.', true);
      this._next();
      return;
    }
    let sent = false;
    try {
      sent = await this.fire();
    } catch (e) {                          // (acquiring couldn't start: the NI DAQ went)
      this._say(`Stopped sending: ${e.message || e}`, true);
    }
    if (!sent) { this.halt(); return; }
    if (!this._all_sent()) this._next();
  }

  _all_sent() {
    const n = Math.trunc(this.values.repeats);
    if (!this.repeating || !n || this.rep_sent < n) return false;
    this.halt();
    this._say(`Sent ${n}: done.`);
    return true;
  }

  halt() {
    this.repeating = false;
    clearTimeout(this._timer);
    this._timer = null;
  }

  /** Stop repeating, and the stimulus being sent. */
  stop() {
    this.halt();
    if (this.live.output !== null) this.live.output.stop();
  }

  // -- presets ------------------------------------------------------------------------
  save_preset(name) {
    name = String(name).trim();
    if (!name) throw new ValueError('Give the preset a name.');
    this.presets = [...this.presets.filter((p) => p.name !== name), { name, values: { ...this.values } }];
    this._save();
  }

  load_preset(name) {
    const p = this.presets.find((x) => x.name === name);
    if (p) this.set(p.values);
  }

  delete_preset(name) {
    this.presets = this.presets.filter((p) => p.name !== name);
    this._save();
  }

  command(d) {
    const cmd = d.cmd;
    if (cmd === 'set') return this.set(d.values);
    if (cmd === 'fire') return this.fire();
    if (cmd === 'repeat') return this.start_repeat();
    if (cmd === 'stop') return this.stop();
    if (cmd === 'preset_save') return this.save_preset(d.name);
    if (cmd === 'preset_load') return this.load_preset(d.name);
    if (cmd === 'preset_delete') return this.delete_preset(d.name);
    throw new ValueError(`Unknown command ${repr(cmd)}`);
  }

  // -- what the pages show --------------------------------------------------------------
  state() {
    const out = this.live.output, cfg = this.cfg, v = this.values;
    const running = this.live.backend.running;
    if (out !== null && out.error !== null) {        // the output failed (the Qt status bar says so too)
      this._say(`The stimulus output failed: ${out.error.message || out.error}`, true);
      out.error = null;
      this.halt();
    }
    let status, ok = true;
    if (out === null) {
      status = 'No stimulator: it needs the simulated (or nidaqmx) backend.';
      ok = false;
    } else if (this.repeating) {
      const n = Math.trunc(v.repeats);
      status = `Sending every ${g(v.every)} s · ${n ? `${this.rep_sent} of ${n}` : `${this.rep_sent} so far`}…`;
    } else {
      status = running ? 'Ready' : 'Ready: sending starts acquiring';
    }
    const mon = cfg.channels.find((c) => c.physical === cfg.stim_monitor);
    return {
      values: v, modes: SS.MODES, fields: SS.FIELDS, marked: SS.MARKED, names: SS.NAMES,
      units: cfg.stim_units || 'V', describe: SS.describe(v, cfg.stim_units || 'V'),
      log: this.log.slice(0, 30), sent: this.sent, repeating: this.repeating, busy: Boolean(out && out.busy),
      status, ok, message: this.message, error: this.error,
      output: cfg.stim_output, monitor: cfg.stim_monitor, monitor_name: mon ? mon.name : '',
      limit: cfg.stim_max_v, presets: this.presets.map((p) => p.name), running,
      designs: this.design !== null ? this.design.names() : [],
    };
  }
}
