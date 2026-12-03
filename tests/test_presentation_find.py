# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Find in a presented PDF: the text index, its normalising, the grouping by slide (docs/plans/presenter-find.md)."""
from __future__ import annotations

import threading

import pymupdf
import pytest

from presentation_fixtures import HEIGHT, SLIDE_WIDTH
from slidemage.presentation.find_index import Cancelled, build_index, normalise
from slidemage.presentation.frame_map import FrameMap


def make_text_pdf(path, pages, two_up=True, toc=None):
    """`pages`: one (slide lines, notes lines) per page; each line is written under the one before. `toc`: the
    outline, [level, title, 1-based page] entries."""
    doc = pymupdf.open()
    for slide_lines, note_lines in pages:
        page = doc.new_page(width=SLIDE_WIDTH * (2 if two_up else 1), height=HEIGHT)
        for row, line in enumerate(slide_lines):
            page.insert_text((20, 30 + 20 * row), line, fontsize=14)
        if two_up:
            for row, line in enumerate(note_lines):
                page.insert_text((SLIDE_WIDTH + 20, 30 + 20 * row), line, fontsize=12)
    if toc:
        doc.set_toc(toc)
    doc.save(str(path))
    doc.close()
    return path


def index_of(tmp_path, pages, frames=None, two_up=True, toc=None):
    return build_index(make_text_pdf(tmp_path / "t.pdf", pages, two_up, toc), frames, two_up, pause=0)


def test_hits_carry_the_slide_title_and_its_section_from_the_outline(tmp_path):
    pages = [(["(slide id: 1jh )", "The talk", "budget"], []), (["Intro", "budget one"], []),
             (["Intro", "budget one", "more"], []), (["Results", "budget two"], []), (["Close", "budget"], [])]
    toc = [[1, "Opening", 2], [2, "A subsection", 3], [1, "Findings", 4]]
    index = index_of(tmp_path, pages, FrameMap(((0, 0), (1, 2), (3, 3), (4, 4))), toc=toc)
    hits = index.search("budget")
    assert [(hit.slide, hit.title, hit.section) for hit in hits] == [
        (1, "The talk", ""), (2, "Intro", "Opening"), (3, "Results", "Findings"), (4, "Close", "Findings")]


def test_without_an_outline_there_are_no_sections(tmp_path):
    index = index_of(tmp_path, [(["Only", "x y"], [])])
    assert [(hit.title, hit.section) for hit in index.search("x y")] == [("Only", "")]


def test_normalise_ignores_case_accents_ligatures_and_spacing():
    assert normalise("  Übersicht  der\tRésumés ") == "ubersicht der resumes"
    assert normalise("ﬁnal STRASSE") == "final strasse"
    assert normalise("Straße") == "strasse"


def test_search_ignores_case_and_accents_in_the_pdf(tmp_path):
    index = index_of(tmp_path, [(["Übersicht"], []), (["Le Résumé"], []), (["nothing"], [])])
    assert [hit.slide for hit in index.search("ubersicht")] == [1]
    assert [hit.slide for hit in index.search("RESUME")] == [2]
    assert index.search("absent") == []


def test_short_queries_find_nothing(tmp_path):
    index = index_of(tmp_path, [(["a b c"], [])])
    assert index.search("") == [] and index.search(" a ") == []


def test_a_phrase_across_two_lines_and_a_hyphenated_word_are_found(tmp_path):
    index = index_of(tmp_path, [(["the market", "maker"], []), (["an exam-", "ple here"], [])])
    assert [hit.slide for hit in index.search("market maker")] == [1]
    assert [hit.slide for hit in index.search("example")] == [2]
    hit = index.search("market maker")[0]
    assert len(hit.boxes) == 2            # one box per line


def test_reveal_steps_of_a_slide_give_one_hit_on_the_first_step_that_shows_it(tmp_path):
    pages = [(["Title"], []), (["Title", "first point"], []), (["Title", "first point", "second point"], []),
             (["Other slide"], [])]
    index = index_of(tmp_path, pages, FrameMap(((0, 2), (3, 3))))
    [title] = index.search("title")
    assert (title.slide, title.page, title.step, title.steps) == (1, 0, 1, 3)
    [second] = index.search("second point")
    assert (second.slide, second.page, second.step) == (1, 2, 3)
    assert [hit.slide for hit in index.search("slide")] == [2]


def test_without_frame_data_every_page_is_a_slide(tmp_path):
    index = index_of(tmp_path, [(["Same"], []), (["Same"], [])])
    assert [(hit.slide, hit.page, hit.steps) for hit in index.search("same")] == [(1, 0, 1), (2, 1, 1)]
    # frame data that does not fit the PDF is not used
    index = index_of(tmp_path, [(["Same"], []), (["Same"], [])], FrameMap(((0, 0), (1, 4))))
    assert len(index.search("same")) == 2


def test_notes_are_searched_unless_switched_off_and_a_slide_match_comes_first(tmp_path):
    index = index_of(tmp_path, [(["Intro"], ["remember the budget"]), (["Budget"], ["budget again"])])
    hits = index.search("budget")
    assert [(hit.slide, hit.in_notes) for hit in hits] == [(1, True), (2, False)]
    assert hits[0].boxes == ()
    assert [hit.slide for hit in index.search("budget", notes=False)] == [2]
    assert index.has_notes


def test_a_plain_pdf_has_no_notes(tmp_path):
    index = index_of(tmp_path, [(["Only a slide"], [])], two_up=False)
    assert not index.has_notes
    assert [hit.in_notes for hit in index.search("slide")] == [False]


def test_boxes_lie_on_the_slide_and_context_surrounds_the_match(tmp_path):
    index = index_of(tmp_path, [(["Some words before the target and after it"], ["target in notes"])])
    [hit] = index.search("TARGET", notes=False)
    assert hit.count == 1
    [(x0, y0, x1, y1)] = hit.boxes
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    assert x1 < 0.9                       # inside the slide half's width, measured in slide fractions
    assert hit.context == ("Some words before the ", "target", " and after it")


def test_every_match_on_the_page_is_counted_and_boxed(tmp_path):
    index = index_of(tmp_path, [(["cost and cost", "cost"], [])])
    [hit] = index.search("cost")
    assert hit.count == 3 and len(hit.boxes) == 3


def test_building_reports_progress_and_can_be_cancelled(tmp_path):
    path = make_text_pdf(tmp_path / "p.pdf", [(["a"], [])] * 3)
    seen = []
    build_index(path, None, True, report=seen.append, pause=0)
    assert seen == [(1, 3), (2, 3), (3, 3)]
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        build_index(path, None, True, cancel=cancel)


def test_hurry_stops_the_pauses(tmp_path, monkeypatch):
    import slidemage.presentation.find_index as find_index
    slept = []
    monkeypatch.setattr(find_index.time, "sleep", slept.append)
    path = make_text_pdf(tmp_path / "h.pdf", [(["a"], [])] * 3)
    hurry = threading.Event()

    def report(progress):
        if progress[0] == 1:
            hurry.set()
    build_index(path, None, True, hurry=hurry, report=report, pause=0.5)
    assert slept == []                     # told to hurry during the first page: no pause at all
    build_index(path, None, True, pause=0.5)
    assert len(slept) == 3
