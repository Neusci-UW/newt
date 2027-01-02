"""The app's flat look, in light and dark: one stylesheet on top of Qt's Fusion style.

Fusion is used everywhere so the app looks the same on Windows and macOS
(the native Windows style draws gradient buttons and boxed drop-down arrows).
The moon/sun button switches the whole app, plots included (see theme.py for
the plot colors).
"""
from __future__ import annotations

import colorsys
import json
import math
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

ICON_DIR = Path(__file__).with_name("icons")
LIGHT, DARK = "light", "dark"

# Colors for each mode. Start (blue) and Record (red) are the same in both.
TOKENS = {
    LIGHT: dict(
        ink="#1f2328", muted="#4a5058", subtle="#5c6370", ground="#f3f4f6", panel="#ffffff",
        tabbar="#eceef1", tab_on="#ffffff", button="#e3e6ea", button_hover="#d9dde3",
        button_down="#c9ced6", field="#ffffff", field_border="#c9ced6", line="#d9dce1",
        disabled="#eceef1", disabled_ink="#6b7280", focus="#1a5fd0", picked="#1a5fd0", link="#1a5fb4",
        selection="#eef3fb", arrows="", error="#b42318",
    ),
    DARK: dict(
        ink="#e6e8eb", muted="#a9b0b9", subtle="#8b929c", ground="#1b1d22", panel="#202328",
        tabbar="#1f2126", tab_on="#2b2e34", button="#2f333a", button_hover="#3a3f47",
        button_down="#474c55", field="#24272d", field_border="#3f444c", line="#3a3f47",
        disabled="#222529", disabled_ink="#7d848e", focus="#4d8dff", picked="#4d8dff", link="#8ab4ff",
        selection="#2c3a52", arrows="-dark", error="#ff8a80",
    ),
}
# A notice that something is only roughly known (stimulus timing): (background, its bold words)
NOTICE = {LIGHT: ("#fff3d1", "#8a5a00"), DARK: ("#3a2f12", "#e3b341")}
START = "#1a5fd0"
PURPLE = "#7a4fd0"        # the instructors' color: their badge, replies and pages
RECORDING = "#c62828"
RECORD = "#1a1a1a"

_applied = {"mode": None}     # set once the style is in use (by run(), not by tests)


def current() -> str:
    """The mode in use."""
    return _applied["mode"] or LIGHT


# The color themes won in Quests & Rewards (questbook.py). Each tints both modes: the greys take its hue
# (dark: and light: how strongly), and what is picked or in focus takes its accent. White words sit on
# `focus`; `link` is words on a panel. Lightness hardly moves, so everything stays as readable. Plots keep
# their plain black or white, so a trace looks the same whatever is worn.
SKINS = {
    "scope": dict(hue=140, dark=0.42, light=0.40, focus="#15803d", links=("#15703a", "#5ee08a")),
    "sea": dict(hue=205, dark=0.62, light=0.62, focus="#0b7fab", links=("#086a90", "#5fd0f5")),
    "golgi": dict(hue=32, dark=0.40, light=0.62, focus="#b45309", links=("#96450a", "#f6b45a")),
    "nissl": dict(hue=265, dark=0.45, light=0.62, focus="#7c3aed", links=("#6527c9", "#c0a2ff")),
    "confocal": dict(hue=318, dark=0.58, light=0.60, focus="#c0267e", links=("#a51b6a", "#ff8fd0")),
}
_skin = {"key": ""}
_skinned: dict[tuple[str, str], dict] = {}


def skin() -> str:
    """The color theme worn ("" for none)."""
    return _skin["key"]


def set_skin(key: str) -> None:
    """Wear a color theme; the caller restyles the app after (gui.wear_theme)."""
    _skin["key"] = key if key in SKINS else ""


def tint(color: str, mode: str, key: str | None = None) -> str:
    """A grey of the app's in the theme's hue (as it is when none is worn)."""
    s = SKINS.get(skin() if key is None else key)
    if s is None:
        return color
    lum = colorsys.rgb_to_hls(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))[1]
    if mode == DARK:
        sat = s["dark"] if lum < 0.5 else s["dark"] * 0.6
    elif lum > 0.5:
        lum, sat = lum * 0.965, s["light"]          # (white has no hue to give)
    else:
        sat = s["light"] * 0.5
    return "#" + "".join(f"{round(x * 255):02x}" for x in colorsys.hls_to_rgb(s["hue"] / 360, lum, sat))


