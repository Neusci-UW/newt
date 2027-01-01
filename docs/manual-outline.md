# Newt manual: outline and coverage

Drafted 2026-12-31 from the working tree on `development`. An outline only: nothing here is manual text yet.

**How it was made.** Features come from `docs/function-map.md` (December 13), the commits since, and the
buttons, menus and tooltips in the Qt code. Coverage comes from searching the text of the guides, the
instructor guide and the `?` help. The app was not run, so a "Yes" means the guide describes the feature,
not that every step was checked against the screen.

**Covered?**
- **Yes**: a student could use it from what's written.
- **Partly**: mentioned, or only some of its options explained.
- **No**: nothing found beyond the tooltip.

Guide names are the files in `src/newt/web/static/guides/`. "Instructor guide" is seen by instructors only.

## 1. Starting and finding your way

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Sign in with a NetID; Switch User; Log Out | Partly | Instructor guide, for instructors only |
| Load previous session or start a new one at sign-in | No | |
| Your card; Join a Class | Partly | Instructor guide says the link exists, not how a student uses it |
| The tab groups, and what each is for | Partly | README only |
| Undo and Redo, one history per tab group | Yes | plots |
| Light and dark mode; color themes | Partly | Instructor guide, themes as rewards only |
| Keyboard shortcuts in one list | Partly | Esc, C and Save are in recording; no full list in the Qt app |
| The bell; What's New | No | |
| Right-click: Leave a suggestion, Ask a question | Partly | Instructor guide, from the instructor's side |
| Right-click: Show the Code | No | |

## 2. Record

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Start, Stop and Record; what a trial is | Yes | recording |
| Input device; input wiring (RSE, DIFF) | Yes | recording, signal-size |
| Switch between simulated cells and live recording | Partly | breadboard has one direction |
| Add, name and wire a channel; the ⚡ Stimulus tick | Yes | recording |
| Channel units and units per volt | Partly | signal-size and amplifiers describe the config file, not the channel's own boxes |
| Channel color, line thickness, typed axis limits | No | |
| Save channel setup | Yes | recording |
| Sampling rate | Yes | recording, sampling |
| Window, jump to newest, zoom box, Back | Yes | recording |
| Overlay channels | Partly | recording; separate axes not covered |
| Display menu: auto-scale voltage, zoomed-out traces | No | Min/max or average changes whether spikes stay visible |
| Analysis channels: filters, formulas | Yes | recording, filtering |
| Analysis channels: envelope, integral, period, cyclic height, event count | No | rate meter is named only |
| Comments while recording | Yes | recording |
| Edit or delete a comment; comment after recording | No | |
| Trials list: show, step through and overlay trials | Yes | recording |
| Series name | Yes | recipes |
| Groups: merge, unmerge, rename, move a trial, reset, colors | Partly | recipes names merge, split and rename, with no steps |
| Cut a trial into one per stimulus | No | |
| Camera and AmScope microscope | No | README only |
| Listen to a channel; play back a trial | No | README only |

## 3. Simple and Complex Stimulus

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Simple Stimulus: types, settings, Stimulate, repeat, presets | Yes | recording |
| Save around each stimulus (Pre/Post stim) | Yes | recording |
| Custom stimulus name | Yes | recipes |
| The stimulator docked under Trials; None for timed runs | Yes | recording |
| Stop, Esc and the Stimulating chip | Yes | recording |
| Complex Stimulus: segments and values that change by trial | Yes | recording |
| What each segment type's settings mean (Chirp, Noise, Alpha…) | Partly | recording lists the names |
| Typed points, or a waveform from a file | No | |
| Biphasic pulses | No | spikes uses the word for spike shape only |
| Repeats, order, time between trials, Send one trial | Partly | recording, one sentence |
| Also step a setting (a grid of trials) | No | |
| A second stimulus on the other output | No | experiment says ao1 exists |
| Stimulus units and custom variables | Partly | experiment; import from breadboard not covered |
| The output safety limit | Partly | Instructor guide |

## 4. Files

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Save, and what a `.newt` file holds | Yes | recording |
| Open, Recent Sessions, Save As, Save Session Folder As | Partly | README only |
| Append a session | No | |
| Open a LabChart `.mat`, or an old `.argus` file | Partly | README only |
| Export `.mat` or NetCDF | Partly | README names `.mat` only |
| Recovering after a crash | Partly | recording says little is lost, not how to get it back |

## 5. Analysis: side panels

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Tick and untick trials | Yes | recipes, plots |
| Tick highlighted, Only highlighted, Charts show highlighted | No | |
| Group alike stimuli (the map) | No | |
| Group colors, trial shading and opacity; what color stands for | No | |
| Spread shown on averages | Yes | responses, sample-size |
| Amplifier gain | Yes | amplifiers, signal-size |
| Baseline correction (the Analysis setting) | No | windows covers baselines as an idea |
| Cleaning the stimulus channel | No | |
| Find action potentials; threshold; sort into units | Yes | spikes, and the `?` help |
| Export events | Yes | spikes |
| Export averages | No | |
| Repeats: cycle length, skipped cycles, Mark one | No | |

