"""Significance tests for the DataPad's Compare.

Two groups of rows: a t-test (Welch's, which lets the groups' spreads differ, or Student's,
which assumes they are equal) or the Mann–Whitney U test (ranks). Two columns of the same
rows: the paired t-test or the Wilcoxon signed-rank test. Three or more groups: one-way
ANOVA or the Kruskal–Wallis test. Two columns as a trend: Pearson's r or Spearman's ρ. Counts
of rows in categories: the chi-square test or Fisher's exact test. Two or more fitted curves:
the extra-sum-of-squares F test, one curve through them all against one each. Plain numpy and
scipy, so it's tested without a window.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import stats as S

# key: (name, what it assumes, in plain words)
TESTS = {
    "welch": ("Welch's t-test", "Compares the means. Each group's values are roughly normal; "
                                "their spreads may differ."),
    "student": ("Student's t-test", "Compares the means. Each group's values are roughly normal, "
                                    "and the two groups have the same spread."),
    "mwu": ("Mann–Whitney U test", "Compares the ranks, not the values: no normal distribution is assumed."),
    "paired": ("Paired t-test", "Compares the mean of each row's difference with 0. The differences "
                                "are roughly normal."),
    "wilcoxon": ("Wilcoxon signed-rank test", "Compares the ranks of each row's difference: no normal "
                                              "distribution is assumed."),
    "anova": ("One-way ANOVA", "Compares all the groups' means at once. Each group's values are roughly "
                               "normal, with the same spread. It says whether some group differs, not which."),
    "kruskal": ("Kruskal–Wallis test", "Compares all the groups' ranks at once: no normal distribution is "
                                       "assumed. It says whether some group differs, not which."),
    "pearson": ("Pearson's r", "How closely the points follow a straight line. Both columns are roughly "
                               "normal; one far-off point can make r or break it."),
    "spearman": ("Spearman's ρ", "Pearson's r of the ranks: how steadily one column rises or falls with the "
                                 "other, along a line or a curve."),
    "chi2": ("Chi-square test", "Compares the counts with those expected if the two splits had nothing to do "
                                "with each other. Every expected count should be 5 or more."),
    "fisher": ("Fisher's exact test", "The exact chance of a 2 × 2 table of counts at least this lopsided. "
                                      "It holds for small counts."),
}
UNPAIRED, PAIRED = ("welch", "student", "mwu"), ("paired", "wilcoxon")
MANY, TREND, COUNTS = ("anova", "kruskal"), ("pearson", "spearman"), ("chi2", "fisher")
PARAMETRIC = ("welch", "student", "paired")


@dataclass
class Result:
    test: str
    stat_name: str                       # "t", "U" or "W"
    stat: float
    df: float | None                     # the t-tests' degrees of freedom
    p: float                             # two-sided
    n: tuple[int, int]
    centre: tuple[float, float]          # each side's mean (t-tests) or median (rank tests)
    sem: tuple[float, float] | None      # each side's SEM (t-tests)
    diff: float                          # mean difference (t-tests), or the medians' difference
    ci: tuple[float, float] | None       # the mean difference's 95% confidence interval (t-tests)
    floor: float | None = None           # the smallest p these n could ever give (exact rank tests, small n)


@dataclass
class ManyResult:                        # three or more groups
    test: str
    stat_name: str                       # "F" or "H"
    stat: float
    df: tuple[float, ...]                # F: between and within the groups; H: one number
    p: float
    n: tuple[int, ...]
    centre: tuple[float, ...]            # each group's mean (ANOVA) or median (Kruskal–Wallis)
    sem: tuple[float, ...] | None        # each group's SEM (ANOVA)


@dataclass
class TrendResult:                       # two columns, as a trend
    test: str
    stat_name: str                       # "r" or "ρ"
    stat: float
    p: float                             # two-sided
    n: int


@dataclass
class CurvesResult:                      # two or more lines, the same model fitted to each
    model: str
    F: float
    df: tuple[int, int]                  # the parameters the separate fits add; what's left over
    p: float
    rss: tuple[float, float]             # the squared misses: one shared curve; a curve each
    n: tuple[int, ...]                   # each line's points


@dataclass
class CountsResult:                      # rows counted in categories
    test: str
    stat_name: str | None                # "χ²"; Fisher's exact test has none
    stat: float | None
    df: int | None
    p: float                             # two-sided
    observed: np.ndarray
    expected: np.ndarray                 # the counts if the two splits were unrelated


def p_text(p: float) -> str:
    """A p-value as it's written: "p = 0.031", or "p < 0.0001" when it's smaller than that."""
    if not np.isfinite(p):
        return "p = n/a"
    return "p < 0.0001" if p < 1e-4 else f"p = {p:.2g}" if p < 0.001 else f"p = {p:.3f}"


def t_pvalue(t: float, df: float) -> float:
    """The two-sided p-value of a t statistic."""
    return float(2 * S.t.sf(abs(t), df)) if df > 0 and np.isfinite(t) else float("nan")


def _sem(x: np.ndarray) -> float:
    return float(x.std(ddof=1) / math.sqrt(x.size))


def _floor(p: float) -> float | None:
    """An exact rank test's smallest possible p, when it's big enough to matter (3 against 3
    values can never give less than 0.1, however far apart they are)."""
    return min(1.0, p) if p >= 0.001 else None


def compare(test: str, a, b) -> Result:
    """Run `test` on a and b. Raises ValueError with a reason when it can't."""
    if test not in TESTS:
        raise ValueError(f"no test {test!r}")
    a, b = np.asarray(a, float), np.asarray(b, float)
    if test in PAIRED:
        if a.shape != b.shape:
            raise ValueError("A paired test needs the two columns' values row by row")
        ok = np.isfinite(a) & np.isfinite(b)
        a, b = a[ok], b[ok]
        if a.size < 2:
            raise ValueError("A paired test needs at least 2 rows with both values")
        d = a - b
        if np.ptp(d) == 0:
            raise ValueError("Every row's difference is the same: there is no spread to test against")
        if test == "wilcoxon":
            r = S.wilcoxon(a, b)
            exact = d.size <= 10 and np.all(d != 0) and np.unique(np.abs(d)).size == d.size
            return Result(test, "W", float(r.statistic), None, float(r.pvalue), (a.size, b.size),
                          (float(np.median(a)), float(np.median(b))), None, float(np.median(d)), None,
                          _floor(2 / 2 ** d.size) if exact else None)
        se, df = _sem(d), a.size - 1
        t = float(d.mean() / se)
        half = float(S.t.ppf(0.975, df)) * se
        return Result(test, "t", t, df, t_pvalue(t, df), (a.size, b.size), (float(a.mean()), float(b.mean())),
                      (_sem(a), _sem(b)), float(d.mean()), (float(d.mean() - half), float(d.mean() + half)))
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    if a.size < 2 or b.size < 2:
        raise ValueError("Each group needs at least 2 values")
    if test == "mwu":
        if np.ptp(np.concatenate([a, b])) == 0:
            raise ValueError("Every value is the same: there is nothing to rank")
        r = S.mannwhitneyu(a, b, alternative="two-sided")
        exact = min(a.size, b.size) <= 8 and np.unique(np.concatenate([a, b])).size == a.size + b.size
        return Result(test, "U", float(r.statistic), None, float(r.pvalue), (a.size, b.size),
                      (float(np.median(a)), float(np.median(b))), None,
                      float(np.median(a) - np.median(b)), None,
                      _floor(2 / math.comb(a.size + b.size, a.size)) if exact else None)
    v1, v2, n1, n2 = a.var(ddof=1), b.var(ddof=1), a.size, b.size
    if test == "welch":
        se2 = v1 / n1 + v2 / n2
        df = se2 ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1)) if se2 > 0 else 0.0
    else:
        se2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2) * (1 / n1 + 1 / n2)
        df = float(n1 + n2 - 2)
    if se2 <= 0:
        raise ValueError("Neither group has any spread: there is nothing to test against")
    se, diff = math.sqrt(se2), float(a.mean() - b.mean())
    t = diff / se
    half = float(S.t.ppf(0.975, df)) * se
    return Result(test, "t", t, float(df), t_pvalue(t, df), (n1, n2), (float(a.mean()), float(b.mean())),
                  (_sem(a), _sem(b)), diff, (diff - half, diff + half))