def _mix(a: str, b: str, k: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * k + int(b[i:i + 2], 16) * (1 - k)):02x}" for i in (1, 3, 5))


def tokens(mode: str, key: str | None = None) -> dict:
    """The mode's colors, in the theme worn (or in `key`'s, for its picture)."""
    mode = mode if mode in TOKENS else LIGHT
    key = skin() if key is None else key
    s = SKINS.get(key)
    if s is None:
        return TOKENS[mode]
    if (key, mode) not in _skinned:
        t = {k: tint(v, mode, key) if v.startswith("#") and k not in ("error", "focus", "picked", "link", "selection") else v
             for k, v in TOKENS[mode].items()}
        t["focus"] = s["focus"]
        t["picked"] = t["link"] = s["links"][mode == DARK]        # words
        t["selection"] = _mix(s["focus"], t["panel"], 0.35 if mode == DARK else 0.14)
        _skinned[(key, mode)] = t
    return _skinned[(key, mode)]


def web_theme(mode: str) -> str:
    """JavaScript that puts a lesson, guide or usage page in the mode and the theme worn. Its accent is
    left alone: the lessons' figures and math use it to mean something."""
    t = tokens(mode)
    names = {"bg": "ground", "surface": "panel", "ink": "ink", "muted": "muted", "line": "line"}
    css = {f"--{k}": t[v] if skin() else "" for k, v in names.items()}
    return (f"(() => {{ const r = document.documentElement, c = {json.dumps(css)};"
            " for (const k in c) c[k] ? r.style.setProperty(k, c[k]) : r.style.removeProperty(k);"
            f" r.setAttribute('data-theme', '{'dark' if mode == DARK else 'light'}'); }})()")


def settings_form(parent: QtWidgets.QWidget | None = None) -> QtWidgets.QFormLayout:
    """A dialog's settings, the same in every DataPad dialog: names in one column at the left, boxes in
    one column that all start and end at the same edges, evenly spaced."""
    f = QtWidgets.QFormLayout(parent) if parent is not None else QtWidgets.QFormLayout()
    f.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    f.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
    f.setFormAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
    f.setHorizontalSpacing(16)
    f.setVerticalSpacing(8)
    return f


def _url(name: str) -> str:
    return (ICON_DIR / name).as_posix()


