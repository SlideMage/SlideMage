# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Deck > Archived decks…: the window and what its buttons do."""
import json
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget
from test_archived_decks import old_deck
from test_archived_versions import archived, ctx, deck      # noqa: F401 -- ctx is the fixture

from slidemage import archive, archived_decks, deck_scan
from slidemage.deck_groups import DEFAULT_GROUPS
from slidemage.ui.dialogs.archived_decks import KEEP, OPEN, SNAPSHOT, UNARCHIVE, ArchivedDecksSheet
from slidemage.ui.dialogs.snapshot import SnapshotSheet
from slidemage.ui.dialogs.unarchive_deck import UnarchiveDeckSheet
from slidemage.ui.workspace import compile_actions, deck_actions


def wait_for(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


def read(sheet):
    wait_for(lambda: sheet._snapshots is not None and not sheet._loading)
    return sheet


@pytest.fixture
def window(qapp, ctx):      # noqa: F811
    archived(ctx)
    old_deck(ctx, "earlier")
    win = QWidget()
    win.project, win.opened, win.compiling = ctx, [], False
    win.decks = deck_scan.scan_decks(ctx)
    win.log = lambda _line: None
    win.reload_decks = lambda **_k: setattr(win, "decks", deck_scan.scan_decks(ctx))
    win.state, win.deck_groups = SimpleNamespace(deck=None), DEFAULT_GROUPS
    win.topbar = SimpleNamespace(pick_deck=lambda deck: win.opened.append(deck.name))
    win.center = SimpleNamespace(require_clean=lambda _paths: True)
    return win


def choose(monkeypatch, *steps):
    """Answer each time the window opens with the next (deck name, action) or None (Close); returns what it showed."""
    shown, steps = [], list(steps)

    def run(sheet):
        shown.append([row_deck.name for row_deck in sheet._decks])
        step = steps.pop(0)
        if step is None:
            sheet.reject()
        else:
            sheet.select(next(d for d in sheet._decks if d.name == step[0]))
            {OPEN: sheet.open_button, UNARCHIVE: sheet.unarchive_button, SNAPSHOT: sheet.snapshot_button}[step[1]].click()
        return sheet.result()

    monkeypatch.setattr(ArchivedDecksSheet, "exec", run)
    return shown


def test_it_shows_date_slides_and_snapshots(window, ctx):      # noqa: F811
    for number in range(7):
        folder = ctx.root / "snapshots" / f"talk_{number}"
        folder.mkdir(parents=True)
        (folder / "snapshot.json").write_text(
            json.dumps({"deck_name": "talk", "created": f"2026-12-0{number + 1}T10:00:00"}), encoding="utf-8")
    decks = [d for d in window.decks if d.archived]
    talk = next(d for d in decks if d.name == "talk")
    sheet = read(ArchivedDecksSheet(window, ctx, decks, talk.path))
    assert sheet.deck is talk and sheet.rows[talk.path].selected()
    assert sheet.facts_label.text() == "Archived 2026-12-21 · 4 slides"
    assert sheet.slide_list.item(1).text() == "v1.1.0 · bbb · Edited" and sheet.slides_note.isHidden()
    lines = sheet.snapshots_label.text().splitlines()
    assert lines[0].startswith("2026-12-07 10:00 · folder") and lines[-1] == "and 2 more"
    earlier = next(d for d in decks if d.name == "earlier")
    sheet.select(earlier)
    read(sheet)
    assert "about 2025-03-04 (estimated from the file date)" in sheet.rows[earlier.path].sub.text()
    assert "3 slides marked “latest” still change" in sheet.slides_note.text()
    assert sheet.snapshots_label.text().startswith("None.") and sheet.folder_button.isHidden()
    assert not sheet.rows[talk.path].selected()
    sheet.reject()


def test_what_cannot_be_read_is_said(window, ctx, monkeypatch):      # noqa: F811
    def broken(*_a):
        raise OSError("no access")

    monkeypatch.setattr(archived_decks, "listed_slides", broken)
    monkeypatch.setattr(archived_decks, "archive_dates", broken)
    sheet = read(ArchivedDecksSheet(window, ctx, [d for d in window.decks if d.archived]))
    assert "no access" in sheet.slides_note.text() and "no access" in sheet.snapshots_label.text()
    sheet.reject()


def tagged(ctx, **tags):      # noqa: F811
    for name, tag in tags.items():
        old = old_deck(ctx, name)
        old.path.write_text((f"\\decktags{{{tag}}}\n" if tag else "") + old.text, encoding="utf-8")
    return [deck(ctx, name, archived=True) for name in tags]


def visible(sheet):
    return [path.stem for path, row in sheet.rows.items() if not row.isHidden()]


def test_the_tag_chips_are_blue_when_on(qapp, ctx):      # noqa: F811
    from slidemage.ui.kit import kit_qss
    from slidemage.ui.kit.tokens import DARK, LIGHT
    decks = tagged(ctx, one="course", two="")
    sheet = ArchivedDecksSheet(None, ctx, decks, decks[0].path)
    assert {chip.property("tone") for chip in sheet.chips.values()} == {"info"}
    for t in (LIGHT, DARK):
        qss = kit_qss.build_kit_qss(t, {name: "" for name in kit_qss.KIT_ICONS})
        rule = qss.split(f'QPushButton#{kit_qss.TOGGLE_CHIP}[tone="info"]:checked:enabled', 1)[1].split("}", 1)[0]
        assert t.info_bg in rule and t.info_fg in rule and t.info in rule


def test_the_tags_filter_the_list_and_all_are_on_at_first(qapp, ctx):      # noqa: F811
    decks = tagged(ctx, one="course,retired", two="course", three="retired", four="")
    sheet = ArchivedDecksSheet(None, ctx, decks, decks[1].path)
    assert not sheet.filter_row.isHidden() and not sheet.tags_off and visible(sheet) == ["one", "two", "three", "four"]
    sheet.chips["course"].click()
    assert visible(sheet) == ["one", "three", "four"]                  # "one" has a second tag that is still on
    assert sheet.deck.name == "one" and sheet.rows[decks[0].path].selected()      # the one shown before is gone
    sheet.select(decks[2])
    sheet.chips[archived_decks.NO_TAG].click()
    assert visible(sheet) == ["one", "three"] and sheet.deck.name == "three"
    sheet.no_tags.click()
    assert visible(sheet) == [] and sheet.deck is None and not sheet.nothing_label.isHidden()
    assert not (sheet.open_button.isEnabled() or sheet.unarchive_button.isEnabled() or sheet.snapshot_button.isEnabled())
    sheet.all_tags.click()
    assert len(visible(sheet)) == 4 and sheet.deck is not None and sheet.open_button.isEnabled()
    sheet.reject()


def test_one_kind_of_tag_needs_no_filter(qapp, ctx):      # noqa: F811
    sheet = ArchivedDecksSheet(None, ctx, tagged(ctx, one="course", two="course"), tags_off={"course"})
    assert sheet.filter_row.isHidden() and visible(sheet) == ["one", "two"]
    sheet.reject()


def test_the_filter_stays_when_the_window_comes_back(window, ctx, monkeypatch):      # noqa: F811
    tagged(ctx, one="course", two="research", three="research")
    window.reload_decks()
    monkeypatch.setattr(deck_actions, "unarchive_deck", lambda _window, _deck: None)
    seen = []

    def run(sheet):
        seen.append(sheet.tags_off)
        if len(seen) == 1:
            sheet.chips["course"].click()
            sheet.unarchive_button.click()
        else:
            sheet.reject()
        return sheet.result()

    monkeypatch.setattr(ArchivedDecksSheet, "exec", run)
    deck_actions.show_archived_decks(window)
    assert seen == [set(), {"course"}]


def test_open_opens_the_deck(window, monkeypatch):
    shown = choose(monkeypatch, ("talk", OPEN))
    deck_actions.show_archived_decks(window)
    assert window.opened == ["talk"] and len(shown) == 1


def test_the_window_comes_back_until_no_deck_is_archived(window, ctx, monkeypatch):      # noqa: F811
    monkeypatch.setattr(UnarchiveDeckSheet, "exec", lambda _sheet: True)
    shown = choose(monkeypatch, ("talk", UNARCHIVE), ("earlier", UNARCHIVE))
    (ctx.archive_dir / "earlier.tex").write_text(deck(ctx, archived=True).text, encoding="utf-8")
    window.reload_decks()
    deck_actions.show_archived_decks(window)
    assert shown == [["earlier", "talk"], ["earlier"]]
    assert sorted(d.name for d in window.decks if not d.archived) == ["earlier", "talk"]


def test_a_snapshot_ticks_the_deck_and_a_canceled_one_comes_back(window, monkeypatch):
    answers, started = [QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted], []
    monkeypatch.setattr(SnapshotSheet, "exec", lambda _sheet: answers.pop(0))
    monkeypatch.setattr(compile_actions, "start_snapshots",
                        lambda _w, decks, _options: started.append([(d.name, d.archived) for d in decks]) or True)
    shown = choose(monkeypatch, ("talk", SNAPSHOT), ("talk", SNAPSHOT))
    deck_actions.show_archived_decks(window)
    assert len(shown) == 2 and started == [[("talk", True)]]


def test_closing_changes_nothing(window, monkeypatch):
    choose(monkeypatch, None)
    deck_actions.show_archived_decks(window)
    assert not window.opened and sum(d.archived for d in window.decks) == 2


def test_the_window_offers_to_keep_versions_while_a_deck_has_none(window, ctx, monkeypatch):      # noqa: F811
    decks = [d for d in window.decks if d.archived]
    assert [d.name for d in archive.unlocked_decks(decks)] == ["earlier"]
    sheet = read(ArchivedDecksSheet(window, ctx, decks))
    assert not sheet.keep_row.isHidden() and sheet.keep_note.text() == "1 deck still changes when you edit its slides."
    for chip in sheet.chips.values():
        chip.setChecked(False)
    sheet.keep_button.click()                                       # it is about no chosen deck
    assert sheet.action == KEEP and sheet.result() == QDialog.DialogCode.Accepted

    hidden = []

    def run(sheet):
        hidden.append(sheet.keep_row.isHidden())
        if len(hidden) == 1:
            sheet.keep_button.click()
        else:
            sheet.reject()
        return sheet.result()

    monkeypatch.setattr(ArchivedDecksSheet, "exec", run)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: next(b for b in box.buttons() if b.text() == "Keep versions").click())
    deck_actions.show_archived_decks(window)
    assert hidden == [False, True] and archive.unlocked_decks(window.decks) == []
