kind: fixed
reason: direct request: "2.95 GB and 7.05 GB of working files, of 10.0 GB" read as if the storage had run out

The Background previews window shows its disk use as a bar (`StorageBar` in `ui/workspace/background_previews.py`)
instead of a sentence in the summary text. The bar's width is the disk limit; the stored previews and then the working
files fill it, and the rest stays gray. Between two cleanups the two can be a little over the limit together: the bar is
full then, in their proportion. The legend above it says what the working files are for and when they are cleared. Test:
`test_the_status_window_shows_the_storage_as_a_bar_filled_by_previews_and_working_files`.

While "Render now" is on, the window has a "Render indefinitely" button: `IdleGate.force_indefinitely()` drops the one-hour
limit, and `BackgroundRenderer.tick` ends the mode after a scan that finds nothing left to render (slides that cannot be
rendered do not hold it open). It is not saved, so a restart ends it too. Tests in `test_idle_gate.py`,
`test_background_renders.py` and `test_background_previews_gui.py`.

NEW: The Background previews window shows the storage used as a bar and can keep "Render now" on until everything is rendered.
- The bar shows how much of the storage limit stored previews and working files take up, and how much is free.
- The text now explains that working files speed up rendering and are cleared by age or when the storage limit is reached.
- While "Render now" is on, a new button "Render indefinitely" keeps it on until all previews have been rendered or SlideMage is restarted.
