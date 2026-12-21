# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The windows around an archived deck's slide versions: the unarchive list, the one-time lock, and the editor and
buttons that leave a kept version alone."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox, QWidget
from test_archived_versions import KEPT, archived, ctx, deck      # noqa: F401 -- ctx is the fixture

from slidemage import app_settings, archive, deck_scan, version_list
from slidemage.archive import KeptSlide
from slidemage.block_copies import BlockCopy
from slidemage.ui.dialogs.unarchive_deck import KEPT as AS_ARCHIVED, UnarchiveDeckSheet
from slidemage.ui.workspace import deck_actions, source_file
from slidemage.ui.workspace.source_view import SourcePane
from slidemage.ui.workspace.version_bar import VersionBar, VersionState
from slidemage.ui.kit.theme import ThemeManager


@pytest.fixture
def window(qapp, ctx):      # noqa: F811
    win = QWidget()
    win.project, win.lines, win.reloads = ctx, [], []
    win.decks = deck_scan.scan_decks(ctx)
    win.log = win.lines.append
    win.reload_decks = lambda **_k: (win.reloads.append(1), setattr(win, "decks", deck_scan.scan_decks(ctx)))
    win.center = SimpleNamespace(require_clean=lambda _paths: True, revise=lambda *_a, **_k: pytest.fail("saved versions"))
    return win


def test_the_all_buttons_only_set_choices_and_single_slides_can_change_after(qapp):
    slides = [KeptSlide("aaa-EN-x", "A", "1-0-0", "1-2-0"), KeptSlide("bbb-EN-y", "B", "1-0-0", "1-0-0", True),
              KeptSlide("ccc-EN-z", "Gone", "1-0-0", None)]
    sheet = UnarchiveDeckSheet(None, "talk", slides)
    assert sheet.latest == []                                       # "As archived" is preselected
    sheet.all_latest.click()
    assert sheet.latest == ["aaa-EN-x", "bbb-EN-y"] and sheet.result() == 0      # not the slide that is gone; still open
    sheet._controls["bbb-EN-y"].changed.emit(AS_ARCHIVED)
    assert sheet.latest == ["aaa-EN-x"] and sheet._controls["bbb-EN-y"].current() == AS_ARCHIVED
    sheet.all_kept.click()
    assert sheet.latest == []


def test_a_block_is_a_choice_of_its_own(qapp):
    blocks = [BlockCopy("one", True, True), BlockCopy("two", True, False), BlockCopy("gone", False, False)]
    sheet = UnarchiveDeckSheet(None, "talk", [KeptSlide("aaa-EN-x", "A", "1-0-0", "1-2-0")], None, blocks)
    assert sheet.linked == [] and sheet.latest == []
    sheet.all_latest.click()
    assert sorted(sheet.linked) == ["one", "two"] and sheet.latest == ["aaa-EN-x"]
    sheet._controls["block:two"].changed.emit(AS_ARCHIVED)
    assert sheet.linked == ["one"] and sheet.latest == ["aaa-EN-x"]


@pytest.mark.parametrize("accept", [True, False])
def test_unarchiving_changes_nothing_before_the_sheet_is_accepted(window, ctx, monkeypatch, accept):      # noqa: F811
    old = archived(ctx)

    def run(sheet):
        sheet.all_latest.click()
        sheet._choose("aaa-EN-Plain", AS_ARCHIVED)
        assert old.path.is_file() and not (ctx.decks_dir / "talk.tex").exists()
        return accept

    monkeypatch.setattr(UnarchiveDeckSheet, "exec", run)
    deck_actions.unarchive_deck(window, old)
    assert old.path.is_file() is not accept and bool(window.reloads) is accept
    if accept:
        assert version_list.read(deck(ctx).text) == {"aaa-EN-Plain": "1-0-0"}


def test_the_lock_is_offered_once_and_stays_a_command(window, ctx, monkeypatch):      # noqa: F811
    old = archived(ctx)
    old.path.write_text(version_list.write(old.text, {}), encoding="utf-8")      # as archived before the list existed
    window.reload_decks()
    asked, told = [], []

    def answer(label):
        def run(box):
            asked.append(box.text())
            told.append("Deck > Keep slide versions in archived decks…" in box.informativeText())
            next(b for b in box.buttons() if b.text() == label).click()
        return run

    monkeypatch.setattr(QMessageBox, "exec", answer("Not now"))
    deck_actions.lock_archived_decks(window, offer=True)
    deck_actions.lock_archived_decks(window, offer=True)
    assert len(asked) == 1 and app_settings.get(ctx, deck_actions.LOCK_OFFERED_KEY)
    monkeypatch.setattr(QMessageBox, "exec", answer("Keep versions"))
    deck_actions.lock_archived_decks(window)
    assert len(asked) == 2 and version_list.read(deck(ctx, archived=True).text) == KEPT
    assert archive.unlocked_decks(window.decks) == []
    assert told == [True, False]                                    # where to find it: only when asked at startup


def test_canceling_the_save_of_versions_first_is_no_answer(window, ctx, monkeypatch):      # noqa: F811
    old = archived(ctx)
    old.path.write_text(version_list.write(old.text, {}), encoding="utf-8")
    window.reload_decks()
    monkeypatch.setattr(archive, "slide_versions", lambda *_a: SimpleNamespace(unsaved=("aaa-EN-Plain",)))
    window.center.revise = lambda *_a, **_k: False
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: (asked.append(1), next(
        b for b in box.buttons() if b.text() == "Save versions first…").click()))
    deck_actions.lock_archived_decks(window, offer=True)
    deck_actions.lock_archived_decks(window, offer=True)
    assert len(asked) == 2 and not app_settings.get(ctx, deck_actions.LOCK_OFFERED_KEY)
    assert not version_list.has_list(deck(ctx, archived=True).text)


def test_overwrite_is_off_for_a_version_an_archived_deck_uses(window, ctx, monkeypatch):      # noqa: F811
    archived(ctx)
    path = ctx.slides_dir / "bbb-EN-Edited-current.tex"
    state = SourcePane.version_hint(path, "bbb-EN-Edited", path.read_text(encoding="utf-8"), dirty=False,
                                    decks=deck_scan.scan_decks(ctx))
    assert state.changes and "archived deck talk" in state.no_overwrite
    bar = VersionBar(lambda: ThemeManager().tokens)
    bar.set_state(state)
    assert not bar._overwrite.isEnabled() and "patch" in bar._overwrite.toolTip() and bar._levels["patch"].isEnabled()
    bar.set_state(VersionState("bbb-EN-Edited", "1.1.0", True))
    assert bar._overwrite.isEnabled()
    seen = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: seen.append(
        ({b.text(): b.isEnabled() for b in box.buttons()}["Overwrite v1.1.0"], box.informativeText())))
    source_file.prompt_version_level(None, (1, 1, 0), state.no_overwrite)
    assert seen == [(False, f"Overwrite is not possible: {state.no_overwrite}")]


def test_a_kept_version_cannot_be_unlocked(ctx):      # noqa: F811
    archived(ctx)
    app = SimpleNamespace(decks=deck_scan.scan_decks(ctx))
    reason = source_file.SourceFile.kept_reason.fget
    assert "talk" in reason(SimpleNamespace(app=app, path=ctx.slides_dir / "bbb-EN-Edited-v1-1-0.tex"))
    assert reason(SimpleNamespace(app=app, path=ctx.slides_dir / "bbb-EN-Edited-v1-0-0.tex")) == ""
    assert reason(SimpleNamespace(app=app, path=ctx.slides_dir / "bbb-EN-Edited-current.tex")) == ""
