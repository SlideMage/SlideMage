# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs a presentation: picks the screens, opens the windows, maps keys, the wheel and clicks to the session."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QLocale, QObject, QPoint, QRect, QTime, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QActionGroup, QColor, QDesktopServices, QGuiApplication, QScreen
from PySide6.QtWidgets import (QColorDialog, QHBoxLayout, QLabel, QMenu, QMessageBox, QSlider,
                               QToolButton, QWidget, QWidgetAction)

from ...presentation import layout
from ...presentation.find_index import Canceled, FindIndex, Hit, build_index
from ...presentation.frame_map import FrameMap
from ...presentation.keep_awake import KeepAwake
from ...presentation.pdf_source import NOTES, SLIDE, PresentationDeck
from ...presentation.screens import ScreenInfo, choose_screens
from ...presentation.session import TOOL_ERASER, TOOL_LASER, TOOL_PEN, PresentationSession
from ...presentation.settings import PresentationSettings
from ...presentation.timer import PresentationTimer
from ..background import run_in_background_with_progress
from ..kit.tokens import STAGE
from ..kit.widgets import ColorSwatchButton
from .audience_window import AudienceWindow, PresenterWindow
from .find_panel import FindPanel
from .layout_view import build_layout
from .big_clock import BigClock
from .slide_canvas import SlideCanvas
from .slide_input import SlideInput
from .timer_widget import TimerButton
from .views import AudienceView, CurrentView, NextView, NotesView

WHEEL_STEP = 120
# A tool that is switched on (pen, laser, eraser, black, freeze) is lit, so the state is clear at a glance.
ACTIVE_STYLE = (f"QToolButton:checked {{ background: {STAGE.stage_active}; "
                f"color: {STAGE.stage_on_solid}; font-weight: bold; }}")
# The addresses a click on a slide opens (QDesktopServices hands them to the system's handler): web pages, mail and
# map locations (geo:, the link of a QR code for a place: qr_code.link_target; Windows opens it in Maps). Files,
# javascript: and other schemes that could start a program or read local data stay closed.
ALLOWED_SCHEMES = ("http", "https", "mailto", "geo")
Key = Qt.Key
NEXT_KEYS = {Key.Key_Right, Key.Key_Down, Key.Key_PageDown, Key.Key_Space, Key.Key_Return, Key.Key_Enter}
PREVIOUS_KEYS = {Key.Key_Left, Key.Key_Up, Key.Key_PageUp, Key.Key_Backspace}
DIGITS = {getattr(Key, f"Key_{n}"): str(n) for n in range(10)}
# Find's index is read in the background this long after the talk has started (the first slide comes first); Find
# opened earlier starts it at once, at full speed.
FIND_DELAY_MS = 2000

_log = logging.getLogger(__name__)


def screen_infos(screens: list[QScreen]) -> list[tuple[ScreenInfo, QScreen]]:
    primary = QGuiApplication.primaryScreen()
    return [(ScreenInfo(s.name(), s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height(),
                        s.serialNumber(), s is primary), s) for s in screens]


