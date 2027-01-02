// Record's setup (web/rig.py, rigsetup.py): the input device, the sampling rate and wiring,
// the channels (on or off, name, input, units, scale and offset, color, line width, which one
// records the stimulus) and the calculated channels.
//
// The input is the simulated cells or, where Newt was started with its DAQ bridge
// (python -m newt.web.js --daq), the NI DAQ: offered only while the bridge is there, and
// without it Newt stays on the simulated cells and says why.
//
// A change is refused while a trial is being recorded (colors aside: they're only for
// showing); acquiring stops for a change of inputs or rate, and carries on after; and if the
// session's trials were recorded with other channels, it asks first, then starts a new
// session, since every trial in a session must match. "Save setup…" gives the setup as a
// config file (config.toml's form) that the Python version starts from.
import { bridge } from '../backends.js';
import * as colors from '../colors.js';
import * as cfgmod from '../config.js';
import * as dsp from '../dsp.js';
import { ValueError, repr, whole } from '../num.js';
import { parent, read_settings, update_settings } from '../store.js';
import * as trialfile from '../trialfile.js';

export const COMMANDS = ['setup_set', 'setup_add', 'setup_remove', 'setup_stim', 'setup_rate', 'setup_wiring',
  'setup_device', 'setup_devices', 'setup_save', 'calc_set', 'calc_remove', 'calc_check', 'calc_preset',
  'yrange', 'recolor'];
const FIELDS = ['name', 'units', 'scale', 'offset', 'physical', 'enabled', 'color', 'width'];
const DIFF_INPUTS = ['ai0', 'ai1', 'ai2', 'ai3'];       // in DIFF, ai4–ai7 are their minus inputs
const NOT_YET = "isn't in the JavaScript version yet: use the Python version for it.";
const DEVICE_NAMES = { simulated: 'Simulated cells', nidaqmx: 'NI DAQ (USB-6003)' };

// -- channel setup without a page (rigsetup.py) ------------------------------------------
/** A sampling rate typed as "1000", "20k", "20 kHz", "1,000 Hz"; null if it isn't one. */
export function parse_rate(text) {
  let t = String(text).toLowerCase().replace(/,/g, '').replace('hz', '').trim(), mult = 1.0;
  if (t.endsWith('k')) { t = t.slice(0, -1).trim(); mult = 1000.0; }
  if (!/^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?$/.test(t)) return null;
  const v = Number(t) * mult;
  return v > 0 ? v : null;
}

/** What every trial in a session must share: each channel's input, name and units. */
export const layout = (channels) => JSON.stringify(channels.map((c) => [c.physical, c.name, c.units]));

/** A channel on the first free input, named Ch<n>, in the next palette color; null if every
 * input is in use. `channels` are all of them, on and off. */
export function new_channel(cfg, channels) {
  const used = new Set(channels.map((c) => c.physical));
  const free = cfgmod.valid_inputs(cfg).filter((p) => !used.has(p));
  if (!free.length) return null;
  const names = new Set(channels.map((c) => c.name));
  let n = channels.length + 1;
  while (names.has(`Ch${n}`)) n += 1;
  return new cfgmod.Channel(free[0], `Ch${n}`, { color: colors.next_color(channels.map((c) => c.color)) });
}

/** Why these channels can't use DIFF wiring ("" if they can). */
export function diff_problem(channels) {
  const stuck = channels.filter((c) => !DIFF_INPUTS.includes(c.physical));
  if (!stuck.length) return '';
  return `Can't switch to DIFF: ${stuck.map((c) => `${c.name} (${c.physical})`).join(', ')} must move to ai0–ai3 or be removed `
    + 'first, because DIFF uses ai4–ai7 as the minus inputs.';
}

export class Rig {
  constructor(live) {
    this.live = live;
    this.cfg = live.cfg;
    this.rows = [...this.cfg.channels, ...this.cfg.spare_channels];     // all, on and off, in order
    this.message = '';
    this.error = false;
  }

