"""DataPad measurements, like LabChart's DataPad: numbers measured from a time window
of a trace (a recorded trial, or a stimulus group's average).

Each measurement takes the window's samples y (and their times t, in seconds from
the trial's start) and returns one number. Units follow the trace's unit u.
"""
from __future__ import annotations

import numpy as np

# key: (label, unit from the trace's unit u, help)
MEASUREMENTS = {
    "mean": ("Mean", "{u}", "Average value"),
    "max": ("Maximum", "{u}", "Largest value"),
    "min": ("Minimum", "{u}", "Smallest value"),
    "p2p": ("Peak-to-peak", "{u}", "Maximum − minimum"),
    "amp": ("Peak amplitude (from window start)", "{u}", "Largest departure from the value at the window's start "
                                                         "(signed). The start is one sample, so noise is in it"),
    "sd": ("SD", "{u}", "Standard deviation of the samples"),
    "rms": ("RMS", "{u}", "Root mean square"),
    "area": ("Sum", "{u}·ms", "The trace summed over the window, each sample times its ms: the area under the curve (from zero)"),
    "absarea": ("Absolute sum", "{u}·ms", "|trace| summed over the window, each sample times its ms: the area between the curve and zero"),
    "slope": ("Slope", "{u}/ms", "Straight-line fit: the change per ms (mV/ms is V/s)"),
    # times are in ms, as a row's start and a segment's length are: one subtracts from the other. Areas, slopes
    # and rates are per ms too, so a slope times a duration is a change and an area over a duration is a mean
    "tmax": ("Time of maximum", "ms", "Time of the largest value, from the trial's start (measured by phase: "
                                      "from each cycle's start)"),
    "tmin": ("Time of minimum", "ms", "Time of the smallest value, from the trial's start (measured by phase: "
                                      "from each cycle's start)"),
    "when": ("Time to reach value", "ms", "Time from the window's start until the trace reaches the value you give "
                                     "(a number, or a formula of the columns to its left: 0.63 * V_max). Noise "
                                     "can't set it off early: like a Schmitt trigger, it waits until the trace "
                                     "is well past the value"),
    "rise": ("Max rate of rise", "{u}/ms", "Largest rate of change (dV/dt on a voltage channel), sample to sample, per ms"),
    "fall": ("Max rate of fall", "{u}/ms", "Most negative rate of change (dV/dt on a voltage channel), sample to sample, per ms"),
    "freq": ("Dominant frequency", "Hz", "Frequency of the largest peak in the spectrum"),
    "value": ("Value", "{u}", "The value at a point (a window of one moment: its sample)"),
    "start": ("Value at start", "{u}", "The first sample in the window"),
    "end": ("Value at end", "{u}", "The last sample in the window"),
    "spikes": ("Spike count", "", "The action potentials found, in the window"),
    "rate": ("Spike rate", "spikes/s", "The firing rate: spike count ÷ window length"),
    "fit": ("Fit", "{u}", "A curve fitted through the window's samples (the models of Single Plot's Fit), "
                          "and one of its numbers"),
}
SPIKE_KEYS = ("spikes", "rate")
TIME_KEYS = ("tmax", "tmin")           # measurements that are a moment in the trial (ms)


def unit_of(key: str, u: str) -> str:
    return MEASUREMENTS[key][1].format(u=u)


