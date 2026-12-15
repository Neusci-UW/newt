"""The Plot window's pickers: a tile with a small picture for each kind of chart (Scatter, Groups,
Histogram), drawn in the guides' thumbnail style; a smaller tile for each way to show groups (Bars,
Box, Violin, Dots); and chips to tick the Y columns. Nothing starts chosen: the student picks."""

from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from .panelkit import FlowLayout

TEAL = "#0d6b7c"          # the Lessons' teal


def _pen(color: str, w: float = 1.6) -> QtGui.QPen:
    p = QtGui.QPen(QtGui.QColor(color), w)
    p.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    return p


def _fill() -> QtGui.QColor:
    c = QtGui.QColor(TEAL)
    c.setAlphaF(0.25)
    return c


def draw_kind(p: QtGui.QPainter, kind: str, r: QtCore.QRectF, t: dict) -> None:
    """A guide-style thumbnail of a chart kind, in r (drawn on a 160 × 90 grid)."""
    p.save()
    p.translate(r.topLeft())
    p.scale(r.width() / 160, r.height() / 90)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(_pen(t["field_border"], 1))
    p.setBrush(QtGui.QColor(t["field"]))
    p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, 159, 89), 4, 4)
    grid = QtGui.QColor(t["line"])
    p.setPen(_pen(grid.name(), 0.8))
    for gx in (40, 80, 120):
        p.drawLine(QtCore.QPointF(gx, 1), QtCore.QPointF(gx, 89))
    for gy in (30, 60):
        p.drawLine(QtCore.QPointF(1, gy), QtCore.QPointF(159, gy))
    p.setPen(_pen(t["subtle"], 1.2))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(18, 12), QtCore.QPointF(18, 76), QtCore.QPointF(148, 76)]))
    if kind == "xy":
        dash = _pen(TEAL, 1.4)
        dash.setStyle(QtCore.Qt.PenStyle.DashLine)
        p.setPen(dash)
        p.drawLine(QtCore.QPointF(24, 70), QtCore.QPointF(144, 20))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(TEAL))
        for cx, cy in ((30, 66), (46, 62), (60, 52), (76, 50), (92, 40), (108, 38), (124, 28), (138, 24)):
            p.drawEllipse(QtCore.QPointF(cx, cy), 3, 3)
    elif kind == "bar":
        p.setPen(_pen(TEAL, 1.2))
        p.setBrush(_fill())
        for bx, top in ((34, 44), (72, 26), (110, 36)):
            p.drawRect(QtCore.QRectF(bx, top, 26, 76 - top))
        p.setPen(_pen(TEAL, 1.6))
        for cx, a, b in ((47, 36, 52), (85, 16, 36), (123, 28, 44)):
            p.drawLine(QtCore.QPointF(cx, a), QtCore.QPointF(cx, b))
            p.drawLine(QtCore.QPointF(cx - 5, a), QtCore.QPointF(cx + 5, a))
    else:                                            # histogram
        p.setPen(_pen(TEAL, 1.2))
        p.setBrush(_fill())
        pts = [(26, 76), (26, 66), (42, 66), (42, 52), (58, 52), (58, 30), (74, 30), (74, 18), (90, 18), (90, 34),
               (106, 34), (106, 50), (122, 50), (122, 64), (138, 64), (138, 76)]
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*q) for q in pts]))
    p.restore()


def draw_show(p: QtGui.QPainter, how: str, r: QtCore.QRectF) -> None:
    """A tiny picture of a way to show groups, in r (drawn on a 40 × 26 grid)."""
    p.save()
    p.translate(r.topLeft())
    p.scale(r.width() / 40, r.height() / 26)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    line, fill = _pen(TEAL, 1.4), _fill()
    if how == "bars":
        p.setPen(_pen(TEAL, 1))
        p.setBrush(fill)
        p.drawRect(QtCore.QRectF(8, 9, 9, 15))
        p.drawRect(QtCore.QRectF(23, 4, 9, 20))
    elif how == "box":
        p.setPen(line)
        for cx, a, b, c, d in ((12, 2, 7, 19, 24), (28, 4, 9, 18, 23)):
            p.drawLine(QtCore.QPointF(cx, a), QtCore.QPointF(cx, b))
            p.drawLine(QtCore.QPointF(cx, c), QtCore.QPointF(cx, d))
        p.setBrush(fill)
        p.drawRect(QtCore.QRectF(7, 7, 10, 12))
        p.drawRect(QtCore.QRectF(23, 9, 10, 9))
        p.drawLine(QtCore.QPointF(7, 13), QtCore.QPointF(17, 13))
        p.drawLine(QtCore.QPointF(23, 13), QtCore.QPointF(33, 13))
    elif how == "violin":
        p.setPen(_pen(TEAL, 1))
        p.setBrush(fill)
        for cx, top, w in ((12, 2, 4.5), (28, 4, 4.5)):
            path = QtGui.QPainterPath(QtCore.QPointF(cx, top))
            path.cubicTo(cx - w * 2, top + 8, cx - w, top + 15, cx, 24)
            path.cubicTo(cx + w, top + 15, cx + w * 2, top + 8, cx, top)
            p.drawPath(path)
    else:                                            # dots
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(TEAL))
        for cx, cy in ((10, 18), (14, 14), (11, 10), (26, 8), (30, 12), (27, 16)):
            p.drawEllipse(QtCore.QPointF(cx, cy), 2, 2)
    p.restore()


