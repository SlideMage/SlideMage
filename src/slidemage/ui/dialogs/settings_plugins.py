# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings → Extensions: what can be added to SlideMage. Themes and citation formats first, because every user needs
them, then the plugins: the ones on this computer, the catalog's. Each section has its own way to add from a file.

The tab is meant to be read at a glance: a row is a title line with its buttons at the right and its facts below,
close together; each section's actions sit on its heading line.

* Installed: one row per plugin SlideMage found at start (session.loaded(), failed and disabled ones too) with its
  state, what it needs and what it contacts on the network, an enable switch, Remove (a plugin installed through
  SlideMage, not a development copy) and Update (when the cached catalog has a newer release this SlideMage can
  run). A plugin installed or removed since the start has a row too, saying it begins or ends with the next start.
  "Add from GitHub…" on the Plugins heading takes owner/name, as for themes (plugins/sources.py); such a plugin's
  row names its repository and says why its last update check failed; it is updated from there only.
* "Check for updates" on the Plugins heading fetches the catalog (new plugins and citation formats, updates of
  the plugins from it) and asks each GitHub plugin's repository, on a thread, in one go: every plugin with a newer
  release gets "Update to …" on its row. It says what it found on a line under the heading and leaves the tab
  scrolled where it is (user, 2026-12-06: a per-row check for GitHub plugins only was inconsistent).
* Available: the catalog's plugins that are not installed, with Install. The list comes from the cache when the
  tab is built; "Check for updates" fetches it again. Building the tab never touches the network.
* Themes: the theme packages installed on this computer (themes.py, docs/THEME_PACKAGE.md: a template packaged on
  its own), each with Remove. A theme takes effect at once, no restart: it is a template a deck chooses by its key.
  "Add from GitHub…" takes owner/name and installs the repository's newest eligible release with the GitHub
  token of Settings → General (theme_sources.py); such a theme's row names its repository, says why its last update
  check failed, and has "Check for update".
* Citation formats: the citation format packages installed on this computer (citations.py,
  docs/CITATION_PACKAGE.md: a format for \\SMCitationFormat, packaged on its own), the third category, with the
  same rows and buttons as the themes (Remove, Check for update, "Add from GitHub…"; the file button
  takes a .smcite; citation_sources.py). Also at once, no restart.
* Install from file…: a .smplugin that is not from the catalog. It is read first (installer.peek) and the user is
  asked, with the plugin's name, version and network lines, because the plugin runs with their rights. Themes' and
  citation formats' "Add from file…" take a .smtheme (prepare_theme_file: its theme.toml is shown first, then
  themes.install_file checks it) and a .smcite. Every install unpacks on a worker (_start), after the questions.

Every change takes effect after a restart (the plugins load once, before the window exists), so the tab says so and
offers "Restart now". Failures are captions, never exceptions: InstallError and CatalogError have sentences meant
for the user, and anything else a worker raises is shown the same way.
"""
from __future__ import annotations

import logging
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import NamedTuple, Optional

from PySide6.QtCore import QEvent, QPoint, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QApplication, QScrollArea, QVBoxLayout, QWidget)

from ... import (citation_sources, citations, deck_snapshot, extension_sync, manual_renders, open_path, packages,
                 slide_templates, theme_export, theme_source_folder, theme_sources, themes, updater)
from ...plugins import catalog, installer, loader, session, sources as plugin_sources, updates
from ...plugins.catalog import (Catalog, CatalogCitation, CatalogPlugin, CatalogError, CatalogTooNew,
                                  CitationRelease, Release)
from ...plugins.loader import LoadedPlugin
from ...plugins.manifest import Manifest, parse_version
from ...tex_needs import Needs, describe
from .. import background, tex_needs_ui
from ..kit import kit_qss as q
from ..kit.flow import title_line
from ..kit.tokens import SPACE
from ..kit.widgets import (BusyIndicator, Button, Card, Chip, ModalSheet, Page, Surface, breakable, caption,
                           clear_layout, row, section_rule)

log = logging.getLogger(__name__)

PLUGINS_PAGE = "https://slidemage.org/plugins/"
EXPLORE_PLUGINS = "Explore plugins on SlideMage.org"
WITHDRAWN_NOTE = "Withdrawn from the plugin list: update or remove it"
STATE_TONES = {"loaded": "ok", "disabled": "muted", "failed": "error", "incompatible": "warning"}
PLUGIN_FILES = "SlideMage plugins (*.smplugin)"
THEME_FILES = "SlideMage themes (*.smtheme)"
CITATION_FILES = "SlideMage citation formats (*.smcite)"
SECTION_GAP = SPACE.s_2xl  # px above and below the rule between two sections, on top of the page's own spacing
LIST_GAP = SPACE.xs        # px between the rows of a list
LONG_STATE = 28     # characters: a longer state chip gets a line of its own, so the title line keeps its buttons


class TextSheet(ModalSheet):
    """A read-only text in a sheet: the traceback of a plugin that failed to load."""

    def __init__(self, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(title, parent, width=640)
        self.view = QPlainTextEdit(text)
        self.view.setReadOnly(True)
        self.view.setMinimumHeight(240)
        self._root.insertWidget(2, self.view, 1)
        self.add_button("Close", kind="primary", role="accept")


def download_release(release: Release) -> Path:
    """Download `release` into a folder of its own (a worker thread's job). The folder is the result; the caller
    hands it to install_downloaded, which deletes it."""
    folder = Path(tempfile.mkdtemp(prefix="slidemage-plugin-"))
    try:
        installer.download(release.url, folder / "plugin.smplugin", expected_size=release.size)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


CATALOG_ARCHIVE = "citation.smcite"


def download_citation(release: CitationRelease) -> Path:
    """Download the catalog's citation `release` into a folder of its own (a worker thread's job); the caller
    installs it and deletes the folder."""
    folder = Path(tempfile.mkdtemp(prefix="slidemage-citation-"))
    try:
        installer.download(release.url, folder / CATALOG_ARCHIVE, expected_size=release.size)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def download_and_install(release: Release) -> Manifest:
    """download_release, then install_downloaded: a worker thread's job. Raises InstallError."""
    return install_downloaded(download_release(release), release)


def install_downloaded(folder: Path, release: Release) -> Manifest:
    """Install what download_release fetched when its SHA-256 is the one the catalog promised, then delete the
    folder. Raises InstallError."""
    try:
        return installer.install(folder / "plugin.smplugin", expected_sha256=release.sha256)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class FileInstall(NamedTuple):
    """A package file the user has seen and accepted: `work()` unpacks and installs it (a worker's job), `text`
    says it is done."""
    manifest: object
    work: Callable[[], object]
    text: str

    def end(self, error: Exception | None, say: Callable[[str, bool], None]) -> bool:
        """Say how `work` ended, in the caller's `say(text, error)`. Whether it installed."""
        if error is not None and not isinstance(error, (installer.InstallError, themes.ThemeError,
                                                        citations.CitationError)):
            log.error("install failed", exc_info=error)
        say(str(error) if error is not None else self.text, error is not None)
        return error is None


def prepare_file(parent: QWidget, path: Path, say: Callable[[str, bool], None]) -> FileInstall | None:
    """What installing the .smplugin, .smtheme or .smcite `path` would do, after the user has seen what it is (a
    plugin from a file is not from the catalog and runs with their rights). `say(text, error)` receives what to tell
    the user when there is nothing to install (a refusal or a "no")."""
    if path.suffix.lower() == themes.PACKAGE_SUFFIX:
        return prepare_theme_file(parent, path, say)
    if path.suffix.lower() == citations.PACKAGE_SUFFIX:
        return prepare_citation_file(parent, path, say)
    try:
        manifest = installer.peek(path)
        expected = _sidecar_sha256(path)
    except (installer.InstallError, OSError) as exc:
        say(str(exc), True)
        return None
    if not _confirm_file(parent, manifest):
        say("", False)
        return None
    return FileInstall(manifest, partial(installer.install, path, expected_sha256=expected),
                       f"{manifest.name} {manifest.version} is installed. It starts after a restart.")


def _confirm_file(parent: QWidget, manifest: Manifest) -> bool:
    net = "\n".join(f"  {line}" for line in manifest.network) if manifest.network else "  nothing"
    text = (f"This plugin is not from the SlideMage plugin list. It runs with your rights.\n\n"
            f"{manifest.name} {manifest.version}\n{manifest.summary}\n\nIt contacts on the network:\n{net}\n\n"
            "Install it only if you trust where it came from.")
    text = _with_tex(text, manifest.tex_needs)
    return QMessageBox.question(parent, "Install plugin from file", text) == QMessageBox.StandardButton.Yes


def _sidecar_sha256(path: Path) -> str | None:
    """The SHA-256 of `path`'s `<name>.sha256` file when there is one, after checking `path` against it. Raises
    InstallError (no checksum in it, or a file that does not match)."""
    sidecar = Path(str(path) + ".sha256")
    if not sidecar.is_file():
        return None
    expected = installer.read_sha256_file(sidecar)
    if expected is None:
        raise installer.InstallError(f"{sidecar.name} does not hold a SHA-256 checksum.")
    if installer.sha256_of(path) != expected:
        raise installer.InstallError(f"{path.name} does not match {sidecar.name} (SHA-256); nothing was installed.")
    return expected


def prepare_theme_file(parent: QWidget, path: Path, say: Callable[[str, bool], None]) -> FileInstall | None:
    """The install of the theme package `path` (a .smtheme) after the user has seen its theme.toml."""
    try:
        manifest = themes.peek(path)
        expected = _sidecar_sha256(path)
    except (themes.ThemeError, installer.InstallError, OSError) as exc:
        say(str(exc), True)
        return None
    if not _confirm_theme(parent, manifest):
        say("", False)
        return None
    return FileInstall(manifest, partial(themes.install_file, path, expected_sha256=expected),
                       f"The theme {manifest.name} {manifest.version} is installed. Choose the template "
                       f"{manifest.id!r} in a deck's settings to use it.")


def _confirm_package(parent: QWidget, manifest: packages.PackageManifest, kind: packages.PackageKind,
                     title: str, key_label: str, explanation: str, repository: str = "") -> bool:
    current = next((item for item in packages.installed(kind) if item.key == manifest.id), None)
    replaces = (f"\n\nIt replaces the installed version {current.manifest.version}." if current and current.manifest
                else f"\n\nIt replaces the installed {kind.name} of that key." if current else "")
    origin = f" from {repository}" if repository else ""
    updates = "SlideMage offers its updates from that repository. " if repository else ""
    text = (f"Install the {kind.name} {manifest.name} {manifest.version}{origin}?\n{manifest.summary}\n\n"
            f"{key_label}: {manifest.id}\nAuthor: {manifest.author}\nLicense: {manifest.license}{replaces}\n\n"
            f"{updates}{explanation}")
    text = _with_tex(text, getattr(manifest, "tex_needs", None))
    return QMessageBox.question(parent, title, text) == QMessageBox.StandardButton.Yes


def _confirm_theme(parent: QWidget, manifest: themes.ThemeManifest) -> bool:
    return _confirm_package(parent, manifest, themes.KIND, "Install theme from file", "Template key",
                            "A theme is a slide template; it runs no program. A project's own copy of the same "
                            "template still wins.")


