kind: new
reason: direct request: autosave should keep a history of a slide's earlier texts, step 3 of the slide versions revamp

New `slide_history.py`. The backup a save writes to `slides/.backups/<file>/` now carries the computer's name after the
time, so that two computers sharing a folder never write the same one. While someone types in a slide, the Source view
adds one at most once a minute (`SourceFile._state_due`), and not the same text twice in a row; decks and .bib files keep
one per editing session. Saving a version leaves an empty `.version` mark there (`center.revise`), and
`slide_history.prune`, run in the background at startup, deletes the states a version saved at least 40 days ago covers
(`autosave_history_days`, 0: never). States of edits without a version stay, and so do backups made before this and the
history of slides whose file is gone. A renamed slide takes its history along (`slide_edit.apply`). Tests:
`test_slide_history.py`, `test_source_view_gui.py`, `test_slide_versions_gui.py`, `test_settings_gui.py`.

NEW: SlideMage keeps a history of a slide's earlier texts while you edit.
- While you edit a slide, SlideMage keeps its earlier texts, one a minute at most.
- They are deleted 40 days after you save the edits as a version. You can change the number of days in Settings, General, or keep them for good. States of edits that are not a version yet always stay.
