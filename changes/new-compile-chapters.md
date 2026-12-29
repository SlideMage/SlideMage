kind: fixed
reason: direct request: per-chapter PDFs under "Multiple views…", and a choice of chapters wherever they are compiled

"Multiple views…" (`compile_actions.compile_all_views`) offers "After course, one PDF per chapter" for a deck with chapters
("One PDF per chapter" where the deck has no versions). It is not ticked at first, and is remembered per deck like the
others. Ticking it shows the chapters (`chapter_picker.ChapterPicker`), all ticked every time. The Compile menu's own
entry (`compile_actions.compile_chapters`, now "After course, one PDF per chapter…") asks with the same list
(`ChapterSheet`); a deck with one chapter compiles at once. Compile is disabled while no chapter is ticked. "Multiple
decks…" still makes every chapter. Tests in `tests/test_workspace_window.py`.

NEW: Choose which chapters to compile when making one PDF per chapter.
- "After course, one PDF per chapter…" in the Compile menu now asks which chapters to compile; all are ticked at first.
- "Multiple views…" also offers the after-course version as one PDF per chapter, with the same choice of chapters.
