# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The tabs of the center column (docs/plans/center-tabs.md): which of them are open, which one is shown, and the
order in which they were last used; and the strip that draws them.

`CenterTabs` is the model and needs no window. Each open deck has one working tab (docs/plans/tab-contexts.md, E1): it
shows that deck's focused slide, as the one slide tab did before; closing it closes the deck (E2), except the last one.
A deck's tabs stay together, its working tab first, under one bar in the color of the deck that names it (E7). A file
tab holds a file of its own, opened on purpose (a deck's
source, SlideMage.bib, test-slides.tex, or a slide's file), until it is closed. Each tab remembers the mode (Preview,
Source, ...) it was last shown in; a file tab of a file that is no slide shows the Source view alone, a slide's file
tab has every mode.

A page tab (docs/plans/page-tabs.md) holds a page of its own instead of a slide or file: Image descriptions or the
Library. It belongs to no deck, can always be closed, and there is at most one per page.

`TabStrip` draws the tabs and says what the user did to them (activate, close with the "x", the middle button or a
tab's right-click menu: Close, Close others, Close all to the right, Duplicate tab, Show in Explorer, D5 of the plan); what that
means is the center's (center.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QSizePolicy

from ... import open_path
from ..kit.tokens import SPACE
from ..kit import kit_qss as q
from ..kit.widgets import ClickFrame, ElidedLabel, IconButton, PopoverMenu, Surface
from .state import DeckWork

DECK, FILE, PAGE = "deck", "file", "page"
SLIDE = DECK            # the working tab was "the slide tab" before docs/plans/tab-contexts.md step 3b
DECK_COLORS = 6        # the decks' bars (Tokens.decks): one of this many hues, none twice while enough are free
FOLLOW = "follow"       # a tab's context (docs/plans/tab-contexts.md): "whatever state.deck is"; a Path would name a deck, None no deck
TAB_HEIGHT = 31
DECK_BAR_HEIGHT = 17    # the bar with the deck's name above its tabs
TAB_MIN_WIDTH = 96      # narrower than their text they elide; with less room than this they scroll
TAB_MAX_WIDTH = 260


@dataclass(eq=False)
class CenterTab:
    kind: str                                       # DECK (a deck's working tab) or FILE
    path: Optional[Path] = None                     # None for a working tab, which follows its deck's focused slide
    mode: str = "preview"                           # the mode it was last shown in
    on_saved: Optional[Callable[[tuple[str, str]], None]] = None    # runs after each save of the file (a deck's after_deck_edit)
    slide: bool = False                             # a file tab of a slide's file (current or a frozen version)
    occurrence: Optional[tuple] = None              # the deck row (SlideRow.key) it was opened from, if any
    context: object = FOLLOW                        # the deck it belongs to: a deck's Path, or None; FOLLOW (the deck on show) only before the window binds it
    work: Optional[DeckWork] = None                 # a working tab: its deck as it was left (kept when another deck is shown)
    deck_closable: bool = False                     # a working tab can be closed while another deck is open (set by CenterTabs)
    page: str = ""                                  # a page tab: which page ("images", "library")

    @property
    def closable(self) -> bool:
        return self.kind in (FILE, PAGE) or (self.kind == DECK and self.deck_closable)

    @property
    def source_only(self) -> bool:
        """The tab has no Preview or Details: a deck's source or SlideMage.bib is not a slide."""
        return self.kind == FILE and not self.slide


class CenterTabs(QObject):
    """The open tabs in strip order, the one shown and the most-recently-used order (Ctrl+Tab)."""

    tabs_changed = Signal()         # a tab was added or closed
    active_changed = Signal(object)     # the CenterTab now shown

    def __init__(self, mode: str = "preview", parent: QObject | None = None) -> None:
        super().__init__(parent)
        slide = CenterTab(DECK, mode=mode)             # the first deck's working tab, bound to its deck by the window
        self._tabs: list[CenterTab] = [slide]
        self._mru: list[CenterTab] = [slide]            # most recently used first
        self._active = slide
        self._colors: dict[Path, int] = {}             # the bar colors of the open decks
        self._cycle: Optional[list[CenterTab]] = None   # the MRU order while Ctrl is held through a Ctrl+Tab series
        self._cycle_at = 0

    @property
    def tabs(self) -> list[CenterTab]:
        return list(self._tabs)

    @property
    def slide_tab(self) -> CenterTab:
        """The first working tab (the only one while a single deck is open)."""
        return next(t for t in self._tabs if t.kind == DECK)

    @property
    def working_tabs(self) -> list[CenterTab]:
        return [t for t in self._tabs if t.kind == DECK]

    def working_tab(self, context) -> Optional[CenterTab]:
        """The working tab of the deck `context` (its Path)."""
        return next((t for t in self._tabs if t.kind == DECK and t.context == context), None)

    def add_deck(self, context: Path, mode: str = "preview") -> CenterTab:
        """The working tab of the deck `context`, opened after the last tab of any deck (tab-contexts.md E7) unless it
        has one; it is not shown yet."""
        tab = self.working_tab(context)
        if tab is not None:
            return tab
        tab = CenterTab(DECK, mode=mode, context=context)
        last = max((i for i, t in enumerate(self._tabs) if isinstance(t.context, Path)), default=-1)
        self._tabs.insert(last + 1, tab)
        self._mru.append(tab)
        self._sync_closable()
        self.tabs_changed.emit()
        return tab

    def deck_color(self, context) -> Optional[int]:
        """The bar color of the deck `context`, 0 to DECK_COLORS - 1: the first one no other open deck has (with more decks
        than colors, the one the fewest have), kept until the deck is closed; None for a tab with no deck."""
        if not isinstance(context, Path):
            return None
        if context not in self._colors:
            open_decks = {t.context for t in self._tabs}
            self._colors = {deck: color for deck, color in self._colors.items() if deck in open_decks}
            used = list(self._colors.values())
            self._colors[context] = min(range(DECK_COLORS), key=used.count)
        return self._colors[context]

    def order_decks(self, contexts: list) -> None:
        """Put the working tabs in the order of `contexts` (the decks' files; restore at start), the others after them in
        their order, each deck's other tabs with it (regroup)."""
        rank = {c: i for i, c in enumerate(contexts)}
        working = sorted(self.working_tabs, key=lambda t: rank.get(t.context, len(rank)))
        self._tabs = working + [t for t in self._tabs if t.kind != DECK]
        self.regroup()
        self.tabs_changed.emit()

    def retarget_deck(self, old: Path, new: Path) -> None:
        """The deck's file was renamed or archived: its tabs and its color follow it."""
        if old == new:
            return
        for tab in self._tabs:
            if tab.context == old:
                tab.context = new
        if old in self._colors:
            self._colors[new] = self._colors.pop(old)

    def regroup(self) -> None:
        """Put the tabs in the order of E7: each deck's working tab, then the other tabs of that deck in their order, then
        the tabs of no deck."""
        ordered: list[CenterTab] = []
        for work in self.working_tabs:
            ordered.append(work)
            ordered += [t for t in self._tabs if t.kind == FILE and isinstance(t.context, Path) and t.context == work.context]
        ordered += [t for t in self._tabs if t not in ordered]
        if ordered != self._tabs:
            self._tabs = ordered
            self.tabs_changed.emit()

    def _sync_closable(self) -> None:
        many = len(self.working_tabs) > 1
        for tab in self._tabs:
            tab.deck_closable = many

    @property
    def active(self) -> CenterTab:
        return self._active

    @property
    def mru(self) -> list[CenterTab]:
        return list(self._mru)

    @property
    def cycling(self) -> bool:
        """A Ctrl+Tab series is under way (cycle() without end_cycle())."""
        return self._cycle is not None

    def tab_for(self, path: Path) -> Optional[CenterTab]:
        return next((t for t in self._tabs if t.kind == FILE and t.path == path), None)

    def page_tab(self, page: str) -> Optional[CenterTab]:
        return next((t for t in self._tabs if t.kind == PAGE and t.page == page), None)

    def add_page(self, page: str) -> CenterTab:
        """The tab of the page `page`, opened at the end of the strip unless it has one; it is not shown yet."""
        tab = self.page_tab(page)
        if tab is not None:
            return tab
        tab = CenterTab(PAGE, mode="", context=None, page=page)
        self._tabs.append(tab)
        self._mru.append(tab)
        self.tabs_changed.emit()
        return tab

    def add_file(self, path: Path, on_saved: Optional[Callable[[tuple[str, str]], None]] = None, *, slide: bool = False,
                 occurrence: Optional[tuple] = None, mode: str = "source") -> CenterTab:
        """The file tab of `path`, opened at the end of the strip unless it has one; it is not shown yet. `slide`:
        the file is a slide's, so the tab has every mode; it starts in `mode`."""
        tab = self.tab_for(path)
        if tab is not None:
            if on_saved is not None:
                tab.on_saved = on_saved
            return tab
        tab = CenterTab(FILE, path, mode if slide else "source", on_saved, slide, occurrence)
        self._tabs.append(tab)
        self._mru.append(tab)
        self.tabs_changed.emit()
        return tab

    def activate(self, tab: CenterTab) -> None:
        """Show `tab`; it becomes the most recently used."""
        self._cycle = None
        self._set_active(tab, touch=True)

    def close(self, tab: CenterTab) -> Optional[CenterTab]:
        """Close a file tab, or a working tab while another is open (the window closes the deck's other tabs first). When
        it was the one shown, the most recently used of the others is shown instead and returned; else None."""
        if not tab.closable or tab not in self._tabs:
            raise ValueError("only an open file tab can be closed")
        self._cycle = None
        was_active = tab is self._active
        self._tabs.remove(tab)
        self._mru.remove(tab)
        self._sync_closable()
        self.tabs_changed.emit()
        if not was_active:
            return None
        self._set_active(self._mru[0], touch=False)
        return self._active

    def step(self, direction: int) -> CenterTab:
        """Ctrl+PgDn (`direction` 1) and Ctrl+PgUp (-1): the next (previous) tab in strip order, wrapping past
        either end; shown and made the most recently used, as a click does."""
        index = self._tabs.index(self._active)
        self.activate(self._tabs[(index + direction) % len(self._tabs)])
        return self._active

    def close_others(self, tab: CenterTab) -> list[CenterTab]:
        """The other file and page tabs (the tab strip's context menu's Close others), in strip order; a deck is closed
        from its own working tab."""
        return [t for t in self._tabs if t.kind in (FILE, PAGE) and t is not tab]

    def close_right(self, tab: CenterTab) -> list[CenterTab]:
        """The file and page tabs after `tab` in strip order (Close all to the right)."""
        return [t for t in self._tabs[self._tabs.index(tab) + 1:] if t.kind in (FILE, PAGE)]

    def cycle(self, step: int = 1) -> CenterTab:
        """Ctrl+Tab (`step` 1) and Ctrl+Shift+Tab (-1): show the next (previous) tab in most-recently-used order.
        A series of calls walks on through that order; end_cycle() (Ctrl released) makes the tab it stopped at the
        most recently used, so that a single Ctrl+Tab goes back and forth between the last two tabs."""
        if self._cycle is None:
            self._cycle, self._cycle_at = list(self._mru), 0
        self._cycle_at = (self._cycle_at + step) % len(self._cycle)
        self._set_active(self._cycle[self._cycle_at], touch=False)
        return self._active

    def end_cycle(self) -> None:
        if self._cycle is not None:
            self._cycle = None
            self._touch(self._active)

    def _set_active(self, tab: CenterTab, *, touch: bool) -> None:
        if tab not in self._tabs:
            raise ValueError("not an open tab")
        if touch:
            self._touch(tab)
        if tab is not self._active:
            self._active = tab
            self.active_changed.emit(tab)

    def _touch(self, tab: CenterTab) -> None:
        self._mru.remove(tab)
        self._mru.insert(0, tab)


class _TabButton(ClickFrame):
    """One tab: its name, elided to the room it gets, and for a file tab an "x". The left button activates it, the
    middle button closes a file tab."""

    close_requested = Signal()
    close_others_requested = Signal()
    close_right_requested = Signal()
    reveal_requested = Signal()
    show_in_deck_requested = Signal()
    duplicate_requested = Signal()

    def __init__(self, tab: CenterTab) -> None:
        super().__init__()
        self.tab = tab
        self.setObjectName(q.TAB)
        self.setProperty("active", False)
        self.setFixedHeight(TAB_HEIGHT)
        self.setMinimumWidth(TAB_MIN_WIDTH)
        self.setMaximumWidth(TAB_MAX_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        row = QHBoxLayout(self)
        row.setContentsMargins(SPACE.xl, 0, SPACE.xs, 0)
        self.deck_name = ""
        self.deck_color: Optional[int] = None
        row.setSpacing(SPACE.s_2xs)
        self.label = ElidedLabel()
        self.label.setObjectName(q.TAB_LABEL)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self.label, 1)
        self.close_button: Optional[IconButton] = None
        if tab.kind in (FILE, DECK, PAGE):
            # Compact tab actions preserve the tab height and leave room for the filename. A working tab's is there
            # only while another deck is open (set_closable).
            self.close_button = IconButton("close", "Close deck" if tab.kind == DECK else "Close tab", size=14)
            self.close_button.clicked.connect(self.close_requested)
            row.addWidget(self.close_button)
            self.close_button.setVisible(tab.closable)

    def set_closable(self, closable: bool) -> None:
        if self.close_button is not None and self.close_button.isVisibleTo(self) != closable:
            self.close_button.setVisible(closable)
            self.updateGeometry()

    def set_deck(self, color: Optional[int], name: str = "") -> None:
        """The color of the deck the tab belongs to (None: no deck) and its name, for the bar above and the menu."""
        self.deck_color, self.deck_name = color, name

    def set_label(self, text: str, tooltip: str) -> None:
        self.label.set_full_text(text)
        self.label.setToolTip(tooltip or text)
        self.setAccessibleName(text)
        self.updateGeometry()

    def set_active(self, active: bool) -> None:
        if self.property("active") != active:
            self.setProperty("active", active)
            for widget in (self, self.label):
                widget.style().unpolish(widget)
                widget.style().polish(widget)

    def sizeHint(self):
        hint = super().sizeHint()
        self.label.ensurePolished()
        room = self.label.fontMetrics().horizontalAdvance(self.label.full_text()) + 10
        margins = self.layout().contentsMargins()
        extra = margins.left() + margins.right() + (
            self.close_button.width() + 2 if self.close_button is not None and self.close_button.isVisibleTo(self) else 0)
        hint.setWidth(min(TAB_MAX_WIDTH, max(TAB_MIN_WIDTH, room + extra)))
        return hint

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton and self.tab.closable and self.rect().contains(
                event.position().toPoint()):
            self.close_requested.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        elif event.key() == Qt.Key.Key_Delete and self.tab.closable:
            self.close_requested.emit()
        else:
            super().keyPressEvent(event)

    def _menu(self) -> PopoverMenu:
        """Close, Close others, Close all to the right, Duplicate tab, Show in Explorer (D5 of the plan)."""
        menu = PopoverMenu(self, min_width=200)
        menu.add_item("close", "Close deck" if self.tab.kind == DECK else "Close", enabled=self.tab.closable,
                      tip="Close this tab")
        menu.add_item("close_others", "Close others", tip="Close every other tab that can be closed")
        menu.add_item("close_right", "Close all to the right", tip="Close the tabs right of this one")
        menu.add_separator()
        if self.tab.kind == FILE and self.deck_name:
            menu.add_item("show_in_deck", f"Show in deck {self.deck_name}",
                          tip="Select this slide in the deck's slide list")
        menu.add_item("duplicate", "Duplicate tab", enabled=self.tab.kind == DECK,
                      detail="" if self.tab.kind == DECK else "Only the slide tab can be duplicated",
                      tip="Open the same deck in a second tab")
        menu.add_item("reveal", open_path.REVEAL_TEXT, enabled=self.tab.kind != PAGE,
                      tip="Show the tab's file in the file manager")
        menu.triggered.connect(self._on_menu_action)
        return menu

    def contextMenuEvent(self, event) -> None:
        menu = self._menu()
        menu.closed.connect(menu.deleteLater)
        menu.popup_at(self.mapToGlobal(event.pos()))
        event.accept()

    def _on_menu_action(self, key: str) -> None:
        {
            "close": self.close_requested,
            "close_others": self.close_others_requested,
            "close_right": self.close_right_requested,
            "reveal": self.reveal_requested,
            "show_in_deck": self.show_in_deck_requested,
            "duplicate": self.duplicate_requested,
        }[key].emit()


class _DeckBar(QFrame):
    """The bar above the tabs of one deck, in the deck's color, with its name (elided; the tooltip has all of it).
    A click shows the tab below the pointer."""

    def __init__(self, parent: "_TabRow") -> None:
        super().__init__(parent)
        self.setObjectName(q.DECK_BAR)
        self.setProperty("deckColor", "")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.buttons: list[_TabButton] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(SPACE.xl, 0, SPACE.xs, 0)        # the name starts where the tab's does
        self.label = ElidedLabel()
        self.label.setObjectName(q.DECK_BAR_LABEL)
        row.addWidget(self.label, 1)

    def show_deck(self, color: int, name: str, buttons: list[_TabButton]) -> None:
        self.buttons = buttons
        if self.label.full_text() != name:
            self.label.set_full_text(name)
            self.setToolTip(name)
            self.setAccessibleName(name)
        if self.property("deckColor") != str(color):
            self.setProperty("deckColor", str(color))
            self.style().unpolish(self)
            self.style().polish(self)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()          # or the release would go to the row

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(pos):
            x = self.mapToParent(pos).x()
            button = next((b for b in self.buttons if b.geometry().left() <= x <= b.geometry().right()), None)
            if button is not None:
                button.clicked.emit()
        event.accept()


class _TabRowLayout(QHBoxLayout):
    """Places the decks' bars each time it has placed the tabs."""

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self.parentWidget().place_bars()


class _TabRow(Surface):
    """The tabs side by side and, above them, one bar for each run of tabs of the same deck."""

    def __init__(self) -> None:
        super().__init__()
        self.bars: list[_DeckBar] = []
        self.row = _TabRowLayout(self)
        self.row.setContentsMargins(0, DECK_BAR_HEIGHT, 0, 0)
        self.row.setSpacing(SPACE.s_2xs)
        self.row.addStretch(1)

    def set_buttons(self, buttons: list[_TabButton]) -> None:
        """Give each deck among `buttons` (in strip order) its bar; tabs of no deck have none."""
        runs: list[list[_TabButton]] = []
        for button in buttons:
            if button.deck_color is None:
                continue
            if runs and runs[-1][0].tab.context == button.tab.context:
                runs[-1].append(button)
            else:
                runs.append([button])
        while len(self.bars) > len(runs):
            bar = self.bars.pop()
            bar.hide()
            bar.deleteLater()
        while len(self.bars) < len(runs):
            self.bars.append(_DeckBar(self))
        for bar, run in zip(self.bars, runs):
            bar.show_deck(run[0].deck_color, run[0].deck_name, run)
            bar.show()
        self.place_bars()

    def place_bars(self) -> None:
        for bar in self.bars:
            left, right = bar.buttons[0].geometry().left(), bar.buttons[-1].geometry().right()
            bar.setGeometry(left, 0, right - left + 1, DECK_BAR_HEIGHT)


class _TabScroll(QScrollArea):
    """The tabs' row: the wheel moves it sideways."""

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (delta.x() or delta.y()))
        event.accept()


