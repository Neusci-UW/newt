// Recording acquired chunks as a trial (recorder.py). What a trial holds is in trialfile.js.
//
// The Python writes each chunk to the trial's file as it arrives, on a thread of its own.
// Here the chunks are kept in memory while the trial is recorded and go to the store when it
// stops, so a trial being recorded when the page is closed is lost (the Python loses at
// most its last 2 s).
import { store } from './store.js';

export const LINE_UP_S = 0.25;      // a waveform sent begins in the stream within this of when it was sent (and a read)

/** What every trial says about how it was recorded. */
function trial_attrs(backend) {
  const cfg = backend.cfg;
  const a = {
    sample_rate: backend.actual_rate,
    hardware_timed: backend.hardware_timed,
    device: cfg.device, backend: cfg.backend,
    terminal_config: cfg.terminal_config,
    start_time: local_iso(new Date()),
    label: '',           // the Series name, put over this when one is typed (no label at all: an older trial)
    channel_names: cfg.channels.map((c) => c.name),
    physical: cfg.channels.map((c) => c.physical),
    units: cfg.channels.map((c) => c.units),
    scale: cfg.channels.map((c) => c.scale),
    offset: cfg.channels.map((c) => c.offset),
    colors: cfg.channels.map((c) => c.color),
  };
  const limits = backend.limits();
  if (limits) a.input_range = limits;           // so a trial opened later can say it touched the limit
  return a;
}

