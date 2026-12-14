/* Anonymous feedback card at the end of every lesson and guide.
 *
 * Each response goes to a Google Form, posted to its formResponse address (see
 * FEEDBACK.md in the Newt repo for how to build the form and fill in FORM below). Nothing that names
 * the student is sent: the page, the ratings, the two comments and whether it came
 * from the Newt app or a browser. Responses made offline wait in this computer's
 * localStorage and go the next time a page opens online.
 *
 * Three identical copies: lessons/feedback.js (the lessons repo, also served on the live
 * site), web/static/guides/feedback.js (the guides repo) and web/static/feedback.js. Change all three.
 */
(function () {
  'use strict';
  // The form's response address and each question's entry id (from the form's
  // "Get pre-filled link"). While url is empty the card saves responses here; they go
  // once it is set.
  const FORM = {
    url: '',            // https://docs.google.com/forms/d/e/<form id>/formResponse
    entry: {page: '', app: '', clarity: '', useful: '', difficulty: '', minutes: '', helped: '', confused: ''},
  };

  const QUEUE = 'newt-feedback-queue', SENT = 'newt-feedback-sent:';
  const me = document.currentScript;
  const kind = (me && me.dataset.kind) || 'lesson';
  const name = (location.pathname.split('/').pop() || 'index').replace(/\.html?$/, '');
  const page = kind + ':' + name;
  const MAXTEXT = 800;                    // a paragraph, not an essay

  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
  };

  function send(r) {
    if (!FORM.url || !navigator.onLine) return Promise.resolve(false);
    const body = new URLSearchParams();
    for (const [k, v] of Object.entries(r)) if (FORM.entry[k]) body.append('entry.' + FORM.entry[k], v);
    // Google sends no CORS headers, so the answer can't be read: reaching it counts as sent.
    return fetch(FORM.url, {method: 'POST', mode: 'no-cors', body}).then(() => true, () => false);
  }

  async function flush() {
    let q = store.get(QUEUE, []);
    while (q.length) {
      if (!await send(q[0])) return;
      q = store.get(QUEUE, []).slice(1);
      store.set(QUEUE, q);
    }
  }

  const css = `
.nfb{max-width:760px;margin:48px auto 32px;padding:18px 22px;background:var(--surface,#fff);color:var(--ink,#1c2220);
  border:1px solid var(--line,#d6dcd8);border-radius:10px;font-family:var(--font-body,sans-serif);font-size:15px}
.nfb h2{font-size:17px;font-weight:600;margin:0;border:0;padding:0}
.nfb .nfb-top{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap}
.nfb .nfb-note,.nfb .nfb-end{font-size:13px;color:var(--muted,#5b6662)}
.nfb .nfb-row{display:flex;align-items:center;gap:12px;margin:12px 0;flex-wrap:wrap}
.nfb .nfb-l{width:190px;color:var(--muted,#5b6662)}
.nfb .nfb-opts{display:flex;gap:6px;flex-wrap:wrap}
.nfb button{font:inherit;font-size:14px;min-width:38px;padding:5px 10px;border:1px solid var(--line,#d6dcd8);border-radius:6px;
  background:transparent;color:inherit;cursor:pointer}
.nfb button:hover{border-color:var(--accent,#0d6b7c)}
.nfb button[aria-pressed=true]{background:var(--accent,#0d6b7c);border-color:var(--accent,#0d6b7c);color:var(--surface,#fff)}
.nfb label{display:block;margin:14px 0 6px;color:var(--muted,#5b6662)}
.nfb textarea{width:100%;box-sizing:border-box;min-height:58px;font:inherit;font-size:14px;padding:7px 9px;resize:vertical;
  border:1px solid var(--line,#d6dcd8);border-radius:6px;background:var(--bg,#f3f4f1);color:inherit}
.nfb .nfb-foot{display:flex;justify-content:flex-end;align-items:center;gap:12px;margin-top:14px}
.nfb .nfb-msg.bad{color:var(--bad,#c0392b)}
.nfb .nfb-done{margin:10px 0 0}`;

  const SCALES = [
    ['clarity', 'How clear was it?', ['1', '2', '3', '4', '5'], '1 confusing · 5 very clear'],
    ['useful', 'How useful for the course?', ['1', '2', '3', '4', '5'], '1 not useful · 5 very useful'],
    ['difficulty', 'Difficulty', ['Too easy', 'About right', 'Too hard']],
    ['minutes', 'Time spent', ['<5 min', '5–15', '15–30', '30–60', '1–2 h', '2+ h']],
  ];
  const TEXTS = [['helped', 'What helped most?'], ['confused', 'What confused you, or what should change?']];

  function build() {
    const host = document.querySelector('.gmain') || document.querySelector('.wrap') || document.body;
    const st = document.createElement('style');
    st.textContent = css;
    document.head.appendChild(st);
    const box = document.createElement('section');
    box.className = 'nfb';
    box.setAttribute('aria-labelledby', 'nfb-title');
    const what = kind === 'guide' ? 'guide' : 'lesson';
    box.innerHTML = `<div class="nfb-top"><h2 id="nfb-title">How was this ${what}?</h2>
      <span class="nfb-note">Anonymous · about a minute</span></div><div class="nfb-body"></div>`;
    host.appendChild(box);
    const body = box.querySelector('.nfb-body');

    function form() {
      const pick = {};
      body.innerHTML = '';
      for (const [key, label, opts, ends] of SCALES) {
        const row = document.createElement('div');
        row.className = 'nfb-row';
        row.innerHTML = `<span class="nfb-l" id="nfb-${key}">${label}</span><span class="nfb-opts" role="group" aria-labelledby="nfb-${key}"></span>` +
          (ends ? `<span class="nfb-end">${ends}</span>` : '');
        const group = row.querySelector('.nfb-opts');
        for (const o of opts) {
          const b = document.createElement('button');
          b.type = 'button';
          b.textContent = o;
          b.setAttribute('aria-pressed', 'false');
          b.onclick = () => {
            const on = pick[key] !== o;
            group.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', 'false'));
            if (on) { pick[key] = o; b.setAttribute('aria-pressed', 'true'); } else delete pick[key];
            msg.textContent = ''; msg.classList.remove('bad');
          };
          group.appendChild(b);
        }
        body.appendChild(row);
      }
      const areas = {};
      for (const [key, label] of TEXTS) {
        const l = document.createElement('label');
        l.textContent = label;
        const t = document.createElement('textarea');
        t.maxLength = MAXTEXT;
        l.appendChild(t);
        body.appendChild(l);
        areas[key] = t;
      }
      const foot = document.createElement('div');
      foot.className = 'nfb-foot';
      foot.innerHTML = '<span class="nfb-msg nfb-note"></span><button type="button">Send feedback</button>';
      body.appendChild(foot);
      const msg = foot.querySelector('.nfb-msg');
      foot.querySelector('button').onclick = () => {
        const words = Object.fromEntries(Object.entries(areas).map(([k, t]) => [k, t.value.trim().slice(0, MAXTEXT)]));
        if (!Object.keys(pick).length && !words.helped && !words.confused) {
          msg.textContent = 'Pick a rating or write a comment first';
          msg.classList.add('bad');
          return;
        }
        const r = Object.assign({page, app: /QtWebEngine/.test(navigator.userAgent) ? 'newt' : 'web'}, pick, words);
        store.set(QUEUE, store.get(QUEUE, []).concat([r]));
        store.set(SENT + page, Date.now());
        flush();
        done();
      };
    }

    function done() {
      body.innerHTML = '<p class="nfb-done">Thanks, your feedback is in. <button type="button">Send more</button></p>';
      body.querySelector('button').onclick = form;
    }

    store.get(SENT + page, 0) ? done() : form();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build); else build();
  window.addEventListener('online', flush);
  flush();
})();
