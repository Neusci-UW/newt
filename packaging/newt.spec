# PyInstaller recipe for the installed NEWT: NEWT.app on macOS, a NEWT folder on Windows
# (which newt.iss wraps into an installer). From the repo root, after `pip install . pyinstaller`:
#
#     pyinstaller --noconfirm packaging/newt.spec
#
# The release workflow (.github/workflows/release.yml) runs this on every GitHub release.
import importlib.util
import os
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src" / "newt"
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
VERSION = os.environ.get("NEWT_VERSION") or PROJECT["project"]["version"]

# The same files `pip install .` puts beside the code (pyproject's package-data), and the
# config a first start copies to Documents/Newt (see __main__.py).
datas = [(str(f), str(Path("newt") / f.parent.relative_to(SRC)))
         for pattern in PROJECT["tool"]["setuptools"]["package-data"]["newt"]
         for f in sorted(SRC.glob(pattern)) if f.is_file()]
datas.append((str(ROOT / "config.toml"), "newt"))
if importlib.util.find_spec("nidaqmx"):
    datas += collect_data_files("nidaqmx")

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=collect_submodules("newt", filter=lambda name: not name.startswith("newt.web")),
    excludes=["tkinter", "PyQt5", "PySide2", "PySide6", "IPython", "pytest", "webview"],
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    sys.path.insert(0, str(ROOT / "tools"))
    from make_mac_app import icns, info_plist
    icon = Path(workpath) / "newt.icns"
    icon.parent.mkdir(parents=True, exist_ok=True)
    icns(icon)
else:
    icon = SRC / "icons" / "icon.ico"

exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NEWT", icon=str(icon),
          console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="NEWT", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(coll, name="NEWT.app", icon=str(icon), bundle_identifier="edu.uw.neuroscience.newt",
                 version=VERSION, info_plist=info_plist(VERSION))