def stylesheet(mode: str = LIGHT) -> str:
    t = tokens(mode)
    a = t["arrows"]
    down, up = _url(f"chevron-down{a}.svg"), _url(f"chevron-up{a}.svg")
    down_off, up_off = _url(f"chevron-down-disabled{a}.svg"), _url(f"chevron-up-disabled{a}.svg")
    check, check_off = _url("check.svg"), _url("check-disabled.svg")
    return f"""
QWidget {{ color: {t['ink']}; }}
QMainWindow, QToolBar, QStatusBar, QMenuBar, QDialog {{ background: {t['ground']}; }}
QMenuBar::item {{ background: transparent; color: {t['ink']}; padding: 3px 8px; }}
QMenuBar::item:selected {{ background: {t['button']}; }}
QMenu {{ background: {t['panel']}; color: {t['ink']}; border: 1px solid {t['line']}; }}
QMenu::item:selected {{ background: {t['button']}; }}
QMenu::item:disabled {{ color: {t['disabled_ink']}; }}
QMenu::separator {{ height: 1px; background: {t['line']}; margin: 4px 8px; }}
QToolTip {{ background: {t['panel']}; color: {t['ink']}; border: 1px solid {t['line']}; }}
QToolBar {{ border: none; border-bottom: 1px solid {t['line']}; padding: 6px 8px; spacing: 6px; }}
QToolBar::separator {{ background: {t['line']}; width: 1px; margin: 6px 4px; }}
QStatusBar {{ border-top: 1px solid {t['line']}; color: {t['muted']}; }}
QStatusBar QLabel {{ color: {t['muted']}; }}
QLabel {{ color: {t['muted']}; background: transparent; }}
QCheckBox {{ color: {t['ink']}; background: transparent; spacing: 6px; }}
QCheckBox::indicator {{
    width: 14px; height: 14px; border: 1px solid {t['field_border']}; border-radius: 3px;
    background: {t['field']};
}}
QCheckBox::indicator:hover {{ border-color: {t['focus']}; }}
QCheckBox::indicator:checked {{ background: {t['focus']}; border-color: {t['focus']}; image: url({check}); }}
QCheckBox::indicator:disabled {{ background: {t['disabled']}; border-color: {t['line']}; }}
QCheckBox::indicator:checked:disabled {{ image: url({check_off}); }}

QPushButton {{
    background: {t['button']}; color: {t['ink']}; border: none; border-radius: 6px;
    padding: 6px 14px; min-height: 18px;
}}
QPushButton:hover {{ background: {t['button_hover']}; }}
QPushButton:pressed, QPushButton:checked {{ background: {t['button_down']}; }}
QPushButton#fieldMenu {{
    background: {t['field']}; border: 1px solid {t['field_border']}; border-radius: 6px;
    padding: 4px 24px 4px 8px; text-align: left;
}}
QPushButton#fieldMenu:focus {{ border-color: {t['focus']}; }}
QPushButton#fieldMenu::menu-indicator {{
    image: url({down}); width: 10px; height: 6px; right: 12px;
    subcontrol-origin: padding; subcontrol-position: center right;
}}
QToolButton#chip {{ background: {t['button']}; border: none; border-radius: 9px; padding: 3px 9px; }}
QToolButton#chip:hover {{ background: {t['button_hover']}; }}
QToolButton#chip::menu-indicator {{ image: none; }}
QPushButton:disabled {{ background: {t['disabled']}; color: {t['disabled_ink']}; }}
QLabel#hinttitle {{ font-size: 20px; font-weight: 600; color: {t['ink']}; background: transparent; }}
QLabel#hinttext {{ font-size: 14px; color: {t['muted']}; background: transparent; }}
QPushButton#start, QPushButton#record {{ font-weight: 600; color: #ffffff; }}
QPushButton#start {{ background: {START}; }}
QPushButton#start:hover {{ background: #1752b5; }}
QPushButton#start:checked {{ background: {START}; }}
QPushButton#record {{ background: {RECORD}; }}
QPushButton#record:hover {{ background: #333333; }}
QPushButton#record:checked {{ background: {RECORDING}; }}
QPushButton#start:disabled, QPushButton#record:disabled {{ background: {t['disabled']}; color: {t['disabled_ink']}; }}

QToolButton {{ background: transparent; border: none; border-radius: 6px; padding: 4px; color: {t['ink']}; }}
QToolButton:hover {{ background: {t['button']}; }}
QToolButton:checked {{ background: {t['button_down']}; }}
QToolButton#menuTool {{ padding-right: 20px; }}
QToolButton#menuTool::menu-indicator {{
    image: url({down}); width: 10px; height: 6px; right: 6px;
    subcontrol-origin: padding; subcontrol-position: center right;
}}
QToolButton#tool:checked {{ background: {t['focus']}; }}
QToolButton#tool:checked:hover {{ background: {t['focus']}; }}
QToolButton#remove {{ background: {t['button']}; color: {t['muted']}; }}
QToolButton#remove:hover {{ background: {t['button_hover']}; }}
QToolButton#remove:disabled {{ background: {t['disabled']}; color: {t['disabled_ink']}; }}

QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit#wrapEdit {{
    background: {t['field']}; color: {t['ink']}; border: 1px solid {t['field_border']}; border-radius: 6px;
    padding: 4px 8px; min-height: 18px;
    selection-background-color: {t['focus']}; selection-color: #ffffff;
}}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit#wrapEdit:focus {{ border-color: {t['focus']}; }}
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {{
    background: {t['disabled']}; border-color: {t['line']}; color: {t['subtle']};
}}
QComboBox {{ padding-right: 28px; }}
QComboBox QLineEdit {{ border: none; padding: 0; background: transparent; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 34px; border: none; background: transparent;
}}
QComboBox::down-arrow {{ image: url({down}); width: 10px; height: 6px; }}
QComboBox::down-arrow:disabled {{ image: url({down_off}); }}
QComboBox QAbstractItemView {{
    background: {t['panel']}; color: {t['ink']}; border: 1px solid {t['field_border']};
    selection-background-color: {t['button']}; selection-color: {t['ink']}; outline: none;
}}
QAbstractSpinBox {{ padding-right: 28px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border; width: 33px; border: none; background: transparent;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; margin-top: 3px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 3px; }}
QAbstractSpinBox::up-arrow {{ image: url({up}); width: 9px; height: 5px; }}
QAbstractSpinBox::down-arrow {{ image: url({down}); width: 9px; height: 5px; }}
QAbstractSpinBox::up-arrow:disabled {{ image: url({up_off}); }}
QAbstractSpinBox::down-arrow:disabled {{ image: url({down_off}); }}

QTableWidget, QTreeWidget {{
    background: {t['panel']}; color: {t['ink']}; gridline-color: {t['line']};
    border: 1px solid {t['line']}; selection-background-color: {t['selection']}; selection-color: {t['ink']};
}}
QHeaderView::section {{ background: {t['tabbar']}; color: {t['muted']}; border: none;
    border-right: 1px solid {t['line']}; border-bottom: 1px solid {t['line']}; padding: 4px; }}
QTreeWidget#comments {{ border: none; outline: none; }}
QTreeWidget#comments::item {{ padding: 4px 2px; }}
QWidget#commentsPanel {{ background: {t['panel']}; border-left: 1px solid {t['line']}; }}
QLabel#commentsTitle {{ color: {t['ink']}; font-weight: 600; }}
QFrame#commentPopup {{ background: {t['panel']}; border: 1px solid {t['field_border']}; border-radius: 8px; }}

QTabBar {{ background: {t['tabbar']}; }}
QTabBar::tab {{
    background: transparent; color: {t['muted']}; padding: 7px 16px; margin: 4px 2px 0 2px;
    border: 1px solid #ffffff; border-bottom: 2px solid transparent;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{ background: {t['tab_on']}; color: {t['ink']}; font-weight: 600;
    border-bottom: 2px solid {t['focus']}; }}
QTabBar::tab:hover:!selected {{ color: {t['ink']}; }}
QWidget#paneHead {{ background: {t['tabbar']}; border-bottom: 1px solid {t['line']}; }}
QSplitter::handle {{ background: {t['tab_on']}; }}
QWidget#subHead {{ background: {t['ground']}; border-bottom: 1px solid {t['line']}; }}
QTabBar#subTabs {{ background: transparent; }}
QTabBar#subTabs::tab {{ padding: 4px 14px; margin: 5px 2px; border: 1px solid #ffffff; border-radius: 6px; }}
QTabBar#subTabs::tab:selected {{ background: {t['button']}; color: {t['ink']}; font-weight: 600;
    border: 1px solid #ffffff; }}
QWidget#stimChip {{ background: {t['button']}; border-radius: 6px; }}
QWidget#stimChip QPushButton {{ background: {t['button_hover']}; padding: 3px 9px; min-height: 16px; }}
QWidget#stimChip QPushButton:hover {{ background: {t['button_down']}; }}
QLabel#stimChipText {{ color: {t['ink']}; }}
QScrollBar {{ background: {t['ground']}; }}
/* settings panels in the Lessons' manner (panelkit): cards, button rows, captions */
QFrame#psCard {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 9px; }}
QToolButton#psHead {{ color: {t['muted']}; border: none; background: transparent; padding: 4px 2px; }}
QToolButton#psHead:hover {{ color: {t['ink']}; }}
QLabel#psDot {{ background: {t['focus']}; border-radius: 3px; }}
QToolButton#psReset, QToolButton#psLink {{ color: {t['link']}; border: none; background: transparent; padding: 1px 2px; }}
QToolButton#psReset:hover, QToolButton#psLink:hover {{ text-decoration: underline; }}
QLabel#psCaption {{ color: {t['muted']}; font-size: 11px; }}
QPushButton#psSeg {{ background: {t['field']}; color: {t['ink']}; border: 1px solid {t['field_border']};
    border-radius: 0; padding: 3px 4px; min-height: 18px; }}
QPushButton#psSeg[pos="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; border-right: none; }}
QPushButton#psSeg[pos="mid"] {{ border-right: none; }}
QPushButton#psSeg[pos="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton#psSeg[pos="only"] {{ border-radius: 6px; }}
QPushButton#psSeg:hover {{ background: {t['button']}; }}
QPushButton#psSeg:checked {{ background: {t['selection']}; color: {t['picked']}; font-weight: 600; }}
QLineEdit#psFind {{ background: {t['button']}; border: 1px solid {t['line']}; border-radius: 8px; padding: 4px 8px; }}
QLabel#psResult {{ background: {t['panel']}; border: 1px solid {t['line']}; border-left: 3px solid #c62828;
    border-radius: 9px; padding: 8px 10px; }}
QWidget#psPage {{ background: {t['ground']}; }}
"""


