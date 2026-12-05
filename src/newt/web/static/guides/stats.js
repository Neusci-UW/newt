/* The statistics pages' arithmetic: random samples that repeat (a seed), the tests the pages
   explain, and their p values. Plain script, no library: every number on a page comes from here. */
'use strict';
const Stats = (function () {
  // -- random numbers that repeat -------------------------------------------------------
  function rng(seed) {                       // mulberry32: the same seed gives the same numbers
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function normals(n, rand) {                // n draws from a bell curve: mean 0, SD 1
    const out = [];
    while (out.length < n) {
      const u = Math.max(rand(), 1e-12), v = rand();
      out.push(Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v));
    }
    return out;
  }

  // -- describing a sample ----------------------------------------------------------------
  const sum = x => x.reduce((a, b) => a + b, 0);
  const mean = x => sum(x) / x.length;
  function sd(x) {
    const m = mean(x);
    return Math.sqrt(sum(x.map(v => (v - m) ** 2)) / (x.length - 1));
  }
  const sem = x => sd(x) / Math.sqrt(x.length);
  function ranks(x) {                        // 1 for the smallest; ties share the average rank
    const order = x.map((v, i) => [v, i]).sort((a, b) => a[0] - b[0]), r = new Array(x.length);
    for (let i = 0; i < order.length;) {
      let j = i;
      while (j + 1 < order.length && order[j + 1][0] === order[i][0]) j++;
      for (let k = i; k <= j; k++) r[order[k][1]] = (i + j) / 2 + 1;
      i = j + 1;
    }
    return r;
  }

  // -- the curves p values are read from ---------------------------------------------------
  function lgamma(z) {                       // log of the gamma function (Lanczos)
    const g = 7, c = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313,
      -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
    if (z < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * z)) - lgamma(1 - z);
    z -= 1;
    let x = c[0];
    for (let i = 1; i < g + 2; i++) x += c[i] / (z + i);
    const t = z + g + 0.5;
    return 0.5 * Math.log(2 * Math.PI) + (z + 0.5) * Math.log(t) - t + Math.log(x);
  }
  function betai(a, b, x) {                  // the regularized incomplete beta function
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    const front = Math.exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * Math.log(x) + b * Math.log(1 - x));
    const cf = (a, b, x) => {                // its continued fraction (Lentz)
      const tiny = 1e-300;
      let c = 1, d = 1 - (a + b) * x / (a + 1);
      d = 1 / (Math.abs(d) < tiny ? tiny : d);
      let h = d;
      for (let m = 1; m <= 300; m++) {
        let num = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m));
        d = 1 + num * d; d = 1 / (Math.abs(d) < tiny ? tiny : d);
        c = 1 + num / c; c = Math.abs(c) < tiny ? tiny : c;
        h *= d * c;
        num = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1));
        d = 1 + num * d; d = 1 / (Math.abs(d) < tiny ? tiny : d);
        c = 1 + num / c; c = Math.abs(c) < tiny ? tiny : c;
        const del = d * c;
        h *= del;
        if (Math.abs(del - 1) < 1e-12) break;
      }
      return h;
    };
    return x < (a + 1) / (a + b + 2) ? front * cf(a, b, x) / a : 1 - front * cf(b, a, 1 - x) / b;
  }
  const pT = (t, df) => !isFinite(t) ? 0 : betai(df / 2, 0.5, df / (df + t * t));    // two-sided
  function erfc(x) {                         // 1 − erf, good to 1e-7
    const z = Math.abs(x), t = 1 / (1 + 0.5 * z);
    const r = t * Math.exp(-z * z - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 +
      t * (-0.18628806 + t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))));
    return x >= 0 ? r : 2 - r;
  }
  const pZ = z => erfc(Math.abs(z) / Math.SQRT2);                                     // two-sided
  const pChi1 = x => erfc(Math.sqrt(Math.max(0, x) / 2));                             // chi-square, 1 df

  // -- comparing two groups -----------------------------------------------------------------
  function tTest(a, b) {                     // unpaired, not assuming equal spread (Welch)
    const va = sd(a) ** 2 / a.length, vb = sd(b) ** 2 / b.length;
    const t = (mean(b) - mean(a)) / Math.sqrt(va + vb);
    const df = (va + vb) ** 2 / (va ** 2 / (a.length - 1) + vb ** 2 / (b.length - 1));
    return {t, df, p: pT(t, df)};
  }
  function pairedT(a, b) {                   // on each pair's difference
    const d = a.map((v, i) => b[i] - v), t = mean(d) / sem(d);
    return {t, df: d.length - 1, p: pT(t, d.length - 1)};
  }
  function mannWhitney(a, b) {               // the rank-sum test; exact when there are no ties
    const m = a.length, n = b.length, r = ranks(a.concat(b));
    const u1 = sum(r.slice(0, m)) - m * (m + 1) / 2, u = Math.min(u1, m * n - u1);
    const tied = new Set(a.concat(b)).size < m + n;
    if (!tied && m <= 30 && n <= 30) {
      // ways[i][j][k]: how many orderings of i and j values give U = k
      const max = m * n, ways = [];
      for (let i = 0; i <= m; i++) {
        ways.push([]);
        for (let j = 0; j <= n; j++) {
          const w = new Float64Array(max + 1);
          if (i === 0 || j === 0) w[0] = 1;
          else for (let k = 0; k <= i * j; k++) w[k] = (k >= j ? ways[i - 1][j][k - j] : 0) + ways[i][j - 1][k];
          ways[i].push(w);
        }
      }
      const w = ways[m][n];
      let total = 0, tail = 0;
      for (let k = 0; k <= max; k++) { total += w[k]; if (k <= u) tail += w[k]; }
      return {u, p: Math.min(1, 2 * tail / total), exact: true};
    }
    const mu = m * n / 2, counts = {};
    for (const v of r) counts[v] = (counts[v] || 0) + 1;
    let ties = 0;
    for (const k in counts) ties += counts[k] ** 3 - counts[k];
    const N = m + n, s = Math.sqrt(m * n / 12 * (N + 1 - ties / (N * (N - 1))));
    return {u, p: s ? Math.min(1, pZ((Math.abs(u - mu) - 0.5) / s)) : 1, exact: false};
  }
  function shuffleTest(a, b, times, rand) {  // how often shuffled labels give a difference this big
    const all = a.concat(b), m = a.length, seen = Math.abs(mean(b) - mean(a)), diffs = [];
    let hits = 0;
    for (let k = 0; k < times; k++) {
      for (let i = all.length - 1; i > 0; i--) {
        const j = Math.floor(rand() * (i + 1)), t = all[i];
        all[i] = all[j]; all[j] = t;
      }
      let sa = 0, sb = 0;
      for (let i = 0; i < all.length; i++) if (i < m) sa += all[i]; else sb += all[i];
      const d = sb / (all.length - m) - sa / m;
      diffs.push(d);
      if (Math.abs(d) >= seen - 1e-12) hits++;
    }
    return {diffs, p: (hits + 1) / (times + 1)};
  }

  // -- two measurements against each other ------------------------------------------------
  function pearson(x, y) {
    const mx = mean(x), my = mean(y);
    let sxy = 0, sxx = 0, syy = 0;
    for (let i = 0; i < x.length; i++) {
      sxy += (x[i] - mx) * (y[i] - my); sxx += (x[i] - mx) ** 2; syy += (y[i] - my) ** 2;
    }
    const r = sxy / Math.sqrt(sxx * syy), n = x.length, slope = sxy / sxx;
    const t = r * Math.sqrt((n - 2) / Math.max(1e-12, 1 - r * r));
    return {r, p: pT(t, n - 2), slope, intercept: my - slope * mx};
  }
  const spearman = (x, y) => pearson(ranks(x), ranks(y));      // Pearson's r of the ranks

  // -- counts in a 2 × 2 table: [[a, b], [c, d]] ---------------------------------------------
  function counts(a, b, c, d) {
    const n = a + b + c + d, rows = [a + b, c + d], cols = [a + c, b + d];
    const exp = [[rows[0] * cols[0] / n, rows[0] * cols[1] / n], [rows[1] * cols[0] / n, rows[1] * cols[1] / n]];
    const obs = [[a, b], [c, d]];
    let chi = 0;
    for (let i = 0; i < 2; i++) for (let j = 0; j < 2; j++) if (exp[i][j] > 0) chi += (obs[i][j] - exp[i][j]) ** 2 / exp[i][j];
    // Fisher's exact test: every table with these totals that is no more likely than this one
    const lf = k => lgamma(k + 1);
    const logp = k => lf(rows[0]) + lf(rows[1]) + lf(cols[0]) + lf(cols[1]) - lf(n)
      - lf(k) - lf(rows[0] - k) - lf(cols[0] - k) - lf(rows[1] - cols[0] + k);
    const here = logp(a);
    let fisher = 0;
    for (let k = Math.max(0, cols[0] - rows[1]); k <= Math.min(rows[0], cols[0]); k++)
      if (logp(k) <= here + 1e-9) fisher += Math.exp(logp(k));
    return {exp, chi, pChi: pChi1(chi), pFisher: Math.min(1, fisher), small: Math.min(...exp.flat()) < 5};
  }

  function fmtP(p) {                         // a p value as a paper writes it
    if (!isFinite(p)) return '–';
    if (p < 0.0001) return '< 0.0001';
    return p < 0.001 ? p.toFixed(4) : p < 0.1 ? p.toFixed(3) : p.toFixed(2);
  }
  const pLabel = p => p < 0.0001 ? 'p < 0.0001' : 'p = ' + fmtP(p);
  return {rng, normals, sum, mean, sd, sem, ranks, pT, tTest, pairedT, mannWhitney, shuffleTest, pearson, spearman,
          counts, fmtP, pLabel};
})();
