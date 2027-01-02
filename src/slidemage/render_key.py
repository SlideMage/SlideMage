# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The content-addressed key of a background render, and the test whether a stored render is still current.

docs/plans/idle-background-rendering.md, section 3. A *unit* is what the Preview would render for one slide
call of a deck in one view and language, with every reveal step (an unrestricted render: no `steps`).
Its **fast key** is a hash of everything that is known without running TeX: the captured slide text, the
call, view, language, the deck's preamble, the template, the TeX engine and the project's latexmk
settings. The **manifest** of a render lists every project file the run read (taken from the inputs the
render recorded, see preview_build.recorded_inputs) with its SHA-256. A stored render is current iff
the fast key is the same *and* every manifest file still has its hash; TeX's own files (packages,
fonts) are covered by the engine line and, for a render made on this machine, their content states. The page number in the footer (`frame_number`) and the time of the render
are not part of the key: a render that differs only in the page number is FRESH_NUMBERING_DIFFERS and
counts as finished for the background sweep. A deck compile or a forced render stores the requested number.

Free of Qt; the TeX run itself is in background_renders.py.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import json
import os
import platform
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from . import (alt_blocks, bib_evidence, citations, compiler, compile_records, deck_language, render_evidence, slide_templates,
               version, view_themes)
from .dep_hash import HashCache, norm
from .fileio import text_sha256
from .preview_target import PreviewTarget, preamble_sha
from .project import ProjectContext

_log = logging.getLogger("slidemage.preview")

# Bump when the wrapper logic (slide_preview) or this key changes what a render looks like. A test
# guards the wrapper helpers' source (tests/test_render_key.py).
RENDER_SCHEMA = 3     # 2: every reveal step (all_steps) whatever the slide restricts; 3: pages 1920 px wide

KIND_PROJECT = "project"        # under the project folder: rel path from the root
KIND_FRAMEWORK = "framework"    # under a LaTeX framework folder (slide_templates.framework_dirs): rel path from it
KIND_ALT_TEXT = "alt-text"      # a project alt-text file: the hash of its rows for the render's pictures (v8.69.0)
KIND_DRAWING = "alt-text of "   # + "tikz:ID": the hash of the alt-text.csv rows of a drawing (tikzillustration)
KIND_BIBLIOGRAPHY = "bibliography of "  # + the cited keys, comma-separated: the hash of their entries in a project .bib
KIND_MISSING_INPUT = "missing-input"   # a failed run's missing file: retry when it appears in a search folder

# Every release writes its number into the framework's \SMAppVersion line (packaging/make_release.py). A render that does
# not print it looks the same without it, so its manifest hashes that file as if the line said APP_VERSION_HASHED; else
# each release made every render stale. The value is the one v1.5.0-beta.2 shipped with, never to be changed: the
# renders made with that version, which hashed the file as it was, stay current that way.
APP_VERSION_FILE = "SlideMage_base.tex"
APP_VERSION_MACRO = "\\SMAppVersion"
APP_VERSION_HASHED = b"1.5.0-beta.2"
_APP_VERSION_RE = re.compile(rb"^(\\newcommand\{\\SMAppVersion\}\{)[^}\r\n]*(?=\})", re.MULTILINE)

_SKIPPED_PARTS = ("luatex-cache", ".build", "slidemage_preview_", "_slidemage_")
EVERY_RENDER_READS = ("alt-text.csv", "alt-text.json")      # media files every render reads, whatever its slide names


