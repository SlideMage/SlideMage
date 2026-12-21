# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The length of new slide ids (slide_ids.py, issue #108): the part of Settings → Project that shows and changes it,
and the sheet that tells the user once that a length is nearly used up or that new slides now get longer ids."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QMessageBox, QVBoxLayout, QWidget

from ... import slide_ids
from ..kit.tokens import SPACE
from ..kit.widgets import Field, ModalSheet, Surface, caption, ignore_unfocused_wheel

EVERYONE = "Everyone who opens this project needs this version of SlideMage or a newer one."


def _usage(used: int, possible: int) -> str:
    return f"{used:,} of {possible:,} ids used ({used * 100 // possible}%)"


class SlideIdSection(Surface):
    """`app` is the window: its project and, if it has one, its log."""

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)
        self.combo = QComboBox()
        self.combo.setAccessibleName("Length of new slide ids")
        ignore_unfocused_wheel(self.combo)
        self.combo.activated.connect(self._on_chosen)
        layout.addWidget(Field("Length of new slide ids", self.combo))
        self.usage = caption()
        layout.addWidget(self.usage)
        layout.addWidget(caption(
            "Slides that exist keep their ids, and ids of different lengths work side by side. Ids of deleted slides "
            f"count as used. At {slide_ids.SWITCH_PERCENT}% SlideMage switches to one more character by itself. "
            f"Before you choose longer ids: {EVERYONE[0].lower()}{EVERYONE[1:]}"))
        self.fill()

    def fill(self) -> None:
        ctx = self.app.project
        occupied = slide_ids.occupied_ids(ctx, slide_ids.read_registry(ctx.slide_ids_csv))
        length = slide_ids.effective_length(occupied, slide_ids.id_length(ctx))
        self.combo.clear()
        for n in range(slide_ids.DEFAULT_LENGTH, max(slide_ids.MAX_LENGTH, length) + 1):
            used_up = slide_ids.used_up(occupied, n)
            self.combo.addItem(f"{n} characters" + (" (used up)" if used_up else ""), n)
            self.combo.model().item(self.combo.count() - 1).setEnabled(not used_up)
        self.combo.setCurrentIndex(self.combo.findData(length))
        self.usage.setText(f"With {length} characters: "
                           f"{_usage(slide_ids.used_ids(occupied, length), slide_ids.possible_ids(length))}.")

    def _on_chosen(self, index: int) -> None:
        length = self.combo.itemData(index)
        try:
            slide_ids.set_id_length(self.app.project, length)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Length of new slide ids", f"Couldn't save the length: {exc}")
        else:
            if (log := getattr(self.app, "log", None)) is not None:
                log(f"New slides get ids of {length} characters")
        self.fill()


class SlideIdNoticeSheet(ModalSheet):
    """`notice` in words. After exec(), `use_longer` says whether the user chose longer ids now (a warning only)."""

    def __init__(self, parent: Optional[QWidget], notice: slide_ids.LengthNotice) -> None:
        super().__init__("New slides get longer ids" if notice.switched else "Slide ids are running out",
                         parent, width=560)
        self.use_longer = False
        if notice.switched:
            text = (f"Nearly all ids of {notice.length - 1} characters are used in this project, so new slides now get "
                    f"ids of {notice.length} characters. Existing slides keep their ids.")
        else:
            text = (f"{_usage(notice.used, notice.possible)} with {notice.length} characters. At "
                    f"{slide_ids.SWITCH_PERCENT}%, SlideMage gives new slides ids of {notice.length + 1} characters "
                    "by itself; you can also start now. Existing slides keep their ids either way.")
        body = Surface()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)
        layout.addWidget(caption(text))
        layout.addWidget(caption(f"With the longer ids: {EVERYONE[0].lower()}{EVERYONE[1:]}"))
        layout.addWidget(caption("You can change the length in Settings, on the Project tab."))
        self.add_tab("", body)
        if notice.switched or notice.length >= slide_ids.MAX_LENGTH:
            self.add_button("OK", kind="primary", role="accept").setDefault(True)
            return
        self.add_button("Not now", role="reject")
        self.longer_button = self.add_button(f"Use {notice.length + 1} characters now", kind="primary")
        self.longer_button.clicked.connect(self._choose_longer)

    def _choose_longer(self) -> None:
        self.use_longer = True
        self.accept()
