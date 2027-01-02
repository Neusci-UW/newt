"""Newt's main window: the tabs (tabs.py), the menu bar and the corner box, and the Record
page with its live and review modes. A recorded trial was once called a "block": files recorded
before December 2026 are still named block_NNN.h5 (session.py reads both names).

Live mode: acquire, display, record trials, add comments.
Review mode: open a saved session and look through its trials.

File menu:
  New        start a blank session (asks first if the current one is unsaved)
  Open…      review a saved session
  Open .mat File…  review a LabChart export (or one of ours); the file isn't changed
  Append…    keep recording new trials into a saved session
  Save       one .newt file (newtfile.py); the first time, choose a name and location
  Save As…   save a copy under a new name and continue with the copy
  Export…    write the session's trials to a file anywhere
  Recent Sessions

Setup menu:
  Input wiring   RSE (8 inputs vs AI GND) or DIFF (4 inputs, aiN minus ai(N+4))
  Input device   the NI DAQ, the simulation, or a USB audio input (audio.py)

Setup › Audio/Video menu: listen to a channel, play the shown part of a recorded trial (Space),
the output device, and the Camera panel (video.py): a USB camera, recorded with each
trial and played back in step in review.

The run bar's Sampling rate box (under the channels) sets samples per second per channel.
The status bar always shows the wiring mode.

The other menus: Edit (Undo and Redo, undo.py), Setup › Display, and Learn (lessons, guides,
quests, the Newt Dictionary, Questions and answers).

Recording always writes trials to disk immediately. Until a session is saved,
its trials live in <data_dir>/unsaved/<session>/, so nothing is lost if the
program crashes or someone chooses Don't Save.
"""
from __future__ import annotations

import json
import os
import queue
import sys
import time
from pathlib import Path

import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import config as cfgmod
from . import users
from . import style, theme, trialfile
from .backends import Backend, make_backend, preload_daq
from .channels import ChannelRow, ChannelStrip, ColorButton
from .comments import CommentsPanel
from .config import Config
from .plotzoom import AxisGroup, TraceCurve
from .recorder import Recorder
from .stim import Stimulus
from .stimout import make_output
from .analysispage import AnalysisPage
from .trialsbrowser import TrialsBrowser
from .trialstore import TrialStore
from .ringbuffer import RingBuffer
from .simpage import SimPage, with_banner
from .breadpage import BreadboardPage
from .quest import Quest
from . import eftview
from .eftview import EftButton, EftDrawer
from .guidepage import GuideDrawer, GuidePage
from .bristlepage import BristlePage
from .labpage import lab_tabs
from .lessonpage import COURSE_PAGE, HOME_PAGE, LESSON_PAGES, LIVE_SITE, LessonPage, course, parse_course   # imports QtWebEngine, which must come before the QApplication
from .stimeditors import StimEditors
from .protocolrunner import ProtocolRunner
from .complexstimpage import ComplexStimPage
from .simplestimpage import SimpleStimPage
from .simplestimulus import time_text
from .dockstim import NOUNS, DockedDesign, DockedStimulator, DockedTimed, complex_plan, simple_plan
from .windowsaver import WindowSaver
from .tabs import TabArea
from . import undo as U
from . import colors
from . import visibility
from .channelsetup import ChannelSetupMixin
from .commentcontrol import CommentsMixin
from . import questions, suggestions, updater, usage
from .codeview import ShowTheCode
from .liveview import LiveMixin
from .mainparts import LIVE, REVIEW, WINDOW_MAX, PlotArea, WindowBox, _CommentEdit  # noqa: F401 (LIVE, REVIEW: for importers)
from .mediacontrol import MediaMixin
from .reviewview import ReviewMixin, TrialShown
from .sessionfiles import SessionFilesMixin
from .stimcontrol import StimulatorMixin
from .units import whole
from .owned import own



