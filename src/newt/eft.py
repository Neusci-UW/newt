"""Eft, Newt's help chatbot: finds the passage of Newt's own help that best answers a question.

    answer("how do I save my trials?")  ->  Answer(kind="found", best=Passage(...), more=[...])

There is no AI and no network here: Eft searches the guides, the Newt dictionary and the ? help, and
quotes what is written there. It only helps with using Newt. A question whose best match is in a
science or statistics guide gets kind "science" and no text, so the panel can point to the
lessons and to Questions and answers instead. Quizzes, quests and labs are never searched.

Plain Python, no Qt, so the HTML front end can share it. The index is made at the first question
(call warm() to make it sooner, on any thread).
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from pathlib import Path

GUIDES = Path(__file__).with_name("web") / "static" / "guides"

# Guides that teach the science or the statistics rather than Newt...
SCIENCE = {"electricity.html", "circuits.html", "sample-size.html", "stats-groups.html",
           "stats-relationships.html", "stats-tests.html"}
# ...but for the sections of them on how to do it in Newt (by heading)
NEWT_HEADING = re.compile(r"\bnewt\b", re.I)
SKIP_HEADING = re.compile(r"further reading|where these ideas come from|what you.ll be able to do", re.I)

TROUBLE_HEADING = re.compile(r"wrong|problem|trouble", re.I)

ENOUGH = 0.55          # the share of the question's words (weighted by rarity) a passage must have
K1, B = 1.3, 0.6       # BM25
HEAD, NAME = 2.5, 1.2  # a word in the passage's heading, or the guide's title, counts this many times

STOP = set("""a about all am an and any are as at be been but by can cant could did do does doesnt doing dont eft for
from get gets getting give go had has have hello help hey hi how i if in into is isnt it its just know let like
make me mean my need newt not of on one or our out please should show so some tell than thank thanks that the
their them then there these they thing this those to up use using want was way we what whats when where which
who why will with work would nothing anything up show showing shows you your""".split())

# What people type, and the words the guides use for it
SAME = {
    "sweep": "trial", "episode": "trial", "excel": "csv", "spreadsheet": "csv", "graph": "plot chart",
    "figure": "figure plot", "picture": "figure", "begin": "start", "noise": "noise hum", "buzz": "hum", "60": "hum mains",
    "hz": "hz rate", "detect": "find", "ap": "spike action potential", "delete": "remove delete", "erase": "remove delete",
    "average": "average mean", "clipped": "clip flat", "empty": "blank", "missing": "blank empty", "trace": "line trace", "psth": "spike rate stimulus",
    "cursor": "window", "protocol": "complex stimulus", "sort": "sort unit", "column": "column recipe", "daq": "daq input",
}

# What no guide says yet: (the question, its answer)
TIPS = (
    ("Change a trace's color (colour)", "Click the colored bar on the channel's strip, beside its plot, and pick a color."),
)


@dataclass
class Passage:
    text: str                     # as shown: simple rich text (b, i, code, kbd, sub, sup)
    title: str                    # the heading it is under
    source: str                   # where it is from: "Guide: Recording", "Newt Dictionary"
    link: str = ""                # a guide's page and section ("recording.html#tutorial"), or "dictionary"
    science: bool = False
    words: Counter = field(default_factory=Counter, repr=False)
    size: float = 0.0
    named: frozenset = frozenset()    # the words of its heading (and a table row's first cell)
    row: bool = False                 # a table row: an answer on its own
    trouble: bool = False             # a row of a "When something looks wrong" table: what you see, what to check


@dataclass
class Answer:
    kind: str                     # "found", "science", "none" or "hello"
    best: Passage | None = None
    more: list[Passage] = field(default_factory=list)      # other places to look, one a section
    text: list[str] = field(default_factory=list)          # the paragraphs to show: best, with what leads up to it


def _stem(w: str) -> str:
    for end, put in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            w = w[:-len(end)] + put
            break
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls":
        w = w[:-1]                                         # clipped -> clip
    return w[:-1] if len(w) > 3 and w[-1] == "e" else w    # save, saving -> sav


def words(text: str) -> list[str]:
    text = text.lower().replace("’", "").replace("'", "").replace("µ", "u")
    return [_stem(w) for w in re.findall(r"[a-z0-9ωτσ]+", text) if w not in STOP]


class _Guide(HTMLParser):
    """A guide page, cut into passages: a paragraph, a list item or a table row each."""
    BLOCK = {"p", "li", "ul", "ol", "tr", "div", "table", "details", "section", "main", "figure"}
    DROP = {"svg", "script", "style", "aside", "nav", "head", "button", "select", "canvas", "figure"}
    DROP_CLASS = {"flow", "anat"}                 # a row of arrows: nothing to quote
    KEEP = {"b", "i", "em", "strong", "code", "kbd", "sub", "sup"}
    HEADS = {"h1", "h2", "h3", "summary"}

    def __init__(self, file: str):
        super().__init__(convert_charrefs=True)
        self.file, self.name = file, file
        self.out: list[Passage] = []
        self.drop = 0
        self.h2 = self.head = self.step = self.id = self.h2_id = ""
        self.dropped = ""                      # the tag of the DROP_CLASS block being left out
        self.in_head = ""
        self.spans: list[bool] = []
        self._clear()

    def _clear(self) -> None:
        self.rich, self.plain, self.bold, self.depth, self.cell = [], [], [], 0, ""

    def flush(self) -> None:
        plain = " ".join("".join(self.plain).split())
        rich = " ".join("".join(self.rich).split()).lstrip(":· ")
        bold, cell = " ".join("".join(self.bold).split()), self.cell
        self._clear()
        if not plain or SKIP_HEADING.search(self.head) or SKIP_HEADING.search(self.h2) or "\\(" in plain:
            return
        if plain == bold and not cell:                       # a step's name: the heading of what follows it
            self.step = plain
            return
        if len(plain) < 25:
            return
        title = self.step or self.head
        science = self.file in SCIENCE and not (NEWT_HEADING.search(self.head) or NEWT_HEADING.search(self.h2))
        p = Passage(rich, title, f"Guide: {self.name}", self.file + (f"#{self.id}" if self.id else ""), science)
        p.row = bool(cell)
        if cell:
            p.named = frozenset(words(cell))
        p.trouble = p.row and bool(TROUBLE_HEADING.search(self.h2))
        self.out.append(_weigh(p, plain, f"{title} {cell}", self.name, f"{self.head} {self.h2}"))

    def handle_starttag(self, tag, attrs) -> None:
        at = dict(attrs)
        if not self.drop and self.DROP_CLASS & set((at.get("class") or "").split()):
            self.flush()
            self.dropped = tag
            self.drop += 1
            return
        if tag in self.DROP:
            self.drop += 1
        if self.drop:
            return
        if tag in self.HEADS:
            self.flush()
            self.in_head, self.step = tag, ""
            if tag in ("h1", "h2"):
                self.h2_id = at.get("id") or ""
            self.id = at.get("id") or self.h2_id
        elif tag in self.BLOCK:
            self.flush()
            if tag in ("ul", "ol", "table"):
                self.step = self.step if tag == "ul" else ""
        elif tag == "td" and self.plain:
            if self.cell:
                self.rich.append(" · ")
            else:                               # the first cell names the row
                self.cell = " ".join("".join(self.plain).split())
                self.rich = ["<b>", *self.rich, "</b><br>"]
            self.plain.append(" ")
        elif tag == "br":
            self.rich.append(" ")
            self.plain.append(" ")
        elif tag == "span":
            ui = bool({"ui", "path"} & set((at.get("class") or "").split()))
            self.spans.append(ui)
            self.rich.append("<b>" if ui else "")
        elif tag in self.KEEP:
            self.rich.append(f"<{tag}>")
            self.depth += tag == "b"

    def handle_endtag(self, tag) -> None:
        if tag in self.DROP or (self.drop and tag == self.dropped):
            self.drop = max(0, self.drop - 1)
            self.dropped = "" if tag == self.dropped else self.dropped
            return
        if self.drop:
            return
        if tag in self.HEADS:
            text = " ".join("".join(self.plain).split())
            self._clear()
            if tag == "h1":
                self.name = text
            if tag in ("h1", "h2"):
                self.h2 = text
            self.head, self.in_head = text, ""
        elif tag in self.BLOCK:
            self.flush()
            if tag == "ol":
                self.step = ""
        elif tag == "span" and self.spans:
            self.rich.append("</b>" if self.spans.pop() else "")
        elif tag in self.KEEP:
            self.rich.append(f"</{tag}>")
            self.depth -= tag == "b"

    def handle_data(self, data) -> None:
        if self.drop:
            return
        self.rich.append(escape(data, quote=False))
        self.plain.append(data)
        if self.depth > 0:
            self.bold.append(data)


def _weigh(p: Passage, body: str, heading: str, name: str, above: str = "") -> Passage:
    """Count the passage's words. above: the headings over its own, which count a little less."""
    body_words = words(body)
    p.words = Counter(body_words)
    p.named = p.named or frozenset(words(heading))
    for text, weight in ((heading, HEAD), (above, NAME), (name, NAME)):
        for w in set(words(text)):
            p.words[w] += weight
    p.size = max(8, len(body_words))
    return p


