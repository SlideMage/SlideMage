kind: fixed
reason: found in a real compile: an archived deck with \SMUseBibliography printed its citations as keys

\SMUseBibliography looks for its .bib file in the deck's folder and one above, but from `decks/archive/` the project's
file is two above, so latexmk skipped biber unless the project's `.latexmkrc` leads biber to the root (BIBINPUTS). `archive.archive_deck` now writes `\SMUseBibliography[../SlideMage.bib]`
(and `../` before a file the deck names itself), `archive.unarchive_deck` restores the call byte for byte; comments and
definitions of the command are left alone (`auto_bibliography.one_level_down`, `one_level_up`). For decks archived
earlier, and for the line a compile adds to a deck that has none, `compiler.wrapper_text` and
`partial_compile.wrapper_text` correct the compile's own copy when the file is found only one level higher
(`auto_bibliography.found_from`); `archive.lock_deck` writes the same correction into the deck. `latex_export` finds and
copies the file of a call with an argument and points the exported deck at it. The framework is unchanged. Tests:
`test_archived_versions.py` (with real compiles under `SLIDEMAGE_TEX_TESTS`), `test_latex_export.py`.

NEW: Archived decks find their bibliography in every project.
- In some projects, citations in an archived deck were printed as their keys. They are formatted references now. This also works for decks you archived earlier: just compile them again.
- Export LaTeX now includes the bibliography of an archived deck.