class _Tile(QtWidgets.QAbstractButton):
    """A checkable tile: a picture above its name (and a small line under it), a teal edge when chosen."""

    def __init__(self, key: str, name: str, note: str, t: dict, size: QtCore.QSize, parent=None):
        super().__init__(parent)
        self.key, self.name, self.note, self.t = key, name, note, t
        self.setCheckable(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(size)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover)

    def picture(self, p: QtGui.QPainter, r: QtCore.QRectF) -> None:
        raise NotImplementedError

    def paintEvent(self, ev) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        on, hover = self.isChecked(), self.underMouse()
        box = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if on:
            wash = QtGui.QColor(TEAL)
            wash.setAlphaF(0.08)
            p.setBrush(wash)
        else:
            p.setBrush(QtGui.QColor(self.t["panel"]))
        p.setPen(_pen(TEAL if (on or hover) else self.t["field_border"], 2 if on else 1))
        p.drawRoundedRect(box, 9, 9)
        pad = 9
        text_h = 34 if self.note else 16
        self.picture(p, QtCore.QRectF(pad, pad, self.width() - 2 * pad, self.height() - 2 * pad - text_h))
        y = self.height() - pad - text_h
        f = QtGui.QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + (1.5 if self.note else 0))
        p.setFont(f)
        p.setPen(QtGui.QColor(TEAL if (on and not self.note) else self.t["ink"]))
        p.drawText(QtCore.QRectF(0, y, self.width(), 18), QtCore.Qt.AlignmentFlag.AlignHCenter, self.name)
        if self.note:
            f.setPointSizeF(self.font().pointSizeF() - 1)
            p.setFont(f)
            p.setPen(QtGui.QColor(self.t["subtle"]))
            p.drawText(QtCore.QRectF(0, y + 18, self.width(), 16), QtCore.Qt.AlignmentFlag.AlignHCenter, self.note)


class KindTile(_Tile):
    def __init__(self, key: str, name: str, note: str, t: dict, parent=None):
        super().__init__(key, name, note, t, QtCore.QSize(168, 134), parent)

    def picture(self, p, r) -> None:
        h = r.width() * 90 / 160                     # keep the thumbnail's shape, centered
        draw_kind(p, self.key, QtCore.QRectF(r.left(), r.top() + (r.height() - h) / 2, r.width(), h), self.t)


class ShowTile(_Tile):
    def __init__(self, key: str, name: str, t: dict, parent=None):
        super().__init__(key, name, "", t, QtCore.QSize(122, 62), parent)

    def picture(self, p, r) -> None:
        draw_show(p, self.key, QtCore.QRectF(r.center().x() - 20, r.top(), 40, 26))


class Tiles(QtWidgets.QWidget):
    """A row of tiles, one chosen at most (none to start)."""
    changed = QtCore.Signal()

    def __init__(self, tiles: list[_Tile], parent=None):
        super().__init__(parent)
        self.tiles = tiles
        self.group = QtWidgets.QButtonGroup(self)
        self.group.setExclusive(True)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        for tile in tiles:
            self.group.addButton(tile)
            lay.addWidget(tile)
        lay.addStretch(1)
        self.group.buttonToggled.connect(lambda *_: self.changed.emit())

    def current(self) -> str | None:
        b = self.group.checkedButton()
        return b.key if b is not None else None

    def set_current(self, key: str) -> None:
        for tile in self.tiles:
            if tile.key == key:
                tile.setChecked(True)


class Chips(QtWidgets.QWidget):
    """Toggle chips, one per column, wrapped onto lines as wide as the window allows."""
    changed = QtCore.Signal()

    def __init__(self, items: list[tuple[str, str]], t: dict, parent=None):
        super().__init__(parent)
        self.buttons: list[QtWidgets.QPushButton] = []
        lay = FlowLayout(self, 6)
        for key, text in items:
            b = QtWidgets.QPushButton(text)
            b.setCheckable(True)
            b.setProperty("key", key)
            b.setObjectName("plotChip")
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            b.toggled.connect(lambda *_: self.changed.emit())
            lay.addWidget(b)
            self.buttons.append(b)
        self.setStyleSheet(f"QPushButton#plotChip {{ border: 1px solid {t['field_border']}; border-radius: 10px;"
                           f" padding: 3px 11px; background: {t['field']}; color: {t['ink']}; }}"
                           f"QPushButton#plotChip:hover {{ border-color: {TEAL}; }}"
                           f"QPushButton#plotChip:checked {{ background: {TEAL}; border-color: {TEAL};"
                           f" color: #ffffff; }}")

    def resizeEvent(self, ev) -> None:
        """Ask for the height the wrapped lines need: a dialog's layout ignores height-for-width,
        so without this the second line of chips is drawn over the rows below."""
        super().resizeEvent(ev)
        h = self.layout().heightForWidth(self.width())
        if h != self.minimumHeight():
            self.setMinimumHeight(h)

    def ticked(self) -> list[str]:
        return [b.property("key") for b in self.buttons if b.isChecked()]

    def tick(self, key: str) -> None:
        for b in self.buttons:
            if b.property("key") == key:
                b.setChecked(True)
