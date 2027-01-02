// The JavaScript version's shell (../index.html): starts the engine (worker.js) and shows
// Newt's pages in a frame, so the engine keeps running from tab to tab. Each page's nav.js
// calls NewtEngine.adopt(window): from then on the page's fetch('/live/...'), '/stim/...',
// '/app/...' go to the engine, and answer as the Python server's do.
'use strict';
(function () {
  const frame = document.getElementById('page'), wait = document.getElementById('wait');
  const API = /^\/(live|stim|design|trials|spikes|network|lessons|charts|pad|fig|canvas|breadboard|app)\//;
  const STREAMS = ['/live/stream', '/app/watch'];
  const worker = new Worker('engine/worker.js', {type: 'module'});
  const calls = new Map();            // a call's id: {done(answer)} or, for a stream, {piece(bytes)}
  let next = 1;
  const engine = window.NewtEngine = {pages: [], missing: {}, theme: '', adopt};

  const failed = (why) => {
    frame.hidden = true;
    wait.hidden = false;
    wait.textContent = "Newt's JavaScript version couldn't start: " + why;
  };
  worker.onerror = (e) => failed(e.message || "the engine didn't load (see the console).");
  worker.onmessage = (e) => {
    const m = e.data;
    if (m.ready) { engine.pages = m.pages; engine.missing = m.missing || {}; setTheme(m.theme); return start(); }
    if (m.failed) return failed(m.failed);
    const c = calls.get(m.id);
    if (!c) return;
    if (m.piece) return c.piece(m.piece);
    calls.delete(m.id);
    c.done(m);
  };

  function setTheme(t) {
    engine.theme = t || '';
    if (t) document.documentElement.dataset.theme = t;
    else delete document.documentElement.dataset.theme;
  }

  // A file the engine made for the page (the setup, as a config file): to the downloads.
  function download(d) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([d.text], {type: d.type || 'text/plain'}));
    a.download = d.name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }

  function adopt(win) {
    if (engine.theme) win.document.documentElement.dataset.theme = engine.theme;      // as app.py's page()
    for (const sel of engine.missing[win.location.pathname.split('/').pop()] || []) {
      for (const el of win.document.querySelectorAll(sel)) { el.disabled = true; el.title = 'Not in the JavaScript version yet'; }
    }
    const real = win.fetch.bind(win);
    const mine = new Set();           // this page's streams, stopped when it goes
    const stop = (id) => { mine.delete(id); if (calls.delete(id)) worker.postMessage({close: id}); };
    win.fetch = (url, opts = {}) => {
      const path = typeof url === 'string' ? url : String((url && url.url) || url);
      if (!API.test(path)) return real(url, opts);
      const id = next++;
      if (STREAMS.includes(path)) {
        let ctl;
        const body = new win.ReadableStream({start(c) { ctl = c; }, cancel() { stop(id); }});
        calls.set(id, {piece(bytes) { try { ctl.enqueue(new win.Uint8Array(bytes)); } catch (e) { stop(id); } }});
        mine.add(id);
        worker.postMessage({id, stream: path});
        return Promise.resolve(new win.Response(body));
      }
      const body = typeof opts.body === 'string' ? opts.body : '';
      return new Promise((done) => {
        calls.set(id, {done(m) {
          if (m.download) download(m.download);
          if (path === '/app/cmd' && body.includes('"theme"')) { try { setTheme(JSON.parse(m.text).theme); } catch (e) { /* */ } }
          done(new win.Response(m.bytes || m.text, {status: m.status,
            headers: {'Content-Type': m.ctype || 'application/json'}}));
        }});
        worker.postMessage({id, method: (opts.method || 'GET').toUpperCase(), path, body});
      });
    };
    win.addEventListener('pagehide', () => { for (const id of [...mine]) stop(id); });
  }

  // The page showing is remembered after # (index.html#stimulator.html), so a reload comes back to it.
  function start() {
    const asked = location.hash.slice(1);
    const ok = /^[a-z-]+\.html(\?[\w=&.%-]*)?$/.test(asked) && engine.pages.includes(asked.split('?')[0]);
    frame.addEventListener('load', () => {
      let w;
      try { w = frame.contentWindow; void w.location.href; } catch (e) { return; }      // (another site)
      history.replaceState(null, '', '#' + w.location.pathname.split('/').pop() + w.location.search);
      document.title = w.document.title || 'Newt';
      w.focus();
    });
    wait.hidden = true;
    frame.hidden = false;
    frame.src = (ok ? asked : 'live.html') + '#k=js';
  }
})();
