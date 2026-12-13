"""Tabs across the top (Acquisition, Analysis, Data Simulation, Lessons), some with sub-pages
under them (Acquisition: Record, Stimulator, Trials), and an optional split: two
pages side by side or one above the other.

A page is one widget, so it can only be in one half at a time. Any page can go in
either half, two sub-pages of the same tab included. Picking the page that's
already open in the other half goes back to one page, showing it full screen.
Picking a tab shows the sub-page last used under it (one the other half isn't
showing, if there is one).
"""
from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

ONE, SIDE, STACKED = "off", "h", "v"


class _MarkBar(QtWidgets.QTabBar):
    """A tab bar that outlines the tabs students don't see (visibility.mark), for the instructor."""

    def __init__(self):
        super().__init__()
        self.marks: dict[int, tuple[str, str]] = {}

    def set_marks(self, marks: dict[int, tuple[str, str]]) -> None:
        if marks != self.marks:
            self.marks = marks
            for i in range(self.count()):
                self.setTabToolTip(i, f"Students: {marks[i][1].lower()}" if i in marks else "")
            self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self.marks:
            from . import visibility
            p = QtGui.QPainter(self)
            for i, m in self.marks.items():
                if i < self.count() and self.isTabVisible(i):
                    visibility.paint_mark(p, self.tabRect(i), m, tag=False)


def _tab_bar(name: str = "") -> QtWidgets.QTabBar:
    bar = _MarkBar()
    if name:
        bar.setObjectName(name)
    bar.setDrawBase(False)
    bar.setExpanding(False)
    # No ◀ ▶ scroll arrows when the tabs don't fit; shorten the names ("Analy…") instead.
    bar.setUsesScrollButtons(False)
    bar.setElideMode(QtCore.Qt.TextElideMode.ElideRight)
    bar.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
    return bar


