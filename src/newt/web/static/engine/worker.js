// The JavaScript engine: what `python -m newt.web` is to the pages under Python, in a worker
// of the shell page (../index.html), off the pages' thread so drawing never waits on it.
//
// From the shell: {id, method, path, body} (a page's fetch), {id, stream: path} (a page's
// never-ending /live/stream or /app/watch), {close: id} (that page went).
// To the shell: {ready, pages, missing, theme} once (or {failed}); {id, status, text | bytes, ctype, download};
// {id, piece} for every piece of a stream.
import * as session from './session.js';
import { read_settings, store } from './store.js';
import { App } from './web/app.js';
import { Charts } from './web/charts.js';
import { Live } from './web/live.js';
import { Pad } from './web/pad.js';
import { Recording } from './web/record.js';
import { MISSING, PAGES, Server } from './web/server.js';
import { Stimulator } from './web/stimulator.js';
import { Trials } from './web/trials.js';

const DATA = 'data';                      // where sessions are kept (store.js), as the Python's data folder
let server = null;
const streams = new Map();                // a stream's id: what stops it

async function boot() {
  await store.open();
  const live = new Live();
  const stimulator = new Stimulator(live);
  const recording = new Recording(live, stimulator, DATA);
  const trials = new Trials(DATA);
  const charts = new Charts(trials);
  const pad = new Pad(trials);
  recording.on_saved = (folder) => { trials.added(folder).catch((err) => console.error(err)); };       // a new trial shows on Analysis
  trials.busy_path = () => (recording.rec.recording ? recording.rec.path : null);                      // never deleted
  const app = new App(DATA, live, recording, stimulator, trials);
  server = new Server({ live, stimulator, recording, app, trials, charts, pad });
  self.newt = { live, stimulator, recording, app, trials, charts, pad, store };        // (for looking at in the debugger)
  // Reloading the page starts the engine again: Analysis opens the session it had (else Record's)
  const first = [read_settings().analysis_folder, recording.folder].find((f) => f && session.is_session(f));
  if (first) trials.open(first).catch((err) => console.error(err));
  // The NI DAQ, where Newt was started with its bridge (--daq): looked for without holding the pages up
  live.rig.restore().catch((err) => console.error(err));
  postMessage({ ready: true, pages: PAGES, missing: MISSING, theme: app.theme });
}

self.onmessage = async (e) => {
  const m = e.data;
  if (m.close !== undefined) {
    const stop = streams.get(m.close);
    streams.delete(m.close);
    if (stop) stop();
  } else if (m.stream) {
    streams.set(m.id, server.stream(m.stream, (piece) => postMessage({ id: m.id, piece }, [piece])));
  } else {
    let out;
    try {
      out = await server.handle(m.method, m.path, m.body);
    } catch (err) {
      console.error(err);
      out = { status: 500, text: JSON.stringify({ problem: String(err && err.message || err) }) };
    }
    postMessage({ id: m.id, ...out }, out.bytes ? [out.bytes] : []);
  }
};

const ready = boot();
ready.catch((err) => { console.error(err); postMessage({ failed: String(err && err.message || err) }); });
