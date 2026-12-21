kind: fixed
reason: direct request: the work folder of the background previews kept growing although it had an age limit

The background workspace (`render-store/work`) was pruned only between two renders: `active_build` reserves the whole
build folder, so `cleanup_guard` refused every entry while any slide rendered, and the pass still counted as done for ten
minutes. `preview_build.prune_unused` now asks per entry: a build reserves its own cache, wrapper and precompiled
preamble (`_reserve`), everything else may go. The planner also tidies the folder itself, so it no longer takes a render.
The age limit is 40 days instead of 2 (`WORK_DAYS`), and the disk limit is a hard one for the stored renders and
the folder together (direct request): new `preview_build.trim` keeps the folder within what the renders leave, and a
quarter of the limit in any case, deleting the longest unused first, and the renders give way for that quarter. The
renders of the open deck and the five opened last were kept up to twice the limit; now they only go last, and with a
full store the planner renders only those of them that fit together (`RenderStore.fitting_decks`), so it does not go
round in circles. The
project's own `.build/` keeps its 14 days. Tests: `test_preview_build.py`, `test_background_work_folder.py`.

NEW: The background previews no longer fill the disk with old working files.
- The files LaTeX leaves behind for each background preview are now cleaned up reliably, also while other slides render. They go after 40 days without use, so slides you work on once a month still render quickly.
- The disk limit under Settings → General → Background previews now holds for previews and working files together, also for the decks you used last. A quarter of it is available to the working files.
