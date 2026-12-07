"""Points and rewards: Quests & Rewards' third tab, for instructors only. What each getting started
quest, guide and lesson page is worth, the ranks' names and the points each needs, and each reward's
name, what it says and what wins it.

Save here keeps them on this computer (ranks.HERE). Publish puts points.json on the lessons site
(quizzes.LESSONS_REPO, as a quiz is published), which every Newt reading the lessons live fetches with
the course list (gui._fetch_live_course) and keeps (ranks.LIVE); it is traced in the Edit Trace. Points
are worked out afresh from what each person has done, so a change moves everyone's points and rank at
once, and nothing anyone finished is lost."""
from __future__ import annotations

import json

from pyqtgraph.Qt import QtCore, QtWidgets

from . import ranks
from .questbook import own_rewards
from .quizzes import LESSONS_REPO, hub
from .startpage import GUIDES

KINDS = {"logo": "Logo", "frame": "Frame", "title": "Title"}


def _rid(r) -> str:
    return f"{r.kind}:{r.key}"


class PointsForm(QtWidgets.QWidget):
    def __init__(self, book):
        super().__init__()
        self.book, self.main, self.settings = book, book.main, book.settings
        self.own = [r for r in own_rewards() if r.editable]
        self.titles = {lv.key: lv.title for lv in self.main.quest.levels}
        self._loaded = ""
        self._busy = False
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QtWidgets.QScrollArea(objectName="qbScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        body = QtWidgets.QWidget(objectName="qbGrid")
        v = QtWidgets.QVBoxLayout(body)
        v.setContentsMargins(22, 6, 22, 16)
        v.setSpacing(4)

        # Points: the quests on the left, a guide and a lesson page on the right
        v.addWidget(self._section("Points"))
        g = QtWidgets.QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        self.quest_spins = {}
        for row, (key, _) in enumerate(ranks.QUESTS):
            g.addWidget(self._label(self.titles.get(key, key)), row, 0)
            self.quest_spins[key] = self._spin()
            g.addWidget(self.quest_spins[key], row, 1)
        self.guide_spin, self.lesson_spin = self._spin(), self._spin()
        g.addWidget(self._label("Each guide, its quiz all right"), 0, 3)
        g.addWidget(self.guide_spin, 0, 4)
        g.addWidget(self._label("Each lesson page, every question answered"), 1, 3)
        g.addWidget(self.lesson_spin, 1, 4)
        g.setColumnStretch(0, 1)
        g.setColumnMinimumWidth(2, 28)
        g.setColumnStretch(3, 1)
        v.addLayout(g)

        # Ranks: a name and the points to reach it; the first is reached at 0
        v.addWidget(self._section("Ranks: the points to reach each"))
        rg = QtWidgets.QGridLayout()
        rg.setHorizontalSpacing(10)
        rg.setVerticalSpacing(4)
        n = len(ranks.DEFAULT_RANKS)
        half = (n + 1) // 2
        self.rank_names, self.rank_spins = [], []
        for i in range(n):
            r, c = i % half, (i // half) * 3
            name = QtWidgets.QLineEdit()
            name.setMaxLength(30)
            spin = self._spin()
            if i == 0:
                spin.setEnabled(False)
                spin.setToolTip("Everyone starts at the first rank.")
            rg.addWidget(name, r, c)
            rg.addWidget(spin, r, c + 1)
            self.rank_names.append(name)
            self.rank_spins.append(spin)
        rg.setColumnStretch(0, 1)
        rg.setColumnMinimumWidth(2, 28)
        rg.setColumnStretch(3, 1)
        v.addLayout(rg)
        self.sums = self._label("", wrap=True)
        v.addWidget(self.sums)

        # Rewards: name, what wins it, what it says. Pictures stay Newt's own.
        v.addWidget(self._section("Rewards"))
        tg = QtWidgets.QGridLayout()
        tg.setHorizontalSpacing(8)
        tg.setVerticalSpacing(4)
        for c, text in enumerate(("", "Name", "Won by", "About")):
            tg.addWidget(self._label(text), 0, c)
        self.rows = []
        for i, r in enumerate(self.own, 1):
            name, won, fact = QtWidgets.QLineEdit(), QtWidgets.QComboBox(), QtWidgets.QLineEdit()
            name.setMaxLength(40)
            fact.setMaxLength(300)
            fact.setPlaceholderText(r.fact)
            tg.addWidget(self._label(KINDS[r.kind]), i, 0)
            tg.addWidget(name, i, 1)
            tg.addWidget(won, i, 2)
            tg.addWidget(fact, i, 3)
            self.rows.append((r, name, won, fact))
        tg.setColumnStretch(1, 2)
        tg.setColumnStretch(2, 2)
        tg.setColumnStretch(3, 5)
        v.addLayout(tg)
        v.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        bar = QtWidgets.QFrame(objectName="qbHead")
        h = QtWidgets.QHBoxLayout(bar)
        h.setContentsMargins(22, 10, 22, 10)
        h.setSpacing(8)
        self.status = self._label("", wrap=True)
        h.addWidget(self.status, 1)
        self.b_own = QtWidgets.QPushButton("Newt’s own values")
        self.b_own.setToolTip("Fill the form with the values Newt comes with (nothing is kept until you save or publish).")
        self.b_save = QtWidgets.QPushButton("Save here")
        self.b_save.setToolTip("Count with these on this computer only, until they are published.")
        self.b_pub = QtWidgets.QPushButton("Publish to every Newt", objectName="qbGo")
        self.b_pub.setToolTip(f"Put these on the lessons site ({LESSONS_REPO}): every Newt reading the lessons live "
                              "counts with them the next time it asks for the course.")
        for b in (self.b_own, self.b_save, self.b_pub):
            h.addWidget(b)
        outer.addWidget(bar)

        self.b_own.clicked.connect(lambda: self.load(ranks.Points()))
        self.b_save.clicked.connect(self.save_here)
        self.b_pub.clicked.connect(self.publish)
        for w in (*self.quest_spins.values(), self.guide_spin, self.lesson_spin, *self.rank_spins):
            w.valueChanged.connect(self._changed)
        for w in self.rank_names:
            w.textChanged.connect(self._rank_renamed)
        for _, name, won, fact in self.rows:
            name.textChanged.connect(self._changed)
            fact.textChanged.connect(self._changed)
            won.currentIndexChanged.connect(self._changed)
        self.load(ranks.points())

    # -- pieces ---------------------------------------------------------------------------------
    @staticmethod
    def _label(text: str, wrap: bool = False) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(text, objectName="qbDim")
        lab.setWordWrap(wrap)
        return lab

    @staticmethod
    def _section(text: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(text, objectName="qbInk")
        f = lab.font()
        f.setBold(True)
        lab.setFont(f)
        lab.setContentsMargins(0, 12, 0, 2)
        return lab

    @staticmethod
    def _spin() -> QtWidgets.QSpinBox:
        s = QtWidgets.QSpinBox()
        s.setRange(0, ranks.MOST)
        s.setSuffix(" XP")
        s.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        s.setMinimumWidth(92)
        return s

    def _wins(self) -> list[tuple[str, str]]:
        """What can win a reward, in words, with the ranks as the form names them now."""
        out = [("Everyone", ""), ("Every getting started quest", "quests"), ("Every guide", "guides")]
        out += [(f"Every {shelf} guide", f"shelf:{shelf}") for shelf, _ in GUIDES]
        out += [(f"Reach {self.rank_names[i].text().strip() or f'rank {i + 1}'}", f"rank:{i}")
                for i in range(1, len(self.rank_names))]
        return out

    def _fill_won(self, combo: QtWidgets.QComboBox, code: str) -> None:
        combo.clear()
        wins = self._wins()
        if code not in {c for _, c in wins}:            # a shelf no longer there, as published
            wins.append((ranks.won_text(code) or code, code))
        for text, c in wins:
            combo.addItem(text, c)
        combo.setCurrentIndex(max(0, combo.findData(code)))

    # -- the form ------------------------------------------------------------------------------
    def load(self, p: ranks.Points) -> None:
        widgets = [*self.quest_spins.values(), self.guide_spin, self.lesson_spin, *self.rank_spins, *self.rank_names]
        widgets += [w for row in self.rows for w in row[1:]]
        for w in widgets:
            w.blockSignals(True)
        for k, s in self.quest_spins.items():
            s.setValue(p.quests.get(k, 0))
        self.guide_spin.setValue(p.guide)
        self.lesson_spin.setValue(p.lesson)
        for (n, at), name, spin in zip(p.ranks, self.rank_names, self.rank_spins):
            name.setText(n)
            spin.setValue(at)
        for r, name, won, fact in self.rows:
            mine = p.rewards.get(_rid(r), {})
            name.setText(mine.get("name", r.name))
            fact.setText(mine.get("fact", r.fact))
            self._fill_won(won, mine.get("won", r.won))
        for w in widgets:
            w.blockSignals(False)
        if not self._loaded:
            self._loaded = ranks.text_of(p)
        self._changed()

    def _rank_renamed(self) -> None:
        for text, code in self._wins():
            for _, _, won, _ in self.rows:
                j = won.findData(code)
                if j >= 0:
                    won.setItemText(j, text)
        self._changed()

    def _data(self) -> dict:
        rewards = {}
        for r, name, won, fact in self.rows:
            mine = {}
            if " ".join(name.text().split()) != r.name:
                mine["name"] = name.text()
            if " ".join(fact.text().split()) != r.fact:
                mine["fact"] = fact.text()
            if (won.currentData() or "") != r.won:
                mine["won"] = won.currentData() or ""
            if mine:
                rewards[_rid(r)] = mine
        return {"quests": {k: s.value() for k, s in self.quest_spins.items()}, "guide": self.guide_spin.value(),
                "lesson": self.lesson_spin.value(), "rewards": rewards,
                "ranks": [[n.text(), s.value()] for n, s in zip(self.rank_names, self.rank_spins)]}

    def _checked(self) -> tuple[ranks.Points | None, str]:
        return ranks.check(json.loads(json.dumps(self._data())))

    def _changed(self) -> None:
        quests = sum(s.value() for s in self.quest_spins.values())
        guides = sum(len(pages) for _, pages in GUIDES)
        pages = len(self.book._lessons() or [])
        top = self.rank_spins[-1].value()
        every = quests + guides * self.guide_spin.value() + pages * self.lesson_spin.value()
        self.sums.setText(f"Getting started gives {quests} XP in all; {guides} guides {guides * self.guide_spin.value()}; "
                          f"{pages} lesson page{'s' * (pages != 1)} {pages * self.lesson_spin.value()}. "
                          f"The top rank needs {top} of the {every} there are.")
        p, problem = self._checked()
        if problem:
            return self._say(problem[0].upper() + problem[1:] + ".", bad=True)
        text = ranks.text_of(p)
        s = ranks.machine()
        live = str(s.value(ranks.LIVE, "") or "") if s.value("lessons_live", True, type=bool) else ""
        if text != self._loaded:
            self._say("Changes not saved yet.")
        elif s.value(ranks.HERE, ""):
            self._say("Saved on this computer, not yet published.")
        elif live and text == live:
            self._say("Published: every Newt reading the lessons live counts with these.")
        elif text == ranks.text_of(ranks.Points()):
            self._say("Newt’s own values.")
        else:
            self._say("From Newt’s copy of the lessons.")

    def _say(self, text: str, bad: bool = False) -> None:
        self.status.setText(text)
        self.status.setStyleSheet("color: #c0392b;" if bad else "")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        p = self._checked()[0]
        if not self._busy and p is not None and ranks.text_of(p) == self._loaded:
            self._loaded = ""                      # nothing typed: show what this Newt counts with now
            self.load(ranks.points())

    # -- saving and publishing --------------------------------------------------------------------
    def _ready(self) -> str:
        p, problem = self._checked()
        if problem:
            QtWidgets.QMessageBox.warning(self, "Points and rewards", problem[0].upper() + problem[1:] + ".")
            return ""
        return ranks.text_of(p)

    def _counted(self, text: str) -> None:
        """These are what this Newt counts with now: everything showing points or rewards follows."""
        ranks.reload()
        self._loaded = text
        self.book.refresh()
        self.main.user_badge.update()
        if hasattr(self.main, "start_page"):
            self.main.start_page.refresh()
        self._changed()

    def save_here(self) -> None:
        text = self._ready()
        if not text:
            return
        s = ranks.machine()
        s.remove(ranks.HERE)                     # kept only while it differs from what this Newt would count with
        ranks.reload()
        if ranks.text_of(ranks.points()) != text:
            s.setValue(ranks.HERE, text)
        self._counted(text)

    def publish(self) -> None:
        text = self._ready()
        if not text or self._busy:
            return
        s = ranks.machine()
        before = ranks.parse(str(s.value(ranks.LIVE, "") or "")) or ranks.parse(ranks.local_text()) or ranks.Points()
        after = ranks.parse(text)
        was, now = self._flat(before), self._flat(after)
        changes = [{"what": k, "from": was.get(k, ""), "to": v} for k, v in now.items() if was.get(k) != v]
        self._busy = True
        for b in (self.b_own, self.b_save, self.b_pub):
            b.setEnabled(False)
        self._say("Publishing…")
        hub(self.main).publish_points(text, changes, lambda r: self._published(text, r))

    def _published(self, text: str, r: dict) -> None:
        self._busy = False
        for b in (self.b_own, self.b_save, self.b_pub):
            b.setEnabled(True)
        if r.get("error") == "token":
            key, ok = QtWidgets.QInputDialog.getText(
                self, "Publish", f"Your GitHub key, one that can write {LESSONS_REPO}.\n"
                "It is kept on this computer, for you, the first time you publish.",
                QtWidgets.QLineEdit.EchoMode.Password)
            if not ok or not key.strip():
                return self._changed()
            problem = hub(self.main).set_token(key)
            if problem:
                QtWidgets.QMessageBox.warning(self, "Publish", problem[0].upper() + problem[1:] + ".")
                return self._changed()
            return self.publish()
        if "error" in r:
            QtWidgets.QMessageBox.warning(self, "Publish", f"They weren’t published: {r['error']}")
            return self._changed()
        s = ranks.machine()
        s.setValue(ranks.LIVE, text)
        s.remove(ranks.HERE)
        try:                                     # Newt's own copy of the lessons follows the site
            ranks.POINTS_FILE.write_text(text, encoding="utf-8")
        except OSError:
            pass
        self._counted(text)

    def _flat(self, p: ranks.Points) -> dict:
        """Every value, in words, for the Edit Trace: {what: value}."""
        out = {f"{self.titles.get(k, k)}": f"{v} XP" for k, v in p.quests.items()}
        out["Each guide"], out["Each lesson page"] = f"{p.guide} XP", f"{p.lesson} XP"
        out.update({f"Rank {i + 1}": f"{n} at {at} XP" for i, (n, at) in enumerate(p.ranks)})
        wins = dict((c, t) for t, c in self._wins())
        for r in self.own:
            mine = p.rewards.get(_rid(r), {})
            out[f"{r.name}: name"] = mine.get("name", r.name)
            out[f"{r.name}: won by"] = wins.get(mine.get("won", r.won), mine.get("won", r.won))
            out[f"{r.name}: about"] = mine.get("fact", r.fact)
        return out
