# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Move a deck's .tex file into decks/archive/, patching its own path
fallbacks so it keeps compiling from one directory deeper than decks/.

decks/archive/<name>.tex sits two levels below the project root instead of
one, so the deck's own \\input@path/\\graphicspath fallbacks (hard-coded for
exactly one level -- see README.md's directory-layout section) need an
extra "../". Prose comments are left
untouched -- only these specific functional lines.

For a deck using biblatex, the original two-branch
\\IfFileExists{SlideMage.bib}{...}{\\addbibresource{../SlideMage.bib}}
(supporting compile-from-root vs. compile-from-decks/) is replaced with a
single, unconditional \\addbibresource{../../SlideMage.bib} rather than
extended into a three-branch cascade (tried first, and confirmed broken by
inspecting the actual compile log): the extra \\IfFileExists branch didn't
resolve the way its own logic implies -- biber recorded "../SlideMage.bib"
(one level short) as the winning branch even though decks/SlideMage.bib
doesn't exist, and latexmk then silently vetoed running biber at all since
that path doesn't exist, leaving every citation unresolved with no fatal
error. This project always compiles archived decks through latexmk with
$do_cd (cwd is always decks/archive/ -- there's no separate "compiled from
a different depth" case for an archived file, unlike decks/ itself, which
genuinely needs to support both project-root and decks/ invocation), so the
correct relative path is knowable up front and doesn't need runtime probing.

A \\SMUseBibliography call gets "../" before its file for the same reason (auto_bibliography.one_level_down): it looks
in the deck's folder and one above, and the project's .bib is two above.

An archived deck also keeps the slide versions it has on that day: their list goes into its preamble
(version_list.py), and the slides of shared blocks are written into the deck (block_copies.py). unarchive_deck() is the way back.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from . import auto_bibliography, block_copies, deck_language, languages, slide_language, slide_protection, slide_versioning, version_list
from .deck_scan import Deck, deck_from_text
from .fileio import Edits, read_text_exact, write_text_exact, write_texts
from .project import ProjectContext
from .processes import move_file

INPUT_PATH_RE = re.compile(r"\\def\\input@path\{\{\.\./\}\}")
GRAPHICSPATH_RE = re.compile(r"\\graphicspath\{\{\.\./\}\}")
BIB_IFFILEEXISTS_RE = re.compile(
    r"\\IfFileExists\{SlideMage\.bib\}\{\\addbibresource\{SlideMage\.bib\}\}"
    r"\{\\addbibresource\{\.\./SlideMage\.bib\}\}"
)
_BIB_ACTIVE = r"\IfFileExists{SlideMage.bib}{\addbibresource{SlideMage.bib}}{\addbibresource{../SlideMage.bib}}"


def _paths(deck: Deck):
    """(active pattern, archived line, (archived pattern, active line), name) of each path line of a deck."""
    lines = [(INPUT_PATH_RE, r"\def\input@path{{../../}}", r"\def\input@path{{../}}", "\\input@path"),
             (GRAPHICSPATH_RE, r"\graphicspath{{../../}}", r"\graphicspath{{../}}", "\\graphicspath")]
    if deck.uses_biblatex:
        lines.append((BIB_IFFILEEXISTS_RE, r"\addbibresource{../../SlideMage.bib}", _BIB_ACTIVE, "\\addbibresource"))
    return [(pattern, archived, (re.compile(re.escape(archived)), active), what)
            for pattern, archived, active, what in lines]


INPUT_CALL_RE = re.compile(r"\\input\{([^}]+)\}")


def _sibling_dependencies(deck: Deck) -> list[str]:
    """Bare \\input{X} calls (no path separator, e.g. \\input{test-slides})
    whose X.tex lives alongside the deck in decks/ itself -- unlike
    \\input{SlideMage_template_uni-*} (a project-root resource, handled by
    the path fallbacks this module patches) or \\input{slides/...} (already
    has its own path), a bare same-directory sibling has no fallback at all:
    it resolves relative to cwd only. Archiving moves *only* the requested
    deck's own .tex (per how this feature was scoped), so a deck depending
    on such a sibling would silently break once one level deeper than it."""
    siblings = []
    for name in INPUT_CALL_RE.findall(deck.text):
        if "/" in name or "\\" in name:
            continue
        if name.startswith("SlideMage_template_"):
            continue
        if (deck.path.parent / f"{name}.tex").exists():
            siblings.append(name)
    return siblings