def palette(mode: str = LIGHT) -> QtGui.QPalette:
    """A fixed palette per mode, so the OS's own light/dark setting can't mix in."""
    t = tokens(mode)
    p = QtGui.QPalette()
    R = QtGui.QPalette.ColorRole
    for role, c in ((R.Window, t["ground"]), (R.WindowText, t["ink"]), (R.Base, t["field"]),
                    (R.AlternateBase, t["panel"]), (R.Text, t["ink"]), (R.Button, t["button"]),
                    (R.ButtonText, t["ink"]), (R.ToolTipBase, t["panel"]), (R.ToolTipText, t["ink"]),
                    (R.Highlight, t["focus"]), (R.HighlightedText, "#ffffff"),
                    (R.PlaceholderText, t["subtle"]), (R.Link, t["link"])):
        p.setColor(role, QtGui.QColor(c))
    for role in (R.Text, R.ButtonText, R.WindowText):
        p.setColor(QtGui.QPalette.ColorGroup.Disabled, role, QtGui.QColor(t["disabled_ink"]))
    return p


FONT_DIR = Path(__file__).resolve().parent / "fonts"
FONT = "Hanken Grotesk"            # open (SIL OFL), bundled in fonts/; the system font if it can't load


def _load_font(app: QtWidgets.QApplication) -> None:
    """NEWT's typeface, once: loaded from fonts/ and made the default at the system's size."""
    if _applied.get("font"):
        return
    _applied["font"] = True
    families = set()
    for f in sorted(FONT_DIR.glob("*.ttf")):
        families.update(QtGui.QFontDatabase.applicationFontFamilies(QtGui.QFontDatabase.addApplicationFont(str(f))))
    if FONT in families:
        font = QtGui.QFont(app.font())
        font.setFamily(FONT)
        app.setFont(font)


