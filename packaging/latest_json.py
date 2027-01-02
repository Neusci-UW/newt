"""Writes latest.json, which an installed Newt reads to see if there's a newer one (updater.py):

    python packaging/latest_json.py 0.1.6 files      # files/ holds both installers
"""
import hashlib
import json
import sys
from pathlib import Path


def entry(path: Path) -> dict:
    with open(path, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    return {"size": path.stat().st_size, "sha256": sha}


version, folder = sys.argv[1], Path(sys.argv[2])
(folder / "latest.json").write_text(json.dumps({
    "version": version,
    "files": {"mac": entry(folder / f"NEWT-{version}.dmg"),
              "windows": entry(folder / f"NEWT-Setup-{version}.exe")}}, indent=2) + "\n", encoding="utf-8")
