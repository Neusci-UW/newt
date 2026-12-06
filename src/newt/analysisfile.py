"""Analysis work saved with a session, beside its recordings (which it never changes):
analysis.json has the settings, analysis_spikes.npz the spikes found, and analysis_figures.npz
the figures' long lists of numbers (a chart's lines, point by point: megabytes as JSON, which
every save would write again). Blocks are kept by file stem, so the file still means the same
if blocks are added or removed.
"""
from __future__ import annotations

import hashlib
import json
import threading
import zipfile
from pathlib import Path

import numpy as np

from . import analysis as A

FILE, SPIKES, FIGURES = "analysis.json", "analysis_spikes.npz", "analysis_figures.npz"
HEAVY = ("figure", "plot_canvas")   # Single Plot's figure and the Figure Canvas: their long lists go in FIGURES
LONG = 64               # numbers in a list before it's kept there
REF = "$npz"            # in the JSON, where such a list was: {"$npz": its name in FIGURES}
BOARD = "board"         # the HTML front end's charts (web/charts.py): kept when the Qt app saves
PAD_CHARTS = "pad_charts"   # the HTML DataPad's charts of one column against another (web/pad.py): kept too
KEPT = (BOARD, PAD_CHARTS)
LOCK = threading.RLock()  # one change at a time: the HTML front end saves its parts from several threads


def exists(folder: str | Path) -> bool:
    return (Path(folder) / FILE).exists()


def save(folder: str | Path, state: dict, events: A.Events | None, stems: list[str]) -> None:
    folder = Path(folder)
    with LOCK:
        saved = _read(folder)
        state = {**{k: saved[k] for k in KEPT if k in saved and k not in state}, **state}
        _write(folder, state)
        save_spikes(folder, events, stems)


def _packed(part, new: dict, refs: set):
    """`part` with each long list of numbers (all floats, or all whole numbers) swapped for a
    {REF: name}. The name is made of what's in the list, so the same list is kept once, and one
    that hasn't changed isn't written again. `new` gets the lists met (as arrays, by name), `refs`
    every name used."""
    if isinstance(part, dict):
        if len(part) == 1 and REF in part:            # (as it was read: still in FIGURES)
            refs.add(part[REF])
            return part
        return {k: _packed(v, new, refs) for k, v in part.items()}
    if not isinstance(part, (list, tuple)):
        return part
    kinds = set(map(type, part))
    if len(part) >= LONG and (kinds == {int} or all(issubclass(k, float) for k in kinds)):
        try:
            a = np.asarray(part, dtype=np.int64 if kinds == {int} else np.float64)
        except OverflowError:                         # whole numbers too big for it: left where they are
            return part
        name = a.dtype.char + hashlib.blake2b(a.tobytes(), digest_size=12).hexdigest()
        new[name] = a
        refs.add(name)
        return {REF: name}
    return [_packed(v, new, refs) for v in part] if kinds & {dict, list, tuple} else part


def _unpacked(part, lists):
    if isinstance(part, dict):
        if len(part) == 1 and REF in part:
            return lists(part[REF])
        return {k: _unpacked(v, lists) for k, v in part.items()}
    if isinstance(part, list) and set(map(type, part)) & {dict, list}:
        return [_unpacked(v, lists) for v in part]
    return part


def _put_lists(folder: Path, state: dict) -> dict:
    """`state` as it's written: its figures' long lists in FIGURES (written only if a list is
    new, or one has gone)."""
    new, refs = {}, set()
    state = {**state, **{k: _packed(state[k], new, refs) for k in HEAVY if k in state}}
    path = folder / FIGURES
    have, kept = set(), {}
    if refs or path.exists():
        try:
            with np.load(path) as z:
                have = set(z.files)
                if (refs & have) | set(new) == have:  # nothing to add or drop
                    return state
                kept = {n: z[n] for n in refs & have if n not in new}
        except (OSError, ValueError, EOFError, zipfile.BadZipFile):
            pass                                      # none yet (or it can't be read): written new
    arrays = {**kept, **new}
    if not arrays:
        path.unlink(missing_ok=True)
        return state
    tmp = path.with_name(FIGURES + ".tmp")
    with tmp.open("wb") as f:
        np.savez(f, **arrays)
    tmp.replace(path)
    return state


