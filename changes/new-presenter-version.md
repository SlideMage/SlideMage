kind: fixed
reason: direct request: make Presenter a proper deck version, in "View as" and everywhere else a version is chosen

The presenter version can be looked at like the other three. `deck_editor.VIEWS` stays the three versions a deck decides
about; `SHOWN_VIEWS` adds "presenter", `content_view()` maps it to the instructor's slides and steps, and `shown_views(deck)`
says what a deck offers (a deck without `\deckversionoverride`: Instructor and Presenter). "View as" (Ctrl+4), the slide
list, the Preview, the reveal bar, the visibility panel, the AI tools' `view` and the plugins' `deck_slides` take it.

`preview_target` renders the view with beamer's second screen (`slide_preview._presenter_mode_line`), also in batches
(`batch_render`); the pages are stored at twice the width. The background sweep prepares it for the open deck and for a deck
last looked at in it (`BackgroundRenderer.versions_for`), after the other versions. `compiler.job_for_view` is the deck job
of a view; `build_jobs(deck, "all")` includes the presenter PDF. A "Theme per view" entry for it is optional and falls back
to the instructor's (`view_themes`). A new view color, `view_presenter`, in the kit. A presenter PDF
that would take the instructor's own file name (`\deckoutputfolder[instructor]{.../X.pdf}`) becomes `X-presenter.pdf`
(`resolve_output_location`). Drawing tools are off on a presenter page. "View as" follows the open deck when its text gains or
loses the versions (`WorkspaceState.versions_changed`). Tests in `tests/test_presenter_view.py`.

NEW: Presenter is now a version like the others: your slides with the speaker notes beside them.
- Choose Presenter under "View as" (or press Ctrl+4) to see each slide next to its notes page in the Preview.
- It always has the same slides and steps as Instructor, so there is nothing to set up in your decks.
- Its previews are prepared in the background for the deck you have open, and "All decks" now makes the presenter PDFs too.
- A presenter PDF no longer overwrites an instructor PDF that has its own file name; it gets "-presenter" added.
- It can have a theme of its own (Deck settings, Theme per view); without one it looks like Instructor.