def prepare_citation_file(parent: QWidget, path: Path, say: Callable[[str, bool], None]) -> FileInstall | None:
    """The install of the citation package `path` (a .smcite) after the user has seen its citation.toml."""
    try:
        manifest = citations.peek(path)
        expected = _sidecar_sha256(path)
    except (citations.CitationError, installer.InstallError, OSError) as exc:
        say(str(exc), True)
        return None
    if not _confirm_citation(parent, manifest):
        say("", False)
        return None
    return FileInstall(manifest, partial(citations.install_file, path, expected_sha256=expected),
                       _citation_installed(manifest))


def _citation_installed(manifest: citations.CitationManifest, repository: str = "") -> str:
    origin = f" from {repository}" if repository else ""
    return (f"The citation format {manifest.name} {manifest.version} is installed{origin}. A template or deck uses it "
            f"with \\renewcommand{{\\SMCitationFormat}}{{{manifest.id}}}.")


def _confirm_citation(parent: QWidget, manifest: citations.CitationManifest, repository: str = "") -> bool:
    return _confirm_package(parent, manifest, citations.KIND, "Install citation format", "Key",
                            "A citation format is a TeX file that sets how references look; it runs no program. A "
                            "project's own copy of the same file still wins.", repository)


NOTES_LIMIT = 1500       # characters of a release's notes in the update offer
AUTO_UPDATE_TIP = ("Install new versions when SlideMage finds them at a start, without asking. Off: SlideMage "
                   "asks each time (Install now, Not now, Skip this version).")


def _release_notes(body: str, page_url: str) -> str:
    notes = body.strip() or "The release has no notes."
    if len(notes) > NOTES_LIMIT:
        notes = notes[:NOTES_LIMIT].rstrip() + f"…\n\nThe full notes: {page_url}"
    return notes


def _ask_package_update(parent: QWidget, offer: theme_sources.Offer, kind: packages.PackageKind,
                        subject: str, file: str, major_note: str) -> str:
    release = offer.fetched.release
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(f"{kind.name.capitalize()} update available")
    box.setText(f"The {kind.name} {offer.name} {release.version} is available (you have {offer.installed_version}).")
    notes = _release_notes(release.body, release.page_url)
    major = major_note if offer.major else ""
    box.setInformativeText(f"{major}{notes}\n\nFrom {release.repository}. Decks using the {subject} {offer.key!r} "
                           f"get the new version; a project's own copy of the {file} still wins.")
    install = box.addButton("Install now", QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
    skip = box.addButton("Skip this version", QMessageBox.ButtonRole.ActionRole)
    box.setDefaultButton(install)
    box.setEscapeButton(later)
    box.exec()
    return {install: "install", skip: "skip"}.get(box.clickedButton(), "later")


def ask_plugin_update(parent: QWidget, name: str, installed_version: str, release: Release) -> str:
    """"install", "later" or "skip": the offer of a newer release (catalog or plugin_sources.GitHubUpdate) of the
    plugin `name` (2026-11-16: the short notice of before was easy to miss, and an outdated Claude plugin kept telling Claude that \\vbox to 0pt
    blocks were protected long after SlideMage had stopped protecting them). It stays until it is answered."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Plugin update available")
    box.setText(f"{name} {release.version} is available (you have {installed_version}).")
    if isinstance(release, plugin_sources.GitHubUpdate):
        notes = f"{_release_notes(release.notes, release.notes_url)}\n\nFrom {release.repository}. "
        checked = "the release's"
    else:
        notes = f"What changed: {release.notes_url}\n\n" if release.notes_url else ""
        checked = "the plugin list's"
    box.setInformativeText(f"{notes}The update is checked against {checked} SHA-256 and takes effect after a "
                           "restart. Settings → Extensions can install updates of this plugin automatically.")
    install = box.addButton("Install now", QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
    skip = box.addButton("Skip this version", QMessageBox.ButtonRole.ActionRole)
    box.setDefaultButton(install)
    box.setEscapeButton(later)
    box.exec()
    return {install: "install", skip: "skip"}.get(box.clickedButton(), "later")


def ask_restart(parent: QWidget, installed: list[str]) -> bool:
    """Whether to restart now: the "name version" texts in `installed` are in place but start only with the next
    start of SlideMage. It stays until it is answered."""
    one = len(installed) == 1
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("Restart needed")
    box.setText(f"{', '.join(installed)} {'is' if one else 'are'} installed. Restart SlideMage to use "
                f"{'it' if one else 'them'}.")
    box.setInformativeText("Until then the previous version keeps running.")
    now = box.addButton("Restart now", QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(now)
    box.setEscapeButton(later)
    box.exec()
    return box.clickedButton() is now


def ask_auto_update(parent: QWidget, what: str) -> bool:
    """After an install: should later releases of `what` ("the plugin Claude") be installed without asking?"""
    return QMessageBox.question(
        parent, "Update automatically?",
        f"Install new versions of {what} automatically when SlideMage finds them at a start?\n\n"
        "With No, SlideMage asks each time. You can change this on its row in Settings → Extensions.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


def ask_theme_update(parent: QWidget, offer: theme_sources.Offer) -> str:
    """"install", "later" or "skip": the offer of a newer release of a theme from GitHub, with its notes."""
    return _ask_package_update(parent, offer, themes.KIND, "template", "template",
                               "This is a new major version: the theme's author marks it as a change that may "
                               "alter how your slides look.\n\n")


def ask_citation_update(parent: QWidget, offer: theme_sources.Offer) -> str:
    """"install", "later" or "skip": the offer of a newer release of a citation format from GitHub, with its notes."""
    return _ask_package_update(parent, offer, citations.KIND, "format", "file",
                               "This is a new major version: the author marks it as a change that may alter "
                               "how your references look.\n\n")


def _confirm_github_theme(parent: QWidget, fetched: theme_sources.Fetched) -> bool:
    return _confirm_package(parent, fetched.manifest, themes.KIND, "Add theme from GitHub", "Template key",
                            "A theme is a slide template; it runs no program.", fetched.release.repository)


def _confirm_github_plugin(parent: QWidget, fetched: plugin_sources.Fetched) -> bool:
    manifest = fetched.manifest
    net = "\n".join(f"  {line}" for line in manifest.network) if manifest.network else "  nothing"
    replaces = ("\n\nIt replaces the installed plugin of that id."
                if installer.current_folder(manifest.id).is_dir() else "")
    text = (f"Install the plugin {manifest.name} {manifest.version} from {fetched.release.repository}?\n"
            f"{manifest.summary}\n\nAuthor: {manifest.author}\nLicense: {manifest.license}{replaces}\n\n"
            "This plugin is not from the SlideMage plugin list. It runs with your rights, and SlideMage offers its "
            f"updates from that repository.\n\nIt contacts on the network:\n{net}\n\n"
            "Install it only if you trust that repository.")
    text = _with_tex(text, manifest.tex_needs)
    return QMessageBox.question(parent, "Add plugin from GitHub", text) == QMessageBox.StandardButton.Yes


def pick_plugin_file(parent: QWidget) -> Path | None:
    path, _ = QFileDialog.getOpenFileName(
        parent, "Install a plugin, theme or citation format", "",
        "SlideMage plugins, themes and citation formats (*.smplugin *.smtheme *.smcite);;"
        "SlideMage plugins (*.smplugin);;SlideMage themes (*.smtheme);;SlideMage citation formats (*.smcite)")
    return Path(path) if path else None


def _pick_file(parent: QWidget, title: str, files: str) -> Path | None:
    path, _ = QFileDialog.getOpenFileName(parent, title, "", files)
    return Path(path) if path else None


def kind_of(manifest) -> str:
    """"plugin", "theme" or "citation format": what `manifest` belongs to, for the TeX needs question."""
    if isinstance(manifest, themes.ThemeManifest):
        return "theme"
    if isinstance(manifest, citations.CitationManifest):
        return "citation format"
    return "plugin"


def tex_line(needs: Needs) -> str:
    """"Needs TeX packages a, b; ..." for a row or a confirmation, "" when it declares none."""
    text = describe(needs)
    return f"Needs {text}; SlideMage offers to install missing TeX packages." if text else ""


def _with_tex(text: str, needs: Needs | None) -> str:
    line = tex_line(needs) if needs else ""
    return f"{text}\n\n{line}" if line else text


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def network_line(network: tuple[str, ...]) -> str:
    return "Contacts: " + "; ".join(network) if network else "Contacts nothing on the network"


def _facts_line(needs: tuple[str, ...], network: tuple[str, ...]) -> str:
    """What a plugin needs and what it contacts, in one line."""
    return " · ".join((["Needs: " + "; ".join(needs)] if needs else []) + [network_line(network)])


def _newer(release: Release, installed: Manifest) -> bool:
    try:
        return parse_version(release.version) > parse_version(installed.version)
    except ValueError:
        return False


class CheckResult(NamedTuple):
    """What "Check for updates" found: the catalog (or why not), the GitHub plugins' newer releases (downloaded,
    checked) and why a repository could not be read, by plugin id."""
    catalog: Catalog | None
    catalog_error: Exception | None
    offers: list
    errors: dict[str, str]


def _check_everything(loaded: list[LoadedPlugin]) -> CheckResult:
    """The catalog and every GitHub plugin's repository: a worker thread's job. A failed catalog does not stop
    the GitHub checks, and the other way round."""
    fresh, failure = None, None
    try:
        fresh = catalog.fetch()
    except Exception as exc:            # CatalogError (CatalogTooNew too) or anything else: said, not raised
        failure = exc
    offers, errors = updates.check_github(loaded)
    return CheckResult(fresh, failure, offers, errors)


def _check_package_update(sources, key: str, repository: str, installed_version: str):
    """Record a manual check's result just as the scheduled check does, before returning to the GUI thread."""
    try:
        found = sources.newest_eligible(repository, key=key, newer_than=installed_version)
    except sources.SourceError as exc:
        sources.record_check(key, str(exc))
        raise
    sources.record_check(key, "")
    return found


class _ListRow(Card):
    """A row of the tab's lists, tighter than a Card's default."""

    def __init__(self) -> None:
        super().__init__()
        # Compact catalog rows keep 8 px edges for dense extension lists.
        self.layout().setContentsMargins(SPACE.md, SPACE.md, SPACE.md, SPACE.md)
        self.layout().setSpacing(SPACE.s_2xs)

    def add_title_line(self, left: list[QWidget], buttons: list[QWidget]) -> None:
        """`left` at the left, `buttons` at the right; where the sheet is too narrow for both, the buttons wrap onto
        the lines below (they were cut off at the right edge before). What is on the left stays on one line (a
        wrapping caption squeezed by the buttons was cut to an unreadable sliver)."""
        for widget in left:
            if isinstance(widget, QLabel):
                widget.setWordWrap(False)
        self.layout().addWidget(title_line(left, buttons))

    manifest = None                     # the installed package's manifest, for the TeX needs check
    owner = ""                          # extension_sync.Extension.owner ("plugin-ollama"), for the block clash note
    block_note_label: QLabel | None = None
    tex_note: QWidget | None = None
    tex_label: QLabel | None = None
    tex_button: Button | None = None

    def set_block_note(self, text: str) -> None:
        """Say why the package's manual slides are left out (another installed extension has their id block);
        "" removes the note."""
        if self.block_note_label is not None:
            self.layout().removeWidget(self.block_note_label)
            self.block_note_label.deleteLater()
            self.block_note_label = None
        if text:
            self.block_note_label = caption(text, "error")
            self.layout().addWidget(self.block_note_label)

    def set_tex_missing(self, text: str, install: Callable[[], None] | None) -> None:
        """Say which of the package's TeX needs this computer lacks ("" removes the note); `install` offers them."""
        if self.tex_note is not None:
            self.layout().removeWidget(self.tex_note)
            self.tex_note.deleteLater()
            self.tex_note = self.tex_label = self.tex_button = None
        if not text:
            return
        self.tex_label = caption(f"Missing on this computer: {text}", "error")
        parts: list[QWidget] = [self.tex_label, Surface()]
        if install is not None:
            self.tex_button = Button("Install…", compact=True)
            self.tex_button.clicked.connect(install)
            parts.append(self.tex_button)
        self.tex_note = row(*parts, stretch=1)
        self.layout().addWidget(self.tex_note)


