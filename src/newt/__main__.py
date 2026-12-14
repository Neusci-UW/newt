import argparse
import os
import sys

from . import config


def _installed_home(file):
    """An installed Newt (the .dmg, or the Windows installer) has no repo folder to start in:
    it keeps its config.toml and data/ in Documents/Newt, starting from the bundled config.
    That config records from the NI device on Windows; elsewhere, where NI-DAQmx doesn't
    run, it starts simulated. Returns the file to open, made absolute before the move."""
    from pathlib import Path
    home = Path.home() / "Documents" / "Newt"
    home.mkdir(parents=True, exist_ok=True)
    cfg = home / "config.toml"
    if not cfg.exists():
        text = Path(__file__).with_name("config.toml").read_text(encoding="utf-8")
        if sys.platform != "win32":
            text = text.replace('backend = "nidaqmx"', 'backend = "simulated"', 1)
        cfg.write_text(text, encoding="utf-8")
    file = str(Path(file).resolve()) if file else None
    os.chdir(home)
    return file


def main(argv=None):
    ap = argparse.ArgumentParser(prog="newt", description=__doc__)
    ap.add_argument("file", nargs="?", help="a .newt file (or session folder, or .mat) to open")
    ap.add_argument("-c", "--config", default="config.toml")
    ap.add_argument("--backend", choices=["nidaqmx", "multichannelio", "simulated", "audio"],
                    help="override the backend in the config")
    ap.add_argument("--audio-device", help="audio backend: the input device (name, or part of it)")
    ap.add_argument("--list-devices", action="store_true", help="list NI and audio devices and exit")
    args = ap.parse_args(argv)

    if args.list_devices:
        try:
            import nidaqmx.system
            for d in nidaqmx.system.System.local().devices:
                print(f"{d.name}: {d.product_type}  AI: {[c.name for c in d.ai_physical_chans]}")
        except Exception as e:
            print(f"NI-DAQmx: {e}")
        from . import audio
        for d in audio.devices("input"):
            print(f"audio input: {d['name']} ({d['channels']} in, {d['rate']:,.0f} Hz)")
        return 0

    link = None
    if (args.file or "").lower().startswith("newt:"):   # a class join link (joinlink.py), not a file
        link, args.file = args.file, None
    if getattr(sys, "frozen", False) and args.config == "config.toml":
        args.file = _installed_home(args.file)
    cfg = config.load(args.config)
    if args.audio_device is not None:
        cfg.audio_device = args.audio_device
    if args.backend:
        cfg.backend = args.backend
        if cfg.backend == "audio":
            from . import audio
            audio.use_audio_channels(cfg)
        config.validate(cfg)
    from .gui import run
    return run(cfg, config_path=args.config, open_path=args.file, link=link)


if __name__ == "__main__":
    sys.exit(main())
