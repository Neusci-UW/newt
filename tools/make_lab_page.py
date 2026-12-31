"""Start a new lab's page for the Labs tab from its Word handout.

    python tools/make_lab_page.py "data/Lab 0 - Introduction to Equipment (Newt).docx" lab0

writes src/newt/lessons/lab0.html, a page of the lessons site. From then on the page is the lab: its words are
changed in Newt (Labs, Edit text) and published, so this won't write over a page that is there. The handout must be in the lab style (its paragraph styles say what each part is). Its
figures go in as the drawings they were made from (~/.claude/skills/newt-lab-style/figures), so they
follow light and dark; a picture with no drawing goes in as it is. A new lab also needs a line in
visibility.LABS.
"""
import base64
import re
import sys
import zipfile
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
LABS = ROOT / "src/newt/lessons"
GUIDE_SITE = "https://neusci-uw.github.io/guides/"      # in Newt these links open beside the lab (labpage.py)
FIGURES = Path.home() / ".claude/skills/newt-lab-style/figures"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
# the drawings' colors, as the page's (guide.css), so dark mode changes them
COLORS = {"#0d6b7c": "--accent", "#1c2220": "--ink", "#3a4541": "--ink", "#5b6662": "--muted", "#c0392b": "--bad",
          "#c3cbc7": "--field", "#d9822b": "--dim", "#e6e9e6": "--button", "#e7f1f2": "--sel", "#f3f4f1": "--bg",
          "#fbf1e3": "--notice", "#d6dcd8": "--line", "#f8f9f7": "--well", "#ffffff": "--surface", "#fff": "--surface"}
GUIDES = {name: file for file, name in re.findall(r'\("([\w-]+\.html)", "([^"]+)"\)',
                                                  (ROOT / "src/newt/guidepage.py").read_text(encoding="utf-8"))}


