# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile -> "Choose what to compile…": decks at the left, grouped as in the deck switcher; at the right, for the
deck selected there, a row per version with the whole deck and one PDF per chapter (all chapters or some), and its
transcripts. One dialog for what were three (several versions, one PDF per chapter, several decks).

The choices live in DeckChoice, apart from the widgets; the window makes the jobs of them (compile_actions.py), which
the compile slot orders version by version (compiler.order_jobs)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QListWidget, QListWidgetItem, QScrollArea, QVBoxLayout, QWidget)

from ... import compiler
from ...deck_groups import DEFAULT_GROUPS, DeckGroup
from ...deck_scan import Deck
from ...transcript import STUDENT_VERSIONS
from ..kit import kit_qss as q
from ..kit.tokens import SPACE
from ..kit.widgets import Button, IconButton, ModalSheet, Surface, caption, text_label
from ..text import plural
from .chapter_picker import ChapterPicker
from .menus import VIEW_LABELS, deck_key, deck_sections
from .state import VIEWS

PRESENTER = "presenter"
CHAPTERS = "chapters:"
TRANSCRIPT = "transcript:"
WITHOUT = "without:"            # "without:<kind>:<chapter key>": a chapter left out of the kind's chapter PDFs


def outputs(deck: Deck) -> list[tuple[str, str]]:
    """(kind of compiler.build_jobs, label) of the PDFs the deck can make."""
    views = [(view, VIEW_LABELS[view]) for view in VIEWS] if deck.supports_version else [(VIEWS[0], "PDF")]
    return [*views, (PRESENTER, "Presenter")]


@dataclass
class DeckChoice:
    """What to make of one deck."""
    deck: Deck
    whole: set[str] = field(default_factory=set)                    # kinds made as one PDF of the whole deck
    chapters: dict[str, set[int]] = field(default_factory=dict)     # kind -> the chapters made as a PDF each
    transcripts: set[str] = field(default_factory=set)

    @classmethod
    def remembered(cls, deck: Deck, kinds: Optional[Iterable[str]]) -> "DeckChoice":
        """The choice kinds() gave; a chapter it does not name as left out is in, so a new one is too. The instructor
        PDF where there is none (or nothing of it is left). "chapters" alone, from before v1.4.2, is the after-course
        version."""
        choice = cls(deck)
        kinds = list(kinds or ())
        offered = [kind for kind, _label in outputs(deck)]
        for kind in kinds:
            if kind == "chapters":
                kind = CHAPTERS + ("after-course" if deck.supports_version else VIEWS[0])
            if kind.startswith(TRANSCRIPT):
                if deck.supports_version and kind.removeprefix(TRANSCRIPT) in STUDENT_VERSIONS:
                    choice.transcripts.add(kind.removeprefix(TRANSCRIPT))
            elif kind.startswith(CHAPTERS):
                if deck.has_chapters and kind.removeprefix(CHAPTERS) in offered:
                    kind = kind.removeprefix(CHAPTERS)
                    choice.set_chapters(kind, {order for order, key in choice.chapter_keys().items()
                                               if f"{WITHOUT}{kind}:{key}" not in kinds})
            elif kind in offered:
                choice.whole.add(kind)
        if choice.empty:
            choice.whole.add(VIEWS[0])
        return choice

    def all_chapters(self) -> set[int]:
        return {chapter.order for chapter in self.deck.chapters}

    def chapter_keys(self) -> dict[int, str]:
        """Chapter -> what it is remembered by: its title, which stays when chapters move, and which one of that title
        it is."""
        seen: Counter[str] = Counter()
        keys = {}
        for chapter in self.deck.chapters:
            seen[chapter.title] += 1
            keys[chapter.order] = f"{seen[chapter.title]}:{chapter.title}"
        return keys

    def set_chapters(self, kind: str, orders: set[int]) -> None:
        if orders:
            self.chapters[kind] = set(orders)
        else:
            self.chapters.pop(kind, None)

    @property
    def pdf_count(self) -> int:
        return len(self.whole) + sum(len(orders) for orders in self.chapters.values())

    @property
    def empty(self) -> bool:
        return not self.pdf_count and not self.transcripts

    def kinds(self) -> list[str]:
        """What is remembered for the deck, with the chapters left out rather than those taken."""
        offered = [kind for kind, _label in outputs(self.deck)]
        return ([kind for kind in offered if kind in self.whole]
                + [CHAPTERS + kind for kind in offered if kind in self.chapters]
                + [f"{WITHOUT}{kind}:{key}" for kind in offered if kind in self.chapters
                   for order, key in self.chapter_keys().items() if order not in self.chapters[kind]]
                + [TRANSCRIPT + version for version in STUDENT_VERSIONS if version in self.transcripts])

    def jobs(self) -> list[compiler.CompileJob]:
        jobs = []
        for kind, _label in outputs(self.deck):
            if kind in self.whole:
                jobs += compiler.build_jobs(self.deck, kind)
            if kind in self.chapters:
                jobs += compiler.build_jobs(self.deck, CHAPTERS + kind, chapters=self.chapters[kind])
        return jobs

    def adopt(self, other: "DeckChoice") -> None:
        """Take over the versions of `other`, with every chapter. A deck without versions has one PDF for all of
        them; a deck that can make nothing of it keeps its own choice."""
        def mine(kind: str) -> str:
            return kind if self.deck.supports_version or kind == PRESENTER else VIEWS[0]

        taken = [mine(kind) for kind in other.whole]
        if self.deck.has_chapters:
            taken += [CHAPTERS + mine(kind) for kind in other.chapters]
        if self.deck.supports_version:
            taken += [TRANSCRIPT + version for version in other.transcripts]
        if taken:
            adopted = DeckChoice.remembered(self.deck, taken)
            self.whole, self.chapters, self.transcripts = adopted.whole, adopted.chapters, adopted.transcripts

    def summary(self) -> str:
        parts = [plural(self.pdf_count, "PDF")] if self.pdf_count else []
        return ", ".join(parts + ([plural(len(self.transcripts), "transcript")] if self.transcripts else []))


