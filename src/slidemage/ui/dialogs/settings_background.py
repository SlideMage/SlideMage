# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Background rendering tab of the Settings sheet: everything that decides which previews SlideMage prepares while
it is idle, and how (background_renders.py). On or off, only on mains power, the project's other languages, speed, the
order of the decks (DeckOrderList: drag the entries, or Move up / Move down), the disk limit, clearing the stored
previews. Which decks are left out is set in the Background previews window, which a button opens over the sheet. At the
bottom, the bar of that window that shows how much of the disk limit is used."""
from __future__ import annotations

from collections.abc import Sequence

import shiboken6
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QListWidget, QListWidgetItem, QMessageBox

from ... import app_settings, preview_build
from ... import background_renders as bg
from .. import background
from ..kit.widgets import BusyIndicator, Button, Field, Page, action_row, caption, columns, row
from ..polling import PollTimer
from ..workspace.background_previews import REFRESH_MS, StorageBar

KIND = Qt.ItemDataRole.UserRole
DECK_KINDS = {      # background_renders.DECK_ORDER -> (name, what it means)
    bg.ORDER_OPEN: ("The open deck", "the one you are working on"),
    bg.ORDER_SOON: ("Decks needed soon", "a plugin says so, for example because a course session is coming up"),
    bg.ORDER_MANUAL: ("The SlideMage manual", "if the project has it"),
    bg.ORDER_RECENT: ("Decks opened on this computer", "most recently opened first"),
    bg.ORDER_OTHER: ("Decks never opened on this computer", "most recently changed first"),
}


class DeckOrderList(QListWidget):
    """The kinds of decks in the order they are rendered; an entry is dragged to its new place."""

    reordered = Signal(list)        # the kinds, after the user moved one

    def __init__(self, order: Sequence[str]) -> None:
        super().__init__()
        self.setAccessibleName("Order of the decks")
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.show_order(order)

    def order(self) -> list[str]:
        return [self.item(i).data(KIND) for i in range(self.count())]

    def show_order(self, order: Sequence[str], select: str | None = None) -> None:
        self.clear()
        for kind in order:
            item = QListWidgetItem()
            item.setData(KIND, kind)
            # No ItemIsDropEnabled: an entry is dropped between two others, never onto one.
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled)
            self.addItem(item)
            if kind == select:
                self.setCurrentItem(item)
        self._number()
        self.setFixedHeight(sum(self.sizeHintForRow(i) for i in range(self.count())) + 2 * self.frameWidth() + 8)

    def _number(self) -> None:
        for i in range(self.count()):
            name, note = DECK_KINDS[self.item(i).data(KIND)]
            self.item(i).setText(f"⠿   {i + 1}.  {name}  ·  {note}")

    def move_entry(self, index: int, to: int) -> None:
        """Move the entry `index` so that it is the entry `to`, and keep it selected."""
        order = self.order()
        if index != to and 0 <= index < len(order) and 0 <= to < len(order):
            order.insert(to, order.pop(index))
            self.show_order(order, order[to])
            self.reordered.emit(order)

    def move_current(self, step: int) -> None:
        """Move the selected entry up (-1) or down (1)."""
        self.move_entry(self.currentRow(), self.currentRow() + step)

    def dropEvent(self, event) -> None:         # noqa: N802 -- Qt's name
        """Move the dragged entry before the first one whose middle is below the pointer, where Qt draws the line."""
        y, index = event.position().y(), self.currentRow()
        before = sum(1 for i in range(self.count()) if self.visualItemRect(self.item(i)).center().y() < y)
        event.setDropAction(Qt.DropAction.IgnoreAction)   # nothing for Qt to remove from the list
        event.accept()
        self.move_entry(index, before - 1 if before > index else before)


class BackgroundTab(Page):
    """`app` is the window."""

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        project, layout = app.project, self.body
        layout.addWidget(caption(
            "When you switch to another window, or leave SlideMage untouched for a minute, it renders the slides of "
            "your decks, with all their reveal steps, so they are ready when you open them. Coming back to SlideMage "
            "stops it at once, and it never runs during a presentation."))

        self.bg_check = QCheckBox("Prepare previews in the background when SlideMage is idle")
        self.bg_check.setChecked(bool(app_settings.get(project, bg.ENABLED_KEY, True)))
        self.bg_mains_check = QCheckBox("Only when plugged in")
        self.bg_mains_check.setChecked(bool(app_settings.get(project, bg.ONLY_MAINS_KEY, True)))
        self.bg_languages_check = QCheckBox("Also in the project's other languages, not only each deck's own")
        self.bg_languages_check.setChecked(bool(app_settings.get(project, bg.SECOND_LANGUAGE_KEY, False)))
        for control, key in ((self.bg_check, bg.ENABLED_KEY), (self.bg_mains_check, bg.ONLY_MAINS_KEY),
                             (self.bg_languages_check, bg.SECOND_LANGUAGE_KEY)):
            control.toggled.connect(lambda on, key=key: self._save(key, bool(on)))
        layout.addWidget(Field("Background previews", row(self.bg_check, self.bg_mains_check)))
        layout.addWidget(self.bg_languages_check)

        self.bg_profile = QComboBox()

        def at_once(key: str) -> str:
            count = bg.PROFILES[key][0]
            return "one at a time" if count == 1 else f"up to {count} at once"
        for key, label in (("gentle", f"Gentle ({at_once('gentle')}, long rests)"),
                           ("normal", f"Normal ({at_once('normal')}, short rests)"),
                           ("fast", f"Fast ({at_once('fast')})")):
            self.bg_profile.addItem(label, key)
        self.bg_profile.setToolTip("Each render beyond the first starts only while the processor is less than "
                                   f"{round(bg.CPU_LIMIT * 100)}% busy. Background renders, reveal steps and "
                                   "\"Rerender all\" share one limit, so together they never run more than "
                                   f"{bg.PROFILES['fast'][0]} at once; your own render never waits.")
        self.bg_profile.setCurrentIndex(max(self.bg_profile.findData(app_settings.get(project, bg.PROFILE_KEY, bg.DEFAULT_PROFILE)), 0))
        self.bg_profile.currentIndexChanged.connect(lambda _i: self._save(bg.PROFILE_KEY, self.bg_profile.currentData()))
        self.bg_limit = QDoubleSpinBox()
        self.bg_limit.setRange(0.1, 500.0)
        self.bg_limit.setDecimals(1)
        self.bg_limit.setSuffix(" GB")
        self.bg_limit.setValue(float(app_settings.get(project, bg.LIMIT_GB_KEY, bg.DEFAULT_LIMIT_GB)))
        self.bg_limit.editingFinished.connect(lambda: self._save(bg.LIMIT_GB_KEY, float(self.bg_limit.value())))
        layout.addWidget(columns(Field("Speed", self.bg_profile), Field("Disk limit", self.bg_limit)))

        self.order_list = DeckOrderList(bg.deck_order(project))
        self.order_list.reordered.connect(self._on_order)
        self.order_list.itemSelectionChanged.connect(self._sync_buttons)
        layout.addWidget(Field("Order of the decks (drag to change it)", self.order_list))
        self.up_button = Button("Move up", compact=True)
        self.down_button = Button("Move down", compact=True)
        self.restore_button = Button("Restore the default order", compact=True)
        self.up_button.clicked.connect(lambda: self.order_list.move_current(-1))
        self.down_button.clicked.connect(lambda: self.order_list.move_current(1))
        self.restore_button.clicked.connect(self._restore_order)
        layout.addWidget(row(self.up_button, self.down_button, self.restore_button, stretch=3))
        layout.addWidget(caption(
            "A deck that fits several entries counts under the highest one. Within a deck, the version and the slides "
            "you last looked at come first. When the disk limit is reached, only the open deck and the five opened "
            "last are still prepared, as far as they fit."))

        self.decks_button = Button("Show decks…", compact=True)
        self.decks_button.setEnabled(hasattr(self._controller(), "show_status"))
        self.decks_button.clicked.connect(self._show_decks)
        layout.addWidget(action_row("Decks and progress", "What is ready and what is outstanding. Untick a deck there to "
                                    "leave it out.", self.decks_button))
        self.bg_clear = Button("Clear…", compact=True)
        self.bg_clear.clicked.connect(self._clear)
        layout.addWidget(action_row("Clear background previews", "They are kept on this computer, outside the project "
                                    "folder, so a sync never carries them.", self.bg_clear))
        self.bg_busy = BusyIndicator()
        layout.addWidget(self.bg_busy)
        layout.addStretch(1)
        self.storage = StorageBar(tokens=lambda: app.theme.tokens)
        layout.addWidget(self.storage)
        self._show_use()
        self._timer = PollTimer(self, REFRESH_MS)       # only while the tab shows
        self._timer.timeout.connect(self._show_use)
        self._timer.start()
        self._sync_buttons()

    def _controller(self):
        return getattr(self.app, "background", None)

    def _save(self, key: str, value) -> None:
        app_settings.set(self.app.project, key, value)
        controller = self._controller()
        if controller is not None:
            controller.settings_changed()
        self._show_use()

    def _show_decks(self) -> None:
        self._controller().show_status(over=self.window())
        self._show_use()

    def _on_order(self, order: list[str]) -> None:
        self._save(bg.DECK_ORDER_KEY, order)
        self._sync_buttons()

    def _restore_order(self) -> None:
        self.order_list.show_order(bg.DECK_ORDER)
        self._on_order(list(bg.DECK_ORDER))

    def _sync_buttons(self) -> None:
        index = self.order_list.currentRow() if self.order_list.selectedItems() else -1
        self.up_button.setEnabled(index > 0)
        self.down_button.setEnabled(0 <= index < self.order_list.count() - 1)
        self.restore_button.setEnabled(self.order_list.order() != list(bg.DECK_ORDER))

    def _show_use(self) -> None:
        self.storage.show_use(self._controller())

    def _clear(self) -> None:
        controller = self._controller()
        if controller is None or controller.store is None:
            return
        if QMessageBox.question(self, "Clear background previews", "Delete all prepared previews? They are rendered again "
                                "when SlideMage is idle.") != QMessageBox.StandardButton.Yes:
            return
        store, renderer = controller.store, controller.renderer
        store.clear()
        self._show_use()
        self.bg_clear.setEnabled(False)
        self.bg_busy.start("Clearing background previews…")
        workspace = store.work_dir

        def purge() -> None:
            store.purge_trash()
            preview_build.prune_unused(workspace, workspace / "build", 0)

        def done(_result, _error) -> None:
            renderer.replan()                       # also when the sheet has closed meanwhile
            if shiboken6.isValid(self):
                self.bg_busy.finish()
                self.bg_clear.setEnabled(True)
        background.run_in_background(purge, done, busy_reason="clearing previews")
