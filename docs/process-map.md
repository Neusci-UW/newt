# NEWT process map

Updated 2026-12-27 from the working tree on `development`. Module names are files in
`src/newt/`. The diagrams are Mermaid: they render on GitHub and in any Mermaid viewer.

[function-map.md](function-map.md) lists every feature against its modules and records what
was cut and renamed in December 2026. This file shows how the parts connect.

## 1. The whole process: from the rig to a finished figure

```mermaid
flowchart LR
    S1["1 Set up<br/>config, NetID, input,<br/>wiring, channels"]
    S2["2 Stimulate<br/>Simple or Complex Stimulus,<br/>ao0 and ao1"]
    S3["3 Record<br/>Record on, Start:<br/>one file per trial"]
    S4["4 Review and group<br/>Trials list, groups<br/>by stimulus, spikes"]
    S5["5 Measure<br/>DataPad: rows × recipes,<br/>fits, tests"]
    S6["6 Plot<br/>Single Plot: one chart,<br/>its look, a fit"]
    S7["7 Lay out<br/>Figure Canvas:<br/>PDF, SVG or PNG"]
    S8["8 Save and hand in<br/>File › Save:<br/>one .newt file"]
    S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8
    SIM["Data Simulation<br/>Breadboard, Bristle,<br/>Neural network"]
    SIM -. "stands in for the rig" .-> S2
    SIM -.-> S3
    Q["Getting started quests<br/>eight, on one circuit"]
    Q -. "walk steps 1 to 8" .-> S1
```

| Step | Where | Main modules |
|---|---|---|
| 1 Set up | `config.toml`, sign-in, Setup menu, Record's channel bar | `config`, `users`, `roster`, `channelsetup`, `rigsetup`, `stimunitsdialog`, `analysischannel` |
| 2 Stimulate | Acquisition › Simple Stimulus, Complex Stimulus | `simplestimpage`, `complexstimpage`, `dockstim`, `stimcontrol`, `stimout` |
| 3 Record | Acquisition › Record | `liveview`, `recorder`, `trialfile`, `windowsaver`, `commentcontrol` |
| 4 Review and group | Record's Trials list; Analysis side panels | `trialsbrowser`, `reviewview`, `grouping`, `groupsfile`, `spikefinder` |
| 5 Measure | Analysis › DataPad | `padpage`, `padmodel`, `datapad`, `stats`, `fitting` |
| 6 Plot | Analysis › Single Plot | `singleplot`, `padcharts`, `padscene`, `livefig` |
| 7 Lay out | Analysis › Figure Canvas | `figurecanvas`, `figpage`, `figspec` |
| 8 Save | File › Save | `sessionfiles`, `newtfile` |

## 2. The window

```mermaid
flowchart TD
    WIN["Main window<br/>gui.py, tabs.py"]
    WIN --> G[Guide]
    WIN --> ACQ[Acquisition]
    WIN --> ANA[Analysis]
    WIN --> DS[Data Simulation]
    WIN --> LES[Lessons]
    WIN --> INS["Instructor<br/>instructors and TAs only"]
    G --> G1["Guide<br/>guidepage, quest"]
    ACQ --> A1["Record<br/>liveview, reviewview, trialsbrowser"]
    ACQ --> A2["Simple Stimulus<br/>simplestimpage"]
    ACQ --> A3["Complex Stimulus<br/>complexstimpage"]
    ANA --> N1["DataPad<br/>analysispage, padpage"]
    ANA --> N2["Single Plot<br/>singleplot"]
    ANA --> N3["Figure Canvas<br/>figurecanvas"]
    DS --> D1["Breadboard simulator<br/>breadpage"]
    DS --> D2["Bristle simulator<br/>bristlepage"]
    DS --> D3["Neural network simulator<br/>simpage"]
    LES --> L1[Overview]
    LES --> L2["A tab per lesson<br/>lessonpage"]
    LES --> L3[Choose lessons]
    INS --> I1["Students<br/>Usage, Suggestions, Questions"]
    INS --> I2["Course<br/>What Students See, To publish, Edit Trace"]
    INS --> I3["Setup<br/>Users, This computer"]
```

