kind: fixed
reason: direct request: a Fontsize menu between Color and Insert in the Source view

The Source view's format row (`source_view.py`) has a "Fontsize" menu between Color and Insert with LaTeX's size commands
(`latex_edit.FONT_SIZES`, \tiny to \Huge). A pick puts the selection in a group, {\small ...}, through the new
`latex_edit.wrap_size`; with no selection the cursor lands inside the group. Tests: `test_latex_edit.py`,
`test_source_view_gui.py`.

NEW: Set the font size of selected text from the source toolbar.
- The new Fontsize menu, between Color and Insert, sets the selected text in any size from \tiny to \Huge.
