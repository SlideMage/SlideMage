# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The words on a rendered page and where each is in the slide's source (page_words, PreviewPage.words): the source's
candidate words, the alignment, the raster child's read of a PDF, and a real LuaLaTeX page."""
from __future__ import annotations

import shutil

import pymupdf
import pytest

from slidemage import page_words, preview_raster_client
from slidemage.plugin_api import PageWord


def raw(*texts):
    return tuple((10.0 * k, 0.0, 10.0 * k + 8, 10.0, text) for k, text in enumerate(texts))


def spans(text, words):
    return [text[w.source[0]:w.source[1]] if w.source else None for w in words]


def test_the_source_s_words_leave_out_commands_environments_and_comments():
    text = "\\begin{itemize}\n\t\\item First \\textbf{bold} point, flat. % revenue\n\\end{itemize}\n"
    assert [text[start:end] for _, start, end in page_words.source_words(text)] == \
        ["First", "bold", "point", "flat"]
    assert page_words.normalized("ﬁrst-Class,") == "firstclass" and page_words.normalized("it’s") == "its"
    assert page_words.normalized("|") == ""


def test_each_page_word_gets_its_own_occurrence_and_the_rest_none():
    text = "The revenue rises.\n\\item With revenue again, the revenue~grows.\n"
    words = page_words.match(raw("Title", "The", "revenue", "rises.", "With", "revenue", "again,", "the", "revenue",
                                 "grows.", "Slide", "1"), text)
    assert spans(text, words) == [None, "The", "revenue", "rises", "With", "revenue", "again", "the", "revenue",
                                  "grows", None, None]
    starts = [w.source[0] for w in words if w.text == "revenue"]
    assert starts == [text.index("revenue"), text.index("revenue", 10), text.rindex("revenue")]
    assert words[1] == PageWord("The", (10.0, 0.0, 18.0, 10.0), (0, 3))


def test_a_hyphenated_word_and_text_without_a_source_get_no_range():
    text = "Some internationalization here.\n"
    words = page_words.match(raw("Some", "interna-", "tionalization", "here."), text)
    assert spans(text, words) == ["Some", None, None, "here"]
    assert all(w.source is None for w in page_words.match(raw("Some", "here."), None))


def test_word_at_finds_the_box_under_a_point():
    words = page_words.match(raw("a", "b"), "a b")
    assert page_words.word_at(words, 12, 5).text == "b"
    assert page_words.word_at(words, 9, 5) is None and page_words.word_at(words, 12, 11) is None


def test_the_raster_child_reads_every_page_s_size_and_words_in_content_order(tmp_path):
    pdf = tmp_path / "words.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=320, height=180)
        page.insert_text((30, 100), "second line")
        page.insert_text((30, 40), "first")             # written later, higher up: content order, not position
        doc.new_page(width=200, height=100).insert_text((10, 20), "two")
        doc.save(pdf)
    (size, words, _), (size2, words2, _) = preview_raster_client.page_layout(pdf)
    assert size == (320.0, 180.0) and size2 == (200.0, 100.0)
    assert [w[4] for w in words] == ["second", "line", "first"] and [w[4] for w in words2] == ["two"]
    x0, y0, x1, y1, _ = words[2]
    assert x0 == pytest.approx(30, abs=1) and y0 < 40 < y1


@pytest.mark.skipif(shutil.which("latexmk") is None or shutil.which("lualatex") is None,
                    reason="needs a TeX installation")
@pytest.mark.usefixtures("same_tex_configuration")
def test_a_real_slide_s_words_are_found_in_its_source(tmp_path):
    from conftest import EXAMPLE_PROJECT
    from slidemage import preview_target, project

    root = tmp_path / "example"
    shutil.copytree(EXAMPLE_PROJECT.root, root, ignore=project._ignore_template_build_output)
    ctx = project.ProjectContext.at(root)
    path = ctx.slides_dir / "zz9-EN-Words-current.tex"
    text = ("\\setSlideVersion{1-0-0}\n\\begin{standardframe}{Words here}\n"
            "\tThe revenue rises while the costs stay flat. % a comment with revenue\n"
            "\t\\begin{itemize}\n\t\t\\item First \\textbf{bold} point with revenue~again\n\t\\end{itemize}\n"
            "\t\\begin{columns}\n\t\t\\begin{column}{0.45\\textwidth}\n\t\t\tLeft revenue\n\t\t\\end{column}\n"
            "\t\t\\begin{column}{0.45\\textwidth}\n\t\t\tRight costs\n\t\t\\end{column}\n\t\\end{columns}\n"
            "\\end{standardframe}\n")
    path.write_text(text, encoding="utf-8")
    pdf = preview_target.render_text(preview_target.for_path(ctx, path), text, "instructor", "EN", log=lambda _: None)
    (_, found, _), = preview_raster_client.page_layout(pdf)
    words = page_words.match(found, text)
    on_slide = [(w.text, text[:w.source[0]].count("\n") + 1, text[w.source[0]:w.source[1]])
                for w in words if w.source is not None]
    assert on_slide == [("Words", 2, "Words"), ("here", 2, "here"), ("The", 3, "The"), ("revenue", 3, "revenue"),
                        ("rises", 3, "rises"), ("while", 3, "while"), ("the", 3, "the"), ("costs", 3, "costs"),
                        ("stay", 3, "stay"), ("flat.", 3, "flat"), ("First", 5, "First"), ("bold", 5, "bold"),
                        ("point", 5, "point"), ("with", 5, "with"), ("revenue", 5, "revenue"), ("again", 5, "again"),
                        ("Left", 9, "Left"), ("revenue", 9, "revenue"), ("Right", 12, "Right"),
                        ("costs", 12, "costs")]
    assert all(w.source is None for w in words if w.box[1] > 240)      # the footer is not in the slide's text
    revenue = next(w for w in words if w.text == "revenue")
    assert page_words.word_at(words, (revenue.box[0] + revenue.box[2]) / 2, (revenue.box[1] + revenue.box[3]) / 2) \
        is revenue
