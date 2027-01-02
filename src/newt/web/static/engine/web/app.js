// The app's own parts, for every page (web/app.py; static/app.js is the page half): the
// session showing, the light/dark theme, and stopping any stimulus (Esc, or once no page is
// open).
//
// Not yet here: files. In the Python, File opens and saves .newt files and imports and
// exports .mat; here the trials are kept in this browser (store.js) and File says so.
import { ValueError, repr } from '../num.js';
import * as session from '../session.js';
import { basename, join, parent, read_settings, update_settings } from '../store.js';

export const GRACE = 2.5;                 // s with no page open before the outputs go to 0 V
export const THEMES = ['light', 'dark'];
const NO_FILES = "Opening, saving, importing and exporting files aren't in the JavaScript version yet: "
  + 'the trials you record are kept in this browser.';

export class App {
  constructor(data, live, recording, stimulator, trials = null, design = null) {
    this.data = data;
    this.live = live;
    this.recording = recording;
    this.stimulator = stimulator;
    this.trials = trials;               // Analysis's, once it's here
    this.design = design;               // Stimulus Design's, once it's here
    this.message = '';
    this.error = false;
    this.theme = String(read_settings().theme || '');
    this.watchers = 0;
    this._gone = 0;                     // counts the times the last page went
    this.topics = null;                 // the Help page's explanations (helptopics.json), once read
  }

  /** The session showing: Analysis's, else the one Record adds to. */
  folder() { return (this.trials && this.trials.folder) || this.recording.folder; }

  state() {
    const folder = this.folder();
    const in_unsaved = folder !== null && parent(folder) === join(this.data, 'unsaved');
    let name = 'Untitled session', kind = '', unsaved = false;
    if (folder !== null) {
      [name, kind] = in_unsaved ? ['Untitled session', 'unsaved'] : [basename(folder), 'folder'];
      unsaved = in_unsaved && session.is_session(folder);
    }
    return {
      name, kind, unsaved, folder: folder || '', file: '', recording: this.recording.busy,
      recent: [], theme: this.theme, native: false, data: this.data,
      message: this.message, error: this.error,
    };
  }

  /** The Help page's explanations: helptopics.py's (the one place they're kept), which
   * js.py hands over as engine/helptopics.json. */
  async help() {
    if (this.topics === null) {
      try {
        const r = await fetch(new URL('../helptopics.json', import.meta.url));
        this.topics = r.ok ? await r.json() : {};
      } catch (e) { this.topics = {}; }
    }
    return { topics: this.topics };
  }

  files() { throw new ValueError(NO_FILES); }

  // -- commands from the pages ------------------------------------------------------------
  command(c) {
    const cmd = c.cmd;
    if (cmd === 'stop') return { stopped: this.stop_all() };
    if (cmd === 'theme') {
      const theme = String(c.theme || '');
      this.theme = THEMES.includes(theme) ? theme : '';
      update_settings({ theme: this.theme });
      return {};
    }
    if (cmd === 'forget') { update_settings({ recent_files: [] }); return {}; }
    if (cmd === 'new') return this.new();
    if (['open', 'save', 'save_as', 'export'].includes(cmd)) throw new ValueError(NO_FILES);
    throw new ValueError(`Unknown command ${repr(cmd)}`);
  }

  _say(text, error = false) { this.message = text; this.error = error; }

  /** An empty session: the next trial recorded starts it. What was showing stays where it is. */
  new() {
    if (this.recording.busy) throw new ValueError('Stop recording first.');
    this.recording.new_session();
    if (this.trials) this.trials.clear();
    this._say('New session: press Record to start it.');
    return { opened: 'new' };
  }

  // -- keeping the outputs safe -----------------------------------------------------------
  /** Stop any stimulus: Stimulus Design's trials, Simple Stimulus's repeats, and what's being
   * sent; the outputs go to 0 V. True if anything was going. */
  stop_all(why = 'Stopped (Esc)') {
    const out = this.live.output;
    const going = Boolean((this.design && this.design.running) || this.stimulator.repeating || (out !== null && out.busy));
    if (going) {
      if (this.design) this.design.stop(why);
      this.stimulator.stop();
      this.stimulator._say(`${why}: the stimulus stopped and the outputs are at 0 V.`);
    }
    return going;
  }

  /** A page's /app/watch: held open while the page is, a byte every half second (write(bytes)).
   * Returns what to call when the page goes. */
  watch(write) {
    this.watchers += 1;
    const beat = () => write(new Uint8Array([46]).buffer);
    beat();
    const timer = setInterval(beat, 500);
    return () => {
      clearInterval(timer);
      this.watchers -= 1;
      if (this.watchers === 0) {
        const gone = ++this._gone;
        setTimeout(() => this._none_left(gone), GRACE * 1000);
      }
    };
  }

  _none_left(gone) {
    if (this.watchers || gone !== this._gone) return;       // a page came back (the next tab)
    this.stop_all('No Newt page was open');
    const out = this.live.output;
    if (out !== null) { try { out.zero(); } catch (e) { /* whatever was or wasn't going: 0 V */ } }
  }
}
