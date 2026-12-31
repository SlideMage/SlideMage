kind: fixed
reason: direct request: the Background previews window showed 0.00 GB of working files and a green 100% while starting, and presenter previews only for the open deck

`BackgroundRenderer.work_bytes` is None until `_evict` has measured the work folder for the first time, which happens
after the first scan of the decks. `StorageBar.set_values` (ui/workspace/background_previews.py) then writes
"calculating…" ("not calculated" with background previews switched off) in place of the size, and the limit usage says
that it leaves the working files out. The status window's dial and progress bar are hidden until the first scan
(`Progress.scanned_at`), keeping their room.

`BackgroundRenderer.versions_for` returns every version a deck can be looked at in: the presenter one was prepared only
for the open deck and decks last looked at in it. Its column in the status window is right-aligned like the others.
Tests: test_background_previews_gui.py, test_background_renders.py, test_background_work_folder.py.

NEW: Presenter previews are prepared for every deck, and the Background previews window no longer shows made-up numbers while it starts.
- Presenter previews are now prepared in the background for all your decks, like the other versions, not only for the open deck.
- While SlideMage is still measuring the working files, the Background previews window says "calculating…" instead of 0.00 GB.
- The Background previews window no longer shows a green 100% while it is still looking at your decks.
