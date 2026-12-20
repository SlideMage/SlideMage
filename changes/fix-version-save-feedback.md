kind: fixed
reason: direct request: no needless question on Overwrite, a sign that a version was saved, and a filter for slides without a new version

`ask_overwrite` (`ui/dialogs/slide_usage_dialog.py`) opens its dialog only when a call is pinned to the version that is
replaced or the slide has a translation; several decks that follow the current slide no longer ask. The Preview's version
buttons (`version_bar.VersionBar.show_saved`) show a green tick for two seconds after Overwrite, Patch, Minor or Major;
`CenterColumn._revision_done` calls it once the files are written.

The slide list (`slide_list.py`) has a second filter, "Not updated" (command `slides:not_updated`): slides whose version line
has the "+" of an edit (`deck_outline.SlideRow.not_updated`, the same slides as `slide_versioning.changed_slides`). The filter
and section buttons have the labels "Filter:" and "Sections:"; the column's least width is 240. Tests:
`test_version_bar_gui.py`, `test_slide_versions_gui.py`, `test_slide_list_gui.py`, `test_not_updated_filter_gui.py`.

NEW: See at a glance which slides still need a new version, and when a version is saved.
- "Not updated" above the slide list shows only the slides you edited since their last version.
- After Overwrite, Patch, Minor or Major, the button above the preview shows a green tick for a moment.
- Overwriting a version that no deck is pinned to no longer asks for confirmation.
