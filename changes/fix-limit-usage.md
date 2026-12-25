kind: fixed
reason: direct request: the storage bar named only the limit, not how much of it is used

The label at the right of the storage bar (`StorageBar.set_values`) says "Limit usage: 15.1 GB of 20 GB (75.5%)" instead of
"Limit: 20.0 GB". The usage is the stored previews and the working files together; between two cleanups it can be over
100%. Test: `test_the_status_window_shows_the_storage_as_a_bar_filled_by_previews_and_working_files`.

NEW: The Background previews window says how much of the storage limit is used, in GB and percent.
- The label next to the storage bar reads, for example, "Limit usage: 15.1 GB of 20 GB (75.5%)".
