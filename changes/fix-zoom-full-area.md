kind: fixed
reason: direct request: the zoomed preview filled only the space of the unzoomed slide

While the mouse button is held on the preview's page, `PageView` (`preview_view.py`) paints the enlarged slide over the whole
widget instead of into `page_rect()`. `_zoomed_rect` grows the page around the spot under the mouse and then moves it so that no
room stays empty beside a part that is cut off; the review watermark goes on the part in view. Tests:
`tests/test_preview_hold_zoom.py`.

NEW: Zooming into the preview uses all the space around the slide.
- While you hold the mouse button on the preview, the enlarged slide fills the whole preview area, not only the place of the unzoomed slide.
