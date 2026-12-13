"""A developer's recorder for charts that jitter: with NEWT_JITTER=<file> set, every ~16 ms it
looks at Single Plot's chart (its box, the chart, the main plot, the plot's ranges) and writes a
line whenever any of them changed. Off unless the variable is set; it only reads."""

import os
import time

from pyqtgraph.Qt import QtCore, QtWidgets


def install(app: QtWidgets.QApplication) -> None:
    path = os.environ.get("NEWT_JITTER")
    if not path:
        return
    out = open(path, "w", buffering=1)
    t0 = time.perf_counter()
    last: dict = {}

    def g(w) -> str:
        r = w.geometry()
        return f"{r.x()},{r.y()} {r.width()}x{r.height()}"

    def tick() -> None:
        from .singleplot import _AspectBox
        for box in (w for w in app.allWidgets() if isinstance(w, _AspectBox)):
            c = box.child
            if c is None or not box.isVisible():
                continue
            row = {"box": g(box), "chart": g(c), "steps": box._steps, "size": box._size}
            try:
                p = c.plots()[c.main_plot()]
                row["plot"] = g(p)
                (x0, x1), (y0, y1) = (p.getPlotItem() if hasattr(p, "getPlotItem") else p).vb.viewRange()
                row["x"] = f"{x0:.6g}..{x1:.6g}"
                row["y"] = f"{y0:.6g}..{y1:.6g}"
            except Exception:
                pass
            key = id(box)
            if row != last.get(key):
                ms = (time.perf_counter() - t0) * 1000
                changed = [k for k in row if last.get(key, {}).get(k) != row[k]]
                out.write(f"{ms:9.1f}  {' '.join(f'{k}={row[k]}' for k in row)}   [changed: {','.join(changed)}]\n")
                last[key] = row

    timer = QtCore.QTimer(app, interval=16)
    timer.timeout.connect(tick)
    timer.start()
    app._jitter_timer = timer
