"""Offers a newer Newt when there is one, and downloads it.

An installed Newt (the .dmg or the Windows installer) reads latest.json from the newest
GitHub release a few seconds after it starts (packaging/latest_json.py makes the file;
.github/workflows/release.yml attaches it). A newer version is offered: Update, Later (not
again for a day) or Skip this version. Update downloads the installer and checks it against
the SHA-256 in latest.json. Then, once the user says so:

  Windows   Newt closes, the installer runs by itself and opens Newt again
  Mac       Newt closes and the disk image opens, to drag NEWT onto Applications

Nothing is shown while recording or while a stimulus or protocol runs. A failed check at
start-up (no internet, say) is silent. Run from the repo, none of this happens: git pull.
Later and Skip are kept for the computer, not the user.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import __version__, users

RELEASES = "https://github.com/Neusci-UW/newt/releases"
LATEST = f"{RELEASES}/latest/download/latest.json"
FIRST_MS = 12_000                 # after the window opens: the other start-up notices come first
BUSY_MS = 30_000                  # recording or stimulating: look again this much later
LATER_S = 24 * 60 * 60
_LATER, _SKIP = "update_later", "update_skip"


def installed() -> bool:
    """Whether this is an installed Newt that a release can replace."""
    return bool(getattr(sys, "frozen", False)) and sys.platform in ("darwin", "win32")


def numbers(version: str) -> tuple[int, ...]:
    """"0.1.10" → (0, 1, 10), so it comes after 0.1.9. () if it isn't a plain version."""
    return tuple(int(n) for n in version.split(".")) if re.fullmatch(r"\d+(\.\d+){1,3}", version) else ()


def read_latest(text: bytes | str, platform: str = sys.platform) -> dict | None:
    """latest.json as {version, name, size, sha256, url} for this system, or None if it's no good."""
    try:
        data = json.loads(text)
        version = str(data["version"])
        f = data["files"]["windows" if platform == "win32" else "mac"]
        size, sha = int(f["size"]), str(f["sha256"]).lower()
    except (ValueError, KeyError, TypeError):
        return None
    if not numbers(version) or size <= 0 or not re.fullmatch(r"[0-9a-f]{64}", sha):
        return None
    name = f"NEWT-Setup-{version}.exe" if platform == "win32" else f"NEWT-{version}.dmg"
    return {"version": version, "name": name, "size": size, "sha256": sha,
            "url": f"{RELEASES}/download/v{version}/{name}"}


def _machine() -> QtCore.QSettings:
    return QtCore.QSettings(users.ORG, users.APP)


def _folder() -> Path:
    base = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.CacheLocation)
    return Path(base or Path.home() / ".newt") / "updates"