One page shows at a time. Picking a tab group shows the page last used under it.

Tab ids are older than the names on screen and stay as they are, because they are saved in
`.newt` files, visibility lists and quest steps:

| Id | Tab | Id | Tab |
|---|---|---|---|
| `start` | Guide | `board` | Breadboard simulator |
| `acq` | Record | `bristle` | Bristle simulator |
| `simple` | Simple Stimulus | `sim` | Neural network simulator |
| `stim` | Complex Stimulus | `lessonhome` | Overview |
| `analysis` | DataPad | `course` | Choose lessons |
| `singleplot` | Single Plot | `instructor` | Instructor |
| `plotcanvas` | Figure Canvas | | |

Around the pages: the guide drawer on the right (`guidepage`), the stimulator docked under
Trials on Record (`dockstim`), the camera panel (`video`), the person's card with Quests &
Rewards and Switch User (`users`, `questbook`), and the bell (`bell`).

| Menu | Items |
|---|---|
| File | New, Open…, Open .mat File…, Append…, Save, Save As…, Save Session Folder As…, Export…, Recent Sessions |
| Edit | Undo, Redo (one history per tab, `undo`) |
| Setup | Input wiring, Input device, Stimulus units…, Audio/Video, Display |
| Learn | Lessons, Guides, Quests, Continue current quest, Quests & Rewards…, Newt Dictionary…, Questions and answers…, About NEWT |

## 3. Launch and set up

```mermaid
flowchart TD
    CLI["newt [file] -c config.toml [--backend simulated]<br/>__main__.py"]
    CLI --> CFG["config.py<br/>load and check the TOML"]
    CFG --> RUN["gui.run"]
    RUN --> WHO["Sign in with a NetID<br/>users.py, roster.py"]
    WHO --> WIN["Build the window<br/>gui.py and its mixins"]
    WIN --> BK["backends.py<br/>start the input thread"]
    WIN --> OPEN{"First quest<br/>finished?"}
    OPEN -->|no| GUIDE[Opens on Guide]
    OPEN -->|yes| REC[Opens on Record]
```

`gui.py`'s window is built from mixins, each in its own file: `liveview`, `reviewview`,
`channelsetup`, `commentcontrol`, `mediacontrol`, `stimcontrol` and `sessionfiles`.

| `config.toml` section | Keys |
|---|---|
| `[device]` | `backend` (`nidaqmx`, `multichannelio`, `simulated`), `device`, `sample_rate` (Hz per channel), `chunk_size`, `terminal_config` (`RSE` or `DIFF`) |
| `[display]` | `window_s` |
| `[recording]` | `directory` |
| `[stimulator]` | `units`, `scale`, `max_voltage` |
| `[[channels]]` | `physical`, `name`, `units`, `scale`, `offset` |
| `[simulated]` | cells and synapses, for the simulated backend only |

- On a USB-6003, channels × rate must stay at or under 100,000 samples a second.
- A shown value is volts × scale + offset. Only raw volts are saved; the scale is stored beside
  them, so it can be corrected later.

## 4. Stimulus out, signal in

