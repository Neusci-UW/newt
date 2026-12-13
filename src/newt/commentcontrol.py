"""The main window's comments: typing them while recording, the Comments panel (edit,
delete, add at a time), and their marks on the plots."""
from __future__ import annotations

import bisect
from operator import itemgetter
from pathlib import Path

import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import trialfile
from .analysis import _TRIAL_NOTE
from . import theme
from .comments import CommentPopup
from .mainparts import LIVE, REVIEW

_time = itemgetter(0)


class CommentLines(pg.GraphicsObject):
    """Every comment's dashed line on one plot, and on the top plot their labels, as one item
    that draws only those in view. (A line item each was moved again every frame while the
    view scrolled: every comment's, on every plot, in view or not.)"""

    PAD = 4                                     # label to line, px (as a line's own label sat)

    def __init__(self, marks, labelled: bool, color: str):
        super().__init__()
        self.marks = marks                      # f() → the window's [(t, label, height)], in time order
        self.labelled = labelled
        self.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
        self.set_color(color)

    def set_color(self, color: str) -> None:
        self.pen = pg.mkPen(color, style=QtCore.Qt.PenStyle.DashLine)
        self.pen.setCosmetic(True)
        self.color = QtGui.QColor(color)
        self.update()

    def boundingRect(self):
        vb = self.getViewBox()
        return vb.viewRect() if vb is not None else QtCore.QRectF()

    def shape(self):
        return QtGui.QPainterPath()             # nothing to click or hover: the plot under it gets those

    def viewRangeChanged(self):
        self.prepareGeometryChange()

    def viewTransformChanged(self):
        self.prepareGeometryChange()

    def paint(self, p, *args):
        vb, marks = self.getViewBox(), self.marks()
        if vb is None or not marks:
            return
        (x0, x1), (y0, y1) = vb.viewRange()
        shown = marks[bisect.bisect_left(marks, x0, key=_time):bisect.bisect_right(marks, x1, key=_time)]
        if not shown:
            return
        tr = p.transform()
        p.save()
        p.resetTransform()                      # in pixels: dashes and text keep their size
        top, bottom = tr.map(QtCore.QPointF(x0, y1)).y(), tr.map(QtCore.QPointF(x0, y0)).y()
        xs = [tr.map(QtCore.QPointF(m[0], y0)).x() for m in shown]
        p.setPen(self.pen)
        p.drawLines([QtCore.QLineF(x, top, x, bottom) for x in xs])
        if self.labelled:
            p.setFont(QtWidgets.QApplication.font())
            p.setPen(self.color)
            fm = p.fontMetrics()
            mid = (tr.map(QtCore.QPointF(x0, y0)).x() + tr.map(QtCore.QPointF(x1, y0)).x()) / 2
            lift = (fm.ascent() - fm.descent()) / 2
            for x, (_, text, h) in zip(xs, shown):
                # beside the line, on the side with room: right of it in the left half of the view
                left = x + self.PAD if x < mid else x - self.PAD - fm.horizontalAdvance(text)
                p.drawText(QtCore.QPointF(left, bottom + (top - bottom) * h + lift), text)
        p.restore()


