kind: new
reason: direct request: a newly installed plugin's preview button without a restart, and the deck's colors for drawing

app.start_installed_plugin loads a plugin installed while SlideMage runs (loader.load_one) when it was not there at
start (an update stays staged for the restart); settings_plugins calls it after an install from the list or from a
file and says "installed and ready", naming what still needs a restart (menu entries, side panel boxes:
app.parts_after_restart). session.add and session.on_change tell the preview's tool row (PreviewTools.rebuild) and
the window's command palette (plugin_ui.add_commands skips plugins it has added). installer.mark_started takes a
started plugin off the restart banner. PreviewPage gains `colors` (theme_colors.deck_swatches: the deck's theme and
color mode in the view on show, shared with the Source view's Color menu) and `steps` (the render's page count),
both API 1 additions since SlideMage 1.2.2. Tests: tests/test_plugin_preview_tool.py; contract fixture updated.

NEW: A newly installed plugin works without a restart, and drawing tools see the deck's colors.
- A plugin you install from Settings → Extensions starts at once when it was not installed before; its button above the preview and its commands are there straight away. Its menu entries and side panel appear after a restart, and updates still need one.
- Plugins that draw on the preview can use the colors your deck's theme gives, so a highlight drawn in a yellow-themed deck shows yellow, not SlideMage's default blue.
