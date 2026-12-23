# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Full-text search of the project's own source files, for the command palette
(2026-10-10; the slide search dialog of 2026-08-26 became its "Text in project
files" group).

Searched are every slide's `slides/<id>-<slug>-current.tex` (a slide's text is
what one searches for, with or without an image), the decks `decks/*.tex` and
`decks/archive/*.tex`, blocks holding slide calls, and `SlideMage.bib`. A plain
case-insensitive substring match against the raw source, not a regex or a maintained index: ~665 slide
files of a few KB each are re-read in well under a second, so there is nothing
to keep in sync. Matching the raw source is deliberate too: it also finds a
citation key, a macro name or an exact LaTeX fragment.

Archived slides (in `slides/archive/`, with no current file in `slides/` any more) are
searched too when asked for: one file each, the archived current file, else the highest version.

The palette runs the search on a worker thread and cancels it when the query
changes, hence `canceled`, asked between two files.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import alt_blocks, deck_language, languages
from .project import ProjectContext
from .slide_language import CURRENT_SUFFIX

# Characters of context kept on each side of the match: a palette row shows one line.
_SNIPPET_CONTEXT = 40
SLIDE_SUFFIX = CURRENT_SUFFIX
BIB_NAME = "SlideMage.bib"
_ARCHIVED_NAME = re.compile(r"(?P<slug>.+?)(?:-v(?P<version>\d+-\d+-\d+)|" + re.escape(SLIDE_SUFFIX[:-4]) + r")\.tex")


@dataclass(frozen=True)
class SearchHit:
    path: Path
    line: int       # 1-based line of the first match
    title: str      # "1y8 · Frame title" for a slide, else the path within the project
    snippet: str    # collapsed-whitespace context around the match
    archived: bool = False


def archived_slides(root: Path) -> dict[str, Path]:
    """id-slug -> the file that stands for it, for the slides that are only in slides/archive/ (old versions
    archived from a slide that is still there do not count)."""
    newest: dict[str, tuple[tuple[int, ...], Path]] = {}
    for path in (root / "slides" / "archive").glob("*.tex"):
        match = _ARCHIVED_NAME.fullmatch(path.name)
        if match is None or (root / "slides" / f"{match['slug']}{SLIDE_SUFFIX}").is_file():
            continue
        version = match["version"]
        rank = tuple(map(int, version.split("-"))) if version else (float("inf"),)    # the current file wins
        if match["slug"] not in newest or rank > newest[match["slug"]][0]:
            newest[match["slug"]] = (rank, path)
    return {slug: path for slug, (_rank, path) in sorted(newest.items())}


def project_files(root: Path, archived: bool = False) -> list[Path]:
    """The files that are searched, slides first (then, if `archived`, the archived slides)."""
    files = sorted((root / "slides").glob(f"*{SLIDE_SUFFIX}"))
    if archived:
        files += archived_slides(root).values()
    # "_slidemage_preview-*.tex" are the preview's throwaway wrappers.
    ctx = ProjectContext.at(root)
    files += [p for p in deck_language.deck_files(ctx) if not p.name.startswith("_")] + deck_language.block_files(ctx)
    bib = root / BIB_NAME
    return files + ([bib] if bib.is_file() else [])


def search_project(
    query: str, root: Path, canceled: Callable[[], bool] = lambda: False,
    allow: Callable[[Path], bool] = lambda path: True, archived: bool = False,
) -> list[SearchHit]:
    """One hit per file that contains `query` (case-insensitive): "which file has
    this text" is the question, not how often it appears. [] for a blank query, and
    whatever was found so far once `canceled()` says so. Only files `allow` accepts are read."""
    query = query.strip()
    if not query:
        return []
    needle = query.lower()
    hits: list[SearchHit] = []
    codes = languages.project_languages(ProjectContext.at(root)).codes
    for path in project_files(root, archived):
        if canceled():
            break
        if not allow(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        index = text.lower().find(needle)
        if index == -1:
            continue
        is_archived = path.parent == root / "slides" / "archive"
        if is_archived or path.name.endswith(SLIDE_SUFFIX):
            slide_id, title = alt_blocks.slide_title(text, path, codes)
            title = f"{slide_id} · {title}"
        else:
            title = path.relative_to(root).as_posix()
        hits.append(SearchHit(
            path=path, line=text.count("\n", 0, index) + 1, title=title,
            snippet=_snippet(text, index, len(query)), archived=is_archived))
    return hits


def _snippet(text: str, index: int, match_len: int) -> str:
    start = max(0, index - _SNIPPET_CONTEXT)
    end = min(len(text), index + match_len + _SNIPPET_CONTEXT)
    excerpt = " ".join(text[start:end].split())  # collapse newlines/indentation
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{excerpt}{suffix}"
