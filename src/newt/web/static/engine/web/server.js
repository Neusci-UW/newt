// What the pages ask for, answered (web/server.py, with the same paths): the pages call
// fetch('/live/state'), fetch('/stim/cmd', ...) as they do under Python, and the shell page
// (index.html) hands those calls to this, in the engine's worker.
//
// handle(method, path, body) answers {status, text} (JSON), {status, bytes, ctype} (a packed
// trial) and, with a file for the page to download, {download: {name, text, type}}.
// stream(path, write) is /live/stream and /app/watch: write(ArrayBuffer) for every piece,
// and it returns what to call when the page has gone.
//
// PAGES are the tabs that work here so far; the rest of server.py's paths answer that they
// aren't in the JavaScript version yet.
import { COMMANDS as RECORD_COMMANDS } from './record.js';
import { COMMANDS as REVIEW_COMMANDS } from './review.js';
import { COMMANDS as RIG_COMMANDS } from './rig.js';

export const PAGES = ['live.html', 'stimulator.html', 'analysis.html', 'datapad.html', 'lessons.html', 'help.html'];
// On those pages, what leads to a part that isn't here yet (CSS selectors): the shell greys it.
export const MISSING = { 'stimulator.html': ['#sub button[data-t="design"]'] };

const PARTS = {
  fig: 'Single Plot', canvas: 'The Figure Canvas', design: 'Stimulus Design', network: 'The simulated network editor',
  breadboard: 'The Breadboard simulator', lessons: 'Saving lesson text' };
const missing = (path) => `${PARTS[path.split('/')[1]] || path} isn't in the JavaScript version yet.`;

export class Server {
  constructor({ live, stimulator, recording, app, trials, charts, pad }) {
    this.live = live;
    this.stimulator = stimulator;
    this.recording = recording;
    this.app = app;
    this.trials = trials;
    this.charts = charts;
    this.pad = pad;
  }

  async handle(method, path, body) {
    const q = path.indexOf('?');
    const query = new URLSearchParams(q < 0 ? '' : path.slice(q + 1));
    if (q >= 0) path = path.slice(0, q);
    const json = (d, status = 200, extra = {}) => ({ status, text: JSON.stringify(d), ...extra });
    if (method === 'GET') {
      try {
        if (path === '/live/state') return json(this.live.state());
        if (path === '/stim/state') return json(this.stimulator.state());
        if (path === '/app/state') return json(this.app.state());
        if (path === '/app/help') return json(await this.app.help());
        if (path === '/trials/state') return json(await this.trials.state());
        if (path === '/spikes/state') return json(await this.trials.spikes.state());
        if (path === '/charts/state') return json(await this.charts.state());
        if (path === '/pad/state') return json(await this.pad.state());
        if (path === '/app/files') return json(this.app.files(query.get('dir') || '', query.get('kind') || 'newt'));
      } catch (e) {
        return json({ problem: String(e.message || e) }, 400);
      }
      return json({ problem: missing(path) }, 404);
    }
    const state = { '/live/cmd': () => this.live.state(), '/stim/cmd': () => this.stimulator.state(),
      '/app/cmd': () => this.app.state(), '/live/review': () => ({}), '/live/video': () => ({}),
      '/trials/cmd': () => this.trials.state(), '/trials/preview': () => ({}), '/trials/calc': () => ({}),
      '/spikes/cmd': () => this.trials.spikes.state(), '/charts/cmd': () => this.charts.state(), '/charts/data': () => ({}),
      '/pad/cmd': () => this.pad.state(), '/pad/chart': () => ({}), '/pad/preview': () => ({}) }[path];
    if (!state) return json({ problem: missing(path) }, 404);
    try {
      const d = body ? JSON.parse(body) : {};
      let out = {};
      if (path === '/live/review') return { status: 200, bytes: this.live.review.frame(d), ctype: 'application/octet-stream' };
      if (path === '/live/video') return json({ problem: 'No video: the JavaScript version records none.' }, 404);
      if (path === '/live/cmd') out = (await this._live(d)) || {};
      else if (path === '/stim/cmd') await this.stimulator.command(d);
      else if (path === '/trials/preview') return { status: 200, ...(await this.trials.preview(d)) };
      else if (path === '/trials/calc') return json(this.trials.calc_check(d));
      else if (path === '/charts/data') {
        const got = await this.charts.data(d);
        return got.json ? json(got.json) : { status: 200, ...got };
      } else if (path === '/trials/cmd') await this.trials.command(d);
      else if (path === '/spikes/cmd') await this.trials.spikes.command(d);
      else if (path === '/charts/cmd') this.charts.command(d);
      else if (path === '/pad/preview') return { status: 200, ...(await this.pad.preview(d)) };
      else if (path === '/pad/chart') return json(await this.pad.chart(d));
      else if (path === '/pad/cmd') out = (await this.pad.command(d)) || {};
      else if (path === '/app/cmd') out = this.app.command(d) || {};
      const { download, ...rest } = out;
      return json({ ...(await state()), ...rest }, 200, download ? { download } : {});
    } catch (e) {                                            // shown on the page
      if (!(e instanceof Error) || e.name === 'TypeError' || e.name === 'ReferenceError') console.error(e);
      let now = {};
      try { now = await state(); } catch (e2) { console.error(e2); }
      return json({ ...now, problem: String(e.message || e) }, 400);
    }
  }

  async _live(d) {
    const cmd = d.cmd, live = this.live;
    if (cmd === 'run') await live.run(Boolean(d.on));
    else if (cmd === 'window') live.set_window(d.s);
    else if (cmd === 'cols') live.set_cols(d.n);
    else if (RECORD_COMMANDS.includes(cmd)) return this.recording.command(d);
    else if (RIG_COMMANDS.includes(cmd)) return live.rig.command(d);
    else if (REVIEW_COMMANDS.includes(cmd)) return live.review.command(d);
    return {};                                               // ("lag": the page's numbers, which Python prints)
  }

  stream(path, write) {
    if (path === '/app/watch') return this.app.watch(write);
    // /live/stream: [u32 length][frame] for every frame, as the Python writes them
    return this.live.listen((frame) => {
      const out = new Uint8Array(4 + frame.byteLength);
      new DataView(out.buffer).setUint32(0, frame.byteLength, true);
      out.set(new Uint8Array(frame), 4);
      write(out.buffer);
    });
  }
}
