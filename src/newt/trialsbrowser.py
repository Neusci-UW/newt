"""The Trials browser: the stimulus channel, Reset groups, and a tree of Live (or Back to
Live) and the session's trials (blocks) in their groups (pages). Acquisition has one to look at blocks;
Analysis has one to pick the blocks to analyze (`for_analysis`), with its settings.

The panel only shows things and reports what's clicked; the main window decides what
the pages are and what clicking does. Clicks, selections and menu choices are acted on
once Qt has finished with the event: acting on them inside it rebuilds the tree while
Qt is still using the clicked item, which crashes.
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets

from . import style, theme
from .stimmeasures import MEASURES

LIVE = "live"
ROLE = QtCore.Qt.ItemDataRole.UserRole
SORTS = [("pc1", "Along the map"), *((k, name) for k, (name, _) in MEASURES.items()), ("trials", "Number of trials")]


def sort_way(key: str) -> int:
    """How a sort starts when ticked: 1 smallest first; the number of trials, biggest first."""
    return -1 if key == "trials" else 1


class SortPicker(QtWidgets.QToolButton):
    """Sort by: tick measures in turn; the first ticked sorts first and the next breaks ties.
    Each ticked one has its arrow: ↑ smallest first, ↓ biggest first. None: your order."""
    picked = QtCore.Signal(list)                 # [[key, 1 or -1]...]

    def __init__(self):
        super().__init__()
        self.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(60)
        menu = QtWidgets.QMenu(self)
        box = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(box)
        grid.setContentsMargins(8, 6, 8, 6)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(2)
        self.rows = {}
        for r, (key, label) in enumerate(SORTS):
            tick = QtWidgets.QCheckBox(label)
            tick.toggled.connect(lambda on, k=key: self._tick(k, on))
            place = QtWidgets.QLabel()
            way = QtWidgets.QToolButton()
            way.setAutoRaise(True)
            way.clicked.connect(lambda _=False, k=key: self._flip(k))
            grid.addWidget(tick, r, 0)
            grid.addWidget(place, r, 1)
            grid.addWidget(way, r, 2)
            self.rows[key] = (tick, place, way)
        note = QtWidgets.QLabel("Ticked first sorts first; the next breaks ties.\nDragging a group goes back "
                                "to your order")
        note.setStyleSheet("color: gray")
        grid.addWidget(note, len(SORTS), 0, 1, 3)
        act = QtWidgets.QWidgetAction(menu)
        act.setDefaultWidget(box)
        menu.addAction(act)
        self.setMenu(menu)
        self.sorts: list = []
        self.set_sorts([])

    def set_sorts(self, sorts: list, unavailable=()) -> None:
        """Show these sorts; those `unavailable` (Along the map, with no map) greyed out."""
        self.sorts = [list(x) for x in sorts]
        on = {k: way for k, way in self.sorts if k not in unavailable}
        order = [k for k, _ in self.sorts if k in on]
        names = dict(SORTS)
        for key, (tick, place, way) in self.rows.items():
            tick.blockSignals(True)
            tick.setChecked(key in on)
            tick.setEnabled(key not in unavailable)
            tick.setToolTip("Tick a measure under Group alike stimuli first" if key in unavailable else "")
            tick.blockSignals(False)
            place.setText(str(order.index(key) + 1) if key in on else "")
            way.setVisible(key in on)
            way.setText("↑" if on.get(key, 1) > 0 else "↓")
            way.setToolTip("Smallest first: click for biggest first" if on.get(key, 1) > 0
                           else "Biggest first: click for smallest first")
        text = " › ".join(f"{names[k]} {'↑' if on[k] > 0 else '↓'}" for k in order) or "Your order"
        self.setText(text)
        self.setToolTip(f"The order of the groups: {text}. Tick measures in turn; dragging a group by its ⠿ "
                        "goes back to your order")

    def _tick(self, key: str, on: bool) -> None:
        sorts = [x for x in self.sorts if x[0] != key] + ([[key, sort_way(key)]] if on else [])
        self.set_sorts(sorts)
        self.picked.emit(sorts)

    def _flip(self, key: str) -> None:
        sorts = [[k, -way if k == key else way] for k, way in self.sorts]
        self.set_sorts(sorts)
        self.picked.emit(sorts)


class TrialPreview(QtWidgets.QWidget):
    """The highlighted trial, every channel in a short strip of its own on a shared time axis."""
    HEIGHT = 170                                  # the strips share this, so more channels mean shorter strips
    wanted = True                                 # False where a page shows the trial beside the list itself

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.caption = QtWidgets.QLabel()
        lay.addWidget(self.caption)
        self.view = pg.GraphicsLayoutWidget()
        self.view.setFixedHeight(self.HEIGHT)
        self.view.ci.layout.setSpacing(2)
        self.view.ci.layout.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        self._fg = theme.THEMES[theme.DARK].foreground
        self._last = None                         # what's shown, to draw again in a new theme
        self.apply_theme(theme.DARK)

    def apply_theme(self, mode: str) -> None:
        """The app's light or dark plots: background and labels (and draw it again)."""
        t = theme.THEMES.get(mode, theme.THEMES[theme.DARK])
        self._fg = t.foreground
        self.view.setBackground(t.background)
        if self._last is not None:
            self.show_trial(*self._last)

    def show_trial(self, title: str, channels: list[tuple[str, np.ndarray, float]], color: str | None = None) -> None:
        """channels: (name, samples, sample rate); color: the trial's group color, if it has one."""
        self._last = (title, channels, color)
        if not self.wanted:
            self.hide()
            return
        self.caption.setText(f"<b>{title}</b>" if channels else "")
        self.view.clear()
        first = None
        for r, (name, y, fs) in enumerate(channels):
            self.view.addLabel(f"Ch{r + 1}", row=r, col=0, color=self._fg)
            p = self.view.addPlot(row=r, col=1)
            p.setMenuEnabled(False)
            p.setMouseEnabled(False, False)
            p.hideButtons()
            p.hideAxis("bottom")
            p.hideAxis("left")
            p.setDownsampling(auto=True, mode="peak")
            p.setClipToView(True)
            p.plot(np.arange(len(y)) / fs, y, pen=pg.mkPen(color or self._fg, width=1))
            if first is None:
                first = p
            else:
                p.setXLink(first)
        self.setVisible(bool(channels))


