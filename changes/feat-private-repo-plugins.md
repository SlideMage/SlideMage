kind: new
reason: direct request: install and update plugins from private GitHub repositories, as themes are

New plugins/sources.py gives plugins a PackageKind for package_sources.py, so releases are listed, downloaded,
verified (<id>-<version>.smplugin with its .sha256, the tag matching plugin.toml, api_version and
requires_slidemage) and authenticated exactly as theme releases are. installer.install() takes a source= and writes
it as the plugin folder's source.json; a source.json inside any archive is deleted. updates.py leaves plugins with
a source out of the catalogue comparison and the withdrawn test and checks their repositories (check_github);
plugin_update_work() fetches the catalogue only when some plugin needs it, and a failed check is logged and tried
again at the next start. Settings → Extensions has "Add from GitHub…" on the Plugins heading and, on such a
plugin's row, the repository, the last check's error and "Check for update". The token field of Settings → General
is labelled for private repositories. Tests: tests/test_plugin_sources.py.

NEW: Plugins can now be installed and updated from your own GitHub repositories, private ones included.
- In Settings → Extensions, "Add from GitHub…" under Plugins takes owner/name and installs the repository's newest
  release, using the GitHub token of Settings → General.
- Such plugins are checked for updates like the others, can update automatically, and have "Check for update".
