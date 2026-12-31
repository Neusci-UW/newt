"""The Labs tab: the course's lab handouts, a page each (visibility.LABS lists them).

A lab is a page of the lessons site, lessons/<id>.html, shown and changed as a lesson is: every copy of
Newt reads it from the live site (its own copy when offline), the instructor changes its words with Edit
text, and each save is published at once (lessonpage.LessonPage). tools/make_lab_page.py starts a new
one from its Word handout. A link to a guide opens it in the drawer on the right, beside the lab.
"""
from __future__ import annotations

from .lessonpage import LESSON_PAGES, LessonPage
from .visibility import LABS


class LabPage(LessonPage):
    def __init__(self, main, lab: str, title: str):
        super().__init__(main, page=LESSON_PAGES / f"{lab}.html", what=title.partition(":")[0])
        self.on_guide = main.open_guide

    def _make_view(self) -> None:
        super()._make_view()
        self.btn_refresh.setToolTip("Load the lab again")


def lab_tabs(main) -> list[tuple[str, str, LabPage]]:
    """The Labs tab's pages, as TabArea wants them: [(id, "Lab 0", page)]."""
    return [(lab, title.partition(":")[0], LabPage(main, lab, title)) for lab, title, _ in LABS]
