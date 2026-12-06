kind: fixed
reason: direct request: the small leftovers of the manual slides from extensions, docs/plans/extension-manual-slides.md

Settings -> Extensions notes on an installed plugin's, theme's or citation format's row when its manual slides are
left out because another installed extension uses the same id block (extension_sync.block_clash_notes, from the same
choice as block_clashes via the new _block_owners; settings_plugins: _ListRow.owner and set_block_note,
PluginsTab.refresh_block_notes after each list refresh). After a TeX package install (or a canceled one that
installed some), the manual's sample pictures that failed are made again (manual_renders.forget_failures,
tex_needs_ui.render_samples_again, which schedules maintenance.schedule_manual_renders on the window). The package
tools (make_theme_package.py, make_citation_package.py, the theme export) leave out what git ignores when the folder
is in a git checkout (packages.folder_names with skip_hidden, packages.git_ignored via git check-ignore), so a
repository's dist/ of earlier builds no longer stops a release. The manual's slide 1hi (installing Ollama) keeps
the install steps and points to the Ollama plugin's own slides for the models. Tests: test_extension_sync,
test_manual_renders, test_packages, test_plugin_settings_tab.

NEW: Small improvements around the manual's extension slides.
- Settings → Extensions says when an extension's manual slides are left out because another one uses the same slide ids.
- After TeX packages are installed, the manual's sample pictures that could not be made are made again.
- The manual's slide on installing Ollama is shorter; the Ollama plugin's own slides cover the models.