class InstalledRow(_ListRow):
    """One plugin of the Installed list. The controls are attributes so the tab (and its tests) can reach them."""

    def __init__(self, tab: PluginsTab, plugin: LoadedPlugin | None, found: loader.Found | None,
                 update: tuple[str, Release | plugin_sources.GitHubUpdate] | None, withdrawn: bool = False) -> None:
        super().__init__()
        manifest = plugin.manifest if plugin else found.manifest
        self.manifest = manifest
        source = plugin.source if plugin else found.source
        self.plugin_id = plugin.id if plugin else found.id
        self.owner = f"plugin-{self.plugin_id}"
        self.enable_check: QCheckBox | None = None
        self.remove_button: Button | None = None
        self.update_button: Button | None = None
        self.details_button: Button | None = None
        self.auto_check: QCheckBox | None = None
        self.source_label: QLabel | None = None
        self.check_error_label: QLabel | None = None
        self.source = plugin_sources.read_source(self.plugin_id) if source == "installed" else None
        layout = self.layout()

        title = QLabel(f"{manifest.name}  {manifest.version}" if manifest else self.plugin_id)
        title.setObjectName(q.ROW_NAME)
        origin = "installed" if source == "installed" else "development copy"
        if plugin is not None:
            state, tone, details = self._state(plugin)
        else:       # put in place since the start
            state, tone, details = "Installed; it starts after a restart", "info", ""
        state, tone, details = installer.row_state(self.plugin_id, (state, tone, details))
        self.state_chip = Chip(state, tone)
        self.title_label = title
        if details:
            self.details_button = Button("Details…", compact=True)
            self.details_button.clicked.connect(partial(tab.show_details, self.plugin_id, details))

        buttons: list[QWidget] = []
        if manifest is not None:
            self.enable_check = QCheckBox("Enabled")
            self.enable_check.setChecked(loader.is_enabled(self.plugin_id))
            self.enable_check.toggled.connect(partial(tab.set_plugin_enabled, self.plugin_id))
            buttons.append(self.enable_check)
        if self.details_button is not None:
            buttons.append(self.details_button)
        if update is not None:
            name, release = update
            self.update_button = Button(f"Update to {release.version}", compact=True)
            self.update_button.clicked.connect(partial(tab.install_update, name, release))
            buttons.append(self.update_button)
        if source == "installed" and manifest is not None:
            # Updated from its GitHub repository if it came from one, else from the plugin list.
            self.auto_check = QCheckBox("Update automatically")
            self.auto_check.setToolTip(AUTO_UPDATE_TIP)
            self.auto_check.setChecked(updates.wants_auto_update(self.plugin_id, updater.get_update_mode()))
            self.auto_check.toggled.connect(partial(tab.set_plugin_auto_update, self.plugin_id))
            buttons.append(self.auto_check)
        if source == "installed":
            self.remove_button = Button("Remove", compact=True)
            self.remove_button.clicked.connect(partial(tab.remove_plugin, self.plugin_id,
                                                       manifest.name if manifest else self.plugin_id))
            buttons.append(self.remove_button)

        long_state = len(state) > LONG_STATE
        self.add_title_line([title, caption(origin), *([] if long_state else [self.state_chip])], buttons)
        if long_state:
            layout.addWidget(row(self.state_chip, Surface(), stretch=1))
        if manifest is not None:
            layout.addWidget(caption(manifest.summary))
            layout.addWidget(caption(_facts_line(manifest.needs, manifest.network)))
        if self.source is not None:
            self.source_label = caption(f"From GitHub: {self.source.repository}; updates are offered from there")
            layout.addWidget(self.source_label)
            if self.source.check_error:
                self.check_error_label = caption(f"The last update check failed: {self.source.check_error} "
                                                 "The installed version keeps working.", "error")
                layout.addWidget(self.check_error_label)
        self.withdrawn_label: QLabel | None = None
        if withdrawn:
            self.withdrawn_label = caption(WITHDRAWN_NOTE, "error")
            layout.addWidget(self.withdrawn_label)
        if plugin is not None and plugin.note:
            layout.addWidget(caption(_sentence(plugin.note)))

    @staticmethod
    def _state(plugin: LoadedPlugin) -> tuple[str, str, str]:
        """(the state line, its chip tone, the text behind "Details…" or "")."""
        if plugin.state == "failed":
            return "Failed to load", STATE_TONES["failed"], plugin.reason
        if plugin.state == "incompatible":
            return _sentence(plugin.reason), STATE_TONES["incompatible"], ""
        return plugin.state.capitalize(), STATE_TONES[plugin.state], ""


class AvailableRow(_ListRow):
    """One catalog plugin that is not installed."""

    def __init__(self, tab: PluginsTab, plugin: CatalogPlugin, release: Release | None) -> None:
        super().__init__()
        self.plugin_id = plugin.id
        layout = self.layout()
        title = QLabel(f"{plugin.name}  {release.version}" if release else plugin.name)
        title.setObjectName(q.ROW_NAME)
        self.install_button = Button("Install", compact=True)
        self.installable = release is not None
        self.add_title_line([title, *([Chip("Recommended", "info")] if plugin.recommended else [])],
                            [self.install_button])
        layout.addWidget(caption(plugin.summary))
        layout.addWidget(caption(_facts_line(plugin.needs, plugin.network)))
        if plugin.tex_needs:
            layout.addWidget(caption(tex_line(plugin.tex_needs)))
        if release is None:
            self.install_button.setEnabled(False)
            layout.addWidget(caption("No release of this plugin works with this SlideMage."))
        else:
            self.install_button.clicked.connect(partial(tab.install_release, plugin, release, ask_auto=True))


class ThemeRow(_ListRow):
    """One installed theme package: its name, version, key and summary, and Remove."""

    def __init__(self, tab: PluginsTab, theme: themes.InstalledTheme) -> None:
        super().__init__()
        self.key = theme.key
        self.owner = f"theme-{theme.key}"
        layout = self.layout()
        manifest = theme.manifest
        self.manifest = manifest if not theme.problem else None
        self.source = theme_sources.read_source(theme.key)
        title = QLabel(f"{manifest.name}  {manifest.version}" if manifest else theme.key)
        title.setObjectName(q.ROW_NAME)
        self.source_label: QLabel | None = None
        self.check_error_label: QLabel | None = None
        self.update_button: Button | None = None
        buttons: list[QWidget] = []
        self.auto_check: QCheckBox | None = None
        if self.source is not None and manifest is not None and (not theme.problem or theme.needs_update):
            self.update_button = Button("Check for update", compact=True)
            self.update_button.clicked.connect(partial(tab.check_theme_update, theme.key))
            buttons.append(self.update_button)
            self.auto_check = QCheckBox("Update automatically")
            self.auto_check.setToolTip(AUTO_UPDATE_TIP)
            self.auto_check.setChecked(self.source.auto_update)
            self.auto_check.toggled.connect(partial(tab.set_theme_auto_update, theme.key))
            buttons.append(self.auto_check)
        self.revert_button: Button | None = None
        if self.source is not None and manifest is not None and not theme.problem:
            self.revert_button = Button("Revert to online version", compact=True)
            self.revert_button.setToolTip("Install the newest release from GitHub again over the installed theme, and "
                                          "move the project's copy of the theme (if you made one) to the Recycle Bin, "
                                          "so the decks use the online version.")
            self.revert_button.clicked.connect(partial(tab.revert_theme_to_online, theme.key))
            buttons.append(self.revert_button)
        self.copy_button: Button | None = None
        if not theme.problem:
            self.copy_button = Button("Copy to my project and edit", compact=True)
            self.copy_button.setToolTip("Put a copy of this theme into the project folder and open it for editing. "
                                        "The copy is used instead of the installed theme, which stays as it is.")
            self.copy_button.clicked.connect(partial(tab.copy_theme_to_project, theme.key))
            buttons.append(self.copy_button)
        # The theme's source folder (its repository), for its author: Edit source opens the template there.
        self.source_folder = theme_source_folder.folder(theme.key)
        self.edit_source_button: Button | None = None
        self.export_source_button: Button | None = None
        self.source_folder_button: Button | None = None
        self.forget_folder_button: Button | None = None
        if not theme.problem:
            if self.source_folder is not None:
                self.edit_source_button = Button("Edit source", compact=True)
                self.edit_source_button.setToolTip("Open the theme's template in its source folder, with the theme "
                                                   "form. Decks keep using the installed theme until you release the "
                                                   "changed one and update.")
                self.edit_source_button.clicked.connect(partial(tab.edit_theme_source, theme.key))
                buttons.append(self.edit_source_button)
                self.export_source_button = Button("Export package…", compact=True)
                self.export_source_button.setToolTip("Pack the source folder as a .smtheme (with its .sha256), the "
                                                     "file a release attaches; checked like \"Add from file…\".")
                self.export_source_button.clicked.connect(partial(tab.export_theme_source, theme.key))
                buttons.append(self.export_source_button)
            else:
                self.source_folder_button = Button("Source folder…", compact=True)
                self.source_folder_button.setToolTip("For the theme's author: say where its source is kept (its "
                                                     "repository), to edit it there.")
                self.source_folder_button.clicked.connect(partial(tab.choose_theme_source_folder, theme.key))
                buttons.append(self.source_folder_button)
        self.remove_button = Button("Remove", compact=True)
        self.remove_button.clicked.connect(partial(tab.remove_theme, theme.key,
                                                   manifest.name if manifest else theme.key))
        buttons.append(self.remove_button)
        self.add_title_line([title, caption(f"template {theme.key}")], buttons)
        if manifest is not None:
            layout.addWidget(caption(manifest.summary))
        origin = (f"From GitHub: {self.source.repository}; updates are offered from there" if self.source is not None
                  else "Installed from a file; never updated")
        origin_label = caption(f"{manifest.author}, {manifest.license} · {origin}" if manifest is not None else origin)
        layout.addWidget(origin_label)
        if self.source is not None:
            self.source_label = origin_label
            if self.source.check_error:
                self.check_error_label = caption(f"The last update check failed: {self.source.check_error} "
                                                 "The installed version keeps working.", "error")
                layout.addWidget(self.check_error_label)
        self.source_folder_label: QLabel | None = None
        if self.source_folder is not None and not theme.problem:
            here = theme_source_folder.version(self.source_folder)
            self.source_folder_label = caption(f"Source folder: {breakable(str(self.source_folder))}"
                                               + (f" (version {here})" if here else ""))
            change = Button("Change…", "ghost", compact=True)
            change.clicked.connect(partial(tab.choose_theme_source_folder, theme.key))
            self.forget_folder_button = Button("Forget", "ghost", compact=True)
            self.forget_folder_button.setToolTip("Forget the folder; nothing in it is changed.")
            self.forget_folder_button.clicked.connect(partial(tab.forget_theme_source_folder, theme.key))
            line = QHBoxLayout()
            line.addWidget(self.source_folder_label, 1)
            line.addWidget(change)
            line.addWidget(self.forget_folder_button)
            layout.addLayout(line)
        if theme.problem:
            layout.addWidget(caption(_sentence(f"not usable: {theme.problem}"), "error"))
        else:
            _add_manual_sample_line(self, tab, "theme", theme)


