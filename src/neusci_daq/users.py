"""Who's using Newt: a name picked at launch (no password), so each person's quests, chart
layouts and windows are their own. Guest keeps nothing. The computer's own settings (the
DAQ setup, the board folder, the theme, each session's stimulus channel) stay shared."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time

from pyqtgraph.Qt import QtCore, QtWidgets

ORG, APP = "neusci", "neusci-daq-visualizer"
GUEST = ""                     # the guest's name: nothing kept
ENV = "NEWT_USER"              # set by Switch User for the relaunch, so it doesn't ask again
# Keys that belong to the computer, not the person (a key, or a prefix ending in /).
MACHINE = ("daq_setup", "board_folder", "plot_theme", "live_input", "lessons_live",
           "lessons_live_course", "users", "stim_channel/")


def _machine(key: str) -> bool:
    return any(key == k or (k.endswith("/") and key.startswith(k)) for k in MACHINE)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "user"


class UserSettings(QtCore.QSettings):
    """The computer's settings, with every key but MACHINE's kept in the person's own store."""

    def __init__(self, name: str):
        super().__init__(ORG, APP)
        self.user = name
        if name == GUEST:
            self._dir = tempfile.mkdtemp(prefix="newt-guest-")
            self._own = QtCore.QSettings(os.path.join(self._dir, "guest.ini"), QtCore.QSettings.Format.IniFormat)
        else:
            self._dir = None
            self._own = QtCore.QSettings(ORG, f"{APP}.user.{_slug(name)}")

    def value(self, key, default=None, type=None):   # noqa: A002 (QSettings' own name)
        store = self if _machine(key) else self._own
        args = (key, default) if type is None else (key, default, type)
        return QtCore.QSettings.value(store, *args)

    def setValue(self, key, value):
        (QtCore.QSettings.setValue(self, key, value) if _machine(key) else self._own.setValue(key, value))

    def remove(self, key):
        (QtCore.QSettings.remove(self, key) if _machine(key) else self._own.remove(key))

    def sync(self):
        QtCore.QSettings.sync(self)
        self._own.sync()
        if self._dir:
            shutil.rmtree(self._dir, ignore_errors=True)


# -- the list of people on this computer ---------------------------------------------------------
def people(s: QtCore.QSettings) -> list[dict]:
    try:
        v = json.loads(str(s.value("users", "[]") or "[]"))
        return [p for p in v if isinstance(p, dict) and p.get("name")]
    except ValueError:
        return []


def _used(s: QtCore.QSettings, name: str) -> None:
    rest = [p for p in people(s) if p["name"].lower() != name.lower()]
    s.setValue("users", json.dumps([{"name": name, "used": time.time()}, *rest]))


def _when(t: float) -> str:
    days = int((time.time() - t) // 86400)
    return "last used today" if days < 1 else "last used yesterday" if days < 2 else \
        f"last used {time.strftime('%A', time.localtime(t))}" if days < 7 else \
        f"last used {time.strftime('%-d %b', time.localtime(t))}"


class SignInDialog(QtWidgets.QDialog):
    """Who's using Newt? Pick a name, type a new one, or use Newt as a guest."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Newt")
        self.name: str | None = None
        machine = QtCore.QSettings(ORG, APP)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(32, 28, 32, 24)
        v.setSpacing(10)
        title = QtWidgets.QLabel("Who's using Newt?")
        f = title.font()
        f.setPointSizeF(f.pointSizeF() * 1.6)
        f.setBold(True)
        title.setFont(f)
        v.addWidget(title)
        v.addWidget(QtWidgets.QLabel("Your quests, chart layouts and windows are kept under your name."))
        for p in people(machine)[:12]:
            b = QtWidgets.QPushButton(f"{p['name']}    ·    {_when(float(p.get('used', 0)))}")
            b.setStyleSheet("text-align: left; padding: 10px 14px;")
            b.clicked.connect(lambda _=False, n=p["name"]: self._pick(n))
            v.addWidget(b)
        row = QtWidgets.QHBoxLayout()
        self.edit = QtWidgets.QLineEdit()
        self.edit.setPlaceholderText("Your name")
        self.edit.returnPressed.connect(self._typed)
        go = QtWidgets.QPushButton("Start")
        go.setDefault(True)
        go.clicked.connect(self._typed)
        row.addWidget(self.edit, 1)
        row.addWidget(go)
        v.addSpacing(6)
        v.addLayout(row)
        guest = QtWidgets.QPushButton("Use as guest (starts fresh, keeps nothing)")
        guest.setFlat(True)
        guest.clicked.connect(lambda: self._pick(GUEST))
        v.addWidget(guest)
        note = QtWidgets.QLabel("Not a password: anyone at this computer can pick any name. "
                                "Switch later from File ▸ Switch User…")
        note.setWordWrap(True)
        note.setEnabled(False)
        v.addWidget(note)
        self.setMinimumWidth(460)
        self.edit.setFocus()

    def _typed(self) -> None:
        name = " ".join(self.edit.text().split())
        if name:
            known = {p["name"].lower(): p["name"] for p in people(QtCore.QSettings(ORG, APP))}
            self._pick(known.get(name.lower(), name))

    def _pick(self, name: str) -> None:
        self.name = name
        self.accept()


def sign_in(parent=None) -> UserSettings | None:
    """Ask who's using Newt (unless Switch User already did); None if the window was closed."""
    name = os.environ.pop(ENV, None)
    if name is None:
        d = SignInDialog(parent)
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted or d.name is None:
            return None
        name = d.name
    s = UserSettings(name)
    if name != GUEST:
        _used(s, name)
    return s


def relaunch_as(name: str) -> None:
    """Start a new Newt for `name` (this one is closing)."""
    args = [*sys.argv[1:]] if getattr(sys, "frozen", False) else ["-m", "neusci_daq", *sys.argv[1:]]
    env = QtCore.QProcessEnvironment.systemEnvironment()
    env.insert(ENV, name)
    p = QtCore.QProcess()
    p.setProgram(sys.executable)
    p.setArguments(args)
    p.setProcessEnvironment(env)
    p.startDetached()


def pick_other(parent) -> str | None:
    """Switch User: the name picked, or None if cancelled."""
    d = SignInDialog(parent)
    return d.name if d.exec() == QtWidgets.QDialog.DialogCode.Accepted else None
