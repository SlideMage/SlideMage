kind: fixed
reason: direct request: an "Edit themes..." entry in the Project menu, because the theme editor opened only from Help, Extensions

Project > Edit themes... opens a window (ui/dialogs/edit_themes.py, EditThemesSheet) with the project's own themes (Edit),
the downloaded ones (Copy and edit, or Edit copy when the project has its copy already) and New theme.... The window only
says what was chosen; WorkspaceWindow._on_edit_themes runs open_theme_editor, copy_theme_to_project or new_theme, the
functions the Extensions tab uses. The "New theme" questions moved to edit_themes.ask_new_theme, which the settings tab
(PluginsTab.ask_new_theme) calls too. New command edit_themes (menu, palette, tip). Tests: tests/test_edit_themes_gui.py,
tests/test_menu_bar_gui.py.

NEW: The theme editor is one menu entry away.
- Project > Edit themes... lists your project's themes and the downloaded ones: edit your own, copy a downloaded theme into the project and edit the copy, or make a new theme.
