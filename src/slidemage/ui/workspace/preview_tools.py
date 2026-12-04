# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugins' preview tools (Host.add_preview_tool): a toggle button each above the Preview's page and, while one
is on, the plugin's widget laid over the page (PageView), told what the page on show is (plugin_api.PreviewPage).

One tool is on at a time. While it is on the pane's renders measure their page (PreviewPane.set_measure_pages); a page
from the render store is measured from its PDF on a worker. A build or callback that raises is logged, never a crash.
"""
from __future__ import annotations

import logging
from pathlib import Path
from threading import Thread
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ... import preview_raster_client
from ...plugin_api import PreviewPage
from ...plugins import session
from ...slide_protection import slide_kind
from ..kit.tokens import SPACE
from ..kit.widgets import IconButton

log = logging.getLogger(__name__)

MM = 72 / 25.4
DEFAULT_SIZE_PT = (160 * MM, 90 * MM)     # SlideMage's page, until the render on show was measured

PINNED = "A pinned version cannot be drawn on: open the live slide."
PARTNER = "This is the slide in the other language: switch the language to draw on it."
DECK_PAGE = "This slide is typeset from the deck's contents and cannot be drawn on."


def page_of(pane, sizes: dict[Path, tuple[float, float]]) -> Optional[PreviewPage]:
    """The PreviewPage of what `pane` shows; None while no rendered page is on show. `sizes`: PDFs measured so far."""
    shown, target = pane.shown_page(), pane.preview_target()
    if shown is None or target is None:
        return None
    if shown.size is not None:
        size = shown.size
    elif shown.pdf is not None and shown.pdf in sizes:
        size = sizes[shown.pdf]
    else:
        size = DEFAULT_SIZE_PT
    if slide_kind(target.context, shown.source.resolve()) != "current":
        reason = PINNED
    elif pane.shows_partner():
        reason = PARTNER
    elif target.needs_context:
        reason = DECK_PAGE
    else:
        reason = ""
    step = shown.index + 1 if shown.count > 1 else None
    return PreviewPage(shown.source, not reason, reason, (float(size[0]), float(size[1])), shown.text, step)


class _Context:
    """The PreviewToolContext of one tool while it is on."""

    def __init__(self, tools: "PreviewTools") -> None:
        self._tools = tools
        self.callbacks: list[Callable] = []
        self.closed = False

    def page(self) -> Optional[PreviewPage]:
        return None if self.closed else self._tools.page()

    def page_rect(self) -> tuple[float, float, float, float]:
        rect = self._tools.pane.page_view.page_rect()
        return (rect.x(), rect.y(), rect.width(), rect.height())

    def on_page_changed(self, callback: Callable) -> Callable[[], None]:
        self.callbacks.append(callback)

        def stop() -> None:
            if callback in self.callbacks:
                self.callbacks.remove(callback)
        return stop

    def close(self) -> None:
        if not self.closed and self._tools.context is self:
            self._tools.turn_off()


class PreviewTools(QWidget):
    """The row of tool buttons, and the tool that is on (its overlay over the pane's PageView)."""

    _measured = Signal(object, object)     # (pdf, size or None), from a worker

    def __init__(self, pane) -> None:
        super().__init__()
        self.pane = pane
        self.buttons: dict[tuple[str, str], IconButton] = {}
        self.context: Optional[_Context] = None
        self.overlay: Optional[QWidget] = None
        self.active: Optional[tuple[str, str]] = None
        self._sizes: dict[Path, tuple[float, float]] = {}
        self._measuring: set[Path] = set()
        self._last: tuple | None = None
        self._measured.connect(self._on_measured)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACE.xs)
        self._tools = {}
        for plugin in session.active():
            for tool in plugin.contributions.preview_tools:
                key = (plugin.id, tool.key)
                self._tools[key] = (plugin, tool)
                button = IconButton(tool.icon, tool.title)
                button.clicked.connect(lambda _=False, key=key: self.toggle(key))
                row.addWidget(button)
                self.buttons[key] = button
        self.setVisible(bool(self.buttons))
        pane.page_shown.connect(self._changed)
        pane.page_view.installEventFilter(self)

    # -- on and off -----------------------------------------------------------------------------------------------

    def toggle(self, key: tuple[str, str]) -> None:
        if self.active == key:
            self.turn_off()
        else:
            self.turn_on(key)

    def turn_on(self, key: tuple[str, str]) -> None:
        self.turn_off()
        plugin, tool = self._tools[key]
        context = _Context(self)
        self.context, self.active = context, key
        self.pane.set_measure_pages(True)
        try:
            widget = tool.build(context)
        except Exception:
            log.exception("preview tool %r of %s failed", tool.key, plugin.id)
            self.context, self.active = None, None
            self.pane.set_measure_pages(False)
            return
        page_view = self.pane.page_view
        widget.setParent(page_view)
        widget.setGeometry(page_view.rect())
        widget.show()
        widget.raise_()
        widget.setFocus()
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), widget)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(self.turn_off)
        self.overlay = widget
        self.buttons[key].set_active(True)
        self._last = None
        self._changed()

    def turn_off(self) -> None:
        context, overlay, key = self.context, self.overlay, self.active
        self.context, self.overlay, self.active, self._last = None, None, None, None
        if context is not None:
            context.closed = True
            context.callbacks.clear()
        if overlay is not None:
            overlay.hide()
            overlay.deleteLater()
        if key is not None:
            self.buttons[key].set_active(False)
            self.pane.set_measure_pages(False)

    # -- what the page is ----------------------------------------------------------------------------------------

    def page(self) -> Optional[PreviewPage]:
        page = page_of(self.pane, self._sizes)
        shown = self.pane.shown_page()
        if shown is not None and shown.size is None and shown.pdf is not None and shown.pdf not in self._sizes:
            self._measure(shown.pdf)
        return page

    def _measure(self, pdf: Path) -> None:
        if pdf in self._measuring:
            return
        self._measuring.add(pdf)

        def work() -> None:
            try:
                sizes = preview_raster_client.page_sizes(pdf)
            except RuntimeError:
                sizes = []
            self._measured.emit(pdf, sizes[-1] if sizes else None)
        Thread(target=work, daemon=True, name="preview-tool-measure").start()

    def _on_measured(self, pdf: Path, size) -> None:
        self._measuring.discard(pdf)
        if size is not None:
            self._sizes[pdf] = size
            while len(self._sizes) > 64:
                self._sizes.pop(next(iter(self._sizes)))
            self._changed()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.pane.page_view and event.type() == QEvent.Type.Resize and self.overlay is not None:
            self.overlay.setGeometry(self.pane.page_view.rect())
            self._changed()
        return False

    def _changed(self) -> None:
        context = self.context
        if context is None:
            return
        page = self.page()
        state = (page, context.page_rect())
        if state == self._last:
            return
        self._last = state
        for callback in list(context.callbacks):
            if context.closed:
                return
            try:
                callback(page)
            except Exception:
                log.exception("page callback of preview tool %r failed", self.active)
