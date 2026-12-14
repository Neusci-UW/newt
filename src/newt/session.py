"""Sessions on disk.

A session is a folder of numbered trials, `trial_001.h5`, `trial_002.h5`, ..., one per
Record press, with the files kept beside them (pages.json for the groups,
trial_edits.json for edited comments and colors, the saved analysis, the exported
`.mat`). These helpers find the trials and check whether a session can be appended to
with the current config; trialfile.py reads and writes one trial.

A trial recorded before December 2026 is named `block_NNN.h5`. Those files keep their
name (pages.json, trial_edits.json and a video are tied to it) and are listed with the
rest by number, so a session can hold both: block_001 to block_003, then trial_004.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

import numpy as np

from .config import Config
from .trialfile import trial_info

_TRIAL_RE = re.compile(r"(?:trial|block)_(\d+)\.h5")     # block_: recorded before December 2026
# Device-coerced rates differ slightly from the requested rate.
_RATE_TOLERANCE = 0.005


class SessionError(Exception):
    pass


def _trial_number(p: Path) -> int | None:
    m = _TRIAL_RE.fullmatch(p.name)
    return int(m.group(1)) if m else None


def list_trials(folder: str | Path) -> list[Path]:
    """Trial files in a session folder, in trial-number order."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    trials = [p for p in folder.iterdir() if p.is_file() and _trial_number(p) is not None]
    return sorted(trials, key=lambda p: (_trial_number(p), p.name))


def is_session(folder: str | Path) -> bool:
    return bool(list_trials(folder))


_claim_lock = threading.Lock()
_claimed: dict[str, int] = {}          # folder -> the highest trial number handed out


def trial_name(n: int) -> str:
    """The file name of trial number n, as new trials are named."""
    return f"trial_{n:03d}.h5"


def next_trial_path(folder: str | Path, claim: bool = True) -> Path:
    """Path for the next trial. Never reuses a number, even if trials were deleted, nor one
    already handed out (claim) whose file isn't written yet: a trial being split on another
    thread and a recording starting get different numbers. claim=False only looks."""
    with _claim_lock:
        nums = [_trial_number(p) for p in list_trials(folder)]
        key = str(Path(folder).resolve())
        n = max([0, _claimed.get(key, 0)] + [k for k in nums if k is not None]) + 1
        if claim:
            _claimed[key] = n
        return Path(folder) / trial_name(n)


def append_check(folder: str | Path, cfg: Config) -> tuple[list[str], list[str]]:
    """Can new trials recorded with `cfg` be added to this session?

    Returns (problems, warnings). Problems block appending, because the session
    would no longer export as one consistent file. Warnings are allowed but
    worth confirming, e.g. a changed amplifier scale.
    """
    trials = list_trials(folder)
    if not trials:
        return [f"{folder} has no trial_NNN.h5 files, so it isn't a session."], []
    info = trial_info(trials[-1])
    problems, warnings = [], []

    have_phys = [c.physical for c in cfg.channels]
    known = any(info["physical"])                  # imported recordings don't say which input
    if known and info["physical"] != have_phys:
        problems.append(f"Input channels differ: session uses {info['physical']}, "
                        f"config uses {have_phys}.")
    have_names = [c.name for c in cfg.channels]
    if info["channel_names"] != have_names:
        problems.append(f"Channel names differ: session has {info['channel_names']}, "
                        f"config has {have_names}.")
    have_units = [c.units for c in cfg.channels]
    if info["units"] != have_units:
        problems.append(f"Units differ: session has {info['units']}, config has {have_units}.")
    fs = info["sample_rate"]
    if not np.isfinite(fs) or abs(fs - cfg.sample_rate) > _RATE_TOLERANCE * cfg.sample_rate:
        problems.append(f"Sample rate differs: session recorded at {fs:g} Hz, "
                        f"config asks for {cfg.sample_rate:g} Hz.")
    if info["terminal_config"] and info["terminal_config"] != cfg.terminal_config:
        problems.append(f"Wiring differs: session recorded in {info['terminal_config']} mode, "
                        f"config uses {cfg.terminal_config}.")

    if not problems:
        for c, s, o in zip(cfg.channels, info["scale"], info["offset"]):
            if not np.isclose(c.scale, s) or not np.isclose(c.offset, o):
                warnings.append(f"{c.name}: scale/offset changed from {s:g}/{o:g} to "
                                f"{c.scale:g}/{c.offset:g}. Did the amplifier gain change?")
    return problems, warnings


def session_colors(folder: str | Path) -> dict[str, str]:
    """Channel name -> color, as last used in this session (later trials win)."""
    out: dict[str, str] = {}
    for b in list_trials(folder):
        try:
            info = trial_info(b)
        except Exception:
            continue
        out.update(zip(info["channel_names"], info["colors"]))
    return out


def add_recent(recent: list[str], path: str | Path, limit: int = 8) -> list[str]:
    """Move `path` to the front of the recent list, without duplicates."""
    p = str(Path(path).resolve())
    return ([p] + [r for r in recent if r != p])[:limit]
