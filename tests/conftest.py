import os

import pytest

# GUI tests run without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def pytest_configure(config):
    config.addinivalue_line("markers", "new_trials_unticked: new trials start unticked in Analysis, as in the app")


@pytest.fixture(autouse=True)
def _new_trials_ticked(request, monkeypatch):
    """Trials recorded in a test start ticked (in the app they start unticked, for students to
    find), unless the test is marked new_trials_unticked."""
    if "new_trials_unticked" not in request.keywords:
        from newt import groupsfile
        monkeypatch.setattr(groupsfile, "untick", lambda folder, stems: None)


@pytest.fixture(autouse=True)
def _own_visibility(monkeypatch, tmp_path_factory):
    """What Students See is neither fetched from the live site nor read from this computer: a page
    hidden from students today would otherwise be missing in every test. Here everything is shown
    (in the app, what the list leaves out is hidden)."""
    from pyqtgraph.Qt import QtCore
    from newt import ranks, visibility
    from newt.gui import MainWindow
    ini = str(tmp_path_factory.mktemp("machine") / "machine.ini")
    monkeypatch.setattr(ranks, "machine", lambda: QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat))
    for name, empty in (("_rules", None), ("_ranks", {}), ("_notes", {})):
        monkeypatch.setattr(visibility, name, empty)
    monkeypatch.setattr(visibility, "default", lambda key: visibility.SHOWN)
    monkeypatch.setattr(MainWindow, "_fetch_visibility", lambda self: None)


@pytest.fixture(autouse=True)
def _nobody_signed_in(monkeypatch):
    """The plain QSettings a test's window gets name no user, as the app's own (users.UserSettings)
    do: in a checkout on a development branch the Instructor tab shows who is signed in."""
    from pyqtgraph.Qt import QtCore
    monkeypatch.setattr(QtCore.QSettings, "user", "", raising=False)


@pytest.fixture(autouse=True)
def _no_dialog_about_analysis(monkeypatch):
    """Closing a window in a test doesn't stop to ask about unsaved analysis."""
    from newt.gui import MainWindow
    monkeypatch.setattr(MainWindow, "_ask_unsaved_analysis", lambda self: "discard")
    monkeypatch.setattr(MainWindow, "_ask_unsaved_file", lambda self: "discard")


@pytest.fixture(autouse=True)
def _no_waiting_dialogs(monkeypatch):
    """A file dialog or message box nobody patched fails the test at once, instead of waiting
    forever for a click that never comes."""
    from pyqtgraph.Qt import QtWidgets

    def stuck(name):
        def fail(*args, **kwargs):
            raise AssertionError(f"{name} would wait for a click: patch it in the test")
        return staticmethod(fail)
    for cls, names in ((QtWidgets.QFileDialog, ("getSaveFileName", "getOpenFileName", "getExistingDirectory")),
                       (QtWidgets.QMessageBox, ("information", "warning", "critical", "question"))):
        for n in names:
            monkeypatch.setattr(cls, n, stuck(f"{cls.__name__}.{n}"))


@pytest.fixture(autouse=True)
def _free_windows(_no_dialog_about_analysis, _no_waiting_dialogs):
    """Delete every window a test leaves behind. Closing only hides a window: each one kept
    its plots and timers alive, so the suite grew ~35 MB and a little slower with every test
    (4.5 s alone, 36 s at test 170). Runs before the dialog patches above are undone.
    Pop-ups and timers that went with no parent kept whole windows alive the same way (see
    owned.py), and every app-wide restyle walked them all, so CI timed out in test_layout."""
    yield
    import gc
    from pyqtgraph.Qt import QtCore, QtWidgets
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    from newt.gui import MainWindow
    for w in app.topLevelWidgets():
        if isinstance(w, MainWindow):            # its plots and pages go with it
            if w.isVisible():
                w.close()
            w.deleteLater()
    # Deleting a window queues more deletes (PyQt's slot holders, then what they kept alive):
    # flush until a round frees nothing.
    for _ in range(5):
        n = len(app.allWidgets())
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        app.processEvents()
        gc.collect()
        if len(app.allWidgets()) == n:
            break
