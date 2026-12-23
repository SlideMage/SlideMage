# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plugin management and navigation in Settings → Extensions."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QLabel, QScrollArea, QWidget

from conftest import answer, build_window, make_project, qapp as qapp, wait_until
from slidemage.plugins import catalog, installer, loader, session, updates
from slidemage.plugins.registry import Registrar
from slidemage.project import ProjectContext
from slidemage.ui.dialogs import settings_plugins
from slidemage.ui.dialogs.settings import PLUGIN_LIST, PLUGINS, SettingsSheet
from slidemage.ui.dialogs.settings_plugins import PluginsTab
from slidemage.ui.kit import kit_qss as q
from slidemage.ui.kit.theme import ThemeManager

FIXTURES = Path(__file__).parent / "fixtures" / "plugins"
PACKAGES = ("hello", "raises")
HELLO_SHA = "0" * 64


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(loader.project, "config_dir", lambda: tmp_path / "config")
    monkeypatch.delenv(loader.PATH_ENV, raising=False)
    monkeypatch.delenv(catalog.CATALOG_ENV, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    installer._changed.clear()
    session.set_loaded([])
    yield
    installer._changed.clear()
    session.set_loaded([])
    for name in PACKAGES:
        for key in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
            del sys.modules[key]


@pytest.fixture(autouse=True)
def auto_answers(monkeypatch):
    asked = SimpleNamespace(what=[], yes=False)

    def ask(parent, what):
        asked.what.append(what)
        return asked.yes

    monkeypatch.setattr(settings_plugins, "ask_auto_update", ask)
    return asked


class FakeApp(QWidget):
    def __init__(self, root):
        super().__init__()
        self.project = SimpleNamespace(root=root)
        self.theme = ThemeManager()
        self.relaunched = []

    def relaunch_with_project(self, root):
        self.relaunched.append(root)


@pytest.fixture
def app(qapp, tmp_path):
    return FakeApp(tmp_path)


def load_plugins():
    session.set_loaded(loader.load_all(Registrar, "v0.8.64.0"))


def load_dev(monkeypatch, *names):
    monkeypatch.setenv(loader.PATH_ENV, os.pathsep.join(str(FIXTURES / n) for n in names))
    load_plugins()


def zip_plugin(tmp_path, *, version="0.1.0", network="", needs=""):
    src = FIXTURES / "hello"
    manifest = (src / "plugin.toml").read_text(encoding="utf-8")
    for key, previous, value in (
        ("version", '"0.1.0"', f'"{version}"'),
        ("network", "[]", f"[{network}]"),
        ("needs", "[]", f"[{needs}]"),
    ):
        manifest = manifest.replace(f"{key} = {previous}", f"{key} = {value}")
    return _zip(tmp_path, {
        "plugin.toml": manifest, "hello/__init__.py": (src / "hello" / "__init__.py").read_bytes(),
    }, name=f"hello-{version}.smplugin")

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def catalog_json(*plugins, schema=1):
    return {"schema": schema, "generated": "2026-10-27T11:45:44Z", "plugins_page": "https://example.org/all/",
            "plugins": list(plugins)}


def entry(plugin_id="hello", name="Hello", version="0.1.0", sha256=HELLO_SHA, size=100, recommended=False,
          network=(), requires=">=0.8.0"):
    return {
        "id": plugin_id, "name": name, "summary": f"{name} does things.", "homepage": "https://example.org/",
        "source": "https://example.org/src", "icon": None, "license": "GPL-3.0-or-later", "maintainer": "Test",
        "recommended": recommended, "needs": ["Ollama"], "network": list(network),
        "releases": [{"version": version, "api_version": 1, "requires_slidemage": requires,
                      "url": f"https://example.org/{plugin_id}-{version}.smplugin", "sha256": sha256,
                      "size": size, "published": "2026-10-26"}]}


def write_cache(*plugins):
    path = loader.plugins_dir() / catalog.CACHE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog_json(*plugins)), encoding="utf-8")


