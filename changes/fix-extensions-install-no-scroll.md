kind: fixed
reason: direct request: installing a plugin trial build with Settings > Extensions > "Install from file…" threw the tab back to the top each time; 0dccedef had fixed this for "Check for updates" only

settings_plugins: each section of the Extensions tab (Themes, Citation formats, Plugins) has a status line under its
heading (`theme_status`, `citation_status`, `plugin_status`). An action marks its section (`PluginsTab._at`):
install from a file (by the file's suffix), add from GitHub, install or update from the list, check, revert, remove,
enable, a row's TeX install and the manual-sample retry; `_say` and `_start` then report progress and the result in
that line without scrolling, and a job's result goes to the section it started in. Only a message with no section
uses the status line at the top and scrolls to it. The restart banner no longer scrolls up when it appears
(`_show_restart`); the Plugins section has its own "Restart now" line while a change waits for a restart. Starting a
job no longer moves the keyboard focus along the tab (`_hold_focus`): disabling the clicked button handed the focus
to the next control and the scroll area scrolled to it; the focus goes back to the button afterwards. Tests in
test_plugin_settings_tab.py (plugin, theme and citation format from a file, the restart offer, a job's result in
its own section); the theme, citation format and GitHub tests read the section lines.

NEW: Installing extensions keeps your place in Settings > Extensions.
- Installing, updating or removing a plugin, theme or citation format no longer scrolls Settings > Extensions back to the top: the result is shown under the section's heading.
- When a plugin change needs a restart, "Restart now" is also offered under the Plugins heading.
