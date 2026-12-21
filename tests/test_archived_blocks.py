# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""An archived deck holds the slides of its shared blocks (block_copies.py): a later change of a block passes it by."""
import pytest
from test_archived_versions import DECK, KEPT, archived, ctx, deck, slide      # noqa: F401 -- ctx is the fixture

from slidemage import archive, block_copies, deck_language, version_list
from slidemage.block_copies import BlockCopy


def ids(ctx, a_deck):      # noqa: F811
    return [c.id for c in deck_language.active_calls(a_deck)]


def test_a_changed_block_does_not_reach_an_archived_deck(ctx):      # noqa: F811
    old = archived(ctx)
    assert "\\slideblock" not in old.text and "\\slidefinal{eee-EN-InBlock}" in old.text
    (ctx.blocks_dir / "shared.tex").write_text("\\slide{fff-EN-Unused}\n\\slideversion{eee-EN-InBlock}{1-0-0}\n",
                                               encoding="utf-8")
    assert ids(ctx, deck(ctx, archived=True)) == ["aaa", "bbb", "ccc", "eee"]
    assert block_copies.copies(ctx, old.text) == [BlockCopy("shared", True, True)]
    (ctx.blocks_dir / "shared.tex").unlink()
    assert ids(ctx, deck(ctx, archived=True)) == ["aaa", "bbb", "ccc", "eee"]
    assert block_copies.copies(ctx, old.text) == [BlockCopy("shared", False, False)]


def test_a_block_kept_as_archived_stays_a_copy(ctx):      # noqa: F811
    archive.unarchive_deck(ctx, archived(ctx), latest=KEPT)
    text = deck(ctx).text
    assert "\\slidefinal{eee-EN-InBlock}" in text and "\\slideblock" not in text
    again = archived(ctx)                                    # archived again: still one copy, still linkable
    assert block_copies.copies(ctx, again.text) == [BlockCopy("shared", True, False)]
    archive.unarchive_deck(ctx, again, latest=KEPT, linked=["shared"])
    assert deck(ctx).text == DECK


def test_a_block_linked_again_shows_its_slides_of_today(ctx):      # noqa: F811
    old = archived(ctx)
    (ctx.blocks_dir / "shared.tex").write_text("\\slide{fff-EN-Unused}\n\\slide{bbb-EN-Edited}\n", encoding="utf-8")
    archive.unarchive_deck(ctx, old, linked=["shared"])
    active = deck(ctx)
    assert ids(ctx, active) == ["aaa", "bbb", "ccc", "fff", "bbb"]
    # Kept slides are kept in the block too; the new one follows, and the one that left is off the list.
    assert version_list.read(active.text).keys() == KEPT.keys() - {"eee-EN-InBlock"}


@pytest.mark.parametrize("line", [
    "\\slideblock{shared}", "  \\slideblock{shared}  ", "\\slideblock{shared}   % the topic", "\\slideblock{shared}\\slide{fff-EN-Unused}",
    "\\slideblock {shared}", "\\input{blocks/shared}", "\\input{blocks/shared.tex}", "\\slideblock{shared}\n\\slideblock{shared}"])
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("block", ["\\slide{eee-EN-InBlock}", "\\section{In it}\n\\slide{eee-EN-InBlock}\n\n",
                                   "\\slide{eee-EN-InBlock}\n\\endinput\nnotes", "\\section{Only a heading}\n"])
def test_the_call_comes_back_exactly(ctx, line, eol, block):      # noqa: F811
    text = DECK.replace("\\slideblock{shared}", line).replace("\n", eol)
    (ctx.blocks_dir / "shared.tex").write_text(block, encoding="utf-8", newline="")
    (ctx.decks_dir / "talk.tex").write_text(text, encoding="utf-8", newline="")
    before = ids(ctx, deck(ctx))
    old = archived(ctx)
    assert ids(ctx, old) == before and "endinput" not in old.text and "blocks/shared" not in deck_language.masked(old.text)
    assert eol == "\n" or "\n" not in old.path.read_bytes().decode().replace("\r\n", "")
    archive.unarchive_deck(ctx, old, latest=[*KEPT, "fff-EN-Unused"], linked=["shared"])
    assert (ctx.decks_dir / "talk.tex").read_bytes() == text.encode()


def test_commented_and_missing_blocks_are_left_alone(ctx):      # noqa: F811
    text = DECK.replace("\\slideblock{shared}", "% \\slideblock{shared}\n\\slideblock{nowhere}")
    (ctx.decks_dir / "talk.tex").write_text(text, encoding="utf-8", newline="")
    assert "% \\slideblock{shared}\n\\slideblock{nowhere}\n" in archived(ctx).text


def test_blocks_and_the_bibliography_call_come_back_together(ctx):      # noqa: F811
    text = DECK.replace("\\begin{document}", "\\SMUseBibliography\n\\begin{document}")
    (ctx.decks_dir / "talk.tex").write_text(text, encoding="utf-8", newline="")
    old = archived(ctx)
    assert "\\SMUseBibliography[../SlideMage.bib]" in old.text and "\\slideblock" not in old.text
    archive.unarchive_deck(ctx, old, latest=KEPT, linked=["shared"])
    assert deck(ctx).text == text
