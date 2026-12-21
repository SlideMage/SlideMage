# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Versions window ("Versions" right of "Save as new" above the Preview): a slide as it is now, its saved versions
and its autosaved states (slide_history.py), each rendered when it is chosen, and the way back to one.

A saved version comes back as Slide versions → Make current does it (center.revise "restore": what is current is saved
as a version first). An autosaved state replaces the text in the Source view, one undo step, after the present text was
kept as a state (center.go_back_to). The window is not modal and stays open, so that several can be tried."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from ... import deck_editor, slide_history, slide_language, slide_source, slide_versioning
from ...fileio import read_text_exact
from .. import background
from ..kit import kit_qss as q
from ..kit.tokens import SPACE
from ..kit.widgets import Button, IconButton, caption, text_label
from . import compare_rendered
from .preview_view import PageView, render_context
from .task_card_model import first_error

NOW, VERSION, STATE = "now", "version", "state"
RENDER_DELAY_MS = 250       # moving through the list renders only where one stops


@dataclass(frozen=True)
class Entry:
    kind: str
    path: Path                  # the file with the text; NOW: the slide's current file
    label: str


def entries(project, current: Path) -> list[Entry]:
    """What the window lists for the slide file `current`: now, the saved versions, the autosaved states, each newest
    first."""
    slug = current.name.removesuffix(slide_language.CURRENT_SUFFIX)
    found = [Entry(NOW, current, "Now")]
    for version in reversed(deck_editor.available_versions(project, slug)):
        path = current.with_name(slide_language.frozen_name(slug, version))
        try:
            day = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
        except OSError:
            continue
        found.append(Entry(VERSION, path, f"{slide_versioning.version_label(version)} · {day}"))
    here = slide_history.computer()
    for state in slide_history.states(project, current):
        label = f"Until {state.until:%Y-%m-%d %H:%M}"
        if state.computer not in (None, here):
            label += f" · on {state.computer}"
        found.append(Entry(STATE, state.path, label))
    return found


HEADINGS = {VERSION: "Saved versions", STATE: "Autosaved states"}


