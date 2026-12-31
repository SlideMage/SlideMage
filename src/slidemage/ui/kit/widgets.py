# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reusable widgets of the redesigned UI (UI_REDESIGN_PLAN.md, step 1).

All colors, radii and fonts come from kit_qss.py (driven by the tokens), so a
widget here only sets object names and dynamic properties and never
hard-codes a color. APIs are small and signal-based: widgets report what the
user did, callers decide what it means.

Icons are Material Icons ligatures: an icon is the font's text, e.g.
IconLabel("expand_more"); fonts.load_fonts() must have run first.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
import re
import threading
import time
from weakref import WeakSet

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAccessible, QColor, QCursor, QFont, QGuiApplication, QIcon, QImage, QKeyEvent, QMouseEvent, QPainter, QPixmap,
                           QRegion)

try:                    # Qt 6.8 and later; older Qt has no live announcements
    from PySide6.QtGui import QAccessibleAnnouncementEvent
except ImportError:
    QAccessibleAnnouncementEvent = None
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitterHandle,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ...progress import Progress
from ..background import run_in_background_with_progress
from . import kit_qss as q
from .fonts import load_fonts
from .tokens import SPACE, FONT_ICONS, FONT_SANS, SHADOWS


def icon_font(px: int) -> QFont:
    font = QFont(FONT_ICONS)
    font.setPixelSize(px)
    return font


def draw_glyph(glyph: str, color: str, glyph_px: int, canvas_px: int, scale: int) -> QImage:
    """Draw a Material Icons ligature at physical scale, centered on a transparent square."""
    load_fonts()
    image = QImage(canvas_px * scale, canvas_px * scale, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setFont(icon_font(glyph_px * scale))
    painter.setPen(QColor(color))
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return image


def glyph_icon(name: str, color: str, px: int = 16) -> QIcon:
    """A Material Icons name as a QIcon with 1x and 2x pixmaps."""
    icon = QIcon()
    for scale in (1, 2):
        pixmap = QPixmap.fromImage(draw_glyph(name, color, px, px, scale))
        pixmap.setDevicePixelRatio(scale)
        icon.addPixmap(pixmap)
    return icon


def apply_shadow(widget: QWidget, name: str = "raised") -> None:
    """Drop shadow from the SHADOWS tokens. A graphics effect re-renders the
    widget's children through it, so use it on small or static widgets (toast,
    raised card), not on large scrolling content."""
    shadow = SHADOWS[name]
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(shadow.blur)
    effect.setOffset(0, shadow.dy)
    effect.setColor(QColor(0, 0, 0, shadow.alpha))
    widget.setGraphicsEffect(effect)


def clear_layout(layout: QLayout) -> None:
    """Remove everything from `layout` (nested layouts too); the widgets are gone now, not at the next event loop.
    Each is hidden first: a widget that was never shown (built and replaced in one event) would otherwise be
    shown as a window of its own once its parent is gone, until deleteLater runs -- a small flash on screen."""
    while (item := layout.takeAt(0)) is not None:
        if (widget := item.widget()) is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def announce(widget: QWidget, text: str) -> None:
    """Tell assistive technology `text` as a polite live region (it waits for what is being read); `widget` is
    what the announcement belongs to. Nothing happens where Qt cannot announce (before Qt 6.8)."""
    if QAccessibleAnnouncementEvent is None:
        return
    event = QAccessibleAnnouncementEvent(widget, text)
    event.setPoliteness(QAccessible.AnnouncementPoliteness.Polite)
    QAccessible.updateAccessibility(event)


def _repolish(widget: QWidget) -> None:
    """Re-evaluate QSS after a dynamic property changed (Qt does not do it
    by itself), including descendants whose rules depend on the parent."""
    for w in (widget, *widget.findChildren(QWidget)):
        w.style().unpolish(w)
        w.style().polish(w)
        w.update()


def set_property(widget: QWidget, name: str, value: object) -> None:
    widget.setProperty(name, value)
    _repolish(widget)


CLEAR_ICON_PX = 22          # Qt's own "x" in a search box is 16 px: small to hit and to see in a list of slides


class _LargeClearIcon(QProxyStyle):
    """Qt sizes, places and paints the "x" of a search box from this one metric: a bigger value makes the button
    bigger and still keeps it at the right end (setting the button's own size left it hanging over the edge)."""

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PixelMetric.PM_LineEditIconSize and isinstance(widget, QLineEdit):
            return CLEAR_ICON_PX
        return super().pixelMetric(metric, option, widget)


def enable_clear_button(edit: QLineEdit) -> None:
    """The "x" at the right end of a search box that empties it, larger than Qt's default."""
    edit.setClearButtonEnabled(True)
    style = _LargeClearIcon()
    style.setParent(edit)       # the box owns it: it goes with the box
    edit.setStyle(style)


def show_problem(label: QLabel, text: str) -> None:
    label.setText(text)
    set_property(label, "tone", "error")
    label.setVisible(bool(text))


class CurrentPageStack(QStackedWidget):
    """A QStackedWidget whose size hints are those of the page on show only. Qt's own take the largest of all the pages,
    hidden ones too, so one wide page (a theme form) kept a splitter around the stack from being dragged narrower for
    as long as that page was open."""

    def minimumSizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.minimumSizeHint().expandedTo(page.minimumSize()) if page is not None else super().minimumSizeHint()

    def sizeHint(self) -> QSize:
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()


class ResetSplitterHandle(QSplitterHandle):
    """Ask the owning splitter to restore its default sizes through its `reset_requested` signal."""

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.splitter().reset_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class ClickFrame(QFrame):
    """A frame that emits `clicked` when the left button is released over it: the base of the kit's
    clickable rows, chips and tiles."""

    clicked = Signal()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class IconLabel(QLabel):
    """A Material icon drawn as text, by name ("more_vert", "lock", ...)."""

    def __init__(self, name: str, size: int = 18, parent: QWidget | None = None) -> None:
        super().__init__(name, parent)
        self.setObjectName(q.ICON)
        self.setFont(icon_font(size))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(size + 2, size + 2)

    def set_icon(self, name: str) -> None:
        self.setText(name)

    def set_tone(self, tone: str) -> None:
        """"error", "ok", "warning", "strong" or "muted" colors the icon; "" is the default gray."""
        set_property(self, "tone", tone)


class ElidedLabel(QLabel):
    """One line of text, cut with … to the width it gets (it never asks for more); the whole text is the tooltip
    and `full_text()`."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def full_text(self) -> str:
        return self._full

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, self.width()))


class _EnterPresses:
    """Mixin for a button: Enter presses it like Space does (Qt does it only for the default button of a dialog)."""

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


def choose_color(parent, current: str | None = None, title: str = "Choose a color") -> QColor | None:
    """The one color picker of the app (the theme form's swatches, the Color menu's "Custom color..."): Qt's dialog,
    starting at `current` (any QColor name; white when None). None when canceled."""
    chosen = QColorDialog.getColor(QColor(current or "#ffffff"), parent, title)
    return chosen if chosen.isValid() else None


class ColorSwatchButton(QPushButton):
    """Display a color beside the caller's label; dialog and storage belong to the caller."""

    def __init__(self, label: str) -> None:
        super().__init__(label)

    def set_color(self, color: str | QColor) -> None:
        # Keep the existing opaque swatch even when the pen color includes alpha.
        self.setStyleSheet(f"border-left: 22px solid {QColor(color).name()}; padding: {SPACE.xs}px {SPACE.md}px;")


class IconButton(_EnterPresses, QToolButton):
    """Flat icon-only button (30 px for the prototype's 18 px icon). `clicked`
    is the plain QAbstractButton signal; `set_active(True)` keeps the hover
    wash while the menu it opened is showing. Its tooltip is also its accessible name (the text is the icon's
    ligature, which a screen reader would spell out)."""

    def __init__(self, name: str, tooltip: str = "", size: int = 18, parent: QWidget | None = None,
                 *, faint: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName(q.ICON_BUTTON)
        self.setProperty("faint", faint)
        self.setText(name)
        self.setFont(icon_font(size))
        self.setToolTip(tooltip)
        self.setFixedSize(size + 12, size + 12)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def setToolTip(self, tip: str) -> None:
        super().setToolTip(tip)
        self.setAccessibleName(tip)

    def set_icon(self, name: str) -> None:
        self.setText(name)

    def set_active(self, active: bool) -> None:
        set_property(self, "active", active)

    def set_faint(self, faint: bool) -> None:
        """Dim the glyph; the caller controls row hover and focus feedback (SlideMage v0.14.36)."""
        set_property(self, "faint", faint)


class DropdownButton(ClickFrame):
    """A label with a chevron that opens a menu: the deck switcher, the side panel picker.
    `name` is the object name its QSS rules are written for; `clicked` is emitted on
    release, `set_active` shows the menu is open. It is a Tab stop (not a click target of the focus, so the 2px
    ring is a keyboard ring) and Enter, Space and ↓ open the menu like a click."""

    RING = 2    # the width of the focus ring, a transparent border until it has the focus (see kit_qss.py)

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        layout = QHBoxLayout(self)
        # Reserve the focus border inside compact dropdown padding.
        layout.setContentsMargins(SPACE.md - self.RING, SPACE.xs - self.RING, SPACE.xs - self.RING, SPACE.xs - self.RING)
        layout.setSpacing(SPACE.sm)
        self._label = QLabel()
        layout.addWidget(self._label)
        layout.addWidget(IconLabel("expand_more", 20))

    def text(self) -> str:
        return self._label.text()

    def set_text(self, text: str, *, max_width: int | None = None) -> None:
        """Optionally elide the label to fit the whole button within `max_width`."""
        if max_width is not None:
            self._label.ensurePolished()
            layout = self.layout()
            margins = layout.contentsMargins()
            overhead = (margins.left() + margins.right() + 2 * self.RING + layout.spacing()
                        + layout.itemAt(1).sizeHint().width())
            text = self._label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight,
                                                       max(0, max_width - overhead))
        self._label.setText(text)

    def set_active(self, active: bool) -> None:
        set_property(self, "active", active)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Down):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        # The :hover rule needs a repolish of this frame, not just of the label under the pointer.
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            _repolish(self)
        return super().event(event)


