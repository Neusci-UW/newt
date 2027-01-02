"""The Figure Canvas: a page to lay figures out on, as for a lab report or a poster. Figures
come from Single Plot (Send to Canvas). Drag a figure to move it; picked, a corner resizes it in
the same shape and a side's middle moves that side alone. Its text and lines stay the pt they are
at any size, so every figure's labels print alike; its place and size can be typed in the rail.
Students label the panels themselves with text boxes (automatic panel letters are off): a label
dropped on a figure's top left corner catches on it (a dot shows it) and moves with it.

A figure dragged catches where its sides, its middle or its plot's sides line up with another
figure's, an artboard's or the page's margins, a line showing which (Alt: free). Align lines up
the figures picked or spaces them evenly; Arrange puts them in a grid, makes them and their plots
the same size, duplicates them or brings them to the front. The arrow keys move what's picked
1 mm (Shift 10, Alt 0.1). Drawings are caught by their lines and reshaped by their ends or
corners (Shift: level, upright, square). Every change can be undone (Edit › Undo, ⌘/Ctrl Z, in
step with the rest of Analysis: undo.py), DataPad numbers apart: linked figures always show the
table as it is.

The figures are drawn one at a time between what the mouse and keys ask for (draw_soon), only
when they changed or a zoom needs more pixels of them, so the window never waits on them.

A chart's figure keeps the lines it was sent with (the chart's own "Keep its Canvas figures up
to date" makes it again as the chart changes); a figure of DataPad columns follows the table.
To change one, Open its chart (or double-click it): the chart opens in Single Plot, and Send to
Canvas puts it back in its place. The sections of the look that are the same on every figure
(Page ▸ Same on every figure) hold for every figure: change one figure's there and the others
follow. Export saves the page, the picked artboard or the picked figure as PDF or SVG (every
line and label its own object, text kept as text) or PNG.

Add image… puts a picture on the page too (PNG, JPEG, TIFF, SVG or PDF): a diagram of the
setup, a photo of the prep. It keeps its shape as you resize it. SVGs and PDFs are drawn
as pictures at 300 dpi when they're added, and every picture is kept inside the session.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import chartstyle as CS
from . import style
from . import figpage
from .owned import own
from . import figspec as F
from .toolicons import tool_button
from .figpage import COLUMNS, CUSTOM, LINKS, MARGIN, PAPERS, SIDE_MM     # the page's papers, margin and links

PX = 4.0                          # scene units per mm
MAX_PX = 3000                     # the most pixels along a figure's longer side, however far the zoom
HANDLE = 8.0                      # a handle's side, in pixels on the screen
SNAP = 6.0                        # how near (pixels on the screen) an edge catches on another
CATCH = 14.0                      # how near (pixels on the screen) a label catches on a figure's corner
MIN_MM = 15.0                     # a figure's shortest side
DOT = "#0d6b7c"                   # a label's dot, on the corner it's caught on (on the screen only)
BLUE, GUIDE = "#1a5fd0", "#e0338a"                      # what's picked; the lines where edges line up
ALIGN = (("left", "Align left edges"), ("center", "Align horizontal centers"), ("right", "Align right edges"), None,
         ("top", "Align top edges"), ("middle", "Align vertical centers"), ("bottom", "Align bottom edges"), None,
         ("across", "Distribute horizontally"), ("down", "Distribute vertically"))


def render(spec: dict, data: dict, dpi: float) -> QtGui.QImage:
    return QtGui.QImage.fromData(figpage.png(spec, data, dpi))


def flipped(rgb: np.ndarray, page: str, ink: str) -> np.ndarray:
    """Paper colors (… × 3, 0–255) as they show on a dark page: light and dark trade places and each
    keeps its hue, so white is `page`, black is `ink` and a red line is still red. On the screen only."""
    c = rgb.astype(np.int16)
    up = 255 - np.maximum(np.maximum(c[..., 0], c[..., 1]), c[..., 2]) - np.minimum(np.minimum(c[..., 0], c[..., 1]), c[..., 2])
    out = np.empty(c.shape, np.uint8)
    for k in range(3):
        lo, hi = (int(x[1 + 2 * k:3 + 2 * k], 16) for x in (page, ink))
        table = np.round(lo + np.arange(256) * (hi - lo) / 255).astype(np.uint8)
        out[..., k] = table[c[..., k] + up]
    return out


def constrained(kind: str, p0: QtCore.QPointF, p1: QtCore.QPointF) -> QtCore.QPointF:
    """Where a pull from p0 to p1 ends with Shift held: a line or arrow level, upright or at
    45°; a box square, an ellipse a circle."""
    dx, dy = p1.x() - p0.x(), p1.y() - p0.y()
    if kind in ("line", "arrow"):
        a = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
        return QtCore.QPointF(p0.x() + math.hypot(dx, dy) * math.cos(a), p0.y() + math.hypot(dx, dy) * math.sin(a))
    s = max(abs(dx), abs(dy))
    return QtCore.QPointF(p0.x() + math.copysign(s, dx), p0.y() + math.copysign(s, dy))


class Panel(QtWidgets.QGraphicsObject):
    """One figure on the page."""

    def __init__(self, canvas: "FigureCanvasPage", spec: dict, data: dict, linked: bool = True):
        super().__init__()
        self.canvas, self.spec, self.data, self.linked = canvas, F.on_page(spec, data), data, linked
        self.letter = ""
        self.sent: dict | None = None              # its figure as its chart sent it, before the page's shared look
        self._img: QtGui.QImage | None = None
        self._img_dpi = 0.0                       # what its picture was drawn at (0: to be drawn again)
        self.axes: tuple | None = None            # where the plot sits in it: x0, y0 (from the bottom), w, h
        self._resizing = None
        self.setFlags(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                      | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.rerender()

    def size(self) -> QtCore.QSizeF:
        return QtCore.QSizeF(self.spec["w_mm"] * PX, self.spec["h_mm"] * PX)

    def boundingRect(self):
        s = self.size()
        return QtCore.QRectF(-2, -2, s.width() + 4, s.height() + 4)

    def rerender(self) -> None:
        """The figure changed: drawn again soon (FigureCanvasPage.draw_soon), its old picture
        shown until then."""
        self._img_dpi = 0.0
        self.prepareGeometryChange()
        self.update()
        self.canvas.draw_soon(self)

    def dpi_wanted(self) -> float:
        """Sharp at this zoom on this screen, up to MAX_PX along the longer side."""
        view = self.canvas.view
        zoom = max(1.0, view.transform().m11()) * max(1.0, view.devicePixelRatioF())
        return min(25.4 * PX * zoom, MAX_PX * 25.4 / max(self.spec["w_mm"], self.spec["h_mm"]))

    def soft(self) -> bool:
        """Its picture isn't right for this zoom: too few pixels to look sharp, or so many it's
        slow to show."""
        if self.spec.get("kind") == "image":
            return self._img is None or not self._img_dpi    # a picture put on the page: as it is, at any zoom
        want = self.dpi_wanted()
        return self._img_dpi < want / 1.1 or self._img_dpi > want * 2.5

    def draw_now(self) -> None:
        if self.spec.get("kind") == "image":
            self._img = render(self.spec, self.data, 0).convertToFormat(
                QtGui.QImage.Format.Format_ARGB32_Premultiplied)
            self._img_dpi, self.axes = float("inf"), None
        else:                                           # matplotlib's pixels as they are, in the format quickest to paint
            dpi = self.dpi_wanted()
            buf, w, h, self.axes = figpage.pixels(self.spec, self.data, dpi)
            if self.canvas.dark is not None:
                px = np.frombuffer(buf, np.uint8).reshape(h, w, 4).copy()
                px[..., :3] = flipped(px[..., :3], *self.canvas.dark)
                buf = px.tobytes()
            self._img = QtGui.QImage(buf, w, h, 4 * w, QtGui.QImage.Format.Format_RGBA8888).convertToFormat(
                QtGui.QImage.Format.Format_RGB32)
            self._img_dpi = dpi
        self.update()

    def lines(self, k: int, at: float | None = None) -> list[tuple[float, str]]:
        """What it lines up by, across (k 0) or down (k 1), in scene units, were it at `at` (else
        where it is): its sides ("side"), its middle ("mid") and its plot's sides ("plot")."""
        s = self.size()
        full = s.width() if k == 0 else s.height()
        o = (self.pos().x() if k == 0 else self.pos().y()) if at is None else at
        out = [(o, "side"), (o + full, "side"), (o + full / 2, "mid")]
        if self.axes is not None:
            x0, y0, w, h = self.axes
            a, b = (x0, x0 + w) if k == 0 else (1 - y0 - h, 1 - y0)
            out += [(o + a * full, "plot"), (o + b * full, "plot")]
        return out

    def paint(self, p, opt, widget=None):
        s = self.size()
        r = QtCore.QRectF(0, 0, s.width(), s.height())
        if self._img is not None:
            p.drawImage(r, self._img)
        else:                                           # not drawn yet: they're drawn one at a time
            p.fillRect(r, self.canvas.shown("#ffffff"))
            p.setPen(QtGui.QPen(self.canvas.shown("#d0d3d8"), 0))
            p.drawRect(r)
        if self.letter and self.canvas.letters.isChecked():
            f = QtGui.QFont()
            f.setBold(True)
            f.setPixelSize(int(F.paper_font(self.spec) * 1.4 / 72 * 25.4 * PX))
            p.setFont(f)
            p.setPen(self.canvas.shown("#000000"))
            p.drawText(QtCore.QPointF(2, f.pixelSize()), self.letter)
        if self.isSelected():
            p.setPen(QtGui.QPen(QtGui.QColor(BLUE), 1.5, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            h = self._grip()
            for at, (x, y) in self._handles().items():  # corners (filled): the same shape; sides: one side alone
                p.setPen(QtGui.QPen(QtGui.QColor(BLUE), 0))
                p.setBrush(QtGui.QColor(BLUE if len(at) == 2 else "white"))
                p.drawRect(QtCore.QRectF(min(max(x - h / 2, 0), r.width() - h), min(max(y - h / 2, 0), r.height() - h), h, h))
        if not self.linked and self.spec.get("kind") not in ("image", "curves"):
            p.setPen(QtGui.QColor("#888"))
            f = QtGui.QFont()
            f.setPixelSize(11)
            p.setFont(f)
            p.drawText(QtCore.QPointF(r.right() - 48, r.top() + 12), "frozen")

    def _grip(self) -> float:
        """A corner handle's side in scene units: HANDLE pixels on the screen, less on a small figure."""
        s = self.size()
        return min(self.canvas.handle(), s.width() / 3, s.height() / 3)

    def _handles(self) -> dict:
        """Its handles, where they are in it: the corners ("nw"…) and the sides' middles ("n"…)."""
        s = self.size()
        w, h = s.width(), s.height()
        return {"nw": (0, 0), "n": (w / 2, 0), "ne": (w, 0), "e": (w, h / 2),
                "se": (w, h), "s": (w / 2, h), "sw": (0, h), "w": (0, h / 2)}

    def _corner(self, pos: QtCore.QPointF) -> str:
        """The handle `pos` is on, to resize by: a corner ("nw", "ne", "sw", "se") or a side's
        middle ("n", "e", "s", "w"); "" for none. The bottom right corner always; the others once
        the figure is picked (their handles show)."""
        if not self.isSelected():
            s, h = self.size(), max(self._grip() * 1.5, 12.0)
            return "se" if pos.x() > s.width() - h and pos.y() > s.height() - h else ""
        h = self._grip() * 0.9
        return next((at for at, (x, y) in self._handles().items()
                     if abs(pos.x() - x) <= h and abs(pos.y() - y) <= h), "")

    def hoverMoveEvent(self, ev):
        """The pointer says what a press would do here: draw (a tool is picked), type (the Text
        tool), resize (on a handle), else move the figure."""
        C = QtCore.Qt.CursorShape
        tool = self.canvas.tool()
        at = self._corner(ev.pos()) if tool == "select" else ""
        self.setCursor(C.IBeamCursor if tool == "text" else C.CrossCursor if tool != "select"
                       else C.SizeFDiagCursor if at in ("nw", "se") else C.SizeBDiagCursor if at in ("ne", "sw")
                       else C.SizeVerCursor if at in ("n", "s") else C.SizeHorCursor if at
                       else C.SizeAllCursor)

    def mousePressEvent(self, ev):
        left = ev.button() == QtCore.Qt.MouseButton.LeftButton
        at = self._corner(ev.pos()) if left else ""
        if at:
            self._resizing = (at, ev.scenePos(), self.pos(), self.spec["w_mm"], self.spec["h_mm"])
            self.setSelected(True)
            ev.accept()
            return
        if left:
            self.canvas.moving = self                   # dragged: it catches where edges line up (itemChange)
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._resizing:
            at, p0, pos, w0, h0 = self._resizing
            dx, dy = (ev.scenePos().x() - p0.x()) / PX, (ev.scenePos().y() - p0.y()) / PX      # mm
            fw, fh = (w0 + (dx if "e" in at else -dx)) / w0, (h0 + (dy if "s" in at else -dy)) / h0
            if len(at) == 2 or self.spec.get("kind") == "image":     # a corner (or a picture): the same shape,
                k = fw if at in ("e", "w") else fh if at in ("n", "s") else max(fw, fh)   # the larger pull
                k = max(k, MIN_MM / min(w0, h0))
                w, h = round(w0 * k, 1), round(h0 * k, 1)
            else:                                       # a side: that side alone
                w = round(max(MIN_MM, w0 * fw), 1) if at in ("e", "w") else w0
                h = round(max(MIN_MM, h0 * fh), 1) if at in ("n", "s") else h0
            self.prepareGeometryChange()
            self.spec["w_mm"], self.spec["h_mm"] = w, h
            self.setPos(pos.x() + ((w0 - w) * PX if "w" in at else 0.0),      # the corner across from it stays put
                        pos.y() + ((h0 - h) * PX if "n" in at else 0.0))
            self.update()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._resizing:
            self._resizing = None
            self.rerender()                           # its text and lines stay the pt they are
            self.canvas.relabel()
            self.canvas.show_picked()                 # its size, in the rail
            return
        super().mouseReleaseEvent(ev)
        self.canvas.relabel()

    def mouseDoubleClickEvent(self, ev):
        if self.spec.get("kind") != "image":
            self.canvas.edit(self)

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.canvas.carry_labels(self)                # the labels caught on its corner go with it
            return super().itemChange(change, value)
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            c = self.canvas
            if self._resizing:                                # (its far corner stays where it is)
                return value
            if c.moving is self:                              # dragged: whole mm, or caught on an edge
                return c.snapped(self, value)
            step = PX if c.dragging else PX / 100             # dragged along with others: whole mm; put there: as asked
            return QtCore.QPointF(round(value.x() / step) * step, round(value.y() / step) * step)
        return super().itemChange(change, value)

    def state(self) -> dict:
        return {"spec": self.spec, "data": self.data, "linked": self.linked,
                "x_mm": round(self.pos().x() / PX, 2), "y_mm": round(self.pos().y() / PX, 2),
                **({"sent": self.sent} if self.sent else {})}


# ------------------------------------------------------------------------------- annotations
TOOLS = (("select", "Select", "Pick, move and resize things (Delete removes what's picked)"),
         ("text", "Text", "Click to type a label; double-click a label to change it"),
         ("line", "Line", "Drag to draw a line"),
         ("arrow", "Arrow", "Drag to draw an arrow, pointing where you let go"),
         ("rect", "Rectangle", "Drag to draw a rectangle (Shift: a square)"),
         ("ellipse", "Ellipse", "Drag to draw an ellipse or circle"),
         ("artboard", "Artboard", "Drag to mark out an area of the page in mm (or type its place and size once "
                                  "it's picked): the figures in it move with it, and Export with it picked saves it "
                                  "alone. Its background is white; Color recolors the picked one. Its outline isn't printed"))
# The desk round the page, the page's edge and the hint, by theme (style.LIGHT / DARK). The page
# itself is white in both, unless Invert is on (flipped): on the screen only, exports stay as on white.
LIGHT, DARK = "light", "dark"
DESK = {LIGHT: "#d9dce1", DARK: "#131519"}
SHEET_EDGE = {LIGHT: "#b0b4ba", DARK: "#000000"}
INVERTED, INVERTED_EDGE = ("#000000", "#ffffff"), "#4a4f57"     # an inverted page and its ink; its edge
HINT = {LIGHT: "#888888", DARK: "#8b929c"}
ARTBOARD = "#2f7de1"                    # an artboard's outline and size: a guide on the screen, never exported


def pt_px(pt: float) -> float:
    """Points (1/72 in) to scene units."""
    return pt / 72 * 25.4 * PX


class AnnText(QtWidgets.QGraphicsTextItem):
    """A label on the page: drag it to move it, double-click to change the words. Dropped on a
    figure's top left corner, it catches there (`on`: that figure) and moves with it; dragged
    away, it's free again."""

    def __init__(self, canvas: "FigureCanvasPage", text: str, size: float, color: str, bold: bool = False,
                 width: float = 0.0):
        super().__init__(text)
        self.canvas, self.size, self.color, self.bold = canvas, size, color, bold
        self.width = width                                # its box's outline (pt), from Line width; 0: none
        self.on: "Panel | None" = None                    # the figure whose corner it's caught on
        self._catch: "Panel | None" = None                # the one it's over while dragged
        self.setFlags(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                      | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setZValue(50)
        self.restyle()

    def _dot(self) -> float:
        return self.canvas.handle() * 0.35

    def itemChange(self, change, value):
        """Dragged on its own, it catches on a figure's top left corner when it comes near one."""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.canvas.moving is self \
                and len(self.scene().selectedItems()) <= 1:
            self._catch = self.canvas.corner_near(value)
            if self._catch is not None:
                return self._catch.pos()
        return super().itemChange(change, value)

    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and \
                self.textInteractionFlags() == QtCore.Qt.TextInteractionFlag.NoTextInteraction:
            self.canvas.moving = self
            self._catch = self.on
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if self.canvas.moving is self:              # moved with others: still on its figure if that went too
            alone = len(self.scene().selectedItems()) <= 1
            self.catch(self._catch if alone else self.on if self.on is not None and self.on.isSelected() else None)

    def catch(self, panel: "Panel | None") -> None:
        """Caught on this figure's corner (None: free)."""
        self.on = panel
        if panel is not None:
            self.setPos(panel.pos())
        self.prepareGeometryChange()
        self.update()

    def restyle(self) -> None:
        f = QtGui.QFont()
        f.setPixelSize(max(1, int(round(pt_px(self.size)))))
        f.setBold(self.bold)
        self.setFont(f)
        self.setDefaultTextColor(self.canvas.shown(self.color))
        self.prepareGeometryChange()
        self.update()

    def boundingRect(self) -> QtCore.QRectF:
        m = max(pt_px(self.width) / 2, self._dot() if self.on is not None else 0.0)
        return super().boundingRect().adjusted(-m, -m, m, m)

    def paint(self, p, opt, w=None):
        super().paint(p, opt, w)
        if self.width > 0:                                # the box, in its text's color
            p.setPen(QtGui.QPen(self.canvas.shown(self.color), pt_px(self.width)))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRect(super().boundingRect())
        if self.on is not None:                           # the corner it's caught on (not printed)
            r = self._dot()
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(DOT))
            p.drawEllipse(QtCore.QPointF(0, 0), r, r)

    def mouseDoubleClickEvent(self, ev):
        self.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus()
        super().mouseDoubleClickEvent(ev)

    def focusOutEvent(self, ev):
        self.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.NoTextInteraction)
        super().focusOutEvent(ev)
        if not self.toPlainText().strip():               # emptied: gone
            self.canvas.remove_annotation(self)
        self.canvas.changed()

    def state(self) -> dict:
        panels = self.canvas.panels
        return {"kind": "text", "x_mm": self.pos().x() / PX, "y_mm": self.pos().y() / PX, "text": self.toPlainText(),
                "size": self.size, "color": self.color, "bold": self.bold, "width": self.width,
                **({"on": panels.index(self.on)} if self.on in panels else {})}

    def put(self, d: dict) -> None:
        """As a state() had it (Undo)."""
        self.size, self.color, self.bold = float(d.get("size", 10)), d.get("color", "#000000"), bool(d.get("bold"))
        self.width = float(d.get("width", 0.0))
        if self.toPlainText() != d.get("text", ""):
            self.setPlainText(d.get("text", ""))
        self.setPos(d["x_mm"] * PX, d["y_mm"] * PX)
        self.on = self.canvas.panel_at_index(d.get("on"))
        self.restyle()


class AnnShape(QtWidgets.QGraphicsObject):
    """A line, arrow, box or ellipse, from one corner (or end) to the other, in scene units.
    Caught by its line, not by what's inside it (a box round a figure leaves the figure to be
    picked); once picked, pulled by its ends or corners to reshape it (Shift: see constrained)."""

    def __init__(self, canvas: "FigureCanvasPage", kind: str, p0: QtCore.QPointF, p1: QtCore.QPointF,
                 color: str, width: float):
        super().__init__()
        self.canvas, self.kind, self.color, self.width = canvas, kind, color, width
        self.p0, self.p1 = QtCore.QPointF(p0), QtCore.QPointF(p1)
        self.fill = "#ffffff"                            # an artboard's background: white unless recolored
        self._pull: tuple[bool, bool] | None = None      # the handle being pulled: its x and y are p1's (else p0's)
        self.setFlags(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(-50 if kind == "artboard" else 40)     # an artboard: under the figures it holds

    def rect_mm(self) -> QtCore.QRectF:
        """Where it is on the page, in mm."""
        r = QtCore.QRectF(self.p0, self.p1).normalized().translated(self.pos())
        return QtCore.QRectF(r.x() / PX, r.y() / PX, r.width() / PX, r.height() / PX)

    def set_rect_mm(self, x: float, y: float, w: float, h: float) -> None:
        self.prepareGeometryChange()
        self.setPos(0, 0)
        self.p0, self.p1 = QtCore.QPointF(x * PX, y * PX), QtCore.QPointF((x + w) * PX, (y + h) * PX)
        self.update()

    def set_end(self, p1: QtCore.QPointF) -> None:
        self.prepareGeometryChange()
        self.p1 = QtCore.QPointF(p1)
        self.update()

    def put(self, d: dict) -> None:
        """As a state() had it (Undo)."""
        self.prepareGeometryChange()
        self.setPos(0, 0)
        self.p0, self.p1 = QtCore.QPointF(d["x0"] * PX, d["y0"] * PX), QtCore.QPointF(d["x1"] * PX, d["y1"] * PX)
        self.color, self.width = d.get("color", "#000000"), float(d.get("width", 1.0))
        self.fill = d.get("fill", "#ffffff")
        self.update()

    def handles(self) -> list[tuple[QtCore.QPointF, tuple[bool, bool]]]:
        """Where it's pulled to reshape it: a line's two ends, a box's or an ellipse's four
        corners; with each, whether its x and its y are p1's (else p0's)."""
        if self.kind in ("line", "arrow"):
            return [(self.p0, (False, False)), (self.p1, (True, True))]
        return [(QtCore.QPointF((self.p1 if ix else self.p0).x(), (self.p1 if iy else self.p0).y()), (ix, iy))
                for ix in (False, True) for iy in (False, True)]

    def _handle_at(self, pos: QtCore.QPointF) -> tuple[bool, bool] | None:
        if not self.isSelected():
            return None
        h = self.canvas.handle() / 2 + 1
        return next((which for at, which in self.handles()
                     if abs(pos.x() - at.x()) <= h and abs(pos.y() - at.y()) <= h), None)

    def boundingRect(self):
        m = pt_px(self.width) + pt_px(6) + 8             # (its line's width, an arrow's head, a handle)
        r = QtCore.QRectF(self.p0, self.p1).normalized().adjusted(-m, -m, m, m)
        return r.adjusted(0, -16, 90, 0) if self.kind == "artboard" else r    # (its size, written above it)

    def shape(self):
        path = QtGui.QPainterPath()
        if self.kind in ("line", "arrow"):
            path.moveTo(self.p0)
            path.lineTo(self.p1)
        elif self.kind in ("rect", "artboard"):
            path.addRect(QtCore.QRectF(self.p0, self.p1).normalized())
        else:
            path.addEllipse(QtCore.QRectF(self.p0, self.p1).normalized())
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(max(pt_px(self.width), self.canvas.handle()))
        out = stroker.createStroke(path)
        if self.isSelected():
            h = self.canvas.handle()
            for at, _ in self.handles():
                out.addRect(QtCore.QRectF(at.x() - h / 2, at.y() - h / 2, h, h))
        return out

    def hoverMoveEvent(self, ev):
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor if self._handle_at(ev.pos()) is not None
                       else QtCore.Qt.CursorShape.SizeAllCursor)

    def mousePressEvent(self, ev):
        which = self._handle_at(ev.pos()) if ev.button() == QtCore.Qt.MouseButton.LeftButton else None
        if which is not None:
            self._pull = which
            ev.accept()
            return
        if self.kind == "artboard":                      # moved: the figures in it go along
            self._carry = [(q, q.pos()) for q in self.canvas.contents(self, drawings=True)]
            self._from = self.pos()
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._pull is None:
            super().mouseMoveEvent(ev)
            if self.kind == "artboard" and getattr(self, "_carry", None):
                d = self.pos() - self._from
                for q, at in self._carry:
                    q.setPos(at + d)
            return
        ix, iy = self._pull
        at = ev.pos()                                    # the end or corner across from it stays put
        still = QtCore.QPointF((self.p0 if ix else self.p1).x(), (self.p0 if iy else self.p1).y())
        if ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
            at = constrained(self.kind, still, at)
        self.prepareGeometryChange()
        (self.p1 if ix else self.p0).setX(at.x())
        (self.p1 if iy else self.p0).setY(at.y())
        self.update()

    def mouseReleaseEvent(self, ev):
        if self._pull is None:
            super().mouseReleaseEvent(ev)
        self._pull, self._carry = None, []
        if self.kind == "artboard":                      # whole mm, and its size in the boxes
            r = self.rect_mm()
            self.set_rect_mm(round(r.x()), round(r.y()), max(1, round(r.width())), max(1, round(r.height())))
            self.canvas.show_picked()

    def paint(self, p, opt, widget=None):
        if self.kind == "artboard":                      # a dashed frame, its size at its top left
            r = QtCore.QRectF(self.p0, self.p1).normalized()
            p.setPen(QtGui.QPen(QtGui.QColor(ARTBOARD), 0, QtCore.Qt.PenStyle.DashLine))
            p.setBrush(self.canvas.shown(self.fill))
            p.drawRect(r)
            f = QtGui.QFont()
            f.setPixelSize(11)
            p.setFont(f)
            p.setPen(QtGui.QColor(ARTBOARD))
            p.drawText(r.topLeft() + QtCore.QPointF(3, -4), f"{r.width() / PX:.0f} × {r.height() / PX:.0f} mm")
            if self.isSelected():
                p.setPen(QtGui.QPen(QtGui.QColor(BLUE), 0))
                p.setBrush(QtGui.QColor("white"))
                h = self.canvas.handle()
                for at, _ in self.handles():
                    p.drawRect(QtCore.QRectF(at.x() - h / 2, at.y() - h / 2, h, h))
            return
        pen = QtGui.QPen(self.canvas.shown(self.color), pt_px(self.width))
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        r = QtCore.QRectF(self.p0, self.p1).normalized()
        if self.kind in ("line", "arrow"):
            p.drawLine(self.p0, self.p1)
            if self.kind == "arrow":
                d = self.p1 - self.p0
                L = (d.x() ** 2 + d.y() ** 2) ** 0.5 or 1.0
                ux, uy = d.x() / L, d.y() / L
                head = pt_px(4 + 2 * self.width)
                a = QtCore.QPointF(self.p1.x() - head * (ux - 0.5 * uy), self.p1.y() - head * (uy + 0.5 * ux))
                b = QtCore.QPointF(self.p1.x() - head * (ux + 0.5 * uy), self.p1.y() - head * (uy - 0.5 * ux))
                p.setBrush(self.canvas.shown(self.color))
                p.drawPolygon(QtGui.QPolygonF([self.p1, a, b]))
        elif self.kind == "rect":
            p.drawRect(r)
        else:
            p.drawEllipse(r)
        if self.isSelected():
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            if self.kind not in ("line", "arrow"):
                p.setPen(QtGui.QPen(QtGui.QColor(BLUE), 0, QtCore.Qt.PenStyle.DashLine))
                p.drawRect(r)
            p.setPen(QtGui.QPen(QtGui.QColor(BLUE), 0))
            p.setBrush(QtGui.QColor("white"))
            h = self.canvas.handle()
            for at, _ in self.handles():                 # an end or a corner, to pull
                p.drawRect(QtCore.QRectF(at.x() - h / 2, at.y() - h / 2, h, h))

    def state(self) -> dict:
        o = self.pos()
        return {"kind": self.kind, "x0": (self.p0.x() + o.x()) / PX, "y0": (self.p0.y() + o.y()) / PX,
                "x1": (self.p1.x() + o.x()) / PX, "y1": (self.p1.y() + o.y()) / PX,
                "color": self.color, "width": self.width, **({"fill": self.fill} if self.kind == "artboard" else {})}


class _View(QtWidgets.QGraphicsView):
    def __init__(self, scene, canvas):
        super().__init__(scene)
        self.canvas = canvas
        self.setRenderHints(QtGui.QPainter.RenderHint.Antialiasing | QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        self.setBackgroundBrush(QtGui.QColor(DESK[LIGHT]))
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self._pan = None

    def zoom_by(self, k: float) -> None:
        """Zoom in (k > 1) or out, around the mouse, between a tenth and 8× the page's fit."""
        now = self.transform().m11()
        k = max(0.05 / now, min(8.0 / now, k))
        self.scale(k, k)
        self.canvas.zoomed()

    def wheelEvent(self, ev):
        # ⌘/Ctrl + scroll zooms (a trackpad pinch too, below); plain scrolling moves round the page
        if ev.modifiers() & (QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.MetaModifier):
            self.zoom_by(1.0015 ** ev.angleDelta().y())
        else:
            super().wheelEvent(ev)

    def viewportEvent(self, ev):
        if ev.type() == QtCore.QEvent.Type.NativeGesture and \
                ev.gestureType() == QtCore.Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom_by(1.0 + ev.value())              # a pinch on the trackpad
            return True
        return super().viewportEvent(ev)

    def mousePressEvent(self, ev):
        tool = self.canvas.tool()
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and tool != "select":
            at = self.mapToScene(ev.position().toPoint())
            self.canvas.start_drawing(tool, at)
            return
        if ev.button() == QtCore.Qt.MouseButton.MiddleButton:    # the middle button drags the page about
            self._pan = ev.position()
            self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            return
        self.canvas.dragging = ev.button() == QtCore.Qt.MouseButton.LeftButton
        super().mousePressEvent(ev)

    def _drawn_to(self, ev) -> QtCore.QPointF:
        """Where the shape being drawn ends, at the mouse (Shift: see constrained)."""
        at, d = self.mapToScene(ev.position().toPoint()), self.canvas.drawing
        return constrained(d.kind, d.p0, at) if ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else at

    def mouseMoveEvent(self, ev):
        if self.canvas.drawing is not None:
            self.canvas.drawing.set_end(self._drawn_to(ev))
            return
        if self._pan is not None:
            d = ev.position() - self._pan
            self._pan = ev.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self.canvas.drawing is not None:
            self.canvas.end_drawing(self._drawn_to(ev))
            return
        if self._pan is not None:
            self._pan = None
            self.unsetCursor()
            return
        super().mouseReleaseEvent(ev)
        self.canvas.dropped()

    def _typing(self) -> bool:
        focus = self.scene().focusItem()
        return isinstance(focus, AnnText) and \
            focus.textInteractionFlags() != QtCore.Qt.TextInteractionFlag.NoTextInteraction

    def event(self, ev):
        """The page's own keys (the arrows, Delete, ⌘A, ⌘D; Esc while drawing or typing) are
        claimed from the window's shortcuts (its arrows step Analysis's trials) while it has focus."""
        if ev.type() == QtCore.QEvent.Type.ShortcutOverride:
            K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
            cmd = bool(ev.modifiers() & M.ControlModifier)
            if ev.key() in (K.Key_Left, K.Key_Right, K.Key_Up, K.Key_Down, K.Key_Delete, K.Key_Backspace) \
                    or (cmd and ev.key() in (K.Key_A, K.Key_D)) \
                    or (ev.key() == K.Key_Escape and (self._typing() or self.canvas.tool() != "select")):
                ev.accept()
                return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if self._typing():
            return super().keyPressEvent(ev)            # typing in a label
        K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
        step = {K.Key_Left: (-1, 0), K.Key_Right: (1, 0), K.Key_Up: (0, -1), K.Key_Down: (0, 1)}.get(ev.key())
        cmd = bool(ev.modifiers() & M.ControlModifier)
        if ev.key() in (K.Key_Delete, K.Key_Backspace):
            self.canvas.remove_picked()
        elif cmd and ev.key() == K.Key_A:
            self.canvas.select_all()
        elif cmd and ev.key() == K.Key_D:
            self.canvas.duplicate()
        elif ev.key() == K.Key_Escape:
            self.canvas.set_tool("select")
        elif step and self.canvas.nudge(*step, 10.0 if ev.modifiers() & M.ShiftModifier
                                        else 0.1 if ev.modifiers() & M.AltModifier else 1.0):
            pass                                        # the arrows move what's picked (else the page, below)
        else:
            super().keyPressEvent(ev)


class FigureCanvasPage(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        # one row over the page, and the drawing tools in a rail beside it: neither changes size, whatever's picked
        bar = QtWidgets.QHBoxLayout()
        self.paper = QtWidgets.QComboBox()
        self.paper.addItems([*PAPERS, CUSTOM])
        self.paper.setToolTip("The page's size: a paper, or Custom for a size of your own")
        self.page_w, self.page_h = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for box, what in ((self.page_w, "width"), (self.page_h, "height")):
            box.setRange(*SIDE_MM)
            box.setSuffix(" mm")
            box.setKeyboardTracking(False)                # once it's typed, not at every digit
            box.setToolTip(f"The page's {what}")
        # Panel labels are off and hidden for now: students label panels with their own text
        # boxes. To bring the setting back, add the box to the bar again and read the saved value.
        self.letters = QtWidgets.QCheckBox("Panel labels")
        self.letters.setToolTip("A, B, C… at each figure's top left corner, in reading order")
        self.letters.setChecked(False)
        own(self, self.letters)
        self.btn_edit = QtWidgets.QPushButton("Open its chart")
        self.btn_edit.setToolTip("The chart this figure was sent from, in Single Plot, to change what it shows "
                                 "(or double-click the figure). Its fonts, ticks and fits are set there too")
        self.btn_image = QtWidgets.QPushButton("Add image…")
        self.btn_image.setToolTip("Put a picture on the page: PNG, JPEG, TIFF, SVG or PDF")
        self.btn_out = QtWidgets.QToolButton(text="−")
        self.btn_out.setToolTip("Zoom out (⌘/Ctrl and scroll, or pinch)")
        self.zoom_label = QtWidgets.QLabel("100%")
        self.zoom_label.setMinimumWidth(40)
        self.zoom_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.btn_in = QtWidgets.QToolButton(text="+")
        self.btn_in.setToolTip("Zoom in (⌘/Ctrl and scroll, or pinch)")
        self.btn_fit = QtWidgets.QPushButton("Fit page")
        self.btn_invert = tool_button("invert", "Invert", "Show the page black with light ink. Only on the "
                                      "screen: exports and saved colors don't change")
        self.btn_invert.setCheckable(True)
        self.btn_invert.toggled.connect(self.set_inverted)
        self.btn_export = QtWidgets.QToolButton(text="Export")
        self.btn_export.setToolTip("Save the page, the artboard picked or the figure picked as PDF, SVG or PNG, "
                                   "in its own colors even when inverted")
        self.btn_export.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        exp = QtWidgets.QMenu(self.btn_export)
        self._export_acts = {what: exp.addAction(text, lambda _=False, what=what: self.export(what))
                             for what, text in (("page", "The page…"), ("board", "The picked artboard…"),
                                                ("figure", "The picked figure…"))}
        exp.aboutToShow.connect(self._export_menu)
        self.btn_export.setMenu(exp)
        # the sections every figure shares, as they are now (Page ▸ Same on every figure): in the bar's spare room,
        # so its words never widen the bar or move a button
        self.look_chip = QtWidgets.QLabel()
        self.look_chip.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.look_chip.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.look_chip.setStyleSheet("color: palette(placeholder-text);")
        self.look_chip.setToolTip("The same on every figure (Page ▸ Same on every figure): change one figure's in "
                                  "Single Plot and the others follow")
        self.links = dict(LINKS)                          # sections the same on every figure
        self.page_look: dict = {}                         # their settings
        self._restoring = False                           # figures put back as they were saved
        # the whole page's settings live in the Page button; one figure's, in Single Plot
        self.btn_page = QtWidgets.QToolButton()
        self.btn_page.setToolTip("The page's size, and the sections of the look every figure on it shares")
        self.btn_page.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        page_menu = QtWidgets.QMenu(self.btn_page)
        page_menu.setToolTipsVisible(True)
        form = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(form)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.addWidget(QtWidgets.QLabel("Paper"), 0, 0)
        grid.addWidget(self.paper, 0, 1, 1, 3)
        grid.addWidget(QtWidgets.QLabel("Size"), 1, 0)
        grid.addWidget(self.page_w, 1, 1)
        grid.addWidget(QtWidgets.QLabel("×"), 1, 2)
        grid.addWidget(self.page_h, 1, 3)
        sizes = QtWidgets.QWidgetAction(page_menu)
        sizes.setDefaultWidget(form)
        page_menu.addAction(sizes)
        page_menu.addSeparator()
        same = page_menu.addMenu("Same on every figure")
        same.menuAction().setToolTip("Sections of the look every figure on the page shares: change one figure's "
                                     "in Single Plot and the others follow")
        for key, title in (("text", "Text"), ("lines", "Lines and markers"), ("axes", "Axes"),
                           ("colors", "Colors"), ("legend", "Legend")):
            a = same.addAction(title)
            a.setCheckable(True)
            a.setData(key)
            a.toggled.connect(lambda on, k=key: self.set_link(k, on))
        same.aboutToShow.connect(lambda: [(a.blockSignals(True), a.setChecked(bool(self.links.get(a.data()))),
                                           a.blockSignals(False)) for a in same.actions()])
        self.btn_page.setMenu(page_menu)
        # (no text size here: it's each figure's, in Single Plot, the same on every figure while Same on every
        # figure ▸ Text is on; no Freeze or Remove: a chart's own "Keep its Canvas figures up to date", and Delete)
        bar.addWidget(self.btn_page)
        bar.addWidget(self.btn_edit)
        bar.addWidget(self.look_chip, 1)
        bar.addWidget(self.btn_image)
        for w in (self.btn_out, self.zoom_label, self.btn_in):
            bar.addWidget(w)
        bar.addWidget(self.btn_fit)
        bar.addWidget(self.btn_invert)
        bar.addWidget(self.btn_export)
        lay.addLayout(bar)
        # the annotation tools: text and shapes drawn on the page, over the figures
        rail_box = QtWidgets.QWidget()
        rail_box.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred)
        rail = QtWidgets.QVBoxLayout(rail_box)
        rail.setContentsMargins(0, 0, 8, 0)
        rail.setSpacing(4)
        tools_grid = QtWidgets.QGridLayout()
        tools_grid.setSpacing(2)
        rail.addLayout(tools_grid)
        self.tools = QtWidgets.QButtonGroup(self)
        self._tool_btn = {}
        for key, label, tip in TOOLS:
            b = tool_button(key, label, tip)
            b.setCheckable(True)
            self.tools.addButton(b)
            self._tool_btn[key] = b
            i = len(self._tool_btn) - 1
            tools_grid.addWidget(b, i // 2, i % 2)        # two to a row
        self._tool_btn["select"].setChecked(True)
        self.ann_color = "#000000"
        self.dark: tuple[str, str] | None = None          # an inverted page's color and its ink's (None: white)
        self._mode = LIGHT
        self.btn_color = QtWidgets.QToolButton()
        self.btn_color.setToolTip("The color of new drawings, and of the ones picked")
        self.btn_color.clicked.connect(self._pick_color)
        self.ann_width = QtWidgets.QDoubleSpinBox(decimals=1, minimum=0.25, maximum=12, value=1.0, singleStep=0.25,
                                                  suffix=" pt")
        self.ann_width.setToolTip("Line width of new lines and shapes, and of the ones picked")
        self.ann_size = QtWidgets.QDoubleSpinBox(decimals=1, minimum=4, maximum=72, value=10, singleStep=1,
                                                 suffix=" pt")
        self.ann_size.setToolTip("Text size of new labels, and of the ones picked")
        self.ann_bold = tool_button("bold", "Bold", "Bold labels")
        self.ann_bold.setCheckable(True)
        rail.addSpacing(10)
        self.draw_title = QtWidgets.QLabel("Drawing")     # (not the figures': those are set in Single Plot)
        self.draw_title.setToolTip("The lines, shapes and labels you draw on the page with the tools above")
        rail.addWidget(self.draw_title)
        for lab, w in (("Color", self.btn_color), ("Line width", self.ann_width), ("Font size", self.ann_size)):
            rail.addWidget(QtWidgets.QLabel(lab))
            rail.addWidget(w)
        rail.addWidget(self.ann_bold)
        # the one thing picked, a figure or an artboard, in mm: typed to put it exactly
        self.pick_box = QtWidgets.QWidget()
        bl = QtWidgets.QGridLayout(self.pick_box)
        bl.setContentsMargins(0, 10, 0, 0)
        self.pick_title = QtWidgets.QLabel("Artboard")
        for head in (self.draw_title, self.pick_title):   # the rail's two headings
            f = head.font()
            f.setBold(True)
            head.setFont(f)
        bl.addWidget(self.pick_title, 0, 0, 1, 2)
        self.board_cols = QtWidgets.QComboBox()           # an artboard's width as a journal's figure
        self.board_cols.addItem("Custom width", 0.0)
        for name, mm in COLUMNS.items():
            self.board_cols.addItem(name, mm)
            self.board_cols.setItemData(self.board_cols.count() - 1, f"{mm:g} mm wide: a journal's {name} figure",
                                        QtCore.Qt.ItemDataRole.ToolTipRole)
        self.board_cols.setToolTip("Its width as a journal's figure: 1 column (85 mm), 1.5 (114) or 2 (174)")
        self.board_cols.activated.connect(lambda *_: self._board_width_picked())
        bl.addWidget(self.board_cols, 1, 0, 1, 2)
        self.pick_mm = {}
        for key, lab in (("x", "x"), ("y", "y"), ("w", "w"), ("h", "h")):
            box = QtWidgets.QDoubleSpinBox(decimals=1, minimum=0 if key in "xy" else 1, maximum=SIDE_MM[1],
                                           suffix=" mm")
            box.setKeyboardTracking(False)
            box.setToolTip({"x": "From the page's left edge", "y": "From the page's top edge",
                            "w": "Its width", "h": "Its height"}[key])
            box.valueChanged.connect(lambda *_, k=key: self._pick_typed(k))
            row = 2 + "xywh".index(key)
            bl.addWidget(QtWidgets.QLabel(lab), row, 0)
            bl.addWidget(box, row, 1)
            self.pick_mm[key] = box
        self.keep_shape = QtWidgets.QCheckBox("Keep its shape")
        self.keep_shape.setToolTip("Typing its width changes its height to match, and the other way round")
        bl.addWidget(self.keep_shape, 6, 0, 1, 2)
        # its room kept while hidden: showing it as something is picked (each one drawn) would widen
        # the rail, and move the page; so are the rows only a figure or only an artboard has
        for w in (self.pick_box, self.board_cols, self.keep_shape):
            keep = w.sizePolicy()
            keep.setRetainSizeWhenHidden(True)
            w.setSizePolicy(keep)
        self.pick_box.hide()
        rail.addWidget(self.pick_box)
        rail.addStretch(1)
        self.btn_align = QtWidgets.QToolButton(text="Align")
        self.btn_align.setToolTip("Align the figures picked, or distribute them with even gaps (pick two or more)")
        self.btn_align.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(self.btn_align)
        self._align_acts = {}
        for row in ALIGN:
            if row is None:
                menu.addSeparator()
                continue
            self._align_acts[row[0]] = menu.addAction(row[1])
            self._align_acts[row[0]].triggered.connect(lambda _=False, how=row[0]: self.align(how))
        menu.addSeparator()
        self.act_plots = menu.addAction("Align by plot area, not the figures' edges")
        self.act_plots.setCheckable(True)
        self.act_plots.setChecked(True)
        self.btn_align.setMenu(menu)
        bar.insertWidget(2, self.btn_align)               # after Page and Open its chart: it moves figures
        self.btn_arrange = QtWidgets.QToolButton(text="Arrange")
        self.btn_arrange.setToolTip("Put the figures picked in a grid, make them and their plots the same size, "
                                    "duplicate them, or bring them to the front")
        self.btn_arrange.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        am = QtWidgets.QMenu(self.btn_arrange)
        am.setToolTipsVisible(True)
        gform = QtWidgets.QWidget()
        gl = QtWidgets.QGridLayout(gform)
        gl.setContentsMargins(12, 8, 12, 8)
        gl.addWidget(QtWidgets.QLabel("<b>Grid</b> of the figures picked, in reading order"), 0, 0, 1, 2)
        self.grid_cols = QtWidgets.QSpinBox(minimum=1, maximum=8, value=2)
        self.grid_gap = QtWidgets.QDoubleSpinBox(decimals=1, minimum=0, maximum=50, value=6, singleStep=1, suffix=" mm")
        self.grid_fill = QtWidgets.QCheckBox("Fill their artboard")
        self.grid_fill.setToolTip("Each figure made the size of its cell, the cells filling the artboard they're in "
                                  "(the page's margins, if that's the page); else each keeps its size")
        self.grid_same = QtWidgets.QCheckBox("Plots the same size")
        self.grid_same.setToolTip("Every plot the same size and in the same place in its figure: the axes line up "
                                  "across the grid")
        self.grid_line = QtWidgets.QCheckBox("Line up by plot area")
        self.grid_line.setToolTip("Each column's plots start at the same left edge, each row's at the same top")
        for box in (self.grid_fill, self.grid_same, self.grid_line):
            box.setChecked(True)
        gl.addWidget(QtWidgets.QLabel("Columns"), 1, 0)
        gl.addWidget(self.grid_cols, 1, 1)
        gl.addWidget(QtWidgets.QLabel("Gap"), 2, 0)
        gl.addWidget(self.grid_gap, 2, 1)
        for i, box in enumerate((self.grid_fill, self.grid_same, self.grid_line)):
            gl.addWidget(box, 3 + i, 0, 1, 2)
        self.btn_grid = QtWidgets.QPushButton("Arrange")
        self.btn_grid.clicked.connect(lambda: (am.close(), self.arrange_grid()))
        gl.addWidget(self.btn_grid, 6, 0, 1, 2)
        grid_act = QtWidgets.QWidgetAction(am)
        grid_act.setDefaultWidget(gform)
        am.addAction(grid_act)
        am.addSeparator()
        self._arr_acts = {}
        for key, text, tip in (
                ("plot", "Same plot size", "Every figure picked the size of the one you picked first, its plot the "
                                           "same size and in the same place in it"),
                ("width", "Same width", "Every figure picked as wide as the one you picked first"),
                ("height", "Same height", "Every figure picked as tall as the one you picked first")):
            self._arr_acts[key] = am.addAction(text, lambda key=key: self.same_size(key))
            self._arr_acts[key].setToolTip(tip)
        am.addSeparator()
        for key, text, keys, f in (("dup", "Duplicate", "Ctrl+D", self.duplicate),
                                   ("front", "Bring to front", "", lambda: self.restack_picked(True)),
                                   ("back", "Send to back", "", lambda: self.restack_picked(False))):
            self._arr_acts[key] = am.addAction(text, f)
            if keys:                                      # shown here; the page itself takes the key (_View)
                self._arr_acts[key].setShortcut(QtGui.QKeySequence(keys))
                self._arr_acts[key].setShortcutContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        self._arr_acts["dup"].setToolTip("A copy of what's picked, 5 mm along")
        am.aboutToShow.connect(self._arrange_menu)
        self.btn_arrange.setMenu(am)
        bar.insertWidget(3, self.btn_arrange)
        self._order: list = []                            # the figures picked, in the order they were picked
        self.moving: Panel | None = None                  # the figure the mouse is dragging: it catches on edges
        self.dragging = False                             # the mouse is down on the page, in Select
        self._todo: list[Panel] = []                      # figures to draw again, one at a time (draw_soon)
        self._draw_timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._draw_timer.timeout.connect(self._draw_next)
        self._sharp = QtCore.QTimer(self, singleShot=True, interval=200)       # once a zoom settles
        self._sharp.timeout.connect(self._sharpen)
        self._was: dict | None = None                     # the page as last kept, to undo (see _now)
        self._undoing = False
        self.on_step = None                               # f(before, after, tag): a change, for Analysis's undo
        self._show_color()
        self.ann_width.valueChanged.connect(lambda v: self._restyle_picked(width=v))
        self.ann_size.valueChanged.connect(lambda v: self._restyle_picked(size=v))
        self.ann_bold.toggled.connect(lambda on: self._restyle_picked(bold=on))
        self.tools.buttonClicked.connect(lambda *_: self._tool_changed())
        self.annotations: list = []
        self.drawing: AnnShape | None = None
        self.scene = QtWidgets.QGraphicsScene(self)
        self.view = _View(self.scene, self)
        self._body = QtWidgets.QHBoxLayout()              # the page, and the picked figure's settings beside it
        self._body.addWidget(rail_box)
        self._body.addWidget(self.view, 1)
        lay.addLayout(self._body, 1)
        self.sheet = self.scene.addRect(QtCore.QRectF(), QtGui.QPen(QtGui.QColor(SHEET_EDGE[LIGHT])),
                                        QtGui.QBrush(QtGui.QColor("white")))
        self.sheet.setZValue(-100)
        self.hint = self.scene.addText("Send figures here from Single Plot (Send to Canvas).")
        self.hint.setDefaultTextColor(QtGui.QColor(HINT[LIGHT]))
        self._guides = [self.scene.addLine(QtCore.QLineF(), QtGui.QPen(QtGui.QColor(GUIDE), 0)) for _ in (0, 1)]
        for g in self._guides:                            # shown where a dragged figure lines up (snapped)
            g.setZValue(200)
            g.setAcceptedMouseButtons(QtCore.Qt.MouseButton.NoButton)
            g.hide()
        self.panels: list[Panel] = []
        self.boards_exported = 0                          # artboards exported on their own (the quest asks for one)
        self.paper.currentTextChanged.connect(self._paper)
        self.page_w.valueChanged.connect(lambda *_: self.set_page(size=(self.page_w.value(), self.page_h.value())))
        self.page_h.valueChanged.connect(lambda *_: self.set_page(size=(self.page_w.value(), self.page_h.value())))
        self.letters.toggled.connect(lambda *_: (self.scene.update(), self.changed()))
        self.btn_edit.clicked.connect(lambda: self.edit(self._one()))
        self.btn_fit.clicked.connect(self.fit)
        self.btn_in.clicked.connect(lambda: self._zoom_center(1.25))
        self.btn_out.clicked.connect(lambda: self._zoom_center(0.8))
        self.btn_export.clicked.connect(self.export)
        self.btn_image.clicked.connect(self.add_image_dialog)
        self.view.setAcceptDrops(True)
        self.setAcceptDrops(True)
        self.scene.selectionChanged.connect(self._picked)
        self._paper(self.paper.currentText())
        self._picked()
        self._page_board()
        self._fresh()

    def _page_board(self) -> None:
        """A new canvas starts as one artboard: the whole page."""
        w, h = self.paper_mm()
        self._add_annotation({"kind": "artboard", "x0": 0, "y0": 0, "x1": w, "y1": h, "color": ARTBOARD})

    def _paper(self, name: str) -> None:
        if name in PAPERS:                                # Custom: the size stays, to type your own
            self.set_page(name)

    def set_page(self, paper: str | None = None, size=None) -> None:
        """The page as a paper, or a width and height of its own (mm)."""
        name, (w, h) = figpage.page_of(paper, size)
        for box, put, v in ((self.paper, self.paper.setCurrentText, name), (self.page_w, self.page_w.setValue, int(w)),
                            (self.page_h, self.page_h.setValue, int(h))):
            box.blockSignals(True)                        # shown, not asked for again
            put(v)
            box.blockSignals(False)
        was = QtCore.QRectF(0, 0, *self.paper_mm())
        for a in self.artboards():                        # one that fills the page stays the page's size
            r = a.rect_mm()
            if all(abs(u - v) < 0.5 for u, v in ((r.x(), 0), (r.y(), 0), (r.width(), was.width()),
                                                  (r.height(), was.height()))):
                a.set_rect_mm(0, 0, round(w), round(h))
        self.btn_page.setText(f"Page: {name}, {int(w)} × {int(h)} mm")
        self.sheet.setRect(0, 0, w * PX, h * PX)
        self.show_picked()                                # (its boxes, if it's the one picked)
        CS.FIG_MM = self.arriving_width()                 # charts preview their print at the width they arrive at
        self.scene.setSceneRect(-40, -40, w * PX + 80, h * PX + 80)
        self.hint.setPos(MARGIN * PX, MARGIN * PX)
        self.fit()
        self.changed("page")

    def paper_mm(self) -> tuple[float, float]:
        r = self.sheet.rect()
        return r.width() / PX, r.height() / PX

    def _zoom_center(self, k: float) -> None:
        self.view.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.view.zoom_by(k)
        self.view.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def fit(self) -> None:
        self.view.fitInView(self.sheet, QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        self._fit_scale = self.view.transform().m11()     # 100%: the whole page in view
        self.zoomed()

    def zoomed(self) -> None:
        """The zoom changed: say how much now; draw the figures sharp at it once it settles."""
        fit = getattr(self, "_fit_scale", None) or self.view.transform().m11()
        self.zoom_label.setText(f"{self.view.transform().m11() / fit * 100:.0f}%")
        self._sharp.start()

    def follow_charts(self) -> None:
        """Figures sent from a chart that's kept up to date (its Chart tab): made again from the
        chart as it is now, each in its place, if it's changed."""
        charts = {getattr(c, "name", ""): c for c in self.page.chart_list.charts()}
        opened = getattr(self.page.single_plot, "_replacing", None) or []   # opened from here into Single Plot
        for p in list(self.panels):
            d = p.data or {}
            c = charts.get(d.get("chart")) if d.get("live") else None
            if c is None or not (getattr(c, "follow", False) or p in opened):
                continue
            try:
                if c.stale:
                    c.redraw()
                spec, data = F.from_chart(c, plot=d.get("plot") if len(c.plots()) > 1 else None)
            except Exception:
                continue
            data["live"] = True                           # in its chart's look, as Single Plot shows it, its size kept
            new = F.sent_figure(spec, data, getattr(c, "look", None), p.spec["w_mm"], p.spec["h_mm"])
            if data == p.data and p.sent == new:
                continue
            self.add_panel(new, data, edited=p)           # (the page's shared look, as any figure sent)

    def showEvent(self, ev):
        super().showEvent(ev)                             # (no settings beside the page: a figure's look is set
        self.follow_charts()                              # in Single Plot, its one place; Open its chart goes there)
        QtCore.QTimer.singleShot(0, self.fit)
        self._draw_timer.start()                          # what changed while it was out of sight

    # -- drawing the figures: one at a time, between what the mouse and the keys ask for ---------
    def draw_soon(self, p: Panel) -> None:
        """This figure drawn again when there's a moment: never several in a row with the window
        stuck, and not at all while the page is out of sight."""
        if p not in self._todo:
            self._todo.append(p)
        if self.isVisible():
            self._draw_timer.start()

    def _draw_next(self) -> None:
        self._todo = [p for p in self._todo if p in self.panels]
        if not self._todo or not self.isVisible():
            return
        if QtWidgets.QApplication.mouseButtons() != QtCore.Qt.MouseButton.NoButton:
            self._draw_timer.start(60)                    # mid-drag: after it
            return
        seen = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        p = next((q for q in self._todo if q.sceneBoundingRect().intersects(seen)), self._todo[0])
        self._todo.remove(p)                              # the ones in view first
        p.draw_now()
        if self._todo:
            self._draw_timer.start(0)

    def _sharpen(self) -> None:
        """The zoom settled: the figures that would look soft at it (or have far more pixels
        than it shows) are drawn again; the rest are left as they are."""
        for p in self.panels:
            if p.soft():
                self.draw_soon(p)

    def handle(self) -> float:
        """A handle's side in scene units: HANDLE pixels on the screen at this zoom (16 at most)."""
        return min(HANDLE / max(self.view.transform().m11(), 1e-6), 16.0)

    # -- lining figures up -------------------------------------------------------------------
    def snapped(self, p: Panel, pos: QtCore.QPointF) -> QtCore.QPointF:
        """Where a figure dragged to `pos` settles: on whole mm, or caught where its sides or its
        middle (or its plot's sides) line up with another figure's, an artboard's, the page's
        margins or its middle, a line showing which. Not with Alt held, nor with other things
        picked too."""
        out, shown = [round(pos.x() / PX) * PX, round(pos.y() / PX) * PX], [None, None]
        free = QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.AltModifier
        if not free and len(self.scene.selectedItems()) <= 1:
            near = SNAP / max(self.view.transform().m11(), 1e-6)
            page = (self.sheet.rect().width(), self.sheet.rect().height())
            for k in (0, 1):
                at = pos.x() if k == 0 else pos.y()
                there = [(MARGIN * PX, "side"), (page[k] - MARGIN * PX, "side"), (page[k] / 2, "mid")]
                there += [ln for q in self.panels if q is not p for ln in q.lines(k)]
                for a in self.artboards():                # an artboard's sides and middle
                    r = a.rect_mm()
                    lo, n = (r.x(), r.width()) if k == 0 else (r.y(), r.height())
                    there += [(lo * PX, "side"), ((lo + n) * PX, "side"), ((lo + n / 2) * PX, "mid")]
                best = None
                for mine, kind in p.lines(k, at):
                    for v, kind2 in there:
                        if kind == kind2 and abs(v - mine) <= near and (best is None or abs(v - mine) < abs(best[0])):
                            best = (v - mine, v)
                if best is not None:
                    out[k], shown[k] = round((at + best[0]) / PX, 2) * PX, best[1]
        self._show_guides(shown)
        return QtCore.QPointF(*out)

    def _show_guides(self, at) -> None:
        r = self.sheet.rect()
        for k, (g, v) in enumerate(zip(self._guides, at)):
            g.setVisible(v is not None)
            if v is not None:
                g.setLine(*((v, r.top(), v, r.bottom()) if k == 0 else (r.left(), v, r.right(), v)))

    def dropped(self) -> None:
        """The mouse let go: nothing is being dragged now, and what it changed is kept, to undo."""
        self.moving, self.dragging = None, False
        self._show_guides((None, None))
        for p in self.panels:                             # (dragged with others, a label may have slipped)
            self.carry_labels(p, all_=True)
        self.show_picked()
        self.changed()

    def nudge(self, dx: int, dy: int, mm: float) -> bool:
        """What's picked moved `mm` across or down (the arrow keys); False if nothing is."""
        got = [it for it in self.scene.selectedItems() if it in self.panels or it in self.annotations]
        for it in got:
            it.moveBy(dx * mm * PX, dy * mm * PX)
        if got:
            for p in self.panels:
                self.carry_labels(p, all_=True)
            self.relabel()
            self.show_picked()
            self.changed("nudge")
        return bool(got)

    def align(self, how: str) -> None:
        """The figures picked lined up (ALIGN: by their plots if that's ticked, else their outer
        edges), or spaced with even gaps between the first and the last."""
        got = self.picked()
        if len(got) < 2:
            return
        by_plot = self.act_plots.isChecked() and how not in ("across", "down")

        def box(p: Panel) -> tuple[float, float, float, float]:     # left, top, right, bottom (scene units)
            s, x, y = p.size(), p.pos().x(), p.pos().y()
            if by_plot and p.axes is not None:
                x0, y0, w, h = p.axes
                return (x + x0 * s.width(), y + (1 - y0 - h) * s.height(),
                        x + (x0 + w) * s.width(), y + (1 - y0) * s.height())
            return x, y, x + s.width(), y + s.height()

        boxes = [box(p) for p in got]
        if how in ("across", "down"):
            k = 0 if how == "across" else 1
            order = sorted(range(len(got)), key=lambda i: boxes[i][k])
            room = max(b[k + 2] for b in boxes) - boxes[order[0]][k] - sum(b[k + 2] - b[k] for b in boxes)
            at, gap = boxes[order[0]][k], room / (len(got) - 1)
            moves = []
            for i in order:
                moves.append((got[i], at - boxes[i][k]))
                at += boxes[i][k + 2] - boxes[i][k] + gap
        else:
            k, f = {"left": (0, 0.0), "center": (0, 0.5), "right": (0, 1.0),
                    "top": (1, 0.0), "middle": (1, 0.5), "bottom": (1, 1.0)}[how]
            lo, hi = min(b[k] for b in boxes), max(b[k + 2] for b in boxes)
            to = lo + f * (hi - lo)
            moves = [(p, to - (b[k] + f * (b[k + 2] - b[k]))) for p, b in zip(got, boxes)]
        for p, d in moves:
            p.moveBy(d if k == 0 else 0.0, d if k == 1 else 0.0)
        self.relabel()
        self.show_picked()
        self.changed()

    # -- undo ----------------------------------------------------------------------------------
    def _now(self) -> dict:
        """The page as it is, to come back to: its figures and drawings themselves, each with
        what it has now (a figure's numbers aren't copied: they're replaced, never changed)."""
        return {"paper": self.paper.currentText(), "size": self.paper_mm(), "letters": self.letters.isChecked(),
                "links": dict(self.links), "look": dict(self.page_look),
                "panels": [(p, F.clone(p.spec), p.data, p.linked, p.pos().x(), p.pos().y(), p.sent) for p in self.panels],
                "anns": [(a, a.state()) for a in self.annotations]}

    @staticmethod
    def _same(a: dict, b: dict) -> bool:
        pa, pb = a["panels"], b["panels"]
        return (len(pa) == len(pb)
                and all(x[0] is y[0] and x[2] is y[2] and x[1] == y[1] and x[3:] == y[3:] for x, y in zip(pa, pb))
                and all(a[k] == b[k] for k in a if k != "panels"))

    def changed(self, tag: str | None = None) -> None:
        """Something on the page was changed by hand: how it was before is kept, to undo.
        Changes with the same `tag` within a second of each other (the arrow keys, a size being
        dialled) are one step."""
        if self._was is None or self._undoing:
            return
        now = self._now()
        if self._same(now, self._was):
            return
        if self.on_step is not None:
            self.on_step(self._was, now, tag)
        self._was = now

    def _put(self, s: dict) -> None:
        """The page as it was at `s` (a _now): the same figures and drawings put back as they
        were. Linked figures then follow the DataPad as it is now."""
        self._undoing = True
        try:
            if s["paper"] != self.paper.currentText() or tuple(s["size"]) != self.paper_mm():
                self.set_page(s["paper"], s["size"])
            self.links, self.page_look = dict(s["links"]), dict(s["look"])
            for old, new in ((self.panels, [r[0] for r in s["panels"]]), (self.annotations, [r[0] for r in s["anns"]])):
                for it in old:
                    if it not in new:
                        self.scene.removeItem(it)
                for it in new:
                    if it.scene() is None:
                        self.scene.addItem(it)
            self.panels, self.annotations = [r[0] for r in s["panels"]], [r[0] for r in s["anns"]]
            for p, spec, data, linked, x, y, sent in s["panels"]:
                if p.spec != spec or p.data is not data:
                    p.spec, p.data = F.clone(spec), data
                    p.rerender()
                elif p.soft():
                    self.draw_soon(p)
                p.linked, p.sent = linked, sent
                p.setPos(x, y)
            for a, state in s["anns"]:
                a.put(state)
            self._restack()
        finally:
            self._undoing = False
        self.moving = None
        self.relabel()
        self.data_changed()
        self._was = self._now()
        self._picked()
        self._show_look()

    def _fresh(self) -> None:
        """A page just opened: what's on it is where changes start from."""
        self._was = self._now()

    # -- panels -----------------------------------------------------------------------------
    def add_panel(self, spec: dict, data: dict, at: tuple[float, float] | None = None,
                  linked: bool = True, edited: "Panel | None" = None) -> Panel:
        """A figure put on the page (at (x, y) mm, else the next free place), or sent again into
        `edited`'s place. The sections of the look the page shares (linked_keys) are made the
        page's: a figure sent again with any of them changed from how it was last sent (you
        changed them in Single Plot) makes them the page's, and every figure follows."""
        spec = F.on_page(spec, data)
        image = spec.get("kind") == "image"
        sent = None if image else spec                    # as it came, to tell what a later send changed
        mine = edited is not None and edited in self.panels
        charts = [q for q in self.panels if q.spec.get("kind") != "image" and q is not edited]
        if not image and not self._restoring:             # the linked sections, the same everywhere
            keys = self.linked_keys()
            if mine:
                before = edited.sent or edited.spec
                changed = {k: spec[k] for k in keys if k in spec and spec.get(k) != before.get(k)}
                if changed:
                    self.set_look(changed, but=edited)    # you changed this one's: the others follow
            elif not charts:
                self._take_look(spec)                     # the first figure sets the page's
            spec = {**spec, **{k: v for k, v in self.page_look.items() if k in keys}}
        if mine:
            for k in ("pad_mm",):                         # where its plot sits (Same plot size): the page's doing
                if k in edited.spec and k not in spec:
                    spec[k] = edited.spec[k]
            edited.spec, edited.data, edited.sent = spec, data, sent
            edited.rerender()
            self.relabel()
            self._show_look()
            self.changed("add")
            return edited
        p = Panel(self, spec, data, linked)
        p.sent = sent
        self.scene.addItem(p)
        x, y = at if at else self._free_spot(spec)
        p.setPos(x * PX, y * PX)
        self.panels.append(p)
        self._restack()
        self.relabel()
        if not self._restoring:
            self._show_look()
            self.changed("add")
        return p

    # -- images -----------------------------------------------------------------------------
    def add_image_dialog(self) -> None:
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Add images", "", "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.svg *.pdf)")
        for p in paths:
            self.add_image(p)

    def add_image(self, path: str) -> Panel | None:
        try:
            png, w, h = image_png(path)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Add image", f"Couldn't read {Path(path).name}: {e}")
            return None
        spec, data = F.image_spec(png, w, h, width_mm=min(100.0, self.paper_mm()[0] - 2 * MARGIN))
        spec["title"] = Path(path).name
        return self.add_panel(spec, data, linked=False)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for url in ev.mimeData().urls():
            if url.isLocalFile():
                self.add_image(url.toLocalFile())

    def arriving_width(self) -> float:
        """How wide a figure sent here arrives, in mm: two fit side by side between the page's
        margins (and no wider than a chart's figure is made, 120)."""
        return round(max(40.0, min(120.0, (self.paper_mm()[0] - 2 * MARGIN - 6.0) / 2)), 1)

    def covered(self, p: "Panel") -> bool:
        """Does this figure share some of the page with another (no room was left for it)?"""
        box = lambda q: (q.pos().x() / PX, q.pos().y() / PX, q.spec["w_mm"], q.spec["h_mm"])
        return any(figpage._overlap(box(p), box(q)) for q in self.panels if q is not p)

    def _free_spot(self, spec) -> tuple[float, float]:
        """The next place along the rows, left to right, top to bottom."""
        taken = [(p.pos().x() / PX, p.pos().y() / PX, p.spec["w_mm"], p.spec["h_mm"]) for p in self.panels]
        return figpage.free_spot(spec, taken, self.paper_mm())

    def relabel(self) -> None:
        for p, letter in zip(self.panels, figpage.letters([(p.pos().x() / PX, p.pos().y() / PX)
                                                         for p in self.panels])):
            p.letter = letter
        self.hint.setVisible(not self.panels)
        self.scene.update()

    def picked(self) -> list[Panel]:
        return [p for p in self.panels if p.isSelected()]

    def _one(self) -> Panel | None:
        got = self.picked()
        return got[0] if len(got) == 1 else None

    def _picked(self) -> None:
        got = self.picked()
        n = len(got)
        new = sorted((p for p in got if p not in self._order), key=lambda p: (p.pos().y(), p.pos().x()))
        self._order = [p for p in self._order if p in got] + new     # the first picked: what Same … copies
        one = self._one()
        self.btn_edit.setEnabled(one is not None and self.page.single_plot.chart_of(one) is not None)
        self.show_picked()
        self.btn_align.setEnabled(n > 1)
        for how in ("across", "down"):                    # even gaps: between three or more
            self._align_acts[how].setEnabled(n > 2)

    # -- the look the figures share: sections linked across the page (figspec.SECTIONS) ----------
    def linked_keys(self) -> list[str]:
        return figpage.linked_keys(self.links)

    def _take_look(self, spec: dict) -> None:
        """The page's shared look from this figure (the first on the page)."""
        self.page_look = F.look_of(spec, [sec for sec, on in self.links.items() if on and sec in F.SECTIONS])

    def set_look(self, look: dict, but: "Panel | None" = None) -> None:
        """These look settings on every figure (but `but`, which has them already); those of
        linked sections become the page's, for figures added later."""
        keys = set(self.linked_keys())
        self.page_look.update({k: v for k, v in look.items() if k in keys})
        for p in self.panels:
            if p is but or p.spec.get("kind") == "image":
                continue
            new = {**p.spec, **look}
            if new != p.spec:
                p.spec = new
                p.rerender()
        self.scene.update()
        self._show_look()
        self.changed("look")

    def set_link(self, section: str, on: bool, look: dict | None = None) -> None:
        """Make a section the same on every figure (from `look`, the figure you're on, else the
        first), or let each figure keep its own."""
        self.links = {**self.links, section: bool(on)}
        self._show_look()
        self.changed("look")
        if not on:
            return
        if look is None:
            charts = [p for p in self.panels if p.spec.get("kind") != "image"]
            look = F.look_of(charts[0].spec, (section,)) if charts else {}
        if look:
            self.set_look(look)

    def edit(self, p: Panel | None) -> None:
        """A figure double-clicked: the chart it was sent from opens in Single Plot, live, if it's
        still there (to change what it shows and how it looks; Send to Canvas puts it back in its place)."""
        if p is not None:
            self.page.single_plot.reopen_chart(p)

    def remove_picked(self) -> None:
        gone = self.picked()
        for p in gone:
            self.scene.removeItem(p)
            self.panels.remove(p)
        for a in [a for a in self.annotations if a.isSelected()]:
            self.remove_annotation(a)
        for t in self._labels():                          # (its labels stay, free; Undo puts them back on it)
            if t.on in gone:
                t.catch(None)
        self.relabel()
        self._show_look()
        self.changed()

    # -- annotations ------------------------------------------------------------------------
    def tool(self) -> str:
        return next((k for k, b in self._tool_btn.items() if b.isChecked()), "select")

    def set_tool(self, key: str) -> None:
        self._tool_btn[key].setChecked(True)
        self._tool_changed()

    def _tool_changed(self) -> None:
        drawing = self.tool() != "select"
        self.view.setDragMode(QtWidgets.QGraphicsView.DragMode.NoDrag if drawing
                              else QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        self.view.viewport().setCursor(QtCore.Qt.CursorShape.IBeamCursor if self.tool() == "text"
                                       else QtCore.Qt.CursorShape.CrossCursor if drawing
                                       else QtCore.Qt.CursorShape.ArrowCursor)

    def start_drawing(self, tool: str, at: QtCore.QPointF) -> None:
        if tool == "text":
            t = AnnText(self, "Text", self.ann_size.value(), self.ann_color, self.ann_bold.isChecked())
            self.scene.addItem(t)
            t.setPos(at)
            t.catch(self.corner_near(at))                 # clicked on a figure's corner: its panel letter
            self.annotations.append(t)
            self.set_tool("select")
            t.setSelected(True)
            t.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextEditorInteraction)
            t.setFocus()
            cur = t.textCursor()
            cur.select(QtGui.QTextCursor.SelectionType.Document)
            t.setTextCursor(cur)
            return
        self.drawing = AnnShape(self, tool, at, at, self.ann_color, self.ann_width.value())
        self.scene.addItem(self.drawing)

    def end_drawing(self, at: QtCore.QPointF) -> None:
        d, self.drawing = self.drawing, None
        d.set_end(at)
        if (d.p1 - d.p0).manhattanLength() < 3:          # just a click: nothing drawn
            self.scene.removeItem(d)
            return
        if d.kind == "artboard":
            r = d.rect_mm()
            d.set_rect_mm(round(r.x()), round(r.y()), max(1, round(r.width())), max(1, round(r.height())))
            self.set_tool("select")                       # its size is typed next, or a figure put in it
        self.annotations.append(d)
        self.scene.clearSelection()
        d.setSelected(True)
        self.changed()

    # -- artboards: areas of the page, in mm, that a figure put in fills --------------------------
    def artboards(self) -> list:
        return [a for a in self.annotations if isinstance(a, AnnShape) and a.kind == "artboard"]

    def _picked_board(self):
        picked = [a for a in self.annotations if a.isSelected()]
        return picked[0] if len(picked) == 1 and picked[0] in self.artboards() else None

    def _picked_one(self):
        """The one thing picked, when it's a figure or an artboard (else None)."""
        got = [it for it in self.scene.selectedItems() if it in self.panels or it in self.annotations]
        return got[0] if len(got) == 1 and (got[0] in self.panels or got[0] in self.artboards()) else None

    def show_picked(self) -> None:
        """The picked figure's or artboard's place and size in the rail's boxes (hidden with none
        picked): an artboard's width as a journal's too, a figure's Keep its shape."""
        it = self._picked_one()
        self.pick_box.setVisible(it is not None)
        if it is None:
            return
        fig = isinstance(it, Panel)
        self.pick_title.setText("Figure" if fig else "Artboard")
        self.board_cols.setVisible(not fig)
        self.keep_shape.setVisible(fig)
        r = self.rect_mm(it)
        for key, v in (("x", r.x()), ("y", r.y()), ("w", r.width()), ("h", r.height())):
            box = self.pick_mm[key]
            box.blockSignals(True)
            box.setMinimum((-SIDE_MM[1] if fig else 0.0) if key in "xy" else (MIN_MM if fig else 1.0))
            box.setValue(v)
            box.blockSignals(False)
        if not fig:
            self.board_cols.setCurrentIndex(max(0, self.board_cols.findData(round(r.width(), 1))))

    def rect_mm(self, it) -> QtCore.QRectF:
        """Where a figure or a drawing is on the page, in mm."""
        if isinstance(it, Panel):
            return QtCore.QRectF(it.pos().x() / PX, it.pos().y() / PX, it.spec["w_mm"], it.spec["h_mm"])
        return it.rect_mm()

    def _pick_typed(self, key: str) -> None:
        """A place or size typed in the rail: the picked figure or artboard put there (an artboard's
        figures and labels going with it)."""
        it = self._picked_one()
        if it is None:
            return
        v = {k: b.value() for k, b in self.pick_mm.items()}
        if isinstance(it, Panel):
            w0, h0 = it.spec["w_mm"], it.spec["h_mm"]
            w, h = v["w"], v["h"]
            if self.keep_shape.isChecked() or it.spec.get("kind") == "image":     # (a picture keeps its shape)
                if key == "w":
                    h = round(h0 * w / w0, 1)
                elif key == "h":
                    w = round(w0 * h / h0, 1)
            it.setPos(v["x"] * PX, v["y"] * PX)
            self.resize_to(it, w, h)
        else:
            old = it.rect_mm()
            inside = [(q, q.pos()) for q in self.contents(it, drawings=True)]
            it.set_rect_mm(v["x"], v["y"], v["w"], v["h"])
            d = QtCore.QPointF((v["x"] - old.x()) * PX, (v["y"] - old.y()) * PX)
            for q, at in inside:                          # its figures, then its labels and shapes, with it
                q.setPos(at + d)
        self.relabel()
        self.show_picked()
        self.changed("size")

    def _board_width_picked(self) -> None:
        mm = float(self.board_cols.currentData() or 0.0)
        if mm:
            self.pick_mm["w"].setValue(mm)                # (typed, as if by hand)

    def resize_to(self, p: Panel, w: float, h: float) -> None:
        """A figure made w × h mm, its top left where it is; its text and lines stay the pt they are."""
        w, h = round(max(MIN_MM, min(SIDE_MM[1], w)), 2), round(max(MIN_MM, min(SIDE_MM[1], h)), 2)
        if (w, h) == (p.spec["w_mm"], p.spec["h_mm"]):
            return
        p.prepareGeometryChange()
        p.spec = dict(p.spec, w_mm=w, h_mm=h)
        p.rerender()

    def contents(self, a, drawings: bool = False) -> list:
        """What's in artboard a: the figures whose middle is in it, left to right, then (drawings)
        the labels and shapes whose middle is. Not other artboards."""
        r = a.rect_mm()
        mid = lambda it: it.sceneBoundingRect().center() / PX
        inside = [p for p in self.panels if r.contains(mid(p))]
        inside = sorted(inside, key=lambda p: (p.pos().x(), p.pos().y()))
        if drawings:
            inside += [d for d in self.annotations if d is not a and d not in self.artboards() and r.contains(mid(d))]
        return inside

    def board_at(self, p: "Panel"):
        """The artboard a figure is in, else None."""
        return next((a for a in reversed(self.artboards()) if p in self.contents(a)), None)

    def remove_annotation(self, a) -> None:
        if a in self.annotations:
            self.annotations.remove(a)
            self.scene.removeItem(a)

    def _show_color(self) -> None:
        pix = QtGui.QPixmap(16, 16)
        pix.fill(self.shown(self.ann_color))            # as it looks on the page
        self.btn_color.setIcon(QtGui.QIcon(pix))

    def _pick_color(self) -> None:
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.ann_color), self, "Drawing color")
        if c.isValid():
            self.ann_color = c.name()
            self._show_color()
            self._restyle_picked(color=self.ann_color)

    def _restyle_picked(self, **kw) -> None:
        for a in self.annotations:
            if not a.isSelected():
                continue
            if isinstance(a, AnnText):
                for k in ("color", "size", "bold", "width"):
                    if k in kw:
                        setattr(a, k, kw[k])
                a.restyle()
            else:
                for k in ("color", "width"):
                    if k in kw:
                        setattr(a, "fill" if a.kind == "artboard" and k == "color" else k, kw[k])
                a.prepareGeometryChange()
                a.update()
        self.changed("style")

    def _add_annotation(self, d: dict, panels: list | None = None):
        """A drawing as a state() had it; a label caught on the figure numbered d["on"] in
        `panels` (else the page's figures)."""
        if d.get("kind") == "text":
            t = AnnText(self, d.get("text", ""), float(d.get("size", 10)), d.get("color", "#000000"),
                        bool(d.get("bold")), float(d.get("width", 0.0)))
            t.setPos(d["x_mm"] * PX, d["y_mm"] * PX)
            t.on = self.panel_at_index(d.get("on"), panels)
            self.scene.addItem(t)
            self.annotations.append(t)
            return t
        a = AnnShape(self, d["kind"], QtCore.QPointF(d["x0"] * PX, d["y0"] * PX),
                     QtCore.QPointF(d["x1"] * PX, d["y1"] * PX), d.get("color", "#000000"),
                     float(d.get("width", 1.0)))
        a.fill = d.get("fill", "#ffffff")
        self.scene.addItem(a)
        self.annotations.append(a)
        return a

    def data_changed(self) -> None:
        """The DataPad changed: the linked figures follow."""
        pad = self.page.pad_view
        for p in self.panels:
            if p.spec.get("kind") in ("image", "curves") or not F.columns_used(p.spec):
                continue
            if p.linked and all(c in pad.pad.names() for c in F.columns_used(p.spec)):
                new = pad.snapshot(F.columns_used(p.spec))
                if new != p.data:                         # drawn again only if its numbers changed
                    p.data = new
                    p.rerender()
        if self._was is not None and not self._undoing:
            self._was = self._now()                       # the table's doing, not a change to undo

    # -- labels caught on a figure's corner --------------------------------------------------
    def _labels(self) -> list:
        return [a for a in self.annotations if isinstance(a, AnnText)]

    def panel_at_index(self, k, panels: list | None = None):
        """The figure numbered k (a saved label's "on"), if there's one."""
        panels = self.panels if panels is None else panels
        return panels[k] if isinstance(k, int) and 0 <= k < len(panels) else None

    def corner_near(self, at: QtCore.QPointF):
        """The figure whose top left corner is within CATCH pixels (on the screen) of `at`, the
        nearest; else None."""
        near = CATCH / max(self.view.transform().m11(), 1e-6)
        best = min(((QtCore.QLineF(at, p.pos()).length(), p) for p in self.panels if p.spec.get("kind") != "image"),
                   default=None, key=lambda t: t[0])
        return best[1] if best is not None and best[0] <= near else None

    def carry_labels(self, p: Panel, all_: bool = False) -> None:
        """The labels caught on this figure's corner, put back on it (it moved). Those the mouse is
        dragging along with it are left to the mouse till it lets go (all_: every one)."""
        for t in getattr(self, "annotations", []):
            if isinstance(t, AnnText) and t.on is p and (all_ or not (self.dragging and t.isSelected())) \
                    and t.pos() != p.pos():
                t.setPos(p.pos())

    # -- arranging the figures picked ----------------------------------------------------------
    def _arrange_menu(self) -> None:
        n = len(self.picked())
        self.btn_grid.setEnabled(n > 1)
        for key in ("plot", "width", "height"):
            self._arr_acts[key].setEnabled(n > 1)
        anything = any(it in self.panels or it in self.annotations for it in self.scene.selectedItems())
        for key in ("dup", "front", "back"):
            self._arr_acts[key].setEnabled(anything)

    def _first_picked(self) -> Panel | None:
        got = self.picked()
        return next((p for p in self._order if p in got), got[0] if got else None)

    def _reading(self, got: list) -> list:
        """These figures in reading order: rows top to bottom (as the panel letters), each left to right."""
        order = figpage.letters([(p.pos().x() / PX, p.pos().y() / PX) for p in got])
        return [p for _, p in sorted(zip(order, got), key=lambda t: (len(t[0]), t[0]))]

    def _margins(self, p: Panel, w: float, h: float) -> tuple[float, float, float, float]:
        """The room its text takes round its plot at w × h mm, laid out tightly: left, right, top,
        bottom, in mm (drawn here, once)."""
        spec = dict(p.spec, w_mm=w, h_mm=h)
        spec.pop("pad_mm", None)
        x0, y0, fw, fh = figpage.laid_out_axes(spec, p.data)
        return x0 * w, (1 - x0 - fw) * w, (1 - y0 - fh) * h, y0 * h

    def _same_plots(self, got: list, w: float, h: float) -> None:
        """These figures made w × h mm, each plot the same size and in the same place in its figure:
        the most room any of them needs round its plot, on each side, given to all."""
        charts = [p for p in got if p.spec.get("kind") != "image"]
        if not charts:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            room = [self._margins(p, w, h) for p in charts]
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        pad = [round(max(m[i] for m in room), 2) for i in range(4)]
        for p in charts:
            p.prepareGeometryChange()
            p.spec = dict(p.spec, w_mm=round(w, 2), h_mm=round(h, 2), pad_mm=pad)
            p.rerender()

    def same_size(self, how: str) -> None:
        """The figures picked made like the one picked first: as wide ("width"), as tall
        ("height"), or ("plot") the same size with their plots the same size, in the same place."""
        got, ref = self.picked(), self._first_picked()
        if len(got) < 2 or ref is None:
            return
        W, H = ref.spec["w_mm"], ref.spec["h_mm"]
        if how == "plot":
            self._same_plots(got, W, H)
            for p in got:                                 # (a picture: as big as fits in that size)
                if p.spec.get("kind") == "image":
                    k = min(W / p.spec["w_mm"], H / p.spec["h_mm"])
                    self.resize_to(p, p.spec["w_mm"] * k, p.spec["h_mm"] * k)
        else:
            for p in got:
                if p is ref:
                    continue
                w, h = (W, p.spec["h_mm"]) if how == "width" else (p.spec["w_mm"], H)
                if p.spec.get("kind") == "image":         # a picture keeps its shape
                    k = w / p.spec["w_mm"] if how == "width" else h / p.spec["h_mm"]
                    w, h = p.spec["w_mm"] * k, p.spec["h_mm"] * k
                self.resize_to(p, w, h)
        self.relabel()
        self.show_picked()
        self.changed("arrange")

    def arrange_grid(self) -> None:
        """The figures picked in a grid, in reading order, Grid's columns across with its gap
        between: filling the artboard they're in (the page's margins, for the page), each figure
        its cell's size; else each keeping its size, the grid from where the first one is. Plots
        the same size: as Same plot size. Line up by plot area: each column's plots start at one
        left edge, each row's at one top."""
        got = self._reading(self.picked())
        if len(got) < 2:
            return
        cols = min(self.grid_cols.value(), len(got))
        rows = -(-len(got) // cols)
        gap = self.grid_gap.value()
        board = self.board_at(got[0]) if self.grid_fill.isChecked() else None
        if board is not None:
            r = board.rect_mm()
            W, H = self.paper_mm()
            if r.x() <= 0.5 and r.y() <= 0.5 and r.width() >= W - 0.5 and r.height() >= H - 0.5:
                r = r.adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)     # the page: inside its margins
            x0, y0 = r.x(), r.y()
            cw, ch = (r.width() - (cols - 1) * gap) / cols, (r.height() - (rows - 1) * gap) / rows
            if min(cw, ch) < MIN_MM:
                QtWidgets.QMessageBox.information(self, "Grid", "The artboard is too small for that many figures: "
                                                  "make it bigger, or use fewer columns.")
                return
            for p in got:
                if p.spec.get("kind") == "image":         # a picture: as big as fits in its cell
                    k = min(cw / p.spec["w_mm"], ch / p.spec["h_mm"])
                    self.resize_to(p, p.spec["w_mm"] * k, p.spec["h_mm"] * k)
                elif not self.grid_same.isChecked():
                    self.resize_to(p, cw, ch)
            if self.grid_same.isChecked():
                self._same_plots(got, cw, ch)
        else:
            x0, y0 = min(p.pos().x() for p in got) / PX, min(p.pos().y() for p in got) / PX
            if self.grid_same.isChecked():
                ref = self._first_picked() or got[0]
                self._same_plots(got, ref.spec["w_mm"], ref.spec["h_mm"])
            cw, ch = max(p.spec["w_mm"] for p in got), max(p.spec["h_mm"] for p in got)
        cells = {}
        for i, p in enumerate(got):
            row, col = divmod(i, cols)
            cells[p] = (row, col)
            p.setPos((x0 + col * (cw + gap)) * PX, (y0 + row * (ch + gap)) * PX)
        if self.grid_line.isChecked() and not self.grid_same.isChecked():
            plot = {p: self._margins(p, p.spec["w_mm"], p.spec["h_mm"]) for p in got if p.spec.get("kind") != "image"}
            for k in (0, 1):                              # each column by its plots' left, each row by their top
                for line in range(cols if k == 0 else rows):
                    some = [p for p in plot if cells[p][1 - k] == line]
                    if len(some) < 2:
                        continue
                    edge = max(plot[p][0 if k == 0 else 2] for p in some)
                    for p in some:
                        d = (edge - plot[p][0 if k == 0 else 2]) * PX
                        p.moveBy(d if k == 0 else 0.0, d if k == 1 else 0.0)
        for p in got:
            self.carry_labels(p, all_=True)
        self.relabel()
        self.show_picked()
        self.changed("arrange")

    def select_all(self) -> None:
        """Every figure and drawing picked (not the artboards: they'd carry the rest along)."""
        boards = self.artboards()
        for it in self.panels + self.annotations:
            it.setSelected(it not in boards)

    def duplicate(self) -> None:
        """A copy of what's picked, 5 mm along, picked in its place; a label caught on a figure
        copied too goes on the copy."""
        figs = [p for p in self.panels if p.isSelected()]
        anns = [a for a in self.annotations if a.isSelected() and a not in self.artboards()]
        if not figs and not anns:
            return
        copies = {}
        self._restoring = True                            # as it is, not made alike again
        try:
            for p in figs:
                q = self.add_panel(F.clone(p.spec), p.data, (p.pos().x() / PX + 5, p.pos().y() / PX + 5), p.linked)
                q.sent = p.sent
                copies[p] = q
        finally:
            self._restoring = False
        new = list(copies.values())
        for a in anns:
            d = dict(a.state())
            for k in ("x0", "x1", "x_mm", "y0", "y1", "y_mm"):
                if k in d:
                    d[k] += 5
            d.pop("on", None)
            c = self._add_annotation(d)
            if isinstance(c, AnnText) and a.on in copies:
                c.catch(copies[a.on])
            new.append(c)
        self._restack()
        self.scene.clearSelection()
        for it in new:
            it.setSelected(True)
        self.relabel()
        self.changed("add")

    def restack_picked(self, front: bool) -> None:
        """What's picked brought in front of the rest of its kind (figures, drawings), or sent behind."""
        for items in (self.panels, self.annotations):
            got = [it for it in items if it.isSelected()]
            rest = [it for it in items if not it.isSelected()]
            items[:] = rest + got if front else got + rest
        self._restack()
        self.changed("stack")

    def _restack(self) -> None:
        """Each in front of those before it in its list (as it's exported): figures over artboards,
        shapes over figures, labels over shapes."""
        for k, p in enumerate(self.panels):
            p.setZValue(k * 0.01)
        for k, a in enumerate(self.annotations):
            a.setZValue((50 if isinstance(a, AnnText) else -50 if a in self.artboards() else 40) + k * 0.01)

    def _show_look(self) -> None:
        """What every figure shares now, beside the page's buttons (blank with no figures, or nothing shared)."""
        if not hasattr(self, "look_chip"):
            return
        charts = [p for p in self.panels if p.spec.get("kind") != "image"]
        parts = []
        if charts and self.links.get("text") and self.page_look.get("font"):
            parts.append(f"Text {float(self.page_look['font']):g} pt")
        if charts and self.links.get("lines") and self.page_look.get("lw"):
            parts.append(f"Lines {float(self.page_look['lw']):g} pt")
        self.look_chip.setText(" · ".join(parts) + " on every figure" if parts else "")

    # -- export -----------------------------------------------------------------------------
    def _export_menu(self) -> None:
        self._export_acts["page"].setEnabled(bool(self.panels or self.annotations))
        self._export_acts["board"].setEnabled(self._picked_board() is not None)
        self._export_acts["figure"].setEnabled(self._one() is not None and len(self.scene.selectedItems()) == 1)

    def export(self, what: str = "page") -> None:
        """The page, the picked artboard or the picked figure ("page", "board", "figure"): a file
        its size, with what's drawn on it."""
        board = self._picked_board() if what == "board" else None
        fig = self._one() if what == "figure" else None
        if (what == "board" and board is None) or (what == "figure" and fig is None) or \
                (what == "page" and not self.panels and not self.annotations):
            return
        title = {"page": "Export the page", "board": "Export the artboard", "figure": "Export the figure"}[what]
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, title, "figure.pdf", "PDF (*.pdf);;SVG (*.svg);;PNG (*.png)")
        if not path:
            return
        try:
            self.save(path, board=board, figure=fig)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Export", f"Couldn't save it: {e}")
            return
        if board is not None:
            self.boards_exported += 1

    def save(self, path: str, dpi: int = 300, board=None, figure: "Panel | None" = None) -> None:
        """The page into `path`; with `board`, only that artboard, its top left the file's; with
        `figure`, only that figure and the labels and shapes on it."""
        r = board.rect_mm() if board is not None else self.rect_mm(figure) if figure is not None \
            else QtCore.QRectF(0, 0, *self.paper_mm())
        ox, oy = r.x(), r.y()
        inside = lambda p: (p is figure) if figure is not None else board is None or self.rect_mm(p).intersects(r)
        panels = [(p.spec, p.data, p.pos().x() / PX - ox, p.pos().y() / PX - oy, p.letter) for p in self.panels
                  if inside(p)]
        if board is not None:
            mine = set(self.contents(board, drawings=True)) | {board}       # its own background, labels and shapes
        elif figure is not None:
            mid = lambda it: it.sceneBoundingRect().center() / PX
            mine = {a for a in self.annotations if a not in self.artboards() and r.contains(mid(a))}
        else:
            mine = set(self.annotations)
        anns = []
        for a in self.annotations:
            if a not in mine:
                continue
            d = dict(a.state())
            for k, o in (("x0", ox), ("x1", ox), ("x_mm", ox), ("y0", oy), ("y1", oy), ("y_mm", oy)):
                if k in d:
                    d[k] -= o
            anns.append(d)
        figpage.save_page(path, (r.width(), r.height()), panels, anns, self.letters.isChecked(), dpi)

    # -- looks ---------------------------------------------------------------------------------
    def shown(self, color: str) -> QtGui.QColor:
        """One of the page's colors as it shows on the screen, on a white or a dark page."""
        c = QtGui.QColor(color)
        if self.dark is None:
            return c
        rgb = flipped(np.array([[c.red(), c.green(), c.blue()]]), *self.dark)[0]
        return QtGui.QColor(*(int(x) for x in rgb), c.alpha())

    def set_inverted(self, on: bool) -> None:
        """The page black with light ink, or white paper (on the screen: exports are always as on white)."""
        dark = INVERTED if on else None
        if dark == self.dark:
            return
        self.dark = dark
        self.sheet.setBrush(QtGui.QBrush(self.shown("#ffffff")))
        self._show_edge()
        for p in self.panels:
            if p.spec.get("kind") != "image":             # (a picture put on the page keeps its colors)
                p.rerender()
        for a in self.annotations:
            a.restyle() if isinstance(a, AnnText) else a.update()
        self._show_color()
        self.view.viewport().update()

    def _show_edge(self) -> None:
        self.sheet.setPen(QtGui.QPen(QtGui.QColor(INVERTED_EDGE if self.dark else SHEET_EDGE[self._mode])))

    def apply_theme(self, mode: str) -> None:
        """The desk, the page's edge and the hint follow the theme; the page is white unless inverted."""
        self._mode = mode = mode if mode in DESK else LIGHT
        self.view.setBackgroundBrush(QtGui.QColor(style.tint(DESK[mode], mode)))
        self._show_edge()
        self.hint.setDefaultTextColor(QtGui.QColor(HINT[mode]))
        self.view.viewport().update()

    # -- saving with the session ---------------------------------------------------------------
    def _text_pt(self) -> float:
        """The page's label size in pt, kept in the saved page for the HTML front end (its own
        Text box reads it): the shared look's, else the first figure's."""
        fonts = [p.spec.get("font") for p in self.panels if p.spec.get("kind") != "image"]
        return float(self.page_look.get("font") or next((f for f in fonts if f), 9.0))

    def state(self) -> dict:
        return {"paper": self.paper.currentText(), "size": list(self.paper_mm()), "letters": self.letters.isChecked(),
                "text_pt": self._text_pt(), "links": dict(self.links), "look": dict(self.page_look),
                "panels": [p.state() for p in self.panels], "annotations": [a.state() for a in self.annotations]}

    def restore(self, s: dict | None) -> None:
        for p in list(self.panels):
            self.scene.removeItem(p)
        self.panels = []
        for a in list(self.annotations):
            self.scene.removeItem(a)
        self.annotations = []
        if not s:
            self.relabel()
            self._page_board()
            self._show_look()
            self._fresh()
            return
        self.set_page(s.get("paper"), s.get("size"))
        self.links = {**LINKS, **{k: bool(v) for k, v in (s.get("links") or {}).items() if k in LINKS}}
        self.page_look = dict(s.get("look") or {})
        self._restoring = True                            # each as it was saved, not made alike again
        got = []                                          # each saved figure's, by its number (a label's "on")
        try:
            for d in s.get("panels", []):
                try:
                    p = self.add_panel(d["spec"], d["data"], (d["x_mm"], d["y_mm"]), d.get("linked", True))
                    p.sent = d.get("sent") or p.sent
                    got.append(p)
                except (KeyError, TypeError):
                    got.append(None)
        finally:
            self._restoring = False
        for d in s.get("annotations", []):
            try:
                self._add_annotation(d, got)
            except (KeyError, TypeError, ValueError):
                continue
        self._restack()
        self._show_look()
        self._fresh()


def image_png(path: str, dpi: int = 300) -> tuple[bytes, int, int]:
    """A picture file as PNG bytes and its size in pixels. SVG and PDF (its first page) are
    drawn at `dpi`."""
    ext = Path(path).suffix.lower()
    if ext == ".svg":
        from PyQt6 import QtSvg
        r = QtSvg.QSvgRenderer(path)
        if not r.isValid():
            raise ValueError("not an SVG NEWT can read")
        size = r.defaultSize()
        k = dpi / 96.0
        img = QtGui.QImage(int(size.width() * k), int(size.height() * k), QtGui.QImage.Format.Format_ARGB32)
        img.fill(QtGui.QColor("white"))
        p = QtGui.QPainter(img)
        r.render(p)
        p.end()
    elif ext == ".pdf":
        img = _pdf_page(path, dpi)
    else:
        img = QtGui.QImage(path)
        if img.isNull():
            raise ValueError("not a picture NEWT can read")
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data()), img.width(), img.height()


def _pdf_page(path: str, dpi: int) -> QtGui.QImage:
    img = QtGui.QImage.fromData(figpage.pdf_png(path, dpi))
    if img.isNull():
        raise ValueError("PDFs need the pypdfium2 package here (pip install pypdfium2)")
    return img
