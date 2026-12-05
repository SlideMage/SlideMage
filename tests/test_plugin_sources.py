# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plugins from (private) GitHub repositories: install, updates, the startup check and Settings → Extensions.
GitHub is a stand-in for urlopen; nothing touches the network."""
from __future__ import annotations

import hashlib
import io
import json
import urllib.error
import zipfile

import pytest

from conftest import qapp as qapp, wait_until
from slidemage import package_sources, updater
from slidemage.plugins import catalogue, installer, loader, session, sources, updates
from slidemage.plugins.loader import LoadedPlugin
from slidemage.ui.dialogs import settings_plugins
from slidemage.ui.dialogs.settings_plugins import PluginsTab
from slidemage.ui.workspace import maintenance
from test_plugin_settings_tab import app as app  # noqa: F401
from test_plugin_settings_tab import auto_answers as auto_answers  # noqa: F401
from test_plugin_settings_tab import catalogue_json, entry, isolated as isolated  # noqa: F401
from test_plugin_updates import window as window  # noqa: F401

GH = "owner-org/slidemage-plugin-secret"
API = f"https://api.github.com/repos/{GH}"


def archive(version: str, *, plugin_id: str = "secret", requires: str = ">=1.0", extra: dict | None = None) -> bytes:
    toml = (f'id = "{plugin_id}"\nname = "Secret"\nversion = "{version}"\napi_version = 1\n'
            f'requires_slidemage = "{requires}"\nsummary = "A private plugin."\nauthor = "A"\n'
            'homepage = "https://example.org/"\nlicense = "MIT"\n')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("plugin.toml", toml)
        zf.writestr(f"{plugin_id.replace('-', '_')}/__init__.py", "def activate(host):\n    pass\n")
        for name, text in (extra or {}).items():
            zf.writestr(name, text)
    return out.getvalue()


class FakeGitHub:
    def __init__(self) -> None:
        self.releases: list[dict] = []
        self.files: dict[str, bytes] = {}
        self.error: int | None = None
        self.requests: list = []

    def release(self, version: str, data: bytes | None = None, *, sha: str | None = None, prerelease: bool = False,
                draft: bool = False) -> None:
        data = archive(version) if data is None else data
        rid = 101 + len(self.releases)
        name = f"secret-{version}.smplugin"
        url, digest_url = f"{API}/releases/assets/{rid}1", f"{API}/releases/assets/{rid}2"
        self.files[url] = data
        self.files[digest_url] = f"{sha or hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        self.releases.append({"id": rid, "tag_name": f"v{version}", "body": f"Notes of {version}",
                              "prerelease": prerelease, "draft": draft, "assets": [
            {"name": name, "url": url, "size": len(data)}, {"name": name + ".sha256", "url": digest_url, "size": 90}]})

    def __call__(self, request, timeout=None):
        url = request.full_url
        self.requests.append(request)
        if self.error:
            raise urllib.error.HTTPError(url, self.error, "Not Found", {}, None)
        if url == f"{API}/releases?per_page=100":
            return io.BytesIO(json.dumps(self.releases).encode())
        assert request.get_header("Accept") == "application/octet-stream"
        return io.BytesIO(self.files[url])


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(package_sources.urllib.request, "urlopen", fake)
    monkeypatch.setenv(updater.TOKEN_ENV_VAR, "github_pat_test")
    return fake


def install_newest():
    fetched, passed = sources.newest_eligible(GH)
    assert fetched is not None, passed
    return sources.install(fetched)


def start() -> LoadedPlugin:
    """What the next start has: pending changes applied and the plugin listed as loaded."""
    installer.cleanup()
    found = next(f for f in loader.discover() if f.id == "secret")
    plugin = LoadedPlugin(found.folder, "installed", found.id, found.manifest, "loaded")
    session.set_loaded([plugin])
    return plugin


def no_catalogue(monkeypatch):
    def fetch(*_a, **_k):
        raise AssertionError("the plugin list has nothing to say about a plugin from GitHub")
    monkeypatch.setattr(maintenance.plugin_catalogue, "fetch", fetch)


def test_install_takes_the_newest_release_that_passes_the_checks_with_the_token(github):
    github.release("1.0.0")
    github.release("1.1.0", archive("1.1.0", requires=">=1.99"))
    github.release("1.2.0", sha="0" * 64)
    manifest = install_newest()
    assert (manifest.id, manifest.version) == ("secret", "1.0.0")
    source = sources.read_source("secret")
    assert (source.repository, source.version, source.release_id) == (GH, "1.0.0", 101)
    assert all(r.get_header("Authorization") == "Bearer github_pat_test" for r in github.requests)


def test_a_pre_release_is_offered_like_any_other_but_not_a_draft(github):
    """Plugin authors publish betas as GitHub pre-releases (user, 2026-12-05: always include them). Themes still skip
    them (tests/test_theme_sources.py)."""
    github.release("0.1.1", prerelease=True)
    github.release("0.2.0", prerelease=True)
    github.release("0.3.0", draft=True)
    manifest = install_newest()
    assert manifest.version == "0.2.0"
    assert [r.tag for r in sources.list_releases(GH)] == ["v0.2.0", "v0.1.1"]


def test_a_repository_without_access_says_what_the_token_needs(github):
    github.error = 404
    with pytest.raises(sources.SourceError, match="Contents: Read-only"):
        sources.newest_eligible(GH)


def test_an_archive_cannot_say_where_its_updates_come_from(tmp_path):
    forged = json.dumps({"repository": "evil/repo", "version": "1.0.0", "release_id": 1, "installed_at": "x"})
    path = tmp_path / "secret.smplugin"
    path.write_bytes(archive("1.0.0", extra={"source.json": forged}))
    installer.install(path)
    assert sources.read_source("secret") is None
    assert not (loader.plugins_dir() / "secret" / "source.json").exists()


def test_an_update_waits_for_the_restart_and_a_file_install_drops_the_source(github, tmp_path):
    github.release("1.0.0")
    install_newest()
    plugin = start()
    github.release("1.1.0")
    offers, errors = updates.check_github(session.loaded())
    assert not errors and [(o.key, o.installed_version, o.fetched.release.version) for o in offers] == [
        ("secret", "1.0.0", "1.1.0")]
    sources.install(offers[0].fetched)
    assert plugin.manifest.version == "1.0.0" and installer.staged_version("secret") == "1.1.0"
    assert sources.read_source("secret").version == "1.1.0"
    assert updates.check_github(session.loaded()) == ([], {})
    path = tmp_path / "secret.smplugin"
    path.write_bytes(archive("2.0.0"))
    installer.install(path)
    assert sources.read_source("secret") is None and updates.check_github(session.loaded()) == ([], {})


def test_the_plugin_list_neither_updates_nor_withdraws_a_plugin_from_github(github):
    github.release("1.0.0")
    install_newest()
    plugin = start()
    listed = catalogue.parse(catalogue_json(entry("secret", version="9.0.0")))
    assert updates.available_updates(session.loaded(), listed) == []
    assert not updates.is_withdrawn(plugin, listed.plugins[0])
    assert not updates.needs_catalogue(session.loaded())


def test_a_skipped_version_is_not_offered_again_and_a_later_one_is(github):
    github.release("1.0.0")
    install_newest()
    start()
    github.release("1.1.0")
    updates.skip_version("secret", "1.1.0")
    assert updates.check_github(session.loaded()) == ([], {})
    github.release("1.2.0")
    offers, _ = updates.check_github(session.loaded())
    assert offers[0].fetched.release.version == "1.2.0"
    offers[0].fetched.discard()


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_the_startup_check_offers_or_installs(github, window, monkeypatch, mode):
    no_catalogue(monkeypatch)
    github.release("1.0.0")
    install_newest()
    start()
    github.release("1.1.0")
    result = maintenance.plugin_update_work(mode)
    assert not result.unchecked and not result.failed
    if mode == "auto":
        assert result.installed == ["Secret 1.1.0"] and result.updates == []
    else:
        assert installer.staged_version("secret") == ""
        (plugin_id, have, release), = result.updates
        assert (plugin_id, have, release.version, release.notes) == ("secret", "1.0.0", "1.1.0", "Notes of 1.1.0")
        assert maintenance.install_plugin_release(release).version == "1.1.0"
    assert installer.staged_version("secret") == "1.1.0"


def test_a_failed_check_is_logged_recorded_and_tried_again(github, window, monkeypatch):
    no_catalogue(monkeypatch)
    github.release("1.0.0")
    install_newest()
    start()
    github.error = 404
    maintenance.on_plugin_updates_done(window, maintenance.plugin_update_work("ask"), manual=True)
    assert any("check failed for Secret" in line for line in window.logged)
    assert "check failed" in window.toast.shown[-1][0]
    assert sources.read_source("secret").check_error and updates.check_due()


def test_a_failing_plugin_list_does_not_stop_the_github_check(github, window, monkeypatch, tmp_path):
    github.release("1.0.0")
    install_newest()
    secret = start()
    other = LoadedPlugin(tmp_path, "installed", "hello", secret.manifest.__class__(
        "hello", "Hello", "1.0.0", 1, ">=1.0", "s", "a", "https://e.org/", "MIT"), "loaded")
    session.set_loaded([secret, other])

    def fetch(*_a, **_k):
        raise catalogue.CatalogueError("offline")
    monkeypatch.setattr(maintenance.plugin_catalogue, "fetch", fetch)
    github.release("1.1.0")
    result = maintenance.plugin_update_work("ask")
    assert [u[0] for u in result.updates] == ["secret"] and result.unchecked == ["the plugin list: offline"]


def test_the_tab_adds_a_plugin_from_github_and_updates_it(github, app, auto_answers, monkeypatch):
    asked = []
    monkeypatch.setattr(settings_plugins, "_confirm_github_plugin",
                        lambda parent, fetched: asked.append(fetched.release.repository) or True)
    monkeypatch.setattr(settings_plugins, "ask_plugin_update", lambda *a: "install")
    auto_answers.yes = True
    github.release("1.0.0")
    tab = PluginsTab(app)
    tab.add_plugin_from_github(f"github.com/{GH}")
    wait_until(lambda: "secret" in tab.rows and tab._job is None)
    assert asked == [GH] and updates.auto_choice("secret") is True
    assert GH in tab.rows["secret"].source_label.text()
    start()
    github.release("1.1.0")
    tab.refresh()
    assert tab.rows["secret"].update_button is None
    monkeypatch.setattr(settings_plugins.catalogue, "fetch", lambda: (_ for _ in ()).throw(catalogue.CatalogueError("offline")))
    # "Check for updates" asks the repository too, as it asks the catalogue for the other plugins (user, 2026-12-06)
    tab.check_button.click()
    wait_until(lambda: tab._job is None)
    assert tab.rows["secret"].update_button.text() == "Update to 1.1.0"
    tab.rows["secret"].update_button.click()
    wait_until(lambda: installer.staged_version("secret") == "1.1.0" and tab._job is None)
    assert "starts after a restart" in tab.status.text()


def test_the_tab_says_why_a_repository_cannot_be_added(github, app):
    tab = PluginsTab(app)
    tab.add_plugin_from_github("not a repository")
    assert "owner/name" in tab.status.text()
    tab.add_plugin_from_github(GH)
    wait_until(lambda: tab._job is None)
    assert "no release SlideMage can install" in tab.status.text() and "secret" not in tab.rows
