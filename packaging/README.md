# Installers

Every push to main that changes the app publishes a new version on GitHub (v0.1.0 →
v0.1.1 → …) with `NEWT-<version>.dmg` (macOS, Apple silicon) and
`NEWT-Setup-<version>.exe` (Windows) attached: see `.github/workflows/release.yml`. Work on
a branch until it's ready; pushing a branch releases nothing. To start a new line (0.2.0,
1.0.0), set `__version__` in `src/newt/__init__.py`. The files here are what it runs:

- `newt.spec`: the PyInstaller recipe (NEWT.app, or the NEWT folder on Windows)
- `launch.py`: the script it starts from (`python -m newt`)
- `newt.iss`: the Inno Setup script that turns the Windows folder into an installer
- `latest_json.py`: writes `latest.json`, which installed copies read to offer the update (`src/newt/updater.py`)
- `release-notes.md`: each release's description (what to click past the unsigned-app warnings)

The installed NEWT keeps its `config.toml` and `data/` in **Documents/Newt**, made on first
start from the repo's `config.toml`. Windows records from the NI device; macOS starts
simulated, because NI-DAQmx doesn't run there.

To build the Mac app here: `.venv/bin/pip install pyinstaller`, then
`.venv/bin/pyinstaller --noconfirm packaging/newt.spec` (it lands in `dist/NEWT.app`).
