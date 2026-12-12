/* The guides' column on the left (every guide, and this page's sections; the index has none), and a small
   helper the figures draw with. Plain script: the pages open from a file as well as a server. */
'use strict';
const GUIDES = [              // the same steps as index.html's cards
  ['Build', [
    ['electricity.html', 'Electricity basics'],
    ['breadboard.html', 'The Breadboard simulator'],
    ['circuits.html', 'Circuits on the breadboard'],
    ['amplifiers.html', 'A-M Systems 1600 and 1700']]],
  ['Record', [
    ['recording.html', 'Recording'],
    ['sampling.html', 'Choosing a sampling rate'],
    ['signal-size.html', 'Signal size and the USB-6003']]],
  ['Analyze', [
    ['filtering.html', 'Low-pass and high-pass filters'],
    ['spikes.html', 'Finding and sorting spikes'],
    ['responses.html', 'Responses to a stimulus']]],
  ['Measure', [
    ['recipes.html', 'DataPad recipes'],
    ['windows.html', 'Where to measure'],
    ['plots.html', 'Plots and figures']]],
  ['Conclude', [
    ['stats-groups.html', 'Comparing groups'],
    ['stats-relationships.html', 'Trends and relationships'],
    ['stats-tests.html', 'Parametric or non-parametric?']]],
];

(function () {
  const side = document.querySelector('.gside');
  if (!side) return;
  const here = location.pathname.split('/').pop() || 'index.html';
  const html = ['<a class="brand" href="index.html">Newt guides</a>'];
  for (const [title, pages] of GUIDES) {
    html.push(`<h3>${title}</h3>`);
    for (const [file, name] of pages)
      html.push(`<a class="g" href="${file}"${file === here ? ' aria-current="page"' : ''}>` +
        `<span class="gthumb" data-draw="${file.replace('.html', '')}"></span>${name}</a>`);
  }
  const heads = [...document.querySelectorAll('.gmain h2[id]')];
  if (heads.length) {
    html.push('<h3>On this page</h3><nav class="toc">');
    for (const h of heads) html.push(`<a href="#${h.id}">${h.textContent}</a>`);
    html.push('</nav>');
  }
  side.innerHTML = html.join('');

  // the page: its title and lede in a card with the guide's thumbnail, then each h2 and what follows it a card
  const main = document.querySelector('.gmain'), h1 = main && main.querySelector('h1');
  if (h1) {
    const head = document.createElement('header'), words = document.createElement('div');
    head.className = 'ghead';
    h1.before(head);
    const lede = h1.nextElementSibling;
    words.append(h1);
    if (lede && lede.classList.contains('lede')) words.append(lede);
    head.append(words);
    head.insertAdjacentHTML('beforeend', `<span class="gthumb" data-draw="${here.replace('.html', '')}"></span>`);
    let sec = null;
    for (const n of [...main.children]) {
      if (n.tagName === 'H2') { sec = document.createElement('section'); sec.className = 'gsec'; n.before(sec); }
      if (sec && !n.classList.contains('qz-bar')) sec.append(n);
    }
  }
  const thumbs = document.createElement('script');   // draws the thumbnails (the index loads it itself)
  thumbs.src = 'thumbs.js';
  document.body.append(thumbs);
})();

/* Figures: a box in an SVG, data mapped into it, drawn as paths. */
const Fig = {
  NS: 'http://www.w3.org/2000/svg',
  el(svg, tag, attrs, text) {
    const e = document.createElementNS(Fig.NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    svg.append(e);
    return e;
  },
  // box: {x, y, w, h} in SVG units; xr, yr: [lo, hi] of the data
  map(box, xr, yr) {
    return {
      x: v => box.x + (v - xr[0]) / (xr[1] - xr[0]) * box.w,
      y: v => box.y + box.h - (v - yr[0]) / (yr[1] - yr[0]) * box.h,
    };
  },
  path(m, xs, ys) {
    let d = '';
    for (let i = 0; i < xs.length; i++) d += (i ? 'L' : 'M') + m.x(xs[i]).toFixed(1) + ' ' + m.y(ys[i]).toFixed(1);
    return d;
  },
  steps(m, xs, ys) {          // held between samples, as a recording is drawn sample by sample
    let d = '';
    for (let i = 0; i < xs.length; i++) {
      const x = m.x(xs[i]).toFixed(1), y = m.y(ys[i]).toFixed(1);
      d += (i ? 'H' + x + 'V' + y : 'M' + x + ' ' + y);
    }
    return d;
  },
  clear(svg) { while (svg.firstChild) svg.firstChild.remove(); },
  // a plot area as the app's charts draw one: a well with a frame, behind everything already drawn
  area(svg, box) {
    const r = document.createElementNS(Fig.NS, 'rect');
    for (const [k, v] of Object.entries({class: 'area', x: box.x, y: box.y, width: box.w, height: box.h})) r.setAttribute(k, v);
    svg.prepend(r);
    return r;
  },
};

