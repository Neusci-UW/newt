# Newt function map

Made 2026-12-13 from the working tree on `groups-colors-cleanup`. It replaces
`docs/process-map.md`, which describes the app as it was in November.

**Scope.** `src/newt/` (134 modules, about 69,000 lines) and `src/newt/web/` (18 Python
modules, about 6,400 lines, plus about 7,600 lines of JS). The lessons submodule and the
guides are not covered. Tests are 8,500 lines in 29 files.

**How it was made.** Every module was parsed for its description, classes, functions and
imports. Reachability was traced from the two entry points. Each function, class and method
name was searched for across `src/`, `tests/`, `tools/`, `docs/` and the HTML pages. The
main window, the Analysis page, Complex Stimulus and the live refresh were read directly.
Nothing was run, profiled or tested.

---

## 1. The map

Each row is one thing a user can do. **Core** modules have no Qt in them and are shared by
both front ends (44 modules). A feature with an empty HTML column exists only in the Qt app.

### 1.1 Shell: launch, window, people

| Feature | Qt front end | Core |
|---|---|---|
| Launch: `newt [file] [-c config] [--backend …]` | `__main__.py` → `gui.run` | `config.py` |
| Main window, menus (File, Edit, Setup, Audio/Video, Display, Learn) | `gui.py`; its parts are mixins in `liveview.py`, `channelsetup.py`, `sessionfiles.py`, `reviewview.py`, `stimcontrol.py`, `commentcontrol.py`, `mediacontrol.py`; `mainparts.py` | |
| Tabs and their sub-pages | `tabs.py` | |
| Light and dark look, colors | `style.py`, `theme.py` | `colors.py` |
| Undo and Redo, one history per tab | `undo.py` | |
| Sign in with a NetID, user card, switch user | `users.py` | |
| Bell: what is unread | `bell.py` | |
| Right-click: Show the Code…, Leave a suggestion… | `codeview.py`, `suggestions.py` | |
| Number boxes with units | `unitbox.py` | `units.py` |
| Shared plot behavior: wheel rules, zoom box, fast traces | `plotzoom.py`, `viewkit.py`, `panelkit.py`, `toolicons.py` | |