class GroupTree(QtWidgets.QTreeWidget):
    """A tree whose top-level rows can be dragged to another place. Only those: dragging across
    the rows inside them still selects them."""
    moved = QtCore.Signal(str, int)              # a page's name, the row it goes to
    stepped = QtCore.Signal(int)                 # Up and Down (-1, 1), when step_keys: always on to another trial
    stepped_extend = QtCore.Signal(int)          # Shift+Up/Down (Record page): add the next trial to the highlight
    delete_pressed = QtCore.Signal()             # Delete or Backspace (Cmd+Backspace too)
    space_pressed = QtCore.Signal()              # Space: tick (or untick) what's highlighted
    step_keys = False
    own_selection = False   # Shift and Cmd clicks done here (the Record page): see mousePressEvent
    anchor = None           # ("block", i): where a Shift-click's range starts (the trial you're on)

    def _blocks_in_order(self) -> list:
        out = []
        for r in range(self.topLevelItemCount()):
            top = self.topLevelItem(r)
            for c in range(top.childCount()):
                d = top.child(c).data(0, ROLE)
                if isinstance(d, tuple) and d[0] == "block":
                    out.append(top.child(c))
        return out

    def _select_only(self, items) -> None:
        """Exactly these items selected, in one change (one overlay, not one per item)."""
        sel = QtCore.QItemSelection()
        for it in items:
            ix = self.indexFromItem(it)
            sel.select(ix, ix)
        self.selectionModel().select(sel, QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
                                     | QtCore.QItemSelectionModel.SelectionFlag.Rows)

    def mousePressEvent(self, ev):
        """Record page: a Shift-click highlights the trials from the one you're on to this one,
        replacing whatever was highlighted (just trials: no groups or averages); a Cmd-click adds
        or takes away one trial (opening it only when it's added). Plain clicks as usual."""
        item = self.itemAt(ev.position().toPoint())
        data = item.data(0, ROLE) if item is not None else None
        is_block = isinstance(data, tuple) and data[0] == "block"
        mods = ev.modifiers()
        if (self.own_selection and is_block and ev.button() == QtCore.Qt.MouseButton.LeftButton
                and ev.position().x() >= self.visualItemRect(item).x()):        # (not the ▸ arrow)
            if mods & QtCore.Qt.KeyboardModifier.ShiftModifier and self.anchor is not None:
                order = self._blocks_in_order()
                keys = [it.data(0, ROLE) for it in order]
                if self.anchor in keys:
                    a, b = keys.index(self.anchor), keys.index(data)
                    self._select_only(order[min(a, b):max(a, b) + 1])
                    self.setCurrentItem(item, 0, QtCore.QItemSelectionModel.SelectionFlag.NoUpdate)
                    self.itemClicked.emit(item, 0)
                    ev.accept()
                    return
            if mods & (QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.MetaModifier):
                keep = [it for it in self.selectedItems()
                        if isinstance(it.data(0, ROLE), tuple) and it.data(0, ROLE)[0] == "block" and it is not item]
                adding = not item.isSelected()
                self._select_only(keep + ([item] if adding else []))
                if adding:
                    self.itemClicked.emit(item, 0)
                ev.accept()
                return
        super().mousePressEvent(ev)
        if is_block and not mods:
            self.anchor = data

    def keyPressEvent(self, ev):
        if ev.key() in (QtCore.Qt.Key.Key_Delete, QtCore.Qt.Key.Key_Backspace) and self.selectedItems():
            self.delete_pressed.emit()
            return
        if ev.key() == QtCore.Qt.Key.Key_Space and not ev.modifiers() and self.selectedItems():
            self.space_pressed.emit()
            return
        if self.step_keys and ev.key() in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down):
            d = -1 if ev.key() == QtCore.Qt.Key.Key_Up else 1
            mods = ev.modifiers() & ~QtCore.Qt.KeyboardModifier.KeypadModifier
            if not mods:
                self.stepped.emit(d)
                return
            if self.own_selection and mods == QtCore.Qt.KeyboardModifier.ShiftModifier:
                self.stepped_extend.emit(d)
                return
        super().keyPressEvent(ev)

    def dragMoveEvent(self, ev):
        ev.acceptProposedAction()

    def dropEvent(self, ev):
        at = ev.position().toPoint()
        over = self.itemAt(at)
        item = self.currentItem()
        data = item.data(0, ROLE) if item is not None else None
        ev.setDropAction(QtCore.Qt.DropAction.CopyAction)       # the rows are rebuilt: nothing to remove
        ev.accept()
        if over is None or not (isinstance(data, tuple) and data[0] == "page"):
            return
        while over.parent() is not None:
            over = over.parent()
        row = self.indexOfTopLevelItem(over)
        if at.y() > self.visualItemRect(over).center().y():
            row += 1
        self.moved.emit(data[1], row)