def no_default_buttons(widget: QWidget) -> None:
    """Enter in a list or on a checkbox presses the sheet's default button, Compile, not the nearest other one."""
    for button in widget.findChildren(Button):
        button.setAutoDefault(False)


class DeckPanel(Surface):
    """The right side: the versions of one deck, changing its DeckChoice."""

    def __init__(self, choice: DeckChoice, changed) -> None:
        super().__init__()
        self.choice = choice
        self._changed = changed
        deck = choice.deck
        self.whole_boxes: dict[str, QCheckBox] = {}
        self.chapter_boxes: dict[str, QCheckBox] = {}
        self.pickers: dict[str, ChapterPicker] = {}
        self.expanders: dict[str, Button] = {}
        self._arrows: dict[str, IconButton] = {}
        self.transcript_boxes: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, SPACE.lg, 0)
        layout.setSpacing(SPACE.lg)
        title = text_label(deck.name, "heading")
        title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(title)
        grid = QGridLayout()
        layout.addLayout(grid)               # first: a button shown before it has a parent would be a window of its own
        grid.setHorizontalSpacing(SPACE.s_2xl)
        grid.setVerticalSpacing(SPACE.md)
        grid.setColumnStretch(2, 1)
        grid.addWidget(caption("Whole deck"), 0, 1)
        if deck.has_chapters:
            grid.addWidget(caption("One PDF per chapter"), 0, 2)
        row = 1
        for kind, label in outputs(deck):
            grid.addWidget(text_label(label), row, 0)
            box = self.whole_boxes[kind] = QCheckBox()
            box.setAccessibleName(f"{label}, whole deck")
            box.setChecked(kind in choice.whole)
            box.toggled.connect(lambda checked, k=kind: self._set_member(choice.whole, k, checked))
            grid.addWidget(box, row, 1)
            if deck.has_chapters:
                grid.addLayout(self._chapter_cell(kind, label), row, 2)
                grid.addWidget(self.pickers[kind], row + 1, 0, 1, 3)
                self._show_chapters(kind)
            row += 2
        if deck.supports_version:
            line = QHBoxLayout()
            line.setSpacing(SPACE.s_2xl)
            line.addWidget(text_label("Transcripts"))
            for version in STUDENT_VERSIONS:
                box = self.transcript_boxes[version] = QCheckBox(VIEW_LABELS[version])
                box.setAccessibleName(f"Transcript, {VIEW_LABELS[version]}")
                box.setChecked(version in choice.transcripts)
                box.toggled.connect(lambda checked, v=version: self._set_member(choice.transcripts, v, checked))
                line.addWidget(box)
            line.addStretch(1)
            layout.addLayout(line)
        self.copy_button = Button("Use these versions for all ticked decks", compact=True)
        self.copy_button.setToolTip("Every ticked deck gets the versions chosen here, with all of its own chapters.")
        layout.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        no_default_buttons(self)

    def _chapter_cell(self, kind: str, label: str) -> QHBoxLayout:
        chosen = self.choice.chapters.get(kind, set())
        cell = QHBoxLayout()
        cell.setSpacing(SPACE.md)
        box = self.chapter_boxes[kind] = QCheckBox()
        box.setAccessibleName(f"{label}, one PDF per chapter")
        box.setChecked(bool(chosen))
        picker = self.pickers[kind] = ChapterPicker(self.choice.deck.chapters, chosen, f"{label}: chapters to compile")
        picker.hide()
        expander = self.expanders[kind] = Button("", "ghost", compact=True)
        arrow = self._arrows[kind] = IconButton("expand_more", "Choose chapters", size=16)
        arrow.setFocusPolicy(Qt.FocusPolicy.NoFocus)                # the button beside it does the same
        for button in (expander, arrow):
            button.clicked.connect(lambda _checked=False, k=kind: self._expand(k, picker.isHidden()))
        box.toggled.connect(lambda checked, k=kind: self._tick_chapters(k, checked))
        picker.changed.connect(lambda k=kind: self._chapters_changed(k))
        cell.addWidget(box)
        cell.addWidget(expander)
        cell.addWidget(arrow)
        cell.addStretch(1)
        return cell

    def _set_member(self, members: set[str], name: str, checked: bool) -> None:
        (members.add if checked else members.discard)(name)
        self._changed(checked)

    def _tick_chapters(self, kind: str, checked: bool) -> None:
        """The per-chapter box: all chapters, with their list open, or none."""
        self._expand(kind, checked)
        self.pickers[kind].set_all(checked)

    def _chapters_changed(self, kind: str) -> None:
        """The box follows the list: unticking the last chapter unticks it, ticking one in the open list ticks it."""
        chosen = self.pickers[kind].chosen()
        added = bool(chosen - self.choice.chapters.get(kind, set()))
        self.choice.set_chapters(kind, chosen)
        box = self.chapter_boxes[kind]
        box.blockSignals(True)
        box.setChecked(bool(chosen))
        box.blockSignals(False)
        self._show_chapters(kind)
        self._changed(added)

    def _expand(self, kind: str, shown: bool) -> None:
        self.pickers[kind].setVisible(shown)
        self._show_chapters(kind)

    def _show_chapters(self, kind: str) -> None:
        total, count = len(self.choice.deck.chapters), len(self.choice.chapters.get(kind, ()))
        opened = not self.pickers[kind].isHidden()
        self.expanders[kind].setText(f"All {plural(total, 'chapter')}" if count == total > 1
                                     else f"{count} of {plural(total, 'chapter')}")
        self._arrows[kind].set_icon("expand_less" if opened else "expand_more")
        for button in (self.expanders[kind], self._arrows[kind]):
            button.setVisible(bool(count) or opened)