### 1.2 Acquisition › Record

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| Input sources: NI DAQ, simulated, USB audio | | `backends.py`, `audio.py`, `simulation.py` | `web/live.py` |
| Live plots, Window, scroll, zoom, cursor readout | `liveview.py`, `channels.py` | `ringbuffer.py` | `web/live.py`, `live.js` |
| Start, Record, sampling rate, run plan | `gui.py` (`_build_run_bar`), `liveview.py` | `recorder.py` | `web/record.py` |
| Channels: add, edit, color, wiring, input device | `channelsetup.py`, `mediacontrol.py` | `rigsetup.py`, `config.py` | `web/rig.py` |
| Analysis channels (filters, derivative, rate meter…) | `analysischannel.py` | `dsp.py`, `channelcalc.py` | `web/rig.py` |
| Comments while recording and after | `commentcontrol.py`, `comments.py` | `trialfile.py` | `web/review.py` |
| Trials browser, review one trial, overlay trials | `trialsbrowser.py`, `reviewview.py` | `trialstore.py` | `web/trials.py`, `web/review.py` |
| Groups of trials: rename, move, reset | `reviewview.py` | `grouping.py`, `groupsfile.py` | `web/trials.py` |
| Split a trial per stimulus | `splitdialog.py` | `trialsplit.py` | `web/record.py` |
| Camera, AmScope microscope, listen, play back | `video.py`, `mediacontrol.py` | `amscope.py`, `audio.py`, `videofile.py` | `web/review.py` (a trial's video only) |

### 1.3 Acquisition › stimulation

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| Simple Stimulus tab | `simplestimpage.py` | `simplestimulus.py`, `stim.py` | `web/stimulator.py`, `stimui.js` |
| Stimulator docked under Trials (Simple, Complex Run, timed runs) | `dockstim.py` | | |
| Complex Stimulus tab: segments sent as trials | `complexstimpage.py`, `designparts.py` | `stimdesign.py`, `protocols.py` | `web/design.py`, `designui.js` |
| Fire, Repeat, Stop, stimulus monitor, "Stimulating" chip | `stimcontrol.py` | `stimout.py` | `web/stimulator.py` |
| Stimulus units (Setup ▸ Stimulus units…) | `stimunitsdialog.py` | `stimunits.py` | |
| Save just around each stimulus | `windowsaver.py` | `stimwindows.py` | `web/record.py` |
| *Unseen:* the stimulus editors (what is left of the older Stimulator page) | `stimeditors.py`, `segmenteditor.py` | | |
| *Unseen:* the protocol runner (what is left of the older Protocols page) | `protocolrunner.py` | `protocols.py` | |

### 1.4 Sessions and files

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| New, Open, Save, Save As, Append, Recent | `sessionfiles.py` | `session.py` | `web/app.py` |
| One trial's file, `trial_NNN.h5` (`block_NNN.h5` in a folder recorded before 2026-12-14) | | `trialfile.py`, `recorder.py` | `web/record.py` |
| The `.newt` one-file session | | `newtfile.py` | `web/app.py` |
| Open LabChart `.mat`; export `.mat` | | `matfile.py`, `export.py` | `web/app.py` |
| Export NetCDF for Python | | `ncexport.py` | |
| Analysis saved beside the recordings | | `analysisfile.py`, `groupsfile.py` | |

### 1.5 Analysis

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| Side panels: Trials, Groups, Channels, Spikes | `analysispage.py`, `sidepanels.py`, `trialsbrowser.py` | `chartplan.py`, `grouping.py` | `web/trials.py`, `sidepanels.js` |
| Group alike stimuli | `alikepanel.py` | `stimmeasures.py` | |
| Find and sort spikes | `spikefinder.py`, `repeatfinder.py` | `analysis.py` | `web/spikes.py` |
| DataPad tab: table of measurements, Compare | `padpage.py` | `padmodel.py`, `datapad.py`, `stats.py`, `fitting.py` | `web/pad.py`, `datapad.js` |
| Quick charts offered: Response, Stimulus, Scatter, Groups, Histogram, Waveforms, PCA map | `chartbase.py`, `padcharts.py`, `padweb.py`, `plotpicker.py`, `responsecharts.py`, `spikecharts.py`, `charttext.py`, `livefig.py` | `padscene.py`, `chartstyle.py` | `padplot.js` |
| Single Plot tab: one chart, its look, a fit | `singleplot.py` | `figspec.py`, `fitting.py` | `web/figures.py`, `singleplot.js` |
| Figure Canvas tab: lay figures out, save PDF/SVG | `figurecanvas.py` | `figpage.py`, `figspec.py` | `web/figures.py`, `plotcanvas.js` |
| ? help with pictures | `helpview.py` | `helptopics.py` | `help.html` |
| The list of charts (never on screen in Qt; was the Analysis whiteboard) | `chartlist.py` | | `web/charts.py`, `charts.js`, `analysis.js` (still a visible tab) |
| *Retired:* 15 chart kinds kept so old files open | `responsecharts.py`, `spikecharts.py`, `waveformview.py` | | |

### 1.6 Data Simulation

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| Breadboard simulator | `breadpage.py` | `breadboard.py`, `breadlayout.py`, `lessoncircuit.py` | `web/breadboard.py`, `breadboard.js` |
| Bristle simulator | `bristlepage.py` | `bristle.py` | |
| Neural network simulator | `simpage.py` | `simulation.py` | `web/network.py`, `networkui.js` |

### 1.7 Learn

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| Lessons tabs, Overview, Choose lessons, lesson editing | `lessonpage.py` (`LessonPage`, `LessonBridge`) | | `web/lessons.py` |
| Guide tab and the guide drawer | `guidepage.py`, `guidethumbs.py` | | |
| Getting started quests | `quest.py` | | |
| Quests & Rewards, points, ranks | `questbook.py`, `ranks.py` | | |
| Guide quizzes | `quizzes.py` | | |
| Newt Dictionary | `dictionaryview.py` | `dictionary.py` | |
| Questions and answers | `questions.py` | | |
| What's New | `whatsnew.py` | | |

### 1.8 Instructor

| Feature | Qt front end |
|---|---|
| Instructor tab and its sections | `instructorpage.py` |
| Usage; Suggestions | `usage.py`, `usageview.py`, `suggestions.py` |
| Questions (TAs see only this) | `questions.py` |
| What Students See (rules per rank: student, PF, TA; All sets the three); preview as any rank | `visibility.py`, `visibilitypanel.py`, `roster.rank_of` |
| To publish | `publishqueue.py` |
| Edit Trace | `instructors.py` |
| Users: class list, setup codes, join links, email the class | `roster.py`, `rosterview.py`, `joinlink.py`, `classmail.py` |
| Points and rewards | `pointsform.py` |
| Quest testing | `questtest.py` |

### 1.9 Developer aids

`codeview.py` (Show the Code), `jitterlog.py` (`NEWT_JITTER=<file>`), and `tools/`
(`walk_quests.py`, `make_chart_gallery.py`, `make_mac_app.py`, `usage_sheet.gs`).

---

## 2. What the map shows

### 2.1 Four layers are built at launch and never shown

This is the largest finding. Very little code is unreferenced, but a lot of it builds
controls no one can reach. Each layer below is constructed whole, parked in a hidden
widget, and kept alive because a newer page borrows a few of its parts.

| Hidden layer | State on 2026-12-14 | What is left |
|---|---|---|
| Analysis whiteboard (`chartlist.py`, then called `canvas.py`; `board.py`, `figure.py`, about 1,700 lines) | **Cut** to a chart list: `chartlist.py` 884 to 342 lines, `board.py` and `figure.py` deleted. Gone: the board, its Select, Hand and Export tools, + Add chart, Tidy up, layouts, lock, merging charts, board color, exporting a dragged box. Gone with it: the settings column that sat beside the board (`SettingsPanel`, `ChartLook` in `sidepanels.py`), the hook that saved the board after every setting change (25 calls), and a filter the board ran on every event in the app | Charts are made with `canvas.add(kind)`, listed with `canvas.charts()` (one name now, was `here()` and `every()`), and shown one at a time by Single Plot. **Split stays**: it is on a chart's right-click menu in Single Plot. A `.newt` file keeps the shape the whiteboard wrote, so it still opens in an older NEWT; from an old file only the layout that was showing is opened |
| Protocols page (`protocolrunner.py`, then called `protocolspage.py`) | **Cut** from 1,814 to 977 lines. The Plan, Responses and Curve views, the table, Export CSV, the measure boxes and the foot are gone | The runner, and the controls Complex Stimulus lays out. Two widgets stay unseen as holders of a value: `row_a` (what is stepped per trial) and `summary` (the state line's text) |
| Stimulator page (`stimeditors.py`, then called `stimwindow.py`) | **Cut** from 471 to 379 lines. The two preview plots and the trial slider are gone | Unseen and still in use: the two segment editors, which hold each output's stimulus, and the stimulus in words (`message`, `info`), which only tests read |
| Two pages side by side (`tabs.py`) | **Removed.** 484 to 395 lines; one page shows at a time. A saved file that had a split opens on its first page | Nothing |
| Record's toolbar and `block_combo` | **Removed.** Which trial is shown is a plain value now, `MainWindow.trial_shown` (`reviewview.TrialShown`). Opening a session no longer writes a label per trial | Nothing |

On the Analysis page the unseen previous and next buttons and the slider are gone. The spin
box `current` stays, unseen, as the value for the highlighted trial; it is used widely.

The whiteboard cut was checked in the running app (chart made, shown, undone, closed,
saved, restored, an old whiteboard file opened) and by the two test files edited for it:
`test_analysis.py` 109 of 109 pass, `test_newtfile.py` 6 of 6. In `test_newtfile.py` one
stale check was repointed: a sine's frequency is kept in its segment (`parts[..]["freq"]`),
not in the stimulus's top-level `freq_hz`, which the test still read.

Tests after the first three cuts (2026-12-14): the 12 edited test files, 361 tests, each file in its
own process and `test_layout.py` one test per process. 352 pass. One failure came from the
cut and is fixed: the From, To and Step boxes had no hover text when the stepped setting
has no unit, which the old page hid by accident. The other 9 failed the same way on the code
as it was before the cuts (the `test_newtfile.py` one has since been repaired, so 8 remain):

| Test | What it reports |
|---|---|
| `test_layout.py`, five tests | Stale expectations: first tab 'Start' (now 'Guide'), the menu list, where the theme control sits, the long comment label, Window 5.0 against 600.0 |
| `test_newtfile.py::test_save_reopens_newt_as_it_was` | A chart has no `name_box` any more. Repaired with the whiteboard cut: passes |
| `test_matfile.py::test_units_that_already_have_a_prefix_are_not_prefixed_again` | The axis has no unit where 'V' is expected |
| `test_theme.py::test_every_analysis_plot_follows_the_theme` | `AlikePanel` does not follow the light theme |
| `test_stim.py::test_start_runs_the_run_bar_stimulus` | With Simple, the stimulus counts as sent 50 ms after Start, before the buffer has passed. Not looked into: the test or the app may be the stale one |

Tests after the renames of step 4 (2026-12-14): 21 of the 24 edited test files, one file per
process (`test_analysis.py`, `test_layout.py` and `test_hw_6003.py` not run). 287 pass and 11
fail. None of the 11 comes from the cuts or the renames: three are in the table above, six fail
the same way on the code before any cut, and the two in `test_web.py` are on code the renames
changed in names only. `test_analysis.py`, run afterwards: 108 of 109 pass, and the one failure
was a slip of the renames in the test itself (`test_normalize_options` had a local array also
called `spikes`); repaired, it passes. The eight not listed above:

| Test | What it reports |
|---|---|
| `test_channels.py::test_rename_only_keeps_acquiring_without_new_session` | The axis label is 'Leg nerve (V)' where 'Leg nerve' is expected |
| `test_comments.py::test_c_shortcut_jumps_to_the_box_only_when_usable` | Focus is on a scroll area, not the comment box |
| `test_comments.py::test_axis_restarts_at_zero_when_recording_starts` | The time axis check is false. Not looked into |
| `test_groupsfile.py::test_old_sorts_still_load` | An old file's sorts come back empty where `[['amp', 1]]` is expected. Not looked into: may be a real fault |
| `test_setup.py::test_rate_change_updates_config_read_size_and_display` | Rate 300000 where 50000 is expected |
| `test_trialsplit.py::test_the_split_dialog_shows_the_cuts_as_you_set_them` | Stale words: the button says 'Cut into 5 trials', the test expects 'Split into 5 trials' |
| `test_web.py::test_run_stimulate_and_record_then_the_trial_is_on_analysis` | Record goes on but `recording` stays false. Not traced here |
| `test_web.py::test_every_page_loads_only_files_the_app_has_and_nothing_from_the_internet` | The test reads `${pics[s.picture]}` in `usage.html`'s script as a file to load: 404 |

**The sixteen traced (2026-12-14).** Each was run alone and followed to the code. Fifteen
were out of date: the app does what its own descriptions say, and the test still checked an
earlier design. Those tests are updated and pass. One was an app fault, fixed on 2026-12-15.

| Test | Verdict | What changed in the app, and the test now |
|---|---|---|
| `test_layout.py::test_starts_on_acquisition_record_with_sub_pages` | Test out of date | The first tab is 'Guide' |
| `test_layout.py::test_no_stimulator_menu_any_more` | Test out of date | The menus are File, Edit, Setup, Learn (Audio/Video and Display moved under Setup) |
| `test_layout.py::test_theme_control_sits_on_the_tab_row` | Test out of date | The corner box floats on the pane across the tab row and the row under it (`tabs._Pane.hold`); the test checks that |
| `test_layout.py::test_long_comment_labels_are_shortened_on_the_plot` | Test out of date | A "Stim: " note keeps its line and prints no label (`commentcontrol._add_marker`); the test types an ordinary long comment |
| `test_layout.py::test_window_can_never_be_longer_than_the_data` | Test out of date | Stop holds the live view and Window as they were (`_hold_view`, 2026-12-06); Window is cut to the data at the first move in time, which the test now makes |
| `test_matfile.py::test_units_that_already_have_a_prefix_are_not_prefixed_again` | Test out of date | A channel's unit shows as set, in the label text ("Stim (V)"), with no prefix of pyqtgraph's (c096a6c) |
| `test_channels.py::test_rename_only_keeps_acquiring_without_new_session` | Test out of date | Same: the label is 'Leg nerve (V)' |
| `test_theme.py::test_every_analysis_plot_follows_the_theme` | Test out of date | The map of alike stimuli is see-through and takes the panel's colors. The test read "no background" as black, and never styled the app, so the panel could not turn dark. It now styles the app and judges a see-through plot by the panel behind it |
| `test_stim.py::test_start_runs_the_run_bar_stimulus` | Test out of date | Simple Stimulus has no buffer outside the stimulus any more (`buffer_ms()` is 0; Pre/Post stim is part of it), so it goes out 20 ms after Start, before the test's 50 ms check |
| `test_comments.py::test_c_shortcut_jumps_to_the_box_only_when_usable` | Test out of date | C opens the comment box in a small window over the plots (`comment_pop`), so the main window's focus is elsewhere |
| `test_comments.py::test_axis_restarts_at_zero_when_recording_starts` | Test out of date | The live view never starts before 0 s: what came before Record is kept at negative times, out of view (`liveview.py`, "nothing before 0 s"). The comment in `_trial_changed` still says it stays on screen |
| `test_groupsfile.py::test_old_sorts_still_load`, now `test_old_sorts_load_as_your_order` | Test out of date | Groups sort by acquisition order or stimulus shape only; an older file's other sorts are read as your order, as the top of `groupsfile.py` says |
| `test_setup.py::test_rate_change_updates_config_read_size_and_display` | Test out of date | The live buffer holds Window or the last minute (`KEEP_S`), whichever is longer: 60 s × 5 kHz |
| `test_trialsplit.py::test_the_split_dialog_shows_the_cuts_as_you_set_them` | Test out of date | The dialog, its button and the menu all say 'Cut' |
| `test_web.py::test_every_page_loads_only_files_the_app_has_and_nothing_from_the_internet` | Test out of date | The test took `<img src="${pics[s.picture]}">` in `usage.html`'s script for a file; it skips `${…}` now |
| `test_web.py::test_run_stimulate_and_record_then_the_trial_is_on_analysis` | **App fault** (HTML front end), fixed; the test passes | See below |

The fault: `web/stimulator.py` read `self.values["ramp"]` after every stimulus it
sent, and `_raise_amplitude` read `ramp_by` and `ramp_to`. Simple Stimulus's shared values
(`simplestimulus.DEFAULTS`) no longer have them, since Raise was taken out of the Qt page. So
in the HTML front end every Fire sent the stimulus and then failed: the page got a 400 with
the problem 'ramp'. Repeat went through the same `fire()`. The Qt app was not affected.

**Fixed on 2026-12-15** by taking what was left of Raise out of the HTML front end, as on the
Qt page: the check after each send and `_raise_amplitude` in `web/stimulator.py`, and the
"After each stimulus, raise the amplitude by … up to …" row with its caption on the Simple
Stimulus page (`static/stimui.js`). That row could not be set: `set` drops values that are not
in `DEFAULTS`. Checked by that one test only; the page was not opened.

The same test had two stale parts, now updated: Record starts out saving just around each
stimulus (`windows` is on by default), so `recording` stays false and the test waits for `on`
and `windows`; and the stimulus as it starts out is 3 s long (1 s pre, 1 s pulse, 1 s post),
so the test waits for the trial to be saved instead of 0.6 s. Seen on the way, not looked
into: stopping Record 0.6 s into that stimulus saves no trial, though `StimWindows.stop`
says the windows still waiting are kept.

Five files and five single layout tests ended with a crash on exit (exit 138 or 139) after
every test in them had passed. The same crash happens on the code before the cuts
(`test_sim.py`), comes and goes between runs, and is not traced.

The descriptions at the top of `analysispage.py`, `chartlist.py`, `stimeditors.py` and
`protocolrunner.py` now say that these layers are hidden (corrected 2026-12-14).

### 2.2 Work done on the screen's thread that no one sees

Measured on 2026-12-14 on the simulated input (60 stimuli, 10,000 samples/s, Record's
stimulus set to Complex), then fixed where it cost anything.

- **Each finished stimulus cost 23 ms; it now costs 0.2 ms.** `ProtocolRunner._add_result`
  did three things nobody saw:

  | Work for each finished stimulus | Before | Now |
  |---|---|---|
  | Rebuilding the Complex Stimulus page and Record's picture of the trials (the `placed` signal) | 17.5 ms | not done: nothing that can be set has changed |
  | Drawing the response, its average and the legend into the hidden Responses view | 5.2 ms | not done: the view was removed (2.1) |
  | The table row and the run bar's progress line | 0.2 ms | 0.2 ms |

  The run bar's line ("Stimulus 3 of 6", "Saved 6 trials") now follows a signal of its own,
  `ProtocolRunner.progressed`. Not measured on the 6003.
- **The 250 ms timer is not worth stopping.** `ComplexStimPage.progress_timer`
  (`complexstimpage.py:289`) takes 0.03 ms a call, about 0.01% of the screen's thread. Left
  as it is.
- `SimPage._timer` (`simpage.py:177`) also never stops, but it returns at once when hidden.
- Opening a session wrote a label for every trial into the invisible `block_combo`.
  Removed with it (2.1).

The live refresh itself (`liveview.py:1618`), the trial cache (`trialstore.py`) and the
edits file (`trialfile._edits`) are already careful: only new samples are drawn, and files
are re-read only when they change.

### 2.3 Fifteen retired chart kinds

`chartlist.py:26-28` lists 22 chart kinds. Seven are offered. The other fifteen (Raster, Rate,
AP sizes, Intervals, Stimulus-triggered rate, Spike-triggered average, Stimulus fit, five
cycle and phase charts, three spike-shape charts) "are no longer handed out" and stay so a
saved session opens. Not decided: whether they go. That is roughly 950 lines across `responsecharts.py`, `spikecharts.py`
and `waveformview.py`. Functions in `analysis.py` that only they call were not traced.

The HTML front end still offers a Raster on its Analysis tab, so the two front ends
disagree about which charts exist.

### 2.4 Code nothing calls

**Removed on 2026-12-14** (about 300 lines). Afterwards every module was linted and
imported, and `tests/test_layout.py` and `tests/test_trials.py` were run: 96 of 105 pass,
and the 9 that fail also fail on the commit before (3facda6). Each name appeared nowhere else in `src/`, `tests/`, `tools/`, `docs/` or the
HTML pages:

- 23 functions and classes, among them `sidepanels.ChartGroups`, `tabs.layout_icon`,
  `analysis.triggered_rate`, `stim.stimulus_size`, `stats.crosstab` and
  `AnalysisPage.set_baseline_from_selection`; then `sidepanels.NameBox` and
  `trialfile._edits_path`, which only the removed code used.
- The aliases `ArgusError` and `BarsChart`.
- 13 unused imports and 6 unused local variables.
- The copy of `_arrow` inside `simplestimpage.py`.

The search is by name, so a dead method that shares its name with a live one was not
found: more remains.

Still there, used only by tests: `analysis.parse_trials`, `analysis.rate_trace`,
`AnalysisPage.select_trials`, `AnalysisPage.select_groups`, `SpikeFinder.show_units`,
`Chart.set_own_groups`.

Still there, exact copies in two modules: `_drain` in `protocolrunner.py` and
`stimwindows.py`; `_bold` in `instructors.py` and `suggestions.py`.

Three imports that lint flags are deliberate and stay: `LOOK` in `chartbase.py`, `REVIEW`
in `gui.py` (tests import it from there), `MAX_BINS` in `padcharts.py`.

### 2.5 Names that disagreed with the screen

Aligned on 2026-12-14, across `src/newt`, `src/newt/web` (Python only), `tests` and `tools`.

| Thing | On screen | In code now | Was |
|---|---|---|---|
| One recording | Trial | `trial` everywhere: `trials_panel`, `review_trials`, `step_trial`, `session.list_trials`, `trialfile.read_trial`, `MainWindow.trials`. A new file is `trial_NNN.h5` (`session.trial_name`) | `block`: `blocks_panel`, `review_blocks`, `step_block`, `block_NNN.h5` |
| A named set of trials | Group | `group`: `move_trial(i, group)`, `set_group_color`, `combine_groups`, `rename_group`, `group_map`, `colors.group_map_color` | `page`: `set_page_color`, `combine_pages`, `page_map` |
| Complex Stimulus tab | Complex Stimulus | `complex_page` (`ComplexStimPage`, `complexstimpage.py`); in it `stim_editors` (`StimEditors`, `stimeditors.py`) and `protocol_runner` (`ProtocolRunner`, `protocolrunner.py`) | `stimulus_page`; `stim_page` (`StimPage`, `stimwindow.py`); `trials_page` (`ProtocolsPage`, `protocolspage.py`) |
| Simple Stimulus tab | Simple Stimulus | `simplestimpage.py` (the page), `simplestimulus.py` (its core) | `simplestim.py` |
| Record tab | Record | `record_page`, a local in `gui.py` | `central` |
| Guide tab | Guide | `guide_page` (`GuidePage`, `guidepage.py`) | `start_page`, `StartPage` |
| Any lesson page | Lessons | `LessonPage` in `lessonpage.py` | `MembranePage` |
| Figure Canvas | Figure Canvas | `figure_canvas` (`FigureCanvasPage`, `figurecanvas.py`) | `plot_canvas`, `plotcanvas.py` |
| The list of charts | (never on screen) | `chart_list` (`ChartList`, `chartlist.py`) | `canvas`, `ChartCanvas`, `canvas.py` |
| Breadboard simulator | Breadboard | `breadboard_page` | `board_page` |
| Spikes panel | Spikes | `page.spikes` | `page.raw` |

Left as it was, and why:

- **Files already recorded keep `block_NNN.h5`.** Only new trials get `trial_NNN.h5`.
  `session.list_trials` reads both, in number order, and a session can hold both. The file's
  stem is the key in `pages.json` and `trial_edits.json` and names the trial's videos, so
  renaming old files would have meant rewriting all of those.
- **`pages.json` and `page_map` inside it**, where groups are saved. `groupsfile.py` says so
  at its top.
- **Tab ids**: `start` (Guide), `acq` (Record), `stim` (Complex Stimulus), `analysis`
  (DataPad), `plotcanvas` (Figure Canvas), `board` (Breadboard). They are saved in `.newt`
  files, in settings, in the visibility lists and in quests. A note beside the tab list in
  `gui.py` says which id is which tab.
- **Other saved keys**: `picked_pages`, `canvas`, `plot_canvas` and `board` in a `.newt`
  file's state, `pages` in a pinned chart, the old chart kind `Blocks`.
- **LabChart's words**: `blocktimes`, `source_block` and the text in `matfile.py` and
  `export.py`. A LabChart block is a real thing with that name.
- **`AnalysisPage`, `analysis_page`, `analysispage.py`.** It is the whole analysis section
  (trials, Spikes, the chart list, DataPad, Single Plot), not the DataPad tab. Step 5 splits
  it; naming the parts belongs there.
- **`protocols.Trial` and `ProtocolRunner.trials`**: one step of a protocol, which Complex
  Stimulus also calls a trial on screen.
- **`self.page` inside every chart** (the `AnalysisPage`), and "page" for a tab's page or a
  page of the Figure Canvas. "Page" now has three meanings, not four.
- **The HTML front end's JavaScript and what it sends**: `blocks`, `pages`, `page_styles`
  and `kind: 'block'` in `web/*.py` and `static/*.js`. Qt first; the HTML side catches up
  later.
- **`stimwindows.py`** (save around each stimulus). With `stimwindow.py` renamed it no
  longer has a one-letter twin.

Fifteen modules start with `stim`, `simplestim`, `complexstim`, `protocol` or `design`.

Found on the way and left: `plotzoom.py:986` and `padcharts.py:171` still look for a parent
that has `board` and `picked`, the whiteboard's chart frame. Nothing has both any more, so
that branch never runs.

The command-line help printed `neusci-daq` and the README said recording is "in blocks";
both were corrected on 2026-12-14.

### 2.6 A few classes hold most of the behavior

| Class | Lines | Methods |
|---|---|---|
| `padpage.PadView` | 2,107 | 127 |
| `quest.Quest` | 2,080 | 45 |
| `singleplot.SinglePlotPage` | 1,765 | 79 |
| `liveview.LiveMixin` | 1,651 | 97 |
| `analysispage.AnalysisPage` | 1,647 | 136 |
| `protocolrunner.ProtocolRunner` | 1,537 | 76 |
| `gui.MainWindow` | 1,499 | 60, plus seven mixins on the same object |
| `figurecanvas.FigureCanvasPage` | 1,301 | 86 |

The longest functions are constructors that build a whole page: `gui._build_ui` (433
lines), `SinglePlotPage.__init__` (395), `FigureCanvasPage.__init__` (303),
`AnalysisPage.__init__` (280). `quest._make_levels` is 1,536 lines: all eight quests'
text and steps written as code.

`AnalysisPage` is the one to watch. It loads trials, holds gains and the stimulus fit,
works out groups, colors and baselines, saves the analysis, and owns the DataPad, Single
Plot, the Figure Canvas and the list of charts. `web/trials.py` repeats 41 of its lines
because that logic is not in the core.

### 2.7 The two front ends

The split into a Qt half and a plain-Python core is working: 44 core modules serve both,
and exact copying between the halves is small. Three places copy logic that could move to
the core: `web/trials.py` (41 long lines shared with `analysispage.py`), `web/pad.py` (13
with `padpage.py`), `web/spikes.py` (10 with `spikefinder.py`).

The front ends have drifted in shape. HTML has one Stimulator tab where Qt has Simple
Stimulus and Complex Stimulus; HTML has one Simulators tab where Qt has three; HTML still
shows the Analysis board that Qt hid. HTML has no Guide, quests, Instructor tab, live camera
panel, Bristle simulator, Stimulus units dialog or NetCDF export. `web/__init__.py` still says "So far: the live
acquisition view".

### 2.8 Written descriptions that were out of date

Corrected on 2026-12-14: the descriptions at the top of `tabs.py`, `analysispage.py`,
`chartlist.py`, `stimeditors.py`, `protocolrunner.py`, `gui.py`, `__init__.py` and
`web/__init__.py`. `docs/process-map.md` now carries a note that it is out of date; it was
not rewritten.

Comments that said "Blocks panel" were corrected with the renames in 2.5. "The whiteboard"
is left where `chartlist.py` tells its history, and beside the leftover in `plotzoom.py` (2.5).

### 2.9 The repository folder

Tracked at the top level and probably not meant to be: `.DS_Store`, four `*_preview.png`
mock-ups, `led_driver_bom.csv`, `recipe.newtpad`.

`github-recovery-codes.txt` sits in the project folder. It is git-ignored and has never
been committed, but a project folder is an easy place for it to be copied or zipped along
with the code.

### 2.10 A fault found while running the tests (2026-12-14)

Complex Stimulus sends a whole protocol as one waveform, then looks for each stimulus on
the recorded stimulus channel near the time it was marked as sent. That time is only known
to within about 80 ms (one read of the input plus a margin), so stimuli closer together
than about 150 ms cannot be told apart. Measured on the simulated input, six stimuli each:

| Stimuli apart | Result |
|---|---|
| 6 ms | 1 of 6 lined up; the message says to check the wire |
| 100 ms | "6 of 6 recorded", but 4 are lined up on the stimulus before them (100 ms early) |
| 150 ms, 200 ms, 306 ms | all 6 within 2 ms |

"Between" starts at 0, and a protocol saved before 2026-12-05 loads with it at 0
(`protocolrunner.py`), so any stimulus shorter than about 150 ms was affected until
Between was raised. Sending stimulus by stimulus never had this: `Capture.can_send` waits
until the recording has moved on far enough.

**Guarded on 2026-12-14.** `protocols.check` now stops a whole-protocol run whose stimuli
start closer than `protocols.least_apart_s` (two reads of the input plus 110 ms: 0.21 s at
the simulated input's 50 ms reads), and the message says what to set Between to. Run stays
off until then. A single stimulus is not affected. Checked on the simulated input only. The
limit itself is still there: lining trials up from the output's own clock would remove it.

Nine tests in `tests/test_trials.py` still set "Every" (`gap_s`), which the page stopped
reading when "Between" (`rest_s`) replaced it; they now set Between. Two tests cover the new
rule. All 50 in the file pass. Run as one process, Python then crashed on exit (bus error,
no Python frame) after the last test, three runs of three; it did the same with the new
rule switched off. Since the change in 2.2 (responses no longer drawn into the hidden
view) the file has exited cleanly, two runs of two. The cause was not traced.

---

## 3. Suggested order

1. **Tidy with no change in behavior.** Done 2026-12-14: see 2.4, 2.1 and 2.8.
2. **Stop the unseen work in 2.2.** Done 2026-12-14 for a Complex Stimulus run (23 ms a
   stimulus down to 0.2 ms). The 250 ms timer was measured and left: it costs nothing.
3. **Cut the hidden layers in 2.1.** Done 2026-12-14: the page split, `block_combo`, the
   Protocols page, the Stimulator's preview and the whiteboard. Left open: the fifteen
   retired chart kinds (2.3), and the values still held in unseen widgets (2.1).
4. **Align the names in 2.5.** Done 2026-12-14 in the Python code, tests and tools: block to
   trial, page to group, the tab classes and modules, the chart list and Spikes. New
   recordings are `trial_NNN.h5`; older `block_NNN.h5` files still open. Left open: tab
   ids and `pages.json` (in saved files), and the HTML front end's JavaScript.
5. **Move shared logic into the core** (2.7), then split `AnalysisPage` along the lines of
   the map.
