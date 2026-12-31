"""The parts of a lesson an instructor can show or hide on their own (visibility.py, lesson:<id>/<part>).

They are read from the lesson's page, so a new tab or card is a part without being listed anywhere. A part's
id is its tab's or card's id on the page:
  simulations   each card.stage, or each of its views where its tabs are several (Driving force)
  theory        each theory tab (each sub-tab, where a tab has them)
  the rest      calculators, measurement tables, Units
  flashcards, quiz, quest     where the page loads them
Tabs that only help with another (How to read, Caveats, References…) go with it and aren't parts.

A part no rule names follows its lesson. SCRIPT is what a lesson page runs to hide its parts (lessonpage.py).
"""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

HELPERS = ("How to read", "How it works", "Caveats", "Key", "What to look for", "References")
EXTRAS = (("flashcards", "Flashcards", "flashcards.js"), ("quiz", "Quiz", "lessonquiz.js"),
          ("quest", "Guided quest", "lessonquest.js"))
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Reader(HTMLParser):
    """Collects a page's cards ({id, kind, heading, title, tabs}) and tabs ((id, words, the pane it is in))."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict | None, str]] = []     # (tag, the card it opens, the tab panel's tab)
        self.cards: list[dict] = []
        self.scripts: list[str] = []
        self.heading = ""
        self._text: list[str] | None = None                     # words being read, until the tag at _until closes
        self._until, self._done = 0, None

    def _read(self, done) -> None:
        self._text, self._until, self._done = [], len(self.stack), done

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "script":
            self.scripts.append(a.get("src", ""))
        if tag in _VOID:
            return
        cls = set(a.get("class", "").split())
        card = None
        if tag == "section" and "card" in cls and a.get("id"):
            kind = next((k for k, names in (("sim", {"stage"}), ("theory", {"theory", "ghk"}),
                                            ("other", {"calc", "meas", "units"})) if cls & names), "")
            if kind:
                card = {"id": a["id"], "kind": kind, "heading": self.heading, "title": "", "tabs": []}
                self.cards.append(card)
                self.heading = ""
        self.stack.append((tag, card, a.get("aria-labelledby", "") if a.get("role") == "tabpanel" else ""))
        if self._text is not None:
            return
        here = next((c for _, c, _ in reversed(self.stack) if c), None)
        if tag == "h3" and "part" in cls:
            self._read(lambda t: setattr(self, "heading", t))
        elif a.get("role") == "tab" and here and a.get("id"):
            pane = next((p for _, _, p in reversed(self.stack) if p), "")
            self._read(lambda t, c=here, i=a["id"]: c["tabs"].append((i, t, pane)))
        elif here and not here["title"] and ("sect-title" in cls or tag in ("h2", "h3")):
            self._read(lambda t, c=here: c.__setitem__("title", t))

    def handle_endtag(self, tag):
        if not any(t == tag for t, _, _ in self.stack):
            return
        while self.stack:
            t = self.stack.pop()[0]
            if self._text is not None and len(self.stack) < self._until:
                done, words = self._done, " ".join("".join(self._text).split())
                self._text = self._done = None
                done(words)
            if t == tag:
                break

    def handle_data(self, data):
        if self._text is not None and not (self.stack and self.stack[-1][0] in ("script", "style")):
            self._text.append(data)


def parse(html: str) -> list[tuple[str, str, str]]:
    """[(part id, name, kind)] of a lesson page, in the page's order."""
    r = _Reader()
    r.feed(html)
    out = []
    for c in r.cards:
        tabs = [t for t in c["tabs"] if t[1] not in HELPERS]
        if c["kind"] == "sim":
            if len(tabs) > 1:
                first = not any(k == "simulation" for _, _, k in out)       # a second card of views is its charts
                out += [(i, t if first else f"{t} chart", "simulation") for i, t, _ in tabs]
            else:
                name = re.sub(r"^\d+ · ", "", c["heading"]) or (tabs[0][1] if tabs else c["title"]) or "Simulation"
                out.append((c["id"], name, "simulation"))
        elif c["kind"] == "theory":
            over = {pane for _, _, pane in tabs if pane}         # tabs with sub-tabs: their sub-tabs are the parts
            names = {i: t for i, t, _ in tabs}
            out += [(i, f"{names[pane]} › {t}" if pane in names else t, "theory") for i, t, pane in tabs if i not in over]
        else:
            out.append((c["id"], c["title"] or "Calculator", ""))
    loaded = {s.rsplit("/", 1)[-1].partition("?")[0] for s in r.scripts}
    return out + [(i, name, "") for i, name, js in EXTRAS if js in loaded]


_cache: dict[Path, tuple[float, list]] = {}


