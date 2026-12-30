kind: fixed
reason: direct request: one dialog for several decks, versions and chapters, and per-chapter PDFs of every version

"Choose what to compile…" (`compile_actions.choose_and_compile`, `choose_compile.ChooseCompileSheet`) replaces "Multiple
views…", "After course, one PDF per chapter…" and "Multiple decks…" (`multi_compile.py` is gone). At the left the decks, with
the current one ticked; at the right, for the deck selected there, each version (instructor, during course, after course,
presenter) as the whole deck, one PDF per chapter, or both, and the transcripts. Each version has its own chapters
(`ChapterPicker`), all ticked when its box is ticked; unticking the last one unticks the box. "Use these versions for all
ticked decks" copies the versions, not the chapters. What was chosen for a deck is remembered in the project (the
`all_views_selection` setting, now for every deck), with the titles of the chapters left out, so that a new chapter starts
ticked; a deck with nothing remembered starts with its
instructor PDF.

`compiler.build_jobs` takes "chapters:<view>" and "chapters:presenter", and `chapters` to restrict them; `order_jobs` puts the
per-chapter PDFs after the whole decks, version by version; `deck_pdfs` finds them; `compile_passes.job_kind` counts a
presenter chapter apart from the whole presenter PDF. Ticks in lists look like the other checkboxes (`kit_qss.py`): unticked
ones could hardly be seen in dark mode. Tests in `tests/test_choose_compile.py` and `tests/test_job_order.py`.

NEW: "Choose what to compile…" makes any mix of decks, versions and chapters in one run.
- It replaces "Multiple views…", "After course, one PDF per chapter…" and "Multiple decks…" in the Compile menu.
- One PDF per chapter now works for every version, the presenter PDF included, and each version can have its own chapters.
- Your choice is remembered for each deck, down to the chapters.
- Checkboxes in lists are easier to see in dark mode.
