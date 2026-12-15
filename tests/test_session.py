"""Sessions on disk, plus the File menu's New / Open / Append / Export / Recent."""
import time

import numpy as np
import pytest

from newt import config, session, trialfile


def make_cfg(tmp_path, n=2, rate=2000, scale=1000.0):
    chans = [config.Channel(f"ai{i}", f"Ch{i}", "mV", scale=scale) for i in range(n)]
    return config.Config(backend="simulated", sample_rate=rate, chunk_size=100,
                         channels=chans, data_dir=str(tmp_path / "data"))


# ---------------------------------------------------------------- GUI helpers
@pytest.fixture
def app():
    import pyqtgraph as pg
    return pg.mkQApp()


@pytest.fixture
def settings(tmp_path):
    from pyqtgraph.Qt import QtCore
    return QtCore.QSettings(str(tmp_path / "settings.ini"), QtCore.QSettings.Format.IniFormat)


def pump(app, s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def record_trials(app, w, n, secs=0.4, comment=None):
    w.btn_run.setChecked(True)
    pump(app, 0.2)
    for i in range(n):
        w.btn_rec.setChecked(True)
        pump(app, secs)
        if comment and i == 0:
            w.comment_edit.setText(comment)
            w._add_comment()
            pump(app, 0.1)
        w.btn_rec.setChecked(False)
        pump(app, 0.1)
    w.btn_run.setChecked(False)


# ---------------------------------------------------------------- pure helpers
def test_list_trials_orders_by_number_and_ignores_others(tmp_path):
    # trial_NNN.h5 is the name now; block_NNN.h5, from before December 2026, is still a trial
    for name in ["trial_010.h5", "block_002.h5", "trial_001.h5", "notes.txt", "trial_x.h5", "block_x.h5", "s.mat"]:
        (tmp_path / name).write_bytes(b"")
    assert [p.name for p in session.list_trials(tmp_path)] == ["trial_001.h5", "block_002.h5", "trial_010.h5"]
    assert session.next_trial_path(tmp_path).name == "trial_011.h5"   # never reuses a gap
    assert session.next_trial_path(tmp_path / "empty").name == "trial_001.h5"
    assert not session.is_session(tmp_path / "empty")


def test_add_recent_dedupes_and_limits(tmp_path):
    r = []
    for i in range(10):
        r = session.add_recent(r, tmp_path / f"s{i}")
    r = session.add_recent(r, tmp_path / "s5")
    assert len(r) == 8 and r[0].endswith("s5") and len(set(r)) == 8


# ---------------------------------------------------------------- GUI flows
def test_record_save_open_append_export_recent(tmp_path, app, settings):
    import neuscitk
    from newt.gui import MainWindow, REVIEW, LIVE

    cfg = make_cfg(tmp_path)
    w = MainWindow(cfg, settings=settings)

    # Record without naming anything: trials go straight to data/unsaved/
    record_trials(app, w, 2, comment="TTX applied")
    unsaved = w.session_dir
    assert unsaved.parent.name == "unsaved" and not w.session_saved
    assert "Untitled session*" in w.windowTitle()
    assert len(session.list_trials(unsaved)) == 2

    # First Save (as): moves the folder, writes the .mat, remembers it
    sess = w.save_as(tmp_path / "my_prep")
    assert not unsaved.exists() and w.session_saved
    assert [p.name for p in session.list_trials(sess)] == ["trial_001.h5", "trial_002.h5"]
    assert len(neuscitk.LabChartDataset(str(sess / "my_prep.mat")).data["Channel 1"]) == 2
    assert w.recent_sessions()[0] == str(sess)
    assert w.windowTitle().startswith("my_prep — NEWT")

    # Keep recording into the saved session; saving it in place updates the .mat
    record_trials(app, w, 1)
    assert [p.name for p in session.list_trials(sess)][-1] == "trial_003.h5"
    assert w.save_as(sess) == sess
    assert len(neuscitk.LabChartDataset(str(sess / "my_prep.mat")).data["Channel 1"]) == 3

    # Save As refuses a non-empty folder; a copy keeps the original
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "x.txt").write_text("x")
    with pytest.raises(session.SessionError, match="isn't empty"):
        w.save_as(tmp_path / "taken")
    copy = w.save_as(tmp_path / "my_prep_copy")
    assert session.list_trials(sess) and len(session.list_trials(copy)) == 3
    assert (copy / "my_prep_copy.mat").exists() and not (copy / "my_prep.mat").exists()

    # Open: review mode shows trial 1 with its comment
    w.open_session(sess)
    assert w.mode == REVIEW and w.trial_shown.count == 3
    blk = trialfile.read_trial(sess / "trial_001.h5")
    x, y = w.curves[0].getOriginalDataset()
    assert len(x) == blk["data"].shape[1]
    np.testing.assert_allclose(y, blk["data"][0])
    assert len(w.markers) == 1 and blk["comments"][0][1] == "TTX applied"
    w.trial_shown.set(1)
    assert len(w.markers) == 0  # trial 2 has no comments

    # scrollbar moves the view
    w.window_box.setValue(0.1)
    w.scroll.setValue(w.scroll.maximum())
    lo, hi = w.plots[0].viewRange()[0]
    assert hi == pytest.approx(blk_dur := trialfile.trial_info(sess / "trial_002.h5")["duration_s"], abs=0.01)

    # Export from review
    out = w.export(tmp_path / "review.mat")
    assert len(neuscitk.LabChartDataset(str(out)).data["Channel 1"]) == 3

    # Append: back to live, new trial continues numbering, old trials untouched
    before = (sess / "trial_001.h5").stat().st_mtime
    w.append_session(sess)
    assert w.mode == LIVE and w.session_saved
    record_trials(app, w, 1)
    assert [p.name for p in session.list_trials(sess)][-1] == "trial_004.h5"
    assert (sess / "trial_001.h5").stat().st_mtime == before
    assert w.close()  # saved session: no prompt, auto-exports
    ds = neuscitk.LabChartDataset(str(sess / "my_prep.mat"))
    assert len(ds.data["Channel 1"]) == 4

    # Recent sessions remembered across windows
    w2 = MainWindow(cfg, settings=settings)
    assert str(sess) in w2.recent_sessions()
    w2.close()