def parts(path: Path) -> list[tuple[str, str, str]]:
    """The parts of the lesson page at `path`; none if it can't be read. Kept until the file changes."""
    try:
        stamp = path.stat().st_mtime
        if path not in _cache or _cache[path][0] != stamp:
            _cache[path] = (stamp, parse(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return []
    return _cache[path][1]


# Hides parts on a page and outlines, for the instructor, the ones students don't see. Run again with other
# lists it starts over, so a rule can change without reloading the page. Everything hidden carries
# data-newt-off, which the quest and the quiz look for.
SCRIPT = r"""
(function (hide, marks) {
  const helpers = %(helpers)s;
  const extra = { flashcards: '.fc-open, .fc-panel, .fc-scrim', quiz: '.lq-open, .lq-panel', quest: '.lqst-card, .lqst-open' };
  const all = (sel, el) => [...(el || document).querySelectorAll(sel)];
  const find = id => extra[id] ? all(extra[id]) : [document.getElementById(id)].filter(Boolean);
  if (!document.getElementById('newt-parts')) {
    const css = document.createElement('style');
    css.id = 'newt-parts';
    css.textContent = `[data-newt-off]{display:none!important}
      [data-newt-mark]{outline:2px dashed var(--newt-mark)!important;outline-offset:-2px}
      [data-newt-mark]::before{content:attr(data-newt-mark);display:inline-block;width:max-content;margin-right:6px;padding:1px 6px;border-radius:4px;background:var(--newt-mark);color:#fff;font:600 10px/1.5 sans-serif}`;
    document.head.appendChild(css);
  }
  all('[data-newt-off]').forEach(e => e.removeAttribute('data-newt-off'));
  all('[data-newt-mark]').forEach(e => { e.removeAttribute('data-newt-mark'); e.style.removeProperty('--newt-mark'); });
  const off = e => { if (e) e.setAttribute('data-newt-off', ''); };
  const isOff = e => !!e.closest('[data-newt-off]');
  const pane = t => document.getElementById(t.getAttribute('aria-controls'));
  const tabsOf = list => all('[role=tab]', list);
  const mains = list => tabsOf(list).filter(t => !t.hasAttribute('data-newt-off') && !helpers.includes(t.textContent.trim()));
  const picked = list => tabsOf(list).find(t => t.getAttribute('aria-selected') === 'true');
  const lists = all('[role=tablist]');

  hide.forEach(id => find(id).forEach(e => { off(e); if (e.getAttribute('role') === 'tab') off(pane(e)); }));
  // A row of tabs with nothing left but help: its own tab goes, or its card (sub-tabs come after their tabs, so last first)
  [...lists].reverse().forEach(list => {
    if (!tabsOf(list).some(t => t.hasAttribute('data-newt-off')) || mains(list).length) return;
    const over = list.closest('[role=tabpanel]');
    const tab = over && document.getElementById(over.getAttribute('aria-labelledby'));
    if (tab) { off(tab); off(over); } else off(list.closest('section.card'));
  });
  // A simulation's surroundings go with it: its box, its heading, its floating bar
  const stages = all('section.card.stage');
  stages.filter(s => s.hasAttribute('data-newt-off')).forEach(s => {
    let box = s.closest('.top, .lab') || s;
    if (box !== s && !all('section.card.stage', box).every(x => x.hasAttribute('data-newt-off'))) box = s;
    off(box);
    const h = box.previousElementSibling;
    if (h && h.matches('h3.part')) off(h);
  });
  if (stages.length && stages.every(isOff)) { off(document.getElementById('simulation')); all('.introbox').forEach(off); }
  const theory = all('section.card.theory, section.card.ghk'), calcs = all('section.card.calc');
  if (theory.length && theory.every(isOff)) {
    all('details.primer').forEach(off);
    if (calcs.every(isOff)) off(document.getElementById('theory-section'));
  }
  all('.floatbar').forEach(bar => {
    if (bar.dataset.for) {
      const t = document.querySelector(`[role=tab][data-view="${bar.dataset.for}"]`);
      if (t && isOff(t)) off(bar);
      return;
    }
    const from = all('[data-copy]', bar).flatMap(b => b.dataset.copy.split(/\s+/)).map(id => document.getElementById(id)).filter(Boolean);
    if (from.length && from.every(isOff)) off(bar);
  });

  // Never leave a hidden tab open, at the start or after a Try it button, a quiz link or an arrow key
  const settle = () => {
    const was = lists.map(picked);
    [...lists].reverse().forEach(list => {
      const t = picked(list), first = mains(list)[0];
      if (t && t.hasAttribute('data-newt-off') && first) first.click();
    });
    // opening a sub-tab may open its tab too: go back to the one that was open
    lists.forEach((list, i) => { if (was[i] && picked(list) !== was[i] && !was[i].hasAttribute('data-newt-off')) was[i].click(); });
  };
  window.NewtSettle = hide.length ? settle : null;
  if (!window.NewtSettling) {
    window.NewtSettling = true;
    let busy = false;
    const later = e => {
      if (busy || !window.NewtSettle || !e.isTrusted) return;
      setTimeout(() => { busy = true; try { window.NewtSettle && window.NewtSettle(); } finally { busy = false; } }, 0);
    };
    document.addEventListener('click', later);
    document.addEventListener('keydown', later);
  }
  if (hide.length) settle();

  Object.entries(marks).forEach(([id, m]) => find(id).slice(0, 1).forEach(e => {
    e.style.setProperty('--newt-mark', m[0]); e.setAttribute('data-newt-mark', m[1]);
  }));
  document.dispatchEvent(new Event('newt-parts'));
  window.dispatchEvent(new Event('resize'));       // a chart shown for the first time needs its size
})(%(hide)s, %(marks)s);
"""


def script(hide: list[str], marks: dict[str, tuple[str, str]]) -> str:
    return SCRIPT % {"helpers": json.dumps(HELPERS), "hide": json.dumps(sorted(hide)), "marks": json.dumps(marks)}