class VersionsDialog(QDialog):
    """See the module docstring."""

    def __init__(self, app, current: Path) -> None:
        super().__init__(app)
        self.app, self.path = app, current
        self.setObjectName(q.SHEET)
        self.setModal(False)
        self.setWindowTitle(f"Versions of {slide_language.bare_id(current.name)}")
        self.resize(1040, 640)
        self.setMinimumSize(720, 440)
        self.closed = False
        self._pages: dict[str, list[QPixmap]] = {}          # by text: a state often equals a version
        self._problems: dict[str, str] = {}
        self._wanted: Optional[str] = None                  # the text the page view is about
        self._page = 0
        self._cancel = threading.Event()
        self._worker: Optional[background.Handle] = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(RENDER_DELAY_MS)
        self._timer.timeout.connect(self._render)

        root = QVBoxLayout(self)
        root.setContentsMargins(2 * SPACE.xl, 2 * SPACE.lg, 2 * SPACE.xl, SPACE.s_2xl)
        root.setSpacing(SPACE.xl)
        root.addWidget(text_label(self.windowTitle(), "title"))
        columns = QHBoxLayout()
        columns.setSpacing(SPACE.s_2xl)
        root.addLayout(columns, 1)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumWidth(280)
        self.list.currentItemChanged.connect(lambda *_: self._on_chosen())
        columns.addWidget(self.list, 1)
        right = QVBoxLayout()
        right.setSpacing(SPACE.md)
        columns.addLayout(right, 3)
        self.view = PageView(lambda: self.app.theme.tokens)
        self.view.setAccessibleName("The chosen version, rendered")
        right.addWidget(self.view, 1)
        nav = QHBoxLayout()
        self._previous = IconButton("chevron_left", "Previous page")
        self._next = IconButton("chevron_right", "Next page")
        self._position = caption()
        self._position.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._previous.clicked.connect(lambda: self.step(-1))
        self._next.clicked.connect(lambda: self.step(1))
        nav.addStretch(1)
        for widget in (self._previous, self._position, self._next):
            nav.addWidget(widget)
        nav.addStretch(1)
        right.addLayout(nav)

        footer = QHBoxLayout()
        self.note = caption("Going back to one keeps the present text first.")
        footer.addWidget(self.note, 1)
        self.compare_button = Button("Compare with now")
        self.compare_button.clicked.connect(self._compare)
        self.back_button = Button("Go back to this", "primary")
        self.back_button.clicked.connect(self._go_back)
        close = Button("Close")
        close.clicked.connect(self.reject)
        for button in (close, self.compare_button, self.back_button):
            footer.addWidget(button)
        root.addLayout(footer)
        for key, delta in ((Qt.Key.Key_Left, -1), (Qt.Key.Key_Right, 1)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda delta=delta: self.step(delta))
        self.fill()

    # -- the list ------------------------------------------------------------------

    def fill(self) -> None:
        """List the entries anew, with "Now" chosen: when the window opens, and after going back to one."""
        self.list.blockSignals(True)
        self.list.clear()
        kind = NOW
        for entry in entries(self.app.project, self.path):
            if entry.kind != kind:
                kind = entry.kind
                heading = QListWidgetItem()
                heading.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(heading)
                label = caption(HEADINGS[kind])
                self.list.setItemWidget(heading, label)
                label.ensurePolished()
                heading.setSizeHint(label.sizeHint() + QSize(0, 4 * SPACE.md))      # the list's item padding, and air
            item = QListWidgetItem(entry.label)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._on_chosen()

    def entry(self) -> Optional[Entry]:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def text(self, entry: Entry) -> str:
        if entry.kind == NOW:
            return self.app.center.slide_text(self.path)
        return slide_source.editor_text(read_text_exact(entry.path))[0]

    def _on_chosen(self) -> None:
        self._stop()
        entry = self.entry()
        chosen = entry is not None and entry.kind != NOW
        self.back_button.setEnabled(chosen)
        self.compare_button.setEnabled(chosen)
        self._page, self._wanted = 0, None
        if entry is None:
            return
        try:
            self._wanted = self.text(entry)
        except (OSError, UnicodeDecodeError) as exc:
            self.back_button.setEnabled(False)
            self.compare_button.setEnabled(False)
            self._show_message(f"This text could not be read: {exc}")
            return
        self._show()
        if self._wanted not in self._pages and self._wanted not in self._problems:
            self._timer.start()

    # -- the rendered pages --------------------------------------------------------

    def _render(self) -> None:
        context, text = render_context(self.app, self.path), self._wanted
        if text is None:
            return
        if context is None:
            self._problems[text] = "the slide file was not found"
            self._show()
            return
        target, view, language = context
        cancel = self._cancel = threading.Event()
        request = self.app.center.preview._renders.request(target, text, view, language, self.app.log)
        resolver = self.app.background.renderer.resolver
        self._worker = background.run_in_background(
            lambda: compare_rendered.rendered_pages(request, cancel, resolver),
            lambda pages, error: self._rendered(text, pages, error, cancel), parent=self, cancel=cancel)

    def _rendered(self, text: str, pages, error, cancel: threading.Event) -> None:
        if cancel.is_set():
            return
        pixmaps = []
        for data in pages or []:
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                pixmaps.append(pixmap)
        if error is not None or not pixmaps:
            self._problems[text] = (str(error) or type(error).__name__) if error is not None else "the PDF has no pages"
        else:
            self._pages[text] = pixmaps
        if text == self._wanted:
            self._page = len(pixmaps) - 1 if pixmaps else 0      # fully revealed
            self._show()

    def step(self, delta: int) -> None:
        pages = self._pages.get(self._wanted, [])
        if pages:
            self._page = min(max(self._page + delta, 0), len(pages) - 1)
            self._show()

    def _show(self) -> None:
        pages = self._pages.get(self._wanted)
        if pages is None:
            problem = self._problems.get(self._wanted)
            self._show_message(f"Could not be rendered: {first_error(problem)}" if problem else "Rendering…")
            return
        self._page = min(self._page, len(pages) - 1)
        self.view.show_image(pages[self._page])
        self._position.setText(f"Page {self._page + 1} of {len(pages)}")
        self._previous.setEnabled(self._page > 0)
        self._next.setEnabled(self._page < len(pages) - 1)

    def _show_message(self, message: str) -> None:
        self.view.show_message(message, False)
        self._position.setText("")
        self._previous.setEnabled(False)
        self._next.setEnabled(False)

    # -- the buttons ---------------------------------------------------------------

    def _compare(self) -> None:
        entry = self.entry()
        if entry is not None and compare_rendered.open_compare(
                self.app, self.path, self.text(entry), self.app.center.slide_text(self.path),
                names=(entry.label, "Now")) is None:
            self.note.setText("The slide has exactly this text now.")

    def _go_back(self) -> None:
        entry = self.entry()
        if entry is None or entry.kind == NOW:
            return
        center = self.app.center
        done = (center.revise("restore", [entry.path]) if entry.kind == VERSION
                else center.go_back_to(self.path, self.text(entry)))
        if done and not self.closed:
            self.note.setText(f"The slide is back to “{entry.label}”. The text it had before is in the list.")
            self.fill()

    # -- closing -------------------------------------------------------------------

    def _stop(self) -> None:
        self._timer.stop()
        self._cancel.set()
        if self._worker is not None:
            self._worker.stop(wait_ms=0)
            self._worker = None

    def done(self, result: int) -> None:
        self.closed = True
        self._stop()
        super().done(result)
        self.deleteLater()


def open_versions(app, current: Path) -> VersionsDialog:
    dialog = VersionsDialog(app, current)
    dialog.show()
    return dialog
