# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plugins installed from (private) GitHub repositories. No Qt; the network functions block.

The releases are read, downloaded and checked as a theme's are (package_sources.py: the GitHub token of Settings →
General, <id>-<version>.smplugin with its .sha256, the version its tag). What differs for a plugin:

* It starts and is replaced only with a restart, so its source.json is the one of the folder the next start will have
  (installer.current_folder). installer.install writes it; an install from a file or the plugin list drops it.
* "Update automatically" and "Skip this version" are the plugins' own choices (updates.py), not fields of source.json.
* A plugin with a source is updated from that repository only: the plugin list neither updates nor withdraws it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

from .. import package_sources
from ..package_sources import Fetched, SourceError, Source, ThemeRelease, parse_repository
from ..packages import PackageKind
from . import installer
from .loader import plugins_dir
from .manifest import ID_RE, MANIFEST_NAME, Manifest, ManifestError, parse_manifest

__all__ = ["KIND", "Fetched", "GitHubUpdate", "Source", "SourceError", "fetch", "install", "list_releases",
           "newest_eligible", "parse_repository", "read_source", "record_check", "source_path"]


def _parse(text: str) -> Manifest:
    try:
        return parse_manifest(text)
    except ManifestError as e:
        raise installer.InstallError(f"The plugin's {MANIFEST_NAME} is not valid: {e}") from None


# What package_sources needs to read releases. The TeX-package parts of a kind (names, TeX file) are not used:
# installer.py checks and installs plugins.
KIND = PackageKind(
    name="plugin", folder=plugins_dir, manifest_name=MANIFEST_NAME, suffix=".smplugin", error=installer.InstallError,
    parse_manifest=_parse, check_names=lambda _names, _manifest: None, check_manifest=installer.check_compatible,
    key_re=ID_RE, tex_file=lambda _key: "", contents_name="plugin", prereleases=True)

list_releases = partial(package_sources.list_releases, KIND)
fetch = partial(package_sources.fetch, KIND)
newest_eligible = partial(package_sources.newest_eligible, KIND)


def source_path(plugin_id: str) -> Path:
    return installer.current_folder(plugin_id) / package_sources.SOURCE_FILE


def read_source(plugin_id: str) -> Source | None:
    """The repository the plugin's updates come from, or None (from the plugin list or a file, or being removed)."""
    if installer.removal_queued(plugin_id):
        return None
    return package_sources.load_source(source_path(plugin_id))


def record_check(plugin_id: str, error: str = "") -> None:
    """Note the check's time and, if it failed, why (Settings shows it). Never raises."""
    package_sources.record_check_at(KIND, source_path(plugin_id), error)


def install(fetched: Fetched) -> Manifest:
    """Install a fetched release (an update waits for the restart) and record where it came from; the download is
    deleted. Raises InstallError."""
    try:
        source = package_sources.new_source(fetched.release, fetched.manifest.version)
        return installer.install(fetched.archive, expected_sha256=fetched.sha256, source=asdict(source))
    finally:
        fetched.discard()


@dataclass(frozen=True)
class GitHubUpdate:
    """A newer release of a plugin from GitHub that is offered; it is downloaded again when the user installs it."""
    release: ThemeRelease

    @property
    def version(self) -> str:
        return self.release.version

    @property
    def repository(self) -> str:
        return self.release.repository

    @property
    def notes(self) -> str:
        return self.release.body

    @property
    def notes_url(self) -> str:
        return self.release.page_url

    def install(self) -> Manifest:
        """Download, check and install it: a worker thread's job. Raises SourceError or InstallError."""
        try:
            fetched = fetch(self.release)
        except package_sources.NotEligible as e:
            raise installer.InstallError(f"The release cannot be installed: {e}") from None
        return install(fetched)