def test_append_refuses_mismatched_config(tmp_path, app, settings):
    from newt.gui import MainWindow

    w = MainWindow(make_cfg(tmp_path), settings=settings)
    record_trials(app, w, 1)
    sess = w.save_as(tmp_path / "s")
    w.close()

    problems, _ = session.append_check(sess, make_cfg(tmp_path, n=3))
    assert any("channels differ" in p for p in problems)
    problems, _ = session.append_check(sess, make_cfg(tmp_path, rate=4000))
    assert any("Sample rate" in p for p in problems)
    problems, warnings = session.append_check(sess, make_cfg(tmp_path, scale=10000.0))
    assert not problems and any("gain" in x for x in warnings)

    w2 = MainWindow(make_cfg(tmp_path, scale=10000.0), settings=settings)
    with pytest.raises(session.SessionError):
        w2.append_session(sess)            # warning needs confirmation
    w2.append_session(sess, force=True)    # confirmed
    w2.close()


def test_open_recent_drops_missing(tmp_path, app, settings):
    from newt.gui import MainWindow
    from pyqtgraph.Qt import QtWidgets

    w = MainWindow(make_cfg(tmp_path), settings=settings)
    settings.setValue("recent_sessions", [str(tmp_path / "gone")])
    orig = QtWidgets.QMessageBox.warning
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: None)
    try:
        w.open_recent(str(tmp_path / "gone"))
    finally:
        QtWidgets.QMessageBox.warning = orig
    assert w.recent_sessions() == []
    w.close()


def test_review_handles_session_with_different_channels(tmp_path, app, settings):
    """Open works even when the session's channels differ from the current config."""
    from newt.gui import MainWindow

    w = MainWindow(make_cfg(tmp_path, n=3), settings=settings)
    record_trials(app, w, 1)
    sess = w.save_as(tmp_path / "three")
    w.close()

    w2 = MainWindow(make_cfg(tmp_path, n=1), settings=settings)
    w2.open_session(sess)
    assert len(w2.plots) == 3
    w2.back_to_live()
    assert len(w2.plots) == 1
    w2.close()


def test_unsaved_session_prompts_before_leaving(tmp_path, app, settings):
    from newt.gui import MainWindow

    w = MainWindow(make_cfg(tmp_path), settings=settings)
    record_trials(app, w, 1)
    unsaved = w.session_dir

    w._ask_unsaved = lambda: "cancel"
    assert not w.new_session() and w.session_dir == unsaved   # nothing changed
    assert w.close() is False                                  # window stays open

    w._ask_unsaved = lambda: "discard"
    assert w.new_session() and w.session_dir is None
    assert session.list_trials(unsaved)                        # "Don't Save" deletes nothing
    assert w.close()


