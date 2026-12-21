# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the Archived decks window tells about a deck (archived_decks.py)."""
import os
import shutil
import subprocess
from datetime import date, datetime

import pytest
from test_archived_versions import DAY, DECK, archived, ctx, deck      # noqa: F401 -- ctx is the fixture

from slidemage import archived_decks, version_list
from slidemage.archived_decks import FILE, GIT, ArchiveDate

NOON = datetime(2025, 3, 4, 12).timestamp()


def old_deck(ctx, name):      # noqa: F811
    path = ctx.archive_dir / f"{name}.tex"
    path.write_text(DECK, encoding="utf-8", newline="")
    os.utime(path, (NOON, NOON))
    return deck(ctx, name, archived=True)


def git(ctx, *args, day="2024-05-06"):      # noqa: F811
    stamp = f"{day}T12:00:00"
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *args],
                   cwd=ctx.root, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})


def test_a_recorded_date_is_used_as_it_is(ctx, monkeypatch):      # noqa: F811
    monkeypatch.setattr(archived_decks, "command_output", lambda *_a, **_k: pytest.fail("git was asked"))
    old = archived(ctx)
    assert archived_decks.archive_dates(ctx, [old]) == {old.path: ArchiveDate(DAY)}
    assert ArchiveDate(DAY).text == "2026-12-21"


def test_without_git_the_file_date_is_the_estimate(ctx, monkeypatch):      # noqa: F811
    monkeypatch.setattr(archived_decks, "command_output", lambda *_a, **_k: None)
    old = old_deck(ctx, "earlier")
    found = archived_decks.archive_dates(ctx, [old])[old.path]
    assert found == ArchiveDate(date(2025, 3, 4), FILE)
    assert found.text == "about 2025-03-04 (estimated from the file date)"
    old.path.unlink()
    assert archived_decks.archive_dates(ctx, [old])[old.path].text == "date unknown"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_git_knows_when_the_file_came_into_the_archive(ctx):      # noqa: F811
    git(ctx, "init", "-q")
    (ctx.decks_dir / "Übung 1.tex").write_text(DECK, encoding="utf-8")
    git(ctx, "add", "-A")
    git(ctx, "commit", "-qm", "one", day="2024-01-01")
    git(ctx, "mv", "decks/Übung 1.tex", "decks/archive/Übung 1.tex")
    git(ctx, "commit", "-qm", "archived", day="2024-05-06")
    moved = deck(ctx, "Übung 1", archived=True)
    moved.path.write_text(DECK + "% edited\n", encoding="utf-8")
    git(ctx, "commit", "-qam", "edited", day="2024-09-09")
    new = old_deck(ctx, "uncommitted")
    dates = archived_decks.archive_dates(ctx, [moved, new])
    assert dates == {moved.path: ArchiveDate(date(2024, 5, 6), GIT), new.path: ArchiveDate(date(2025, 3, 4), FILE)}


def test_tags_are_named_after_the_groups_and_none_is_left_out(ctx):      # noqa: F811
    decks = []
    for name, tags in (("a", "course,retired"), ("b", "course"), ("c", "")):
        old_deck(ctx, name)
        path = ctx.archive_dir / f"{name}.tex"
        path.write_text((f"\\decktags{{{tags}}}\n" if tags else "") + DECK, encoding="utf-8")
        decks.append(deck(ctx, name, archived=True))
    assert archived_decks.tags_in_use(decks) == [
        ("course", "Course decks", 2), ("retired", "retired", 1), (archived_decks.NO_TAG, "No tag", 1)]


def test_archiving_keeps_the_tags(ctx):      # noqa: F811
    path = ctx.decks_dir / "talk.tex"
    path.write_text("\\decktags{course}\n" + DECK, encoding="utf-8", newline="")
    assert archived(ctx).tags == ["course"]


def test_the_slides_come_with_the_version_the_deck_shows(ctx):      # noqa: F811
    old = archived(ctx)
    kept = ctx.slides_dir / "bbb-EN-Edited-v1-1-0.tex"
    kept.write_text(kept.read_text(encoding="utf-8").replace("{frame}", "{standardframe}"), encoding="utf-8")
    slides = archived_decks.listed_slides(ctx, old)
    assert [(s.id_slug, s.version) for s in slides] == [
        ("aaa-EN-Plain", "1-0-0"), ("bbb-EN-Edited", "1-1-0"), ("ccc-EN-Pinned", "1-0-0"), ("eee-EN-InBlock", "1-2-0"),
        ("ddd-DE-Einfach", "2-0-0")]
    assert slides[1].title == "Edited before"                          # the kept version's title, not today's
    assert archived_decks.slide_count(old) == 4                         # the German partner is no slide more


def test_a_deck_without_a_list_shows_the_latest(ctx):      # noqa: F811
    old = old_deck(ctx, "earlier")
    assert not version_list.has_list(old.text)
    assert {s.id_slug: s.version_text for s in archived_decks.listed_slides(ctx, old)}["aaa-EN-Plain"] == "latest"