class _Pane(QtWidgets.QWidget):
    picked = QtCore.Signal(int, str)        # pane index, page id
    group_picked = QtCore.Signal(int, str)  # pane index, tab (group) id
    _held = None                            # the corner widget, floating at the top right

    def hold(self, w: QtWidgets.QWidget | None) -> None:
        """Float `w` at the top right, across the tab row and the row under it, so neither
        row grows to fit it; the rows keep room for it at their right ends."""
        if self._held is not None and self._held is not w:
            self._held.removeEventFilter(self)
        self._held = w
        if w is not None:
            w.setParent(self)
            w.show()
            w.installEventFilter(self)
        self._make_room()
        if getattr(self, "_sub_ids", None):
            self.sub_head.setVisible(len(self._sub_ids) > 1 or w is not None)
        QtCore.QTimer.singleShot(0, self._place_held)

    def eventFilter(self, obj, ev):
        # what it holds changed size (the stimulus chip shown, or its text longer): fitted
        # again at once, or the chip is squeezed into the room it had ("Stim" with Stop cut off)
        if obj is self._held and ev.type() == QtCore.QEvent.Type.LayoutRequest \
                and obj.sizeHint().width() != obj.width():
            self._place_held()
        return False

    def _make_room(self) -> None:
        w = self._held
        room = 8 if w is None else w.sizeHint().width() + 16
        if self.head_layout.contentsMargins().right() != room:
            self.head_layout.setContentsMargins(8, 0, room, 0)
            self.sub_layout.setContentsMargins(8, 0, room, 0)

    def _place_held(self) -> None:
        w = self._held
        if w is None or w.parentWidget() is not self:
            return
        self._make_room()
        head_h = self.head_layout.parentWidget().height()
        below = self.sub_head.height() if self.sub_head.isVisible() else head_h
        w.setFixedHeight(max(head_h, head_h + below - 6))
        w.adjustSize()
        w.move(self.width() - w.width() - 8, 3)
        w.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_held()

    def __init__(self, index: int, groups: list[tuple[str, str, list[str]]], names: dict[str, str]):
        super().__init__()
        self.index, self.groups, self.names = index, groups, names
        self.group_of = {pid: gid for gid, _, kids in groups for pid in kids}
        self.mark_of = lambda pid: None    # (color, words) for a page students don't see (gui.py)
        self.hidden: set[str] = set()      # pages kept out of the bars (visibility.py); the TabArea's
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QtWidgets.QWidget()
        head.setObjectName("paneHead")
        head.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(8, 0, 8, 0)
        self.bar = _tab_bar()
        for _, gname, _ in groups:
            self.bar.addTab(gname)
        self.bar.tabBarClicked.connect(lambda k: k >= 0 and self.group_picked.emit(self.index, self.groups[k][0]))
        hl.addWidget(self.bar)
        hl.addStretch(1)
        self.head_layout = hl
        lay.addWidget(head)
        # The sub-pages of the tab that's open, when it has more than one.
        self.sub_head = QtWidgets.QWidget()
        self.sub_head.setObjectName("subHead")
        self.sub_head.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        sl = self.sub_layout = QtWidgets.QHBoxLayout(self.sub_head)
        sl.setContentsMargins(8, 0, 8, 0)
        self.sub_bar = _tab_bar("subTabs")
        self.sub_bar.tabBarClicked.connect(self._sub_clicked)
        sp = self.sub_bar.sizePolicy()           # hidden on a one-page tab, its row keeps its height
        sp.setRetainSizeWhenHidden(True)
        self.sub_bar.setSizePolicy(sp)
        sl.addWidget(self.sub_bar)
        sl.addStretch(1)
        self.sub_head.hide()
        lay.addWidget(self.sub_head)
        self._sub_ids: list[str] = []
        # The page, in a scroll area: when the window is smaller than the page needs, the
        # page scrolls instead of holding the window bigger than the screen.
        self.body_box = QtWidgets.QWidget()
        self.body = QtWidgets.QVBoxLayout(self.body_box)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidget(self.body_box)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)
        lay.addWidget(self.scroll, 1)
        self.page_id: str | None = None

    def _sub_clicked(self, k: int) -> None:
        if 0 <= k < len(self._sub_ids):
            self.picked.emit(self.index, self._sub_ids[k])

    def _set_heads(self, pid: str) -> None:
        gid = self.group_of[pid]
        gi = next(i for i, g in enumerate(self.groups) if g[0] == gid)
        kids = [k for k in self.groups[gi][2] if k not in self.hidden or k == pid]
        self.bar.blockSignals(True)
        for i, (_, _, ks) in enumerate(self.groups):
            self.bar.setTabVisible(i, i == gi or any(k not in self.hidden for k in ks))
        self.bar.setCurrentIndex(gi)
        self.bar.blockSignals(False)
        self.sub_bar.blockSignals(True)
        if kids != self._sub_ids:
            while self.sub_bar.count():
                self.sub_bar.removeTab(0)
            for k in kids:
                self.sub_bar.addTab(self.names[k])
            self._sub_ids = list(kids)
        self.sub_bar.setCurrentIndex(kids.index(pid))
        self.sub_bar.blockSignals(False)
        mark = self.mark_of
        self.sub_bar.set_marks({i: m for i, k in enumerate(kids) if (m := mark(k))})
        gm = {}
        for i, (_, _, ks) in enumerate(self.groups):
            ms = [mark(k) for k in ks]
            if ms and all(ms):                  # every page of the tab is kept from students
                gm[i] = ms[0]
        self.bar.set_marks(gm)
        # the picked tab's name is bold, so a pixel or two wider than it was: the bar asks for
        # its room again, or a name beside it is cut short ("Single Pl…") for want of a pixel
        self.sub_bar.updateGeometry()
        # a tab with one page still keeps the (empty) sub row while this pane holds the corner
        # box, which is two rows tall: else the box hangs over the page (a Refresh button under it)
        self.sub_bar.setVisible(len(kids) > 1)
        self.sub_head.setVisible(len(kids) > 1 or self._held is not None)
        QtCore.QTimer.singleShot(0, self._place_held)

    def show_page(self, pid: str, widget: QtWidgets.QWidget):
        self._set_heads(pid)
        if self.page_id == pid and widget.parent() is self.body_box:
            return
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w is not None:
                w.hide()
        self.body.addWidget(widget)
        widget.show()
        self.page_id = pid