def test_save_without_recording_asks_where_for_a_design(tmp_path, app, settings, monkeypatch):
    from pyqtgraph.Qt import QtWidgets
    from newt.gui import MainWindow

    said, asked = [], []
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda parent, title, text: said.append(text))
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName",
                        lambda *a, **k: (asked.append(a[1]), ("", ""))[1])     # cancelled
    w = MainWindow(make_cfg(tmp_path), settings=settings)
    assert w.save() is False                      # no trials: Save offers to keep the setup as a design
    assert asked == ["Save as a NEWT file"] and said == []
    with pytest.raises(session.SessionError, match="Nothing"):
        w.save_as(tmp_path / "x")
    w.close()


def test_restart_discards_leftover_chunks_from_previous_run(tmp_path, app, settings):
    """After Stop then Start, data left over from the old run must not be drawn.

    Each run's timestamps start again from 0, so an old chunk (with large
    timestamps) would be drawn on top of the new run, joined to it by a long line.
    """
    from newt.backends import Chunk
    from newt.gui import MainWindow

    w = MainWindow(make_cfg(tmp_path), settings=settings)
    w.btn_run.setChecked(True)
    pump(app, 0.3)
    w.btn_run.setChecked(False)
    # A chunk from the old run, still waiting when Start is pressed again.
    n = len(w.cfg.channels)
    w.display_q.put(Chunk(np.zeros((n, 100)), 100.0 + np.arange(100) / w.cfg.sample_rate, 200_000))
    w.btn_run.setChecked(True)
    pump(app, 0.3)
    w.btn_run.setChecked(False)
    assert w.buf_t.size, "nothing was acquired after restarting"
    assert np.all(np.diff(w.buf_t) > 0), "time went backwards in the display buffer"
    assert w.buf_t.max() < 100, "data from the previous run was drawn"
    w.close()

def _panel(win):
    """The Trials list as data: [(top-level data, [child data])]."""
    from pyqtgraph.Qt import QtCore
    role = QtCore.Qt.ItemDataRole.UserRole
    t = win.trials_panel.tree
    return [(t.topLevelItem(r).data(0, role),
             [t.topLevelItem(r).child(c).data(0, role) for c in range(t.topLevelItem(r).childCount())])
            for r in range(t.topLevelItemCount())]


def _item(win, data):
    from pyqtgraph.Qt import QtCore
    return next(it for it in win.trials_panel.items() if it.data(0, QtCore.Qt.ItemDataRole.UserRole) == data)


def test_trials_panel_browses_and_returns_to_the_same_session(app, settings, tmp_path):
    from newt.gui import LIVE, REVIEW, MainWindow
    win = MainWindow(make_cfg(tmp_path), settings=settings, config_path=tmp_path / "config.toml")
    win._ask_unsaved = lambda: "discard"
    assert _panel(win) == [("live", [])] and win.trials_panel.tree.isEnabled()
    assert win.trials_panel.stim_ch.isEnabled()                                   # live: the ticked stimulus channel
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    for _ in range(2):
        win.btn_rec.setChecked(True)
        pump(app, 0.3)
        assert not win.trials_panel.tree.isEnabled()                        # not while recording
        win.btn_rec.setChecked(False)
    assert _panel(win) == [("live", []), (("group", "All trials"), [("avg", "All trials"), ("trial", 0), ("trial", 1)])]
    assert win.trials_panel.stim_ch.isEnabled()
    sess = win.session_dir
    win._activate(("trial", 1))                # the second trial
    assert win.mode == REVIEW and win.review_dir == sess and win.trial_shown.index == 1
    assert _panel(win)[0][0] == "live"                                # Live stays at the top
    assert str(sess) not in win.recent_sessions()                    # an untitled session isn't "recent"
    win._activate(("trial", 0))
    assert win.trial_shown.index == 0
    win._activate("live")                      # the Live entry
    assert win.mode == LIVE and win.session_dir == sess and len(win.trials) == 2
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.btn_rec.setChecked(True)                                     # carries on in the same session
    pump(app, 0.3)
    win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    assert win.session_dir == sess and len(win.trials) == 3 and len(_panel(win)[1][1]) == 4   # + its average
    win.open_session(sess)                                           # a plain Open isn't "browsing"
    assert _panel(win)[0][0] == "live" and _panel(win)[1][0] == ("group", "All trials")   # Live is always there
    win.back_to_live()
    assert win.session_dir is None and not win.trials                # so it starts afresh, as before
    win.close()


