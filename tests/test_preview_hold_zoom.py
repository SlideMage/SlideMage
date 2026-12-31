# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Holding the mouse button on the Preview's page enlarges it over the whole view; moving the mouse pans."""

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QWheelEvent
from PySide6.QtTest import QTest

from slidemage.ui.kit.tokens import LIGHT
from slidemage.ui.workspace.preview_view import HOLD_ZOOM, HOLD_ZOOM_NOTCH, HOLD_ZOOM_RANGE, PageView, wheel_cursor, zoom_cursor

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def page(qapp):
    view = PageView(lambda: LIGHT)
    view.resize(656, 408)       # the page is 640 x 360 at (8, 24)
    pixmap = QPixmap(1280, 720)
    pixmap.fill(QColor("blue"))
    painter = QPainter(pixmap)
    painter.fillRect(0, 0, 640, 360, QColor("red"))     # the top left quarter
    painter.end()
    view.show_image(pixmap)
    view.show()
    yield view
    view.close()
    view.deleteLater()


def color(view, x, y):
    image = view.grab().toImage()
    ratio = image.devicePixelRatio()
    return image.pixelColor(round(x * ratio), round(y * ratio)).name()


def test_holding_the_button_zooms_and_the_mouse_pans(page):
    red, blue = "#ff0000", "#0000ff"
    rect = page.page_rect()
    right = QPoint(round(rect.right()) - 20, round(rect.top()) + 20)
    left = QPoint(round(rect.left()) + 2, round(rect.top()) + 2)
    assert color(page, right.x(), right.y()) == blue

    QTest.mousePress(page, LEFT, pos=left)
    assert color(page, right.x(), right.y()) == red         # the red quarter fills the page
    QTest.mouseMove(page, QPoint(round(rect.right()) + 200, left.y()))     # past the edge: the far corner, no further
    assert page._zoomed_rect(rect).right() == page.width()
    assert color(page, left.x() + 20, right.y()) == blue

    QTest.mouseRelease(page, LEFT, pos=right)
    assert page._zoom_at is None and color(page, left.x() + 20, right.y()) == red


def wheel(view, notches):
    at = view.page_rect().center()
    view.wheelEvent(QWheelEvent(at, QPointF(view.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, 120 * notches), LEFT,
                                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def test_the_wheel_sets_the_zoom_level_only_while_the_button_is_held(page):
    steps, center = [], page.page_rect().center().toPoint()
    page.wheeled.connect(steps.append)
    QTest.mousePress(page, LEFT, pos=center)
    wheel(page, 1)
    assert page._zoom_level == pytest.approx(HOLD_ZOOM * HOLD_ZOOM_NOTCH) and steps == []
    assert page._zoomed_rect(page.page_rect()).width() == pytest.approx(page.page_rect().width() * page._zoom_level)
    wheel(page, 50)
    assert page._zoom_level == HOLD_ZOOM_RANGE[1]
    wheel(page, -50)
    assert page._zoom_level == HOLD_ZOOM_RANGE[0]
    QTest.mouseRelease(page, LEFT, pos=center)

    wheel(page, -1)         # not held: the reveal steps, and the level stays for the next hold
    assert steps == [1] and page._zoom_level == HOLD_ZOOM_RANGE[0]


def test_the_spot_under_the_mouse_stays_there(page):
    rect = page.page_rect()
    page._zoom_at = QPointF(rect.left() + rect.width() * 0.3, rect.top() + rect.height() * 0.8)
    zoomed = page._zoomed_rect(rect)
    assert zoomed.left() + 0.3 * zoomed.width() == pytest.approx(page._zoom_at.x())
    assert zoomed.top() + 0.8 * zoomed.height() == pytest.approx(page._zoom_at.y())


@pytest.mark.parametrize("size", [(656, 900), (1400, 408)])     # much room above and below the page, or beside it
def test_the_zoomed_slide_uses_the_whole_view(page, size):
    page.resize(*size)
    rect, view = page.page_rect(), QRectF(page.rect())
    for level in (HOLD_ZOOM_RANGE[0], HOLD_ZOOM, HOLD_ZOOM_RANGE[1]):
        page._zoom_level = level
        for at in (rect.topLeft(), rect.center(), rect.bottomRight(), QPointF(-50, -50)):
            page._zoom_at = at
            zoomed = page._zoomed_rect(rect)
            shown = zoomed.intersected(view)
            assert shown.width() == pytest.approx(min(zoomed.width(), view.width()))
            assert shown.height() == pytest.approx(min(zoomed.height(), view.height()))


def test_the_corner_of_the_view_shows_the_slide_only_while_zoomed(page):
    page.resize(656, 700)
    page._zoom_level = HOLD_ZOOM_RANGE[1]
    assert color(page, 3, 3) != "#ff0000"
    QTest.mousePress(page, LEFT, pos=page.page_rect().topLeft().toPoint() + QPoint(5, 5))
    assert color(page, 3, 3) == color(page, 650, 690) == "#ff0000"
    QTest.mouseRelease(page, LEFT)
    assert color(page, 3, 3) != "#ff0000"


def test_the_magnifying_glass_shows_only_where_a_press_zooms(page):
    inside, outside = page.page_rect().center(), QPointF(1, 1)
    page._follow_mouse(inside)
    assert page.cursor().shape() == Qt.CursorShape.BitmapCursor
    page._follow_mouse(outside)
    assert page.cursor().shape() == Qt.CursorShape.ArrowCursor
    QTest.mousePress(page, LEFT, pos=outside.toPoint())
    assert page._zoom_at is None
    page.set_zoom_enabled(False)
    page._follow_mouse(inside)
    assert page.cursor().shape() == Qt.CursorShape.ArrowCursor
    QTest.mousePress(page, LEFT, pos=inside.toPoint())
    assert page._zoom_at is None


def test_the_cursor_shows_the_wheel_while_zoomed(page):
    center = page.page_rect().center()
    page._follow_mouse(center)
    assert page._cursor_kind[0] is zoom_cursor
    QTest.mousePress(page, LEFT, pos=center.toPoint())
    assert page._cursor_kind[0] is wheel_cursor and page.cursor().shape() == Qt.CursorShape.BitmapCursor
    assert wheel_cursor().hotSpot() == zoom_cursor().hotSpot()      # the glass does not move on the press
    QTest.mouseRelease(page, LEFT, pos=center.toPoint())
    assert page._cursor_kind[0] is zoom_cursor


def test_a_page_that_goes_away_ends_the_zoom(page):
    QTest.mousePress(page, LEFT, pos=page.page_rect().center().toPoint())
    assert page._zoom_at is not None
    page.show_message("Loading…", False)
    assert page._zoom_at is None and page.cursor().shape() == Qt.CursorShape.ArrowCursor
    page.grab()
