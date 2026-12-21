kind: fixed
reason: review of 2026-12-21, "Files that accumulate" items 2 to 4; age rules decided by the user on 2026-12-21

New startup cleanups next to `housekeeping.prune_render_stores`, fired by `maintenance.sweep_old_renders`. `housekeeping.prune_build` removes the compile and snapshot folders in `.build/` (`<job>-<uuid>`, `pages-<job>-<uuid>`, `snapshot-*-<uuid>`) whose newest file is older than 14 days, under `preview_build.cleanup_guard` and never one a running build reserved, and the files in `.build/appendix-thumbs` and `.build/step-thumbnails` unused for 30 days; the preview caches and compile records stay. `fileio.mark_used` freshens a reused thumbnail's time (only when it is older than a week, so a synced project folder does not upload it again). `partial_compile.run` deletes its folder when the page compile was stopped or could not start; a failed one keeps it, with the log the message names, for the age rule.

`prune_render_stores` now also removes another project's cache folder without a render store, and a project's folder in the old roots `preview-cache/` and `previews/`, once nothing in it changed for 30 days (unless a `project.txt` names an existing project), and the old roots once empty. `housekeeping.prune_backups` deletes the parts of `.slidemage/backups/<time>/` older than 90 days that updates replaced (framework, manual, extensions); `compat/` (the user's own files) and folders not named by a time stamp stay. The slides' autosave history (`slides/.backups`) is not touched. Tests: tests/test_accumulating_files.py.

NEW: Leftover build folders, old thumbnails, unused caches and old update backups no longer pile up.
- Folders of failed compiles are removed 14 days later; a stopped page compile leaves none.
- Appendix and step thumbnails go after 30 days without use, caches of other projects after 30 days without use.
- Backups of framework, manual and extension updates go after 90 days; backups of your own files changed by project updates are kept.
