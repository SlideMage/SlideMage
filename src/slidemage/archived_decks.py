# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the Archived decks window (ui/dialogs/archived_decks.py) tells about a deck in decks/archive/: when it was
archived, how many slides it has and in which versions, and its snapshots."""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from . import archive, deck_groups, deck_language, deck_outline, slide_language, slide_versioning, version_list
from .deck_groups import DEFAULT_GROUPS, DeckGroup
from .deck_scan import Deck
from .processes import command_output
from .project import ProjectContext

GIT, FILE = "git", "file"
NO_TAG = ""
_DAY = "day:"
_OCTAL_RE = re.compile(rb"\\([0-7]{3})")


@dataclass(frozen=True)
class ArchiveDate:
    """The day a deck was archived. `source` is None when the deck itself records it, else what the day is estimated
    from: GIT (the commit that added the file to decks/archive/) or FILE (its last change on disk)."""
    day: Optional[date]
    source: Optional[str] = None

    @property
    def text(self) -> str:
        if self.day is None:
            return "date unknown"
        if self.source is None:
            return self.day.isoformat()
        return f"about {self.day.isoformat()} (estimated from {'git' if self.source == GIT else 'the file date'})"


def recorded_date(deck: Deck) -> Optional[ArchiveDate]:
    """The day in the deck's version list; None for one archived before SlideMage wrote it there."""
    day = version_list.archived_on(deck.text)
    return ArchiveDate(day) if day else None


def _unquoted(name: str) -> str:
    """A path as git prints it: one with other than ASCII characters is in quotes, its UTF-8 bytes in octal."""
    if not (name.startswith('"') and name.endswith('"')):
        return name
    raw = _OCTAL_RE.sub(lambda m: bytes([int(m.group(1), 8)]), name[1:-1].encode("ascii", "replace"))
    return raw.decode("utf-8", "replace")


def _git_days(folder: Path) -> dict[str, date]:
    """{file name: the day git last saw it arrive in `folder`}, from one git call for all; empty without git."""
    output = command_output(["git", "-c", "core.quotepath=true", "log", "--diff-filter=A", "--no-renames", "--relative",
                             "--name-only", f"--format={_DAY}%as", "--", "."], cwd=folder)
    days: dict[str, date] = {}
    day = None
    for line in (output or "").splitlines():
        if line.startswith(_DAY):
            day = date.fromisoformat(line.removeprefix(_DAY))
        elif line and day is not None:
            days.setdefault(_unquoted(line), day)       # newest commit first
    return days


def archive_dates(ctx: ProjectContext, decks: Iterable[Deck]) -> dict[Path, ArchiveDate]:
    """The archive date of each deck, estimated where the deck does not record it. May run git: not for the GUI thread."""
    dates = {deck.path: recorded_date(deck) for deck in decks}
    if None in dates.values():
        days = _git_days(ctx.archive_dir)
        for path, known in dates.items():
            if known is None:
                dates[path] = ArchiveDate(days[path.name], GIT) if path.name in days else _file_date(path)
    return dates


def _file_date(path: Path) -> ArchiveDate:
    try:
        return ArchiveDate(date.fromtimestamp(path.stat().st_mtime), FILE)
    except OSError:
        return ArchiveDate(None, FILE)


def slide_count(deck: Deck) -> int:
    """How many different slides the deck calls."""
    return len({call.id_slug for call in deck_language.active_calls(deck)})


def tags_of(deck: Deck) -> tuple[str, ...]:
    """The deck's tags, or NO_TAG alone, so that every deck has something to filter by."""
    return tuple(dict.fromkeys(deck.tags)) or (NO_TAG,)


def tags_in_use(decks: Iterable[Deck], groups: Sequence[DeckGroup] = DEFAULT_GROUPS) -> list[tuple[str, str, int]]:
    """(tag, name, number of decks) of each tag the decks have: the project's groups in switcher order under their
    names, then tags that name no group (any more) as they are written, then the decks without one."""
    counts = Counter(tag for deck in decks for tag in tags_of(deck))
    names = {group.tag: group.heading or group.label for group in (*groups, deck_groups.MANUAL_GROUP)}
    order = [tag for tag in deck_groups.switcher_order(groups) if tag in counts]
    order += sorted(tag for tag in counts if tag not in names and tag != NO_TAG)
    if NO_TAG in counts:
        order.append(NO_TAG)
    return [(tag, names.get(tag) or tag or "No tag", counts[tag]) for tag in order]


@dataclass(frozen=True)
class ListedSlide:
    id_slug: str
    title: str
    version: Optional[str]          # "1-2-0"; None: it follows the slide's current file

    @property
    def version_text(self) -> str:
        return slide_versioning.version_label(self.version) if self.version else "latest"


def listed_slides(ctx: ProjectContext, deck: Deck) -> list[ListedSlide]:
    """The slides the deck shows with the version of each, in deck order: from its list, from a call that names a
    version, or the latest. The slides of other project languages, which the list keeps too, come last."""
    versions = {(call.id_slug, call.loaded_version): None for call in deck_language.active_calls(deck)}
    versions.update({(slug, kept): None for slug, kept in archive.called_slides(ctx, deck).items() if kept})
    slides = []
    for slug, version in versions:
        current = ctx.slides_dir / slide_language.current_name(slug)
        frozen = ctx.slides_dir / slide_language.frozen_name(slug, version) if version else current
        path = frozen if frozen.is_file() else current
        slides.append(ListedSlide(slug, deck_outline.slide_file_title(ctx, path, slug), version))
    return slides
