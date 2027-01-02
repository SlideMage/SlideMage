kind: fixed
reason: direct request: one new entry in SlideMage.bib made 7354 of 9808 previews render again

biber reads the whole .bib file for every slide of a deck with a bibliography, so each render's manifest held the file's
hash. It now holds the cited keys and the hash of their entries (`render_key.KIND_BIBLIOGRAPHY`, new module
`bib_evidence.py`), those the sources of its pictures and drawings cite included, with what these refer to (crossref, xdata, ...) and the @string definitions. The whole file still counts
for a slide that prints a bibliography or cites everything, for a file with unmatched braces and for a failed render. For
renders stored before, the store keeps the content of the .bib file a scan found them current with (table
`bibliographies`), so they are compared by their cited entries as well. Tests: test_render_key.py.

NEW: Adding a reference to SlideMage.bib no longer renders nearly every preview again.
- After a change to SlideMage.bib, only the slides that cite the changed or added entries are rendered again. All other previews stay up to date.
