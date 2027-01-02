// Record's review (web/review.py): a session's trials, one at a time, each whole at first,
// with its calculated channels (worked out on the whole trial: filters forwards and
// backwards, no delay) and its comments (edit, delete, add one at a time). Back to Live
// leaves the session as it was: the next trial still goes where Record says. Acquiring
// carries on meanwhile; the trial being recorded isn't shown.
//
// Comments typed while recording can be changed too (the trial being recorded's: in the
// trial); a recorded trial's are kept beside it, in trial_edits.json.
import * as colors from '../colors.js';
import * as dsp from '../dsp.js';
import { ValueError, searchsorted } from '../num.js';
import * as session from '../session.js';
import { basename, parent, stem, store } from '../store.js';
import * as trialfile from '../trialfile.js';
import { envelope, pack } from './live.js';
import { session_name } from './record.js';

export const COMMANDS = ['review_open', 'review_show', 'review_close', 'comment_add', 'comment_set', 'comment_delete'];

export class Review {
  constructor(live) {
    this.live = live;
    this.active = false;
    this.folder = null;
    this.trials = [];
    this.hidden = new Set();         // trials left out of Analysis (split into others)
    this.i = -1;
    this.blk = null;                 // the trial shown (trialfile.read_trial)
    this.calc = [];                  // its calculated channels: [Calculation, y or null, problem]
    this.comments = [];              // its comments: [{t, sample_index, text}]
    this.info = {};
  }

  // -- commands from the page -------------------------------------------------------
  async command(c) {
    const cmd = c.cmd;
    if (cmd === 'review_open') {
      await this.open(c.folder || null, c.i ?? null);
    } else if (cmd === 'review_show') {
      if (!this.active) throw new ValueError('Not reviewing: press Review first.');
      await this.show(Math.trunc(c.i));
    } else if (cmd === 'review_close') {
      this.active = false;
      this.blk = null;
      this.calc = [];
    } else if (['comment_add', 'comment_set', 'comment_delete'].includes(cmd)) {
      this._comment(cmd, c);
    }
    return {};
  }

  /** Review a session's trials (the one Record adds to, if no folder is given). */
  async open(folder, i = null) {
    const rec = this.live.recording;
    folder = folder || (rec !== null ? rec.folder : null);
    if (!folder) throw new ValueError('No trials yet: record one first, or pick a session.');
    let trials = session.list_trials(folder);
    if (rec !== null && rec.rec.recording) trials = trials.filter((b) => b !== rec.rec.path);     // (being recorded)
    if (!trials.length) throw new ValueError(`No trials in ${basename(folder)} yet.`);
    this.folder = folder;
    this.trials = trials;
    this.hidden = new Set((store.docs.get(`${folder}/pages.json`) || {}).hidden_trials || []);
    this.active = true;
    await this.show(i === null ? trials.length - 1 : Math.trunc(i));
  }

  async show(i) {
    i = Math.max(0, Math.min(this.trials.length - 1, i));
    const path = this.trials[i];
    const blk = await trialfile.read_trial(path);
    const names = blk.channel_names, fs = blk.sample_rate;
    const chain = new dsp.Chain(this.live.cfg.calculations, names, fs);
    const ys = chain.calcs.length ? chain.offline(Object.fromEntries(names.map((n, k) => [n, blk.data[k]])), fs) : [];
    this.calc = chain.calcs.map((c, k) => [c, ys[k], chain.problems[k]]);
    this.blk = blk;
    this.i = i;
    this.comments = trialfile.read_comments(path);
    try { this.info = trialfile.trial_info(path); } catch (e) { this.info = {}; }
  }

