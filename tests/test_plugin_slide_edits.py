# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host.slide_text and Host.edit_slide_text: a plugin reads and edits a slide as the user sees it, through the
Source view's buffer when the slide is open there, else on disk like the Source view's save."""
from __future__ import annotations

from pathlib import Path

import pytest

from conftest import SLIDE_TEXT, build_window, make_project, qapp as qapp
from slidemage import ai_review, plugin_api
from slidemage.plugins import host as host_module
from slidemage.plugins.host import PluginHost
from slidemage.plugins.manifest import read_manifest
from slidemage.project import ProjectContext
from slidemage.ui.plugin_ui import HOST_UI

FIXTURES = Path(__file__).parent / "fixtures" / "plugins"
CURRENT = "abc-EN-Hello-current.tex"
FROZEN = "abc-EN-Hello-v1-0-0.tex"
TEXT = SLIDE_TEXT.replace("\r\n", "\n")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(host_module.project, "config_dir", lambda: tmp_path / "config")


@pytest.fixture
def pctx(tmp_path, monkeypatch):
    return ProjectContext.at(make_project(monkeypatch, tmp_path / "project"))


def host_for(pctx, ui=None):
    return PluginHost(read_manifest(FIXTURES / "hello"), pctx, ui)


def add_point(text: str) -> str:
    return text.replace("\t\t\\item Second point\n", "\t\t\\item Second point\n\t\t\\item Third point\n")


# -- without a window: the files on disk ------------------------------------------------------------------------

def test_slide_text_reads_current_and_frozen_files_with_newlines(pctx):
    host = host_for(pctx)
    assert host.slide_text(pctx.slides_dir / CURRENT) == TEXT
    assert host.slide_text(pctx.slides_dir / FROZEN) == TEXT


def test_an_edit_is_saved_like_the_source_view_does_and_is_not_an_ai_change(pctx):
    host = host_for(pctx)
    path = pctx.slides_dir / CURRENT
    after = host.edit_slide_text(path, add_point)
    disk = path.read_bytes().decode()
    assert "\\item Third point\r\n" in disk and "\n" not in disk.replace("\r\n", "")      # its own line endings
    assert "\\setSlideVersion{1-0-0+}" in disk                                           # the "+" of an edit
    assert after == disk.replace("\r\n", "\n") == host.slide_text(path)
    assert list((pctx.slide_backups_dir / CURRENT).iterdir())                              # a backup was made
    assert not ai_review.is_unreviewed(pctx, path)


def test_an_edit_that_changes_nothing_writes_nothing(pctx):
    path = pctx.slides_dir / CURRENT
    before = path.read_bytes()
    assert host_for(pctx).edit_slide_text(path, lambda text: text) == TEXT
    assert path.read_bytes() == before and not (pctx.slide_backups_dir / CURRENT).exists()


@pytest.mark.parametrize("change", [
    lambda text: text.replace("\\setSlideVersion{1-0-0}", "\\setSlideVersion{2-0-0}"),
    lambda text: text.replace("%% Included in decks: test\n", ""),
])
def test_a_change_to_the_protected_parts_is_refused(pctx, change):
    path = pctx.slides_dir / CURRENT
    before = path.read_bytes()
    with pytest.raises(plugin_api.EditRefusedError):
        host_for(pctx).edit_slide_text(path, change)
    assert path.read_bytes() == before


def test_a_frozen_version_is_refused_and_change_is_not_called(pctx):
    path = pctx.slides_dir / FROZEN
    before = path.read_bytes()
    called = []
    with pytest.raises(plugin_api.EditRefusedError, match="frozen"):
        host_for(pctx).edit_slide_text(path, lambda text: called.append(text) or text + "x")
    assert path.read_bytes() == before and called == []


def test_what_change_raises_passes_through_and_nothing_is_written(pctx):
    path = pctx.slides_dir / CURRENT
    before = path.read_bytes()

    def broken(text: str) -> str:
        raise KeyError("no drawing")

    with pytest.raises(KeyError):
        host_for(pctx).edit_slide_text(path, broken)
    with pytest.raises(TypeError):
        host_for(pctx).edit_slide_text(path, lambda text: None)
    assert path.read_bytes() == before


def test_a_file_changed_on_disk_meanwhile_is_stale_and_kept(pctx):
    path = pctx.slides_dir / CURRENT

    def meanwhile(text: str) -> str:
        path.write_bytes(SLIDE_TEXT.replace("First", "Other").encode())     # another program saves the file
        return add_point(text)

    with pytest.raises(plugin_api.StaleFileError):
        host_for(pctx).edit_slide_text(path, meanwhile)
    assert "Other point" in path.read_text(encoding="utf-8") and "Third" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["decks/test.tex", "slides/missing.txt", "../outside/abc-EN-Hello-current.tex"])
def test_only_slide_files_of_the_project(pctx, name):
    host = host_for(pctx)
    with pytest.raises(ValueError):
        host.slide_text(pctx.root / name)
    with pytest.raises(ValueError):
        host.edit_slide_text(pctx.root / name, add_point)


# -- with the slide open in the Source view: its buffer ---------------------------------------------------------

@pytest.fixture
def window(pctx, monkeypatch, qapp):
    window = build_window(monkeypatch, pctx)
    window.open_slide_editor(pctx.root / "slides" / CURRENT)
    window.state.set_mode("source")
    return window


def test_an_open_slide_is_edited_in_its_buffer_as_one_undo_step(window, pctx):
    host = host_for(pctx, HOST_UI)
    path = pctx.slides_dir / CURRENT
    on_disk = path.read_bytes()
    file = window.center.source.file_for(window.project.root / "slides" / CURRENT)
    file.editor.replace_all_text(file.editor.text().replace("First point", "First point, typed"))   # unsaved typing
    typed = file.editor.text()
    assert host.slide_text(path) == typed                        # the buffer, unsaved edits included
    after = host.edit_slide_text(path, add_point)
    assert after == file.editor.text() == add_point(typed) and file.dirty
    assert path.read_bytes() == on_disk                          # saved later, as typing is
    file.editor.undo()
    assert file.editor.text() == typed
    assert not ai_review.is_unreviewed(pctx, path)


def test_a_frozen_version_open_in_the_source_view_is_refused(window, pctx):
    window.open_slide_editor(pctx.root / "slides" / FROZEN)
    with pytest.raises(plugin_api.EditRefusedError):
        host_for(pctx, HOST_UI).edit_slide_text(pctx.slides_dir / FROZEN, add_point)


def test_a_window_of_another_project_is_not_used(window, pctx, tmp_path, monkeypatch):
    other = ProjectContext.at(make_project(monkeypatch, tmp_path / "other"))
    path = other.slides_dir / CURRENT
    host_for(other, HOST_UI).edit_slide_text(path, add_point)
    assert "Third point" in path.read_text(encoding="utf-8")
    file = window.center.source.file_for(window.project.root / "slides" / CURRENT)
    assert "Third point" not in file.editor.text()