def measure(key: str, t: np.ndarray, y: np.ndarray, fs: float, spike_times=None, value=None) -> float:
    """One measurement of the samples y at times t (s). spike_times: the spikes'
    times (s, same clock as t) for the spike measurements; NaN without them. value: the
    level "when" times the trace to (in the trace's unit)."""
    y = np.asarray(y, float)
    t = np.asarray(t, float)
    ok = np.isfinite(y)
    if key in SPIKE_KEYS:
        if spike_times is None or not len(t):
            return float("nan")
        st = np.asarray(spike_times, float)
        n = int(np.sum((st >= t[0]) & (st <= t[-1])))
        return float(n) if key == "spikes" else n / max(t[-1] - t[0] + 1 / fs, 1e-12)
    if not ok.any():
        return float("nan")
    y, t = y[ok], t[ok]
    if key == "mean":
        return float(y.mean())
    if key == "max":
        return float(y.max())
    if key == "min":
        return float(y.min())
    if key == "p2p":
        return float(y.max() - y.min())
    if key == "amp":
        d = y - y[0]
        return float(d[np.argmax(np.abs(d))])
    if key == "sd":
        return float(y.std(ddof=1)) if len(y) > 1 else float("nan")
    if key == "rms":
        return float(np.sqrt(np.mean(y ** 2)))
    if key == "area":
        return float(np.trapezoid(y, t)) * 1000 if len(y) > 1 else 0.0          # t is in s; the area is per ms
    if key == "absarea":
        return float(np.trapezoid(np.abs(y), t)) * 1000 if len(y) > 1 else 0.0
    if key == "slope":
        return float(np.polyfit(t, y, 1)[0]) / 1000 if len(y) > 1 else float("nan")
    if key == "tmax":
        return float(t[np.argmax(y)]) * 1000
    if key == "tmin":
        return float(t[np.argmin(y)]) * 1000
    if key == "when":
        return _when(t, y, value) * 1000
    if key in ("rise", "fall"):
        if len(y) < 2:
            return float("nan")
        d = np.gradient(y, 1000 / fs)                                         # per ms
        return float(d.max() if key == "rise" else d.min())
    if key == "freq":
        if len(y) < 4:
            return float("nan")
        spec = np.abs(np.fft.rfft(y - y.mean()))
        k = 1 + int(np.argmax(spec[1:]))
        if 1 <= k < len(spec) - 1:                  # between FFT bins: a parabola through the peak
            a, b, c = spec[k - 1], spec[k], spec[k + 1]
            den = a - 2 * b + c
            k = k + (0.5 * (a - c) / den if den else 0.0)
        return float(k * fs / len(y))
    if key == "fit":
        return fit_value(t * 1000, y, *(value or ("exp", 1, "τ")))
    if key in ("start", "value"):
        return float(y[0])
    if key == "end":
        return float(y[-1])
    raise KeyError(key)


def fit_params(model: str, degree: int = 1) -> list[str]:
    """The numbers a model has, as fitting.fit names them."""
    return {"line": ["intercept", "slope"], "exp": ["A", "τ", "C"], "boltzmann": ["bottom", "top", "x½", "k"],
            "power": ["a", "b"], "log": ["a", "b"]}.get(model) or [f"a{k}" for k in range(int(degree) + 1)]


def fit_gives(model: str, degree: int = 1) -> dict[str, str]:
    """What a Fit column can give: {key: label}. Each number, its standard error, its p-value
    (is it different from 0?), then R² and r (a straight line) or R."""
    ps = fit_params(model, degree)
    r = "r" if model == "line" or (model == "poly" and int(degree) == 1) else "R"
    return {**{p: p for p in ps}, **{f"se:{p}": f"SE of {p}" for p in ps},
            **{f"p:{p}": f"p of {p}" for p in ps}, "r2": "R²", "r": r}


FIT_WORDS = {"line": {"slope": "slope (m)", "intercept": "intercept (b)"},
             "exp": {"A": "amplitude (A)", "τ": "time constant (τ)", "C": "final value (C)"},
             "boltzmann": {"x½": "midpoint (x½)", "k": "slope factor (k)"},
             "power": {"a": "multiplier (a)", "b": "exponent (b)"},
             "log": {"a": "multiplier (a)", "b": "offset (b)"}}


def fit_choices(model: str, degree: int = 1) -> dict[str, str]:
    """fit_gives as the menus say it: each number in words, its letter in the model's equation
    (fitting.MODEL_HTML) in parentheses: slope (m), p of slope (m), time constant (τ)."""
    words = FIT_WORDS.get(model, {})
    if model == "poly":
        words = {f"a{k}": "a" + "₀₁₂₃₄₅₆₇₈₉"[k] for k in range(min(int(degree), 9) + 1)}
    out = {}
    for key, text in fit_gives(model, degree).items():
        what, _, p = key.rpartition(":")
        w = words.get(p, p)
        out[key] = f"SE of {w}" if what == "se" else f"p of {w}" if what == "p" else words.get(key, text)
    return out


