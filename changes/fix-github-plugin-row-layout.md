kind: fixed
reason: direct request: a plugin installed from GitHub had its controls on a line of their own in Settings > Extensions and a check button the other plugins lack; the check scrolled the tab to the top; the link to the plugin page did not look like a button

settings_plugins: "Check for plugins" is "Check for updates" and also asks the repository of each plugin from GitHub
(`_check_everything`: the catalogue and `updates.check_github` on one worker, a failure of one not stopping the
other); a newer release gets "Update to …" on the row, as for catalogue plugins (`install_update` installs either
kind through `maintenance.install_plugin_release`). The per-row "Check for update" of GitHub plugins is gone, so
their title line has the same controls as the others. The check reports on a line under the Plugins heading
(`plugin_status`; `_start` and `_say` take a `line`) and its button says "Checking…", so the tab is not scrolled to
the status line at the top. "See all plugins and what they do" is a regular button "Explore plugins on
SlideMage.org", here and on the first-start sheet. README and manual slide 1iz name the new buttons. Tests in
test_plugin_settings_tab.py and test_plugin_sources.py.

NEW: Plugin updates are checked with one button.
- In Settings > Extensions, "Check for updates" looks for updates of every plugin, also the ones installed from GitHub, which now look like the other plugins' rows.
- Checking no longer scrolls the page back to the top: the result is shown under the Plugins heading.
- "Explore plugins on SlideMage.org" opens the plugin page; it is now clearly a button.