class CommentsMixin:
    def _add_comment(self):
        text = self.comment_edit.text().strip()
        if not text or not self.recorder.recording:
            return
        self._log_comment(text)
        c = self.recorder.last_comment
        if c is not None:
            self._comment_step(("remove", self.recorder.path, dict(c)), ("insert", self.recorder.path, dict(c)))
        self.comment_edit.clear()
        if self.comment_pop.isVisible():
            self.comment_pop.hide()

    def _log_comment(self, text: str) -> None:
        self.recorder.last_comment = None
        t = self.recorder.add_comment(text)      # saved to the block straight away
        self._add_marker(t + self._t_shift - self._axis_zero, text)
        c = self.recorder.last_comment
        if c is not None and self._comment_block() == self.recorder.path == self._shown_block:
            # one row more: a stimulus logs one with each send, and reading every comment of a
            # long block again each time would hold up the GUI more the longer it records
            self._shown_comments.append(c)
            self.comments_panel.append_comment(c["t"], c["text"])
            self.btn_comments.setText(f"Comments ({len(self._shown_comments)})")
        else:
            self.refresh_comments(redraw_markers=False)

    def _set_comment_box(self, recording: bool):
        self.comment_edit.setEnabled(recording)
        if not recording and hasattr(self, "comment_pop"):
            self.comment_pop.hide()
        self.comment_edit.setPlaceholderText("Press Enter to add comment" if recording
                                             else "Press Record to add comments")

    def _focus_comment(self):
        """C while recording: the comment box, over the top left of the plots."""
        if self.mode == LIVE and self.comment_edit.isEnabled():
            self.comment_pop.adjustSize()
            self.comment_pop.move(self.plot_area.mapToGlobal(QtCore.QPoint(16, 8)))
            self.comment_pop.show()
            self.comment_edit.setFocus()
            self.comment_edit.selectAll()

    # -- comments panel ----------------------------------------------------
    def _toggle_comments(self, on: bool):
        self.comments_panel.setVisible(on)
        self.settings.setValue("comments_open", on)

    def _comment_block(self) -> Path | None:
        """The block whose comments the panel shows: the reviewed block in review;
        in live, the block being recorded, else the last one recorded."""
        if self.mode == REVIEW:
            i = self.block_combo.currentIndex()
            return self.review_blocks[i] if 0 <= i < len(self.review_blocks) else None
        if self.recorder.recording:
            return self.recorder.path
        return self.blocks[-1] if self.blocks else None

    def _read_block_comments(self, block: Path) -> list[dict]:
        if self.recorder.recording and block == self.recorder.path:
            return self.recorder.get_comments()
        try:
            return trialfile.read_comments(block)
        except Exception:
            return []

    def refresh_comments(self, redraw_markers: bool = True) -> None:
        """Reload the panel (and the comment lines on the plots) from the block file."""
        block = self._comment_block()
        self._shown_block = block
        self._shown_comments = self._read_block_comments(block) if block else []
        self.comments_panel.set_comments(f"Comments · {block.stem}" if block else "Comments",
                                         [(c["t"], c["text"]) for c in self._shown_comments],
                                         editable=block is not None)
        self.btn_comments.setText(f"Comments ({len(self._shown_comments)})")
        if redraw_markers:
            self._redraw_comment_markers()

    def _redraw_comment_markers(self):
        self._clear_markers()
        if self.mode == REVIEW:
            offset = 0.0
        elif (self._block_on_screen and self.recorder.path is not None
              and self._comment_block() == self.recorder.path):
            offset = self.recorder.block_start + self._t_shift - self._axis_zero
        else:
            return                               # that block isn't on screen
        spans = self._stim_spans() if self.mode == REVIEW else []
        for c in self._shown_comments:
            text = c["text"]
            if any(a <= c["t"] <= b for a, b in spans) and not text.startswith("Stim: "):
                text = "Stim: " + text           # an older file's stimulus note, saved without "Stim: "
            self._add_marker(c["t"] + offset, text)

    def _stim_spans(self) -> list[tuple[float, float]]:
        """The reviewed block's stimuli, (start, end) in s, from what the file says was sent."""
        out = []
        for s in (getattr(self, "review_block", None) or {}).get("stimuli", []) or []:
            try:
                dur = sum(float(p.get("dur") or 0) for p in s["settings"].get("parts", [])) / 1000.0
                out.append((float(s["t"]) - 1e-6, float(s["t"]) + dur + 1e-6))
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
        return out

    def _save_comments(self, comments: list[dict], block: Path | None = None) -> None:
        block = block or self._comment_block()
        if block is None:
            return
        try:
            if self.recorder.recording and block == self.recorder.path:
                self.recorder.set_comments(comments)
            else:
                trialfile.write_comments(block, comments)
        except Exception as e:
            self._channel_message(f"Couldn't save the comment change in {block.name} "
                                  f"(read-only or open elsewhere?): {e}")
        if self.mode == REVIEW:
            self._review_mat_stale = True
        elif self.session_saved:
            self._live_comments_dirty = True
        self.refresh_comments()

    def edit_comment(self, row: int, text: str) -> None:
        comments = [dict(c) for c in self._shown_comments]
        if 0 <= row < len(comments) and text.strip() and text.strip() != comments[row]["text"]:
            old, block = dict(comments[row]), self._comment_block()
            comments[row]["text"] = text.strip()
            self._save_comments(comments)
            self._comment_step(("insert", block, old), ("insert", block, comments[row]), replace=True)

    def delete_comment(self, row: int) -> None:
        if 0 <= row < len(self._shown_comments):
            gone, block = dict(self._shown_comments[row]), self._comment_block()
            self._save_comments([c for i, c in enumerate(self._shown_comments) if i != row])
            self._comment_step(("insert", block, gone), ("remove", block, gone))

    # -- undo (Acquisition's: undo.py) ----------------------------------------
    # A step is one comment added, changed or taken away, not the block's list as it was: a stimulus
    # logs a comment with each send, and those logged since must stay.
    def _comment_step(self, before: tuple, after: tuple, replace: bool = False) -> None:
        h = getattr(self, "undo_acq", None)
        if h is not None:
            h.push("acq.comments", (*before, replace), (*after, replace))

    def put_comment(self, op: tuple) -> bool:
        """Undo or Redo of a comment: ("insert" | "remove", block, comment, replace). Insert puts the
        comment back (replace: in place of the one at its time, its text changed); remove takes away
        the one at its time with its text."""
        what, block, c, replace = op
        if block is None:
            return False
        comments = [dict(x) for x in self._read_block_comments(block)]
        at = [i for i, x in enumerate(comments) if x["t"] == c["t"] and (replace or x["text"] == c["text"])]
        if what == "remove":
            comments = [x for i, x in enumerate(comments) if i not in at[:1]]
        elif at and replace:
            comments[at[0]] = dict(c)
        else:
            comments = sorted(comments + [dict(c)], key=lambda x: x["t"])
        self._save_comments(comments, block)
        return True

    def add_comment_at(self, t: float, text: str) -> None:
        """Add a comment at time t (s from the block's start), e.g. from a double-click in review."""
        if not text.strip() or self._comment_block() is None:
            return
        fs = (self.review_block or {}).get("sample_rate") if self.mode == REVIEW else self.backend.actual_rate
        fs = fs or self.cfg.sample_rate
        c, block = {"t": float(t), "sample_index": int(round(t * fs)), "text": text.strip()}, self._comment_block()
        self._save_comments(self._shown_comments + [c])
        self._comment_step(("remove", block, c), ("insert", block, c))

    def jump_to(self, t: float) -> None:
        """Centere the review plots on a comment."""
        if self.mode != REVIEW or not self.plots:
            return
        win = self.window_box.value()
        start = max(0.0, t - win / 2)
        self.plots[0].setXRange(start, start + win, padding=0)

    def _plot_clicked(self, pw, ev):
        if self.mode != REVIEW or not ev.double() or self.review_block is None \
                or getattr(self, "_showing_average", None):     # an average isn't a file to comment
            return
        vb = pw.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        t = min(max(0.0, vb.mapSceneToView(ev.scenePos()).x()), self.review_block["duration_s"])
        self._popup = CommentPopup(self, t)
        self._popup.submitted.connect(self.add_comment_at)
        self._popup.show_at(QtGui.QCursor.pos())

    def _add_marker(self, t: float, text: str):
        # Stagger labels over three heights so nearby comments don't print on top of each
        # other, and keep them short on the plot (the Comments list has the full text).
        self._marker_count = getattr(self, "_marker_count", 0) + 1
        label_y = 0.92 - 0.09 * ((self._marker_count - 1) % 3)
        # a stimulus's own note (one with each send) keeps its line but prints no label
        if text.startswith("Stim: ") or _TRIAL_NOTE.match(text):
            short = ""
        else:
            short = text if len(text) <= 32 else text[:31].rstrip() + "…"
        bisect.insort(self.markers, (t, short, label_y), key=_time)
        self._marks_changed()

    def _comment_lines(self) -> list[CommentLines]:
        """Each plot's CommentLines, made the first time a plot needs one."""
        out = []
        mc = theme.THEMES[self.plot_mode].marker
        for i, p in enumerate(getattr(self, "plots", [])):
            item = getattr(p, "_comment_lines", None)
            if item is None:
                item = p._comment_lines = CommentLines(lambda: self.markers, i == 0, mc)
                p.addItem(item, ignoreBounds=True)   # (no say in the y range)
            item.labelled = i == 0
            out.append(item)
        return out

    def _marks_changed(self) -> None:
        """self.markers changed: drawn again."""
        for item in self._comment_lines():
            item.update()

    def _clear_markers(self):
        self._marker_count = 0
        self.markers = []
        if getattr(self, "plots", None):
            self._marks_changed()
