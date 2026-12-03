# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Find (Ctrl+F) in a presentation (docs/plans/presenter-find.md): a panel laid over the presenter window (with one
screen, over the only window) with a search field and the matching slides as thumbnails, the matches highlighted.

The text cursor stays in the field: Up/Down and Page Up/Down move through the hits, Enter or a double-click jumps to
the chosen one and closes the panel, a single click only selects, Esc closes without moving. While the panel is open
no key and no wheel turn reaches the presentation."""
from __future__ import annotations

import html
from collections.abc import Callable
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from ...presentation.find_index import MIN_QUERY, FindIndex, Hit
from ...presentation.pdf_source import PresentationDeck
from ..kit.tokens import SPACE, STAGE, with_alpha

THUMB_WIDTH = 312         # px of a hit's slide image (240 until the user asked for 30 % more, 2026-12-03)
CONTEXT_LINES = 2         # lines of context under the title line
TEXT_LINES = 1 + CONTEXT_LINES      # under the image: "Slide 14 · step 2 / 3", then the context
SEARCH_DELAY_MS = 150     # the search runs this long after the last key
HIGHLIGHT = QColor(255, 200, 0, 120)
HIT_ROLE = Qt.ItemDataRole.UserRole
Key = Qt.Key


def hit_title(hit: Hit) -> str:
    parts = [f"Slide {hit.slide}"]
    if hit.steps > 1:
        parts.append(f"step {hit.step} / {hit.steps}")
    if hit.in_notes:
        parts.append("in notes")
    if hit.count > 1:
        parts.append(f"{hit.count} matches")
    return " · ".join(parts)


class HitDelegate(QStyledItemDelegate):
    """A hit: the slide with its matches highlighted, its number and step, and a line of context with the match in
    bold."""

    def __init__(self, deck: PresentationDeck, current_slide: Callable[[], int], parent=None) -> None:
        super().__init__(parent)
        self.deck, self.current_slide = deck, current_slide
        self.thumb_height = round(THUMB_WIDTH / deck.aspect)

    def cell(self, font: QFont) -> QSize:
        return QSize(THUMB_WIDTH + 2 * SPACE.md,
                     self.thumb_height + TEXT_LINES * QFontMetrics(font).lineSpacing() + 3 * SPACE.md)

    def sizeHint(self, option, _index) -> QSize:
        return self.cell(option.font)

    def paint(self, painter: QPainter, option, index) -> None:
        hit: Hit = index.data(HIT_ROLE)
        if hit is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        cell = option.rect.adjusted(SPACE.xs, SPACE.xs, -SPACE.xs, -SPACE.xs)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            fill = QColor(STAGE.stage_active)
            fill.setAlpha(90)
            painter.fillRect(cell, fill)
        thumb = QRect(cell.x() + (cell.width() - THUMB_WIDTH) // 2, cell.y() + SPACE.sm, THUMB_WIDTH, self.thumb_height)
        ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        image = self.deck.render_thumbnail(hit.page, round(THUMB_WIDTH * ratio), round(self.thumb_height * ratio))
        if image is not None:
            painter.drawImage(QRectF(thumb), image)
        for x0, y0, x1, y1 in hit.boxes:
            painter.fillRect(QRectF(thumb.x() + x0 * thumb.width(), thumb.y() + y0 * thumb.height(),
                                    (x1 - x0) * thumb.width(), (y1 - y0) * thumb.height()), HIGHLIGHT)
        if selected or hit.slide == self.current_slide():
            pen = QPen(QColor(STAGE.stage_active if selected else STAGE.stage_muted), 3 if selected else 1)
            painter.setPen(pen)
            painter.drawRect(thumb.adjusted(-1, -1, 0, 0))
        metrics = QFontMetrics(option.font)
        line = QRect(cell.x() + SPACE.sm, thumb.bottom() + SPACE.sm, cell.width() - 2 * SPACE.sm, metrics.height())
        painter.setPen(QColor(STAGE.stage_text))
        title = hit_title(hit) + ("  (showing now)" if hit.slide == self.current_slide() else "")
        painter.drawText(line, Qt.AlignmentFlag.AlignLeft, metrics.elidedText(title, Qt.TextElideMode.ElideRight, line.width()))
        area = QRect(line.x(), line.bottom() + 1, line.width(), CONTEXT_LINES * metrics.lineSpacing())
        self._context(painter, option.font, area, hit.context)
        painter.restore()

    @staticmethod
    def context_html(font: QFont, width: int, context: tuple[str, str, str]) -> str:
        """The context as rich text: the match in bold, so much text before it that the match starts on the first
        line (the rest wraps onto the next ones)."""
        before, match, after = context
        before = QFontMetrics(font).elidedText(before, Qt.TextElideMode.ElideLeft, round(width * 0.7)) if before else ""
        return (f"<span style='color:{STAGE.stage_muted}'>{html.escape(before)}</span>"
                f"<b style='color:{STAGE.stage_text}'>{html.escape(match)}</b>"
                f"<span style='color:{STAGE.stage_muted}'>{html.escape(after)}</span>")

    @classmethod
    def _context(cls, painter: QPainter, font: QFont, area: QRect, context: tuple[str, str, str]) -> None:
        document = QTextDocument()
        document.setDefaultFont(font)
        document.setDocumentMargin(0)
        document.setTextWidth(area.width())
        document.setHtml(cls.context_html(font, area.width(), context))
        painter.translate(area.topLeft())
        document.drawContents(painter, QRectF(0, 0, area.width(), area.height()))      # whole lines only
        painter.translate(-area.topLeft())


class FindPanel(QWidget):
    jump = Signal(object)            # the Hit chosen
    notes_toggled = Signal(bool)

    def __init__(self, host: QWidget, deck: PresentationDeck, *, notes: bool,
                 current_slide: Callable[[], int]) -> None:
        super().__init__(host)
        self.host, self.deck = host, deck
        self.index: Optional[FindIndex] = None
        self.failed = False
        self.progress = (0, deck.page_count)
        self.hits: list[Hit] = []
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"FindPanel {{ background: {with_alpha(STAGE.stage_scrim, 170)}; }}")
        self.card = QFrame(self)
        self.card.setObjectName("findCard")
        self.card.setStyleSheet(f"#findCard {{ background: {STAGE.stage_panel}; border-radius: 8px; }} "
                                f"QLabel, QCheckBox {{ color: {STAGE.stage_text}; }}")
        column = QVBoxLayout(self.card)
        column.setContentsMargins(SPACE.xl, SPACE.xl, SPACE.xl, SPACE.xl)
        column.setSpacing(SPACE.md)
        row = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setPlaceholderText("Find in the slides")
        self.field.setClearButtonEnabled(True)
        self.field.setMinimumWidth(320)
        row.addWidget(self.field, 1)
        self.notes_switch = QCheckBox("Search notes too")
        self.notes_switch.setChecked(notes)
        self.notes_switch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.notes_switch.setVisible(deck.has_notes)
        row.addWidget(self.notes_switch)
        self.count = QLabel("")
        row.addWidget(self.count)
        self.close_button = QToolButton()
        self.close_button.setText("✕")
        self.close_button.setToolTip("Close (Esc)")
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(self.close_button)
        column.addLayout(row)
        self.status = QLabel("")
        self.status.setStyleSheet(f"color: {STAGE.stage_muted};")
        column.addWidget(self.status)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(True)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setStyleSheet(f"QListWidget {{ background: {STAGE.stage_canvas}; border: none; }}")
        self.delegate = HitDelegate(deck, current_slide, self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.setGridSize(self.delegate.cell(self.list.font()))
        column.addWidget(self.list, 1)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(SEARCH_DELAY_MS)
        self.timer.timeout.connect(self.search)
        self.field.textChanged.connect(lambda _text: self.timer.start())
        self.field.installEventFilter(self)
        self.notes_switch.toggled.connect(self._notes_changed)
        self.close_button.clicked.connect(self.close_panel)
        self.list.itemDoubleClicked.connect(lambda item: self.choose(item.data(HIT_ROLE)))
        host.installEventFilter(self)
        self.hide()

    # -- showing ------------------------------------------------------------------------

    def open(self) -> None:
        """Show the panel over its window with the last query selected, the hits refreshed."""
        self._fit()
        self.show()
        self.raise_()
        self.field.setFocus()
        self.field.selectAll()
        self.search()

    def close_panel(self) -> None:
        self.timer.stop()
        self.hide()
        self.host.setFocus()

    def _fit(self) -> None:
        self.setGeometry(self.host.rect())
        margin_x, margin_y = max(SPACE.xl, self.width() // 12), max(SPACE.xl, self.height() // 12)
        self.card.setGeometry(self.rect().adjusted(margin_x, margin_y, -margin_x, -margin_y))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.host and event.type() == QEvent.Type.Resize and self.isVisible():
            self._fit()
        elif watched is self.field and event.type() == QEvent.Type.KeyPress:
            return self._key(event)
        return False

    # -- the index ----------------------------------------------------------------------

    def set_progress(self, done: int, total: int) -> None:
        self.progress = (done, total)
        if self.index is None and self.isVisible():
            self._show_status()

    def set_index(self, index: Optional[FindIndex]) -> None:
        """The finished index, or None when it could not be built."""
        self.index, self.failed = index, index is None
        if self.isVisible():
            self.search()

    # -- searching ----------------------------------------------------------------------

    def search(self) -> None:
        self.timer.stop()
        query = self.field.text()
        self.hits = (self.index.search(query, self.notes_switch.isChecked() or not self.deck.has_notes)
                     if self.index is not None else [])
        self.list.clear()
        for hit in self.hits:
            item = QListWidgetItem()
            item.setData(HIT_ROLE, hit)
            item.setToolTip(f"{hit_title(hit)}\n{''.join(hit.context)}")
            self.list.addItem(item)
        if self.hits:
            self.list.setCurrentRow(0)
        self._show_status()

    def _show_status(self) -> None:
        query = self.field.text().strip()
        count = len(self.hits)
        self.count.setText("" if not count else f"{count} slide{'s' if count != 1 else ''}")
        if self.failed:
            text = "Find is not available for this PDF."
        elif self.index is None:
            done, total = self.progress
            text = f"Reading the slides… {done} / {total}"
        elif len(query) < MIN_QUERY:
            text = "Type at least two letters."
        elif not count:
            text = f"No slide contains “{query}”."
        else:
            text = "Up/Down: choose · Enter: show it · Esc: close"
        self.status.setText(text)

    def _notes_changed(self, on: bool) -> None:
        self.notes_toggled.emit(on)
        self.search()
        self.field.setFocus()

    def choose(self, hit: Optional[Hit]) -> None:
        if hit is None:
            return
        self.close_panel()
        self.jump.emit(hit)

    # -- keys, wheel and mouse ----------------------------------------------------------

    def _move(self, step: int) -> None:
        if self.hits:
            self.list.setCurrentRow(max(0, min(len(self.hits) - 1, self.list.currentRow() + step)))
            self.list.scrollToItem(self.list.currentItem())

    def _per_page(self) -> int:
        grid = self.list.gridSize()
        viewport = self.list.viewport().size()
        return max(1, viewport.width() // max(1, grid.width())) * max(1, viewport.height() // max(1, grid.height()))

    def _key(self, event) -> bool:
        key, ctrl = event.key(), bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if key == Key.Key_Escape:
            self.close_panel()
        elif key in (Key.Key_Return, Key.Key_Enter):
            if self.timer.isActive():
                self.search()           # Enter right after typing: the hits for what was typed
            item = self.list.currentItem()
            self.choose(item.data(HIT_ROLE) if item is not None else None)
        elif key == Key.Key_Down:
            self._move(1)
        elif key == Key.Key_Up:
            self._move(-1)
        elif key == Key.Key_PageDown:
            self._move(self._per_page())
        elif key == Key.Key_PageUp:
            self._move(-self._per_page())
        elif key == Key.Key_F and ctrl:
            self.field.selectAll()
        else:
            return False
        return True

    def keyPressEvent(self, event) -> None:
        event.accept()                  # never on to the presentation's window

    def wheelEvent(self, event) -> None:
        event.accept()

    def mousePressEvent(self, event) -> None:
        if not self.card.geometry().contains(event.position().toPoint()):
            self.close_panel()          # a click beside the card closes, as Esc does
        event.accept()
