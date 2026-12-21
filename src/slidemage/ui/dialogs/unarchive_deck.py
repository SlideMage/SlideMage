# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unarchive deck: which slides keep the version the deck was archived with and which follow the latest one again,
and which shared blocks are linked again (archive.unarchive_deck). "All as archived" and "All latest" only set the choices of the list: nothing changes before
the sheet is accepted (user, 2026-12-21)."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from ...archive import KeptSlide
from ...block_copies import BlockCopy
from ...slide_versioning import version_label
from ..kit.tokens import SPACE
from ..kit.widgets import Button, Card, ModalSheet, Page, SegmentedControl, caption, text_label

KEPT, LATEST = "kept", "latest"
BLOCK = "block:"            # before a block's name among the rows; no id-slug has a colon


def block_text(block: BlockCopy) -> str:
    if not block.exists:
        return "the shared block no longer exists"
    return "the shared block has changed since" if block.changed else "the shared block is still the same"


def latest_text(slide: KeptSlide) -> str:
    if slide.latest is None:
        return "latest: the slide no longer exists"
    same = " (the same)" if slide.latest == slide.kept and not slide.edited else ""
    return f"latest {version_label(slide.latest)}{same}" + (" with newer edits" if slide.edited else "")


class UnarchiveDeckSheet(ModalSheet):
    def __init__(self, parent, name: str, slides: Sequence[KeptSlide], archived: Optional[date] = None,
                 blocks: Sequence[BlockCopy] = ()) -> None:
        super().__init__(f"Unarchive {name}", parent, width=720)
        page = Page()
        since = f" on {archived.isoformat()}" if archived else ""
        intro = text_label(f"The deck moves back to the active decks. Choose for each slide whether the deck keeps the version "
                           f"it was archived with{since} or uses the latest version again." if slides else
                           "The deck moves back to the active decks. It has no list of kept slide versions, so its "
                           "slides stay as the deck calls them.")
        if blocks:
            intro.setText(intro.text() + " A block kept as archived is a copy of its slides in this deck; linked again, "
                          "it shows the slides the shared block has now.")
        intro.setWordWrap(True)
        page.body.addWidget(intro)
        self._controls: dict[str, SegmentedControl] = {}
        self._choices: dict[str, str] = {}
        self._blocks = {BLOCK + block.key for block in blocks}
        if slides or blocks:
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
            for block in blocks:
                card.layout().addLayout(self._row(BLOCK + block.key, f"Block {block.key}", block_text(block), "Link again", block.exists))
            for slide in slides:
                words = f"{slide.id_slug} · archived {version_label(slide.kept)} · {latest_text(slide)}"
                card.layout().addLayout(self._row(slide.id_slug, slide.title, words, "Latest", slide.latest is not None))
            page.body.addWidget(card)
        self.add_tab("", page, scroll=True)
        self.add_button("Cancel", role="reject")
        self.add_button("Unarchive", kind="primary", role="accept").setDefault(True)

    def _row(self, key: str, name: str, details: str, other: str, available: bool) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE.lg)
        words = QVBoxLayout()
        words.setSpacing(SPACE.s_2xs)
        title = text_label(name)
        title.setWordWrap(True)
        words.addWidget(title)
        words.addWidget(caption(details))
        row.addLayout(words, 1)
        control = SegmentedControl([(KEPT, "As archived"), (LATEST, other)], current=KEPT)
        control.changed.connect(lambda choice: self._choose(key, choice))
        control.setEnabled(available)
        self._choices[key] = KEPT
        self._controls[key] = control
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
        return [slug for slug, choice in self._choices.items() if choice == LATEST and slug not in self._blocks]

    @property
    def linked(self) -> list[str]:
        """The blocks (their file stems) the deck links again."""
        return [key.removeprefix(BLOCK) for key in self._blocks if self._choices[key] == LATEST]
