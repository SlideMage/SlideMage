# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The autosave history of a slide: the texts its current file had before, in slides/.backups/<file name>/.

A state is what the file held until the moment in its name, <YYYYmmdd-HHMMSS>-<computer>.tex (`-2` and so on for a
second one in that second). The computer keeps two that share the project folder from writing the same name. The Source
view adds a state at most once a minute while someone types (source_file.write_now), every other save adds one
each time. Backups without a computer in the name are from before the history.

Saving a version of the slide leaves an empty <time>-<computer>.version there. States older than one are covered by it
and go some days later (prune); edits no version was saved of since stay, and so do the backups from before the history
(user, 2026-12-21)."""
from __future__ import annotations

import logging
import platform
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from . import app_settings
from .project import ProjectContext

_log = logging.getLogger(__name__)
INTERVAL_S = 60                     # at most one state in this time while typing
DAYS_SETTING_KEY = "autosave_history_days"
DEFAULT_DAYS = 40                   # for work that comes round once a month
KEEP_ALWAYS = 0
VERSION_SUFFIX = ".version"
_TIME = "%Y%m%d-%H%M%S"
_NAME_RE = re.compile(r"(\d{8}-\d{6})(?:-([A-Za-z]\w*))?(?:-(\d+))?", re.ASCII)


def computer() -> str:
    """This computer's name as it stands in a file name: a letter first and no hyphen."""
    name = re.sub(r"\W+", "_", platform.node(), flags=re.ASCII).strip("_")[:24]
    return name if name[:1].isalpha() else f"pc_{name}"


def new_path(ctx: ProjectContext, path: Path, suffix: str = ".tex") -> Path:
    """A free name for a state (or a version mark) of `path` made now."""
    folder = ctx.slide_backups_dir / path.name
    stem = f"{datetime.now().strftime(_TIME)}-{computer()}"
    candidate, n = folder / f"{stem}{suffix}", 2
    while candidate.exists():
        candidate, n = folder / f"{stem}-{n}{suffix}", n + 1
    return candidate


@dataclass(frozen=True)
class State:
    path: Path
    until: datetime                 # the file had this text until then
    computer: Optional[str]         # None: a backup from before the history
    number: int = 1


def _read(folder: Path, suffix: str) -> list[State]:
    found = []
    try:
        entries = list(folder.glob(f"*{suffix}"))
    except OSError:
        return []
    for path in entries:
        match = _NAME_RE.fullmatch(path.stem)
        if match is None:
            continue
        try:
            until = datetime.strptime(match.group(1), _TIME)
        except ValueError:
            continue
        found.append(State(path, until, match.group(2), int(match.group(3) or 1)))
    return sorted(found, key=lambda state: (state.until, state.number, state.path.name), reverse=True)


def states(ctx: ProjectContext, path: Path) -> list[State]:
    """The earlier texts of `path`, newest first."""
    return _read(ctx.slide_backups_dir / path.name, ".tex")


def version_saved(ctx: ProjectContext, paths: Iterable[Path]) -> None:
    """Note that a version of these slides was just saved. A mark that cannot be written only keeps states longer."""
    for path in paths:
        mark = new_path(ctx, path, VERSION_SUFFIX)
        try:
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.touch()
        except OSError:
            _log.warning("Could not note the saved version of %s", path, exc_info=True)


def follow_moves(ctx: ProjectContext, moves: Iterable[tuple[Path, Path]]) -> None:
    """A renamed slide takes its history along; one that cannot move stays under the old name."""
    for src, dest in moves:
        old, new = ctx.slide_backups_dir / src.name, ctx.slide_backups_dir / dest.name
        if src.parent != ctx.slides_dir or not old.is_dir():
            continue
        try:
            new.mkdir(parents=True, exist_ok=True)
            for entry in list(old.iterdir()):
                if not (new / entry.name).exists():
                    entry.rename(new / entry.name)
            if not any(old.iterdir()):
                old.rmdir()
        except OSError:
            _log.warning("The history of %s could not follow its new name", src.name, exc_info=True)


def days_setting(ctx: ProjectContext) -> int:
    """For how many days a state stays after a version covers it; KEEP_ALWAYS: no cleanup."""
    value = app_settings.get(ctx, DAYS_SETTING_KEY, DEFAULT_DAYS)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else DEFAULT_DAYS


def prune(ctx: ProjectContext, now: Optional[datetime] = None) -> int:
    """Delete the states a version saved at least days_setting() days ago covers; returns how many. A slide whose
    file is gone keeps its history: it may be the only copy."""
    days = days_setting(ctx)
    if days == KEEP_ALWAYS or not ctx.slide_backups_dir.is_dir():
        return 0
    before = (now or datetime.now()) - timedelta(days=days)
    removed = 0
    for folder in ctx.slide_backups_dir.iterdir():
        if not folder.is_dir() or folder.is_symlink() or not (ctx.slides_dir / folder.name).is_file():
            continue
        due = [mark for mark in _read(folder, VERSION_SUFFIX) if mark.until <= before]
        if not due:
            continue
        for state in _read(folder, ".tex"):
            if state.computer is not None and state.until <= due[0].until:
                removed += _delete(state.path)
        # The newest mark that is due covers what the older ones did.
        for mark in due[1:]:
            _delete(mark.path)
    return removed


def _delete(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except OSError:
        return False