class Updater(QtCore.QObject):
    """One window's update check, its questions and its download."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.net = None
        self.reply = None                 # the check or the download under way
        self.file = None                  # the download, while it's being written
        self.ready: Path | None = None    # downloaded and checked
        self.ready_version = ""
        self.box = None                   # the question on screen

    def start(self) -> None:
        if installed():
            QtCore.QTimer(self, singleShot=True, interval=FIRST_MS, timeout=self.check).start()

    # -- is there a newer one? ------------------------------------------------------------------
    def check(self, asked: bool = False) -> None:
        """Look for a newer version. `asked`: from the menu, so always answer, and offer a skipped one."""
        if self.box is not None:
            self.box.raise_()
            return
        if self.reply is not None:
            return                        # already checking or downloading
        reply = self._get(LATEST, 20_000)
        if reply is None:
            if asked:
                self._say("Newt couldn't check for updates.", "This Newt can't reach the network.")
            return
        self.reply = reply
        reply.finished.connect(lambda: self._checked(reply, asked))

    def _get(self, url: str, timeout: int):
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            return None
        if self.net is None:
            self.net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(url))
        req.setRawHeader(b"User-Agent", b"Newt")
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(timeout)   # this long with nothing arriving
        return self.net.get(req)

    def _checked(self, reply, asked: bool) -> None:
        self.reply = None
        failed = _error(reply)
        new = None if failed else read_latest(bytes(reply.readAll()))
        reply.deleteLater()
        if new is None:
            if asked:
                self._say("Newt couldn't check for updates.",
                          failed or "The newest release has no update information.")
            return
        if numbers(new["version"]) <= numbers(__version__):
            if asked:
                self._say("Newt is up to date.", f"You have version {__version__}, the newest one.")
            return
        if not asked:
            s = _machine()
            if str(s.value(_SKIP, "") or "") == new["version"]:
                return
            try:
                since = time.time() - float(s.value(_LATER, 0) or 0)
            except (TypeError, ValueError):
                since = LATER_S
            if 0 <= since < LATER_S:
                return
        self._when_free(lambda: self._offer(new))

    def _when_free(self, show) -> None:
        """Show a question now, or once nothing is being recorded or sent and no other window asks one."""
        m = self.main
        busy = (m.btn_rec.isChecked() or m.recorder.recording or m.protocol_runner.running
                or (m.stim_out is not None and m.stim_out.busy)
                or QtWidgets.QApplication.activeModalWidget() is not None
                or QtWidgets.QApplication.activePopupWidget() is not None)
        if busy:
            QtCore.QTimer(self, singleShot=True, interval=BUSY_MS, timeout=lambda: self._when_free(show)).start()
        elif m.isVisible() and self.box is None:
            show()

    # -- the questions ----------------------------------------------------------------------------
    def _ask(self, text: str, more: str, buttons: list, default: int = 0) -> None:
        """A question that doesn't block the window. buttons: (label, role, what it does or None);
        closing the box is the last one."""
        box = self.box = QtWidgets.QMessageBox(self.main)
        box.setWindowTitle("Update Newt")
        box.setIconPixmap(self.main.windowIcon().pixmap(64, 64))
        box.setText(text)
        box.setInformativeText(more)
        made = [(box.addButton(label, role), do) for label, role, do in buttons]
        box.setDefaultButton(made[default][0])
        box.setEscapeButton(made[-1][0])
        box.setWindowModality(QtCore.Qt.WindowModality.NonModal)

        def done(_=None) -> None:
            clicked = box.clickedButton()
            self.box = None
            box.deleteLater()
            do = next((d for b, d in made if b is clicked), made[-1][1])
            if do is not None:
                do()
        box.finished.connect(done)
        box.show()

    def _say(self, text: str, more: str) -> None:
        self._ask(text, more, [("OK", QtWidgets.QMessageBox.ButtonRole.AcceptRole, None)])

    def _offer(self, new: dict) -> None:
        R = QtWidgets.QMessageBox.ButtonRole
        if self.ready is not None and self.ready_version == new["version"] and self.ready.exists():
            return self._offer_install()
        more = f"You have version {__version__}. The download is {new['size'] / 1e6:.0f} MB, and you can keep working meanwhile."
        if _for_everyone():
            more += "\n\nNewt is installed for everyone on this computer, so Windows will ask for an administrator."
        self._ask(f"Newt {new['version']} is available.", more, [
            ("Update", R.AcceptRole, lambda: self._download(new)),
            ("Skip this version", R.DestructiveRole, lambda: _machine().setValue(_SKIP, new["version"])),
            ("Later", R.RejectRole, _later)])

    # -- the download -----------------------------------------------------------------------------
    def _download(self, new: dict) -> None:
        folder = _folder()
        part = folder / (new["name"] + ".part")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob("NEWT-*"):         # earlier updates' installers
                try:
                    old.unlink()
                except OSError:
                    pass
            self.file = open(part, "wb")
        except OSError as e:
            return self._failed(str(e))
        reply = self._get(new["url"], 60_000)
        if reply is None:
            self._close_file()
            return self._failed("This Newt can't reach the network.")
        self.reply = reply
        sha, state = hashlib.sha256(), {"size": 0, "problem": "", "cancelled": False}
        bar = QtWidgets.QProgressDialog(f"Downloading Newt {new['version']}…", "Cancel", 0, 100, self.main)
        bar.setWindowTitle("Update Newt")
        bar.setWindowModality(QtCore.Qt.WindowModality.NonModal)
        bar.setAutoClose(False)
        bar.setAutoReset(False)
        bar.setMinimumDuration(0)
        bar.setValue(0)

        def cancel() -> None:
            state["cancelled"] = True
            reply.abort()

        def arrived() -> None:                        # a little at a time, so the plots keep moving
            if self.file is None or state["problem"]:
                return
            data = bytes(reply.readAll())
            state["size"] += len(data)
            try:
                self.file.write(data)
            except OSError as e:
                state["problem"] = str(e)
            if state["size"] > new["size"]:
                state["problem"] = "The download is larger than the release says."
            if state["problem"]:
                return reply.abort()
            sha.update(data)
            bar.setValue(min(100, int(100 * state["size"] / new["size"])))

        def finished() -> None:
            failed = _error(reply)
            if not failed:
                arrived()                             # the last of it
            self.reply = None
            reply.deleteLater()
            bar.canceled.disconnect(cancel)
            bar.close()
            bar.deleteLater()
            problem = self._close_file() or state["problem"] or failed
            if not state["cancelled"] and not problem and sha.hexdigest() != new["sha256"]:
                problem = "The download doesn't match the release, so it was deleted."
            if state["cancelled"] or problem:
                part.unlink(missing_ok=True)
                return None if state["cancelled"] else self._failed(problem)
            whole = folder / new["name"]
            try:
                os.replace(part, whole)
            except OSError as e:
                return self._failed(str(e))
            self.ready, self.ready_version = whole, new["version"]
            self._when_free(self._offer_install)

        bar.canceled.connect(cancel)
        reply.readyRead.connect(arrived)
        reply.finished.connect(finished)

    def _close_file(self) -> str:
        """Close the download's file; what went wrong, or ""."""
        f, self.file = self.file, None
        try:
            if f is not None:
                f.close()
        except OSError as e:
            return str(e)
        return ""

    def _failed(self, why: str) -> None:
        R = QtWidgets.QMessageBox.ButtonRole
        self._when_free(lambda: self._ask("Newt couldn't download the update.", why, [
            ("Open the download page", R.ActionRole, _open_page), ("Close", R.RejectRole, None)], default=1))

    # -- installing it ----------------------------------------------------------------------------
    def _offer_install(self) -> None:
        R = QtWidgets.QMessageBox.ButtonRole
        if sys.platform == "win32":
            more, go = "Newt will close, install the update and open again.", "Install and reopen"
        else:
            more = ("Newt will close and a window will open. In it, drag NEWT onto Applications and choose "
                    "Replace. Then open NEWT from Applications.")
            go = "Close and open"
        self._ask(f"Newt {self.ready_version} is ready to install.", more, [
            (go, R.AcceptRole, self._install), ("Later", R.RejectRole, _later)])

    def _install(self) -> None:
        """Close Newt (asking about anything unsaved), then hand over to the installer."""
        app = QtWidgets.QApplication.instance()
        path = self.ready
        app.setQuitOnLastWindowClosed(False)          # so a problem can still be shown
        if not self.main.close():
            app.setQuitOnLastWindowClosed(True)       # they chose to stay; the menu offers it again
            return
        self.main.settings.sync()
        if not _hand_over(path):
            QtWidgets.QMessageBox.warning(None, "Update Newt",
                                          "The update couldn't be opened. You can install it from the download page.")
            _open_page()
        app.quit()


