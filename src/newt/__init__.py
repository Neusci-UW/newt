"""Newt: a LabChart-style recorder, stimulator and analysis app for teaching labs. It records
from NI USB-600x DAQs, USB audio or its own simulators, and carries the course's lessons."""
__version__ = "0.1.3"
__published__ = "2026-12-12"      # the day this version came out: change with __version__
# The installers overwrite both lines above with the release's own version and date
# (.github/workflows/release.yml). Run from a git checkout, the newest v-tag wins instead,
# so pulling a new release updates the version by itself: "0.1.3", or "0.1.3+5" five
# commits after it.


def _from_git():
    import os, subprocess, sys
    if getattr(sys, "frozen", False):
        return None
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if not os.path.exists(os.path.join(root, ".git")):
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def git(*args):
        return subprocess.run(("git", "-C", root) + args, capture_output=True, text=True,
                              timeout=2, creationflags=flags).stdout.strip()
    try:
        tag, ahead, _ = git("describe", "--tags", "--match", "v[0-9]*", "--long").rsplit("-", 2)
        day = git("log", "-1", "--format=%cs", tag)
    except Exception:
        return None
    version = tag[1:] + (f"+{ahead}" if ahead != "0" else "")
    return version, day or __published__


_git = _from_git()
if _git:
    __version__, __published__ = _git
