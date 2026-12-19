kind: fixed
reason: direct request: removing an empty section still asked about its slides, and emptying a section did not offer to remove it

`RemoveSectionSheet` (`ui/dialogs/remove_section.py`) has no "with its slides" option for a section without slides; the
deck's only section goes unasked then. `SlideList._remove` and the block menu's "Remove from deck" ask
(`ask_remove_emptied`) whether the sections that lose their last slide go too: `deck_editor.remove_slide_calls` and
`remove_block` take those markers out in the same write, so one Undo restores both. Tests: `test_slide_list_gui.py`,
`test_block_rows_gui.py`.

NEW: Removing sections asks only what matters, and an emptied section can go along with its last slide.
- Removing a section without slides no longer asks about slides, only whether to remove this section or all sections.
- When you remove the last slide of a section, SlideMage asks whether to remove the section as well.
