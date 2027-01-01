# Newt manual: outline and coverage

Drafted 2026-12-31 from the working tree on `development`. The manual itself is `guides/manual.html`;
`tools/make_manual.py` prints it with every guide as `guides/newt-manual.pdf`.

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
| Sign in with a NetID; Switch User; Log Out | Yes | manual |
| Load previous session or start a new one at sign-in | Yes | manual |
| Your card; Join a Class | Yes | manual |
| The tab groups, and what each is for | Yes | manual |
| Undo and Redo, one history per tab group | Yes | plots |
| Light and dark mode; color themes | Yes | manual |
| Keyboard shortcuts in one list | Yes | manual |
| The bell; What's New | Yes | manual |
| Right-click: Leave a suggestion, Ask a question | Yes | manual |
| Right-click: Show the Code | Yes | manual |

## 2. Record

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Start, Stop and Record; what a trial is | Yes | recording |
| Input device; input wiring (RSE, DIFF) | Yes | recording, signal-size |
| Switch between simulated cells and live recording | Yes | manual |
| Add, name and wire a channel; the ⚡ Stimulus tick | Yes | recording |
| Channel units, gain and units per volt | Yes | recording |
| Channel color, line thickness, typed axis limits | Yes | recording |
| Save channel setup | Yes | recording |
| Sampling rate | Yes | recording, sampling |
| Window, jump to newest, zoom box, Back | Yes | recording |
| Overlay channels; separate axes | Yes | recording |
| Display menu: auto-scale voltage, zoomed-out traces | Yes | recording |
| Analysis channels: filters, formulas | Yes | recording, filtering |
| Analysis channels: envelope, integral, rate, period, cyclic height, event count | Yes | manual |
| Comments while recording | Yes | recording |
| Edit or delete a comment; comment after recording | Yes | recording |
| Trials list: show, step through and overlay trials | Yes | recording |
| Series name | Yes | recipes |
| Groups: merge, unmerge, rename, move a trial, reset, colors | Yes | recording |
| Cut a trial into one per stimulus | Yes | recording |
| Camera and AmScope microscope | Yes | recording |
| Listen to a channel; play back a trial | Yes | recording |

## 3. Simple and Complex Stimulus

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Simple Stimulus: types, settings, Stimulate, repeat, presets | Yes | recording |
| Save around each stimulus (Pre/Post stim) | Yes | recording |
| Custom stimulus name | Yes | recipes |
| The stimulator docked under Trials; None for timed runs | Yes | recording |
| Stop, Esc and the Stimulating chip | Yes | recording |
| Complex Stimulus: segments and values that change by trial | Yes | recording |
| What each segment type's settings mean (Chirp, Noise, Alpha…) | Yes | manual |
| Typed points, or a waveform from a file | Yes | manual |
| Biphasic pulses | Yes | manual |
| Repeats, order, time between trials, Send one trial | Yes | manual |
| Also step a setting (a grid of trials) | Yes | manual |
| A second stimulus on the other output | Yes | manual |
| Stimulus units and custom variables | Yes | manual |
| The output safety limit | Yes | manual |

## 4. Files

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Save, and what a `.newt` file holds | Yes | recording |
| Open, Recent Sessions, Save As, Save Session Folder As | Yes | manual |
| Append a session | Yes | manual |
| Open a LabChart `.mat`, or an old `.argus` file | Yes | manual |
| Export `.mat` or NetCDF | Yes | manual |
| Recovering after a crash | Yes | manual |

## 5. Analysis: side panels

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Tick and untick trials | Yes | recipes, plots |
| Tick highlighted, Only highlighted, Charts show highlighted | Yes | manual |
| Group alike stimuli (the map) | Yes | manual |
| Group colors, trial shading and opacity; what color stands for (set in Single Plot, Colors tab) | Yes | manual |
| Spread shown on averages | Yes | responses, sample-size |
| Amplifier gain | Yes | amplifiers, signal-size |
| Baseline correction (the Analysis setting) | Yes | manual |
| Cleaning the stimulus channel | Yes | manual |
| Find action potentials; threshold; sort into units | Yes | spikes, and the `?` help |
| Export events | Yes | spikes |
| Export averages | Yes | manual |

## 6. DataPad

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Choosing where to measure on the preview | Yes | recipes, windows |
| Measurement columns and the recipe line | Yes | recipes |
| Formula, Python and Fit columns | Yes | recipes, plots |
| Column name, symbol, unit and number format | Yes | manual |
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
| Quick charts: Stimulus | Yes | manual |
| Quick charts: Waveforms, PCA map | Yes | spikes |
| Active charts | Yes | plots |
| Close, Clear charts, Refresh | Yes | manual |
| Series, averages, labels, ranges, log axes | Yes | plots |
| Smoothing a line | Yes | manual |
| Style presets; Copy and Paste style | Yes | plots |
| Saving your own style | Yes | manual |
| Each Style section: text, lines, markers, ticks, legend, color bar | Yes | manual |
| Scale bars; aspect ratio | Yes | manual |
| Double-click a title to edit it; restore edited text | Yes | manual |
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
| Artboards | Yes | manual |
| Arrange: grid, plots the same size, line up by plot area | Yes | manual |
| Journal column widths | Yes | manual |
| A figure stays as it was sent until you send its chart again | Yes | manual |
| Invert the page | No | In the working tree, not committed yet |

## 9. Data Simulation

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Breadboard: placing parts, settings, probes, recording | Yes | breadboard, circuits |
| Breadboard: More parts (LED, diode, switches, potentiometer, inductor, battery) | Yes | manual |
| Breadboard: save and open a board | Yes | manual |
| Bristle simulator | Yes | manual |
| Neural network simulator: cells, synapses, stimulus, recordings | Yes | manual |

## 10. Learning

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Lessons: simulation, theory tabs, calculator, quiz, flashcards | Yes | manual |
| Labs | Yes | manual |
| Guides, the drawer and their quizzes | Yes | manual |
| Getting started quests | Yes | manual |
| Quests & Rewards, points and ranks | Yes | manual |
| Newt Dictionary | Yes | manual |
| Questions and answers | Yes | manual |

## 11. Instructors

| Feature | Covered? | Where, or what's missing |
|---|---|---|
| Signing in, setup codes, passwords | Yes | Instructor guide |
| What Students See; preview as any rank | Yes | Instructor guide |
| Showing or hiding the parts of one lesson | Yes | Instructor guide |
| To publish | Yes | Instructor guide |
| Edit text on lessons, labs and the Overview; History | Yes | Instructor guide |
| Guide quizzes, suggestions, questions | Yes | Instructor guide |
| Edit Trace; Points and rewards | Yes | Instructor guide |
| Users, class list, join links, class email | Yes | Instructor guide |
| Usage | Partly | One line in the instructor guide; setup in docs/usage-tracking.md |
| Choosing the course's lessons | Yes | Instructor guide |
| Quest testing | Yes | Instructor guide |

## Existing help

Corrected December 31: the instructor guide (Edit text publishes at once; History), and the `?` help (Response
no longer describes retired charts; the HTML Help page leaves out the retired topics).

Still open: `help.html` (keys, files, stimulator safety) belongs to the HTML front end only. The Qt app has no equivalent.

## Still to write

1. Invert, on the Figure Canvas, once it is committed.
2. Usage, past its one line in the instructor guide.
3. Trying the manual's steps in the running app: they come from the code, not from using it.

Where a guide already covers a feature, the manual links to it rather than repeat it.
