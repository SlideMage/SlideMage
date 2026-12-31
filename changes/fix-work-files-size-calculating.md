kind: fixed
reason: direct request: while background rendering starts, the status window shows 0.00 GB of working files

`BackgroundRenderer.work_bytes` is None until `_evict` has measured the work folder for the first time, which happens
after the first scan of the decks. `StorageBar.set_values` (ui/workspace/background_previews.py) then writes
"calculating…" ("not calculated" with background previews switched off) in place of the size, and the limit usage says
that it leaves the working files out. Tests: test_background_previews_gui.py, test_background_work_folder.py.

NEW: The Background previews window no longer claims that the working files use no space while it is starting.
- While SlideMage is still measuring the working files, the Background previews window says "calculating…" instead of 0.00 GB.
