# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugin catalog: the list of plugins SlideMage offers, fetched from the plugin website, checked and cached.

The catalog is the only source of plugins for the app. It is never GitHub's "latest release" of a plugin: the
website lists the releases, and each release carries its URL and sha256, which the installer checks. The URL is
fixed in the app (CATALOG_URL); the environment variable SLIDEMAGE_PLUGIN_CATALOG exists for development and
tests only.

The format is schema 1 of the website (PLUGINS_PLAN 2.9 and website section 5). Fields the app does not know are
ignored, so the website can add fields without an update; a newer schema number raises CatalogTooNew, because
an older app cannot tell what the new fields mean. A plugin entry that breaks one of the checks is left out of the
list, the rest of the catalog still works. The last good copy is kept in plugins_dir()/.catalog.json, so the
Extensions tab can show something offline.

No Qt here: plain functions, so the Extensions tab can run fetch() on a worker thread.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.client import HTTPException

from .. import diagnostics, tls_trust
from ..fileio import atomic_write
from ..plugin_api import SUPPORTED_API_VERSIONS
from ..tex_needs import NO_NEEDS, Needs, NeedsError, from_manifest
from ..version import VERSION_NUMBER
from .loader import plugins_dir
from .manifest import REQUIRES_RE, VERSION_RE, matches, valid_id
from .storage import private_file

CATALOG_URL = "https://slidemage.org/plugins/index.json"
CATALOG_ENV = "SLIDEMAGE_PLUGIN_CATALOG"
OLD_CATALOG_ENV = "SLIDEMAGE_PLUGIN_CATALOGUE"     # american-english: allow (the old name, still read)
CACHE_NAME = ".catalog.json"
SCHEMA = 1
MAX_BYTES = 2 * 1024 * 1024
USER_AGENT = "SlideMage-updater"

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HTTPS_RE = re.compile(r"^https://\S+$")


class CatalogError(Exception):
    """The catalog could not be fetched or read; the message is a sentence the Extensions tab can show."""


class CatalogTooNew(CatalogError):
    """The catalog is a schema this version of SlideMage does not read."""

    def __init__(self) -> None:
        super().__init__("Update SlideMage to see plugins.")


@dataclass(frozen=True)
class Release:
    version: str
    api_version: int
    requires_slidemage: str
    url: str
    sha256: str
    size: int
    published: str
    notes_url: str = ""


@dataclass(frozen=True)
class CatalogPlugin:
    id: str
    name: str
    summary: str
    homepage: str
    source: str
    icon: str | None
    license: str
    maintainer: str
    recommended: bool
    needs: tuple[str, ...]
    network: tuple[str, ...]
    releases: tuple[Release, ...]
    tex_needs: Needs = NO_NEEDS         # the newest release's needs_tex and needs_programs (tex_needs.py)


@dataclass(frozen=True)
class CitationRelease:
    """A release of a citation format: a Release without api_version (a format runs no Python)."""
    version: str
    requires_slidemage: str
    url: str
    sha256: str
    size: int
    published: str
    notes_url: str = ""


@dataclass(frozen=True)
class CatalogCitation:
    """A citation format of the catalog's optional "citations" list (docs/CITATION_PACKAGE.md; .smcite)."""
    id: str
    name: str
    summary: str
    homepage: str
    source: str
    preview: str | None
    license: str
    maintainer: str
    recommended: bool
    releases: tuple[CitationRelease, ...]
    tex_needs: Needs = NO_NEEDS         # the newest release's needs_tex


@dataclass(frozen=True)
class Catalog:
    generated: str
    plugins_page: str
    plugins: list[CatalogPlugin]
    citations: list[CatalogCitation] = field(default_factory=list)


class _Bad(Exception):
    """One plugin entry breaks a rule; the entry is skipped."""


def catalog_url() -> str:
    return (os.environ.get(CATALOG_ENV, "").strip() or os.environ.get(OLD_CATALOG_ENV, "").strip()
            or CATALOG_URL)