  // -- commands from the page -------------------------------------------------------
  async command(c) {
    const cmd = c.cmd, ok = Boolean(c.confirmed);
    if (cmd === 'setup_set') return this.set_field(Math.trunc(c.i), String(c.what), c.value, ok);
    if (cmd === 'setup_add') {
      const ch = new_channel(this.cfg, this.rows);
      if (ch === null) throw new ValueError('All inputs are already in use.');
      return this.apply([...this._copies(), ch], null, null, ok);
    }
    if (cmd === 'setup_remove') return this.remove(Math.trunc(c.i), ok);
    if (cmd === 'setup_stim') return this.set_stim(Math.trunc(c.i), Boolean(c.on));
    if (cmd === 'setup_rate') {
      const rate = parse_rate(String(c.text));
      if (rate === null) throw new ValueError(`${repr(c.text)} isn't a sampling rate. Type a number of Hz, e.g. 1000 or 20k.`);
      return rate !== this.cfg.sample_rate ? this.apply(null, rate, null, ok) : {};
    }
    if (cmd === 'setup_wiring') {
      const tc = String(c.wiring).toUpperCase();
      return tc !== this.cfg.terminal_config ? this.apply(null, null, tc, ok) : {};
    }
    if (cmd === 'setup_device') return this.set_device(String(c.backend), String(c.device ?? ''), ok);
    if (cmd === 'setup_devices') return this.look();
    if (cmd === 'setup_save') return this.save();
    if (cmd === 'calc_set') return this.set_calc(c.k ?? null, String(c.name ?? ''), String(c.formula ?? ''), String(c.unit ?? ''));
    if (cmd === 'calc_remove') {
      const calcs = [...this.cfg.calculations];
      const [gone] = calcs.splice(Math.trunc(c.k), 1);
      this._calcs(calcs);
      this._say(`Removed the calculated channel ${gone.name}.`);
      return {};
    }
    if (cmd === 'calc_check') return { calc_check: this._calc_problem(c.k ?? null, String(c.formula ?? '')) };
    if (cmd === 'calc_preset') {
      const chans = this.cfg.channels;
      const [name, formula, unit] = dsp.preset(Math.trunc(c.i), chans.map((ch) => ch.name),
        Object.fromEntries(chans.map((ch) => [ch.name, ch.units])));
      return { calc_preset: { name, formula, unit } };
    }
    if (cmd === 'yrange') {
      this.live.set_yrange(String(c.name), c.lo ?? null, c.hi ?? null);
      return {};
    }
    if (cmd === 'recolor') return this.recolor(String(c.name), String(c.color));
    throw new ValueError(`Unknown command ${repr(cmd)}`);
  }

  _say(text, bad = false) { this.message = text; this.error = bad; }

  _copies() { return this.rows.map((c) => c.copy()); }

  // -- channels ---------------------------------------------------------------------
  async set_field(i, what, value, confirmed) {
    if (!FIELDS.includes(what) || !(i >= 0 && i < this.rows.length)) {
      throw new ValueError(`Can't set ${repr(what)} of channel ${i}.`);
    }
    const ch = this.rows[i];
    if (what === 'color') return this.set_color(i, value);
    if (what === 'width') {                 // only for showing: no restart, allowed while recording
      const w = Number(value);
      if (!(w >= 0.5 && w <= 20)) throw new ValueError('Line width must be between 0.5 and 20 px.');
      ch.width = w;
      this.live.touch();
      return {};
    }
    if (what === 'scale' || what === 'offset') {
      value = Number(value);
      if (Number.isNaN(value)) throw new ValueError(`The ${what} is a number.`);
      if (what === 'scale' && value === 0) {
        throw new ValueError('A scale of 0 would show every sample as the offset: use a number other than 0.');
      }
    } else if (what === 'enabled') {
      value = Boolean(value);
    } else {
      value = String(value).trim();
      if (what === 'units' && !value) value = 'V';
    }
    if (ch[what] === value) return {};
    const was_stim = Boolean(this.cfg.stim_monitor) && ch.physical === this.cfg.stim_monitor;
    const rows = this._copies();
    rows[i][what] = value;
    const out = await this.apply(rows, null, null, confirmed);
    if (!Object.keys(out).length && was_stim && what === 'physical') this.cfg.stim_monitor = value;   // the stimulus channel moved input
    return out;
  }

