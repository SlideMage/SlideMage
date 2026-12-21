kind: fixed
reason: direct request: the tags that are on in the Archived decks window were hard to tell from those that are off, above all in dark mode

ToggleChip has a new "info" tone (kit_qss): on, the chip takes the info colors (blue fill, text and border) in both
themes. The tag chips of the Archived decks window (ui/dialogs/archived_decks.py) use it. Test:
test_archived_decks_gui.test_the_tag_chips_are_blue_when_on.

NEW: The tag filter of the Archived decks window shows clearly which tags are on.
- Tags that are switched on are now blue, in light and dark mode.
