"""The Labs tab: the course's lab handouts, a page each (visibility.LABS lists them).

The pages are web/static/labs/<id>.html, made from the Word handouts by tools/make_lab_page.py, in
the guides' style. They come with Newt, so they open offline. A link to a guide opens it in the
drawer on the right, beside the lab. As with a lesson, Chromium starts only when one is first shown.
"""
from __future__ import annotations

from pathlib import Path

from .lessonpage import LessonPage
from .visibility import LABS

LAB_PAGES = Path(__file__).with_name("web") / "static" / "labs"


class LabPage(LessonPage):
    def __init__(self, main, lab: str, title: str):
        super().__init__(main, page=LAB_PAGES / f"{lab}.html", what=title.partition(":")[0])
        self.on_guide = main.open_guide

    def _make_view(self) -> None:
        super()._make_view()
        self.btn_refresh.hide()                 # a handout: nothing on it to start again


def lab_tabs(main) -> list[tuple[str, str, LabPage]]:
    """The Labs tab's pages, as TabArea wants them: [(id, "Lab 0", page)]."""
    return [(lab, title.partition(":")[0], LabPage(main, lab, title)) for lab, title, _ in LABS]