def fake_download(monkeypatch, source):
    """installer.download that copies `source` instead of using the network."""
    calls = []

    def download(url, dest, *, expected_size=None, **_):
        calls.append((url, expected_size))
        shutil.copy(source, dest)

    monkeypatch.setattr(installer, "download", download)
    return calls


def idle(tab):
    wait_until(lambda: tab._job is None)


def all_text(widget):
    return "\n".join(label.text() for label in widget.findChildren(QLabel))


# -- installed rows


def test_failure_details_and_incompatible_api_reason(app, monkeypatch):
    load_dev(monkeypatch, "raises", "future-api")
    shown = []
    monkeypatch.setattr(settings_plugins.TextSheet, "exec", lambda self: shown.append(self.view.toPlainText()))
    tab = PluginsTab(app)
    assert tab.rows["future-api"].state_chip.text().startswith("Written for plugin API")
    failed = tab.rows["raises"]
    assert failed.state_chip.text() == "Failed to load"
    failed.details_button.click()
    assert "Traceback" in shown[0]

# -- enable, remove

def test_enable_switch_writes_state_and_shows_banner(app, monkeypatch):
    load_dev(monkeypatch, "hello")
    tab = PluginsTab(app)
    tab.show()
    row = tab.rows["hello"]
    assert row.remove_button is None
    row.enable_check.setChecked(False)
    assert not loader.is_enabled("hello")
    assert installer.pending_restart() and installer.changed_ids() == {"hello"}
    assert tab.banner.isVisible()
    tab.rows["hello"].enable_check.setChecked(True)
    assert loader.is_enabled("hello")


def test_restart_now_leaves_the_sheet_then_relaunches(app, tmp_path):
    left = []
    tab = PluginsTab(app, left.append)
    tab.restart_now()
    assert app.relaunched == [] and len(left) == 1
    left[0]()
    assert app.relaunched == [tmp_path]
    PluginsTab(app).restart_now()               # without a sheet around it: at once
    assert app.relaunched == [tmp_path, tmp_path]


def test_remove_respects_confirmation_and_forgets_update_choices(app, tmp_path, monkeypatch):
    installer.install(zip_plugin(tmp_path))
    installer._changed.clear()
    load_plugins()
    updates.set_auto_update("hello", True)
    updates.skip_version("hello", "9.9.9")
    tab = PluginsTab(app)
    row = tab.rows["hello"]
    title_line = row.title_label.parentWidget()
    assert all(control.parentWidget() is title_line for control in (row.remove_button, row.enable_check, row.state_chip))
    installed = loader.plugins_dir() / "hello"

    answer(monkeypatch, False)
    row.remove_button.click()
    assert installed.is_dir() and not installer.pending_restart()
    assert updates.auto_choice("hello") is True and updates.skipped_version("hello") == "9.9.9"

    asked = answer(monkeypatch, True)
    row.remove_button.click()
    assert "Remove hello fixture" in asked[0] and installed.is_dir()
    assert installer.pending_restart()
    assert tab.rows["hello"].state_chip.text() == "Removed after a restart"
    assert updates.auto_choice("hello") is None and updates.skipped_version("hello") == ""

# -- install from file

