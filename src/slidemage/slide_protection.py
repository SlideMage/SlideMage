# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the Claude Code hook and the chat tools share about protecting a slide: which file is a slide's live or frozen
version, and whether an edit touches the protected parts. Dependency-light so the hook process starts fast."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import slide_language
from .project import ProjectContext
from .protected_regions import mask_protected_regions

PROTECTED_MESSAGE = (
    "That edit would change a protected part of the slide: the '%%' lines at the top of the file "
    "(such as '%% Included in decks:') or the \\setSlideVersion line. SlideMage manages those; leave "
    "them as they are and change only the rest of the slide. The ordinary '%' notes at the top may be edited.")


def slide_kind(ctx: ProjectContext, path: Path) -> str | None:
    """"current" / "frozen" for a file in slides/ that is a slide's current or frozen version."""
    if path.parent != ctx.slides_dir.resolve():
        return None
    try:
        macro, _id_slug, _version = slide_language.call_for_slide_path(path)
    except ValueError:
        return None
    return "current" if macro == "slide" else "frozen"


def protected_problem(before: str, after: str) -> str | None:
    """The message to give the model when `after` differs from `before` in a protected part.
    Guaranteed: the protected texts are unchanged and in the same order. The `%%` lines are found only inside the
    leading comment block (protected_regions), so moving them out of it, or putting a non-comment line above them,
    loses them and is refused too; the ordinary `%` notes around them may change (v0.14.40). Where a version line
    sits among the ordinary text is not checked."""
    def parts(text: str) -> list[str]:
        return list(mask_protected_regions(text).placeholders.values())

    return None if parts(before) == parts(after) else PROTECTED_MESSAGE


# -- the read-only SlideMage manual (docs/plans/extension-manual-slides.md, 5.4; user decision 2026-12-06) --------

MANUAL_MESSAGE = ("{name} is part of the SlideMage manual, which SlideMage keeps up to date: it cannot be changed. "
                  "Duplicate the slide to make your own copy.")
MANUAL_DECK_MESSAGE = ("{name} is the SlideMage manual's deck, which SlideMage keeps up to date: it cannot be changed. "
                       "Duplicate the deck or its slides to make your own.")
# Set to 1 on an extension author's computer: the manual of every project can be edited there.
EDIT_MANUAL_ENV = "SLIDEMAGE_EDIT_MANUAL"
_MANUAL_TAG_RE = re.compile(r"\\decktags\{([^}]*)\}")


def manual_editable(root: Path) -> bool:
    """Whether the manual may be changed in the project at `root`: in the example project of a SlideMage source
    checkout (where the manual is written), or with SLIDEMAGE_EDIT_MANUAL=1 (an extension author)."""
    if os.environ.get(EDIT_MANUAL_ENV, "").strip() == "1":
        return True
    try:
        root = root.resolve()
    except OSError:
        return False
    return root.name == "example" and (root.parent / "src" / "slidemage").is_dir() and (root.parent / ".git").exists()


# Where SlideMage records the files it copied into a project (bundled_copies.MANIFEST_PATH; not imported, to keep
# this module light for the hook process).
_MANIFEST = Path(".slidemage") / "bundled_copies.json"
_manual_ids_cache: dict[Path, tuple[int, frozenset[str]]] = {}


def manual_ids(ctx: ProjectContext) -> frozenset[str]:
    """The bare ids (case-folded) of the manual's slides in this project: every slide file that SlideMage copied in
    as part of the manual or of an extension's manual slides, as .slidemage/bundled_copies.json records them.
    Not "every id that starts with a digit": older projects can still have slides of their own with such ids."""
    path = ctx.root / _MANIFEST
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return frozenset()
    cached = _manual_ids_cache.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    ids = set()
    for key, part in (data.items() if isinstance(data, dict) else ()):
        if key == "framework" or not isinstance(part, dict) or not isinstance(part.get("files"), dict):
            continue
        for rel in part["files"]:
            if isinstance(rel, str) and rel.startswith("slides/") and rel.endswith(".tex"):
                ids.add(rel[len("slides/"):].split("-", 1)[0].casefold())
    result = frozenset(ids)
    _manual_ids_cache[path] = (stamp, result)
    return result


def is_manual_slide_path(ctx: ProjectContext, path: Path) -> bool:
    """A file in slides/ whose id is one of the manual's (manual_ids): any language and any version of it."""
    try:
        if path.resolve().parent != ctx.slides_dir.resolve():
            return False
    except OSError:
        return False
    return path.suffix.lower() == ".tex" and path.name.split("-", 1)[0].casefold() in manual_ids(ctx)


def is_manual_deck_text(text: str) -> bool:
    r"""Whether a deck's text tags it as the manual (\decktags{manual})."""
    return any("manual" in (t.strip() for t in m.group(1).split(",")) for m in _MANUAL_TAG_RE.finditer(text))


def is_manual_deck_path(ctx: ProjectContext, path: Path) -> bool:
    try:
        resolved = path.resolve()
        if path.suffix.lower() != ".tex" or resolved.parent not in {d.resolve() for d in ctx.deck_folders}:
            return False
        return is_manual_deck_text(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False


def manual_reason(ctx: ProjectContext, path: Path) -> str | None:
    """Why `path` must not be changed because it is part of the SlideMage manual, or None. Every edit path asks
    this one question; SlideMage's own writes (the manual and extension syncs, the "Included in decks" header) do
    not."""
    if manual_editable(ctx.root):
        return None
    if is_manual_slide_path(ctx, path):
        return MANUAL_MESSAGE.format(name=path.name)
    if is_manual_deck_path(ctx, path):
        return MANUAL_DECK_MESSAGE.format(name=path.name)
    return None
