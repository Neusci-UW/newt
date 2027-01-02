// One place that reads recorded trials for Analysis (trialstore.py): a trial's samples are
// read from the browser's database once, and what's worked out from a trial (memo: its
// stimulus, its filtered channels) is kept until the trial changes. Comments and colors you
// change are put over the trial on every read (trialfile.with_edits).
import { store } from './store.js';
import * as trialfile from './trialfile.js';

export const DEFAULT_BUDGET = 1_000_000_000;      // bytes of trial data kept in memory

export class TrialStore {
  constructor(budget = DEFAULT_BUDGET) {
    this.budget = budget;
    this._data = new Map();         // path: [stamp, trial, bytes], least recently used first
    this._memo = new Map();         // path: Map(key: [stamp, value])
    this.used = 0;
  }

  /** What changes when a trial does: when it was kept, its length, and its attributes' count of changes. */
  static _stamp(path) {
    const e = store.trials.get(path);
    if (!e) throw new Error(`${path.split('/').pop()} isn't there any more.`);
    return `${e.mtime}:${e.n}:${e.rev || 0}`;
  }

  /** trialfile.read_trial(path): the trial from memory when it hasn't changed, with the edits
   * kept beside it (comments, colors) put over it each time. */
  async read(path) { return trialfile.with_edits(path, await this._read(path)); }

  async _read(path) {
    const stamp = TrialStore._stamp(path), hit = this._data.get(path);
    if (hit && hit[0] === stamp) {
      this._data.delete(path);
      this._data.set(path, hit);
      return hit[1];
    }
    if (hit) this.used -= hit[2];
    const trial = await trialfile.read_file(path);
    const e = store.trials.get(path);
    if (e && !e.recording && store.db) { e.raw = null; e.t = null; }       // (the database has them: one copy here is enough)
    const size = trial.data.reduce((s, row) => s + row.byteLength, 0) + trial.t.byteLength;
    this._data.set(path, [stamp, trial, size]);
    this.used += size;
    while (this.used > this.budget && this._data.size > 1) {
      const [first, [, , n]] = this._data.entries().next().value;
      this._data.delete(first);
      this.used -= n;
    }
    return trial;
  }

  /** trialfile.trial_info(path): the small facts (duration, channels...). */
  info(path) { return trialfile.trial_info(path); }

  /** make(), remembered for (path, key) until the trial changes. key: a string. */
  memo(path, key, make) {
    const stamp = TrialStore._stamp(path);
    let mine = this._memo.get(path);
    if (!mine) this._memo.set(path, mine = new Map());
    let hit = mine.get(key);
    if (!hit || hit[0] !== stamp) mine.set(key, hit = [stamp, make()]);
    return hit[1];
  }

  /** Whether memo(path, key, ...) would have its value already. */
  has_memo(path, key) {
    const hit = this._memo.get(path)?.get(key);
    return Boolean(hit) && hit[0] === TrialStore._stamp(path);
  }

  /** Drop what's kept for one trial, or everything. */
  forget(path = null) {
    if (path === null) { this._data.clear(); this._memo.clear(); this.used = 0; return; }
    const hit = this._data.get(path);
    if (hit) { this.used -= hit[2]; this._data.delete(path); }
    this._memo.delete(path);
  }
}
