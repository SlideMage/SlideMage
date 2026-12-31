# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The workspace's top bar (prototype v6): logo, deck switcher, "View as",
EN/DE, save status, Preview/Split/Source/Details and Compile, under the window's menu bar (menus.py), which has
every other command. The Image descriptions page and the Library are tabs of the center (docs/plans/page-tabs.md):
their tab's x closes them.

The bar changes the shared WorkspaceState for the things that are state (deck,
view, language, mode) and reports every other click as a command id through
`command`; the commands (actions.py) and their menus (menus.py) come from the
registry of the window it is given.
"""
from __future__ import annotations

from collections.abc import Sequence

from PySide6 import QtSvg  # noqa: F401 -- Qt's SVG support: without it QIcon draws the .svg logo empty
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

from ...deck_groups import DEFAULT_GROUPS, DeckGroup
from ...deck_scan import Deck
from ..kit.tokens import SPACE
from ..kit import kit_qss as q
from ..kit.fonts import FONT_DIR
from ..kit.widgets import DropdownButton, IconButton, SegmentedControl, SplitButton, _repolish
from .menus import VIEW_LABELS, build_compile_menu, build_deck_menu, deck_key
from ...deck_editor import SHOWN_VIEWS, VIEW_PRESENTER, shown_views
from .state import MODES

LOGO_PATH = FONT_DIR.parent / "icon.svg"
# Its dark front card would vanish on the dark theme's bar; this variant has a light front card.
DARK_LOGO_PATH = FONT_DIR.parent / "logo" / "slidemage-mark-dark.svg"
LOGO_SIZE = 32
# The widest the deck switcher gets in each density, its name elided beyond (the full name is its tooltip):
# wide enough in the full bar for names like "t-Uni-Masterdeck-Publishing" (1920 x 1080 shows the full bar;
# at 125 % scaling, 1536 px, the narrow one), and for "slidemage-manual" down to the tight bar; the tiny one
# (1024 px) keeps the room for the other controls.
DECK_MAX_WIDTHS = {"full": 280, "narrow": 220, "tight": 200, "tiny": 150}
DECK_MAX_WIDTH = max(DECK_MAX_WIDTHS.values())
# The narrowest bar each density is for, when its content fits: below 1400 px the labels shorten, and tighter
# below 1100 px. (Until v8.61.0 the AI switch was in the bar too, which then needed 1500 and 1320 px.)
DENSITIES = (("full", 1400), ("narrow", 1100), ("tight", 0), ("tiny", 0))
# The kit names the view colors "instructor", "during", "after" and "presenter".
VIEW_TONES = {"instructor": "instructor", "during-course": "during", "after-course": "after", "presenter": "presenter"}
SHORT_VIEWS = {"instructor": "Instr.", "during-course": "During", "after-course": "After", "presenter": "Pres."}
TIGHT_VIEWS = {"instructor": "Inst", "during-course": "Dur", "after-course": "Aft", "presenter": "Pres"}
TINY_VIEWS = {view: label[0] for view, label in VIEW_LABELS.items()}      # I, D, A, P: the tooltips name them
MODE_LABELS = {mode: mode.capitalize() for mode in MODES}
SHORT_MODES = {"preview": "Prev.", "split": "Split", "source": "Src.", "details": "Info"}
SOURCE_ONLY_TIP = ("This tab shows a file that is no slide, so it has only the Source view. "
                   "Click here to go back to the slide tab in this view.")


class TopBar(QWidget):
    command = Signal(str)
    mode_clicked = Signal()   # the user clicked Preview / Split / Source / Details (whatever it changed)
    # the user clicked Preview / Split / Details on a tab that has the Source view alone: the way back to the slide tab
    leave_source_only = Signal(str)

    def __init__(self, window, parent: QWidget | None = None) -> None:
        """`window` is the command context: its `state`, `commands` and `compiling`."""
        super().__init__(parent)
        self._window = window
        self._state = state = window.state
        self._decks: list[Deck] = []
        self._deck_groups: Sequence[DeckGroup] = DEFAULT_GROUPS
        self._compile_menu = None
        self._density = DENSITIES[0][0]
        self._available_width: int | None = None
        self._updating_density = False
        # Let the parent shrink before resizeEvent chooses a smaller density.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        row = QFrame()
        row.setObjectName(q.TOPBAR)
        row.setFixedHeight(60)
        outer.addWidget(row)
        self._strip = QFrame()
        self._strip.setObjectName(q.TOPBAR_STRIP)
        self._strip.setFixedHeight(3)
        outer.addWidget(self._strip)

        self._row_layout = layout = QHBoxLayout(row)
        layout.setContentsMargins(2 * SPACE.xl, 0, 2 * SPACE.xl, 0)
        layout.setSpacing(SPACE.xl)

        def add(widget: QWidget) -> None:
            # centered in the bar, not stretched to its full height
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

        self._left_column = IconButton("first_page")
        self._left_column.setCheckable(True)
        self._left_column.clicked.connect(lambda: self.command.emit("column:left"))
        add(self._left_column)

        self._logo = QLabel()
        self.set_dark(False)
        add(self._logo)

        self._deck_button = DropdownButton(q.TOPBAR_DECK)
        self._deck_button.clicked.connect(lambda *_: self.open_deck_menu())
        add(self._deck_button)

        self._view_as = QLabel("View as")
        self._view_as.setObjectName(q.TOPBAR_LABEL)
        add(self._view_as)
        self._views = SegmentedControl(
            [(view, VIEW_LABELS[view]) for view in SHOWN_VIEWS], current=state.view, tones=VIEW_TONES, roving=True)
        self._views.changed.connect(state.set_view)
        add(self._views)
        self._languages = self._language_switch()
        add(self._languages)

        layout.addStretch()
        # AutoSave [On|Off] is after the menu bar's Help (autosave_switch.py); host_autosave puts it here when the
        # menu bar is not in the window (macOS).
        self._autosave: QWidget | None = None
        self._save = QLabel("Saved")
        self._save.setObjectName(q.TOPBAR_SAVE)
        add(self._save)

        self._modes = SegmentedControl([(mode, mode.capitalize()) for mode in MODES], current=state.mode, roving=True)
        self._source_only = False
        self._modes.changed.connect(self._pick_mode)
        self._modes.changed.connect(lambda _mode: self.mode_clicked.emit())
        add(self._modes)

        self._compile = SplitButton("")
        self._compile.clicked.connect(lambda: self.command.emit(f"compile:{state.view}"))
        add(self._compile)
        self._library = IconButton("collections_bookmark", "Library")
        self._library.setCheckable(True)
        self._library.clicked.connect(lambda: self.command.emit("library"))
        add(self._library)
        self._right_column = IconButton("last_page")
        self._right_column.setCheckable(True)
        self._right_column.clicked.connect(lambda: self.command.emit("column:right"))
        add(self._right_column)
        self.refresh_column_toggles()
        self._set_tab_order()

        state.deck_changed.connect(self._on_deck_changed)
        state.versions_changed.connect(self._on_versions_changed)
        state.view_changed.connect(self._on_view_changed)
        state.selection_changed.connect(lambda _ids: self.refresh_compile_menu())
        state.focused_slide_changed.connect(lambda _id: self.refresh_compile_menu())
        state.language_changed.connect(lambda language: self._languages.set_current(language))
        state.languages_changed.connect(lambda _codes: self._rebuild_languages())
        state.mode_changed.connect(self._modes.set_current)
        state.lint_errors_changed.connect(self._on_lint_errors_changed)
        state.dirty_changed.connect(self._on_dirty_changed)
        self._on_deck_changed(state.deck)
        self._on_view_changed(state.view)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._available_width = event.size().width()
        self._update_density()

    def _language_switch(self) -> SegmentedControl:
        """The language switch: the codes of the project's languages, main first (state.languages())."""
        switch = SegmentedControl([(code, code) for code in self._state.languages()], current=self._state.language,
                                  mono=True, roving=True)
        switch.changed.connect(self._state.set_language)
        return switch

    def _rebuild_languages(self) -> None:
        """The project's languages or the deck's own changed: a new switch takes the old one's place."""
        old, self._languages = self._languages, self._language_switch()
        self._row_layout.replaceWidget(old, self._languages)
        old.deleteLater()
        self._set_tab_order()
        self._density = None
        self._update_density()

    def _set_tab_order(self) -> None:
        """Tab and Shift+Tab follow the bar left to right, then go on into the slide list, the center and the side
        panels (the window adds them to its splitter in that order). The widgets are chained once, all of them: a
        hidden one and a segment that is not selected (roving) are skipped by visibility and focus
        policy, whatever the density."""
        stops = [self._left_column, self._deck_button,
                 *self._views.buttons(), *self._languages.buttons(), *self._modes.buttons(), *self._compile.buttons(),
                 self._library, self._right_column]
        for before, after in zip(stops, stops[1:]):
            QWidget.setTabOrder(before, after)

    def _update_density(self) -> None:
        if self._available_width is None or self._updating_density:
            return
        self._updating_density = True
        try:
            # Start at the preferred density, then measure the actual content (including badges).
            for density, preferred_width in DENSITIES:
                if self._available_width < preferred_width:
                    continue
                self._apply_density(density)
                if self.minimumSizeHint().width() <= self._available_width:
                    break
        finally:
            self._updating_density = False

    def _apply_density(self, density: str) -> None:
        self._density = density
        full = density == "full"
        tight = density in ("tight", "tiny")
        tiny = density == "tiny"
        # The full toolbar keeps a broader edge inset than its compact density modes.
        margin = SPACE.xs if tiny else SPACE.xl if tight else 2 * SPACE.xl
        self._row_layout.setContentsMargins(margin, 0, margin, 0)
        self._row_layout.setSpacing(SPACE.xs if tiny else SPACE.md if tight else SPACE.xl)
        self._view_as.setVisible(full)
        self._views.setToolTip("View as")
        self._views.set_labels(VIEW_LABELS if full else TINY_VIEWS if tiny else TIGHT_VIEWS if tight else SHORT_VIEWS, tooltips=VIEW_LABELS, compact=not full)
        self._languages.set_labels({code: code for code in self._state.languages()}, compact=not full)
        self._modes.set_labels(MODE_LABELS if full else SHORT_MODES, tooltips=MODE_LABELS, compact=not full)
        if self._autosave is not None:
            # Only the full bar has room for it: below, it is in Settings and Ctrl+K; "Unsaved changes" stays.
            self._autosave.setVisible(full)
        self._update_deck_label()
        self._update_save_label()
        self._update_compile_label()
        # Flush nested layout minimums before measuring; Qt otherwise updates them next event loop.
        for widget in (self._deck_button, self._views, self._languages,
                       self._modes, self._compile):
            widget.layout().invalidate()
            widget.layout().activate()
        self._row_layout.invalidate()
        self._row_layout.activate()
        self.layout().invalidate()

    # -- what the window tells the bar -------------------------------------

    def refresh_column_toggles(self) -> None:
        for side, button, hide_icon, show_icon in (
                ("left", self._left_column, "first_page", "last_page"),
                ("right", self._right_column, "last_page", "first_page")):
            hidden = getattr(self._window, side + "_column_hidden")
            command = self._window.commands[f"column:{side}"]
            button.setChecked(not hidden)
            button.set_active(not hidden)
            button.set_icon(show_icon if hidden else hide_icon)
            button.setToolTip(f"{command.title(self._window)} ({command.info(self._window)})")

    def set_decks(self, decks: list[Deck], groups: Sequence[DeckGroup] = DEFAULT_GROUPS) -> None:
        self._decks = decks
        self._deck_groups = groups

    def set_dark(self, dark: bool) -> None:
        self._logo.setPixmap(QIcon(str(DARK_LOGO_PATH if dark else LOGO_PATH)).pixmap(LOGO_SIZE, LOGO_SIZE))

    def _pick_mode(self, mode: str) -> None:
        """A click on a mode. On a tab with the Source view alone, Preview, Split and Details are the way back to the
        slide tab (the window shows it, then sets the mode); elsewhere it is the mode."""
        if self._source_only and mode != "source":
            self.leave_source_only.emit(mode)
        else:
            self._state.set_mode(mode)

    def set_source_only(self, source_only: bool) -> None:
        """The tab shown has a file that is no slide (a deck's source, SlideMage.bib): it has the Source view alone.
        Preview, Split and Details look unavailable and say why, but stay clickable: a click returns to the slide tab
        in that view (a segment that did nothing left no visible way back)."""
        self._source_only = source_only
        for mode in MODES:
            if mode != "source":
                self._modes.set_unavailable(mode, SOURCE_ONLY_TIP if source_only else None, clickable=True)

    def set_library_open(self, is_open: bool) -> None:
        self._library.setChecked(is_open)
        self._library.set_active(is_open)
        self._library.setToolTip("Close library" if is_open else "Library")

    # -- reacting to the state ---------------------------------------------

    def _on_deck_changed(self, deck: Deck | None) -> None:
        self._views.show_only(shown_views(deck))
        self._update_deck_label()
        self.refresh_compile_menu()
        self._update_compile_label()
        self._update_density()

    def _on_versions_changed(self) -> None:
        self._views.show_only(shown_views(self._state.deck))
        self.refresh_compile_menu()
        self._update_compile_label()
        self._update_density()

    def _update_deck_label(self) -> None:
        deck = self._state.deck
        name = deck.name if deck is not None else "No deck"
        self._deck_button.set_text(name, max_width=DECK_MAX_WIDTHS[self._density])
        self._deck_button.setToolTip(name)

    def host_autosave(self, switch: QWidget) -> None:
        """Show the AutoSave switch before "Saved": for a menu bar outside the window (macOS)."""
        self._autosave = switch
        self._row_layout.insertWidget(self._row_layout.indexOf(self._save), switch)
        self._apply_density(self._density)

    def host_search(self, search: QWidget) -> None:
        """Show "Search anywhere" at the end of the bar: for a menu bar outside the window (macOS)."""
        self._row_layout.addWidget(search)

    def _on_dirty_changed(self, dirty: bool) -> None:
        self._update_save_label()
        self._update_density()

    def _update_save_label(self) -> None:
        text = "Unsaved changes" if self._state.dirty else "Saved"
        self._save.setText(text if self._density == "full" else "●" if self._density == "tiny" else text.split()[0])
        self._save.setToolTip(text)

    def _on_lint_errors_changed(self, count: int) -> None:
        self._modes.set_badge("source", count)
        self._update_density()

    def _on_view_changed(self, view: str) -> None:
        self._views.set_current(view)
        self._strip.setProperty("tone", VIEW_TONES[view])
        _repolish(self._strip)
        self._update_compile_label()
        self._update_density()

    def _update_compile_label(self) -> None:
        deck = self._state.deck
        label = "Compile deck"
        shown = deck is not None and (deck.supports_version or self._state.view == VIEW_PRESENTER)
        if shown:
            label += " · " + VIEW_LABELS[self._state.view].replace(" course", "")
        self._compile.set_text(label if self._density == "full" else "Compile")
        self._compile.setToolTip("Compile deck" + (" · " + VIEW_LABELS[self._state.view] if shown else ""))
        self._compile.setEnabled(deck is not None)

    def refresh_compile_menu(self) -> None:
        """Build the caret menu again (a compile run began or ended, or the deck or selection changed)."""
        if self._compile_menu is not None:
            self._compile_menu.deleteLater()
        self._compile_menu = build_compile_menu(self, self._window)
        self._compile_menu.triggered.connect(self.command)
        self._compile.set_menu(self._compile_menu)

    # -- menus -------------------------------------------------------------

    def open_deck_menu(self) -> None:
        """The deck switcher; the archived decks have a window of their own (Deck ▸ Archived decks…)."""
        menu = build_deck_menu(self, self._decks, self._state.deck, self._deck_groups)
        menu.triggered.connect(self._on_deck_picked)
        menu.closed.connect(lambda: self._deck_button.set_active(False))
        menu.closed.connect(menu.deleteLater)
        self._deck_button.set_active(True)
        menu.popup_below(self._deck_button)

    def pick_deck(self, deck: Deck) -> None:
        """Open `deck` as a click on it in the switcher does."""
        self._on_deck_picked(deck_key(deck))

    def _on_deck_picked(self, key: str) -> None:
        for deck in self._decks:
            if deck_key(deck) == key:
                if self._state.set_deck(deck):
                    slide_list = getattr(self._window, "slide_list", None)
                    if slide_list is not None:
                        slide_list.focus_first_slide()
                return
