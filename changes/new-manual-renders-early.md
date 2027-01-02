kind: fixed
reason: direct request: render the manual before the recently opened decks

`BackgroundRenderer.ordered_decks` puts the manual's deck (`slide_protection.is_manual_deck_text`) after the open deck and
those a plugin says are needed soon, and before the decks opened on this computer. Test: test_background_renders.py.

NEW: The SlideMage manual's previews are prepared earlier.
- In the background, the manual's previews now come right after the open deck and the decks you need soon, before your other recently opened decks.