  async remove(i, confirmed) {
    const ch = this.rows[i];
    const was_stim = Boolean(this.cfg.stim_monitor) && ch.physical === this.cfg.stim_monitor;
    const out = await this.apply(this._copies().filter((_, j) => j !== i), null, null, confirmed);
    if (!Object.keys(out).length) {
      if (was_stim) this.cfg.stim_monitor = '';
      this._say(`Removed ${ch.name}.`);
    }
    return out;
  }

  /** A channel's "Records the stimulus" tick: the input wired from the stimulator's output. */
  set_stim(i, on) {
    const phys = this.rows[i].physical;
    if (on) this.cfg.stim_monitor = phys;
    else if (phys === this.cfg.stim_monitor) this.cfg.stim_monitor = '';
    const ch = this.rows.find((c) => c.physical === this.cfg.stim_monitor);
    this._say(this.cfg.stim_monitor ? `Recording the stimulus on ${this.cfg.stim_monitor} (${ch ? ch.name : ''}).`
      : 'Not recording the stimulus.');
    this.live.touch();
    return {};
  }

  /** A trace color: only for showing, so it's allowed while recording, and the trial being
   * recorded follows. Offers to recolor the session's trials that show it otherwise. */
  set_color(i, color) {
    color = colors.normalize_color(String(color));
    const ch = this.rows[i];
    ch.color = color;
    this.live.touch();
    const rec = this.live.recording;
    if (rec === null) return {};
    if (rec.rec.recording) rec.rec.set_colors(this.cfg.channels.map((c) => c.color));
    const older = this._older(ch.name, color);
    this._say(`${ch.name}: color ${colors.color_label(color)}.`);
    return older.length ? { recolor: { name: ch.name, color, n: older.length } } : {};
  }

  /** The session's recorded trials that show channel `name` in another color. */
  _older(name, color) {
    const rec = this.live.recording;
    const current = rec.rec.recording ? rec.rec.path : null;
    return rec.trials.filter((b) => {
      if (b === current) return false;
      let info;
      try { info = trialfile.trial_info(b); } catch (e) { return false; }
      const k = info.channel_names.indexOf(name);
      return k >= 0 && info.colors[k] !== color;
    });
  }

  recolor(name, color) {
    const older = this._older(name, colors.normalize_color(color));
    const failed = trialfile.recolor_trials(older, { [name]: colors.normalize_color(color) });
    if (failed.length) {
      this._say(`Couldn't update the color in ${failed.length} trial(s): ${failed.map((f) => f.split('/').pop()).join(', ')}`, true);
    } else {
      this._say(`${name}: color updated in ${older.length} recorded trial(s).`);
    }
    if (older.length) this.live.recording._saved(parent(older[0]));          // Analysis shows it
    return {};
  }