class TrialsBrowser(QtWidgets.QWidget):
    activated = QtCore.Signal(object)           # LIVE or ("block", i)
    selection = QtCore.Signal(list)              # the block indices selected (a page: all its blocks)
    rename_requested = QtCore.Signal(str)        # a page's name
    move_requested = QtCore.Signal(int, str)     # block, page ("" asks for a new page's name)
    stim_channel_picked = QtCore.Signal(str)     # "" for None
    organize_picked = QtCore.Signal(str)         # "" by what was sent, "time" by start time
    delete_requested = QtCore.Signal(list)       # block indices: the trials highlighted (a group: all of it)
    split_requested = QtCore.Signal(list)        # block indices: make a trial of each stimulus they sent
    split_rest_requested = QtCore.Signal(list)   # block indices: cut where the stimulus goes back to 0 (asks how)
    stimuli_of = None                            # set by the owner: block index -> how many stimuli it sent
    regroup_requested = QtCore.Signal()          # sort the trials into groups again, from scratch
    label_changed = QtCore.Signal(str)           # the label for trials recorded from now on
    reset_requested = QtCore.Signal()
    color_requested = QtCore.Signal(str)         # a page's name: pick its color
    color_cleared = QtCore.Signal(str)           # a page's name: back to the default color
    hide_changed = QtCore.Signal(object, bool)   # ("page", name) or ("block", i), and whether it's hidden
    group_moved = QtCore.Signal(str, int)        # a page's name, the row it goes to
    sort_picked = QtCore.Signal(list)            # [[measure, 1 smallest first or -1]...]; [] your order
    combine_requested = QtCore.Signal(list)      # pages' names: make them one group
    split_page_requested = QtCore.Signal(str)    # a page you combined: back into its stimuli
    page_kinds: dict = {}                        # set by the owner: {page name: "alike" or "combined"}
    tick_highlighted = QtCore.Signal(list, list, bool)   # blocks, pages; True: untick everything else
    show_highlighted = QtCore.Signal(bool)               # the charts plot the highlighted, not the ticked
    step_requested = QtCore.Signal(int)
    step_extend_requested = QtCore.Signal(int)   # Shift+Up/Down: the next trial too (Record page)          # Up or Down in the list: the trial before or after

    def __init__(self, for_analysis: bool = False):
        super().__init__()
        self.for_analysis = for_analysis
        self.setObjectName("blocksPanel")
        if for_analysis:      # 210 when there's room, down to 170 on a small laptop
            self.setMinimumWidth(170)
            self.setMaximumWidth(210)
        else:
            self.setFixedWidth(230)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        # On Analysis what's above the blocks opens in a window of its own (self.extras).
        self.extras = QtWidgets.QWidget()         # the Channels window
        self.group_extras = QtWidgets.QWidget()   # the Groups window
        top = QtWidgets.QVBoxLayout(self.extras) if for_analysis else lay
        group_top = QtWidgets.QVBoxLayout(self.group_extras) if for_analysis else lay
        top.addWidget(QtWidgets.QLabel("Organize by"))
        self.organize = QtWidgets.QComboBox()
        self.organize.addItem("Stimulus generated", "")
        self.organize.addItem("Start time", "time")
        self.organize.setToolTip("Stimulus generated: a group for each different stimulus; one sent at several sizes "
                                 "(a Complex Stimulus family) smallest first. Trials Newt didn't send are sorted by "
                                 "the Stimulus channel. Start time: every trial in one group, in the order it was "
                                 "recorded. Remembered for this session")
        self.organize.activated.connect(lambda *_: self.organize_picked.emit(self.organize.currentData() or ""))
        self.btn_regroup = QtWidgets.QPushButton("Regroup")
        self.btn_regroup.setToolTip("Sort every trial into groups again from scratch (e.g. after a recording "
                                    "finishes). Group names you gave and trials you moved stay")
        self.btn_regroup.clicked.connect(lambda: self.later(self.regroup_requested.emit))
        org = QtWidgets.QHBoxLayout()
        org.setContentsMargins(0, 0, 0, 0)
        org.addWidget(self.organize, 1)
        org.addWidget(self.btn_regroup)
        top.addLayout(org)
        # The stimulus channel (also on the Analysis tab): it sorts the blocks into pages.
        top.addWidget(QtWidgets.QLabel("Stimulus channel"))
        self.stim_ch = QtWidgets.QComboBox()
        self._stim_tip = ("The channel that recorded the stimulus, set any time: trials with the same "
                          "stimulus go on one group. With None, the notes of each stimulus are used. "
                          "Remembered for this session (and the same setting as on Analysis)")
        self.stim_ch.activated.connect(lambda *_: self.stim_channel_picked.emit(self.stim_ch.currentData() or ""))
        top.addWidget(self.stim_ch)
        self.btn_reset = QtWidgets.QPushButton("Reset groups")
        self.btn_reset.setToolTip("Forget the group names and moved trials, and sort the trials into "
                                  "groups again from the stimulus channel")
        self.btn_reset.clicked.connect(lambda: self.later(self.reset_requested.emit))
        self.settings = QtWidgets.QFormLayout()  # what a page adds with add_setting
        self.settings.setContentsMargins(0, 0, 0, 0)
        top.addLayout(self.settings)
        if for_analysis:
            top.addStretch(1)
        self.group_settings = QtWidgets.QFormLayout()
        self.group_settings.setContentsMargins(0, 0, 0, 0)
        if for_analysis:
            group_top.addLayout(self.group_settings)
        if for_analysis:
            group_top.addWidget(self.btn_reset)
            group_top.addStretch(1)
        else:
            # Record page: a label for the trials recorded from now on (Reset groups is on Analysis)
            lay.addWidget(QtWidgets.QLabel("Trial label"))
            self.label_box = QtWidgets.QLineEdit()
            self.label_box.setPlaceholderText("Optional, e.g. Cell 1")
            self.label_box.setClearButtonEnabled(True)
            self.label_box.setToolTip("Saved with every trial recorded from now on, and shown after its name. "
                                      "Change it when you move to a new cell; clear it for none")
            self.label_box.editingFinished.connect(lambda: self.label_changed.emit(self.label_box.text().strip()))
            lay.addWidget(self.label_box)
        self.btn_groups = QtWidgets.QPushButton("Groups…")
        self.btn_groups.setToolTip("The colors of groups and trials, Spread, and Reset groups")
        self.btn_groups.hide()                    # no longer in the pane; the Groups window is still built
        lay.addSpacing(6)
        self.title = QtWidgets.QLabel("<b>Trials</b>")
        lay.addWidget(self.title)
        self.sort_box = SortPicker()
        self.sort_box.picked.connect(lambda sorts: self.later(lambda: self.sort_picked.emit(sorts)))
        sort = QtWidgets.QHBoxLayout()
        sort.addWidget(QtWidgets.QLabel("Sort by"))
        sort.addWidget(self.sort_box, 1)
        if for_analysis:
            lay.addLayout(sort)
        else:
            self.sort_box.hide()
        self.btn_tick_hl = QtWidgets.QPushButton("Tick highlighted")
        self.btn_tick_hl.setToolTip("Tick the highlighted groups and trials, leaving the others as they are. A trial you "
                                    "unticked stays unticked when its group is ticked: highlight the trial to tick it. "
                                    "Highlight many with Shift-click or Cmd-click (dragging a group moves it)")
        self.btn_only_hl = QtWidgets.QPushButton("Only highlighted")
        self.btn_only_hl.setToolTip("Tick the highlighted groups and trials and untick everything else, so the "
                                    "charts and the spike search use just those")
        for b, only in ((self.btn_tick_hl, False), (self.btn_only_hl, True)):
            b.setEnabled(False)
            b.clicked.connect(lambda _=False, only=only: self.tick_highlighted.emit(
                self.highlighted_trials(), self.selected_pages(), only))
        self.btn_select = QtWidgets.QPushButton("Tick all")
        self.btn_select.setToolTip("Tick every group and trial")
        self.btn_deselect = QtWidgets.QPushButton("Untick all")
        self.btn_deselect.setToolTip("Untick every group and trial")
        self.btn_combine = QtWidgets.QPushButton("Merge groups")
        self.btn_combine.setToolTip("Merge the highlighted groups into one group (Cmd/Shift-click to highlight several). "
                                    "Each keeps its stimuli inside, so Unmerge puts them back")
        self.btn_combine.clicked.connect(
            lambda: self.later(lambda names=self._pages_highlighted(): self.combine_requested.emit(names)))
        self.btn_split = QtWidgets.QPushButton("Unmerge")
        self.btn_split.clicked.connect(
            lambda: self.later(lambda names=self._pages_highlighted(): self.split_page_requested.emit(names[0])))
        for b in (self.btn_combine, self.btn_split):
            b.setEnabled(False)
        hl = QtWidgets.QGridLayout()                  # all the ticking buttons together
        hl.setSpacing(4)
        hl.addWidget(self.btn_tick_hl, 0, 0)
        hl.addWidget(self.btn_only_hl, 0, 1)
        hl.addWidget(self.btn_select, 1, 0)
        hl.addWidget(self.btn_deselect, 1, 1)
        hl.addWidget(self.btn_combine, 2, 0)
        hl.addWidget(self.btn_split, 2, 1)
        self.chk_show_hl = QtWidgets.QCheckBox("Charts show highlighted")
        self.chk_show_hl.setToolTip("Plot just the highlighted groups and trials, leaving the ticks as they are. "
                                    "With nothing highlighted the charts plot the ticked ones")
        self.chk_show_hl.toggled.connect(lambda on: self.later(lambda: self.show_highlighted.emit(on)))
        hl.addWidget(self.chk_show_hl, 3, 0, 1, 2)
        if for_analysis:
            lay.addLayout(hl)
        else:
            self.btn_combine.hide()
            self.btn_split.hide()
            self.btn_select.hide()
            self.btn_deselect.hide()
            self.btn_tick_hl.hide()
            self.btn_only_hl.hide()
            self.chk_show_hl.hide()
        self.tree = GroupTree()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setMinimumHeight(60)           # its settings above still fit a small laptop screen
        # Cmd/Shift-click several blocks (or pick a page) to overlay them
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.own_selection = True       # Shift and Cmd clicks: see GroupTree.mousePressEvent
        # Up and Down step trial to trial, opening its group and closing the one left (both panels)
        self.tree.step_keys = True
        self.tree.stepped.connect(self.step_requested)
        self.tree.stepped_extend.connect(self.step_extend_requested)
        if for_analysis:
            self.tree.setDragEnabled(True)
            self.tree.setAcceptDrops(True)
            self.tree.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
            self.tree.setDefaultDropAction(QtCore.Qt.DropAction.CopyAction)
            self.tree.itemChanged.connect(self._ticked)
            self.tree.moved.connect(lambda name, row: self.later(lambda: self.group_moved.emit(name, row)))
        self.tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.delete_pressed.connect(self._delete_highlighted)
        self.tree.space_pressed.connect(self._space)
        self.tree.itemClicked.connect(lambda item, *_: self.later(lambda d=item.data(0, ROLE): self.activated.emit(d)))
        self.tree.itemDoubleClicked.connect(lambda item, *_: self.later(lambda d=item.data(0, ROLE): self._double(d)))
        self.tree.itemSelectionChanged.connect(
            lambda: self.later(lambda picked=self.selected_blocks(): self.selection.emit(picked)))
        self.tree.itemSelectionChanged.connect(self._highlight_changed)
        lay.addWidget(self.tree, 1)
        if for_analysis:                          # a click anywhere outside the browser drops the highlight
            QtWidgets.QApplication.instance().installEventFilter(self)
        self.preview = TrialPreview()
        self.preview.hide()
        if for_analysis:
            lay.addWidget(self.preview)
        self._open: set[str] = set()              # the pages you've expanded
        self.tree.itemExpanded.connect(lambda item: self._opened(item, True))
        self.tree.itemCollapsed.connect(lambda item: self._opened(item, False))
        self._pages: list[tuple[str, list[int]]] = []
        self._home = lambda i: None
        self._queue: list = []
        self._timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self._run)

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(self.maximumWidth(), super().sizeHint().height()) if self.for_analysis \
            else super().sizeHint()

    def add_setting(self, label: str, widget: QtWidgets.QWidget) -> None:
        self.settings.addRow(label, widget)

    def add_group_setting(self, label: str, widget: QtWidgets.QWidget) -> None:
        self.group_settings.addRow(label, widget)

    # -- acting once Qt is done with the event ---------------------------------------------
    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.MouseButtonPress and isinstance(obj, QtWidgets.QWidget) \
                and obj.window() is self.window() and self.isVisible() and self.tree.selectedItems() \
                and not self.chk_show_hl.isChecked() \
                and not self.isAncestorOf(obj) and obj is not self:
            self.tree.clearSelection()
        return False

    def later(self, fn) -> None:
        """Run fn once Qt is done with the event in hand (the timer goes with the panel)."""
        self._queue.append(fn)
        self._timer.start()

    def _run(self) -> None:
        q, self._queue = self._queue, []
        for fn in q:
            fn()

    # -- showing -----------------------------------------------------------------------------
    def set_organize(self, key: str, enabled: bool = True) -> None:
        self.organize.blockSignals(True)
        self.organize.setCurrentIndex(max(0, self.organize.findData(key or "")))
        self.organize.setEnabled(enabled)
        self.organize.blockSignals(False)

    def set_stim_channels(self, names: list[str], current: str, enabled: bool) -> None:
        self.stim_ch.blockSignals(True)
        self.stim_ch.clear()
        self.stim_ch.addItem("None (use the notes)", "")
        for n in names:
            self.stim_ch.addItem(n, n)
        self.stim_ch.setCurrentIndex(max(0, self.stim_ch.findData(current)))
        self.stim_ch.setEnabled(enabled)
        self.stim_ch.setToolTip(self._stim_tip if enabled else
                                "Record a trial first: the setting belongs to the session")
        self.stim_ch.blockSignals(False)

    def populate(self, top: str | None, pages: list[tuple[str, list[int]]], colors: list[str],
                 labels: dict[int, tuple], home, can_reset: bool, busy: bool,
                 hidden_pages=(), hidden_blocks=()) -> None:
        """top: LIVE or None; pages: [(name, block indices)]; labels: block ->
        (file stem, duration text, and maybe a note); home(i): block i's stimulus page;
        hidden_pages, hidden_blocks: what's unticked, by page name and block index."""
        self._pages, self._home = pages, home
        tree = self.tree
        tree.blockSignals(True)
        tree.clear()

        def bold(item):
            f = item.font(0)
            f.setBold(True)
            item.setFont(0, f)
            return item

        if top is not None:
            item = bold(QtWidgets.QTreeWidgetItem(["● Live"]))
            item.setData(0, ROLE, top)
            tree.addTopLevelItem(item)
        n_blocks = 0
        for g, (name, blocks) in enumerate(pages):
            ticked = [i for i in blocks if i not in hidden_blocks]
            some = self.for_analysis and 0 < len(ticked) < len(blocks)
            kind = self.page_kinds.get(name, "") if self.for_analysis else ""
            head = bold(QtWidgets.QTreeWidgetItem([("⠿ " if self.for_analysis else "") + f"{name}  ({len(blocks)})"
                                                   + (f"  · {kind}" if kind else "")
                                                   + (f"  · {len(ticked)} ticked" if some else "")]))
            head.setData(0, ROLE, ("page", name))
            # no color dot on Analysis: beside the DataPad no plot has drawn the groups in color yet
            if (name not in hidden_pages or some) and not self.for_analysis:
                head.setIcon(0, style.dot_icon(colors[g % len(colors)]))
            # unticked when none of its trials is (new trials start so): ticking it ticks them all
            self._tick(head, not ticked and (name in hidden_pages or bool(blocks)), True)
            if some:                              # some of its trials ticked: say so, even folded away
                head.setCheckState(0, QtCore.Qt.CheckState.PartiallyChecked)
            head.setToolTip(0, f"{name}: " + ("joined by Group alike stimuli (Keep these groups to keep it); "
                                              if kind == "alike" else "groups you merged (Unmerge puts them back); "
                                              if kind == "combined" else "")
                            + ("click to see this group's average; double-click to rename it; "
                                              "right-click to change its color" if self.for_analysis else
                                              "double-click to rename this group; its trials take the new name"))
            tree.addTopLevelItem(head)
            if len(blocks) >= 2:                  # the group's average first
                n_avg = len(ticked) if self.for_analysis and ticked else len(blocks)
                avg = QtWidgets.QTreeWidgetItem([f"Average ({n_avg}" + (f" of {len(blocks)})" if n_avg < len(blocks)
                                                                          else ")")])
                f = avg.font(0)
                f.setItalic(True)
                avg.setFont(0, f)
                avg.setData(0, ROLE, ("avg", name))
                avg.setFlags(avg.flags() & ~QtCore.Qt.ItemFlag.ItemIsDragEnabled & ~QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                avg.setToolTip(0, f"Every channel averaged over the {n_avg} trials of {name}"
                                  + (" ticked" if n_avg < len(blocks) else "") + ", "
                                  "sample by sample from each trial's start: the average stimulus and response")
                head.addChild(avg)
            for k, i in enumerate(blocks, 1):
                stem, dur, *note = labels.get(i, (f"trial {i + 1}", "?"))
                item = QtWidgets.QTreeWidgetItem([f"{name} {k}" + "".join(f"   {n}" for n in note)])
                item.setData(0, ROLE, ("block", i))
                self._tick(item, i in hidden_blocks, False)
                item.setToolTip(0, f"{stem}, {dur}: click or drag across trials to analyze just those; "
                                   "Cmd/Shift-click to add more; right-click to move it to another group"
                                if self.for_analysis else
                                f"{stem}, {dur}: click to look at it; Cmd/Shift-click several to overlay "
                                "them; right-click to move it to another group")
                head.addChild(item)
            head.setExpanded(name in self._open)
            n_blocks += len(blocks)
        self.title.setText(f"<b>Trials</b> ({n_blocks})" + (f" in {len(pages)} groups" if len(pages) > 1 else ""))
        self.btn_reset.setEnabled(can_reset)
        tree.blockSignals(False)
        tree.setEnabled(not busy)
        tree.setToolTip("Pick a group to see its average, or click or drag across trials to see those trials"
                        if self.for_analysis
                        else "Stop recording to look at other trials" if busy else
                        "Click a trial to look at it (this stops acquiring). Live goes back, and Record "
                        "carries on adding to the same session")

    def _opened(self, item: QtWidgets.QTreeWidgetItem, on: bool) -> None:
        data = item.data(0, ROLE)
        if isinstance(data, tuple) and data[0] == "page":
            self._open = self._open | {data[1]} if on else self._open - {data[1]}

    def _tick(self, item: QtWidgets.QTreeWidgetItem, hidden: bool, draggable: bool) -> None:
        """Give an item its check box, in Analysis."""
        F = QtCore.Qt.ItemFlag
        if not self.for_analysis:
            return
        flags = item.flags() | F.ItemIsUserCheckable
        item.setFlags(flags | F.ItemIsDragEnabled if draggable else flags & ~F.ItemIsDragEnabled)
        item.setCheckState(0, QtCore.Qt.CheckState.Unchecked if hidden else QtCore.Qt.CheckState.Checked)
        if hidden:
            item.setForeground(0, self.palette().color(self.palette().ColorGroup.Disabled,
                                                       self.palette().ColorRole.Text))

    def _ticked(self, item: QtWidgets.QTreeWidgetItem, column: int) -> None:
        data = item.data(0, ROLE)
        hidden = item.checkState(0) != QtCore.Qt.CheckState.Checked
        if isinstance(data, tuple):
            self.later(lambda: self.hide_changed.emit(data, hidden))

    def items(self):
        """Every item, pages and blocks, top to bottom."""
        for r in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(r)
            yield top
            for c in range(top.childCount()):
                yield top.child(c)

    def stops(self) -> list:
        """What ↑ ↓ step through: Live and the blocks, in order."""
        return [it for it in self.items() if it.data(0, ROLE) == LIVE
                or (isinstance(it.data(0, ROLE), tuple) and it.data(0, ROLE)[0] == "block")]

    def mark(self, want, overlay: list[int]) -> None:
        """Make `want` (LIVE or ("block", i)) current; select the overlaid blocks, if any."""
        tree = self.tree
        tree.blockSignals(True)
        for item in self.items():
            data = item.data(0, ROLE)
            if data == want:
                if isinstance(want, tuple) and want[0] == "block" and not overlay:
                    tree.anchor = want           # a Shift-click's range starts at the trial shown
                if overlay:                      # don't disturb a multiple selection
                    tree.setCurrentItem(item, 0, QtCore.QItemSelectionModel.SelectionFlag.NoUpdate)
                else:
                    tree.setCurrentItem(item)
                tree.scrollToItem(item)
            if isinstance(data, tuple) and data[0] == "block":
                item.setSelected(data[1] in overlay or (not overlay and data == want))
            elif isinstance(data, tuple) and not overlay:    # groups and averages: only the one shown
                item.setSelected(data == want)
        tree.blockSignals(False)

    def reveal(self, block, leaving=None) -> None:
        """Highlight just this trial (a block index, or ("block", i) / ("avg", group)), opening its
        group; close the group of the one being left."""
        want = block if isinstance(block, tuple) else ("block", block)
        gone = leaving if isinstance(leaving, tuple) or leaving is None else ("block", leaving)
        item = next((it for it in self.items() if it.data(0, ROLE) == want), None)
        if item is None:
            return
        old = next((it for it in self.items() if it.data(0, ROLE) == gone), None) if gone is not None else None
        if old is not None and old.parent() is not None and old.parent() is not item.parent():
            old.parent().setExpanded(False)
        if item.parent() is not None:
            item.parent().setExpanded(True)
        self.mark(want, [])

    def select(self, blocks: list[int], pages: list[str] = ()) -> None:
        """Select just these blocks and pages, without reporting it."""
        self.tree.blockSignals(True)
        for item in self.items():
            data = item.data(0, ROLE)
            item.setSelected(isinstance(data, tuple) and
                             (data[1] in pages if data[0] == "page" else
                              data[0] == "block" and data[1] in blocks))
        self.tree.blockSignals(False)

    def _highlight_changed(self) -> None:
        on = bool(self.tree.selectedItems())
        self.btn_tick_hl.setEnabled(on)
        self.btn_only_hl.setEnabled(on)
        names = self._pages_highlighted()
        self.btn_combine.setEnabled(len(names) >= 2)
        kind = self.page_kinds.get(names[0], "") if len(names) == 1 else ""
        self.btn_split.setEnabled(kind == "combined")
        self.btn_split.setToolTip("Made by Group alike stimuli: Keep these groups (in Groups) first, then Unmerge"
                                  if kind == "alike" else "Put this merged group back into its stimuli" if kind == "combined"
                                  else "Highlight a merged group to unmerge it")

    def _pages_highlighted(self) -> list[str]:
        """The groups highlighted (or whose Average is), once each."""
        return list(dict.fromkeys(self.selected_pages()))

    def selected_blocks(self) -> list[int]:
        """The blocks selected; a selected page counts as all its blocks."""
        picked = set()
        for item in self.tree.selectedItems():
            data = item.data(0, ROLE)
            if isinstance(data, tuple) and data[0] == "block":
                picked.add(int(data[1]))
            elif isinstance(data, tuple) and data[0] == "page":
                kids = (item.child(c).data(0, ROLE) for c in range(item.childCount()))
                picked.update(int(d[1]) for d in kids if isinstance(d, tuple) and d[0] == "block")
        return sorted(picked)

    def highlighted_trials(self) -> list[int]:
        """The trials highlighted themselves (not those of a highlighted group)."""
        return sorted({int(it.data(0, ROLE)[1]) for it in self.tree.selectedItems()
                       if isinstance(it.data(0, ROLE), tuple) and it.data(0, ROLE)[0] == "block"})

    def selected_pages(self) -> list[str]:
        """The names of the pages selected, or whose Average is (not those with just some
        blocks selected)."""
        return [item.data(0, ROLE)[1] for item in self.tree.selectedItems()
                if isinstance(item.data(0, ROLE), tuple) and item.data(0, ROLE)[0] in ("page", "avg")]

    # -- page actions --------------------------------------------------------------------------
    def _double(self, data) -> None:
        if isinstance(data, tuple) and data[0] == "page":
            self.rename_requested.emit(data[1])

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        data = item.data(0, ROLE) if item else None
        if not isinstance(data, tuple) or not self.tree.isEnabled():
            return
        menu = QtWidgets.QMenu(self)
        if data[0] == "page":
            menu.addAction("Rename group…", lambda: self.later(lambda: self.rename_requested.emit(data[1])))
            menu.addAction("Color…", lambda: self.later(lambda: self.color_requested.emit(data[1])))
            menu.addAction("Default color", lambda: self.later(lambda: self.color_cleared.emit(data[1])))
        else:
            i = int(data[1])
            here = next((name for name, blocks in self._pages if i in blocks), None)
            to = menu.addMenu("Move to group")
            for name, _ in self._pages:
                if name != here:
                    to.addAction(name, lambda name=name: self.later(lambda: self.move_requested.emit(i, name)))
            to.addSeparator()
            to.addAction("New group…", lambda: self.later(lambda: self.move_requested.emit(i, "")))
            home = self._home(i)
            if home is not None and home != here:
                menu.addAction(f"Back to its stimulus group ({home})",
                               lambda: self.later(lambda: self.move_requested.emit(i, home)))
        if not item.isSelected():            # right-clicked outside the highlight: just this one
            self.tree.clearSelection()
            item.setSelected(True)
        picked = self.selected_blocks()
        n = len(picked)
        if n:
            menu.addSeparator()
            many = [i for i in picked if self.stimuli_of is not None and self.stimuli_of(i) > 1]
            if many:                          # Repeat or Raise sent several: a trial for each
                menu.addAction("Cut into a trial per stimulus",
                               lambda: self.later(lambda: self.split_requested.emit(many)))
            at_rest = menu.addAction("Cut where the stimulus goes back to 0…",
                                     lambda: self.later(lambda: self.split_rest_requested.emit(picked)))
            at_rest.setEnabled(bool(self.stim_ch.currentData()))
            at_rest.setToolTip("Cut each trial where its stimulus channel goes back to 0: works on any trial, "
                               "even with no stimulus notes" if at_rest.isEnabled()
                               else "Pick the Stimulus channel first (in Channels)")
            menu.setToolTipsVisible(True)
            names = self._pages_highlighted() if self.for_analysis else []
            if len(names) >= 2:
                menu.addAction(f"Merge {len(names)} groups",
                               lambda: self.later(lambda: self.combine_requested.emit(names)))
            elif len(names) == 1 and self.page_kinds.get(names[0]) == "combined":
                menu.addAction("Unmerge into its stimuli",
                               lambda: self.later(lambda: self.split_page_requested.emit(names[0])))
            menu.addAction(f"Delete {n} trial{'' if n == 1 else 's'}…", self._delete_highlighted)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _space(self) -> None:
        """Space: tick the highlighted groups and trials; if they're all ticked, untick them."""
        if not self.for_analysis:
            return
        boxes = [it for it in self.tree.selectedItems() if it.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable]
        if not boxes:
            return
        if any(it.checkState(0) != QtCore.Qt.CheckState.Checked for it in boxes):
            blocks, pages = self.highlighted_trials(), self._pages_highlighted()
            self.later(lambda: self.tick_highlighted.emit(blocks, pages, False))
        else:
            for data in [it.data(0, ROLE) for it in boxes]:
                self.later(lambda d=data: self.hide_changed.emit(d, True))

    def _delete_highlighted(self) -> None:
        picked = self.selected_blocks()
        if picked and self.tree.isEnabled():
            self.later(lambda: self.delete_requested.emit(picked))
