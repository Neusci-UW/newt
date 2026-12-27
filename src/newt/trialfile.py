"""One trial's file, trial_NNN.h5: everything that knows its layout.

  /raw_volts   (n_channels, N) float32   -- unscaled ADC volts
  /t           (N,) float64              -- only for software-timed backends
  /comments    compound(t, sample_index, text)  -- the comments typed while recording
  attrs: sample_rate, hardware_timed, device, backend, start_time,
         channel_names, physical, units, scale, offset, colors, stimuli,
         input_range (n_channels, 2): each input's lowest and highest volts, when the device has them

A trial file is written once, while it's recorded (recorder.py) or imported (matfile.py),
and never opened for writing again: the original recording doesn't change. What you change
afterwards, a trial's comments and its channels' colors, is kept beside it in
trial_edits.json, and reading a trial puts those over what the file holds:

  {"comments": {"trial_003": [{"t", "sample_index", "text"}]},
   "colors":   {"trial_003": {"Channel 1": "#e69f00"}}}
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import h5py
import numpy as np

from .colors import PALETTE, normalize_color

EDITS = "trial_edits.json"
LIMIT_EDGE = 0.01        # a sample within this much of the input range's width of either end is at the limit
# trials recorded before the range was saved: the device's own (the USB-6003's is fixed; audio is full scale ±1)
_KNOWN_RANGES = {"nidaqmx": (-10.0, 10.0), "multichannelio": (-10.0, 10.0), "audio": (-1.0, 1.0)}
COMMENT_DT = np.dtype([("t", "f8"), ("sample_index", "i8"), ("text", h5py.string_dtype())])


# -- the comments dataset --------------------------------------------------------------------
def decode_comments(rows) -> list[dict]:
    out = []
    for c in rows:
        text = c["text"]
        out.append({"t": float(c["t"]), "sample_index": int(c["sample_index"]),
                    "text": text.decode() if isinstance(text, bytes) else str(text)})
    return out


def write_comments_dataset(f: h5py.File, comments: list[dict]) -> None:
    """Rewrite the comments of a file being written (sorted by time)."""
    rows = sorted(comments, key=lambda c: c["t"])
    if "comments" in f:
        del f["comments"]
    ds = f.create_dataset("comments", shape=(len(rows),), maxshape=(None,), dtype=COMMENT_DT)
    for i, c in enumerate(rows):
        ds[i] = (float(c["t"]), int(c["sample_index"]), str(c["text"]))


def stimuli_count(path: str | Path) -> int:
    """How many stimuli were sent during a trial (0 if it can't be read)."""
    try:
        with h5py.File(path, "r") as f:
            return len(json.loads(f.attrs.get("stimuli", "[]")))
    except (OSError, ValueError, TypeError):
        return 0


def write_window(src: str | Path, dest: str | Path, lo: int, hi: int, attrs: dict,
                 comments: list[dict]) -> Path:
    """A new trial file of samples lo:hi of trial `src`, as recorded: its attributes with
    `attrs` put over them, and `comments` ({t, sample_index, text}, from the window's
    start). For splitting a trial into a trial per stimulus; `src` doesn't change."""
    dest = Path(dest)
    with h5py.File(src, "r") as f, h5py.File(dest, "w") as g:
        raw = f["raw_volts"][:, lo:hi]
        g.create_dataset("raw_volts", data=raw, maxshape=(raw.shape[0], None),
                         chunks=(raw.shape[0], max(1, min(raw.shape[1], 1024))))
        if "t" in f:
            t = f["t"][lo:hi]
            g.create_dataset("t", data=t - (t[0] if t.size else 0.0), maxshape=(None,))
        write_comments_dataset(g, comments)
        for k, v in f.attrs.items():
            g.attrs[k] = v
        for k, v in attrs.items():
            g.attrs[k] = v
    return dest


def comment_rows(comments: list[dict]) -> np.ndarray:
    rows = np.zeros(len(comments), dtype=COMMENT_DT)
    for k, c in enumerate(sorted(comments, key=lambda c: c["t"])):
        rows[k] = (float(c["t"]), int(c["sample_index"]), str(c["text"]))
    return rows


# -- edits kept beside the trials -------------------------------------------------------------
_edits_read: dict[str, tuple[tuple, dict]] = {}     # the edits file -> (its time and size, what it holds)


def _edits(folder: str | Path) -> dict:
    """A folder's edits as its file holds them, read again only when the file has changed: every
    trial of a session asks, each time the Trials lists are filled. Not to be changed."""
    p = os.path.join(folder, EDITS)
    try:
        st = os.stat(p)
    except OSError:
        _edits_read.pop(p, None)
        return {}
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _edits_read.get(p)
    if hit is None or hit[0] != stamp:
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        hit = _edits_read[p] = (stamp, d if isinstance(d, dict) else {})
    return hit[1]


def load_edits(folder: str | Path) -> dict:
    d = _edits(folder)
    return {"comments": dict(d.get("comments", {})), "colors": dict(d.get("colors", {}))}


def _save_edits(folder: Path, d: dict) -> None:
    d = {k: v for k, v in d.items() if v}
    p = Path(folder) / EDITS
    _edits_read.pop(os.path.join(folder, EDITS), None)
    if not d:
        p.unlink(missing_ok=True)
        return
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    tmp.replace(p)


def with_edits(path: str | Path, trial: dict) -> dict:
    """A trial as read (read_trial or trial_info), with its edited comments and colors."""
    path = Path(path)
    edits = _edits(path.parent)
    comments = edits.get("comments", {}).get(path.stem)
    colors = edits.get("colors", {}).get(path.stem)
    if comments is None and not colors:
        return trial
    out = dict(trial)
    if comments is not None:
        if "comments" in out:
            out["comments"] = [(float(c["t"]), str(c["text"])) for c in sorted(comments, key=lambda c: c["t"])]
        if "n_comments" in out:
            out["n_comments"] = len(comments)
    if colors:
        out["colors"] = [colors.get(n, c) for n, c in zip(out["channel_names"], out["colors"])]
    return out


# -- the input limit ----------------------------------------------------------------------------
def at_limit(volts: np.ndarray, limits) -> np.ndarray:
    """Which channels of `volts` (channels, samples, as the device measured them) reach their
    input limit: `limits` is each one's (lowest, highest) V. A device can't measure past its
    range, so a trace that gets there is cut off flat (clipped) and what's measured from it is
    wrong. One pass for the highest and lowest sample: cheap enough for every read of a
    running acquisition."""
    lim = np.asarray(limits, float).reshape(-1, 2)
    if volts.ndim != 2 or volts.shape[0] != len(lim) or not volts.shape[1]:
        return np.zeros(len(lim), bool)
    edge = LIMIT_EDGE * (lim[:, 1] - lim[:, 0])
    return (volts.max(axis=1) >= lim[:, 1] - edge) | (volts.min(axis=1) <= lim[:, 0] + edge)


def limit_note(hits: list[tuple[str, tuple[float, float]]]) -> str:
    """For the status line: "Vm is at the ±10 V input limit: it may be clipped". `hits` is
    [(channel, (lowest, highest) V)]; "" when there are none."""
    if not hits:
        return ""
    names = ", ".join(h[0] for h in hits)
    ranges = {(float(lo), float(hi)) for _, (lo, hi) in hits}
    lo, hi = next(iter(ranges))
    size = "" if len(ranges) > 1 else f"±{hi:g} V " if lo == -hi else f"{lo:g} to {hi:g} V "
    return f"{names} {'is' if len(hits) == 1 else 'are'} at the {size}input limit: {'it' if len(hits) == 1 else 'they'} may be clipped"


def _limits(attrs, n: int) -> np.ndarray | None:
    """Each channel's input range (n, 2) in V: what the file says, else its device's when
    that's known; None when it isn't (an imported or simulated trial)."""
    if "input_range" in attrs:
        lim = np.asarray(attrs["input_range"], float)
        return lim if lim.shape == (n, 2) else None
    known = _KNOWN_RANGES.get(str(attrs["backend"]) if "backend" in attrs else "")
    return np.tile(np.asarray(known, float), (n, 1)) if known else None


# -- reading ------------------------------------------------------------------------------------
def _samples_and_times(f: h5py.File) -> tuple[np.ndarray, np.ndarray | None]:
    """The samples and (software-timed only) their times, the same length. A recording the
    program died in is whole up to its last flush (recorder.FLUSH_S), but the two datasets
    can be cut a read apart: the longer one is trimmed."""
    raw = f["raw_volts"][:]
    if "t" not in f:
        return raw, None
    t = f["t"][:]
    n = min(raw.shape[1], t.size)
    return raw[:, :n], t[:n]


def _colors(attrs, n: int) -> list[str]:
    """Saved trace colors, or palette colors for trials recorded before colors were saved."""
    saved = [str(c) for c in attrs["colors"]] if "colors" in attrs else []
    out = []
    for i in range(n):
        try:
            out.append(normalize_color(saved[i]))
        except (IndexError, ValueError):
            out.append(normalize_color(PALETTE[i % len(PALETTE)]))
    return out


def series_name(a, stimuli=None) -> str:
    """A trial's series, from its file's attributes `a`: the Series name typed on the Record page
    ("Cell 1"). Trials from before that existed have no label: the name typed for their stimulus was it."""
    if "label" in a:
        return str(a["label"]).strip()
    if stimuli is None:
        stimuli = json.loads(a.get("stimuli", "[]"))
    return next((n for s in stimuli if (n := str((s.get("settings") or {}).get("name", "")).strip())), "")


def file_info(path: str | Path) -> dict:
    """What the file says of itself, without loading its data (no edits)."""
    with h5py.File(path, "r") as f:
        a = f.attrs
        n = f["raw_volts"].shape[1]
        fs = float(a["sample_rate"])
        return {
            "channel_names": [str(x) for x in a["channel_names"]],
            "physical": [str(x) for x in a["physical"]],
            "units": [str(x) for x in a["units"]],
            "scale": [float(x) for x in a["scale"]],
            "offset": [float(x) for x in a["offset"]],
            "colors": _colors(a, len(a["channel_names"])),
            "sample_rate": fs,
            "n_samples": int(n),
            "duration_s": n / fs if fs > 0 else float("nan"),
            "n_comments": int(f["comments"].shape[0]),
            "start_time": str(a["start_time"]),
            "device": str(a["device"]),
            "backend": str(a["backend"]),
            "terminal_config": str(a["terminal_config"]) if "terminal_config" in a else None,
            "label": str(a["label"]) if "label" in a else "",     # the Series name, e.g. "Cell 1" (Record page)
            "series": series_name(a),
            "board": json.loads(a["board"]) if "board" in a else [],   # the breadboard's parts (recorder.board_parts)
        }


def trial_info(path: str | Path) -> dict:
    """Metadata of one trial, without loading its data, with your edits."""
    return with_edits(path, file_info(path))


def read_file(path: str | Path) -> dict:
    """One trial as the file holds it, scaled, as float32 to keep memory down (no edits)."""
    with h5py.File(path, "r") as f:
        a = f.attrs
        fs = float(a["sample_rate"])
        raw, t = _samples_and_times(f)
        raw = raw.astype(np.float32, copy=False)
        scale = np.asarray(a["scale"], dtype=np.float32)[:, None]
        offset = np.asarray(a["offset"], dtype=np.float32)[:, None]
        data = raw * scale + offset
        if t is None:
            t = np.arange(raw.shape[1], dtype=np.float64) / fs
        lim = _limits(a, raw.shape[0])
        hits = np.flatnonzero(at_limit(raw, lim)) if lim is not None else ()
        comments = [(float(c["t"]), c["text"].decode() if isinstance(c["text"], bytes) else str(c["text"]))
                    for c in f["comments"][:]]
        return {
            "t": t, "data": data, "comments": comments, "sample_rate": fs,
            "channel_names": [str(x) for x in a["channel_names"]],
            "units": [str(x) for x in a["units"]],
            "scale": [float(x) for x in a["scale"]],
            "backend": str(a["backend"]) if "backend" in a else "",
            "colors": _colors(a, len(a["channel_names"])),
            "terminal_config": str(a["terminal_config"]) if "terminal_config" in a else None,
            "duration_s": float(t[-1]) if t.size else 0.0,
            "stimuli": json.loads(a.get("stimuli", "[]")),      # what was sent (Recorder.add_stimulus)
            "series": series_name(a),
            "old_names": "label" not in a,      # an older trial: its stimulus's name was its series (series_name)
            "board": json.loads(a.get("board", "[]")),          # the breadboard's parts (recorder.board_parts)
            # channels that reach their input limit, [(name, (lowest, highest) V)]: see limit_note
            "at_limit": [(str(a["channel_names"][k]), (float(lim[k, 0]), float(lim[k, 1]))) for k in hits],
        }


def read_trial(path: str | Path) -> dict:
    """One trial for review, with your edits."""
    return with_edits(path, read_file(path))


def load_recording(path: str | Path) -> dict:
    """A trial in full precision, with scaling applied, for export: arrays, the comments
    (as rows of COMMENT_DT, with your edits) and the file's attributes."""
    with h5py.File(path, "r") as f:
        a = dict(f.attrs)
        raw, t = _samples_and_times(f)
        raw = raw.astype("f8")
        scale = np.asarray(a["scale"])[:, None]
        offset = np.asarray(a["offset"])[:, None]
        if t is None:
            t = np.arange(raw.shape[1]) / a["sample_rate"]
        rows = f["comments"][:]
    edited = load_edits(Path(path).parent)["comments"].get(Path(path).stem)
    return {"t": t, "data": raw * scale + offset, "raw_volts": raw,
            "comments": comment_rows(edited) if edited is not None else rows, "attrs": a}


def read_comments(path: str | Path) -> list[dict]:
    """A trial's comments as [{t, sample_index, text}], in time order, with your edits."""
    path = Path(path)
    edited = load_edits(path.parent)["comments"].get(path.stem)
    if edited is not None:
        return sorted((dict(c) for c in edited), key=lambda c: c["t"])
    with h5py.File(path, "r") as f:
        return sorted(decode_comments(f["comments"][:]), key=lambda c: c["t"])


# -- changing (beside the file) ------------------------------------------------------------------
def write_comments(path: str | Path, comments: list[dict]) -> None:
    """Set a trial's comments. The file keeps the ones typed while recording; these are
    kept beside it, in trial_edits.json."""
    path = Path(path)
    d = load_edits(path.parent)
    d["comments"][path.stem] = [{"t": float(c["t"]), "sample_index": int(c["sample_index"]), "text": str(c["text"])}
                                for c in sorted(comments, key=lambda c: c["t"])]
    _save_edits(path.parent, d)


def recolor_trials(trials, colors: dict[str, str]) -> list[Path]:
    """Set the color of channels (by name) of these trials, beside their files. Returns the
    trials that couldn't be read."""
    failed, by_folder = [], {}
    for b in trials:
        b = Path(b)
        try:
            names = file_info(b)["channel_names"]
        except Exception:
            failed.append(b)
            continue
        d = by_folder.setdefault(b.parent, load_edits(b.parent))
        mine = dict(d["colors"].get(b.stem, {}))
        mine.update({n: normalize_color(colors[n]) for n in names if n in colors})
        d["colors"][b.stem] = mine
    for folder, d in by_folder.items():
        _save_edits(folder, d)
    return failed


def rescale_trials(trials, name: str, units: str, scale: float) -> list[Path]:
    """Give channel `name` of these trials a new unit and scale (units per volt at the input),
    in the files themselves: the recorded volts stay as they were, so it can be changed back.
    Its offset follows the scale. Returns the trials that couldn't be changed."""
    failed = []
    for b in trials:
        b = Path(b)
        try:
            with h5py.File(b, "r+") as f:
                a = f.attrs
                names = [str(x) for x in a["channel_names"]]
                if name not in names:
                    continue
                k = names.index(name)
                sc, off = [float(x) for x in a["scale"]], [float(x) for x in a["offset"]]
                un = [str(x) for x in a["units"]]
                if sc[k]:
                    off[k] *= scale / sc[k]
                sc[k], un[k] = float(scale), units
                a["scale"], a["offset"], a["units"] = sc, off, un
        except Exception:
            failed.append(b)
    return failed


# -- writing a whole trial at once (imports) -----------------------------------------------------
def write_trial(path: Path, data: np.ndarray, rate: float, names: list[str], units: list[str], colors: list[str],
                comments: list[tuple[float, str]], start_time: str, **attrs) -> None:
    """One trial in the layout the recorder writes, with the data already in its units."""
    n = len(names)
    with h5py.File(path, "w") as f:
        f.create_dataset("raw_volts", data=data.astype(np.float32), maxshape=(n, None),
                         chunks=(n, max(1, min(4096, data.shape[1]))))
        rows = np.zeros(len(comments), dtype=COMMENT_DT)
        for k, (t, text) in enumerate(comments):
            rows[k] = (float(t), int(round(t * rate)), text)
        f.create_dataset("comments", data=rows, maxshape=(None,))
        a = f.attrs
        a["sample_rate"] = rate
        a["hardware_timed"] = True
        a["device"], a["backend"] = "", "imported"
        a["start_time"] = start_time
        a["channel_names"] = names
        a["physical"] = [""] * n
        a["units"] = units
        a["scale"] = [1.0] * n                 # the values are already in their units
        a["offset"] = [0.0] * n
        a["colors"] = colors
        for k, v in attrs.items():
            a[k] = v
