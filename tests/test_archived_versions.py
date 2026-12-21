# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""An archived deck keeps its slide versions (version_list.py, archive.py), and the versions it keeps do not change."""
import os
import shutil
from datetime import date

import pytest

from slidemage import (archive, compile_selftest, compiler, deck_editor, deck_language, deck_scan, preview_target, project, slide_edit,
                       slide_usage, slide_versioning, unused_content, version_list)
from slidemage.project import MARKER, ProjectContext

DAY = date(2026, 12, 21)
DECK = r"""\documentclass{beamer}
\makeatletter\def\input@path{{../}}\makeatother
\graphicspath{{../}}
\input{SlideMage_base}
\begin{document}
\section{One}
\slide{aaa-EN-Plain}
\slidestep{bbb-EN-Edited}[instructor]{2}
\slideversion{ccc-EN-Pinned}{1-0-0}
\slideblock{shared}
\end{document}
"""


def slide(title, version=None, partner=""):
    marker = f"\\setSlideVersion{{{version}}}\n" if version else ""
    return f"{partner}{marker}\\begin{{frame}}{{{title}}}\nText\n\\end{{frame}}\n"


@pytest.fixture
def ctx(tmp_path):
    root = tmp_path / "project"
    for folder in ("slides", "decks/archive", "blocks", ".slidemage"):
        (root / folder).mkdir(parents=True)
    (root / MARKER).parent.mkdir(exist_ok=True)
    (root / MARKER).write_text("{}", encoding="utf-8")
    files = {
        "aaa-EN-Plain-current": slide("Plain", partner="%% DE translation: ddd\n"),
        "ddd-DE-Einfach-current": slide("Einfach", "2-0-0", partner="%% Translation of: aaa\n"),
        "bbb-EN-Edited-current": slide("Edited now", "1-1-0+"),
        "bbb-EN-Edited-v1-1-0": slide("Edited before", "1-1-0"),
        "ccc-EN-Pinned-current": slide("Pinned now", "1-0-1"),
        "ccc-EN-Pinned-v1-0-0": slide("Pinned before"),
        "eee-EN-InBlock-current": slide("In a block", "1-2-0"),
        "fff-EN-Unused-current": slide("Unused"),
    }
    for name, text in files.items():
        (root / "slides" / f"{name}.tex").write_text(text, encoding="utf-8", newline="")
    (root / "blocks" / "shared.tex").write_text("\\slidefinal{eee-EN-InBlock}\n", encoding="utf-8", newline="")
    (root / "decks" / "talk.tex").write_text(DECK, encoding="utf-8", newline="")
    return ProjectContext.at(root)


def deck(ctx, name="talk", archived=False):
    return deck_scan.read_deck((ctx.archive_dir if archived else ctx.decks_dir) / f"{name}.tex", archived)


def archived(ctx):
    archive.archive_deck(ctx, deck(ctx), DAY)
    return deck(ctx, archived=True)


KEPT = {"aaa-EN-Plain": "1-0-0", "ddd-DE-Einfach": "2-0-0", "bbb-EN-Edited": "1-1-0", "eee-EN-InBlock": "1-2-0"}


def test_the_list_reads_back_what_it_wrote():
    text = version_list.write(DECK, KEPT, DAY)
    assert version_list.read(text) == KEPT and version_list.archived_on(text) == DAY
    assert text.index("% SlideMage: archived") < text.index("\\begin{document}")
    assert version_list.write(text, KEPT, DAY) == text                      # written once, not twice
    assert version_list.write(text, {}) == DECK
    assert version_list.read(DECK) == {} and not version_list.has_list(DECK)


def test_the_list_keeps_windows_line_endings_and_finds_a_shared_line():
    text = version_list.write(DECK.replace("\n", "\r\n"), KEPT, DAY)
    assert "\n" not in text.replace("\r\n", "") and version_list.read(text) == KEPT
    text = version_list.write("\\documentclass{a}\\begin{document}\n\\end{document}\n", KEPT)
    assert version_list.read(text) == KEPT and "current" not in text.split("\\begin{document}")[1]
    with pytest.raises(ValueError):
        version_list.write("no document", KEPT)


