# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which chapters of a deck to compile, one PDF each: the list Compile -> "Multiple views…" and Compile -> "After
course, one PDF per chapter…" share, and the latter's dialog. Every chapter starts ticked, every time."""
from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractScrollArea, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ...alt_blocks import plain_title
from ...deck_scan import Chapter, Deck
from ..kit.tokens import SPACE
from ..kit.widgets import Button, ModalSheet


class ChapterPicker(QWidget):
    changed = Signal()

    def __init__(self, chapters: Sequence[Chapter], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._chapters = list(chapters)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self.list = QListWidget()
        self.list.setAccessibleName("Chapters to compile")
        # As tall as its chapters, up to a height from which it scrolls.
        self.list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        self.list.setMaximumHeight(280)
        # A long title is cut with an ellipsis (its tooltip has all of it) rather than scrolled sideways.
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumWidth(320)
        for chapter in self._chapters:
            item = QListWidgetItem(f"{chapter.order}. {plain_title(chapter.title) or chapter.slug}")
            item.setToolTip(item.text())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.itemChanged.connect(lambda _item: self.changed.emit())
        layout.addWidget(self.list)
        row = QHBoxLayout()
        row.addStretch(1)
        self.select_all = Button("Select all", "ghost", compact=True)
        self.select_all.clicked.connect(lambda: self._set_all(True))
        self.select_none = Button("Select none", "ghost", compact=True)
        self.select_none.clicked.connect(lambda: self._set_all(False))
        row.addWidget(self.select_all)
        row.addWidget(self.select_none)
        layout.addLayout(row)

    def _set_all(self, checked: bool) -> None:
        for index in range(self.list.count()):
            self.list.item(index).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def chosen(self) -> list[Chapter]:
        return [chapter for index, chapter in enumerate(self._chapters)
                if self.list.item(index).checkState() == Qt.CheckState.Checked]


class ChapterSheet(ModalSheet):
    """Compile -> "After course, one PDF per chapter…": which chapters."""

    def __init__(self, parent: QWidget | None, deck: Deck) -> None:
        super().__init__(f"Chapters of {deck.name} to compile", parent, width=480)
        self.picker = ChapterPicker(deck.chapters)
        self.add_tab("", self.picker)
        self.add_button("Cancel", role="reject")
        self.compile_button = self.add_button("Compile", kind="primary", role="accept")
        self.picker.changed.connect(lambda: self.compile_button.setEnabled(bool(self.picker.chosen())))
