# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugins' preview tools (Host.add_preview_tool): a toggle button each above the Preview's page and, while one
is on, the plugin's widget laid over the page (PageView), told what the page on show is (plugin_api.PreviewPage).

One tool is on at a time. While it is on the pane's renders measure their page, its size, its words and its images
(PreviewPane.set_measure_pages); a page from the render store is measured from its PDF on a worker. The words are
matched with the text the page was rendered from (page_words.match) once per page, the images with its image commands
(page_images.match), once a worker has read the sizes of the files these name. A build or callback that raises is
logged, never a crash.
"""
from __future__ import annotations

import logging
from pathlib import Path
from threading import Thread
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ... import page_images, page_words, preview_raster_client, theme_colors
from ...deck_editor import VIEW_PRESENTER
from ...plugin_api import PageImage, PageWord, PreviewPage
from ...plugins import session
from ...slide_protection import manual_reason, slide_kind
from ..kit.tokens import SPACE
from ..kit.widgets import IconButton

log = logging.getLogger(__name__)

MM = 72 / 25.4
DEFAULT_SIZE_PT = (160 * MM, 90 * MM)     # SlideMage's page, until the render on show was measured

PINNED = "A pinned version cannot be drawn on: open the live slide."
PARTNER = "This is the slide in the other language: switch the language to draw on it."
DECK_PAGE = "This slide is typeset from the deck's contents and cannot be drawn on."
NOTES_PAGE = "This page shows the slide beside its notes: switch View as to Instructor to draw on it."


def page_colors(pane, view: str) -> dict[str, str]:
    """The colors the page on show is typeset with: the open deck's theme and color mode in `view` (the state's view
    when the render does not say), else the project's template. {} when they cannot be read."""
    try:
        deck = getattr(pane.state, "deck", None)
        return theme_colors.deck_swatches(pane.state.project, deck.text if deck is not None else None,
                                          view or getattr(pane.state, "view", None))
    except Exception:
        log.exception("the page's colors could not be read")
        return {}


def page_of(pane, sizes: dict[Path, tuple], colors: Callable[[str], dict[str, str]] | None = None,
            matched: Callable[[tuple, Optional[str]], tuple[PageWord, ...]] = page_words.match,
            placed: Callable[[tuple, Optional[str], Path], Optional[tuple[PageImage, ...]]] | None = None,
            ) -> Optional[PreviewPage]:
    """The PreviewPage of what `pane` shows; None while no rendered page is on show. `sizes`: PDFs measured so far,
    {pdf: preview_raster_client.page_layout(pdf)}; `colors(view)`: the page colors (default page_colors, read every
    time); `matched(raw words, text)`: the page's words with their places in the text (default page_words.match);
    `placed(raw images, text, project folder)`: its images likewise, None while they are not known (default: never)."""
    shown, target = pane.shown_page(), pane.preview_target()
    if shown is None or target is None:
        return None
    measured = sizes.get(shown.pdf) if shown.pdf is not None else None
    if measured is not None and not 0 <= shown.index < len(measured):
        measured = None
    if shown.size is not None:
        size = shown.size
    elif measured is not None:
        size = measured[shown.index][0]
    else:
        size = DEFAULT_SIZE_PT
    raw = shown.words if shown.words is not None else measured[shown.index][1] if measured is not None else None
    pictures = shown.images if shown.images is not None else measured[shown.index][2] if measured is not None else None
    if slide_kind(target.context, shown.source.resolve()) != "current":
        reason = PINNED
    elif manual := manual_reason(target.context, shown.source.resolve()):
        reason = manual
    elif pane.shows_partner():
        reason = PARTNER
    elif target.needs_context:
        reason = DECK_PAGE
    elif shown.view == VIEW_PRESENTER:
        reason = NOTES_PAGE
    else:
        reason = ""
    step = shown.index + 1 if shown.count > 1 else None
    palette = colors(shown.view) if colors is not None else page_colors(pane, shown.view)
    words = matched(raw, shown.text) if raw is not None else None
    images = placed(pictures, shown.text, target.context.root) if placed is not None and pictures is not None else None
    return PreviewPage(shown.source, not reason, reason, (float(size[0]), float(size[1])), shown.text, step,
                       palette, shown.count or None, words, images)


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

    def render(self) -> None:
        if not self.closed and self._tools.context is self:
            self._tools.pane.render_after_save()

    def word_at(self, x_pt: float, y_pt: float) -> Optional[PageWord]:
        page = self.page()
        return page_words.word_at(page.words, x_pt, y_pt) if page is not None and page.words is not None else None


