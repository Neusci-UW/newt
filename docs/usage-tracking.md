# Tracking student use of Newt (plan)

What Newt would record about how students use lessons, guides, quizzes, quests and
analysis, how it gets to the instructor, and the decisions made. Step 1 is built
(`usage.py`, `tools/usage_sheet.gs`); no events are logged from the app beyond
`session_start` / `session_end` yet.

## How it works

```
Newt (each computer)                                UW Google
 log("guide_open", …) ─▶ usage/2026-12-09.jsonl ─▶ batches every 5 min ─▶ Apps Script ─▶ Sheet
                       (on this computer,          (in the background,                  (one row
                        kept until sent)             retried when offline)               per event)
```

- **One call, `usage.log(event, item, **detail)`**, in a new `usage.py`. It only adds the
  event to a list in memory, so it never slows the app during recording.
- **Saved on the computer first.** A timer writes the list to a JSON-lines file under the
  person's Newt data folder every few seconds. Nothing is lost if the network is down or
  Newt quits.
- **Sent in batches.** Every 5 minutes, and when Newt closes, up to 500 unsent lines are
  POSTed to the Apps Script address, in the background through `QNetworkAccessManager`,
  as `quizzes.py` already does for suggestions. When the script answers 200, those lines
  are marked sent. If it fails, Newt tries again later, waiting longer each time. Unsent
  lines are capped at 20 MB, dropping the oldest first.
- **Lessons and guides are web pages.** They report through one new bridge slot,
  `usage(event, json)`, beside the one that already reports lesson progress
  (`gui.py:737`).
- **The Apps Script** (`doPost`, `tools/usage_sheet.gs`) checks a shared key and adds one
  row per event to two tabs: **All usage** (every event) and one tab per student, named
  by NetID (`guest` for guest sittings). The copy doubles the cells used: still ~2 million
  of 10. The key ships in the app like the
  suggestion token does, so anyone could fake events. That's acceptable for spotting
  patterns, not for grades.
- **The instructor reads it in Newt:** the Instructor tab's Usage section (`usageview.py`,
  `web/static/usage.html`) fetches the rows from the Apps Script with the same key. The Sheet's
  own filters and pivot tables work too. Its Installed copies section (`copiesview.py`) reads the
  `visibility` rows: which computers follow the published What Students See list.
- **Off switch:** a setting on the computer, `usage_off`: the Instructor tab → This
  computer → Record student use. The instructor's own sittings are never
  recorded.

### Setting up the Sheet

1. In the Sheet: Extensions → Apps Script, paste `tools/usage_sheet.gs`, save.
2. Project Settings → Script Properties: `USAGE_KEY` = a long random string.
3. Deploy → New deployment → Web app, execute as Me, access Anyone. Copy the URL.
4. Give Newt `{"url": "<web app URL>", "key": "<USAGE_KEY>"}`: as the repository secret
   `NEWT_USAGE_ENDPOINT` for releases, or as the file `src/newt/usage_endpoint` for a
   copy run from source (ignored by git). `NEWT_USAGE_URL` / `NEWT_USAGE_KEY` work too.
5. Share the Sheet itself only with named instructors and TAs, never by link.

### Fields on every row

| field | example | note |
|---|---|---|
| `t` | 2026-12-09T21:04:35Z | UTC |
| `student` | bo3 | the student's UW NetID, from sign-in, or `guest` |
| `session` | 7f3a… | random, new each launch, ties a sitting together |
| `computer` | c91e… | random per install, never the computer's real name |
| `version` | 0.1.1 | |
| `event` | guide_quiz_answer | from the list below |
| `item` | filtering.html#q3 | the page, guide, level, file kind… |
| `detail` | `{"correct":false,"try":2,"s":41}` | JSON, different for each event |

## Events (31)

`s` = seconds. "Active" time leaves out stretches of more than 60 s with no mouse or
keyboard input, and time when the window isn't in front.

**Session**

| event | item | detail |
|---|---|---|
| `session_start` | — | os, hardware or simulated, where the lessons come from (live site or bundled) |
| `session_end` | — | minutes open, active minutes |
| `visibility` | which What Students See list this copy follows (a short hash of `visibility.json`; empty: none yet) | `got`: read, unreachable, unreadable or missing; `rank` whose rules apply; `showing`: what is on screen though the list hides it; `missing`: what isn't though the list shows it. Sent each time the copy asks for the list: at start and every 3 hours |

**Lessons** (pages in `lessons/`)

| event | item | detail |
|---|---|---|
| `lesson_open` | page | from (the menu, a quest, a link) |
| `lesson_leave` | page | active s, deepest scroll %, sections reached |
| `lesson_answer` | page#question | choice, or the text written (up to 2,000 characters), correct, try number, s since the page opened |
| `lesson_sim_change` | page#sim | setting, new value. At most one per setting every 10 s |
| `lesson_complete` | page | active s in total over every visit |

