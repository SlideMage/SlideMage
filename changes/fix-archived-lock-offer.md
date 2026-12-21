kind: fixed
reason: direct request: after the startup question about archived decks was dismissed, nothing said where to find it again

`deck_actions.lock_archived_decks` names the Deck menu's command when it asks at startup, and only "Not now" ends the
asking: choosing "Save versions first…" and canceling the save asks again at the next start. `ArchivedDecksSheet` shows
how many archived decks still follow their slides, with a button that runs the same command (`KEEP`); the window comes
back afterward. Tests: `test_archived_versions_gui.py`, `test_archived_decks_gui.py`.

NEW: The question about keeping slide versions in archived decks is easier to find again.
- The question SlideMage asks at startup now says where you find it later. If you save versions first and cancel, it asks again at the next start.
- Deck > Archived decks… shows how many decks still change with their slides, and has a button to keep their slide versions.
