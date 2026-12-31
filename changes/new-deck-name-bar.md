kind: new
reason: direct request: expand the colored bar above the tabs and write the deck's name there

`TabStrip` (`center_tabs.py`) draws one `_DeckBar` above each run of tabs of the same deck, in the deck's color and with its
name, instead of a 3px stripe on every tab. `_TabRowLayout` places the bars each time it has placed the tabs. A click on a bar
shows the tab below the pointer. The colors are the new `Tokens.decks` (teal, green, violet, pink, amber, slate): blue is left
out because it is the fill of the tab on show. Tests: `tests/test_side_panels_gui.py`, `tests/test_center_tabs.py`.

NEW: The tabs show which deck they belong to by name.
- The colored line above the tabs is now a bar with the deck's name, one for all tabs of a deck.
- The bars no longer use blue, so they are easy to tell from the selected tab.
