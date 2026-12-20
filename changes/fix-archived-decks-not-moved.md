kind: fixed
reason: direct request: when updating or saving a slide, do not offer to move archived decks' versions of the slide along to the updated version

`SlideUsageDialog._add_choices` (`ui/dialogs/slide_usage_dialog.py`) no longer offers "Move to current" for an archived deck (one not reached through a block): a deck that follows the slide keeps "Leave calls as written" and "Keep vX", a pinned one only "Leave calls as written", grayed out. `slide_usage.needs_dialog` leaves out archived decks that do not follow the slide, so a deck in the archive pinned to an old version no longer opens the dialog by itself. Tests: `test_an_archived_deck_asks_only_when_it_follows_the_slide` (`tests/test_slide_usage.py`), `test_archived_decks_are_never_offered_the_new_version` (`tests/test_slide_versions_gui.py`).

NEW:
- Saving a new version of a slide no longer offers to move archived decks to it, and an archived deck pinned to an older version no longer makes SlideMage ask where the slide is used.