def _with_lists(folder: Path, state: dict) -> dict:
    """`state` as it's used: the lists FIGURES keeps put back where they were (a list that's
    missing there comes back empty)."""
    opened, got = [], {}

    def lists(name: str) -> list:
        if not opened:                                # the file's opened when a list is first wanted
            try:
                opened.append(np.load(folder / FIGURES))
            except (OSError, ValueError, EOFError, zipfile.BadZipFile):
                opened.append(None)
        if name not in got:
            try:
                got[name] = opened[0][name] if opened[0] is not None else None
            except (KeyError, OSError, ValueError, zipfile.BadZipFile):
                got[name] = None
        return [] if got[name] is None else got[name].tolist()

    try:
        return {**state, **{k: _unpacked(state[k], lists) for k in HEAVY if k in state}}
    finally:
        if opened and opened[0] is not None:
            opened[0].close()


def _write(folder: Path, state: dict) -> None:
    """analysis.json, whole or not at all: a reader never finds it half written. The figures'
    long lists go in FIGURES first, so what the JSON names is there."""
    state = _put_lists(folder, state)
    tmp = folder / (FILE + ".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(folder / FILE)


def save_spikes(folder: str | Path, events: A.Events | None, stems: list[str]) -> None:
    """analysis_spikes.npz: the spikes found (none: the file goes)."""
    spikes = Path(folder) / SPIKES
    with LOCK:
        if events is None:
            spikes.unlink(missing_ok=True)
            return
        tmp = spikes.with_name(SPIKES + ".tmp")
        with tmp.open("wb") as f:
            np.savez_compressed(f, stem=np.array(stems)[events.block], t=events.t, unit=events.unit,
                                amplitude=events.amplitude, waves=events.waves, wave_t_ms=events.wave_t_ms,
                                level=events.level, duration_s=events.duration_s,
                                notes=np.array(events.notes, dtype=str))
        tmp.replace(spikes)


def load(folder: str | Path, stems: list[str]) -> tuple[dict, A.Events | None]:
    """(the settings, the spikes) saved in this folder, without any in blocks that are gone."""
    folder = Path(folder)
    with LOCK:
        state = json.loads((folder / FILE).read_text(encoding="utf-8"))
        if isinstance(state, dict):
            state = _with_lists(folder, state)
    if not (folder / SPIKES).exists():
        return state, None
    where = {s: i for i, s in enumerate(stems)}
    with np.load(folder / SPIKES) as d:
        keep = np.array([s in where for s in d["stem"]], bool)
        return state, A.Events(block=np.array([where[s] for s in d["stem"][keep]], int), t=d["t"][keep],
                               unit=d["unit"][keep], amplitude=d["amplitude"][keep], waves=d["waves"][keep],
                               wave_t_ms=d["wave_t_ms"], level=float(d["level"]), duration_s=float(d["duration_s"]),
                               notes=[str(n) for n in d["notes"]])


def _read(folder: Path) -> dict:
    """analysis.json as it's written (the figures' long lists still in FIGURES); {} if there's
    none (or it can't be read)."""
    try:
        state = json.loads((Path(folder) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def read_state(folder: str | Path) -> dict:
    """The settings saved in this folder, without the spikes; {} if there are none (or they
    can't be read)."""
    folder = Path(folder)
    with LOCK:
        return _with_lists(folder, _read(folder))


def save_part(folder: str | Path, key: str, value) -> None:
    """Change one part of the saved settings (as the HTML front end saves its charts),
    leaving the rest, and the spikes, as they are."""
    save_parts(folder, {key: value})


def save_parts(folder: str | Path, parts: dict) -> None:
    """Change some parts of the saved settings at once, leaving the rest as they are."""
    folder = Path(folder)
    with LOCK:
        state = _read(folder)                         # (the lists FIGURES has stay there)
        state.update(parts)
        _write(folder, state)
