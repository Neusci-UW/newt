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
| Simple Stimulus tab | `simplestim.py` | `simplestimulus.py`, `stim.py` | `web/stimulator.py`, `stimui.js` |
| Stimulator docked under Trials (Simple, Complex Run, timed runs) | `dockstim.py` | | |
| Complex Stimulus tab: segments sent as trials | `stimuluspage.py`, `designparts.py` | `stimdesign.py`, `protocols.py` | `web/design.py`, `designui.js` |
| Fire, Repeat, Stop, stimulus monitor, "Stimulating" chip | `stimcontrol.py` | `stimout.py` | `web/stimulator.py` |
| Stimulus units (Setup ▸ Stimulus units…) | `stimunitsdialog.py` | `stimunits.py` | |
| Save just around each stimulus | `windowsaver.py` | `stimwindows.py` | `web/record.py` |
| *Hidden:* the older Stimulator page | `stimwindow.py`, `segmenteditor.py` | | |
| *Hidden:* the older Protocols page (Plan, Responses, Curve) | `protocolspage.py` | `protocols.py` | |

### 1.4 Sessions and files

| Feature | Qt front end | Core | HTML front end |
|---|---|---|---|
| New, Open, Save, Save As, Append, Recent | `sessionfiles.py` | `session.py` | `web/app.py` |
| One trial's file, `block_NNN.h5` | | `trialfile.py`, `recorder.py` | `web/record.py` |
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
| Figure Canvas tab: lay figures out, save PDF/SVG | `plotcanvas.py` | `figpage.py`, `figspec.py` | `web/figures.py`, `plotcanvas.js` |
| ? help with pictures | `helpview.py` | `helptopics.py` | `help.html` |
| The list of charts (never on screen in Qt; was the Analysis whiteboard) | `canvas.py` | | `web/charts.py`, `charts.js`, `analysis.js` (still a visible tab) |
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
| Lessons tabs, Overview, Choose lessons, lesson editing | `membranepage.py` (`MembranePage`, `LessonBridge`) | | `web/lessons.py` |
| Guide tab and the guide drawer | `startpage.py`, `guidethumbs.py` | | |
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
| What Students See; student preview | `visibility.py`, `visibilitypanel.py` |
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
| Analysis whiteboard (`canvas.py`, `board.py`, `figure.py`, about 1,700 lines) | **Cut** to a chart list: `canvas.py` 884 to 342 lines, `board.py` and `figure.py` deleted. Gone: the board, its Select, Hand and Export tools, + Add chart, Tidy up, layouts, lock, merging charts, board color, exporting a dragged box. Gone with it: the settings column that sat beside the board (`SettingsPanel`, `ChartLook` in `sidepanels.py`), the hook that saved the board after every setting change (25 calls), and a filter the board ran on every event in the app | Charts are made with `canvas.add(kind)`, listed with `canvas.charts()` (one name now, was `here()` and `every()`), and shown one at a time by Single Plot. **Split stays**: it is on a chart's right-click menu in Single Plot. A `.newt` file keeps the shape the whiteboard wrote, so it still opens in an older NEWT; from an old file only the layout that was showing is opened |
| Protocols page (`protocolspage.py`) | **Cut** from 1,814 to 977 lines. The Plan, Responses and Curve views, the table, Export CSV, the measure boxes and the foot are gone | The runner, and the controls Complex Stimulus lays out. Two widgets stay unseen as holders of a value: `row_a` (what is stepped per trial) and `summary` (the state line's text) |
| Stimulator page (`stimwindow.py`) | **Cut** from 471 to 379 lines. The two preview plots and the trial slider are gone | Unseen and still in use: the two segment editors, which hold each output's stimulus, and the stimulus in words (`message`, `info`), which only tests read |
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

Five files and five single layout tests ended with a crash on exit (exit 138 or 139) after
every test in them had passed. The same crash happens on the code before the cuts
(`test_sim.py`), comes and goes between runs, and is not traced.

The descriptions at the top of `analysispage.py`, `canvas.py`, `stimwindow.py` and
`protocolspage.py` now say that these layers are hidden (corrected 2026-12-14).

### 2.2 Work done on the screen's thread that no one sees

Measured on 2026-12-14 on the simulated input (60 stimuli, 10,000 samples/s, Record's
stimulus set to Complex), then fixed where it cost anything.

- **Each finished stimulus cost 23 ms; it now costs 0.2 ms.** `ProtocolsPage._add_result`
  did three things nobody saw:

  | Work for each finished stimulus | Before | Now |
  |---|---|---|
  | Rebuilding the Complex Stimulus page and Record's picture of the trials (the `placed` signal) | 17.5 ms | not done: nothing that can be set has changed |
  | Drawing the response, its average and the legend into the hidden Responses view | 5.2 ms | not done: the view was removed (2.1) |
  | The table row and the run bar's progress line | 0.2 ms | 0.2 ms |

  The run bar's line ("Stimulus 3 of 6", "Saved 6 trials") now follows a signal of its own,
  `ProtocolsPage.progressed`. Not measured on the 6003.
- **The 250 ms timer is not worth stopping.** `StimulusPage.progress_timer`
  (`stimuluspage.py:291`) takes 0.03 ms a call, about 0.01% of the screen's thread. Left
  as it is.
- `SimPage._timer` (`simpage.py:177`) also never stops, but it returns at once when hidden.
- Opening a session wrote a label for every trial into the invisible `block_combo`.
  Removed with it (2.1).

The live refresh itself (`liveview.py:1618`), the trial cache (`trialstore.py`) and the
edits file (`trialfile._edits`) are already careful: only new samples are drawn, and files
are re-read only when they change.

### 2.3 Fifteen retired chart kinds

`canvas.py:28-41` lists 22 chart kinds. Seven are offered. The other fifteen (Raster, Rate,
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
- The copy of `_arrow` inside `simplestim.py`.

The search is by name, so a dead method that shares its name with a live one was not
found: more remains.

Still there, used only by tests: `analysis.parse_blocks`, `analysis.rate_trace`,
`AnalysisPage.select_blocks`, `AnalysisPage.select_pages`, `SpikeFinder.show_units`,
`Chart.set_own_groups`.

Still there, exact copies in two modules: `_drain` in `protocolspage.py` and
`stimwindows.py`; `_bold` in `instructors.py` and `suggestions.py`.

Three imports that lint flags are deliberate and stay: `LOOK` in `chartbase.py`, `REVIEW`
in `gui.py` (tests import it from there), `MAX_BINS` in `padcharts.py`.

### 2.5 Names that disagree with the screen

| Thing | On screen | In code |
|---|---|---|
| One recording | Trial | `block` as well as `trial`: `block_NNN.h5`, `blocks_panel`, `review_blocks`, `step_block`. Comments say "Blocks panel". |
| A named set of trials | Group | `page`: `pages.json`, `move_block(i, page)`, `set_page_color`, `combine_pages` |
| DataPad tab | DataPad | tab id `analysis`, widget `AnalysisPage`, inner `pad_view`. `datapad.py` is the measurements, `padmodel.py` the table, `padpage.py` the tab. |
| Complex Stimulus tab | Complex Stimulus | tab id `stim`, `stimulus_page`; inside it `stim_page` (`StimPage`) and `trials_page` (`ProtocolsPage`) |
| Record tab | Record | tab id `acq`, a local called `central` |
| Guide tab | Guide | `StartPage`, tab id `start` |
| Any lesson page | Lessons | `MembranePage` in `membranepage.py` hosts every lesson, the Overview and Choose lessons |
| Figure Canvas | Figure Canvas | `plotcanvas.py`, `plot_canvas`. `canvas.py`, `ChartCanvas` and `canvas` are the list of charts, named for the whiteboard it was. |
| Breadboard simulator | Breadboard | `board_page`, tab id `board`. |
| Spikes panel | Spikes | `page.raw` |

"Page" has four meanings: a tab's page, a group of trials, a lesson page, and `self.page`
(the `AnalysisPage`) inside every chart.

Two pairs of modules differ by one letter and are unrelated: `stimwindow.py` (the old
Stimulator page) and `stimwindows.py` (save around each stimulus); `simplestim.py` (the Qt
page) and `simplestimulus.py` (its core). Eighteen modules start with `stim`, `simplestim`,
`protocols` or `design`.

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
| `protocolspage.ProtocolsPage` | 1,537 | 76 |
| `gui.MainWindow` | 1,499 | 60, plus seven mixins on the same object |
| `plotcanvas.PlotCanvasPage` | 1,301 | 86 |

The longest functions are constructors that build a whole page: `gui._build_ui` (433
lines), `SinglePlotPage.__init__` (395), `PlotCanvasPage.__init__` (303),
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
`canvas.py`, `stimwindow.py`, `protocolspage.py`, `gui.py`, `__init__.py` and
`web/__init__.py`. `docs/process-map.md` now carries a note that it is out of date; it was
not rewritten.

Comments inside the code still say "Blocks panel" and "the whiteboard" in many places.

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
(`protocolspage.py:637`), so any stimulus shorter than about 150 ms was affected until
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
4. **Align the names in 2.5.** Tab ids and `pages.json` are in saved files and settings,
   so those renames need a reader for the old names.
5. **Move shared logic into the core** (2.7), then split `AnalysisPage` along the lines of
   the map.