/** Python's datetime.now().isoformat(): local time, no zone, microseconds. */
export function local_iso(d) {
  const p = (v, n = 2) => String(v).padStart(n, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:`
    + `${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}000`;
}

/** A whole trial in one go, in the same form Recorder makes as it goes: `raw` (a row of
 * volts per channel) at `rate`, e.g. one stimulus's window. */
export function write_trial(path, backend, raw, rate, attrs = {}, comments = []) {
  let t = null;
  if (!backend.hardware_timed) {
    t = new Float64Array(raw.length ? raw[0].length : 0);
    for (let i = 0; i < t.length; i++) t[i] = i / rate;
  }
  store.put_trial(path, {
    attrs: { ...trial_attrs(backend), sample_rate: rate, ...attrs },
    comments: [...comments].sort((a, b) => a.t - b.t),
    raw: raw.map((row) => (row instanceof Float32Array ? row : Float32Array.from(row))), t,
  });
  return path;
}

export class Recorder {
  constructor(backend) {
    this.backend = backend;
    this.cfg = backend.cfg;
    this._sub = backend.subscribe((chunk) => this._consume(chunk));
    this.recording = false;
    this.path = null;
    this.samples_written = 0;
    this.last_t = 0.0;
    this.last_index = 0;
    this._t_offset = null;
    // stimuli noted whose exact start the backend hasn't given yet (add_stimulus's `known`)
    this._known = null;
    this._waiting = [];              // [which note, latest sample as it was sent]
    this._began_last = -Infinity;    // the last start a note took
    this.last_comment = null;        // the latest add_comment, as get_comments has it
    this._sent = [];                 // the trial's stimulus notes
    this._chunks = [];               // the trial being recorded: its chunks' rows
    this._times = [];
    this._attrs = null;
    this._comments = [];
  }

  /** Record from another backend (the input device changed). Not while recording. */
  rebind(backend) {
    this.backend.unsubscribe(this._sub);
    backend.subscribe(this._sub);
    this.backend = backend;
    this.cfg = backend.cfg;
  }

  start(path) {
    this._attrs = trial_attrs(this.backend);
    this._comments = [];
    this._chunks = [];
    this._times = [];
    this.samples_written = 0;
    this._t_offset = null;
    this._waiting = [];
    this._began_last = -Infinity;
    this._sent = [];
    this.path = path;
    this.recording = true;
    // listed with the session from the start, as the Python's file is
    store.trials.set(path, { attrs: this._attrs, comments: this._comments, n: 0, mtime: Date.now(),
      has_t: false, raw: null, t: null, recording: true });
    return path;
  }

  close() { this.stop(); this.backend.unsubscribe(this._sub); }

  stop() {
    if (!this.recording) return;
    this._line_up();
    this.recording = false;
    const n_ch = this._attrs.channel_names.length, n = this.samples_written;
    const raw = Array.from({ length: n_ch }, () => new Float32Array(n));
    let at = 0;
    for (const rows of this._chunks) {
      for (let k = 0; k < n_ch; k++) raw[k].set(rows[k], at);
      at += rows[0].length;
    }
    let t = null;
    if (!this.backend.hardware_timed) {
      this._attrs.sample_rate = this.backend.actual_rate;
      t = new Float64Array(n);
      at = 0;
      for (const ts of this._times) { t.set(ts, at); at += ts.length; }
    }
    this._chunks = [];
    this._times = [];
    store.put_trial(this.path, { attrs: this._attrs, comments: [...this._comments].sort((a, b) => a.t - b.t), raw, t });
  }

  /** Update the colors of the trial being recorded (display metadata only). */
  set_colors(colors) { if (this.recording) this._attrs.colors = [...colors]; }

  /** True once the first sample of the current trial has arrived. */
  get trial_started() { return this._t_offset !== null; }

  /** Stream time (s) of the first sample of the current or last trial. */
  get trial_start() { return this._t_offset || 0.0; }

  /** Store extra information with the trial being recorded (e.g. its label). */
  set_attr(key, value) { if (this.recording) this._attrs[key] = value; }

  /** Save what was just sent with the trial being recorded, at the latest acquired sample,
   * so analysis can line up the known waveform with the recording. `second` is what went to
   * the other output at the same time: {output, settings}.
   *
   * The note says how its time was found, "timed": "sent" (the latest acquired sample, only
   * good to about a read: "within", s), "exact" (the backend's own start, or found on the
   * stimulus channel) or "matched" (lined up on another channel's response, "on": its name).
   *
   * `known`: a function giving the stream times (s) at which the backend says the waveforms
   * sent began, if it knows: the note's time becomes this one's, exact, once the backend
   * gives it. `sent_at`: the latest acquired sample just before it was sent (stream time, s). */
  add_stimulus(settings, rate, output = '', second = null, known = null, sent_at = null) {
    if (!this.recording) return;
    const last = this.last_t;
    const entry = { t: last - (this._t_offset || 0.0), rate, settings, timed: 'sent',
      within: this.cfg.chunk_size / Math.max(this.cfg.sample_rate, 1e-9) };
    if (output) entry.output = output;
    if (second) entry.second = second;
    this._sent.push(entry);
    this._write_sent();
    if (known !== null) {
      this._known = known;
      this._waiting.push([this._sent.length - 1, sent_at === null ? last : Number(sent_at)]);
    }
  }

  /** The trial's stimulus notes into its "stimuli" attribute (JSON text, as the files hold it). */
  _write_sent() { this._attrs.stimuli = JSON.stringify(this._sent); }

  /** Notes waiting for where the backend says their stimulus began get it as their time: the
   * first start after the one the note before took, from a read before the stimulus was sent
   * to LINE_UP_S after (and not past when the next was sent). One the backend never gives
   * keeps the latest acquired sample. */
  _line_up() {
    if (!this._waiting.length || this._t_offset === null) return;
    const read_s = this.cfg.chunk_size / Math.max(this.cfg.sample_rate, 1e-9);
    const starts = [...this._known()].sort((a, b) => a - b);
    let changed = false, keep = [];
    this._waiting.forEach(([k, at], n) => {
      let hi = at + LINE_UP_S + read_s;
      if (n + 1 < this._waiting.length) hi = Math.min(hi, this._waiting[n + 1][1]);
      const got = starts.filter((t) => t > this._began_last && at - read_s <= t && t < hi);
      if (!got.length) { keep.push([k, at]); return; }
      this._began_last = got[0];
      keep = [];                                  // (one before it still waiting: never given)
      if (k < this._sent.length) {
        const note = this._sent[k];
        note.t = got[0] - this._t_offset;
        note.timed = 'exact';
        delete note.within;
        changed = true;
      }
    });
    this._waiting = keep;
    if (changed) this._write_sent();
  }

  /** Comments of the trial being recorded, as [{t, sample_index, text}]. */
  get_comments() { return this.recording ? this._comments.map((c) => ({ ...c })) : []; }

  /** Replace the comments of the trial being recorded (edit or delete). */
  set_comments(comments) {
    if (!this.recording) return;
    this._comments.length = 0;
    this._comments.push(...[...comments].sort((a, b) => a.t - b.t).map((c) => ({ ...c })));
  }

  /** Comment at the latest acquired sample. Returns its stream time (s). */
  add_comment(text) {
    const last = this.last_t;
    if (this.recording) {
      this.last_comment = { t: last - (this._t_offset || 0.0), sample_index: this.samples_written, text };
      this._comments.push({ ...this.last_comment });
    }
    return last;
  }

  _consume(chunk) {
    this.last_t = chunk.t[chunk.t.length - 1];
    this.last_index = chunk.start_index;
    if (!this.recording) return;
    if (this._t_offset === null) this._t_offset = chunk.t[0];
    this._chunks.push(chunk.data);
    if (!this.backend.hardware_timed) this._times.push(chunk.t.map((v) => v - this._t_offset));
    this.samples_written += chunk.t.length;
    const entry = store.trials.get(this.path);
    if (entry) entry.n = this.samples_written;
    this._line_up();
  }
}
