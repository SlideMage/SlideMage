kind: fixed
reason: direct request: the work folder of the background previews kept growing although it had an age limit

The background workspace (`render-store/work`) was pruned only between two renders: `active_build` reserves the whole
build folder, so `cleanup_guard` refused every entry while any slide rendered, and the pass still counted as done for ten
minutes. `preview_build.prune_unused` now asks per entry: a build reserves its own cache, wrapper and precompiled
preamble (`_reserve`), everything else may go. The planner also tidies the folder itself, so it no longer takes a render.
The age limit is 40 days instead of 2 (`WORK_DAYS`), and new `preview_build.trim` keeps the folder within what the
stored renders leave of the disk limit, and at least a quarter of the limit, deleting the longest unused first. The
project's own `.build/` keeps its 14 days. Tests: `test_preview_build.py`, `test_background_work_folder.py`.

NEW: The background previews no longer fill the disk with old working files.
- The files LaTeX leaves behind for each background preview are now cleaned up reliably, also while other slides render. They go after 40 days without use, so slides you work on once a month still render quickly.
- These files now count toward the disk limit under Settings → General → Background previews. They may use what the previews leave free, and always a quarter of the limit.
