"""Standard drawing-tool icons (pointer, T, line, arrow, rectangle, ellipse, artboard frame, bold, invert),
drawn in the window's text color at whatever size is needed, so they stay sharp and follow light/dark."""

from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

KINDS = ("select", "text", "line", "arrow", "rect", "ellipse", "artboard", "bold", "invert")


def _draw(p: QtGui.QPainter, r: QtCore.QRectF, kind: str, ink: QtGui.QColor) -> None:
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    s = min(r.width(), r.height())
    x0, y0 = r.x() + (r.width() - s) / 2, r.y() + (r.height() - s) / 2

    def pt(u, v):                                         # u, v in 0…1 of the icon's square
        return QtCore.QPointF(x0 + u * s, y0 + v * s)

    pen = QtGui.QPen(ink, max(1.2, s / 13), cap=QtCore.Qt.PenCapStyle.RoundCap,
                     join=QtCore.Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    if kind == "select":                                  # the arrow pointer
        p.setBrush(ink)
        p.drawPolygon(QtGui.QPolygonF([pt(.28, .14), pt(.28, .80), pt(.43, .65), pt(.54, .88), pt(.63, .84),
                                       pt(.52, .61), pt(.73, .61)]))
    elif kind == "text":                                  # T
        p.drawLine(pt(.22, .2), pt(.78, .2))
        p.drawLine(pt(.5, .2), pt(.5, .82))
        p.drawLine(pt(.4, .82), pt(.6, .82))
    elif kind == "line":
        p.drawLine(pt(.2, .8), pt(.8, .2))
    elif kind == "arrow":
        p.drawLine(pt(.2, .8), pt(.78, .22))
        p.drawPolyline(QtGui.QPolygonF([pt(.48, .22), pt(.78, .22), pt(.78, .52)]))
    elif kind == "rect":
        p.drawRoundedRect(QtCore.QRectF(pt(.18, .26), pt(.82, .74)), s * .03, s * .03)
    elif kind == "ellipse":
        p.drawEllipse(QtCore.QRectF(pt(.16, .26), pt(.84, .74)))
    elif kind == "artboard":                              # the frame: a # of crossing edges
        for a in (.3, .7):
            p.drawLine(pt(a, .12), pt(a, .88))
            p.drawLine(pt(.12, a), pt(.88, a))
    elif kind == "invert":                                # a circle, half of it filled
        c = QtCore.QRectF(pt(.16, .16), pt(.84, .84))
        p.drawEllipse(c)
        p.setBrush(ink)
        p.drawChord(c, 90 * 16, 180 * 16)
    elif kind == "bold":                                  # a heavy B
        f = QtGui.QFont(p.font())
        f.setBold(True)
        f.setPixelSize(max(6, round(s * .72)))
        p.setFont(f)
        p.drawText(QtCore.QRectF(x0, y0, s, s), QtCore.Qt.AlignmentFlag.AlignCenter, "B")


class _ToolEngine(QtGui.QIconEngine):
    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind

    def _ink(self, mode) -> QtGui.QColor:
        pal = QtWidgets.QApplication.palette()
        group = (QtGui.QPalette.ColorGroup.Disabled if mode == QtGui.QIcon.Mode.Disabled
                 else QtGui.QPalette.ColorGroup.Active)
        return pal.color(group, QtGui.QPalette.ColorRole.ButtonText)

    def paint(self, painter, rect, mode, state):
        _draw(painter, QtCore.QRectF(rect), self.kind, self._ink(mode))

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size, mode, state, scale):
        w, h = max(1, round(size.width() * scale)), max(1, round(size.height() * scale))
        pix = QtGui.QPixmap(w, h)
        pix.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pix)
        _draw(p, QtCore.QRectF(0, 0, w, h), self.kind, self._ink(mode))
        p.end()
        pix.setDevicePixelRatio(scale)
        return pix

    def clone(self):
        return _ToolEngine(self.kind)


def tool_icon(kind: str) -> QtGui.QIcon:
    """One of KINDS as an icon."""
    return QtGui.QIcon(_ToolEngine(kind))


def tool_button(kind: str, name: str, tip: str) -> QtWidgets.QToolButton:
    """An icon-only button with its name and what it does on hover."""
    b = QtWidgets.QToolButton()
    b.setIcon(tool_icon(kind))
    b.setIconSize(QtCore.QSize(20, 20))
    b.setAutoRaise(True)
    b.setToolTip(f"<b>{name}</b><br>{tip}" if tip else name)
    b.setAccessibleName(name)
    return b
