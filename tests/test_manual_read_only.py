# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SlideMage manual is read-only in a project (docs/plans/extension-manual-slides.md, 5.4; user 2026-12-06):
its slides (those SlideMage copied in, as bundled_copies.json records them) and its deck (\\decktags{manual}) are refused by every edit path, except
in the manual's own source project or with SLIDEMAGE_EDIT_MANUAL=1."""
from __future__ import annotations

import json

import pytest

from conftest import SLIDE_TEXT, make_project
from slidemage import plugin_api, slide_protection, slide_rename
from slidemage.ai.tools.base import ToolError
from slidemage.ai.tools.edits import not_frozen
from slidemage.plugins import host as host_module
from slidemage.plugins.hook import HookContext
from slidemage.plugins.host import PluginHost
from slidemage.plugins.manifest import read_manifest
from slidemage.project import ProjectContext

from test_plugin_host import FIXTURES

MANUAL_DECK = ("\\documentclass{beamer}\n\\decktags{manual}\n\\begin{document}\n"
               "\t\\slide{1hi-EN-Manual}\n\\end{document}\n")


@pytest.fixture
def pctx(tmp_path, monkeypatch):
    monkeypatch.delenv(slide_protection.EDIT_MANUAL_ENV, raising=False)
    monkeypatch.setattr(host_module.project, "config_dir", lambda: tmp_path / "config")
    root = make_project(monkeypatch, tmp_path / "project")
    (root / "slides" / "1hi-EN-Manual-current.tex").write_bytes(SLIDE_TEXT.encode())
    (root / "slides" / "3ba-EN-Ollama-current.tex").write_bytes(SLIDE_TEXT.encode())
    (root / "decks" / "slidemage-manual.tex").write_text(MANUAL_DECK, encoding="utf-8")
    (root / "slides" / "2zz-EN-Own-Old-Id-current.tex").write_bytes(SLIDE_TEXT.encode())   # an old project's own id
    (root / ".slidemage" / "bundled_copies.json").write_text(json.dumps({
        "framework": {"files": {"slides/abc-EN-Hello-current.tex": "x"}},          # never counts
        "manual": {"files": {"decks/slidemage-manual.tex": "x", "slides/1hi-EN-Manual-current.tex": "x"}},
        "ext:plugin:ollama": {"files": {"slides/3ba-EN-Ollama-current.tex": "x"}}}), encoding="utf-8")
    return ProjectContext.at(root)


def test_which_files_are_the_manual(pctx):
    slides, decks = pctx.slides_dir, pctx.decks_dir
    assert "SlideMage manual" in slide_protection.manual_reason(pctx, slides / "1hi-EN-Manual-current.tex")
    assert slide_protection.manual_reason(pctx, slides / "3ba-EN-Ollama-current.tex")
    assert slide_protection.manual_reason(pctx, slides / "1hi-DE-Handbuch-current.tex")   # a partner to be
    assert "deck" in slide_protection.manual_reason(pctx, decks / "slidemage-manual.tex")
    assert slide_protection.manual_reason(pctx, slides / "abc-EN-Hello-current.tex") is None
    assert slide_protection.manual_reason(pctx, slides / "2zz-EN-Own-Old-Id-current.tex") is None
    assert slide_protection.manual_reason(pctx, decks / "test.tex") is None
    assert slide_protection.manual_reason(pctx, pctx.root / "1hi-EN-Elsewhere-current.tex") is None


def test_editable_for_authors(pctx, monkeypatch, tmp_path):
    path = pctx.slides_dir / "1hi-EN-Manual-current.tex"
    monkeypatch.setenv(slide_protection.EDIT_MANUAL_ENV, "1")
    assert slide_protection.manual_reason(pctx, path) is None
    monkeypatch.delenv(slide_protection.EDIT_MANUAL_ENV)
    checkout = tmp_path / "SlideMage"
    (checkout / "src" / "slidemage").mkdir(parents=True)
    (checkout / ".git").mkdir()
    (checkout / "example").mkdir()
    assert slide_protection.manual_editable(checkout / "example")
    assert not slide_protection.manual_editable(pctx.root)


def test_plugin_edit_is_refused(pctx):
    host = PluginHost(read_manifest(FIXTURES / "hello"), pctx)
    path = pctx.slides_dir / "1hi-EN-Manual-current.tex"
    with pytest.raises(plugin_api.EditRefusedError, match="SlideMage manual"):
        host.edit_slide_text(path, lambda text: text + "% x\n")
    assert path.read_bytes() == SLIDE_TEXT.encode()


def test_ai_tools_and_hook_refuse(pctx):
    path = pctx.slides_dir / "3ba-EN-Ollama-current.tex"
    with pytest.raises(ToolError, match="SlideMage manual"):
        not_frozen(pctx, path)
    not_frozen(pctx, pctx.slides_dir / "abc-EN-Hello-current.tex")
    hook = HookContext(pctx)
    assert hook.read_only_reason(path)
    assert hook.read_only_reason(pctx.decks_dir / "slidemage-manual.tex")
    assert hook.read_only_reason(pctx.slides_dir / "abc-EN-Hello-current.tex") is None


def test_rename_and_delete_are_refused(pctx):
    with pytest.raises(ValueError, match="cannot be renamed"):
        slide_rename.rename_slide_slug(pctx, "1hi-EN-Manual", "Other")
    with pytest.raises(ValueError, match="cannot be deleted"):
        slide_rename.delete_slide_id(pctx, "1hi-EN-Manual")
    assert (pctx.slides_dir / "1hi-EN-Manual-current.tex").is_file()