class _UnfocusedWheelGuard(QObject):
    """Passes wheel turns over a dropdown or number field without focus on to the page around it.

    It filters `window` and the widgets in it, not the application: with an application-wide Python filter, a focus
    change while Settings was open sent Qt's own objects of a web view (the terminal, the preview) through Python,
    and PySide crashed wrapping them. A widget added later is watched when its parent reports it polished."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._watched: WeakSet[QWidget] = WeakSet()
        self._watch(window)

    def _watch(self, widget: QWidget) -> None:
        for each in (widget, *widget.findChildren(QWidget)):
            if each in self._watched:
                continue
            self._watched.add(each)
            if isinstance(each, (QComboBox, QAbstractSpinBox)):
                _no_wheel_focus(each)
            each.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        kind = event.type()
        if kind == QEvent.Type.ChildPolished:
            child = event.child()
            if isinstance(child, QWidget):
                self._watch(child)      # a field built later: Qt gives focus on a wheel turn before any filter runs
            return False
        if kind != QEvent.Type.Wheel or not isinstance(obj, (QComboBox, QAbstractSpinBox)) or obj.hasFocus():
            return False
        event.ignore()      # not accepted: Qt passes it to the parents, so the scroll area scrolls
        return True


def _no_wheel_focus(widget: QWidget) -> None:
    if widget.focusPolicy() == Qt.FocusPolicy.WheelFocus:
        widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


def ignore_unfocused_wheel(window: QWidget) -> None:
    """In `window`, the mouse wheel changes a dropdown or number field only after a click into it.

    Without this, scrolling a long page changes whichever field passes under the pointer. A click gives
    the field focus (focus by wheel is turned off), and from then on the wheel works on it as usual."""
    _UnfocusedWheelGuard(window)


def section_rule() -> QFrame:
    """A full-width hairline in the line color, between the big sections of a sheet tab."""
    rule = QFrame()
    rule.setObjectName(q.SECTION_RULE)
    rule.setFixedHeight(1)
    return rule


def caption(text: str = "", tone: str = "") -> QLabel:
    """A wrapping line of small gray text under a control; tone "error" turns it red."""
    label = QLabel(text)
    label.setObjectName(q.PANEL_CAPTION)
    label.setWordWrap(True)
    if tone:
        label.setProperty("tone", tone)
    return label


BREAK_AFTER = re.compile(r"([/\\_.])(?=\S)")


def breakable(text: str) -> str:
    """`text` with a zero-width space after each slash, backslash, _ and . inside a word: a wrapping label cannot be
    narrower than its longest word, and a path (above all a Windows path without spaces) is one word wider than a
    sheet."""
    return BREAK_AFTER.sub("\\1\u200b", text)


def row(*widgets: QWidget, stretch: int = 0) -> QWidget:
    """`widgets` side by side; the `stretch`-th one takes the spare width."""
    box = Surface()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(SPACE.md)
    for index, widget in enumerate(widgets):
        layout.addWidget(widget, 1 if index == stretch else 0)
    return box


def columns(*widgets: QWidget) -> QWidget:
    """`widgets` side by side, as wide as each other and level at the top: two form fields in a
    line."""
    box = Surface()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(SPACE.xl)
    for widget in widgets:
        layout.addWidget(widget, 1, Qt.AlignmentFlag.AlignTop)
    return box


def action_row(title: str, note: str, button: QWidget) -> QWidget:
    """A name with a one-line caption under it and its `button` at the right: one thing a sheet lets
    you run (Maintenance of Deck settings, the rows of Settings' Project and About tabs)."""
    box = Surface()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(SPACE.xl)
    texts = QVBoxLayout()
    texts.setSpacing(SPACE.s_2xs)
    name = QLabel(title)
    name.setObjectName(q.ROW_NAME)
    texts.addWidget(name)
    texts.addWidget(caption(note))
    layout.addLayout(texts, 1)
    layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
    return box


class Button(_EnterPresses, QPushButton):
    """Text button. kind: "primary" (inverse fill), "secondary" (bordered),
    "ghost" (flat). `compact` is the smaller padding of toolbars. It takes the focus from the Tab key only, so the
    focus ring is a keyboard ring (a click does not draw it)."""

    def __init__(self, text: str, kind: str = "secondary", parent: QWidget | None = None, *,
                 compact: bool = False) -> None:
        super().__init__(text, parent)
        self.setProperty("kind", kind)
        self.setProperty("compact", compact)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)


class Surface(QFrame):
    """A transparent container for content on a white card. A plain QWidget
    or QFrame would take the app-wide page color (theme.py), not the card's."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(q.SURFACE)


class Page(Surface):
    """The content of a sheet tab (or of one step of it): a column of widgets, added through
    `body`."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(SPACE.xl)


class Card(QFrame):
    """White rounded panel on the gray page. Add content through `layout()`
    (a QVBoxLayout with the prototype's 12 px padding). `raised` adds the
    Material shadow; leave it off for big panels (see apply_shadow)."""

    def __init__(self, *, raised: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(q.CARD)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE.xl, SPACE.xl, SPACE.xl, SPACE.xl)
        layout.setSpacing(SPACE.md)
        if raised:
            apply_shadow(self, "raised")


