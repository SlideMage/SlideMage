kind: fixed
reason: direct request: pressing Enter in the Find box of the .bib tab did not search

Enter did search, but a file opens with its header comment folded, and `LatexPlainTextEdit.find_text` selected a match in
those hidden lines: nothing scrolled, nothing was highlighted, and "Not found" did not show. The header of a SlideMage.bib
names example keys and fields, so this was often the first match. `find_text` now unfolds the header when the match is in
it; the new signal `header_fold_changed` keeps the label of the fold button right. The find bar is shared, so slides, deck
sources and themes get the fix too. Tests: test_find_replace_gui.py.

NEW: Pressing Enter in the Find box of the .bib tab shows the match also when it is in the folded header comment.
- When you search in SlideMage.bib, a slide or a deck's source and the next match is in the folded comment at the top of the file, that comment now opens and the match is highlighted. Before, nothing seemed to happen.