def compare_many(test: str, groups) -> ManyResult:
    """Run `test` (one of MANY) on three or more groups of values. Raises ValueError with a
    reason when it can't."""
    if test not in MANY:
        raise ValueError(f"no test {test!r}")
    gs = [np.asarray(g, float) for g in groups]
    gs = [g[np.isfinite(g)] for g in gs]
    if len(gs) < 3:
        raise ValueError("This needs 3 or more groups (for two, compare Two groups of rows)")
    if any(g.size < 2 for g in gs):
        raise ValueError("Each group needs at least 2 values")
    n = tuple(g.size for g in gs)
    if np.ptp(np.concatenate(gs)) == 0:
        raise ValueError("Every value is the same: there is nothing to test")
    if test == "kruskal":
        r = S.kruskal(*gs)
        return ManyResult(test, "H", float(r.statistic), (float(len(gs) - 1),), float(r.pvalue), n,
                          tuple(float(np.median(g)) for g in gs), None)
    if all(np.ptp(g) == 0 for g in gs):
        raise ValueError("No group has any spread: there is nothing to test against")
    r = S.f_oneway(*gs)
    return ManyResult(test, "F", float(r.statistic), (float(len(gs) - 1), float(sum(n) - len(gs))),
                      float(r.pvalue), n, tuple(float(g.mean()) for g in gs), tuple(_sem(g) for g in gs))


