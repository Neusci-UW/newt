"""Export a session to a NetCDF file (.nc) for Python: every trial in one labeled array.

One line opens it, already organized, with no Newt needed (pip install xarray h5netcdf):

    import xarray as xr
    ds = xr.open_dataset("lab1.nc")
    vm = ds.signal.sel(channel="Vm")                      # trials × time
    vm.groupby("group").mean("trial").plot.line(x="time") # each group's average
    trials = ds.reset_coords().drop_dims(["channel", "time"]).to_dataframe()   # one row per trial

The layout:

  signal   (trial, channel, time) float32   in the channel's units, divided by its amplifier
                                             gain; trials shorter than the longest end in NaN
  time     (time,)     seconds from the start of the trial
  channel  (channel,)  channel names; units(channel), gain(channel) beside them
  trial    (trial,)    the trial's file name (trial_001, ...), in recording order
  group    (trial,)    its group in the Trials list ("Pulse 5 V"; "" when not grouped)
  series   (trial,)    the name typed for it on the Record page ("Cell 1")
  start_time (trial,)  when it was recorded (ISO 8601)
  n_samples  (trial,)  how many of its samples are real (the rest are padding)
  comments   (trial,)  its comments, "0.512 s: text" one per line

The stimulus is a channel like any other. All trials must share one sample rate.
Written with h5netcdf, so it's an HDF5 file too: h5py, MATLAB and R read it as well.

Command line:  python -m newt.ncexport session.nc trial_001.h5 trial_002.h5 ...
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import h5netcdf
import h5py
import numpy as np

from . import __version__, groupsfile, trialfile
from .units import symbols

STR = h5py.string_dtype()
HOW_TO_LOAD = "import xarray as xr; ds = xr.open_dataset(path)   # pip install xarray h5netcdf"


def to_netcdf(paths: list[str | Path], out_path: str | Path,
              groups: dict[str, str] | None = None) -> Path:
    """Write the trials at `paths` (trial_NNN.h5) to `out_path`. `groups`: {trial file stem:
    its group's name}, as the Trials list shows them; trials not in it get ""."""
    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("No trials to export.")
    out = Path(out_path)
    groups = groups or {}
    gains = groupsfile.load(paths[0].parent)["gains"]

    infos = [trialfile.trial_info(p) for p in paths]
    rates = {round(i["sample_rate"], 6) for i in infos}
    if len(rates) > 1:
        raise ValueError("The trials have different sample rates (" + ", ".join(f"{r:g}" for r in sorted(rates))
                         + " Hz): export the trials of one rate at a time.")
    fs = infos[0]["sample_rate"]
    names, units = [], {}                       # every channel any trial has, in the order first seen
    for i in infos:
        for n, u in zip(i["channel_names"], i["units"]):
            if n not in units:
                names.append(n)
                units[n] = symbols(u, unit=True)
    n_time = max(i["n_samples"] for i in infos)
    gain = np.array([float(gains.get(n, 1.0) or 1.0) for n in names])

    tmp = out.with_name(out.name + ".part")     # never a half-written file under the real name
    with h5netcdf.File(tmp, "w") as f:
        f.dimensions = {"trial": len(paths), "channel": len(names), "time": n_time}
        f.attrs.update({
            "title": out.stem, "source": f"Newt {__version__}", "created": datetime.now().isoformat(timespec="seconds"),
            "sample_rate": fs, "device": infos[0]["device"], "how_to_load": HOW_TO_LOAD,
        })
        v = f.create_variable("time", ("time",), "f8", data=np.arange(n_time) / fs)
        v.attrs.update({"units": "s", "long_name": "time from the start of the trial"})
        f.create_variable("channel", ("channel",), STR, data=np.array(names, dtype=object))
        f.create_variable("units", ("channel",), STR, data=np.array([units[n] for n in names], dtype=object))
        v = f.create_variable("gain", ("channel",), "f8", data=gain)
        v.attrs["long_name"] = "amplifier gain the channel was divided by"
        f.create_variable("trial", ("trial",), STR, data=np.array([p.stem for p in paths], dtype=object))
        for key, vals in (("group", [groups.get(p.stem, "") for p in paths]),
                          ("series", [i.get("series", "") for i in infos]),
                          ("start_time", [i["start_time"] for i in infos])):
            f.create_variable(key, ("trial",), STR, data=np.array(vals, dtype=object))
        f.create_variable("n_samples", ("trial",), "i8", data=np.array([i["n_samples"] for i in infos]))
        comments = f.create_variable("comments", ("trial",), STR)
        sig = f.create_variable("signal", ("trial", "channel", "time"), "f4", fillvalue=np.float32(np.nan),
                                chunks=(1, 1, min(n_time, 1 << 20)), compression="gzip", compression_opts=4,
                                shuffle=True)
        sig.attrs["long_name"] = "recorded signal, in the channel's units"
        # labels xarray attaches to the signal, so it can be grouped and selected by them
        sig.attrs["coordinates"] = "units gain group series start_time n_samples comments"
        for k, p in enumerate(paths):           # one trial at a time: a long session needn't fit in memory
            b = trialfile.read_trial(p)
            for c, n in enumerate(b["channel_names"]):
                j = names.index(n)
                sig[k, j, :b["data"].shape[1]] = b["data"][c] / gain[j]
            comments[k] = "\n".join(f"{t:.3f} s: {text}" for t, text in sorted(b["comments"]))
    tmp.replace(out)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2:
        print(__doc__.split("Command line:")[1].strip())
        return 2
    out = to_netcdf(argv[1:], argv[0])
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
