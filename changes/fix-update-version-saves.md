kind: fixed
reason: direct request: Update Version right after typing said "Save your edits before revising"

`CenterColumn.require_clean` asked `is_dirty` (for displays) and so refused during the 1.5 s before the autosave. It now
asks `unsaved`, which writes the edits first, with AutoSave off too, and refuses only what cannot be written. `revise`
captures its inputs again when one of them (a deck that uses the slide) had to be written. Edits made while
its dialog was open are not written: it asks to reopen the revision (`_require_unedited`). Tests:
test_slide_versions_gui.py.

NEW: Update Version works right after typing.
- Updating, reverting or restoring a slide's version saves your latest edits first instead of asking you to save them. You only see a message when the edits cannot be saved, for example because the file was changed elsewhere.