def _text(data: dict, key: str, low: int = 1, high: int | None = None) -> str:
    value = data.get(key)
    if not isinstance(value, str) or len(value.strip()) < low or (high and len(value) > high):
        raise _Bad(key)
    return value


def _https(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not _HTTPS_RE.match(value):
        raise _Bad(key)
    return value


def _lines(data: dict, key: str) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(v, str) and 1 <= len(v) <= 120 for v in value):
        raise _Bad(key)
    return tuple(value)


def _whole(data: dict, key: str, low: int) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise _Bad(key)
    return value


def _needs(data: dict, programs: bool = True) -> Needs:
    """needs_tex and needs_programs of an entry (the website copies them from the newest release's manifest); an
    entry without them has none."""
    try:
        return from_manifest(data, programs)
    except NeedsError as e:
        raise _Bad("needs_tex") from e


def _release(data: dict) -> Release:
    version = data.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise _Bad("version")
    requires = _text(data, "requires_slidemage")
    if not REQUIRES_RE.match(requires):
        raise _Bad("requires_slidemage")
    sha = data.get("sha256")
    if not isinstance(sha, str) or not _SHA256_RE.match(sha):
        raise _Bad("sha256")
    published = _text(data, "published")
    if not _DATE_RE.match(published):
        raise _Bad("published")
    notes_url = _https(data, "notes_url") if "notes_url" in data else ""
    return Release(
        version=version,
        api_version=_whole(data, "api_version", 1),
        requires_slidemage=requires,
        url=_https(data, "url"),
        sha256=sha,
        size=_whole(data, "size", 1),
        published=published,
        notes_url=notes_url,
    )


def _plugin(data: dict) -> CatalogPlugin:
    plugin_id = data.get("id")
    if not isinstance(plugin_id, str) or not valid_id(plugin_id):
        raise _Bad("id")
    recommended = data.get("recommended")
    if not isinstance(recommended, bool):
        raise _Bad("recommended")
    releases = data.get("releases")
    if not isinstance(releases, list) or not releases:
        raise _Bad("releases")
    if not all(isinstance(r, dict) for r in releases):
        raise _Bad("releases")
    icon = _https(data, "icon") if data.get("icon") is not None else None
    return CatalogPlugin(
        id=plugin_id,
        name=_text(data, "name", 1, 40),
        summary=_text(data, "summary", 1, 120),
        homepage=_https(data, "homepage"),
        source=_https(data, "source"),
        icon=icon,
        license=_text(data, "license"),
        maintainer=_text(data, "maintainer"),
        recommended=recommended,
        needs=_lines(data, "needs"),
        network=_lines(data, "network"),
        releases=tuple(_release(r) for r in releases),
        tex_needs=_needs(data),
    )


_CITATION_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")


def _citation_release(data: dict) -> CitationRelease:
    release = _release({**data, "api_version": 1})
    return CitationRelease(release.version, release.requires_slidemage, release.url, release.sha256, release.size,
                           release.published, release.notes_url)


def _citation(data: dict) -> CatalogCitation:
    key = data.get("id")
    if not isinstance(key, str) or not _CITATION_ID_RE.match(key):
        raise _Bad("id")
    recommended = data.get("recommended")
    if not isinstance(recommended, bool):
        raise _Bad("recommended")
    releases = data.get("releases")
    if not isinstance(releases, list) or not releases or not all(isinstance(r, dict) for r in releases):
        raise _Bad("releases")
    return CatalogCitation(
        id=key,
        name=_text(data, "name", 1, 40),
        summary=_text(data, "summary", 1, 120),
        homepage=_https(data, "homepage"),
        source=_https(data, "source"),
        preview=_https(data, "preview") if data.get("preview") is not None else None,
        license=_text(data, "license"),
        maintainer=_text(data, "maintainer"),
        recommended=recommended,
        releases=tuple(_citation_release(r) for r in releases),
        tex_needs=_needs(data, programs=False),
    )


