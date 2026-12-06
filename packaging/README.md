# Installers

Publishing a release on GitHub builds `NEWT-<version>.dmg` (macOS, Apple silicon) and
`NEWT-Setup-<version>.exe` (Windows) and attaches them to it: see
`.github/workflows/release.yml`. The files here are what it runs:

- `newt.spec`: the PyInstaller recipe (NEWT.app, or the NEWT folder on Windows)
- `launch.py`: the script it starts from (`python -m newt`)
- `newt.iss`: the Inno Setup script that turns the Windows folder into an installer

The installed NEWT keeps its `config.toml` and `data/` in **Documents/Newt**, made on first
start from the repo's `config.toml`. Windows records from the NI device; macOS starts
simulated, because NI-DAQmx doesn't run there.

To build the Mac app here: `.venv/bin/pip install pyinstaller`, then
`.venv/bin/pyinstaller --noconfirm packaging/newt.spec` (it lands in `dist/NEWT.app`).

## Release notes template

Paste this into each release's description.

> **Mac:** open the .dmg and drag NEWT to Applications. The first time, macOS says it can't
> check NEWT: click Done, then open System Settings → Privacy & Security, scroll down and
> click **Open Anyway**.
>
> **Windows:** run NEWT-Setup. If Windows says it protected your PC, click **More info →
> Run anyway**. To record from the USB-6003, install
> [NI-DAQmx](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html) too.
>
> Your recordings and settings are in Documents/Newt.
