// Simple Stimulus's "save just around each stimulus" (stimwindows.py): with Record on, each
// stimulus sent becomes a trial of its own, from Before it to After it (always the whole
// stimulus), and nothing in between is recorded. Lined up on the backend's own start of
// each stimulus when it knows (the simulated rig does), else on the recorded stimulus
// channel, else on when it was sent. Call tick() every ~50 ms and write() each window it
// gives back.
import * as T from './protocols.js';
import * as recorder from './recorder.js';
import * as session from './session.js';
import { onset_samples, to_dict } from './stim.js';

export class StimWindows {
  /** `source` has the acquisition's .backend and .cfg (the engine's Live). */
  constructor(source) {
    this.source = source;
    this.capture = null;
    this.rate = 0.0;
    this._sub = null;
    this._sent = new Map();
    this._n = 0;
    this._p = T.Protocol();
  }

  get running() { return this.capture !== null; }

  /** A stimulus sent whose window isn't saved yet. */
  get pending() { return this.capture !== null && this.capture.pending.length > 0; }

  /** Acquiring has started: collect the stream for the windows. `after_from_end`: After
   * counts from the stimulus's end, not its start. */
  start(before_ms, after_ms, after_from_end = false) {
    const backend = this.source.backend, cfg = this.source.cfg;
    this._p = T.Protocol({ before_ms, after_ms: Math.max(after_ms, 0.1) });
    const rate = backend.hardware_timed ? backend.actual_rate : cfg.sample_rate;
    const chans = [...cfg.channels];
    const mon_i = chans.findIndex((ch) => cfg.stim_monitor && ch.physical === cfg.stim_monitor);
    const mon = Math.max(0, mon_i);
    const to_units = (raw) => raw.map((row, i) => row.map((v) => v * chans[i].scale + chans[i].offset));
    const keep = Math.max(10.0, 3 * (before_ms + after_ms) / 1000.0 + 2);
    // where the backend says each stimulus began, when it knows (simulated): the stimulus
    // sent, not a fit, sets each trial's start, Stim channel or not
    const known = 'stim_starts' in backend ? () => [...backend.stim_starts] : null;
    this._read_s = cfg.chunk_size / Math.max(rate, 1e-9);
    // how a window's stimulus time is found, for its note: on the Stim channel, else matched
    // to this channel's response
    this._on_stim = mon_i >= 0;
    this._lined_on = chans.length ? chans[mon].name : '';
    this.capture = new T.Capture(rate, mon, to_units, keep, this._read_s, known);
    this.capture.after_from_end = after_from_end;
    this.rate = this.capture.rate;
    this._sub = backend.subscribe((c) => { if (this.capture !== null) this.capture.add(c.t, c.data); });
    this._sent = new Map();
    this._n = 0;
  }

  /** A stimulus just went out: keep its window once the After part has arrived. */
  sent(wave, out_rate, desc, stimulus, stimulus2, outs) {
    if (this.capture === null || !stimulus) return;
    this._n += 1;
    const first = Array.isArray(wave) ? wave[0] : wave;
    const delay_ms = onset_samples(stimulus, out_rate) * 1000.0 / out_rate;
    this.capture.sent(T.Trial(this._n, 1, 0, 0, this._n, null), first, out_rate, delay_ms);
    this._sent.set(this._n, [desc, stimulus, stimulus2, delay_ms, out_rate, outs]);
  }

  /** The windows whose After part has all arrived (write() each). */
  tick() { return this.capture !== null ? this.capture.resolve(this._p) : []; }

  /** Acquiring stopped: the windows still waiting, with whatever arrived (write() each). */
  stop() {
    if (this.capture === null) return [];
    const out = this.capture.resolve(this._p, true);
    if (this._sub !== null) {
      this.source.backend.unsubscribe(this._sub);
      this._sub = null;
    }
    this.capture = null;
    return out;
  }

  /** Save window `r` as a trial of its own in folder() (asked only if there's one to save),
   * with what was sent and a comment saying so: its path, or null if there was nothing to save. */
  write(r, folder, label = '') {
    if (r.raw === null || !this._sent.has(r.trial.n)) return null;
    const [desc, s1, s2, delay_ms, out_rate, outs] = this._sent.get(r.trial.n);
    this._sent.delete(r.trial.n);
    const rate = this.rate, at = r.raw_before_s;                    // the stimulus's time 0 in the trial
    const sent = { t: at - delay_ms / 1000.0, rate: out_rate, settings: to_dict(s1), output: outs[0] };
    if (r.known || (r.found && this._on_stim)) {                    // how its time was found (Recorder.add_stimulus)
      sent.timed = 'exact';
    } else if (r.found) {
      sent.timed = 'matched';
      sent.on = this._lined_on;
    } else {
      sent.timed = 'sent';
      sent.within = this._read_s;
    }
    if (s2) sent.second = { output: outs[1], settings: to_dict(s2) };
    const attrs = { stimuli: JSON.stringify([sent]) };
    if (label) attrs.label = label;
    const path = session.next_trial_path(folder());
    // a stimulus's own note, as Send logs it ("Stim: …"): the plots draw its line but no label
    const note = desc.startsWith('Stim: ') || desc.startsWith('Stimulus ') ? desc : `Stim: ${desc}`;
    recorder.write_trial(path, this.source.backend, r.raw, rate, attrs,
      [{ t: at, sample_index: Math.round(at * rate), text: note }]);
    return path;
  }
}