def test_file_install_requires_a_valid_archive_checksum_and_confirmation(app, tmp_path, monkeypatch):
    tab = PluginsTab(app)
    bad = tmp_path / "bad.smplugin"
    bad.write_bytes(b"not a zip")
    tab.install_from_file(bad)
    assert "not a valid zip" in tab.plugin_status.text()

    archive = zip_plugin(tmp_path, network='"api.example.org"', needs='"Ollama"')
    monkeypatch.setattr(settings_plugins.QFileDialog, "getOpenFileName", lambda *a, **kw: (str(archive), ""))
    installed = loader.plugins_dir() / "hello" / "plugin.toml"
    sidecar = archive.with_suffix(".smplugin.sha256")
    asked = answer(monkeypatch, False)
    for text, message in ((f"{'1' * 64}  {archive.name}\n", "does not match"), ("garbage", "SHA-256")):
        sidecar.write_text(text)
        tab.file_button.click()
        assert not asked and tab._job is None and not installed.exists()
        assert message in tab.plugin_status.text() and tab.plugin_status.property("tone") == "error"

    sidecar.write_text(f"{sha(archive)}  {archive.name}\n")
    tab.file_button.click()
    assert tab._job is None and not installed.exists() and not installer.pending_restart()
    assert "not from the SlideMage plugin list. It runs with your rights." in asked[0]
    assert "hello fixture 0.1.0" in asked[0] and "api.example.org" in asked[0]

    answer(monkeypatch, True)
    tab.file_button.click()
    idle(tab)
    # A plugin that was not there at start starts at once (app.start_installed_plugin): no restart banner.
    assert installed.is_file() and not tab.banner.isVisibleTo(tab) and not installer.pending_restart()
    assert "hello fixture 0.1.0 is installed and ready." in tab.plugin_status.text()
    assert [p.id for p in session.active()] == ["hello"]
    row = tab.rows["hello"]
    assert "starts after a restart" not in row.state_chip.text()
    assert row.remove_button.parentWidget() is row.title_label.parentWidget()
    assert row.state_chip.parentWidget() is row.title_label.parentWidget()    # a short state stays beside the name
    assert "Needs: Ollama" in all_text(row) and "Contacts: api.example.org" in all_text(row)

# -- peek and download (installer)

def test_peek_reads_the_manifest_only(tmp_path):
    assert installer.peek(zip_plugin(tmp_path)).id == "hello"
    with pytest.raises(installer.InstallError, match="plugin.toml"):
        installer.peek(_zip(tmp_path, {"x.txt": "1"}))
    with pytest.raises(installer.InstallError, match="not valid"):
        installer.peek(_zip(tmp_path, {"plugin.toml": 'id = "x"'}))
    with pytest.raises(installer.InstallError, match="valid zip"):
        (tmp_path / "n.zip").write_bytes(b"x")
        installer.peek(tmp_path / "n.zip")
    assert not (loader.plugins_dir() / "hello").exists()


def _zip(tmp_path, files, name="z.zip"):
    out = tmp_path / name
    with zipfile.ZipFile(out, "w") as zf:
        for n, d in files.items():
            zf.writestr(n, d)
    return out


@pytest.fixture
def file_server(tmp_path):
    state = {"body": b"", "status": 200}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(state["body"])))
            self.end_headers()
            self.wfile.write(state["body"])

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield state, f"http://127.0.0.1:{httpd.server_port}/p.smplugin"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_download_checks_size_and_cap(tmp_path, file_server):
    state, url = file_server
    state["body"] = b"x" * 1000
    dest = tmp_path / "d.bin"
    installer.download(url, dest, expected_size=1000)
    assert dest.stat().st_size == 1000
    for kwargs, message in (({"expected_size": 999}, "size"), ({"max_bytes": 10}, "too large")):
        with pytest.raises(installer.InstallError, match=message):
            installer.download(url, dest, **kwargs)
        assert not dest.exists()
    state["status"] = 404
    with pytest.raises(installer.InstallError, match="failed"):
        installer.download(url, dest)
    assert not dest.exists()
    with pytest.raises(installer.InstallError, match="http"):
        installer.download(tmp_path.as_uri(), dest)


# -- the catalog

def test_available_list_from_the_cache(app, monkeypatch):
    load_dev(monkeypatch, "hello")
    write_cache(entry("hello"), entry("zeta", "Zeta"), entry("alpha", "Alpha", recommended=True, network=("x.org",)),
                entry("future", "Future", requires=">=1.99"))
    tab = PluginsTab(app)
    assert list(tab.available) == ["alpha", "future", "zeta"]           # hello is installed; recommended first, then by name
    assert "Recommended" in all_text(tab.available["alpha"]) and "Contacts: x.org" in all_text(tab.available["alpha"])
    assert tab.available["alpha"].install_button.isEnabled()
    assert not tab.available["future"].install_button.isEnabled()
    assert tab.catalog.plugins_page == "https://example.org/all/"