  // -- applying a setup ---------------------------------------------------------------
  /** Use a new channel setup, rate or wiring. {} once it's done; {confirm: ...} if the
   * session's trials were recorded with another setup and it isn't confirmed yet. */
  async apply(rows = null, rate = null, wiring = null, confirmed = false) {
    const live = this.live, cfg = this.cfg, rec = live.recording;
    const what = rate !== null ? 'sampling rate' : wiring !== null ? 'input wiring' : 'channels';
    if (rec !== null && rec.busy) throw new ValueError(`Stop recording before changing the ${what}.`);
    rows = rows === null ? this._copies() : rows;
    const changes = {};
    if (rate !== null) Object.assign(changes, { sample_rate: Number(rate), chunk_size: cfgmod.auto_chunk_size(rate) });
    if (wiring !== null) {
      if (!['RSE', 'DIFF'].includes(wiring)) throw new ValueError('Wiring is RSE or DIFF.');
      changes.terminal_config = wiring;
      if (wiring === 'DIFF' && diff_problem(rows)) throw new ValueError(diff_problem(rows));
    }
    const trial = cfg.with_channels(rows, changes);
    cfgmod.validate(trial);
    const settings_changed = trial.sample_rate !== cfg.sample_rate || trial.terminal_config !== cfg.terminal_config;
    const wired = (chans) => JSON.stringify(chans.map((c) => [c.physical, c.enabled]));
    const hardware_changed = settings_changed || wired(trial.channels) !== wired(cfg.channels);
    if (rec !== null && rec.trials.length && (settings_changed || layout(trial.channels) !== layout(cfg.channels))) {
      if (!confirmed) {
        return { confirm: `This session's trials were recorded with the old ${what}. All trials in `
          + `a session must match, so changing the ${what} starts a new session.` };
      }
      rec.new_session();
    }
    const running = live.backend.running;
    if (running && hardware_changed) await live.run(false);
    this.rows = rows;
    cfg.channels = trial.channels;
    cfg.spare_channels = trial.spare_channels;
    cfg.sample_rate = trial.sample_rate;
    cfg.chunk_size = trial.chunk_size;
    cfg.terminal_config = trial.terminal_config;
    live.relayout();
    if (running && hardware_changed) await live.run(true);
    if (what === 'channels') this._say('Channels: ' + cfg.channels.map((c) => `${c.name} = ${c.physical}`).join(', ') + '.');
    else if (what === 'sampling rate') this._say(`Sampling rate: ${whole(cfg.sample_rate)} per channel.`);
    else this._say(`Input wiring: ${cfg.terminal_config}.`);
    return {};
  }

  // -- the input device -------------------------------------------------------------
  /** Use another input device. Acquiring stops (ending any trial), the input changes, and if
   * it was acquiring it carries on from the new device: with Record on, in a new trial. The
   * channels stay as they are. */
  async set_device(backend, device, confirmed) {
    const live = this.live, cfg = this.cfg, rec = live.recording;
    if (!(backend in DEVICE_NAMES)) throw new ValueError(`That input ${NOT_YET}`);
    if (backend === cfg.backend) return {};
    if (rec !== null && rec.rec.recording && !confirmed) {
      return { confirm: 'A trial is being recorded: it ends here, and the next one starts on the new input.' };
    }
    if (backend === 'nidaqmx' && !(await bridge.connect())) {
      this._say(`${bridge.why} Still on ${this.input_name()}.`, true);
      return {};
    }
    update_settings({ input_backend: backend });          // the next launch starts on it (restore)
    const running = live.backend.running;
    if (running) await live.run(false);                   // ends any trial and stimulus; Record stays on for the next
    const before = cfg.backend;
    live.use_backend(backend, device);
    const name = this.input_name();
    if (running) {
      try {
        await live.run(true);
      } catch (e) {                                       // back to the one that worked
        const why = String(e.message || e).trim().split('\n')[0];
        live.use_backend(before);
        await live.run(true);
        this._say(`Couldn't start ${name} (${why}): still on ${this.input_name()}.`, true);
        return {};
      }
      this._say(`Input: ${name}.`);
      return {};
    }
    const found = backend === 'nidaqmx' ? bridge.found : null;
    if (found !== null && !found.includes(bridge.use)) {
      this._say(`Input: ${name}. No NI DAQ (${bridge.use}) found${bridge.driver ? ` (${bridge.driver})` : ''}: `
        + 'plug it in before Run.', true);
    } else {
      this._say(`Input: ${name}. Press Run.`);
    }
    return {};
  }

  /** "Look for devices again…": the DAQ bridge, and the NI DAQs plugged in. */
  async look() {
    if (await bridge.connect()) await bridge.look().catch(() => {});
    else if (this.cfg.backend === 'simulated') this._say(bridge.why);
    else this._say(`${bridge.why} Pick Simulated cells to carry on without it.`, true);
    return {};
  }

  /** As the engine starts: back on the NI DAQ if that was the input last time and its bridge
   * is there. Without the bridge it stays on the simulated cells, and says so. */
  async restore() {
    const there = await bridge.connect();                 // (found now, so Set up offers the NI DAQ)
    if (read_settings().input_backend !== 'nidaqmx' || this.cfg.backend === 'nidaqmx') return;
    if (there) await this.set_device('nidaqmx', '', true);
    else this._say(`${bridge.why} On the simulated cells instead.`, true);
  }