```mermaid
flowchart LR
    subgraph SOUT["Stimulus out"]
        SS["Simple Stimulus<br/>simplestimpage, simplestimulus"]
        DK["Docked stimulator<br/>dockstim"]
        CS["Complex Stimulus<br/>complexstimpage, stimdesign,<br/>protocolrunner, protocols"]
        SO["One output task<br/>stimout.py<br/>ao0 and ao1 on one clock"]
    end
    PREP["Preparation<br/>or a simulator"]
    subgraph SIN["Signal in"]
        SRC["Input thread<br/>backends.py, audio.py, simulation.py"]
        LV["Live view<br/>liveview.py, ringbuffer.py"]
        RC["Recorder thread<br/>recorder.py"]
        TF["trial_NNN.h5<br/>trialfile.py"]
        TS["Trial store<br/>trialstore.py"]
    end
    DK -. "shows and sends its settings" .-> SS
    SS -->|"waveform in volts"| SO
    CS -->|"waveform in volts"| SO
    SO --> PREP --> SRC
    SRC -->|"each chunk, raw volts"| LV
    SRC -->|"the same chunk"| RC
    RC --> TF --> TS
    TS --> USE["Review, Trials list, Analysis"]
```

- The input thread publishes each chunk to subscriber queues. The live view and the recorder
  each get every chunk, so drawing never holds up saving.
- The output never passes ±10 V, or the lower `[stimulator] max_voltage`. Every waveform ends
  at 0 V; Stop, an error or closing Newt sets the outputs to 0 V.
- Output and recording are separate tasks whose starts differ by a few milliseconds. For exact
  timing, wire the output to a spare input and record it.

## 5. Recording a trial

Continuous recording: one trial per Record press.

```mermaid
sequenceDiagram
    actor U as Student
    participant G as gui.py (run bar)
    participant B as input thread (backends.py)
    participant L as liveview.py
    participant R as recorder.py
    participant T as trial_NNN.h5 (trialfile.py)
    participant O as stimout.py (ao0, ao1)
    U->>G: Record on
    U->>G: Start
    G->>R: open a trial
    loop every chunk
        B-->>L: chunk (ring buffer, draw the new samples)
        B-->>R: chunk (background thread)
        R->>T: append raw volts
    end
    G->>O: the run bar's stimulus
    G->>T: note the stimulus in the trial
    U->>G: C, then a comment
    G->>T: comment with its time
    U->>G: Stop
    R->>T: close the file
    G->>G: Trials list refreshes (trialstore.py)
```

With "save just around each stimulus" on, which is how Record starts out, each stimulus becomes
a trial of its own, from Before it to After it, and nothing in between is recorded
(`stimwindows`, run on a timer by `windowsaver`). A continuous trial that holds several stimuli
can be cut into a trial per stimulus afterwards; the original is hidden, not changed
(`trialsplit`, `splitdialog`).

What one trial file holds:

| In the file | Contents |
|---|---|
| `/raw_volts` | Unscaled ADC volts, channels × samples, float32 |
| `/t` | Sample times, only for software-timed backends |
| `/comments` | Time, sample index and text of each comment typed while recording |
| Attributes | `sample_rate`, `device`, `backend`, `start_time`, `channel_names`, `units`, `scale`, `offset`, `colors`, `stimuli`, `input_range` |

A trial file is written once and never opened for writing again. Comments and colors changed
later are kept beside it in `trial_edits.json` and laid over it on every read.

## 6. A protocol run

```mermaid
flowchart LR
    V["values()<br/>each Range or List<br/>becomes numbers"]
    SQ["sequence()<br/>every a × b, repeated:<br/>Blocked, Interleaved, Random"]
    MW["make_wave()<br/>a waveform per trial"]
    CHK{"check()<br/>starts at least<br/>least_apart_s apart?"}
    MSG["Run stays off; the message<br/>says what to set Between to"]
    SEND["stimout.py<br/>send"]
    FS["find_stimulus()<br/>match the waveform in the<br/>recorded stimulus channel"]
    CUT["Time 0 is the stimulus start;<br/>a window is saved as a trial"]
    GRP["Trials list groups by stimulus<br/>grouping.py"]
    V --> SQ --> MW --> CHK
    CHK -->|no| MSG
    CHK -->|yes| SEND --> FS --> CUT --> GRP
```