@dataclass(frozen=True)
class SlideVersions:
    """The saved versions of a deck's slides that follow their current file, in deck order."""
    versions: dict[str, str]        # id-slug -> "1-2-0", what the archived deck gets
    edited: tuple[str, ...]         # of those: slides with edits not saved as a version, which the deck will not show
    unsaved: tuple[str, ...]        # slides with edits and no file of their last version: nothing to keep before saving
    edits: Edits                    # the version files to write first (a version gets its file only when it is edited)


def called_slides(ctx: ProjectContext, deck: Deck) -> dict[str, Optional[str]]:
    """{id-slug: the version the deck's list keeps, else None} of every slide the deck's calls name without a version,
    in any language of the project, in deck order."""
    active = deck_language.active_calls(deck)
    calls = list(active)
    links = slide_language.links_for(ctx)
    for code in languages.project_languages(ctx).codes:
        calls += [slot.call for slot in deck_language.slots(ctx, active, code, links=links)]
    return {call.id_slug: call.kept_version for call in calls if call.version is None}


def _saved_state(current: Path, slug: str, raw: str) -> tuple[slide_versioning.Version, bool, Optional[str]]:
    """(the version the current text is based on, whether it has edits since, that version's file or None). An edit made
    outside SlideMage has no "+" yet, so the texts are compared too."""
    version, changed = slide_versioning.parse_marker(raw) or (slide_versioning.DEFAULT_BASELINE, False)
    frozen = slide_versioning.frozen_path(current, slug, version)
    saved = read_text_exact(frozen) if frozen.is_file() else None
    return version, changed or (saved is not None and slide_versioning.changed_since(saved, raw)), saved


def slide_versions(ctx: ProjectContext, deck: Deck) -> SlideVersions:
    """What `deck` would keep if it were archived now. Saved versions only, never edits (user, 2026-12-21)."""
    versions, edited, unsaved, edits = {}, [], [], {}
    for slug, kept in called_slides(ctx, deck).items():
        current = ctx.slides_dir / slide_language.current_name(slug)
        if kept is not None:
            versions[slug] = kept
            continue
        if not current.is_file():
            continue            # a call of a slide that is gone fails as before
        raw = read_text_exact(current)
        version, changed, saved = _saved_state(current, slug, raw)
        frozen = slide_versioning.frozen_path(current, slug, version)
        if changed and slide_protection.manual_reason(ctx, current) is not None:
            # A manual slide is updated in place, without a version of its own, and is not the user's to save: what it
            # shows now gets the next free number.
            while saved is not None and slide_versioning.changed_since(saved, raw):
                version = slide_versioning.bump(version, "patch")
                frozen = slide_versioning.frozen_path(current, slug, version)
                saved = read_text_exact(frozen) if frozen.is_file() else None
            changed = False
        if changed and saved is None:
            unsaved.append(slug)
            continue
        if changed:
            edited.append(slug)
        if saved is None:
            edits[frozen] = (None, slide_versioning.marked_raw(raw, version) if slide_versioning.parse_marker(raw) else raw)
        versions[slug] = slide_versioning.format_hyphen(version)
    return SlideVersions(versions, tuple(edited), tuple(unsaved), edits)


def _keep(ctx: ProjectContext, deck: Deck, text: str, day: date) -> tuple[str, Edits]:
    """`text` (the deck's, its paths perhaps patched) with the shared blocks written out and the list of what the deck
    keeps, and the files to write."""
    found = slide_versions(ctx, deck)
    if found.unsaved:
        raise ValueError(f"{deck.name}: save a version first of {', '.join(found.unsaved)}. "
                         "The edits have no saved version yet, so the archived deck could not keep one.")
    return version_list.write(block_copies.copy_blocks(ctx, deck, text), found.versions, day), found.edits


def _patched(text: str, deck: Deck, changes) -> str:
    """`text` with each (pattern, replacement, what it is) of `changes`; ValueError when one is not there."""
    for pattern, replacement, what in changes:
        text, count = pattern.subn(lambda _m, new=replacement: new, text)
        if not count:
            raise ValueError(f"{deck.name}: its {what} line does not look as SlideMage writes it, so the deck would "
                             "not find the project's files after the move. Nothing was changed.")
    return text


def _move(ctx: ProjectContext, deck: Deck, dest: Path, raw: str, text: str, edits: Edits) -> Path:
    """Write the version files, then move the deck and write its new text."""
    if dest.exists():
        raise FileExistsError(f"{dest} already exists")
    dest.parent.mkdir(parents=True, exist_ok=True)
    write_texts({deck.path: (raw, raw), **edits})       # refuses when the deck has changed on disk since it was read
    move_file(deck.path, dest, ctx.root)
    write_text_exact(dest, text)
    return dest