class Page:
    def __init__(self, docx: Path):
        z = self.z = zipfile.ZipFile(docx)
        self.rel = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("word/_rels/document.xml.rels"))}
        self.out = []
        self.title = self.lede = self.thumb = ""
        self.li = self.ul = self.ol = self.card = False
        self.ids = set()
        for el in ET.fromstring(z.read("word/document.xml")).find(W + "body"):
            if el.tag == W + "tbl":
                self.table(el)
            elif el.tag == W + "p":
                self.para(el)
        self.close_card()

    # -- words --------------------------------------------------------------------------------
    def inline(self, p) -> str:
        parts = []
        for r in p.iter(W + "r"):
            t = "".join(x.text or "" for x in r.findall(W + "t"))
            if not t:
                continue
            rp = r.find(W + "rPr")
            st = rp.find(W + "rStyle") if rp is not None else None
            kind = {"UI": "ui", "Key": "kbd", "CodeText": "code"}.get(st.get(W + "val") if st is not None else "", "")
            if not kind and rp is not None and rp.find(W + "b") is not None:
                kind = "b"
            if kind in ("ui", "kbd"):
                t = t.strip("\u00a0").replace("\u00a0", " ")
            if parts and parts[-1][0] == kind and kind in ("", "b"):
                parts[-1][1] += t
            else:
                parts.append([kind, t])
        tag = {"": ("", ""), "b": ("<b>", "</b>"), "ui": ('<span class="ui">', "</span>"),
               "kbd": ("<kbd>", "</kbd>"), "code": ("<code>", "</code>")}
        return "".join(tag[k][0] + escape(t, quote=False) + tag[k][1] for k, t in parts).strip()

    def picture(self, p) -> str:
        alt = escape(p.find(f".//{WP}docPr").get("descr") or "")
        target = self.rel[p.find(f".//{A}blip").get(R + "embed")]
        name = Path(target).stem
        svg = FIGURES / (f"cartoons/{name[5:]}.svg" if name.startswith("toon_") else f"{name}.svg")
        if not svg.exists():
            data = base64.b64encode(self.z.read("word/" + target)).decode()
            return f'<img src="data:image/png;base64,{data}" alt="{alt}">'
        s = svg.read_text(encoding="utf-8")
        s = re.sub(r'#[0-9a-fA-F]{3,6}(?=["\';])', lambda m: f"var({COLORS[m[0].lower()]})" if m[0].lower() in COLORS else m[0], s)
        return s.replace("<svg ", f'<svg role="img" aria-label="{alt}" ', 1).strip()

    # -- what is open: a card, its list of steps, the step, a bullet list ---------------------
    def close_ul(self):
        if self.ul:
            self.out.append("</ul>")
            self.ul = False

    def close_step(self):
        self.close_ul()
        if self.li:
            self.out.append("</li>")
            self.li = False

    def close_steps(self):
        self.close_step()
        if self.ol:
            self.out.append("</ol>")
            self.ol = False

    def close_card(self):
        self.close_steps()
        if self.card:
            self.out.append("</section>")
            self.card = False

    def head(self, text: str) -> str:
        """An id for a heading (lab.js lists them on the left)."""
        base = re.sub(r"[^a-z]+", "", re.sub(r"<.*?>|&\w+;", "", text).lower())[:14] or "part"
        i, n = base, 0
        while i in self.ids:                       # letters only (LessonPage.show_part)
            n += 1
            i = base + "abcdefgh"[n]
        self.ids.add(i)
        return i

    def para(self, p):
        st = p.find(f"{W}pPr/{W}pStyle")
        st = st.get(W + "val") if st is not None else ""
        if p.find(f".//{A}blip") is not None:
            pic = f'<figure class="lab">{self.picture(p)}</figure>'
            self.close_ul()
            if st != "StepFigure":
                self.close_steps()
            self.out.append(pic)
            return
        t = self.inline(p)
        if not t or st == "Gap":
            return
        if st == "Heading1":
            self.close_card()
            self.out.append(f'<h2 class="part" id="{self.head(t)}">{t}</h2>')
        elif st == "Heading2":
            self.close_card()
            self.out.append(f'<section class="gsec"><h2 id="{self.head(t)}">{t}</h2>')
            self.card = True
        elif st == "Heading3":
            self.close_steps()
            self.out.append(f"<h3>{t}</h3>")
        elif st == "Step":
            self.close_step()
            if not self.ol:
                self.out.append('<ol class="steps">')
                self.ol = True
            self.out.append(f"<li><h4>{t}</h4>")
            self.li = True
        elif st == "Bullet":
            lvl = p.find(f".//{W}ilvl")
            if lvl is None or lvl.get(W + "val") == "0":
                self.close_steps() if self.ol else None
            if not self.ul:
                self.out.append("<ul>")
                self.ul = True
            self.out.append(f"<li>{t}</li>")
        elif st in ("Note", "NoteWide", "Warn", "WarnWide"):
            self.close_ul()
            if st.endswith("Wide"):
                self.close_steps()
            self.out.append(f'<div class="{"note" if st.startswith("Note") else "warn"}"><p>{t}</p></div>')
        elif st == "GuideRef":
            self.close_ul()
            self.out.append(f'<p class="gref">{self.guide_links(t)}</p>')
        elif st == "Caption":
            last = self.out[-1]
            assert last.endswith("</figure>"), "a caption with no figure over it"
            self.out[-1] = last[:-9] + f"<figcaption>{t}</figcaption></figure>"
        elif st in ("StepText", "BodyText"):
            self.close_ul()
            if st == "BodyText":
                self.close_steps()
            self.out.append(f"<p>{t}</p>")
        else:
            raise SystemExit(f"a paragraph style this doesn't know: {st!r}: {t[:60]}")

    def guide_links(self, t: str) -> str:
        """The guide a line names in bold, as a link to it (Newt opens it beside the lab)."""
        def link(m):
            name = re.sub(r"^Newt guide: ", "", m[1]).rstrip(".")
            if name not in GUIDES:
                raise SystemExit(f"no guide called {name!r}")
            return f'<b><a href="{GUIDE_SITE}{GUIDES[name]}">{m[1].rstrip(".")}</a></b>' + ("." if m[1].endswith(".") else "")
        return re.sub(r"<b>(.*?)</b>", link, t, count=1)

    def table(self, t):
        rows = [r.findall(W + "tc") for r in t.findall(W + "tr")]
        style = lambda p: (p.find(f"{W}pPr/{W}pStyle").get(W + "val"))
        first = rows[0][0].find(W + "p")
        if style(first) == "Title":
            ps = rows[0][0].findall(W + "p")
            self.title, self.lede, self.thumb = self.inline(ps[0]), self.inline(ps[1]), self.picture(rows[0][1])
        elif style(first) == "TableHead":
            self.close_ul()
            guides = self.inline(first) == "Guide"
            self.out.append('<table class="ref">')
            for i, r in enumerate(rows):
                tag = "th" if i == 0 else "td"
                cells = [self.inline(c) for c in r]
                if guides and i:
                    cells[0] = self.guide_links(cells[0])
                self.out.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>")
            self.out.append("</table>")
        else:                                      # words with a cartoon beside them
            self.close_steps()
            self.out.append('<div class="beside"><div>' + "".join(f"<p>{self.inline(p)}</p>" for p in rows[0][0].findall(W + "p"))
                            + f"</div>{self.picture(rows[0][1])}</div>")

    def html(self, source: str) -> str:
        body = "\n".join(self.out)
        return f"""<!doctype html>
<!-- Started from the handout "{source}" (Newt's tools/make_lab_page.py). This page is the lab now: change its words in
     Newt (Labs, Edit text) or here. -->
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{self.title}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="lab.css">
</head>
<body>
<div class="gwrap">
<aside class="gside"></aside>
<main class="gmain">
<header class="ghead"><div><h1>{self.title}</h1><p class="lede">{self.lede}</p></div>{self.thumb}</header>
{body}
</main>
</div>
<script src="lab.js"></script>
</body>
</html>
"""


if __name__ == "__main__":
    if len(sys.argv) != 3 or not re.fullmatch(r"[a-z0-9]+", sys.argv[2]):
        raise SystemExit(__doc__)
    src = Path(sys.argv[1])
    out = LABS / f"{sys.argv[2]}.html"
    if out.exists():
        raise SystemExit(f"{out} is there already, with the changes made to it in Newt. Move it away first to start over.")
    out.write_text(Page(src).html(src.name), encoding="utf-8")
    print(out, f"{out.stat().st_size // 1024} KB")
