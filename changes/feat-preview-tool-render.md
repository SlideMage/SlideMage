kind: fixed
reason: direct request: with live render off the Preview kept the old render after a TikZ drawing edit, so the moved arrow showed twice

`PreviewToolContext.render()` (plugin API, Since SlideMage 1.2.2): renders the slide on show again from the Source view's
text through `PreviewPane.render_after_save` (debounced, skipped for syntax errors, a hidden slide or a running batch),
whether or not "render after each save" is on. A closed tool's context does nothing. `preview_tools._Context.render`,
`docs/PLUGIN_GUIDE.md`, test in `tests/test_plugin_preview_tool.py`.

NEW: Preview tools can update the preview.
- A preview tool such as the TikZ drawing plugin can have the Preview show its change right away, also when rendering after each save is off.
