# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""A layout that puts its widgets side by side and wraps them to the next line when the row is full (Qt's
"flow layout" example, trimmed): the assistant header's task buttons. TitleFlowLayout is its form for a title with
buttons at the right (Settings → Extensions)."""
from __future__ import annotations

from PySide6.QtCore import QMargins, QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget

from .tokens import SPACE
from .widgets import Surface


class FlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None, spacing: int = SPACE.sm) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _place(self, rect: QRect, *, apply: bool) -> int:
        """Lay the items out in `rect`; the height used."""
        margins: QMargins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line_height = area.x(), area.y(), 0
        for item in self._items:
            size = item.sizeHint()
            if x > area.x() and x + size.width() > area.right() + 1:
                x, y, line_height = area.x(), y + line_height + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), size))
            x += size.width() + self.spacing()
            line_height = max(line_height, size.height())
        return y + line_height - rect.y() + margins.bottom()


class TitleFlowLayout(FlowLayout):
    """A title line: the widgets added with addWidget at the left, those added with add_trailing at the right. When
    they do not all fit on one line, the trailing ones go to the lines below, and each group wraps as a FlowLayout
    does. The widgets of a line keep their own height and are centered in it."""

    def __init__(self, parent: QWidget | None = None, spacing: int = SPACE.md) -> None:
        super().__init__(parent, spacing)
        self._trailing: list[QWidget] = []

    def add_trailing(self, widget: QWidget) -> None:
        self._trailing.append(widget)
        self.addWidget(widget)

    def sizeHint(self) -> QSize:
        """Everything on one line."""
        sizes = [item.sizeHint() for item in self._items if not item.isEmpty()]
        width = sum(size.width() for size in sizes) + self.spacing() * max(0, len(sizes) - 1)
        margins = self.contentsMargins()
        return QSize(width + margins.left() + margins.right(),
                     max((size.height() for size in sizes), default=0) + margins.top() + margins.bottom())

    def _place(self, rect: QRect, *, apply: bool) -> int:
        margins: QMargins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        shown = [item for item in self._items if not item.isEmpty()]
        one_line = self.sizeHint().width() <= rect.width()
        lines: list[list[tuple[QLayoutItem, int, QSize]]] = [[]]        # (item, x, size)
        x, trailing_before = area.x(), False
        for item in shown:
            size = item.sizeHint()
            size.setWidth(max(item.minimumSize().width(), min(size.width(), area.width())))
            trailing = item.widget() in self._trailing
            starts_group = trailing and not trailing_before and not one_line
            if lines[-1] and (starts_group or x + size.width() > area.right() + 1):
                lines.append([])
                x = area.x()
            lines[-1].append((item, x, size))
            x += size.width() + self.spacing()
            trailing_before = trailing
        y = area.y()
        for number, line in enumerate(lines):
            height = max((size.height() for _, _, size in line), default=0)
            if apply:
                spare = area.right() + 1 - (line[-1][1] + line[-1][2].width()) if line and one_line else 0
                for item, left, size in line:
                    if item.widget() in self._trailing:
                        left += spare
                    item.setGeometry(QRect(QPoint(left, y + (height - size.height()) // 2), size))
            y += height + (self.spacing() if number < len(lines) - 1 else 0)
        return y - rect.y() + margins.bottom()


def title_line(leading: list[QWidget], trailing: list[QWidget]) -> Surface:
    """A widget holding `leading` and `trailing` in a TitleFlowLayout."""
    box = Surface()
    layout = TitleFlowLayout(box)
    for widget in leading:
        layout.addWidget(widget)
    for widget in trailing:
        layout.add_trailing(widget)
    return box