def test_catalog_install_checks_download_and_hash_and_asks_about_updates(app, tmp_path, monkeypatch, auto_answers):
    archive = zip_plugin(tmp_path)
    installed = loader.plugins_dir() / "hello" / "plugin.toml"
    write_cache(entry("hello", sha256="2" * 64))
    tab = PluginsTab(app)
    monkeypatch.setattr(installer, "download", Mock(side_effect=installer.InstallError("offline")))
    tab.available["hello"].install_button.click()
    idle(tab)
    assert "offline" in tab.plugin_status.text() and not installer.pending_restart()

    calls = fake_download(monkeypatch, archive)
    tab.available["hello"].install_button.click()
    idle(tab)
    assert "checksum" in tab.plugin_status.text() and tab.plugin_status.property("tone") == "error"
    assert not installed.exists() and not installer.pending_restart() and "hello" in tab.available

    write_cache(entry("hello", sha256=sha(archive), size=archive.stat().st_size))
    tab = PluginsTab(app)
    auto_answers.yes = True
    calls.clear()
    tab.available["hello"].install_button.click()
    assert not tab.check_button.isEnabled()
    idle(tab)
    assert calls == [("https://example.org/hello-0.1.0.smplugin", archive.stat().st_size)]
    assert installed.is_file() and "hello" in tab.rows and "hello" not in tab.available
    assert not installer.pending_restart() and tab.check_button.isEnabled()      # new: started at once
    assert "is installed and ready" in tab.plugin_status.text()
    assert auto_answers.what == ["the plugin hello fixture"] and updates.auto_choice("hello") is True

    installer._changed.clear()
    load_plugins()
    row = PluginsTab(app).rows["hello"]
    assert row.auto_check.isChecked()
    row.auto_check.setChecked(False)
    assert updates.auto_choice("hello") is False


class CatalogServer:
    def __init__(self):
        self.body, self.status = b"", 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(outer.body)))
                self.end_headers()
                self.wfile.write(outer.body)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/index.json"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server(monkeypatch):
    s = CatalogServer()
    monkeypatch.setenv(catalog.CATALOG_ENV, s.url)
    yield s
    s.close()


def test_check_refreshes_the_list_and_preserves_it_when_too_new(app, server):
    tab = PluginsTab(app)
    assert not tab.available
    server.body = json.dumps(catalog_json(entry("hello"))).encode()
    tab.check_button.click()
    idle(tab)
    assert list(tab.available) == ["hello"] and "up to date" in tab.plugin_status.text()
    assert (loader.plugins_dir() / catalog.CACHE_NAME).is_file()

    server.body = json.dumps(catalog_json(schema=2)).encode()
    tab.check_button.click()
    idle(tab)
    assert tab.plugin_status.text() == "Update SlideMage to see plugins." and list(tab.available) == ["hello"]


def test_check_for_plugins_offline_keeps_the_cache(app, monkeypatch):
    write_cache(entry("hello"))
    monkeypatch.setenv(catalog.CATALOG_ENV, "http://127.0.0.1:9/index.json")
    tab = PluginsTab(app)
    tab.check_button.click()
    idle(tab)
    assert "Could not load the plugin list" in tab.plugin_status.text() and "last list is shown" in tab.plugin_status.text()
    assert tab.plugin_status.property("tone") == "error" and list(tab.available) == ["hello"]


def test_plugins_page_link(app, monkeypatch):
    opened = []
    monkeypatch.setattr(settings_plugins.QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url.toString())))
    tab = PluginsTab(app)
    tab.page_button.click()
    write_cache(entry("hello"))
    tab = PluginsTab(app)
    tab.page_button.click()
    assert opened == ["https://slidemage.org/plugins/", "https://example.org/all/"]


