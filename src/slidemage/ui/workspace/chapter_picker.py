# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which chapters of a deck to compile, one PDF each: a list with a tick per chapter (choose_compile.py)."""
from __future__ import annotations

from collections.abc import Collection, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractScrollArea, QHBoxLayout, QListWidget, QListWidgetItem, QSizePolicy, QVBoxLayout, QWidget

from ...alt_blocks import plain_title
from ...deck_scan import Chapter
from ..kit.tokens import SPACE
from ..kit.widgets import Button


class ChapterPicker(QWidget):
    changed = Signal()

    def __init__(self, chapters: Sequence[Chapter], chosen: Collection[int], name: str,
                 parent: QWidget | None = None) -> None:
        """`chosen`: the order numbers of the ticked chapters; `name`: what the list is for, for screen readers."""
        super().__init__(parent)
        self._chapters = list(chapters)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self.list = QListWidget()
        self.list.setAccessibleName(name)
        # As tall as its chapters: the panel around it scrolls, not the list.
        self.list.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # A long title is cut with an ellipsis (its tooltip has all of it) rather than scrolled sideways.
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumWidth(320)
        for chapter in self._chapters:
            item = QListWidgetItem(f"{chapter.order}. {plain_title(chapter.title) or chapter.slug}")
            item.setToolTip(item.text())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(_state(chapter.order in chosen))
            self.list.addItem(item)
        self.list.itemChanged.connect(lambda _item: self.changed.emit())
        layout.addWidget(self.list)
        row = QHBoxLayout()
        row.addStretch(1)
        self.select_all = Button("Select all", "ghost", compact=True)
        self.select_all.clicked.connect(lambda: self.set_all(True))
        self.select_none = Button("Select none", "ghost", compact=True)
        self.select_none.clicked.connect(lambda: self.set_all(False))
        row.addWidget(self.select_all)
        row.addWidget(self.select_none)
        layout.addLayout(row)

    def set_all(self, checked: bool) -> None:
        """Tick or untick every chapter; `changed` once."""
        self.list.blockSignals(True)
        for index in range(self.list.count()):
            self.list.item(index).setCheckState(_state(checked))
        self.list.blockSignals(False)
        self.changed.emit()

    def chosen(self) -> set[int]:
        return {chapter.order for index, chapter in enumerate(self._chapters)
                if self.list.item(index).checkState() == Qt.CheckState.Checked}


def _state(checked: bool) -> Qt.CheckState:
    return Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
