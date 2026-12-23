kind: new
reason: direct request: clicking the page in Preview or Split view did nothing; holding the mouse button now zooms

`PageView` (`ui/workspace/preview_view.py`) enlarges its image while the left mouse button is held: the spot under the
mouse stays under it, moving the mouse pans corner to corner, and the wheel changes the level between
`HOLD_ZOOM_RANGE`'s ends instead of the reveal step. The level is kept for the next hold. The cursor is a magnifying
glass over the page (`zoom_cursor`), with a mouse wheel and arrows beside it while zoomed (`wheel_cursor`). A plugin's
preview tool turns the zoom off while it is on (`PageView.set_zoom_enabled`), since it relies on the image filling
`page_rect()`. Tests: `tests/test_preview_hold_zoom.py`, `tests/test_plugin_preview_tool.py`.

NEW: Hold the mouse button on the slide in Preview or Split view to zoom in.
- Hold the left mouse button on the slide to zoom in, and move the mouse to pan.
- Turn the mouse wheel while holding to zoom closer or further out.
- The mouse pointer becomes a magnifying glass over the slide.