class TabStrip(Surface):
    """The tabs above the center column's views. It draws what the center tells it (set_tabs, set_active,
    set_label) and reports clicks; with more tabs than fit, they shrink to TAB_MIN_WIDTH, then the row scrolls."""

    activate_requested = Signal(object)     # the CenterTab clicked
    close_requested = Signal(object)        # the CenterTab whose "x" or middle button was pressed
    close_others_requested = Signal(object)     # its context menu's Close others
    close_right_requested = Signal(object)      # its context menu's Close all to the right
    reveal_requested = Signal(object)           # its context menu's Show in Explorer
    show_in_deck_requested = Signal(object)     # its context menu's Show in deck: the deck's working tab
    duplicate_requested = Signal(object)        # its context menu's Duplicate tab: the slide tab's slide in a tab of its own

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName(q.TAB_STRIP)
        self._buttons: dict[CenterTab, _TabButton] = {}
        outer = QHBoxLayout(self)
        outer.setContentsMargins(SPACE.md, 0, SPACE.md, 0)
        outer.setSpacing(SPACE.s_2xs)
        self._left = IconButton("chevron_left", "Scroll the tabs left", size=16)
        self._right = IconButton("chevron_right", "Scroll the tabs right", size=16)
        self._left.clicked.connect(lambda: self._scroll_by(-1))
        self._right.clicked.connect(lambda: self._scroll_by(1))
        self._scroll = _TabScroll()
        self._scroll.setObjectName(q.SURFACE)
        self._scroll.viewport().setObjectName(q.SURFACE)
        self._scroll.setFrameShape(_TabScroll.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFixedHeight(DECK_BAR_HEIGHT + TAB_HEIGHT)
        self._inner = _TabRow()
        self._row = self._inner.row
        self._scroll.setWidget(self._inner)
        outer.addWidget(self._left, 0, Qt.AlignmentFlag.AlignBottom)       # beside the tabs, not the decks' bars
        outer.addWidget(self._scroll, 1)
        outer.addWidget(self._right, 0, Qt.AlignmentFlag.AlignBottom)
        self._active: Optional[CenterTab] = None
        # Once the layout has the new sizes: the arrows, and the tab on show scrolled into view.
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(0)
        self._settle.timeout.connect(self._settled)
        self._scroll.horizontalScrollBar().valueChanged.connect(lambda _value: self._arrows())
        self._scroll.horizontalScrollBar().rangeChanged.connect(lambda _low, _high: self._arrows())
        self._arrows()

    def tab_buttons(self) -> list[_TabButton]:
        """The tabs' widgets in strip order (tests, and the center's labels)."""
        return list(self._buttons.values())

    def deck_bars(self) -> list[_DeckBar]:
        """The bars naming the decks, in strip order."""
        return list(self._inner.bars)

    def set_tabs(self, tabs: list[CenterTab], labels: Callable[[CenterTab], tuple[str, str]],
                 decks: Optional[Callable[[CenterTab], Optional[tuple[int, str]]]] = None) -> None:
        """Show exactly `tabs`, in this order; `labels(tab)` is (text, tooltip) for a tab that is new, `decks(tab)` the
        (color, name) of the deck a tab belongs to, if any."""
        for tab in [t for t in self._buttons if t not in tabs]:
            button = self._buttons.pop(tab)
            self._row.removeWidget(button)
            button.hide()
            button.deleteLater()
        for index, tab in enumerate(tabs):
            button = self._buttons.get(tab)
            if button is None:
                button = self._buttons[tab] = _TabButton(tab)
                button.set_label(*labels(tab))
                button.clicked.connect(lambda t=tab: self.activate_requested.emit(t))
                button.close_requested.connect(lambda t=tab: self.close_requested.emit(t))
                button.close_others_requested.connect(lambda t=tab: self.close_others_requested.emit(t))
                button.close_right_requested.connect(lambda t=tab: self.close_right_requested.emit(t))
                button.reveal_requested.connect(lambda t=tab: self.reveal_requested.emit(t))
                button.show_in_deck_requested.connect(lambda t=tab: self.show_in_deck_requested.emit(t))
                button.duplicate_requested.connect(lambda t=tab: self.duplicate_requested.emit(t))
                self._row.insertWidget(index, button)
        self._buttons = {tab: self._buttons[tab] for tab in tabs}
        for index, tab in enumerate(tabs):
            button = self._buttons[tab]
            if self._row.indexOf(button) != index:           # the order changed (a deck's tabs are kept together)
                self._row.removeWidget(button)
                self._row.insertWidget(index, button)
            button.set_closable(tab.closable)
            deck = decks(tab) if decks is not None else None
            button.set_deck(*(deck if deck is not None else (None, "")))
        self._inner.set_buttons(list(self._buttons.values()))
        self.set_active(self._active)
        self._settle.start()

    def set_active(self, tab: Optional[CenterTab]) -> None:
        self._active = tab
        for other, button in self._buttons.items():
            button.set_active(other is tab)
        self._settle.start()

    def set_label(self, tab: CenterTab, text: str, tooltip: str = "") -> None:
        button = self._buttons.get(tab)
        if button is not None and (button.label.full_text() != text or button.label.toolTip() != (tooltip or text)):
            button.set_label(text, tooltip)
            self._settle.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrows()

    def _settled(self) -> None:
        button = self._buttons.get(self._active)
        if button is not None and button.isVisibleTo(self):
            self._scroll.ensureWidgetVisible(button, 24, 0)
        self._arrows()

    def _scroll_by(self, direction: int) -> None:
        bar = self._scroll.horizontalScrollBar()
        bar.setValue(bar.value() + direction * max(1, self._scroll.viewport().width() * 3 // 4))

    def _arrows(self) -> None:
        """The scroll arrows are there only when the tabs do not fit."""
        bar = self._scroll.horizontalScrollBar()
        overflow = bar.maximum() > 0
        self._left.setVisible(overflow)
        self._right.setVisible(overflow)
        self._left.setEnabled(bar.value() > 0)
        self._right.setEnabled(bar.value() < bar.maximum())
