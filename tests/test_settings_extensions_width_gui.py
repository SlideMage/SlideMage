# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings → Extensions at the sheet's smallest width: every row and heading shows all its controls."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

from conftest import qapp as qapp
from slidemage import theme_source_folder, theme_sources, themes
from slidemage.plugins import installer
from slidemage.ui.dialogs.settings import PLUGINS, SettingsSheet
from slidemage.project import ProjectContext
from test_plugin_settings_tab import (auto_answers as auto_answers, entry, isolated as isolated, load_plugins,
                                      write_cache, zip_plugin)
from test_theme_sources import FIXTURE, GH, github as github


def project_with_personal_theme(tmp_path):
    # A long path without spaces, as a Windows path of a synced folder can be.
    root = tmp_path.joinpath(*["UniversityLectures"] * 3)
    root.mkdir(parents=True)
    (root / "SlideMage_template_my-very-long-university-key.tex").write_text(
        "% SlideMage template name: My Very Long University Name\n", encoding="utf-8")
    return ProjectContext.at(root)


@pytest.fixture
def sheet(qapp, tmp_path, github):
    github.release("1.0.0")
    theme_sources.install(theme_sources.newest_eligible(GH)[0])
    source = tmp_path.joinpath(*["ThemeRepositories"] * 3)
    source.mkdir(parents=True)
    (source / themes.template_file("sample-theme")).write_bytes(
        (FIXTURE / themes.template_file("sample-theme")).read_bytes())
    theme_source_folder.set_folder("sample-theme", source)
    installer.install(zip_plugin(tmp_path))
    installer._changed.clear()
    load_plugins()
    write_cache(entry("hello", version="0.2.0"))

    class App(QWidget):
        project = project_with_personal_theme(tmp_path)
        theme = SimpleNamespace(dark=False)
        log = print
        set_dark_mode = set_autosave = set_tab_width_chars = set_hover_help = lambda self, *args: None

    app = App()
    sheet = SettingsSheet(app, tab=PLUGINS)
    sheet.owner = app
    yield sheet
    sheet.close()


def cut_off(sheet) -> list[str]:
    """The controls and texts of the Extensions tab that do not show in full across."""
    viewport = sheet._plugins_area.viewport()
    found = []
    for widget in [*sheet.plugins.findChildren(QAbstractButton), *sheet.plugins.findChildren(QLabel)]:
        if not widget.isVisibleTo(sheet.plugins):
            continue
        left = widget.mapTo(viewport, QPoint()).x()
        needed = widget.minimumSizeHint().width() if isinstance(widget, QLabel) else widget.sizeHint().width()
        if left < 0 or left + widget.width() > viewport.width() or widget.width() < needed:
            found.append(f"{widget.text()!r}: x {left}, {widget.width()} wide (needs {needed}), "
                         f"viewport {viewport.width()}")
    return found


@pytest.mark.parametrize("shown", ["as it opens", "at its smallest"])
def test_every_extensions_control_shows_in_full(sheet, qapp, shown):
    sheet.show()
    qapp.processEvents()
    if shown == "at its smallest":
        sheet.resize(sheet.minimumWidth(), sheet.height())
        qapp.processEvents()
        assert sheet.width() == sheet.minimumWidth()
    plugins = sheet.plugins
    assert plugins.theme_rows["sample-theme"].revert_button is not None
    assert plugins.rows["hello"].update_button is not None and plugins.personal_rows
    assert cut_off(sheet) == []


def test_a_row_with_room_keeps_its_buttons_on_the_title_line(sheet, qapp):
    sheet.show()
    qapp.processEvents()
    row = sheet.plugins.personal_rows["my-very-long-university-key"]
    sheet.resize(1500, sheet.height())
    qapp.processEvents()
    title = next(label for label in row.findChildren(QLabel) if label.text().startswith("My Very Long"))
    middle = lambda widget: widget.mapTo(row, widget.rect().center()).y()
    assert abs(middle(title) - middle(row.reveal_button)) <= 2
    assert row.reveal_button.mapTo(row, QPoint(row.reveal_button.width(), 0)).x() > row.width() - 40
