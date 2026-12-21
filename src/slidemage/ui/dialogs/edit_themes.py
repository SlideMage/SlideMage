# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Edit themes window (Project > Edit themes…): the themes of the project folder, the downloaded ones and a button
for a new one. The sheet only says what was chosen (`choice`); window._on_edit_themes does it, with the same functions
the buttons of Settings > Extensions > Themes use. Also the "New theme" questions, which both places ask."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ... import slide_templates, themes
from ..kit import kit_qss as q
from ..kit.flow import title_line
from ..kit.tokens import SPACE
from ..kit.widgets import Button, Card, ModalSheet, Surface, caption

EDIT, COPY, NEW = "edit", "copy", "new"


def ask_new_theme(parent: QWidget, root: Path) -> Optional[tuple[str, str, str]]:
    """(key, name, start) from a small dialog that checks the key as it is typed; None when canceled. The dialog is
    kept on `parent` as `_new_theme_dialog`, for tests."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("New theme")
    form = QFormLayout(dialog)
    name = QLineEdit()
    name.setMaxLength(40)
    name.setPlaceholderText("My University")
    key = QLineEdit()
    key.setMaxLength(32)
    key.setPlaceholderText("my-university")
    start = QComboBox()
    for value, label in themes.SHIPPED_STARTS:
        start.addItem(label, value)
    problem = caption("", "error")
    form.addRow("Name", name)
    form.addRow("Key (file name)", key)
    form.addRow("Start from", start)
    form.addRow(problem)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    typed = {"key": False}

    def name_changed(text: str) -> None:
        if not typed["key"]:
            key.setText(re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32])

    def check() -> None:
        why = themes.check_new_key(key.text().strip(), root) if key.text().strip() else ""
        problem.setText(why)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(key.text().strip()) and not why)

    name.textEdited.connect(name_changed)
    key.textEdited.connect(lambda _t: typed.__setitem__("key", True))
    key.textChanged.connect(lambda _t: check())
    check()
    parent._new_theme_dialog = dialog
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return key.text().strip(), name.text().strip(), start.currentData()


class EditThemesSheet(ModalSheet):
    """`choice`, once accepted: (EDIT, template path), (COPY, key) or (NEW, (key, name, start))."""

    def __init__(self, parent, root: Path) -> None:
        super().__init__("Edit themes", parent, width=680)
        self.choice: Optional[tuple[str, object]] = None
        self._root_folder = root
        self.local_buttons: dict[str, Button] = {}          # by theme key
        self.downloaded_buttons: dict[str, Button] = {}

        body = Surface()
        page = QVBoxLayout(body)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(SPACE.sm)
        self._build_local(page)
        page.addSpacing(SPACE.xl)
        self._build_downloaded(page)
        page.addStretch(1)
        self.add_tab("", body, scroll=True)
        self.add_button("Close", role="reject")
        self.new_button = self.add_button("New theme…", kind="primary")
        self.new_button.setToolTip("Make a theme of your own in this project from one SlideMage ships")
        self.new_button.clicked.connect(self._new)

    def _build_local(self, page: QVBoxLayout) -> None:
        page.addWidget(_heading("In this project"))
        found = slide_templates.personal_themes(self._root_folder)
        for theme in found:
            button = self._row(page, theme.name, theme.key, "Edit", (EDIT, theme.path))
            self.local_buttons[theme.key] = button
        if not found:
            page.addWidget(caption("No themes in the project folder yet."))

    def _build_downloaded(self, page: QVBoxLayout) -> None:
        page.addWidget(_heading("Downloaded"))
        found = themes.installed()
        if not found:
            page.addWidget(caption("No themes are installed."))
            return
        page.addWidget(caption("A copy goes into the project folder, and the project's decks use it instead of the "
                               "downloaded theme."))
        for theme in found:
            name = theme.manifest.name if theme.manifest else theme.key
            copy = self._root_folder / themes.template_file(theme.key)
            if copy.is_file():
                button = self._row(page, name, theme.key, "Edit copy", (EDIT, copy))
            elif theme.problem:
                self._row(page, name, theme.key, "", None, f"Not usable: {theme.problem}")
                continue
            else:
                button = self._row(page, name, theme.key, "Copy and edit", (COPY, theme.key))
            self.downloaded_buttons[theme.key] = button

    def _row(self, page: QVBoxLayout, name: str, key: str, text: str, choice, note: str = "") -> Optional[Button]:
        card = Card()
        card.layout().setContentsMargins(SPACE.md, SPACE.md, SPACE.md, SPACE.md)
        title = QLabel(name)
        title.setObjectName(q.ROW_NAME)
        button = None
        if choice is not None:
            button = Button(text, compact=True)
            button.clicked.connect(lambda _checked=False: self._choose(choice))
        template = caption(f"template {key}")
        template.setWordWrap(False)         # squeezed by the button it broke at the key's hyphen
        card.layout().addWidget(title_line([title, template], [button] if button else []))
        if note:
            card.layout().addWidget(caption(note, "error"))
        page.addWidget(card)
        return button

    def _choose(self, choice: tuple[str, object]) -> None:
        self.choice = choice
        self.accept()

    def _new(self) -> None:
        values = ask_new_theme(self, self._root_folder)
        if values is not None:          # canceled: the window stays
            self._choose((NEW, values))


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName(q.FIELD_LABEL)
    return label
