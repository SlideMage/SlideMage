kind: new
reason: direct request: open or close every section of the slide list with one click

`slide_list.py` has a row with the buttons "Expand all" and "Hide all" above the tree; both call the new
`SlideTree.set_all_collapsed`, which sets the same `collapsed` titles a click on a heading does, so the state is kept
per deck. They are disabled while Find or "Not reviewed" filters the list, which keeps every section open.
Test: `test_slide_list_gui.py`.

NEW: Open or close all sections of the slide list at once.
- "Expand all" and "Hide all" above the slide list unfold every section, or reduce them all to their headings.