def archive_deck(ctx: ProjectContext, deck: Deck, today: Optional[date] = None) -> Path:
    """Move decks/<name>.tex to decks/archive/<name>.tex (via `git mv` in a git working tree, else a plain move),
    with its paths patched for the extra directory depth and the list of the slide versions it keeps
    (version_list.py). Everything is worked out before the first write. Returns the new path."""
    if deck.archived:
        raise ValueError(f"{deck.name} is already archived")

    siblings = _sibling_dependencies(deck)
    if siblings:
        raise RuntimeError(
            f"{deck.name}: \\input{{}}s sibling file(s) in decks/ itself "
            f"({', '.join(siblings)}) that archiving would leave behind -- "
            "only this deck's own .tex would move, breaking that \\input{}. "
            "Not supported for decks structured this way; move/copy the "
            "sibling(s) into decks/archive/ by hand first if needed."
        )
    raw = read_text_exact(deck.path)
    deck = deck_from_text(deck.path, raw)
    text = _patched(raw, deck, [(active, archived, what) for active, archived, _back, what in _paths(deck)])
    text = auto_bibliography.one_level_down(text)
    text, edits = _keep(ctx, deck, text, today or date.today())
    return _move(ctx, deck, ctx.archive_dir / deck.path.name, raw, text, edits)


@dataclass(frozen=True)
class KeptSlide:
    """A slide an archived deck keeps, beside what it would show when it followed the latest version."""
    id_slug: str
    title: str
    kept: str                       # "1-2-0"
    latest: Optional[str]           # the last saved version; None when the slide no longer exists
    edited: bool = False            # the slide has edits that are not a version yet


def kept_slides(ctx: ProjectContext, deck: Deck) -> list[KeptSlide]:
    """The slides of `deck`'s version list that it calls, in deck order."""
    from . import deck_outline

    slides = []
    for slug, kept in called_slides(ctx, deck).items():
        if kept is None:
            continue
        current = ctx.slides_dir / slide_language.current_name(slug)
        latest, edited = None, False
        if current.is_file():
            version, edited, _saved = _saved_state(current, slug, read_text_exact(current))
            latest = slide_versioning.format_hyphen(version)
        path = ctx.slides_dir / slide_language.frozen_name(slug, kept)
        slides.append(KeptSlide(slug, deck_outline.slide_file_title(ctx, path if path.is_file() else current, slug),
                                kept, latest, edited))
    return slides


def unarchive_deck(ctx: ProjectContext, deck: Deck, latest: Collection[str] = (), linked: Collection[str] = ()) -> Path:
    """Move decks/archive/<name>.tex back to decks/, its paths with it. The slides in `latest` (id-slugs) come off its
    version list and follow the latest version again; the others stay on it. A pinned call stays as it is written.
    The blocks in `linked` (their file stems) are linked again, so the deck shows their slides as they are now; the
    others stay copies in the deck."""
    if not deck.archived:
        raise ValueError(f"{deck.name} is not archived")
    raw = read_text_exact(deck.path)
    deck = deck_from_text(deck.path, raw, archived=True)
    text = _patched(raw, deck, [(back, active, what) for _a, _b, (back, active), what in _paths(deck)])
    text = auto_bibliography.one_level_up(block_copies.link_again(text, linked))
    kept = {slug: version for slug, version in called_slides(ctx, deck_from_text(deck.path, text, archived=True)).items()
            if version and slug not in latest}
    return _move(ctx, deck, ctx.decks_dir / deck.path.name, raw, version_list.write(text, kept), {})


def unlocked_decks(decks: Iterable[Deck]) -> list[Deck]:
    """The archived decks that still follow the current file of a slide: archived before SlideMage kept versions."""
    return [deck for deck in decks if deck.archived and not version_list.has_list(deck.text)
            and any(call.loaded_version is None for call in deck_language.active_calls(deck))]


def lock_deck(ctx: ProjectContext, deck: Deck) -> None:
    """Give a deck archived earlier the list of today's versions. Its list has no archive date: nobody noted it.
    Its \\SMUseBibliography call, which archiving did not move then, is put right as well."""
    raw = read_text_exact(deck.path)
    text, edits = _keep(ctx, deck_from_text(deck.path, raw, archived=True),
                        auto_bibliography.found_from(raw, deck.path.parent), None)
    write_texts({**edits, deck.path: (raw, text)})
