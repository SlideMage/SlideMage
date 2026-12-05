kind: fixed
reason: direct request: a plugin installed from GitHub had its controls on a line of their own in Settings > Extensions, unlike the other plugins, as the user's screenshot of 2026-12-06 shows

settings_plugins.InstalledRow: "Check for update" moved from the title line's buttons to the end of the "From GitHub:"
line. With four controls the title line's flow layout put all of them under the name; now the title line has the same
three as other installed plugins. Test in test_plugin_sources.py.

NEW:
- In Settings > Extensions, a plugin installed from GitHub shows its switches next to its name like the other plugins; "Check for update" is on its "From GitHub" line.
