# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Archived decks window (Deck > Archived decks…): every archived deck with its archive date, slides, their
versions and its snapshots, and what can be done with it. The sheet only says what was chosen (`action`, `deck`);
deck_actions.show_archived_decks does it. What needs git or many files is read off the GUI thread."""
from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QScrollArea, QVBoxLayout

from ... import archive, archived_decks, deck_snapshot, open_path, slide_language
from ...deck_groups import DEFAULT_GROUPS, DeckGroup
from ...deck_scan import Deck
from ...project import ProjectContext
from .. import background
from ..kit import kit_qss as q
from ..kit.flow import FlowLayout
from ..kit.tokens import SPACE
from ..kit.widgets import Button, ModalSheet, RowButton, Surface, ToggleChip, caption, text_label

OPEN, UNARCHIVE, SNAPSHOT = "open", "unarchive", "snapshot"
KEEP = "keep"           # keep the slide versions of every deck that has no list yet: about no single deck
SNAPSHOTS_SHOWN = 5


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


class ArchivedDecksSheet(ModalSheet):
    def __init__(self, parent, project: ProjectContext, decks: list[Deck], selected: Optional[Path] = None,
                 groups: Sequence[DeckGroup] = DEFAULT_GROUPS, tags_off: Collection[str] = ()) -> None:
        """`decks`: the archived ones. `selected`: the file of the deck to show first. `groups`: the project's, which
        name the tags of the filter. `tags_off`: the tags switched off in it (`tags_off` afterwards); all are on
        otherwise (user, 2026-12-21)."""
        super().__init__("Archived decks", parent, width=900)
        self.action: Optional[str] = None
        self.deck: Optional[Deck] = None
        self._project = project
        self._decks = decks
        self._dates = {deck.path: archived_decks.recorded_date(deck) for deck in decks}
        self._snapshots: Optional[dict[str, list]] = None       # by deck name; None: not read yet
        self._snapshots_problem = ""
        self._slides: dict[Path, list | str] = {}               # what was read, or why it could not be
        self._loading: dict[Path, background.Handle] = {}

        body = Surface()
        page = QVBoxLayout(body)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(SPACE.xl)
        page.addWidget(self._build_filter(archived_decks.tags_in_use(decks, groups), tags_off))
        page.addWidget(self._build_keep_row(len(archive.unlocked_decks(decks))))
        columns = QHBoxLayout()
        page.addLayout(columns, 1)
        columns.setSpacing(2 * SPACE.xl)
        columns.addWidget(self._build_list(), 2)
        self.details = Surface()
        self._build_details(self.details)
        keep = self.details.sizePolicy()
        keep.setRetainSizeWhenHidden(True)      # the window does not jump when no tag is on
        self.details.setSizePolicy(keep)
        columns.addWidget(self.details, 3)
        self.add_tab("", body)
        self.add_button("Close", role="reject")
        self.unarchive_button = self.add_button("Unarchive…")
        self.snapshot_button = self.add_button("Create snapshot…")
        self.open_button = self.add_button("Open deck", kind="primary")
        self.open_button.setDefault(True)
        for button, action in ((self.unarchive_button, UNARCHIVE), (self.snapshot_button, SNAPSHOT), (self.open_button, OPEN)):
            button.clicked.connect(lambda _checked=False, action=action: self._choose(action))
        self._facts = background.run_in_background(
            lambda: (archived_decks.archive_dates(project, decks),
                     deck_snapshot.find_snapshots([deck.name for deck in decks], root=project.root)),
            self._facts_read, parent=self)
        self.finished.connect(self._stop)
        self.deck = next((deck for deck in decks if deck.path == selected), None)
        self._apply_filter()

    def _build_keep_row(self, count: int) -> Surface:
        """The way to keep the versions of decks archived before SlideMage recorded them, while there are any."""
        self.keep_row = Surface()
        layout = QHBoxLayout(self.keep_row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)
        self.keep_note = caption(f"{_count(count, 'deck')} still {'changes' if count == 1 else 'change'} when you edit "
                                 f"{'its' if count == 1 else 'their'} slides.")
        self.keep_button = Button("Keep slide versions…", compact=True)
        self.keep_button.clicked.connect(self._choose_keep)
        layout.addWidget(self.keep_note, 1)
        layout.addWidget(self.keep_button)
        self.keep_row.setVisible(count > 0)
        return self.keep_row

    # -- the filter ----------------------------------------------------------------

    def _build_filter(self, tags: list[tuple[str, str, int]], off: Collection[str]) -> Surface:
        """A chip per tag the decks have; hidden when there is only one kind, which would filter nothing."""
        self.filter_row = Surface()
        layout = QHBoxLayout(self.filter_row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)
        box = Surface()
        flow = FlowLayout(box)
        self.chips: dict[str, ToggleChip] = {}
        for tag, name, count in tags:
            chip = ToggleChip(f"{name} ({count})", "info")
            chip.setChecked(tag not in off or len(tags) < 2)
            chip.toggled.connect(self._apply_filter)
            self.chips[tag] = chip
            flow.addWidget(chip)
        layout.addWidget(box, 1)
        self.all_tags = Button("Select all", "ghost", compact=True)
        self.no_tags = Button("Select none", "ghost", compact=True)
        for button, on in ((self.all_tags, True), (self.no_tags, False)):
            button.clicked.connect(lambda _checked=False, on=on: self._set_tags(on))
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        self.filter_row.setVisible(len(tags) > 1)
        return self.filter_row

    @property
    def tags_off(self) -> set[str]:
        return {tag for tag, chip in self.chips.items() if not chip.isChecked()}

    def _set_tags(self, on: bool) -> None:
        for chip in self.chips.values():
            chip.blockSignals(True)
            chip.setChecked(on)
            chip.blockSignals(False)
        self._apply_filter()

    def _apply_filter(self, *_args) -> None:
        """Show the decks with at least one of the tags that are on; the deck in the details stays while it is one."""
        off = self.tags_off
        shown = [deck for deck in self._decks if not off.issuperset(archived_decks.tags_of(deck))]
        for deck in self._decks:
            self.rows[deck.path].setVisible(deck in shown)
        self.nothing_label.setVisible(not shown)
        self.details.setVisible(bool(shown))
        for button in (self.unarchive_button, self.snapshot_button, self.open_button):
            button.setEnabled(bool(shown))
        if not shown:
            self.deck = None
        elif self.deck in shown:
            self.select(self.deck)
        else:
            self.select(shown[0])

    # -- the two columns ---------------------------------------------------------

    def _build_list(self) -> QScrollArea:
        rows = Surface()
        layout = QVBoxLayout(rows)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self.rows: dict[Path, RowButton] = {}
        for deck in self._decks:
            row = RowButton(None, deck.name, self._row_text(deck), selectable=True, elide_title=True)
            row.clicked.connect(lambda deck=deck: self.select(deck))
            self.rows[deck.path] = row
            layout.addWidget(row)
        self.nothing_label = caption("No deck has a tag that is switched on.")
        layout.addWidget(self.nothing_label)
        layout.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setObjectName(q.SURFACE)
        area.viewport().setObjectName(q.SURFACE)
        area.setWidget(rows)
        area.setMinimumHeight(420)
        return area

    def _build_details(self, box: Surface) -> None:
        details = QVBoxLayout(box)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(SPACE.md)
        self.name_label = text_label("", "heading")
        self.name_label.setWordWrap(True)
        self.facts_label = caption()
        self.slide_list = QListWidget()
        self.slide_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.slide_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)      # long titles end in "…"
        self.slides_note = caption()
        self.snapshots_label = caption()
        self.folder_button = Button("Open folder", compact=True)
        self.folder_button.clicked.connect(
            lambda: open_path.open_in_default_app(deck_snapshot.snapshots_dir(self._project.root)))
        head = QHBoxLayout()
        head.addWidget(text_label("Snapshots", "heading"), 1)
        head.addWidget(self.folder_button)
        details.addWidget(self.name_label)
        details.addWidget(self.facts_label)
        details.addWidget(text_label("Slides and their versions", "heading"))
        details.addWidget(self.slide_list, 1)
        details.addWidget(self.slides_note)
        details.addLayout(head)
        details.addWidget(self.snapshots_label)

    # -- what it shows -------------------------------------------------------------

    def _row_text(self, deck: Deck) -> str:
        known = self._dates[deck.path]
        return f"Archived {known.text}" if known else "Archived earlier"

    def select(self, deck: Deck) -> None:
        self.deck = deck
        for path, row in self.rows.items():
            row.set_selected(path == deck.path)
        if deck.path not in self._slides and deck.path not in self._loading:
            self._loading[deck.path] = background.run_in_background(
                lambda: archived_decks.listed_slides(self._project, deck),
                lambda slides, error: self._slides_read(deck, slides, error), parent=self)
        self._refresh()

    def _refresh(self) -> None:
        deck = self.deck
        if deck is None:
            return
        self.name_label.setText(deck.name)
        self.facts_label.setText(f"{self._row_text(deck)} · {_count(archived_decks.slide_count(deck), 'slide')}")
        self._show_slides(self._slides.get(deck.path))
        self._show_snapshots(None if self._snapshots is None else self._snapshots.get(deck.name, []))

    def _show_slides(self, slides: list | str | None) -> None:
        self.slide_list.clear()
        if not isinstance(slides, list):
            self.slides_note.setText(slides or "Reading the slides…")
        else:
            self.slide_list.addItems([f"{slide.version_text} · {slide_language.bare_id(slide.id_slug)} · {slide.title}"
                                      for slide in slides])
            for index, slide in enumerate(slides):
                self.slide_list.item(index).setToolTip(slide.title)
            following = sum(slide.version is None for slide in slides)
            self.slides_note.setText("" if not following else
                                     f"{_count(following, 'slide')} marked “latest” still {'changes' if following == 1 else 'change'} "
                                     "when you edit the slide.")
        self.slides_note.setVisible(bool(self.slides_note.text()))

    def _show_snapshots(self, snapshots: Optional[list]) -> None:
        self.folder_button.setVisible(bool(snapshots))
        if snapshots is None:
            self.snapshots_label.setText("Looking for snapshots…")
        elif not snapshots:
            self.snapshots_label.setText(self._snapshots_problem or "None. A snapshot also keeps the images, the theme and the macros.")
        else:
            newest = snapshots[::-1]
            lines = [f"{snap.created[:16].replace('T', ' ') or 'Unknown date'} · {'.zip file' if snap.is_zip else 'folder'} · "
                     f"{deck_snapshot.format_size(snap.size)}" for snap in newest[:SNAPSHOTS_SHOWN]]
            if len(newest) > SNAPSHOTS_SHOWN:
                lines.append(f"and {len(newest) - SNAPSHOTS_SHOWN} more")
            self.snapshots_label.setText("\n".join(lines))

    # -- what is read in the background ----------------------------------------------

    def _facts_read(self, result, error) -> None:
        dates, snapshots = result if error is None else ({}, [])
        self._dates.update(dates)
        self._snapshots = {}
        for snap in snapshots:
            self._snapshots.setdefault(snap.deck_name, []).append(snap)
        for deck in self._decks:
            self.rows[deck.path].sub.setText(self._row_text(deck))
        self._snapshots_problem = "" if error is None else f"The snapshots could not be read: {error}"
        self._refresh()

    def _slides_read(self, deck: Deck, slides, error) -> None:
        self._loading.pop(deck.path, None)
        self._slides[deck.path] = slides if error is None else f"The slides could not be read: {error}"
        if deck is self.deck:
            self._refresh()

    def _stop(self) -> None:
        for handle in (self._facts, *self._loading.values()):
            handle.stop()

    def _choose_keep(self) -> None:
        self.action = KEEP
        self.accept()

    def _choose(self, action: str) -> None:
        if self.deck is not None:
            self.action = action
            self.accept()
