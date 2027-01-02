// Record (web/record.py): trials saved to a session the way the Python saves them
// (trial_001.h5, trial_002.h5, ...), so Analysis opens them.
//
// Record is an on/off switch. Turned on while running, a trial starts now; on while
// stopped, Run (or a stimulus that starts running) starts one. Stop ends the trial and
// Record stays on for the next Run; turning it off ends it too. A trial that got no samples
// isn't kept. Each stimulus sent while recording is saved with the trial and noted as a
// comment ("Stim: Pulse 5 V"); comments typed while recording are saved at the newest
// sample; the trial label is saved with each trial. Or, with Simple Stimulus's "save just
// around each stimulus" on, each stimulus sent becomes a trial of its own, Before it to
// After it, and nothing in between is saved (stimwindows.js).
//
// A new session is a folder in data/unsaved/ named for when it started; the next launch
// keeps adding to it, until New session. Or keep adding to any session recorded with these
// same channels.
//
// Not yet here, as in the Python: a trial that sent two or more stimuli (Repeat with
// "save just around each stimulus" off) becoming a trial for each when it ends.
import { fixed, g } from '../num.js';
import * as recorder from '../recorder.js';
import * as session from '../session.js';
import { StimWindows } from '../stimwindows.js';
import { to_dict } from '../stim.js';
import { basename, join, parent, read_settings, stem, store, update_settings } from '../store.js';

export const COMMANDS = ['record', 'comment', 'label', 'new_session', 'add_to', 'sessions'];

/** Session folders under the data folder (and data/open, data/unsaved and data/imported),
 * newest first. */
export function session_folders(data) {
  const bases = [data, join(data, 'open'), join(data, 'unsaved'), join(data, 'imported')];
  return store.folders().filter((f) => bases.includes(parent(f)) && session.is_session(f))
    .sort((a, b) => session.session_mtime(b) - session.session_mtime(a));
}

/** A session's name in the lists: where it is, if it isn't straight in the data folder. */
export function session_name(p, data) {
  const where = { [join(data, 'open')]: ' (opened)', [join(data, 'unsaved')]: ' (recorded here, not saved yet)' };
  return basename(p) + (where[parent(p)] ?? '');
}

const sleep = (s) => new Promise((ok) => setTimeout(ok, s * 1000));

export class Recording {
  constructor(live, stimulator, data) {
    this.live = live;
    this.cfg = live.cfg;
    this.stimulator = stimulator;
    this.data = data;
    this.rec = new recorder.Recorder(live.backend);
    this.win = new StimWindows(live);     // "save just around each stimulus"
    this.n_windows = 0;                   // trials it saved this run
    this._ticker = null;                  // its saving timer, while it runs
    this.on = false;                      // Record's switch
    this.folder = null;                   // the session trials go to (made at the first)
    this.trials = [];                     // its trials
    this.comments = [];                   // the trial being recorded's [s, text]
    this.n_sent = 0;                      // stimuli sent during it
    this.label = String(read_settings().trial_label || '');
    this.message = '';
    this.error = false;
    this.splitting = 0;
    this.on_saved = null;                 // on_saved(folder): trials were added to a session
    live.recording = this;
    const last = read_settings().last_live_session;       // the session the last launch was adding to
    if (last && session.is_session(last) && !session.append_check(last, this.cfg)[0].length) {
      this.folder = last;
      this.trials = session.list_trials(last);
    }
  }

  unsaved() { return join(this.data, 'unsaved'); }

  command(c) {
    const cmd = c.cmd;
    if (cmd === 'record') this.set_on(Boolean(c.on));
    else if (cmd === 'comment') this.comment(String(c.text));
    else if (cmd === 'label') this.set_label(String(c.text));
    else if (cmd === 'new_session') this.new_session();
    else if (cmd === 'add_to') this.add_to(String(c.folder));
    else if (cmd === 'sessions') {
      return { sessions: session_folders(this.data).map((p) => ({ path: p, name: session_name(p, this.data) })) };
    }
    return {};
  }

  set_on(on) {
    this.on = on;
    if (on && this.live.backend.running && !this.busy) this._begin();
    else if (!on) this._end();
  }

  comment(text) {
    text = text.trim();
    if (!text) return;
    if (!this.rec.recording) throw new Error('Comments are saved with a trial: turn Record on first.');
    this._comment(text);
  }

  _comment(text) {
    const t = this.rec.add_comment(text);            // saved to the trial straight away
    this.comments.push([Math.max(0.0, t - this.rec.trial_start), text]);
  }

  /** The label saved with trials from now on, e.g. "Cell 1"; "" for none. A trial being
   * recorded gets it too. */
  set_label(text) {
    text = text.trim();
    if (text === this.label) return;
    this.label = text;
    update_settings({ trial_label: text });
    if (this.rec.recording) this.rec.set_attr('label', text);
  }

  new_session() {
    if (this.busy) throw new Error('Stop recording first.');
    this.folder = null;
    this.trials = [];
    update_settings({ last_live_session: '' });
    this.message = 'New session: your next trial starts it.';
    this.error = false;
  }

  add_to(folder) {
    if (this.busy) throw new Error('Stop recording first.');
    const [problems, warnings] = session.append_check(folder, this.cfg);
    if (problems.length) throw new Error(`Can't add to ${basename(folder)}: ${problems[0]}`);
    this.folder = folder;
    this.trials = session.list_trials(folder);
    update_settings({ last_live_session: parent(folder) === this.unsaved() ? folder : '' });
    this.message = [`New trials go to ${basename(folder)}.`, ...warnings].join(' ');
    this.error = false;
  }

