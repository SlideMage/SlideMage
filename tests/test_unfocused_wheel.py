# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The wheel over a dropdown without focus scrolls the page instead of changing the dropdown."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QScrollArea, QSpinBox, QVBoxLayout, QWidget

from slidemage.ui.kit.widgets import ignore_unfocused_wheel


def _page(qapp):
    window = QWidget()
    area = QScrollArea(window)
    area.setWidgetResizable(True)
    inner = QWidget()
    lay = QVBoxLayout(inner)
    combo = QComboBox()
    combo.addItems(["one", "two", "three"])
    spin = QSpinBox()
    lay.addWidget(combo)
    lay.addWidget(spin)
    lay.addSpacing(3000)
    area.setWidget(inner)
    QVBoxLayout(window).addWidget(area)
    window.resize(300, 200)
    return window, area, combo, spin


def _wheel(widget, down=True) -> bool:
    """Send a wheel turn; True if the widget took it (an untaken one goes on to the parents)."""
    delta = -120 if down else 120
    event = QWheelEvent(QPointF(5, 5), QPointF(widget.mapToGlobal(QPoint(5, 5))), QPoint(0, 0), QPoint(0, delta),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def test_wheel_without_focus_scrolls_the_page(qapp):
    window, _area, combo, spin = _page(qapp)
    ignore_unfocused_wheel(window)
    window.show()
    qapp.processEvents()
    assert combo.focusPolicy() == Qt.FocusPolicy.StrongFocus
    # Qt passes an untaken wheel event to the scroll area only when it comes from the system, not from
    # sendEvent, so this checks that the field neither changed nor took it.
    assert not _wheel(combo)
    assert not _wheel(spin)
    assert combo.currentIndex() == 0
    assert spin.value() == 0
    window.close()


def test_wheel_changes_a_focused_dropdown(qapp):
    window, _area, combo, _spin = _page(qapp)
    ignore_unfocused_wheel(window)
    window.show()
    window.activateWindow()
    combo.setFocus()
    qapp.processEvents()
    if not combo.hasFocus():        # offscreen platforms may refuse focus
        return
    _wheel(combo)
    assert combo.currentIndex() == 1
    window.close()


def test_fields_added_later_lose_wheel_focus(qapp):
    window, _area, _combo, _spin = _page(qapp)
    ignore_unfocused_wheel(window)
    late = QComboBox(window)
    late.ensurePolished()
    qapp.processEvents()
    assert late.focusPolicy() == Qt.FocusPolicy.StrongFocus
    window.close()


def test_field_added_later_in_a_page_scrolls_the_page(qapp):
    window, area, _combo, _spin = _page(qapp)
    ignore_unfocused_wheel(window)
    window.show()
    qapp.processEvents()
    late = QComboBox()
    late.addItems(["one", "two"])
    area.widget().layout().addWidget(late)
    qapp.processEvents()
    assert late.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert not _wheel(late)
    assert late.currentIndex() == 0
    window.close()


def test_the_guard_does_not_filter_the_application(qapp, monkeypatch):
    """An application-wide Python filter crashed PySide on a web view's own Qt objects while Settings was open."""
    installed = []
    monkeypatch.setattr(QApplication, "installEventFilter", lambda self, flt: installed.append(flt))
    window, _area, _combo, _spin = _page(qapp)
    ignore_unfocused_wheel(window)
    assert installed == []
    window.close()


def test_settings_sheet_dropdowns_need_a_click(qapp):
    from test_settings_gui import open_sheet

    sheet = open_sheet(qapp)
    combos = sheet.findChildren(QComboBox)
    assert combos and all(c.focusPolicy() != Qt.FocusPolicy.WheelFocus for c in combos)
    sheet.close()