# -- the tab's order and density


def test_extensions_sections_are_ordered_and_pick_their_own_file_kinds(app, monkeypatch):
    dialog = Mock(return_value=("", ""))
    monkeypatch.setattr(settings_plugins.QFileDialog, "getOpenFileName", dialog)
    tab = PluginsTab(app)
    tab.show()
    headings = [label for label in tab.findChildren(QLabel) if label.objectName() == q.SHEET_SECTION]
    headings.sort(key=lambda label: label.mapTo(tab, label.rect().topLeft()).y())
    assert [label.text() for label in headings] == ["Themes", "Citation formats", "Plugins"]
    for button in (tab.theme_file_button, tab.citation_file_button, tab.file_button):
        button.click()
    assert [call.args[3] for call in dialog.call_args_list] == [
        "SlideMage themes (*.smtheme)", "SlideMage citation formats (*.smcite)", "SlideMage plugins (*.smplugin)",
    ]

def test_a_status_scrolls_up_to_where_it_is_shown(app, qapp):
    tab = PluginsTab(app)
    area = QScrollArea()
    area.setWidget(tab)
    area.resize(700, 120)
    area.show()
    qapp.processEvents()
    assert not tab.status.isVisibleTo(tab)
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    assert area.verticalScrollBar().value() > 0
    tab._say("Done.")
    assert area.verticalScrollBar().value() == 0 and tab.status.isVisibleTo(tab)
    tab._say("")
    assert not tab.status.isVisibleTo(tab)
    area.close()


def test_check_for_updates_leaves_the_tab_where_it_is(app, qapp, monkeypatch):
    """The check says what it does under the Plugins heading, so it does not scroll up to the status line (user,
    2026-12-06); its button is a real button next to "Explore plugins on SlideMage.org"."""
    write_cache(entry("hello"))
    monkeypatch.setenv(catalog.CATALOG_ENV, "http://127.0.0.1:9/index.json")
    tab = PluginsTab(app)
    area = QScrollArea()
    area.setWidget(tab)
    area.resize(700, 160)
    area.show()
    qapp.processEvents()
    bar = area.verticalScrollBar()
    bar.setValue(bar.maximum())
    where = bar.value()
    assert where > 0 and tab.page_button.text() == "Explore plugins on SlideMage.org"
    tab.check_button.click()
    assert tab.check_button.text() == "Checking…" and "Checking for updates" in tab.plugin_status.text()
    idle(tab)
    qapp.processEvents()
    assert bar.value() == where and tab.plugin_status.text() and not tab.status.isVisibleTo(tab)
    assert tab.check_button.text() == "Check for updates" and tab.check_button.isEnabled()
    area.close()



def scrolled(tab, qapp, height=160):
    """`tab` in a scroll area `height` high, scrolled to the bottom: (area, its scroll bar, the value)."""
    area = QScrollArea()
    area.setWidget(tab)
    area.resize(700, height)
    area.show()
    qapp.processEvents()
    bar = area.verticalScrollBar()
    bar.setValue(bar.maximum())
    assert bar.value() > 0
    return area, bar, bar.value()


def _theme_package(tmp_path):
    from test_theme_sources import ASSET
    path = tmp_path / ASSET.name
    path.write_bytes(ASSET.read_bytes())
    return path


