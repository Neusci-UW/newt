"""Curve fitting for the DataPad: a straight line, polynomials of any degree and a few curves
physiology labs use (exponential decay for time constants, Boltzmann for activation,
power and log laws).

fit(model, x, y, degree) returns a Fit with the parameters, a readable equation,
R² and a predict function. Plain numpy and scipy, so it's tested without a window.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from scipy.optimize import curve_fit

MODELS = {
    "line": "Linear",
    "poly": "Polynomial",
    "exp": "Exponential decay/rise",
    "boltzmann": "Boltzmann (sigmoid)",
    "power": "Power law",
    "log": "Logarithmic",
}

# each model's equation as math, for the panel under the Model selector (as in the Plots guide)
MODEL_HTML = {
    "line": "<i>y</i> = <i>m</i>&thinsp;<i>x</i> + <i>b</i>",
    "poly": "<i>y</i> = <i>a</i><sub>0</sub> + <i>a</i><sub>1</sub><i>x</i> + … + <i>a</i><sub><i>n</i></sub><i>x</i><sup><i>n</i></sup>",
    "exp": "<i>y</i> = <i>A</i>&thinsp;<i>e</i><sup>−(<i>x</i> − <i>x</i><sub>0</sub>)/<i>τ</i></sup> + <i>C</i>",
    "boltzmann": "<i>y</i> = bottom + (top − bottom) / (1 + <i>e</i><sup>(<i>x</i><sub>½</sub> − <i>x</i>)/<i>k</i></sup>)",
    "power": "<i>y</i> = <i>a</i>&thinsp;<i>x</i><sup><i>b</i></sup>",
    "log": "<i>y</i> = <i>a</i>&thinsp;ln&thinsp;<i>x</i> + <i>b</i>",
}


@dataclass
class Fit:
    model: str
    names: list[str]
    params: np.ndarray
    errors: np.ndarray                      # standard errors of the parameters
    equation: str
    r2: float
    n: int
    predict: Callable[[np.ndarray], np.ndarray] = field(repr=False)
    html: str = ""                          # the equation as math: italic letters, real superscripts
    eq_at: Callable | None = field(default=None, repr=False)      # (significant figures) → equation
    html_at: Callable | None = field(default=None, repr=False)    # (significant figures) → html

    def equation_sig(self, sig: int = 4) -> str:
        return self.eq_at(sig) if self.eq_at else self.equation

    def html_sig(self, sig: int = 4) -> str:
        return self.html_at(sig) if self.html_at else self.html

    def table(self) -> list[tuple[str, float, float]]:
        return list(zip(self.names, self.params.tolist(), self.errors.tolist()))

    def pvalues(self) -> list[float]:
        """Each parameter's two-sided p-value against 0: t = value ÷ its standard error, with
        n − (the number of parameters) degrees of freedom. NaN where there is no error to go by."""
        from .stats import t_pvalue
        df = self.n - len(self.params)
        return [t_pvalue(v / e, df) if e > 0 and np.isfinite(e) else float("nan")
                for v, e in zip(self.params.tolist(), self.errors.tolist())]


def _r2(y, yhat) -> float:
    ss = np.sum((y - y.mean()) ** 2)
    return float(1 - np.sum((y - yhat) ** 2) / ss) if ss > 0 else float("nan")


def _g(v: float, sig: int = 4) -> str:
    return f"{v:.{sig}g}"


def _n(v: float, sig: int = 4) -> str:
    """A number as math: 4 significant figures, big and small ones as m × 10ⁿ, a true minus."""
    v = float(v)
    if not np.isfinite(v):
        return "?"
    if v == 0 or 1e-3 <= abs(v) < 1e4:
        t = f"{v:.{sig}g}"
    else:
        m, e = f"{v:.{sig - 1}e}".split("e")
        m = m.rstrip("0").rstrip(".")
        t = f"{m}&thinsp;×&thinsp;10<sup>{int(e)}</sup>"
    return t.replace("-", "−")


def _sum(terms: list[tuple[float, str]], sig: int = 4) -> str:
    """c₀·body₀ + c₁·body₁ …, each sign written once (− 3, not + −3); a body is HTML."""
    out = ""
    for k, (c, body) in enumerate(terms):
        sign = "−" if c < 0 else "+"
        num = _n(abs(c), sig)
        piece = num if not body else (body if num == "1" else f"{num}&thinsp;{body}")
        out += (("−" if sign == "−" else "") + piece) if k == 0 else f" {sign} {piece}"
    return out or "0"


def _math(body: str) -> str:
    return f"<span style='font-family:\"Times New Roman\", Times, serif; font-size:large'><i>y</i> = {body}</span>"


X = "<i>x</i>"


def fit(model: str, x, y, degree: int = 1) -> Fit:
    """Fit y(x). Raises ValueError with a reason when it can't."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if model in ("line", "poly"):               # a straight line: a degree-1 polynomial, its two numbers named
        degree = 1 if model == "line" else int(degree)
        if len(x) < degree + 1:
            raise ValueError("A straight line needs at least 2 points" if model == "line" else
                             f"A degree-{degree} polynomial needs at least {degree + 1} points")
        if np.ptp(x) == 0 and degree > 0:
            raise ValueError("All the x values are the same")
        x0, sx = x.mean(), (np.ptp(x) / 2 or 1.0)       # fitted in u = (x − x0)/sx for accuracy
        u = (x - x0) / sx
        cu = np.polyfit(u, y, degree)[::-1]              # in powers of u, increasing
        to_x = np.polynomial.Polynomial([-x0 / sx, 1 / sx])
        T = np.zeros((degree + 1, degree + 1))           # powers of u -> powers of x (coef = T @ cu)
        for k in range(degree + 1):
            ck = (to_x ** k).coef
            T[:len(ck), k] = ck
        coef = T @ cu                                    # shown in powers of x; never evaluated from these
        U = np.vander(u, degree + 1, increasing=True)
        dof = len(x) - degree - 1
        err = np.full(degree + 1, np.nan)
        if dof > 0:
            with np.errstate(all="ignore"):
                resid = np.sum((y - U @ cu) ** 2) / dof
                cov = T @ (np.linalg.pinv(U.T @ U) * resid) @ T.T
            err = np.sqrt(np.abs(np.diag(cov)))
        names = ["intercept", "slope"] if model == "line" else [f"a{k}" for k in range(degree + 1)]
        reach = max(np.abs(x).max(), 1e-300)             # a term this much smaller than the biggest is round-off
        size = np.abs(coef) * reach ** np.arange(degree + 1)
        shown = size > 1e-10 * size.max()

        def eq_of(sig, coef=coef):
            terms = [_g(coef[0], sig)] + [f"{_g(coef[k], sig)}·x" + (f"^{k}" if k > 1 else "")
                                          for k in range(1, degree + 1)]
            terms = [t for k, t in enumerate(terms) if shown[k]] or ["0"]
            return "y = " + " + ".join(reversed(terms)).replace("+ -", "− ")

        def html_of(sig, coef=coef):
            return _math(_sum([(coef[k], X + (f"<sup>{k}</sup>" if k > 1 else "") if k else "")
                               for k in range(degree, -1, -1) if shown[k]], sig))

        def predict(xx, cu=cu, x0=x0, sx=sx):            # in u, where it was fitted: no round-off
            return np.polynomial.polynomial.polyval((np.asarray(xx, float) - x0) / sx, cu)
        return Fit(model, names, coef, err, eq_of(4), _r2(y, predict(x)), len(x), predict, html_of(4),
                   eq_of, html_of)

    if len(x) < 4:
        raise ValueError("Needs at least 4 points")
    if model == "exp":
        x0 = x.min()

        def f(xx, a, tau, c):
            return a * np.exp(-(xx - x0) / tau) + c
        order = np.argsort(x)
        p0 = (y[order][0] - y[order][-1], np.ptp(x) / 3 or 1.0, y[order][-1])
        names = ["A", "τ", "C"]
        eq_of = lambda p, q=4: f"y = {_g(p[0], q)}·e^(−(x − {_g(x0, q)})/{_g(p[1], q)}) + {_g(p[2], q)}"
        html_of = lambda p, q=4: _math(_sum([(p[0], f"<i>e</i><sup>−({X} − {_n(x0, q)})&thinsp;/&thinsp;{_n(p[1], q)}</sup>"
                                                  if x0 else f"<i>e</i><sup>−{X}&thinsp;/&thinsp;{_n(p[1], q)}</sup>"),
                                              (p[2], "")], q))
    elif model == "boltzmann":
        def f(xx, bottom, top, x50, k):
            return bottom + (top - bottom) / (1 + np.exp(np.clip((x50 - xx) / k, -500, 500)))
        rising = np.corrcoef(x, y)[0, 1] >= 0
        p0 = (y.min(), y.max(), np.median(x), (np.ptp(x) / 10 or 1.0) * (1 if rising else -1))
        names = ["bottom", "top", "x½", "k"]
        eq_of = lambda p, q=4: (f"y = {_g(p[0], q)} + ({_g(p[1], q)} − {_g(p[0], q)}) / "
                                f"(1 + e^(({_g(p[2], q)} − x)/{_g(p[3], q)}))")
        html_of = lambda p, q=4: _math(f"{_n(p[0], q)} + ({_sum([(p[1], ''), (-p[0], '')], q)}) / "
                                       f"(1 + <i>e</i><sup>({_n(p[2], q)} − {X})&thinsp;/&thinsp;{_n(p[3], q)}</sup>)")
    elif model == "power":
        if (x <= 0).any() or (y <= 0).any():
            raise ValueError("A power law needs every x and y above zero")
        b, la = np.polyfit(np.log(x), np.log(y), 1)

        def f(xx, a, b):
            return a * np.power(xx, b)
        p0 = (np.exp(la), b)
        names = ["a", "b"]
        eq_of = lambda p, q=4: f"y = {_g(p[0], q)}·x^{_g(p[1], q)}"
        html_of = lambda p, q=4: _math(f"{_n(p[0], q)}&thinsp;{X}<sup>{_n(p[1], q)}</sup>")
    elif model == "log":
        if (x <= 0).any():
            raise ValueError("A log fit needs every x above zero")

        def f(xx, a, b):
            return a * np.log(xx) + b
        p0 = tuple(np.polyfit(np.log(x), y, 1))
        names = ["a", "b"]
        eq_of = lambda p, q=4: f"y = {_g(p[0], q)}·ln(x) + {_g(p[1], q)}"
        html_of = lambda p, q=4: _math(_sum([(p[0], f"ln&thinsp;{X}"), (p[1], "")], q))
    else:
        raise ValueError(f"Unknown model {model!r}")
    try:
        p, cov = curve_fit(f, x, y, p0=p0, maxfev=20000)
    except (RuntimeError, ValueError) as e:
        raise ValueError(f"The fit didn't converge ({e})") from None
    err = np.sqrt(np.abs(np.diag(cov))) if np.all(np.isfinite(cov)) else np.full(len(p), np.nan)
    predict = lambda xx, p=p: f(np.asarray(xx, float), *p)
    return Fit(model, names, p, err, eq_of(p), _r2(y, predict(x)), len(x), predict, html_of(p),
               lambda q: eq_of(p, q), lambda q: html_of(p, q))