def unit_inputs(ctx: ProjectContext, paths, source_path: Path, texts: Optional[dict] = None) -> list[Path]:
    """The document's shared inputs, this slide's named inputs, and optional inputs no slide names.

    `texts` supplies captured buffers in place of saved sources, including any inlined by the wrapper.
    """
    texts = dict(texts or {})
    for path in {source_path, *[path for path in paths if compile_records.is_within(path, ctx.slides_dir)]}:
        if path not in texts:
            try:
                texts[path] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                texts[path] = ""
    slides, optional = ctx.slides_dir, (ctx.root / "media", ctx.root / "snippets")
    kept, maybe = [], []
    for path in paths:
        key = norm(path)
        if any(part in key for part in _SKIPPED_PARTS) or compile_records.is_within(path, ctx.previews_dir):
            continue
        if compile_records.is_within(path, slides):
            if key == norm(source_path):
                kept.append(path)                       # another slide does not change this one's page
        elif any(compile_records.is_within(path, folder) for folder in optional):
            (kept if path.name in EVERY_RENDER_READS else maybe).append(path)
        else:
            kept.append(path)
    def named(text):
        remaining, found = list(maybe), []
        grown = True
        while grown:                                    # a snippet may name the picture
            grown = False
            for path in remaining[:]:
                if path.stem in text:
                    remaining.remove(path)
                    found.append(path)
                    grown = True
                    if path.suffix == ".tex":
                        try:
                            text += path.read_text(encoding="utf-8", errors="replace")
                        except OSError:
                            pass
        return found

    own = named(texts[source_path])
    claimed = set(named("\n".join(texts.values())))
    return kept + own + [path for path in maybe if path not in claimed]


class Freshness(Enum):
    FRESH = "fresh"
    FRESH_NUMBERING_DIFFERS = "fresh, numbering differs"
    STALE = "stale"             # a render exists, but something it depends on changed
    MISSING = "missing"
    FAILED = "failed"           # failed with exactly this input state


@dataclass(frozen=True)
class Unit:
    deck: str                   # deck name ("" when rendered alone)
    macro: str
    id_slug: str
    version: Optional[str]
    conditions: tuple
    view: str
    language: str               # "EN" / "DE"
    frame_number: Optional[int]
    preamble_text: Optional[str]
    template: str
    source_path: Path
    context: str = ""           # the deck whose last compile a slide that needs its deck is typeset in ("": it does not)

    @property
    def label(self) -> str:
        return f"{self.deck or '-'}:{self.id_slug}:{self.view}:{self.language}"



def unit_for(target: PreviewTarget, view: str, language: str, deck: str = "") -> Unit:
    """The unit of a Preview target: its steps are dropped (all steps are rendered)."""
    deck = deck or (target.deck.name if target.deck is not None else "")
    # The preamble as this view sees it (view_themes): its theme and mode are part of the unit, so views with different
    # themes never share a render.
    preamble = view_themes.preamble_for_view(target.preamble_text, view)
    template = target.template if preamble is None else slide_templates.detect_template(preamble)
    return Unit(deck, target.macro, target.id_slug, target.version,
                () if target.macro == "slidestep" else tuple(target.conditions or ()), view, language.upper(),
                target.frame_number, preamble, template, target.source_path,
                deck if target.needs_context and deck else "")


def default_engine_fp() -> str:
    """The TeX engine and the operating system, without paths: portable between machines of one project."""
    return f"{compile_records.engine_version()}|{platform.system()}"


def machine_id() -> str:
    return text_sha256(platform.node())[:12]


def _json_hash(data) -> str:
    return text_sha256(json.dumps(data, sort_keys=True))


def _plain_text(row: str) -> str:
    """The strings of an alt-text row (_alt_rows), without JSON's escapes. A "%" there begins no comment."""
    found, pending = [], [json.loads(row)] if row.startswith(("[", "{")) else [row]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            found.append(value.replace("%", " "))
        elif isinstance(value, (list, dict)):
            pending += value.values() if isinstance(value, dict) else value
    return "\n".join(found)


@dataclass
class Manifest:
    entries: list = field(default_factory=list)     # [kind, rel, sha256]
    tex_digest: str = ""                            # of the TeX files' content states; local only
    tex_files: list = field(default_factory=list)   # [[path, state]] behind tex_digest
    stable: bool = True                             # False: a recorded input could not be hashed


