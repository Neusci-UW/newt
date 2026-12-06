"""Quest testing, for the instructor (admin) only: no need to walk the whole quest to reach a step.

- Checkpoints: as each objective of a quest begins, Newt keeps how everything stood then (the live
  session's folder, what's on screen and set, the settings the pages read, the quest's own progress)
  in data/quest_checkpoints/<quest>/<objective>/. Load checkpoint puts it all back, live, and carries
  on from there. A later walk through replaces them.
- Bug snapshots: Ctrl+Shift+B (⌘⇧B on a Mac) keeps the same, a picture of the window and a note of
  what's wrong, in data/quest_bugs/<time>/, and copies that folder's path to paste into a report.
- Jump to an objective: the quest from there, as it begins, without the work before it (to see
  a step's callout, ring and text).

Kept with each: session/ (the folder, its trials and analysis), state.json, screen.png.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import traceback
from datetime import datetime
from pathlib import Path

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from . import session
from .ranks import done_levels, save_done
from .users import is_admin

# settings that are the person's own, not how the app stood: never kept or put back
_OWN = {"guides_read", "guides_passed", "quests_done", "recent_sessions", "rewards_seen", "last_live_session", "figure_styles",
        "wear_logo", "wear_title", "quest_test_note"}


def _plain(text) -> str:
    return re.sub(r"<[^>]+>", "", str(text)).replace("&nbsp;", " ").strip()


class QuestTester(QtCore.QObject):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self._last = (None, -1)                 # (quest, objective) whose checkpoint is kept, this walk
        self._due = None                        # (quest, objective) whose checkpoint waits for acquiring to stop
        q = main.quest
        q.timer.timeout.connect(self._watch)    # after the quest's own tick: the step it's on now
        sc = QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Shift+B"), main)
        sc.setContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)
        sc.activated.connect(self.bug_snapshot)

    # -- where --------------------------------------------------------------------------
    def _root(self, kind: str) -> Path:
        return Path(self.main.cfg.data_dir) / kind

    def _admin(self) -> bool:
        return is_admin(self.main.settings)

    # -- checkpoints, as each objective begins ------------------------------------------
    def _watch(self) -> None:
        try:
            q, m = self.main.quest, self.main
            if not self._admin() or q.state != "on" or q.step >= len(q.steps):
                return
            here = (q.lv.key, q.steps[q.step].obj)
            if here[0] != self._last[0] or here[1] < self._last[1]:
                self._last = (here[0], -1)      # begun again
            if here[1] > self._last[1]:
                self._due, self._last = here, here
            if self._due is not None and not m.btn_run.isChecked() and not m.recorder.recording:
                key, o = self._due
                self._due = None
                self.save(self._root("quest_checkpoints") / key / f"{o + 1:02d}")
        except Exception:
            traceback.print_exc(file=sys.stderr)

    def checkpoints(self) -> list[tuple[Path, dict]]:
        """(folder, its meta) of every checkpoint kept, quest by quest, in objective order."""
        out = []
        for f in sorted(self._root("quest_checkpoints").glob("*/[0-9][0-9]")):
            try:
                out.append((f, json.loads((f / "state.json").read_text(encoding="utf-8"))["meta"]))
            except (OSError, ValueError, KeyError):
                pass
        return out

    # -- keeping it ---------------------------------------------------------------------
    def _counters(self) -> dict:
        """What the quest counts up from where it stood (a style saved, a .newt saved…): kept with
        a checkpoint so the quest's own note of them can be moved to this run's counts."""
        m = self.main
        ap = m.analysis_page
        from .padpage import PadView
        return {"styles_saved": type(ap.single_plot).styles_saved, "newt_saves": getattr(m, "newt_saves", 0),
                "boards_exported": ap.plot_canvas.boards_exported, "recipes_saved": PadView.recipes_saved}

    def _settings(self) -> dict:
        s, out = self.main.settings, {}
        for k in s.allKeys():
            if k in _OWN or k.endswith("pad_recipes"):
                continue
            v = s.value(k)
            if v is None:
                continue
            try:
                json.dumps(v)
            except (TypeError, ValueError):
                continue                        # (window geometry and such)
            out[k] = v
        return out

    def _quest(self) -> dict:
        q = self.main.quest
        if q.state != "on" or q.step >= len(q.steps):
            return {"state": q.state, "level": q.level}
        st = q.steps[q.step]
        try:
            title = _plain(st.title() if callable(st.title) else st.title)
        except Exception:
            title = ""
        base = {}
        for k, v in q._base.items():
            try:
                json.dumps(v)
                base[k] = v
            except (TypeError, ValueError):
                pass
        return {"state": "on", "level": q.level, "key": q.lv.key, "step": q.step, "obj": st.obj,
                "objective": _plain(q.lv.objectives[st.obj]), "title": title, "flags": sorted(q._flags),
                "base": base, "counters": self._counters()}

    def save(self, where: Path, note: str = "") -> Path | None:
        """Keep how everything stands now in `where` (replacing what was there)."""
        m = self.main
        if m.recorder.recording:
            m.statusBar().showMessage("Quest testing: stop recording first, then save the snapshot.", 8000)
            return None
        where = Path(where)
        tmp = where.with_name(where.name + ".saving")
        try:
            if tmp.exists():
                shutil.rmtree(tmp)
            tmp.mkdir(parents=True)
            if m.mode != "review":
                m._ensure_session_dir()
            folder = m._export_folder()
            m.save_session_files()
            shutil.copytree(folder, tmp / "session", ignore=shutil.ignore_patterns("*.mat"))
            quest = self._quest()
            meta = {"time": datetime.now().isoformat(timespec="seconds"), "mode": m.mode,
                    "acquiring": m.btn_run.isChecked(), "trials": len(session.list_blocks(folder)),
                    "objective": quest.get("objective", ""), "obj": quest.get("obj", -1),
                    "step": quest.get("step", -1), "title": quest.get("title", ""), "note": note}
            state = {"meta": meta, "app": m.app_state(), "settings": self._settings(), "quest": quest}
            (tmp / "state.json").write_text(json.dumps(state, indent=1, default=str), encoding="utf-8")
            m.grab().save(str(tmp / "screen.png"))
            if note:
                (tmp / "note.txt").write_text(note + "\n", encoding="utf-8")
            if where.exists():
                shutil.rmtree(where)
            tmp.rename(where)
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            m.statusBar().showMessage(f"Quest testing: couldn't save {where.name}: {e}", 10000)
            shutil.rmtree(tmp, ignore_errors=True)
            return None
        return where

    def bug_snapshot(self) -> None:
        if not self._admin():
            return
        m = self.main
        note, ok = QtWidgets.QInputDialog.getMultiLineText(m, "Bug snapshot", "What's wrong? (it's kept with it)")
        if not ok:
            return
        where = self.save(self._root("quest_bugs") / datetime.now().strftime("%Y%m%d_%H%M%S"), note.strip())
        if where is not None:
            try:
                shown = where.relative_to(Path.cwd())
            except ValueError:
                shown = where
            QtWidgets.QApplication.clipboard().setText(str(shown))
            m.statusBar().showMessage(f"Bug snapshot kept in {shown} (its path is copied)", 12000)

    # -- putting it back ----------------------------------------------------------------
    def load(self, where: Path) -> bool:
        """Everything as it stood in `where`, live, and the quest carrying on from there."""
        m, q = self.main, self.main.quest
        where = Path(where)
        try:
            state = json.loads((where / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            QtWidgets.QMessageBox.warning(m, "Quest testing", f"Couldn't read {where.name}: {e}")
            return False
        if m.recorder.recording:
            QtWidgets.QMessageBox.information(m, "Quest testing", "Stop recording first.")
            return False
        if m.btn_run.isChecked():
            m.btn_run.setChecked(False)
        if q.state == "on":
            q.quit()
        # a copy of its session, as this live session (the checkpoint stays as it was)
        dst = m._unsaved_dir() / f"session_quest_{where.name}_{datetime.now():%H%M%S}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(where / "session", dst)
        m.back_to_live()
        m.session_dir, m.blocks, m.session_saved, m._exported_n = dst, session.list_blocks(dst), False, 0
        if hasattr(m, "newt_path"):
            m.newt_path, m._newt_folder = None, None
        # the settings the pages read, then the pages that read them only as Newt starts
        s = m.settings
        for k, v in (state.get("settings") or {}).items():
            if k in _OWN:
                continue
            if v is None:                       # unset then (older checkpoints kept it as None): unset now
                s.remove(k)
            else:
                s.setValue(k, v)
        try:
            m.set_record_stim(s.value("record_stim", "none"))
            m.stim_repeat_s = float(s.value("stim_repeat_s", 1.0))
            if hasattr(m, "simple_page"):
                m.simple_page._set_values(m.simple_page._load_settings())
            m.trials_page.set_varying(s.value("stim_varying", False, type=bool))
        except Exception:
            traceback.print_exc(file=sys.stderr)
        m.restore_app_state(state["app"])
        m.analysis_page.source_changed()
        m._fill_recorded()
        m._update_title()
        qs = state.get("quest") or {}
        if qs.get("state") == "on":
            base = dict(qs.get("base") or {})
            now = self._counters()
            for k, then in (qs.get("counters") or {}).items():
                if k in base and k in now:      # as many still to go as there were then
                    base[k] = now[k] - (then - base[k])
            level, step, o = self._where(qs)
            q.resume(level, step, qs.get("flags") or [], base)
            self._last = (qs.get("key"), o)
        meta = state.get("meta") or {}
        m.statusBar().showMessage(f"Quest testing: back at {where.parent.name}/{where.name}"
                                  + (f", step {meta['step'] + 1}: {meta.get('title', '')}" if meta.get("step", -1) >= 0
                                     else ""), 10000)
        return True

    def _where(self, qs: dict) -> tuple[int, int, int]:
        """(level, step, objective) to carry on from a checkpoint's quest. Found by name, not by
        number, as the quest may have gained or lost steps or objectives since it was kept: its quest
        by key, its objective by name, then the step of that objective with the same title (titles
        can change with the state: else the objective's first step, and the quest goes on through
        what the restored state has done, as after Jump)."""
        q = self.main.quest
        q._build()
        level = next((i for i, lv in enumerate(q.levels) if lv.key == qs.get("key")), qs.get("level", 0))
        level = level if 0 <= level < len(q.levels) else 0
        lv = q.levels[level]
        names = [_plain(x) for x in lv.objectives]
        o = names.index(qs["objective"]) if qs.get("objective") in names else int(qs.get("obj", 0))
        mine = [i for i, st in enumerate(lv.steps) if st.obj == o]
        if not mine:                             # no such objective now: the saved step, as it was
            return level, int(qs.get("step", 0)), o

        def title(st) -> str:
            try:
                return _plain(st.title() if callable(st.title) else st.title)
            except Exception:
                return ""
        same = [i for i in mine if qs.get("title") and title(lv.steps[i]) == qs["title"]]
        return level, (same or mine)[0], o

    def jump(self, o: int, level: int = 0) -> None:
        """The quest from objective o, as it begins: nothing of the work before it done."""
        q = self.main.quest
        q.start(level)
        k = next((i for i, st in enumerate(q.steps) if st.obj >= o), 0)
        q.step = k
        q._zeroed = set(range(k))
        q.unfold()
        q.tick()

    # -- the menu (the user card's Quest Testing, the instructor's only) ----------------
    def fill_menu(self, menu: QtWidgets.QMenu) -> None:
        menu.clear()
        q = self.main.quest
        q._build()
        snap = menu.addAction("Save Bug Snapshot…", self.bug_snapshot)
        snap.setShortcut(QtGui.QKeySequence("Ctrl+Shift+B"))
        menu.addAction("Load Bug Snapshot…", self._load_bug)
        menu.addSeparator()
        cps = self.checkpoints()
        load = menu.addMenu("Load Checkpoint")
        load.setEnabled(bool(cps))
        for f, meta in cps:
            when = meta.get("time", "")[5:16].replace("T", " ")
            text = f"{f.name}. {meta.get('objective', '')}   ({meta.get('trials', 0)} trials, {when})"
            load.addAction(text.replace("&", "&&"), lambda f=f: self.load(f))
        jump = menu.addMenu("Jump to Objective (nothing done)")
        for i, lv in enumerate(q.levels):
            sub = jump.addMenu(lv.title) if len(q.levels) > 1 else jump
            for o, name in enumerate(lv.objectives):
                sub.addAction(f"{o + 1}. {_plain(name)}".replace("&", "&&"), lambda o=o, i=i: self.jump(o, i))
        done = done_levels(self.main.settings)
        marks = menu.addMenu("Quests Done")
        for lv in q.levels:
            a = marks.addAction(_plain(lv.title).replace("&", "&&"))
            a.setCheckable(True)
            a.setChecked(lv.key in done)
            a.toggled.connect(lambda on, k=lv.key: self.set_done(k, on))
        menu.addSeparator()
        menu.addAction("Open Checkpoints Folder", lambda: self._reveal("quest_checkpoints"))
        menu.addAction("Open Bug Snapshots Folder", lambda: self._reveal("quest_bugs"))

    def set_done(self, key: str, on: bool) -> None:
        """A quest marked done or not, as if finished or never begun: rank, rewards and Guide tab follow."""
        m = self.main
        done = done_levels(m.settings)
        save_done(m.settings, done | {key} if on else done - {key})
        m.start_page.refresh()
        if m.questbook is not None:
            m.questbook.refresh()

    def _load_bug(self) -> None:
        root = self._root("quest_bugs")
        root.mkdir(parents=True, exist_ok=True)
        path = QtWidgets.QFileDialog.getExistingDirectory(self.main, "Load a bug snapshot", str(root))
        if path:
            self.load(Path(path))

    def _reveal(self, kind: str) -> None:
        root = self._root(kind)
        root.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(root)))
