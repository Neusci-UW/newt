// Where the JavaScript engine keeps things, in place of the Python's files: the browser's
// own database (IndexedDB), under this site's address. Everything is also held in memory,
// so reading is immediate; writing goes to the database a moment later.
//
// - documents: plain data by path, as the Python keeps JSON files ("~/.newt/web.json" for
//   the settings, "<session>/trial_edits.json", "<session>/pages.json", …)
// - trials: one record per trial by path ("data/unsaved/session_…/trial_001.h5"): its
//   attributes (what the .h5 file's attributes hold, under the same names), its comments
//   and its samples (raw volts, a Float32Array per channel). The names end in .h5 as the
//   Python's files do, so a session reads the same in both; the samples are only brought
//   into memory when a trial is opened.
//
// With no database (a private window can refuse one), everything still works until the
// page is closed.

const DB = 'newt', VERSION = 1;

export const parent = (path) => path.slice(0, Math.max(0, path.lastIndexOf('/')));
export const basename = (path) => path.slice(path.lastIndexOf('/') + 1);
export const stem = (path) => basename(path).replace(/\.[^.]*$/, '');
export const join = (...bits) => bits.filter((b) => b !== '').join('/');

const wrap = (req) => new Promise((ok, no) => { req.onsuccess = () => ok(req.result); req.onerror = () => no(req.error); });

class Store {
  constructor() {
    this.db = null;
    this.docs = new Map();       // path -> plain data
    this.trials = new Map();     // path -> {attrs, comments, n, mtime, raw: [Float32Array]|null, t: Float64Array|null, has_t}
    this.problem = '';           // why nothing is being kept, if it isn't
  }

  /** Read what's kept (the documents, and each trial's attributes: not its samples). */
  async open() {
    if (typeof indexedDB === 'undefined') {
      this.problem = 'This browser has no database here, so nothing is kept once the page is closed.';
      return;
    }
    try {
      const req = indexedDB.open(DB, VERSION);
      req.onupgradeneeded = () => {
        for (const name of ['docs', 'meta', 'data']) {
          if (!req.result.objectStoreNames.contains(name)) req.result.createObjectStore(name);
        }
      };
      this.db = await wrap(req);
      const tx = this.db.transaction(['docs', 'meta'], 'readonly');
      const read = async (name, into) => {
        const os = tx.objectStore(name);
        const [keys, values] = await Promise.all([wrap(os.getAllKeys()), wrap(os.getAll())]);
        keys.forEach((k, i) => into.set(k, values[i]));
      };
      const metas = new Map();
      await Promise.all([read('docs', this.docs), read('meta', metas)]);
      for (const [path, m] of metas) this.trials.set(path, { ...m, raw: null, t: null });
    } catch (e) {
      this.db = null;
      this.problem = `Nothing is kept once the page is closed: the browser's database can't be used (${e && e.message || e}).`;
    }
  }

  _write(names, fn) {
    if (!this.db) return;
    try {
      const tx = this.db.transaction(names, 'readwrite');
      fn((name) => tx.objectStore(name));
      tx.onerror = tx.onabort = () => { this.problem = `Couldn't keep a change (${tx.error && tx.error.message}).`; };
    } catch (e) {
      this.problem = `Couldn't keep a change (${e && e.message || e}).`;
    }
  }

  // -- documents --------------------------------------------------------------------
  /** A copy of the document at `path`, or `otherwise` if there's none. */
  doc(path, otherwise = null) {
    return this.docs.has(path) ? structuredClone(this.docs.get(path)) : otherwise;
  }

  set_doc(path, value) {
    const v = structuredClone(value);
    this.docs.set(path, v);
    this._write(['docs'], (os) => os('docs').put(v, path));
  }

  delete_doc(path) {
    this.docs.delete(path);
    this._write(['docs'], (os) => os('docs').delete(path));
  }

  // -- trials -----------------------------------------------------------------------
  /** Keep a trial: {attrs, comments, raw: [Float32Array per channel], t: Float64Array|null}. */
  put_trial(path, rec) {
    const n = rec.raw.length ? rec.raw[0].length : 0;
    const entry = { attrs: rec.attrs, comments: rec.comments || [], n, mtime: Date.now(), has_t: Boolean(rec.t),
      raw: rec.raw, t: rec.t || null };
    this.trials.set(path, entry);
    this._save(path, entry, true);
    return entry;
  }

  /** A trial's attributes or comments changed (its samples didn't). */
  touch_trial(path) {
    const entry = this.trials.get(path);
    if (!entry) return;
    entry.rev = (entry.rev || 0) + 1;            // (what's worked out from the trial is worked out again)
    if (!entry.recording) this._save(path, entry, false);
  }

  _save(path, entry, with_data) {
    const { raw, t, recording, ...meta } = entry;
    this._write(with_data ? ['meta', 'data'] : ['meta'], (os) => {
      os('meta').put(meta, path);
      if (with_data) os('data').put({ raw, t }, path);
    });
  }

  delete_trial(path) {
    this.trials.delete(path);
    this._write(['meta', 'data'], (os) => { os('meta').delete(path); os('data').delete(path); });
  }

  /** A trial under another path (its samples go with it). */
  async move_trial(path, to) {
    const entry = await this.load(path);
    this.trials.delete(path);
    this.trials.set(to, entry);
    const { raw, t, recording, ...meta } = entry;
    this._write(['meta', 'data'], (os) => {
      os('meta').put(meta, to);
      os('data').put({ raw, t }, to);
      os('meta').delete(path);
      os('data').delete(path);
    });
  }

  /** A trial with its samples in memory (read from the database the first time). */
  async load(path) {
    const entry = this.trials.get(path);
    if (!entry) throw new Error(`${basename(path)} isn't there any more.`);
    if (entry.raw === null) {
      if (!this.db) throw new Error(`${basename(path)}'s samples can't be read.`);
      const got = await wrap(this.db.transaction(['data'], 'readonly').objectStore('data').get(path));
      if (!got) throw new Error(`${basename(path)}'s samples can't be read.`);
      entry.raw = got.raw;
      entry.t = got.t || null;
    }
    return entry;
  }

  /** Every trial path straight inside `folder`. */
  in_folder(folder) {
    const out = [];
    for (const path of this.trials.keys()) if (parent(path) === folder) out.push(path);
    return out;
  }

  /** Every folder that holds a trial. */
  folders() {
    return [...new Set([...this.trials.keys()].map(parent))];
  }
}

export const store = new Store();

// -- the settings (the Python's ~/.newt/web.json) -------------------------------------
const SETTINGS = '~/.newt/web.json';

export const read_settings = () => store.doc(SETTINGS, {});

/** Change some of the saved settings, keeping the rest. */
export function update_settings(changes) {
  store.set_doc(SETTINGS, { ...read_settings(), ...changes });
}
