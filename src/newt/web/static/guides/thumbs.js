/* The index's thumbnails: one small drawing per guide, in the page's colors (guide.css, .gthumb).
   Each <span class="gthumb" data-draw="name"> gets the drawing of that name, 160 × 90. */
'use strict';
(function () {
  const P = pts => 'M' + pts.map(p => p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' L');
  const range = (a, b, n) => Array.from({length: n}, (_, i) => a + (b - a) * i / (n - 1));
  let seed = 1;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;   // the same scatter every time

  const DRAW = {
    breadboard() {
      let s = '<rect x="12" y="14" width="136" height="62" rx="5" class="board"/>';
      for (const y of [25, 31, 37, 53, 59, 65]) for (let c = 0; c < 16; c++) s += `<circle cx="${20 + c * 8}" cy="${y}" r="1.4" class="hole"/>`;
      s += '<path d="M36 31 H48 M68 31 H76" class="k"/><rect x="48" y="27" width="20" height="8" rx="3" class="res"/>';
      s += '<path d="M53 27v8M58 27v8M63 27v8" class="band"/>';
      s += '<path d="M84 31 C84 47 108 41 108 59" class="o"/>';
      s += '<path d="M124 59 L138 84" class="a"/><circle cx="124" cy="59" r="2.8" class="dot-a"/>';
      return s;
    },
    circuits() {
      let s = '<path d="M18 18 H66 M18 72 H66" class="k"/>';
      const z = [[30, 18], [30, 32]];
      for (let i = 0; i < 6; i++) z.push([i % 2 ? 24 : 36, 34 + i * 4.3]);
      z.push([30, 58], [30, 72]);
      s += `<path d="${P(z)}" class="k"/>`;
      s += '<path d="M56 18 V42 M47 42 H65 M47 48 H65 M56 48 V72" class="k"/>';
      s += '<path d="M84 16 V72 H150" class="m"/>';
      const tau = 18, f = x => 72 - 48 * (1 - Math.exp(-(x - 84) / tau));
      s += `<path d="${P(range(84, 150, 40).map(x => [x, f(x)]))}" class="a"/>`;
      s += `<path d="M${84 + tau} 72 V${f(84 + tau).toFixed(1)} H84" class="m dash"/>`;
      return s;
    },
    amplifiers() {
      let s = '<rect x="14" y="16" width="132" height="58" rx="5" class="board"/>';
      const knob = (cx, cy, deg) => {
        let t = '';
        for (let i = 0; i < 7; i++) {
          const a = (-135 + i * 45) * Math.PI / 180, sn = Math.sin(a), cs = Math.cos(a);
          t += `<path d="M${(cx + 14 * sn).toFixed(1)} ${(cy - 14 * cs).toFixed(1)} L${(cx + 17 * sn).toFixed(1)} ${(cy - 17 * cs).toFixed(1)}" class="m"/>`;
        }
        const a = deg * Math.PI / 180;
        return t + `<circle cx="${cx}" cy="${cy}" r="10" class="knob"/>`
          + `<path d="M${cx} ${cy} L${(cx + 8 * Math.sin(a)).toFixed(1)} ${(cy - 8 * Math.cos(a)).toFixed(1)}" class="a"/>`;
      };
      s += knob(40, 46, -45) + knob(76, 46, 60);
      s += '<rect x="100" y="28" width="34" height="18" rx="2" class="board"/>';
      s += `<path d="${P(range(103, 131, 24).map(x => [x, 37 - 5 * Math.sin(2 * Math.PI * (x - 103) / 14)]))}" class="a thin"/>`;
      for (const x of [108, 126]) s += `<circle cx="${x}" cy="62" r="4.5" class="k"/><circle cx="${x}" cy="62" r="1.3" class="dot-m"/>`;
      return s;
    },
    recording() {
      seed = 7;
      const pts = [];
      for (let x = 12; x <= 150; x++) {
        let y = 52 + (rnd() - .5) * 1.8;
        for (const c of [50, 92, 128]) {          // three spikes: up, down past the baseline, back
          const d = x - c;
          if (d >= 0 && d < 3) y = 52 - 30 * d / 3;
          else if (d >= 3 && d < 6) y = 22 + 38 * (d - 3) / 3;
          else if (d >= 6 && d < 14) y = 60 - 8 * (d - 6) / 8;
        }
        pts.push([x, y]);
      }
      return '<circle cx="20" cy="18" r="4" class="rec"/>' + `<path d="${P(pts)}" class="a thin"/>`
        + '<rect x="40" y="72" width="40" height="5" rx="2.5" class="trial"/><rect x="88" y="72" width="54" height="5" rx="2.5" class="trial"/>';
    },
    sampling() {                                  // sampled a little slower than the wave: a slow wave that isn't there
      const f = x => 45 - 24 * Math.sin(2 * Math.PI * (x - 10) / 22);
      const xs = [];
      for (let x = 10; x <= 150; x += 24.5) xs.push(x);
      return `<path d="${P(range(10, 150, 160).map(x => [x, f(x)]))}" class="m"/>`
        + `<path d="${P(xs.map(x => [x, f(x)]))}" class="o"/>`
        + xs.map(x => `<circle cx="${x}" cy="${f(x).toFixed(1)}" r="3" class="dot-a"/>`).join('');
    },
    'signal-size'() {                             // a tiny signal, then too much gain: cut off at the DAQ's range
      return '<path d="M8 17 H152 M8 73 H152" class="rail dash"/>'
        + `<path d="${P(range(12, 66, 60).map(x => [x, 45 - 3.5 * Math.sin(2 * Math.PI * (x - 12) / 18)]))}" class="a thin"/>`
        + '<path d="M72 45 H82 M78 41 L82 45 L78 49" class="k"/>'
        + `<path d="${P(range(90, 150, 120).map(x => [x, Math.max(17, Math.min(73, 45 - 42 * Math.sin(2 * Math.PI * (x - 90) / 30)))]))}" class="a"/>`;
    },
    filtering() {
      seed = 11;
      const base = x => 46 - 18 * Math.sin(2 * Math.PI * (x - 10) / 64);
      return `<path d="${P(range(10, 150, 140).map(x => [x, base(x) + (rnd() - .5) * 16]))}" class="m"/>`
        + `<path d="${P(range(10, 150, 80).map(x => [x, base(x)]))}" class="a thick"/>`;
    },
    spikes() {                                    // a trace crossing a threshold; the cut-out shapes, two units
      seed = 13;
      const shape = (t, a) => -a * Math.exp(-((t / .14) ** 2)) + a * .3 * Math.exp(-(((t - .32) / .2) ** 2));
      const SP = [[24, 32, 'a'], [44, 18, 'o'], [64, 30, 'a'], [82, 19, 'o']];
      const trace = range(10, 94, 170).map(x => {
        let y = 52 + (rnd() - .5) * 3;
        for (const [c, a] of SP) if (Math.abs(x - c) < 7) y += shape((x - c) / 7, a);
        return [x, y];
      });
      let s = '<path d="M10 40 H94" class="o thin dash"/>' + `<path d="${P(trace)}" class="a thin"/>`;
      for (const [c, a, u] of SP) s += `<circle cx="${c}" cy="${(52 - a - 7).toFixed(1)}" r="2.4" class="dot-${u}"/>`;
      s += '<rect x="104" y="14" width="46" height="62" rx="4" class="board"/>';
      for (const [a, u] of [[30, 'a'], [33, 'a'], [27, 'a'], [17, 'o'], [19, 'o'], [15, 'o']])
        s += `<path d="${P(range(-1, 1, 40).map(t => [127 + t * 19, 54 + shape(t, a)]))}" class="${u} thin"/>`;
      return s;
    },
    responses() {                                 // faint trials, their average with a band, time 0 dashed
      seed = 17;
      const r = x => x < 40 ? 0 : 60 * (Math.exp(-(x - 40) / 22) - Math.exp(-(x - 40) / 5));
      const xs = range(12, 150, 70);
      let s = '<path d="M40 12 V80" class="m dash"/>';
      for (let k = 0; k < 4; k++) {
        const g = .7 + .15 * k;
        s += `<path d="${P(xs.map(x => [x, 58 - g * r(x) + (rnd() - .5) * 10]))}" class="m faint"/>`;
      }
      s += `<path d="${P(xs.map(x => [x, 58 - r(x) - 4]))} L${P(xs.slice().reverse().map(x => [x, 58 - r(x) + 4])).slice(1)} Z" class="fill-a"/>`;
      return s + `<path d="${P(xs.map(x => [x, 58 - r(x)]))}" class="a"/>`;
    },
    recipes() {                                   // a table, its measured column picked out
      let s = '<rect x="16" y="14" width="128" height="62" rx="4" class="board"/>';
      s += '<rect x="102" y="15" width="41" height="60" class="fill-a"/>';
      s += '<path d="M16 26 H144 M16 38.5 H144 M16 51 H144 M16 63.5 H144 M58 14 V76 M102 14 V76" class="m"/>';
      const L = [[14, 18, 16], [22, 14, 20], [17, 24, 12], [25, 12, 22], [12, 20, 26]];
      L.forEach((row, r) => {
        const y = r === 0 ? 20 : 32.2 + (r - 1) * 12.5;
        row.forEach((w, c) => {
          s += `<path d="M${[22, 64, 108][c]} ${y} h${w}" class="cell${r === 0 ? ' h' : c === 2 ? ' a' : ''}"/>`;
        });
      });
      return s;
    },
    plots() {                                     // a figure: A, points and a fitted curve; B, means with a band
      seed = 5;
      let s = '<text x="12" y="14">A</text><text x="88" y="14">B</text>';
      s += '<path d="M18 18 V74 H76 M94 18 V74 H152" class="m"/>';
      const f = x => 72 - 46 * (1 - Math.exp(-(x - 18) / 16));
      s += `<path d="${P(range(18, 74, 40).map(x => [x, f(x)]))}" class="a"/>`;
      for (let x = 24; x <= 72; x += 8) s += `<circle cx="${x}" cy="${(f(x) + (rnd() - .5) * 9).toFixed(1)}" r="2.4" class="dot-m"/>`;
      const xs = range(98, 148, 6), m = x => 64 - 0.62 * (x - 98) + 6 * Math.sin((x - 98) / 9), w = x => 6 + (x - 98) * 0.09;
      s += `<path d="${P(xs.map(x => [x, m(x) - w(x)]))} L${P(xs.slice().reverse().map(x => [x, m(x) + w(x)])).slice(1)} Z" class="fill-a"/>`;
      s += `<path d="${P(xs.map(x => [x, m(x)]))}" class="o"/>`;
      return s;
    },
    'stats-groups'() {
      seed = 3;
      const g = (cx, cy, cls) => {
        let t = '';
        for (let i = 0; i < 9; i++) t += `<circle cx="${(cx + (rnd() - .5) * 22).toFixed(1)}" cy="${(cy + (rnd() - .5) * 28).toFixed(1)}" r="2.6" class="${cls}"/>`;
        return t + `<path d="M${cx - 16} ${cy} H${cx + 16}" class="k mean"/>`;
      };
      return '<path d="M22 78 H138" class="m"/>' + g(52, 57, 'dot-m') + g(108, 38, 'dot-o') + '<path d="M52 18 V13 H108 V18" class="k"/>';
    },
    'stats-relationships'() {
      seed = 9;
      let s = '<path d="M18 14 V76 H150" class="m"/>';
      for (let i = 0; i < 14; i++) {
        const x = 26 + i * 8.6;
        s += `<circle cx="${x.toFixed(1)}" cy="${(68 - 0.38 * (x - 26) + (rnd() - .5) * 18).toFixed(1)}" r="2.6" class="dot-m"/>`;
      }
      return s + '<path d="M22 70 L146 22" class="a"/>';
    },
    'stats-tests'() {                             // a bell curve, or ranks
      const bell = range(12, 76, 60).map(x => [x, 70 - 44 * Math.exp(-((x - 44) ** 2) / (2 * 11 ** 2))]);
      let s = `<path d="${P(bell)} L76 70 L12 70 Z" class="fill-a"/><path d="${P(bell)}" class="a"/>`;
      s += '<path d="M8 70 H80 M88 70 H152" class="m"/><path d="M84 22 V66" class="m dash"/>';
      for (let i = 0; i < 6; i++) {
        const h = 8 + i * 8.5;
        s += `<rect x="${92 + i * 10}" y="${70 - h}" width="7" height="${h}" rx="1.5" class="bar-o"/>`;
      }
      return s;
    },
  };

  for (const t of document.querySelectorAll('.gthumb[data-draw]')) {
    const draw = DRAW[t.dataset.draw];
    if (draw) t.innerHTML = `<svg viewBox="0 0 160 90" aria-hidden="true">${draw()}</svg>`;
  }
})();
