# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sheet of the slide list's "Remove section": the heading alone, the section with its slides, or every
section of the deck. Slides are only taken out of the deck; their files stay in the project.
Also the question whether a section goes along with its last slide."""
from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QMessageBox, QRadioButton, QVBoxLayout

from ..kit.tokens import SPACE
from ..kit.widgets import ModalSheet, Surface, caption

HEADING, WITH_SLIDES, ALL_SECTIONS = "heading", "with_slides", "all_sections"


def _slides(n: int) -> str:
    return f"{n} slide" if n == 1 else f"{n} slides"


class RemoveSectionSheet(ModalSheet):
    def __init__(self, parent, title: str, slides: int, sections: int) -> None:
        """After exec(), `choice` is HEADING, WITH_SLIDES or ALL_SECTIONS. A section without slides has no
        WITH_SLIDES option."""
        super().__init__("Remove section", parent, width=480)
        body = Surface()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)
        buttons = QButtonGroup(self)
        self._radios: dict[str, QRadioButton] = {}
        options = [
            (HEADING, f"Only the section “{title}” – its {_slides(slides)} stay in the deck" if slides
             else f"Only the section “{title}”"),
            (WITH_SLIDES, f"The section “{title}” and its {_slides(slides)}"),
            (ALL_SECTIONS, f"All {sections} sections of this deck – every slide stays in the deck"),
        ]
        for key, label in options:
            if (key == ALL_SECTIONS and sections < 2) or (key == WITH_SLIDES and not slides):
                continue
            radio = QRadioButton(label)
            radio.setChecked(key == HEADING)
            buttons.addButton(radio)
            self._radios[key] = radio
            layout.addWidget(radio)
        note = "Slides are only taken out of the deck: their files stay in the project. " if slides else ""
        layout.addWidget(caption(note + "Undo takes the removal back."))
        self.add_tab("", body)
        self.add_button("Cancel", role="reject")
        ok = self.add_button("Remove", kind="primary")
        ok.setDefault(True)
        ok.clicked.connect(self._on_ok)
        self._radios[HEADING].setFocus()
        self.choice = HEADING

    def _on_ok(self) -> None:
        self.choice = next(key for key, radio in self._radios.items() if radio.isChecked())
        self.accept()


def ask_remove_emptied(parent, titles: list[str]) -> bool | None:
    """Whether the sections `titles`, which lose their last slide, go too; None: cancel the whole removal."""
    one = len(titles) == 1
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Remove section" if one else "Remove sections")
    names = ", ".join(f"“{title}”" for title in titles)
    box.setText(f"This leaves the section {names} without slides. Remove the section as well?" if one
                else f"This leaves the sections {names} without slides. Remove the sections as well?")
    remove = box.addButton("Remove section" if one else "Remove sections", QMessageBox.ButtonRole.AcceptRole)
    keep = box.addButton("Keep section" if one else "Keep sections", QMessageBox.ButtonRole.ActionRole)
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(remove)
    box.setEscapeButton(cancel)
    box.exec()
    return {remove: True, keep: False}.get(box.clickedButton())
