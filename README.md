<p align="center"><img src="src/newt/icons/logo.png" alt="NEWT: Neuroscience Educational Workflow Toolbox" width="360"></p>

# NEWT

NEWT, the Neuroscience Educational Workflow Toolbox, records, analyzes and teaches
electrophysiology for the University of Washington's undergraduate neuroscience program. It
replaces the PowerLab digitizer and LabChart with a National Instruments USB-6003 (through the
NI-DAQmx driver) and one app that does the recording, the analysis, the figures and the lessons.
It also runs with no hardware at all, on simulated circuits, neurons and networks.

Source: [github.com/Neusci-UW/newt](https://github.com/Neusci-UW/newt)

## Why

The program's rigs used an A-M Systems 3000 amplifier, a Humbug noise eliminator and a PowerLab
4/26 with LabChart 7. That setup is dated, costly and tied to particular computers. NEWT keeps the
amplifier, swaps the digitizer for a USB-6003, and puts everything a student does in a lab, from
the first trace to the finished figure, in one place that runs on macOS and Windows.

## Install

**Installers:** each [release](https://github.com/Neusci-UW/newt/releases) has a Mac `.dmg`
and a Windows `NEWT-Setup.exe`. To record from the USB-6003, also install
[NI-DAQmx](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html).
Recordings and settings go in Documents/Newt.

**From source** (Python 3.11+):

```
git clone --recurse-submodules https://github.com/Neusci-UW/newt
cd newt
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[nidaqmx,dev]"
newt -c config.toml                        # with the DAQ
newt -c config.toml --backend simulated    # without hardware
```

The lessons and guides are git submodules:
[Neusci-UW/lessons](https://github.com/Neusci-UW/lessons) at `src/newt/lessons` and
[Neusci-UW/guides](https://github.com/Neusci-UW/guides) at `src/newt/web/static/guides`. If you
cloned without `--recurse-submodules`, run `git submodule update --init` once.
`config.toml` sets the device, channels, sample rate and scaling.

Optional extras: `audio` (USB audio input and listening), `pdf` (PDFs on the Figure Canvas),
`html` (the HTML front end in progress, `python -m newt.web`).

**Releases:** every push to `main` that changes the app builds both installers and publishes
the next patch version (v0.1.3 → v0.1.4). To start a new line, set `__version__` in
`src/newt/__init__.py`.

## How it's laid out

Each person signs in with their UW NetID at launch, so their quests, layouts and windows are
their own; they stay signed in until Log Out. The window is a row of tab groups:

| Group | Tabs |
|---|---|
| **Guide** | The getting started quests and every guide, which open in a drawer beside your work |
| **Acquisition** | Record · Simple Stimulus · Complex Stimulus |
| **Analysis** | DataPad · Single Plot · Figure Canvas |
| **Data Simulation** | Breadboard · Bristle · Neural network simulators |
| **Lessons** | Overview · the course's lessons · Choose lessons |
| **Instructor** | Instructors and TAs only |

The menus: **File**, **Edit**, **Setup** (input device and wiring, Audio/Video, Display) and
**Learn** (lessons, guides, quests, Quests & Rewards, the Newt Dictionary, Questions and answers).

### Acquisition

- **Record**: live multichannel recording in trials, with comments. Trials are written to disk
  as they're recorded, so nothing is lost in a crash.
- **Simple Stimulus**: a stimulator box on screen. Pick a single pulse, a pulse pair or a train,
  set the numbers on a labeled picture, press Stimulate. Presets are saved by name.
- **Complex Stimulus**: stimuli built from segments, with units; protocols that step a setting
  and measure each response; a second output (ao0 and ao1 together, from the same clock).
  Output is limited to ±10 V, or lower with `[stimulator] max_voltage` in the config.
- **Analysis channels** (like LabChart's channel calculations): rate meter, period, cyclic
  height, filters (low/high/band-pass, band-stop, notch), smoothing, RMS, envelope, derivative,
  integral, or a typed formula such as `bandpass(Ch1, 300, 3000)`.
- **Spikes**: found and sorted into units as trials are ticked.

### Analysis

- **DataPad**: a table first, in the style of LabChart's DataPad. A row per trial, a column per
  measure (mean, peak, area, slope, frequency, spike count…), each with a readable recipe such as
  `mean(Vm, B, last 50 ms)` or `= dV / I_B * 1000`. A preview shows the row's stimulus and
  response with the measured window shaded. Rows can be per trial, per group or pooled; Compare
  runs significance tests (t-tests, Mann–Whitney, paired tests, ANOVA, Kruskal–Wallis,
  correlation, chi-square, curve comparisons). Exports CSV or copies to a spreadsheet.
- **Single Plot**: one chart, big, with every setting beside it: what it shows, its look (labels,
  axes, log scales, legend, grid) and a fitted curve. Students choose every plot; nothing is
  filled in for them.
- **Figure Canvas**: a page to lay figures out for a report or poster. Figures snap and align,
  panels are labeled by the student, and the page saves as PDF, SVG or PNG.

### Data Simulation

Practice without an animal; Acquisition records each simulator as if it were a rig.

- **Breadboard**: build a circuit from resistors, capacitors and wires, drive it from the
  stimulator, and put probes on it (an RC charging curve, for example).
- **Bristle**: a touch bristle pushed by an actuator, and the sensory neuron under it, which fires
  an adapting burst.
- **Neural network**: up to 10 integrate-and-fire cells with tunable synapses.

### Learning

- **Lessons**: over twenty interactive pages, from membrane potential and driving force through
  the action potential, Hodgkin–Huxley, synapses, plasticity and glia, each with its theory, an
  interactive simulation and a flashcard deck. Instructors choose which lessons the course shows.
- **Guides and quests**: step-by-step guides for each part of the app, with quizzes, and quests
  that walk a student from a first recording to a finished figure, with rewards to win.
- **Questions and answers** and the **Newt Dictionary** (Newt's words, and what other software
  and textbooks call them).

### Instructors

The Instructor tab holds usage, student suggestions and questions, What Students See (which
pages, lessons, guides and quests are shown), a publish queue (changes wait in To publish and go
out together with Publish all), an Edit Trace, and user management. Student view, by the bell,
shows Newt as students see it. Lesson pages have Edit text, to change their words in place.

### Files

- **File › Save** puts everything in one `.newt` file: recordings, groups, analysis, figures,
  the open tabs, the stimulus and protocol, and the simulated network. Saving again only adds what
  changed. Older `.argus` files open too.
- Recordings never change: comments and colors edited later are kept beside them.
- Opens and saves LabChart `.mat` exports.

### USB audio and video

- **Setup › Input device** can switch to a USB audio interface, a SpikerBox-style device or a
  microphone (`pip install -e ".[audio]"`).
- **Setup › Audio/Video**: listen to a channel live, play back the shown part of a block (Space),
  and a camera panel that records video with each block and plays it in step in review.
- AmScope MU-series microscope cameras work through AmScope's own library: install AmLite first,
  or set `NEWT_CAMERA_SDK` to the full path of `amcam.dll` or `toupcam.dll`. Close AmLite before
  using the camera in Newt.

## Who

Made for and by those within UW's neuroscience major!
