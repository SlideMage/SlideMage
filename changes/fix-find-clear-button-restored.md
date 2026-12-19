kind: fixed
reason: direct request: the "x" in the slide list's find box was missing after switching back to a tab with a search

Coming back to a deck put its Find text into the box with the box's signals blocked, and Qt shows and hides the clear button
by `textChanged`: the "x" stayed away until the text was edited. `SlideList._restore_find` (`slide_list.py`) disconnects only
the filter. Test: `test_side_panels_gui.py`.

NEW: The "x" that clears the slide search is there again when you switch back to a tab with a search.
- Switching back to a deck with a search term in the slide list shows the "x" right away, not only after you edit the term.
