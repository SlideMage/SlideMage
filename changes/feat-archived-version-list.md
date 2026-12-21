kind: new
reason: direct request: archived decks should keep the slide versions they had when they were archived

Archiving a deck writes a list of slide versions into its preamble (new `version_list.py`): one
`\declare@file@substitution` line per slide the deck calls, in every language of the project and through blocks, with
the actual version number, and the day it was archived. The calls stay as written, the framework is unchanged, and the
deck also compiles outside SlideMage. `archive.archive_deck` keeps saved versions only (a slide without a file of its
version gets one) and works everything out before the first write: a deck whose path lines SlideMage does not know is
now refused instead of moved half-done. `SlideCall.kept_version`/`loaded_version` carry the list to previews,
thumbnails, compiles, usage, exports and the unused-content scan; renaming and deleting a slide update the list.

The slides of a shared block (`\slideblock`, `\input{blocks/...}`) are written into the archived deck between two
comment lines (new `block_copies.py`), so a later change of the block no longer reaches it.

`archive.unarchive_deck` is the way back, with `ui/dialogs/unarchive_deck.py`: a choice per slide, "As archived"
preselected. `slide_usage.archived_versions` protects what archived decks use: `overwrite_edits` refuses, the Overwrite
buttons are off and say why, "Unlock editing" too, and the save dialog leaves such decks out. `archive.lock_deck` gives
decks archived earlier their list. Tests: `test_archived_versions.py`, `test_archived_blocks.py`, `test_archived_versions_gui.py`,
`test_deck_snapshot_gui.py`.

NEW: Archived decks keep the slide versions they had when you archived them.
- Archiving a deck fixes its slides at their last saved version. Later changes to those slides no longer reach the deck. If a slide has edits that are not saved as a version, SlideMage says so and offers to save versions first.
- The slides of a shared topic block are written into the archived deck, so adding, removing or moving slides in the block no longer changes it.
- New in the Deck menu: Unarchive deck. A list asks for each slide whether the deck keeps the archived version or uses the latest one, and for each block whether it is linked again.
- A version that an archived deck uses can no longer be overwritten or unlocked for editing. Save a patch instead.
- For decks you archived earlier, SlideMage offers once to keep today's slide versions. You find it later in the Deck menu as well.
