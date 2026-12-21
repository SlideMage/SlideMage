# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The autosave history (slide_history.py): its files, its cleanup, and a renamed slide."""
from datetime import datetime, timedelta

import pytest
from test_archived_versions import ctx      # noqa: F401 -- the fixture

from slidemage import app_settings, slide_history, slide_rename, slide_source

NOW = datetime(2026, 12, 21, 12)
SLIDE = "bbb-EN-Edited-current.tex"


def put(ctx, name, slide=SLIDE):      # noqa: F811
    path = ctx.slide_backups_dir / slide / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name, encoding="utf-8")
    return path


def stamp(days):
    return (NOW - timedelta(days=days)).strftime("%Y%m%d-%H%M%S")


def left(ctx, slide=SLIDE):      # noqa: F811
    return {p.name for p in (ctx.slide_backups_dir / slide).iterdir()}


@pytest.mark.parametrize("node, name", [("HOME-PC.local", "HOME_PC_local"), ("42", "pc_42"), ("", "pc_"), ("Büro", "B_ro")])
def test_the_computer_fits_a_file_name(monkeypatch, node, name):
    monkeypatch.setattr(slide_history.platform, "node", lambda: node)
    assert slide_history.computer() == name


def test_a_saved_text_can_be_read_back_with_its_time_and_computer(ctx):      # noqa: F811
    path = ctx.slides_dir / SLIDE
    before = path.read_text(encoding="utf-8")
    first = slide_source.save_slide_source(ctx, path, "one\n", "\n")
    second = slide_source.save_slide_source(ctx, path, "two\n", "\n")
    put(ctx, "notes.tex")
    old = put(ctx, "20250101-080000.tex")
    states = slide_history.states(ctx, path)
    assert [s.path for s in states] == [second, first, old]
    assert [s.path.read_text(encoding="utf-8") for s in states[:2]] == ["one\n", before]
    assert states[0].computer == slide_history.computer() and states[2].computer is None
    assert states[2].until == datetime(2025, 1, 1, 8)


def test_only_states_a_version_covers_go_after_the_days(ctx):      # noqa: F811
    covered = put(ctx, f"{stamp(60)}-PC.tex")
    put(ctx, f"{stamp(50)}-PC.version")
    put(ctx, f"{stamp(45)}-Home.tex")
    put(ctx, f"{stamp(41)}-Home.version")
    recent = put(ctx, f"{stamp(40.5)}-PC.tex")          # covered only by the version of 10 days ago
    put(ctx, f"{stamp(10)}-PC.version")
    unsaved = put(ctx, f"{stamp(5)}-PC.tex")
    before_history = put(ctx, f"{stamp(300)}.tex")
    assert slide_history.prune(ctx, NOW) == 2
    assert not covered.exists() and recent.exists() and unsaved.exists() and before_history.exists()
    assert left(ctx) == {recent.name, unsaved.name, before_history.name, f"{stamp(41)}-Home.version", f"{stamp(10)}-PC.version"}
    assert slide_history.prune(ctx, NOW) == 0


def test_edits_without_a_version_and_deleted_slides_keep_everything(ctx):      # noqa: F811
    put(ctx, f"{stamp(900)}-PC.tex")
    put(ctx, f"{stamp(900)}-PC.tex", "gone-EN-x-current.tex")
    put(ctx, f"{stamp(800)}-PC.version", "gone-EN-x-current.tex")
    assert slide_history.prune(ctx, NOW) == 0


def test_the_days_are_a_setting_and_zero_means_never(ctx):      # noqa: F811
    assert slide_history.days_setting(ctx) == 40
    put(ctx, f"{stamp(20)}-PC.tex")
    put(ctx, f"{stamp(15)}-PC.version")
    assert slide_history.prune(ctx, NOW) == 0
    app_settings.set(ctx, slide_history.DAYS_SETTING_KEY, slide_history.KEEP_ALWAYS)
    assert slide_history.prune(ctx, NOW + timedelta(days=9999)) == 0
    app_settings.set(ctx, slide_history.DAYS_SETTING_KEY, 14)
    assert slide_history.prune(ctx, NOW) == 1
    app_settings.set(ctx, slide_history.DAYS_SETTING_KEY, "soon")
    assert slide_history.days_setting(ctx) == 40


def test_a_renamed_slide_takes_its_history_along(ctx):      # noqa: F811
    state = put(ctx, f"{stamp(1)}-PC.tex")
    new = slide_rename.rename_slide_slug(ctx, "bbb-EN-Edited", "Better")
    assert not state.exists() and left(ctx, f"{new}-current.tex") == {state.name}
    assert not (ctx.slide_backups_dir / SLIDE).exists()
