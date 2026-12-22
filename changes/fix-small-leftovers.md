kind: fixed
reason: Small leftovers piled up for good: unused TikZ and PDF pictures, compile records of decks that are gone, unfinished snapshots, update helper folders and a render index that only grew.

`housekeeping` gets `prune_previews` (the cached TikZ pictures and PDF pages unused for 40 days; `tikz_render` and
`media_render` now mark a picture they reuse), `prune_compile_records` (records and their folders of jobs no existing
deck, active or archived, begins, 40 days old), `prune_partial_snapshots` and `prune_swap_folders` (after two days).
`render_store.compact_index` runs VACUUM on the index once a quarter of it and at least 8 MB are free. All run at
startup with the other cleanups. Every 30-day rule became 40 days: thumbnails, other projects' cache folders, the
Presenter's resume places and the single-slide render cleanup choice, where a saved 30 days now means 40.

NEW: Fewer leftovers
- Unused TikZ and PDF pictures, the compile records of deleted decks, unfinished snapshots and update helper folders are now removed.
- The render index gives its free space back to the disk.
- Cleanups that waited 30 days now wait 40, and "Delete single-slide renders" offers 40 days instead of 30.