  // -- comments -----------------------------------------------------------------------
  /** Change a comment: the live trial's (c.live: the one being recorded) or the reviewed one's. */
  _comment(cmd, c) {
    const rec = this.live.recording;
    if (c.live) {
      if (rec === null || !rec.rec.recording) throw new ValueError('No trial is being recorded.');
      const comments = Review._changed(cmd, c, rec.rec.get_comments(), this.live.backend.actual_rate);
      rec.rec.set_comments(comments);
      rec.comments = [...comments].sort((a, b) => a.t - b.t).map((x) => [Number(x.t), String(x.text)]);
      return;
    }
    if (!this.active || this.blk === null) throw new ValueError('Not reviewing a trial.');
    const comments = Review._changed(cmd, c, this.comments.map((x) => ({ ...x })), this.blk.sample_rate);
    const path = this.trials[this.i];
    trialfile.write_comments(path, comments);
    this.comments = trialfile.read_comments(path);
    if (rec !== null) rec._saved(parent(path));             // Analysis shows it
  }

  static _changed(cmd, c, comments, fs) {
    comments = [...comments].sort((a, b) => a.t - b.t);
    const text = String(c.text ?? '').trim();
    if (cmd === 'comment_add') {
      if (!text) throw new ValueError('Type the comment first.');
      const t = Math.max(0.0, Number(c.t));
      return [...comments, { t, sample_index: Math.round(t * fs), text }];
    }
    const row = Math.trunc(c.row);
    if (!(row >= 0 && row < comments.length)) throw new ValueError("That comment isn't there any more.");
    if (cmd === 'comment_delete') return comments.filter((_, j) => j !== row);
    if (!text) throw new ValueError("A comment can't be empty: delete it instead.");
    comments[row] = { ...comments[row], text };
    return comments;
  }

  // -- what the page draws --------------------------------------------------------------
  /** The reviewed trial from x0 to x1 (s), shrunk to `cols` screen columns, packed as a live
   * frame is (live.pack), channels then calculated channels. */
  frame(d) {
    const t0 = performance.now();
    const blk = this.blk;
    if (blk === null) throw new ValueError('Not reviewing a trial.');
    const t = blk.t;
    const x0 = Number(d.x0 ?? 0.0), x1 = Number(d.x1 ?? blk.duration_s);
    const cols = Math.max(50, Math.min(4000, Math.trunc(d.cols ?? 1200)));
    const a = Math.max(0, searchsorted(t, x0) - 1);
    const b = Math.min(t.length, searchsorted(t, x1, 'right') + 1);
    const rows = blk.data.map((row) => row.subarray(a, b));
    for (const [, y] of this.calc) rows.push(y === null ? new Float32Array(b - a).fill(NaN) : y.subarray(a, b));
    const { x, ys } = envelope(t.subarray(a, b), rows, cols);
    return pack(0.0, x1, x1 - x0, performance.now() - t0, x, ys.map(() => NaN), ys);
  }

  state() {
    if (!this.active || this.blk === null) return { active: false };
    const blk = this.blk, rec = this.live.recording, n = blk.channel_names.length;
    const shown = (col) => ({ light: colors.display_color(col, 'light'), dark: colors.display_color(col, 'dark') });
    const chans = blk.channel_names.map((name, k) => ({ name, units: blk.units[k], ...shown(blk.colors[k]) }));
    this.calc.forEach(([c, , why], k) => chans.push({ name: c.name, units: c.unit, calc: true, problem: why,
      formula: c.formula, ...shown(colors.PALETTE[(n + k) % colors.PALETTE.length]) }));
    return {
      active: true, folder: this.folder, session: session_name(this.folder, rec !== null ? rec.data : parent(this.folder)),
      i: this.i, trials: this.trials.map((b) => ({ stem: stem(b), hidden: this.hidden.has(stem(b)) })),
      channels: chans, duration: blk.duration_s, fs: blk.sample_rate,
      comments: this.comments.map((c) => [Math.round(Number(c.t) * 1e4) / 1e4, String(c.text)]),
      label: this.info.label ?? '', start: this.info.start_time ?? '',
      stimuli: (blk.stimuli || []).length,
      video: null,
    };
  }
}
