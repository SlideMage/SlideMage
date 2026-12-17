# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The citation format is the template's job (v5.32.0): a deck calls
SMUseBibliography; the institution templates define SMBiblatexOptions and
SMBibliographyStyle, either on their own or (since v10.14.0) by saying
\\input{SlideMage_bibliography_default} -- the house format's own framework
file, which carries exactly bibliography_house.FULL_TEXT."""
from pathlib import Path

from slidemage import bibliography_house

ROOT = Path(__file__).resolve().parents[1]
BS = chr(92)


def cs(name: str) -> str:
    return BS + name


def read(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def test_framework_defines_the_command_with_stock_defaults():
    base = read("latex", "SlideMage_base.tex")
    for name in ("SMUseBibliography", "SMBiblatexOptions", "SMBibliographyStyle"):
        assert cs("newcommand{" + cs(name) + "}") in base
    assert "style=authoryear, backend=biber}" in base


def test_manual_deck_uses_the_template_not_its_own_copy():
    deck = read("example", "decks", "slidemage-manual.tex")
    assert cs("SMUseBibliography") in deck
    assert "DeclareBibliographyDriver" not in deck
    assert cs("usepackage[style=authoryear") not in deck


def test_the_slidemage_template_needs_no_line_for_the_house_format():
    # since v0.13.0 the base loads the catalog's SMCitationFormat (default: the house format)
    text = read("latex", "SlideMage_template_slidemage.tex")
    assert cs("input{SlideMage_bibliography_default}") not in text and cs("input{SlideMage_citation") not in text
    assert "DeclareBibliographyDriver" not in text
    assert cs("renewcommand{") + cs("SMBibliographyStyle}") not in text


def test_the_default_bibliography_file_has_the_spdx_header_and_the_stock_house_format():
    text = read("latex", "SlideMage_citation_default.tex").replace("\r\n", "\n")
    lines = text.split("\n")
    assert lines[0] == "% SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß"
    assert lines[1] == "% SPDX-License-Identifier: LPPL-1.3c+"
    assert bibliography_house.FULL_TEXT in text
    for name in ("SMBiblatexOptions", "SMBibliographyStyle"):
        assert cs("renewcommand{" + cs(name) + "}") in text
    for entrytype in ("book", "article", "incollection", "inproceedings", "inbook", "thesis", "unpublished",
                      "collection", "proceedings", "manual", "misc", "online", "report"):
        assert cs("DeclareBibliographyDriver{" + entrytype + "}") in text


def test_the_default_format_adds_the_no_doi_and_journal_citation_commands():
    text = (Path(__file__).resolve().parents[1] / "latex" / "SlideMage_citation_default.tex").read_text(encoding="utf-8")
    assert "\\NewDocumentCommand{\\fullcitenodoi}" in text
    for name in ("parenciteplusjournal", "textciteplusjournal"):
        assert "\\DeclareCiteCommand{\\" + name + "}" in text


def test_every_house_driver_prints_the_ab_letter_after_the_year():
    # two works by the same authors in one year are told apart as 2025a / 2025b, as in the citations in the text
    year = cs("printfield{year}")
    for text in (read("latex", "SlideMage_citation_default.tex"), bibliography_house.FULL_TEXT):
        assert text.count(year) == 13 == text.count(year + cs("printfield{extradate}"))


def test_the_house_format_never_tells_authors_apart_by_initials():
    # "Chen, Roll, Ross (1986)", not "S. Ross", when the deck also cites another Ross (user, 2026-12-17)
    for text in (read("latex", "SlideMage_citation_default.tex"), bibliography_house.FULL_TEXT):
        options = next(line for line in text.splitlines() if line.startswith(cs("renewcommand{" + cs("SMBiblatexOptions"))))
        assert "uniquename=false" in options
