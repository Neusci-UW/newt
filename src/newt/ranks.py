"""Experience points and ranks, worked out from a person's own settings: the getting started
quests give their points the first time each is finished, a guide gives its points once every
question of the quiz at its end is right, and a lesson page gives its points once every checkpoint question on it is
answered (a lesson with no questions yet gives nothing). Kept light (no Qt widgets, no
quest machinery) because the sign-in window shows each person's rank before the main window
is made.

What each thing is worth, the ranks' names and points, and what wins each reward are the
instructor's to change (Quests & Rewards, Points and rewards: pointsform.py). points() is what
this Newt uses, the first of:
  points_here    the instructor's Save here: this computer only, until published
  points_live    the lessons site's points.json, as last fetched (when the lessons come from the live site)
  lessons/points.json   Newt's own copy of the lessons site
  the defaults below."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# A rank is reached at so many points (quest_browser_mockup.html shows them along a line).
DEFAULT_RANKS = (("Apprentice", 0), ("Builder", 150), ("Experimenter", 350), ("Investigator", 550),
                 ("Electrophysiologist", 800))
# The getting started quests, in order: (key, points for finishing). quest.py's Level.key names one; a
# finished quest is saved by its key, so adding or moving one moves nothing else. Eight, cut from one long
# quest ("circuit" kept its key for the first): 450 points in all.
QUESTS = (("circuit", 75), ("measure", 50), ("sweep", 50), ("fit", 50), ("sure", 50), ("second", 50),
          ("compare", 50), ("story", 75))
# Quest 0, a channel on the real DAQ: points of its own, but it needs the DAQ, so the series' reward doesn't
# ask for it (and it stays out of QUESTS, whose order reads old saves: done_levels)
QUEST0 = ("channel", 25)
ALL_QUESTS = (QUEST0, *QUESTS)      # in the order shown: a quest's place here is its number
# The series' reward, kept for its end: the logo won once every getting started quest is finished (Kyobi, 2026-12-06)
SERIES_LOGO = "night"
DEFAULT_GUIDE_XP = 10               # a guide with its quiz all right, the first time
DEFAULT_LESSON_XP = 100             # a lesson page with every checkpoint question answered
MOST = 10_000                       # the most points any one thing may give, or a rank may need
POINTS_FILE = Path(__file__).with_name("lessons") / "points.json"
HERE, LIVE = "points_here", "points_live"       # the computer's settings (users.MACHINE)
# What wins a reward: everyone, every getting started quest, every guide, every guide on one shelf, a rank, so
# many lesson pages; or several of these joined by "+" (the color themes)
_ONE = r"(?:quests|guides|shelf:[^+]{1,60}|rank:[1-9]|lessons:[1-9][0-9]?)"
_WON = re.compile(rf"|{_ONE}(?:\+{_ONE})*")


@dataclass
class Points:
    quests: dict = field(default_factory=lambda: dict(ALL_QUESTS))        # quest key: points
    guide: int = DEFAULT_GUIDE_XP
    lesson: int = DEFAULT_LESSON_XP
    ranks: tuple = DEFAULT_RANKS                                       # ((name, points to reach), …)
    rewards: dict = field(default_factory=dict)    # "kind:key": {name, fact, won}, only what differs from Newt's own


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MOST


def check(data) -> tuple[Points | None, str]:
    """Points from a points.json, read leniently (anything left out keeps Newt's own value), and ""; or
    None and what is wrong with it."""
    if not isinstance(data, dict):
        return None, "that isn't a points file"
    p = Points()
    q = data.get("quests", {})
    if not isinstance(q, dict) or not all(_int(v) for k, v in q.items() if k in p.quests):
        return None, "a quest's points must be a whole number from 0 to 10 000"
    p.quests.update({k: v for k, v in q.items() if k in p.quests})
    for k in ("guide", "lesson"):
        if k in data:
            if not _int(data[k]):
                return None, f"a {k}'s points must be a whole number from 0 to 10 000"
            setattr(p, k, data[k])
    if "ranks" in data:
        r = data["ranks"]
        if not (isinstance(r, list) and len(r) == len(DEFAULT_RANKS)
                and all(isinstance(x, list) and len(x) == 2 for x in r)):
            return None, f"there must be {len(DEFAULT_RANKS)} ranks"
        names = [" ".join(str(n).split()) for n, _ in r]
        if not all(0 < len(n) <= 30 for n in names) or len({n.lower() for n in names}) < len(names):
            return None, "every rank needs a name of its own (30 letters at most)"
        at = [a for _, a in r]
        if not all(_int(a) for a in at) or at[0] != 0 or any(b <= a for a, b in zip(at, at[1:])):
            return None, "the first rank is reached at 0, and each rank after it needs more points than the one before"
        p.ranks = tuple(zip(names, at))
    rw = data.get("rewards", {})
    if not isinstance(rw, dict):
        return None, "that isn't a list of rewards"
    for rid, v in rw.items():
        if not isinstance(v, dict):
            continue
        keep = {}
        if "name" in v:
            name = " ".join(str(v["name"]).split())
            if not 0 < len(name) <= 40:
                return None, "every reward needs a name (40 letters at most)"
            keep["name"] = name
        if "fact" in v:
            fact = " ".join(str(v["fact"]).split())
            if len(fact) > 300:
                return None, "a reward's About is 300 letters at most"
            keep["fact"] = fact
        if "won" in v:
            if not (isinstance(v["won"], str) and _WON.fullmatch(v["won"])
                    and not any(w.startswith("rank:") and int(w[5:]) >= len(DEFAULT_RANKS)
                                for w in v["won"].split("+"))):
                return None, "that isn't a way to win a reward"
            keep["won"] = v["won"]
        if keep:
            p.rewards[str(rid)] = keep
    return p, ""


def text_of(p: Points) -> str:
    """A points.json, the same text for the same points (so two can be compared)."""
    return json.dumps({"quests": p.quests, "guide": p.guide, "lesson": p.lesson, "ranks": [list(r) for r in p.ranks],
                       "rewards": {k: p.rewards[k] for k in sorted(p.rewards)}}, ensure_ascii=False, indent=1) + "\n"


def parse(text: str) -> Points | None:
    try:
        p, _ = check(json.loads(text))
    except (ValueError, TypeError):
        return None
    return p


def machine():
    """The computer's settings (where HERE and LIVE are kept), for anyone signed in or no one."""
    from pyqtgraph.Qt import QtCore
    from .users import APP, ORG
    return QtCore.QSettings(ORG, APP)


def local_text() -> str:
    try:
        return POINTS_FILE.read_text(encoding="utf-8")
    except OSError:
        return ""


_active: Points | None = None


def points() -> Points:
    """What this Newt counts with (read once, again after reload())."""
    global _active
    if _active is None:
        s = machine()
        live = s.value("lessons_live", True, type=bool)
        from . import publishqueue
        queued = publishqueue.text_of("points") or ""          # the instructor's, waiting to be published
        texts = (queued, str(s.value(HERE, "") or ""), str(s.value(LIVE, "") or "") if live else "", local_text())
        _active = next((p for p in map(parse, texts) if p is not None), None) or Points()
    return _active


def reload() -> None:
    """Read points() afresh: they were saved, published or fetched."""
    global _active
    _active = None


def store_live(text: str | None) -> bool:
    """The lessons site's points.json, just fetched (None: the site has none): kept for next time.
    True if what this Newt counts with may have changed."""
    s = machine()
    if text is not None and parse(text) is None:
        return False
    if (text or "") == str(s.value(LIVE, "") or ""):
        return False
    s.setValue(LIVE, text) if text else s.remove(LIVE)
    reload()
    return True


def rank_name(k: int) -> str:
    return points().ranks[k][0]


def title_shown(key: str) -> str:
    """A title as worn (its key: a rank's or a reward's name as Newt first named it), as it is named now."""
    names = [n for n, _ in DEFAULT_RANKS]
    if key in names:
        return rank_name(names.index(key))
    return points().rewards.get(f"title:{key}", {}).get("name") or key


def won_text(won: str) -> str:
    """How a reward is won, in words ("" for one everyone has)."""
    if "+" in won:
        first, *rest = [won_text(w) for w in won.split("+")]
        rest = [r[:1].lower() + r[1:] for r in rest]
        return ", ".join([first, *rest[:-1]]) + f" and {rest[-1]}"
    if won.startswith("lessons:"):
        n = int(won[8:])
        return f"Finish {n} lesson page{'s' * (n != 1)}"
    if won == "quests":
        return "Finish every getting started quest"
    if won == "guides":
        return "Read every guide"
    if won.startswith("shelf:"):
        return f"Read every {won[6:]} guide"
    if won.startswith("rank:") and int(won[5:]) > 0:
        return f"Reach {rank_name(int(won[5:]))}"
    return ""


def won_short(won: str) -> str:
    """The same in a few words, for a reward won by several things at once."""
    return " + ".join("Every quest" if w == "quests" else "every guide" if w == "guides" else
                      f"{w[8:]} lessons" if w.startswith("lessons:") else
                      rank_name(int(w[5:])) if w.startswith("rank:") else f"{w[6:]} guides" for w in won.split("+"))


def rank_of(xp: int) -> int:
    """Which rank so many points have reached."""
    return max(i for i, (_, at) in enumerate(points().ranks) if xp >= at)


def done_levels(settings) -> set[str]:
    """The getting started quests (their keys) this person has finished. Saves from before quests
    had keys hold their place in the list: read as that quest's key."""
    keys = [k for k, _ in QUESTS]
    out = set()
    for x in str(settings.value("quests_done", "") or "").split(","):
        x = x.strip()
        if x.isdigit():
            if int(x) < len(keys):
                out.add(keys[int(x)])
        elif x:
            out.add(x)
    return out


def save_done(settings, done: set[str]) -> None:
    settings.setValue("quests_done", ",".join(sorted(done)))


def guides_read(settings) -> set[str]:
    """The guides (their file names) whose quiz this person has passed. Kept under its own key:
    guides read to the end before there were quizzes ("guides_read") no longer count."""
    return {x for x in str(settings.value("guides_passed", "") or "").split(",") if x}


def lesson_progress(settings) -> dict:
    """{lesson page file: {lesson id: [title, answered, questions]}}, as the pages last told it."""
    try:
        v = json.loads(str(settings.value("lesson_progress", "") or "{}"))
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def lesson_done(rows: dict) -> bool:
    """A lesson page is done when it has checkpoint questions and every one is answered."""
    asked = [r for r in rows.values() if isinstance(r, list) and len(r) == 3 and r[2] > 0]
    return bool(asked) and all(r[1] >= r[2] for r in asked)


def lessons_done(settings) -> set[str]:
    return {page for page, rows in lesson_progress(settings).items() if isinstance(rows, dict) and lesson_done(rows)}


def xp_of(settings, done: set[str] | None = None) -> int:
    """Every point this person has: quests finished (`done`, or as saved), guides read, lessons done."""
    done = done_levels(settings) if done is None else done
    p = points()
    return (sum(p.quests.get(k, 0) for k in done) + len(guides_read(settings)) * p.guide
            + len(lessons_done(settings)) * p.lesson)


def to_next(xp: int) -> str:
    """What is left to the next rank, or that this is the top one."""
    k, r = rank_of(xp), points().ranks
    return f"{r[k + 1][1] - xp} XP to {r[k + 1][0]}" if k + 1 < len(r) else "Top rank"


def fraction(xp: int) -> float:
    """How far from this rank to the next (1 at the top rank)."""
    k, r = rank_of(xp), points().ranks
    if k + 1 >= len(r):
        return 1.0
    at, nxt = r[k][1], r[k + 1][1]
    return (xp - at) / (nxt - at)
