"""Experience points and ranks, worked out from a person's own settings: the getting started
quests give their QUESTS points the first time each is finished, a guide gives GUIDE_XP once every
question of the quiz at its end is right, and a lesson page gives LESSON_XP once every checkpoint question on it is
answered (a lesson with no questions yet gives nothing). Kept light (no Qt widgets, no
quest machinery) because the sign-in window shows each person's rank before the main window
is made."""
from __future__ import annotations

import json

# A rank is reached at so many points (quest_browser_mockup.html shows them along a line).
RANKS = (("Apprentice", 0), ("Builder", 150), ("Experimenter", 350), ("Investigator", 550), ("Electrophysiologist", 800))
# The getting started quests, in order: (key, points for finishing, the logo it wins). quest.py's
# Level.key names one; a finished quest is saved by its key, so adding or moving one moves nothing else.
QUESTS = (("circuit", 100, "night"),)
QUEST_XP = {k: xp for k, xp, _ in QUESTS}
GUIDE_XP = 10                       # a guide with its quiz all right, the first time
LESSON_XP = 100                     # a lesson page with every checkpoint question answered


def rank_of(xp: int) -> int:
    """Which of RANKS so many points have reached."""
    return max(i for i, (_, at) in enumerate(RANKS) if xp >= at)


def done_levels(settings) -> set[str]:
    """The getting started quests (their keys) this person has finished. Saves from before quests
    had keys hold their place in the list: read as that quest's key."""
    keys = [k for k, _, _ in QUESTS]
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
    return (sum(QUEST_XP.get(k, 0) for k in done) + len(guides_read(settings)) * GUIDE_XP
            + len(lessons_done(settings)) * LESSON_XP)


def to_next(xp: int) -> str:
    """What is left to the next rank, or that this is the top one."""
    k = rank_of(xp)
    return f"{RANKS[k + 1][1] - xp} XP to {RANKS[k + 1][0]}" if k + 1 < len(RANKS) else "Top rank"


def fraction(xp: int) -> float:
    """How far from this rank to the next (1 at the top rank)."""
    k = rank_of(xp)
    if k + 1 >= len(RANKS):
        return 1.0
    at, nxt = RANKS[k][1], RANKS[k + 1][1]
    return (xp - at) / (nxt - at)
