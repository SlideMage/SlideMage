kind: fixed
reason: direct request: closing the decks window opened from Settings should lead back to Settings; show the storage use there

"Show decks…" on the Background rendering tab opens the status window over the Settings sheet instead of closing the sheet
(`BackgroundPreviews.show_status(over=...)`), and that window's messages stand over it (`_message_parent`). The tab ends with
the status window's `StorageBar` (`StorageBar.show_use`), which replaces the line with the number of stored renders. Tests:
test_background_previews_gui.py.

NEW: The Background rendering settings show the storage use, and their decks window leads back to Settings.
- A bar at the bottom of Settings → Background rendering shows how much of the disk limit the previews and working files take.
- Closing the window that "Show decks…" opens brings you back to Settings.
