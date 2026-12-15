# Figure tools: command hierarchy

Every command in the Qt figure tools, where it lives, what runs it, and how it stood in the
audit of 5 Dec 2026. Each was poked in a headless run that recorded what changed: the chart on
screen, the figure it makes, and the Canvas figure. Names are the ones on screen now; the
terms that changed are listed under Terms.

Status: **ok** works as its tip says · **fixed** was broken, now works · **hidden** shown only
where it can act · **figure only** changes the figure but not the chart on screen ·
**open** left for a decision (see the end).

## The path a figure takes

```
chart (pyqtgraph or DataPad web chart)        chartbase.py · padcharts.py
  └─ its look: one record, chart.look         chartstyle.py
       └─ figspec.from_chart → (spec, data)   figspec.py        the only reader of a chart
            └─ figspec.draw (matplotlib)      figspec.py        the only drawer
                 ├─ Canvas picture            figpage.pixels
                 └─ PDF / SVG / PNG           figpage.save_page
```

Single Plot's Figure and Fit tabs are one widget class (`SinglePlotPage`), made twice: beside
the live chart (writes `chart.look`), and beside the Canvas page (writes the picked figure's
spec). So each setting has one definition and two places it acts.

## Single Plot (`singleplot.py`)

- **Top bar**
  - Quick charts ▾ → `open_quick` · ok
  - Active charts ▾ → `focus` · ok
  - Clear charts → `_clear_charts` (asks first) · ok
  - Refresh → `_refresh` · ok
  - Send to Canvas (one per stacked plot) → `_chart_to_canvas` · ok
- **Tool bar**
  - Select · Pan · Zoom box → `set_tool` · ok
  - Reset view → `_reset_view` · **fixed** (a range typed in the Figure tab now stays, as its tip said)
  - ⌘Z / ⇧⌘Z → `undo_view` / `redo_view` · ok
  - × at the chart's corner → `_close_chart` · ok
  - Wheel beside the chart → `_AspectBox.set_scale` · ok
