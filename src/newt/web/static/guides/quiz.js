/* The quiz that ends a guide ("Check yourself"), and its two ways of changing it.

   Read     answer it. The guide is done once every question is right: window.GuideQuiz says so
            to Newt, which gives the guide's quest points then. Right answers are kept in this
            browser's storage.
   Suggest  anyone: propose a change to a question, or a new one. It goes to the instructor, not
            into the quiz.
   Edit     the Instructor account: change the quiz, take or turn down suggestions, Save it on
            this computer, Publish it to the live site.
   Newt's guide drawer switches between them (GuideQuiz.setMode); quizzes.py does the saving and
   talks to GitHub, through Qt's web channel.

   A guide's quiz is lessons/quizzes/<guide>.json: read from the live lessons site while Newt reads
   the lessons live (or in a plain browser), else from Newt's copy. Its text has a small markup and
   never HTML: R_s for a subscript, 10^11 for a superscript, **Start** for a control's name,
   `mean(Vm, B)` for a recipe. Load this before guide.js, which lists "Check yourself" among the
   page's sections. */
'use strict';
(function () {
  const here = location.pathname.split('/').pop() || 'index.html';
  const main = document.querySelector('.gmain');
  if (!main || here === 'index.html') return;
  const NAME = here.replace(/\.html$/, '');
  const LIVE = 'https://neusci-uw.github.io/lessons/quizzes/';

  // ---------- small helpers ----------
  const mk = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const fmt = s => String(s ?? '').split('`').map((part, i) => i % 2 ? `<code>${esc(part)}</code>`
    : esc(part).replace(/\*\*(.+?)\*\*/g, '<span class="ui">$1</span>')
      .replace(/_([A-Za-z0-9∞]+)/g, '<sub>$1</sub>').replace(/\^(−?-?[0-9]+)/g, '<sup>$1</sup>')).join('');
  const clone = x => JSON.parse(JSON.stringify(x));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  // "1,234.5", "0,3", "−2", "2×10^3"
  const num = s => {
    s = String(s ?? '').trim().replace(/[−–]/g, '-').replace(/\s/g, '');
    s = /^-?\d{1,3}(,\d{3})+(\.\d+)?/.test(s) ? s.replace(/,/g, '') : s.replace(',', '.');
    return parseFloat(s.replace(/×10\^?/, 'e'));
  };
  const read = k => { try { return JSON.parse(localStorage.getItem(k) || '{}') || {}; } catch (e) { return {}; } };
  const keep = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private window */ } };
  const sections = () => [...main.querySelectorAll('h2[id], h3[id]')].filter(h => h.id !== 'check').map(h => [h.id, h.textContent.trim()]);
  const sectionName = id => (id && id !== 'check' && document.getElementById(id)?.textContent.trim()) || '';

  // ---------- Newt (Qt's web channel), when there is one ----------
  window.__newtBridge = window.__newtBridge || new Promise(res => {
    if (!window.qt || !window.QWebChannel) return res(null);
    try { new window.QWebChannel(window.qt.webChannelTransport, ch => res(ch.objects.argusLessons || null)); } catch (e) { res(null); }
  });
  const call = (slot, ...args) => window.__newtBridge.then(b => new Promise(res => (b && b[slot] ? b[slot](...args, res) : res(''))));
  const pending = new Map();
  let seq = 0, hooked = false;
  const ask = (slot, ...args) => window.__newtBridge.then(b => new Promise(res => {   // a call that goes to GitHub
    if (!b || !b[slot]) return res({ error: 'This needs Newt.' });
    if (!hooked) {
      hooked = true;
      b.quizReply.connect((tag, text) => { const r = pending.get(tag); if (r) { pending.delete(tag); try { r(JSON.parse(text)); } catch (e) { r({ error: String(e) }); } } });
    }
    const tag = 'q' + (++seq);
    pending.set(tag, res);
    b[slot](...args, tag);
  }));

  // ---------- state ----------
  const GOT = 'newt.guide.quiz.' + here, MINE = 'newt.guide.suggested.' + here;
  let got = read(GOT);                  // question id -> {pick} or {value}: answers that were right
  let mine = read(MINE);                // this person's suggestions: key -> {qid, n, base, change, why, at}
  let info = { role: 'reader', mode: 'read', user: '', suggest: false, live: true };
  let live = null, local = null;        // the quiz on the live site, and in Newt's copy
  let quiz = { questions: [] };         // what students answer
  let mode = 'read', sel = null, draft = null;
  let work = null, dirty = false;       // Edit: the quiz being changed, and whether it differs from what was saved
  let sugg = null, accepted = new Map(), note = '', noteBad = false, askToken = false;

  const isRight = (q, a) => !!a && (q.a ? a.pick === q.a[q.ok] : Math.abs(num(a.value) - q.num) <= q.tol);
  const right = () => quiz.questions.filter(q => isRight(q, got[q.id])).length;
  window.GuideQuiz = {
    get total() { return quiz.questions.length; },
    get right() { return right(); },
    get done() { return quiz.questions.length > 0 && right() === quiz.questions.length; },
    setMode(m) { enter(m); },
  };

  // ---------- the section, at once, so guide.js lists it ----------
  const bar = mk('div', 'qz-bar');
  bar.hidden = true;
  main.prepend(bar);
  const head = mk('h2', '', 'Check yourself');
  head.id = 'check';
  const status = mk('p', 'qz-status', 'Loading the quiz…');
  const box = mk('div', 'qz');
  main.append(head, status, box);

  async function load() {
    const b = await window.__newtBridge;
    if (b) { try { Object.assign(info, JSON.parse(await call('quizSource', NAME))); } catch (e) { /* not Newt's guide drawer */ } }
    local = info.local || null;
    if (info.live || !b) {
      try { const r = await fetch(LIVE + NAME + '.json', { cache: 'no-store' }); if (r.ok) live = await r.json(); } catch (e) { live = null; }
      if (!live?.questions?.length) live = null;
    }
    quiz = live || local || { questions: [] };
    if (info.role === 'instructor') loadSuggestions();
    enter(info.mode || 'read');
  }

  function enter(m) {
    if (m === 'edit' && info.role !== 'instructor') m = 'read';
    mode = m; sel = null; draft = null; askToken = false; note = ''; noteBad = false;
    if (m === 'edit' && !work) work = clone(local || quiz);
    if (m === 'edit' && sugg === null) loadSuggestions();
    render();
  }

  function render() {
    box.innerHTML = '';
    if (mode === 'read') return renderRead();
    if (mode === 'suggest') return renderSuggest();
    renderEdit();
  }

  // ---------- Read ----------
  function say() {
    const n = right(), t = quiz.questions.length;
    status.className = 'qz-status';
    status.innerHTML = !t ? 'This guide’s quiz couldn’t be loaded. Check the connection, then open the guide again.'
      : n === t ? `<b>✓ All ${t} right.</b> This guide is done.`
      : `Get every question right to finish this guide${n ? ` (${n} of ${t} so far)` : ''}.`;
  }
  const seeLink = id => sectionName(id) ? `Read <a href="#${id}">${esc(sectionName(id))}</a> again, then try once more.` : 'Read the guide again, then try once more.';

  function renderRead() {
    bar.hidden = true;
    quiz.questions.forEach((q, i) => box.append(answerCard(q, i)));
    say();
  }

  function answerCard(q, i) {
    const c = mk('div', 'qz-card');
    c.innerHTML = `<p class="qz-h">Question ${i + 1}</p><p class="qz-q">${fmt(q.q)}</p>`;
    const fb = mk('p', 'qz-fb');
    const verdict = (ok, rec) => {
      fb.innerHTML = ok ? `<b class="ok">Right.</b> ${fmt(q.why)}` : `<b class="no">Not quite.</b> ${seeLink(q.see)}`;
      if (!ok) return;
      c.classList.add('done');
      c.querySelectorAll('button, input').forEach(e => { e.disabled = true; });
      if (rec) { got[q.id] = rec; keep(GOT, got); say(); }
    };
    if (q.a) {
      const opts = mk('div', 'qz-opts');
      const order = q.a.map((_, k) => k);         // a new order each time: the place gives nothing away
      for (let j = order.length - 1; j > 0; j--) { const r = Math.floor(Math.random() * (j + 1)); [order[j], order[r]] = [order[r], order[j]]; }
      order.forEach(k => {
        const b = mk('button', '', fmt(q.a[k]));
        b.type = 'button';
        b.addEventListener('click', () => {
          [...opts.children].forEach(o => o.classList.remove('ok', 'no'));
          b.classList.add(k === q.ok ? 'ok' : 'no');
          verdict(k === q.ok, { pick: q.a[k] });
        });
        if (k === q.ok) b.dataset.right = '';
        opts.append(b);
      });
      c.append(opts);
      if (isRight(q, got[q.id])) { opts.querySelector('[data-right]').classList.add('ok'); verdict(true); }
    } else {
      const row = mk('div', 'qz-row', `<input type="text" inputmode="decimal" aria-label="Your answer">${q.unit ? `<span>${esc(q.unit)}</span>` : ''}<button type="button">Check</button>`);
      const inp = row.querySelector('input');
      const check = () => {
        const v = num(inp.value);
        if (!isFinite(v)) { fb.innerHTML = 'Type a number first.'; return; }
        verdict(Math.abs(v - q.num) <= q.tol, { value: inp.value });
      };
      inp.addEventListener('keydown', e => { if (e.key === 'Enter') check(); });
      row.querySelector('button').addEventListener('click', check);
      c.append(row);
      if (isRight(q, got[q.id])) { inp.value = got[q.id].value; verdict(true); }
    }
    c.append(fb);
    return c;
  }

  // ---------- a question as the editors see it ----------
  const visible = q => q ? (q.a ? { q: q.q, a: q.a.slice() } : { q: q.q, unit: q.unit || '' }) : null;

  // word by word: what was taken out, and what was put in
  function diff(a, b) {
    const A = String(a ?? '').split(/(\s+)/), B = String(b ?? '').split(/(\s+)/);
    const n = A.length, m = B.length, L = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0, out = '';
    while (i < n && j < m) {
      if (A[i] === B[j]) { out += fmt(A[i]); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) out += `<del>${fmt(A[i++])}</del>`;
      else out += `<ins>${fmt(B[j++])}</ins>`;
    }
    while (i < n) out += `<del>${fmt(A[i++])}</del>`;
    while (j < m) out += `<ins>${fmt(B[j++])}</ins>`;
    return out;
  }
  function changeHtml(base, change) {
    if (!base) {                         // a new question: all of it is new
      return `<div><ins>${fmt(change.q)}</ins></div>` + (change.a || []).map((t, k) => `<div class="qz-dopt">${k === change.ok ? '✓ ' : ''}<ins>${fmt(t)}</ins></div>`).join('')
        + (change.num != null ? `<div class="qz-dopt">Answer <ins>${esc(change.num)} ${esc(change.unit || '')}</ins></div>` : '');
    }
    let out = base.q !== change.q ? `<div>${diff(base.q, change.q)}</div>` : '';
    const a = base.a || [], b = change.a || [];
    for (let k = 0; k < Math.max(a.length, b.length); k++) {
      if (a[k] === b[k]) continue;
      out += `<div class="qz-dopt">Option ${k + 1}: ${a[k] == null ? `<ins>${fmt(b[k])}</ins>` : b[k] == null ? `<del>${fmt(a[k])}</del>` : diff(a[k], b[k])}</div>`;
    }
    if ((base.unit || '') !== (change.unit || '')) out += `<div class="qz-dopt">Unit: ${diff(base.unit, change.unit)}</div>`;
    return out || '<div class="qz-dopt">No change</div>';
  }

  function plainCard(q, i) {
    const c = mk('div', 'qz-card qz-pick');
    const tools = mode === 'edit' ? '<span class="qz-tools"><button type="button" class="qz-x" data-up title="Move up">↑</button><button type="button" class="qz-x" data-down title="Move down">↓</button><button type="button" class="qz-x" data-del title="Delete question">🗑</button></span>'
      : Object.values(mine).some(s => s.qid === q.id) ? '<span class="qz-mine">✎ suggested</span>' : '';
    const opts = q.a ? `<div class="qz-opts">${q.a.map((t, k) => `<span class="${mode === 'edit' && k === q.ok ? 'ok' : ''}">${fmt(t)}</span>`).join('')}</div>`
      : `<div class="qz-opts"><span class="qz-num">${mode === 'edit' ? `${esc(q.num)} ± ${esc(q.tol)}` : '…'} ${esc(q.unit || '')}</span></div>`;
    c.innerHTML = `<p class="qz-h">Question ${i + 1}${tools}</p><p class="qz-q">${q.q ? fmt(q.q) : '<i>No question yet</i>'}</p>${opts}`;
    c.addEventListener('click', e => {
      if (e.target.closest('.qz-sugg, .qz-tools')) return;
      sel = q.id; draft = null; render();
      box.querySelector('.qz-form')?.scrollIntoView({ block: 'nearest' });
    });
    return c;
  }

  function addButton(text, act) {
    const b = mk('button', 'qz-add', text);
    b.type = 'button';
    b.addEventListener('click', act);
    return b;
  }

  function showBar(cls, html) {
    bar.hidden = false;
    bar.className = 'qz-bar ' + cls;
    bar.innerHTML = html;
  }

  // the options of a form: one row each, with the right one marked where the editor may see it
  function optionRows(f, d, marks) {
    const wrap = mk('div', '', `<label class="qz-f">Options${marks ? ' · the round button marks the right one' : ''}</label>`);
    const rows = mk('div', 'qz-orows');
    const draw = () => {
      rows.innerHTML = '';
      d.a.forEach((t, k) => {
        const r = mk('div', 'qz-orow' + (marks && k === d.ok ? ' right' : ''));
        if (marks) {
          const radio = mk('input');
          radio.type = 'radio'; radio.name = 'ok-' + f; radio.checked = k === d.ok; radio.title = 'The right answer';
          radio.addEventListener('change', () => { d.ok = k; changed(); draw(); });
          r.append(radio);
        }
        const inp = mk('input');
        inp.type = 'text'; inp.value = t;
        inp.addEventListener('input', () => { d.a[k] = inp.value; changed(); });
        const x = mk('button', 'qz-x', '×');
        x.type = 'button'; x.title = 'Remove option';
        x.addEventListener('click', () => {
          d.a.splice(k, 1);
          if (marks) d.ok = d.ok === k ? -1 : d.ok > k ? d.ok - 1 : d.ok;
          changed(); draw();
        });
        r.append(inp, x);
        rows.append(r);
      });
    };
    draw();
    wrap.append(rows, addButtonLink('+ Add option', () => { d.a.push(''); changed(); draw(); rows.lastChild.querySelector('input[type=text]').focus(); }));
    return wrap;
  }
  const addButtonLink = (text, act) => { const b = mk('button', 'qz-link', text); b.type = 'button'; b.addEventListener('click', act); return b; };
  function field(label, el, hint) {
    const w = mk('div', '', `<label class="qz-f">${label}</label>`);
    w.append(el);
    if (hint) w.append(mk('p', 'qz-hint', hint));
    return w;
  }
  function textarea(value, set, rows = 2) {
    const t = mk('textarea');
    t.rows = rows; t.value = value ?? '';
    t.addEventListener('input', () => { set(t.value); changed(); });
    return t;
  }
  function input(value, set, cls = '') {
    const t = mk('input', cls);
    t.type = 'text'; t.value = value ?? '';
    t.addEventListener('input', () => { set(t.value); changed(); });
    return t;
  }
  const MARKUP = 'R_s shows as R<sub>s</sub>, 10^11 as 10<sup>11</sup>, **Start** as <span class="ui">Start</span>, `mean(Vm, B)` as <code>mean(Vm, B)</code>.';
  let changed = () => {};

  // ---------- Suggest ----------
  function renderSuggest() {
    showBar('suggest', '<span>Suggesting: click a question to suggest a change, or suggest a new one at the end. It goes to the instructor; the quiz changes only if they take it.</span>'
      + (info.suggest ? '' : '<span class="qz-note bad">Suggestions aren’t set up in this copy of Newt yet.</span>'));
    status.textContent = note; status.className = 'qz-status' + (noteBad ? ' bad' : '');
    changed = () => {};
    quiz.questions.forEach((q, i) => box.append(sel === q.id ? suggestForm(q, i) : withMine(plainCard(q, i), q.id)));
    if (sel === 'new') box.append(suggestForm(null, quiz.questions.length));
    else box.append(addButton('+ Suggest a question', () => { sel = 'new'; draft = null; render(); }));
  }
  function withMine(card, qid) {
    for (const s of Object.values(mine).filter(s => s.qid === qid))
      card.append(mk('div', 'qz-sugg', `<p class="qz-by">Your suggestion<span> · sent ${esc(new Date(s.at).toLocaleDateString())}</span></p>${changeHtml(s.base, s.change)}${s.why ? `<p class="qz-why">“${esc(s.why)}”</p>` : ''}`));
    return card;
  }
  function suggestForm(q, i) {
    if (!draft) draft = q ? Object.assign(visible(q), { why: '' }) : { q: '', a: ['', ''], ok: -1, why: '', kind: 'mc' };
    const d = draft;
    const c = mk('div', 'qz-card qz-editing s');
    c.append(mk('p', 'qz-h', q ? `Suggest a change to question ${i + 1}` : 'Suggest a new question'));
    const f = mk('div', 'qz-form');
    if (!q) {
      const seg = mk('div', 'qz-seg', `<button type="button" class="${d.kind === 'mc' ? 'on' : ''}">Multiple choice</button><button type="button" class="${d.kind === 'num' ? 'on' : ''}">Number</button>`);
      seg.children[0].addEventListener('click', () => { d.kind = 'mc'; d.a = d.a || ['', '']; render(); });
      seg.children[1].addEventListener('click', () => { d.kind = 'num'; render(); });
      f.append(seg);
    }
    f.append(field('Question', textarea(d.q, v => { d.q = v; }, 3), MARKUP));
    if (q ? q.a : d.kind === 'mc') f.append(optionRows('s', d, !q));
    else f.append(mk('div', 'qz-nrow'));
    if (q && !q.a) f.lastChild.append(field('Unit, shown by the answer box', input(d.unit, v => { d.unit = v; })));
    if (!q && d.kind === 'num') {
      f.lastChild.append(field('Answer', input(d.num, v => { d.num = v; })), field('Unit', input(d.unit, v => { d.unit = v; })));
    }
    if (q) f.append(mk('p', 'qz-hint', q.a ? 'The right answer stays hidden while you suggest.' : 'The answer stays hidden while you suggest.'));
    f.append(field('Why? Only the instructor sees this', textarea(d.why, v => { d.why = v; }, 2)));
    const err = mk('p', 'qz-prob');
    const foot = mk('div', 'qz-foot', '<span class="qz-hint">Sent with your name, to the instructor only.</span><span class="sp"></span>');
    const cancel = mk('button', '', 'Cancel'); cancel.type = 'button';
    cancel.addEventListener('click', () => { sel = null; draft = null; render(); });
    const send = mk('button', 'qz-sugb', 'Send suggestion'); send.type = 'button';
    send.addEventListener('click', async () => {
      const change = q ? (q.a ? { q: d.q.trim(), a: d.a.map(t => t.trim()) } : { q: d.q.trim(), unit: (d.unit || '').trim() })
        : d.kind === 'mc' ? { q: d.q.trim(), a: d.a.map(t => t.trim()), ok: d.ok } : { q: d.q.trim(), num: d.num ?? '', unit: (d.unit || '').trim() };
      const problem = !change.q ? 'Write the question first.'
        : change.a && (change.a.length < 2 || change.a.some(t => !t)) ? 'Give two or more options, none of them empty.'
        : q && same(visible(q), change) ? 'Change something first.' : '';
      if (problem) { err.textContent = problem; return; }
      send.disabled = true; err.textContent = '';
      const s = { qid: q ? q.id : null, n: i + 1, base: visible(q), change, why: d.why.trim() };
      const r = await ask('quizSuggest', NAME, JSON.stringify(s));
      send.disabled = false;
      if (r.error) { err.textContent = r.error; return; }
      mine['s' + Date.now()] = Object.assign(s, { at: Date.now() });
      keep(MINE, mine);
      sel = null; draft = null; note = 'Sent. Thank you: the instructor will see it.'; noteBad = false;
      render();
    });
    foot.append(cancel, send);
    f.append(err, foot);
    c.append(f);
    return c;
  }

  // ---------- Edit ----------
  function problemOf(q, ids) {
    if (!q.q.trim()) return 'Write the question.';
    if (q.a) {
      if (q.a.length < 2 || q.a.some(t => !t.trim())) return 'Give two or more options, none of them empty.';
      if (new Set(q.a.map(t => t.trim())).size !== q.a.length) return 'Two options are the same.';
      if (!(q.ok >= 0 && q.ok < q.a.length)) return 'Mark which option is right.';
    } else {
      if (!isFinite(num(q.num))) return 'Give the answer as a number.';
      if (!(num(q.tol) >= 0)) return 'Say how far off an answer can be and still count.';
    }
    if (!ids.includes(q.see)) return 'Pick the section a wrong answer is sent back to.';
    if (!q.why.trim()) return 'Write the explanation shown once it’s right.';
    return '';
  }
  const firstProblem = () => {
    const ids = sections().map(s => s[0]);
    for (const [i, q] of work.questions.entries()) { const p = problemOf(q, ids); if (p) return `question ${i + 1}: ${p.charAt(0).toLowerCase() + p.slice(1)}`; }
    return '';
  };
  const asSaved = () => ({ guide: here, questions: work.questions.map(q => q.a ? q : Object.assign({}, q, { num: num(q.num), tol: num(q.tol) })) });
  const newId = () => { let n = 1; const used = new Set(work.questions.map(q => q.id)); while (used.has('q' + n)) n++; return 'q' + n; };

  async function loadSuggestions() {
    const r = await ask('quizSuggestions', NAME);
    sugg = r.error ? [] : r.items;
    if (r.error && mode === 'edit') { note = 'Suggestions couldn’t be loaded: ' + r.error; noteBad = true; }
    if (mode === 'edit') render();
  }

  function editBar() {
    const n = sugg?.length || 0;
    const differs = live && local && !same(live.questions, local.questions);
    showBar('edit', `<span>Editing · ${sugg === null ? 'looking for suggestions…' : `${n} suggestion${n === 1 ? '' : 's'} waiting`}</span>`
      + `<span class="qz-note${noteBad ? ' bad' : ''}">${note ? '· ' + esc(note) : dirty ? '· Not saved' : ''}</span><span class="sp"></span>`
      + (differs && !dirty ? '<button type="button" data-live title="This computer’s copy isn’t the same as the live site’s">Start from the live site’s</button>' : '')
      + '<button type="button" data-save>Save</button><button type="button" class="primary" data-pub title="Save, then put it on the live site for every student">Publish</button>'
      + (askToken ? `<div class="qz-token">Publishing needs your GitHub key, one that can change ${esc('Neusci-UW/lessons')} (<a href="https://github.com/settings/personal-access-tokens/new" target="_blank">make one</a>: Contents, read and write). <input type="password" placeholder="github_pat_…" aria-label="GitHub key"><button type="button" data-token>Keep it</button></div>` : ''));
    bar.querySelector('[data-live]')?.addEventListener('click', () => { work = clone(live); dirty = true; note = 'Started from the live site’s quiz'; noteBad = false; render(); });
    bar.querySelector('[data-save]').addEventListener('click', save);
    bar.querySelector('[data-pub]').addEventListener('click', publish);
    bar.querySelector('[data-token]')?.addEventListener('click', async () => {
      const err = await call('quizSetToken', bar.querySelector('.qz-token input').value);
      if (err) { note = err; noteBad = true; editBar(); return; }
      askToken = false; publish();
    });
  }
  const tell = (text, bad) => { note = text; noteBad = !!bad; editBar(); };

  async function save() {
    const p = firstProblem();
    if (p) return tell('Not saved: ' + p, true);
    const err = await call('quizSave', NAME, JSON.stringify(asSaved()));
    if (err) return tell('Not saved: ' + err, true);
    local = clone(asSaved()); dirty = false;
    if (!live) quiz = local;
    tell(live ? 'Saved on this computer; not on the live site yet' : 'Saved on this computer');
  }
  async function publish() {
    const p = firstProblem();
    if (p) return tell('Not published: ' + p, true);
    tell('Publishing…');
    const r = await ask('quizPublish', NAME, JSON.stringify(asSaved()), JSON.stringify([...accepted.values()]));
    if (r.error === 'token') { askToken = true; return tell('', false); }
    if (r.error) return tell('Not published: ' + r.error, true);
    local = live = clone(asSaved()); quiz = live; accepted.clear(); dirty = false;
    tell('Published: students get it the next time they open this guide (the site takes a minute or two)');
  }

  function renderEdit() {
    changed = () => { dirty = true; if (note && !noteBad) note = ''; const t = bar.querySelector('.qz-note'); if (t) { t.textContent = '· Not saved'; t.className = 'qz-note'; } };
    editBar();
    status.textContent = '';
    const ids = sections().map(s => s[0]);
    work.questions.forEach((q, i) => {
      if (sel === q.id) return box.append(editForm(q, i));
      const c = plainCard(q, i);
      const p = problemOf(q, ids);
      if (p) { c.classList.add('bad'); c.append(mk('p', 'qz-prob', p)); }
      c.querySelector('[data-up]').addEventListener('click', () => move(i, -1));
      c.querySelector('[data-down]').addEventListener('click', () => move(i, 1));
      c.querySelector('[data-del]').addEventListener('click', () => remove(i));
      for (const s of (sugg || []).filter(s => s.qid === q.id)) c.append(suggestionStrip(s));
      box.append(c);
    });
    for (const s of (sugg || []).filter(s => !s.qid || !work.questions.some(q => q.id === s.qid))) {
      const c = mk('div', 'qz-card qz-new', `<p class="qz-h">${s.qid ? 'A suggestion for a question since removed' : 'A suggested new question'}</p>`);
      c.append(suggestionStrip(s));
      box.append(c);
    }
    box.append(addButton('+ Add question', () => {
      const q = { id: newId(), q: '', a: ['', ''], ok: -1, see: '', why: '' };
      work.questions.push(q); sel = q.id; dirty = true; render();
    }));
  }
  function move(i, by) {
    const j = i + by;
    if (j < 0 || j >= work.questions.length) return;
    [work.questions[i], work.questions[j]] = [work.questions[j], work.questions[i]];
    dirty = true; render();
  }
  function remove(i) {
    if (!confirm(`Delete question ${i + 1}?`)) return;
    work.questions.splice(i, 1);
    dirty = true; render();
  }

  function suggestionStrip(s) {
    const st = mk('div', 'qz-sugg', `<p class="qz-by">${esc(s.by)}<span>${s.when ? ' · ' + esc(s.when) : ''}</span></p>${changeHtml(s.base, s.change)}${s.why ? `<p class="qz-why">“${esc(s.why)}”</p>` : ''}`);
    const how = mk('input', 'qz-how'); how.type = 'text'; how.maxLength = 300;
    how.placeholder = 'How it was addressed (optional; other instructors see it in the Edit Trace)';
    st.append(how);
    const act = mk('div', 'qz-act');
    const take = mk('button', 'primary', 'Accept'); take.type = 'button';
    take.title = 'Put the change into the quiz (then Save or Publish)';
    take.addEventListener('click', () => acceptSuggestion(s, how.value.trim()));
    const drop = mk('button', '', 'Dismiss'); drop.type = 'button';
    drop.addEventListener('click', async () => {
      drop.disabled = true;
      const about = { kind: 'quiz', type: 'quiz', by: s.by, guide: NAME, qid: s.qid, n: s.n,
        text: (s.why ? s.why + '\n\n' : '') + 'Suggested: ' + String((s.change || {}).q || '') };
      const r = await ask('quizClose', s.number, 'not_planned', JSON.stringify({ how: how.value.trim(), about }));
      if (r.error) { drop.disabled = false; return tell('Not dismissed: ' + r.error, true); }
      sugg = sugg.filter(x => x !== s); render();
    });
    act.append(take, drop);
    st.append(act);
    return st;
  }
  function acceptSuggestion(s, how) {
    const ch = s.change || {};
    let q = s.qid && work.questions.find(x => x.id === s.qid);
    if (q) {
      if (typeof ch.q === 'string') q.q = ch.q;
      if (Array.isArray(ch.a) && q.a) {      // the right one follows its text, or its place if it was reworded there
        const was = q.a[q.ok], n = q.a.length;
        q.a = ch.a.map(String);
        q.ok = q.a.includes(was) ? q.a.indexOf(was) : q.a.length === n ? q.ok : -1;
      }
      if (typeof ch.unit === 'string' && !q.a) q.unit = ch.unit;
    } else {
      q = { id: newId(), q: String(ch.q || ''), see: '', why: '' };
      if (Array.isArray(ch.a)) { q.a = ch.a.map(String); q.ok = Number.isInteger(ch.ok) && ch.ok < q.a.length ? ch.ok : -1; }
      else { q.num = String(ch.num ?? ''); q.tol = ''; q.unit = String(ch.unit || ''); }
      work.questions.push(q);
    }
    accepted.set(s.number, { number: s.number, how: how || '', by: s.by, n: s.n ?? null });
    sugg = sugg.filter(x => x !== s);
    sel = q.id; dirty = true;
    tell('Taken into the quiz. Check it, then Save or Publish; publishing marks the suggestion done.');
    render();
  }

  function editForm(q, i) {
    const c = mk('div', 'qz-card qz-editing');
    c.append(mk('p', 'qz-h', `Question ${i + 1}`));
    const f = mk('div', 'qz-form');
    const seg = mk('div', 'qz-seg', `<button type="button" class="${q.a ? 'on' : ''}">Multiple choice</button><button type="button" class="${q.a ? '' : 'on'}">Number</button>`);
    seg.children[0].addEventListener('click', () => { if (!q.a) { q.a = ['', '']; q.ok = -1; delete q.num; delete q.tol; delete q.unit; changed(); render(); } });
    seg.children[1].addEventListener('click', () => { if (q.a) { delete q.a; delete q.ok; q.num = ''; q.tol = ''; q.unit = ''; changed(); render(); } });
    f.append(seg, field('Question', textarea(q.q, v => { q.q = v; }, 3), MARKUP));
    if (q.a) f.append(optionRows(q.id, q, true));
    else {
      const row = mk('div', 'qz-nrow');
      row.append(field('Answer', input(q.num, v => { q.num = v; })), field('Counts if within ±', input(q.tol, v => { q.tol = v; })),
        field('Unit, shown by the box', input(q.unit, v => { q.unit = v; })));
      f.append(row);
    }
    const pickSee = mk('select');
    const secs = sections();
    pickSee.innerHTML = '<option value="">Pick a section…</option>' + secs.map(([id, t]) => `<option value="${esc(id)}"${id === q.see ? ' selected' : ''}>${esc(t)}</option>`).join('')
      + (q.see && !secs.some(s => s[0] === q.see) ? `<option value="${esc(q.see)}" selected>(not on this page: ${esc(q.see)})</option>` : '');
    pickSee.addEventListener('change', () => { q.see = pickSee.value; changed(); });
    f.append(field('If wrong, send back to', pickSee, '“Not quite. Read <i>that section</i> again.” Never the answer.'));
    f.append(field('Once right, explain', textarea(q.why, v => { q.why = v; }, 2)));
    const foot = mk('div', 'qz-foot', '<span class="sp"></span>');
    const done = mk('button', 'primary', 'Done'); done.type = 'button';
    done.addEventListener('click', () => { sel = null; render(); });
    foot.append(done);
    f.append(foot);
    c.append(f);
    for (const s of (sugg || []).filter(s => s.qid === q.id)) c.append(suggestionStrip(s));
    return c;
  }

  load();
})();
