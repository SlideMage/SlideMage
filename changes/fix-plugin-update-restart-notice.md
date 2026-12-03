kind: fixed
reason: direct request: after "Install now" on a plugin update nothing seemed to happen, and the same update was found again

A plugin update is only staged until the next start, but plugins.updates.available_updates compared the catalogue with
the running plugin's version, so the staged update was offered again, and the only word of a restart was a ten-second
notice. available_updates now counts a staged version (installer.staged_version) as installed and leaves out plugins
queued for removal. ui/workspace/maintenance.py: after an install the user chose, and on Help → Check for updates, a
dialog (settings_plugins.ask_restart) says a restart is needed and offers it, once for several installs; a failed
chosen install shows a warning instead of only a log line; the notice after automatic updates has "Restart now".
Tests: tests/test_plugin_updates.py.

NEW: Plugin updates now say clearly that SlideMage has to restart.
- After installing a plugin update, SlideMage says so and offers to restart.
- An update that is waiting for a restart is no longer offered again.
- A plugin update that fails now shows a message.
