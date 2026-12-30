kind: fixed
reason: found while planning per-chapter PDFs for every version: one chapter could replace the whole deck's PDF

Where a deck names a PDF file for one version (`\deckoutputfolder[after-course]{.../Handout.pdf}`), a per-chapter job got
that same name, so a run of a single chapter replaced the whole deck's PDF; with several chapters in a run all of them, and
the whole deck's PDF, fell back to their default names. `compiler.resolve_output_location` now adds the chapter to the
name (`Handout-02-Risk.pdf`). Tests in `tests/test_review_compiler.py`.

NEW: PDFs of single chapters no longer replace the PDF of the whole deck.
- If a deck names the PDF file of a version, its chapters now get that name plus the chapter, for example "Handout-02-Risk.pdf".
