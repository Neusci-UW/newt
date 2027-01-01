"""The Newt manual as one PDF: the page-by-page manual (guides/manual.html), then every guide.

    .venv/bin/python tools/make_manual.py [out.pdf]

Writes guides/newt-manual.pdf by default. Each page is opened in headless Chrome, so its pictures and
figures are drawn, then its words and drawings are put in one document and printed. It is printed twice: the
first time to find the page each chapter starts on, for the contents. Needs Google Chrome (or CHROME=<path>).
Run it again after a guide changes, and commit the PDF with the guides.
"""
from __future__ import annotations

import functools
import html
import http.server
import os
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "src" / "newt" / "web" / "static" / "guides"
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
SITE = "https://neusci-uw.github.io/guides/"

CSS = """
@page { size: letter; margin: 18mm 17mm 18mm; @bottom-center { content: counter(page); font: 9pt 'IBM Plex Sans', sans-serif; color: #5b6662; } }
@page :first { @bottom-center { content: none; } }
html, body { background: #fff !important; }
body { font-size: 10pt; line-height: 1.45; margin: 0; padding: 0; }
.gmain { display: block; max-width: none; padding: 0; }
.chapter { break-before: page; position: relative; }
.ghead, .gsec { border: 0; border-radius: 0; padding: 0; background: none; }
.ghead { display: block; border-bottom: 1.5pt solid var(--accent); padding-bottom: 8pt; margin-bottom: 14pt; }
.gsec { margin: 0 0 16pt; }
.manual, .ghead .gthumb, .gside, .qz-bar, .qz, script, .nfb, button, input, select, textarea { display: none !important; }
.gmain h1 { font-size: 21pt; }
.gmain h2 { font-size: 13pt; letter-spacing: 0; text-transform: none; color: var(--accent); margin: 0 0 6pt; }
.gmain h3 { font-size: 11pt; margin: 12pt 0 4pt; }
.gmain p, .gmain li, .note, .warn, details.more { max-width: none; }
h1, h2, h3, summary { break-after: avoid; }
figure, .note, .warn, tr, .flow, .anat, pre { break-inside: avoid; }
ol.steps > li { break-inside: avoid; }
table.ref { font-size: 9.3pt; }
table.ref thead { display: table-header-group; }
.gmain a { color: var(--accent); text-decoration: none; }
p, li { orphans: 3; widows: 3; }
.ui { white-space: normal; }
.cover { height: 225mm; display: flex; flex-direction: column; justify-content: center; }
.cover h1 { font-size: 40pt; font-weight: 600; margin: 0 0 8pt; letter-spacing: -.02em; }
.cover p { font-size: 13pt; color: var(--muted); margin: 0 0 6pt; }
.contents { break-before: page; }
.contents h1 { font-size: 21pt; font-weight: 600; margin: 0 0 10pt; }
.contents h2 { font-size: 12pt; color: var(--accent); margin: 14pt 0 4pt; }
.contents a { display: flex; gap: 6pt; color: var(--ink); text-decoration: none; padding: 1.5pt 0; }
.contents a i { flex: 1; border-bottom: 1px dotted #b6c0bb; margin-bottom: 4pt; }
.contents p { color: var(--muted); margin: 14pt 0 0; }
"""


def chrome(*args: str) -> bytes:
    with tempfile.TemporaryDirectory() as profile:
        return subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}",
                               "--hide-scrollbars", *args], check=True, capture_output=True, timeout=180).stdout


