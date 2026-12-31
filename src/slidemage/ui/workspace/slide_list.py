# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The slide list, the workspace's left column (UI_REDESIGN_PLAN.md, step 4).

It replaces the old deck editor tab: sections that collapse and rename inline,
a row per slide with its status, and every edit of the deck file -- adding,
removing, moving, changing how a slide is called -- as a click, a key, a drop or
an entry of the right-click menu. All of them go through `deck_editor`; this
widget only decides which function to call, and the window's
`after_deck_edit()` rescans the decks, after which `rebuild()` redraws the
list. The rows come from `deck_outline` (what is shown), the painting and the
drag and drop from `slide_tree`.

Edits can be undone (Ctrl+Z, or the toast's Undo): each keeps the deck text
from before it, a few of them per deck.
"""
from __future__ import annotations

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import time
from typing import Callable, Optional
import weakref

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QStackedWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import timing
from ... import ai_review, deck_editor, deck_language, deck_outline, deck_scan, preview_thumbnails, reveal_steps, slide_language, topic_blocks
from ... import slide_add, slide_protection
from ...deck_editor import BASE_MACROS, DeckUndo, StaleFileError, VERSIONED_MACROS, content_view
from ...deck_outline import SectionRow, SlideRow
from ...deck_scan import Chapter, Deck
from ...fileio import PartialWriteError, read_text_exact, text_sha256, write_texts
from .. import layout_settings
from ..dialogs.remove_section import ALL_SECTIONS, HEADING, WITH_SLIDES, RemoveSectionSheet, ask_remove_emptied
from ..kit.tokens import SPACE
from ..kit import kit_qss as q
from ..kit.theme import ThemeManager
from ..kit.widgets import Button, IconButton, PopoverMenu, Toast, enable_clear_button
from .menus import VIEW_LABELS, add_commands
from .slide_tree import BlockRow, SlideTree, tooltip_text
from .state import VIEWS, DeckWork, WorkspaceState

UNDO_LIMIT = 20
BLOCK_MOVE_REFUSED = "Moving a slide out of a topic block is refused. Unlink the block first."


WIDTH = 280   # the default width of the column
MIN_WIDTH = 240
MAX_WIDTH = 520
WIDTH_SETTING = "left_column_width"
# QAbstractItemView.DropIndicatorPosition: where in a row a drop landed.
ON_ITEM, ABOVE_ITEM, BELOW_ITEM = 0, 1, 2

VARIANT_TITLES = {
    "slide": "Live (follows the current version)",
    "slidefinal": "Final overlay state",
    "omitslide": "Instructor only",
    "conditionalslide": "Only in some views",
    "slidestep": "Only some reveal steps…",
}
# Their hover texts.
VARIANT_TIPS = {
    "slide": "Show the slide's current file; it follows every change",
    "slidefinal": "Show only the final state of the slide's reveal steps",
    "omitslide": "Show the slide in the instructor deck only",
    "conditionalslide": "Show the slide only in the versions you choose",
    "slidestep": "Show only the reveal steps you list, e.g. step 1 here and the rest further on",
}


def _and_sections(chapters: list[Chapter]) -> str:
    """What a removal's summary says about the sections that went along."""
    if not chapters:
        return ""
    return f" and the section{'s' if len(chapters) > 1 else ''} {', '.join(c.title for c in chapters)}"


def remembered_width() -> int:
    """The width the user dragged the column to, within its limits (WIDTH if never)."""
    value = layout_settings.get(WIDTH_SETTING)
    return min(max(value, MIN_WIDTH), MAX_WIDTH) if isinstance(value, int) else WIDTH


class SlideList(QWidget):
    _thumbnails_finished = Signal(object)
    back_requested = Signal()       # the placeholder's button: show the working tab again
    open_in_requested = Signal(object)     # the placeholder's "Open in <deck>": the Deck to open for the tab on show

    def __init__(self, app, state: WorkspaceState, theme: ThemeManager, toast: Toast) -> None:
        """`app` is the window: it rescans after an edit (`after_deck_edit`), opens the
        add-slide dialog, the source editor, the preview and the image descriptions, and
        owns the command registry that the context menus show (actions.py)."""
        super().__init__()
        self.app = app
        self.state = state
        self.toast = toast
        self._outline: list[SectionRow] = []
        self._resolved: Optional[deck_outline.Outline] = None   # what `_outline` was resolved from (state.outline)
        self._deck_path: Optional[Path] = None
        self._returning: Optional[DeckWork] = None     # show_deck(): the deck's work the next rebuild restores
        self._offered_undo: DeckUndo | None = None
        self._undo: list[tuple[Path, DeckUndo]] = []   # oldest first
        self.blocks: dict[Path, str] = {}   # block file -> title, for the block rows shown
        self._block_work = None
        self.setMinimumWidth(MIN_WIDTH)
        self.setMaximumWidth(MAX_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self.find = QLineEdit()
        self.find.setObjectName(q.SLIDES_FIND)
        self.find.setPlaceholderText("Search deck (slide ID or title)")
        enable_clear_button(self.find)            # the "x" on the right that empties the box
        self.find.textChanged.connect(self._on_find_changed)
        self.find.returnPressed.connect(self._go_to_first_match)
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.find)
        escape.setContext(Qt.ShortcutContext.WidgetShortcut)
        escape.activated.connect(self.find.clear)
        layout.addWidget(self.find)

        self.review_filter = Button("Not reviewed", "secondary", compact=True)
        self.review_filter.setCheckable(True)
        self.review_filter.setToolTip("Show only slides changed by Claude that still need your review "
                                      "(highlighted while on; click again to show every slide)")
        self.review_filter.toggled.connect(self._apply_filter)
        self.update_filter = Button("Not updated", "secondary", compact=True)
        self.update_filter.setCheckable(True)
        self.update_filter.setToolTip("Show only slides edited since their last version: they still need Overwrite, Patch, "
                                      "Minor or Major (highlighted while on; click again to show every slide)")
        self.update_filter.toggled.connect(self._apply_filter)
        self.filter_bar = self._button_row("Filter:", self.review_filter, self.update_filter)
        layout.addWidget(self.filter_bar)

        self.expand_all = Button("Expand all", "secondary", compact=True)
        self.expand_all.setToolTip("Unfold every section")
        self.expand_all.clicked.connect(lambda: self.tree.set_all_collapsed(False))
        self.collapse_all = Button("Collapse all", "secondary", compact=True)
        self.collapse_all.setToolTip("Reduce every section to its heading")
        self.collapse_all.clicked.connect(lambda: self.tree.set_all_collapsed(True))
        self.section_bar = self._button_row("Sections:", self.expand_all, self.collapse_all)
        layout.addWidget(self.section_bar)

        self.note = QLabel()
        self.note.setObjectName(q.SLIDES_NOTE)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.add_first = Button("Add first slide", "secondary", compact=True)
        self.add_first.clicked.connect(lambda: self.add_slide())
        layout.addWidget(self.add_first)

        self.tree = SlideTree(theme, state)
        self.tree.currentItemChanged.connect(self._on_current_changed)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemDoubleClicked.connect(lambda item, _col: self._open_item(item))
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.tree.command.connect(self._on_command)
        self.tree.moved.connect(self._on_moved, Qt.ConnectionType.QueuedConnection)
        self.tree.delegate.renamed.connect(self._rename_section)
        self.tree.delegate.reviewed.connect(
            lambda row: self.mark_reviewed([self.app.project.slides_dir / row.call.source_filename]))
        self.tree.block_menu.connect(self._block_menu)
        self.placeholder = self._build_placeholder()
        self.stack = QStackedWidget()           # the list, or the placeholder of a tab with no deck (tab-contexts.md section 5)
        self.stack.addWidget(self.tree)
        self.stack.addWidget(self.placeholder)
        layout.addWidget(self.stack, 1)

        self.bulk_bar = self._build_bulk_bar()
        layout.addWidget(self.bulk_bar)

        undo = QShortcut(QKeySequence.StandardKey.Undo, self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo)
        toast.action_triggered.connect(lambda key: self.undo(offered=True) if key == "undo" else None)

        self._thumbnail_paths = set()
        self._thumbnail_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='list-thumbnails')
        self._thumbnail_ticket = 0
        self._thumbnail_future = None
        self._thumbnail_pending_paths = None
        self._thumbnail_full_requested = False
        self._background_thumbnails = True
        self._thumbnail_metrics = {}
        self._thumbnail_gui_latency = 0.0
        self._thumbnails_finished.connect(self._on_thumbnails_finished)
        self.destroyed.connect(lambda *_: self._thumbnail_executor.shutdown(wait=False, cancel_futures=True))
        self._thumbnail_timer = QTimer(self)
        self._thumbnail_timer.setSingleShot(True)
        self._thumbnail_timer.setInterval(0)
        self._thumbnail_timer.timeout.connect(self._refresh_preview_rows)

        state.deck_changed.connect(lambda _deck: self.rebuild())
        state.view_changed.connect(lambda _view: self.rebuild())
        state.language_changed.connect(lambda _language: self.rebuild())
        state.languages_changed.connect(lambda _codes: self.rebuild())
        state.focused_slide_changed.connect(self._on_state_focus)
        self.rebuild()

    @staticmethod
    def _button_row(text: str, *buttons: Button) -> QWidget:
        """The label `text` and its buttons, which share the rest of the width."""
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACE.sm)
        label = QLabel(text)
        label.setObjectName(q.LABEL_SECONDARY)
        row.addWidget(label)
        for button in buttons:
            row.addWidget(button, 1)
        return bar

    def _build_placeholder(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(SPACE.md, SPACE.lg, SPACE.md, SPACE.md)
        column.setSpacing(SPACE.md)
        self.placeholder_text = QLabel()
        self.placeholder_text.setObjectName(q.SLIDES_NOTE)
        self.placeholder_text.setWordWrap(True)
        column.addWidget(self.placeholder_text)
        self.placeholder_decks = QVBoxLayout()          # one "Open in <deck>" button per deck that uses the slide
        self.placeholder_decks.setSpacing(SPACE.sm)
        column.addLayout(self.placeholder_decks)
        self.placeholder_deck_buttons: list[Button] = []
        self.placeholder_note = QLabel()
        self.placeholder_note.setObjectName(q.SLIDES_NOTE)
        self.placeholder_note.setWordWrap(True)
        column.addWidget(self.placeholder_note)
        self.placeholder_back = Button("", "secondary", compact=True)
        self.placeholder_back.clicked.connect(self.back_requested.emit)
        column.addWidget(self.placeholder_back)
        column.addStretch(1)
        return page

    def show_placeholder(self, text: Optional[str], back: str = "", decks: tuple = (), note: str = "") -> None:
        """Show `text` in place of the slide list (the tab on show has no deck), with a button `back` that asks for the
        working tab; None shows the list again. `decks` are the decks that use the tab's slide: each gets a button
        "Open in <deck>" that asks for it (`open_in_requested`); `note` is a line under them. The column keeps its
        width and its header, which is disabled."""
        shown = text is not None
        if shown:
            self.placeholder_text.setText(text)
            for button in self.placeholder_deck_buttons:
                self.placeholder_decks.removeWidget(button)
                button.deleteLater()
            self.placeholder_deck_buttons = []
            for deck in decks:
                label = f"Open in {deck.name}" + (" (archived)" if getattr(deck, "archived", False) else "")
                button = Button(label, "secondary", compact=True)
                button.setToolTip(f"Open {deck.name} and show this slide as that deck calls it")
                button.clicked.connect(lambda _checked=False, d=deck: self.open_in_requested.emit(d))
                self.placeholder_decks.addWidget(button)
                self.placeholder_deck_buttons.append(button)
            self.placeholder_note.setText(note)
            self.placeholder_note.setVisible(bool(note))
            self.placeholder_back.setText(back)
            self.placeholder_back.setVisible(bool(back))
        self.stack.setCurrentWidget(self.placeholder if shown else self.tree)
        for part in (self.find, self.filter_bar, self.section_bar, self.add_first, self.bulk_bar):
            part.setEnabled(not shown)

    def _build_bulk_bar(self) -> QWidget:
        bar = QWidget()
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(0, SPACE.xs, 0, 0)
        outer.setSpacing(SPACE.sm)
        top = QHBoxLayout()
        self.bulk_label = QLabel()
        self.bulk_label.setObjectName(q.SLIDES_BULK_LABEL)
        select_all = Button("Select all", "ghost")
        select_all.clicked.connect(self._select_all)
        clear = IconButton("close", "Clear the selection")
        clear.clicked.connect(self.tree.clearSelection)
        top.addWidget(self.bulk_label, 1)
        top.addWidget(select_all)
        top.addWidget(clear)
        outer.addLayout(top)
        buttons = QHBoxLayout()
        self.bulk_visibility_button = Button("", "primary")
        self.bulk_visibility_button.clicked.connect(self._bulk_toggle_visibility)
        more = Button("More ▾", "secondary")
        more.clicked.connect(lambda: self._popup(self._bulk_menu(), more))
        remove = IconButton("delete_outline", "Remove from the deck")
        remove.clicked.connect(lambda: self._remove(self.tree.selected_rows()))
        buttons.addWidget(self.bulk_visibility_button, 1)
        buttons.addWidget(more)
        buttons.addWidget(remove)
        outer.addLayout(buttons)
        bar.hide()
        return bar

    # -- content -----------------------------------------------------------------

    @property
    def deck(self) -> Optional[Deck]:
        """The deck whose slides are listed (a test deck has none of its own)."""
        deck = self.state.deck
        return None if deck is None or deck.is_test_deck else deck

    def _thumbnail_source(self, path):
        center = getattr(self.app, 'center', None)
        source = getattr(center, 'source', None)
        reader = getattr(source, 'buffer', None)
        return reader(path) if reader is not None else None        # the open buffer's whole text, or None

    def _preview_images(self, outline, *, paths=None):
        renderer = getattr(getattr(self.app, "background", None), "renderer", None)
        return preview_thumbnails.for_outline(
            self.app.project, self.deck, outline, self.state.view, self.state.language,
            read_source=self._thumbnail_source, paths=paths,
            resolver=renderer.resolver if renderer is not None else None)

    def _queue_preview_images(self, outline, *, paths=None):
        deck = self.deck
        if deck is None:
            return
        timing.caller("thumbnails.queue", paths="all" if paths is None else len(paths),
                      running=self._thumbnail_future is not None)
        if self._thumbnail_full_requested:
            paths = None
        if self._thumbnail_future is not None:
            previous = self._thumbnail_pending_paths
            paths = None if previous is None or paths is None else set(previous) | set(paths)
        if self._thumbnail_future is not None:
            self._thumbnail_future.cancel()
        self._thumbnail_ticket += 1
        ticket = self._thumbnail_ticket
        dispatched = time.perf_counter()
        QTimer.singleShot(0, lambda: setattr(self, '_thumbnail_gui_latency',
                                             time.perf_counter() - dispatched))
        ctx, view, language = self.app.project, self.state.view, self.state.language
        selected_paths = None if paths is None else frozenset(path.resolve() for path in paths)
        renderer = getattr(getattr(self.app, "background", None), "renderer", None)
        self._thumbnail_pending_paths = selected_paths
        self._thumbnail_full_requested = False
        buffers = {}
        for section in outline:
            for row in section.rows:
                path = ctx.slides_dir / row.call.source_filename
                if selected_paths is None or path.resolve() in selected_paths:
                    buffers[path.resolve()] = self._thumbnail_source(path)
        outline = tuple(outline)

        def work():
            from ... import render_evidence
            validation = render_evidence.ValidationPass()
            revisions = {}
            started = time.perf_counter()
            with timing.span("thumbnails.for_outline", rows=sum(len(s.rows) for s in outline)):
                updated = preview_thumbnails.for_outline(
                    ctx, deck, outline, view, language, read_source=lambda path: buffers.get(path.resolve()),
                    paths=selected_paths, validation=validation, revision_sink=revisions,
                    resolver=renderer.resolver if renderer is not None else None)
            metrics = {'validation_seconds': time.perf_counter() - started,
                       'dependency_hash_seconds': validation.dependency_seconds,
                       'configuration_seconds': validation.configuration_seconds,
                       'hashed_bytes': validation.hashed_bytes}
            return updated, metrics, revisions

        future = self._thumbnail_executor.submit(work)
        self._thumbnail_future = future
        owner = weakref.ref(self)

        def done(result):
            widget = owner()
            if widget is None:
                return
            try:
                value = result.result()
            except Exception as exc:  # noqa: BLE001 -- keep existing rows on lookup failure
                value = (None, {'error': str(exc)}, {})
            try:
                widget._thumbnails_finished.emit((ticket, deck.path, view, language,
                                                   selected_paths, buffers, value))
            except (RuntimeError, TypeError):    # the list is being deleted (PySide says TypeError then)
                pass

        future.add_done_callback(done)

    def _on_thumbnails_finished(self, payload):
        ticket, path, view, language, paths, buffers, (outline, metrics, revisions) = payload
        if ticket != self._thumbnail_ticket or self.deck is None or self.deck.path != path or (
                self.state.view, self.state.language) != (view, language):
            return
        self._thumbnail_future = None
        self._thumbnail_pending_paths = None
        if any(self._thumbnail_source(source) != text for source, text in buffers.items()):
            self._queue_preview_images(self._outline, paths=paths)
            return
        for source, content_hash in revisions.items():
            try:
                text = self._thumbnail_source(source)
                current = text if text is not None else source.read_text(encoding='utf-8')
                if text_sha256(current) != content_hash:
                    self._queue_preview_images(self._outline, paths=paths)
                    return
            except OSError:
                self._queue_preview_images(self._outline, paths=paths)
                return
        if outline is None:
            return
        self._thumbnail_metrics = metrics
        self._thumbnail_metrics['gui_event_latency_seconds'] = self._thumbnail_gui_latency
        publishing = time.perf_counter()
        timing.event(self.app.project.root, "thumbnails.published", **{k: round(v, 3) if isinstance(v, float) else v
                                                                      for k, v in metrics.items()})
        with timing.span("thumbnails.apply_rows"):
            self._apply_preview_rows(outline, paths=paths)
        self._thumbnail_metrics['publication_seconds'] = time.perf_counter() - publishing

    def preview_source_changed(self, path: Path) -> None:
        """Refresh affected thumbnails without rebuilding the slide tree."""
        timing.caller("thumbnails.source_changed", file=path.name)
        if self.deck is not None:
            if not self._thumbnail_full_requested:
                self._thumbnail_paths.add(path)
            self._thumbnail_ticket += 1  # reject a validation already queued to the GUI
            if self._thumbnail_future is not None and self._thumbnail_pending_paths is None:
                self._thumbnail_full_requested = True
                self._thumbnail_paths.clear()  # an unfinished full pass still needs every row
            elif self._thumbnail_pending_paths is not None:
                self._thumbnail_paths.update(self._thumbnail_pending_paths)
            if self._thumbnail_future is not None:
                self._thumbnail_future.cancel()
            self._thumbnail_future = None
            self._thumbnail_timer.start()

    def _refresh_all_preview_rows(self) -> None:
        self._thumbnail_full_requested = True
        self._thumbnail_paths.clear()
        self._thumbnail_timer.stop()
        self._refresh_preview_rows()

    def _refresh_preview_rows(self) -> None:
        self._thumbnail_timer.stop()
        if self.deck is None:
            return
        paths = None if self._thumbnail_full_requested else set(self._thumbnail_paths) or None
        self._thumbnail_paths.clear()
        if self._background_thumbnails:
            self._queue_preview_images(self._outline, paths=paths)
            return
        self._thumbnail_full_requested = False
        self._apply_preview_rows(self._preview_images(self._outline, paths=paths), paths=paths)

    def _apply_preview_rows(self, outline, *, paths=None):
        if paths is None:
            self._set_outline(list(outline))
        else:
            affected = {path.resolve() for path in paths}
            candidates = {row.key: row for section in outline for row in section.rows}
            self._set_outline([replace(section, rows=[
                candidates.get(row.key, row) if
                (self.app.project.slides_dir / row.call.source_filename).resolve() in affected else row
                for row in section.rows]) for section in self._outline])
        rows = {row.key: row for section in self._outline for row in section.rows}
        affected = None if paths is None else {path.resolve() for path in paths}
        forgotten = set()
        for head in self.tree.section_items():
            section = self.tree.data_of(head)
            updated = next((candidate for candidate in self._outline if candidate.chapter == section.chapter), None)
            if updated is not None and (affected is None or any(
                    (self.app.project.slides_dir / row.call.source_filename).resolve() in affected
                    for row in updated.rows)):
                head.setData(0, Qt.ItemDataRole.UserRole, updated)
        for item in self.tree.slide_items():
            row = rows.get(self.tree.data_of(item).key)
            if row is not None and (affected is None or
                                    (self.app.project.slides_dir / row.call.source_filename).resolve() in affected):
                old = self.tree.data_of(item)
                if old.thumbnail is not None:
                    forgotten.add(old.thumbnail)
                if row.thumbnail is not None:
                    forgotten.add(row.thumbnail)
                item.setData(0, Qt.ItemDataRole.UserRole, row)
                item.setToolTip(0, tooltip_text(row, VIEW_LABELS[self.state.view], self.state.language))
                self.tree.viewport().update(self.tree.visualItemRect(item))
        self.tree.delegate.forget_pixmaps(forgotten)

    def _set_outline(self, sections: list[SectionRow]) -> None:
        """Show `sections` (the rows with a thumbnail or preview state patched). The workspace's resolved outline
        follows them, unless a write has dropped it since the last rebuild: patching rows revalidates nothing."""
        self._outline = sections
        if self._resolved is not None:
            self._resolved = self._resolved.with_sections(sections)
            if self.state.outline is not None:
                self.state.outline = self._resolved

    def work(self) -> Optional[DeckWork]:
        """The deck on show as the user has it: the state's snapshot with this list's scroll, closed sections and Find
        text (tab-contexts.md section 2). None without a deck."""
        work = self.state.snapshot()
        if work is None:
            return None
        return replace(work, list_scroll=self.tree.verticalScrollBar().value(),
                       collapsed=tuple(sorted(self.tree.collapsed)), list_filter=self.find.text())

    def show_deck(self, deck: Deck, work: Optional[DeckWork] = None) -> bool:
        """Open `deck`; with `work` (what `work()` gave when it was left) it comes back as it was: focus, selection, view,
        language, scroll, closed sections and Find text, the resolved outline used while it is still valid. Whether it
        was a switch."""
        self._returning = work
        try:
            return self.state.set_deck(deck, work)
        finally:
            self._returning = None

    def apply_work(self, work: DeckWork) -> None:
        """Put the deck on show back as `work` says (restore at start): closed sections and Find text, the focused slide when
        it is still a row, and the scroll."""
        self.tree.collapsed.clear()
        self.tree.collapsed.update(work.collapsed)
        self._restore_find(work.list_filter)
        self.rebuild(preserve_focus=True)
        if work.focused_slide is not None and any(self.tree.data_of(i).matches(work.focused_slide) for i in self.tree.slide_items()):
            self.state.set_focused_slide(work.focused_slide, occurrence_key=work.focused_occurrence)
        self.tree.verticalScrollBar().setValue(work.list_scroll)

    def _restore_find(self, text: str) -> None:
        """Put back the Find text of a deck without filtering the rows yet (the rebuild does). The box's signals stay on:
        Qt shows and hides the "x" in it by textChanged."""
        self.find.textChanged.disconnect(self._on_find_changed)
        try:
            self.find.setText(text)
        finally:
            self.find.textChanged.connect(self._on_find_changed)

    def commit_editors(self) -> None:
        """Finish an inline edit under way (a section's name) now, so it is made in the deck it was typed in."""
        for editor in self.tree.viewport().findChildren(QLineEdit):
            self.tree.commitData(editor)
            self.tree.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    @slide_language.shared_links()
    def rebuild(self, *, preserve_focus: bool = False) -> None:
        """Redraw from the deck as it is now; keeps the selection and the focus
        (by what a call is, so an edit elsewhere leaves them), and the scroll position."""
        deck = self.deck
        timing.caller("slide_list.rebuild", preserve_focus=preserve_focus)
        self._thumbnail_ticket += 1
        if self._thumbnail_future is not None:
            self._thumbnail_future.cancel()
        self._thumbnail_future = None
        self._thumbnail_pending_paths = None
        self._thumbnail_full_requested = False
        path = deck.path if deck else None
        same_deck = path == self._deck_path
        previous_rows = {row.key: row for row in self.rows()} if (
            same_deck and self._resolved is not None
            and (self._resolved.view, self._resolved.language) == (self.state.view, self.state.language)
        ) else {}
        selected = {r.key for r in self.tree.selected_rows()} if same_deck else set()
        current = self.tree.data_of(self.tree.currentItem())
        current_key = current.key if same_deck and isinstance(current, SlideRow) else None
        # the focused slide is a row here (so when it is gone, the slide that took its place gets the focus)
        focus_in_deck = isinstance(current, SlideRow) and current.matches(self.state.focused_slide)
        current_index = next((i for i, item in enumerate(self.tree.slide_items())
                              if item is self.tree.currentItem()), 0)
        scroll = self.tree.verticalScrollBar().value()
        returning = (self._returning or self.state.restoring) if not same_deck and deck else None
        if not same_deck:
            self.tree.collapsed.clear()
            if returning is not None:
                self.tree.collapsed.update(returning.collapsed)
                self._restore_find(returning.list_filter)
        self._deck_path = path
        reused = self.state.current_outline() if returning is not None else None
        with timing.span("slide_list.resolve_outline"):
            self._resolved = reused if reused is not None else (
                deck_outline.resolve_outline(self.app.project, deck, self.state.view, self.state.language)
                if deck else None)
        self.state.outline = self._resolved
        self._outline = self._resolved.sections if self._resolved else []
        self.blocks = {}
        for row in self.rows():
            call = row.deck_call
            if call.block and call.source not in self.blocks:
                self.blocks[call.source] = next((line.partition(":")[2].strip() for line in call.source_text.splitlines()
                                                 if line.startswith("%% SlideMage block:")), "") or call.source.stem
        # Keep the images on show while the background pass revalidates them.
        if previous_rows:
            self._set_outline([replace(section, rows=[
                replace(row, thumbnail=old.thumbnail, thumbnail_verified=old.thumbnail_verified,
                        stale_preview=old.stale_preview, thumbnail_note=old.thumbnail_note)
                if (old := previous_rows.get(row.key)) is not None else row
                for row in section.rows]) for section in self._outline])
        if deck and not self._background_thumbnails:
            with timing.span("slide_list.preview_images"):
                self._set_outline(self._preview_images(self._outline))
        self._thumbnail_paths.clear()
        self._thumbnail_timer.stop()
        self.tree.blockSignals(True)
        with timing.span("slide_list.populate"):
            self.tree.populate(self._outline, VIEW_LABELS[self.state.view], self.state.language,
                               self.blocks)
        if deck and self._background_thumbnails:
            with timing.span("slide_list.queue_previews"):
                self._queue_preview_images(self._outline)
        items = self.tree.slide_items()
        for item in items:
            item.setSelected(self.tree.data_of(item).key in selected)
        # the focused slide stays; when it is gone (removed, or called differently now)
        # the focus moves to the slide that took its place
        focus = next((i for i in items if self.tree.data_of(i).key == current_key), None)
        if focus is None and current_key is not None and items:
            focus = items[min(current_index, len(items) - 1)]
        if returning is not None:              # the deck as it was left: its focused slide and selection are the rows
            wanted = self.state.selection
            for item in items:
                item.setSelected(self.tree.data_of(item).call.id in wanted)
            focus = self._item_of(self.state.focused_slide) or focus
            scroll = returning.list_scroll
        if focus is not None:
            self.tree.setCurrentItem(focus, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.tree.blockSignals(False)
        self.tree.verticalScrollBar().setValue(scroll)
        self._apply_filter()
        self.tree.itemSelectionChanged.emit()   # it was blocked while rebuilding
        # A slide focused from outside the deck keeps the focus: a row is made the focused slide only when the
        # focused slide was or is one of the deck's (2026-10-26: a save of a slide opened from Find anything
        # focused the slide shown before it again).
        focused = self.state.focused_slide
        if not preserve_focus and (focused is None or focus_in_deck or self._item_of(focused) is not None):
            self._on_current_changed(self.tree.currentItem(), None)

    def _on_find_changed(self, text: str) -> None:
        self._apply_filter()
        if not text:
            self._center_current()

    def _center_current(self) -> None:
        """Scroll the focused slide to the middle of the list, its section opened if the user had closed it."""
        item = self.tree.currentItem()
        if item is None or item.isHidden():     # hidden: another filter is still on
            return
        head = item.parent()
        if head is not None:
            self.tree.collapsed.discard(self.tree.data_of(head).title)
            head.setExpanded(True)
        self.tree.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)

    def _clear_find(self) -> None:
        """Empty the Find box on the way to another slide: the slide focused until now is not scrolled to."""
        self._restore_find("")
        self._apply_filter()

    def _apply_filter(self) -> None:
        words = self.find.text().lower().split()
        unreviewed, not_updated = self.review_filter.isChecked(), self.update_filter.isChecked()
        filtering = bool(words) or unreviewed or not_updated
        matches = 0
        for head in self.tree.section_items():
            shown = 0
            for i in range(head.childCount()):
                row = self.tree.data_of(head.child(i))
                if isinstance(row, BlockRow):
                    continue
                hit = all(w in f"{row.call.id_slug} {row.deck_call.id_slug} {row.title}".lower() for w in words)
                hit = hit and (not unreviewed or row.unreviewed) and (not not_updated or row.not_updated)
                head.child(i).setHidden(not hit)
                shown += hit
            for i in range(head.childCount()):
                item = head.child(i)
                block = self.tree.data_of(item)
                if isinstance(block, BlockRow):
                    keys = {r.key for r in block.rows}
                    item.setHidden(not any(not child.isHidden() for child in self.tree.slide_items()
                                           if self.tree.data_of(child).key in keys))
            head.setHidden(filtering and not shown)
            matches += shown
        self.tree.show_sections(all_open=filtering)
        for button in (self.expand_all, self.collapse_all):    # a filter keeps every section open
            button.setEnabled(bool(self.tree.section_items()) and not filtering)
        empty = bool(self.deck) and not self.tree.slide_items() and not words
        self.add_first.setVisible(empty)
        if not self.deck:
            self.note.setText("")
        elif empty:
            self.note.setText("This deck has no slides yet.")
        elif not matches and not_updated and not unreviewed and not words:
            self.note.setText("No slide has been edited since its last version.")
        elif not matches:
            self.note.setText("No slide matches. Search all files with Ctrl+K.")
        else:
            self.note.setText("")
        self.note.setVisible(bool(self.note.text()))

    def _go_to_first_match(self) -> None:
        first = next((i for i in self.tree.slide_items() if not i.isHidden()), None)
        if first is not None:
            self._clear_find()
            self.tree.setCurrentItem(first, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.tree.scrollToItem(first)
            self.tree.setFocus()

    # -- state <-> tree ------------------------------------------------------------

    def _item_of(self, slide_id: Optional[str]) -> Optional[QTreeWidgetItem]:
        """The row of the focused slide `slide_id` (its focused occurrence, when it is in the deck twice)."""
        return next((i for i in self.tree.slide_items() if self.tree.data_of(i).matches(slide_id)
                     and (self.state.focused_occurrence is None or self.tree.data_of(i).key == self.state.focused_occurrence)), None)

    def focus_first_slide(self) -> None:
        """A deck the user just opened (the deck menu, the deck the window starts with): its first slide is the
        focus, unless the deck came back with a focus of its own (a deck returned to). Not part of rebuild(): a
        rebuild also follows a tab that shows another deck behind the scenes, and focusing a slide there would move
        the center off that tab (2026-11-16)."""
        if self.state.focused_slide is not None:
            return
        items = self.tree.slide_items()
        if items:
            self.tree.setCurrentItem(items[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _on_current_changed(self, item: Optional[QTreeWidgetItem], _previous) -> None:
        row = self.tree.data_of(item)
        if isinstance(row, SlideRow):
            self.state.set_focused_slide(row.call.id, occurrence_key=row.key)

    def _on_state_focus(self, slide_id: Optional[str]) -> None:
        """Another part of the window focused a slide (the source editor, the palette's Go to
        slide): it is shown even if the Find box hides it or its section is closed."""
        item = self._item_of(slide_id)
        if item is None:
            if slide_id is not None:
                # A slide this deck does not show (opened from Find anything): no row stays highlighted, or the
                # next rebuild (a save, a render) would focus the slide shown before again (2026-10-26).
                self.tree.blockSignals(True)
                self.tree.setCurrentIndex(QModelIndex())
                self.tree.clearSelection()
                self.tree.blockSignals(False)
                self._on_selection_changed()
            return
        head = item.parent()
        self.tree.collapsed.discard(self.tree.data_of(head).title)
        if item.isHidden():
            self.review_filter.setChecked(False)
            self.update_filter.setChecked(False)
            self._clear_find()   # shows every slide again, the sections open as the user left them
        head.setExpanded(True)
        current = self.tree.data_of(self.tree.currentItem())
        if not (isinstance(current, SlideRow) and current.matches(slide_id)
                and (self.state.focused_occurrence is None or current.key == self.state.focused_occurrence)):
            self.tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self.tree.scrollToItem(item)

    def _on_selection_changed(self) -> None:
        rows = self.tree.selected_rows()
        self.state.set_selection(tuple(r.call.id for r in rows))
        self.bulk_bar.setVisible(len(rows) >= 2)
        self.bulk_label.setText(f"{len(rows)} slides selected")
        view = content_view(self.state.view)
        hide = all(r.call.included_in(view) for r in rows)
        self.bulk_visibility_button.setText(f"{'Hide' if hide else 'Show'} in {VIEW_LABELS[view]}")

    def _select_all(self) -> None:
        for item in self.tree.slide_items():
            item.setSelected(not item.isHidden())

    def _current_row(self) -> Optional[SlideRow]:
        row = self.tree.data_of(self.tree.currentItem())
        return row if isinstance(row, SlideRow) else None

    def rows(self) -> list[SlideRow]:
        """Every slide of the deck, in order."""
        return [row for section in self._outline for row in section.rows]

    def targets(self) -> list[SlideRow]:
        """The slides the slide commands act on: the selected ones, else the focused one."""
        return self.tree.selected_rows() or ([self._current_row()] if self._current_row() else [])

    def mark_reviewed(self, paths=None) -> None:
        if paths is None:
            paths = [self.app.project.slides_dir / row.call.source_filename for row in self.targets()]
        ai_review.mark_reviewed(self.app.project, paths)
        self.app.refresh_ai_review()

    def current_section(self) -> Optional[SectionRow]:
        """The section the section commands act on: the one chosen in the list."""
        section = self.tree.data_of(self.tree.currentItem())
        return section if isinstance(section, SectionRow) else None

    # -- keys and double click -------------------------------------------------------

    def _on_command(self, command: str) -> None:
        current = self.tree.data_of(self.tree.currentItem())
        if command == "open":
            self._open_item(self.tree.currentItem())
        elif command == "remove":
            self._remove(self.tree.selected_rows() or ([current] if isinstance(current, SlideRow) else []))
        elif command == "rename" and isinstance(current, SectionRow) and self._front_rows(current):
            self._name_front_section(current)
        elif command == "rename" and isinstance(current, SectionRow) and current.editable:
            self.tree.rename(self.tree.currentItem())
        elif command in ("move_up", "move_down"):
            self._step(-1 if command == "move_up" else 1)

    def _on_item_clicked(self, item: Optional[QTreeWidgetItem], _column: int = 0) -> None:
        """A plain click on a slide opens it (a click with Ctrl or Shift is part of choosing several slides; a section
        marker keeps its double click)."""
        if QGuiApplication.keyboardModifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        row = self.tree.data_of(item)
        if isinstance(row, SlideRow):
            self._open_source(row, keep_mode=True)     # in Preview it stays in Preview (Enter and a double click switch)

    def _open_item(self, item: Optional[QTreeWidgetItem]) -> None:
        row = self.tree.data_of(item)
        if isinstance(row, SlideRow):
            self._open_source(row)
        elif isinstance(row, SectionRow):
            self.tree.toggle_section(item)

    def _open_source(self, row: SlideRow, *, keep_mode: bool = False, tab: bool = False) -> None:
        extra = {"tab": True, "occurrence": row.key} if tab else {}
        self.app.open_slide_editor(self.app.project.slides_dir / row.call.source_filename, keep_mode=keep_mode, **extra)

    def _step(self, delta: int) -> None:
        """Alt+Up/Down: the focused slide passes the item above or below it, a
        section marker included (which puts it into the neighboring section);
        a focused section passes the section above or below."""
        deck = self.deck
        current = self.tree.data_of(self.tree.currentItem())
        if deck is None:
            return
        if isinstance(current, SectionRow):
            self._step_section(current, delta)
            return
        items = deck_outline.ordered_items(self._outline)
        position = next((i for i, item in enumerate(items) if item is current), None)
        if position is None or not 0 <= position + delta < len(items):
            return
        neighbor = items[position + delta]
        call = current.deck_call
        if ((call.source or deck.path) != deck.path or
                isinstance(neighbor, SlideRow) and (neighbor.deck_call.source or deck.path) != deck.path):
            if (not isinstance(neighbor, SlideRow) or call.source != neighbor.deck_call.source
                    or call.call_start != neighbor.deck_call.call_start):
                self.toast.show_message(BLOCK_MOVE_REFUSED)
                return
            self.edit_calls("Move failed", f"Moved {call.id_slug} in {call.source.stem}",
                            [call, neighbor.deck_call],
                            lambda path, text, calls: deck_editor.move_slide_call(path, text, *calls))
            return
        direction = "up" if delta < 0 else "down"
        if isinstance(neighbor, Chapter):
            move = lambda path, text: deck_editor.move_slide_past_section(path, text, call, neighbor)  # noqa: E731
        else:
            move = lambda path, text: deck_editor.move_slide_call(path, text, call, neighbor.deck_call)  # noqa: E731
        self.edit("Move failed", f"Moved {call.id_slug} {direction} in {deck.name}", move)

    # -- menus --------------------------------------------------------------------

    def _on_context_menu(self, pos: QPoint) -> None:
        item = self.tree.itemAt(pos)
        data = self.tree.data_of(item)
        if isinstance(data, BlockRow):
            self._block_menu(data, pos)
            return
        if isinstance(data, SlideRow):
            if not item.isSelected():
                self.tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            menu = self._bulk_menu() if len(self.tree.selected_rows()) > 1 else self._slide_menu()
        elif isinstance(data, SectionRow):
            self.tree.setCurrentItem(item, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            menu = self._section_menu()
        else:
            return
        self._popup(menu, self.tree.viewport(), pos)

    def _block_menu(self, block: BlockRow, pos: QPoint) -> None:
        menu = PopoverMenu(self, min_width=320)
        menu.add_header(block.title)
        menu.add_item("unlink", "Unlink", detail="The deck gets plain calls it can change",
                      tip="Replace the block by its slides' own calls, which this deck can then change")
        menu.add_item("remove", "Remove from deck", detail="The block and its slides stay",
                      tip="Take the block out of this deck; its file and slides stay in the project")
        menu.add_item("library", "Show in Library", tip="Show the block in the Library")

        def chosen(key: str) -> None:
            call = block.rows[0].deck_call
            if key == "unlink":
                try:
                    block_text = read_text_exact(call.source)
                except OSError as exc:
                    QMessageBox.critical(self, "Unlink failed", str(exc))
                    return
                self.edit("Unlink failed", f"Unlinked {block.title} in {self.deck.name}",
                          lambda path, text: deck_editor.unlink_block(path, text, call, block_text))
            elif key == "remove":
                emptied = self._ask_emptied([c for c in self._calls() if (c.source, c.call_start)
                                             == (call.source, call.call_start)])
                if emptied is not None:
                    self.edit("Remove failed", f"Removed {block.title}{_and_sections(emptied)} from {self.deck.name}",
                              lambda path, text: deck_editor.remove_block(path, text, call, emptied))
            elif key == "library":
                self.show_in_library(block=block.block)

        menu.triggered.connect(chosen)
        self._popup(menu, self.tree.viewport(), pos)

    def show_in_library(self, *, block: str | None = None) -> None:
        row = self._current_row()
        self.app.show_library(block=block or (row.deck_call.block if row else None))

    def focus(self, block: str | None = None, slide_ids: set[str] | None = None) -> None:
        """Focus the first slide of `block` that shows one of `slide_ids`; with no ids, select the whole block call."""
        row = next((r for r in self.rows()
                    if (block is None or r.deck_call.block == block)
                    and (slide_ids is None or r.call.id in slide_ids or r.deck_call.id in slide_ids
                         or slide_ids.intersection(r.related_ids))), None)
        if row is None:
            return
        self.state.set_focused_slide(row.call.id, occurrence_key=row.key)
        if slide_ids is None:
            call = row.deck_call
            for item in self.tree.slide_items():
                other = self.tree.data_of(item).deck_call
                item.setSelected((other.source, other.call_start) == (call.source, call.call_start))

    def _popup(self, menu: PopoverMenu, anchor: QWidget, pos: Optional[QPoint] = None) -> None:
        menu.closed.connect(menu.deleteLater)
        if pos is None:
            menu.popup_below(anchor)
        else:
            menu.popup_at(anchor.mapToGlobal(pos))

    def _new_menu(self, min_width: int) -> PopoverMenu:
        menu = PopoverMenu(self, min_width=min_width)
        menu.triggered.connect(self._on_menu_chosen)
        return menu

    def _on_menu_chosen(self, key: str) -> None:
        """A registry command, or one of the entries only this list knows (a way to call the
        slide, a section to move to)."""
        if key == "make_block":
            self.run_section(key)
        elif key in self.app.commands:
            self.app.commands.run(key, self.app)
        else:
            self._run(key, self.targets())

    def _slide_menu(self) -> PopoverMenu:
        row = self.targets()[0]
        call = row.deck_call
        editable = call.editable
        menu = self._new_menu(280)
        menu.add_title(f"{row.call.id} · {row.title}")
        add_commands(menu, self.app, ["slide:open", "slide:preview", "slide:open_tab", "slide:images"], "View")
        if not editable:
            menu.add_header(f"Read-only here: {call.readonly_reason}")
        menu.add_separator()
        menu.add_header("Review")
        add_commands(menu, self.app, ["slide:reviewed", "slide:compare", "slide:review_mark"])
        self._add_review_items(menu, [row])
        menu.add_separator()
        add_commands(menu, self.app, ["slide:before", "slide:after", "slide:section_before", "slide:section_after",
                                      "slide:duplicate", "slide:translate"], "Add")
        menu.add_separator()
        menu.add_submenu("submenu:visibility", "Visibility", lambda parent: self._visibility_flyout(parent, row),
                         tip="How the deck calls the slide, and in which versions it shows")
        self._add_move_items(menu, editable, "Move slide to section")
        menu.add_separator()
        add_commands(menu, self.app, ["slide:remove"])
        return menu

    def _visibility_flyout(self, parent: PopoverMenu, row: SlideRow) -> PopoverMenu:
        """How the slide is called (its macro, a pinned version) and in which views it shows."""
        call = row.deck_call
        editable = call.editable
        flyout = PopoverMenu(parent, min_width=280)
        flyout.add_header("Call as")
        for macro in BASE_MACROS:
            flyout.add_item(f"variant:{macro}", VARIANT_TITLES[macro], meta=f"\\{macro}", enabled=editable,
                            tip=VARIANT_TIPS.get(macro, ""),
                            icon="check" if call.macro == macro else "")
        versions = deck_editor.available_versions(self.app.project, row.deck_call.id_slug)
        if row.deck_call.macro in VERSIONED_MACROS and row.deck_call.version not in versions:
            versions.append(row.deck_call.version)
        for version in versions:
            for macro, title in (("slideversion", "Pinned to"), ("omitslideversion", "Instructor only, pinned to")):
                flyout.add_item(f"variant:{macro}:{version}", f"{title} v{version}", meta=f"\\{macro}",
                                tip=f"Show version {version} of the slide, not its current file"
                                + (", in the instructor deck only" if macro == "omitslideversion" else ""),
                                enabled=editable, icon="check" if (call.macro, call.version) == (macro, version) else "")
        flyout.add_separator()
        add_commands(flyout, self.app, [f"slide:visible:{view}" for view in VIEWS], hints=False)
        return flyout

    def _bulk_menu(self) -> PopoverMenu:
        rows = self.targets()
        menu = self._new_menu(260)
        menu.add_title(f"{len(rows)} slides selected")
        add_commands(menu, self.app, [f"slide:visible:{view}" for view in VIEWS], "Visibility")
        menu.add_separator()
        menu.add_header("Review")
        add_commands(menu, self.app, ["slide:reviewed", "slide:review_mark"])
        self._add_review_items(menu, rows)
        menu.add_separator()
        add_commands(menu, self.app, ["slide:update_versions", "compile:slides"])
        self._add_move_items(menu, all(r.call.editable for r in rows), "Move slides to section")
        menu.add_separator()
        add_commands(menu, self.app, ["slide:clear", "slide:remove"])
        return menu

    def _add_review_items(self, menu: PopoverMenu, rows: list[SlideRow]) -> None:
        """The note of the deck's own "under review" mark (\\SMReview{...}, the mark itself is the command
        slide:review_mark): a watermark on the previews, not in the PDF."""
        editable = all(r.deck_call.editable for r in rows)
        menu.add_item("review:note", "Review note…", enabled=editable,
                      tip="A note shown under the REVIEW watermark on the slide's preview")

    def _add_move_items(self, menu: PopoverMenu, enabled: bool, title: str = "Move slide to section") -> None:
        """"Move slide to section" as a flyout with a row per section."""
        menu.add_submenu("submenu:move", title, lambda parent: self._move_flyout(parent, enabled),
                         tip="Move to the end of another section of this deck",
                         enabled=enabled and bool(self._outline))

    def _move_flyout(self, parent: PopoverMenu, enabled: bool) -> PopoverMenu:
        flyout = PopoverMenu(parent, min_width=240)
        for index, section in enumerate(self._outline):
            flyout.add_item(f"move:{index}", section.title, enabled=enabled)
        return flyout

    def _section_menu(self) -> PopoverMenu:
        menu = self._new_menu(240)
        add_commands(menu, self.app, ["section:rename"])
        menu.add_separator()
        add_commands(menu, self.app, ["section:slide_start", "section:add_slide", "section:section_before",
                                      "section:section_after"], "Add")
        menu.add_separator()
        add_commands(menu, self.app, ["section:section_up", "section:section_down"])
        menu.add_separator()
        section = self.current_section()
        menu.add_item("make_block", "Make this section a block",
                      tip="Put the section's slides into a block of their own, which other decks can use too",
                      enabled=section is not None and section.chapter is not None)
        add_commands(menu, self.app, ["section:remove_section"])
        return menu

    def section_enabled(self, name: str) -> bool:
        """Whether the section command `name` can change the chosen section."""
        section = self.current_section()
        if section is None or self.deck is None:
            return False
        marker = section.chapter is not None
        editable = marker and section.editable
        if name == "rename" and self._front_rows(section):
            return bool(self._front_rows(section)[0].call.editable)
        if name in ("section_before", "section_after", "slide_start"):
            return marker
        if name in ("rename", "remove_section"):
            return editable
        if name in ("section_up", "section_down"):
            chapters = self.deck.chapters
            index = chapters.index(section.chapter) if marker and section.chapter in chapters else -1
            target = index + (-1 if name == "section_up" else 1)
            return editable and index >= 0 and 0 <= target < len(chapters) and self._chapter_editable(chapters[target])
        return True

    def _chapter_editable(self, chapter: Chapter) -> bool:
        return deck_editor.section_editable(self.deck.text, chapter)

    def run(self, name: str) -> None:
        """A slide command of the registry: it acts on `targets()`."""
        targets = self.targets()
        if targets:
            self._run(name, targets)

    def run_section(self, name: str) -> None:
        """A section command of the registry: it acts on the chosen section."""
        section = self.current_section()
        if section is not None:
            self._run_section(name, section)

    def _run(self, key: str, targets: list[SlideRow]) -> None:
        """A slide command, `name` or `name:argument`, on the slides `targets`."""
        name, _, arg = key.partition(":")
        target = targets[0]
        if name == "open":
            self._open_source(target)
        elif name == "open_tab":
            self._open_source(target, tab=True)
        elif name == "preview":
            self.state.set_focused_slide(target.call.id, occurrence_key=target.key)
            center = getattr(self.app, "center", None)
            if center is not None:
                center.show_slide_tab()      # the Preview is the slide tab's, also when the slide was focused already
            self.state.set_mode("preview")
        elif name == "images":
            self.app.open_images_for_slide(target.call.id_slug)
        elif name == "variant":
            macro, _, version = arg.partition(":")
            self._change_variant(target, macro, version or None)
        elif name == "visible":
            self._set_visibility(targets, arg, not all(r.call.included_in(arg) for r in targets))
        elif name == "review" and arg == "note":
            self._ask_review_note(targets)
        elif name == "review":
            self._set_review(targets, not all(r.review for r in targets))
        elif name == "before":
            self._open_add(target.call.line_start, target.call.indent, f"before {target.call.id_slug}",
                           target.call.id_slug)
        elif name == "after":
            self._open_add(target.call.line_end, target.call.indent, f"after {target.call.id_slug}",
                           target.call.id_slug)
        elif name in ("duplicate", "translate"):
            self.add_slide(name, target.call.id_slug, arg or None)
        elif name == "section_before":
            self._add_section(target.call.line_start)
        elif name == "section_after":
            self._add_section(target.call.line_end)
        elif name == "move":
            self._move_to_section(targets, self._outline[int(arg)])
        elif name == "remove":
            self._remove(targets)
        elif name in ("rename", "delete"):
            details = self.app.center.details
            (details.rename_slide if name == "rename" else details.delete_slide)(target.call.id_slug)
        elif name == "clear":
            self.tree.clearSelection()

    def _run_section(self, name: str, section: SectionRow) -> None:
        deck = self.deck
        if name == "rename" and self._front_rows(section):
            self._name_front_section(section)
        elif name == "rename":
            self.tree.rename(next(h for h in self.tree.section_items() if self.tree.data_of(h) is section))
        elif name == "add_slide":
            self._add_slide_to(section)
        elif name == "slide_start":
            self._add_slide_to(section, at_start=True)
        elif name == "section_before":
            self._add_section(deck_editor.section_line_span(deck.text, section.chapter)[0])
        elif name == "section_after":
            self._add_section_after(section)
        elif name in ("section_up", "section_down"):
            self._step_section(section, -1 if name == "section_up" else 1)
        elif name == "remove_section":
            self._remove_section(section)
        elif name == "make_block":
            self._make_block(section)

    def _make_block(self, section: SectionRow) -> None:
        from ..background import run_in_background

        if self._block_work is not None:
            return
        deck, ctx = self.deck, self.app.project

        def done(target, error):
            self._block_work = None
            if error is not None:
                QMessageBox.critical(self, "Make block failed", str(error))
                return
            self.forget_undo({deck.path})
            self.app.after_deck_edit(deck.path, f"Linked section {section.title} to block {target.stem}")

        def approve(result, error):
            self._block_work = None
            if error is not None:
                QMessageBox.critical(self, "Make block failed", str(error))
                return
            target, existing = result
            writes = str(deck.path)
            if existing:
                detail = f"Link to the existing block {target}?"
            else:
                writes += f"\n{target.parent}/<slug-of-title>.tex (default: {target.name})"
                detail = "Choose a block title next; its slug becomes the file name."
            if QMessageBox.question(
                    self, "Make this section a block", f"{detail}\n\nWrites:\n{writes}\n\n"
                    "This action cannot be undone.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            title, accepted = QInputDialog.getText(self, "Make this section a block", "Block title:", text=section.title)
            if accepted:
                self._block_work = run_in_background(
                    lambda: topic_blocks.make_block(ctx, deck, section.chapter, title), done, parent=self)

        def prepare():
            target, _, _ = topic_blocks.prepare_block(ctx, deck, section.chapter, section.title)
            return target, target.exists()

        self._block_work = run_in_background(prepare, approve, parent=self)

    def _remove_section(self, section: SectionRow) -> None:
        """Ask whether the heading alone goes, the section with its slides, or every section of the deck. The deck's
        only section goes unasked when it has no slides: there is nothing to choose."""
        deck = self.deck
        choice = HEADING
        if section.rows or len(deck.chapters) > 1:
            sheet = RemoveSectionSheet(self, section.title, len(section.rows), len(deck.chapters))
            if not sheet.exec():
                return
            choice = sheet.choice
        if choice == ALL_SECTIONS:
            self.edit("Remove sections failed", f"Removed all {len(deck.chapters)} sections from {deck.name}",
                      lambda path, text: deck_editor.remove_all_sections(path, text, list(deck.chapters)))
        elif choice == WITH_SLIDES:
            calls = list({(c.line_start, c.line_end): c for r in section.rows
                          for c in (r.deck_call, *r.folded_calls)}.values())
            self.edit("Remove section failed",
                      f"Removed section {section.title} and its {len(calls)} slide calls from {deck.name}",
                      lambda path, text: deck_editor.remove_section_and_calls(path, text, section.chapter, calls))
        else:
            self.edit("Remove section failed", f"Removed section {section.title} from {deck.name}",
                      lambda path, text: deck_editor.remove_section(path, text, section.chapter))

    def _step_section(self, section: SectionRow, delta: int) -> None:
        chapters = self.deck.chapters
        index = chapters.index(section.chapter) + delta if section.chapter in chapters else -1
        if 0 <= index < len(chapters):
            self.edit(
                "Move section failed",
                f"Moved section {section.title} {'up' if delta < 0 else 'down'} in {self.deck.name}",
                lambda path, text: deck_editor.move_section(path, text, section.chapter, chapters[index]))

    # -- edits ---------------------------------------------------------------------

    def edit(self, failed: str, summary: str, change: Callable[[Path, str], str],
             cleanup: Optional[Callable[[], Optional[tuple[Path, str, str]]]] = None,
             *, source: Optional[Path] = None) -> bool:
        """Run `change(deck path, deck text)` (a deck_editor function); on success the
        window rescans and calls deck_edited(). False when it was refused or changed nothing.
        `cleanup()` runs once the deck is written: it may change a slide the edit made redundant work in (a
        \\SMFinalStateForStudents no deck needs any longer) and says (path, text before, text after); Undo then
        takes that back with the deck edit."""
        deck = deck_scan.read_deck(source) if source is not None and source != self.deck.path else self.deck
        if reason := slide_protection.manual_reason(self.app.project, deck.path):
            self.toast.show_message(reason)
            return False
        previous = deck.text
        try:
            new = change(deck.path, previous)
        except (StaleFileError, OSError, ValueError) as exc:
            QMessageBox.critical(self, failed, str(exc))
            return False
        if new == previous:
            return False
        edits = {deck.path: (previous, new)}
        try:
            slide_change = cleanup() if cleanup is not None else None
        except PartialWriteError as exc:
            QMessageBox.critical(self, failed, f"The deck was saved. Slide cleanup failed: {exc}")
            slide_change = None
        if slide_change is not None:
            path, before, after = slide_change
            edits[path] = (before, after)
            summary += f" (and took \\SMFinalStateForStudents out of {slide_change[0].name}: no deck needs it now)"
        self.app.after_deck_edit(deck.path, summary, DeckUndo("Undo", edits))
        return True

    def edit_calls(self, failed: str, summary: str, calls: list, change: Callable,
                   cleanup: Optional[Callable] = None) -> bool:
        """Route one file's occurrences to raw calls before invoking deck_editor."""
        sources = {call.source or self.deck.path for call in calls}
        if len(sources) != 1:
            self.toast.show_message("Select slides from one source file at a time.")
            return False
        source = sources.pop()

        def write(path, text):
            deck = deck_scan.deck_from_text(path, text)
            return change(path, text, deck_language.source_calls(deck, calls))

        return self.edit(failed, summary, write, cleanup, source=source)

    def _flag_cleanup(self, id_slugs: list[str]) -> Callable[[], Optional[tuple[Path, str, str]]]:
        """The `cleanup` of an edit that changed the calls of `id_slugs`: take a \\SMFinalStateForStudents out of
        the first slide that no deck needs it in any longer (reveal_steps.drop_dead_final_flag)."""
        def run() -> Optional[tuple[Path, str, str]]:
            from ...slide_language import current_name

            center = getattr(self.app, "center", None)
            for id_slug in id_slugs:
                # A slide whose edits are open in the Source view is left alone unless they could be written first.
                if center is not None and center.unsaved(self.app.project.slides_dir / current_name(id_slug)):
                    continue
                changed = reveal_steps.drop_dead_final_flag(self.app.project, id_slug)
                if changed is not None:
                    return changed
            return None
        return run

    def deck_edited(self, deck_path: Path, summary: str, entry: DeckUndo | None) -> None:
        self._offered_undo = entry
        if entry is None:
            self.toast.show_message(summary)
            return
        mine = [i for i, (path, _text) in enumerate(self._undo) if path == deck_path]
        if len(mine) == UNDO_LIMIT:
            del self._undo[mine[0]]
        self._undo.append((deck_path, entry))
        self.toast.show_message(summary, [("undo", entry.label)])

    def forget_undo(self, paths) -> None:
        """Drop the undo entries of files a multi-file change rewrote: an old snapshot must not undo part of it."""
        self._undo = [(path, entry) for path, entry in self._undo if entry.edits.keys().isdisjoint(paths)]

    def undo(self, *, offered: bool = False) -> None:
        if offered:
            index = next((i for i, (_, entry) in enumerate(self._undo) if entry is self._offered_undo), None)
        elif self.deck is not None:
            paths = {self.deck.path, *(r.deck_call.source for r in self.rows() if r.deck_call.source)}
            index = next((i for i in reversed(range(len(self._undo))) if self._undo[i][0] in paths), None)
        else:
            return
        if index is None:
            return
        path, entry = self._undo[index]
        center = getattr(self.app, "center", None)
        if center is not None:
            for edited in entry.edits:
                if center.is_dirty(edited):
                    QMessageBox.warning(self, "Undo", f"Save your edits to {edited.name} before undoing this change.")
                    return
        try:
            write_texts({p: (after, before) for p, (before, after) in reversed(entry.edits.items())})
        except (StaleFileError, OSError) as exc:
            QMessageBox.critical(self, "Undo failed", str(exc))
            return
        del self._undo[index]
        if center is not None:
            for edited, (before, _) in entry.edits.items():
                file = center.source.file_for(edited)
                if file is not None:
                    file.adopt_text(before)
        self.app.after_deck_edit(path, f"Undid last change to {path.stem}")

    def _change_variant(self, row: SlideRow, macro: str, version: Optional[str]) -> None:
        call = row.deck_call
        steps = None
        if macro == "slidestep":
            steps, accepted = QInputDialog.getText(
                self, "Only some reveal steps",
                "Reveal steps this place of the deck shows (1- = all; 1 = only the first; 1,2 or 2- or 1-2,4):",
                text=call.steps or deck_editor.FULL_STEPS)
            if not accepted:
                return
        conditions = call.conditions if macro in deck_editor.CONDITIONAL_MACROS else None
        self.edit_calls(
            "Change variant failed",
            f"Changed {call.id_slug} in {self.deck.name}: \\{call.macro} -> \\{macro}",
            [call], lambda path, text, calls: deck_editor.change_slide_call_variant(
                path, text, calls[0], macro, version, conditions, steps),
            cleanup=self._flag_cleanup([call.id_slug]))

    def _set_visibility(self, rows: list[SlideRow], view: str, visible: bool) -> None:
        calls = [r.deck_call for r in rows]
        what = ", ".join(c.id_slug for c in calls)
        self.edit_calls(
            "Change failed",
            f"{'Showed' if visible else 'Hid'} {what} in {VIEW_LABELS[view]} of {self.deck.name}",
            calls, lambda path, text, physical: deck_editor.set_calls_visibility(path, text, physical, view, visible),
            cleanup=self._flag_cleanup([c.id_slug for c in calls]))

    def _set_review(self, rows: list[SlideRow], review: bool, note: Optional[str] = None) -> None:
        """Mark the slides of `rows` as under review in this deck, or clear the mark. Only the deck file changes."""
        calls = list({c.call_start: c for r in rows for c in (r.deck_call, *r.folded_calls)}.values())
        what = ", ".join(dict.fromkeys(c.id_slug for c in calls))
        self.edit(
            "Change failed",
            f"{'Marked' if review else 'Cleared the review mark of'} {what}{' for review' if review else ''} "
            f"in {self.deck.name}",
            lambda path, text: deck_editor.set_calls_review(path, text, calls, review, note))

    def _ask_review_note(self, rows: list[SlideRow]) -> None:
        note, accepted = QInputDialog.getText(
            self, "Review note",
            "Note shown under the watermark on the preview (empty for none):",
            text=rows[0].review_note)
        if accepted:
            self._set_review(rows, True, note)

    def _bulk_toggle_visibility(self) -> None:
        rows = self.tree.selected_rows()
        view = content_view(self.state.view)
        self._set_visibility(rows, view, not all(r.call.included_in(view) for r in rows))

    def _calls(self) -> list:
        """Every call of the deck, those folded into another language's row included."""
        return [c for r in self.rows() for c in (r.deck_call, *r.folded_calls)]

    def _ask_emptied(self, removed: list) -> Optional[list[Chapter]]:
        """The sections to remove along with the calls `removed`: those that lose their last slide, if the user says
        so. None: the user canceled the removal."""
        gone = {(c.source, c.identity) for c in removed}
        left = {c.chapter.start for c in self._calls() if c.chapter and (c.source, c.identity) not in gone}
        starts = {c.chapter.start for c in removed if c.chapter} - left
        emptied = [c for c in self.deck.chapters if c.start in starts and self._chapter_editable(c)]
        if not emptied or slide_protection.manual_reason(self.app.project, self.deck.path):
            return []       # edit() refuses a change to the manual
        answer = ask_remove_emptied(self, [c.title for c in emptied])
        return None if answer is None else emptied if answer else []

    def _remove(self, rows: list[SlideRow]) -> None:
        if not rows:
            return
        calls = list({c.identity: c for r in rows for c in (r.deck_call, *r.folded_calls)}.values())
        what = calls[0].id_slug if len(calls) == 1 else f"{len(calls)} slides ({', '.join(c.id_slug for c in calls)})"
        # A call in a block's file leaves the block itself in its section; a locked one is refused below.
        ask = all(c.editable and c.source in (None, self.deck.path) for c in calls)
        emptied = self._ask_emptied(calls) if ask else []
        if emptied is None:
            return
        self.edit_calls("Remove failed", f"Removed {what}{_and_sections(emptied)} from {self.deck.name}", calls,
                        lambda path, text, physical: deck_editor.remove_slide_calls(path, text, physical, emptied))

    def add_slide(self, source: str = "new", id_slug: Optional[str] = None, target: Optional[str] = None) -> None:
        """Open the Add slide sheet on `source`, for a place after the slide `id_slug` (the
        focused one by default), else at the end of the deck. Duplicate and Translate start from
        that slide, a translation on the language `target`."""
        deck = self.deck
        if self._manual_refused(source, id_slug):
            return
        row = (next((r for r in self.rows() if r.call.id_slug == id_slug), None) if id_slug
               else self._current_row())
        if row is not None:
            self._open_add(row.call.line_end, row.call.indent, f"after {row.call.id_slug}",
                           row.call.id_slug, source, target)
            return
        try:
            insert_at, indent = (deck_editor.append_position(deck) if self.tree.slide_items()
                                 else deck_editor.empty_deck_insert_point(deck.text))
        except ValueError as exc:
            QMessageBox.critical(self, "Add slide", str(exc))
            return
        self._open_add(insert_at, indent, "at the end of the deck", id_slug, source, target)

    def _manual_refused(self, source: str, id_slug: Optional[str]) -> bool:
        """In the read-only SlideMage manual (slide_protection.manual_reason) nothing is added to the deck: a
        duplicate becomes the user's own slide, in no deck yet, opened in the Source view; anything else is refused
        with the reason. False when the deck may be changed."""
        reason = slide_protection.manual_reason(self.app.project, self.deck.path)
        if reason is None:
            return False
        row = (next((r for r in self.rows() if r.call.id_slug == id_slug), None) if id_slug
               else self._current_row())
        if source != "duplicate" or row is None:
            self.toast.show_message(reason)
            return True
        ctx, picked = self.app.project, row.call.id_slug
        try:
            created = slide_add.create_copy(ctx, picked, slide_add.slug_of(ctx, picked))
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Duplicate slide", str(exc))
            return True
        self.app.open_slide_editor(created.path, tab=True)
        self.toast.show_message(f"{created.id_slug} is your own copy of {picked}, in no deck yet: "
                                "add it to one of your decks with Add slide.")
        return True

    def _add_slide_to(self, section: SectionRow, at_start: bool = False) -> None:
        """Open the Add slide sheet for the end of `section`, or for its start (just below its marker line)."""
        deck = self.deck
        calls = [r.deck_call for r in section.rows]
        indent = calls[-1].indent if calls else "\t"
        try:
            insert_at = (deck_editor.section_line_span(deck.text, section.chapter)[1] if at_start
                         else deck_editor.section_append_point(deck, section.chapter))
        except ValueError as exc:
            QMessageBox.critical(self, "Add slide", str(exc))
            return
        self._open_add(insert_at, indent, f"at the {'start' if at_start else 'end'} of {section.title}", None)

    def _add_section_after(self, section: SectionRow) -> None:
        try:
            insert_at = deck_editor.section_append_point(self.deck, section.chapter)
        except ValueError as exc:
            QMessageBox.critical(self, "Add section", str(exc))
            return
        self._add_section(insert_at)

    def _open_add(self, insert_at: int, indent: str, where: str, slide: Optional[str], source: str = "new",
                  target: Optional[str] = None) -> None:
        for row in self.rows():
            call = row.deck_call
            if (call.source or self.deck.path) != self.deck.path:
                if call.line_start < insert_at < call.line_end:
                    self.toast.show_message("Insert before or after the topic block, not inside it.")
                    return
                if insert_at in (call.line_start, call.line_end):
                    where = f"{'before' if insert_at == call.line_start else 'after'} topic block {call.block or call.source.stem}"
                    indent = self.deck.text[call.line_start:call.call_start]
                    break
        self.app.open_add_slide_dialog(self.deck, insert_at, indent, where=where, source=source, slide=slide,
                                       target=target)

    def _add_section(self, insert_at: int, caption: str = "Add section", label: str = "Section title:") -> None:
        title, accepted = QInputDialog.getText(self, caption, label)
        if accepted:
            self.edit("Add section failed", f"Added section {title.strip()} in {self.deck.name}",
                       lambda path, text: deck_editor.add_section(path, text, title, insert_at))

    @staticmethod
    def _front_rows(section: SectionRow) -> list[SlideRow]:
        """The slides of the unnamed lead-in (before the first \\section); empty for a real section."""
        return list(section.rows) if section.chapter is None else []

    def _name_front_section(self, section: SectionRow) -> None:
        """The lead-in has no marker to rename: naming it inserts a \\section line before its first slide."""
        rows = self._front_rows(section)
        if not rows:
            return
        at = rows[0].deck_call.line_start
        self._add_section(at, "Name section", "Name for the slides before the first section:")

    def _rename_section(self, section: SectionRow, title: str) -> None:
        if title.strip() and title.strip() != section.title:
            collapsed = self.tree.collapsed
            was_closed = section.title in collapsed
            if was_closed:          # the rebuild after the edit must find the new title closed
                collapsed.discard(section.title)
                collapsed.add(title.strip())
            if not self.edit("Rename section failed", f"Renamed section {section.title} in {self.deck.name}",
                              lambda path, text: deck_editor.rename_section(path, text, section.chapter, title)) \
                    and was_closed:
                collapsed.discard(title.strip())
                collapsed.add(section.title)

    def _move_to_section(self, rows: list[SlideRow], section: SectionRow) -> None:
        try:
            insert_at = deck_editor.section_append_point(self.deck, section.chapter)
        except ValueError as exc:
            QMessageBox.critical(self, "Move failed", str(exc))
            return
        self._move_slides(rows, insert_at, f"to {section.title}")

    def _move_slides(self, rows: list[SlideRow], insert_at: int, where: str) -> None:
        if any((r.deck_call.source or self.deck.path) != self.deck.path for r in rows):
            self.toast.show_message(BLOCK_MOVE_REFUSED)
            return
        calls = [r.deck_call for r in rows]
        self.edit("Move failed", f"Moved {', '.join(c.id_slug for c in calls)} {where}",
                   lambda path, text: deck_editor.move_slide_calls(path, text, calls, insert_at))

    # -- drag and drop ---------------------------------------------------------------

    def _on_moved(self, sources: list, target, position: int) -> None:
        """Slides (or a section) were dropped on `target`, a slide row or a section
        heading, at `position` (ON_ITEM, ABOVE_ITEM, BELOW_ITEM)."""
        deck = self.deck
        if deck is None:
            return
        if isinstance(sources[0], SectionRow):
            self._move_section_to(sources[0], target)
            return
        target_call = target.deck_call if isinstance(target, SlideRow) else None
        source_calls = [r.deck_call for r in sources]
        if any((c.source or deck.path) != deck.path for c in
               source_calls + ([target_call] if target_call else [])):
            if (target_call is None or any(
                    (c.source or deck.path, c.call_start) !=
                    (target_call.source, target_call.call_start) for c in source_calls)):
                self.toast.show_message(BLOCK_MOVE_REFUSED)
                return

            def move(path, text, calls):
                start, end = deck_editor.line_span(text, target_call.source_start, target_call.source_start)
                insert_at = start if position == ABOVE_ITEM else end
                return deck_editor.move_slide_calls(path, text, calls, insert_at)

            self.edit_calls("Move failed", f"Moved slides in {target_call.source.stem}", source_calls, move)
            return
        if isinstance(target, BlockRow):
            self.toast.show_message(BLOCK_MOVE_REFUSED)
            return
        if isinstance(target, SlideRow):
            insert_at = target.call.line_start if position == ABOVE_ITEM else target.call.line_end
        elif target.chapter is None or position == ON_ITEM:
            insert_at = deck_editor.section_append_point(deck, target.chapter)
        else:
            start, end = deck_editor.section_line_span(deck.text, target.chapter)
            insert_at = start if position == ABOVE_ITEM else end
        self._move_slides(sources, insert_at,
                          f"to {target.title}" if isinstance(target, SectionRow) else f"next to {target.call.id}")

    def _move_section_to(self, section: SectionRow, target) -> None:
        """A section dropped on another one (or on one of its slides) takes its place."""
        owner = target if isinstance(target, SectionRow) else next(
            (s for s in self._outline if any(r is target for r in s.rows)), None)
        chapters = self.deck.chapters
        if owner is None or owner.chapter is None or owner is section or section.chapter is None:
            return
        index = chapters.index(owner.chapter)
        self.edit("Move section failed", f"Moved section {section.title} in {self.deck.name}",
                   lambda path, text: deck_editor.move_section_to(path, text, section.chapter, index))
