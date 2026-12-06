# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
# ruff: noqa: F811 -- the fixtures of test_center_gui are imported and used by name
"""The Preview's chip for a slide that needs the deck around it."""
from __future__ import annotations

from PySide6.QtWidgets import QApplication

from slidemage import deck_context
from test_center_gui import FRAME, center, deck, project, renders, wait_idle  # noqa: F401 -- fixtures


def chips(center):
    layout = center.preview._chips
    return [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget() is not None]


def texts(center):
    return [chip.text() for chip in chips(center)]


def test_the_chip_follows_how_the_page_was_made(center, renders, project, monkeypatch):
    (project / "aaa-EN-One-current.tex").write_text(FRAME % "Contents" + "\\insertsection\n", encoding="utf-8")
    center.state.set_focused_slide("aaa")
    for mode, text in ((deck_context.DECK, "In the deck's context"),
                       (deck_context.SKELETON, "Rendered without the deck: may differ from the full deck")):
        monkeypatch.setattr(deck_context, "mode_of", lambda pdf, mode=mode: mode)
        center.preview.render_now()
        wait_idle(center)
        assert text in texts(center)


def test_an_ordinary_slide_has_no_such_chip(center, renders):
    center.state.set_focused_slide("aaa")
    center.preview.render_now()
    wait_idle(center)
    assert not any("deck" in text.lower() for text in texts(center))


def test_selecting_a_contents_slide_renders_and_offers_a_deck_compile(center, renders, project):
    (project / "aaa-EN-One-current.tex").write_text(FRAME % "Contents" + "\\tableofcontents\n", encoding="utf-8")
    center.state.set_focused_slide("aaa")
    assert "Needs the deck around it" in texts(center)
    QApplication.processEvents()
    wait_idle(center)
    assert center.preview._page.pixmap is not None
    assert "Rendered without deck context: may differ from the full deck" in texts(center)

    asked = []
    center.preview.compile_requested.connect(asked.append)
    warning = next(chip for chip in chips(center) if chip.text().startswith("Rendered without deck context"))
    warning.clicked.emit()
    assert asked == ["instructor"]
    assert "a table of contents" in warning.toolTip()

    before = len(renders)
    assert before >= 1
    center.preview._invalidate()
    center.preview._refresh()
    QApplication.processEvents()
    wait_idle(center)
    assert len(renders) == before and len(center.preview._auto_rendered) == 1