def test_groups_are_named_trials_take_their_name_and_can_move(app, settings, tmp_path):
    from newt import groupsfile
    from newt.gui import MainWindow
    win = MainWindow(make_cfg(tmp_path), settings=settings, config_path=tmp_path / "config.toml")
    win._ask_unsaved = lambda: "discard"
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    for _ in range(3):
        win.btn_rec.setChecked(True)
        pump(app, 0.25)
        win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    win.rename_group("All trials", "Baseline")
    texts = [it.text(0) for it in win.trials_panel.items()]
    assert texts[1].startswith("Baseline  (3)") and texts[2].startswith("Average (3)")   # the group's average first
    assert texts[3].startswith("Baseline 1") and texts[5].startswith("Baseline 3")
    win.move_trial(2, "Drug")                                        # into a new group
    texts = [it.text(0) for it in win.trials_panel.items()]
    assert any(t.startswith("Drug  (1)") for t in texts) and any(t.startswith("Drug 1") for t in texts)
    saved = groupsfile.load(win.session_dir)
    assert saved["renamed"] == {"All trials": "Baseline"} and saved["moved"] == {"trial_003": "Drug"}
    win.rename_group("Drug", "Drug A")                                # its trial follows
    assert groupsfile.load(win.session_dir)["moved"] == {"trial_003": "Drug A"}
    win.move_trial(2, "Baseline")                                    # back home: no longer "moved"
    assert groupsfile.load(win.session_dir)["moved"] == {}
    win.move_trial(0, "Somewhere")
    assert win.trials_panel.btn_reset.isEnabled()
    win.reset_groups()                                                # forget names and moves
    saved = groupsfile.load(win.session_dir)
    assert saved["renamed"] == {} and saved["moved"] == {}
    assert [it.text(0) for it in win.trials_panel.items()][1].startswith("All trials  (3)")
    assert not win.trials_panel.btn_reset.isEnabled()
    win.close()


def test_selected_trials_are_overlaid(app, settings, tmp_path):
    from newt.gui import REVIEW, MainWindow
    win = MainWindow(make_cfg(tmp_path), settings=settings, config_path=tmp_path / "config.toml")
    win._ask_unsaved = lambda: "discard"
    win.show()
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    for _ in range(3):
        win.btn_rec.setChecked(True)
        pump(app, 0.25)
        win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    _item(win, ("trial", 0)).setSelected(True)                       # Cmd-click two trials, from live
    _item(win, ("trial", 2)).setSelected(True)
    pump(app, 0.05)
    assert win.mode == REVIEW and win._overlay_sel == [0, 2]
    assert len(win._overlay_items) == len(win.plots)                 # one overlay per channel plot
    rows = win._overlay_items[0][1].getOriginalDataset()[1].shape[0]
    assert rows == 2
    assert _item(win, ("trial", 0)).isSelected() and _item(win, ("trial", 2)).isSelected()
    win.step_trial(1, extend=True)                                   # Shift-↓: one more overlaid
    assert win._overlay_sel == [0, 1, 2] and len(win._overlay_items) == len(win.plots)
    win.step_trial(1)                                                # a plain step: just the one
    assert win._overlay_sel == [] and win._overlay_items == []
    win.trials_panel.tree.clearSelection()
    _item(win, ("group", "All trials")).setSelected(True)                 # a whole group
    pump(app, 0.05)
    assert win._overlay_sel == [0, 1, 2]
    win.trials_panel.tree.clearSelection()
    _item(win, ("trial", 1)).setSelected(True)                       # one trial: no overlay
    pump(app, 0.05)
    assert win._overlay_sel == [] and win._overlay_items == []
    win.close()