All of these are functions of `protocols.py`; `protocolrunner.py` runs them for Complex
Stimulus. `least_apart_s` is two reads of the input plus 110 ms: 0.21 s at the simulated
input's 50 ms reads. The whole-protocol output is recorded in
[function-map.md](function-map.md) as checked on the simulated input only;
`tests/test_hw_6003.py` and [hardware-test-6003.md](hardware-test-6003.md) cover the real
USB-6003.

## 7. Analysis: from trials to a finished figure

```mermaid
flowchart TD
    TS["trialstore.py<br/>the session's trials"]
    subgraph PAN["Four shared panels (analysispage, sidepanels)"]
        P1["Trials<br/>trialsbrowser"]
        P2["Groups<br/>grouping, groupsfile, alikepanel"]
        P3["Channels<br/>analysischannel, dsp, channelcalc"]
        P4["Spikes<br/>spikefinder, analysis"]
    end
    PAD["DataPad<br/>padpage, padmodel, datapad<br/>a row per stretch, a column per recipe"]
    CMP["Compare<br/>stats.py"]
    CSV["Copy table, Save as CSV"]
    SP["Single Plot<br/>singleplot, padcharts, padscene"]
    FC["Figure Canvas<br/>figurecanvas, figpage, figspec"]
    PDF["PDF, SVG or PNG"]
    AF["analysisfile.py<br/>saved beside the recordings"]
    TS --> PAN --> PAD
    PAD --> CMP
    PAD --> CSV
    PAD -->|"Plot…"| SP
    SP -->|"Push fit to DataPad column"| PAD
    SP -->|"Send to Canvas"| FC --> PDF
    PAD <--> AF
```

| DataPad row (`Pad.rows_mode`) | One row per |
|---|---|
| `trial` | Whole trial |
| `segment` | Complex Stimulus segment of each trial, every one or one letter |
| `pulse` | Pulse of a pulse train |
| `manual` | Stretch of a trial added by hand (Add to DataPad) |

| DataPad column | Recipe |
|---|---|
| Measure | A measurement of one channel over the row or a window, such as `mean(Vm, B, last 50 ms)` |
| Formula | Arithmetic on other columns, starting with `=` |
| Fit | A parameter of a fitted curve (`fitting.py`): line, polynomial, exponential decay, Boltzmann, power law, log law |

- Per trial, per group or pooled is set by the Rows sentence over the table, never by a chart.
- Charts start empty: the student chooses what to plot. Quick charts on offer are Response,
  Stimulus, Scatter, Groups, Histogram, Waveforms and PCA map.
- Compare's tests (`stats.py`): Welch's and Student's t-tests, Mann–Whitney U, paired t-test,
  Wilcoxon signed-rank, one-way ANOVA, Kruskal–Wallis, Pearson's r, Spearman's ρ, chi-square,
  Fisher's exact, and the extra-sum-of-squares F test between fitted curves.
- A figure is a plain dict (the spec) plus a snapshot of its numbers, drawn with matplotlib, so
  every line and label stays its own object in a saved PDF or SVG.

## 8. Files and formats

```mermaid
flowchart LR
    REC["Record"]
    OPN["Open<br/>.newt, session folder,<br/>LabChart .mat, .argus"]
    APP["Append<br/>a session folder to<br/>record more trials into"]
    subgraph WF["Working folder"]
        H["trial_NNN.h5<br/>block_NNN.h5 before December 2026"]
        PJ["pages.json<br/>the groups"]
        TE["trial_edits.json<br/>comments and colors changed later"]
        AJ["analysis.json, analysis_spikes.npz,<br/>analysis_figures.npz"]
        VID["videos"]
    end
    NEWT[".newt zip<br/>session/, state.json, manifest.json"]
    MATF["LabChart .mat (export.py)<br/>NetCDF (ncexport.py)"]
    AO["DataPad CSV;<br/>Figure Canvas PDF, SVG, PNG"]
    REC --> WF
    OPN --> WF
    APP --> WF
    WF -->|Save| NEWT
    WF -->|Export| MATF
    WF --> AO
```

