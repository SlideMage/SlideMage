# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Find (Ctrl+F) in a running presentation, with simulated offscreen monitors (docs/plans/presenter-find.md).
The PDF of presentation_fixtures has "Slide n" on every slide and "Note n" in its notes."""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from conftest import pause
from presentation_fixtures import make_pdf
from slidemage.presentation.pdf_source import PresentationDeck
from slidemage.presentation.settings import PresentationSettings
from slidemage.ui.presentation import controller as controller_module
from slidemage.ui.presentation.find_panel import FindPanel
from test_presentation_gui import CTRL, LEFT, make, press_key  # noqa: F401  (make is a fixture)

Key = Qt.Key


def wait_for(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        pause(20)


def open_find(controller, query=None):
    press_key(controller, Key.Key_F, CTRL)
    panel = controller.find_panel
    assert panel is not None and panel.isVisible()
    wait_for(lambda: controller.find_index is not None)
    if query is not None:
        panel.field.setText(query)
        panel.search()
    return panel


def type_key(panel, key, modifier=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(panel.field, key, modifier)


def test_ctrl_f_opens_find_and_does_not_freeze_while_plain_f_still_freezes(make):
    controller = make()
    press_key(controller, Key.Key_F, CTRL)
    assert controller.find_open() and not controller.session.frozen
    assert QApplication.focusWidget() is controller.find_panel.field or not controller.presenter.isActiveWindow()
    type_key(controller.find_panel, Key.Key_Escape)
    assert not controller.find_open()
    press_key(controller, Key.Key_F)
    assert controller.session.frozen


def test_enter_jumps_for_the_audience_too_and_alt_left_comes_back(make):
    controller = make()
    panel = open_find(controller, "slide 4")
    assert [hit.page for hit in panel.hits] == [3]
    type_key(panel, Key.Key_Return)
    assert not controller.find_open()
    assert controller.session.page == 3 and controller.session.audience_page == 3
    press_key(controller, Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert controller.session.page == 0


def test_while_find_is_open_keys_and_the_wheel_do_not_move_the_talk(make):
    controller = make()
    panel = open_find(controller)
    for key in (Key.Key_Space, Key.Key_PageDown, Key.Key_3, Key.Key_B, Key.Key_D, Key.Key_End):
        type_key(panel, key)
        QTest.keyClick(controller.presenter, key)        # even a key that reaches the window itself
    wheel = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -240), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(controller.presenter, wheel)
    session = controller.session
    assert (session.page, session.black, session.tool, controller._digits) == (0, False, "none", "")
    type_key(panel, Key.Key_Escape)
    assert not controller.find_open() and session.page == 0
    press_key(controller, Key.Key_Space)                # after closing, keys work again
    assert session.page == 1


def test_up_down_choose_a_hit_and_typing_searches_again(make):
    controller = make()
    panel = open_find(controller, "slide")
    assert len(panel.hits) == 6 and panel.list.currentRow() == 0
    type_key(panel, Key.Key_Down)
    type_key(panel, Key.Key_Down)
    type_key(panel, Key.Key_Up)
    assert panel.list.currentRow() == 1
    type_key(panel, Key.Key_Enter)
    assert controller.session.page == 1


def test_a_single_click_selects_and_a_double_click_jumps(make):
    controller = make()
    panel = open_find(controller, "slide")
    pause(50)
    item = panel.list.item(2)
    center = panel.list.visualItemRect(item).center()
    QTest.mouseClick(panel.list.viewport(), LEFT, Qt.KeyboardModifier.NoModifier, center)
    assert panel.list.currentRow() == 2 and controller.session.page == 0 and controller.find_open()
    QTest.mouseDClick(panel.list.viewport(), LEFT, Qt.KeyboardModifier.NoModifier, center)
    assert controller.session.page == 2 and not controller.find_open()


def test_a_jump_leaves_a_frozen_projector_frozen(make):
    controller = make()
    press_key(controller, Key.Key_F)
    panel = open_find(controller, "slide 5")
    type_key(panel, Key.Key_Return)
    assert controller.session.page == 4
    assert controller.session.frozen_page == 0 and controller.session.audience_page == 0


def test_find_never_opens_on_the_projector_with_two_screens(make):
    controller = make()
    QTest.keyClick(controller.audience, Key.Key_F, CTRL)
    assert controller.find_panel.parent() is controller.presenter
    assert not controller.audience.findChildren(FindPanel)


def test_with_one_screen_find_opens_over_the_only_window(make):
    controller = make(two_screens=False)
    panel = open_find(controller, "slide 2")
    assert panel.parent() is controller.audience
    type_key(panel, Key.Key_Return)
    assert controller.session.page == 1


def test_the_notes_switch_changes_the_hits_and_is_saved(make):
    saved = []
    controller = make(save_settings=saved.append)
    panel = open_find(controller, "note 3")
    assert [(hit.page, hit.in_notes) for hit in panel.hits] == [(2, True)]
    panel.notes_switch.setChecked(False)
    assert panel.hits == []
    assert controller.settings.find_in_notes is False and saved[-1].find_in_notes is False
    assert "No slide contains" in panel.status.text()


def test_without_notes_the_switch_is_hidden(make):
    controller = make(two_up=False)
    panel = open_find(controller, "slide 1")
    assert panel.notes_switch.isHidden() and len(panel.hits) == 1


def test_the_index_is_read_in_the_background_after_the_start_and_at_full_speed_once_find_opens(make, monkeypatch):
    calls = []
    real = controller_module.build_index

    def recording(path, frames, two_up, **kwargs):
        calls.append(kwargs["hurry"].is_set())
        return real(path, frames, two_up, **kwargs)
    monkeypatch.setattr(controller_module, "build_index", recording)
    monkeypatch.setattr(controller_module, "FIND_DELAY_MS", 50)
    controller = make()
    assert controller.find_index is None and not calls       # the start itself reads nothing
    wait_for(lambda: controller.find_index is not None)
    assert calls == [False]                                   # read slowly, unasked
    monkeypatch.setattr(controller_module, "FIND_DELAY_MS", 60_000)     # the timer cannot start this one's reading
    fast = make()
    press_key(fast, Key.Key_F, CTRL)                          # before the delay: started at once, in a hurry
    wait_for(lambda: len(calls) == 2)                         # build_index runs in a worker thread
    assert calls[-1] is True
    wait_for(lambda: fast.find_index is not None)
    assert "Up/Down" in fast.find_panel.status.text() or "two letters" in fast.find_panel.status.text()


def test_find_opened_before_the_index_is_ready_shows_its_progress(make, monkeypatch):
    real = controller_module.build_index
    gate = []

    def slow(path, frames, two_up, **kwargs):
        kwargs["report"]((1, 6))
        while not gate:
            time.sleep(0.01)
        return real(path, frames, two_up, **kwargs)
    monkeypatch.setattr(controller_module, "build_index", slow)
    controller = make()
    press_key(controller, Key.Key_F, CTRL)
    wait_for(lambda: "Reading the slides… 1 / 6" in controller.find_panel.status.text())
    controller.find_panel.field.setText("slide 2")
    gate.append(True)
    wait_for(lambda: len(controller.find_panel.hits) == 1)


def test_ending_the_talk_cancels_the_reading(make, monkeypatch):
    real = controller_module.build_index
    ended = []

    def slow(path, frames, two_up, **kwargs):
        kwargs.pop("hurry")                                   # pauses even after end() said to hurry
        try:
            return real(path, frames, two_up, pause=0.3, **kwargs)
        finally:
            ended.append(time.monotonic())
    monkeypatch.setattr(controller_module, "build_index", slow)
    controller = make()
    controller._start_find_index()
    pause(100)
    stopped = time.monotonic()
    controller.end()
    wait_for(lambda: ended, seconds=5)
    assert ended[0] - stopped < 1.0                           # six pages at 0.3 s would take 1.8 s
    assert controller.find_index is None


def test_thumbnails_do_not_push_slides_out_of_the_render_cache(tmp_path, qapp):
    deck = PresentationDeck(make_pdf(tmp_path / "c.pdf"))
    deck.render(0, "slide", 400, 225)
    for page in range(6):
        deck.render_thumbnail(page, 240, 135)
    assert len(deck._images) == 1 and len(deck._thumbnails) == 6
    deck.close()


def test_context_shows_the_match_in_bold_on_the_first_line_and_escapes_text(qapp):
    from PySide6.QtGui import QFont, QFontMetrics, QTextDocument
    from slidemage.ui.presentation.find_panel import HitDelegate, THUMB_WIDTH

    font = QFont()
    html = HitDelegate.context_html(font, THUMB_WIDTH, ("x " * 300 + " a < b ", "match", " & more"))
    assert "<b" in html and "match</b>" in html and "&lt; b" in html and "&amp; more" in html
    document = QTextDocument()
    document.setHtml(html)
    text = document.toPlainText()
    before = text[:text.index("match")]
    # the long text before the match is cut down to 70 % of a line, so the match starts on the first line
    assert before.startswith("…") and QFontMetrics(font).horizontalAdvance(before) <= THUMB_WIDTH * 0.7 + 1


def test_hits_are_grouped_under_section_headings_that_up_down_skip(tmp_path, qapp):
    import pymupdf
    from PySide6.QtWidgets import QWidget
    from slidemage.presentation.find_index import build_index
    from slidemage.ui.presentation.find_panel import HIT_ROLE, SECTION_ROLE

    path = make_pdf(tmp_path / "s.pdf")                 # "Slide 1" .. "Slide 6"
    with pymupdf.open(str(path)) as doc:
        doc.set_toc([[1, "First part", 1], [1, "Second part", 4]])
        doc.save(str(tmp_path / "t.pdf"))
    deck = PresentationDeck(tmp_path / "t.pdf")
    host = QWidget()
    host.resize(1400, 900)
    panel = FindPanel(host, deck, notes=True, current_slide=lambda: 1)
    panel.set_index(build_index(deck.path, None, True, pause=0))
    host.show()
    panel.open()
    panel.field.setText("slide")
    panel.search()
    kinds = [("H", panel.list.item(row).data(SECTION_ROLE)) if panel.list.item(row).data(SECTION_ROLE) is not None
             else ("S", panel.list.item(row).data(HIT_ROLE).slide) for row in range(panel.list.count())]
    assert kinds == [("H", "First part"), ("S", 1), ("S", 2), ("S", 3), ("H", "Second part"), ("S", 4), ("S", 5), ("S", 6)]
    assert panel.current_hit().slide == 1
    for _ in range(3):
        type_key(panel, Key.Key_Down)
    assert panel.current_hit().slide == 4                # over the heading
    type_key(panel, Key.Key_Up)
    assert panel.current_hit().slide == 3
    pause(50)
    heading, first_hit = panel.list.visualItemRect(panel.list.item(4)), panel.list.visualItemRect(panel.list.item(5))
    assert heading.width() > 2 * first_hit.width() and first_hit.top() > heading.top()      # a row of its own
    assert panel.list.item(0).flags() == Qt.ItemFlag.NoItemFlags
    host.close()
    deck.close()


def test_the_line_under_a_thumbnail_is_the_slide_number_and_title():
    from slidemage.presentation.find_index import Hit
    from slidemage.ui.presentation.find_panel import hit_title

    hit = Hit(14, 20, 2, 3, True, 2, (), ("", "x", ""), title="Results", section="Findings")
    assert hit_title(hit) == "Slide 14 · Results"         # no step, no count; "in notes" is drawn at the right
    assert hit_title(Hit(3, 2, 1, 1, False, 1, (), ("", "x", ""))) == "Slide 3"


def test_the_setting_defaults_to_searching_the_notes():
    assert PresentationSettings().find_in_notes is True