class SegmentedControl(QFrame):
    """Exclusive pill switch such as View as [Instructor|During|After].

    items: (key, label) pairs. `tones` maps a key to "instructor", "during"
    or "after" so that segment is filled with that view color when active.
    `mono` uses the small monospace style of the EN/DE switch. `changed` is
    emitted with the key only for user clicks, not for set_current().

    `icons` maps a key to a Material icon shown before its label. `roving` makes it a radio group for the
    keyboard (the AI switch, the top bar's): only the current segment is in the tab order (else Qt lets Tab land on
    the first segment, selected or not), ←/→ ask for the neighboring segment (`changed`, like a click) and Enter
    clicks. Any segment that has the focus shows the ring. Whoever owns
    the control decides what a request means and calls set_current() to settle it."""

    changed = Signal(str)

    def __init__(
        self,
        items: Sequence[tuple[str, str]],
        *,
        current: str | None = None,
        tones: Mapping[str, str] | None = None,
        mono: bool = False,
        icons: Mapping[str, str] | None = None,
        roving: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(q.SEGMENTED)
        self._roving = roving
        self._icons: dict[str, IconLabel] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.xs, SPACE.xs, SPACE.xs, SPACE.xs)
        layout.setSpacing(SPACE.s_2xs)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        self._badges: dict[str, QLabel] = {}
        self._compact = False
        self._tooltips: dict[str, str] = {}
        self._why_not: dict[str, str] = {}      # segment -> why it cannot be chosen now (set_unavailable)
        for key, label in items:
            button = QPushButton(label)
            button.setCheckable(True)
            button.setProperty("kitSegment", True)
            button.setAccessibleName(label)
            button.setProperty("mono", mono)
            if tones and key in tones:
                button.setProperty("tone", tones[key])
            if icons and key in icons:
                button.setProperty("withIcon", True)   # the segment makes room for it
                self._icons[key] = IconLabel(icons[key], 17, button)
                self._icons[key].setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                self._icons[key].move(9, 6)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)      # the ring shows for the keyboard, not for a click
            button.clicked.connect(lambda _checked=False, k=key: self._on_clicked(k))
            button.installEventFilter(self)
            badge = QLabel(button)
            badge.setObjectName(q.SEGMENT_BADGE)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.hide()
            self._badges[key] = badge
            self._group.addButton(button)
            layout.addWidget(button)
            self._buttons[key] = button
        self.set_current(current if current is not None else (items[0][0] if items else None))

    def _on_clicked(self, key: str) -> None:
        self._settle()
        self.changed.emit(key)

    def current(self) -> str | None:
        for key, button in self._buttons.items():
            if button.isChecked():
                return key
        return None

    def set_current(self, key: str | None) -> None:
        if key in self._buttons:
            self._buttons[key].setChecked(True)
        self._settle()

    def clear_current(self) -> None:
        """No segment is current (a value that is none of them); a click, or set_current(), chooses one again."""
        self._group.setExclusive(False)
        for button in self._buttons.values():
            button.setChecked(False)
        self._group.setExclusive(True)
        self._settle()

    def _settle(self) -> None:
        """What follows the current segment: its icon's color, and the segment that is in the tab order."""
        current = self.current()
        for key, button in self._buttons.items():
            if key in self._icons:
                set_property(self._icons[key], "segment", "off" if key != current else button.property("tone") or "on")
            if self._roving:
                button.setFocusPolicy(Qt.FocusPolicy.TabFocus if key == current else Qt.FocusPolicy.NoFocus)

    def buttons(self) -> list[QPushButton]:
        return list(self._buttons.values())

    def show_only(self, keys: Sequence[str]) -> None:
        """Offer the segments `keys`; the others are hidden and the arrow keys pass them by."""
        for key, button in self._buttons.items():
            button.setVisible(key in keys)

    def set_segment_height(self, height: int) -> None:
        """Fix the segments' height (lower than usual, in the menu bar), with their icons in the middle."""
        for button in self._buttons.values():
            button.setFixedHeight(height)
        for icon in self._icons.values():
            icon.move(9, (height - icon.height()) // 2)

    def current_button(self) -> QPushButton | None:
        key = self.current()
        return None if key is None else self._buttons[key]

    def focus_current(self) -> None:
        if (button := self.current_button()) is not None:
            button.setFocus(Qt.FocusReason.TabFocusReason)

    def set_labels(self, labels: Mapping[str, str], *, tooltips: Mapping[str, str] | None = None,
                   compact: bool = False) -> None:
        """Relabel existing segments, preserving selection, signals and badges.

        `compact` also drops the native style's minimum text-button width.
        """
        self._compact = compact
        self._tooltips = dict(tooltips) if tooltips else {}
        for key, label in labels.items():
            self._buttons[key].setText(label)
            self._buttons[key].setToolTip(self._why_not.get(key) or self._tooltips.get(key, ""))
            self._buttons[key].setAccessibleName(label or self._tooltips.get(key, ""))
            self._fit_button(key)

    def set_unavailable(self, key: str, why: str | None, *, clickable: bool = False) -> None:
        """Mark a segment that cannot be chosen now, with `why` as its tooltip: grayed out and, unless `clickable`,
        disabled (a clickable one still emits `changed`, for the owner to turn into something else). None makes it
        available again (and gives back the tooltip set_labels() gave it)."""
        if why:
            self._why_not[key] = why
        else:
            self._why_not.pop(key, None)
        button = self._buttons[key]
        button.setEnabled(not why or clickable)
        button.setProperty("unavailable", bool(why))
        button.style().unpolish(button)
        button.style().polish(button)
        button.setToolTip(why or self._tooltips.get(key, ""))

    def _fit_button(self, key: str) -> None:
        button = self._buttons[key]
        width = 16777215   # Qt's default maximum widget width
        if self._compact:
            button.ensurePolished()
            option = QStyleOptionButton()
            button.initStyleOption(option)
            option.text = ""   # keep the style's padding, without its minimum for text buttons
            contents = button.fontMetrics().size(Qt.TextFlag.TextSingleLine, button.text())
            if button.property("badge"):
                contents.setWidth(contents.width() + self._badges[key].sizeHint().width() + 4)
            width = button.style().sizeFromContents(QStyle.ContentsType.CT_PushButton,
                                                   option, contents, button).width()
        button.setMaximumWidth(width)

    def set_badge(self, key: str, count: int) -> None:
        """A small red count on a segment ("2" lint errors); 0 hides it."""
        badge, button = self._badges[key], self._buttons[key]
        badge.setText("99+" if count > 99 else str(count))
        button.setProperty("badge", count > 0)   # the segment makes room for it
        _repolish(button)
        self._fit_button(key)
        badge.setVisible(count > 0)
        badge.adjustSize()
        self._place_badge(key)
        badge.raise_()

    def _place_badge(self, key: str) -> None:
        badge, button = self._badges[key], self._buttons[key]
        badge.move(max(0, button.width() - badge.width() - 4), 3)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:   # the segment grew to make room for its badge
            for key, button in self._buttons.items():
                if obj is button:
                    self._place_badge(key)
        elif self._roving and event.type() == QEvent.Type.KeyPress and obj in self._buttons.values():
            keys = [key for key, button in self._buttons.items() if not button.isHidden()]
            step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
            if step is not None:
                self._buttons[keys[(keys.index(self._key_of(obj)) + step) % len(keys)]].click()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                obj.click()
                return True
        return super().eventFilter(obj, event)

    def _key_of(self, button: QObject) -> str:
        return next(key for key, b in self._buttons.items() if b is button)


class _ElidedLabel(QLabel):
    """One line of text that ends in "…" when there is less room than it needs, and asks only for room for a few
    characters: a long text (a model's name) does not set the width of the column it sits in."""

    MIN_CHARACTERS = 6

    def minimumSizeHint(self) -> QSize:     # noqa: N802 -- Qt's name
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), self.fontMetrics().horizontalAdvance("M" * self.MIN_CHARACTERS)), hint.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        rect = self.contentsRect()
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(rect, int(self.alignment()) | int(Qt.AlignmentFlag.AlignVCenter),
                         self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width()))


class Chip(ClickFrame):
    """Small pill with an optional icon, e.g. "pinned 1-0-0" or "outdated".
    tone: neutral, muted, info, warning, error, ok. Emits `clicked`. A `pressable` chip is a button: a Tab stop
    (from Tab only, so the 2px focus ring is a keyboard ring) that Enter and Space press, named by its tooltip; its
    ring is a transparent border until it has the focus (kit_qss), so the chip does not move. An `elide` chip
    shortens its text with "…" rather than widen its column (say the full text in its tooltip).
    `mono` uses micro-size monospace metadata (SlideMage v0.14.36)."""

    RING = 2

    def __init__(self, text: str, tone: str = "neutral", icon: str | None = None,
                 parent: QWidget | None = None, *, pressable: bool = False, elide: bool = False,
                 mono: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName(q.CHIP)
        self.setProperty("mono", mono)
        self.setProperty("tone", tone)
        ring = self.RING if pressable else 0
        if pressable:
            self.setProperty("pressable", True)
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.md - ring, SPACE.s_2xs - ring, SPACE.md - ring, SPACE.s_2xs - ring)
        layout.setSpacing(SPACE.xs)
        self._icon = IconLabel(icon or "", 14, self)   # parented now: setVisible on a parentless one shows a window
        self._icon.setVisible(bool(icon))
        self._label = (_ElidedLabel if elide else QLabel)(text, self)
        layout.addWidget(self._icon)
        layout.addWidget(self._label, 1 if elide else 0)

    def text(self) -> str:
        return self._label.text()

    def set_text(self, text: str) -> None:
        self._label.setText(text)

    def set_tone(self, tone: str) -> None:
        set_property(self, "tone", tone)

    def setToolTip(self, tip: str) -> None:
        super().setToolTip(tip)
        if self.property("pressable"):
            self.setAccessibleName(tip)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.property("pressable") and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def set_icon(self, icon: str) -> None:
        self._icon.set_icon(icon)
        self._icon.setVisible(bool(icon))


