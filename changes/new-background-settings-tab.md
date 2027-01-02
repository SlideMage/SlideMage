kind: fixed
reason: direct request: one settings tab for background rendering, with an order of the decks that can be changed by dragging

Settings has a Background rendering tab (`ui/dialogs/settings_background.py`, `BackgroundTab`) after General, with the
controls that were on the General tab, the project's other languages (`SECOND_LANGUAGE_KEY`, which had no control) and a
button that opens the Background previews window. `DeckOrderList` shows the kinds of decks of `background_renders.DECK_ORDER`;
dragging, Move up / Move down and Restore the default order save `bg_previews_deck_order`. `deck_order()` reads it (unknown
kinds are left out, missing ones put in where they belong) and `BackgroundRenderer.ordered_decks` follows it; a deck that
fits several kinds counts under the highest. Without the setting the order is as before. Tests:
test_background_previews_gui.py, test_background_renders.py, test_settings_gui.py.

NEW: Background rendering has its own settings tab, and you choose which decks are rendered first.
- Settings → Background rendering holds everything about the previews SlideMage prepares while it is idle; these settings were on the General tab before.
- A list shows which decks are rendered first. Drag its entries to change the order, or use Move up and Move down.
- You can now have previews prepared in the project's other languages too, not only in each deck's own.
