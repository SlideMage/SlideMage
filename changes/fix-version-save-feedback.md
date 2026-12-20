kind: fixed
reason: direct request: no needless question on Overwrite, and a sign that a version was saved

`ask_overwrite` (`ui/dialogs/slide_usage_dialog.py`) opens its dialog only when a call is pinned to the version that is
replaced or the slide has a translation; several decks that follow the current slide no longer ask. The Preview's version
buttons (`version_bar.VersionBar.show_saved`) show a green tick and the saved version on the button for two seconds after
Overwrite, Patch, Minor or Major; `CenterColumn._revision_done` calls it once the files are written. Tests:
`test_version_bar_gui.py`, `test_slide_versions_gui.py`.

NEW: The version buttons above the preview show when a version is saved.
- After Overwrite, Patch, Minor or Major, the button shows a green tick and the saved version for a moment.
- Overwriting a version that no deck is pinned to no longer asks for confirmation.
