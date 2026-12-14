"""A trial's video on disk: trial_NNN.mp4 beside trial_NNN.h5, lined up by
trial_NNN.video.json (time in the trial = time in the video + offset_s + nudge_s).
The Qt camera panel (video.py) writes them; it and the HTML front end play them."""
from __future__ import annotations

import json
from pathlib import Path


def sidecar(trial: Path) -> Path:
    return Path(trial).with_suffix(".video.json")


def video_of(trial: Path) -> tuple[Path, float] | None:
    """(video file, offset_s) recorded with this trial, or None."""
    meta = sidecar(trial)
    if not meta.exists():
        return None
    try:
        d = json.loads(meta.read_text())
        f = Path(trial).parent / d["file"]
        return (f, float(d.get("offset_s", 0.0)) + float(d.get("nudge_s", 0.0))) if f.exists() else None
    except (ValueError, KeyError, OSError):
        return None


def save_nudge(trial: Path, nudge_s: float) -> None:
    meta = sidecar(trial)
    d = json.loads(meta.read_text())
    d["nudge_s"] = float(nudge_s)
    meta.write_text(json.dumps(d, indent=1))


def video_ms(t_trial: float, offset_s: float) -> int:
    """Where in the video (ms) a time in the trial (s) is."""
    return max(0, int(round((t_trial - offset_s) * 1000)))
