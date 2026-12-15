"""Dark / light plot backgrounds."""
from pyqtgraph.Qt import QtCore, QtGui

from newt import config, theme, trialfile
from newt import colors
from newt.colors import PALETTE

from test_channels import app, make_cfg, pump, win  # noqa: F401  (fixtures)
from test_colors import pen_hex, record_trial


def contrast(a: str, b: str) -> float:
    la, lb = colors._luminance(QtGui.QColor(a)), colors._luminance(QtGui.QColor(b))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def bg(w, i=0):
    return w.plot_widgets[i].backgroundBrush().color().name()


def test_starts_dark_and_toggles_to_light_and_back(win):
    assert win.plot_mode == theme.DARK and bg(win) == "#000000"
    assert "click for light" in win.btn_theme.toolTip()
    win.toggle_plot_theme()
    assert win.plot_mode == theme.LIGHT and all(bg(win, i) == "#ffffff" for i in range(len(win.plot_widgets)))
    assert win.plots[0].getAxis("left").textPen().color().name() == theme.THEMES[theme.LIGHT].foreground
    assert "click for dark" in win.btn_theme.toolTip()
    win.toggle_plot_theme()
    assert bg(win) == "#000000"


def test_choice_is_remembered(win, tmp_path, app):
    from newt.gui import MainWindow
    win.set_plot_theme(theme.LIGHT)
    w2 = MainWindow(make_cfg(tmp_path), settings=win.settings)
    assert w2.plot_mode == theme.LIGHT and bg(w2) == "#ffffff"
    w2.close()


def test_every_palette_color_is_visible_on_both_backgrounds():
    for c in PALETTE:
        assert contrast(colors.display_color(c, theme.LIGHT), "#ffffff") >= 3, c
        assert contrast(colors.display_color(c, theme.DARK), "#000000") >= 3, c
    assert contrast(colors.display_color("#000000", theme.DARK), "#000000") >= 3


def test_dark_colors_are_left_alone_on_black():
    assert colors.display_color("#e69f00", theme.DARK) == "#e69f00"


def test_light_mode_changes_drawing_not_the_saved_color(app, win):
    win.set_channel_color(1, "#ffffff")
    record_trial(app, win)
    win.btn_run.setChecked(False)
    win.set_plot_theme(theme.LIGHT)
    assert pen_hex(win.curves[1]) != "#ffffff"                     # drawn darker
    assert win.rows[1].ch.color == "#ffffff"                       # saved color unchanged
    assert session_colors(win.trials[-1])[1] == "#ffffff"


def session_colors(path):
    from newt import session
    return trialfile.read_trial(path)["colors"]


def test_comment_markers_follow_the_theme(app, win):
    win.btn_run.setChecked(True)
    pump(app, 0.2)
    win.btn_rec.setChecked(True)
    pump(app, 0.1)
    win.comment_edit.setText("stim")
    win._add_comment()
    lines = win.plots[0]._comment_lines                 # every comment's line on the plot, as one item
    assert lines.pen.color().name() == theme.THEMES[theme.DARK].marker
    win.set_plot_theme(theme.LIGHT)
    assert lines.pen.color().name() == theme.THEMES[theme.LIGHT].marker
    win.btn_rec.setChecked(False)
    win.btn_run.setChecked(False)


def test_review_and_new_plots_use_the_current_theme(app, win):
    win.set_plot_theme(theme.LIGHT)
    record_trial(app, win)
    win.btn_run.setChecked(False)
    win.open_session(win.session_dir)
    assert bg(win) == "#ffffff"
    win.back_to_live()
    win.add_channel()
    assert all(bg(win, i) == "#ffffff" for i in range(len(win.plot_widgets)))


def test_icons_are_one_color(app):
    for mode in (theme.DARK, theme.LIGHT):
        img = theme.toggle_icon(mode, "#000000").pixmap(20, 20).toImage()
        seen = {img.pixelColor(x, y).name() for x in range(20) for y in range(20)
                if img.pixelColor(x, y).alpha() > 0}
        assert seen == {"#000000"}, (mode, seen)


def test_icon_is_drawn_at_full_resolution_when_scaled(app):
    """At 150% display scaling, a 20 px icon must be drawn with 30 real pixels, not enlarged."""
    icon = theme.toggle_icon(theme.LIGHT, "#000000")
    for scale in (1.0, 1.25, 1.5, 2.0):
        pix = icon.pixmap(QtCore.QSize(20, 20), scale)
        assert pix.width() == round(20 * scale) and pix.devicePixelRatio() == scale


def test_every_analysis_plot_follows_the_theme(app, win):
    """The stimulus strip under Spike Sorting's overlay stayed black in light mode."""
    import pyqtgraph as pg
    from newt import theme
    from newt.chartlist import KINDS
    win.tabs.pick("analysis")
    for kind in KINDS:                                               # the chart list starts empty: every chart
        win.analysis_page.chart_list.add(kind)

    def back(pw):                                                    # a see-through plot (the map of alike
        b = pw.backgroundBrush()                                     # stimuli) shows the panel it sits on
        if b.style() != QtCore.Qt.BrushStyle.NoBrush:
            return b.color()
        return pw.parent().palette().color(pw.parent().backgroundRole())

    from newt import style
    old_sheet, old_pal = app.styleSheet(), app.palette()
    try:
        style.apply(app, style.LIGHT)                                # the window's colors too, as in the app
        for mode, dark in ((theme.LIGHT, False), (theme.DARK, True)):
            win.set_plot_theme(mode)
            plots = win.analysis_page.findChildren(pg.PlotWidget)
            assert plots
            wrong = [pw.getPlotItem().titleLabel.text or type(pw.parent()).__name__ for pw in plots
                     if (back(pw).lightness() < 128) != dark]
            assert not wrong, (mode, wrong)
        win.set_plot_theme(theme.LIGHT)
    finally:
        style._applied["mode"] = None
        app.setStyleSheet(old_sheet)
        app.setPalette(old_pal)
