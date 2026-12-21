kind: new
reason: direct request: a window to look at a slide's versions and autosaved states, step 4 of the slide versions revamp

New `ui/workspace/versions_dialog.py`: the "Versions" button right of "Save as new" (`version_bar.VersionBar.list_requested`)
and the command `slide:versions` open a window that is not modal, with the slide as it is now, its saved versions and its
autosaved states (`slide_history.states`). The chosen text is rendered through the Preview's own `RenderService` in the
view and language of the top bar. "Compare with now" opens `CompareRendered`, whose sides can now be named. Going back to
a saved version is `center.revise("restore")`; going back to a state is the new `center.go_back_to`, one undo step in the
Source view that keeps the deck and translation headers and first puts the present text into the history. Tests:
`test_versions_dialog_gui.py`, `test_version_bar_gui.py`.

NEW: A Versions window shows a slide's saved versions and autosaved states.
- The Versions button above the Preview lists the slide's saved versions and its autosaved states, and shows each as it looks.
- You can compare one with the slide as it is now, and go back to it. The present text is kept first, and Ctrl+Z works after going back to an autosaved state.