def test_a_commented_entry_does_not_count():
    line = "\\declare@file@substitution{slides/a-EN-b-current.tex}{slides/a-EN-b-v1-0-0.tex}\n"
    assert version_list.read(line) == {"a-EN-b": "1-0-0"}
    assert version_list.read("% " + line) == {}


def test_archiving_keeps_actual_saved_versions(ctx):
    before = {p.name: p.read_bytes() for p in ctx.slides_dir.glob("*.tex")}
    found = archive.slide_versions(ctx, deck(ctx))
    assert found.edited == ("bbb-EN-Edited",) and not found.unsaved
    old = archived(ctx)
    assert version_list.read(old.text) == KEPT and version_list.archived_on(old.text) == DAY
    assert not (ctx.decks_dir / "talk.tex").exists()
    assert "{{../../}}" in old.text and "\\slidestep{bbb-EN-Edited}[instructor]{2}" in old.text
    # The slides without a file of their version got one; no other file changed.
    new = {p.name for p in ctx.slides_dir.glob("*.tex")} - before.keys()
    assert new == {"aaa-EN-Plain-v1-0-0.tex", "ddd-DE-Einfach-v2-0-0.tex", "eee-EN-InBlock-v1-2-0.tex"}
    assert all((ctx.slides_dir / name).read_bytes() == raw for name, raw in before.items())


def test_every_call_loads_the_kept_file(ctx):
    old = archived(ctx)
    assert [c.source_filename for c in deck_language.active_calls(old)] == [
        "aaa-EN-Plain-v1-0-0.tex", "bbb-EN-Edited-v1-1-0.tex", "ccc-EN-Pinned-v1-0-0.tex", "eee-EN-InBlock-v1-2-0.tex"]
    german = [slot.call for slot in deck_language.deck_slots(ctx, old, "DE")]
    assert german[0].source_filename == "ddd-DE-Einfach-v2-0-0.tex"
    target = preview_target.for_call(ctx, old, deck_language.active_calls(old)[1], 2)
    assert target.source_path.name == "bbb-EN-Edited-v1-1-0.tex" and target.version is None
    assert slide_versioning.saved_version_lines(ctx, old, "EN") == []       # nothing left for the compile to replace


def test_edits_without_a_saved_version_stop_archiving(ctx):
    (ctx.slides_dir / "bbb-EN-Edited-v1-1-0.tex").unlink()
    assert archive.slide_versions(ctx, deck(ctx)).unsaved == ("bbb-EN-Edited",)
    with pytest.raises(ValueError, match="save a version first of bbb-EN-Edited"):
        archived(ctx)
    assert (ctx.decks_dir / "talk.tex").is_file() and not (ctx.slides_dir / "aaa-EN-Plain-v1-0-0.tex").exists()