## 6. DataPad

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Choosing where to measure on the preview | Yes | recipes, windows |
| Measurement columns and the recipe line | Yes | recipes |
| Formula, Python and Fit columns | Yes | recipes, plots |
| Column name, symbol, unit and number format | Partly | recipes |
| Rows per trial, per group or pooled; center and spread | Yes | recipes |
| Sort and Filter | Yes | recipes |
| Save, open, export and delete recipes | Yes | recipes |
| Copy table; Save as CSV | Yes | recipes, stats-groups |
| Significance tests | Yes | stats-groups, stats-relationships, stats-tests |

## 7. Single Plot

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Making a Scatter, Groups or Histogram | Yes | plots |
| Quick charts: Response | Yes | responses, and the `?` help |
| Quick charts: Stimulus | Partly | plots names it |
| Quick charts: Waveforms, PCA map | Yes | spikes |
| Active charts | Yes | plots |
| Close, Clear charts, Refresh | No | |
| Series, averages, labels, ranges, log axes | Yes | plots |
| Smoothing a line | No | |
| Style presets; Copy and Paste style | Yes | plots |
| Saving your own style | No | |
| Each Style section: text, lines, markers, ticks, legend, color bar | Partly | plots lists the sections |
| Scale bars; aspect ratio | No | |
| Double-click a title to edit it; restore edited text | No | |
| Exclude or add points | Yes | plots |
| Fit, its results, comparing two lines | Yes | plots, stats-relationships |

## 8. Figure Canvas

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Page size, moving, resizing, snapping, Align | Yes | plots |
| Open a figure's chart and send it back | Yes | plots |
| Same on every figure | Yes | plots |
| Drawings, labels and pictures | Yes | plots |
| Export PDF, SVG or PNG | Yes | plots |
| Artboards | Partly | plots mentions exporting one |
| Arrange: grid, plots the same size, line up by plot area | No | |
| Journal column widths | No | |
| A figure stays as it was sent until you send its chart again | Partly | plots covers sending it back, not that it stays as sent |
| Invert the page | No | In the working tree, not committed yet |

## 9. Data Simulation

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Breadboard: placing parts, settings, probes, recording | Yes | breadboard, circuits |
| Breadboard: More parts (LED, diode, switches, potentiometer, inductor, battery) | No | |
| Breadboard: save and open a board | No | |
| Bristle simulator | No | recording says it exists |
| Neural network simulator: cells, synapses, stimulus, recordings | No | recording says it exists |

## 10. Learning

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Lessons: simulation, theory tabs, calculator, quiz, flashcards | Partly | README only |
| Labs | No | |
| Guides, the drawer and their quizzes | Partly | Instructor guide, for editing quizzes |
| Getting started quests | Partly | The quests explain themselves; nothing says how to pause or resume |
| Quests & Rewards, points and ranks | Partly | Instructor guide, for setting them |
| Newt Dictionary | Partly | README only |
| Questions and answers | Partly | Instructor guide |

## 11. Instructors

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Signing in, setup codes, passwords | Yes | Instructor guide |
| What Students See; preview as any rank | Yes | Instructor guide |
| Showing or hiding the parts of one lesson | No | Added December 31 |
| To publish | Yes | Instructor guide |
| Edit text on lessons, labs and the Overview; History | Partly | Instructor guide covers publishing and restoring, not the editing itself |
| Guide quizzes, suggestions, questions | Yes | Instructor guide |
| Edit Trace; Points and rewards | Yes | Instructor guide |
| Users, class list, join links, class email | Yes | Instructor guide |
| Usage | Partly | One line in the instructor guide; setup in docs/usage-tracking.md |
| Choosing the course's lessons | No | |
| Quest testing | Yes | Instructor guide |

## Existing help

Corrected December 31: the instructor guide (Edit text publishes at once; History), and the `?` help (Response
no longer describes retired charts; the HTML Help page leaves out the retired topics).

Still open: `help.html` (keys, files, stimulator safety) belongs to the HTML front end only. The Qt app has no equivalent.

## Suggested order for writing

1. Recording gaps: trial groups, cutting trials, Display menu, channel look, camera and sound.
2. The two simulators with nothing written: Bristle and Neural network.
3. Complex Stimulus in full: every segment type, grids, second output, waveform files.
4. Analysis side panels: colors, alike stimuli, baseline correction, repeats.
5. Single Plot and Figure Canvas leftovers.
6. Starting, files and a one-page list of keys.

Where a guide already covers a feature, the manual should link to it rather than repeat it.
