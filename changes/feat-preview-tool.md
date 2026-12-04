kind: new
reason: direct request: a plugin API for tools that work directly on the slide preview

Plugin API 1 additions, since SlideMage 1.2: Host.add_preview_tool(key, title, icon, build) puts a toggle button
above the Preview's page (ui/workspace/preview_tools.PreviewTools, in the pane's top row). While a tool is on, the
widget build(context) returns lies over the PageView and gets mouse and keyboard input; Esc, the button or
context.close() turn it off. PreviewToolContext gives page() (a PreviewPage: slide, editable and reason, size_pt,
rendered_text, step), page_rect() and on_page_changed(callback); PreviewPage is built from PreviewPane.shown_page(),
with the size measured by the pane's renders while a tool is on and read from a stored render's PDF on a worker
otherwise. Not editable: a pinned version, the translation partner shown by the language chip, a slide typeset from
the deck's contents. Registrar records the tools (registry.PreviewTool); the contract fixture and PLUGIN_GUIDE
("Drawing on the preview") are updated. Tests: test_plugin_preview_tool.py.

NEW:
- Plugins can add tools that work directly on the slide preview, with a button above the slide.
