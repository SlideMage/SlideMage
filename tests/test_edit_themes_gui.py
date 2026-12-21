# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Project > Edit themes…: what the window lists and that each choice reaches the function that does it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QWidget

from conftest import qapp as qapp
from slidemage import themes
from slidemage.ui.dialogs import edit_themes
from slidemage.ui.dialogs.edit_themes import COPY, EDIT, NEW, EditThemesSheet, ask_new_theme
from slidemage.ui.workspace.window import WorkspaceWindow

from test_theme_sources import ASSET


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


@pytest.fixture
def downloaded():
    themes.install_file(ASSET)
    return themes.installed()[0].key


def texts(sheet):
    return " | ".join(label.text() for label in sheet.findChildren(QLabel))


def test_an_empty_project_says_so_and_still_offers_a_new_theme(qapp, root):
    sheet = EditThemesSheet(None, root)
    assert sheet.local_buttons == {} and sheet.downloaded_buttons == {}
    assert "No themes in the project folder yet." in texts(sheet) and "No themes are installed." in texts(sheet)
    assert sheet.new_button.isEnabled()


def test_a_theme_of_the_project_is_edited(qapp, root):
    path = themes.new_theme("mine", "Mine", root)
    sheet = EditThemesSheet(None, root)
    sheet.local_buttons["mine"].click()
    assert sheet.result() == QDialog.DialogCode.Accepted and sheet.choice == (EDIT, path)


def test_a_downloaded_theme_is_copied_and_then_its_copy_is_edited(qapp, root, downloaded):
    sheet = EditThemesSheet(None, root)
    assert sheet.downloaded_buttons[downloaded].text() == "Copy and edit"
    sheet.downloaded_buttons[downloaded].click()
    assert sheet.choice == (COPY, downloaded)

    path = themes.copy_to_project(downloaded, root)
    sheet = EditThemesSheet(None, root)
    assert sheet.downloaded_buttons[downloaded].text() == "Edit copy"
    sheet.downloaded_buttons[downloaded].click()
    assert sheet.choice == (EDIT, path)


def test_new_theme_asks_and_a_canceled_question_keeps_the_window(qapp, root, monkeypatch):
    sheet = EditThemesSheet(None, root)
    monkeypatch.setattr(edit_themes, "ask_new_theme", lambda parent, folder: None)
    sheet.new_button.click()
    assert sheet.choice is None and sheet.result() != QDialog.DialogCode.Accepted
    monkeypatch.setattr(edit_themes, "ask_new_theme", lambda parent, folder: ("my-look", "My Look", "grayscale"))
    sheet.new_button.click()
    assert sheet.choice == (NEW, ("my-look", "My Look", "grayscale"))


def test_the_new_theme_questions_work_without_the_settings_tab(qapp, root, monkeypatch):
    parent = QWidget()

    def fill(dialog):
        name, key = dialog.findChildren(QLineEdit)[:2]
        name.textEdited.emit("My University")
        ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        assert key.text() == "my-university" and ok.isEnabled()
        name.setText("My University")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", fill)
    assert ask_new_theme(parent, root) == ("my-university", "My University", "slidemage")


@pytest.mark.parametrize("choice, called", [
    ((EDIT, "a path"), ("open_theme_editor", "a path")),
    ((COPY, "a-key"), ("copy_theme_to_project", "a-key")),
    ((NEW, ("k", "N", "grayscale")), ("new_theme", "k", "N", "grayscale")),
])
def test_the_window_does_what_was_chosen(qapp, root, monkeypatch, choice, called):
    calls = []
    window = QWidget()
    window.project = SimpleNamespace(root=root)
    for name in ("open_theme_editor", "copy_theme_to_project", "new_theme"):
        setattr(window, name, lambda *args, name=name: calls.append((name, *args)))

    def choose(sheet):
        sheet.choice = choice
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EditThemesSheet, "exec", choose)
    WorkspaceWindow._on_edit_themes(window)
    assert calls == [called]
    monkeypatch.setattr(EditThemesSheet, "exec", lambda sheet: QDialog.DialogCode.Rejected)
    WorkspaceWindow._on_edit_themes(window)
    assert calls == [called]