def _hand_over(path: Path) -> bool:
    if sys.platform != "win32":
        return QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path)))
    env = QtCore.QProcessEnvironment.systemEnvironment()
    env.remove(users.ENV)
    env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")  # the Newt it opens is a new one, not part of this one
    p = QtCore.QProcess()
    p.setProgram(str(path))
    p.setArguments(["/SILENT", "/NORESTART", "/REOPEN=1"])      # a progress bar only; /REOPEN: newt.iss
    p.setProcessEnvironment(env)
    return bool(p.startDetached()[0])


def _for_everyone() -> bool:
    """Windows: Newt is in Program Files, where only an administrator can change it."""
    if sys.platform != "win32":
        return False
    here = os.path.normcase(sys.executable)
    return any(here.startswith(os.path.normcase(os.environ[k]) + os.sep)
               for k in ("ProgramFiles", "ProgramW6432") if os.environ.get(k))


def _later() -> None:
    _machine().setValue(_LATER, time.time())


def _open_page() -> None:
    QtGui.QDesktopServices.openUrl(QtCore.QUrl(f"{RELEASES}/latest"))


def _error(reply) -> str:
    from PyQt6 import QtNetwork
    return "" if reply.error() == QtNetwork.QNetworkReply.NetworkError.NoError else reply.errorString()
