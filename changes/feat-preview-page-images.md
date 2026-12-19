kind: fixed
reason: direct request: the TikZ drawing plugin should pin shapes to images; a patch by the user's decision

`plugin_api.PreviewPage.images`: the bitmaps and included PDFs on the page on show, each a `PageImage` with its box, its
path as the slide names the file, and the place of the command that sets it in `rendered_text`. `page_images_pdf.py` reads
the placed images from the page's content stream in the raster child (op `page_layout`, which replaces `page_words`, and
`media_sizes` for the image files' own sizes); `page_images.py` matches them with `\includegraphics`, `\cornerfigure`,
`\fitfigure` and `besidefigure` by size. The preview tools read the files' sizes on a worker.

Tests: `test_page_images.py`, `test_page_words.py`, `test_plugin_preview_tool.py`; the plugin API fixture is updated.

NEW: Drawing plugins can see where the images on a slide are.
- Plugins that draw on the preview now know where a slide's images are. The next version of the TikZ drawing plugin uses this to pin arrows and shapes to images, so that they follow when an image moves or changes size.