def test_a_deck_with_unknown_path_lines_stays_where_it_is(ctx):
    path = ctx.decks_dir / "talk.tex"
    path.write_text(DECK.replace("\\graphicspath{{../}}\n", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="Nothing was changed"):
        archived(ctx)
    assert path.is_file() and not (ctx.slides_dir / "aaa-EN-Plain-v1-0-0.tex").exists()


@pytest.mark.parametrize("bib", [False, True])
def test_unarchiving_restores_the_deck(ctx, bib):
    path = ctx.decks_dir / "talk.tex"
    line = r"\IfFileExists{SlideMage.bib}{\addbibresource{SlideMage.bib}}{\addbibresource{../SlideMage.bib}}"
    text = DECK.replace("\\begin{doc", "\\usepackage{biblatex}\n" + line + "\n\\begin{doc") if bib else DECK
    path.write_text(text, encoding="utf-8", newline="")
    old = archived(ctx)
    assert (r"\addbibresource{../../SlideMage.bib}" in old.text) is bib
    archive.unarchive_deck(ctx, old, latest=KEPT, linked=["shared"])
    assert path.read_text(encoding="utf-8") == text and not old.path.exists()


def test_unarchiving_keeps_the_slides_left_as_archived(ctx):
    old = archived(ctx)
    slides = {s.id_slug: s for s in archive.kept_slides(ctx, old)}
    assert list(slides) == ["aaa-EN-Plain", "bbb-EN-Edited", "eee-EN-InBlock", "ddd-DE-Einfach"]
    assert slides["bbb-EN-Edited"].edited and slides["bbb-EN-Edited"].latest == "1-1-0"
    current = ctx.slides_dir / "aaa-EN-Plain-current.tex"         # changed outside SlideMage: no "+"
    current.write_text(slide("Plain, changed"), encoding="utf-8")
    assert archive.kept_slides(ctx, old)[0].edited and not slides["aaa-EN-Plain"].edited
    archive.unarchive_deck(ctx, old, latest=["aaa-EN-Plain", "ddd-DE-Einfach"])
    active = deck(ctx)
    assert version_list.read(active.text) == {"bbb-EN-Edited": "1-1-0", "eee-EN-InBlock": "1-2-0"}
    assert version_list.archived_on(active.text) is None
    # Archived again, the kept versions stay.
    assert version_list.read(archived(ctx).text) == KEPT


def test_unarchiving_never_overwrites_a_deck(ctx):
    old = archived(ctx)
    (ctx.decks_dir / "talk.tex").write_text("mine", encoding="utf-8")
    with pytest.raises(FileExistsError):
        archive.unarchive_deck(ctx, old)
    assert old.path.is_file() and (ctx.decks_dir / "talk.tex").read_text(encoding="utf-8") == "mine"


def test_a_version_an_archived_deck_uses_cannot_be_overwritten(ctx):
    current = ctx.slides_dir / "bbb-EN-Edited-current.tex"
    cap = slide_versioning.capture(ctx, "overwrite", (current,))
    assert slide_versioning.overwrite_edits(cap, current)                    # the deck is still active
    archived(ctx)
    cap = slide_versioning.capture(ctx, "overwrite", (current,))
    assert "archived deck talk" in cap.archived_reason(current)
    for attempt in (lambda: slide_versioning.overwrite_edits(cap, current),
                    lambda: slide_versioning.batch_edits(cap, (current,), "overwrite")):
        with pytest.raises(ValueError, match="as a new version"):
            attempt()
    assert slide_versioning.patch_edits(cap, current, "patch", {})
    assert slide_usage.archived_versions([deck(ctx, archived=True)])["ccc-EN-Pinned-v1-0-0.tex"] == ["talk"]   # a pinned call


def test_the_save_dialog_leaves_archived_decks_out(ctx):
    current = ctx.slides_dir / "bbb-EN-Edited-current.tex"
    (ctx.decks_dir / "other.tex").write_text(DECK, encoding="utf-8")
    archived(ctx)
    cap = slide_versioning.capture(ctx, "patch", (current,))
    assert [u.deck.name for u in cap.usages] == ["other"]
    assert not slide_usage.needs_dialog(cap.usages, cap.translations)


def test_a_kept_slide_of_an_active_deck_can_follow_again(ctx):
    archive.unarchive_deck(ctx, archived(ctx))
    active = deck(ctx)
    calls = [c for c in deck_language.active_calls(active) if c.id == "bbb"]
    slide_usage.set_pin(active.path, active.text, calls, None)
    assert "bbb-EN-Edited" not in version_list.read(deck(ctx).text)
    assert version_list.read(deck(ctx).text)["aaa-EN-Plain"] == "1-0-0"


def test_kept_versions_count_as_used(ctx):
    old = archived(ctx)
    used = unused_content.slide_filenames_in(ctx, old.text)
    assert {"aaa-EN-Plain-v1-0-0.tex", "ddd-DE-Einfach-v2-0-0.tex", "bbb-EN-Edited-v1-1-0.tex"} <= used


def test_renaming_and_removing_a_slide_change_the_list(ctx):
    text = archived(ctx).text
    renamed, _ = deck_editor.rewrite_call_references(text, {"aaa-EN-Plain": "aaa-EN-New"})
    assert version_list.read(renamed)["aaa-EN-New"] == "1-0-0" and "aaa-EN-Plain" not in renamed
    german, count = deck_editor.rewrite_call_references(text, {"ddd-DE-Einfach": "ddd-DE-Neu"})
    assert count == 0 and version_list.read(german)["ddd-DE-Neu"] == "2-0-0"      # listed only as a translation
    removed, _ = deck_editor.remove_call_references(text, "aaa-EN-Plain")
    assert "aaa-EN-Plain" not in removed and version_list.archived_on(removed) == DAY


def test_deleting_a_slide_takes_it_off_the_list(ctx):
    old = archived(ctx)
    before, after = slide_edit.plan_delete(ctx, "ddd-DE-Einfach").texts[old.path]
    assert before == old.text and version_list.read(after).keys() == KEPT.keys() - {"ddd-DE-Einfach"}


def test_decks_archived_earlier_are_locked_at_todays_versions(ctx):
    old = ctx.archive_dir / "old.tex"
    old.write_text(DECK.replace("{{../}}", "{{../../}}"), encoding="utf-8", newline="")
    decks = deck_scan.scan_decks(ctx)
    assert [d.name for d in archive.unlocked_decks(decks)] == ["old"]
    archive.lock_deck(ctx, deck(ctx, "old", True))
    locked = deck(ctx, "old", True)
    assert version_list.read(locked.text) == KEPT and version_list.archived_on(locked.text) is None
    assert archive.unlocked_decks([locked]) == []


CALL = "\\SMUseBibliography"


@pytest.mark.parametrize("line, moved", [
    (CALL, CALL + "[../SlideMage.bib]"),
    (CALL + "% the project's", CALL + "[../SlideMage.bib]% the project's"),
    (CALL + "[SlideMage.bib]", CALL + " [../SlideMage.bib]"),
    (CALL + "  [SlideMage.bib]", CALL + "   [../SlideMage.bib]"),
    (CALL + "% own\n  [SlideMage.bib]", CALL + " % own\n  [../SlideMage.bib]"),
    (CALL + "[../SlideMage.bib]", CALL + "[../../SlideMage.bib]"),
    (CALL + "[other.bib]", CALL + "[../other.bib]"),
    (CALL + " [refs/other.bib]", CALL + " [../refs/other.bib]"),
    (CALL + "[{other.bib}]", CALL + "[{../other.bib}]"),
    (CALL + "[\\jobname.bib]", CALL + "[../\\jobname.bib]"),
    (CALL + "[C:/refs/other.bib]", None),
    ("% " + CALL, None),
    ("% " + CALL + "[other.bib]", None),
    ("\\iffalse " + CALL + "\\fi", None),
    ("\\providecommand{" + CALL + "}{}", None),
    ("\\ifdefined" + CALL + "\\else\\fi", None),
    (CALL + "Mine", None),
    ("% " + CALL + "\n" + CALL, "% " + CALL + "\n" + CALL + "[../SlideMage.bib]"),
])
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_the_bibliography_call_moves_along_and_back(ctx, line, moved, eol):
    path = ctx.decks_dir / "talk.tex"
    raw = DECK.replace("\\begin{document}", line + "\n\\begin{document}").replace("\n", eol).encode()
    path.write_bytes(raw)
    old = archived(ctx)
    expected = "\\input{SlideMage_base}\n" if line == CALL else ""
    assert (expected + (moved or line) + "\n% SlideMage: archived").replace("\n", eol).encode() in old.path.read_bytes()
    archive.unarchive_deck(ctx, old, latest=KEPT, linked=["shared"])
    assert path.read_bytes() == raw


def compiled(ctx, name="old"):
    return compiler.wrapper_text(ctx, compiler.CompileJob(deck(ctx, name, True), None, None))


def test_a_deck_archived_with_the_plain_call_finds_its_bibliography(ctx):
    (ctx.root / "SlideMage.bib").write_text("", encoding="utf-8")
    old = ctx.archive_dir / "old.tex"
    text = version_list.write(DECK.replace("{{../}}", "{{../../}}").replace(
        "\\begin{document}", CALL + "\n\\begin{document}"), KEPT, DAY)
    old.write_text(text, encoding="utf-8", newline="")
    assert CALL + "[../SlideMage.bib]" in compiled(ctx)                 # the compile's copy only
    assert old.read_text(encoding="utf-8") == text and archive.unlocked_decks([deck(ctx, "old", True)]) == []
    archive.unarchive_deck(ctx, deck(ctx, "old", True), latest=KEPT, linked=["shared"])
    assert CALL + "\n" in deck(ctx, "old").text


def test_a_compile_leaves_a_bibliography_it_finds_or_knows_nothing_about(ctx):
    for place, moved in ((ctx.archive_dir, False), (ctx.decks_dir, False), (ctx.root, True), (None, False)):
        if place is not None:
            (place / "other.bib").write_text("", encoding="utf-8")
        (ctx.archive_dir / "old.tex").write_text(
            DECK.replace("\\begin{document}", CALL + "[other.bib]\n\\begin{document}"), encoding="utf-8")
        assert (CALL + "[../other.bib]" in compiled(ctx)) is moved
        if place is not None:
            (place / "other.bib").unlink()


def test_the_line_a_compile_adds_finds_the_bibliography_of_an_archived_deck(ctx):
    (ctx.root / "SlideMage.bib").write_text("", encoding="utf-8")
    (ctx.decks_dir / "talk.tex").write_text(DECK.replace("\\section{One}", "\\textcite{key}"), encoding="utf-8")
    assert CALL + "[../" not in compiler.wrapper_text(ctx, compiler.CompileJob(deck(ctx), None, None))
    assert CALL not in archived(ctx).text
    assert "\\else" + CALL + "[../SlideMage.bib]\\fi" in compiled(ctx, "talk")


def test_locking_an_earlier_archived_deck_puts_its_call_right(ctx):
    (ctx.root / "SlideMage.bib").write_text("", encoding="utf-8")
    (ctx.archive_dir / "old.tex").write_text(DECK.replace("{{../}}", "{{../../}}").replace(
        "\\begin{document}", CALL + "\n\\begin{document}"), encoding="utf-8", newline="")
    archive.lock_deck(ctx, deck(ctx, "old", True))
    text = deck(ctx, "old", True).text
    assert CALL + "[../SlideMage.bib]" in text
    archive.lock_deck(ctx, deck(ctx, "old", True))
    assert deck(ctx, "old", True).text == text


@pytest.mark.skipif(not os.environ.get("SLIDEMAGE_TEX_TESTS") or not shutil.which("latexmk"),
                    reason="real LaTeX compile; set SLIDEMAGE_TEX_TESTS=1")
@pytest.mark.parametrize("how", ["archived", "archived earlier", "own file", "no call"])
def test_a_real_compile_of_an_archived_deck_prints_its_citation(tmp_path, how):
    import pymupdf

    root = tmp_path / "Real"
    project.init_project(root, copy_example=True)
    # A project whose .latexmkrc does not lead biber to the root (an older one does not on every drive): there latexmk
    # skips biber unless the deck's own path is right.
    for rc in (root / ".latexmkrc", root / "decks" / ".latexmkrc"):
        rc.write_text(rc.read_text(encoding="utf-8").replace("BIBINPUTS", "UNUSEDINPUTS"), encoding="utf-8")
    ctx = ProjectContext.at(root)
    text = compile_selftest.deck_text("slidemage", None)
    if how == "own file":
        (root / "SlideMage.bib").rename(root / "other.bib")
        text = text.replace(CALL, CALL + "[other.bib]")
    if how == "no call":
        text = text.replace(CALL + "\n", "")
    (ctx.decks_dir / "talk.tex").write_text(text, encoding="utf-8", newline="")
    old = archived(ctx)
    if how == "archived earlier":
        old.path.write_text(old.text.replace(CALL + "[../SlideMage.bib]", CALL), encoding="utf-8", newline="")
        old = deck(ctx, archived=True)
        assert CALL + "\n" in old.text
    log = []
    passed, reason, pdf = compile_selftest.compile_deck(ctx, old, log.append)
    assert passed, reason
    with pymupdf.open(pdf) as document:
        shown = " ".join(page.get_text() for page in document)
    print(shown)
    assert compile_selftest.CITATION_KEY not in shown and shown.count(compile_selftest.CITATION_AUTHOR) == 2