class TabArea(QtWidgets.QWidget):
    """The pages under the tab bars. `changed` fires whenever what's visible changes.

    `pages` are the pages themselves, [(id, name, widget)]. `groups` puts them under
    tabs, [(tab id, tab name, [page ids])]; without it every page is its own tab."""

    changed = QtCore.Signal()

    def __init__(self, pages: list[tuple[str, str, QtWidgets.QWidget]],
                 groups: list[tuple[str, str, list[str]]] | None = None):
        super().__init__()
        self.ids = [pid for pid, _, _ in pages]
        self.names = {pid: name for pid, name, _ in pages}
        self.pages = {pid: w for pid, _, w in pages}
        if groups is None:
            groups = [(pid, name, [pid]) for pid, name, _ in pages]
        groups = [(g, n, [k for k in kids if k in self.pages]) for g, n, kids in groups]
        self.groups = [g for g in groups if g[2]]
        grouped = [k for _, _, kids in self.groups for k in kids]
        if sorted(grouped) != sorted(self.ids):
            raise ValueError("every page must be under exactly one tab")
        self.group_of = {pid: gid for gid, _, kids in self.groups for pid in kids}
        self.last = {gid: kids[0] for gid, _, kids in self.groups}   # last sub-page used, per tab
        self.layout_mode = ONE
        self.shown = [self.ids[0], self._second(self.ids[0])]           # Record | Stimulator
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(7)
        self.panes = [_Pane(i, self.groups, self.names) for i in range(2)]
        for p in self.panes:
            p.picked.connect(self.pick)
            p.group_picked.connect(self.pick_group)
            self.splitter.addWidget(p)
        lay.addWidget(self.splitter)
        self._hold = QtWidgets.QWidget()          # parks pages that aren't shown
        self._hold.hide()
        for w in self.pages.values():
            w.setParent(self._hold)
        self._place()

    def _second(self, first: str) -> str:
        """What a new split puts in the other half when both would show the same page:
        the first other page (Record and Stimulator side by side, by default)."""
        return next((i for i in self.ids if i != first and i not in self.hidden),
                    next(i for i in self.ids if i != first))

    hidden: set = frozenset()

    def set_mark_of(self, fn) -> None:
        """fn(pid) -> (color, words) or None: outline the tabs students don't see (visibility.py)."""
        for pane in self.panes:
            pane.mark_of = fn

    def set_hidden(self, pids) -> None:
        """Keep these pages out of the tab bars (visibility.py: what students see). A page on
        show that becomes hidden gives way to the first page that isn't; one page always stays."""
        hidden = {p for p in pids if p in self.pages}
        if not [p for p in self.ids if p not in hidden]:
            hidden = set()
        self.hidden = hidden
        for pane in self.panes:
            pane.hidden = hidden
            pane._sub_ids = []
        free = [p for p in self.ids if p not in hidden]
        self.shown = [p if p not in hidden else free[0] for p in self.shown]
        if self.shown[0] == self.shown[1]:
            self.shown[1] = self._second(self.shown[0])
        self._place()

    # -- what's visible --------------------------------------------------------
    @property
    def split(self) -> bool:
        return self.layout_mode != ONE

    def visible(self) -> list[str]:
        return self.shown[:2] if self.split else self.shown[:1]

    def is_visible(self, pid: str) -> bool:
        return pid in self.visible()

    def shares_screen(self, pid: str) -> bool:
        """True if `pid` is showing in one half of a split (not full screen)."""
        return self.split and self.is_visible(pid)

    # -- changing it -------------------------------------------------------------
    def pick(self, pane: int, pid: str) -> None:
        """A page was picked in a pane (a sub-page, or a tab with no sub-pages)."""
        if self.split and self.shown[1 - pane] == pid:
            # Already open in the other half: show it full screen instead.
            other = self.shown[pane]
            self.shown = [pid, other]
            self.layout_mode = ONE
        else:
            self.shown[pane] = pid
        self._place()

    def pick_group(self, pane: int, gid: str) -> None:
        """A tab was clicked: show its last-used sub-page, or another of its sub-pages
        if that one is in the other half."""
        kids = [k for k in next(k for g, _, k in self.groups if g == gid) if k not in self.hidden]
        if not kids:
            return
        if self.last[gid] not in kids:
            self.last[gid] = kids[0]
        if self.shown[pane] in kids and self.is_visible(self.shown[pane]):
            return                                   # already on this tab
        order = [self.last[gid]] + [k for k in kids if k != self.last[gid]]
        if self.split:
            free = [k for k in order if k != self.shown[1 - pane]]
            if free:
                order = free
        self.pick(pane, order[0])

    def set_layout(self, mode: str) -> None:
        if mode not in (ONE, SIDE, STACKED):
            raise ValueError(mode)
        if mode != ONE and self.shown[0] == self.shown[1]:
            self.shown[1] = self._second(self.shown[0])
        self.layout_mode = mode
        self._place()

    def set_group_name(self, gid: str, name: str) -> None:
        """A tab's name as the bars show it (the Instructor tab's count of suggestions waiting)."""
        gi = next((i for i, g in enumerate(self.groups) if g[0] == gid), None)
        if gi is not None:
            for pane in self.panes:
                pane.bar.setTabText(gi, name)

    def show_tab(self, pid: str) -> None:
        """Make page `pid` visible (used by shortcuts and menu items)."""
        if self.is_visible(pid) or pid in self.hidden:
            return
        if self.split:
            self.shown[1] = pid
        else:
            self.shown[0] = pid
        self._place()

    def set_group(self, gid: str, pages: list[tuple[str, str, QtWidgets.QWidget]]) -> list[QtWidgets.QWidget]:
        """Replace the pages under tab `gid` with `pages` [(id, name, widget)], which must not
        be empty. Returns the widgets that are no longer under it, for the caller to delete."""
        gi = next(i for i, g in enumerate(self.groups) if g[0] == gid)
        _, gname, old = self.groups[gi]
        new = [pid for pid, _, _ in pages]
        gone = [self.pages.pop(pid) for pid in old if pid not in new]
        for pid in old:
            self.names.pop(pid, None)
            self.group_of.pop(pid, None)
        for w in gone:
            w.hide()
            w.setParent(None)
        for pid, name, w in pages:
            self.names[pid] = name                 # the panes share this dict
            self.group_of[pid] = gid
            if pid not in self.pages:
                self.pages[pid] = w
                w.setParent(self._hold)
        self.groups[gi] = (gid, gname, new)        # ... and this list
        self.ids = [k for _, _, kids in self.groups for k in kids]
        for pane in self.panes:
            pane.group_of = dict(self.group_of)
            pane.hidden = self.hidden
            pane._sub_ids = []                     # redraw the sub-tabs
        if self.last[gid] not in new:
            self.last[gid] = new[0]
        self.shown = [pid if pid in self.pages else new[-1] for pid in self.shown]
        if self.shown[0] == self.shown[1]:
            self.shown[1] = self._second(self.shown[0])
        self._place()
        return gone

    def _place(self):
        self.splitter.setOrientation(QtCore.Qt.Orientation.Vertical if self.layout_mode == STACKED
                                     else QtCore.Qt.Orientation.Horizontal)
        vis = self.visible()
        for pid in vis:
            self.last[self.group_of[pid]] = pid
        for pid, w in self.pages.items():
            if pid not in vis:
                w.hide()
                w.setParent(self._hold)
        for i, pane in enumerate(self.panes):
            if i < len(vis):
                pane.show_page(vis[i], self.pages[vis[i]])
                pane.show()
            else:
                pane.hide()
                pane.page_id = None
        if self.split:
            total = max(2, sum(self.splitter.sizes()) or 2)
            self.splitter.setSizes([total // 2, total - total // 2])
        self._place_corner()
        self.changed.emit()

    def set_corner(self, w: QtWidgets.QWidget) -> None:
        """A widget at the right end of the tab row (the light/dark toggle, the logo): on the
        right-hand half's row when side by side, else the top one's."""
        self._corner = w
        self._place_corner()

    def _place_corner(self) -> None:
        w = getattr(self, "_corner", None)
        if w is None:
            return
        pane = self.panes[1 if self.layout_mode == SIDE else 0]
        if w.parentWidget() is pane:
            return
        for other in self.panes:
            if other is not pane and other._held is w:
                other.hold(None)
        pane.hold(w)


def layout_icon(mode: str, ink: str, size: int = 16) -> QtGui.QIcon:
    """One box (one tab), a box split left/right, or a box split top/bottom."""
    scale = 2.0
    pix = QtGui.QPixmap(int(size * scale), int(size * scale))
    pix.setDevicePixelRatio(scale)
    pix.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(ink), 1.3))
    r = QtCore.QRectF(1.5, 2.5, size - 3, size - 5)
    p.drawRoundedRect(r, 1.5, 1.5)
    if mode == SIDE:
        p.drawLine(QtCore.QPointF(r.center().x(), r.top()), QtCore.QPointF(r.center().x(), r.bottom()))
    elif mode == STACKED:
        p.drawLine(QtCore.QPointF(r.left(), r.center().y()), QtCore.QPointF(r.right(), r.center().y()))
    p.end()
    return QtGui.QIcon(pix)
