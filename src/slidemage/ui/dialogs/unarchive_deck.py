# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unarchive deck: which slides keep the version the deck was archived with and which follow the latest one again
(archive.unarchive_deck). "All as archived" and "All latest" only set the choices of the list: nothing changes before
the sheet is accepted (user, 2026-12-21)."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from ...archive import KeptSlide
from ...slide_versioning import version_label
from ..kit.tokens import SPACE
from ..kit.widgets import Button, Card, ModalSheet, Page, SegmentedControl, caption, text_label

KEPT, LATEST = "kept", "latest"


def latest_text(slide: KeptSlide) -> str:
    if slide.latest is None:
        return "latest: the slide no longer exists"
    same = " (the same)" if slide.latest == slide.kept and not slide.edited else ""
    return f"latest {version_label(slide.latest)}{same}" + (" with newer edits" if slide.edited else "")


class UnarchiveDeckSheet(ModalSheet):
    def __init__(self, parent, name: str, slides: Sequence[KeptSlide], archived: Optional[date] = None) -> None:
        super().__init__(f"Unarchive {name}", parent, width=720)
        page = Page()
        since = f" on {archived.isoformat()}" if archived else ""
        intro = text_label(f"The deck moves back to the active decks. Choose for each slide whether the deck keeps the version "
                           f"it was archived with{since} or uses the latest version again." if slides else
                           "The deck moves back to the active decks. It has no list of kept slide versions, so its "
                           "slides stay as the deck calls them.")
        intro.setWordWrap(True)
        page.body.addWidget(intro)
        self._controls: dict[str, SegmentedControl] = {}
        self._choices: dict[str, str] = {slide.id_slug: KEPT for slide in slides}
        if slides:
            row = QHBoxLayout()
            self.all_kept = Button("All as archived", "secondary", compact=True)
            self.all_latest = Button("All latest", "secondary", compact=True)
            self.all_kept.clicked.connect(lambda: self._set_all(KEPT))
            self.all_latest.clicked.connect(lambda: self._set_all(LATEST))
            row.addWidget(self.all_kept)
            row.addWidget(self.all_latest)
            row.addWidget(caption("These buttons only set the choices below."), 1)
            page.body.addLayout(row)
            card = Card()
            for slide in slides:
                card.layout().addLayout(self._row(slide))
            page.body.addWidget(card)
        self.add_tab("", page, scroll=True)
        self.add_button("Cancel", role="reject")
        self.add_button("Unarchive", kind="primary", role="accept").setDefault(True)

    def _row(self, slide: KeptSlide) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE.lg)
        words = QVBoxLayout()
        words.setSpacing(SPACE.s_2xs)
        title = text_label(slide.title)
        title.setWordWrap(True)
        words.addWidget(title)
        words.addWidget(caption(f"{slide.id_slug} · archived {version_label(slide.kept)} · {latest_text(slide)}"))
        row.addLayout(words, 1)
        control = SegmentedControl([(KEPT, "As archived"), (LATEST, "Latest")], current=KEPT)
        control.changed.connect(lambda key, slug=slide.id_slug: self._choose(slug, key))
        control.setEnabled(slide.latest is not None)
        self._controls[slide.id_slug] = control
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _choose(self, id_slug: str, key: str) -> None:
        self._choices[id_slug] = key
        self._controls[id_slug].set_current(key)

    def _set_all(self, key: str) -> None:
        for id_slug, control in self._controls.items():
            if control.isEnabled():
                self._choose(id_slug, key)

    @property
    def latest(self) -> list[str]:
        """The id-slugs that follow the latest version again."""
        return [slug for slug, key in self._choices.items() if key == LATEST]