  input_name() {
    return { nidaqmx: 'the NI DAQ', simulated: 'Simulated cells', multichannelio: 'the NI DAQ (MultiChannelIO)' }[this.cfg.backend]
      ?? (this.cfg.audio_device || 'the audio input');
  }

  /** The input devices to pick from: the NI DAQ only where its bridge is. */
  devices() {
    const out = [{ backend: 'simulated', device: '', label: DEVICE_NAMES.simulated }];
    if (bridge.open) {
      bridge.look_soon();                                  // (NI's driver takes a few seconds to load)
      const found = bridge.found;
      out.push({ backend: 'nidaqmx', device: '', label: DEVICE_NAMES.nidaqmx,
        note: found === null ? 'looking…' : found.length ? found.join(', ') : 'none found' });
    }
    return out;
  }

  // -- calculated channels (dsp.js) ---------------------------------------------------
  _calc_problem(k, formula) {
    const calcs = [...this.cfg.calculations];
    const above = k === null ? calcs : calcs.slice(0, Math.trunc(k));
    const chain = new dsp.Chain([...above, new dsp.Calculation('\0check', formula)], this.cfg.channels.map((c) => c.name),
      this.cfg.sample_rate);
    return formula.trim() ? chain.problems[chain.problems.length - 1] : 'Type a formula, e.g. bandpass(Ch1, 300, 3000).';
  }

  set_calc(k, name, formula, unit) {
    name = name.trim(); formula = formula.trim(); unit = unit.trim();
    const calcs = [...this.cfg.calculations];
    if (!name || !formula) throw new ValueError('A calculated channel needs a name and a formula.');
    const taken = new Set([...this.cfg.channels.map((c) => c.name),
      ...calcs.filter((_, j) => k === null || j !== Math.trunc(k)).map((c) => c.name)]);
    if (taken.has(name)) throw new ValueError(`${repr(name)} is already a channel's name: give the calculation another.`);
    const why = this._calc_problem(k, formula);
    if (why) throw new ValueError(`Can't calculate it: ${why}`);
    const made = new dsp.Calculation(name, formula, unit);
    if (k === null) calcs.push(made); else calcs[Math.trunc(k)] = made;
    this._calcs(calcs);
    this._say(`${name} = ${formula}.`);
    return {};
  }

  _calcs(calcs) {
    this.cfg.calculations = calcs;
    this.live.relayout();
  }

  // -- saving ---------------------------------------------------------------------------
  /** The setup as a config file, downloaded by the page. */
  save() {
    this._say('Setup saved as channel_setup.toml (in your downloads). The Python version starts with it: '
      + 'python -m newt.web --config channel_setup.toml (or neusci-daq -c channel_setup.toml).');
    return { download: { name: 'channel_setup.toml', text: cfgmod.dumps(this.cfg), type: 'application/toml' } };
  }

  // -- what the page shows --------------------------------------------------------------
  state() {
    const cfg = this.cfg;
    return {
      backend: cfg.backend, device: cfg.audio_device, name: this.input_name(),
      devices: this.devices(), audio_why: `A sound input ${NOT_YET}`,
      rate: cfg.sample_rate, rates: cfgmod.RATE_PRESETS, max_rate: cfgmod.max_rate(cfg.channels.length),
      wiring: cfg.terminal_config, wired: true, inputs: cfgmod.valid_inputs(cfg),
      rows: this.rows.map((c) => ({ name: c.name, physical: c.physical, units: c.units, scale: c.scale,
        offset: c.offset, color: c.color, width: c.width, enabled: c.enabled,
        stim: Boolean(cfg.stim_monitor) && c.physical === cfg.stim_monitor })),
      calcs: this.live.chain.calcs.map((c, j) => ({ name: c.name, formula: c.formula, unit: c.unit,
        problem: this.live.chain.problems[j] })),
      presets: dsp.PRESETS.map((p) => p[0]), on: cfg.channels.map((c) => c.name),
      palette: colors.CHOICES.map((c) => c.toLowerCase()),
      config: '', message: this.message, error: this.error,
    };
  }
}