def fit_unit(model: str, degree: int, get: str, u: str, ux: str = "ms") -> str:
    """The unit of what a Fit column gives, from y's unit u and x's unit ux (time: ms)."""
    def per(k: int) -> str:                               # u over ux to the k
        if not ux:
            return u
        if k == 1 and u == ux:
            return ""                                     # mV per mV: a plain ratio
        x = f"({ux})" if "/" in ux or "·" in ux else ux
        return f"{u or '1'}/{x}" + ("" if k == 1 else {2: "²", 3: "³"}.get(k, f"^{k}"))
    if get in ("r2", "r") or get.startswith("p:"):
        return ""
    p = get.split(":", 1)[-1]
    if model == "poly" and p[:1] == "a" and p[1:].isdigit():
        k = int(p[1:])
        return u if k == 0 else per(k)
    return {"slope": per(1), "τ": ux, "x½": ux, "k": ux}.get(p, "" if model == "power" else u)


def fit_value(x: np.ndarray, y: np.ndarray, model: str, degree: int, get: str) -> float:
    """One number of the curve fitted through y(x) (x: ms, or another channel or column), as Single Plot fits it (fitting.fit).
    NaN when it can't be fitted."""
    from . import fitting
    try:
        f = fitting.fit(model, x, y, int(degree))
    except (ValueError, RuntimeError, np.linalg.LinAlgError, TypeError):
        return float("nan")
    if get == "r2":
        return float(f.r2)
    if get == "r":
        r = float(np.sqrt(max(f.r2, 0.0)))
        return -r if len(f.params) == 2 and model in ("line", "poly") and f.params[1] < 0 else r
    what, _, p = get.rpartition(":")
    if p not in f.names:
        return float("nan")
    k = f.names.index(p)
    return float(f.errors[k] if what == "se" else f.pvalues()[k] if what == "p" else f.params[k])


def _when(t: np.ndarray, y: np.ndarray, value) -> float:
    """The time (s) from the first sample until y reaches value, found as a Schmitt trigger
    finds it, so noise can't set it off early: it counts once y is past value by a band of 3×
    the noise (worked out from the sample-to-sample steps), and the crossing is where a line
    fitted through the samples since y was last short of value by the band meets value. NaN if
    it never gets past, or there is no value."""
    if value is None or not np.isfinite(value) or len(y) < 2:
        return float("nan")
    start = float(np.median(y[:max(1, min(len(y) // 20, 25))]))
    side = np.sign(value - start)
    if side == 0:
        return 0.0
    d = side * (y - value)                          # below 0 short of the value, above 0 past it
    noise = float(np.median(np.abs(np.diff(y)))) / (0.6745 * np.sqrt(2))     # the steps' MAD, as an SD
    band = min(3 * noise, 0.5 * abs(value - start))
    past = np.nonzero(d >= band)[0]
    if not len(past):
        return float("nan")
    k = int(past[0])                                # triggered: past it by the band
    if k == 0:
        return 0.0
    short = np.nonzero(d[:k] <= -band)[0]
    j = int(short[-1]) if len(short) else 0         # armed: the last sample short of it by the band
    tc = float("nan")
    if k - j >= 2:
        slope, at0 = np.polyfit(t[j:k + 1] - t[j], y[j:k + 1], 1)
        if side * slope > 0:
            tc = t[j] + (value - at0) / slope
    if not np.isfinite(tc):                         # two samples, or a line going the wrong way
        tc = t[j] + d[j] / (d[j] - d[k]) * (t[k] - t[j])
    return float(min(max(tc, t[j]), t[k]) - t[0])


def window(t: np.ndarray, start: float | None, end: float | None) -> slice:
    """The samples of t (sorted, s) from start to end (None: the trial's start/end)."""
    i0 = 0 if start is None else int(np.searchsorted(t, start, "left"))
    i1 = len(t) if end is None else int(np.searchsorted(t, end, "right"))
    return slice(i0, max(i0, i1))
