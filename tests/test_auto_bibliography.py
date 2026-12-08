# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""\\SMUseBibliography added for a compile when the deck cites and its preamble loads no bibliography."""
from __future__ import annotations

from slidemage import auto_bibliography, compiler, deck_scan, slide_preview
from slidemage.project import ProjectContext

LINE = auto_bibliography.LINE
DOC = ("\\documentclass{beamer}\n\\input{SlideMage_template_slidemage}\n"
       "\\begin{document}\n\\section{One}\n\\slide{aaa-EN-One}\n\\section{Two}\n\\slide{bbb-EN-Two}\n"
       "\\end{document}\n")


def _deck(tmp_path, text=DOC, one="Text\n", two="More text\n"):
    (tmp_path / "decks").mkdir(exist_ok=True)
    slides = tmp_path / "slides"
    slides.mkdir(exist_ok=True)
    (slides / "aaa-EN-One-current.tex").write_text(one)
    (slides / "bbb-EN-Two-current.tex").write_text(two)
    path = tmp_path / "decks" / "course.tex"
    path.write_text(text)
    return next(d for d in deck_scan.scan_dir(path.parent, False) if d.path == path)


def _wrapper(tmp_path, deck, chapter=None):
    return compiler.wrapper_text(ProjectContext.at(tmp_path), compiler.CompileJob(deck, "instructor", chapter))


def test_the_citation_commands_are_found_outside_comments_and_verbatim():
    for command in ("\\cite{a}", "\\textcite{a}", "\\parencite[p.~3]{a}", "\\footcite{a}", "\\fullcite{a}",
                    "\\fullcitenodoi{a}", "\\parenciteplusjournal{a}", "\\textciteplusjournal{a}", "\\Textcite{a}",
                    "\\autocite{a}", "\\citeauthor{a}", "\\nocite{*}", "\\footnote{\\fullcite{a}}",
                    "\\printbibliography"):
        assert auto_bibliography.cites(f"Before {command} after"), command
    for text in ("% \\cite{a}", "\\begin{verbatim}\n\\cite{a}\n\\end{verbatim}", "\\verb|\\cite{a}|",
                 "\\SMCitationFormat", "\\hypersetup{citecolor=black}", "plain text cites nothing"):
        assert not auto_bibliography.cites(text), text


def test_a_preamble_with_a_bibliography_of_its_own_gets_nothing():
    for setup in ("\\SMUseBibliography", "\\SMUseBibliography[other.bib]", "\\usepackage{biblatex}",
                  "\\usepackage[style=apa, backend=biber]{biblatex}", "\\usepackage{natbib}",
                  "\\addbibresource{x.bib}"):
        preamble = f"\\documentclass{{beamer}}\n{setup}\n\\begin{{document}}"
        assert auto_bibliography.ensure(preamble, ["\\cite{a}"]) == preamble, setup
    commented = "\\documentclass{beamer}\n% \\SMUseBibliography\n\\begin{document}"
    assert LINE in auto_bibliography.ensure(commented, ["\\cite{a}"])


def test_the_line_goes_right_before_begin_document():
    preamble = "\\documentclass{beamer}\n\\input{SlideMage_template_slidemage}\n\\begin{document}"
    added = auto_bibliography.ensure(preamble, ["\\textcite{a}"])
    assert added == ("\\documentclass{beamer}\n\\input{SlideMage_template_slidemage}\n" + LINE + "\\begin{document}")
    assert auto_bibliography.ensure(preamble, ["no citation"]) == preamble
    assert auto_bibliography.with_line("\\documentclass{beamer}") == "\\documentclass{beamer}\n" + LINE
    # Guarded in TeX: nothing happens when biblatex is loaded already.
    assert "\\ifdefined\\addbibresource\\else\\SMUseBibliography\\fi" in LINE


def test_a_deck_that_cites_nothing_compiles_as_it_is(tmp_path):
    deck = _deck(tmp_path)
    wrapper = _wrapper(tmp_path, deck)
    assert "SMUseBibliography" not in wrapper and "\\slide{bbb-EN-Two}" in wrapper


def test_a_citation_in_a_slide_file_adds_the_line_without_touching_the_deck(tmp_path):
    deck = _deck(tmp_path, two="As \\textcite{palan2026} show.\n")
    wrapper = _wrapper(tmp_path, deck)
    assert LINE in wrapper
    assert wrapper.index("\\input{SlideMage_template_slidemage}") < wrapper.index(LINE) < wrapper.index(
        "\\begin{document}")
    assert "\\slide{aaa-EN-One}" in wrapper and "\\slide{bbb-EN-Two}" in wrapper
    assert deck.path.read_text() == DOC


def test_a_citation_in_the_deck_body_adds_the_line(tmp_path):
    deck = _deck(tmp_path, DOC.replace("\\section{Two}", "\\section{Two \\cite{x}}"))
    assert LINE in _wrapper(tmp_path, deck)
    commented = _deck(tmp_path, DOC.replace("\\section{Two}", "\\section{Two} % \\cite{x}"))
    assert "SMUseBibliography" not in _wrapper(tmp_path, commented)


def test_a_chapter_compile_adds_the_line_too(tmp_path):
    deck = _deck(tmp_path, two="\\parencite{x}\n")
    wrapper = _wrapper(tmp_path, deck, chapter=deck.chapters[1])
    assert LINE in wrapper and "\\slide{bbb-EN-Two}" in wrapper and "\\slide{aaa-EN-One}" not in wrapper


def test_a_deck_with_its_own_bibliography_is_left_alone(tmp_path):
    text = DOC.replace("\\begin{document}", "\\SMUseBibliography\n\\begin{document}")
    deck = _deck(tmp_path, text, one="\\cite{x}\n")
    wrapper = _wrapper(tmp_path, deck)
    assert LINE not in wrapper and wrapper.count("SMUseBibliography") == 1


def test_a_slide_preview_with_the_deck_preamble_adds_the_line(tmp_path, monkeypatch):
    deck = _deck(tmp_path, one="\\footcite{x}\n")
    ctx = ProjectContext.at(tmp_path)
    wrappers = []
    monkeypatch.setattr(slide_preview, "compile_and_extract",
                        lambda ctx, text, *args, **kwargs: wrappers.append(text) or tmp_path / "out.pdf")
    monkeypatch.setattr(slide_preview, "language_lines", lambda *args, **kwargs: "")
    slide_preview.render_slide_to_pdf(ctx, "slide", "aaa-EN-One", preamble_text=deck.preamble_text)
    slide_preview.render_slide_to_pdf(ctx, "slide", "bbb-EN-Two", preamble_text=deck.preamble_text)
    slide_preview.render_slide_text_to_pdf(ctx, "bbb-EN-Two", "\\textcite{x}", preamble_text=deck.preamble_text)
    slide_preview.render_slide_texts_to_pdf(ctx, [("bbb-EN-Two", "Plain", None, None, None, False, False)],
                                            "instructor", "en", deck.preamble_text)
    assert [LINE in text for text in wrappers] == [True, False, True, False]
