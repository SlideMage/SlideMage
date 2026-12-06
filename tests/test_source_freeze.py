# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Editing a deck's source: deleting the line of the focused slide, and the autosave that follows."""
from __future__ import annotations

import shutil
import sys
import traceback

from slidemage.project import ProjectContext

from conftest import EXAMPLE, build_window


def test_deck_source_stays_open_after_include_removal_and_saves_on_close(qapp, monkeypatch, tmp_path):
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: errors.append(args))
    # The manual deck is read-only outside the repository's example/ (slide_protection.manual_reason); this test is
    # about editing a deck's source, so the author's switch is on.
    monkeypatch.setenv("SLIDEMAGE_EDIT_MANUAL", "1")
    root = tmp_path / "example"
    shutil.copytree(EXAMPLE, root)
    window = build_window(monkeypatch, ProjectContext.at(root))
    window.reload_decks()
    deck = next(d for d in window.decks if d.name == "slidemage-manual")
    window.state.set_deck(deck)
    window.state.set_mode("source")
    item = next(i for i in window.slide_list.tree.slide_items() if window.slide_list.tree.data_of(i).call.id == "1ym")
    window.slide_list.tree.setCurrentItem(item)
    qapp.processEvents()
    assert window.state.focused_slide == "1ym"
    window.open_deck_source_editor(window.state.deck)
    source = window.center.source.current
    assert source.path == deck.path
    text = source.editor.text()
    line = "\t\\slide{1ym-EN-Framework-Project-App}\n"
    assert line in text
    source.editor.replace_all_text(text.replace(line, ""))
    assert source.dirty
    assert source.write_now()
    qapp.processEvents()
    # The whole traceback in the message: CI's log cut it off once (2026-11-30, Windows, an editor already deleted).
    assert not errors, "".join("".join(traceback.format_exception(*error[:3])) for error in errors)
    assert window.center.source.file_for(deck.path) is source
    assert window.center.source.current is source

    window.center.source.current.editor.insertPlainText("% a\n")
    window._on_edit_bib()
    window.center.close_tab(window.center.tabs.tab_for(deck.path))
    assert "% a\n" in deck.path.read_text(encoding="utf-8")