  // -- from Live and the stimulators ------------------------------------------------
  /** The stream just started: with Record on, a trial starts with it. Waits (up to 1 s) for
   * its first sample, so a stimulus that started the run is in the trial, at its time;
   * saving just around each stimulus, for its Before (the baseline) to be recorded first (at
   * least 0.3 s, at most 3). */
  async run_started() {
    if (!this.on || this.busy) return;
    this._begin();
    if (!this.rec.recording) {
      const before = Number(this.stimulator.values.before ?? 100.0);
      await sleep(Math.min(Math.max(0.3, before / 1000 + 0.1), 3.0));
      return;
    }
    const end = performance.now() + 1000;
    while (!this.rec.trial_started && performance.now() < end && this.rec.recording) await sleep(0.005);
  }

  run_stopping() { this._end(); }

  /** A stimulus just went out: saved with the trial being recorded, and noted as a comment;
   * or, saving just around each stimulus, its window kept once it's all in. */
  sent(desc, stimulus = null, wave = null) {
    if (this.win.running) {
      if (wave !== null) this.win.sent(wave, this.cfg.stim_rate, desc, stimulus, null, [this.cfg.stim_output, '']);
      return;
    }
    if (!this.rec.recording) return;
    this._comment(desc.startsWith('Stimulus ') ? desc : `Stim: ${desc}`);
    if (stimulus !== null) this.rec.add_stimulus(to_dict(stimulus), this.cfg.stim_rate, this.cfg.stim_output);
    this.n_sent += 1;
  }

  // -- trials -----------------------------------------------------------------------
  /** Recording a trial, or saving just around each stimulus. */
  get busy() { return this.rec.recording || this.win.running; }

  _windows() { return Boolean(this.stimulator.values.windows); }

  _begin() {
    if (this._windows()) {
      const v = this.stimulator.values;
      this.win.start(Number(v.before ?? 100.0), Number(v.after ?? 500.0));
      this.n_windows = 0;
      this.message = `Saving just around each stimulus: ${g(v.before)} ms before it to ${g(v.after)} ms after.`;
      this.error = false;
      // every 50 ms: save the windows whose After has all come in
      this._ticker = setInterval(() => {
        if (!this.win.running) return;
        for (const r of this.win.tick()) this._write_window(r);
      }, 50);
    } else {
      this._start();
    }
  }

  _end() {
    if (this.win.running) {
      clearInterval(this._ticker);
      this._ticker = null;
      for (const r of this.win.stop()) this._write_window(r);          // the last ones, with what arrived
    }
    if (this.rec.recording) this._stop();
  }

  _write_window(r) {
    const path = this.win.write(r, () => this._folder(), this.label);
    if (path === null) return;
    this.trials.push(path);
    this.n_windows += 1;
    const n = this.n_windows;
    this.message = `Saved ${stem(path)}, just around its stimulus (${n} trial${n === 1 ? '' : 's'} this run).`;
    this.error = false;
    this._saved(parent(path));
  }

  /** The session's folder, made now if there's none yet. */
  _folder() {
    if (this.folder === null) {
      const d = new Date(), p = (v) => String(v).padStart(2, '0');
      const name = `session_${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
      this.folder = join(this.unsaved(), name);
      this.trials = [];
      update_settings({ last_live_session: this.folder });
    }
    return this.folder;
  }

  _start() {
    const path = this.rec.start(session.next_trial_path(this._folder()));
    if (this.label) this.rec.set_attr('label', this.label);
    this.trials.push(path);
    this.comments = [];
    this.n_sent = 0;
    this.message = '';
    this.error = false;
  }

  _stop() {
    const rec = this.rec, n = rec.samples_written;
    const secs = n / Math.max(Number(this.live.backend.actual_rate), 1e-9);
    rec.stop();
    const path = rec.path;
    if (n === 0) {                                 // no samples came: not a trial
      this.trials = this.trials.filter((b) => b !== path);
      store.delete_trial(path);
      this.message = 'No data came in, so no trial was kept.';
      this.error = true;
      return;
    }
    const sent = this.n_sent > 1 ? `, ${this.n_sent} stimuli` : this.n_sent ? ', 1 stimulus' : '';
    this.message = `Saved ${stem(path)} (${fixed(secs, 1)} s${sent}).`
      + (this.n_sent > 1 ? " A trial for each of its stimuli isn't made in the JavaScript version yet: it stays whole." : '');
    this.error = false;
    this._saved(parent(path));
  }

  _saved(folder) { if (this.on_saved !== null) this.on_saved(folder); }

  // -- what the page shows ------------------------------------------------------------
  state() {
    const rec = this.rec;
    return {
      on: this.on, recording: rec.recording, windows: this.win.running,
      trial: rec.recording && rec.path ? stem(rec.path) : '',
      t0: rec.recording && rec.trial_started ? rec.trial_start : null,       // (stream s)
      secs: rec.recording ? rec.samples_written / Math.max(Number(this.live.backend.actual_rate), 1e-9) : 0.0,
      session: this.folder ? basename(this.folder) : '', folder: this.folder || '',
      unsaved: this.folder === null || parent(this.folder) === this.unsaved(),
      n_trials: this.trials.length, label: this.label,
      comments: this.comments.map(([t, text]) => [Math.round(t * 100) / 100, text]),
      message: this.message || store.problem, error: this.error || (!this.message && Boolean(store.problem)),
      splitting: this.splitting > 0,
    };
  }

  close() {
    this._end();
    this.rec.close();
  }
}