def serve(folder: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def end_headers(self):                          # the printed page is on another port: let it use the fonts
            self.send_header("Access-Control-Allow-Origin", "*")
            super().end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/"


def steps() -> list[tuple[str, list[tuple[str, str]]]]:
    """The guides in the index's order: [(step, [(file, title)])]."""
    out = []
    for sec in re.findall(r'<section class="gstep">(.*?)</section>', (GUIDES / "index.html").read_text("utf-8"), re.S):
        name = re.search(r"<h2[^>]*>(.*?)</h2>", sec)[1]
        cards = re.findall(r'href="([\w-]+\.html)">.*?<b>(.*?)</b>', sec, re.S)
        out.append((name, [(f, html.unescape(t)) for f, t in cards if f != "manual.html"]))
    return [s for s in out if s[1]]


def chapter(page: str, url: str, files: set[str]) -> tuple[str, str, list[tuple[str, str]]]:
    """(styles, body, [(section id, title)]) of one page as drawn, its ids made its own."""
    dom = chrome("--virtual-time-budget=15000", "--window-size=900,1200", "--dump-dom", url + page).decode("utf-8")
    styles = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", dom, re.S))
    body = dom[dom.index("<main"):dom.rindex("</main>") + 7]
    cache = re.search(r'<svg id="MJX-SVG-global-cache".*?</svg>', dom, re.S)
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", body, flags=re.S)
    if cache and cache[0] not in body:
        body = cache[0] + body
    body = body.replace("<details", "<details open")
    body = re.sub(r'(<table class="ref"[^>]*>)\s*<tbody>\s*(<tr>\s*<th.*?</tr>)', r"\1<thead>\2</thead><tbody>", body,
                  flags=re.S)                           # a heading row comes again on the next page
    stem = page[:-5]
    body = re.sub(r'\b(id|for)="([^"]+)"', rf'\1="{stem}--\2"', body)
    body = re.sub(r'url\((&quot;|["\']?)#', rf"url(\1#{stem}--", body)

    def link(m: re.Match) -> str:
        attr, to = m[1], m[2]
        if to.startswith("#"):
            return f'{attr}="#{stem}--{to[1:]}"'
        f, _, sec = to.partition("#")
        if f in files:
            return f'{attr}="#{f[:-5]}--{sec}"' if sec else f'{attr}="#{f[:-5]}"'
        return f'{attr}="{to}"' if re.match(r"\w+:", to) else f'{attr}="{SITE}{to}"'
    body = re.sub(r'((?:xlink:)?href)="([^"]*)"', link, body)
    # the quiz and the feedback box, last on the page: not for print
    at = re.search(r'<section[^>]*>\s*<h2[^>]*>\s*Check yourself|<h2[^>]*>\s*Check yourself|<[^>]*class="nfb"', body)
    if at:
        body = body[:at.start()] + "</main>"
    heads = [(i, re.sub(r"<[^>]+>", "", t)) for i, t in re.findall(r'<h2[^>]*\bid="([^"]+)"[^>]*>(.*?)</h2>', body, re.S)]
    return styles, body, heads


def build(parts, styles: str, url: str, pages: dict[str, int] | None) -> str:
    def row(anchor: str, title: str) -> str:
        n = "" if pages is None else pages.get(anchor, "")
        return f'<a href="#{anchor}"><span>{title}</span><i></i><span>{n}</span></a>'
    toc, body = [], []
    for part, chapters in parts:
        toc.append(f"<h2>{html.escape(part)}</h2>")
        for stem, title, text, heads in chapters:
            sections = heads if stem == "manual" else [(stem, html.escape(title))]
            toc += [row(i, t) for i, t in sections]
            body.append(f'<div class="chapter" id="{stem}">{text}</div>')
    today = date.today()
    return f"""<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8"><title>The Newt manual</title>
<base href="{url}"><link rel="stylesheet" href="newt.css"><link rel="stylesheet" href="guide.css">
<style>{styles}</style><style>{CSS}</style></head><body>
<div class="cover"><h1>The Newt manual</h1><p>Every page of Newt, and every guide.</p>
<p>{today:%B} {today.day}, {today.year}</p></div>
<div class="contents"><h1>Contents</h1>{''.join(toc)}
<p>The guides' figures are live on the web, with sliders to move: {SITE}</p></div>
{''.join(body)}</body></html>"""


def find_pages(pdf: Path) -> tuple[dict[str, int], int]:
    """{anchor: page} of every place the contents link to, read from the PDF's own list of destinations, and
    how many pages there are. Chrome writes its objects plainly (only what they hold is packed)."""
    raw = pdf.read_bytes()
    objs = {int(m[1]): m[2] for m in re.finditer(rb"(?<!\d)(\d+) 0 obj\b(.*?)\bendobj", raw, re.S)}

    def leaves(n: int) -> list[int]:
        kids = re.search(rb"/Kids\s*\[(.*?)\]", objs[n], re.S)
        return [x for k in re.findall(rb"(\d+) 0 R", kids[1]) for x in leaves(int(k))] if kids else [n]
    root = next(o for o in objs.values() if re.search(rb"/Type\s*/Catalog", o))
    order = {n: k + 1 for k, n in enumerate(leaves(int(re.search(rb"/Pages (\d+) 0 R", root)[1])))}
    return {m[1].decode(): order[int(m[2])] for o in objs.values()
            for m in re.finditer(rb"/([\w-]+)\s*\[(\d+) 0 R\s*/XYZ", o) if int(m[2]) in order}, len(order)


def main() -> None:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else GUIDES / "newt-manual.pdf"
    todo = [("Newt, page by page", [("manual.html", "The Newt manual")])] + \
           [(f"Guides: {name}", pages) for name, pages in steps()]
    files = {f for _, pages in todo for f, _ in pages}
    srv, url = serve(GUIDES)
    with ThreadPoolExecutor(4) as pool:
        drawn = dict(zip(sorted(files), pool.map(lambda f: chapter(f, url, files), sorted(files))))
    parts, styles = [], []
    for part, pages in todo:
        rows = []
        for f, title in pages:
            css, body, heads = drawn[f]
            if css not in styles:
                styles.append(css)
            rows.append((f[:-5], title, body, heads))
        parts.append((part, rows))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        tsrv, turl = serve(tmp)
        found = None
        for name in ("first", "last"):
            (tmp / f"{name}.html").write_text(build(parts, "\n".join(styles), url, found), "utf-8")
            pdf = tmp / f"{name}.pdf" if found is None else out
            chrome("--virtual-time-budget=10000", "--no-pdf-header-footer", "--generate-pdf-document-outline",
                   f"--print-to-pdf={pdf}", f"{turl}{name}.html")
            if found is None:
                found, n = find_pages(pdf)
        missing = [i for _, rows in parts for s, _, _, h in rows for i in ([x for x, _ in h] if s == "manual" else [s])
                   if i not in found]
        _, n2 = find_pages(out)
        tsrv.shutdown()
    srv.shutdown()
    print(f"{out}: {n2} pages, {out.stat().st_size / 1e6:.1f} MB")
    if missing or n != n2:
        sys.exit(f"Check the contents: no page found for {missing}; {n} pages, then {n2}")


if __name__ == "__main__":
    main()