def trend(test: str, x, y) -> TrendResult:
    """Run `test` (one of TREND) on two columns of the same rows. Raises ValueError with a
    reason when it can't."""
    if test not in TREND:
        raise ValueError(f"no test {test!r}")
    x, y = np.asarray(x, float), np.asarray(y, float)
    if x.shape != y.shape:
        raise ValueError("A trend needs the two columns' values row by row")
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if x.size < 3:
        raise ValueError("A trend needs at least 3 rows with both values")
    if np.ptp(x) == 0 or np.ptp(y) == 0:
        raise ValueError("One column has the same value in every row: there is no trend to measure")
    r = S.pearsonr(x, y) if test == "pearson" else S.spearmanr(x, y)
    return TrendResult(test, "r" if test == "pearson" else "ρ", float(r.statistic), float(r.pvalue), int(x.size))


def crosstab(rows, cols) -> tuple[list, list, np.ndarray]:
    """How many times each pair of categories turns up: the row categories, the column
    categories (each in the order first met) and the table of counts."""
    rnames, cnames = list(dict.fromkeys(rows)), list(dict.fromkeys(cols))
    table = np.zeros((len(rnames), len(cnames)), int)
    for a, b in zip(rows, cols):
        table[rnames.index(a), cnames.index(b)] += 1
    return rnames, cnames, table


def counts(test: str, table) -> CountsResult:
    """Run `test` (one of COUNTS) on a table of counts. Raises ValueError with a reason when
    it can't."""
    if test not in COUNTS:
        raise ValueError(f"no test {test!r}")
    obs = np.asarray(table, float)
    if obs.ndim != 2 or min(obs.shape) < 2:
        raise ValueError("Counts need at least 2 categories each way")
    if np.any(obs.sum(axis=0) == 0) or np.any(obs.sum(axis=1) == 0):
        raise ValueError("A category has no rows in it")
    expected = np.outer(obs.sum(axis=1), obs.sum(axis=0)) / obs.sum()
    if test == "fisher":
        if obs.shape != (2, 2):
            raise ValueError("Fisher's exact test here needs 2 categories each way "
                             f"(this table is {obs.shape[0]} × {obs.shape[1]})")
        return CountsResult(test, None, None, None, float(S.fisher_exact(obs.astype(int)).pvalue), obs, expected)
    r = S.chi2_contingency(obs, correction=False)       # as taught: no continuity correction
    return CountsResult(test, "χ²", float(r.statistic), int(r.dof), float(r.pvalue), obs, expected)


def _rss(f, x, y) -> float:
    return float(np.sum((y - f.predict(x)) ** 2))


def same_curve(model: str, lines, degree: int = 1) -> CurvesResult:
    """The extra-sum-of-squares F test: is one curve of `model` through all the lines' points
    as good, given its fewer parameters, as a curve through each line? `lines` is [(x, y)].
    F = ((RSS shared − RSS separate) ÷ the parameters added) ÷ (RSS separate ÷ its degrees of
    freedom). Raises ValueError with a reason when it can't."""
    from .fitting import fit
    clean = []
    for x, y in lines:
        x, y = np.asarray(x, float), np.asarray(y, float)
        ok = np.isfinite(x) & np.isfinite(y)
        clean.append((x[ok], y[ok]))
    if len(clean) < 2:
        raise ValueError("Comparing curves needs 2 lines or more")
    fits = [fit(model, x, y, degree) for x, y in clean]          # each says why it can't, if it can't
    k, n = len(fits[0].params), tuple(x.size for x, _ in clean)
    X, Y = np.concatenate([x for x, _ in clean]), np.concatenate([y for _, y in clean])
    shared = fit(model, X, Y, degree)
    rss_sep = sum(_rss(f, x, y) for f, (x, y) in zip(fits, clean))
    rss_one = _rss(shared, X, Y)
    df1, df2 = k * (len(clean) - 1), sum(n) - k * len(clean)
    if df2 < 1:
        raise ValueError(f"Too few points: {k * len(clean) + 1} or more are needed in all")
    if rss_sep <= 0:
        raise ValueError("The separate curves go through every point: there is no scatter to test against")
    F = max(0.0, (rss_one - rss_sep) / df1) / (rss_sep / df2)   # a shared nonlinear fit can land a hair under
    return CurvesResult(model, float(F), (df1, df2), float(S.f.sf(F, df1, df2)), (rss_one, rss_sep), n)