class Resolver:
    """Keys, manifests and freshness for one project, over a HashCache and a store."""

    def __init__(self, ctx: ProjectContext, hashes: HashCache, store,
                 engine_fp: Optional[Callable[[], str]] = None) -> None:
        self.ctx, self.hashes, self.store = ctx, hashes, store
        self._engine_fp = engine_fp or default_engine_fp
        self._engine_cache: Optional[str] = None
        self._alt_memo: dict[str, tuple[Optional[str], tuple[dict, dict]]] = {}
        self._versionless: dict[str, str] = {}              # APP_VERSION_FILE's hash -> its hash without the version
        self._bibs: dict[str, bib_evidence.Bibliography] = {}      # a .bib file's hash -> what it holds
        self._kept_bibs: set[str] = set()                  # hashes of .bib files the store keeps (_keep_bibliography)
        self._cited_memo: dict[tuple, Optional[list]] = {}          # (.bib hash, tex file, its hash) -> the keys it cites, or None
        self._prints_memo: dict[tuple[str, str], bool] = {}     # (file, hash) -> whether it names the version macro

    @property
    def engine_fp(self) -> str:
        if self._engine_cache is None:
            self._engine_cache = self._engine_fp()
        return self._engine_cache

    # -- the fast key ------------------------------------------------------------

    def fast_key(self, unit: Unit, text: Optional[str] = None, *, strict=False, validation=None) -> Optional[str]:
        """The key of captured `text` (else the saved source), or None when the source cannot be read stably."""
        slide_sha = self.hashes.hash(unit.source_path, verify=strict) if text is None else text_sha256(text)
        if slide_sha is None:
            return None
        validation = validation or render_evidence.ValidationPass()
        configuration = validation.configuration(self.ctx.root, validation.build_env(self.ctx))
        return _json_hash({
            "schema": RENDER_SCHEMA, "slide": slide_sha,
            "call": [unit.macro, unit.id_slug, unit.version, list(unit.conditions)],
            "view": unit.view, "language": unit.language, "template": unit.template,
            "preamble": preamble_sha(unit.preamble_text),
            "engine": self.engine_fp, "configuration": configuration,
            **({"context": unit.context} if unit.context else {}),
            **({"app_version": version.VERSION_NUMBER} if APP_VERSION_MACRO in (unit.preamble_text or "") else {}),
            # What the wrapper tells TeX about the project's languages.
            "languages": deck_language.language_lines(self.ctx, unit.language),
        })

    def capture(self, unit: Unit, text: Optional[str] = None) -> dict:
        """Evidence captured before the render starts, never reconstructed from its finished inputs."""
        started = time.time()
        inventory = render_evidence.search_inventory(self.ctx.root, compiler.build_env(self.ctx))
        return dict(started=started, inventory=inventory, key=self.fast_key(unit, text, strict=True), text=text)

    def publishable(self, unit: Unit, evidence: dict, manifest: Manifest) -> bool:
        reason = self.unpublishable_reason(unit, evidence, manifest)
        if reason:
            # Not kept in the store: the preview shows the render anyway, as a temporary preview. The reason goes to
            # the debug log, since a render that is never stored costs a second compile next time (2026-12-03).
            _log.debug("render of %s not stored: %s", unit.label, reason)
        return not reason

    def unpublishable_reason(self, unit: Unit, evidence: dict, manifest: Manifest) -> str:
        """Why a finished render may not be stored ("" when it may): its inputs must be what they were when it
        started, or the stored record would claim a picture of files that look different now."""
        text = evidence.get("text")
        if not manifest.stable:
            return "its inputs were not stable while it ran"
        if evidence["key"] is None:
            return "it has no store key"
        if self.fast_key(unit, text, strict=True) != evidence["key"]:
            return "the slide or its inputs changed while it ran (the store key differs)"
        paths = [unit.source_path, *[self._resolve(kind, rel) for kind, rel, _sha in manifest.entries]]
        if text is not None:
            paths = [path for path in paths if path != unit.source_path]
        paths += [Path(path) for path, _state in manifest.tex_files]
        paths += [self.ctx.root / name for name in (".latexmkrc", "decks/.latexmkrc")
                  if (self.ctx.root / name).is_file()]
        try:
            for path in paths:
                if path is None:
                    return "an input of the manifest cannot be found"
                info = path.stat()
                if max(info.st_mtime, info.st_ctime) >= evidence["started"]:
                    which = "modified" if info.st_mtime >= evidence["started"] else "created or replaced"
                    return f"{path} was {which} while it ran"
            current = render_evidence.search_inventory(self.ctx.root, compiler.build_env(self.ctx))
            if render_evidence.inventory_state(current, paths) != render_evidence.inventory_state(evidence["inventory"], paths):
                return "a file it searched for appeared or disappeared while it ran"
            return ""
        except (OSError, ValueError) as exc:
            return f"an input could not be checked ({exc})"

    # -- manifests ---------------------------------------------------------------

    def build_manifest(self, inputs: list[str], text: str = "", preamble: str = "", *, failed: bool = False) -> Manifest:
        """The manifest of a finished render from the inputs it recorded (absolute paths). `text`: the slide's text as
        rendered, for a caller whose `inputs` leave the slide's file out (it can be an unsaved buffer). `preamble`: the
        deck's, whose macros may cite. `failed`: of a failed render, which any entry of a .bib file can have caused."""
        manifest = Manifest()
        seen: set[str] = set()
        tex = []
        states = render_evidence.FileStates(render_evidence.search_roots(self.ctx.root, compiler.build_env(self.ctx)))
        for name in [*inputs, *[str(self.ctx.media_dir / name) for name in EVERY_RENDER_READS
                                if (self.ctx.media_dir / name).is_file()]]:
            path = Path(name)
            key = norm(path)
            if key in seen or any(part in key for part in _SKIPPED_PARTS) or compile_records.is_within(path, self.ctx.previews_dir):
                continue
            seen.add(key)
            where = None
            for root, kind in [(self.ctx.root, KIND_PROJECT), *[(d, KIND_FRAMEWORK) for d in slide_templates.framework_dirs(self.ctx.root)]]:
                try:
                    rel = Path(os.path.normpath(path)).relative_to(os.path.normpath(root))
                except ValueError:
                    continue
                where = kind, rel.as_posix()
                break
            if where is None:
                state = states(path)
                if state is not None:
                    # The path as TeX read it, not `key`: normcase lower-cases it on Windows, and inventory_state
                    # matches its stem and place against the real-case names of the search inventory (2026-11-23).
                    tex.append([str(path), state])
                continue
            digest = self.hashes.hash(path, verify=True)
            if digest is None:
                manifest.stable = False
                continue
            manifest.entries.append([where[0], where[1], digest])
        if not self._prints_version(manifest.entries, text):
            for entry in manifest.entries:
                if entry[:2] == [KIND_FRAMEWORK, APP_VERSION_FILE]:
                    entry[2] = self._versionless_digest(self._resolve(*entry[:2]), entry[2])
        # Another picture's alt text must leave this render current (v8.69.0).
        for entry in manifest.entries:
            kind, rel, _sha = entry
            if kind == KIND_PROJECT and Path(rel).name in EVERY_RENDER_READS:
                entry[:] = [KIND_ALT_TEXT, rel, self._alt_digest(self.ctx.root / rel, manifest.entries)]
        manifest.entries += self._drawing_entries(manifest.entries, text)
        if not failed:
            self._narrow_bibliographies(manifest.entries, [text, preamble])     # after the alt texts: their sources cite
        manifest.entries.sort()
        tex.sort()
        manifest.tex_files = tex
        manifest.tex_digest = _json_hash(tex) if tex else ""
        return manifest

    def _resolve(self, kind: str, rel: str, frameworks=None) -> Optional[Path]:
        if kind in (KIND_PROJECT, KIND_ALT_TEXT) or kind.startswith((KIND_DRAWING, KIND_BIBLIOGRAPHY)):
            return self.ctx.root / rel
        for folder in slide_templates.framework_dirs(self.ctx.root) if frameworks is None else frameworks:
            if (folder / rel).is_file():
                return folder / rel
        return None

    def missing_input_entry(self, name: str) -> list:
        """Remember even a dependency TeX could not read, so restoring it invalidates a stored failure."""
        paths = {folder / name for folder in [self.ctx.decks_dir, *slide_templates.template_dirs(self.ctx.root),
                                            *citations.citation_dirs()]}
        state = [[str(path), self.hashes.hash(path)] for path in sorted(paths)]
        return [KIND_MISSING_INPUT, name, _json_hash(state)]

    # -- the app's version in the framework ----------------------------------------------

    def _versionless_digest(self, path: Optional[Path], sha: Optional[str]) -> Optional[str]:
        """The hash of APP_VERSION_FILE, whose own hash is `sha`, with APP_VERSION_HASHED for its version. `sha` when it
        cannot be read as that content now."""
        if path is None or sha is None:
            return sha
        if sha not in self._versionless:
            try:
                data = path.read_bytes()
            except OSError:
                return sha
            if hashlib.sha256(data).hexdigest() != sha:
                return sha
            self._versionless[sha] = hashlib.sha256(
                _APP_VERSION_RE.sub(lambda found: found[1] + APP_VERSION_HASHED, data)).hexdigest()
        return self._versionless[sha]

    def _prints_version(self, entries: list, text: str = "") -> bool:
        """Whether the slide's `text` or a project .tex file of `entries` names the version macro, as the manual's title
        slide does. Each content is read once."""
        if APP_VERSION_MACRO in text:
            return True
        for kind, rel, sha in entries:
            if kind != KIND_PROJECT or not rel.lower().endswith(".tex"):
                continue
            if (rel, sha) not in self._prints_memo:
                try:
                    found = APP_VERSION_MACRO.encode() in (self.ctx.root / rel).read_bytes()
                except OSError:
                    continue            # the file is gone: its own entry says so
                self._prints_memo[rel, sha] = found
            if self._prints_memo[rel, sha]:
                return True
        return False

    # -- the bibliography ------------------------------------------------------------

    def _bibliography(self, path: Path, sha: Optional[str]) -> Optional[bib_evidence.Bibliography]:
        """The .bib file `path`, whose hash is `sha`; None when it cannot be read as that content now."""
        if sha is None:
            return None
        if sha not in self._bibs:
            try:
                data = path.read_bytes()
            except OSError:
                return None
            if hashlib.sha256(data).hexdigest() != sha:
                return None
            self._bibs[sha] = bib_evidence.parse(data.decode("utf-8", errors="replace"))
        return self._bibs[sha]

    def _cited(self, entries: list, texts: list[str], bib_sha: str, *, verify=False) -> Optional[list[str]]:
        """The keys that `texts`, the project .tex files of `entries` and the alt-text rows of its pictures and drawings
        (their sources, which the page prints) cite; None when the whole .bib file counts.
        `verify`: also when one of those files is not what the entry says. Each content is read once."""
        bib = self._bibs[bib_sha]
        rows = [row for kind, rel, _sha in entries if kind == KIND_ALT_TEXT or kind.startswith(KIND_DRAWING)
                for row in self._alt_picks(self.ctx.root / rel, entries, kind)]
        found = [bib_evidence.cited_keys(texts, bib), bib_evidence.cited_keys(map(_plain_text, rows), bib)]
        for kind, rel, sha in entries:
            if kind != KIND_PROJECT or not rel.lower().endswith(".tex"):
                continue
            if verify and self.hashes.hash(self.ctx.root / rel) != sha:
                return None
            if (bib_sha, rel, sha) not in self._cited_memo:
                try:
                    text = (self.ctx.root / rel).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    return None
                self._cited_memo[bib_sha, rel, sha] = bib_evidence.cited_keys([text], bib)
            found.append(self._cited_memo[bib_sha, rel, sha])
        return None if None in found else sorted({key for keys in found for key in keys})

    def _narrow_bibliographies(self, entries: list, texts: list[str]) -> None:
        """Have each project .bib file of `entries` count with the cited entries only, where they can be told."""
        for entry in entries:
            kind, rel, sha = entry
            if kind != KIND_PROJECT or not rel.lower().endswith(".bib"):
                continue
            bib = self._bibliography(self.ctx.root / rel, sha)
            keys = self._cited(entries, texts, sha) if bib is not None else None
            if keys is not None:
                entry[:] = [KIND_BIBLIOGRAPHY + ",".join(keys), rel, bib.digest(keys)]

    def _bibliography_digest(self, kind: str, path: Path, *, strict=False) -> Optional[str]:
        bib = self._bibliography(path, self.hashes.hash(path, verify=strict))
        return None if bib is None else bib.digest(filter(None, kind.removeprefix(KIND_BIBLIOGRAPHY).split(",")))

    def _cites_the_same(self, rel: str, old: str, read: list, preamble: str, *, strict=False) -> bool:
        """Whether a render that recorded the whole .bib file `rel` with the hash `old` (SlideMage up to v1.5.0-beta.2)
        cites only entries that are the same now. The store keeps the content of such a file from a scan that still
        found it current (_keep_bibliography), so the first new entry after the update makes nothing stale."""
        if old not in self._bibs:
            text = self.store.bibliography(old)
            if text is None:
                return False
            self._bibs[old] = bib_evidence.parse(text)
        path = self.ctx.root / rel
        now = self._bibliography(path, self.hashes.hash(path, verify=strict))
        files = [entry for entry in read if not Path(entry[1]).is_absolute()]      # without lookup()'s line for the slide
        keys = self._cited(files, [preamble], old, verify=True) if now is not None else None
        return keys is not None and self._bibs[old].digest(keys) == now.digest(keys)

    def _keep_bibliography(self, rel: str, sha: str) -> None:
        """Keep the content of a .bib file that a render recorded whole, once per content."""
        if sha in self._kept_bibs:
            return
        try:
            data = (self.ctx.root / rel).read_bytes()
        except OSError:
            return
        if hashlib.sha256(data).hexdigest() == sha:
            self.store.keep_bibliography(sha, data.decode("utf-8", errors="replace"))
            self._kept_bibs.add(sha)

    def manifest_current(self, entries: list, *, strict=False, frameworks=None, read: Optional[list] = None,
                         preamble: Optional[str] = None) -> Optional[str]:
        """The first changed manifest path, or None when every entry is current. `read`: every file the render read, for a
        caller that leaves entries out. `preamble`: the deck's, of a finished render (None for a failed one, which any
        entry of a .bib file can have caused)."""
        for kind, rel, sha in entries:
            if kind == KIND_MISSING_INPUT:
                if self.missing_input_entry(rel)[2] != sha:
                    return rel
                continue
            path = self._resolve(kind, rel, frameworks)
            if path is None:
                return rel
            if kind == KIND_ALT_TEXT:
                if self._alt_digest(path, entries, strict=strict) != sha:
                    return rel
            elif kind.startswith(KIND_DRAWING):
                if self._drawing_digest(path, kind.removeprefix(KIND_DRAWING), strict=strict) != sha:
                    return rel
            elif kind.startswith(KIND_BIBLIOGRAPHY):
                if self._bibliography_digest(kind, path, strict=strict) != sha:
                    return rel
            elif kind == KIND_PROJECT and preamble is not None and rel.lower().endswith(".bib"):
                if self.hashes.hash(path, verify=strict) == sha:
                    self._keep_bibliography(rel, sha)
                elif not self._cites_the_same(rel, sha, entries if read is None else read, preamble, strict=strict):
                    return rel
            else:
                current = self.hashes.hash(path, verify=strict)
                if current != sha and not (
                        (kind, rel) == (KIND_FRAMEWORK, APP_VERSION_FILE) and self._versionless_digest(path, current) == sha
                        and not self._prints_version(entries if read is None else read)):
                    return rel
        return None

    # -- the alt-text files ----------------------------------------------------------

    def _alt_digest(self, path: Path, entries: list, *, strict=False) -> str:
        """The hash of the rows of the alt-text file `path` for the files in `entries`, matched as Slidemaster_alt.lua
        matches a picture: by its lower-case file name, or by the name without its extension."""
        return text_sha256("\n".join(sorted(self._alt_picks(path, entries, strict=strict))))

    def _alt_picks(self, path: Path, entries: list, kind: str = KIND_ALT_TEXT, *, strict=False) -> set[str]:
        """The rows behind _alt_digest, or those of the one drawing that `kind` names."""
        if kind != KIND_ALT_TEXT:
            return set(self._alt_rows(path, strict=strict)[0].get(kind.removeprefix(KIND_DRAWING), ()))
        names, stems = set(), set()
        for _kind, rel, _sha in entries:
            name = Path(rel).name.lower()
            if name not in EVERY_RENDER_READS:
                names.add(name)
                stems.add(Path(name).stem)
        by_name, by_stem = self._alt_rows(path, strict=strict)
        rows = {row for name in names for row in by_name.get(name, ())}
        return rows | {row for stem in stems for row in by_stem.get(stem, ())}

    def _drawing_entries(self, entries: list, text: str) -> list:
        """One entry for each tikzillustration in `text` and in the .tex files of `entries`. Its row in alt-text.csv
        (role, source) shapes the page as a picture's does, but there is no file _alt_digest could match it by. The entry
        names the drawing itself, since lookup() leaves the slide's own entry out."""
        csv_rel = next((rel for kind, rel, _sha in entries if kind == KIND_ALT_TEXT and rel.endswith(".csv")), None)
        if csv_rel is None:
            return []
        texts = [text]
        for kind, rel, _sha in entries:
            if kind == KIND_PROJECT and rel.lower().endswith(".tex"):
                try:
                    texts.append((self.ctx.root / rel).read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    pass
        names = {(alt_blocks.TIKZ_PREFIX + found[0]).lower()
                 for one in texts for found in alt_blocks.referenced_tikz_illustrations(one)}
        return [[KIND_DRAWING + name, csv_rel, self._drawing_digest(self.ctx.root / csv_rel, name)] for name in names]

    def _drawing_digest(self, path: Path, name: str, *, strict=False) -> str:
        return text_sha256("\n".join(sorted(self._alt_rows(path, strict=strict)[0].get(name, ()))))

    def _alt_rows(self, path: Path, *, strict=False) -> tuple[dict, dict]:
        """The rows of an alt-text file by lower-case file name and by stem, each a JSON string; read once per
        content (the scan asks for every unit of every deck)."""
        sha = self.hashes.hash(path, verify=strict)
        memo = self._alt_memo.get(str(path))
        if memo is not None and memo[0] == sha:
            return memo[1]
        rows: list[tuple[str, str]] = []
        try:
            text = path.read_text(encoding="utf-8-sig")
            if path.suffix.lower() == ".json":
                images = json.loads(text).get("images", {})
                rows = [(image, json.dumps([image, data], sort_keys=True)) for image, data in images.items()]
            else:
                lines = list(csv.reader(io.StringIO(text)))
                rows = [(fields[0], json.dumps(fields)) for fields in lines[1:] if fields and fields[0]]
        except (OSError, ValueError, AttributeError):
            rows = [("", sha or "")]          # unreadable: every render that reads it is out of date when it changes
        by_name: dict[str, list[str]] = {}
        by_stem: dict[str, list[str]] = {}
        for image, row in rows:
            name = image.replace("\\", "/").rsplit("/", 1)[-1].lower()
            by_name.setdefault(name, []).append(row)
            by_stem.setdefault(Path(name).stem, []).append(row)
        self._alt_memo[str(path)] = (sha, (by_name, by_stem))
        return by_name, by_stem

    def tex_current(self, record: dict, validation) -> bool:
        """Content checks with FileStates' process memo for unchanged TeX distribution files."""
        digest = record.get("tex_digest")
        if not digest or record.get("machine") != machine_id():
            return True
        if digest not in validation.tex:
            files = self.store.tex_files(digest)
            if files is None:
                validation.tex[digest] = False
            else:
                states = render_evidence.FileStates(render_evidence.search_roots(self.ctx.root, validation.build_env(self.ctx)))
                current = validation.inputs([path for path, _state in files], states)
                validation.tex[digest] = all(current[str(Path(path).absolute())] == state for path, state in files)
        return validation.tex[digest]

    # -- freshness ---------------------------------------------------------------

    def lookup(self, unit: Unit, key: Optional[str] = None, *, strict=False, validation=None) -> "Lookup":
        validation = validation or render_evidence.ValidationPass()
        key = self.fast_key(unit, strict=strict, validation=validation) if key is None else key
        if key is None:
            return Lookup(Freshness.MISSING, None, None, why="no render")
        frameworks = validation.framework_dirs(self.ctx.root)
        record = self.store.find(key)
        why = "inventory" if record is not None else "no render"
        if record is not None and record.get("inventory") is not None:
            env = validation.build_env(self.ctx)
            tex = [Path(path) for path, _state in self.store.tex_files(record.get("tex_digest", "")) or []]
            if strict:
                inputs = [unit.source_path, *[self._resolve(kind, rel, frameworks) for kind, rel, _sha in record["manifest"]], *tex]
                current = render_evidence.search_inventory(self.ctx.root, env, inputs=[path for path in inputs if path is not None])
            else:
                current = validation.inventory(self.ctx.root, env)
            paths = [unit.source_path, *[rel for _kind, rel, _sha in record["manifest"]], *tex]
            # The key already covers the requested source text, which can be an unsaved buffer.
            entries = [entry for entry in record["manifest"] if self._resolve(*entry[:2], frameworks) != unit.source_path]
            changed = self.manifest_current(entries, strict=strict, frameworks=frameworks, preamble=unit.preamble_text or "",
                                            read=[*record["manifest"], [KIND_PROJECT, str(unit.source_path), key]])
            if changed is not None:
                why = f"file {changed}"
            elif not self.tex_current(record, validation):
                why = "tex files"
            elif render_evidence.inventory_state(current, paths) == record["inventory"]:
                same = record.get("frame_number") == unit.frame_number
                return Lookup(Freshness.FRESH if same else Freshness.FRESH_NUMBERING_DIFFERS, record, key)
        failure = self.store.failure(key)
        if failure is not None:
            changed = self.manifest_current(failure["manifest"], strict=strict, frameworks=frameworks)
            if changed is None:
                return Lookup(Freshness.FAILED, None, key, failure)
            if record is None:
                why = f"file {changed}"
        # An older render of the same unit under another key (the slide changed): shown as outdated.
        previous = self.store.latest_for_unit(unit.label)
        if previous and why == "no render":
            why = "key changed"
        return Lookup(Freshness.STALE if previous else Freshness.MISSING, previous, key, why=why)


@dataclass
class Lookup:
    state: Freshness
    record: Optional[dict]
    key: Optional[str]
    failure: Optional[dict] = None
    why: str = ""

    @property
    def usable(self) -> bool:
        """The record's images are correct to show (apart from a footer page number)."""
        return self.state in (Freshness.FRESH, Freshness.FRESH_NUMBERING_DIFFERS)

    @property
    def final(self) -> bool:
        """The requested footer number is current, or a failure is recorded."""
        return self.state in (Freshness.FRESH, Freshness.FAILED)
