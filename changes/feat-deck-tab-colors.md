kind: fixed
reason: direct request: the line on top of a tab shows which deck it belongs to

A deck's stripe (`CenterTabs.deck_color`) is the first one no other open deck has, and free again when the deck closes.
Before, it was the number of decks opened so far, so two open decks could share one after a restart or a seventh deck.
Stripes are no longer saved with the open tabs. The fill of the tab on show starts below the stripe (`kit_qss.py`), where
a blue stripe was lost on it. Tests: `test_center_tabs.py`, `test_center_gui.py`.

NEW: Each open deck's tabs have a line in a color of their own.
- Two open decks no longer get the same line color on their tabs (with up to six decks open).
- The line is visible on the selected tab too, also when it is blue.