def _no_wheel(self, ev) -> None:
    """A drop-down changes only by opening it and picking: scrolling over it scrolls the page behind."""
    ev.ignore()


def apply(app: QtWidgets.QApplication, mode: str = LIGHT) -> None:
    """Use the flat style (called at start-up, and again when the mode changes)."""
    _load_font(app)
    QtWidgets.QComboBox.wheelEvent = _no_wheel      # every drop-down, without an app-wide event filter
    app.setStyle("Fusion")
    app.setPalette(palette(mode))
    app.setStyleSheet(stylesheet(mode))
    _applied["mode"] = mode
    from . import lightdark
    lightdark.refresh()


def restyle(mode: str) -> None:
    """Switch an already styled app to `mode`. Does nothing if the style isn't in use."""
    app = QtWidgets.QApplication.instance()
    if app is not None and _applied["mode"] is not None:
        apply(app, mode)


def dot_icon(color: str, square: bool = False, size: int = 10) -> QtGui.QIcon:
    """The dot on Record (or the square on Stop recording)."""
    pix = QtGui.QPixmap(size * 2, size * 2)     # 2x, so it stays sharp on scaled displays
    pix.setDevicePixelRatio(2.0)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(color))
    r = QtCore.QRectF(1, 1, size - 2, size - 2)
    p.drawRect(r) if square else p.drawEllipse(r)
    p.end()
    return QtGui.QIcon(pix)


