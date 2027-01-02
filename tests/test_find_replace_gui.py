# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from slidemage.project import ProjectContext
from slidemage.ui.kit.theme import ThemeManager
from slidemage.ui.workspace.source_editor import FindBar, LatexPlainTextEdit
from slidemage.ui.workspace.source_file import SourceFile
from conftest import EXAMPLE_PROJECT


def make_editor(text):
    editor = LatexPlainTextEdit(ThemeManager())
    editor.set_text(text)
    return editor, FindBar(editor)


@pytest.mark.parametrize("text, select_match, expected, next_match", [
    ("cat CAT cat", True, "dog CAT cat", "CAT"),
    ("a cat b cat", False, "a dog b cat", "cat"),
])
def test_replace_match_and_advance(qapp, text, select_match, expected, next_match):
    editor, bar = make_editor(text)
    bar.find_entry.setText("cat")
    bar.replace_entry.setText("dog")
    if select_match:
        bar._on_next()
    bar._on_replace()
    assert editor.text() == expected
    assert editor.selected_text() == next_match
    assert editor.is_modified()
    editor.undo()
    assert editor.text() == text


def test_next_and_previous_wrap_around(qapp):
    editor, bar = make_editor("one two one")
    bar.find_entry.setText("one")
    bar._on_next()
    bar._on_next()
    assert editor.textCursor().selectionStart() == 8
    bar._on_next()
    assert editor.textCursor().selectionStart() == 0
    bar._find(backward=True)
    assert editor.textCursor().selectionStart() == 8


def test_replace_all_is_literal_case_insensitive_and_one_undo_step(qapp):
    editor, bar = make_editor("😀 a+b A+B a+b")
    bar.find_entry.setText("a+b")
    bar.replace_entry.setText("a+b a+b")

    bar._on_replace_all()

    assert editor.text() == "😀 a+b a+b a+b a+b a+b a+b"
    assert bar.status_label.text() == "Replaced 3 matches"
    editor.undo()
    assert editor.text() == "😀 a+b A+B a+b"


def test_empty_and_absent_queries_leave_text_unchanged(qapp):
    editor, bar = make_editor("alpha beta")
    bar.replace_entry.setText("gamma")
    bar._on_replace_all()
    assert bar.status_label.text() == "Enter text to find"
    bar.find_entry.setText("missing")
    bar._on_replace()
    assert bar.status_label.text() == "Not found"
    bar._on_replace_all()
    assert bar.status_label.text() == "Not found"
    assert editor.text() == "alpha beta"


def test_the_bib_always_shows_the_find_and_replace_bars(qapp):
    app = type("App", (), {"theme": ThemeManager(), "project": EXAMPLE_PROJECT})()
    bib = SourceFile(app, EXAMPLE_PROJECT.bibliography_path)
    assert bib.is_bib
    bib.show()
    qapp.processEvents()
    bar = bib.find_bar
    assert bar.isVisible() and bar.find_entry.isVisible() and bar.replace_entry.isVisible()
    QTest.keyClick(bar.find_entry, Qt.Key.Key_Escape)                    # gives the focus back, does not hide
    bar.hide_bar()
    assert bar.isVisible()


def test_replace_controls_and_ctrl_h_are_available(tmp_path, qapp):
    path = tmp_path / "deck.tex"
    path.write_text("alpha", encoding="utf-8")
    file = SourceFile(type("App", (), {"theme": ThemeManager(), "project": EXAMPLE_PROJECT})(), path)
    labels = {button.text() for button in file.find_bar.findChildren(QPushButton)}
    assert {"Replace", "Replace All"} <= labels
    file.show()
    file.editor.setFocus()
    qapp.processEvents()
    assert not file.find_bar.isVisible()
    QTest.keyClick(file.editor, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert file.find_bar.isVisible()
    QTest.keyClick(file.find_bar.find_entry, Qt.Key.Key_Escape)
    assert not file.find_bar.isVisible()


@pytest.mark.parametrize("name", ["SlideMage.bib", "deck.tex"])
def test_enter_shows_a_match_in_the_folded_header_comment(tmp_path, qapp, name):
    """Enter selected a match in the folded lines: nothing moved and nothing said so, as if it did not search."""
    path = tmp_path / name
    path.write_text("% Keys: surname + year, like brealey2023.\n% Sorted by key.\n\n" + "% filler\n\n" * 200
                    + "@book{brealey2023,\n}\n", encoding="utf-8")
    project = ProjectContext.at(tmp_path)
    file = SourceFile(type("App", (), {"theme": ThemeManager(), "project": project})(), path)
    assert file.is_bib == (name == "SlideMage.bib")
    file.resize(700, 500)
    file.show()
    file.find_bar.show_find()
    qapp.processEvents()
    editor, entry = file.editor, file.find_bar.find_entry
    assert editor.is_header_folded() and file.fold_button.text().startswith("▸ Show")

    def match_in_sight():
        qapp.processEvents()
        return (editor.selected_text() == "brealey" and editor.textCursor().block().isVisible()
                and editor.viewport().rect().contains(editor.cursorRect()))

    QTest.keyClicks(entry, "brealey")
    QTest.keyClick(entry, Qt.Key.Key_Return)
    assert match_in_sight() and editor.textCursor().blockNumber() == 0
    assert file.fold_button.text().startswith("▾ Hide")
    QTest.keyClick(entry, Qt.Key.Key_Return)
    assert match_in_sight() and editor.textCursor().blockNumber() == 403
    file.toggle_header_fold()
    assert file.fold_button.text().startswith("▸ Show")
    QTest.keyClick(entry, Qt.Key.Key_Return)                             # wraps around, into the folded header again
    assert match_in_sight() and editor.textCursor().blockNumber() == 0


def test_a_match_outside_the_header_comment_leaves_it_folded(qapp):
    editor, bar = make_editor("% a header\n\nalpha\n")
    bar.find_entry.setText("alpha")
    QTest.keyClick(bar.find_entry, Qt.Key.Key_Return)
    assert editor.selected_text() == "alpha" and editor.is_header_folded()
