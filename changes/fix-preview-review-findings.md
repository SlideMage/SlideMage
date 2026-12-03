kind: fixed
reason: direct request: fix findings 1-3 of the review of the preview files

preview_view.finish_render returns before it touches the pane's active or queued job when the tool's request is not
done, so a cancelled or timed-out render of the AI assistant that shared the request no longer drops the user's queued
render. preview_view._on_batch_finished reports a view whose publication failed ("rendered, not shown") instead of "All
views ready". preview_raster_client.RasterClient.close waits at most CLOSE_GRACE (2 s) for a pending request and then
kills the child, which ends that request with a RuntimeError, instead of waiting up to the request's timeout (300 s for
a deck's layout). Tests: tests/test_preview_queue.py, tests/test_preview_raster.py.
finish_render also returns for a request that was cancelled and has already ended. Quitting:
ui/app registers preview_raster_client.quit() with ui/background.before_quit_wait, so it runs before
_wait_for_threads waits; it limits every pending and later raster request to CLOSE_GRACE; close() alone runs at exit, after that wait.

NEW: Three problems with slide previews are fixed.
- Stopping the AI assistant while it renders a slide no longer cancels the preview you were waiting for.
- "Render all views" no longer reports success when a finished view could not be shown.
- Closing SlideMage no longer waits for a preview image task that is stuck.
