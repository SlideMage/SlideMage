# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The house citation format (v5.32.0, 2026-10-07; moved into its own framework
file in v10.14.0): the citation format an institution template can offer
without carrying the text itself.

FULL_TEXT is the historical block of LaTeX (comments, then the two
renewcommands) that a template carried literally before v10.14.0, and that
every course deck used to copy before that -- compat_bibliography.py still
needs it in full to recognize an old-style deck copy or an old-style
template, and to build one for a new template that has no citation format
yet (that case gets BLOCK instead, see below). It is the content of
latex/SlideMage_citation_default.tex now (minus that file's SPDX header).

BLOCK is what a template says since v10.14.0 instead of carrying FULL_TEXT:
the one line that inputs the framework's shared file. compat_bibliography.py
inserts it into a template that is gaining the house format for the first time,
and its optional "shorten" change offers to replace an old template's FULL_TEXT
copy with it. tests/test_bibliography_template.py checks the shipped template
and the default file against this module."""
from __future__ import annotations

# The historical block as it stood inside a template file: comments, then the
# two renewcommands (## is # inside a macro body). Kept for detection; see the
# module docstring.
FULL_TEXT = r"""% Bibliography (SlideMage v5.32.0, 2026-10-07, direct instruction): the house
% citation format lives here, in the template, instead of being copied into
% every deck. A deck just calls \SMUseBibliography after \input{} of this file;
% it can redefine \SMBiblatexOptions / \SMBibliographyStyle before that call for a
% format of its own. (## below is # inside a macro body.)
% uniquename=init below silences a real (harmless) warning: biblatex's
% default uniquename=full tries to disambiguate same-surname authors by
% adding as much of their given name as needed, which conflicts with
% giveninits=true (which forces initials-only everywhere) -- biblatex
% auto-downgrades to uniquename=init on its own either way, this just does
% that up front instead of warning about it on every compile. Not needed
% for correctness (our own custom drivers below don't use the
% uniqueness-disambiguation machinery this controls at all), only for quiet.
\renewcommand{\SMBiblatexOptions}{style=authoryear, backend=biber, giveninits=true, uniquename=init, uniquelist=false, maxcitenames=3, mincitenames=1, maxbibnames=3, minbibnames=1}
\renewcommand{\SMBibliographyStyle}{%
% House citation format (not a stock biblatex style), built from scratch via
% custom bibliography drivers rather than tweaking authoryear's: every author
% as "Family, Initials." (not just the first), comma-separated with no "and"
% before the last one, "et al." only past three authors (maxcitenames=3/
% maxbibnames=3 above -- \fullcite goes through the bibliography-list code
% path, not the citation one, hence setting both; uniquelist=false because
% authoryear's own uniquelist would otherwise lengthen the truncated list to
% "Berk, Smith, et al." whenever another entry shares the first author and
% year -- with it off it is always "Berk et al.", told apart by 2019a/2019b),
% year unparenthesized,
% title in quotes (not italic), then a type-specific tail: edition+publisher
% for books, journal/volume(number)/pages/DOI for articles. Example targets:
%   Berk, J., DeMarzo, P., 2019. ``Corporate Finance'', 5th global, Pearson.
%   Fama, E., French, K. R., 1970. ``Efficient Market Theory'', Journal of
%   Finance 57(3), 115-120, https://doi.org/2929191992393.
\DeclareNameAlias{author}{family-given}
\renewcommand*{\multinamedelim}{\addcomma\space}
\renewcommand*{\finalnamedelim}{\addcomma\space}
% In-parenthesis citation mode (2026-07-27, direct instruction on IA2's
% slide he9: "(Clayson, 2005)" rather than \textcite's own "Clayson
% (2005)"); added here too, since this deck's bibliography block is kept
% in sync with decks/t-Uni-IA2-2026w.tex's and decks/#workdeck.tex's.
% \parencite already supplies the parentheses; biblatex's authoryear
% style separates name from year with a plain space, so this turns that
% separator into a comma. Deliberately the *default*-context declaration
% only: biblatex.def declares its own [textcite] and [bib,biblist]
% context variants of this same delimiter, so no \textcite call and no
% \fullcite/bibliography output anywhere changes. Verified directly
% rather than assumed from reading the style files (throwaway test deck,
% \textcite and \parencite rendered side by side with and without this
% line: \textcite output identical either way, only \parencite gained
% the comma).
\DeclareDelimFormat{nameyeardelim}{\addcomma\space}
% Plain (non-italic) title text: biblatex's inherited "standard" style
% italicizes the title field by default (\mkbibemph), which we don't want
% here since the title is already set off by quotes below. Overridden again
% specifically for @article, since the entrytype-specific format takes
% priority over the generic one above and would otherwise still auto-wrap
% article titles in its own curly quotes, doubling up with the
% \textquotedblright below (rock1986 in SlideMage.bib is the first @article
% entry exercising this branch).
\DeclareFieldFormat{title}{##1}
\DeclareFieldFormat[article]{title}{##1}
\DeclareFieldFormat[inbook,incollection,inproceedings,patent,thesis,unpublished]{title}{##1}
\DeclareFieldFormat{booktitle}{##1}
% Drop the automatic "pp." prefix biblatex adds to page ranges by default --
% needed by rock1986 (SlideMage.bib), the first @article entry.
\DeclareFieldFormat{pages}{##1}
% biblatex's own built-in isbn field format prepends a lowercase "isbn:"
% label of its own (confirmed directly on svv/IA2: rendered as
% "ISBN isbn: 978-...", doubling up with the book driver's own literal
% "ISBN" text below) -- stripped to the raw value only, same pattern as
% pages above.
\DeclareFieldFormat{isbn}{##1}
% Punctuation below is all *immediate* (\addcomma, \addperiod, ...), not
% biblatex's deferred \setunit{...} mechanism: \setunit only flushes its
% pending punctuation from inside the next \print... macro call, so a bare
% \textquotedblleft/\textquotedblright (typographic quotes around the title, not
% \mkbibquote's language-sensitive curly one) sitting right after a \setunit
% prints *before* that deferred punctuation flushes -- e.g. "2023" then
% the quote, and only then the still-pending period, giving `2023". not
% `2023. -- immediate commands sidestep that entirely since every field used
% here is either always present (author/year/title/publisher) or already
% explicitly guarded by \iffieldundef (edition, doi/url, number).
% Every driver ends the same way: the DOI, if there is one, comes last, after a comma, linked to doi.org. A URL
% stands in for a missing DOI. SMnames: the authors; without authors the editors, marked "(ed.)" / "(eds.)".
\providecommand*{\SMfinaldot}{\addperiod}
\newbibmacro*{SMend}{%
	\iffieldundef{doi}{}{\addcomma\space\href{https://doi.org/\thefield{doi}}{https://doi.org/\thefield{doi}}}%
	\SMfinaldot}
\newbibmacro*{SMurl}{%
	\iffieldundef{doi}{\iffieldundef{url}{}{\addcomma\space\href{\thefield{url}}{\thefield{url}}}}{}}
\newbibmacro*{SMnames}{%
	\ifnameundef{author}
		{\ifnameundef{editor}{}{\printnames[family-given]{editor}\addspace
			\mkbibparens{\ifnumgreater{\value{editor}}{1}{\bibstring{editors}}{\bibstring{editor}}}\addcomma\space}}
		{\printnames{author}\addcomma\space}}
\DeclareBibliographyDriver{book}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	\iffieldundef{edition}{}{\printfield{edition}\addcomma\space}%
	\printlist{publisher}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\iffieldundef{isbn}{}{\addcomma\space ISBN\space\printfield{isbn}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{article}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	\printfield{journaltitle}\space
	\printfield{volume}%
	\iffieldundef{number}{}{(\printfield{number})}%
	\iffieldundef{pages}{}{\addcomma\space\printfield{pages}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{incollection}{%
	\printnames{author}\addcomma\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	in\addcolon\space
	\ifnameundef{editor}{}{\printnames[family-given]{editor}\addcomma\space}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{booktitle}\textquotedblright
	\iffieldundef{edition}{}{\addcomma\space\printfield{edition}}%
	\iflistundef{publisher}{}{\addcomma\space\printlist{publisher}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\iffieldundef{pages}{}{\addcomma\space\printfield{pages}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{inproceedings}{%
	\printnames{author}\addcomma\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	in\addcolon\space
	\ifnameundef{editor}{}{\printnames[family-given]{editor}\addcomma\space}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{booktitle}\textquotedblright
	\iffieldundef{edition}{}{\addcomma\space\printfield{edition}}%
	\iflistundef{publisher}{}{\addcomma\space\printlist{publisher}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\iffieldundef{pages}{}{\addcomma\space\printfield{pages}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
% A part of a book: after "in:" the book's author, else its editor, else the part's own author.
\DeclareBibliographyDriver{inbook}{%
	\printnames{author}\addcomma\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	in\addcolon\space
	\ifnameundef{bookauthor}
		{\ifnameundef{editor}{\printnames[family-given]{author}}{\printnames[family-given]{editor}}}
		{\printnames[family-given]{bookauthor}}\addcomma\space
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{booktitle}\textquotedblright
	\iffieldundef{edition}{}{\addcomma\space\printfield{edition}}%
	\iflistundef{publisher}{}{\addcomma\space\printlist{publisher}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\iffieldundef{pages}{}{\addcomma\space\printfield{pages}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{thesis}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright
	\addcomma\space
	\iffieldundef{type}{Thesis}{\iffieldequalstr{type}{phdthesis}{Doctoral thesis}{\printfield{type}}}%
	\iflistundef{institution}{}{\addcomma\space\printlist{institution}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{unpublished}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright
	\iffieldundef{howpublished}{}{\addcomma\space\printfield{howpublished}}%
	\iffieldundef{note}{}{\addcomma\space\printfield{note}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{collection}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright
	\iffieldundef{edition}{}{\addcomma\space\printfield{edition}}%
	\iflistundef{publisher}{}{\addcomma\space\printlist{publisher}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{proceedings}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright
	\iflistundef{organization}{}{\addcomma\space\printlist{organization}}%
	\iflistundef{publisher}{}{\addcomma\space\printlist{publisher}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{manual}{%
	\ifboolexpr{test {\ifnameundef{author}} and test {\ifnameundef{editor}}}
		{\iflistundef{organization}{}{\printlist{organization}\addcomma\space}}
		{\usebibmacro{SMnames}}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright
	\iffieldundef{edition}{}{\addcomma\space\printfield{edition}}%
	\ifboolexpr{test {\ifnameundef{author}} and test {\ifnameundef{editor}}}{}
		{\iflistundef{organization}{}{\addcomma\space\printlist{organization}}}%
	\iflistundef{publisher}{}{\addcomma\space\printlist{publisher}}%
	\iflistundef{location}{}{\addcomma\space\printlist{location}}%
	\iffieldundef{howpublished}{}{\addcomma\space\printfield{howpublished}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
\DeclareBibliographyDriver{misc}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright
	\iffieldundef{howpublished}{}{\addcomma\space\printfield{howpublished}}%
	\iflistundef{organization}{}{\addcomma\space\printlist{organization}}%
	\iffieldundef{url}{}{\addcomma\space\href{\thefield{url}}{\thefield{url}}}%
	\iffieldundef{note}{}{\addcomma\space\printfield{note}}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
% For an online/web resource (a Flickr photo, a web page, ...) that isn't a
% journal article or book -- CONVERSION_NOTES.md's "Plain-text citations"
% workflow rule is scoped to article/book specifically because neither of
% those two drivers fits a working paper (see that rule's own "not a
% working paper" carve-out); an online source is the same kind of gap, so
% it gets its own driver rather than being force-fit into @article (no
% journal/volume/pages) or left as a plain-text citation. Field usage:
% `organization` for the hosting site/platform (e.g. "Flickr"), `note` for
% anything after the URL that doesn't have its own dedicated field --
% access date and license both, as one string, since biblatex's own date
% type needs YYYY-MM-DD input and every other date-like field in this
% deck's own two other drivers above is already a plain string, not a
% real biblatex date, for the same reason. Example target:
%   Yamashita, J., 2016. ``The Big Short'', Flickr,
%   https://www.flickr.com/photos/bon_appetit/24901189243,
%   accessed: 07.07.2026, CC BY SA 2.0.
\DeclareBibliographyDriver{online}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	\iflistundef{organization}{}{\printlist{organization}\addcomma\space}%
	\iffieldundef{url}{}{\href{\thefield{url}}{\thefield{url}}}%
	\iffieldundef{note}{}{\addcomma\space\printfield{note}}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
% For a working paper/technical report -- the gap the "online" driver's own
% comment above already flags ("neither of those two drivers fits a working
% paper"); filled in rather than left as plain text once one actually turned
% up (slides/y7q-Metallgesellschaft-Literature-current.tex's own Shetty/
% Manley citation, 2026-07-13). `institution`/`type` (e.g. "Iona College"/
% "working paper") print plain, unitalicized, after the title -- distinct
% from the "book"/"article" drivers' own dedicated field sets, since a
% working paper has neither a publisher nor a journal/volume/pages. Example
% target: Shetty, A., Manley, J., 2005. ``Metallgesellschaft's Hedging
% Debacle.'' Iona College working paper.
%
% `\iflistundef`, not `\iffieldundef` (2026-07-23, found while adding new
% @report entries for slides/kuz-Shareholder-Pressure-current.tex/
% slides/aya-Behavioral-Effects-Sustainable-Investing-current.tex):
% `institution` is a biblatex *list* field (confirmed directly -- the
% resolved .bbl stores it as `\list{institution}{1}{...}`, not
% `\field{institution}{...}`), and `\iffieldundef` never recognizes a list
% field as defined regardless of its actual content, so this branch always
% took the empty case -- silently dropping the institution from *every*
% @report citation in this deck, including the very `shetty2005`/"Iona
% College" example this comment names as the target, which had never
% actually been rendering that way. Confirmed directly with an isolated
% minimal biblatex document (no beamer/gotham involved) reproducing the
% drop with `\iffieldundef` and fixing it with `\iflistundef`, both against
% the exact same two real .bib entries. `\printfield{institution}` also
% switched to `\printlist{institution}` to match (a plain `\printfield` on
% a list field is undefined behavior even when the `\if...undef` guard
% around it is fixed).
\DeclareBibliographyDriver{report}{%
	\usebibmacro{SMnames}%
	\printfield{year}\printfield{extradate}\addperiod\space
	\textquotedblleft\printfield{title}\textquotedblright\addcomma\space
	\iflistundef{institution}{}{\printlist{institution}\space}%
	\iffieldundef{type}{}{\printfield{type}}%
	\usebibmacro{SMurl}%
	\usebibmacro{SMend}%
	\newunit
	\finentry}
% The remaining entry types take the nearest format above.
\DeclareBibliographyAlias{booklet}{manual}
\DeclareBibliographyAlias{mvbook}{book}
\DeclareBibliographyAlias{bookinbook}{inbook}
\DeclareBibliographyAlias{suppbook}{inbook}
\DeclareBibliographyAlias{mvcollection}{collection}
\DeclareBibliographyAlias{reference}{collection}
\DeclareBibliographyAlias{mvreference}{collection}
\DeclareBibliographyAlias{suppcollection}{incollection}
\DeclareBibliographyAlias{inreference}{incollection}
\DeclareBibliographyAlias{mvproceedings}{proceedings}
\DeclareBibliographyAlias{periodical}{misc}
\DeclareBibliographyAlias{suppperiodical}{article}
\DeclareBibliographyAlias{patent}{misc}
\DeclareBibliographyAlias{dataset}{misc}
\DeclareBibliographyAlias{software}{misc}
}
"""

# What a template says since v10.14.0 instead of carrying FULL_TEXT: an
# \input of the framework's shared file (latex/SlideMage_bibliography_default.tex, a loader of SlideMage_citation_default.tex since v0.13.0).
BLOCK = "\\input{SlideMage_bibliography_default}\n"