def _citation_package(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import make_citation_package
    folder = tmp_path / "src" / "sample-format"
    shutil.copytree(Path(__file__).parent / "fixtures" / "citation_package" / "sample-format", folder)
    return make_citation_package.pack(folder, tmp_path / "dist")


@pytest.mark.parametrize("kind", ["plugin", "theme", "citation"])
def test_installing_from_a_file_leaves_the_tab_where_it_is(app, qapp, tmp_path, monkeypatch, kind):
    """What an install from a file does and did is said under its section's heading, and the tab stays scrolled
    where the user clicked (user, 2026-12-07: each trial build of a plugin threw them back to the top)."""
    archive = {"plugin": zip_plugin, "theme": _theme_package, "citation": _citation_package}[kind](tmp_path)
    monkeypatch.setattr(settings_plugins.QFileDialog, "getOpenFileName", lambda *a, **kw: (str(archive), ""))
    answer(monkeypatch, True)
    tab = PluginsTab(app)
    button, line, done = {
        "plugin": (tab.file_button, tab.plugin_status, "hello fixture 0.1.0 is installed and ready."),
        "theme": (tab.theme_file_button, tab.theme_status, "is installed"),
        "citation": (tab.citation_file_button, tab.citation_status, "is installed"),
    }[kind]
    area, bar, _ = scrolled(tab, qapp)
    bar.setValue(max(1, button.mapTo(tab, button.rect().topLeft()).y() - 20))   # the section's heading in view
    where = bar.value()
    button.setFocus()                       # as after a real click: disabling it while the job runs moves focus
    button.click()
    assert "Installing" in line.text() and not button.isEnabled()
    idle(tab)
    qapp.processEvents()
    assert done in line.text() and line.isVisibleTo(tab) and line.property("tone") == ""
    assert bar.value() == where and not tab.status.isVisibleTo(tab) and not tab.busy.isVisibleTo(tab)
    assert button.hasFocus()                # given back once the job is over
    others = {tab.theme_status, tab.citation_status, tab.plugin_status} - {line}
    assert not any(other.isVisibleTo(tab) for other in others)

    bad = tmp_path / f"bad{archive.suffix}"
    bad.write_bytes(b"not a zip")
    tab.install_from_file(bad)
    assert "not a valid zip" in line.text() and line.property("tone") == "error" and bar.value() == where
    area.close()


@pytest.mark.parametrize("loaded", [True, False])
def test_removing_a_plugin_leaves_the_tab_where_it_is(app, qapp, tmp_path, monkeypatch, loaded):
    """Remove rebuilds the rows and the restart banner appears above them: the Plugins section stays where it was
    on screen (user, 2026-12-10: removing a plugin threw the tab back up)."""
    installer.install(zip_plugin(tmp_path))
    installer._changed.clear()
    if loaded:
        load_plugins()
    answer(monkeypatch, True)
    app.project = ProjectContext.at(app.project.root)
    app.set_dark_mode = app.set_autosave = app.set_tab_width_chars = app.set_hover_help = lambda *args: None
    sheet = SettingsSheet(app, tab=PLUGINS)
    sheet._plugins_area.setFixedHeight(220)
    sheet.show()
    sheet.activateWindow()
    qapp.processEvents()
    tab, bar = sheet.plugins, sheet._plugins_area.verticalScrollBar()

    def on_screen() -> int:
        return tab.plugins_heading.mapTo(tab, tab.plugins_heading.rect().topLeft()).y() - bar.value()

    button = tab.rows["hello"].remove_button
    bar.setValue(max(1, button.mapTo(tab, button.rect().topLeft()).y() - 60))
    where = on_screen()
    button.setFocus()
    button.click()
    qapp.processEvents()
    assert "is removed" in tab.plugin_status.text() and tab.banner.isVisibleTo(tab)
    assert on_screen() == where
    sheet.close()


def test_a_change_waiting_for_a_restart_is_offered_under_the_plugins_too(app, qapp, monkeypatch):
    """The restart banner is at the top; the Plugins section offers the restart too, so nothing scrolls there."""
    load_dev(monkeypatch, "hello")
    left = []
    tab = PluginsTab(app, left.append)
    assert not tab.plugin_restart.isVisibleTo(tab)
    area, bar, where = scrolled(tab, qapp)
    tab.rows["hello"].enable_check.setChecked(False)
    qapp.processEvents()
    assert installer.pending_restart() and bar.value() == where
    assert tab.banner.isVisibleTo(tab) and tab.plugin_restart.isVisibleTo(tab)
    tab.plugin_restart_button.click()
    assert len(left) == 1
    tab.refresh()                           # a later rebuild (an install, a check) does not scroll up either
    qapp.processEvents()
    assert bar.value() == where and tab.plugin_restart.isVisibleTo(tab)
    area.close()


def test_a_job_started_in_one_section_ends_in_it(app, tmp_path, monkeypatch):
    """A result goes to the section the job started in, even when the user acted in another one meanwhile."""
    gate, real = threading.Event(), installer.install

    def install(*args, **kwargs):
        gate.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(installer, "install", install)
    answer(monkeypatch, True)
    tab = PluginsTab(app)
    tab.install_from_file(zip_plugin(tmp_path))
    tab._at(tab.theme_status)
    gate.set()
    idle(tab)
    assert "is installed" in tab.plugin_status.text() and not tab.theme_status.text()

def test_opening_for_a_plugin_scrolls_to_the_plugins(app, qapp):
    app.project = ProjectContext.at(app.project.root)
    app.set_dark_mode = app.set_autosave = app.set_tab_width_chars = app.set_hover_help = lambda *args: None
    sheet = SettingsSheet(app, tab=PLUGINS, focus=PLUGIN_LIST)
    assert sheet.current_tab() == PLUGINS
    assert sheet._tabs.tabText(sheet._tabs.currentIndex()) == "Extensions"
    sheet._plugins_area.setFixedHeight(120)
    sheet.show()
    qapp.processEvents()
    wait_until(lambda: sheet._plugins_area.verticalScrollBar().value() > 0)
    bar = sheet._plugins_area.verticalScrollBar()
    assert bar.value() == min(sheet.plugins.plugins_heading.y(), bar.maximum())
    sheet.close()


def test_help_opens_the_top_and_a_plugin_request_the_plugins(qapp, monkeypatch, tmp_path):
    window = build_window(monkeypatch, ProjectContext.at(make_project(monkeypatch, tmp_path / "proj")))
    opened = Mock()
    monkeypatch.setattr(window, "open_settings", opened)
    assert window.commands.run("plugins", window)
    opened.assert_called_once_with(PLUGINS)
    opened.reset_mock()
    window.open_plugins()
    opened.assert_called_once_with(PLUGINS, focus=PLUGIN_LIST)

# -- updating without asking


def test_update_stages_the_new_release_without_asking_again(app, tmp_path, monkeypatch, auto_answers):
    installer.install(zip_plugin(tmp_path))
    installer._changed.clear()
    load_plugins()
    write_cache(entry("hello", version="0.1.0"))
    assert PluginsTab(app).rows["hello"].update_button is None
    new = zip_plugin(tmp_path, version="0.2.0")
    write_cache(entry("hello", version="0.2.0", sha256=sha(new), size=new.stat().st_size))
    fake_download(monkeypatch, new)
    tab = PluginsTab(app)
    tab.rows["hello"].update_button.click()
    idle(tab)
    base = loader.plugins_dir()
    assert 'version = "0.1.0"' in (base / "hello" / "plugin.toml").read_text()
    assert 'version = "0.2.0"' in (base / ".pending" / "hello" / "plugin.toml").read_text()
    assert "starts after a restart" in tab.rows["hello"].state_chip.text()
    assert tab.rows["hello"].update_button is None and not auto_answers.what


def test_a_row_says_when_another_extension_keeps_its_manual_slides_out(app, monkeypatch):
    load_dev(monkeypatch, "hello")
    notes = {"plugin-hello": "Its manual slides are not added to the manual: the Other plugin 1.0.0 uses the same "
                             "slide ids (3b..)."}
    monkeypatch.setattr(settings_plugins.extension_sync, "block_clash_notes", lambda root: notes)
    tab = PluginsTab(app)
    tab._apply_block_notes()
    row = tab.rows["hello"]
    assert row.block_note_label is not None and "the Other plugin 1.0.0" in row.block_note_label.text()
    notes.clear()
    tab._apply_block_notes()
    assert row.block_note_label is None
