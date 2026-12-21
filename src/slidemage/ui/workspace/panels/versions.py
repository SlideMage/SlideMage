# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Slide versions: the focused slide's current text and frozen versions, which deck uses which,
and the actions on them.

* Open: look at a version in the Source view (a frozen one is read-only).
* Make current: restore the selected file through CenterColumn.revise().
* "<deck> uses": pin the open deck's calls of the slide to a version, or let them follow the
  current one again (slide_usage.set_pin(); an edit of the deck, so it can be undone).
* Update Version: make the current content a frozen version through the same revision handler, as the Source view's Update Version button does.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import QHBoxLayout, QMessageBox

from .... import deck_editor, slide_language, slide_source, slide_usage, slide_versioning
from ...kit import kit_qss as q
from ...kit.widgets import Button, PopoverMenu, SegmentedControl
from .base import Row, SidePanel, box, text

CURRENT = "current"   # the pin menu's key for "follow the current version"
LEVELS = (("major", "Major"), ("minor", "Minor"), ("patch", "Patch"))


class SlideVersions(SidePanel):
    key = "versions"
    title = "Slide versions"

    def __init__(self, app, state, actions) -> None:
        super().__init__(app, state, actions)
        self._level = "minor"

    def meta(self) -> str:
        slide = self.id_slug()
        count = len(deck_editor.available_versions(self.app.project, slide)) if slide else 0
        return f"{count} frozen" if count else "none frozen"

    def build(self, id_slug: str) -> None:
        current = slide_language.current_path_for_bare_id(self.app.project, slide_language.bare_id(id_slug))
        if current is None:
            self.body.addWidget(text("The slide's current file was not found.", q.DETAILS_LABEL))
            return
        frozen = list(reversed(deck_editor.available_versions(self.app.project, id_slug)))
        users = self._users(id_slug)
        source = slide_source.read_slide_source(current)[0]
        number = slide_versioning.version_text(source)

        frame, layout = box()
        self._add_version(
            layout, "v" + number if number else "untracked", current,
            "current, the live text" + self._used_by(users.get(None)))
        for version in frozen:
            path = current.parent / slide_language.frozen_name(id_slug, version)
            when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d") if path.is_file() else "?"
            self._add_version(layout, slide_versioning.version_label(version), path, f"frozen {when}" + self._used_by(users.get(version)))
        self.body.addWidget(frame)
        frame, layout = box()
        self._add_pin(layout, id_slug, frozen)
        self._add_freeze(layout, id_slug, source, current)
        self.place(frame, "Edits are saved to the current version.")

    # -- the version list --------------------------------------------------------------

    def _users(self, id_slug: str) -> dict[Optional[str], list[str]]:
        """Version -> the decks that use it (None: the current version, which the decks that follow it use)."""
        users: dict[Optional[str], list[str]] = {}
        for usage in slide_usage.find_usage(self.app.project, id_slug):
            for version in {c.loaded_version for c in usage.calls}:
                users.setdefault(version, []).append(usage.deck.name)
        return users

    @staticmethod
    def _used_by(decks: Optional[list[str]]) -> str:
        return " · used by " + ", ".join(decks) if decks else " · not used"

    def _add_version(self, layout, label: str, path: Path, caption: str) -> None:
        row = Row(layout)
        head = QHBoxLayout()
        head.addWidget(text(label, q.PANEL_MONO))
        head.addStretch(1)
        open_button = Button("Open", "secondary", compact=True)
        open_button.setToolTip("Look at this version in the Source view" + ("" if slide_language.is_current_file(path)
                                                                          else " (read-only)."))
        open_button.clicked.connect(lambda: self._open(path))
        head.addWidget(open_button)
        if not slide_language.is_current_file(path):
            make_current = Button("Make current", "secondary", compact=True)
            make_current.setToolTip("Make this the current version: what is current now is archived first, and "
                                    "the restored content gets a new, higher version number (patch, minor or major, by how far "
                                    "back it goes).")
            make_current.clicked.connect(lambda: self.actions.restore_version(path))
            head.addWidget(make_current)
        row.body.addLayout(head)
        row.add_text(caption, q.PANEL_CAPTION)

    def _open(self, path: Path) -> None:
        if path.is_file():
            # A frozen version always gets a tab of its own, so that it and the current slide can be compared by
            # switching (D10, as Details' Open); the file of the slide file tab on show stays in that tab.
            tab = self._tab()
            if not slide_language.is_current_file(path) or (tab is not None and tab[0] == path):
                self.app.open_slide_editor(path, tab=True)
            else:
                self.app.open_slide_editor(path)
        else:
            QMessageBox.warning(self, "Version not found", f"{path.name} no longer exists.")
            self.refresh()

    # -- the open deck's pin -----------------------------------------------------------

    def _pinnable(self) -> list[deck_editor.SlideCall]:
        return [c for _, c in self.deck_calls() if c.macro in slide_usage.PINNED or c.macro in slide_usage.PINNABLE or c.kept_version]

    def _add_pin(self, layout, id_slug: str, frozen: list[str]) -> None:
        row = Row(layout)
        deck = self.state.deck
        calls = self._pinnable()
        if not self.deck_calls():
            row.add_text(self.not_called_text(), q.DETAILS_LABEL)
            return
        if any(c.kept_version for c in calls) and deck.archived:
            row.add_text(f"{deck.name} is archived and keeps {slide_versioning.version_label(calls[0].loaded_version)}.",
                         q.DETAILS_LABEL)
            return
        if not calls:
            row.add_text(f"{deck.name} always uses the current version of this slide "
                         "(its calls have no pinned form).", q.DETAILS_LABEL)
            return
        pins = {c.loaded_version for c in calls if c.loaded_version is not None}
        following = any(c.loaded_version is None for c in calls)
        shown = CURRENT if not pins else slide_versioning.version_label(next(iter(pins))) if len(pins) == 1 and not following else "mixed"
        line = QHBoxLayout()
        line.addWidget(text(f"{deck.name} uses", q.DETAILS_VALUE), 1)
        button = Button(shown + " ▾", "secondary", compact=True)
        button.clicked.connect(lambda: self._open_pin_menu(button, id_slug, frozen, shown))
        line.addWidget(button)
        row.body.addLayout(line)

    def _open_pin_menu(self, anchor, id_slug: str, frozen: list[str], shown: str) -> None:
        menu = PopoverMenu(self, min_width=180)
        for key, label in [(CURRENT, CURRENT)] + [(v, slide_versioning.version_label(v)) for v in frozen]:
            menu.add_item(key, label, icon="check" if label == shown else "")
        menu.triggered.connect(lambda key: self._set_pin(id_slug, None if key == CURRENT else key))
        menu.closed.connect(menu.deleteLater)
        menu.popup_below(anchor)

    def _set_pin(self, id_slug: str, version: Optional[str]) -> None:
        calls = self._pinnable()
        sources = {c.source or self.state.deck.path for c in calls}
        if len(sources) != 1:
            QMessageBox.information(self, "Choose one source",
                                    "These calls span several source files. Change each call in the slide list.")
            return
        self.actions.edit_deck(
            "Change failed",
            f"{id_slug} in {self.state.deck.name} " + (f"now uses {slide_versioning.version_label(version)}" if version else "follows the current version"),
            lambda path, deck_text: slide_usage.set_pin(path, deck_text, calls, version), source=sources.pop())

    # -- freezing ------------------------------------------------------------------------

    @staticmethod
    def _show_next(freeze: Button, id_slug: str, source: str, current: Path, level: str) -> None:
        """The button names the version it makes, or is off when there is no change to make one of."""
        try:
            new, _base = slide_versioning.update_hint(current, id_slug, source, level)
        except ValueError as exc:
            freeze.setText("Update version")
            freeze.setEnabled(False)
            freeze.setToolTip(str(exc))
            return
        freeze.setText(f"Update version to v{slide_versioning.format_dot(new)}")
        freeze.setEnabled(True)
        freeze.setToolTip("Make the current content a frozen version, which decks can keep using.")

    def _add_freeze(self, layout, id_slug: str, source: str, current: Path) -> None:
        row = Row(layout)
        line = QHBoxLayout()
        freeze = Button("", "primary", compact=True)
        self._show_next(freeze, id_slug, source, current, self._level)
        freeze.clicked.connect(lambda: self.actions.freeze_version(current, self._level))
        levels = SegmentedControl(LEVELS, current=self._level)
        levels.changed.connect(lambda level: self._on_level(level, freeze, id_slug, source, current))
        line.addWidget(freeze)
        line.addWidget(levels)
        line.addStretch(1)
        row.body.addLayout(line)

    def _on_level(self, level: str, freeze: Button, id_slug: str, source: str, current: Path) -> None:
        self._level = level
        self._show_next(freeze, id_slug, source, current, level)