class ChooseCompileSheet(ModalSheet):
    def __init__(self, parent: QWidget | None, decks: list[Deck], current: Optional[Deck] = None,
                 groups: Sequence[DeckGroup] = DEFAULT_GROUPS,
                 remembered: Mapping[str, object] | None = None) -> None:
        """`current`: the deck ticked and shown at first; `remembered`: deck name -> DeckChoice.kinds() of the last time."""
        super().__init__("Choose what to compile", parent, width=880)
        kinds = {name: value for name, value in (remembered or {}).items() if isinstance(value, list)}
        self.choices = {deck_key(deck): DeckChoice.remembered(deck, kinds.get(deck.name)) for deck in decks}
        self.ticked: set[str] = {deck_key(current)} & self.choices.keys() if current is not None else set()
        self.panel: Optional[DeckPanel] = None
        body = Surface()
        columns = QHBoxLayout(body)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(SPACE.s_2xl)
        left = QVBoxLayout()
        left.setSpacing(SPACE.sm)
        self.list = QListWidget()
        self.list.setAccessibleName("Decks to compile")
        self.list.setFixedWidth(290)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # A deck in several groups has a row under each; its rows go together, so it is compiled once.
        self.rows: dict[str, list[QListWidgetItem]] = {}
        for heading, group in deck_sections(decks, groups):
            if group and heading:
                item = QListWidgetItem(heading)
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(item)
            for deck in group:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, deck_key(deck))
                item.setToolTip(deck.name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.rows.setdefault(deck_key(deck), []).append(item)
                self.list.addItem(item)
        left.addWidget(self.list, 1)
        bulk = QHBoxLayout()
        bulk.addStretch(1)
        self.select_all = Button("Select all", "ghost", compact=True)
        self.select_all.clicked.connect(lambda: self._tick_all(True))
        self.select_none = Button("Select none", "ghost", compact=True)
        self.select_none.clicked.connect(lambda: self._tick_all(False))
        bulk.addWidget(self.select_all)
        bulk.addWidget(self.select_none)
        left.addLayout(bulk)
        columns.addLayout(left)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setObjectName(q.SURFACE)
        self._scroll.viewport().setObjectName(q.SURFACE)
        self._scroll.setMinimumHeight(420)
        columns.addWidget(self._scroll, 1)
        self.add_tab("", body)
        self.note = caption()
        self.add_footer_note(self.note)
        self.add_button("Cancel", role="reject")
        self.compile_button = self.add_button("Compile", kind="primary", role="accept")
        no_default_buttons(self)
        self.compile_button.setDefault(True)
        self.list.itemChanged.connect(self._item_changed)
        self.list.currentItemChanged.connect(lambda item, _before: self._show(item))
        self._refresh()
        shown = self.rows.get(deck_key(current)) if current is not None else None
        first = shown or next(iter(self.rows.values()), None)
        if first:
            self.list.setCurrentItem(first[0])

    # -- the decks ---------------------------------------------------------------

    def _item_changed(self, item: QListWidgetItem) -> None:
        self.tick(item.data(Qt.ItemDataRole.UserRole), item.checkState() == Qt.CheckState.Checked)
        self.list.setCurrentItem(item)

    def tick(self, key: str, checked: bool) -> None:
        """Tick or untick a deck. One that has nothing chosen gets its instructor PDF."""
        if checked and self.choices[key].empty:
            self.choices[key].whole.add(VIEWS[0])
            if self.panel is not None and self.panel.choice is self.choices[key]:
                self._show_panel(key)
        (self.ticked.add if checked else self.ticked.discard)(key)
        self._refresh()

    def _tick_all(self, checked: bool) -> None:
        for key in self.choices:
            self.tick(key, checked)

    def _show(self, item: Optional[QListWidgetItem]) -> None:
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if key and (self.panel is None or self.panel.choice is not self.choices[key]):
            self._show_panel(key)

    def _show_panel(self, key: str) -> None:
        self.panel = DeckPanel(self.choices[key], self._choice_changed)
        self.panel.copy_button.clicked.connect(self._copy_to_ticked)
        self._scroll.setWidget(self.panel)                           # deletes the one before
        self._refresh()

    # -- the choice --------------------------------------------------------------

    def _choice_changed(self, added: bool) -> None:
        """A tick at the right ticks its deck; with nothing left chosen the deck is unticked."""
        key = deck_key(self.panel.choice.deck)
        if added:
            self.ticked.add(key)
        elif self.panel.choice.empty:
            self.ticked.discard(key)
        self._refresh()

    def _copy_to_ticked(self) -> None:
        for key in self.ticked:
            if self.choices[key] is not self.panel.choice:
                self.choices[key].adopt(self.panel.choice)
        self._refresh()

    def _refresh(self) -> None:
        self.list.blockSignals(True)
        for key, items in self.rows.items():
            on = key in self.ticked
            for item in items:
                item.setText(f"{self.choices[key].deck.name}\n{self.choices[key].summary() if on else 'Not selected'}")
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.list.viewport().update()
        if self.panel is not None:
            shown = deck_key(self.panel.choice.deck)
            self.panel.copy_button.setVisible(shown in self.ticked and len(self.ticked) > 1)
        chosen = self.chosen()
        pdfs, transcripts = sum(c.pdf_count for c in chosen), sum(len(c.transcripts) for c in chosen)
        parts = ([plural(pdfs, "PDF")] if pdfs else []) + ([plural(transcripts, "transcript")] if transcripts else [])
        self.note.setText(f"{plural(len(chosen), 'deck')}: {', '.join(parts)}" if chosen else "Nothing selected")
        self.compile_button.setEnabled(bool(chosen))

    def chosen(self) -> list[DeckChoice]:
        """The ticked decks' choices, in the order of the list."""
        return [self.choices[key] for key in self.rows if key in self.ticked]
