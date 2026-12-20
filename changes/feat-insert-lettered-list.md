kind: fixed
reason: direct request: a lettered list in the Insert menu

Insert → Lists has "Lettered list, a) b) c)", which inserts the framework's `SMAlphaItemize` (`latex_edit.INSERT_LIST_COMMANDS`).
The environment counts as a list in `LIST_ENVIRONMENTS`: selected lines become items, and Enter after a typed
`\begin{SMAlphaItemize}` starts the first one. Test: `test_latex_edit.py`.

NEW: Insert lists lettered a), b), c).
- Insert → Lists in the Source view has a lettered list; each selected line becomes an item.