**Guides and their quizzes**

| event | item | detail |
|---|---|---|
| `guide_open` | guide | from |
| `guide_leave` | guide | active s, deepest scroll % |
| `guide_quiz_answer` | guide#q | choice, correct, try number, s on the question |
| `guide_quiz_pass` | guide | tries in total, active s |
| `guide_link` | guide | to (another guide, a lesson, Help) |

**Quests**

| event | item | detail |
|---|---|---|
| `quest_start` | level | first time or a restart |
| `quest_step` | level#step | s on the step, tries (for steps that check work) |
| `quest_quit` | level#step | s into the level |
| `quest_complete` | level | active s, XP earned |

**Recording**

| event | item | detail |
|---|---|---|
| `record_start` | hardware or simulated | sample rate, channels, stimulus protocol |
| `record_stop` | — | s recorded, trials |

**Analysis**

| event | item | detail |
|---|---|---|
| `file_open` | kind (.newt, .mat, …) | trials, channels. Never the file name, which may hold names |
| `datapad_rows` | — | the Rows sentence as set: per trial, group or pooled; what a group is |
| `plot_made` | chart kind | X, Y, what was measured |
| `measure_add` | measure | channel, window |
| `filter_apply` | low-pass, high-pass… | cutoff |
| `spikes_find` | method | threshold, how many found |
| `fit_run` | model | worked or not, R² |
| `stat_test` | test | groups, n, p |
| `figure_export` | format | panels |
| `undo` | where | how many in the last minute. At most one row per minute |

**Help and problems**

| event | item | detail |
|---|---|---|
| `help_open` | topic | from |
| `error_shown` | message id | where. Never the message's own text if it names a file |

## What it adds up to

About 30 students × 10 weeks × roughly 400 events a week = 120,000 rows, or 1 million
cells. A Sheet holds 10 million, and Apps Script takes 5-minute batches easily.

## What it won't record

Screens, recordings, the data in files, file names, anything typed outside answers
(suggestions go their own way, to the instructor),
anything outside Newt.

## Privacy

- Rows tied to a named student are education records under FERPA. They go only to a
  **UW Google** account (covered by UW's agreement), shared with the course's
  instructors only, plus anyone the instructor gives access to. Under FERPA that should
  be someone with a teaching reason to see it, such as the course's TAs.
- Students are told at sign-in, one line: "Newt records what you do in it (pages, your answers
  and what you write in them, analysis steps) for your instructor. Not your data or files."
- Delete rows one year after the course ends, unless they're used for research. Research
  needs IRB review and its own consent.

## Order of work

0. Sign-in by NetID (`users.py`), mocked up first.
1. `usage.py`: logging, the files on disk, the uploader, the off switch. Plus the Apps
   Script and Sheet.
2. Session, quest and guide events: these are all in Python already
   (`quest.py`, `ranks.py`).
3. The bridge slot, then the lesson and guide page events (`guide.js`, the lessons' JS).
4. Analysis events (`padpage.py`, `analysispage.py`, `figpage.py`, `fitting.py`).
5. A Newt window for the instructor, if the Sheet isn't enough.

The Qt app comes first. The HTML front end catches up later.

## Decisions for you

1. ~~**Who:**~~ **Decided:** students sign in with their UW NetID (still no password),
   so rows match the roster. Sign-in has to change first: it asks for a NetID (lowercase
   letters and digits, 1–8 characters) in place of a name. A person who already has a
   typed name picks their NetID once, and their quests and settings move to it. The
   instructor, Guest and the shared computer settings stay as they are.
2. ~~**Free-text answers:**~~ **Decided:** store what students write, up to 2,000
   characters an answer, the same limit suggestions have. The sign-in line says so.
3. ~~**Guest:**~~ **Decided:** log guest sittings as `guest`, with no name. Each
   sitting stays apart from the others by its `session`, and nothing ties one guest
   sitting to the next. The guest still keeps nothing on the computer between sittings.
4. ~~**Who sees it, and for how long:**~~ **Decided:** instructors only by default, and
   the instructor can give anyone else access (a TA, a co-instructor) and take it away
   again. For the Sheet that's Google's own Share button, person by person, as viewer.
   A Newt window for the data, if one comes later, uses the same list: the instructors
   in `instructors.json` plus the people the instructor has added. Rows are deleted one
   year after the course ends.
5. ~~**Where:**~~ **Decided:** a UW Google Sheet, written by an Apps Script, both in the
   instructor's UW Google account. Move to a database only if the Sheet gets slow
   (past a few hundred thousand rows, or several courses at once).
