# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The window's side of background rendering (background_renders.py): it feeds the idle gate with the user's input
and with what keeps the machine busy, tells the store which decks are used and where, shows what is left in a
small chip, and stops everything when the window closes.

The chip stands over the bottom left of the workspace and is there only while there is something to say: previews
being prepared (with how many are left), prepared previews waiting for the user to stop working (and why), or
slides that cannot be rendered; once everything is rendered it says so in green. A deck whose template is nowhere
to be found (no installed theme, no copy in the project) turns it red, and the status window says why. Clicking it,
or the dial beside it, opens the status window: the decks in the order they are worked through, which ones are prepared at all, the
renders running now, the disk space used and the controls: pause, render now, retry the failed slides.
"""
from __future__ import annotations

from collections.abc import Callable

import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from weakref import WeakSet
from typing import Optional

import shiboken6
from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import app_settings, background_renders, compile_records, compiler, idle_gate, render_store
from ...background_renders import BackgroundRenderer
from ...plugins import session
from ...plugins.host import plugin_render_priority
from .. import layout_settings
from ..kit.widgets import Chip
from ..kit.tokens import LIGHT, RADIUS_XS, Tokens
from ..polling import PollTimer

_log = logging.getLogger("slidemage.background")

NO_BACKGROUND_ENV = "SLIDEMAGE_NO_BACKGROUND_PREVIEWS"     # set by the tests: nothing renders by itself
REFRESH_MS = 1000
LAYOUT_KEY = "background_status_dialog"       # in layout.json: the window's geometry and its divider
USE_WIDGET_INPUT_WATCHER = sys.platform.startswith("linux")
MARGIN = 14
INPUT_EVENTS = {QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.KeyPress,
                QEvent.Type.Wheel, QEvent.Type.TouchBegin}


VIEW_COLUMNS = (("instructor", "Instructor"), ("during-course", "During course"), ("after-course", "After course"), ("presenter", "Presenter"))
DIAL_SIZE = 34
BIG_DIAL_SIZE = 88      # the status window's, top right


STARTING_TEXT = "Preview rendering module starting…"
RENDER_INDEFINITELY_TIP = ("Continue Render now mode until all previews have been rendered or until SlideMage is "
                           "restarted.")


def forced_text(seconds: float) -> str:
    """How long "Render now" still lasts: "42 minutes", "1 minute", "less than a minute"."""
    minutes = int(seconds // 60)
    return "less than a minute" if minutes < 1 else f"{minutes} minute{'s' if minutes != 1 else ''}"


def waiting_text(reason: str) -> str:
    """Why nothing renders now, for the dial's tooltip and the status window."""
    return idle_gate.IN_USE_EXPLAINED if reason == idle_gate.IN_USE else f"Waiting: {reason}."


def missing_template_chip(missing: dict) -> str:
    """The chip's text when decks cannot find their template (Progress.missing_templates)."""
    keys = sorted(missing)
    named = f"Theme {keys[0]} not found" if len(keys) == 1 else f"Themes {', '.join(keys)} not found"
    return f"{named} · previews can't be rendered"


def missing_template_text(missing: dict) -> str:
    """Why the decks of a missing template get no background previews, and what to do (status window, tooltip)."""
    lines = []
    for key in sorted(missing):
        decks = missing[key]
        lines.append(f"No theme for the template \"{key}\" is installed and the project includes no "
                     f"SlideMage_template_{key}.tex, so background previews of {', '.join(decks)} cannot be rendered.")
    lines.append("Install the theme under Settings → Plugins → Themes (it is installed per computer), or put the "
                 "template file in the project folder. The previews are rendered once it is found.")
    return "\n".join(lines)


