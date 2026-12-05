kind: fixed
reason: direct request: the TikZ drawing plugin is to pin arrow ends to words on the slide, so a preview tool must know which word of the slide's text lies where on the page

`PreviewPage.words` (tuple of `PageWord`: text, box in PDF points from the top-left, `source` range in
`rendered_text` or None) and `PreviewToolContext.word_at(x_pt, y_pt)` (plugin API, Since SlideMage 1.2.2). While a tool
is on, renders read their last page's words with its size (`preview_requests._last_page_layout`, raster child op
`page_words`, `preview_raster_client.page_words`); store PDFs are read on the tool's worker. `page_words.match` aligns
the page's words, in typesetting order, with the source's candidate words like a diff (commands, environment names and
comments left out), so a repeated word gets its own occurrence and a footer or hyphenated word gets none. SyncTeX was
tried first and cannot do it: beamer reads a frame as one argument, so every word carries the line of `\end{frame}`.
`docs/PLUGIN_GUIDE.md`, tests in `tests/test_page_words.py` (with a real LuaLaTeX page) and
`tests/test_plugin_preview_tool.py`.

NEW: Preview tools know the words on the slide.
- A preview tool such as the TikZ drawing plugin learns where each word of the slide lies on the page and where it is in the slide's text, so it can attach things to words.