class PersonalThemeRow(_ListRow):
    """One personal theme: a template file in the project folder. Not from the catalog, so no install, update or
    remove controls; Edit opens its source in a tab, Reveal in Explorer shows the file."""

    def __init__(self, tab: PluginsTab, theme: slide_templates.PersonalTheme) -> None:
        super().__init__()
        self.key = theme.key
        self.path = theme.path
        layout = self.layout()
        title = QLabel(theme.name)
        title.setObjectName(q.ROW_NAME)
        self.edit_button = Button("Edit", compact=True)
        self.edit_button.clicked.connect(partial(tab.edit_personal_theme, theme.path))
        self.reveal_button = Button(open_path.REVEAL_TEXT, compact=True)
        self.reveal_button.clicked.connect(partial(tab.reveal_personal_theme, theme.path))
        self.export_button = Button("Export…", compact=True)
        self.export_button.setToolTip("Save this theme as a .smtheme package, which others install with "
                                      "\"Add from file…\"")
        self.export_button.clicked.connect(partial(tab.export_personal_theme, theme.key, theme.path))
        self.add_title_line([title, caption(f"template {theme.key}"), Chip("Personal (project folder)", "info")],
                            [self.edit_button, self.export_button, self.reveal_button])
        self.location_label = caption(breakable(str(theme.path)))
        layout.addWidget(self.location_label)
        if theme.replaces:
            layout.addWidget(caption(f"Decks that choose {theme.key!r} use this file, not {theme.replaces} of the "
                                     "same key."))


class CitationRow(_ListRow):
    """One installed citation package: its name, version, key and summary, and Remove (ThemeRow's twin)."""

    def __init__(self, tab: PluginsTab, item: citations.InstalledCitation) -> None:
        super().__init__()
        self.key = item.key
        self.owner = f"citation-{item.key}"
        layout = self.layout()
        manifest = item.manifest
        self.manifest = manifest if not item.problem else None
        self.source = citation_sources.read_source(item.key)
        title = QLabel(f"{manifest.name}  {manifest.version}" if manifest else item.key)
        title.setObjectName(q.ROW_NAME)
        self.source_label: QLabel | None = None
        self.check_error_label: QLabel | None = None
        self.update_button: Button | None = None
        buttons: list[QWidget] = []
        self.auto_check: QCheckBox | None = None
        if self.source is not None and manifest is not None and not item.problem:
            self.update_button = Button("Check for update", compact=True)
            self.update_button.clicked.connect(partial(tab.check_citation_update, item.key))
            buttons.append(self.update_button)
            self.auto_check = QCheckBox("Update automatically")
            self.auto_check.setToolTip(AUTO_UPDATE_TIP)
            self.auto_check.setChecked(self.source.auto_update)
            self.auto_check.toggled.connect(partial(tab.set_citation_auto_update, item.key))
            buttons.append(self.auto_check)
        self.remove_button = Button("Remove", compact=True)
        self.remove_button.clicked.connect(partial(tab.remove_citation, item.key,
                                                   manifest.name if manifest else item.key))
        buttons.append(self.remove_button)
        self.add_title_line([title, caption(f"format {item.key}")], buttons)
        if manifest is not None:
            layout.addWidget(caption(manifest.summary))
        origin = (f"From GitHub: {self.source.repository}; updates are offered from there" if self.source is not None
                  else "Installed from a file; never updated")
        origin_label = caption(f"{manifest.author}, {manifest.license} · {origin}" if manifest is not None else origin)
        layout.addWidget(origin_label)
        if self.source is not None:
            self.source_label = origin_label
            if self.source.check_error:
                self.check_error_label = caption(f"The last update check failed: {self.source.check_error} "
                                                 "The installed version keeps working.", "error")
                layout.addWidget(self.check_error_label)
        if item.problem:
            layout.addWidget(caption(_sentence(f"not usable: {item.problem}"), "error"))
        else:
            _add_manual_sample_line(self, tab, "citation", item)


def _add_manual_sample_line(row: _ListRow, tab: PluginsTab, kind: str, item) -> None:
    """Under an installed theme or citation format with manual slides whose sample pictures could not be made
    (manual_renders.py): the reason and Try again. Nothing while they are fine or still to be made."""
    manifest = item.manifest
    if manifest is None or getattr(manifest, "manual", None) is None:
        return
    ext = extension_sync.Extension(kind, manifest.id, manifest.name, manifest.version, item.folder, manifest.manual)
    if manual_renders.state(ext) != "failed":
        return
    row.manual_sample_label = caption(f"The sample pictures for its manual slides could not be made: "
                                      f"{manual_renders.failure_reason(ext)}", "error")
    row.manual_retry_button = Button("Try again", "ghost", compact=True)
    row.manual_retry_button.clicked.connect(partial(tab.retry_manual_sample, ext))
    line = QHBoxLayout()
    line.addWidget(row.manual_sample_label, 1)
    line.addWidget(row.manual_retry_button)
    row.layout().addLayout(line)


class AvailableCitationRow(_ListRow):
    """One catalog citation format that is not installed (AvailableRow's twin)."""

    def __init__(self, tab: PluginsTab, entry: CatalogCitation, release: CitationRelease | None) -> None:
        super().__init__()
        self.key = entry.id
        layout = self.layout()
        title = QLabel(f"{entry.name}  {release.version}" if release else entry.name)
        title.setObjectName(q.ROW_NAME)
        self.install_button = Button("Install", compact=True)
        self.installable = release is not None
        self.add_title_line([title, caption(f"format {entry.id}"),
                             *([Chip("Recommended", "info")] if entry.recommended else [])], [self.install_button])
        layout.addWidget(caption(entry.summary))
        layout.addWidget(caption(f"{entry.maintainer}, {entry.license} · A TeX file; it runs no program"))
        if entry.tex_needs:
            layout.addWidget(caption(tex_line(entry.tex_needs)))
        if release is None:
            self.install_button.setEnabled(False)
            layout.addWidget(caption("No release of this citation format works with this SlideMage."))
        else:
            self.install_button.clicked.connect(partial(tab.install_citation_release, entry, release))