- **Right panel**
  - **Chart tab** (the chart's own settings, `sidepanels.SettingsPanel`)
    - what it plots (each chart's own form) · ok
    - Scale bars, Time bar · Pin to these trials · Zoom with the others · ok
    - Keep its Canvas figures up to date → `PlotCanvasPage.follow_charts` · ok
    - Restore edited text (shown once text was edited) · ok
    - Same size · Line up in a row · Remove N charts: only with several charts picked, so never here · ok
  - **Figure tab**
    - Data
      - Y against X / Bars by group, series rows (Y, X, Plot as, Trials), + Series: only for a
        figure of DataPad columns (made in the HTML front end; Qt makes none) · ok
    - Axes
      - Title · X label · Y label → `_edited` · ok
      - X range · Y range · log, log · ok
    - Style
      - Paper · Poster · Slide · Notebook → `_apply_look` · ok
      - Copy style · Paste style · **fixed** (a style copied here pastes on a Canvas figure, and back)
      - Apply to every figure → `PlotCanvasPage.set_look` · ok
    - Text (🔗 every figure)
      - Font · Bold · figure only on a pyqtgraph chart (a DataPad chart shows them)
      - Axis labels · Tick labels · Title · ok
      - Legend · ok where there's a legend
    - Lines and markers (🔗)
      - Line width · ok
      - Axis line width · Moving average · figure only
      - Marker size · ok where there are markers
      - Marker · Error bars · **hidden** for a chart's figure (they act on DataPad-column figures only)
      - Error bar caps · **hidden** unless the figure has error bars to cap
    - Axes (🔗)
      - Box · **fixed** (None drew as Closed on screen; it now draws as Open, the nearest it can)
      - Tick direction · Tick length · Grid lines · Zero lines · ok
      - Number of ticks · figure only
      - Show individual data points · **hidden** unless it's a bar figure
    - Colors (🔗): Palette · **hidden** for a chart's figure (its colors are the Colors tab's)
    - Legend (🔗)
      - Position · Frame · ok where there's a legend
      - Reset legend · **hidden** unless the chart arranges its own legend (DataPad charts, live)
    - Color bar: Position · Labels · Custom labels · Title · figure only
    - Size
      - Aspect ratio · ok live · **fixed** on the Canvas (it did nothing; it now sets the height from the width)
      - Width · ok
      - Height · ok on the Canvas (live it follows the aspect ratio, greyed)
  - **Colors tab** (the session's groups: Groups, colors, Color groups by, Trials, Opacity, each group's own) · ok
  - **Fit tab**
    - Model · Degree · Series · x range → `_fit_edited` · ok
    - Use the x-axis range · **fixed** (on a chart left to auto-range it cleared the boxes; it now takes what's in view)
    - Line: Color… · width · style · ok
    - Draw over · Position · ok
    - Annotate (Equation, Parameters, p-values, R², r) · **fixed** (five boxes in one row were squeezed to half their width; now two rows)
    - Copy the results · ok

## Figure Canvas (`figurecanvas.py`)

- **Page bar**
  - Page: paper · width × height → `set_page` · ok
  - Panel labels · ok
  - Open its chart → `edit` → `SinglePlotPage.reopen_chart` · ok
  - Add image… · − / + / Fit page · Export… · ok
- **Draw bar**
  - Select · Text · Line · Arrow · Rectangle · Ellipse → `set_tool` · ok
  - Color · Line width · Font size · **B** → `_restyle_picked` · ok
  - Align ▾: Align left edges, horizontal centers, right edges, top edges, vertical centers,
    bottom edges · Distribute horizontally, vertically · Align by plot area → `align` · ok
  - Undo · Redo → `undo` / `redo` · ok
- **On the page**
  - drag (snaps to edges, Alt free) · corner drag (keeps shape) · double-click (opens its chart)
  - arrows 1 mm (Shift 10, Alt 0.1) · Delete · Esc · ⌘Z / ⇧⌘Z · ⌘-scroll or pinch to zoom
  - drop a picture file on the page
- **Right panel**: the Figure and Fit tabs above, on the one figure picked (greyed for none,
  several, or a picture)

## Terms

Standard terms of scientific plotting, where the old name was the tools' own, in the Qt app and
the HTML front end alike. Only what's shown changed: saved files and the spec's keys are as
they were.

| Was | Now | Where |
|---|---|---|
| Look, Copy look, Paste look | Style, Copy style, Paste style | Figure |
| X from / Y from | X range / Y range | Figure ▸ Axes |
| Labels | Axis labels | Text |
| Numbers | Tick labels | Text |
| Lines and points | Lines and markers | section |
| Lines | Line width | Lines and markers |
| Axis lines | Axis line width | Lines and markers |
| Points | Marker size | Lines and markers |
| Point shape | Marker | Lines and markers |
| Error caps | Error bar caps | Lines and markers |
| Smooth lines | Moving average | Lines and markers |
| Ticks: Outside, Inside, Across | Tick direction: Out, In, Both | Axes |
| About ticks | Number of ticks | Axes |
| Grid: Across (y only), Both ways | Grid lines: Horizontal, Horizontal and vertical | Axes |
| Lines at zero | Zero lines (x = 0 and y = 0) | Axes |
| Each trial's point on the bars | Show individual data points | Axes |
| The groups' own, Grays | Group colors, Grayscale | Palette |
| Where (best, upper left, … off) | Position (Automatic, Upper left, … None) | Legend |
| Box around it | Frame | Legend |
| Put it back | Reset legend | Legend |
| Color map; My labels; My own; Off | Color bar; Custom labels; Custom; None | Color bar |
| Shape (1 : 1 square, 3 : 4 tall) | Aspect ratio (1 : 1 (square), 3 : 4 (portrait)) | Size |
| Fit, Through, x from | Model, Series, x range | Fit |
| Straight line | Linear | Fit ▸ Model |
| Use the x axis's range | Use the x-axis range | Fit |
| Across: Whole plot, Fitted points | Draw over: Full axis range, Fitted range | Fit |
| Write: Function, Coefficients, R | Annotate: Equation, Parameters, r | Fit |
| In the: Top left… | Position: Upper left… | Fit |
| R (signed, for a line) | r for a straight line, R for other models | Fit's text and results |
| Against, Draw: Points | X, Plot as: Markers | series rows |
| Panel letters | Panel labels | Canvas |
| Box (drawing tool), Width, Text | Rectangle, Line width, Font size | Canvas ▸ Draw |
| Left sides, Centers, Tops, Middles… | Align left edges, horizontal centers, top edges, vertical centers… | Canvas ▸ Align |
| Even gaps across / down | Distribute horizontally / vertically | Canvas ▸ Align |
| Line up the plots, not the figures' edges | Align by plot area, not the figures' edges | Canvas ▸ Align |
| Line thickness | Line width | the board's chart settings |

Kept as they are, being standard already: Title, Legend, Bold, Tick length, Error bars (Bars,
Shaded band), Box (Open, Closed, None: MATLAB's `box`), Palette, Degree, Mean ± SEM / SD,
Exponential decay/rise, Boltzmann (sigmoid), Power law, Logarithmic, R², p-values, ± SE.

## Removed

- Canvas: the bar's Text box (the same setting as Text ▸ Axis labels with 🔗 ticked; the saved
  page still carries `text_pt` for the HTML front end)
- Canvas: Freeze, Duplicate and Remove buttons (made and wired but never put on the bar), with
  `_freeze`, `_duplicate`, `_export_annotations`, `Panel.moved`
- Single Plot: `_maybe_leave`, an empty `hideEvent`, `figure_of_chart`, the write-only `auto_size`
- figspec: `_fit`, `save`, and a legend branch for a `chartlegend.py` that doesn't exist

## Fixed underneath

- **Editing one setting rewrote them all.** On a Canvas figure, typing a title also rounded the
  figure's size to whole mm and pushed 0.1 pt-rounded text sizes onto every linked figure. Only
  the setting changed is written now.
- **Fit names read every line.** With 250 trials each change of look spent about 0.1 s (0.3 s
  with a fit on) turning every trace into arrays to list their names. Now 0.4 ms: only the line
  fitted is read.
- **Fit ▸ Series** called every unnamed line "bold line"; the thicker ones (averages) are now
  first and the only ones called bold.
- **Error bar caps never drew** on a chart figure's group averages (HTML measure charts).

## Open

1. **The HTML Canvas bar keeps its text-size slider** (now labelled Axis labels), the setting the
   Qt bar's Text box was. The HTML Canvas has no settings panel beside the page, so there it's
   the only home on that page. Its other labels, Single Plot's, and the plots guide use the
   terms above.
2. **Figure or panel?** In a paper the whole page is the figure and each plot a panel (hence
   Panel labels). Here each plot is called a figure and the page the Figure Canvas. Renaming
   runs through tips, quests and guides, so it's left for a decision.
3. **Figure-only settings on a live pyqtgraph chart** (Font, Bold, Axis line width, Moving
   average, Number of ticks, Color bar) change nothing on screen until Send to Canvas. Either
   hide them live, or mark them.
4. **Two front ends, two copies** of the Canvas logic: `web/figures.py` has its own `_add`,
   `_set_look`, `_set_link`, `_set_text` and `_follow` beside `figurecanvas.py`'s `add_panel`,
   `set_look`, `set_link` and `follow_charts`, and pictures are read twice
   (`figurecanvas.image_png`, `figpage.picture_png`). They could share one page model in
   `figpage.py`. Not touched (Qt first).
5. **No test** imports figspec or figpage, and only `tests/test_analysis.py` touches Single Plot
   (one test of the look). Its helpers call `ap.set_quick`, which the working tree no longer has.