- Newt never records into the zip, where a crash could lose it. It records into a working
  folder and Save packs that folder. Until the first save, a session sits in the `unsaved`
  folder of the recording directory; an opened `.newt` is unpacked into `data/open/`.
- A save adds only what changed. A replaced file leaves its old copy in the zip, unused; once
  old copies fill half the file, it is written again from scratch.
- `state.json` holds what was on screen: tabs, layouts, charts, windows, the stimulus and
  protocol, and the simulation.

| Kept outside a session | Where |
|---|---|
| The rig: device, rate, channels, scaling | `config.toml`, and the file Save channel setup… writes |
| DAQ setup, theme, each session's stimulus channel | The computer's own settings, shared by everyone on it |
| Quests, chart layouts, windows | Per-person settings, by NetID (`users`) |
| A DataPad's columns without trials | A `.newtpad` recipe file |
| The HTML front end's light or dark | `~/.newt/web.json` |
| Visibility, points, quizzes, lesson defaults | The lessons site (section 9) |

## 9. Learning and publishing

```mermaid
flowchart LR
    subgraph INS["Instructor's Newt"]
        VP["What Students See<br/>visibilitypanel"]
        PT["Points and rewards<br/>pointsform"]
        QZ["Guide quizzes<br/>quizzes"]
        ET["Edit text, class defaults<br/>lessonpage"]
        Q["To publish<br/>publishqueue"]
        SUG["Suggestions<br/>suggestions"]
        USR["Users<br/>roster, rosterview"]
    end
    SITE["Lessons site<br/>visibility.json, points.json,<br/>quizzes/, defaults/, lesson pages"]
    ALL["Every copy of Newt<br/>visibility, ranks"]
    REPO["Private repository<br/>suggestions as issues, roster.json"]
    VP --> Q
    PT --> Q
    QZ --> Q
    ET --> Q
    Q -->|"Publish all"| SITE --> ALL
    ALL -->|suggestions| REPO --> SUG
    USR --> REPO
    REPO -->|"class list, cached"| ALL
```

- Nothing reaches students until Publish all. A row that fails stays queued. The queue is kept
  in that computer's settings, so it waits across restarts.
- A visibility rule is `shown`, `hidden` or a date. A key with no rule is hidden. Students have
  the base rules; a PF or TA rule is stored only where it differs; the instructor sees
  everything.
- A student opens on the Guide tab: the getting started quests as cards, every guide under
  them. A guide opens in a drawer beside the work and counts once its end quiz is all right.

The eight quests (`quest.py`) are one ladder on one circuit: a resistor and a capacitor side by
side on the Breadboard, fed through a 1 MΩ series resistance.

| Quest | The work |
|---|---|
| 1 Build and record | Build the circuit, probe it, record ten pulses |
| 2 Solve R and C | Measure V<sub>max</sub> and I<sub>max</sub>, fit τ, work out R and C in the DataPad |
| 3 Sweep the current | Build 11 current steps in Complex Stimulus, three of each, and record all 33 |
| 4 R from every trial | Plot V<sub>max</sub> against I<sub>max</sub>, fit a line whose slope is R, save a style, leave out rows with no current |
| 5 How sure are you? | Show how R and C spread, give a best value of each with its error, draw them several ways |
| 6 Two more circuits | Double the resistor, then halve the capacitor, record each, plot all three in one figure |
| 7 Is it different? | Test whether R and C differ between the three circuits |
| 8 The whole story | Lay every figure out on one artboard of the Figure Canvas and export it |

A step is done when the app's state says so, not when its button is clicked. Each later quest
first checks that the earlier quests' work is there, so a quest never needs a new file.

## 10. Code layers