class PluginsTab(Page):
    """`app` is the window (its project and relaunch_with_project); `leave(action)` closes the sheet and then runs
    `action` (SettingsSheet.close_then), which is how "Restart now" gets the modal sheet out of the way first."""

    def __init__(self, app, leave: Callable[[Callable[[], None]], None] | None = None) -> None:
        super().__init__()
        self.app = app
        self._leave = leave
        self.catalog: Catalog | None = catalog.cached()      # never fetched while the tab is built
        self._job: background.Handle | None = None
        self._job_line: QLabel | None = None
        self.rows: dict[str, InstalledRow] = {}
        self.available: dict[str, AvailableRow] = {}
        self.theme_rows: dict[str, ThemeRow] = {}
        self.personal_rows: dict[str, PersonalThemeRow] = {}
        self.citation_rows: dict[str, CitationRow] = {}
        layout = self.body
        layout.setSpacing(SPACE.xs)

        self.banner = Card()
        banner_text = caption("Changes take effect after a restart.")
        self.restart_button = Button("Restart now", kind="primary", compact=True)
        self.restart_button.clicked.connect(self.restart_now)
        self.banner.layout().addWidget(row(banner_text, self.restart_button))
        layout.addWidget(self.banner)

        self.status = caption("")
        self.status.hide()
        layout.addWidget(self.status)
        self.busy = BusyIndicator()
        layout.addWidget(self.busy)

        self.theme_file_button = Button("Add from file…", compact=True)
        self.theme_file_button.clicked.connect(self.add_theme_file_from_dialog)
        self.github_button = Button("Add from GitHub…", compact=True)
        self.github_button.clicked.connect(self.add_theme_from_dialog)
        self.new_theme_button = Button("New theme…", compact=True)
        self.new_theme_button.setToolTip("Make a theme of your own in this project from one SlideMage ships, and open "
                                         "it with the theme form")
        self.new_theme_button.clicked.connect(self.new_theme_from_dialog)
        self.themes_heading = title_line([self._heading("Themes")], [self.new_theme_button, self.theme_file_button,
                                                                     self.github_button])
        layout.addWidget(self.themes_heading)
        # What a section's buttons and rows are doing and did, under its heading rather than in the status line at
        # the top, so the tab stays scrolled where the user clicked (user, 2026-12-06 and 2026-12-07).
        self.theme_status = self._section_status(layout)
        self._themes_box = QVBoxLayout()
        self._themes_box.setSpacing(LIST_GAP)
        layout.addLayout(self._themes_box)
        self.personal_heading = self._subheading("In this project's folder")
        layout.addWidget(self.personal_heading)
        self._personal_box = QVBoxLayout()
        self._personal_box.setSpacing(LIST_GAP)
        layout.addLayout(self._personal_box)

        self._section_break(layout)
        self.citation_file_button = Button("Add from file…", compact=True)
        self.citation_file_button.clicked.connect(self.add_citation_file_from_dialog)
        self.citation_github_button = Button("Add from GitHub…", compact=True)
        self.citation_github_button.clicked.connect(self.add_citation_from_dialog)
        self.citations_heading = title_line([self._heading("Citation formats")],
                                            [self.citation_file_button, self.citation_github_button])
        layout.addWidget(self.citations_heading)
        self.citation_status = self._section_status(layout)
        self._citations_box = QVBoxLayout()
        self._citations_box.setSpacing(LIST_GAP)
        layout.addLayout(self._citations_box)
        self.citation_available_heading = self._subheading("Available")
        layout.addWidget(self.citation_available_heading)
        self._citations_available_box = QVBoxLayout()
        self._citations_available_box.setSpacing(LIST_GAP)
        layout.addLayout(self._citations_available_box)
        self.citation_available_note = caption("")
        layout.addWidget(self.citation_available_note)
        self.available_citations: dict[str, AvailableCitationRow] = {}

        self._section_break(layout)
        self.page_button = Button(EXPLORE_PLUGINS, compact=True)
        self.page_button.clicked.connect(self.open_plugins_page)
        self.check_button = Button("Check for updates", compact=True)
        self.check_button.setToolTip("Look for updates of the installed plugins, and load the list of plugins and "
                                     "citation formats you can install")
        self.check_button.clicked.connect(self.check_catalog)
        self.file_button = Button("Install from file…", compact=True)
        self.file_button.clicked.connect(self.install_from_dialog)
        self.plugin_github_button = Button("Add from GitHub…", compact=True)
        self.plugin_github_button.clicked.connect(self.add_plugin_from_dialog)
        self.plugins_heading = title_line([self._heading("Plugins")],
                                          [self.page_button, self.check_button, self.file_button,
                                           self.plugin_github_button])
        layout.addWidget(self.plugins_heading)
        self.plugin_status = self._section_status(layout)
        # The banner's offer again, where a plugin was just installed, enabled or removed: the banner is at the top,
        # and the tab is not scrolled there (user, 2026-12-07).
        self.plugin_restart_button = Button("Restart now", kind="primary", compact=True)
        self.plugin_restart_button.clicked.connect(self.restart_now)
        self.plugin_restart = row(caption("Changes take effect after a restart."), self.plugin_restart_button)
        layout.addWidget(self.plugin_restart)
        self._here: QLabel | None = None            # the section line of what the user did last (_at)
        self._job_checking = False
        self.github_updates: dict[str, plugin_sources.GitHubUpdate] = {}
        layout.addWidget(self._subheading("Installed"))
        self._installed_box = QVBoxLayout()
        self._installed_box.setSpacing(LIST_GAP)
        layout.addLayout(self._installed_box)

        layout.addWidget(self._subheading("Available"))
        self._available_box = QVBoxLayout()
        self._available_box.setSpacing(LIST_GAP)
        layout.addLayout(self._available_box)
        self.available_note = caption("")
        layout.addWidget(self.available_note)
        layout.addStretch(1)
        self.refresh()

    @staticmethod
    def _heading(text: str) -> QLabel:
        """A section's heading (Themes, Citation formats, Plugins): larger and bolder than the other tabs' headings,
        so the three sections read as three (user, 2026-12-05)."""
        label = QLabel(text)
        label.setObjectName(q.SHEET_SECTION)
        label.setProperty("major", True)
        return label

    @staticmethod
    def _subheading(text: str) -> QLabel:
        """A list's label inside a section (Installed, Available): a field label, set off from the gray captions."""
        label = QLabel(text)
        label.setObjectName(q.FIELD_LABEL)
        return label

    @staticmethod
    def _section_status(layout: QVBoxLayout) -> QLabel:
        """A section's status line, under its heading: hidden until something is said in it."""
        label = caption("")
        label.hide()
        layout.addWidget(label)
        return label

    @staticmethod
    def _section_break(layout: QVBoxLayout) -> None:
        """Space, a hairline across the tab and space again, between two sections."""
        layout.addSpacing(SECTION_GAP)
        layout.addWidget(section_rule())
        layout.addSpacing(SECTION_GAP)

    # -- what is shown

    def refresh(self) -> None:
        """Rebuild both lists and the banner from the session, the disk and the cached catalog."""
        clear_layout(self._installed_box)
        clear_layout(self._available_box)
        self.rows.clear()
        self.available.clear()
        known = {p.id: p for p in session.loaded()}
        changed = installer.changed_ids()
        entries = {c.id: c for c in self.catalog.plugins} if self.catalog else {}
        for plugin in session.loaded():
            if plugin.source == "installed" and plugin.id in changed and not plugin.folder.is_dir():
                continue            # removed since the start: no row until the next start
            withdrawn = updates.is_withdrawn(plugin, entries.get(plugin.id))
            self._add_installed(InstalledRow(self, plugin, None, self._update_for(plugin, entries, changed),
                                             withdrawn), plugin.id)
        found_now = loader.discover()
        for found in found_now:
            if found.id not in known and found.source == "installed":
                self._add_installed(InstalledRow(self, None, found, None), found.id)
        present = set(known) | {f.id for f in found_now}
        if self.catalog is None:
            self.available_note.setText("The plugin list has not been loaded yet. Check for updates to load it.")
        else:
            todo = [c for c in self.catalog.plugins if c.id not in present]
            for entry in sorted(todo, key=lambda c: (not c.recommended, c.name.lower())):
                available_row = AvailableRow(self, entry, catalog.best_release(entry))
                self.available[entry.id] = available_row
                self._available_box.addWidget(available_row)
            self.available_note.setText("" if todo else "Every plugin of the list is installed.")
        self.available_note.setVisible(bool(self.available_note.text()))
        if not self.rows:
            self._installed_box.addWidget(caption("No plugins are installed."))
        self.refresh_themes()
        self.refresh_citations()
        self._show_restart()
        self._set_busy(self._job is not None)

    def _extensions_changed(self) -> None:
        """The lists were rebuilt, as after every install, update and removal: the open project's manual follows the
        installed extensions' manual slides (window.extensions_changed). Once per turn of the event loop; a no-op
        when nothing changed."""
        if getattr(self, "_manual_sync_pending", False):
            return
        notify = getattr(self.app, "extensions_changed", None)
        if notify is None:
            return
        self._manual_sync_pending = True

        def run() -> None:
            self._manual_sync_pending = False
            notify()

        QTimer.singleShot(0, run)

    def retry_manual_sample(self, ext) -> None:
        """Try again: forget the failure and let the window render the sample pictures again."""
        manual_renders.forget_failure(ext)
        self._at(self.theme_status if ext.kind == "theme" else self.citation_status)
        self._say(f"Making the sample pictures of {ext.label} again, in the background.")
        notify = getattr(self.app, "extensions_changed", None)
        if notify is not None:
            notify()
        self.refresh_themes() if ext.kind == "theme" else self.refresh_citations()

    def refresh_themes(self) -> None:
        self._extensions_changed()
        clear_layout(self._themes_box)
        self.theme_rows.clear()
        for theme in themes.installed():
            self.theme_rows[theme.key] = ThemeRow(self, theme)
            self._themes_box.addWidget(self.theme_rows[theme.key])
        if not self.theme_rows:
            self._themes_box.addWidget(caption("No themes are installed. A theme is a slide template packaged on its "
                                               "own (.smtheme)."))
        self.refresh_personal_themes()
        self.refresh_tex_notes()
        self.refresh_block_notes()

    def refresh_personal_themes(self) -> None:
        """The templates in the project folder (the ones the deck settings offer from there), marked as personal."""
        clear_layout(self._personal_box)
        self.personal_rows.clear()
        for theme in slide_templates.personal_themes(self.app.project.root):
            self.personal_rows[theme.key] = PersonalThemeRow(self, theme)
            self._personal_box.addWidget(self.personal_rows[theme.key])
        if not self.personal_rows:
            self._personal_box.addWidget(caption("No personal themes: a template file named "
                                                 "SlideMage_template_<key>.tex in the project folder would be one."))

    def edit_personal_theme(self, path: Path) -> None:
        """Open the theme's source in a tab of the center column (the sheet closes first)."""
        editor = getattr(self.app, "open_theme_editor", None)
        if editor is None:
            return
        action = partial(editor, path)
        if self._leave is not None:
            self._leave(action)
        else:
            action()

    def new_theme_from_dialog(self) -> None:
        """Ask for a key, a name and a starting point, then make the theme and open it (the sheet closes first)."""
        values = self.ask_new_theme()
        maker = getattr(self.app, "new_theme", None)
        if values is None or maker is None:
            return
        action = partial(maker, *values)
        if self._leave is not None:
            self._leave(action)
        else:
            action()

    def ask_new_theme(self) -> Optional[tuple[str, str, str]]:
        """(key, name, start) from a small dialog that checks the key as it is typed; None when canceled."""
        dialog = QDialog(self)
        dialog.setWindowTitle("New theme")
        form = QFormLayout(dialog)
        name = QLineEdit()
        name.setMaxLength(40)
        name.setPlaceholderText("My University")
        key = QLineEdit()
        key.setMaxLength(32)
        key.setPlaceholderText("my-university")
        start = QComboBox()
        for value, label in themes.SHIPPED_STARTS:
            start.addItem(label, value)
        problem = caption("", "error")
        form.addRow("Name", name)
        form.addRow("Key (file name)", key)
        form.addRow("Start from", start)
        form.addRow(problem)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        typed = {"key": False}

        def name_changed(text: str) -> None:
            if not typed["key"]:
                key.setText(re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32])

        def check() -> None:
            why = themes.check_new_key(key.text().strip(), self.app.project.root) if key.text().strip() else ""
            problem.setText(why)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(key.text().strip()) and not why)

        name.textEdited.connect(name_changed)
        key.textEdited.connect(lambda _t: typed.__setitem__("key", True))
        key.textChanged.connect(lambda _t: check())
        check()
        self._new_theme_dialog = dialog         # for tests
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return key.text().strip(), name.text().strip(), start.currentData()

    def copy_theme_to_project(self, key: str) -> None:
        """Copy the installed theme into the project folder and open the copy in a tab (the sheet closes first)."""
        copier = getattr(self.app, "copy_theme_to_project", None)
        if copier is None:
            return
        action = partial(copier, key)
        if self._leave is not None:
            self._leave(action)
        else:
            action()

    def choose_theme_source_folder(self, key: str) -> None:
        """Ask for the folder the installed theme `key` has its source in, and remember it (theme_source_folder)."""
        current = theme_source_folder.folder(key)
        chosen = QFileDialog.getExistingDirectory(self, f"The source folder of the theme {key}",
                                                  str(current or Path.home()))
        if not chosen:
            return
        try:
            theme_source_folder.set_folder(key, Path(chosen))
        except themes.ThemeError as exc:
            QMessageBox.warning(self, "Theme source folder", str(exc))
            return
        self.refresh_themes()

    def forget_theme_source_folder(self, key: str) -> None:
        theme_source_folder.set_folder(key, None)
        self.refresh_themes()

    def edit_theme_source(self, key: str) -> None:
        """Open the theme's template in its source folder in a tab (the sheet closes first)."""
        path = theme_source_folder.template(key)
        if path is None:
            QMessageBox.warning(self, "Edit the theme's source",
                                f"{themes.template_file(key)} is not in the source folder any more. Pick the folder "
                                "again.")
            self.refresh_themes()
            return
        self.edit_personal_theme(path)

    def export_personal_theme(self, key: str, path: Path) -> None:
        """Ask for the package's details and a folder, then write <key>-<version>.smtheme there (theme_export)."""
        values = self.ask_export(key, theme_export.defaults(path.parent, key),
                                 theme_export.layout_of(path.read_bytes().decode("utf-8", errors="replace")))
        if values is None:
            return
        info, out_dir = values
        try:
            asset = theme_export.export(path.parent, key, info, out_dir)
        except themes.ThemeError as exc:
            QMessageBox.warning(self, "Export theme", str(exc))
            return
        self._exported(asset)

    def export_theme_source(self, key: str) -> None:
        """Pack the installed theme's source folder as it is (its theme.toml, README, CHANGELOG and LICENSE)."""
        folder = theme_source_folder.folder(key)
        if folder is None:
            return
        chosen = QFileDialog.getExistingDirectory(self, "Save the package in", str(folder.parent))
        if not chosen:
            return
        try:
            asset = theme_export.pack(folder, Path(chosen))
        except themes.ThemeError as exc:
            QMessageBox.warning(self, "Export package", str(exc))
            return
        self._exported(asset)

    def _exported(self, asset: Path) -> None:
        self.last_export = asset        # for tests
        QMessageBox.information(self, "Theme exported",
                                f"Saved {asset.name} and its checksum ({asset.name}.sha256) in {asset.parent}. "
                                "Others install it with Settings → Extensions → \"Add from file…\".")

    def ask_export(self, key: str, start: theme_export.ExportInfo,
                   layout: str = "fira") -> Optional[tuple[theme_export.ExportInfo, Path]]:
        """(info, folder) from a dialog that checks the fields as they are typed; None when canceled."""
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Export the theme {key}")
        form = QFormLayout(dialog)
        fields = {}
        for attr, label, hint in (("name", "Name", "My University"), ("version", "Version", "1.0.0"),
                                  ("summary", "Summary", "One line: what the theme is for"),
                                  ("author", "Author", "Who made it"),
                                  ("homepage", "Homepage", "https://…"),
                                  ("license", "License", theme_export.DEFAULT_LICENSE)):
            edit = QLineEdit(getattr(start, attr))
            edit.setPlaceholderText(hint)
            form.addRow(label, edit)
            fields[attr] = edit
        fields["name"].setMaxLength(40)
        fields["summary"].setMaxLength(120)
        folder = QLineEdit(str(Path.home()))
        browse = Button("Choose…", compact=True)
        browse.clicked.connect(lambda: (chosen := QFileDialog.getExistingDirectory(dialog, "Save the package in",
                                                                                   folder.text()))
                               and folder.setText(chosen))
        form.addRow("Save in", row(folder, browse, stretch=0))
        form.addRow(caption("The package holds the template, its scheme folder (logos) and its own layout profile, "
                            "with a theme.toml, README, CHANGELOG and LICENSE made from these fields. Nothing is "
                            "written into the project."))
        problem = caption("", "error")
        form.addRow(problem)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        def info() -> theme_export.ExportInfo:
            return theme_export.ExportInfo(**{attr: edit.text().strip() for attr, edit in fields.items()})

        def check() -> None:
            why = theme_export.check_info(key, info(), layout)
            if not why and not Path(folder.text().strip() or ".").is_dir():
                why = "Choose a folder that exists to save the package in."
            problem.setText(why)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not why)

        for edit in [*fields.values(), folder]:
            edit.textChanged.connect(lambda _t: check())
        check()
        self._export_dialog = dialog         # for tests
        self._export_fields = {**fields, "folder": folder}
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return info(), Path(folder.text().strip())

    def reveal_personal_theme(self, path: Path) -> None:
        try:
            open_path.reveal_in_file_manager(path)
        except OSError as exc:
            QMessageBox.warning(self, "Cannot open the folder", f"Could not show {path}: {exc}")

    def remove_theme(self, key: str, name: str) -> None:
        self._at(self.theme_status)
        if QMessageBox.question(self, "Remove theme", f"Remove the theme {name}? Decks that use the template "
                                f"{key!r} need a copy of it in their project to compile."
                                ) != QMessageBox.StandardButton.Yes:
            return
        try:
            themes.remove(key)
        except themes.ThemeError as exc:
            self._say(str(exc), error=True)
            return
        with self._keeping_place(self.themes_heading):
            self._say(f"The theme {name} is removed.")
            self.refresh_themes()

    # -- themes from GitHub

    def add_theme_file_from_dialog(self) -> None:
        path = _pick_file(self, "Add a theme", THEME_FILES)
        if path is not None:
            self.install_from_file(path)

    def add_theme_from_dialog(self) -> None:
        text, accepted = QInputDialog.getText(
            self, "Add theme from GitHub", "The theme's repository (owner/name), read with the GitHub token of "
            "Settings → General:", QLineEdit.EchoMode.Normal, "")
        if accepted and text.strip():
            self.add_theme_from_github(text)

    def add_theme_from_github(self, text: str) -> None:
        """Install the newest eligible release of the repository `text` (owner/name) after the user has seen it."""
        self._at(self.theme_status)
        try:
            repo = theme_sources.parse_repository(text)
        except theme_sources.SourceError as exc:
            self._say(str(exc), error=True)
            return

        def done(result, error: Exception | None) -> None:
            if error is not None:
                return self._theme_failed(error)
            fetched, passed = result
            if fetched is None:
                why = (" Passed over: " + "; ".join(passed) + ".") if passed else ""
                return self._say(f"{repo} has no release SlideMage can install: a published release with "
                                 f"<key>-<version>.smtheme and its .sha256.{why}", error=True)
            if not _confirm_github_theme(self, fetched):
                fetched.discard()
                return self._say("")
            self._install_fetched(fetched, ask_auto=True)

        self._start(partial(theme_sources.newest_eligible, repo), done, f"Reading the releases of {repo}…")

    def check_theme_update(self, key: str) -> None:
        """Look for a newer eligible release of the GitHub theme `key` now, and offer it."""
        self._at(self.theme_status)
        source = theme_sources.read_source(key)
        theme = next((t for t in themes.installed() if t.key == key and t.manifest is not None), None)
        if source is None or theme is None:
            return

        def done(result, error: Exception | None) -> None:
            self.refresh_themes()
            if error is not None:
                return self._theme_failed(error)
            fetched, _passed = result
            if fetched is None:
                return self._say(f"The theme {theme.manifest.name} {theme.manifest.version} is up to date.")
            offer = theme_sources.Offer(key, theme.manifest.name, theme.manifest.version, fetched)
            choice = ask_theme_update(self, offer)
            if choice == "install":
                return self._install_fetched(fetched)
            fetched.discard()
            if choice == "skip":
                theme_sources.skip_version(key, fetched.release.version)
            self._say("")

        self._start(partial(_check_package_update, theme_sources, key, source.repository, theme.manifest.version),
                    done, f"Checking {source.repository} for a newer release…")

    def revert_theme_to_online(self, key: str) -> None:
        """Put the GitHub theme `key` back to its newest online release: installed again over the installed one, and the
        project's copy of it (from "Copy to my project and edit") in the Recycle Bin, so no edit stays in force."""
        self._at(self.theme_status)
        source = theme_sources.read_source(key)
        theme = next((t for t in themes.installed() if t.key == key and t.manifest is not None), None)
        if source is None or theme is None:
            return
        project = getattr(self.app, "project", None)
        copies = themes.project_copies(key, project.root) if project is not None else []
        wording = (f"The project's copy ({', '.join(p.name for p in copies)}) goes to the Recycle Bin: its edits are "
                   "not kept in the theme.\n\n" if copies else "")
        if QMessageBox.question(
                self, "Revert to online version",
                f"Install the newest release of {theme.manifest.name} from {source.repository} again over the "
                f"installed theme?\n\n{wording}Decks that use the template {key!r} follow it at once."
                ) != QMessageBox.StandardButton.Yes:
            return

        def installed(manifest, error) -> None:
            if error is not None:
                return self._theme_failed(error)
            kept = [p.name for p in copies if p.exists() and not deck_snapshot.move_to_trash(p)]
            self.refresh_themes()
            self._say(f"The theme {manifest.name} {manifest.version} is back to the release on GitHub."
                      + (f" Could not move to the Recycle Bin: {', '.join(kept)}." if kept else ""), error=bool(kept))
            notify = getattr(self.app, "theme_installed", None)
            if notify is not None:
                notify(manifest.id)

        def fetched_done(result, error) -> None:
            if error is not None:
                return self._theme_failed(error)
            fetched, passed = result
            if fetched is None:
                why = (" Passed over: " + "; ".join(passed) + ".") if passed else ""
                return self._say(f"{source.repository} has no release SlideMage can install.{why}", error=True)
            self._start(partial(theme_sources.install, fetched), installed, f"Installing {fetched.manifest.name}…")

        self._start(partial(theme_sources.newest_eligible, source.repository, key=key), fetched_done,
                    f"Reading the releases of {source.repository}…")

    def _install_fetched(self, fetched: theme_sources.Fetched, *, ask_auto: bool = False) -> None:
        """Install the fetched theme on a worker. A new one (`ask_auto`) asks whether later releases install by
        themselves."""
        def done(manifest: themes.ThemeManifest | None, error: Exception | None) -> None:
            if error is not None:
                return self._theme_failed(error)
            self._say(f"The theme {manifest.name} {manifest.version} is installed from {fetched.release.repository}. "
                      f"Choose the template {manifest.id!r} in a deck's settings to use it.")
            if ask_auto:
                self.set_theme_auto_update(manifest.id, ask_auto_update(self, f"the theme {manifest.name}"))
            self.refresh_themes()
            installed = getattr(self.app, "theme_installed", None)
            if installed is not None:
                installed(manifest.id)
            self.check_tex(manifest)

        self._start(partial(theme_sources.install, fetched), done, f"Installing {fetched.manifest.name}…")

    def _theme_failed(self, error: Exception) -> None:
        if not isinstance(error, (theme_sources.SourceError, themes.ThemeError)):
            log.error("theme job failed", exc_info=error)
        self._say(str(error), error=True)

    # -- citation formats

    def refresh_citations(self) -> None:
        self._extensions_changed()
        clear_layout(self._citations_box)
        self.citation_rows.clear()
        self.refresh_tex_notes()
        self.refresh_block_notes()
        for item in citations.installed():
            self.citation_rows[item.key] = CitationRow(self, item)
            self._citations_box.addWidget(self.citation_rows[item.key])
        if not self.citation_rows:
            self._citations_box.addWidget(caption(
                "No citation formats are installed; the house format is built in. A citation format is a way "
                "references look, packaged on its own (.smcite)."))
        clear_layout(self._citations_available_box)
        self.available_citations.clear()
        bundled = citations.bundled_keys()
        listed = [] if self.catalog is None else [c for c in self.catalog.citations if c.id not in bundled]
        todo = [c for c in listed if c.id not in self.citation_rows]
        for entry in sorted(todo, key=lambda c: (not c.recommended, c.name.lower())):
            available_row = AvailableCitationRow(self, entry, catalog.best_citation_release(entry))
            self.available_citations[entry.id] = available_row
            self._citations_available_box.addWidget(available_row)
        if self.catalog is None:
            note = "The list has not been loaded yet. Check for updates in Plugins to see the available citation formats."
        else:
            note = "" if todo else ("Every citation format of the list is installed." if listed
                                    else "The list has no citation formats.")
        self.citation_available_note.setText(note)
        self.citation_available_note.setVisible(bool(note))
        self.citation_available_heading.setVisible(bool(todo))

    def install_citation_release(self, entry: CatalogCitation, release: CitationRelease) -> None:
        """Download the catalog's `release` of a citation format and install it when its SHA-256 is the one the
        catalog promised (the catalog vouches for it, as for plugins, so there is no question first)."""
        self._at(self.citation_status)
        def work() -> citations.CitationManifest:
            folder = download_citation(release)
            try:
                return citations.install_file(folder / CATALOG_ARCHIVE, expected_sha256=release.sha256)
            finally:
                shutil.rmtree(folder, ignore_errors=True)

        def done(manifest: citations.CitationManifest | None, error: Exception | None) -> None:
            if error is not None:
                self._citation_failed(error)
            else:
                self._say(_citation_installed(manifest))
                installed = getattr(self.app, "citation_installed", None)
                if installed is not None:
                    installed(manifest.id)
                self.check_tex(manifest)
            self.refresh_citations()

        self._start(work, done, f"Downloading {entry.name}…")

    def remove_citation(self, key: str, name: str) -> None:
        self._at(self.citation_status)
        if QMessageBox.question(self, "Remove citation format", f"Remove the citation format {name}? Decks that "
                                f"choose {key!r} need a copy of its file in their project to compile."
                                ) != QMessageBox.StandardButton.Yes:
            return
        try:
            citations.remove(key)
        except citations.CitationError as exc:
            self._say(str(exc), error=True)
            return
        with self._keeping_place(self.citations_heading):
            self._say(f"The citation format {name} is removed.")
            self.refresh_citations()

    def add_citation_file_from_dialog(self) -> None:
        path = _pick_file(self, "Add a citation format", CITATION_FILES)
        if path is not None:
            self.install_from_file(path)

    def add_citation_from_dialog(self) -> None:
        text, accepted = QInputDialog.getText(
            self, "Add citation format from GitHub", "The citation format's repository (owner/name), read with the "
            "GitHub token of Settings → General:", QLineEdit.EchoMode.Normal, "")
        if accepted and text.strip():
            self.add_citation_from_github(text)

    def add_citation_from_github(self, text: str) -> None:
        """Install the newest eligible release of the repository `text` (owner/name) after the user has seen it."""
        self._at(self.citation_status)
        try:
            repo = citation_sources.parse_repository(text)
        except citation_sources.SourceError as exc:
            self._say(str(exc), error=True)
            return

        def done(result, error: Exception | None) -> None:
            if error is not None:
                return self._citation_failed(error)
            fetched, passed = result
            if fetched is None:
                why = (" Passed over: " + "; ".join(passed) + ".") if passed else ""
                return self._say(f"{repo} has no release SlideMage can install: a published release with "
                                 f"<key>-<version>.smcite and its .sha256.{why}", error=True)
            if not _confirm_citation(self, fetched.manifest, fetched.release.repository):
                fetched.discard()
                return self._say("")
            self._install_citation_fetched(fetched, ask_auto=True)

        self._start(partial(citation_sources.newest_eligible, repo), done, f"Reading the releases of {repo}…")

    def check_citation_update(self, key: str) -> None:
        """Look for a newer eligible release of the GitHub citation format `key` now, and offer it."""
        self._at(self.citation_status)
        source = citation_sources.read_source(key)
        item = next((c for c in citations.installed() if c.key == key and c.manifest is not None), None)
        if source is None or item is None:
            return

        def done(result, error: Exception | None) -> None:
            self.refresh_citations()
            if error is not None:
                return self._citation_failed(error)
            fetched, _passed = result
            if fetched is None:
                return self._say(f"The citation format {item.manifest.name} {item.manifest.version} is up to date.")
            offer = citation_sources.Offer(key, item.manifest.name, item.manifest.version, fetched)
            choice = ask_citation_update(self, offer)
            if choice == "install":
                return self._install_citation_fetched(fetched)
            fetched.discard()
            if choice == "skip":
                citation_sources.skip_version(key, fetched.release.version)
            self._say("")

        self._start(partial(_check_package_update, citation_sources, key, source.repository, item.manifest.version),
                    done, f"Checking {source.repository} for a newer release…")

    def _install_citation_fetched(self, fetched: theme_sources.Fetched, *, ask_auto: bool = False) -> None:
        """Install the fetched citation format on a worker; `ask_auto` as for _install_fetched."""
        def done(manifest: citations.CitationManifest | None, error: Exception | None) -> None:
            if error is not None:
                return self._citation_failed(error)
            self._say(_citation_installed(manifest, fetched.release.repository))
            if ask_auto:
                self.set_citation_auto_update(
                    manifest.id, ask_auto_update(self, f"the citation format {manifest.name}"))
            self.refresh_citations()
            self.check_tex(manifest)
            installed = getattr(self.app, "citation_installed", None)
            if installed is not None:
                installed(manifest.id)

        self._start(partial(citation_sources.install, fetched), done, f"Installing {fetched.manifest.name}…")

    def _citation_failed(self, error: Exception) -> None:
        if not isinstance(error, (citation_sources.SourceError, citations.CitationError)):
            log.error("citation job failed", exc_info=error)
        self._say(str(error), error=True)

    def _add_installed(self, installed_row: InstalledRow, plugin_id: str) -> None:
        self.rows[plugin_id] = installed_row
        self._installed_box.addWidget(installed_row)

    def _update_for(self, plugin: LoadedPlugin, entries: dict[str, CatalogPlugin],
                    changed: frozenset[str]) -> tuple[str, Release | plugin_sources.GitHubUpdate] | None:
        """(name, release) that would update `plugin`: an installed one (not a development copy, not one changed this
        session) with a newer release this SlideMage can run, from the catalog, or for a plugin from GitHub what
        the last "Check for updates" found in its repository."""
        if plugin.source != "installed" or plugin.manifest is None or plugin.id in changed:
            return None
        if plugin_sources.read_source(plugin.id) is not None:
            found = self.github_updates.get(plugin.id)
            return (plugin.manifest.name, found) if found is not None else None
        entry = entries.get(plugin.id)
        if entry is None:
            return None
        release = catalog.best_release(entry)
        return (entry.name, release) if release is not None and _newer(release, plugin.manifest) else None

    def _show_top(self) -> None:
        """Scroll the tab to its top, where the status line and the restart banner are."""
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.verticalScrollBar().setValue(0)

    @contextmanager
    def _keeping_place(self, heading: QWidget) -> Iterator[None]:
        """Rebuild rows with `heading`'s section staying where it is on screen. The clicked button goes with its
        row, so the focus is taken off it first (Qt would move it along the tab), and the scroll position is set
        again afterwards: the shorter list in between clamps it, and the restart banner appearing above shifts
        everything (user, 2026-12-10: removing a plugin threw the tab back up)."""
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None:
            yield
            return
        bar = area.verticalScrollBar()
        offset = heading.mapTo(self, QPoint()).y() - bar.value()
        focused = QApplication.focusWidget()
        if focused is not None and self.isAncestorOf(focused):
            focused.clearFocus()
        yield
        # Now, not at the next turn of the event loop: lay the new rows out and let the scroll area size the tab to
        # them, so the scroll range reaches the old place.
        for widget in self.findChildren(QWidget):       # a new row is only shown, and so only measured, by a queued
            QApplication.sendPostedEvents(widget, QEvent.Type.MetaCall)        # call of its layout
        self.body.invalidate()
        self.body.activate()
        QApplication.sendEvent(area, QEvent(QEvent.Type.LayoutRequest))
        bar.setValue(heading.mapTo(self, QPoint()).y() - offset)

    # -- TeX needs (tex_needs_ui.py)

    def check_tex(self, manifest) -> None:
        """After `manifest`'s package was installed: offer what it needs and this computer lacks."""
        tex_needs_ui.after_install(self, manifest, partial(self._say, line=self._line_for(manifest)), kind_of(manifest),
                                   then=self.refresh_tex_notes)

    def refresh_block_notes(self) -> None:
        """Note on each installed row whose manual slides another extension's id block keeps out of the manual
        (extension_sync.block_clash_notes). Each list refresh asks, so it waits for the event loop and runs once."""
        if getattr(self, "_block_notes_pending", False):
            return
        self._block_notes_pending = True
        QTimer.singleShot(0, self._apply_block_notes)

    def _apply_block_notes(self) -> None:
        self._block_notes_pending = False
        project = getattr(self.app, "project", None)
        try:
            notes = extension_sync.block_clash_notes(project.root if project is not None else None)
        except OSError as exc:
            log.warning("Manual block check failed: %s", exc)
            return
        for target in (*self.rows.values(), *self.theme_rows.values(), *self.citation_rows.values()):
            try:
                target.set_block_note(notes.get(target.owner, ""))
            except RuntimeError:            # the row was deleted by a later refresh
                pass

    def refresh_tex_notes(self) -> None:
        """Check the installed rows' TeX needs off the GUI thread and note on each row what is missing. Each list
        refresh asks, so it waits for the event loop and runs once for several."""
        if getattr(self, "_tex_pending", False):
            return
        self._tex_pending = True
        QTimer.singleShot(0, self._check_tex_notes)

    def _offer_tex(self, manifest, report) -> None:
        """A row's "Install …" for the TeX packages its package needs: the outcome under its section's heading."""
        self._at(self._line_for(manifest))
        tex_needs_ui.offer(self, report, self._say, then=self.refresh_tex_notes)

    def _check_tex_notes(self) -> None:
        self._tex_pending = False
        targets = [(r, f"the {kind_of(r.manifest)} {r.manifest.name}", r.manifest.tex_needs)
                   for r in (*self.rows.values(), *self.theme_rows.values(), *self.citation_rows.values())
                   if r.manifest is not None and r.manifest.tex_needs]
        if not targets:
            return

        def work():
            return [(r, tex_needs_ui.check([(owner, needs)])) for r, owner, needs in targets]

        def done(found, error) -> None:
            if error is not None:
                log.warning("TeX needs check failed: %s", error)
                return
            for target, report in found:
                try:
                    if report.missing:
                        target.set_tex_missing(describe(report.combined),
                                               partial(self._offer_tex, target.manifest, report))
                    else:
                        target.set_tex_missing("", None)
                except RuntimeError:        # the row was deleted meanwhile
                    pass

        background.run_in_background(work, done, parent=self, logger=log)

    def _at(self, line: QLabel) -> None:
        """The user acted in the section whose status line is `line`: what follows (progress, result, errors, the
        TeX question's outcome) is said there, and what an earlier action said elsewhere goes away."""
        for other in (self.status, self.theme_status, self.citation_status, self.plugin_status):
            if other is not line:
                self._say("", line=other)
        self._here = line

    def _line_for(self, manifest) -> QLabel:
        """The status line of the section `manifest`'s package is listed in."""
        return {"theme": self.theme_status, "citation format": self.citation_status}.get(kind_of(manifest),
                                                                                       self.plugin_status)

    def _show_restart(self) -> None:
        """The restart offer, in the banner at the top and under the Plugins heading, while a change waits for it.
        Never scrolled to: the result of what the user did says it, where they did it."""
        pending = installer.pending_restart()
        self.banner.setVisible(pending)
        self.plugin_restart.setVisible(pending)

    def _say(self, text: str, error: bool = False, *, line: QLabel | None = None) -> None:
        """Show `text` in `line`, else in the status line of the section the user acted in last (_at), both without
        scrolling; else in the status line at the top, scrolled to."""
        label = line or self._here or self.status
        label.setText(text)
        label.setVisible(bool(text))
        if text and label is self.status:
            self._show_top()
        label.setProperty("tone", "error" if error else "")
        label.style().unpolish(label)
        label.style().polish(label)

    def _hold_focus(self, busy: bool) -> None:
        """Take the keyboard focus off the tab's control while a job runs, and give it back after. Disabling the
        focused button (the one just clicked) would hand the focus to the next control, and the scroll area scrolls
        to show it: from "Install from file…" down or up to wherever that is (user, 2026-12-07)."""
        if busy:
            focused = QApplication.focusWidget()
            if focused is not None and focused is not self and self.isAncestorOf(focused):
                self._refocus = focused
                focused.clearFocus()
            return
        focused, self._refocus = getattr(self, "_refocus", None), None
        try:
            if focused is not None and focused.isEnabled() and focused.isVisible():
                focused.setFocus()          # setFocus does not scroll; only moving the focus along the chain does
        except RuntimeError:                # the control was deleted meanwhile (a rebuilt row)
            pass

    def _set_busy(self, busy: bool) -> None:
        """While a download or a check runs, the buttons that start another one wait."""
        if busy:
            self._hold_focus(True)
        self.check_button.setEnabled(not busy)
        self.check_button.setText("Checking…" if busy and self._job_checking else "Check for updates")
        for button in (self.file_button, self.theme_file_button, self.github_button, self.citation_file_button,
                       self.citation_github_button, self.plugin_github_button):
            button.setEnabled(not busy)
        for theme_row in self.theme_rows.values():
            if theme_row.update_button is not None:
                theme_row.update_button.setEnabled(not busy)
        for available_row in self.available.values():
            available_row.install_button.setEnabled(not busy and available_row.installable)
        for citation_row in self.available_citations.values():
            citation_row.install_button.setEnabled(not busy and citation_row.installable)
        for installed_row in self.rows.values():
            for button in (installed_row.update_button,):
                if button is not None:
                    button.setEnabled(not busy)
        if not busy:
            self._hold_focus(False)

    # -- installed plugins

    def set_plugin_enabled(self, plugin_id: str, enabled: bool) -> None:
        self._at(self.plugin_status)
        try:
            loader.set_enabled(plugin_id, enabled)
        except OSError as exc:
            self._say(f"The choice could not be saved: {exc}", error=True)
            return
        installer.mark_changed(plugin_id)
        self._say("")
        self._show_restart()

    def remove_plugin(self, plugin_id: str, name: str) -> None:
        self._at(self.plugin_status)
        if QMessageBox.question(self, "Remove plugin", f"Remove {name}? It is gone after the next start."
                                ) != QMessageBox.StandardButton.Yes:
            return
        try:
            installer.remove(plugin_id)
        except installer.InstallError as exc:
            self._say(str(exc), error=True)
            return
        updates.forget_choices(plugin_id)
        with self._keeping_place(self.plugins_heading):
            self._say(f"{name} is removed. It stops with the next start.")
            self.refresh()

    def show_details(self, plugin_id: str, text: str) -> None:
        TextSheet(f"Why {plugin_id} did not load", text, self).exec()

    # -- the catalog

    def check_catalog(self) -> None:
        """"Check for updates": the catalog and every GitHub plugin's repository, on a worker."""
        self._at(self.plugin_status)
        self._start(partial(_check_everything, session.loaded()), self._on_catalog, "Checking for updates…",
                    checking=True)

    def _on_catalog(self, result: CheckResult | None, error: Exception | None) -> None:
        if error is not None:           # _check_everything catches what it expects
            log.error("plugin update check failed", exc_info=error)
            result = CheckResult(None, error, [], {})
        lines, failed = [], False
        if isinstance(result.catalog_error, CatalogTooNew):
            lines.append(str(result.catalog_error))
        elif isinstance(result.catalog_error, CatalogError):
            lines.append(f"{result.catalog_error}" + (" The last list is shown." if self.catalog else ""))
            failed = True
        elif result.catalog_error is not None:
            lines.append(f"Could not load the plugin list: {result.catalog_error}")
            failed = True
        elif result.catalog is not None:
            self.catalog = result.catalog
        for offer in result.offers:
            offer.fetched.discard()         # downloaded again on "Update to …"
            self.github_updates[offer.key] = plugin_sources.GitHubUpdate(offer.fetched.release)
        names = {p.id: p.manifest.name for p in updates.installed_plugins(session.loaded())}
        for plugin_id, why in result.errors.items():
            lines.append(f"{names.get(plugin_id, plugin_id)}: {why}")
            failed = True
        self.refresh()
        found = [row for row in self.rows.values() if row.update_button is not None]
        if not lines:
            lines.append(f"Updates found for {len(found)} plugin{'s' if len(found) != 1 else ''}: see Update to …"
                         " below." if found else "Your plugins are up to date.")
        self._say(" ".join(lines), error=failed, line=self.plugin_status)

    def install_update(self, name: str, release: Release | plugin_sources.GitHubUpdate) -> None:
        """Download and install the update `release` of the installed plugin `name` (from the catalog or GitHub)."""
        self._at(self.plugin_status)
        from ..workspace.maintenance import install_plugin_release
        self._start(partial(install_plugin_release, release), self._plugin_installed, f"Downloading {name}…")

    def open_plugins_page(self) -> None:
        page = self.catalog.plugins_page if self.catalog else PLUGINS_PAGE
        QDesktopServices.openUrl(QUrl(page))

    def install_release(self, plugin: CatalogPlugin, release: Release, *, ask_auto: bool = False) -> None:
        """Download `release`, then install it when its SHA-256 is the one the catalog promised. A new install
        (`ask_auto`, the Install button; not an update) asks whether later releases install automatically."""
        self._at(self.plugin_status)
        self._start(partial(download_and_install, release), partial(self._plugin_installed, ask_auto=ask_auto),
                    f"Downloading {plugin.name}…")

    def _plugin_installed(self, manifest: Manifest | None, error: Exception | None, *, ask_auto: bool = False,
                          repository: str = "") -> None:
        if error is not None:
            self._fail(error)
        else:
            self._say(self._start_now(manifest, repository))
            if ask_auto:
                self.set_plugin_auto_update(manifest.id, ask_auto_update(self, f"the plugin {manifest.name}"))
            pending = getattr(self.app, "plugin_updates_pending", None)
            if pending is not None and pending.pop(manifest.id, None) is not None:
                from ..workspace.maintenance import plugin_updates_changed
                plugin_updates_changed(self.app)
            self.check_tex(manifest)
        self.refresh()

    # -- plugins from GitHub

    def add_plugin_from_dialog(self) -> None:
        text, accepted = QInputDialog.getText(
            self, "Add plugin from GitHub", "The plugin's repository (owner/name), read with the GitHub token of "
            "Settings → General:", QLineEdit.EchoMode.Normal, "")
        if accepted and text.strip():
            self.add_plugin_from_github(text)

    def add_plugin_from_github(self, text: str) -> None:
        """Install the newest eligible release of the repository `text` (owner/name) after the user has seen it."""
        self._at(self.plugin_status)
        try:
            repo = plugin_sources.parse_repository(text)
        except plugin_sources.SourceError as exc:
            self._say(str(exc), error=True)
            return

        def done(result, error: Exception | None) -> None:
            if error is not None:
                return self._fail(error)
            fetched, passed = result
            if fetched is None:
                why = (" Passed over: " + "; ".join(passed) + ".") if passed else ""
                return self._say(f"{repo} has no release SlideMage can install: a published release with "
                                 f"<id>-<version>.smplugin and its .sha256.{why}", error=True)
            if not _confirm_github_plugin(self, fetched):
                fetched.discard()
                return self._say("")
            self._install_plugin_fetched(fetched, ask_auto=True)

        self._start(partial(plugin_sources.newest_eligible, repo), done, f"Reading the releases of {repo}…")

    def _install_plugin_fetched(self, fetched: plugin_sources.Fetched, *, ask_auto: bool = False) -> None:
        self._start(partial(plugin_sources.install, fetched),
                    partial(self._plugin_installed, ask_auto=ask_auto, repository=fetched.release.repository),
                    f"Installing {fetched.manifest.name}…")

    # -- a file

    def install_from_dialog(self) -> None:
        path = _pick_file(self, "Install a plugin", PLUGIN_FILES)
        if path is not None:
            self.install_from_file(path)

    def install_from_file(self, path: Path) -> None:
        """Install `path` after the user has seen what it is. A plugin installed from a file is updated from the
        plugin list like any other, so it is asked about automatic updates too; a theme or citation format from a
        file is never updated, so nothing is asked. What happens is said under the heading of the section it goes
        in, without scrolling (user, 2026-12-07)."""
        suffix = path.suffix.lower()
        self._at(self.theme_status if suffix == themes.PACKAGE_SUFFIX else
                 self.citation_status if suffix == citations.PACKAGE_SUFFIX else self.plugin_status)
        plan = prepare_file(self, path, self._say)
        if plan is None:
            return

        def done(_result, error: Exception | None) -> None:
            if plan.end(error, self._say):
                if isinstance(plan.manifest, Manifest):
                    self._say(self._start_now(plan.manifest))
                    self.set_plugin_auto_update(plan.manifest.id,
                                                ask_auto_update(self, f"the plugin {plan.manifest.name}"))
                self.refresh()
                self.check_tex(plan.manifest)

        self._start(plan.work, done, f"Installing {plan.manifest.name}…")

    def _start_now(self, manifest: Manifest, repository: str = "") -> str:
        """Start `manifest`'s plugin, installed just now, without a restart where it can (app.start_installed_plugin:
        a plugin that was not there at start); what to tell the user. `repository`: the GitHub repository it came
        from, named in the message."""
        from .. import app as app_module      # here: app.py loads the window, which loads this sheet

        name = f"{manifest.name} {manifest.version}" + (f" from {repository}" if repository else "")
        project = getattr(self.app, "project", None)
        plugin = app_module.start_installed_plugin(project, manifest.id) if project is not None else None
        if plugin is None:
            return f"{name} is installed. It starts after a restart."
        if plugin.state != "loaded":
            return f"{name} is installed but did not start ({plugin.state}); see its row."
        later = app_module.parts_after_restart(plugin)
        return f"{name} is installed and ready." + (
            f" Its {' and '.join(later)} appear after a restart." if later else "")

    # -- updates without asking

    def set_plugin_auto_update(self, plugin_id: str, value: bool) -> None:
        try:
            updates.set_auto_update(plugin_id, value)
        except OSError as exc:
            self._say(f"Couldn't save the choice: {exc}", error=True)

    def set_theme_auto_update(self, key: str, value: bool) -> None:
        try:
            theme_sources.set_auto_update(key, value)
        except OSError as exc:
            self._say(f"Couldn't save the choice: {exc}", error=True)

    def set_citation_auto_update(self, key: str, value: bool) -> None:
        try:
            citation_sources.set_auto_update(key, value)
        except OSError as exc:
            self._say(f"Couldn't save the choice: {exc}", error=True)

    # -- restart

    def restart_now(self) -> None:
        """Start SlideMage again and close this window: the plugins load once, before the window exists."""
        restart = partial(self.app.relaunch_with_project, self.app.project.root)
        if self._leave is not None:
            self._leave(restart)        # the sheet is modal: it closes first
        else:
            restart()

    # -- work on a thread

    def _start(self, work: Callable[[], object], on_done: Callable[[object, Exception | None], None],
               message: str, *, checking: bool = False) -> None:
        """Run `work()` on a worker, one at a time: the status line of the section the user acted in (_at) says
        `message`, without scrolling (with no section, the BusyIndicator at the top, scrolled to), and the buttons
        that start another job wait; `checking`: it is "Check for updates". `on_done(result, error)` runs on the GUI
        thread."""
        if self._job is not None:
            return
        line = self._here
        if line is None:
            self._say("")
            self._show_top()
            self.busy.start(message)
        else:
            self._say(message, line=line)
        self._job_line = line
        self._job_checking = checking

        def finished(result: object, error: Exception | None) -> None:
            self._job = None
            self._job_line = None
            self._job_checking = False
            if line is not None:
                self._here = line           # its outcome goes where it started, even if the user acted elsewhere
            if line is None:
                self.busy.finish()
            try:
                on_done(result, error)
            finally:
                # A job's handler does not always rebuild the tab (which resets the buttons), and it may have
                # started the next job: the buttons wait only while one runs.
                self._set_busy(self._job is not None)

        self._set_busy(True)
        self._job = background.run_in_background(work, finished, parent=self)

    def _fail(self, error: Exception) -> None:
        if not isinstance(error, (installer.InstallError, plugin_sources.SourceError)):
            log.error("plugin job failed", exc_info=error)
        self._say(str(error), error=True)