class Dial(QWidget):
    """A ring that fills with the share of the renders that are up to date; the number in it is the percentage.
    Small and clickable in the main window; large, with a % sign and not clickable, in the status window."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None, size: int = DIAL_SIZE, clickable: bool = True,
                 *, tokens: Callable[[], Tokens] = lambda: LIGHT) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self.percent = 0.0
        self.state = "idle"          # idle, working, waiting, done, failed
        self.setFixedSize(QSize(size, size))
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName("Background previews")

    def set_value(self, percent: float, state: str) -> None:
        self.percent, self.state = max(0.0, min(100.0, percent)), state
        self.update()

    def text(self) -> str:
        return f"{int(self.percent)}" + ("%" if self.width() > DIAL_SIZE else "")

    def mousePressEvent(self, event) -> None:      # noqa: N802 -- Qt's name
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def keyPressEvent(self, event) -> None:        # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:          # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = self.palette().windowText().color()
        track = QColor(text)
        track.setAlpha(50)
        tokens = self._tokens()
        colors = {"done": QColor(tokens.ok), "working": QColor(tokens.info), "failed": QColor(tokens.warning)}
        arc = colors.get(self.state, QColor(text))
        if self.state in ("idle", "waiting"):
            arc.setAlpha(150)
        scale = self.width() / DIAL_SIZE
        width = 3 * scale ** 0.5        # the ring grows thinner than the dial, or a large one looks heavy
        rect = QRectF(width, width, self.width() - 2 * width, self.height() - 2 * width)
        painter.setPen(QPen(track, width))
        painter.drawEllipse(rect)
        pen = QPen(arc, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, 90 * 16, -int(self.percent * 3.6 * 16))
        font = QFont(self.font())
        # The tiny progress ring scales its text to leave room for the percent sign.
        font.setPixelSize(round(10 * scale * (0.8 if scale > 1 else 1)))     # room for the % sign
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(text)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())


class StorageBar(QWidget):
    """The disk limit as a bar that the stored previews and then the working files fill, with a legend above it."""

    HEIGHT = 12
    GAP = 2         # between the two parts, so that they are told apart without their colors

    def __init__(self, parent: QWidget | None = None, *, tokens: Callable[[], Tokens] = lambda: LIGHT) -> None:
        super().__init__(parent)
        self._tokens = tokens
        self.previews = self.working = self.limit = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        texts = QHBoxLayout()
        self.legend = QLabel()
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setWordWrap(True)
        texts.addWidget(self.legend, 1)
        self.limit_label = QLabel()
        texts.addWidget(self.limit_label, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(texts)
        layout.addSpacing(self.HEIGHT + 2)      # the bar, see bar_rect

    def colors(self) -> tuple[str, str]:
        """Of the stored previews and of the working files."""
        tokens = self._tokens()
        return tokens.steps[1], tokens.steps[2]

    def set_values(self, previews: int, working: Optional[int], limit: int, *, measuring: bool = True) -> None:
        """All in bytes. `working` is None until the working files were first measured, which reads every folder of
        them: the legend says so instead of claiming 0 GB. `measuring`: whether that is going to happen."""
        unknown = None if working is not None else "calculating…" if measuring else "not calculated"
        working = working or 0
        self.previews, self.working, self.limit = previews, working, limit
        previews_color, working_color = self.colors()
        previews_text = f"Stored previews: {previews / 1024 ** 3:.2f} GB"
        working_text = (f"Working files that speed up rendering: {unknown or f'{working / 1024 ** 3:.2f} GB'} "
                        "(cleared by age or when storage limit reached)")
        used = previews + working
        limit_text = f"Limit usage: {used / 1024 ** 3:.1f} GB of {round(limit / 1024 ** 3, 1):g} GB"
        if unknown:
            limit_text += " without working files"
        elif limit > 0:
            limit_text += f" ({used / limit:.1%})"
        self.legend.setText(f'<span style="color:{previews_color}">■</span> {previews_text}<br>'
                            f'<span style="color:{working_color}">■</span> {working_text}')
        self.limit_label.setText(limit_text)
        self.setAccessibleName(f"{previews_text}. {working_text}. {limit_text}.")
        self.update()

    def show_use(self, controller) -> None:
        """What the previews of `controller` (BackgroundPreviews) take now; hidden when there are none to speak of."""
        renderer, store = getattr(controller, "renderer", None), getattr(controller, "store", None)
        self.setVisible(renderer is not None)
        if renderer is not None:
            self.set_values(store.total_bytes() if store else 0, renderer.work_bytes, renderer.limit_bytes(),
                            measuring=renderer.enabled)

    def bar_rect(self) -> QRectF:
        return QRectF(0, self.height() - self.layout().contentsMargins().bottom() - self.HEIGHT, self.width(), self.HEIGHT)

    def parts(self) -> tuple[float, float]:
        """The shares of the bar the two kinds fill. Between two cleanups they can be a little over the limit
        together: the bar is full then, in their proportion."""
        whole = max(self.limit, self.previews + self.working, 1)
        return self.previews / whole, self.working / whole

    def paintEvent(self, _event) -> None:          # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = self.bar_rect()
        track = self.palette().windowText().color()
        track.setAlpha(38)
        outline = QPainterPath()
        outline.addRoundedRect(rect, RADIUS_XS, RADIUS_XS)
        painter.setClipPath(outline)
        painter.fillRect(rect, track)
        left = rect.left()
        for share, color in zip(self.parts(), self.colors()):
            width = share * rect.width()
            if width > 0:
                painter.fillRect(QRectF(left, rect.top(), max(1.0, width - self.GAP), rect.height()), QColor(color))
            left += width


class StatusDialog(QDialog):
    """Which decks are up to date and which are outstanding, per version, in the order they are worked through.
    Opened from the dial and from the chip. A deck's tick says whether it is prepared in the background."""

    def __init__(self, controller: "BackgroundPreviews", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("Background previews")
        self.setMinimumSize(720, 420)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.summary, 1)
        self.dial = Dial(self, BIG_DIAL_SIZE, clickable=False, tokens=lambda: controller.window.theme.tokens)
        top.addWidget(self.dial, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        self.overall = QProgressBar()
        self.overall.setRange(0, 100)
        for widget in (self.dial, self.overall):        # hidden until the first count: the window must not jump then
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        layout.addWidget(self.overall)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setHeaderLabels(["Deck", *[label for _view, label in VIEW_COLUMNS], "Status"])
        self.tree.headerItem().setToolTip(0, "Ticked decks are prepared in the background.")
        self.tree.itemChanged.connect(self._deck_ticked)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        # The decks and the running renders share the room behind a handle the user can drag: with a fixed
        # height the running list could not be made to show every render that runs at once.
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.tree)
        self.lower = lower = QWidget()
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        self.running_title = QLabel()
        lower_layout.addWidget(self.running_title)
        self.running = QTreeWidget()
        self.running.setRootIsDecorated(False)
        self.running.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.running.setHeaderLabels(["Deck", "Slide", "Version", "Language", "For", "Running"])
        running_header = self.running.header()
        running_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (0, 2, 3, 4, 5):
            running_header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        lower_layout.addWidget(self.running, 1)
        self.split.addWidget(lower)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([300, 120])
        layout.addWidget(self.split, 1)
        self.storage = StorageBar(self, tokens=lambda: controller.window.theme.tokens)
        layout.addWidget(self.storage)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QHBoxLayout()
        self.pause = QPushButton()
        self.pause.clicked.connect(lambda: (controller.toggle_pause(), self.refresh()))
        self.render_now = QPushButton("Render now")
        self.render_now.clicked.connect(self._on_render_now)
        self.render_indefinitely = QPushButton("Render indefinitely")       # only while "Render now" runs on time
        self.render_indefinitely.setToolTip(RENDER_INDEFINITELY_TIP)
        self.render_indefinitely.clicked.connect(lambda: (controller.render_indefinitely(), self.refresh()))
        self.failures = QPushButton("Failed slides…")
        self.failures.clicked.connect(controller.show_failures)
        self.retry = QPushButton("Try failed slides again")
        self.retry.clicked.connect(lambda: (controller.retry_failed(), self.refresh()))
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        for button in (self.pause, self.render_now, self.render_indefinitely, self.failures, self.retry):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self._timer = PollTimer(self, REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self._restore_layout()
        self.refresh()

    def _restore_layout(self) -> None:
        """The size, place and divider of the last time, kept per computer (layout.json in the app's config folder)."""
        saved = layout_settings.get(LAYOUT_KEY)
        if not isinstance(saved, dict):
            return
        geometry = saved.get("geometry")
        if isinstance(geometry, str) and self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii", "ignore"))):
            if not any(self.frameGeometry().intersects(screen.availableGeometry()) for screen in QApplication.screens()):
                self.resize(self.minimumSize().expandedTo(self.sizeHint()))      # its screen is gone: the default place
        sizes = saved.get("split")
        if isinstance(sizes, list) and len(sizes) == 2 and all(isinstance(n, int) and n > 0 for n in sizes):
            self.split.setSizes(sizes)

    def _save_layout(self) -> None:
        saved = layout_settings.get(LAYOUT_KEY)
        split = saved.get("split") if isinstance(saved, dict) else None
        if not self.running.isHidden():             # with nothing running the lower part is squeezed: not the user's choice
            split = [int(n) for n in self.split.sizes()]
        layout_settings.set(LAYOUT_KEY, {"geometry": self.saveGeometry().toBase64().data().decode("ascii"),
                                         **({"split": split} if split else {})})

    @staticmethod
    def cell(counts: Optional[list]) -> str:
        if not counts:
            return "–"
        total, fresh, failed = counts
        return f"{fresh} / {total}" + (f"  ({failed} failed)" if failed else "")

    def refresh(self) -> None:
        controller = self.controller
        renderer = controller.renderer
        self.storage.show_use(controller)
        if renderer is None:
            self.summary.setText("Background previews are not available.")
            return
        progress = renderer.progress
        self.summary.setText(controller.hover_text())
        self.dial.set_value(progress.percent, controller.dial_state())
        self.overall.setValue(int(progress.percent))
        for widget in (self.dial, self.overall):        # nothing counted yet would read as 100 %
            widget.setVisible(bool(progress.scanned_at))
        off = renderer.decks_off()          # the setting, not the plan: a tick holds before the next plan
        # every deck a render runs for now (several run at once), not only the first of them
        rendering = {entry["deck"] for entry in renderer.running() if entry["deck"]}
        self.tree.blockSignals(True)
        self.tree.clear()
        for deck in progress.decks:
            if deck.off:
                status = "left out"
            elif deck.total == 0:
                status = "no slides"
            elif deck.blocked:
                status = "theme not found"
            elif deck.up_to_date:
                status = "up to date"
            elif deck.left == 0:
                status = f"{deck.failed} failed"
            else:
                status = f"{deck.left} outstanding"
                if deck.deck in rendering or (progress.working and progress.working.startswith(deck.deck + ":")):
                    status += " · rendering"
            item = QTreeWidgetItem([deck.deck, *[self.cell(deck.views.get(view)) for view, _label in VIEW_COLUMNS], status])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked if deck.deck in off else Qt.CheckState.Checked)
            for column in range(1, len(VIEW_COLUMNS) + 1):
                item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.tree.addTopLevelItem(item)
        self.tree.blockSignals(False)
        self._refresh_running(renderer)
        reason = renderer.waiting_because()
        notes = [missing_template_text(progress.missing_templates)] if progress.missing_templates else []
        notes += [waiting_text(reason)] if reason and progress.left else []
        forced = renderer.gate.forced_for()
        indefinitely = renderer.gate.forced_indefinitely()
        if indefinitely:
            notes.append("Render now is on until all previews have been rendered or SlideMage is restarted: the idle "
                         "rules are ignored. Click \"End Render now\" to go back to rendering only while you are away.")
        elif forced:
            notes.append(f"Render now is on: the idle rules are ignored for {forced_text(forced)} more. "
                         "Click \"End Render now\" to go back to rendering only while you are away.")
        self.render_now.setText("End Render now" if forced else "Render now")
        self.render_indefinitely.setVisible(bool(forced) and not indefinitely)
        self.note.setText("\n\n".join(notes))
        self.pause.setText("Resume" if renderer.gate.paused else "Pause")
        self.failures.setVisible(bool(progress.failures))
        self.retry.setVisible(bool(progress.failures))

    def _on_render_now(self) -> None:
        if self.controller.renderer.gate.forced():
            self.controller.stop_render_now()
        else:
            self.controller.render_now()
        self.refresh()

    def _deck_ticked(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 0:
            self.controller.set_deck_enabled(item.text(0), item.checkState(0) == Qt.CheckState.Checked)

    def _refresh_running(self, renderer) -> None:
        """One row per render running now (several run at once); the title says how many may and why not more."""
        from ... import background_renders

        running = renderer.running()
        allowed, load = renderer.capacity()
        title = f"Running now: {len(running)} of up to {allowed}"
        if load is not None:
            title += f" · processor {round(load * 100)}% busy"
            if running and len(running) < allowed and load >= background_renders.CPU_LIMIT:
                title += f" (more start below {round(background_renders.CPU_LIMIT * 100)}%)"
        self.running_title.setText(title)
        labels = dict(VIEW_COLUMNS)
        self.running.clear()
        for entry in running:
            seconds = int(entry["seconds"])
            item = QTreeWidgetItem([entry["deck"] or "–", entry["slide"], labels.get(entry["view"], entry["view"]),
                                    entry["language"], entry["kind"], f"{seconds // 60}:{seconds % 60:02d}"])
            item.setTextAlignment(5, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.running.addTopLevelItem(item)
        self.running.setVisible(bool(running))
        # nothing running: the lower part is only its title, and the decks get the rest
        self.lower.setMaximumHeight(16777215 if running else self.running_title.sizeHint().height())

    def done(self, result) -> None:
        self._timer.stop()
        self._save_layout()
        super().done(result)


class _InputWatcher(QObject):
    """Watch input application-wide, using widget filters on Linux.

    On Linux, an application event filter can crash in Shiboken while wrapping
    Qt WebEngine's private focus objects. There, each widget gets its own filter:
    a widget's later children are caught by ChildAdded, and the timer only looks
    at the top-level widgets (menus, popups and dialogs have no parent to send
    ChildAdded). Other platforms keep the application filter without a timer.
    """

    def __init__(self, on_input, parent: QObject) -> None:
        super().__init__(parent)
        self._on_input = on_input
        self._mouse = None
        self._watched = WeakSet()
        self._timer: Optional[QTimer] = None
        if not USE_WIDGET_INPUT_WATCHER:
            QApplication.instance().installEventFilter(self)
            return
        self._cursor = QCursor.pos()
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._poll)
        self._poll()
        self._timer.start()

    def _watch(self, widget: QWidget) -> None:
        if widget in self._watched:
            return
        for each in (widget, *widget.findChildren(QWidget)):
            if each not in self._watched:
                each.installEventFilter(self)
                self._watched.add(each)

    def _poll(self) -> None:
        # Widgets without mouse tracking discard unpressed mouse moves before
        # their filters run. Poll movement while this application is active too.
        cursor = QCursor.pos()
        if cursor != self._cursor and QApplication.activeWindow() is not None:
            self._on_input()
        self._cursor = cursor
        for widget in QApplication.topLevelWidgets():
            self._watch(widget)

    def stop(self) -> None:
        if self._timer is None:
            QApplication.instance().removeEventFilter(self)
            return
        self._timer.stop()
        for widget in self._watched:
            if shiboken6.isValid(widget):
                widget.removeEventFilter(self)
        self._watched.clear()

    def eventFilter(self, watched, event) -> bool:      # noqa: N802 -- Qt's name
        kind = event.type()
        if kind == QEvent.Type.ChildAdded and isinstance(event.child(), QWidget):
            self._watch(event.child())
        if kind not in INPUT_EVENTS:
            return False
        if kind == QEvent.Type.MouseMove:
            # Qt also sends mouse moves of its own when widgets appear or change under a still cursor (the Preview
            # refreshes every few seconds): only the mouse actually moving is "the user is here".
            position = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else None
            moved, self._mouse = position != self._mouse, position
            if not event.spontaneous() or not moved:
                return False
        # A wheel turn reaches SlideMage's windows even while another program has the focus: scrolling the slides
        # counts as using them, so it stops the renders like input in front does.
        if kind == QEvent.Type.Wheel:
            self._on_input(scroll=True)
        else:
            self._on_input()
        return False


class BackgroundPreviews(QObject):
    changed = Signal()      # from any thread: the progress moved
    ingested = Signal()     # from any thread: a deck compile's pages are in the store (the slide list's thumbnails use them)

    def __init__(self, window, central: QWidget, *, autostart: Optional[bool] = None) -> None:
        super().__init__(window)
        self.window = window
        self.project = window.project
        self.store: Optional[render_store.RenderStore] = None
        self.renderer: Optional[BackgroundRenderer] = None
        # The deck usage the sweep orders by (touch_deck) is written here, one write after the other in the order asked:
        # a commit on the GUI thread waited for the store's lock and the disk at every slide clicked.
        self._usage = ThreadPoolExecutor(max_workers=1, thread_name_prefix="deck-usage")
        self.chip = Chip("", "info", pressable=True, parent=central)
        self.chip.setProperty("plain", True)      # a muted status is text on the card, not a black pill in dark mode
        self.chip.hide()
        self.chip.clicked.connect(self.show_status)
        self.dial = Dial(central, tokens=lambda: window.theme.tokens)
        self.dial.hide()
        self.dial.clicked.connect(self.show_status)
        self._status_dialog: Optional[StatusDialog] = None
        self._central = central
        # In the center column's own status row when there is one (laid out, so it never covers the views).
        self._row = getattr(getattr(window, "center", None), "status_row", None)
        if self._row is not None:
            self._row.layout().insertWidget(0, self.dial)
            self._row.layout().insertWidget(1, self.chip)
        central.installEventFilter(self)
        stack = getattr(window, "stack", None)
        if stack is not None:
            stack.installEventFilter(self)
        self._timer = PollTimer(self, REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self.changed.connect(self.refresh)
        try:
            self.store = render_store.RenderStore(self.project)
        except Exception:  # noqa: BLE001 -- no cache folder, no background rendering; the app works without
            return
        self.renderer = BackgroundRenderer(
            self.project, self.store, decks=lambda: window.decks, open_deck=lambda: window.state.deck,
            on_change=self.changed.emit, plugin_soon=plugin_render_priority(session.loaded(), self.project),
            renders=window.center.preview._renders)
        self.renderer.gate._busy = self._busy_reasons
        self._chip_said = None
        compiler.COMPILE_LISTENERS.append(self._on_compiled)
        self._watcher = _InputWatcher(self.renderer.user_active, self)
        # Background renders only while SlideMage is not in front; coming back stops the running ones (v8.52.0).
        app = QApplication.instance()
        app.applicationStateChanged.connect(self._application_state)
        self.renderer.gate.note_focus(app.applicationState() == Qt.ApplicationState.ApplicationActive)
        self.renderer.gate.presenting = lambda: getattr(window, "presentation", None) is not None
        state = window.state
        state.deck_changed.connect(self._deck_opened)
        state.focused_slide_changed.connect(self._slide_focused)
        state.view_changed.connect(lambda view: self._touch(view=view))
        state.language_changed.connect(lambda language: self._touch(language=language))
        window.compile.ended.connect(self.renderer.replan)
        if autostart is None:
            autostart = not os.environ.get(NO_BACKGROUND_ENV)
        if autostart:
            self.renderer.start()
            self._timer.start()
            self.refresh()      # at once: "Preview rendering module starting…" until the first count arrives

    # -- what the gate asks ------------------------------------------------------------------

    def _busy_reasons(self) -> list[str]:
        from ... import busy
        reasons = busy.reasons()
        window = self.window
        if getattr(window, "compile", None) is not None and window.compile.running:
            reasons.append("a compile")
        runner = getattr(getattr(window, "assistant", None), "tasks", None)
        if runner is not None and getattr(runner, "busy", False):
            reasons.append("an AI task")
        preview = getattr(getattr(window, "center", None), "preview", None)
        if preview is not None and getattr(preview, "_busy", False):
            reasons.append("the Preview")
        if QApplication.activeModalWidget() is not None:
            reasons.append("a dialog")
        return reasons

    def _application_state(self, state) -> None:
        if self.renderer is not None:
            self.renderer.window_focus(state == Qt.ApplicationState.ApplicationActive)
            self.refresh()

    # -- what the store is told ----------------------------------------------------------------

    def _deck_opened(self, deck) -> None:
        if deck is None or self.store is None or getattr(deck, "archived", False):
            return          # an archived deck stays selectable but is no longer prepared: no usage row for it
        state = self.window.state
        self._record(deck.name, self.renderer.replan, opened=True, view=state.view, language=state.language)

    def _slide_focused(self, slide_id) -> None:
        deck = self.window.state.deck
        if slide_id and deck is not None and not deck.archived and self.store is not None:
            self._record(deck.name, self.renderer.refocus, slide=slide_id)      # the sweep starts at the slide on screen

    def _touch(self, **fields) -> None:
        deck = self.window.state.deck
        if deck is not None and not deck.archived and self.store is not None:
            self._record(deck.name, self.renderer.refocus, **fields)            # the view or language on screen first

    def _record(self, deck: str, then: Callable[[], None], **fields) -> None:
        """Write the deck's usage (touch_deck) on the usage thread, then call `then` (refocus or replan, which only set a
        flag for the planner thread): the planner reads the new usage once it is committed."""
        store = self.store

        def write() -> None:
            try:
                store.touch_deck(deck, **fields)
            except Exception:  # noqa: BLE001 -- the order of the sweep only; never worth an error in the window
                logging.getLogger(__name__).warning("deck usage of %s not saved", deck, exc_info=True)
                return
            then()

        try:
            self._usage.submit(write)
        except RuntimeError:            # stopped (the window is closing): nothing is rendered any more anyway
            pass

    def wait_for_usage(self, timeout: float = 10.0) -> None:
        """Until the usage writes asked for so far are in the store (tests; stop() waits through shutdown)."""
        try:
            self._usage.submit(lambda: None).result(timeout)
        except RuntimeError:
            pass

    def deck_archived(self, deck) -> None:
        if self.renderer is not None:
            self.renderer.deck_archived(deck)

    def settings_changed(self) -> None:
        if self.renderer is not None:
            self.renderer.settings_changed()
            if self.renderer.enabled and self._timer is not None and not self._timer.isActive():
                self.renderer.start()
                self._timer.start()
        self.refresh()

    def _on_compiled(self, ctx, job, pdf) -> None:
        """A whole-deck compile of this project ended (called on a thread of its own): its slides go to the store, and
        the Preview and the slide list show them as current renders (background_renders.ingest_compile). That
        happens with background rendering switched off too: a deck compile is the most authoritative preview there
        is, and switching the idle rendering off stops the rendering, not the use of renders that exist
        (2026-10-30, direct request: a full Instructor render still left 'Shared Instructor reference' on the slides)."""
        renderer = self.renderer
        if renderer is None or self.store is None or ctx.root != self.project.root:
            return
        record = compile_records.read_record(ctx.build_dir, job.jobname)
        if record is None:
            _log.info("deck compile %s: no compile record, so no pages go to the store", job.jobname)
        if record is not None and renderer.ingest_compile(job, pdf, record):
            self.changed.emit()
            self.ingested.emit()
        if renderer.enabled:
            renderer.replan()          # the slides that need their deck can be typeset in this compile now

    def stop(self) -> None:
        if self._on_compiled in compiler.COMPILE_LISTENERS:
            compiler.COMPILE_LISTENERS.remove(self._on_compiled)
        self._timer.stop()
        if hasattr(self, "_watcher"):
            self._watcher.stop()
            try:
                QApplication.instance().applicationStateChanged.disconnect(self._application_state)
            except (RuntimeError, TypeError):
                pass
        self._usage.shutdown(wait=True)        # the last usage writes, before the store closes
        if self.renderer is not None:
            self.renderer.stop()
        if self.store is not None:
            self.store.close()
            self.store = None

    # -- the chip --------------------------------------------------------------------------------

    def summary(self) -> tuple[str, str]:
        """(text, tone) of the chip; the text is empty when there is nothing to say."""
        renderer = self.renderer
        if renderer is None or not renderer.enabled:
            return "", "muted"
        progress = renderer.progress
        if progress.missing_templates:
            return missing_template_chip(progress.missing_templates), "error"
        left = progress.left
        if left > 0:
            if renderer.sweeping():
                return f"Preparing previews · {left} left", "info"
            reason = renderer.waiting_because()
            if reason == idle_gate.IN_USE:
                return f"Preview rendering waits while you use SlideMage · {left} left", "muted"
            return (f"Preview rendering paused ({reason}) · {left} left" if reason else f"Previews · {left} left"), "muted"
        if progress.failures:
            return f"{progress.failures} slide{'s' if progress.failures != 1 else ''} cannot be rendered", "warning"
        return "All previews are up to date.", "ok_text"

    def hover_text(self) -> str:
        """What the dial's tooltip and the status window's first lines say."""
        renderer = self.renderer
        if renderer is None or not renderer.enabled:
            return "Background previews are switched off (Settings → Background rendering)."
        progress = renderer.progress
        if not progress.scanned_at:
            if renderer.rescanning:
                return "Background previews: counting the stored previews…"
            return "Background previews: looking at your decks…"
        lines = [f"{progress.percent:.0f} % of the previews of your decks are up to date: "
                 f"{progress.fresh} of {progress.total} renders, {progress.decks_up_to_date} of {progress.decks_counted} decks complete."]
        if progress.left:
            lines.append(f"{progress.left} outstanding, in the order of Settings → Background rendering.")
        if progress.failures:
            lines.append(f"{progress.failures} slide{'s' if progress.failures != 1 else ''} cannot be rendered.")
        if progress.missing_templates:
            lines.append(missing_template_text(progress.missing_templates))
        if renderer.sweeping():
            lines.append("Rendering now.")
        elif progress.left and renderer.waiting_because():
            lines.append(waiting_text(renderer.waiting_because()))
        elif not progress.left and not progress.blocked:
            lines.append("Everything is ready.")
        return "\n".join(lines)

    def dial_state(self) -> str:
        progress = self.renderer.progress
        if self.renderer.sweeping():
            return "working"
        if progress.left == 0:
            return "failed" if progress.failures or progress.missing_templates else "done"
        return "waiting"

    def refresh(self) -> None:
        renderer = self.renderer
        if renderer is not None and renderer.enabled and not renderer.progress.scanned_at                 and self._row is not None and self._timer.isActive():
            # Before the first count of the stored previews there is no progress to show: say that the module is on its way.
            self.dial.hide()
            self.chip.set_text(STARTING_TEXT)
            self.chip.set_tone("muted")
            self.chip.show()
            self._row.show()
            return
        if renderer is None or not renderer.enabled or not renderer.progress.scanned_at:
            self.dial.hide()
            self.chip.hide()
            if self._row is not None:
                self._row.hide()
            return
        progress = renderer.progress
        self.dial.set_value(progress.percent, self.dial_state())
        self.dial.setToolTip(self.hover_text() + "\nClick for the decks.")
        self.dial.setAccessibleDescription(self.hover_text())
        text, tone = self.summary()
        if text != self._chip_said:
            self._chip_said = text
            self.renderer.trace(f"chip: {text or '(hidden)'} · dial {self.dial_state()}")
        if text:
            self.chip.set_text(text)
            self.chip.set_tone(tone)
            if self._row is None:       # in the status row the layout sizes it: shrunk here, its text jumped up until the layout ran
                self.chip.adjustSize()
        self.chip.setVisible(bool(text))
        self.dial.show()
        if self._row is not None:
            self._row.show()
        self._place()
        self.dial.raise_()
        if text:
            self.chip.raise_()

    def _place(self) -> None:
        """Bottom left of the center column (not over the slide list's buttons): follows the splitter and the window.
        Only without the center column's status row, which lays the two out itself."""
        if self._row is not None:
            return
        stack = getattr(self.window, "stack", None)
        if stack is not None and stack.isVisible():
            corner = self._central.mapFromGlobal(stack.mapToGlobal(QPoint(0, stack.height())))
            x, y = corner.x() + MARGIN, corner.y() - self.dial.height() - MARGIN
        else:
            x, y = MARGIN, self._central.height() - self.dial.height() - MARGIN
        y = max(MARGIN, y)
        self.dial.move(x, y)
        self.chip.move(x + self.dial.width() + 8, y + max(0, (self.dial.height() - self.chip.height()) // 2))

    def show_status(self, *, over: Optional[QWidget] = None) -> None:
        """The window with every deck's state: opened from the dial and from the chip. With `over` (the Settings sheet,
        which is modal) it opens on top of that window, and closing it, which this waits for, leads back there."""
        if self.renderer is None:
            return
        if over is not None:
            if self._status_dialog is not None:
                self._status_dialog.close()         # one left open over the main window takes no input now
            self._status_dialog = StatusDialog(self, over)
            self._status_dialog.exec()
            self._status_dialog.deleteLater()
            self._status_dialog = None              # it goes with `over`
            return
        if self._status_dialog is None or not self._status_dialog.isVisible():
            self._status_dialog = StatusDialog(self, self.window)
        self._status_dialog.show()
        self._status_dialog.raise_()
        self._status_dialog.activateWindow()

    def eventFilter(self, watched, event) -> bool:      # noqa: N802
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show) and self.dial.isVisible() and (
                watched is self._central or watched is getattr(self.window, "stack", None)):
            self._place()
        return False

    # -- the status window's controls -------------------------------------------------------------

    def toggle_pause(self) -> None:
        gate = self.renderer.gate
        gate.paused = not gate.paused
        self.refresh()

    def render_now(self) -> None:
        self.renderer.trace("Render now clicked")
        self.renderer.gate.paused = False
        self.renderer.gate.force()
        self.renderer.replan()

    def render_indefinitely(self) -> None:
        """Keep "Render now" on until everything is rendered (the planner ends it) or SlideMage is restarted."""
        self.renderer.trace("Render indefinitely clicked")
        self.renderer.gate.force_indefinitely()
        self.renderer.replan()

    def stop_render_now(self) -> None:
        """Undo "Render now": background rendering waits for idle time again."""
        self.renderer.trace("Render now ended")
        self.renderer.gate.unforce()
        self.renderer.replan()

    def set_deck_enabled(self, name: str, on: bool) -> None:
        off = self.renderer.decks_off()
        (off.discard if on else off.add)(name)
        app_settings.set(self.project, background_renders.DECKS_OFF_KEY, sorted(off))
        if not on:
            self.renderer.scheduler.cancel_group(name)
        self.renderer.replan()

    def _message_parent(self) -> QWidget:
        """The status window while it is open, so that a message stands over it and closing that leads back to it."""
        dialog = self._status_dialog
        return dialog if dialog is not None and dialog.isVisible() else self.window

    def show_failures(self) -> None:
        lines = [f"{f['error'].strip().splitlines()[0] if f['error'].strip() else f['kind']}" for f in self.renderer.current_failures()[:20]]
        QMessageBox.information(self._message_parent(), "Slides that cannot be rendered", "\n".join(lines) or "None.")

    def retry_failed(self) -> None:
        count = self.renderer.failed_slide_count()      # before they are forgotten
        self.store.forget_failure()
        self.renderer.replan()
        QMessageBox.information(self._message_parent(), "Try failed slides again",
                                f"{count} failed slides added to the render queue.", QMessageBox.StandardButton.Ok)