class PreviewTools(QWidget):
    """The row of tool buttons, and the tool that is on (its overlay over the pane's PageView)."""

    _measured = Signal(object, object)     # (pdf, its pages' layout or None), from a worker
    _media_read = Signal(object)           # {(image file, its time): sizes}, from a worker

    def __init__(self, pane) -> None:
        super().__init__()
        self.pane = pane
        self.buttons: dict[tuple[str, str], IconButton] = {}
        self.context: Optional[_Context] = None
        self.overlay: Optional[QWidget] = None
        self.active: Optional[tuple[str, str]] = None
        self._sizes: dict[Path, list] = {}       # {pdf: preview_raster_client.page_layout(pdf)}
        self._matched: dict[tuple, tuple[PageWord, ...]] = {}
        self._measuring: set[Path] = set()
        self._placed: dict[tuple, tuple[PageImage, ...]] = {}
        self._media: dict[tuple[Path, int], list] = {}     # {(image file, its time): preview_raster_client.media_sizes}
        self._reading: set[tuple[Path, int]] = set()
        self._last: tuple | None = None
        self._colors: dict[tuple, dict[str, str]] = {}
        self._measured.connect(self._on_measured)
        self._media_read.connect(self._on_media_read)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(SPACE.xs)
        self._tools = {}
        self.rebuild()
        stop = session.on_change(self.rebuild)
        self.destroyed.connect(lambda *_: stop())
        pane.page_shown.connect(self._changed)
        pane.page_view.installEventFilter(self)

    def rebuild(self) -> None:
        """One button per preview tool of the active plugins, in their order. Called again when a plugin is loaded
        while SlideMage runs (session.on_change), so a newly installed plugin's tool is there without a restart."""
        tools = {(plugin.id, tool.key): (plugin, tool)
                 for plugin in session.active() for tool in plugin.contributions.preview_tools}
        if self.active is not None and self.active not in tools:
            self.turn_off()
        for key in [key for key in self.buttons if key not in tools]:
            button = self.buttons.pop(key)
            self._row.removeWidget(button)
            button.deleteLater()
        for index, (key, (plugin, tool)) in enumerate(tools.items()):
            if key not in self.buttons:
                button = IconButton(tool.icon, tool.title)
                button.clicked.connect(lambda _=False, key=key: self.toggle(key))
                self.buttons[key] = button
            self._row.insertWidget(index, self.buttons[key])
        self._tools = tools
        self.setVisible(bool(self.buttons))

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
        self._colors.clear()
        self.pane.set_measure_pages(True)
        try:
            widget = tool.build(context)
        except Exception:
            log.exception("preview tool %r of %s failed", tool.key, plugin.id)
            self.context, self.active = None, None
            self.pane.set_measure_pages(False)
            return
        page_view = self.pane.page_view
        page_view.set_zoom_enabled(False)       # the mouse is the tool's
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
            self.pane.page_view.set_zoom_enabled(True)
        if key is not None:
            self.buttons[key].set_active(False)
            self.pane.set_measure_pages(False)

    # -- what the page is ----------------------------------------------------------------------------------------

    def page(self) -> Optional[PreviewPage]:
        page = page_of(self.pane, self._sizes, self._page_colors, self._match, self._place)
        shown = self.pane.shown_page()
        if (shown is not None and (shown.size is None or shown.words is None or shown.images is None) and shown.pdf is not None
                and shown.pdf not in self._sizes):
            self._measure(shown.pdf)
        return page

    def _match(self, raw: tuple, text: Optional[str]) -> tuple[PageWord, ...]:
        """page_words.match, kept per page and text while the tool is on."""
        key = (raw, text)
        if key not in self._matched:
            if len(self._matched) > 32:
                self._matched.clear()
            self._matched[key] = page_words.match(raw, text)
        return self._matched[key]

    def _place(self, raw: tuple, text: Optional[str], root: Path) -> Optional[tuple[PageImage, ...]]:
        """page_images.match, kept per page and text while the tool is on; None while a worker reads the sizes of the
        image files the text names."""
        key = (raw, text, root)
        if key in self._placed:
            return self._placed[key]
        sizes, missing = {}, []
        for path in {image.path for image in page_images.source_images(text)} if raw and text is not None else ():
            file = page_images.file_of(root, path)
            try:
                known = (file, file.stat().st_mtime_ns) if file is not None else None
            except OSError:
                known = None
            if known is None:
                continue
            if known in self._media:
                sizes[path] = self._media[known]
            else:
                missing.append(known)
        if missing:
            self._read_media([known for known in missing if known not in self._reading])
            return None
        if len(self._placed) > 32:
            self._placed.clear()
        self._placed[key] = page_images.match(raw, text, sizes)
        return self._placed[key]

    def _read_media(self, files: list[tuple[Path, int]]) -> None:
        if not files:
            return
        self._reading.update(files)

        def work() -> None:
            try:
                found = preview_raster_client.media_sizes([file for file, _ in files])
            except RuntimeError:
                found = [[] for _ in files]
            self._media_read.emit(dict(zip(files, found)))
        Thread(target=work, daemon=True, name="preview-tool-media").start()

    def _on_media_read(self, sizes: dict) -> None:
        self._reading.difference_update(sizes)
        if len(self._media) > 512:
            self._media.clear()
        self._media.update(sizes)
        self._changed()

    def _page_colors(self, view: str) -> dict[str, str]:
        """page_colors(), kept per deck text and view while the tool is on (a new tool reads them afresh)."""
        deck = getattr(self.pane.state, "deck", None)
        key = (deck.path if deck is not None else None, deck.text if deck is not None else None,
               view or getattr(self.pane.state, "view", None))
        if key not in self._colors:
            if len(self._colors) > 16:
                self._colors.clear()
            self._colors[key] = page_colors(self.pane, view)
        return self._colors[key]

    def _measure(self, pdf: Path) -> None:
        if pdf in self._measuring:
            return
        self._measuring.add(pdf)

        def work() -> None:
            try:
                pages = preview_raster_client.page_layout(pdf)
            except RuntimeError:
                pages = []
            self._measured.emit(pdf, pages or None)
        Thread(target=work, daemon=True, name="preview-tool-measure").start()

    def _on_measured(self, pdf: Path, pages) -> None:
        self._measuring.discard(pdf)
        if pages is not None:
            self._sizes[pdf] = pages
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
