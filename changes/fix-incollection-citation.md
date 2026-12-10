kind: fixed
reason: direct request: chapters and other types were printed in biblatex's own italic style, and "\fullcite{key}, 426" gave a full stop before the comma

latex/SlideMage_citation_default.tex (mirrored in bibliography_house.py and slide_preview.GENERIC_PREAMBLE) has a driver
for @incollection. The drivers end with \SMfinaldot; \fullcite and \fullcitenodoi print that full stop only when the
text goes on with something other than a full stop, comma, semicolon or colon.

The default format now has drivers or aliases for every entry type; a DOI is always last. The slide preview calls
\SMUseBibliography instead of keeping its own copy of the drivers.

NEW: Chapters, conference papers, theses and other sources are cited in the same plain style as books and articles.
- In the default citation format, a chapter reads: authors, "title", in: editors, year. "book", publisher, place, pages.
- A comma or full stop typed right after a full reference no longer follows the reference's own full stop.
- A DOI is always at the end of a reference, as a link.
- A book with editors but no authors names its editors, and an online source names its organization.