def _plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


class Index:
    def __init__(self):
        self.passages: list[Passage] = []
        for path in sorted(GUIDES.glob("*.html")):
            if path.name == "index.html":
                continue
            page = _Guide(path.name)
            page.feed(path.read_text(encoding="utf-8", errors="replace"))
            page.close()
            page.flush()
            self.passages += page.out
        self._dictionary()
        self._topics()
        for title, text in TIPS:
            self.passages.append(_weigh(Passage(text, title, "Tip"), text, title, ""))
        self.mean = sum(p.size for p in self.passages) / max(1, len(self.passages))
        seen = Counter(w for p in self.passages for w in p.words)
        n = len(self.passages)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in seen.items()}
        self.rare = math.log(1 + n)              # a word written nowhere in the help

    def _dictionary(self) -> None:
        from .dictionary import ENTRIES
        for word, where, _, aka, meaning in ENTRIES:
            names = ", ".join(a for a, _who in aka)
            p = Passage(f"{escape(meaning)} <i>Also called: {escape(names)}. In Newt: {escape(where)}.</i>",
                        word, "Newt Dictionary", "dictionary")
            self.passages.append(_weigh(p, f"{meaning} {where}", f"{word} {names}", ""))

    def _topics(self) -> None:
        from .helptopics import TOPICS
        for topic in TOPICS.values():
            source = f"Help: {topic['title']}"
            self.passages.append(_weigh(Passage(topic["text"], topic["title"], source),
                                        _plain(topic["text"]), topic["title"], ""))
            for term, meaning in topic["glossary"]:
                self.passages.append(_weigh(Passage(meaning, term, source), _plain(meaning), term, ""))

    def around(self, best: Passage) -> list[str]:
        """best's text, after the paragraph its section opens with (so a sentence from the middle
        makes sense), and before the next one when it ends by leading into it."""
        if best.row:
            return [best.text]
        near = [p for p in self.passages if (p.source, p.link, p.title) == (best.source, best.link, best.title) and not p.row]
        at = next(i for i, p in enumerate(near) if p is best)
        out = [near[0].text] if at and len(near[0].text) < 400 else []
        out.append(best.text)
        if best.text.endswith(":"):
            out += [p.text for p in near[at + 1:at + 4]]
        return out

    def search(self, question: str, shown=None) -> list[tuple[float, float, Passage]]:
        """(score, share of the question covered, passage), best first."""
        asked = dict.fromkeys(words(question))
        if not asked:
            return []
        same = {w: [s for s in words(SAME_STEMS.get(w, "")) if s != w] for w in asked}
        total = sum(self.idf.get(w, self.rare) for w in asked)
        out = []
        for p in self.passages:
            if shown is not None and not shown(p):
                continue
            norm = K1 * (1 - B + B * p.size / self.mean)
            score = covered = named = 0.0
            for w in asked:
                idf = self.idf.get(w, self.rare)
                best = p.words[w] * (K1 + 1) / (p.words[w] + norm) * idf if w in p.words else 0.0
                hit = 1.0 if w in p.words else 0.0
                for s in same[w]:
                    if s in p.words:
                        best = max(best, 0.7 * p.words[s] * (K1 + 1) / (p.words[s] + norm) * self.idf[s])
                        hit = max(hit, 0.8)
                score += best
                covered += hit * idf
                named += idf * (w in p.named or any(s in p.named for s in same[w]))
            if score:
                out.append((score * (0.4 + 0.6 * covered / total) * (1 + 0.5 * named / total) * (1.25 if p.trouble else 0.8 if p.row else 1)
                        * (0.7 if p.link.partition("#")[0] in SCIENCE and not p.science else 1), covered / total, p))
        out.sort(key=lambda t: -t[0])
        return out


SAME_STEMS = {_stem(k): v for k, v in SAME.items()}
_index: Index | None = None
_lock = threading.Lock()


def warm() -> Index:
    global _index
    with _lock:
        if _index is None:
            _index = Index()
        return _index


def answer(question: str, shown=None) -> Answer:
    """Eft's answer. shown(passage) -> bool leaves out guides the instructor has hidden."""
    if not words(question):
        return Answer("hello")
    index = warm()
    found = index.search(question, shown)
    best = next((p for _, c, p in found[:5] if c >= ENOUGH), None)
    if best is None:
        return Answer("none")
    if best.science:
        return Answer("science")
    top, more, places = found[0][0], [], {best.link, best.title}
    for score, c, p in found:
        if len(more) == 2 or score < 0.45 * top:
            break
        if not p.science and p.link and c >= ENOUGH and p.link not in places and p.title not in places:
            places |= {p.link, p.title}
            more.append(p)
    return Answer("found", best, more, index.around(best))
