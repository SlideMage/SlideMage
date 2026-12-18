kind: fixed
reason: direct request: "Hide all" above the slide list sounded strange; PowerPoint says "Collapse All"

The button above the slide list that reduces every section to its heading is now labeled "Collapse all"
(`slide_list.py`, attribute `collapse_all`). Test: `test_slide_list_gui.py`.

NEW: "Hide all" above the slide list is now "Collapse all".
- The button next to "Expand all" is called "Collapse all", as in PowerPoint.