```mermaid
flowchart TD
    SVC["Class services<br/>lessons site, private repository"]
    QT["Qt front end<br/>gui.py and a module per page<br/>entry: newt"]
    WEB["HTML front end<br/>web/server.py, web/*.py, web/static<br/>entry: python -m newt.web"]
    subgraph CORE["Core: 44 modules with no Qt in them"]
        C1["Acquisition<br/>backends, recorder, ringbuffer,<br/>stimout, protocols"]
        C2["Files<br/>session, trialfile, trialstore,<br/>newtfile, matfile"]
        C3["Analysis<br/>padmodel, datapad, stats,<br/>fitting, dsp"]
        C4["Figures<br/>figspec, figpage, padscene,<br/>chartstyle"]
        C5["Simulation<br/>simulation, breadboard, bristle"]
    end
    HW["Hardware<br/>NI USB-6003 through NI-DAQmx,<br/>USB audio, cameras"]
    DISK["Disk<br/>session folders, .newt, .mat, NetCDF"]
    SVC <--> QT
    QT --> CORE
    WEB --> CORE
    CORE --> HW
    CORE --> DISK
```

The HTML front end is in progress. It covers recording, stimulation, analysis, figures, the
Breadboard and Neural network simulators and the lessons; it has no Guide, quests or Instructor
tab.

| Process | Qt front end | Core | HTML front end |
|---|---|---|---|
| Launch and window | `__main__`, `gui`, `tabs`, `users` | `config` | `web/server`, `web/app` |
| Record | `liveview`, `channelsetup`, `commentcontrol`, `trialsbrowser`, `reviewview` | `backends`, `ringbuffer`, `recorder`, `trialfile`, `trialstore` | `web/live`, `web/record`, `web/review`, `web/trials` |
| Stimulate | `simplestimpage`, `complexstimpage`, `dockstim`, `stimcontrol`, `protocolrunner` | `simplestimulus`, `stim`, `stimdesign`, `protocols`, `stimout`, `stimwindows` | `web/stimulator`, `web/design` |
| Analyse | `analysispage`, `padpage`, `sidepanels`, `spikefinder` | `padmodel`, `datapad`, `stats`, `fitting`, `grouping`, `analysis`, `dsp` | `web/pad`, `web/spikes`, `web/charts` |
| Figure | `singleplot`, `figurecanvas`, `padcharts` | `figspec`, `figpage`, `padscene`, `chartstyle` | `web/figures` |
| Files | `sessionfiles` | `session`, `newtfile`, `matfile`, `export`, `ncexport`, `analysisfile`, `groupsfile` | `web/app` |
| Simulate | `breadpage`, `bristlepage`, `simpage` | `breadboard`, `bristle`, `simulation` | `web/breadboard`, `web/network` |
| Learn | `guidepage`, `quest`, `questbook`, `quizzes`, `lessonpage` | `dictionary` | `web/lessons` |
| Instruct | `instructorpage`, `visibility`, `visibilitypanel`, `publishqueue`, `roster`, `usage` | | |

## 11. Tooling, tests, docs

| Area | Where |
|---|---|
| Entry points | `newt` → `__main__.py` → `gui.run`; `python -m newt.web` for the HTML front end |
| Mac app bundle | `tools/make_mac_app.py` → `NEWT.app` |
| Quest walker | `tools/walk_quests.py` |
| Chart gallery | `tools/make_chart_gallery.py` |
| Demo data | `examples/make_demo_session.py` |
| Tests | `tests/`, run with `.venv/bin/python`; `tests/test_hw_6003.py` needs the real USB-6003 |
| Docs | `docs/function-map.md`, `docs/hardware-test-6003.md`, `docs/figure-commands.md`, `docs/usage-tracking.md`, `docs/feature-ideas.md` |
| Lessons | `src/newt/lessons` (submodule, Neusci-UW/lessons) |
| Guides | `src/newt/web/static/guides` (submodule, Neusci-UW/guides) |
| Releases | Every push to `main` that changes the app builds both installers and publishes the next patch version |
