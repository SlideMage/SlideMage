kind: new
reason: direct request: tools that draw over the Preview need to know where the page lies and what it was typeset from

The Preview pane now says what the page on show was typeset from: PreviewPane.shown_page() gives a ShownPage (the
source file, view, language, which page of how many, the rendered text when the record proves it, the render's PDF in
the store, and the page size in PDF points when measured), and the page_shown signal says when it changes; it is None
while a message, Loading or an older render of unknown source is on show. PageView.page_rect() is where the page's
image lies in the widget. PreviewPane.set_measure_pages(True) makes renders measure their last page
(RenderService.measure_pages, RenderRequest.page_size), since the pane's own quick render keeps no PDF in the store.
The raster child has a new "page_sizes" op (preview_raster_client.page_sizes) that reads every page's size in points.
Tests: test_preview_queue.py (page rect, shown page), test_preview_raster.py (page sizes).

NEW:
- Groundwork for tools that draw on top of the slide preview; nothing changes in how the preview looks or works.
