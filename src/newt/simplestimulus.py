"""Simple Stimulus's stimulus in plain Python: the pulse types, their settings, and the
Stimulus each sends (volts at the output). Shared by the Qt page (simplestimpage.py) and the
HTML front end; moved here from simplestimpage.py, unchanged."""
from __future__ import annotations

from dataclasses import replace

from .stim import Stimulus, new_part, to_segments

MODES = (("single", "Single pulse"), ("pair", "Pulse pair"), ("train", "Train"),
         ("sine", "Sine wave"), ("triangle", "Triangle wave"))
WAVES = ("sine", "triangle")
# "pre" is Pre/Post stim: the time before the stimulus and, the same again, after it ("post"
# follows it, and isn't shown). Each stimulus is saved as a trial of exactly that long.
FIELDS = {"single": ("pre", "level", "width", "offset"),
          "pair": ("pre", "level", "width", "interval", "offset"),
          "train": ("pre", "level", "width", "rate", "count", "offset"),
          "sine": ("pre", "level", "freq", "dur", "offset"),
          "triangle": ("pre", "level", "freq", "dur", "offset")}
MARKED = {"single": ("level", "width"), "pair": ("level", "interval"), "train": ("level", "rate", "count"),
          "sine": ("level", "freq", "dur"), "triangle": ("level", "freq", "dur")}
NAMES = {"level": "Amplitude", "width": "Width", "interval": "Interval", "rate": "Rate", "count": "Pulses",
         "freq": "Frequency", "dur": "Duration", "offset": "Offset", "pre": "Pre/Post stim", "post": "Post-stim"}
MAX_CYCLES = 500               # a triangle wave is made of ramps: 3 per cycle
DELAY_MS = 2.0                 # the default pre-stim: 0 V before the first pulse, so the stimulus has a clear start
# A pulse is 1 s wide to begin with, so a pair's Interval, a train's Rate and Every start slow
# enough for pulses that long: closer together than one pulse, there is no stimulus to send.
DEFAULTS = dict(mode="single", level=1.0, width=1000.0, interval=2000.0, rate=0.5, count=5,
                every=10.0, freq=10.0, dur=500.0, offset=0.0,
                windows=True, before=0.0, after=0.0, repeats=0, pre=1000.0, post=1000.0, name="")


def triangle_parts(amp_v: float, freq_hz: float, dur_ms: float, pre_ms: float = DELAY_MS) -> list[dict]:
    """A triangle wave around 0 V as ramp segments: up to +amp, down to −amp, back to 0,
    for as many whole cycles as fit in `dur_ms` (at least one)."""
    period = 1000.0 / freq_hz
    cycles = max(1, min(MAX_CYCLES, round(dur_ms / period)))
    ramp = lambda a, b, ms: {"kind": "ramp", "start": a, "level": b, "dur": ms, "d_level": "", "d_dur": ""}
    parts = [{"kind": "base", "level": 0.0, "dur": pre_ms, "d_level": "", "d_dur": ""}]
    for _ in range(cycles):
        parts += [ramp(0.0, amp_v, period / 4), ramp(amp_v, -amp_v, period / 2), ramp(-amp_v, 0.0, period / 4)]
    return parts


def shape(v: dict, scale: float = 1.0) -> Stimulus:
    """A pulse, two, a train, or a wave, before the offset (`v`: DEFAULTS' keys; levels in
    the stimulator's units, `scale` of them to a volt)."""
    mode = v["mode"]
    amp, freq, dur = v["level"] / scale, v["freq"], v["dur"]
    pre = float(v.get("pre", DELAY_MS))
    if mode == "sine":
        return Stimulus(shape="sine", delay_ms=pre, amplitude_v=amp, freq_hz=freq, duration_ms=dur)
    if mode == "triangle":
        return Stimulus(shape="segments", parts=triangle_parts(amp, freq, dur, pre))
    count = {"single": 1, "pair": 2}.get(mode, int(v["count"]))
    interval = {"single": 100.0, "pair": v["interval"]}.get(mode, 1000.0 / v["rate"])
    return Stimulus(shape="pulse", delay_ms=pre, amplitude_v=amp, width_ms=v["width"], count=count,
                    interval_ms=interval)


def stimulus(v: dict, scale: float = 1.0) -> Stimulus:
    """What Stimulate sends, in volts at the output, on its offset (from the first sample to
    the last, pre-stim and post-stim included; the output goes back to 0 V after)."""
    s = to_segments(shape(v, scale))
    post = float(v.get("post", 0.0))
    parts = [p for p in s.parts if not (p.get("kind") == "base" and not p.get("dur"))]     # a 0 ms pre-stim
    if post > 0:
        parts.append(new_part("base", dur=post))
    s = replace(s, parts=parts, name=str(v.get("name", "")).strip())
    off = v["offset"] / scale
    return replace(s, parts=[{**p, "offset": off} for p in s.parts]) if off else s


def time_text(ms: float) -> str:
    """A time in ms as the stimulator's boxes show it: "0.2 ms", "500 ms", "10 s"."""
    return f"{ms / 1000:g} s" if abs(ms) >= 1000 * (1 - 1e-9) else f"{ms:g} ms"


def describe(v: dict, units: str = "V") -> str:
    mode = v["mode"]
    off = f" · offset {v['offset']:g} {units}" if v["offset"] else ""
    pre, post = float(v.get("pre", DELAY_MS)), float(v.get("post", 0.0))
    if pre == post:
        off += f" · pre/post {time_text(pre)}"
    elif pre != DELAY_MS or post:                # (saved before Pre/Post stim was one setting)
        off += f" · pre {time_text(pre)} · post {time_text(post)}"
    if mode in WAVES:
        return (f"{'Sine' if mode == 'sine' else 'Triangle'} {v['level']:g} {units} · "
                f"{v['freq']:g} Hz · {time_text(v['dur'])}" + off)
    s = f"{v['level']:g} {units} · {time_text(v['width'])}"
    if mode == "pair":
        s += f" · pair {time_text(v['interval'])} apart"
    elif mode == "train":
        s += f" · {int(v['count'])} at {v['rate']:g} Hz"
    return s + off