class PresentationController(QObject):
    finished = Signal()
    typing_changed = Signal()      # the number being typed for "go to slide" changed

    def __init__(self, deck: PresentationDeck, settings: PresentationSettings, *,
                 screens: Optional[list[tuple[ScreenInfo, Optional[QScreen]]]] = None,
                 main_screen: Optional[QScreen] = None, start_page: int = 0, frames: Optional[FrameMap] = None,
                 keep_awake: Optional[KeepAwake] = None, timer: Optional[PresentationTimer] = None,
                 save_settings: Optional[Callable[[PresentationSettings], None]] = None,
                 confirm: Optional[Callable[[QWidget, str], bool]] = None,
                 open_uri: Callable[[str], None] = lambda uri: QDesktopServices.openUrl(QUrl(uri))) -> None:
        super().__init__()
        self.deck, self.settings, self.frames = deck, settings, frames
        # What is saved: the pen set in the presenter window changes `settings` for this presentation only.
        self._stored = replace(settings)
        self.session = PresentationSession(deck.page_count, start_page, self)
        self.timer = timer or PresentationTimer()
        self.keep_awake = keep_awake if keep_awake is not None else KeepAwake()
        self._save_settings, self._confirm, self._open_uri = save_settings, confirm or self._ask, open_uri
        self._screens = screens if screens is not None else screen_infos(QGuiApplication.screens())
        self._main_screen = main_screen
        self.presenter: Optional[PresenterWindow] = None
        self.audience: Optional[AudienceWindow] = None
        self.plan = None
        self.profile = layout.profile_named(settings.profile)
        self.ended = False
        self._digits = ""
        self._wheel = 0
        self._color_dialog: Optional[QColorDialog] = None
        # Find (Ctrl+F): the index of the PDF's text, built in the background; the panel, made when first opened
        self.find_index: Optional[FindIndex] = None
        self.find_failed = False
        self.find_panel: Optional[FindPanel] = None
        self._find_started = False
        self._find_progress = (0, deck.page_count)
        self._find_cancel, self._find_hurry = threading.Event(), threading.Event()
        self._find_timer = QTimer(self)
        self._find_timer.setSingleShot(True)
        self._find_timer.setInterval(FIND_DELAY_MS)
        self._find_timer.timeout.connect(self._start_find_index)
        self.session.page_changed.connect(self._page_changed)
        self.session.link_requested.connect(self._link)

    # -- opening and closing ----------------------------------------------------------

    @property
    def dual(self) -> bool:
        return self.plan is not None and self.plan.audience is not None

    def start(self) -> None:
        infos = [info for info, _screen in self._screens]
        main = next((i for i, (_info, screen) in enumerate(self._screens)
                     if screen is not None and screen is self._main_screen), -1)
        self.plan = choose_screens(infos, main, self.settings.audience_screen)
        self.keep_awake.start()
        audience_info, audience_screen = self._screens[self.plan.audience if self.dual else self.plan.presenter]
        self.audience = AudienceWindow(self, self._canvas(AudienceView(self.session), SLIDE, interactive=not self.dual),
                                       interactive=not self.dual)
        if self.dual:
            presenter_info, presenter_screen = self._screens[self.plan.presenter]
            self.presenter = PresenterWindow(self, self._build_profile)
            self.presenter.apply_profile(self.profile)
            self._sync_audience_input()
            self._place(self.presenter, presenter_info, presenter_screen, fullscreen=False)
        self._place(self.audience, audience_info, audience_screen, fullscreen=True)
        if not self.dual:
            self.audience.show_toast("Only one screen: showing the slide full-screen. Esc ends the presentation.")
        (self.presenter if self.dual else self.audience).setFocus()
        self._find_timer.start()

    @staticmethod
    def _place(window: QWidget, info: ScreenInfo, screen: Optional[QScreen], fullscreen: bool) -> None:
        window.setGeometry(QRect(*info.geometry))
        window.create()
        if screen is not None and window.windowHandle() is not None:
            window.windowHandle().setScreen(screen)    # Wayland honors this one, not a position
        window.showFullScreen() if fullscreen else window.showMaximized()
        window.activateWindow()

    def end(self) -> None:
        if self.ended:
            return
        self.ended = True
        self._find_timer.stop()
        self._find_cancel.set()
        self._find_hurry.set()
        self.find_panel = None             # goes with its window
        self.accept_color()
        self.keep_awake.stop()
        self.session.set_pointer(None)
        for window in (self.presenter, self.audience):
            if window is not None:
                window.close()
                window.deleteLater()
        self.presenter = self.audience = None
        self.deck.close()
        self.finished.emit()

    # -- the widgets ------------------------------------------------------------------

    def _canvas(self, view, part: str, *, interactive: bool = False, background: str = STAGE.stage_bg,
                empty_text: str = "", top: bool = False, name: str = "") -> SlideCanvas:
        slide_input = SlideInput(self.session, self.deck, self.settings) if interactive else None
        if slide_input is not None:
            slide_input.on_press = self.accept_color       # a press on the slide settles an open color dialog
        canvas = SlideCanvas(self.deck, view, part=part, laser_color=self.settings.laser_color,
                             laser_size=self.settings.laser_size, settings=self.settings, name=name, background=background, empty_text=empty_text, top=top, slide_input=slide_input)
        self.session.changed.connect(canvas.update)
        return canvas

    @staticmethod
    def _while_alive(widget: QWidget, update: Callable[[], None], *signals) -> None:
        """Run `update` on `signals` for as long as `widget` exists. A layout change (P) replaces the presenter's
        widgets, and a plain lambda stays connected after its widget is gone: every slide change then printed
        "Internal C++ object already deleted" (up to v0.12.4)."""
        for signal in signals:
            signal.connect(update)

        def gone(*_args) -> None:
            for signal in signals:
                try:
                    signal.disconnect(update)
                except (RuntimeError, TypeError):
                    pass                # already disconnected, or the sender is gone too
        widget.destroyed.connect(gone)

    def _build_profile(self, profile: layout.Profile) -> QWidget:
        return build_layout(profile, self._element)

    def _element(self, name: str) -> QWidget:
        session = self.session
        if name == "current":
            return self._canvas(CurrentView(session), SLIDE, interactive=True, background=STAGE.stage_canvas, name="Current")
        if name == "next":
            return self._canvas(NextView(session), SLIDE, background=STAGE.stage_canvas, empty_text="End of presentation",
                                name="Next")
        if name == "notes":
            return self._canvas(NotesView(session), NOTES, background=STAGE.stage_paper, top=True,
                                empty_text="" if self.deck.has_notes else "No notes in this PDF.\nCompile the Presenter version to see notes.")
        if name == "counter":
            label = QLabel()
            self._while_alive(label, lambda: label.setText(self.counter_text()), session.changed, self.typing_changed)
            label.setText(self.counter_text())
            return label
        if name == "clock":
            label = QLabel()
            tick = QTimer(label)
            tick.timeout.connect(lambda: label.setText(self._clock_text()))
            tick.start(1000)
            label.setText(self._clock_text())
            return label
        if name == "bigclock":
            return BigClock()
        if name == "timer":
            return TimerButton(self.timer, self.settings)
        return self._toolbar()

    def counter_text(self) -> str:
        """"Slide n / N · step k / K" (from the .nav file), else "Page n / N"; the number being typed instead
        while there is one."""
        if self._digits:
            return f"Go to {self.number_word()} {self._digits}  (Enter)"
        if self.frames is None:
            return f"Page {self.session.page + 1} / {self.session.page_count}"
        slide, step, steps = self.frames.frame_of(self.session.page)
        return f"Slide {slide} / {self.frames.count} · step {step} / {steps}"

    def number_word(self) -> str:
        """What a typed number means: the slide number printed in the footer, or (no .nav data) the PDF page."""
        return "slide" if self.frames is not None else "page"

    def _set_digits(self, digits: str) -> None:
        if digits != self._digits:
            self._digits = digits
            self.typing_changed.emit()

    def _clock_text(self) -> str:
        """"Current time: 14:05", so the clock is not mistaken for the timer beside it."""
        fmt = self.settings.clock_format
        if fmt == "system":
            now = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        else:
            now = datetime.now().strftime("%I:%M %p").lstrip("0") if fmt == "12" else datetime.now().strftime("%H:%M")
        return f"Current time: {now}"

    def _toolbar(self) -> QWidget:
        session = self.session
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)

        bar.setStyleSheet(ACTIVE_STYLE)

        def button(text: str, tip: str, action: Callable[[], None],
                   checked: Optional[Callable[[], bool]] = None) -> QToolButton:
            tool = QToolButton()
            tool.setText(text)
            tool.setToolTip(tip)
            tool.setFocusPolicy(Qt.FocusPolicy.NoFocus)

            def clicked() -> None:
                action()
                if checked is not None:
                    tool.setChecked(checked())      # a click must not flip the lit state on its own
            tool.clicked.connect(clicked)
            if checked is not None:
                tool.setCheckable(True)
                tool.setChecked(checked())
                self._while_alive(tool, lambda: tool.setChecked(checked()), session.changed)
            row.addWidget(tool)
            return tool

        def pen_clicked() -> None:
            session.set_tool(TOOL_PEN)
            self._popup(self._pen_menu(pen), pen)

        pen = button("Pen", "Draw (D); hold the right mouse button on the current slide to erase; opens the pen's color "
                     "and width for this presentation",
                     pen_clicked, lambda: session.tool == TOOL_PEN)
        def laser_clicked() -> None:
            session.set_tool(TOOL_LASER)
            self._popup(self._laser_menu(laser), laser)

        laser = button("Laser", "Laser pointer (L): while it is on, hold the left mouse button on the current slide "
                       "(Ctrl + left button works with any tool); opens its color and size for this presentation",
                       laser_clicked, lambda: session.tool == TOOL_LASER)
        def eraser_clicked() -> None:
            session.set_tool(TOOL_ERASER)
            self._popup(self._eraser_menu(eraser), eraser)

        eraser = button("Eraser", "Erase strokes (E); opens the eraser's size for this presentation",
                        eraser_clicked, lambda: session.tool == TOOL_ERASER)
        button("Clear", "Clear the drawings of this page (Delete; Shift: all pages)", self.clear_drawings)
        button("Black", "Black out the projector (B)", session.toggle_black, lambda: session.black)
        button("Freeze", "Freeze the projector on this slide (F)", self.toggle_freeze, lambda: session.frozen)
        def profile_clicked() -> None:
            self._popup(self._profile_menu(profile), profile)

        button("Find", "Find text in the slides (Ctrl+F)", self.open_find)
        profile = button("Profile", "Choose the layout; P switches to the next one", profile_clicked)
        button("End", "End the presentation (Esc)", self.end)
        return bar

    @staticmethod
    def _popup(menu: QMenu, button: QWidget) -> None:
        """Opens a toolbar button's menu below it, or above it when the screen ends first (the toolbar usually
        sits at the bottom), so the menu never covers the toolbar's buttons."""
        size = menu.sizeHint()
        spot = button.mapToGlobal(button.rect().bottomLeft())
        screen = button.screen().availableGeometry()
        if spot.y() + size.height() > screen.bottom():
            spot = button.mapToGlobal(button.rect().topLeft()) - QPoint(0, size.height())
        menu.popup(spot)

    def _pen_menu(self, parent: QWidget) -> QMenu:
        """Color and width of the pen, for this presentation only; the saved ones (the Settings sheet) stay."""
        return self._color_menu(parent, "Pen", "pen_color", "pen_width", (2, 50), alpha=True)

    def _laser_menu(self, parent: QWidget) -> QMenu:
        """Color and size of the laser pointer, for this presentation only, like the pen's."""
        return self._color_menu(parent, "Laser", "laser_color", "laser_size", (5, 60), alpha=False)

    def _eraser_menu(self, parent: QWidget) -> QMenu:
        """The size of the eraser circle, for this presentation only, like the pen's."""
        return self._color_menu(parent, "Eraser", None, "eraser_size", (5, 100), alpha=False)

    def _color_menu(self, parent: QWidget, name: str, color_key: Optional[str], size_key: str, steps: tuple[int, int], *,
                     alpha: bool) -> QMenu:
        """A color button (none for the eraser) and a size slider (tenths of a percent of the slide height) that
        change self.settings, which the canvases read as they draw."""
        menu = QMenu(parent)
        panel = QWidget()
        column = QHBoxLayout(panel)
        column.addWidget(QLabel(name))
        swatch = ColorSwatchButton("Color") if color_key is not None else None
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(*steps)
        slider.setValue(round(getattr(self.settings, size_key) * 1000))
        slider.setFixedWidth(140)
        size = QLabel()

        def paint() -> None:
            if swatch is not None:
                swatch.set_color(getattr(self.settings, color_key))
            size.setText(f"{slider.value() / 10:g} %")

        def apply(color: QColor) -> None:
            setattr(self.settings, color_key, color.name(QColor.NameFormat.HexArgb if alpha else QColor.NameFormat.HexRgb))
            paint()
            self.session.changed.emit()

        def pick() -> None:
            menu.close()
            self.choose_color(f"{name} color", QColor(getattr(self.settings, color_key)), alpha, apply)

        def resize(value: int) -> None:
            setattr(self.settings, size_key, value / 1000)
            paint()
            self.session.changed.emit()
        slider.valueChanged.connect(resize)
        if swatch is not None:
            swatch.clicked.connect(pick)
            column.addWidget(swatch)
        for widget in (slider, size):
            column.addWidget(widget)
        paint()
        action = QWidgetAction(menu)
        action.setDefaultWidget(panel)
        menu.addAction(action)
        menu.setToolTipsVisible(True)
        menu.setToolTip(f"For this presentation only; the Settings sheet keeps its own {name.lower()}.")
        return menu

    # -- the color dialog --------------------------------------------------------------

    def choose_color(self, title: str, start: QColor, alpha: bool, apply: Callable[[QColor], None]) -> QColorDialog:
        """A color dialog that does not block the presentation: every color picked in it is applied at once through
        `apply`, so the next press on a slide draws with it. A press on a slide settles it (accept_color), as
        OK would; Cancel or Esc puts back the color it opened with."""
        self.accept_color()
        dialog = QColorDialog(start, self.presenter or self.audience)
        dialog.setWindowTitle(title)
        dialog.setModal(False)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if alpha:
            dialog.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel)
        dialog.currentColorChanged.connect(apply)
        dialog.rejected.connect(lambda: apply(start))
        dialog.finished.connect(lambda _result: setattr(self, "_color_dialog", None)
                                if self._color_dialog is dialog else None)
        self._color_dialog = dialog
        dialog.show()
        dialog.activateWindow()
        return dialog

    def accept_color(self) -> None:
        """Closes an open color dialog keeping its color (a press on a slide counts as OK)."""
        dialog, self._color_dialog = self._color_dialog, None
        if dialog is not None:
            dialog.accept()

    # -- actions ----------------------------------------------------------------------

    def clear_drawings(self, everything: Optional[bool] = None) -> None:
        shift = bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        (self.session.clear_all if (shift if everything is None else everything) else self.session.clear_page)()

    def toggle_freeze(self) -> None:
        if not self.dual:
            return self._toast("Freeze needs a second screen: the projector and your view are the same here.")
        self.session.toggle_freeze()

    # -- Find (Ctrl+F) -----------------------------------------------------------------

    def _start_find_index(self) -> None:
        """Read the PDF's text in a worker thread (a document of its own; the deck's stays on this thread)."""
        if self._find_started or self.ended:
            return
        self._find_started = True
        self._find_timer.stop()
        path, frames, two_up = self.deck.path, self.frames, self.deck.two_up
        cancel, hurry = self._find_cancel, self._find_hurry
        run_in_background_with_progress(
            lambda report: build_index(path, frames, two_up, cancel=cancel, hurry=hurry, report=report),
            self._find_index_progress, self._find_index_done, parent=self, cancel=cancel, logger=_log)

    def _find_index_progress(self, progress: tuple[int, int]) -> None:
        self._find_progress = progress
        if self.find_panel is not None:
            self.find_panel.set_progress(*progress)

    def _find_index_done(self, index: Optional[FindIndex], error: Optional[BaseException]) -> None:
        if self.ended or isinstance(error, Canceled):
            return
        if error is not None:
            _log.warning("Find: the text of %s could not be read", self.deck.path, exc_info=error)
        self.find_index, self.find_failed = index, index is None
        if self.find_panel is not None:
            self.find_panel.set_index(index)

    def find_host(self) -> Optional[QWidget]:
        """Where Find opens: the presenter window; with one screen the only window there is."""
        return self.presenter if self.dual else self.audience

    def open_find(self) -> None:
        """Ctrl+F: open the Find panel (or select its query again). An index that is not ready yet is read at full
        speed from now on."""
        host = self.find_host()
        if host is None or self.ended:
            return
        self._set_digits("")
        if self.find_index is None and not self.find_failed:
            self._find_hurry.set()
            self._start_find_index()
        if self.find_panel is None:
            panel = FindPanel(host, self.deck, notes=self.settings.find_in_notes, current_slide=self.current_slide)
            panel.jump.connect(self.jump_to_hit)
            panel.notes_toggled.connect(self._set_find_in_notes)
            panel.set_progress(*self._find_progress)
            if self.find_index is not None or self.find_failed:
                panel.set_index(self.find_index)
            self.find_panel = panel
        host.activateWindow()
        self.find_panel.open()

    def find_open(self) -> bool:
        return self.find_panel is not None and self.find_panel.isVisible()

    def current_slide(self) -> int:
        """The slide number of the current page, as Find numbers its hits."""
        page = self.session.page
        if self.find_index is not None:
            return next((number for number, (first, last) in enumerate(self.find_index.frames, start=1)
                         if first <= page <= last), page + 1)
        return self.frames.frame_of(page)[0] if self.frames is not None else page + 1

    def jump_to_hit(self, hit: Hit) -> None:
        """Go to the chosen slide, on the projector too (a frozen projector stays frozen); Alt+Left comes back."""
        self.session.jump_to(hit.page)

    def _set_find_in_notes(self, on: bool) -> None:
        self.settings.find_in_notes = self._stored.find_in_notes = on
        if self._save_settings is not None:
            self._save_settings(self._stored)

    def next_profile(self) -> None:
        if not self.dual:
            return
        names = [p.name for p in layout.BUILTINS]
        position = names.index(self.profile.name) if self.profile.name in names else -1
        self.set_profile(layout.BUILTINS[(position + 1) % len(layout.BUILTINS)])

    def set_profile(self, profile: layout.Profile) -> None:
        """Applies a layout: remembered in the settings, shown in the presenter window, and the projector's mouse
        follows (see `_sync_audience_input`)."""
        if not self.dual:
            return
        self.profile = profile
        self.settings.profile = self._stored.profile = profile.name
        self.presenter.apply_profile(profile)
        self._sync_audience_input()
        if self._save_settings is not None:
            self._save_settings(self._stored)

    def _sync_audience_input(self) -> None:
        """With two screens the projector takes no mouse, because the presenter's current-slide view does. A layout
        without that view (Mirror and clock) leaves nothing to draw on, so the projector's canvas (typically
        mirrored on a screen of the presenter's own) gets the mouse: pen, eraser, laser and links, through the same
        session as the current-slide view, and the cursor shows. Any layout with a current slide takes it away."""
        if not self.dual or self.audience is None:
            return
        wanted = "current" not in layout.elements_of(self.profile.tree)
        has = self.audience.canvas.input is not None
        if wanted and not has:
            self.audience.set_interactive(True, SlideInput(self.session, self.deck, self.settings))
        elif not wanted and has:
            self.audience.set_interactive(False)

    def _profile_menu(self, parent: QWidget) -> QMenu:
        """The layouts by name, the active one checked; a choice applies like P does."""
        menu = QMenu(parent)
        menu.setToolTipsVisible(True)
        group = QActionGroup(menu)
        for profile in layout.BUILTINS:
            action = menu.addAction(profile.name)
            action.setCheckable(True)
            action.setChecked(profile.name == self.profile.name)
            action.setToolTip(layout.DESCRIPTIONS.get(profile.name, ""))
            action.setStatusTip(layout.DESCRIPTIONS.get(profile.name, ""))
            group.addAction(action)
            action.triggered.connect(lambda _checked=False, p=profile: self.set_profile(p))
        return menu

    def _toast(self, text: str, milliseconds: int = 4000) -> None:
        window = self.presenter or self.audience
        if window is not None:
            window.show_toast(text, milliseconds)

    def _page_changed(self, page: int) -> None:
        if (self.settings.timer_start_on_navigation and self.timer.mode == "duration" and not self.timer.running
                and self.timer.remaining() is not None and page > 0):
            self.timer.start()

    def _ask(self, parent: QWidget, uri: str) -> bool:
        return QMessageBox.question(parent, "Open link", f"Open this address?\n\n{uri}") == QMessageBox.StandardButton.Yes

    def _link(self, uri: str) -> None:
        scheme = uri.split(":", 1)[0].lower()
        if scheme not in ALLOWED_SCHEMES:
            return self._toast(f"Links to {scheme or 'files'} are not opened from a presentation.")
        if self.settings.confirm_links and not self._confirm(self.presenter or self.audience, uri):
            return
        self._open_uri(uri)

    # -- input ------------------------------------------------------------------------

    def key_press(self, event) -> bool:
        key, mods, session = event.key(), event.modifiers(), self.session
        ctrl, shift, alt = (bool(mods & m) for m in (Qt.KeyboardModifier.ControlModifier,
                                                      Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier))
        if key == Key.Key_F and ctrl:
            self.open_find()                # before F (Freeze), which does not look at Ctrl
            return True
        if self.find_open():
            return True                     # the panel's keys never move the talk
        if key in DIGITS and not (ctrl or alt):
            self._set_digits((self._digits + DIGITS[key])[-4:])
            self._toast(f"Go to {self.number_word()} {self._digits}  (Enter)", 1500)
            return True
        if key in (Key.Key_Return, Key.Key_Enter) and self._digits:
            number = int(self._digits)
            self._set_digits("")
            session.goto(self.frames.first_page(number) if self.frames is not None else number - 1)
            return True
        self._set_digits("")
        if key == Key.Key_Escape:
            self.end()
        elif key == Key.Key_Left and alt:
            session.back()
        elif key in NEXT_KEYS:
            session.next()
        elif key in PREVIOUS_KEYS:
            session.previous()
        elif key == Key.Key_Home:
            session.first()
        elif key == Key.Key_End:
            session.last()
        elif key in (Key.Key_B, Key.Key_Period):
            session.toggle_black()
        elif key == Key.Key_F:
            self.toggle_freeze()
        elif key == Key.Key_D:
            session.set_tool(TOOL_PEN)
        elif key == Key.Key_E:
            session.set_tool(TOOL_ERASER)
        elif key == Key.Key_L:
            session.set_tool(TOOL_LASER)
        elif key == Key.Key_Delete:
            self.clear_drawings(shift)
        elif key == Key.Key_Z and ctrl:
            session.undo_stroke()
        elif key == Key.Key_T:
            self.timer.reset() if shift else self.timer.toggle()
        elif key == Key.Key_P:
            self.next_profile()
        else:
            return False
        return True

    def wheel(self, event) -> None:
        if self.find_open():
            return
        self._wheel += event.angleDelta().y()
        while abs(self._wheel) >= WHEEL_STEP:
            if self._wheel > 0:       # wheel up: back
                self.session.previous()
                self._wheel -= WHEEL_STEP
            else:
                self.session.next()
                self._wheel += WHEEL_STEP
