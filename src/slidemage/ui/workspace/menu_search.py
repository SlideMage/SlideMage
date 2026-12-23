# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
""""Search anywhere": a label and a search box at the right end of the menu bar, under the window's own buttons.
A click on either opens the command palette (palette.py), where the typing happens. Like the AutoSave switch
(autosave_switch.py) it is a child of the bar placed by hand: it takes the room the menus and that switch leave,
without the label when that is little, and is hidden when there is none. A native menu bar (macOS) is not in the
window: there the window puts it in the top bar (TopBar.host_search)."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMenuBar, QWidget

from ..kit.tokens import SPACE
from ..kit import kit_qss as q
from .autosave_switch import GAP

BOX_WIDTH, NARROW_BOX_WIDTH = 220, 120     # px


class _Box(QLineEdit):
    """Looks like a search field, opens the search: it takes no typing and no focus itself."""

    def __init__(self, open_search: Callable[[], None]) -> None:
        super().__init__()
        self._open = open_search
        self.setObjectName(q.MENU_SEARCH)
        self.setReadOnly(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802 -- Qt's name
        if event.button() == Qt.MouseButton.LeftButton:
            self._open()


class _Label(QLabel):
    def __init__(self, open_search: Callable[[], None]) -> None:
        super().__init__("Search anywhere: ")
        self._open = open_search
        self.setObjectName(q.TOPBAR_LABEL)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._open()


class MenuSearch(QWidget):
    def __init__(self, open_search: Callable[[], None], shortcut: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self.label = _Label(open_search)
        layout.addWidget(self.label)
        self.box = _Box(open_search)
        self.box.setPlaceholderText(shortcut)
        self.box.setAccessibleName("Search anywhere")
        self.box.setFixedWidth(BOX_WIDTH)
        layout.addWidget(self.box)
        self.setToolTip(f"Find commands, slides, decks and text ({shortcut})")
        self._bar: QMenuBar | None = None
        self._beside: QWidget | None = None

    def attach_to(self, bar: QMenuBar, beside: QWidget) -> None:
        """Ride on `bar`, at its right end; `beside` is the widget after its last menu, which has priority."""
        self.setParent(bar)
        self._bar, self._beside = bar, beside
        self.box.setFixedHeight(bar.sizeHint().height() - 6)
        bar.installEventFilter(self)
        beside.installEventFilter(self)      # it grows when an indicator shows
        self.place()
        self.show()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest, QEvent.Type.FontChange,
                            QEvent.Type.StyleChange, QEvent.Type.Polish):
            self.place()
        return False

    def place(self) -> None:
        bar = self._bar
        actions = [a for a in bar.actions() if a.isVisible()]
        if not actions:
            self.hide()
            return
        left = bar.actionGeometry(actions[-1]).right() + GAP + self._beside.sizeHint().width() + GAP
        right = bar.width() - SPACE.md
        for narrow in (False, True):
            self.label.setVisible(not narrow)
            self.box.setFixedWidth(NARROW_BOX_WIDTH if narrow else BOX_WIDTH)
            self.layout().invalidate()
            size = self.layout().sizeHint()
            if left + size.width() <= right:
                self.setGeometry(right - size.width(), (bar.height() - size.height()) // 2, size.width(), size.height())
                self.show()
                return
        self.hide()
