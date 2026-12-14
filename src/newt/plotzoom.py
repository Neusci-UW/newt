"""Mouse wheel rules shared by every plot in the app:

  wheel                      zoom the time (x) axis around the mouse
  Cmd+wheel (Ctrl off a Mac) zoom the voltage (y) axis; so does the wheel over the left axis
  Shift+wheel, or sideways   move back and forward in time, a tenth of the view per notch
  Ctrl/Cmd+drag              zoom to a box (with the zoom box tool on, a plain drag does);
                             Ctrl/Cmd+click goes back a zoom

Acquisition plots zoom by changing Window instead (see gui._TraceViewBox).
"""
from __future__ import annotations

import math
import warnings

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets


# Ctrl (or Cmd: Qt reports Cmd as Control on macOS, and Ctrl as Meta) + drag: box zoom.
ZOOM_MODS = QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.MetaModifier


class WheelViewBox(pg.ViewBox):
    """The app's mouse rules: the wheel zooms time (Cmd+wheel: the y axis, Shift+wheel:
    pans time); Ctrl+drag draws a box and zooms to it; Ctrl+click goes back a zoom."""

    # The view never goes past the data: panning and zooming stop at its edges. A little
    # room in y (and in x, for plots of points whose markers would be cut in half).
    clamp_to_data = True
    limit_pad = (0.0, 0.02)
    # Room to zoom out in y past the data, as a fraction of its range on each side, and
    # always as far as 0 (None: stop at the data's edges).
    y_room: float | None = None
    drag_pans_time = False      # a plain left-drag on the plot grabs and pans time (the channels' plots)
    drag_pans = False           # a plain left-drag grabs the plot and moves it, both ways (Single Plot's chart)
    drag_zooms = False          # a plain left-drag draws a box to zoom to (Single Plot's Zoom tool)
    pan_room = 0.25             # how far past the data it can then be moved: this much of the data's span, each side
    # Auto-scaled y that holds still (the channels' live plots): the range stays while the data
    # on screen fits in it and fills STEADY_FILL of it or more. Past an edge, that edge moves out
    # to the data with STEADY_PAD of the data's range to spare, so noise creeping up or a slow
    # drift doesn't move the axis every frame; filling less, it's fitted again.
    steady_y = False
    STEADY_PAD, STEADY_FILL = 0.2, 1 / 3

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._zoom_history: list = []
        self.on_drag_select = None              # f(x0, x1, finished): plain left-drag selects time
        self.on_draw = None                     # f([(x, y)…], finished): plain left-drag draws a shape
        self.x_floor = None                     # the earliest time ever shown (None: the data's edge)
        self.on_cursor = None                   # f(x): a plain click (the channels' value readout)
        self.on_select = None                   # f(x0, x1, finished): a plain drag highlights time
        self._drawn: list = []
        self.bounds = [None, None]              # (lo, hi) per axis, to use instead of the data's edges
        self.y_free = False                     # y set by hand (Max/Min, the scale buttons): may go past the data
        self.box_tool = False                   # the zoom box tool: a plain left-drag draws the zoom box
        self.on_fit = None                      # f(): double-click with the zoom box tool on

    def _refresh_limits(self) -> None:
        lim = self.state["limits"]
        lim["xLimits"], lim["yLimits"] = [None, None], [None, None]    # none while live: old edges would cut Autoscale short
        if self.clamp_to_data:
            for axis, key in ((0, "xLimits"), (1, "yLimits")):
                if axis == 1 and self.y_free:
                    continue
                if self.bounds[axis] is not None:
                    lim[key] = list(self.bounds[axis])
                    continue
                if self.linkedView(axis) is not None:   # it follows the plot it's linked to
                    continue
                b = self._data_limits(axis)
                if b is None:
                    continue
                if axis == 1 and self.y_room is not None:
                    lo, hi = min(b[0], 0.0), max(b[1], 0.0)
                    pad = max(hi - lo, 1e-12) * self.y_room
                    lim[key] = [lo - pad, hi + pad]
                    continue
                pad = (b[1] - b[0]) * self.limit_pad[axis]
                lim[key] = [b[0] - pad, b[1] + pad]
        if self.drag_pans:                      # grabbed and moved: a little way past the edges (Single Plot)
            for key in ("xLimits", "yLimits"):
                lo, hi = lim[key]
                if lo is not None and hi is not None:
                    lim[key] = [lo - (hi - lo) * self.pan_room, hi + (hi - lo) * self.pan_room]
        if self.x_floor is not None:            # nothing shown before it (the live view: 0 s)
            lo, hi = lim["xLimits"]
            lim["xLimits"] = [self.x_floor if lo is None else max(lo, self.x_floor), hi]

    def setRange(self, *a, **kw):
        self._refresh_limits()                  # or the old data's edges would cut the new range short
        super().setRange(*a, **kw)

    def updateAutoRange(self):
        auto = self.state["autoRange"]
        if not self.steady_y or auto[0] is not False or auto[1] is False or self._updatingRange:
            return super().updateAutoRange()
        self._updatingRange = True
        try:
            ortho = [self.viewRange()[0], None] if self.state["autoVisibleOnly"][1] else [None, None]
            yr = self.childrenBounds(frac=[1.0, 1.0], orthoRange=ortho)[1]
            if yr is None or not (math.isfinite(yr[0]) and math.isfinite(yr[1])):
                return
            (d0, d1), (lo, hi) = yr, self.viewRange()[1]
            if d1 <= d0 and lo <= d0 <= hi:
                return                          # a flat line in view: nothing to fit to
            pad = (d1 - d0) * self.STEADY_PAD
            new = [lo if d0 >= lo else d0 - pad, hi if d1 <= hi else d1 + pad]
            if d1 - d0 < self.STEADY_FILL * (new[1] - new[0]):
                new = [d0 - pad, d1 + pad]
            if new != [lo, hi]:
                self.setRange(yRange=new, padding=0.0, disableAutoRange=False)
        finally:
            self._autoRangeNeedsUpdate = False
            self._updatingRange = False

    def updateViewRange(self, forceX=False, forceY=False):
        self._refresh_limits()
        super().updateViewRange(forceX, forceY)

    def _effectiveLimits(self):
        """On a log axis pyqtgraph compares each limit with the smallest and largest number a
        float holds, and fails when there is no limit (a log chart sized before it has data, as
        one opened from a recipe is). No limit there is just those ends."""
        out = []
        for log, key in zip(self.state["logMode"], ("xLimits", "yLimits")):
            lo, hi = self.state["limits"][key]
            if log:
                lo, hi = (-307.6 if lo is None else max(lo, -307.6)), (308.2 if hi is None else min(hi, 308.2))
            out.append((lo, hi))
        return tuple(out)

    def linkedViewChanged(self, view, axis):
        """Linked plots show the same times, whatever their widths. (pyqtgraph lines up
        their pixels, so plots of different widths would show different times.)"""
        if axis != pg.ViewBox.XAxis or self.linksBlocked or view is None:
            super().linkedViewChanged(view, axis)
            return
        lo, hi = view.viewRange()[0]
        view.blockLink(True)
        try:
            self.enableAutoRange(pg.ViewBox.XAxis, False)
            self.setXRange(lo, hi, padding=0)
        finally:
            view.blockLink(False)

    def _data_limits(self, axis: int) -> tuple[float, float] | None:
        """Where the data starts and ends on an axis. (childrenBounds pads by a pixel or
        so for line widths, which would let the view past the data.)"""
        lo, hi = np.inf, -np.inf
        for item in self.addedItems:
            if not item.isVisible() or not hasattr(item, "dataBounds"):
                continue
            try:
                b = _time_ends(item) if axis == 0 else None
                if b is None:
                    b = item.dataBounds(axis)
            except Exception:
                continue
            if b is None or b[0] is None or b[1] is None:
                continue
            if np.isfinite(b[0]) and np.isfinite(b[1]):
                lo, hi = min(lo, b[0]), max(hi, b[1])
        return (float(lo), float(hi)) if hi > lo else None

    def _nothing_to_see(self, axis: int) -> bool:
        """True if this axis has no data, so there's nothing to zoom out to."""
        return (self.clamp_to_data and self.bounds[axis] is None and self.linkedView(axis) is None
                and self._data_limits(axis) is None)

    def set_box_tool(self, on: bool) -> None:
        """The zoom box tool: plain left-drag draws a box and zooms to it (crosshair cursor)."""
        self.box_tool = on
        if on:
            self.setCursor(QtCore.Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()

    def mouseDragEvent(self, ev, axis=None):
        if (axis is None and self.box_tool and ev.button() == QtCore.Qt.MouseButton.LeftButton
                and not ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier):
            self._box_drag(ev)
            return
        if (axis is None and self.on_draw is not None and ev.button() == QtCore.Qt.MouseButton.LeftButton
                and not ev.modifiers() & (ZOOM_MODS | QtCore.Qt.KeyboardModifier.ShiftModifier)):
            ev.accept()                         # draw around points (Measure, on the 2-D charts)
            if ev.isStart():
                at = self.mapToView(ev.buttonDownPos(ev.button()))
                self._drawn = [(at.x(), at.y())]
            at = self.mapToView(ev.pos())
            self._drawn.append((at.x(), at.y()))
            self.on_draw(list(self._drawn), ev.isFinish())
            return
        if (axis is None and self.on_drag_select is not None and ev.button() == QtCore.Qt.MouseButton.LeftButton
                and not ev.modifiers() & (ZOOM_MODS | QtCore.Qt.KeyboardModifier.ShiftModifier)):
            ev.accept()                         # select a stretch of time (DataPad)
            x0 = self.mapToView(ev.buttonDownPos(ev.button())).x()
            x1 = self.mapToView(ev.pos()).x()
            self.on_drag_select(min(x0, x1), max(x0, x1), ev.isFinish())
            return
        if axis is None and ev.button() == QtCore.Qt.MouseButton.LeftButton and ev.modifiers() & ZOOM_MODS:
            self._box_drag(ev)
            return
        if axis is None and self.drag_pans_time and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            if self.on_select is not None and not ev.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier:
                ev.accept()                     # highlight a stretch of time (as in LabChart)
                x0 = self.mapToView(ev.buttonDownPos(ev.button())).x()
                x1 = self.mapToView(ev.pos()).x()
                self.on_select(min(x0, x1), max(x0, x1), ev.isFinish())
                return
            # Option-drag: grab and pan, time only (every channel's plot is linked to it)
            super().mouseDragEvent(ev, axis=0)
            return
        if axis is None and self.drag_zooms and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            self._box_drag(ev)
            return
        if axis is None and self.drag_pans and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            super().mouseDragEvent(ev)          # grab and pan (it stops at the data's edges, as zooming does)
            return
        if axis is None:
            ev.ignore()
            return
        super().mouseDragEvent(ev, axis)

    def _box_drag(self, ev) -> None:
        """Draw the zoom box; on release zoom to it. A flat box (a few pixels tall)
        zooms time only and leaves the y axis where it is."""
        ev.accept()
        if not ev.isFinish():
            self.updateScaleBox(ev.buttonDownPos(), ev.pos())
            return
        self.rbScaleBox.hide()
        px = QtCore.QRectF(pg.Point(ev.buttonDownPos(ev.button())), pg.Point(ev.pos())).normalized()
        if px.width() < 4:
            return                              # a click, not a box
        r = self.childGroup.mapRectFromParent(px).normalized()
        if px.height() < 6:
            self.zoom_box(r.left(), r.right(), None, None)
        elif r.width() > 0 and r.height() > 0:
            self.zoom_box(r.left(), r.right(), r.top(), r.bottom())

    def mouseClickEvent(self, ev):
        if (self.box_tool and self.on_fit is not None and ev.double()
                and ev.button() == QtCore.Qt.MouseButton.LeftButton):
            ev.accept()
            self.on_fit()
            return
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and ev.modifiers() & ZOOM_MODS:
            ev.accept()
            self.zoom_back()
            return
        if (self.on_cursor is not None and ev.button() == QtCore.Qt.MouseButton.LeftButton
                and not ev.double() and not ev.modifiers()):
            ev.accept()                         # a cursor there, with each channel's value
            self.on_cursor(self.mapSceneToView(ev.scenePos()).x())
            return
        super().mouseClickEvent(ev)

    def zoom_box(self, x0: float, x1: float, y0: float | None, y1: float | None) -> None:
        """Show just this box (data coordinates; y0 None: time only); Ctrl+click goes back."""
        self._zoom_history.append((self.viewRange(), bool(self.state["autoRange"][1])))
        self.set_time_range(x0, x1)
        if y0 is not None:
            self.enableAutoRange(axis="y", enable=False)
            self.setYRange(y0, y1, padding=0)
        self.sigRangeChangedManually.emit([True, True])     # overlaid axes follow (MultiAxis)

    def zoom_back(self) -> None:
        """Undo the last box zoom; with none left, fit the y axis to the data."""
        if not self._zoom_history:
            self.y_free = False
            self.enableAutoRange(axis="y")
            return
        (xr, yr), auto = self._zoom_history.pop()
        self.set_time_range(*xr)
        if auto:
            self.enableAutoRange(axis="y")
        else:
            self.setYRange(*yr, padding=0)
        self.sigRangeChangedManually.emit([True, True])

    def set_time_range(self, x0: float, x1: float) -> None:
        self.setXRange(x0, x1, padding=0)

    def wheelEvent(self, ev, axis=None):
        mods = ev.modifiers()
        # Qt reports Cmd as Control on macOS.
        if axis == 1 or (axis is None and mods & QtCore.Qt.KeyboardModifier.ControlModifier):
            if ev.delta() < 0 and self._nothing_to_see(1):
                ev.accept()
            else:
                super().wheelEvent(ev, axis=1)
            return
        # macOS turns Shift+wheel into a sideways scroll, so check for both.
        if mods & QtCore.Qt.KeyboardModifier.ShiftModifier or ev.orientation() == QtCore.Qt.Orientation.Horizontal:
            self.pan_time(ev.delta())
            ev.accept()
            return
        s = 1.02 ** (ev.delta() * self.state["wheelScaleFactor"])     # same feel as pyqtgraph's zoom
        self.zoom_time(s, self.mapToView(ev.pos()).x() if axis is None else None)
        ev.accept()

    def zoom_time(self, s: float, x: float | None = None) -> None:
        """Scale the x range by s around x (the middle when the wheel is over an axis)."""
        if s > 1 and self._nothing_to_see(0):
            return
        lo, hi = self.viewRange()[0]
        x = (lo + hi) / 2 if x is None else x
        self.setXRange(x - (x - lo) * s, x + (hi - x) * s, padding=0)

    def pan_time(self, delta: float) -> None:
        """Move a tenth of the view per wheel notch: earlier for wheel up, later for down."""
        lo, hi = self.viewRange()[0]
        d = -delta / 120 * 0.1 * (hi - lo)
        self.setXRange(lo + d, hi + d, padding=0)


def light_curve(item: pg.PlotDataItem) -> pg.PlotDataItem:
    """Draw about one min/max pair per pixel instead of pyqtgraph's ~5 samples per
    pixel. Peaks (spikes) stay; at 20 kHz this is most of the drawing time. The plot
    needs setDownsampling(auto=True, mode="peak")."""
    item.opts["autoDownsampleFactor"] = 1.0
    item.updateItems()
    return item


def _time_ends(item) -> tuple[float, float] | None:
    """Where a trace starts and ends in time, from all of it: what's drawn is only what's in
    view (clipped to it), so its bounds would stop zooming out at the view itself."""
    if not isinstance(item, pg.PlotDataItem):
        return None
    st = getattr(item, "_stream", None)
    if st is not None:                          # (live: from its times, not a whole copy of them)
        t, x0 = st[0], st[3]
        return (float(t[0] - x0), float(t[-1] - x0)) if len(t) else None
    x = item.getOriginalDataset()[0]
    if x is None or not len(x):
        return None
    a, b = float(x[0]), float(x[-1])
    return (min(a, b), max(a, b)) if np.isfinite(a) and np.isfinite(b) else None


class TraceCurve(pg.PlotDataItem):
    """A long, evenly sampled trace. Zoomed out, each pixel shows either the average
    of the samples it covers (mode "mean": a moving average, smooth, but spikes
    shrink) or their min and max (mode "peak": keeps spikes). Groups of samples are
    fixed to sample numbers and their size steps in powers of two, so the trace
    doesn't shimmer as it scrolls or zooms (pyqtgraph's own downsampling regroups
    from the left edge of the view every frame, which aliases)."""

    mode = "peak"                      # for every TraceCurve; Setup › Display › Zoomed-out traces
    _stream = None                     # live samples (set_stream), or None for setData's
    hide: tuple = ()                   # live: ((t0, t1), …) stream times not drawn, in order and apart

    def setData(self, *args, **kw):
        if self._stream is not None:
            self._stream = self._groups = None
            self.__dict__.pop("_full", None)        # (a live trace's, built or not)
        if len(args) == 2 and not kw:
            self._full = (np.asarray(args[0], float), np.asarray(args[1], float))
            self._key = None
            if not isinstance(self.curve, _QuickWide):     # a recorded trace (an average…), not a live one:
                self.curve.__class__ = _QuickWide          # see-through and thick, it's drawn as pixels
                self.curve._rows, self.curve._ends_nan = 1, False
                _cache(self.curve)
            self._redisplay()
        else:
            super().setData(*args, **kw)

    def set_stream(self, t, y, n0: int, gen, x0: float = 0.0, scale: float = 1.0, offset: float = 0.0) -> None:
        """Live samples, drawn as setData(t - x0, y * scale + offset) would draw them, but at a
        cost per frame that doesn't grow with the Window: t, y are the samples held (views of a
        ring buffer), n0 the stream's number for t[0], and gen changes whenever the numbers
        start again. Each group of samples drawn is worked out once, kept by its number in the
        stream, and only the groups new since the last frame are worked out; scale and offset
        go on the groups, not on every sample."""
        if gen != getattr(self, "_gen", None):
            self._groups, self._gen = None, gen
        self._stream = (t, y, int(n0), float(x0), float(scale), float(offset))
        self._full = None                       # (getOriginalDataset builds it, if it's asked for)
        self._key = None
        self._redisplay()

    def stream_args(self) -> tuple | None:
        """What set_stream was last given (for a copy of this trace on another axis), or None."""
        return None if self._stream is None else self._stream[:3] + (self._gen,) + self._stream[3:]

    def viewTransformChanged(self):
        super().viewTransformChanged()
        self.viewRangeChanged()                 # a plot that grew has room for finer groups

    def viewRangeChanged(self, vb=None, ranges=None, changed=None):
        super().viewRangeChanged(vb, ranges, changed)
        if changed is None or changed[0]:
            # Once, after this round of events: live updates move the view and set new
            # data together, and should only regroup once. The timer belongs to this
            # item, so if the plot is deleted first it goes too and never fires (a
            # QTimer.singleShot would call into the deleted item and crash).
            timer = getattr(self, "_timer", None)
            if timer is None:
                timer = self._timer = QtCore.QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(0)
                timer.timeout.connect(self._redisplay)
            if not timer.isActive():
                timer.start()

    def dataBounds(self, ax, frac=1.0, orthoRange=None):
        """Auto-scale to the samples themselves, not the averages drawn: averaging
        shrinks noise and spikes when zoomed out, and the voltage axis would shrink
        with it, looking as if the wheel zoomed voltage too."""
        if self._stream is not None:
            return self._stream_bounds(ax, frac, orthoRange)
        x, y = getattr(self, "_full", (np.empty(0), np.empty(0)))
        if not len(x):
            return super().dataBounds(ax, frac, orthoRange)
        if ax == 0:
            return float(x[0]), float(x[-1])
        if orthoRange is not None:
            i0, i1 = np.searchsorted(x, orthoRange)
            y = y[i0:i1]
        if not len(y) or not np.isfinite(y).any():       # e.g. a rate meter before its second event
            return None, None
        if frac >= 1.0:
            return float(np.nanmin(y)), float(np.nanmax(y))
        return tuple(float(v) for v in np.nanpercentile(y, [50 * (1 - frac), 50 * (1 + frac)]))

    def getOriginalDataset(self):
        """The full trace, not the groups drawn."""
        if self._stream is not None and self._full is None:
            t, y, _, x0, k, c = self._stream
            self._full = (t - x0, y * k + c if (k, c) != (1.0, 0.0) else np.asarray(y, float))
        if hasattr(self, "_full"):
            return self._full
        return super().getOriginalDataset()

    def refresh(self) -> None:
        """Redraw, e.g. after the mode changed."""
        self._key = None
        self._redisplay()

    def follow_view(self) -> None:
        """Regroup for the view's range now (a live view that moved by itself), not once this
        round of events is over; only what changed is worked out."""
        self._redisplay()

    def _groups_across(self, vb) -> float:
        """How many groups fit across the view: one a pixel, or one per half the line's width
        for a thick line, which can't show anything finer (and each group is a segment drawn:
        a 5 px trace draws in about half the time)."""
        pen = self.opts.get("pen")
        w = pen.widthF() if isinstance(pen, QtGui.QPen) else 1.0
        return max(1.0, vb.width() / max(1.0, w / 2))

    def _group_size(self, span: float, held: int, vb) -> int:
        """Samples per group drawn: a power of two (groups stay fixed to sample numbers), and
        at least as many groups as _groups_across asks for, so a thick line's min-max bars
        always overlap into a band. From the samples the view spans, not the ones held in it:
        a live trace filling its Window keeps one grouping instead of doubling partway (the
        band then broke into teeth a line's width apart)."""
        per = span / self._groups_across(vb)
        if not np.isfinite(per) or per < 2:
            return 1
        return int(min(2 ** int(np.log2(per)), 2 ** int(np.log2(max(1, held)))))   # (at least one group)

    def _redisplay(self) -> None:
        if self._stream is not None:
            self._redisplay_stream()
            return
        x, y = getattr(self, "_full", (np.empty(0), np.empty(0)))
        vb = self.getViewBox()
        if len(x) < 2 or vb is None:
            super().setData(x, y)
            return
        lo, hi = vb.viewRange()[0]
        dt = (x[-1] - x[0]) / (len(x) - 1) or 1.0
        i0, i1 = np.searchsorted(x, [lo, hi])
        ds = self._group_size((hi - lo) / abs(dt), len(x), vb)
        first = int(round(x[0] / dt))                   # sample number of x[0]
        a = max(0, int(i0) - ds)
        a += (-(first + a)) % ds                        # start a group on a multiple of ds
        n = (min(len(x), int(i1) + ds) - a) // ds
        key = (ds, first + a, n, self.mode)
        if key == getattr(self, "_key", None):
            return
        self._key = key
        if n <= 0:
            super().setData(np.empty(0), np.empty(0))
        elif ds == 1:
            super().setData(x[a:a + n], y[a:a + n])
        elif self.mode == "peak":
            g = self._work_out(y[a:a + n * ds], ds)
            super().setData(*self._peak_path(x[a:a + n * ds:ds], g[:, 0], g[:, 1], g[:, 3] > 0))
        else:
            super().setData(x[a:a + n * ds].reshape(n, ds).mean(1), y[a:a + n * ds].reshape(n, ds).mean(1))

    # -- live (set_stream) ---------------------------------------------------------------------
    def _redisplay_stream(self) -> None:
        t, y, n0, x0, k, c = self._stream
        vb = self.getViewBox()
        if len(t) < 2 or vb is None:
            super().setData(*self.getOriginalDataset())
            return
        lo, hi = vb.viewRange()[0]
        i0, i1 = (int(i) for i in np.searchsorted(t, [lo + x0, hi + x0]))
        dt = float(t[-1] - t[0]) / (len(t) - 1)
        ds = self._group_size((hi - lo) / dt if dt > 0 else i1 - i0, len(t), vb)
        a = max(0, i0 - ds)
        a += (-(n0 + a)) % ds                           # a group starts on a multiple of ds
        n = (min(len(t), i1 + ds) - a) // ds            # whole groups only: they never change
        key = (ds, n0 + a, n, self.mode, x0, k, c, self.hide)
        if key == self._key:
            return
        self._key = key
        if n <= 0:
            super().setData(np.empty(0), np.empty(0))
            return
        if ds == 1:
            super().setData(*self._unhidden(t[a:a + n] - x0, y[a:a + n] * k + c, x0))
            return
        g = self._stream_groups(ds, (n0 + a) // ds, n, a)
        if self.mode == "peak":
            xy = self._peak_path(t[a:a + n * ds:ds] - x0, g[:, 0] * k + c, g[:, 1] * k + c, g[:, 3] > 0)
        else:                                           # evenly sampled: a group's mean time is its middle
            mid = (t[a:a + n * ds:ds] + t[a + ds - 1:a + n * ds:ds]) / 2
            xy = mid - x0, g[:, 2] * k + c
        super().setData(*self._unhidden(*xy, x0))

    def _unhidden(self, x: np.ndarray, y: np.ndarray, x0: float) -> tuple:
        """x, y with the points in `hide` blanked (NaN: the line breaks there). Only the points
        drawn are looked at, about two a pixel, so it costs nearly nothing."""
        if not self.hide:
            return x, y
        edges = np.asarray(self.hide, float).ravel() - x0
        gone = np.searchsorted(edges, x, side="right") % 2 == 1     # inside a (t0, t1)
        if gone.any():
            y = np.where(gone, np.nan, y)
        return x, y

    @staticmethod
    def _work_out(y: np.ndarray, ds: int) -> np.ndarray:
        """(groups, 4): each group's min, max, mean, and 1 if its max came before its min."""
        yy = y.reshape(-1, ds)
        i_lo, i_hi = yy.argmin(1), yy.argmax(1)
        r = np.arange(len(yy))
        return np.column_stack([yy[r, i_lo], yy[r, i_hi], yy.mean(1, dtype=float), i_hi < i_lo])

    @staticmethod
    def _peak_path(x: np.ndarray, lo: np.ndarray, hi: np.ndarray, hi_first: np.ndarray):
        """Each group's min and max at its time, in the order they came, so a step is drawn as
        one edge (min then max always drew a falling step as down, up, down)."""
        return np.repeat(x, 2), np.column_stack([np.where(hi_first, hi, lo), np.where(hi_first, lo, hi)]).ravel()

    def _stream_groups(self, ds: int, g0: int, n: int, a: int) -> np.ndarray:
        """Groups g0 … g0 + n - 1 of ds samples (the first starting at sample a of those held):
        the ones kept from earlier frames, and only the rest worked out."""
        y = self._stream[1]
        kept = self._groups
        if kept is not None and kept[0] == ds:
            k0, v = kept[1], kept[2]
            lo, hi = max(g0, k0), min(g0 + n, k0 + len(v))
            if hi > lo:
                parts = []
                if lo > g0:                             # (the view moved back, or widened)
                    parts.append(self._work_out(y[a:a + (lo - g0) * ds], ds))
                parts.append(v[lo - k0:hi - k0])
                if hi < g0 + n:                         # the new ones
                    parts.append(self._work_out(y[a + (hi - g0) * ds:a + n * ds], ds))
                v = parts[0] if len(parts) == 1 else np.concatenate(parts)
                self._groups = (ds, g0, v)
                return v
        v = self._work_out(y[a:a + n * ds], ds)
        self._groups = (ds, g0, v)
        return v

    def _stream_bounds(self, ax, frac, orthoRange):
        t, y, n0, x0, k, c = self._stream
        if not len(t):
            return None, None
        if ax == 0:
            return float(t[0] - x0), float(t[-1] - x0)
        i0, i1 = (0, len(t)) if orthoRange is None else \
            (int(i) for i in np.searchsorted(t, [orthoRange[0] + x0, orthoRange[1] + x0]))
        if frac < 1.0:
            return tuple(float(v) for v in np.nanpercentile(y[i0:i1] * k + c, [50 * (1 - frac), 50 * (1 + frac)]))
        # the kept groups' extremes, and only the samples at the ends that no whole group covers
        spans, lows, highs = [(i0, i1)], [], []
        kept = self._groups
        if kept is not None:
            ds, k0, v = kept
            g_lo = max(-(-(n0 + i0) // ds), k0)
            g_hi = min((n0 + i1) // ds, k0 + len(v))
            if g_hi > g_lo:
                seg = v[g_lo - k0:g_hi - k0]
                lows.append(np.fmin.reduce(seg[:, 0]))
                highs.append(np.fmax.reduce(seg[:, 1]))
                spans = [(i0, g_lo * ds - n0), (g_hi * ds - n0, i1)]
        for s0, s1 in spans:
            if s1 > s0:
                lows.append(np.fmin.reduce(y[s0:s1]))
                highs.append(np.fmax.reduce(y[s0:s1]))
        if not lows:
            return None, None
        lo, hi = float(np.fmin.reduce(lows)), float(np.fmax.reduce(highs))
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return None, None
        lo, hi = lo * k + c, hi * k + c
        return (min(lo, hi), max(lo, hi))


class SpikeCuts(pg.PlotCurveItem):
    """Spikes cut out of their traces, drawn as one thick curve. Each is drawn only as finely
    as the screen shows it (its min and max per pixel or so, down to one bar when zoomed
    out), and only where the view is: thousands of them at every sample take a wide pen
    tens of ms to paint, every time the plot repaints."""

    def __init__(self, **kw):
        super().__init__(connect="finite", **kw)
        self._cuts: list = []                   # (time of each spike's first sample, fs, its samples)
        self._key = None

    def set_cuts(self, cuts: list, pen=None) -> None:
        """`cuts`: for each trial, (start s of each spike, sample rate, spikes × samples)."""
        self._cuts = [(np.asarray(t0, float), float(fs), np.asarray(Y, float)) for t0, fs, Y in cuts]
        if pen is not None:
            self.setPen(pen)
        self._key = None
        self._redisplay()

    def viewRangeChanged(self, *args):
        self._redisplay()

    def viewTransformChanged(self):
        super().viewTransformChanged()
        self._redisplay()

    def _redisplay(self) -> None:
        vb = self.getViewBox()
        if vb is None or not self._cuts:
            lo, hi, per_px = -np.inf, np.inf, 0.0
        else:
            (lo, hi), width = vb.viewRange()[0], max(vb.width(), 1.0)
            per_px = (hi - lo) / width          # s per pixel
            lo, hi = lo - (hi - lo) / 2, hi + (hi - lo) / 2       # half a view each side: a small pan needs no redo
        xs, ys, key, seen = [], [], [], []
        for t0, fs, Y in self._cuts:
            n = Y.shape[1]
            g = 1
            while g < n and g * 2 <= per_px * fs:         # samples per pixel, in powers of two: no shimmer
                g *= 2
            see = (t0 + n / fs >= lo) & (t0 <= hi)
            seen.append(see)
            key.append((g, see.tobytes()))
        if key == self._key:                              # the same spikes, as finely: nothing to redo
            return
        self._key = key
        for (t0, fs, Y), (g, _), see in zip(self._cuts, key, seen):
            t0, Y = t0[see], Y[see]
            if not len(t0):
                continue
            n = Y.shape[1]
            gap = np.full((len(t0), 1), np.nan)
            if g == 1:
                x = t0[:, None] + np.arange(n) / fs
            else:
                k = -(-n // g)
                pad = np.full((len(t0), k * g - n), np.nan)
                G = np.hstack([Y, pad]).reshape(len(t0), k, g)
                Y = np.stack([np.fmin.reduce(G, axis=2), np.fmax.reduce(G, axis=2)], axis=2).reshape(len(t0), 2 * k)
                x = t0[:, None] + np.repeat((np.arange(k) * g + min(g, n) / 2) / fs, 2)
            xs.append(np.hstack([x, gap]).ravel())
            ys.append(np.hstack([Y, gap]).ravel())
        self.setData(np.concatenate(xs) if xs else np.empty(0), np.concatenate(ys) if ys else np.empty(0))


def _cache(curve) -> None:
    """Keep a recorded curve's painting as a picture: the whole plot repaints for anything drawn
    over it (a fit, its text, a label), and those become a copy. A change of its data or of the
    zoom draws it again. The picture is the plot's size (×4 on a Retina screen), more than Qt's
    10 MB cache holds by default."""
    if QtGui.QPixmapCache.cacheLimit() < 256 * 1024:
        QtGui.QPixmapCache.setCacheLimit(256 * 1024)
    curve.setCacheMode(QtWidgets.QGraphicsItem.CacheMode.DeviceCoordinateCache)


class _QuickWide(pg.PlotCurveItem):
    """An OverlayCurve's line: while the view moves (a drag, the wheel, a resize) a pen wider
    than 1 is painted 1 wide, and at its own width once it has been still for a moment."""

    SETTLE_MS = 220

    def _shouldUseDrawLineSegments(self, pen):
        return pen.widthF() > 1.0 and pen.style() == QtCore.Qt.PenStyle.SolidLine and pen.isSolid()

    def moved(self) -> None:
        pen = self.opts.get("pen")
        if pen is None or pen.widthF() <= 1.0:
            return
        timer = getattr(self, "_settle", None)
        if timer is None:
            timer = self._settle = QtCore.QTimer(self)      # this item's: gone with it
            timer.setSingleShot(True)
            timer.setInterval(self.SETTLE_MS)
            timer.timeout.connect(self.update)
        timer.start()

    RASTER_ROWS = 12                   # this many trials or more: drawn as pixels (_raster), not lines

    def paint(self, p, opt, widget):
        pen = self.opts.get("pen")
        rows = getattr(self, "_rows", 0)
        # pixels for many trials, and for one see-through line wider than 1: pyqtgraph strokes that
        # as one outline (its fast segments would darken where they overlap), ~0.4 s an average
        if (self._exportOpts is False and pen is not None and rows
                and (rows >= self.RASTER_ROWS or (pen.widthF() > 1.0 and pen.color().alphaF() < 1.0))
                and self._raster(p, pen)):
            return
        timer = getattr(self, "_settle", None)
        if pen is None or timer is None or not timer.isActive() or pen.widthF() <= 1.0 or self._exportOpts is not False:
            return super().paint(p, opt, widget)
        thin = QtGui.QPen(pen)
        thin.setWidthF(1.0)
        self.opts["pen"] = thin
        try:
            super().paint(p, opt, widget)
        finally:
            self.opts["pen"] = pen


    def _raster(self, p, pen) -> bool:
        """Many trials as pixels: in each pixel column, a trial covers from its lowest to its
        highest sample there (joined to where it left the column before), and overlapping
        trials darken as see-through lines would (1 − (1 − a)ⁿ). Hundreds of trials take a few
        ms this way, where Qt took ~1 s to stroke them as lines. False: lines instead (zoomed
        in so far that there are fewer samples than pixels, or nothing to draw)."""
        x, y, rows = self.xData, self.yData, self._rows
        if x is None or y is None or not len(x) or len(x) % rows:
            return False
        tr = p.transform()
        if tr.m12() or tr.m21():
            return False
        dpr = float(p.device().devicePixelRatioF()) if hasattr(p.device(), "devicePixelRatioF") else 1.0
        clip = tr.mapRect(self.boundingRect()).intersected(QtCore.QRectF(p.viewport()))   # (logical pixels)
        if p.hasClipping() and not p.clipBoundingRect().isEmpty():
            clip = clip.intersected(tr.mapRect(p.clipBoundingRect()))
        if clip.width() < 2 or clip.height() < 2:
            return True
        left, top = math.floor(clip.left()), math.floor(clip.top())
        W, H = int(math.ceil(clip.width() * dpr)) + 1, int(math.ceil(clip.height() * dpr)) + 1
        L = len(x) // rows
        keep = L - 1 if getattr(self, "_ends_nan", True) else L   # (an overlay's rows each end in a NaN)
        xr = x[:keep]
        Y = y.reshape(rows, L)[:, :keep]
        col = np.floor(((xr * tr.m11() + tr.dx()) - left) * dpr).astype(np.int64)
        starts = np.flatnonzero(np.r_[True, col[1:] != col[:-1]])
        cols = col[starts]
        span = cols[-1] - cols[0] + 1 if len(cols) else 0
        if len(cols) < 2 or len(cols) < 0.2 * min(span, W):   # zoomed in to a few samples: lines look right
            return False
        gap = max(1, int(round(span / len(cols))))             # pixels from one sample's column to the next
        # (a Retina screen has 2 pixels to each point, and the traces are cut to about one sample a point)
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            Yp = (Y * tr.m22() + tr.dy() - top) * dpr
            lo = np.fmin.reduceat(Yp, starts, axis=1)
            hi = np.fmax.reduceat(Yp, starts, axis=1)
            last = Yp[:, np.r_[starts[1:] - 1, Yp.shape[1] - 1]]
            prev = np.c_[np.full(rows, np.nan), last[:, :-1]]  # joined to where it left the column before
            lo, hi = np.fmin(lo, prev), np.fmax(hi, prev)
        t = max(1.0, pen.widthF() * (dpr if pen.isCosmetic() else 1.0))
        lo = np.floor(lo - (t - 1) / 2)
        hi = np.floor(hi + (t - 1) / 2)
        ok = np.isfinite(lo) & np.isfinite(hi) & (hi >= 0) & (lo < H) & (cols >= 0)[None, :] & (cols < W)[None, :]
        if not ok.any():
            return True
        cc = np.broadcast_to(cols, lo.shape)[ok]
        lo_, hi_ = np.clip(lo[ok], 0, H - 1).astype(np.int64), np.clip(hi[ok], 0, H - 1).astype(np.int64)
        size = (H + 1) * W                                     # +1 where a run starts, −1 below where it ends
        diff = np.bincount(lo_ * W + cc, minlength=size) - np.bincount((hi_ + 1) * W + cc, minlength=size)
        n = np.cumsum(diff.reshape(H + 1, W), axis=0, dtype=np.int32)[:H]
        for k in range(1, max(int(round(t)), gap)):           # across to the next column, and a thick pen's width
            n[:, k:] = np.maximum(n[:, k:], n[:, :-k])
        c = pen.color()
        a = c.alphaF()
        k = np.arange(rows + 1)                                # how covered n trials leave a pixel, looked up
        cover = 1.0 - (1.0 - a) ** k if a < 1 else (k > 0).astype(float)
        lut = np.round(np.outer(cover, [c.blue(), c.green(), c.red(), 255])).astype(np.uint8)   # premultiplied BGRA
        img = np.ascontiguousarray(lut[np.minimum(n, rows)])
        q = QtGui.QImage(img.data, W, H, 4 * W, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        q.setDevicePixelRatio(dpr)
        p.save()
        p.resetTransform()
        p.drawImage(QtCore.QPointF(left, top), q)
        p.restore()
        return True


class OverlayCurve(TraceCurve):
    """Many traces sampled at the same rate, all starting at time 0 (the rows of
    Y; shorter ones padded with NaN), drawn on top of each other as one item and
    grouped together like TraceCurve, so hundreds of trials stay quick to zoom."""

    def set_traces(self, Y: np.ndarray, fs: float) -> None:
        self._Y, self._fs = np.asarray(Y, float), float(fs)
        if not isinstance(self.curve, _QuickWide):
            # A pen wider than 1 is slow to paint: ~10x a plain line, and 1000x (tens of seconds
            # for 50 trials) if it's also see-through, where pyqtgraph strokes all of it as one
            # outline. So: always as separate segments, and thin while the view is moving.
            self.curve.__class__ = _QuickWide
            _cache(self.curve)
        self._x = None
        self._key = None
        self._redisplay()

    def viewRangeChanged(self, vb=None, ranges=None, changed=None):
        super().viewRangeChanged(vb, ranges, changed)
        if isinstance(self.curve, _QuickWide):
            self.curve.moved()

    def getOriginalDataset(self):
        Y = getattr(self, "_Y", np.empty((0, 0)))
        if getattr(self, "_x", None) is None:           # (asked for at every move of the view)
            self._x = np.arange(Y.shape[1]) / getattr(self, "_fs", 1.0)
        return self._x, Y

    def dataBounds(self, ax, frac=1.0, orthoRange=None):
        Y = getattr(self, "_Y", None)
        if Y is None or not Y.size:
            return None, None
        if ax == 0:
            return 0.0, (Y.shape[1] - 1) / self._fs
        if orthoRange is not None:
            i0, i1 = (int(np.clip(v * self._fs, 0, Y.shape[1])) for v in orthoRange)
            Y = Y[:, i0:max(i1, i0 + 1)]
        with np.errstate(all="ignore"):
            return float(np.nanmin(Y)), float(np.nanmax(Y))

    def _redisplay(self) -> None:
        Y = getattr(self, "_Y", None)
        vb = self.getViewBox()
        if Y is None or not Y.size or vb is None:
            pg.PlotDataItem.setData(self, np.empty(0), np.empty(0))
            return
        rows, N = Y.shape
        fs = self._fs
        lo, hi = vb.viewRange()[0]
        i0, i1 = (int(np.clip(v * fs, 0, N)) for v in (lo, hi))
        visible = max(1, i1 - i0)
        width = max(1.0, vb.width())
        ds = 1 if visible <= width else 2 ** int(np.ceil(np.log2(visible / width)))
        a = max(0, i0 - ds)
        a -= a % ds                                     # groups start on multiples of ds
        n = (min(N, i1 + ds) - a) // ds
        key = (ds, a, n, self.mode, rows)
        if key == getattr(self, "_key", None):
            return
        self._key = key
        if n <= 0:
            pg.PlotDataItem.setData(self, np.empty(0), np.empty(0))
            return
        trial = Y[:, a:a + n * ds].reshape(rows, n, ds)
        start = (a + np.arange(n) * ds) / fs
        # shorter trials are padded with NaN: all-NaN groups are expected, not a problem
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            if ds == 1:
                xs, ys = start, trial[:, :, 0]
            elif self.mode == "peak":
                xs = np.repeat(start, 2)
                ys = np.stack([np.nanmin(trial, 2), np.nanmax(trial, 2)], 2).reshape(rows, 2 * n)
            else:
                xs, ys = start + (ds - 1) / 2 / fs, np.nanmean(trial, 2)
        # one row after another, each ended by a NaN so they aren't joined up
        xs = np.tile(np.append(xs, xs[-1]), rows)
        ys = np.column_stack([ys, np.full(rows, np.nan)]).ravel()
        self.curve._rows = rows                         # (many: drawn as pixels, _QuickWide._raster)
        pg.PlotDataItem.setData(self, xs, ys, connect="finite")


def light_grid(p: pg.PlotItem) -> None:
    """Grid lines at the major and middle ticks only. pyqtgraph also draws one at every
    minor tick, and redrawing those see-through lines was most of a live screen
    update's time (21 ms a frame at 20 kHz, 7.6 ms without them).

    The lines are also drawn solid, in the color the see-through line would have shown
    over the background: blending see-through lines the height and width of every plot
    was still most of the painting while acquiring (~75%), enough with a few channels
    that zooming and buttons lagged. They look the same.

    Solid lines would hide the trace wherever they cross it (pyqtgraph paints the grid
    with the axes, above the data), so the axes go behind the plot's area: the grid is
    drawn under the traces, as a see-through one looked."""
    for name in ("bottom", "left", "top", "right"):
        ax = p.getAxis(name)
        ax.setZValue(p.vb.zValue() - 1)          # (the view has no fill: the grid still shows)
        if name in ("bottom", "left"):
            ax.setStyle(maxTickLevel=1)
            ax.generateDrawSpecs = _solid_ticks(ax, ax.generateDrawSpecs)


def _solid_ticks(ax: pg.AxisItem, generate):
    def specs(painter):
        out = generate(painter)
        if out is None or ax.grid is False or ax.scene() is None or not ax.scene().views():
            return out
        axis_spec, tick_specs, text_specs = out
        bg = ax.scene().views()[0].backgroundBrush().color()
        solid = {}
        ticks = []
        for pen, p1, p2 in tick_specs:
            c = pen.color()
            key = c.rgba()
            if key not in solid:
                a = c.alphaF()
                pen = QtGui.QPen(pen)
                pen.setColor(QtGui.QColor.fromRgbF(c.redF() * a + bg.redF() * (1 - a),
                                                   c.greenF() * a + bg.greenF() * (1 - a),
                                                   c.blueF() * a + bg.blueF() * (1 - a)))
                solid[key] = pen
            ticks.append((solid[key], p1, p2))
        return axis_spec, ticks, text_specs
    return specs


def fit_title(p: pg.PlotItem) -> None:
    """Shorten the plot's title with … to the width there is, the whole of it as a tooltip.
    pyqtgraph makes a plot at least as wide as its title, so a long title widened the plot
    past its chart's edge, cutting off the right of the plot."""
    lab = p.titleLabel
    set_text, place = lab.setText, lab.resizeEvent
    lab._shown, lab._fitting = None, False

    def no_min_width() -> None:
        h = lab.itemRect().height()
        lab.setMinimumWidth(0)
        lab.setMinimumHeight(h)
        lab._sizeHint = {QtCore.Qt.SizeHint.MinimumSize: (0, h), QtCore.Qt.SizeHint.PreferredSize: (0, h),
                         QtCore.Qt.SizeHint.MaximumSize: (-1, -1), QtCore.Qt.SizeHint.MinimumDescent: (0, 0)}
        lab.updateGeometry()

    def new_text(text, **args) -> None:
        lab._shown = None                          # the whole text is up: shorten it again
        set_text(text, **args)

    def resized(ev) -> None:
        if not lab._fitting and lab.width() > 0:
            full = lab.text
            shown = QtGui.QFontMetricsF(lab.item.font()).elidedText(
                full, QtCore.Qt.TextElideMode.ElideRight, lab.width() - 8)
            if shown != lab._shown:
                lab._fitting = True
                set_text(shown)
                lab.text, lab._fitting, lab._shown = full, False, shown
                lab.setToolTip(full if shown != full else "")
        place(ev)
    lab.updateMin, lab.setText, lab.resizeEvent = no_min_width, new_text, resized
    no_min_width()


class RoomyAxis(pg.AxisItem):
    """A y axis whose numbered ticks stay at least a line apart: on a short plot
    pyqtgraph always numbers at least two intervals, and the numbers ran into each other."""

    def tickSpacing(self, minVal, maxVal, size):
        levels = super().tickSpacing(minVal, maxVal, size)
        if not levels or size <= 0 or maxVal == minVal:
            return levels
        room = QtGui.QFontMetricsF(self.style["tickFont"] or QtGui.QFont()).ascent() + 2   # digits: no descenders
        per_px = abs(maxVal - minVal) / size
        major, offset = levels[0]
        while major / per_px < room:                  # the next of 1, 2, 5, 10, 20, 50...
            ten = 10.0 ** np.floor(np.log10(major) + 1e-9)
            major = float(next(m * ten for m in (2, 5, 10) if m * ten > major * 1.0001))
        return [(major, offset)] + [lv for lv in levels[1:] if lv[0] < major]


class ClickToScrollPlot(pg.PlotWidget):
    """The wheel scrolls whatever the plot sits in (the whiteboard) until its chart is
    picked, by a click anywhere on the chart; then it zooms and pans the plot."""

    def _chart_picked(self) -> bool:
        w = self.parentWidget()
        while w is not None:
            if hasattr(w, "board") and hasattr(w, "picked"):      # the chart's frame on the board
                return bool(w.picked)
            w = w.parentWidget()
        return True                                               # not on a board: always

    def wheelEvent(self, ev):
        if self._chart_picked():
            super().wheelEvent(ev)
        else:
            ev.ignore()


def plot_widget(**kw) -> pg.PlotWidget:
    """A pg.PlotWidget with the app's wheel rules, a light grid, a title that fits and y
    numbers that don't overlap. On the board the wheel needs the chart picked first."""
    kw.setdefault("axisItems", {"left": RoomyAxis("left")})
    pw = ClickToScrollPlot(viewBox=WheelViewBox(), **kw)
    light_grid(pw.getPlotItem())
    fit_title(pw.getPlotItem())
    return pw


class _FollowerViewBox(pg.ViewBox):
    """An extra y axis's view: it shares the plot's time axis, and leaves the mouse to
    the plot, except on its own axis, where the wheel and dragging scale just it."""

    def wheelEvent(self, ev, axis=None):
        if axis == 1:
            super().wheelEvent(ev, axis=1)
            ev.accept()
        else:
            ev.ignore()

    def mouseDragEvent(self, ev, axis=None):
        if (axis is None and self.on_draw is not None and ev.button() == QtCore.Qt.MouseButton.LeftButton
                and not ev.modifiers() & (ZOOM_MODS | QtCore.Qt.KeyboardModifier.ShiftModifier)):
            ev.accept()                         # draw around points (Measure, on the 2-D charts)
            if ev.isStart():
                at = self.mapToView(ev.buttonDownPos(ev.button()))
                self._drawn = [(at.x(), at.y())]
            at = self.mapToView(ev.pos())
            self._drawn.append((at.x(), at.y()))
            self.on_draw(list(self._drawn), ev.isFinish())
            return
        if axis == 1:
            super().mouseDragEvent(ev, axis=1)
        else:
            ev.ignore()

    def mouseClickEvent(self, ev):
        ev.ignore()


def _si(unit: str) -> bool:
    """Time alone gets pyqtgraph's prefixes (ms); a channel's unit shows as its strip sets it."""
    return unit == "s"


class MultiAxis:
    """Overlaid traces on one plot, each with its own y axis by default.

    The first trace uses the plot's own (left) axis; each other one gets a view and an
    axis on the right, in its color. Every trace starts fitted to the plot's height, so
    they overlay as closely as they can. The wheel (Cmd) or a drag on the plot scales
    them all together; on a trace's own axis, it scales just that trace.
    With separate=False they all share the left axis.
    """

    def __init__(self, plot: pg.PlotItem, separate: bool = True):
        self.plot = plot
        self.separate = separate
        self.views: list[pg.ViewBox] = []     # one per trace (the first is the plot's own)
        self.axes: list[pg.AxisItem] = []     # the extra (right) axes
        self.items: list = []
        self._added: list = []                # items this put in the plot (not ones already there)
        self._labels: list = []               # (axis, name, unit, color) to restore after a restyle
        self._timer: QtCore.QTimer | None = None
        self._auto = True
        self._prev = self._last = tuple(plot.vb.viewRange()[1])
        plot.vb.sigResized.connect(self._sync_geometry)
        plot.vb.sigYRangeChanged.connect(self._main_y_changed)
        plot.vb.sigRangeChangedManually.connect(self._main_zoomed)

    def add(self, item, name: str, unit: str, color) -> pg.ViewBox:
        p = self.plot
        if not self.items or not self.separate:
            if item.getViewBox() is not p.vb:
                p.addItem(item)
                self._added.append(item)
            vb = p.vb
            if not self.items:
                self._label(p.getAxis("left"), name if self.separate else "", unit, color if self.separate else None)
        else:
            vb = _FollowerViewBox()
            vb.setZValue(p.vb.zValue() - 1)                   # under the plot, which takes the mouse
            p.scene().addItem(vb)
            vb.setXLink(p.vb)
            vb.addItem(item)
            vb.enableAutoRange(axis="y", enable=self._auto)
            ax = pg.AxisItem("right")
            ax.linkToView(vb)
            self._label(ax, name, unit, color)
            p.layout.addItem(ax, 2, 3 + len(self.axes))
            self.axes.append(ax)
            self._sync_geometry()
            # the layout settles after this (the new axis may not change the plot's size, so no
            # resize signal comes): place it again once it has
            if self._timer is None:
                self._timer = QtCore.QTimer(interval=0, singleShot=True, timeout=self._sync_geometry)
            self._timer.start()
        self.views.append(vb)
        self.items.append(item)
        return vb

    def _extras(self) -> list[pg.ViewBox]:
        """The extra views (not the plot's own), once each."""
        return [vb for vb in self.views if vb is not self.plot.vb]

    def recolor(self) -> None:
        """Put the axes' colors and labels back (after a theme restyled the plot)."""
        for args in list(self._labels):
            self._label(*args, keep=False)

    def _label(self, ax: pg.AxisItem, name: str, unit: str, color, keep: bool = True) -> None:
        if keep:
            self._labels.append((ax, name, unit, color))
        kw = {"color": pg.mkColor(color).name()} if color is not None else {}
        if _si(unit):
            ax.setLabel(name, units=unit, **kw)
        else:
            ax.setLabel(f"{name} ({unit})" if unit else name, **kw)
        ax.enableAutoSIPrefix(_si(unit))
        if color is not None:
            ax.setPen(pg.mkPen(color))
            ax.setTextPen(pg.mkPen(color))

    def clear(self) -> None:
        p = self.plot
        for item, vb in zip(self.items, self.views):
            if vb is not p.vb:
                vb.removeItem(item)
            elif item in self._added:
                p.removeItem(item)
        for vb in self.views:
            if vb is not p.vb and vb.scene() is not None:
                vb.scene().removeItem(vb)
        for ax in self.axes:
            p.layout.removeItem(ax)
            if ax.scene() is not None:
                ax.scene().removeItem(ax)
        self.views, self.axes, self.items, self._added, self._labels = [], [], [], [], []

    def disconnect(self) -> None:
        self.clear()
        vb = self.plot.vb
        for sig, slot in ((vb.sigResized, self._sync_geometry), (vb.sigYRangeChanged, self._main_y_changed),
                          (vb.sigRangeChangedManually, self._main_zoomed)):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    def set_auto(self, on: bool) -> None:
        """Keep every extra trace fitted to the height as its data changes (or not)."""
        self._auto = bool(on)
        for vb in self._extras():
            vb.enableAutoRange(axis="y", enable=self._auto)

    def fit(self) -> None:
        """Fit every extra trace to the plot's height now (the plot's own trace is the
        host's: it may be auto-scaled or not)."""
        for vb in self._extras():
            vb.enableAutoRange(axis="y", enable=True)
            vb.updateAutoRange()
            vb.enableAutoRange(axis="y", enable=self._auto)

    def _sync_geometry(self, *_) -> None:
        """Put every extra view exactly over the plot's, so the same time is in the same place."""
        main = self.plot.vb
        r = QtCore.QRectF(main.scenePos(), main.size())   # not sceneBoundingRect: that adds the pen
        for vb in self._extras():
            vb.setGeometry(r)
            vb.linkedViewChanged(main, vb.XAxis)
        # a trace thins its samples to its view's width: redo it now the view has its real size
        for item, vb in zip(self.items, self.views):
            if vb is not main and hasattr(item, "refresh"):
                item.refresh()

    def _main_y_changed(self, _vb, rng) -> None:
        self._prev, self._last = self._last, tuple(rng)

    def _main_zoomed(self, mask) -> None:
        """The plot was zoomed or dragged in y: do the same to every extra trace,
        relative to its own range, so they stay overlaid."""
        if len(mask) > 1 and not mask[1]:
            return
        (a0, b0), (a1, b1) = self._prev, self._last
        if b0 == a0 or (a0, b0) == (a1, b1):
            return
        for vb in self._extras():
            lo, hi = vb.viewRange()[1]
            k = (hi - lo) / (b0 - a0)
            vb.enableAutoRange(axis="y", enable=False)
            vb.setYRange(lo + (a1 - a0) * k, lo + (b1 - a0) * k, padding=0)


def _natural_width(ax: pg.AxisItem) -> float:
    """The width a left/right axis would take by itself (pyqtgraph's own rule)."""
    if not ax.isVisible():
        return 0.0
    s = ax.style
    w = (ax.textWidth if s["autoExpandTextSpace"] else s["tickTextWidth"]) if s["showValues"] else 0
    w += s["tickTextOffset"][0] if s["showValues"] else 0
    w += max(0, s["tickLength"])
    if ax.label.isVisible():
        w += ax.label.boundingRect().height() * 0.8
    return w


class AxisGroup:
    """Vertically stacked plots whose left axes stay the same width (the widest one needs),
    so their plotting areas line up and the same time is at the same x in each."""

    def __init__(self, side: str = "left"):
        self.side = side
        self.axes: list[pg.AxisItem] = []

    def set_plots(self, plots) -> None:
        """Group exactly these plots (PlotItems or PlotWidgets)."""
        for ax in self.axes:
            if pg.Qt.isQObjectAlive(ax) and getattr(ax, "_group", None) is self:
                ax._group = None
        self.axes = []
        for p in plots:
            item = p.getPlotItem() if hasattr(p, "getPlotItem") else p
            ax = item.getAxis(self.side)
            ax._group = self
            if not getattr(ax, "_grouped", False):            # once per axis: route its resizing here
                own = ax._updateWidth

                def update(ax=ax, own=own):
                    g = getattr(ax, "_group", None)
                    if g is None:
                        own()
                    else:
                        g.update()
                ax._updateWidth = update
                ax._grouped = True
            self.axes.append(ax)
        self.update()

    def update(self) -> None:
        self.axes = [ax for ax in self.axes if pg.Qt.isQObjectAlive(ax)]
        if not self.axes:
            return
        w = max(_natural_width(ax) for ax in self.axes)
        for ax in self.axes:
            if ax.fixedWidth is None:
                ax.setMinimumWidth(w)
                ax.setMaximumWidth(w)
                ax.picture = None


class PlotButtons(QtCore.QObject):
    """Buttons that show while the mouse is over a plot: + and − zoom and the arrows move, by
    each axis. Each click is a step, and holding one repeats it."""
    ZOOM, STEP = 0.8, 0.2

    def __init__(self, pw: pg.PlotWidget):
        super().__init__(pw)
        self.pw, self.vb = pw, pw.getPlotItem().vb
        self.y = self._group(((0, 0, "+", "Zoom in on the y axis", lambda: self.zoom(1, self.ZOOM)),
                              (0, 1, "−", "Zoom out on the y axis", lambda: self.zoom(1, 1 / self.ZOOM)),
                              (1, 0, "▲", "Move up", lambda: self.move(1, 1)),
                              (1, 1, "▼", "Move down", lambda: self.move(1, -1))))
        self.x = self._group(((0, 0, "+", "Zoom in on the x axis", lambda: self.zoom(0, self.ZOOM)),
                              (0, 1, "−", "Zoom out on the x axis", lambda: self.zoom(0, 1 / self.ZOOM)),
                              (0, 2, "◀", "Move left", lambda: self.move(0, -1)),
                              (0, 3, "▶", "Move right", lambda: self.move(0, 1))))
        pw.installEventFilter(self)

    def _group(self, buttons) -> QtWidgets.QWidget:
        box = QtWidgets.QWidget(self.pw)
        grid = QtWidgets.QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        for row, col, text, tip, act in buttons:
            b = QtWidgets.QToolButton(text=text)
            b.setToolTip(tip)
            b.setFixedSize(22, 22)
            b.setAutoRepeat(True)
            b.setStyleSheet("QToolButton { background: rgba(47, 51, 58, 225); color: #e6e8eb; "
                            "border: 1px solid #5a6069; border-radius: 4px; padding: 0; }")
            b.clicked.connect(act)
            grid.addWidget(b, row, col)
        box.adjustSize()
        box.hide()
        return box

    def zoom(self, axis: int, by: float) -> None:
        lo, hi = self.vb.viewRange()[axis]
        mid, half = (lo + hi) / 2, (hi - lo) / 2 * by
        (self.vb.setXRange, self.vb.setYRange)[axis](mid - half, mid + half, padding=0)

    def move(self, axis: int, way: int) -> None:
        lo, hi = self.vb.viewRange()[axis]
        step = (hi - lo) * self.STEP * way * (-1 if axis == 1 and self.vb.yInverted() else 1)
        (self.vb.setXRange, self.vb.setYRange)[axis](lo + step, hi + step, padding=0)

    def place(self) -> None:
        area = self.pw.mapFromScene(self.vb.sceneBoundingRect()).boundingRect()
        self.y.move(area.left() + 6, area.top() + 6)
        self.x.move(area.right() - self.x.width() - 6, area.bottom() - self.x.height() - 6)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind == QtCore.QEvent.Type.Enter:
            self.place()
            self.y.show()
            self.x.show()
        elif kind == QtCore.QEvent.Type.Leave:
            self.y.hide()
            self.x.hide()
        elif kind == QtCore.QEvent.Type.Resize:
            self.place()
        return False


def add_buttons(pw: pg.PlotWidget) -> None:
    """Give a plot its PlotButtons, once."""
    if getattr(pw, "buttons", None) is None:
        pw.buttons = PlotButtons(pw)
