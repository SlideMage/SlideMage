# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""slide_ids: longer ids for new slides, per project, and what happens when a length runs out (issue #108)."""
import itertools
import json
import math

import pytest

from slidemage import compile_progress, deck_headers, partial_compile, processes, slide_add, slide_ids, slide_rename
from slidemage.ai.tools import slidemage as slide_tools
from slidemage.slide_ids import DEFAULT_LENGTH, MAX_LENGTH

IDS_3 = [i for i in map("".join, itertools.product(slide_ids.ID_FIRST_ALPHABET, slide_ids.ID_ALPHABET,
                                                   slide_ids.ID_ALPHABET)) if slide_ids.regular_id_reason(i) is None]
WARN_AT = math.ceil(len(IDS_3) * 0.8)
SWITCH_AT = math.ceil(len(IDS_3) * 0.9)


@pytest.fixture
def project(ctx):
    ctx.slides_dir.mkdir()
    ctx.settings_dir.mkdir()
    register(ctx, 0)
    return ctx


def register(ctx, count):
    ctx.slide_ids_csv.write_bytes(slide_ids.append_ids(None, IDS_3[:count]).encode())


def stored(ctx):
    return json.loads((ctx.settings_dir / "project.json").read_text(encoding="utf-8"))


def test_possible_ids_counts_what_can_be_minted():
    assert slide_ids.possible_ids(3) == len(IDS_3) == 24_558
    assert 786_000 < slide_ids.possible_ids(4) < 786_432


def test_only_regular_ids_of_the_length_count_as_used():
    assert slide_ids.used_ids({"abc", "k7f", "k7fx", "1ab", "3ba", "gun", "a-b"}, 3) == 2


def test_the_switch_comes_at_90_percent():
    below, at = set(IDS_3[:SWITCH_AT - 1]), set(IDS_3[:SWITCH_AT])
    assert slide_ids.effective_length(below, 3) == 3 and len(slide_ids.draw_slide_id(set(below), 3)) == 3
    assert slide_ids.effective_length(at, 3) == 4 and slide_ids.effective_length(at, 5) == 5


def test_a_batch_that_crosses_the_limit_goes_on_with_longer_ids():
    occupied = set(IDS_3[:SWITCH_AT - 2])
    assert [len(slide_ids.draw_slide_id(occupied, 3)) for _ in range(4)] == [3, 3, 4, 4]


def test_drawing_ends_when_every_id_is_used():
    assert len(slide_ids.draw_slide_id(set(IDS_3), 3)) == 4
    taken = {f"1{a}{b}" for a in slide_ids.ID_FIRST_ALPHABET for b in slide_ids.ID_ALPHABET}
    with pytest.raises(ValueError, match="in use"):
        slide_ids.draw_reserved_id(taken, "1")


@pytest.mark.parametrize("value", [None, 2, MAX_LENGTH + 1, "4", True, 4.0])
def test_an_unusable_setting_reads_as_the_default(project, value):
    (project.settings_dir / "project.json").write_text(json.dumps({slide_ids.LENGTH_KEY: value}), encoding="utf-8")
    assert slide_ids.id_length(project) == DEFAULT_LENGTH


def test_new_slides_follow_the_setting_and_reserved_ids_do_not(project):
    assert len(slide_ids.mint_slide_id(project)) == 3
    slide_ids.set_id_length(project, 5)
    created = slide_add.create_new(project, "Topic", "EN", body="x")
    assert len(created.id_slug.split("-")[0]) == 5
    assert len(slide_ids.mint_slide_id(project, reserved="1")) == 3
    with pytest.raises(ValueError):
        slide_ids.set_id_length(project, 2)


def test_longer_ids_contain_no_banned_word():
    assert slide_ids.regular_id_reason("ashit") and slide_ids.regular_id_reason("k7fx") is None
    # A 3-letter word is only refused as the whole id; every listed part can be spelled with the id alphabet.
    assert slide_ids.regular_id_reason("gunx") is None
    assert all(set(part) <= set(slide_ids.ID_ALPHABET) for part in slide_ids.BANNED_PARTS)


def test_the_user_is_warned_once_and_told_of_the_switch_once(project):
    register(project, WARN_AT - 1)
    assert slide_ids.length_notice(project) is None
    register(project, WARN_AT)
    warning = slide_ids.length_notice(project)
    assert warning == slide_ids.LengthNotice(False, 3, WARN_AT, len(IDS_3))
    slide_ids.mark_told(project, warning)
    assert slide_ids.length_notice(project) is None

    register(project, SWITCH_AT)
    switch = slide_ids.length_notice(project)
    assert switch.switched and switch.length == 4 and switch.used == 0
    slide_ids.mark_told(project, switch)
    assert slide_ids.length_notice(project) is None
    assert slide_ids.LENGTH_KEY not in stored(project)          # worked out, not stored


def test_a_project_that_chose_longer_ids_is_not_bothered(project):
    slide_ids.set_id_length(project, 4)
    register(project, SWITCH_AT)
    assert slide_ids.length_notice(project) is None


def test_ids_that_share_a_beginning_stay_apart(project, monkeypatch):
    project.decks_dir.mkdir()
    deck = project.decks_dir / "d.tex"
    deck.write_text("\\slide{k7f-EN-A}\n\\slide{k7fx-EN-B}\n", encoding="utf-8", newline="")
    for name in ("k7f-EN-A", "k7fx-EN-B"):
        (project.slides_dir / f"{name}-current.tex").write_text("x", encoding="utf-8")
    monkeypatch.setattr(processes, "is_git_repo", lambda _root: False)
    monkeypatch.setattr(slide_rename, "regenerate_translation_links", lambda _ctx: None)
    monkeypatch.setattr(deck_headers, "regenerate_headers", lambda _ctx: None)
    assert slide_rename.rename_slide_id(project, "k7f", "abcde") == {"k7f-EN-A": "abcde-EN-A"}
    assert deck.read_text(encoding="utf-8") == "\\slide{abcde-EN-A}\n\\slide{k7fx-EN-B}\n"
    slide_rename.delete_slide_id(project, "abcde-EN-A")
    assert [p.name for p in project.slides_dir.glob("*.tex")] == ["k7fx-EN-B-current.tex"]
    for wrong, reserved in (("ab", False), ("abcdefg", False), ("1abc", True)):
        with pytest.raises(ValueError, match="characters"):
            slide_rename.rename_slide_id(project, "k7fx", wrong, reserved=reserved)


@pytest.mark.parametrize("slide_id", ["k7f", "k7fx", "k7fxyz"])
def test_footer_progress_and_ai_tools_read_every_length(slide_id):
    footer = partial_compile._FOOTER_RE.search(f"(slide id: {slide_id} | v1.0.0EN | instructor deck)  12")
    assert footer.groups() == (slide_id, "12")
    assert compile_progress._SLIDE_OPEN_RE.search(f"(../slides/{slide_id}-EN-A-current.tex")
    assert slide_tools._BARE_ID.match(slide_id) and not slide_tools._BARE_ID.match(f"{slide_id}-EN-A")