class MainWindow(LiveMixin, ChannelSetupMixin, SessionFilesMixin, ReviewMixin, StimulatorMixin, CommentsMixin,
                 MediaMixin, QtWidgets.QMainWindow):
    """The window. Its parts are in their own modules: live view (liveview.py), channels
    (channelsetup.py), sessions and files (sessionfiles.py), review (reviewview.py), the
    stimulator (stimcontrol.py), comments (commentcontrol.py), and audio, video and devices
    (mediacontrol.py). Here: building the window, its menus and tabs, the theme, closing."""

    def __init__(self, cfg: Config, settings: QtCore.QSettings | None = None,
                 config_path: str | Path | None = None):
        super().__init__()
        self.cfg = cfg   # shared with the backend and recorder; channel changes update it in place
        self.config_path = Path(config_path) if config_path else None
        self.settings = settings or QtCore.QSettings(users.ORG, users.APP)
        self.store = TrialStore()    # recorded trials, read once for review, Trials and Analysis
        self._axis_group = AxisGroup()   # the plots' left axes, one width, so the plots line up
        preload_daq()            # the NI driver loads in the background, ready for a switch to it
        self.backend: Backend = make_backend(cfg)
        self.display_q: queue.Queue = self.backend.subscribe()
        self.recorder = Recorder(self.backend)
        self.markers: list[tuple[float, str, float]] = []   # comments on the plots: (t, label, height); commentcontrol.CommentLines
        self.mode = LIVE
        # Live session: each Record press is one trial (a LabChart "block").
        self.session_dir: Path | None = None
        self.session_saved = False   # False while it lives in data/unsaved/
        self.newt_path: Path | None = None       # the .newt file this session was saved in or opened from
        self._newt_folder: Path | None = None    # ...for this session folder
        self._newt_files: dict | None = None     # what the folder held when it was saved (newtfile.files_of)
        self.trials: list[Path] = []
        self._exported_n = 0
        # Review session.
        self.review_dir: Path | None = None
        self._review_source: Path | None = None   # the .mat an imported session came from
        self._live_state = None              # the live session, while browsing its own trials
        self._t_shift, self._joins = 0.0, []   # live: a run's stretches end to end (resume_acquiring)
        self._bounds: list[tuple[float, str]] = []   # live: where acquisitions and trials start
        self._sent_bars: list = []           # live: (time, lines, exact) of trials sent but not saved yet
        self._run_window: float | None = None    # live: Window while a run of a known length goes on
        self._run_keep_s: float | None = None    # live: seconds the buffer keeps for that run (until the next Start)
        self._overlay_sel: list[int] = []    # trials overlaid on the review plots (2 or more)
        self._mirrors: list = []             # other channels' copies in the first plot (Overlay channels)
        self._calcs: list = []               # (Calculation, Formula or None, problem) for the plots shown
        self.calc_ring: RingBuffer | None = None   # live calculated values, beside the ring buffer
        self._plot_names: list[str] = []     # what each plot shows: channels, then calculations
        self._overlay_items: list = []
        self.review_trials: list[Path] = []
        self.review_trial: dict | None = None
        self.review_color_btns: list[ColorButton] = []
        # "Recolor recorded trials?" answer remembered for this session: None (ask), True, False.
        self._recolor_policy: bool | None = None
        self._live_comments_dirty = False    # a saved session's .mat needs re-exporting
        self._review_mat_stale = False
        self._shown_comments: list[dict] = []
        self._shown_trial = None                 # the trial _shown_comments came from
        # Live time axis: stream time shown as 0. It's the start of the trial
        # being (or last) recorded, so live times match the saved comment times.
        self._axis_zero = 0.0
        self._trial_on_screen = False      # is the last trial's data in this run?
        self._popup = None
        # The channel setup the user edits in the strips next to each plot.
        colors.fill_colors(cfg.channels + cfg.spare_channels)
        self.rows = [ChannelRow(c) for c in cfg.channels + cfg.spare_channels]

        # Stimulator
        self._load_stim_units()
        self.stim_out = make_output(cfg, self.backend)
        self.stimulus = self._saved_stimulus()
        self.stimulus2: Stimulus | None = self._saved_stimulus("stimulus2")   # on the other output
        self.stim_repeat_s = float(self.settings.value("stim_repeat_s", 1.0))
        self.repeating = False
        self.stim_timer = QtCore.QTimer(self, timeout=self._repeat_fire)
        self.stim_timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)   # coarse timers wander ±5%
        self._compact_strips = False     # True while Acquisition shares the screen (split view)

        mode = self.settings.value("plot_theme", theme.DARK)
        self.plot_mode = mode if mode in theme.THEMES else theme.DARK
        # Off: each plot keeps its voltage range (fitted once when it first gets data).
        self.auto_scale_y = self.settings.value("auto_scale_y", True, type=bool)
        mode = self.settings.value("trace_mode", "peak")
        TraceCurve.mode = mode if mode in ("mean", "peak") else "peak"
        self._unfitted: set = set()      # plots still waiting for that first fit
        style.set_skin(str(self.settings.value("wear_theme", "") or ""))    # won in Quests & Rewards
        self._build_ui()
        self._build_menu()
        self._build_live_plots()
        self._apply_app_theme()
        self._alloc_buffers()
        # precise: a coarse timer's frames come up to 5% early or late, and the live view moves
        # by the clock each frame (LiveView._view_end), so uneven frames show as judder
        self.timer = QtCore.QTimer(self, interval=33, timeout=self._refresh,
                                   timerType=QtCore.Qt.TimerType.PreciseTimer)
        self._rate_busy = False
        self._set_mode(LIVE)
        self._sync_setup_controls()
        self._fill_recorded()
        open_ = self.settings.value("comments_open", True, type=bool)
        self.btn_comments.setChecked(open_)
        self.comments_panel.setVisible(open_)
        self.refresh_comments()

    # ======================================================================
    # UI construction
    # ======================================================================
    def _build_ui(self):
        # No toolbar row: what it held sits at the right end of the tab row (tab_corner).
        self.btn_run = QtWidgets.QPushButton("Start", checkable=True)
        self.btn_run.setObjectName("start")
        self.btn_run.toggled.connect(self._toggle_run)
        self.btn_rec = QtWidgets.QPushButton("Record: Off", checkable=True)   # on/off: Start records while on
        self.btn_rec.setObjectName("record")
        self.btn_rec.setIcon(style.dot_icon(style.RECORDING))
        self.btn_rec.toggled.connect(self._toggle_rec)
        # Editable: pick a preset or type any rate, then press Enter.
        self.rate_box = QtWidgets.QComboBox(editable=True)
        self.rate_box.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.rate_box.addItems([whole(r) for r in cfgmod.RATE_PRESETS])
        self.rate_box.setMinimumContentsLength(8)
        self.rate_box.lineEdit().editingFinished.connect(self._rate_entered)
        self.rate_box.activated.connect(lambda *_: self._rate_entered())
        # Window: on the time bar, beside zoom out/in.
        self.window_box = WindowBox(minimum=0.01, maximum=WINDOW_MAX, value=self.cfg.window_s,
                                    suffix=" s", decimals=4)    # 4: wheel zoom at 0.01 s needs 0.0135
        # No arrows: zoom out/in are beside it. (NoButtons collapses the text to nothing
        # under the app's stylesheet, so the arrows are there but take no room.)
        self.window_box.setStyleSheet(
            "QAbstractSpinBox { padding-right: 4px; }"
            " QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 0px; border: none; }"
            " QAbstractSpinBox::up-arrow, QAbstractSpinBox::down-arrow { image: none; width: 0px; }")
        self.window_box.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.window_box.setKeyboardTracking(False)
        self.window_box.setToolTip("Window: how many seconds the plots show")
        self.window_box.valueChanged.connect(self._window_changed)
        self._window_wanted = None               # Window before the data's length cut it short
        self._fitting_window = False
        # Only usable while recording, because that's when a comment can be saved.
        self.comment_edit = _CommentEdit()
        self.comment_edit.setAccessibleName("Comment")
        self.comment_edit.setToolTip("Shortcut: press C to jump here")
        self.comment_edit.setMinimumWidth(260)
        self.comment_edit.returnPressed.connect(self._add_comment)
        self._set_comment_box(False)
        # Typed while recording: C opens it in a small box over the plots; Enter saves it there and then.
        self.comment_pop = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        self.comment_pop.setObjectName("commentPopup")
        cpl = QtWidgets.QVBoxLayout(self.comment_pop)
        cpl.setContentsMargins(10, 8, 10, 10)
        cpl.setSpacing(6)
        cpl.addWidget(QtWidgets.QLabel("New comment, saved when you press Enter"))
        cpl.addWidget(self.comment_edit)
        self.trial_shown = TrialShown()
        own(self, self.trial_shown)
        self.trial_shown.changed.connect(self._show_review_trial)
        self.btn_comments = QtWidgets.QPushButton("Comments (0)", checkable=True)
        self.btn_comments.setToolTip("Show or hide this trial's comments")
        self.btn_comments.toggled.connect(self._toggle_comments)

        self.lbl_rate = QtWidgets.QLabel("Sampling rate")
        self.rate_box.setToolTip("Sampling rate: samples per second, per channel")
        self._short_rec = False          # "0:12" instead of "Stop recording · 0:12" when space is short
        # Start, Record, the rate and which stimulator shows sit in the run bar under the
        # channels (built below). Window isn't on a bar: the time bar's readout mirrors it.
        # The trial shown is picked in the Trials panel (↑ ↓); trial_shown holds which.
        # Shown on every tab while a stimulus is going, so it can always be stopped.
        self.stim_chip = QtWidgets.QWidget()
        self.stim_chip.setObjectName("stimChip")
        self.stim_chip.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        cl = QtWidgets.QHBoxLayout(self.stim_chip)
        cl.setContentsMargins(10, 2, 4, 2)
        cl.setSpacing(6)
        dot = QtWidgets.QLabel()
        dot.setPixmap(style.dot_icon(style.START).pixmap(10, 10))
        self.stim_chip_text = QtWidgets.QLabel("Stimulating")
        self.stim_chip_text.setObjectName("stimChipText")
        self.btn_chip_stop = QtWidgets.QPushButton("Stop")
        self.btn_chip_stop.setToolTip("Stop the stimulus and set the output to 0 V (Esc)")
        self.btn_chip_stop.clicked.connect(self.stop_stimulus)
        cl.addWidget(dot); cl.addWidget(self.stim_chip_text); cl.addWidget(self.btn_chip_stop)
        self.stim_chip.hide()
        self.btn_theme = QtWidgets.QToolButton()
        self.btn_theme.setAutoRaise(True)
        self.btn_theme.setIconSize(QtCore.QSize(20, 20))
        self.btn_theme.clicked.connect(self.toggle_plot_theme)
        # The stimulus chip (while stimulating), the light/dark
        # toggle and the logo sit at the right end of the tab row, on every tab.
        self.tab_corner = QtWidgets.QWidget()
        cl2 = QtWidgets.QHBoxLayout(self.tab_corner)
        cl2.setContentsMargins(0, 2, 0, 2)
        cl2.setSpacing(6)
        cl2.addWidget(self.stim_chip, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
        # The bell, the light/dark switch, your card and the logo, together in one soft box.
        self.corner_box = QtWidgets.QFrame(objectName="cornerBox")
        cb2 = QtWidgets.QHBoxLayout(self.corner_box)
        cb2.setContentsMargins(10, 0, 8, 0)
        cb2.setSpacing(8)
        self.btn_eft = EftButton(self)          # the help chatbot, once the instructor turns it on
        cb2.addWidget(self.btn_eft)
        from .bell import Bell
        self.bell = Bell(self)                  # what's unread: replies, What's New, suggestions waiting
        cb2.addWidget(self.bell)
        from .visibilitypanel import StudentViewButton
        self.btn_student_view = StudentViewButton(self)     # instructors: see Newt as students do
        cb2.addWidget(self.btn_student_view)
        from .publishqueue import Pill
        self.publish_pill = Pill(self)          # the instructor's changes waiting to be published
        cb2.addWidget(self.publish_pill)
        self.btn_theme.setIconSize(QtCore.QSize(32, 32))
        cb2.addWidget(self.btn_theme)
        from .users import UserBadge
        self.user_badge = UserBadge(self.settings, self.switch_user, self.log_out)
        self.user_badge.setVisible(hasattr(self.settings, "user"))     # (not when tests hand in plain settings)
        cb2.addWidget(self.user_badge)
        self.logo = QtWidgets.QToolButton()
        self.logo.setIcon(app_icon())
        self.logo.setIconSize(QtCore.QSize(43, 43))
        self.logo.setAutoRaise(True)
        self.logo.setStyleSheet("QToolButton { border: 0; background: transparent; padding: 0; }")
        self.logo.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.logo.setToolTip("About NEWT")
        self.logo.clicked.connect(self._show_about)
        cb2.addWidget(self.logo)
        cl2.addWidget(self.corner_box)
        self._update_theme_button()
        sc = QtGui.QShortcut(QtGui.QKeySequence("C"), self)
        sc.activated.connect(self._focus_comment)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+F"), self, activated=lambda: self.fire_stimulus())
        QtGui.QShortcut(QtGui.QKeySequence("Esc"), self, activated=self._escape)
        # Text boxes keep their own arrow keys (Qt lets them claim the key first).
        # ← → step Analysis's trial (on Record, the click cursor one sample); ↑ ↓ step through the Acquisition Trials list
        # (the DataPad's table claims ↑ ↓ for its rows while it has focus: PadView.eventFilter).
        QtGui.QShortcut(QtGui.QKeySequence("Left"), self, activated=lambda: self.analysis_step(-1))
        QtGui.QShortcut(QtGui.QKeySequence("Right"), self, activated=lambda: self.analysis_step(1))
        QtGui.QShortcut(QtGui.QKeySequence("Up"), self, activated=lambda: self.step_trial(-1))
        QtGui.QShortcut(QtGui.QKeySequence("Down"), self, activated=lambda: self.step_trial(1))
        QtGui.QShortcut(QtGui.QKeySequence("Shift+Up"), self, activated=lambda: self.step_trial(-1, extend=True))
        QtGui.QShortcut(QtGui.QKeySequence("Shift+Down"), self, activated=lambda: self.step_trial(1, extend=True))

        record_page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(record_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.plot_area = PlotArea()
        self.plot_area.resized.connect(self._fit_strips)
        self.plot_layout = QtWidgets.QVBoxLayout(self.plot_area)
        self.plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_layout.setSpacing(2)
        self.plots, self.curves, self.strips = [], [], []
        self.plot_units, self._readout_items, self._readout_at = [], [], None   # click/highlight readout
        self.plot_widgets, self.curve_colors, self.curve_widths = [], [], []
        self.row_widgets = []

        self.channel_bar = QtWidgets.QWidget()
        cb = QtWidgets.QHBoxLayout(self.channel_bar)
        cb.setContentsMargins(4, 2, 4, 2)
        self.btn_add_ch = QtWidgets.QPushButton("+ Add channel")
        self.btn_add_ch.clicked.connect(lambda: QtCore.QTimer.singleShot(0, self.add_channel))
        self.btn_save_setup = QtWidgets.QPushButton("Save channel setup…")
        self.btn_save_setup.setToolTip("Save these channels to a config file to reuse later")
        self.btn_save_setup.clicked.connect(self.save_setup_dialog)
        cb.addWidget(self.btn_add_ch)
        cb.addWidget(self.btn_save_setup)
        cb.addStretch(1)
        # Bottom of the Acquisition page: channel buttons (live only) on the left,
        # Comments on the right (live and review). It lives here rather than in the
        # toolbar so it's on screen whenever Acquisition is.
        self.bottom_bar = QtWidgets.QWidget()
        bb = QtWidgets.QHBoxLayout(self.bottom_bar)
        bb.setContentsMargins(0, 0, 4, 0)
        bb.setSpacing(0)
        bb.addWidget(self.channel_bar, 1)
        bb.addStretch(0)
        self.btn_calc = QtWidgets.QPushButton("ƒ Analysis channels")
        self.btn_calc.setToolTip("Channels calculated from the others, like LabChart's channel calculations: "
                                 "digital filters, smoothing, RMS, derivative, integral, arithmetic, and "
                                 "cyclic measurements (rate meter, period, cyclic height, event count)")
        menu = QtWidgets.QMenu(self.btn_calc)
        self.act_add_calc = menu.addAction("Add analysis channel…", lambda: self.analysis_channel_dialog())
        self.act_add_calc.setToolTip("Pick a source channel and a calculation; it can use other analysis "
                                     "channels too")
        self.btn_calc.setMenu(menu)
        bb.addWidget(self.btn_calc)
        bb.addSpacing(6)
        # Overlay channels: a tool on the time bar, beside the zoom box.
        self.btn_overlay_ch = QtWidgets.QToolButton(checkable=True)
        self.btn_overlay_ch.setObjectName("tool")               # accent blue while on
        self.btn_overlay_ch.setToolTip("Overlay channels: draw the channels in one plot, each scaled to "
                                       "fill its height. The arrow picks which channels are overlaid")
        self.btn_overlay_ch.setAccessibleName("Overlay channels")
        self.btn_overlay_ch.setFixedSize(42, 26)                 # room for the menu arrow
        self.btn_overlay_ch.setChecked(self.settings.value("overlay_channels", False, type=bool))
        self.btn_overlay_ch.toggled.connect(self.set_channel_overlay)
        # Its arrow: which channels are in the overlay (the others keep their own plots).
        self.overlay_out = {n for n in self.settings.value("overlay_excluded", "", type=str).split("\n") if n}
        menu = QtWidgets.QMenu(self.btn_overlay_ch)
        menu.aboutToShow.connect(lambda: self.overlay_menu(menu))
        self.btn_overlay_ch.setMenu(menu)
        self.btn_overlay_ch.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        bb.addWidget(self.btn_comments)
        bb.addSpacing(6)
        # Time scale, at the bottom right like LabChart's: newest data, all the data,
        # zoom out, Window (the toolbar's, mirrored) and zoom in.
        self.time_bar = QtWidgets.QWidget()
        tl = QtWidgets.QHBoxLayout(self.time_bar)
        tl.setContentsMargins(12, 2, 0, 2)
        tl.setSpacing(4)
        self._time_buttons = {}
        for kind, tip, slot in (("end", "Show the newest data", self._time_to_end),
                                ("fit_x", "Show all the data", self._time_fit_all),
                                ("out", "Zoom out in time (twice the Window)", lambda: self._zoom_time(2.0)),
                                ("in", "Zoom in in time (half the Window)", lambda: self._zoom_time(0.5))):
            b = QtWidgets.QToolButton()
            b.setToolTip(tip)
            b.setAccessibleName(tip.split(" (")[0])
            b.setFixedSize(30, 26)
            b.clicked.connect(slot)
            self._time_buttons[kind] = b
        # The zoom box tool (LabChart's magnifier): a plain drag draws the box.
        self._zoom_stack = []                    # plots box-zoomed, newest last, for Back
        self.btn_box_zoom = QtWidgets.QToolButton(checkable=True)
        self.btn_box_zoom.setToolTip("Zoom box: drag a box on a plot to zoom to it (every channel "
                                     "follows in time); double-click shows all the data. "
                                     "With a stretch highlighted, it zooms to that stretch. "
                                     "Without it, Cmd+drag does the same")
        self.btn_box_zoom.setAccessibleName("Zoom box")
        self.btn_box_zoom.setObjectName("tool")               # accent blue while on
        self.btn_box_zoom.setFixedSize(30, 26)
        self.btn_box_zoom.setChecked(self.settings.value("box_zoom", False, type=bool))
        self.btn_box_zoom.toggled.connect(self._box_zoom_toggled)
        self._time_buttons["box"] = self.btn_box_zoom
        self._time_buttons["overlay"] = self.btn_overlay_ch
        b = QtWidgets.QToolButton()
        b.setToolTip("Back: undo the last box zoom (or Cmd+click on the plot)")
        b.setAccessibleName("Back a zoom")
        b.setFixedSize(30, 26)
        b.clicked.connect(self._zoom_back)
        self._time_buttons["back"] = b
        self.window_box.valueChanged.connect(lambda *_: self._sync_time_bar())
        tb_ = self._time_buttons
        for w in (tb_["box"], tb_["back"], tb_["overlay"], None, tb_["end"], tb_["fit_x"], None,
                  tb_["out"], self.window_box, tb_["in"]):
            tl.addSpacing(6) if w is None else tl.addWidget(w)
        bb.addWidget(self.time_bar)
        self._update_theme_button()                 # the time bar's icons

        self.scroll = QtWidgets.QScrollBar(QtCore.Qt.Orientation.Horizontal)
        self.scroll.valueChanged.connect(self._scrolled)
        self.comments_panel = CommentsPanel()
        self.comments_panel.edited.connect(self.edit_comment)
        self.comments_panel.deleted.connect(self.delete_comment)
        self.comments_panel.jump.connect(self.jump_to)
        self.comments_panel.closed.connect(lambda: self.btn_comments.setChecked(False))
        # Trials, always on screen: Live and every trial recorded (or, in review, the
        # session's trials), in their stimulus groups. Clicking one shows it.
        self.trials_panel = TrialsBrowser()
        self.trials_panel.activated.connect(self._activate)
        self.trials_panel.selection.connect(self.overlay_trials)
        self.trials_panel.rename_requested.connect(self._rename_dialog)
        self.trials_panel.move_requested.connect(
            lambda i, page: self.move_trial(i, page) if page else self._new_group_dialog(i))
        self.trials_panel.stim_channel_picked.connect(self.set_stim_channel)
        self.trials_panel.organize_picked.connect(lambda k: self.set_organize(k, self._panel_folder()))
        self.trial_label = str(self.settings.value("trial_label", "") or "")
        self.trials_panel.label_box.setText(self.trial_label)
        self.trials_panel.label_changed.connect(self.set_trial_label)
        self.trials_panel.step_requested.connect(self.step_record_list)
        self.trials_panel.step_extend_requested.connect(lambda d: self.step_record_list(d, extend=True))
        self.trials_panel.delete_requested.connect(
            lambda idx: self.delete_trials([p for i, p in enumerate(self._panel_paths()) if i in idx]))
        self.trials_panel.split_requested.connect(
            lambda idx: self.split_trials([p for i, p in enumerate(self._panel_paths()) if i in idx]))
        self.trials_panel.split_rest_requested.connect(
            lambda idx: self.split_at_rest_dialog([p for i, p in enumerate(self._panel_paths()) if i in idx]))
        self.trials_panel.stimuli_of = lambda i: (trialfile.stimuli_count(ps[i])
                                                  if 0 <= i < len(ps := self._panel_paths()) else 0)
        self.trials_panel.reset_requested.connect(self._reset_groups_dialog)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        # Trials, and under it the stimulator (built once the Simple Stimulus page exists)
        left_box = QtWidgets.QWidget()
        self.left_column = QtWidgets.QVBoxLayout(left_box)
        self.left_column.setContentsMargins(0, 0, 0, 0)
        self.left_column.setSpacing(0)
        # Above Trials: between a real input device and the simulators' cells
        sim_box = QtWidgets.QWidget()
        sb = QtWidgets.QVBoxLayout(sim_box)
        sb.setContentsMargins(8, 8, 8, 6)
        self.btn_input_mode = QtWidgets.QPushButton()
        self.btn_input_mode.clicked.connect(self._input_mode_clicked)
        self._show_input_mode()
        sb.addWidget(self.btn_input_mode)
        self.left_column.addWidget(sim_box)
        self.left_column.addWidget(self.trials_panel, 1)
        # In a scroll area: on a short screen the column scrolls instead of making the
        # window taller than the screen. As wide as the column, plus the bar while it shows.
        left_scroll = QtWidgets.QScrollArea()
        left_scroll.setWidget(left_box)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Ignored)
        bar = left_scroll.style().pixelMetric(QtWidgets.QStyle.PixelMetric.PM_ScrollBarExtent)
        fit_left = lambda *_: left_scroll.setFixedWidth(
            left_box.minimumSizeHint().width() + (bar if left_scroll.verticalScrollBar().maximum() else 0))
        left_scroll.verticalScrollBar().rangeChanged.connect(fit_left)
        row.addWidget(left_scroll)
        row.addWidget(self.plot_area, 1)
        row.addWidget(self.comments_panel)
        from .video import CameraPanel
        self.camera_panel = CameraPanel()
        self.camera_panel.closed.connect(lambda: self.show_camera(False))
        self.camera_panel.hide()
        row.addWidget(self.camera_panel)
        lay.addLayout(row, 1)
        lay.addWidget(self._build_run_bar())
        lay.addWidget(self.bottom_bar)
        lay.addWidget(self.scroll)
        self.stim_editors = StimEditors(self)
        self.protocol_runner = ProtocolRunner(self)
        self.complex_page = ComplexStimPage(self, self.stim_editors, self.protocol_runner)   # the two, as one page
        self.simple_page = SimpleStimPage(self)       # a pulse, pair or train, for teaching labs
        self.window_saver = WindowSaver(self)         # its "save just around each stimulus"
        self.dock_stim = DockedStimulator(self, self.simple_page)    # its main controls, under Trials
        self.left_column.addWidget(self.dock_stim)
        self.dock_design = DockedDesign(self)                        # or Complex Stimulus's Run
        self.left_column.addWidget(self.dock_design)
        self.dock_timed = DockedTimed(self)                          # or, with no stimulus, timed runs
        self.left_column.addWidget(self.dock_timed)
        self._wire_run_plan()
        self.set_record_stim(self.settings.value("record_stim", "none"))
        fit_left()
        self.analysis_page = AnalysisPage(self)
        self.trials_panel.color_requested.connect(self.analysis_page.pick_color)
        self.trials_panel.color_cleared.connect(lambda name: self.analysis_page.set_group_color(name, None))
        # What the simulated backend records. Always editable; with a real input device a banner
        # over each says so and offers to switch.
        self.sim_page = SimPage(self)
        self.breadboard_page = BreadboardPage(self)
        self.bristle_page = BristlePage(self)
        # The lessons: teaching pages, always available, in the course's order (lessons/course.js).
        # Only the lessons the course includes get a tab; Choose lessons picks them and their order.
        # Newt starts on its own copy; run() then switches to the live site (start_live_lessons).
        self.lessons_live = False
        self._live_course = None     # the live site's course list, once fetched (or as last seen)
        self._live_fetched = 0.0
        self._net = None
        self.lesson_pages = {c["id"]: LessonPage(self, page=LESSON_PAGES / c["file"], what=c.get("tab") or c["id"],
                                                   on_link=self._lesson_link)
                             for c in course() if c.get("on")}
        lesson_tabs = [(pid, page.what, page) for pid, page in self.lesson_pages.items()]
        self.course_page = LessonPage(self, page=COURSE_PAGE, what="Choose lessons")
        labs = lab_tabs(self)                   # the lab handouts
        self.lab_pages = {pid: page for pid, _, page in labs}
        # The landing page: the neuron map and the lesson list. Its links show the lesson's tab.
        self.home_page = LessonPage(self, page=HOME_PAGE, what="Overview", on_link=self._lesson_link)
        self.chk_live_lessons = QtWidgets.QCheckBox("Lessons from the live site")
        self.chk_live_lessons.setChecked(self.settings.value("lessons_live", True, type=bool))
        self.chk_live_lessons.setToolTip("Show the lessons as they are on the lessons website, so newly unlocked lessons "
                                         "appear without updating Newt (offline, Newt shows its own copy). Untick to "
                                         "use and edit this computer's copy: Choose lessons and Edit lesson. (Edit text works either way.)")
        self.chk_live_lessons.toggled.connect(self.set_live_lessons)
        self.home_page.add_tool(self.chk_live_lessons)
        own(self, self.chk_live_lessons)
        # Record, Simple Stimulus and Complex Stimulus are sub-pages of Acquisition.
        # The Guide: the getting started quests and the guides. Last in the list of pages (Record is
        # what a plain start shows first), first along the tabs.
        self.guide_page = GuidePage(self)
        self.instructor_page = None             # the Instructor tab: instructors, and TAs in part (instructorpage.py)
        from .instructorpage import InstructorPage, sections
        if sections(self.settings):            # a TA sees only its Questions; the development branch, What Students See
            self.instructor_page = InstructorPage(self)
        instructor = [("instructor", "Instructor", self.instructor_page)] if self.instructor_page else []
        # Each tab: (id, its name on screen, its page). The ids are older than the names and stay as
        # they are because they are saved: in .newt files (tabs.shown), in instructors' visibility
        # lists ("page:stim") and in the quests' steps. So "acq" is Record, "stim" Complex Stimulus,
        # "analysis" the DataPad, "plotcanvas" the Figure Canvas, "board" the Breadboard simulator
        # and "start" the Guide.
        self.tabs = TabArea([
            ("acq", "Record", record_page),
            ("simple", "Simple Stimulus", self.simple_page),
            ("stim", "Complex Stimulus", self.complex_page),
            ("analysis", "DataPad", self.analysis_page),
            ("singleplot", "Single Plot", self.analysis_page.single_plot),
            ("plotcanvas", "Figure Canvas", self.analysis_page.figure_canvas),
            ("board", "Breadboard simulator", with_banner(self, self.breadboard_page)),
            ("bristle", "Bristle simulator", with_banner(self, self.bristle_page)),
            ("sim", "Neural network simulator", with_banner(self, self.sim_page)),
            *labs,
            ("lessonhome", "Overview", self.home_page),
            *lesson_tabs,
            ("course", "Choose lessons", self.course_page),
            ("start", "Guide", self.guide_page),
            *instructor], groups=[
            ("start", "Guide", ["start"]),
            ("acquisition", "Acquisition", ["acq", "simple", "stim"]),
            ("analysis", "Analysis", ["analysis", "singleplot", "plotcanvas"]),
            ("datasim", "Data Simulation", ["board", "bristle", "sim"]),   # data sources Acquisition can record
            ("labs", "Labs", list(self.lab_pages)),
            ("lessons", "Lessons", ["lessonhome", *self.lesson_pages, "course"]),
            ("instructor", "Instructor", ["instructor"]),
        ])
        self.tabs.set_units({c["id"]: c.get("unit") for c in course() if c.get("on")})   # the course's units (Unit 1)
        if self.instructor_page is not None:
            self.instructor_page.count.connect(self._suggestions_waiting)
            self.instructor_page.asked.connect(self._questions_waiting)
            QtCore.QTimer.singleShot(4000, self.instructor_page.prefetch)   # the count, without opening the tab
        # Timers of the window's own, so a closed window neither waits for them nor gets called back
        QtCore.QTimer(self, singleShot=True, interval=8000,
                      timeout=lambda: suggestions.check_replies(self)).start()   # replies to this user's suggestions
        QtCore.QTimer(self, singleShot=True, interval=9000,
                      timeout=lambda: questions.check(self)).start()   # answers to this user's questions; questions waiting
        self.tabs.changed.connect(self._tabs_changed)
        self._build_undo()
        self.tabs.set_corner(self.tab_corner)
        # A guide opens in a drawer on the right, beside the work (hidden until one is asked for)
        self.guide_drawer = GuideDrawer(self)
        self.guide_drawer.hide()
        self.body_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.body_split.setChildrenCollapsible(False)
        self.body_split.addWidget(self.tabs)
        self.body_split.addWidget(self.guide_drawer)
        # Eft, the help chatbot, in the same place: one of the two shows at a time
        self.eft_drawer = EftDrawer(self)
        self.eft_drawer.hide()
        self.body_split.addWidget(self.eft_drawer)
        self.body_split.setStretchFactor(0, 1)
        self.setCentralWidget(self.body_split)
        self.quest = Quest(self)       # the getting started quest: nothing is made until it is offered
        self.guide_page.set_quest(self.quest)
        self.questbook = None          # Quests & Rewards: made the first time it is opened
        self.dictionary = None         # Learn › Newt Dictionary: made the first time it is opened
        self.user_badge.open_quests = self.open_quests
        from .questtest import QuestTester
        self.quest_tester = QuestTester(self)   # the instructor's: checkpoints, bug snapshots, jumps (Instructor tab)
        self._setup_visibility()
        if self.settings.value("wear_logo", ""):
            self.wear_logo(str(self.settings.value("wear_logo", "")))

        self.status = QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.status)
        # Always visible, so a wrong wiring mode can't go unnoticed.
        self.wiring_label = QtWidgets.QLabel()
        self.wiring_label.setToolTip("Input wiring mode. Change it under Setup → Input wiring.")
        self.statusBar().addPermanentWidget(self.wiring_label)

    def _build_menu(self):
        m = self.menuBar().addMenu("&File")
        self.act_new = m.addAction("&New", self.new_session)
        self.act_new.setShortcut(QtGui.QKeySequence.StandardKey.New)
        self.act_open = m.addAction("&Open…", self.open_file_dialog)
        self.act_open.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        self.act_open_mat = m.addAction("Open .&mat File…", self.open_mat_dialog)
        self.act_open_mat.setToolTip("Review a LabChart export, or a .mat this app exported. "
                                     "The file itself is never changed.")
        self.act_append = m.addAction("&Append…", self.append_session_dialog)
        m.addSeparator()
        self.act_save = m.addAction("&Save", self.save)
        self.act_save.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        self.act_save.setToolTip("Save everything in one .newt file, which reopens NEWT as it is now")
        self.act_save_as = m.addAction("Save &As…", self.save_file_dialog)
        self.act_save_as.setShortcut(QtGui.QKeySequence("Ctrl+Shift+S"))
        self.act_save_folder = m.addAction("Save Session F&older As…", self.save_as_dialog)
        self.act_export = m.addAction("&Export…", self.export_dialog)
        self.act_export.setShortcut(QtGui.QKeySequence("Ctrl+E"))
        m.addSeparator()
        self.recent_menu = m.addMenu("&Recent Sessions")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        m.aboutToShow.connect(self._update_menu_state)
        # Undo and Redo: the tab in use's (undo.py), its name in the item ("Undo in DataPad")
        e = self.menuBar().addMenu("&Edit")
        self.act_undo = e.addAction("Undo", lambda: self.undo_watcher.undo())
        self.act_redo = e.addAction("Redo", lambda: self.undo_watcher.redo())
        for act, key in ((self.act_undo, QtGui.QKeySequence.StandardKey.Undo),
                         (self.act_redo, QtGui.QKeySequence.StandardKey.Redo)):
            act.setShortcut(key)
            act.setShortcutContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)   # a settings window too
            act.setEnabled(False)
        e.aboutToShow.connect(lambda: hasattr(self, "undo_watcher") and self.undo_watcher.flush())
        self._show_undo()

        s = self.setup_menu = self.menuBar().addMenu("&Setup")
        self.wiring_menu = s.addMenu("Input &wiring")
        group = QtGui.QActionGroup(self)
        self.act_wiring = {}
        for mode, text, tip in (
                ("RSE", "RSE — up to 8 inputs (aiN vs AI GND)",
                 "Each input is measured against AI GND. Every input you use must have a "
                 "connection to AI GND, or it picks up mains hum."),
                ("DIFF", "DIFF — up to 4 inputs (aiN minus ai(N+4))",
                 "Each input is measured against its partner: ai0−ai4, ai1−ai5, ai2−ai6, ai3−ai7. "
                 "Rejects hum common to both wires.")):
            a = self.wiring_menu.addAction(text, lambda mode=mode: self.apply_setup(terminal_config=mode))
            a.setCheckable(True)
            a.setToolTip(tip)
            group.addAction(a)
            self.act_wiring[mode] = a
        self.wiring_menu.setToolTipsVisible(True)
        self.input_menu = s.addMenu("Input &device")
        self.input_menu.setToolTipsVisible(True)
        self.input_menu.aboutToShow.connect(self._fill_input_menu)
        self.act_stim_units = s.addAction("&Stimulus units…", self.stim_units_dialog)
        self.act_stim_units.setToolTip("Show the stimulus in other units: a gain, or a current by Ohm's law")
        s.setToolTipsVisible(True)

        s.addSeparator()
        av = s.addMenu("&Audio/Video")
        self.listen_menu = av.addMenu("&Listen to")
        self.listen_menu.setToolTipsVisible(True)
        self.listen_menu.aboutToShow.connect(self._fill_listen_menu)
        self.act_play = av.addAction("&Play the shown part", self.toggle_playback)
        self.act_play.setShortcut(QtGui.QKeySequence("Space"))
        self.act_play.setToolTip("Review: play the channel listened to (or the first) from the left of the "
                                 "plots, with a cursor, and the trial's video in step. Space stops it")
        self.output_menu = av.addMenu("&Output device")
        self.output_menu.aboutToShow.connect(self._fill_output_menu)
        av.addSeparator()
        self.act_camera = av.addAction("&Camera panel", lambda: self.show_camera(self.act_camera.isChecked()))
        self.act_camera.setCheckable(True)
        av.setToolTipsVisible(True)
        self._listen = ""                      # the channel listened to ("" = none)
        self._audio_out = self.settings.value("audio_output", "")
        self._monitor = None
        self._player = None
        self._cursor_lines: list = []
        self._play_start = 0.0
        self._play_timer = QtCore.QTimer(self, interval=30, timeout=self._play_tick)

        v = s.addMenu("&Display")              # (was a View menu)
        self.act_auto_y = v.addAction("&Auto-scale voltage")
        self.act_auto_y.setCheckable(True)
        self.act_auto_y.setChecked(self.auto_scale_y)
        self.act_auto_y.toggled.connect(self.set_auto_scale_y)
        self.act_auto_y.setToolTip("On: each plot's voltage axis keeps resizing to fit its trace. "
                                   "Off: it stays where it is (Cmd+scroll to zoom it, or Ctrl+drag a box; Ctrl+click goes back).")
        self.act_separate_y = v.addAction("Overlaid channels on &separate axes")
        self.act_separate_y.setCheckable(True)
        self.act_separate_y.setChecked(self.settings.value("overlay_separate_axes", True, type=bool))
        self.act_separate_y.toggled.connect(self.set_overlay_axes)
        self.act_separate_y.setToolTip("With Overlay channels: each channel gets its own y axis (in its "
                                       "color) and is scaled to fill the plot. Off: one shared axis.")
        tm = v.addMenu("&Zoomed-out traces")
        group = QtGui.QActionGroup(self)
        self.act_trace_mode = {}
        for key, text, tip in (
                ("peak", "&Min and max (keeps spikes)",
                 "Each pixel shows the lowest and highest sample it covers, so spikes stay visible."),
                ("mean", "&Average (smooth)",
                 "Each pixel shows the average of the samples it covers, a moving average. "
                 "Smooth, but spikes shrink when zoomed out.")):
            a = tm.addAction(text, lambda key=key: self.set_trace_mode(key))
            a.setCheckable(True)
            a.setChecked(TraceCurve.mode == key)
            a.setToolTip(tip)
            group.addAction(a)
            self.act_trace_mode[key] = a
        tm.setToolTipsVisible(True)
        v.setToolTipsVisible(True)
        # Learn: everything students study (lessons, guides, quests), filled as it opens
        ln = self.menuBar().addMenu("&Learn")     # right after Setup
        self.lessons_menu = ln.addMenu("&Lessons")
        self.lessons_menu.aboutToShow.connect(self._fill_lessons_menu)
        self.guides_menu = ln.addMenu("&Guides")
        self.guides_menu.aboutToShow.connect(self._fill_guides_menu)
        self.quests_menu = ln.addMenu("&Quests")
        self.quests_menu.aboutToShow.connect(self._fill_quests_menu)
        ln.addSeparator()
        self.act_continue_quest = ln.addAction("&Continue current quest", self._continue_quest)
        self.act_continue_quest.setShortcut(QtGui.QKeySequence("Ctrl+Shift+K"))
        a = ln.addAction("Quests && &Rewards…", lambda: self.open_quests())
        a.setShortcut(QtGui.QKeySequence("Ctrl+Shift+R"))
        a.setToolTip("Every quest, what each one gives, and the logos, frames and titles to win")
        ln.addSeparator()
        a = ln.addAction("Newt &Dictionary…", self.open_dictionary)
        a.setToolTip("What each word in Newt means, and what other software and textbooks call it")
        self.act_eft = ln.addAction("Ask &Eft…", self.open_eft)
        self.act_eft.setToolTip("The help chatbot: ask how to do something in Newt")
        visibility.control(eftview.KEY, eftview.NAME, self.btn_eft, self.act_eft)
        a = ln.addAction("&Questions and answers…", lambda: questions.open_board(self))
        a.setToolTip("Every student's questions and the instructors' answers; ask your own")
        ln.aboutToShow.connect(lambda: self.act_continue_quest.setEnabled(self.quest.state == "on"))
        ln.setToolTipsVisible(True)
        a = ln.addAction("&About NEWT", self._show_about)
        a.setMenuRole(QtGui.QAction.MenuRole.AboutRole)      # a Mac puts it in the app menu
        self.updater = updater.Updater(self)                 # offers a newer Newt, when there is one
        if updater.installed():
            a = ln.addAction("Check for &updates…", lambda: self.updater.check(asked=True))
            a.setMenuRole(QtGui.QAction.MenuRole.ApplicationSpecificRole)
        # Learn › Guides › All guides…: made once (the Guides menu is refilled as it opens), and on
        # the window too, so its shortcut works before that menu has ever been opened
        self.act_all_guides = QtGui.QAction("All guides…", self, triggered=lambda: self.open_guide("index.html"))
        self.act_all_guides.setShortcut(QtGui.QKeySequence("Ctrl+?"))
        self.addAction(self.act_all_guides)

    # -- the Learn menu ----------------------------------------------------
    def _fill_lessons_menu(self) -> None:
        """Learn › Lessons: the Overview, then the course's lessons students may see, ✓ when done."""
        from .ranks import lesson_done, lesson_progress
        m = self.lessons_menu
        m.clear()
        m.addAction("&Overview", lambda: self.tabs.show_tab("lessonhome"))
        m.addSeparator()
        progress = lesson_progress(self.settings)
        for n, c in enumerate(self._course(), 1):
            a = m.addAction(f"{n}  {c['title']}", lambda file=c["file"]: self.open_lesson(file))
            a.setCheckable(True)
            a.setChecked(lesson_done(progress.get(c["file"], {}) if isinstance(progress.get(c["file"]), dict) else {}))
        if not self._course():
            m.addAction("No lessons yet").setEnabled(False)

    def _fill_guides_menu(self) -> None:
        """Learn › Guides: a submenu for each step (Build, Record, …), as on the Guide tab."""
        from .guidepage import GUIDES
        m = self.guides_menu
        m.clear()
        m.addAction(self.act_all_guides)
        m.addSeparator()
        for n, (group, pages) in enumerate(GUIDES, 1):
            pages = [(f, name) for f, name in pages if visibility.shown(f"guide:{f}")]
            if not pages:
                continue
            sub = m.addMenu(group if group == "More guides" else f"{n}  {group}")
            for f, name in pages:
                sub.addAction(name, lambda f=f: self.open_guide(f))

    def _fill_quests_menu(self) -> None:
        """Learn › Quests: a submenu for each quest line (only Getting started so far); ✓ done,
        ● the one on. Starting one goes through the Guide tab's button, as Quests & Rewards does."""
        from .ranks import done_levels
        m = self.quests_menu
        m.clear()
        q, done = self.quest, done_levels(self.settings)
        on = q.level if q.state == "on" else None
        line = m.addMenu("&Getting started")
        for i, lv in enumerate(q.levels):
            if not visibility.shown(f"quest:{lv.key}"):
                continue
            mark = "  ●" if i == on else ""
            a = line.addAction(f"{i}  {lv.title}{mark}", lambda i=i: self.guide_page.press(i))
            a.setCheckable(True)
            a.setChecked(lv.key in done)

    def _continue_quest(self) -> None:
        if self.quest.state == "on":
            self.guide_page.press(self.quest.level)

    def open_dictionary(self) -> None:
        """Learn › Newt Dictionary (dictionaryview.py): Newt's words, their meanings and other names."""
        from .dictionaryview import DictionaryWindow
        if self.dictionary is None:
            self.dictionary = DictionaryWindow(self)
        self.dictionary.show()
        self.dictionary.raise_()
        self.dictionary.activateWindow()

    def open_quests(self, tab: int = 0) -> None:
        """Quests & Rewards (questbook.py): the quest journal, and the logos, frames and titles to win."""
        from .questbook import QuestBook
        if self.questbook is None:
            self.questbook = QuestBook(self)
        self.questbook.open_at(tab)

    def lesson_progress(self, page: str, lesson: str, title: str, done: int, total: int) -> None:
        """A lesson page says how many of a lesson's checkpoint questions this person has
        answered: kept in their settings for the quest journal (questbook.py)."""
        from .ranks import lesson_progress
        rows = lesson_progress(self.settings)
        row = [str(title)[:120], max(0, int(done)), max(0, int(total))]
        if rows.get(page, {}).get(lesson) == row:
            return
        rows.setdefault(page, {})[lesson] = row
        self.settings.setValue("lesson_progress", json.dumps(rows))
        self.quest.moved.emit()                  # the Guide tab's rank and the journal follow

    def wear_logo(self, key: str) -> None:
        """The logo at the top right: the app's own newt, or one won in Quests & Rewards."""
        from .questbook import logo_icon
        icon = logo_icon(key)
        self.logo.setIcon(icon if icon is not None else app_icon())

    def wear_theme(self, key: str) -> None:
        """The app's colors: plain, or a color theme won in Quests & Rewards (style.SKINS)."""
        style.set_skin(key)
        self._apply_app_theme()

    def open_guide(self, file: str) -> None:
        """A guide (the Guide tab lists them), in the drawer on the right of the window. The
        first one opened gives the drawer about two fifths of the window."""
        d = self.guide_drawer
        first = d.page is None
        from_eft = self.eft_drawer.isVisible()
        self.eft_drawer.hide()
        d.back.setVisible(from_eft or (d.isVisible() and not d.back.isHidden()))
        d.apply_theme(self._app_mode())
        d.open(file)
        if first:
            w = self.body_split.width()
            side = max(d.minimumWidth(), min(620, int(w * 0.4)))
            self.body_split.setSizes([max(1, w - side), side, 0])

    def open_eft(self) -> None:
        """Eft, the help chatbot (eftview.py), in the guides' place on the right."""
        if not eftview.allowed():
            return
        d = self.eft_drawer
        if not d.isVisible():
            self.guide_drawer.hide()
            d.show()
            w = self.body_split.width()
            self.body_split.setSizes([max(1, w - eftview.WIDTH), 0, eftview.WIDTH])
        d.box.setFocus()

    def toggle_eft(self) -> None:
        if self.eft_drawer.isVisible():
            self.eft_drawer.hide()
        else:
            self.open_eft()

    # -- dark / light plots ------------------------------------------------
    def _set_curve_color(self, k: int, color: str) -> None:
        """Draw trace k in `color` (adjusted for contrast on the current background)."""
        self.curve_colors[k] = color
        self.curves[k].setPen(pg.mkPen(colors.display_color(color, self.plot_mode), width=self.curve_widths[k]))

    def _channel_width(self, strip: ChannelStrip, width: float) -> None:
        self.set_channel_width(self.rows.index(strip.row), width)

    def set_channel_width(self, index: int, width: float) -> None:
        """Change a channel's line thickness (display only; allowed while recording)."""
        from .channels import LINE_MAX, LINE_MIN
        width = min(LINE_MAX, max(LINE_MIN, float(width)))
        ch = self.rows[index].ch
        ch.width = width
        if ch in self.cfg.channels:
            k = self.cfg.channels.index(ch)
            if self.mode == LIVE and k < len(self.curves):
                self.curve_widths[k] = width
                self._set_curve_color(k, self.curve_colors[k])

    def _style_plot(self, pw: pg.PlotWidget) -> None:
        th = theme.THEMES[self.plot_mode]
        pw.setBackground(th.background)
        for name in ("left", "bottom"):
            ax = pw.getPlotItem().getAxis(name)
            ax.setPen(th.foreground)
            ax.setTextPen(th.foreground)

    def _update_theme_button(self) -> None:
        t = style.tokens(self._app_mode())
        ink = t["ink"]
        if hasattr(self, "corner_box"):          # solid, so the line between the rows doesn't show through
            self.corner_box.setStyleSheet(f"#cornerBox {{ border: 1px solid {t['line']}; border-radius: 12px; "
                                          f"background: {t['tabbar']}; }}")
        self.btn_theme.setIcon(theme.toggle_icon(self.plot_mode, ink))
        if hasattr(self, "bell"):
            self.bell.set_ink(ink)
        if hasattr(self, "btn_student_view"):
            self.btn_student_view.set_ink(ink)
        self.btn_theme.setToolTip("Dark mode: click for light mode" if self.plot_mode == theme.DARK
                                  else "Light mode: click for dark mode")
        for kind, b in getattr(self, "_time_buttons", {}).items():
            icon = style.scale_icon(kind, ink)
            if kind in ("box", "overlay"):          # white on the accent blue while on
                on = style.scale_icon(kind, "#ffffff").pixmap(QtCore.QSize(16, 16), 2.0)
                icon.addPixmap(on, QtGui.QIcon.Mode.Normal, QtGui.QIcon.State.On)
            b.setIcon(icon)
        for strip in getattr(self, "strips", []):
            if hasattr(strip, "set_ink"):
                strip.set_ink(ink)

    def _suggestions_waiting(self, n: int) -> None:
        self._suggest_waiting = n
        self._instructor_badge()

    def _questions_waiting(self, n: int) -> None:
        """Students' questions waiting for an answer (questions.py): the Instructor tab and the bell."""
        self._questions_open = n
        if self.instructor_page is not None and self.sender() is not self.instructor_page:
            self.instructor_page.buttons["questions"].setText(f"Questions   ({n})" if n else "Questions")
        self._instructor_badge()

    def _instructor_badge(self) -> None:
        """Waiting counts show on the bell only, never on the Instructor tab."""
        self.bell.refresh()

    def _app_mode(self) -> str:
        return style.DARK if self.plot_mode == theme.DARK else style.LIGHT

    def reload_lessons(self) -> None:
        """The course changed (Choose lessons saved it): show its lessons under the Lessons
        tab, in its order. Lessons that stay keep their pages as they are."""
        old = self.lesson_pages
        self.lesson_pages = {}
        for c in self._course():
            if c.get("on"):
                page = old.get(c["id"])
                if page is None:
                    page = LessonPage(self, page=LESSON_PAGES / c["file"], what=c.get("tab") or c["id"],
                                        on_link=self._lesson_link)
                    page.set_live(self.lessons_live)
                    page.apply_theme(self._app_mode())
                self.lesson_pages[c["id"]] = page
        # Choose lessons edits this computer's copy, so it has no tab while the live site is shown
        choose = [] if self.lessons_live else [("course", "Choose lessons", self.course_page)]
        for w in self.tabs.set_group("lessons", [("lessonhome", "Overview", self.home_page),
                                                 *((pid, page.what, page) for pid, page in self.lesson_pages.items()),
                                                 *choose]):
            if w is not self.course_page:
                w.deleteLater()
        self.tabs.set_hidden(self._hidden_tabs)     # again: Choose lessons may have just come back
        self.tabs.set_units({c["id"]: c.get("unit") for c in self._course() if c.get("on")})
        self.home_page.reload_fresh()   # its map and list follow the course too

    def _course_all(self) -> list[dict]:
        """The course as written: the live site's, or this computer's."""
        if self.lessons_live and self._live_course is not None:
            return self._live_course
        return course()

    def _course(self) -> list[dict]:
        """The course the Lessons tabs follow: the lessons in it that students may see (visibility.py)."""
        return [c for c in self._course_all() if visibility.shown(f"lesson:{c['id']}")]

    # -- what students see (visibility.py) ------------------------------------------------------
    VISIBILITY_EVERY = 3 * 60 * 60 * 1000      # ask the site again this often (and see if the day changed)
    LESSON_GROUP = "lessons"

    def _setup_visibility(self) -> None:
        from .users import is_admin
        from .roster import rank_of
        visibility.instructor = is_admin(self.settings)
        visibility.rank = rank_of(self.settings)
        visibility.signals.changed.connect(self.apply_visibility)
        self._vis_timer = QtCore.QTimer(self)
        self._vis_timer.setInterval(self.VISIBILITY_EVERY)
        self._vis_timer.timeout.connect(self._fetch_visibility)
        self._vis_timer.timeout.connect(self.apply_visibility)      # a date may have come
        self._vis_timer.start()
        self._vis_shown = None
        from .whatsnew import WhatsNew
        self.whats_new = WhatsNew(self)
        self.apply_visibility()
        QtCore.QTimer.singleShot(0, self._fetch_visibility)

    def _show_live_tick(self) -> None:
        """Lessons from the live site is the instructor's (start_live_lessons puts a student's Newt
        left on its own copy back on the site)."""
        if self.chk_live_lessons.isWindow():
            return                              # not in the Overview yet, which asks again once built
        self.chk_live_lessons.setVisible(self._instructor_tools())

    def _instructor_tools(self) -> bool:
        """Whether to show the lessons' instructor tools: not to students, nor while previewing as one."""
        return visibility.instructor and not visibility.preview

    def apply_visibility(self) -> None:
        """Show and hide pages, lessons, guides, quests and controls as the list says."""
        self._apply_preview()
        self._show_live_tick()
        lessons = set(self.tabs.groups and next((k for g, _, k in self.tabs.groups if g == self.LESSON_GROUP), []))
        pages = [p for p in self.tabs.ids if p not in lessons]
        def key(p):                                 # the list's name for a tab: a lab, a lesson or a page
            if p in self.lab_pages:
                return f"lab:{p}"
            return f"lesson:{p}" if p in lessons and p != "lessonhome" else f"page:{p}"
        hidden = {p for p in pages if not visibility.shown(key(p)) and p != "instructor"}
        if not visibility.shown("page:lessonhome"):
            hidden.add("lessonhome")                # the Overview: listed with the lessons, ruled as a page
        if visibility.preview and self.instructor_page is not None:
            hidden.add("instructor")                # as a student sees Newt: no Instructor tab
        if not self._instructor_tools():
            hidden.add("course")                    # Choose lessons is the instructor's
        self._hidden_tabs = hidden
        hid_lessons = {c["id"] for c in self._course_all() if not visibility.shown(f"lesson:{c['id']}")}
        # The Overview lists only published lessons, for the instructor too
        unpublished = hid_lessons if not self._instructor_tools() else {
            c["id"] for c in self._course_all() if not visibility.published(f"lesson:{c['id']}")}
        state = (frozenset(hidden), frozenset(hid_lessons), frozenset(unpublished),
                 tuple(sorted((k, visibility.shown(k), visibility.mark(k))
                              for k in visibility.listed() | {k for k, _ in visibility.controls()})))
        if state == self._vis_shown:
            return
        self._vis_shown = state
        self.tabs.set_mark_of(lambda pid: visibility.mark(key(pid)) if pid != "instructor" else None)
        self.tabs.set_hidden(hidden)
        if set(self.lesson_pages) & hid_lessons or any(
                c["id"] not in self.lesson_pages for c in self._course() if c.get("on")):
            self.reload_lessons()
        self.home_page.hide_lessons(unpublished)
        self.home_page.hide_choose(not self._instructor_tools())
        for page in (*self.lesson_pages.values(), *getattr(self, "_lesson_windows", {}).values()):
            page.apply_parts()
        self.guide_page.apply_visibility()
        visibility.apply_controls()
        if not eftview.allowed():               # turned off, or previewing as someone who doesn't have it
            self.eft_drawer.hide()
            self.guide_drawer.back.hide()
        if getattr(self, "questbook", None) is not None and self.questbook.isVisible():
            self.questbook.refresh()

    def _apply_preview(self) -> None:
        """Preview as a student: instructor tools go away, an outlined window with End preview."""
        on = visibility.preview
        if on == getattr(self, "_previewing", False):
            return
        self._previewing = on
        from .visibilitypanel import PreviewFrame
        if getattr(self, "_preview_frame", None) is None:
            self._preview_frame = PreviewFrame(self, self.end_preview)
        self._preview_frame.set_on(on)
        # the Instructor tab (What Students See in it) goes while previewing; End preview brings it back

    def end_preview(self) -> None:
        visibility.set_preview(False)
        if getattr(self, "_preview_from_instructor", False):
            self.tabs.show_tab("instructor")        # (hidden while previewing)
        self._preview_from_instructor = False

    def _fetch_visibility(self) -> None:
        """Ask the lessons site for visibility.json; the answer comes back on the event loop."""
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            return
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(LIVE_SITE + visibility.FILE))
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(8000)
        reply = self._net.get(req)
        reply.finished.connect(lambda: self._visibility_arrived(reply))

    def _visibility_arrived(self, reply) -> None:
        reply.deleteLater()
        err = reply.error()
        if err == reply.NetworkError.NoError:
            text = bytes(reply.readAll()).decode("utf-8", "replace")
            visibility.store_live(text)
            self._report_visibility("read" if visibility.parse(text) is not None else "unreadable")
        elif err == reply.NetworkError.ContentNotFoundError:
            visibility.store_live(None)                    # the site has none: everything shown
            self._report_visibility("missing")
        else:
            self._report_visibility("unreachable")
        if visibility.has_live():
            self.whats_new.check()                         # newly shown things (whatsnew.py)
        # offline or the site is down: keep following the list as last read

    def _report_visibility(self, got: str) -> None:
        """Tell the instructor's usage Sheet which list this copy follows, and anything on screen that the
        list hides or missing that it shows: read after the rules were applied, from the tabs and buttons themselves."""
        def key(p):
            return f"lab:{p}" if p in self.lab_pages else f"lesson:{p}" if p in self.lesson_pages else f"page:{p}"
        off = {key(p): p in self.tabs.hidden for p in self.tabs.ids if p not in ("instructor", "course")}
        showing = [k for k, out in off.items() if visibility.hidden_now(k) and not out] + visibility.controls_showing()
        missing = [k for k, out in off.items() if out and not visibility.hidden_now(k)]
        usage.log("visibility", visibility.live_stamp(), got=got, rank=visibility.viewer(),
                  showing=showing[:50], missing=missing[:50])

    def open_visibility(self) -> None:
        """What Students See, in the Instructor tab: instructors only."""
        self.open_instructor("vis")

    def open_instructor(self, section: str = "usage") -> None:
        """The Instructor tab, at one of its sections (instructorpage.SECTIONS)."""
        if self.instructor_page is None:
            return
        self.tabs.show_tab("instructor")
        self.instructor_page.show_section(section)

    def start_live_lessons(self) -> None:
        """Called once the window is up: follow the live site if the Overview's switch says to. Students
        don't see the switch, so theirs always does."""
        if not visibility.instructor and not self.chk_live_lessons.isChecked():
            self.chk_live_lessons.setChecked(True)      # (its toggled signal does the rest)
            return
        if self.chk_live_lessons.isChecked():
            self.set_live_lessons(True)

    def set_live_lessons(self, on: bool) -> None:
        """The Overview's Lessons from the live site. On: the lesson pages and the course list come
        from the lessons website (the list as last seen until it has been fetched again, and
        Newt's own pages when the site can't be reached). Off: this computer's copy."""
        self.settings.setValue("lessons_live", on)
        self.lessons_live = on
        self._live_course = None
        from . import ranks
        ranks.reload()                          # the published points count only while the lessons are live
        if on:
            try:
                self._live_course = parse_course(self.settings.value("lessons_live_course", "", type=str))
            except ValueError:
                pass
            self._fetch_live_course()
        for page in (self.home_page, *self.lesson_pages.values(), *self.lab_pages.values(),
                      *getattr(self, "_lesson_windows", {}).values()):
            page.set_live(on)
        self.reload_lessons()

    def _fetch_live_course(self) -> None:
        """Ask the live site for its course list. The answer comes back on the event loop
        (nothing waits for it), and the Lessons tabs follow it if it has changed."""
        try:
            from PyQt6 import QtNetwork
        except ImportError:
            return
        if self._net is None:
            self._net = QtNetwork.QNetworkAccessManager(self)
        self._live_fetched = time.monotonic()
        req = QtNetwork.QNetworkRequest(QtCore.QUrl(LIVE_SITE + "course.js"))
        req.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                         QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setTransferTimeout(8000)
        reply = self._net.get(req)
        reply.finished.connect(lambda: self._live_course_arrived(reply))
        preq = QtNetwork.QNetworkRequest(QtCore.QUrl(LIVE_SITE + "points.json"))   # the instructor's points and rewards
        preq.setAttribute(QtNetwork.QNetworkRequest.Attribute.CacheLoadControlAttribute,
                          QtNetwork.QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        preq.setTransferTimeout(8000)
        points = self._net.get(preq)
        points.finished.connect(lambda: self._live_points_arrived(points))

    def _live_points_arrived(self, reply) -> None:
        """The lessons site's points and rewards (pointsform.py, published by an instructor): kept, and
        counted with from now on. A site with none: Newt's own."""
        from . import ranks
        reply.deleteLater()
        err = reply.error()
        if not self.lessons_live or err not in (reply.NetworkError.NoError, reply.NetworkError.ContentNotFoundError):
            return
        text = bytes(reply.readAll()).decode("utf-8", "replace") if err == reply.NetworkError.NoError else None
        if ranks.store_live(text):
            self.user_badge.update()
            if hasattr(self, "guide_page"):
                self.guide_page.refresh()
            if getattr(self, "questbook", None) is not None and self.questbook.isVisible():
                self.questbook.refresh()

    def _live_course_arrived(self, reply) -> None:
        reply.deleteLater()
        if not self.lessons_live or reply.error() != reply.NetworkError.NoError:
            return
        text = bytes(reply.readAll()).decode("utf-8", "replace")
        try:
            items = parse_course(text)
        except ValueError:
            return
        changed = items != self._course_all()
        self._live_course = items
        self.settings.setValue("lessons_live_course", text)
        if changed:
            self.reload_lessons()

    def _lesson_link(self, file: str, part: str = "") -> bool:
        """A link to another lesson page was clicked on the Overview or a lesson: show that
        page's tab. A link to the Overview with a part of its neuron map after # (a lesson's
        strip: index.html#dend) opens the map at that part. False for a file that isn't one of
        Newt's lesson pages (the view then follows the link itself)."""
        if file == HOME_PAGE.name:
            self.home_page.show_part(part)
            self.tabs.show_tab("lessonhome")
            return True
        if file == COURSE_PAGE.name:
            if not self._instructor_tools():
                return True                         # the instructor's page: the link does nothing
            if self.lessons_live:
                QtWidgets.QMessageBox.information(
                    self, "Choose lessons", "The lessons are coming from the live site, where the course is already "
                    "chosen.\n\nTo choose lessons on this computer, untick Lessons from the live site on the Overview.")
            else:
                self.tabs.show_tab("course")
            return True
        return self.open_lesson(file) == ""

    def open_lesson(self, file: str) -> str:
        """Choose lessons' Open button: show the lesson's tab, or, for a lesson that isn't in
        the course, the page in a window of its own. Returns "" or what went wrong."""
        for c in self._course():
            if c["file"] == file:
                break
        else:
            return "that lesson isn't in the course list"
        if c["id"] in self.lesson_pages:
            self.tabs.show_tab(c["id"])
            return ""
        if not hasattr(self, "_lesson_windows"):
            self._lesson_windows = {}
        win = self._lesson_windows.get(file)
        if win is None:
            win = LessonPage(self, page=LESSON_PAGES / file, what=c.get("tab") or c["id"], on_link=self._lesson_link)
            win.setWindowFlag(QtCore.Qt.WindowType.Window, True)
            win.setWindowTitle(f"{win.what} (not in the course)")
            win.resize(1100, 800)
            win.set_live(self.lessons_live)
            win.apply_theme(self._app_mode())
            self._lesson_windows[file] = win
        win.show()
        win.raise_()
        win.activateWindow()
        return ""

    def _apply_app_theme(self) -> None:
        """The window's own colors (the plots are styled separately)."""
        mode = self._app_mode()
        style.restyle(mode)
        self.comments_panel.link_color = style.tokens(mode)["link"]
        self.stim_editors.apply_theme(mode)
        if hasattr(self, "simple_page"):
            self.simple_page.apply_theme(mode)
        if hasattr(self, "dock_stim"):
            self.dock_stim.apply_theme(mode)
            self.dock_design.apply_theme(mode)
            self.dock_timed.apply_theme(mode)
        if hasattr(self, "protocol_runner"):
            self.protocol_runner.apply_theme(mode)
        if hasattr(self, "complex_page"):
            self.complex_page.apply_theme(mode)
        for page in (getattr(self, "sim_page", None), getattr(self, "breadboard_page", None),
                     getattr(self, "bristle_page", None)):
            if page is not None:
                page.apply_theme(mode)
                if getattr(page, "sim_banner", None) is not None:
                    page.sim_banner.apply_theme(mode)
        for page in (*getattr(self, "lesson_pages", {}).values(), *getattr(self, "lab_pages", {}).values(),
                     getattr(self, "course_page", None),
                     getattr(self, "home_page", None), getattr(self, "guide_drawer", None),
                     getattr(self, "eft_drawer", None), getattr(self, "guide_page", None), getattr(self, "questbook", None),
                     getattr(self, "instructor_page", None)):
            if page is not None:
                page.apply_theme(mode)
        if hasattr(self, "analysis_page"):
            self.analysis_page.apply_theme(mode)
        self._update_theme_button()
        self.refresh_comments(redraw_markers=False)

    def toggle_plot_theme(self) -> None:
        self.set_plot_theme(theme.LIGHT if self.plot_mode == theme.DARK else theme.DARK)

    def set_plot_theme(self, mode: str) -> None:
        """Switch the whole app, plots included, between dark and light. Remembered on this computer."""
        self.plot_mode = mode
        self.settings.setValue("plot_theme", mode)
        for pw in self.plot_widgets:
            self._style_plot(pw)
        for k, color in enumerate(self.curve_colors):
            self._set_curve_color(k, color)
        if self._multi is not None:
            self._multi.recolor()
        mc = theme.THEMES[mode].marker
        for item in self._comment_lines():
            item.set_color(mc)
        self._apply_app_theme()

    # -- tabs ----------------------------------------------------------------
    def _build_undo(self) -> None:
        """One undo history per tab (undo.py): Acquisition's, Analysis's and Data Simulation's,
        each shared by the pages under it. Lessons and Start have none."""
        import copy

        def show(pid: str) -> None:
            self.tabs.show_tab(pid.split(".")[0])         # "acq.comments": a part of the Record page

        ap, pages = self.analysis_page, self.tabs.pages
        acq = self.undo_acq = U.History(show)
        acq.add("acq", "Record", pages["acq"], self.channels_undo_put, self.channels_undo_state)
        acq.add("acq.comments", "Comments", None, self.put_comment)
        acq.add("simple", "Simple Stimulus", pages["simple"], self.simple_page.undo_put, self.simple_page.values)
        acq.add("stim", "Complex Stimulus", pages["stim"], self.complex_page.undo_put, self.complex_page.undo_state)

        an = U.History(show)
        an.add("analysis", "DataPad", pages["analysis"], ap.pad_view.undo_put, ap.pad_view.undo_state)
        an.add("singleplot", "Single Plot", pages["singleplot"], ap.chart_list.undo_put, ap.chart_list.undo_state)
        an.add("singleplot.view", "Single Plot", None, ap.single_plot.put_view)
        an.add("plotcanvas", "Figure Canvas", pages["plotcanvas"], ap.figure_canvas._put)     # it tells its own
        ap.single_plot.on_view_step = lambda a, b: an.push("singleplot.view", a, b, "view", within=0.35)
        ap.figure_canvas.on_step = lambda a, b, tag: an.push("plotcanvas", a, b, tag, within=1.0)

        sim = U.History(show)
        own(self, acq, an, sim)
        for pid, name, page, attr in (("sim", "Neural network simulator", self.sim_page, "sim_network"),
                                      ("board", "Breadboard simulator", self.breadboard_page, "sim_breadboard"),
                                      ("bristle", "Bristle simulator", self.bristle_page, "sim_bristle")):
            def put(s, attr=attr, page=page) -> None:
                setattr(self.cfg, attr, copy.deepcopy(s))  # a new object: the acquisition thread takes it whole
                page.load()
            sim.add(pid, name, pages[pid], put, lambda attr=attr: copy.deepcopy(getattr(self.cfg, attr)), U.same_value)

        self.undo_watcher = U.Watcher([acq, an, sim], self.tabs.visible, parent=self)
        self.undo_watcher.active_changed.connect(self._show_undo)
        QtWidgets.QApplication.instance().installEventFilter(self.undo_watcher)
        self.undo_watcher.tabs_changed()

    def _show_undo(self) -> None:
        """Edit › Undo and Redo name the page they'd change, greyed with nothing to do."""
        w = getattr(self, "undo_watcher", None)
        if w is None or not hasattr(self, "act_undo"):     # (the menu is made after the pages)
            return
        for act, verb, back in ((self.act_undo, "Undo", True), (self.act_redo, "Redo", False)):
            name = w.active.next_name(back) if w.active is not None else ""
            act.setEnabled(bool(name) or (back and w.active is not None and w.timer.isActive()))
            act.setText(f"{verb} in {name}" if name else verb)

    def clear_undo(self) -> None:
        """A session opened or started: nothing to undo."""
        if hasattr(self, "undo_watcher"):
            self.undo_watcher.clear()

    def _tabs_changed(self):
        if hasattr(self, "undo_watcher"):
            self.undo_watcher.tabs_changed()
        self._fit_strips()
        self._update_toolbar()
        # Looking at the lessons: see whether the live site has unlocked any since last asked
        if (getattr(self, "lessons_live", False) and time.monotonic() - self._live_fetched > 300
                and any(self.tabs.is_visible(pid) for pid in ("lessonhome", *self.lesson_pages))):
            self._fetch_live_course()

    def _update_toolbar(self):
        """Show the controls that apply to what's on screen."""
        if not hasattr(self, "tabs"):
            return
        acq = self.tabs.is_visible("acq")
        if hasattr(self, "run_bar"):
            self.run_bar.setVisible(acq)        # also while looking at trials: Start goes back to live
        self._update_stim_chip()
        self._fit_toolbar()

    def _build_run_bar(self) -> QtWidgets.QWidget:
        """Under the channels: which stimulus Start sends (none, Simple Stimulus's, or Complex
        Stimulus's) and, in words, what Start will do; then Start, Record, what Record saves
        (around each stimulus, or everything) and the sampling rate."""
        self.run_bar = bar = QtWidgets.QWidget()
        bar.setObjectName("runBar")
        bar.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QtWidgets.QVBoxLayout(bar)
        col.setContentsMargins(8, 6, 8, 6)
        col.setSpacing(6)
        top = QtWidgets.QHBoxLayout()              # which stimulator, right above Start/Record
        top.setSpacing(8)
        top.addWidget(QtWidgets.QLabel("Stimulus"))
        rl = QtWidgets.QHBoxLayout()
        rl.setSpacing(8)
        col.addLayout(top)
        col.addLayout(rl)

        def sep():
            f = QtWidgets.QFrame()
            f.setFrameShape(QtWidgets.QFrame.Shape.VLine)
            return f
        for w in (self.btn_run, self.btn_rec, sep(), self.lbl_rate, self.rate_box):
            rl.addWidget(w)
        self.stim_mode_group = QtWidgets.QButtonGroup(self)
        self.stim_mode_buttons = {}
        seg = QtWidgets.QHBoxLayout()
        seg.setSpacing(2)
        for key, name, tip in (("none", "None", "No stimulator on the Record page"),
                               ("simple", "Simple", "Simple Stimulus's pulse, pair, train or wave"),
                               ("complex", "Complex", "Run what's set up on Complex Stimulus")):
            b = QtWidgets.QPushButton(name, checkable=True)
            b.setToolTip(tip)
            self.stim_mode_group.addButton(b)
            self.stim_mode_buttons[key] = b
            seg.addWidget(b)
        top.addLayout(seg)
        # What Start will send and what will be saved, said before it's pressed; how far it is,
        # while it runs. Cut short rather than making the window wider.
        self.run_plan = QtWidgets.QLabel()
        self.run_plan.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.run_plan.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.run_plan.setMinimumWidth(0)
        top.addWidget(self.run_plan, 1)
        self._run_result = ""                      # what the last run sent and saved, until the next
        self._plan_timer = QtCore.QTimer(self, interval=400, timeout=self._show_run_plan)
        self.btn_run.toggled.connect(self._run_toggled)
        self.btn_rec.toggled.connect(lambda *_: self._show_run_plan())
        rl.addStretch(1)
        self.stim_mode_group.buttonClicked.connect(
            lambda b: self.set_record_stim(next(k for k, x in self.stim_mode_buttons.items() if x is b)))
        return bar

    def _wire_run_plan(self) -> None:
        """The run plan beside Start follows Simple and Complex Stimulus (once those pages exist).
        How much is saved around each stimulus isn't on the run bar: Simple Stimulus keeps its
        Pre/Post stim, and a Complex Stimulus trial is the stimulus as designed (its Baseline
        segments are the time before and after)."""
        sp = self.simple_page
        sp.changed.connect(self._show_run_plan)
        sp.state_changed.connect(self._show_run_plan)
        self.protocol_runner.placed.connect(self._show_run_plan)
        self.protocol_runner.progressed.connect(self._show_run_plan)

    def _run_toggled(self, on: bool) -> None:
        """Start or Stop (after liveview's _toggle_run): the run bar follows, and when a run
        ends, says whether it was saved."""
        if on and not self.btn_run.isChecked():      # Start was called off (stayed with the trial)
            return
        if on:
            self._run_result = ""
            self._plan_timer.start()
        else:
            self._plan_timer.stop()
            n = len(self.trials) - getattr(self, "_trials_at_start", len(self.trials))
            if n <= 0:
                err = style.tokens(self._app_mode())["error"]
                self._run_result = (f"<span style='color:{err}'><b>Nothing was saved</b></span>"
                                    + ("." if self.btn_rec.isChecked() else ": Record was off."))
            elif self._saves_each():
                self._run_result = f"Saved {n} trial{'' if n == 1 else 's'}."
            else:
                self._run_result = "Saved."
        if hasattr(self, "simple_page"):
            self._show_rec_armed()
        self._show_run_plan()

    def stim_timing(self) -> tuple[str, object]:
        """How well a trial saved now will know when its stimulus started, as padmodel.timing:
        ("", None) exact, the stimulus is recorded on a channel or the backend knows when each
        one began (simulated); else ("matched", channel) with a trial saved around each
        stimulus, lined up on that channel's response, and ("sent", a read, s) with
        everything saved."""
        cfg = self.cfg
        if hasattr(self.backend, "stim_starts") or (
                cfg.stim_monitor and any(ch.physical == cfg.stim_monitor for ch in cfg.channels)):
            return "", None
        if self._saves_each():
            return "matched", (cfg.channels[0].name if cfg.channels else "")
        return "sent", cfg.chunk_size / max(cfg.sample_rate, 1e-9)

    def _saves_each(self) -> bool:
        """With Record on, a run now saves a trial around each stimulus (not everything): it
        does whenever the run bar's Stimulus is Simple or Complex, and None saves everything."""
        return self.stim_out is not None and self.settings.value("record_stim", "none") in ("simple", "complex")

    def _show_run_plan(self) -> None:
        """The run bar's line. Stopped: what Start will send, and what will be saved. Running:
        how far it is, and a warning while nothing is being saved."""
        if not hasattr(self, "dock_timed") or not hasattr(self, "run_plan"):
            return
        sp, tp, dt = self.simple_page, self.protocol_runner, self.dock_timed
        mode = self.settings.value("record_stim", "none")
        timed = mode == "none"                     # (no stimulator and not None: Start just acquires)
        mode = mode if self.stim_out is not None else "none"
        running, rec = self.btn_run.isChecked(), self.btn_rec.isChecked()
        t = style.tokens(self._app_mode())
        warn = lambda text: f"<span style='color:{t['error']}'><b>{text}</b></span>"
        if running:
            if mode == "none":
                now = dt.status.text() if timed and dt.running else "Acquiring until you press Stop"
            elif mode == "simple":
                now = sp.state()[0].rstrip("…") if sp.repeating else "Acquiring"
            else:
                now = (f"Stimulus {min(tp.next_i, len(tp.trials))} of {len(tp.trials)}"
                       + (" · paused" if tp.paused else "")) if tp.running else "Acquiring"
            text = f"<b>{now}</b>" + ("" if rec else " &nbsp; " + warn("Not being saved") + ": Record is off.")
            self._show_rec_armed()                  # Saving · n trials
        else:
            if mode == "none":
                does = dt.status.text() if timed else "Start acquires until you press Stop"
            elif mode == "simple":
                state, ok = sp.state()
                p = simple_plan(sp)
                noun, n = NOUNS.get(p["mode"], "stimulus"), p["count"]
                if not ok:
                    does = warn(state)
                elif n == 0:
                    does = f"Start sends a {noun} every {p['every']:.3g} s until Stop"
                else:
                    does = f"Start sends <b>{n} {noun}{'' if n == 1 else 's'}</b>" + (
                        f", one every {p['every']:.3g} s" if n > 1 else "")
            elif tp.varying and tp.chk is not None and not tp.chk.ok:
                does = warn("Complex Stimulus isn’t ready") + ": " + (tp.chk.errors[0] if tp.chk.errors else "")
            elif tp.varying and tp.chk is not None:
                does = f"Start runs <b>{complex_plan(tp)}</b>"
            else:
                does = "Start sends <b>1 stimulus</b>"
            if not rec:
                saved = warn("Nothing is saved") + ": Record is off."
            elif mode == "none":
                saved = ("Each acquisition is saved as a trial." if timed and dt.length.value() > 0 else
                         "It is saved as a trial.")
            elif self._saves_each():
                saved = (f"Each stimulus is saved as a trial, with {time_text(sp.pre_post_ms())} "
                         f"before and after it.")
            else:
                saved = "It is saved as a trial."
            text = (self._run_result + " &nbsp; " if self._run_result else "") + does.rstrip(".") + ". " + saved
        if text != self.run_plan.text():
            self.run_plan.setText(text)
            self.run_plan.setToolTip(text)

    def set_record_stim(self, mode: str) -> None:
        """Which stimulator shows under Trials on the Record page: "none", "simple" or "complex"."""
        mode = mode if mode in ("none", "simple", "complex") else "none"
        self.settings.setValue("record_stim", mode)
        self.stim_mode_buttons[mode].setChecked(True)
        has = self.stim_out is not None
        if hasattr(self, "dock_stim"):
            self.dock_stim.setVisible(has and mode == "simple")
            self.dock_design.setVisible(has and mode == "complex")
            self.dock_timed.setVisible(mode == "none")
        for b in self.stim_mode_buttons.values():
            b.setEnabled(has)
        if hasattr(self, "dock_stim"):
            self._run_result = ""
            self._show_run_plan()

    def _update_stim_chip(self):
        busy = self.stim_out is not None and self.stim_out.busy
        protocol = hasattr(self, "protocol_runner") and self.protocol_runner.running
        on = self.repeating or busy or protocol
        if protocol:
            self.stim_chip_text.setText(self.protocol_runner.chip_text())
            self.stim_chip.setToolTip("A protocol is running (Acquisition › Complex Stimulus). Stop ends it.")
        elif on:
            self.stim_chip_text.setText("Stimulating")      # the interval is in the tooltip
            self.stim_chip.setToolTip(f"Repeating every {self.stim_repeat_s:g} s" if self.repeating
                                      else "A stimulus is being sent")
        if self.stim_chip.isHidden() == on:
            self.stim_chip.setVisible(on)
            self._fit_toolbar()

    def switch_user(self) -> None:
        """Close Newt (asking about anything unsaved) and open it again for someone else."""
        from .users import pick_other, relaunch_as
        name = pick_other(self)
        if name is not None and self.close():
            self.settings.sync()                     # written before the new one reads it
            relaunch_as(name)

    def _show_about(self) -> None:
        """The logo, clicked: which NEWT this is and when it came out, just under the logo."""
        from .users import AboutCard
        card = AboutCard(self)
        card.adjustSize()
        at = self.logo.mapToGlobal(QtCore.QPoint(self.logo.width(), self.logo.height() + 4))
        card.move(at.x() - card.width(), at.y())
        card.show()

    def log_out(self) -> None:
        """Close Newt (asking about anything unsaved) and open it again at the sign-in window."""
        from .users import relaunch_as
        if self.close():
            self.settings.sync()
            relaunch_as(None)

    def closeEvent(self, ev):
        if self.btn_rec.isChecked():
            self.btn_rec.setChecked(False)
        if not self._resolve_unsaved():
            ev.ignore()
            return
        self.protocol_runner.shutdown()          # stops a protocol; deletes its plots now
        self.stop_playback()
        if self._monitor is not None:
            self._monitor.stop()
        self.camera_panel.shutdown()
        self.recorder.stop()
        self.stim_timer.stop()
        if self.stim_out is not None:
            self.stim_out.stop()             # output to 0 V
        self.backend.stop()
        self._flush_review_mat()
        if self.session_saved:
            self._autoexport_live()
        self.recorder.close()   # end the writer thread before Qt and h5py shut down
        self.timer.stop()       # it draws on the plots, which are deleted next
        # Delete the plots now, in order. Left to Python's garbage collector, a
        # pyqtgraph plot can be freed while Qt still has a layout pass queued for
        # it, which crashes Qt (seen when windows are opened and closed repeatedly).
        self._clear_plot_area()
        usage.stop()                                     # the last events to disk, and one try at sending
        super().closeEvent(ev)


ICON_DIR = Path(__file__).with_name("icons")


def app_icon() -> QtGui.QIcon:
    """The app's icon, in several sizes so it stays sharp from taskbar to title bar."""
    icon = QtGui.QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        f = ICON_DIR / f"icon_{size}.png"
        if f.exists():
            icon.addFile(str(f), QtCore.QSize(size, size))
    return icon


SPLASH_S = 3.0              # the logo shows for at least this long at start-up
_WINDOWS: list = []        # windows opened by Setup › Input device, kept alive


class _FileOpener(QtCore.QObject):
    """Files macOS asks NEWT to open (a double-clicked .newt file), kept until the window
    is ready. A class join link (newt://join/…, joinlink.py) comes the same way: link holds it
    until someone is signed in."""

    def __init__(self, app):
        super().__init__(app)
        self.window, self.waiting, self.link = None, [], None
        app.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.FileOpen and ev.url().scheme().lower() == "newt":
            self.link = ev.url().toString()
            if self.window is not None:
                self._join()
            return True
        if ev.type() == QtCore.QEvent.Type.FileOpen and ev.file():
            if self.window is None:
                self.waiting.append(ev.file())
            else:
                self.window.open_requested(ev.file())
            return True
        return False

    def ready(self, window) -> None:
        self.window = window
        for path in self.waiting:
            window.open_requested(path)
        self.waiting = []
        if self.link:
            self._join()

    def _join(self) -> None:
        from . import joinlink
        link, self.link = self.link, None
        joinlink.use(self.window, self.window.settings, link)


def _mac_app_name(name: str) -> None:
    """Run from Python (not NEWT.app), a Mac names the app menu's Hide and Quit after the process
    ("__main__.py"). Qt reads CFBundleName, then the process name: set both before the QApplication
    is made. Needs pyobjc; without it the names stay as they were."""
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSBundle, NSProcessInfo
    except ImportError:
        return
    info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
    if info is not None:
        info["CFBundleName"] = name
    NSProcessInfo.processInfo().setProcessName_(name)


def run(cfg: Config, config_path: str | Path | None = None, open_path: str | None = None,
        link: str | None = None):
    _mac_app_name("NEWT")
    app = pg.mkQApp("NEWT")
    opener = _FileOpener(app)
    opener.link = link                                 # a class join link Windows started Newt with
    ShowTheCode(app)                                   # Show the Code… in every right-click menu
    questions.install()                                # Ask a question here…, Questions and answers
    suggestions.install()                              # and Leave a suggestion here…
    # pyqtgraph sets its own icon and Windows taskbar ID in mkQApp; replace both
    # before the window opens, or the taskbar keeps showing pyqtgraph's icon.
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("neusci.daq.visualizer")
    app.setWindowIcon(app_icon())
    from .users import migrate, sign_in
    migrate()                                          # an installed Newt: once, from the old neusci name
    saved = QtCore.QSettings(users.ORG, users.APP).value("plot_theme", theme.DARK)
    style.apply(app, style.DARK if saved == theme.DARK else style.LIGHT)
    settings = sign_in()                               # who's using Newt: their own quests, charts, windows
    if settings is None:
        os._exit(0)
    open_path = open_path or settings.load_path        # Load previous session, if picked
    splash = QtWidgets.QSplashScreen(QtGui.QPixmap(str(ICON_DIR / "logo.png")).scaledToWidth(
        420, QtCore.Qt.TransformationMode.SmoothTransformation))
    splash.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
    splash.show()
    app.processEvents()                                # the logo, while the window is made
    shown = time.monotonic()
    w = MainWindow(cfg, settings=settings, config_path=config_path)
    # The size it goes back to if un-maximized: always smaller than the display it opens
    # on (less the menu bar and Dock), and centred on it.
    room = w.screen().availableGeometry()
    size = QtCore.QSize(min(1300, int(room.width() * 0.85)),
                        min(200 + 180 * max(2, len(cfg.channels + cfg.spare_channels)), int(room.height() * 0.85)))
    w.setGeometry(QtWidgets.QStyle.alignedRect(QtCore.Qt.LayoutDirection.LeftToRight,
                                               QtCore.Qt.AlignmentFlag.AlignCenter, size, room))
    if not open_path and "circuit" not in w.quest.done_levels():
        w.tabs.show_tab("start")                       # the Guide tab, until quest 1 is finished
    w.showMaximized()                                  # open filling the screen
    if open_path:
        opener.waiting.append(str(Path(open_path).resolve()))
    QtCore.QTimer.singleShot(0, lambda: opener.ready(w))
    QtCore.QTimer.singleShot(0, w.start_live_lessons)
    from . import classmail, roster, rosterview
    QtCore.QTimer.singleShot(4000, lambda: roster.report_unlisted(settings))   # not on the class list: tell the instructor
    QtCore.QTimer.singleShot(3000, lambda: rosterview.check_unlisted(w))       # the instructor: who's waiting
    QtCore.QTimer.singleShot(4000, lambda: classmail.offer_notice(w))          # a From-a-date day arrived
    w.updater.start()                                  # an installed Newt: is there a newer one?
    left = SPLASH_S - (time.monotonic() - shown)       # long enough to see, on a fast computer too
    QtCore.QTimer.singleShot(max(0, int(left * 1000)), lambda: splash.finish(w))
    from . import jitterlog
    jitterlog.install(app)                             # NEWT_JITTER=<file>: Single Plot's sizes and ranges, as they change
    usage.start(settings, app)                         # what students do, for the instructor (if this computer records)
    prof = None
    if os.environ.get("NEWT_PROFILE"):                 # a developer's profile of the session (os._exit skips cProfile's own)
        import cProfile
        prof = cProfile.Profile()
        prof.enable()
    code = app.exec()
    if prof is not None:
        prof.disable()
        prof.dump_stats(os.environ["NEWT_PROFILE"])
    # closeEvent has already stopped the hardware and saved/closed every file. Exit
    # here rather than through Python's shutdown: PyQt's exit cleanup walks every Qt
    # wrapper still alive, and one whose C++ object Qt already freed (pyqtgraph,
    # QtWebEngine) segfaults it — the crash seen on quitting.
    settings.sync()                                    # (a guest's is thrown away)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