def scale_icon(kind: str, ink: str | None = None, size: int = 16) -> QtGui.QIcon:
    """The plot scale buttons: "in" and "out" (a magnifier with + or −), "fit_x" (|↔|,
    all the data), "fit_y" (↕, autoscale), "end" (→|, the newest data), "box" (the zoom box tool),
    "back" (undo a box zoom) and "overlay" (Overlay channels)."""
    if ink is None:
        ink = tokens(_applied["mode"] or LIGHT)["ink"]
    scale = 2.0
    pix = QtGui.QPixmap(int(size * scale), int(size * scale))
    pix.setDevicePixelRatio(scale)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    pen = QtGui.QPen(QtGui.QColor(ink), 1.4)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    P, s, m = QtCore.QPointF, size, size / 2

    def arrow(a: QtCore.QPointF, b: QtCore.QPointF) -> None:
        """A line from a to b with a head at b."""
        p.drawLine(a, b)
        d = b - a
        n = (d.x() ** 2 + d.y() ** 2) ** 0.5 or 1
        ux, uy = d.x() / n * 3.2, d.y() / n * 3.2
        p.drawLine(b, P(b.x() - ux - uy, b.y() - uy + ux))
        p.drawLine(b, P(b.x() - ux + uy, b.y() - uy - ux))

    if kind in ("in", "out"):
        c, r = P(6.5, 6.5), 4.5
        p.drawEllipse(c, r, r)
        p.drawLine(P(c.x() + r * 0.72, c.y() + r * 0.72), P(s - 1.5, s - 1.5))
        p.drawLine(P(c.x() - 2.2, c.y()), P(c.x() + 2.2, c.y()))
        if kind == "in":
            p.drawLine(P(c.x(), c.y() - 2.2), P(c.x(), c.y() + 2.2))
    elif kind == "fit_x":
        p.drawLine(P(1.5, 3.5), P(1.5, s - 3.5))
        p.drawLine(P(s - 1.5, 3.5), P(s - 1.5, s - 3.5))
        arrow(P(m, m), P(4, m))
        arrow(P(m, m), P(s - 4, m))
    elif kind == "fit_y":
        p.drawLine(P(3.5, 1.5), P(s - 3.5, 1.5))
        p.drawLine(P(3.5, s - 1.5), P(s - 3.5, s - 1.5))
        arrow(P(m, m), P(m, 4))
        arrow(P(m, m), P(m, s - 4))
    elif kind == "end":
        arrow(P(1.5, m), P(s - 4.5, m))
        p.drawLine(P(s - 2, 3), P(s - 2, s - 3))
    elif kind == "box":                         # a dashed box under a bold magnifier with +
        dash = QtGui.QPen(pen)
        dash.setDashPattern([2, 1.6])
        p.setPen(dash)
        p.drawRect(QtCore.QRectF(1.5, 1.5, s - 3, s - 3))   # edges on the fit buttons' bars
        c, r = P(s - 6.2, s - 6.2), 4.0
        p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Clear)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtCore.Qt.GlobalColor.black)
        p.drawEllipse(c, r + 1.4, r + 1.4)      # clear the box's corner under the lens
        p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        bold = QtGui.QPen(pen)
        bold.setWidthF(1.7)
        p.setPen(bold)
        p.drawEllipse(c, r, r)
        p.drawLine(P(c.x() - 2, c.y()), P(c.x() + 2, c.y()))
        p.drawLine(P(c.x(), c.y() - 2), P(c.x(), c.y() + 2))
        bold.setWidthF(2.4)
        p.setPen(bold)
        p.drawLine(P(c.x() + r * 0.72, c.y() + r * 0.72), P(s - 1, s - 1))
    elif kind == "overlay":                     # two traces drawn on top of each other
        for y0, amp, ph in ((m - 1.5, 3.2, 0.0), (m + 1.5, 3.2, 2.2)):
            path = QtGui.QPainterPath(P(1.5, y0))
            for i in range(1, 25):
                x = 1.5 + (s - 3) * i / 24
                path.lineTo(P(x, y0 - amp * math.sin(i / 24 * 2 * math.pi * 1.5 + ph) * 0.8))
            p.drawPath(path)
    elif kind == "back":                        # an arrow curling back to the left
        path = QtGui.QPainterPath(P(s - 2, s - 2.5))
        path.cubicTo(P(s - 2, 4.5), P(s - 4, 4.5), P(5, 4.5))
        p.drawPath(path)
        arrow(P(6, 4.5), P(2, 4.5))
    p.end()
    return QtGui.QIcon(pix)
