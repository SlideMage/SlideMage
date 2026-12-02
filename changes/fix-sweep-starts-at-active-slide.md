kind: fixed
reason: direct request: when background rendering starts while the slide on screen is stale, that slide should be rendered first

The background sweep's order within a deck now follows what is on screen. `background_renders.around()` orders a deck's units in windows of the batch size (16 by default) round the slide last looked at: first the window centred on it (A-7 .. A+8), then alternately the next window before and the next one after; a side that reaches the start or end of the deck gives its last, shorter window and the other side then goes on alone. `deck_units(start_at=..., window=...)` uses it instead of starting at that slide and wrapping round, so the slide's own batch is the first one and holds its neighbours. `BackgroundRenderer.scan()` puts the deck's last language and view (deck_usage `last_language`, `last_view`, recorded before but never read) first, then the others in their usual order.

Moving to another slide, view or language (`ui/workspace/background_previews.py`) now calls `BackgroundRenderer.refocus()`. The next planner step at which rendering may start (not at once, so moving through the slides does not rescan the decks at every step) rescans and drops the queued sweep jobs, which still held the old order, as an edit of the open deck's file already did. Tests: tests/test_background_renders.py (around, the order of a scan, a refocus reordering the queue).

NEW: Background previews now start with the slide you are looking at.
- When background rendering starts, the slide on screen and the slides around it are rendered first, in the version and language you are viewing, then the rest of the deck outward from there.
