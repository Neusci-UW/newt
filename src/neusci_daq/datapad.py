"""DataPad measurements, like LabChart's DataPad: numbers measured from a time window
of a trace (a recorded block, or a stimulus group's average).

Each measurement takes the window's samples y (and their times t, in seconds from
the block's start) and returns one number. Units follow the trace's unit u.
"""
from __future__ import annotations

import numpy as np

# key: (label, unit from the trace's unit u, help)
MEASUREMENTS = {
    "mean": ("Mean", "{u}", "Average value"),
    "max": ("Maximum", "{u}", "Largest value"),
    "min": ("Minimum", "{u}", "Smallest value"),
    "p2p": ("Peak-to-peak", "{u}", "Maximum − minimum"),
    "amp": ("Amplitude from start", "{u}", "Largest departure from the value at the window's start (signed)"),
    "sd": ("SD", "{u}", "Standard deviation of the samples"),
    "rms": ("RMS", "{u}", "Root mean square"),
    "area": ("Area", "{u}·s", "Integral of the trace over the window (from zero)"),
    "absarea": ("Absolute area", "{u}·s", "Integral of |trace|"),
    "slope": ("Slope", "{u}/s", "Straight-line fit"),
    # times are in ms, as a row's start and a segment's length are: one subtracts from the other
    "tmax": ("Time of maximum", "ms", "Time of the largest value, from the trial's start (measured by phase: "
                                      "from each cycle's start)"),
    "tmin": ("Time of minimum", "ms", "Time of the smallest value, from the trial's start (measured by phase: "
                                      "from each cycle's start)"),
    "tau": ("Time constant (τ)", "ms", "Of one exponential fitted through the window, from its first sample: "
                                       "start the window where the rise or fall starts"),
    "rise": ("Max rate of rise", "{u}/s", "Largest dV/dt"),
    "fall": ("Max rate of fall", "{u}/s", "Most negative dV/dt"),
    "freq": ("Main frequency", "Hz", "Frequency of the largest peak in the spectrum"),
    "value": ("Value", "{u}", "The value at a point (a window of one moment: its sample)"),
    "start": ("Value at start", "{u}", "The first sample in the window"),
    "end": ("Value at end", "{u}", "The last sample in the window"),
    "spikes": ("Spike count", "", "The action potentials found, in the window"),
    "rate": ("Spike rate", "/s", "Spike count ÷ window length"),
}
SPIKE_KEYS = ("spikes", "rate")
TIME_KEYS = ("tmax", "tmin")           # measurements that are a moment in the trial (ms)


def unit_of(key: str, u: str) -> str:
    return MEASUREMENTS[key][1].format(u=u)


def measure(key: str, t: np.ndarray, y: np.ndarray, fs: float, spike_times=None) -> float:
    """One measurement of the samples y at times t (s). spike_times: the spikes'
    times (s, same clock as t) for the spike measurements; NaN without them."""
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
        return float(np.trapezoid(y, t)) if len(y) > 1 else 0.0
    if key == "absarea":
        return float(np.trapezoid(np.abs(y), t)) if len(y) > 1 else 0.0
    if key == "slope":
        return float(np.polyfit(t, y, 1)[0]) if len(y) > 1 else float("nan")
    if key == "tmax":
        return float(t[np.argmax(y)]) * 1000
    if key == "tmin":
        return float(t[np.argmin(y)]) * 1000
    if key == "tau":
        return _tau(t, y) * 1000
    if key in ("rise", "fall"):
        if len(y) < 2:
            return float("nan")
        d = np.gradient(y, 1 / fs)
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
    if key in ("start", "value"):
        return float(y[0])
    if key == "end":
        return float(y[-1])
    raise KeyError(key)


def _tau(t: np.ndarray, y: np.ndarray) -> float:
    """The time constant (s) of y = y_end − A·e^(−t/τ) fitted through the window by least
    squares, t from the window's first sample. NaN when the window holds no rise or fall
    to fit (too few samples, flat, or a τ far longer than the window)."""
    if len(y) < 8:
        return float("nan")
    from scipy.optimize import curve_fit
    k = max(1, len(y) // 2000)                      # a long window: every k-th sample is plenty
    t, y = t[::k] - t[0], y[::k]
    tail = y[-max(2, len(y) // 10):]
    end, amp = float(tail.mean()), float(tail.mean() - y[0])
    if amp == 0 or t[-1] <= 0:
        return float("nan")
    past = np.nonzero((y - y[0]) / amp >= 1 - np.exp(-1))[0]     # the first guess: where it is 63% there
    guess = float(t[past[0]]) if len(past) and past[0] > 0 else float(t[-1]) / 5
    try:
        (_, _, tau), _ = curve_fit(lambda x, e, a, tau: e - a * np.exp(-x / tau), t, y,
                                   p0=(end, amp, max(guess, float(t[1]))), maxfev=2000)
    except (RuntimeError, ValueError):
        return float("nan")
    return float(tau) if 0 < tau < 10 * t[-1] else float("nan")


def window(t: np.ndarray, start: float | None, end: float | None) -> slice:
    """The samples of t (sorted, s) from start to end (None: the block's start/end)."""
    i0 = 0 if start is None else int(np.searchsorted(t, start, "left"))
    i1 = len(t) if end is None else int(np.searchsorted(t, end, "right"))
    return slice(i0, max(i0, i1))
