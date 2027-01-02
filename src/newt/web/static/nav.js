// The tabs across the top, the same on every page. The launch's key (after #) goes along.
// In the JavaScript version (index.html shows this page in a frame), the page's calls go to the
// engine there in place of the Python server, and the tabs it doesn't have yet are greyed.
'use strict';
(function () {
  let engine = null;
  try { if (window.parent !== window) engine = window.parent.NewtEngine || null; } catch (e) { /* another site's frame */ }
  if (engine) engine.adopt(window);      // before the page's own scripts run (this is the first)
  const TABS = [['Record', 'live.html'], ['Stimulator', 'stimulator.html'], ['Analysis', 'analysis.html'],
                ['DataPad', 'datapad.html'], ['Single Plot', 'singleplot.html'], ['Figure Canvas', 'plotcanvas.html'],
                ['Simulators', 'simulators.html'], ['Lessons', 'lessons.html']];
  const here = location.pathname.split('/').pop();
  const nav = document.createElement('nav');
  nav.className = 'apptabs';
  for (const [name, file] of TABS) {
    const page = engine && !engine.pages.includes(file) ? '' : file;
    const a = document.createElement(page ? 'a' : 'span');
    a.textContent = name;
    if (page) a.href = page + location.hash;
    else a.title = engine ? 'Not in the JavaScript version yet' : 'Not in the HTML front end yet';
    if (page === here) a.setAttribute('aria-current', 'page');
    nav.append(a);
  }
  document.querySelector('.wrap').prepend(nav);
  document.head.append(Object.assign(document.createElement('script'), {src: '/static/app.js'}));   // File, theme, Esc
})();