def test_channels_can_be_overlaid_in_one_plot(app, settings, tmp_path):
    from newt.gui import MainWindow
    win = MainWindow(make_cfg(tmp_path, n=3), settings=settings, config_path=tmp_path / "config.toml")
    win._ask_unsaved = lambda: "discard"
    win.resize(1200, 800)
    win.show()
    win.btn_run.setChecked(True)
    pump(app, 0.3)
    win.btn_overlay_ch.setChecked(True)                              # live
    pump(app, 0.3)
    first = win.plots[0]
    assert len(win._mirrors) == 2                                    # each on its own y axis
    assert [m.getViewBox() for _, m in win._mirrors] == win._multi._extras() and len(win._multi.axes) == 2
    assert all(vb.state["autoRange"][1] for vb in win._multi._extras())   # fitted to the height
    win.set_overlay_axes(False)                                      # View: one shared axis
    pump(app, 0.2)
    assert all(m.getViewBox() is win.plots[0].vb for _, m in win._mirrors) and not win._multi.axes
    win.set_overlay_axes(True)
    pump(app, 0.2)
    assert not win.plot_widgets[1].isVisible() and win.strips[1].isVisible()   # controls stay
    x, y = win._mirrors[0][1].getOriginalDataset()
    assert len(x) > 0 and np.array_equal(y, win.curves[1].getOriginalDataset()[1])   # follows the data
    win.btn_rec.setChecked(True)
    pump(app, 0.3)
    win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    win.open_session(win.session_dir)                                # review: overlaid too
    pump(app, 0.1)
    assert len(win._mirrors) == 2 and not win.plot_widgets[2].parentWidget().isVisible()
    assert settings.value("overlay_channels", type=bool) is True     # remembered
    win.btn_overlay_ch.setChecked(False)
    pump(app, 0.1)
    assert win._mirrors == [] and win.plot_widgets[2].isVisible()
    win.close()


def _recorded_session(app, win, n=2):
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    for _ in range(n):
        win.btn_rec.setChecked(True)
        pump(app, 0.3)
        win.btn_rec.setChecked(False)
        pump(app, 0.05)
    win.btn_run.setChecked(False)
    folder = win.session_dir
    win.save_as(folder.parent.parent / "saved_session")
    return win.session_dir


def test_back_to_live_from_an_opened_session_asks_and_can_add_to_it(app, settings, tmp_path):
    from newt.gui import MainWindow
    win = MainWindow(make_cfg(tmp_path), settings=settings, config_path=tmp_path / "config.toml")
    win._ask_unsaved = lambda: "discard"
    folder = _recorded_session(app, win)
    win.new_session()
    win.open_session(folder)                                         # a dataset loaded from disk
    asked = []
    win._ask_leave_review = lambda path: asked.append(path) or None  # Cancel: stay in review
    win._activate("live")
    assert asked == [folder] and win.mode == "review"
    win._ask_leave_review = lambda path: "append"                    # add to it
    win._activate("live")
    assert win.mode == "live" and win.session_dir == folder and len(win.trials) == 2
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.btn_rec.setChecked(True)
    pump(app, 0.3)
    win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)
    assert [b.name for b in session.list_trials(folder)] == ["trial_001.h5", "trial_002.h5", "trial_003.h5"]
    win.open_session(folder)
    win._ask_leave_review = lambda path: "new"                       # or a new session: nothing lost
    win._activate("live")
    assert win.mode == "live" and win.session_dir is None and len(session.list_trials(folder)) == 3
    win.close()


def test_adding_to_a_recording_made_with_another_setup_can_take_its_setup(app, settings, tmp_path):
    from newt.gui import MainWindow
    from newt.channels import ChannelRow
    from newt.config import Channel
    win = MainWindow(make_cfg(tmp_path), settings=settings, config_path=tmp_path / "config.toml")
    win._ask_unsaved = lambda: "discard"
    folder = _recorded_session(app, win)
    mat = win.export()                                               # as a LabChart .mat ...
    win.new_session()
    win.apply_setup(rows=[ChannelRow(Channel("ai0", "Other"))], sample_rate=1000)   # ... then a new setup
    imported = win.open_mat(mat)
    win._ask_leave_review = lambda path: "append"
    win._ask_adopt_setup = lambda path, problems: False             # No: stay
    assert not win.leave_review() and win.mode == "review"
    win._ask_adopt_setup = lambda path, problems: True
    assert win.leave_review()
    assert [c.name for c in win.cfg.channels] == ["Ch0", "Ch1"] and win.cfg.sample_rate == 2000
    assert win.mode == "live" and win.session_dir == imported and len(win.trials) == 2
    win.close()