def parse(data: dict) -> Catalog:
    """The catalog in `data` (the decoded JSON), checked. Raises CatalogTooNew for a schema other than 1,
    CatalogError when the top level is broken. A plugin (or citation format) entry that fails a check is left
    out. "citations" is optional: a catalog without it has no citation formats."""
    if not isinstance(data, dict):
        raise CatalogError("The plugin catalog is not a JSON object.")
    schema = data.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int):
        raise CatalogError("The plugin catalog has no schema number.")
    if schema != SCHEMA:
        raise CatalogTooNew()
    try:
        generated = _text(data, "generated")
        plugins_page = _https(data, "plugins_page")
    except _Bad as e:
        raise CatalogError(f"The plugin catalog has a bad {e}.") from None
    entries = data.get("plugins")
    if not isinstance(entries, list):
        raise CatalogError("The plugin catalog has no plugin list.")
    plugins: list[CatalogPlugin] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        try:
            plugins.append(_plugin(entry))
        except _Bad:
            continue
    formats: list[CatalogCitation] = []
    for entry in data.get("citations") if isinstance(data.get("citations"), list) else []:
        if not isinstance(entry, dict):
            continue
        try:
            formats.append(_citation(entry))
        except _Bad:
            continue            # a citation format that breaks a rule is left out, as a plugin is
    return Catalog(generated=generated, plugins_page=plugins_page, plugins=plugins, citations=formats)


def _cache_file():
    return private_file(plugins_dir(), CACHE_NAME.removeprefix("."))


def fetch(timeout: float = 10) -> Catalog:
    """Download the catalog, check it and keep the raw JSON as the cache. Raises CatalogError when the
    network or the JSON fails (the cache is then untouched), CatalogTooNew for a newer schema (not cached)."""
    request = urllib.request.Request(
        catalog_url(), headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with diagnostics.timed(logging.getLogger("slidemage.plugins"), "GET", url=request.full_url) as info, \
                urllib.request.urlopen(request, timeout=timeout) as response:
            info["status"] = getattr(response, "status", None)
            raw = response.read(MAX_BYTES + 1)
    except (urllib.error.URLError, HTTPException, OSError, ValueError) as e:
        raise CatalogError(tls_trust.certificate_message(e, request.full_url)
                             or f"Could not load the plugin list: {e}") from None
    if len(raw) > MAX_BYTES:
        raise CatalogError("The plugin list is too large.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:  # includes UnicodeDecodeError
        raise CatalogError("The plugin list is not valid JSON.") from None
    catalog = parse(data)
    try:
        atomic_write(_cache_file(), raw)
    except OSError:
        pass  # the cache is a convenience; the list in hand is still good
    return catalog


def cached() -> Catalog | None:
    """The last good copy from fetch(), or None when there is none or it no longer reads."""
    try:
        return parse(json.loads(_cache_file().read_text(encoding="utf-8")))
    except (OSError, ValueError, CatalogError):
        return None


def best_release(
    plugin: CatalogPlugin,
    app_version: str = VERSION_NUMBER,
    api_versions: frozenset[int] | set[int] = SUPPORTED_API_VERSIONS,
) -> Release | None:
    """The newest release of `plugin` that this app can run: its api_version is in `api_versions` and its
    requires_slidemage matches `app_version`. Releases are tried in the order the catalog gives them (newest
    first). None when no release fits."""
    for release in plugin.releases:
        if release.api_version not in api_versions:
            continue
        try:
            if matches(release.requires_slidemage, app_version):
                return release
        except ValueError:
            continue
    return None


def best_citation_release(
    entry: CatalogCitation, app_version: str = VERSION_NUMBER,
) -> CitationRelease | None:
    """The newest release of the citation format `entry` whose requires_slidemage matches `app_version`, in the
    order the catalog gives them (newest first); None when no release fits."""
    for release in entry.releases:
        try:
            if matches(release.requires_slidemage, app_version):
                return release
        except ValueError:
            continue
    return None