class ToggleChip(QPushButton):
    """A pill that switches on and off, e.g. one of the views a slide "Appears in". `tone` is a view
    ("instructor", "during", "after"): on, the chip takes that view's colors; "info" makes it blue
    when on (a filter). It is a checkable
    button: `isChecked`, `setChecked` and `toggled` as usual."""

    def __init__(self, text: str, tone: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName(q.TOGGLE_CHIP)
        self.setProperty("tone", tone)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class RowButton(ClickFrame):
    """A clickable row for a choice with a name and a second line: a project of the picker, an action
    of the "No decks" page. Emits `clicked` unless disabled; `chip` is (text, tone) or empty. No `icon`, no icon's room.
    A `selectable` row of a list turns selected when clicked; whoever owns the list clears the others with
    set_selected(False). `elide_title` shortens a long name with "…" rather than widen the column (its tooltip has it).
    The height comes from the texts' fonts, so it fits at any scale."""

    def __init__(self, icon: str | None, title: str, sub: str = "", *, mono_sub: bool = False,
                 chip: tuple[str, str] = ("", ""), selectable: bool = False, elide_title: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(q.ROW_BUTTON)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.xl, SPACE.md, SPACE.xl, SPACE.md)
        layout.setSpacing(SPACE.xl)
        if icon:
            layout.addWidget(IconLabel(icon, 22))
        texts = QVBoxLayout()
        texts.setSpacing(SPACE.s_2xs)
        name = (_ElidedLabel if elide_title else QLabel)(title)
        name.setObjectName(q.ROW_NAME)
        if elide_title:
            self.setToolTip(title)
        texts.addWidget(name)
        self.sub = QLabel(sub)
        self.sub.setObjectName(q.PANEL_MONO if mono_sub else q.PANEL_CAPTION)
        self.sub.setWordWrap(True)
        texts.addWidget(self.sub)
        layout.addLayout(texts, 1)
        self.chip = Chip(*chip) if chip[0] else None
        if self.chip is not None:
            layout.addWidget(self.chip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if selectable:
            self.clicked.connect(lambda: self.set_selected(True))

    def selected(self) -> bool:
        return self.property("selected") is True

    def set_selected(self, selected: bool) -> None:
        set_property(self, "selected", selected)


class PlainList(QListWidget):
    """A list that shows what is behind it, on a Card say, for rows that bring their own hover and selection: fill it
    with setItemWidget."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(q.PLAIN_LIST)


class Badge(QLabel):
    """A small round count, e.g. what needs attention. tone: neutral, info, error."""

    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName(q.BADGE)
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_text(self, text: str) -> None:
        self.setText(text)
        self.adjustSize()

    def set_tone(self, tone: str) -> None:
        set_property(self, "tone", tone)


TEXT_ROLES = {"title": q.SHEET_TITLE, "heading": q.SHEET_SECTION, "body": q.LABEL_BODY, "secondary": q.LABEL_SECONDARY,
              "caption": q.PANEL_CAPTION, "mono": q.LABEL_MONO}


def text_label(text: str, role: str = "body") -> QLabel:
    """A label in one of the kit's text styles (TEXT_ROLES)."""
    if role not in TEXT_ROLES:
        raise ValueError(f"role must be one of {', '.join(TEXT_ROLES)}, not {role!r}")
    label = QLabel(text)
    label.setObjectName(TEXT_ROLES[role])
    return label


class ToolWindow(QWidget):
    """A separate, non-modal window on the page background: `body` to fill. It sets the family itself: the stylesheet's
    base rule has none, and without a parent's font a window would show the system's."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName(q.TOOL_WINDOW)
        self.setWindowTitle(title)
        self.setWindowIcon(QApplication.windowIcon())
        font = self.font()
        font.setFamily(FONT_SANS)
        self.setFont(font)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(SPACE.s_2xl, SPACE.s_2xl, SPACE.s_2xl, SPACE.s_2xl)
        self.body.setSpacing(SPACE.xl)


class Field(Surface):
    """A control under its label: the form row of sheets ("Title", "Load as")."""

    def __init__(self, label: str, control: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self.label = QLabel(label)
        self.label.setObjectName(q.FIELD_LABEL)
        layout.addWidget(self.label)
        layout.addWidget(control)


class ThumbnailGrid(Surface):
    """Exclusive choice among pictures with a caption, e.g. the frame gallery.

    items: (key, caption, image file) triples; a file that is missing leaves the
    picture empty. `chosen` is emitted with the key for user clicks only, like
    SegmentedControl.changed."""

    chosen = Signal(str)
    PICTURE = (112, 63)   # 16:9

    def __init__(self, items: Sequence[tuple[str, str, Path]], *, columns: int = 5, current: str | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(SPACE.md)
        self._tiles: dict[str, ClickFrame] = {}
        for index, (key, caption, image) in enumerate(items):
            tile = ClickFrame()
            tile.setObjectName(q.THUMB)
            tile.setCursor(Qt.CursorShape.PointingHandCursor)
            tile.setToolTip(caption)
            tile.clicked.connect(lambda k=key: self._on_click(k))
            layout = QVBoxLayout(tile)
            layout.setContentsMargins(SPACE.s_2xs, SPACE.s_2xs, SPACE.s_2xs, SPACE.s_2xs)
            layout.setSpacing(SPACE.xs)
            picture = QLabel()
            picture.setFixedSize(*self.PICTURE)
            picture.setScaledContents(True)
            picture.setPixmap(QPixmap(str(image)))
            layout.addWidget(picture)
            name = QLabel(caption)
            name.setObjectName(q.THUMB_CAPTION)
            layout.addWidget(name)
            grid.addWidget(tile, index // columns, index % columns)
            self._tiles[key] = tile
        self.set_current(current if current is not None else (items[0][0] if items else None))

    def _on_clicked(self, key: str) -> None:
        self._settle()
        self.changed.emit(key)

    def current(self) -> str | None:
        return next((key for key, tile in self._tiles.items() if tile.property("current")), None)

    def set_current(self, key: str | None) -> None:
        for name, tile in self._tiles.items():
            set_property(tile, "current", name == key)

    def _on_click(self, key: str) -> None:
        self.set_current(key)
        self.chosen.emit(key)


class MenuRow(QWidget):
    """One row of a menu or of the command palette: icon, text (with a muted second line `detail`)
    and a metadata column. `activated(key)` on click; the owner marks the current row."""

    activated = Signal(str)
    hovered = Signal(object)

    def __init__(self, key: str, text: str, meta: str, icon: str, tone: str, show_icon_slot: bool,
                 swatch: str, detail: str = "", indent: int = 0) -> None:
        super().__init__()
        self.key = key
        self.setObjectName(q.MENU_ROW)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("tone", tone)
        self.setProperty("current", False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.lg + indent, SPACE.sm, SPACE.xl, SPACE.sm)
        layout.setSpacing(SPACE.md)
        if show_icon_slot:
            layout.addWidget(IconLabel(icon, 18))
        if swatch:
            chip = QFrame()
            chip.setObjectName(q.MENU_SWATCH)
            chip.setFixedSize(14, 14)
            chip.setStyleSheet(f"background-color: {swatch};")   # the one thing a theme can't tell
            layout.addWidget(chip)
        label = QLabel(text)
        label.setObjectName(q.MENU_TEXT)
        if detail:
            lines = QVBoxLayout()
            lines.setSpacing(SPACE.s_2xs)
            lines.addWidget(label)
            second = QLabel(detail)
            second.setObjectName(q.MENU_META)
            second.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # clipped, not widening
            lines.addWidget(second)
            layout.addLayout(lines, 1)
        else:
            layout.addWidget(label, 1)
        if meta:
            meta_label = QLabel(meta)
            meta_label.setObjectName(q.MENU_META)
            layout.addWidget(meta_label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event: QEvent) -> None:
        self.hovered.emit(self)
        super().enterEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit(self.key)
        super().mouseReleaseEvent(event)


class Popover(QFrame):
    """A frameless popup under a button, closing on a click elsewhere or Esc;
    `closed` fires whenever it hides. Fill its `body` (a QVBoxLayout) and show it with popup_below()/popup_at(); the
    widget in `focus_target` (else the popover itself) gets the keyboard.

    `inline` makes it a child of its parent's window instead of a popup window: it stays where the compositor
    cannot move it, and a QComboBox inside it works like anywhere. Then the click outside and Esc are watched
    here: a click outside calls `dismiss()` unless `dismiss_outside` is False (a click on the anchor is left to
    the anchor), and Esc calls `escape()`; both close it by default. The Tab key stays inside it, and a close by
    Esc or by one of its buttons (`close_and_return`) gives the keyboard back to `focus_return`, else to the widget
    that had it when the popover opened, else to the anchor."""

    closed = Signal()

    def __init__(self, parent: QWidget | None = None, *, min_width: int = 220, inline: bool = False,
                 dismiss_outside: bool = True) -> None:
        if inline:
            super().__init__(parent.window() if parent is not None else None)
        else:
            super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName(q.MENU)
        self.setMinimumWidth(min_width)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(SPACE.xs, SPACE.xs, SPACE.xs, SPACE.xs)
        self.body.setSpacing(0)
        self.focus_target: QWidget | None = None
        self.focus_return: QWidget | None = None     # where the keyboard goes back to when it closes by Esc or a button
        self._inline, self._dismiss_outside = inline, dismiss_outside
        self._anchor: QWidget | None = None
        self._scrim: QWidget | None = None
        self._came_from: QWidget | None = None
        if inline:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.hide()

    def _prepare(self) -> None:
        """Called before the popup is positioned: build what is shown."""

    def popup_at(self, global_pos: QPoint) -> None:
        self._prepare()
        self._show_at(global_pos)

    def _show_at(self, global_pos: QPoint) -> None:
        self.adjustSize()
        if self._inline:
            window = self.parentWidget()
            point = window.mapFromGlobal(global_pos)
            self.move(max(0, min(point.x(), window.width() - self.width())), point.y())
            if self._dismiss_outside:
                self._cover(window)
            self.raise_()
            if not self.isVisible():
                self._came_from = QApplication.focusWidget()
        else:
            screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                x = min(global_pos.x(), area.right() - self.width())
                y = min(global_pos.y(), area.bottom() - self.height())
                global_pos = QPoint(max(area.left(), x), max(area.top(), y))
            self.move(global_pos)
        self.show()
        (self.focus_target or self).setFocus()

    def popup_below(self, anchor: QWidget, *, align_right: bool = False) -> None:
        self._anchor = anchor
        self._prepare()
        self.adjustSize()
        point = anchor.mapToGlobal(QPoint(anchor.width() - self.width() if align_right else 0, anchor.height() + 4))
        self._show_at(point)

    def dismiss(self) -> None:
        """A click outside an inline popover."""
        self.close()

    def escape(self) -> None:
        """Esc in an inline popover."""
        self.close_and_return()

    def close_and_return(self) -> None:
        """Close, and give the keyboard back to where it was."""
        self.close()
        for target in (self.focus_return, self._came_from, self._anchor):
            if target is not None and target.isVisible() and target.focusPolicy() != Qt.FocusPolicy.NoFocus:
                target.setFocus(Qt.FocusReason.OtherFocusReason)
                return

    def focusNextPrevChild(self, next: bool) -> bool:
        """Tab and Shift+Tab go round the widgets of an inline popover instead of leaving it."""
        focus = QApplication.focusWidget()
        if not (self._inline and self.isVisible() and focus is not None and (focus is self or self.isAncestorOf(focus))):
            return super().focusNextPrevChild(next)
        step = QWidget.nextInFocusChain if next else QWidget.previousInFocusChain
        candidate = step(focus)
        while candidate is not focus:
            if (candidate is not self and self.isAncestorOf(candidate) and candidate.isVisible() and candidate.isEnabled()
                    and candidate.focusPolicy() & Qt.FocusPolicy.TabFocus):
                candidate.setFocus(Qt.FocusReason.TabFocusReason if next else Qt.FocusReason.BacktabFocusReason)
                break
            candidate = step(candidate)
        return True

    def _cover(self, window: QWidget) -> None:
        """A transparent catcher over the window, under the popover: a click outside lands on it (the anchor is cut
        out, it stays the anchor's). Not an application-wide event filter: that is handed every QObject, including
        the ones being deleted, and wrapping those segfaults."""
        if self._scrim is None:
            self._scrim = _Scrim(window, self)
            window.installEventFilter(self)     # only the window: its resizes
        self._fit_scrim()
        self._scrim.show()
        self._scrim.raise_()

    def _fit_scrim(self) -> None:
        window, scrim = self.parentWidget(), self._scrim
        if scrim is None or window is None:
            return
        scrim.setGeometry(window.rect())
        region = QRegion(window.rect())
        if self._anchor is not None:
            region = region.subtracted(QRegion(QRect(self._anchor.mapTo(window, QPoint(0, 0)), self._anchor.size())))
        scrim.setMask(region)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Esc in an inline popover (from the widget that has the keyboard inside it)."""
        if self._inline and event.key() == Qt.Key.Key_Escape:
            self.escape()
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and obj is self.parentWidget() and self.isVisible():
            self._fit_scrim()
        return super().eventFilter(obj, event)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._scrim is not None:
            self._scrim.hide()
        self.closed.emit()


class _Scrim(QWidget):
    """See Popover._cover: a click on it is the click outside."""

    def __init__(self, window: QWidget, popover: Popover) -> None:
        super().__init__(window)
        self._popover = popover

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()
        self._popover.dismiss()


class PopoverMenu(Popover):
    """Popup list of actions with an optional right-hand metadata column
    (shortcut, count, date). On a click or Enter the menu closes, and `triggered(key)` fires on the
    next turn of the event loop, once the popup is gone: a dialog it opens then gets the mouse (on Wayland,
    one opened while the popup still held it took no clicks and froze the desktop, 2026-12-14). Rows are added with add_item/add_header/add_separator
    before popup_below()/popup_at().

    add_column() starts a further column and add_footer() a footer row below the columns (items and a
    right-hand add_note()); then the menu is the compact columns layout, ↑/↓ move within a column or the
    footer and ←/→ switch between them. `focus_first` opens it with the first enabled item current.

    add_title() is the first row of a context menu, on the shade of the page so it stands apart from the items.

    add_submenu() is a row that opens a flyout, a second popup menu right of this one (left if the screen has no
    room), top aligned with the row, like the submenus of the menu bar: it unfolds when the mouse rests on the row
    (a click opens it at once, and closes it when it is open) and folds again when the mouse moves on to another row; an item of it is
    `triggered` here. Opening it by keyboard (▸/Enter, ◂/Esc) is not supported yet."""

    triggered = Signal(str)
    _chosen = Signal(str)     # queued on to `triggered`

    def __init__(self, parent: QWidget | None = None, *, min_width: int = 220, focus_first: bool = False) -> None:
        super().__init__(parent, min_width=min_width)
        self._chosen.connect(self.triggered, Qt.ConnectionType.QueuedConnection)
        self._layout = self.body
        self._rows: list[MenuRow] = []
        self._row_group: list[int] = []   # the column (the footer last) of each row
        self._current = -1
        self._focus_first = focus_first
        self.current_key = ""             # the item the menu opens on (the deck switcher's current deck)
        self._entries: list[tuple] = []  # queued by add_*, built on popup
        self._submenus: dict[str, tuple[str, Callable[[PopoverMenu], PopoverMenu]]] = {}   # key -> (title, build)
        self._flyout: PopoverMenu | None = None
        self._flyout_key = ""             # the row whose flyout is open, or was just closed by a mouse press on it
        self._flyout_timer = QTimer(self)     # the pause before a hovered row opens its flyout (or a flyout folds)
        self._flyout_timer.setSingleShot(True)
        self._flyout_timer.timeout.connect(self._on_flyout_timer)
        self._flyout_todo: tuple[str, str] = ("", "")     # ("open" | "close", the row key)
        # While a flyout is open it holds the mouse grab, so the rows of this menu hear no hover: this timer looks
        # where the pointer is instead, to fold the flyout or swap it for another one.
        self._flyout_watch = QTimer(self)
        self._flyout_watch.setInterval(120)
        self._flyout_watch.timeout.connect(self._watch_flyout)

    def add_item(self, key: str, text: str, *, meta: str = "", icon: str = "",
                 tone: str = "", enabled: bool = True, swatch: str = "", detail: str = "", tip: str = "") -> None:
        """tone "danger" colors the text as an error; `swatch` is a color ("#rrggbb")
        shown as a small square before the text; `detail` is a muted second line; `tip` the row's hover text."""
        self._entries.append(("item", key, text, meta, icon, tone, enabled, swatch, detail, tip))

    def add_submenu(self, key: str, text: str, build: Callable[[PopoverMenu], PopoverMenu], *,
                    enabled: bool = True, tip: str = "") -> None:
        """A row with a trailing ▸ that shows the flyout `build(this menu)` returns, filled with its items and
        titled `text`; `key` only tells the rows apart."""
        self._submenus[key] = (text, build)
        self.add_item(key, text, meta="▸", enabled=enabled, tip=tip)

    def add_header(self, text: str) -> None:
        self._entries.append(("header", text))

    def add_title(self, text: str) -> None:
        """What the menu is about (a slide's id and title): shown on the page shade, above the sections."""
        self._entries.append(("title", text))

    def add_separator(self) -> None:
        self._entries.append(("sep",))

    def add_column(self) -> None:
        self._entries.append(("column",))

    def add_footer(self) -> None:
        self._entries.append(("footer",))

    def add_note(self, text: str) -> None:
        """A caption at the right end of the footer."""
        self._entries.append(("note", text))

    def has_item(self, key: str) -> bool:
        return any(e[0] == "item" and e[1] == key for e in self._entries)

    def replace_item(self, key: str, items: list[tuple[str, str, bool]]) -> None:
        """Put `items` ((key, text, enabled) rows) where the item `key` is; [] removes it. Works while the menu is
        open, for rows found after it opened (spelling suggestions, which take seconds): the rows are rebuilt and
        the row that was current stays current."""
        index = next((i for i, e in enumerate(self._entries) if e[0] == "item" and e[1] == key), None)
        if index is None:
            return
        self._entries[index:index + 1] = [("item", k, text, "", "", "", enabled, "", "", "")
                                          for k, text, enabled in items]
        if self.isVisible():
            current = self._rows[self._current].key if 0 <= self._current < len(self._rows) else ""
            self._build()
            self._set_current(next((i for i, row in enumerate(self._rows) if row.key == current), -1))
            self.adjustSize()

    def _build(self) -> None:
        clear_layout(self._layout)
        self._rows.clear()
        self._row_group.clear()
        self._current = -1
        self._flyout_key = ""
        columns = any(e[0] in ("column", "footer") for e in self._entries)
        set_property(self, "columns", columns)
        margin = SPACE.sm if columns else SPACE.xs
        self._layout.setContentsMargins(margin, margin, margin, margin)
        # An icon slot is reserved for every row once any row has an icon.
        slot = any(e[0] == "item" and e[4] for e in self._entries)
        # The rows of a section with a heading are set in under it, as in the View menu of the menu bar; the rows
        # of a section without one (and the first rows, before any heading) are not. A separator ends a section.
        under_heading = False
        group, target, across, boxes = 0, self._layout, QHBoxLayout(), []
        if columns:
            across.setSpacing(SPACE.xs)
            self._layout.addLayout(across)
            target = self._add_box(across, QVBoxLayout, q.MENU_COLUMN, divided=False)
            boxes.append(target)
        for entry in self._entries:
            if entry[0] == "column":
                under_heading = False
                group += 1
                target = self._add_box(across, QVBoxLayout, q.MENU_COLUMN, divided=True)
                boxes.append(target)
            elif entry[0] == "footer":
                under_heading = False
                group += 1
                target = self._add_box(self._layout, QHBoxLayout, q.MENU_FOOTER)
            elif entry[0] == "header":
                under_heading = len(entry) < 3 or entry[2]      # a flyout's own title is no section heading
                header = QLabel(entry[1])
                header.setObjectName(q.MENU_HEADER)
                header.setIndent(0)   # the QSS padding is the whole inset, so the text lines up with the rows
                target.addWidget(header)
            elif entry[0] == "title":
                title = QLabel(entry[1])
                title.setObjectName(q.MENU_TITLE)
                title.setIndent(0)
                target.addWidget(title)
            elif entry[0] == "note":
                note = QLabel(entry[1])
                note.setObjectName(q.MENU_NOTE)
                target.addStretch(1)
                target.addWidget(note)
            elif entry[0] == "sep":
                under_heading = False
                sep = QFrame()
                sep.setObjectName(q.MENU_SEPARATOR)
                sep.setFixedHeight(1)
                target.addSpacing(5)
                target.addWidget(sep)
                target.addSpacing(5)
            else:
                _, key, text, meta, icon, tone, enabled, swatch, detail, tip = entry
                row = MenuRow(key, text, meta, icon, tone, slot, swatch, detail, q.MENU_INDENT if under_heading else 0)
                if tip:
                    row.setToolTip(tip)
                row.setEnabled(enabled)
                row.setProperty("off", not enabled)
                row.activated.connect(self._on_activated)
                row.hovered.connect(lambda r: self._on_row_hovered(r))
                target.addWidget(row)
                self._rows.append(row)
                self._row_group.append(group)
        for box in boxes:
            box.addStretch(1)   # the rows stay at the top of a column the other one makes taller

    @staticmethod
    def _add_box(parent: QLayout, kind: type, name: str, **properties: object) -> QLayout:
        """A framed column (in the row `parent`) or the footer (below it); returns its layout."""
        frame = QFrame()
        frame.setObjectName(name)
        for key, value in properties.items():
            set_property(frame, key, value)
        box = kind(frame)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        parent.addWidget(frame, 1 if kind is QVBoxLayout else 0)
        return box

    def _on_row_hovered(self, row: MenuRow) -> None:
        """The mouse is on `row`: a submenu row opens its flyout after a short rest, any other row folds an open
        flyout (unless the mouse is on the flyout by then), as the submenus of the menu bar do."""
        self._set_current(self._rows.index(row))
        if row.key in self._submenus and row.isEnabled():
            if self._flyout_key != row.key:
                self._flyout_todo = ("open", row.key)
                self._flyout_timer.start(150)
            else:
                self._flyout_timer.stop()
        elif self._flyout is not None:
            self._flyout_todo = ("close", row.key)
            self._flyout_timer.start(300)
        else:
            self._flyout_timer.stop()

    def _watch_flyout(self) -> None:
        """The pointer is on another row of this menu (not on the flyout): fold the flyout, or open that row's."""
        if self._flyout is None:
            self._flyout_watch.stop()
            return
        pos = QCursor.pos()
        if self._flyout.geometry().contains(pos) or not self.geometry().contains(pos):
            return
        row = self.childAt(self.mapFromGlobal(pos))
        while row is not None and not isinstance(row, MenuRow):
            row = row.parentWidget()
        if row is None or row.key == self._flyout_key:
            return
        self._set_current(self._rows.index(row))
        if row.key in self._submenus and row.isEnabled():
            self._toggle_flyout(row.key)
        else:
            self._close_flyout()
            self._flyout_key = ""

    def _on_flyout_timer(self) -> None:
        what, key = self._flyout_todo
        if what == "open" and self._flyout_key != key and key in self._submenus:
            self._toggle_flyout(key)
        elif what == "close" and self._flyout is not None and not self._flyout.underMouse():
            self._close_flyout()
            self._flyout_key = ""

    def _on_activated(self, key: str) -> None:
        if key in self._submenus:
            self._toggle_flyout(key)
            return
        self._chosen.emit(key)    # first: posted before the close's deleteLater, so it is delivered
        self.close()

    def _toggle_flyout(self, key: str) -> None:
        self._flyout_timer.stop()          # a pending hover must not open (or fold) what a click has just decided
        was_open = self._flyout_key == key
        self._close_flyout()
        self._flyout_key = ""
        if was_open:
            return
        title, build = self._submenus[key]
        flyout = build(self)
        flyout._entries.insert(0, ("header", title, False))
        flyout.triggered.connect(self._on_activated)    # an item of the flyout is one of this menu
        flyout.closed.connect(self._on_flyout_closed)
        flyout._prepare()
        flyout.adjustSize()
        row = next(r for r in self._rows if r.key == key)
        left = self.mapToGlobal(QPoint(0, 0)).x()
        screen = QGuiApplication.screenAt(self.pos()) or QGuiApplication.primaryScreen()
        x = left + self.width() - 2
        if screen is not None and x + flyout.width() > screen.availableGeometry().right():
            x = left - flyout.width() + 2
        self._flyout, self._flyout_key = flyout, key
        self._flyout_watch.start()
        flyout._show_at(QPoint(x, row.mapToGlobal(QPoint(0, 0)).y()))

    def _close_flyout(self) -> None:
        if self._flyout is not None:
            self._flyout.close()

    def _on_flyout_closed(self) -> None:
        flyout, self._flyout = self._flyout, None
        self._flyout_watch.stop()
        self._flyout_timer.stop()          # a hover timer that was waiting must not reopen the flyout that just closed
        if flyout is not None:
            flyout.deleteLater()
        if not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            self._flyout_key = ""     # else the press that closed it is on a row of this menu: its release must not reopen it

    def hideEvent(self, event) -> None:
        self._close_flyout()
        super().hideEvent(event)

    def _set_current(self, index: int) -> None:
        if 0 <= self._current < len(self._rows):
            set_property(self._rows[self._current], "current", False)
        self._current = index
        if 0 <= index < len(self._rows):
            set_property(self._rows[index], "current", True)

    def _enabled(self) -> list[int]:
        return [i for i, r in enumerate(self._rows) if r.isEnabled()]

    def _step(self, delta: int) -> None:
        """The next enabled row in the current column, wrapping round; the first or last if none is current."""
        enabled = self._enabled()
        if 0 <= self._current < len(self._rows):
            enabled = [i for i in enabled if self._row_group[i] == self._row_group[self._current]]
        if not enabled:
            return
        later = [i for i in enabled if (i - self._current) * delta > 0]
        target = (later[0] if delta > 0 else later[-1]) if later else (enabled[0] if delta > 0 else enabled[-1])
        self._set_current(target)

    def _switch_column(self, delta: int) -> None:
        """The same position in the next (previous) column that has an enabled row, wrapping round."""
        if not 0 <= self._current < len(self._rows):
            return
        enabled = self._enabled()
        groups = sorted({self._row_group[i] for i in enabled})
        group = self._row_group[self._current]
        if len(groups) < 2 or group not in groups:
            return
        own = [i for i in enabled if self._row_group[i] == group]
        there = [i for i in enabled if self._row_group[i] == groups[(groups.index(group) + delta) % len(groups)]]
        self._set_current(there[min(own.index(self._current) if self._current in own else 0, len(there) - 1)])

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Down:
            self._step(1)
        elif key == Qt.Key.Key_Up:
            self._step(-1)
        elif key == Qt.Key.Key_Right:
            self._switch_column(1)
        elif key == Qt.Key.Key_Left:
            self._switch_column(-1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and 0 <= self._current < len(self._rows):
            self._on_activated(self._rows[self._current].key)
        else:
            super().keyPressEvent(event)

    def _prepare(self) -> None:
        self._build()
        if self._focus_first:
            self._step(1)
        elif self.current_key:
            self._set_current(next((i for i, row in enumerate(self._rows) if row.key == self.current_key), -1))


class _SplitPart(_EnterPresses, QPushButton):
    """The main button or the caret of a SplitButton: a Tab stop (not a click target of the focus), Enter presses."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)


class SplitButton(QFrame):
    """Inverse-filled main button plus a caret that opens a PopoverMenu
    (the "Compile deck · Instructor ▾" control). `clicked` is the main action;
    the caret shows the menu given to set_menu()."""

    clicked = Signal()

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(q.SPLIT)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._main = _SplitPart(text)
        self._main.clicked.connect(self.clicked)
        divider = QFrame()
        divider.setObjectName(q.SPLIT_DIVIDER)
        divider.setFixedWidth(1)
        self._caret = _SplitPart("expand_more")
        self._caret.setObjectName(q.SPLIT_CARET)
        self._caret.setFont(icon_font(18))
        self._caret.clicked.connect(self._open_menu)
        layout.addWidget(self._main)
        layout.addWidget(divider)
        layout.addWidget(self._caret)
        self._menu: PopoverMenu | None = None

    def text(self) -> str:
        return self._main.text()

    def set_text(self, text: str) -> None:
        self._main.setText(text)

    def buttons(self) -> list[QPushButton]:
        """The main button, then the caret."""
        return [self._main, self._caret]

    def set_menu(self, menu: PopoverMenu) -> None:
        if self._menu is not None and shiboken6.isValid(self._menu):
            self._menu.closed.disconnect(self._on_menu_closed)
        self._menu = menu
        menu.closed.connect(self._on_menu_closed)

    def _on_menu_closed(self) -> None:
        self._caret.setText("expand_more")

    def _open_menu(self) -> None:
        if self._menu is not None:
            self._caret.setText("expand_less")
            self._menu.popup_below(self, align_right=True)


class BusyIndicator(QWidget):
    """A thin bar and a caption, to sit under the button that started a long operation. start(text) is
    indeterminate, show_progress(Progress) determinate when it has a fraction, finish() ends it. It appears only
    after SHOW_AFTER_MS, so quick runs never flash, and once shown stays at least SHOW_AT_LEAST_MS."""

    SHOW_AFTER_MS = 400
    SHOW_AT_LEAST_MS = 300

    def __init__(self, parent: QWidget | None = None, *, show_after_ms: int = SHOW_AFTER_MS) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        self._bar = QProgressBar()
        self._bar.setObjectName(q.JOB_BAR)
        self._bar.setTextVisible(False)
        self._label = caption()
        layout.addWidget(self._bar)
        layout.addWidget(self._label)
        self._running = False
        self._shown_at = 0.0
        self._show_timer = QTimer(self, singleShot=True, interval=show_after_ms)
        self._show_timer.timeout.connect(self._show)
        self._hide_timer = QTimer(self, singleShot=True)
        self._hide_timer.timeout.connect(self.hide)
        self.hide()

    def start(self, text: str) -> None:
        self.show_progress(Progress(text))

    def show_progress(self, progress: Progress) -> None:
        self._label.setText(progress.text)
        if progress.fraction is None:
            self._bar.setRange(0, 0)
        else:
            self._bar.setRange(0, 100)
            self._bar.setValue(round(progress.fraction * 100))
        if not self._running:
            self._running = True
            self._hide_timer.stop()
            if self.isHidden():
                self._show_timer.start()

    def finish(self) -> None:
        self._running = False
        self._show_timer.stop()
        if not self.isHidden():
            self._hide_timer.start(max(0, round(self.SHOW_AT_LEAST_MS - (time.monotonic() - self._shown_at) * 1000)))

    def _show(self) -> None:
        self._shown_at = time.monotonic()
        self.show()
        announce(self, self._label.text())


class Toast(QFrame):
    """Transient message pinned to the bottom center of its parent, with
    optional action buttons ("Undo", "Open in Source"). Messages with actions
    stay 7 s, plain ones 2.6 s (the prototype's timings). `action_triggered`
    carries the action key; the toast hides itself after an action."""

    action_triggered = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName(q.TOAST)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(SPACE.s_2xl, SPACE.lg, SPACE.s_2xl, SPACE.lg)
        self._layout.setSpacing(SPACE.xl)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        apply_shadow(self, "toast")
        parent.installEventFilter(self)
        self.hide()

    def show_message(self, text: str, actions: Sequence[tuple[str, str]] = (), *,
                     error: bool = False, timeout_ms: int | None = None) -> None:
        """actions: (key, label) pairs."""
        clear_layout(self._layout)
        self._layout.addWidget(QLabel(text))
        for key, label in actions:
            button = QPushButton(label)
            button.setObjectName(q.TOAST_ACTION)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _c=False, k=key: self._on_action(k))
            self._layout.addWidget(button)
        set_property(self, "error", error)
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()
        self._timer.start(timeout_ms if timeout_ms is not None else (7000 if actions else 2600))

    def _on_action(self, key: str) -> None:
        self.hide()
        self.action_triggered.emit(key)

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 20)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self._reposition()
        return super().eventFilter(obj, event)


class ModeBadge(QFrame):
    """The read-only route pill under a dialog's title (workspace v6 handoff, section 6): an icon and "Local ·
    Ollama" or "Cloud · Claude Code", amber on Cloud. The dialog has no route picker of its own: the Local | Cloud
    switch at the top of the assistant is the one place to change it, and the tooltip says so."""

    TIP = "Change it with the Local | Cloud switch at the top of the assistant"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(q.MODE_BADGE)
        self.setToolTip(self.TIP)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.md, SPACE.s_2xs, SPACE.md, SPACE.s_2xs)
        layout.setSpacing(SPACE.xs)
        self.icon = IconLabel("computer", 14)
        layout.addWidget(self.icon)
        self.label = QLabel()
        self.label.setObjectName(q.MODE_BADGE_TEXT)
        layout.addWidget(self.label)

    def set_route(self, name: str, cloud: bool) -> None:
        self.icon.set_icon("cloud" if cloud else "computer")
        self.label.setText(name)
        self.setAccessibleName(f"AI route: {name}")
        self.setAccessibleDescription(self.TIP)
        set_property(self, "cloud", cloud)

    def text(self) -> str:
        return self.label.text()


SCROLL_GAP = SPACE.xl          # px between a scrolling sheet tab's content and its scroll bar


class ModalSheet(QDialog):
    """Modal dialog with a title, optional tabs and a button row.

    add_tab(label, widget) fills the body; with a single tab the tab bar is
    hidden. add_button(text, kind=..., role="accept"|"reject") appends to the
    footer; roles close the dialog with accept()/reject(). A plain QDialog
    frame is used (no custom frameless chrome): the window manager draws the
    shadow, which is reliable on every platform. `tab_changed` carries the new tab's index."""

    tab_changed = Signal(int)

    def __init__(self, title: str, parent: QWidget | None = None, *, width: int = 640) -> None:
        super().__init__(parent)
        self.setObjectName(q.SHEET)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(width)
        self._root = root = QVBoxLayout(self)
        # Sheets keep generous outer edges to separate the title from dense form content.
        root.setContentsMargins(2 * SPACE.xl, SPACE.s_2xl + SPACE.sm, 2 * SPACE.xl, SPACE.s_2xl)
        root.setSpacing(SPACE.xl)
        self._title = QLabel(title)
        self._title.setObjectName(q.SHEET_TITLE)
        self._tabs = QTabBar()
        self._tabs.setObjectName(q.SHEET_TABS)
        self._tabs.setDrawBase(False)
        self._tabs.setExpanding(False)
        self._tabs.hide()
        self._stack = QStackedWidget()
        self._scrolling: list[QScrollArea] = []      # the tabs added with scroll=True
        self._footer = QHBoxLayout()
        self._footer.setSpacing(SPACE.md)
        self._footer.addStretch(1)
        root.addWidget(self._title)
        root.addWidget(self._tabs)
        root.addWidget(self._stack, 1)
        root.addLayout(self._footer)
        self._tabs.currentChanged.connect(self._stack.setCurrentIndex)
        self._tabs.currentChanged.connect(self.tab_changed)

    def set_title(self, title: str) -> None:
        self._title.setText(title)
        self.setWindowTitle(title)

    def add_under_title(self, widget: QWidget) -> None:
        """A small widget (a badge) on its own line under the title, at the left."""
        self._root.insertWidget(1, widget, 0, Qt.AlignmentFlag.AlignLeft)

    def add_tab(self, label: str, widget: QWidget, *, scroll: bool = False) -> int:
        """`scroll`: the tab scrolls when it is taller than the sheet, and the sheet opens no taller than
        SCREEN_SHARE of the screen (fit_to_screen) -- for a tab that can outgrow a laptop screen."""
        self._tabs.addTab(label)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setObjectName(q.SURFACE)
            area.viewport().setObjectName(q.SURFACE)
            # A gap between the text and the scroll bar: right-aligned text ran up to it (2026-10-26).
            area.setViewportMargins(0, 0, SCROLL_GAP, 0)
            area.setWidget(widget)
            self._scrolling.append(area)
            widget = area
        index = self._stack.addWidget(widget)
        self._tabs.setVisible(self._tabs.count() > 1)
        return index

    SCREEN_SHARE = 0.85

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._scrolling:
            self.fit_to_screen()

    def fit_to_screen(self) -> None:
        """As tall as its tallest scrolling tab needs, at most SCREEN_SHARE of the screen it opens on (2026-10-26:
        the Settings sheet ran off even a high-resolution screen, with no way to reach its bottom)."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        tallest = max(area.widget().sizeHint().height() for area in self._scrolling)
        chrome = self.sizeHint().height() - max(area.sizeHint().height() for area in self._scrolling)
        limit = int(screen.availableGeometry().height() * self.SCREEN_SHARE)
        # Wide enough for the widest tab's rows: the tabs never scroll sideways, so a row of buttons that did not
        # fit was cut off at the right edge.
        margins = self._root.contentsMargins()
        extra = (margins.left() + margins.right() + SCROLL_GAP
                 + self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent))
        widest = max(area.widget().minimumSizeHint().width() for area in self._scrolling) + extra
        width = max(self.width(), min(widest, int(screen.availableGeometry().width() * 0.95)))
        self.resize(width, max(self.minimumSizeHint().height(), min(limit, tallest + chrome)))
        frame = self.frameGeometry()
        frame.moveCenter(screen.availableGeometry().center())
        self.move(frame.topLeft())

    def set_current_tab(self, index: int) -> None:
        self._tabs.setCurrentIndex(index)

    def current_tab(self) -> int:
        return self._tabs.currentIndex()

    def add_footer_note(self, widget: QWidget) -> None:
        """A widget at the left of the footer, in the room the buttons leave (a summary of
        what the primary button will do)."""
        self._footer.insertWidget(0, widget, 100)

    def add_button(self, text: str, *, kind: str = "secondary", role: str | None = None) -> Button:
        button = Button(text, kind)
        if role == "accept":
            button.clicked.connect(self.accept)
        elif role == "reject":
            button.clicked.connect(self.reject)
        self._footer.addWidget(button)
        return button


class BusySheet(ModalSheet):
    """For work during which the project must not change: a title, one BusyIndicator and, when the work can
    stop between steps, a Cancel that sets `cancel`. Window-modal; no close button and Escape does nothing
    while it works. Start it with BusySheet.run, which closes it when the work is done."""

    def __init__(self, parent: QWidget | None, title: str, cancel: threading.Event | None = None) -> None:
        super().__init__(title, parent, width=420)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.busy = BusyIndicator(show_after_ms=0)
        self.add_tab("", self.busy)
        if cancel is not None:
            button = self.add_button("Cancel")
            button.clicked.connect(lambda: (cancel.set(), button.setEnabled(False)))

    def reject(self) -> None:
        """Escape and the window manager's close do nothing; run() ends the sheet with accept()."""

    @classmethod
    def run(cls, parent: QWidget | None, title: str, work, done, *, cancel: threading.Event | None = None,
            busy_reason: str | None = None) -> "BusySheet":
        """Open the sheet and run `work(report)` on a worker (background.run_in_background_with_progress);
        `report(Progress)` moves the bar. The sheet closes, then `done(result, error)` runs on the GUI thread.
        With `cancel` the sheet has a Cancel button that sets it; the work polls it."""
        sheet = cls(parent, title, cancel)

        def finish(result, error) -> None:
            sheet.accept()
            done(result, error)

        sheet.open()
        sheet.busy.start("")
        run_in_background_with_progress(work, sheet.busy.show_progress, finish, cancel=cancel,
                                        busy_reason=busy_reason)
        return sheet
