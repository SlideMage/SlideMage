kind: new
reason: direct request: a window to work with archived decks

Deck > Archived decks… opens `ArchivedDecksSheet` (new `ui/dialogs/archived_decks.py`) instead of a menu of names
(`menus.build_deck_menu` and `topbar.open_deck_menu` lose their `archived` argument). Its facts come from the new
`archived_decks.py`: the archive date from the deck's version list, else estimated from the commit that added the file to
`decks/archive/` (one `git log` for all decks) or from the file date, the slides with the version each call loads, and
`deck_snapshot.find_snapshots`. A chip per tag of the decks (`archived_decks.tags_in_use`) filters the list; all are on at first. Git, snapshots and slide titles are read off the GUI thread.
`deck_actions.show_archived_decks` runs what was chosen through the existing unarchive and snapshot functions and shows
the window again after an unarchived deck or a canceled sheet. Tests: `test_archived_decks.py`,
`test_archived_decks_gui.py`.

NEW: Deck > Archived decks… is now a window that shows what each archived deck holds.
- For each archived deck you see when it was archived, its slides with their versions, and its snapshots. For decks archived earlier, the date is an estimate and marked as one.
- Buttons above the list show or hide the decks of a tag, such as your course decks.
- You can open or unarchive a deck there, or create a snapshot of it.
