# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""What "Empty pdf folder" and "Remove temp files" (Housekeeping) would delete, and the deleting.

Free of Qt: the Housekeeping sheet (ui/dialogs/housekeeping.py) shows the counts, the window
(ui/workspace/maintenance.py) asks and calls the removal. Startup also prunes forgotten caches (render stores,
cache folders without one, the per-project folders of the old cache roots), build leftovers older than
BUILD_LEFTOVER_DAYS, thumbnails unused for THUMBNAIL_DAYS and update backups older than BACKUP_DAYS (user, 2026-12-21), and the small leftovers (user,
2026-12-22): cached TikZ and PDF pictures and compile records of decks that are gone, after UNUSED_DAYS; the update
helper's folders in the temporary folder and unfinished snapshots, after DEAD_DAYS.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from collections.abc import Callable

from . import bundled_copies, compile_records, compiler, deck_scan, deck_snapshot, preview_build, project
from .progress import Progress
from .project import ProjectContext

# The project root's own workflow scratch folder (CONVERSION_NOTES.md) -- where a PPTX
# mid-conversion, a higher-resolution source image waiting to be cropped, or similar working
# input gets placed by hand. Unlike .build/ and decks/_slidemage_*.tex, this isn't SlideMage's
# own build output, but "Remove temp files" (2026-09-18, direct instruction) empties it too.

# Age rules (user, 2026-12-21). A failed or stopped compile's folder in .build/ keeps its log, which the error message
# names, for BUILD_LEFTOVER_DAYS; "Remove temp files" clears it sooner.
BUILD_LEFTOVER_DAYS = 14
THUMBNAIL_DAYS = 40            # .build/appendix-thumbs, .build/step-thumbnails: by last use (fileio.mark_used)
CACHE_DAYS = 40                # cache folders of other projects
# 40 days, longer than a month, for work that comes round monthly (user, 2026-12-22: every 30-day rule became 40).
UNUSED_DAYS = 40               # cached TikZ and PDF pictures by last use; compile records of decks that are gone
DEAD_DAYS = 2                  # what only a process that has ended used: no snapshot or update takes days
SWAP_PREFIX = "slidemage-swap-"     # updater.spawn_folder_swap's folders in the temporary folder
BACKUP_DAYS = 90               # .slidemage/backups/<time>/: the copies updates replaced; compat/ is never deleted
THUMBNAIL_DIRS = ("appendix-thumbs", "step-thumbnails")
KEPT_BACKUP = "compat"         # the user's own files changed by project updates (compat.py)
# <job>-<uuid>, pages-<job>-<uuid>, snapshot-<uuid>, snapshot-<kind>-<uuid>: one compile or snapshot each
_LEFTOVER_RE = re.compile(r".+-[0-9a-f]{32}")
_STAMP_FORMAT = "%Y-%m-%d_%H%M%S"       # bundled_copies.apply_update, compat.apply


@dataclass
class TempFiles:
    build: list[Path] = field(default_factory=list)       # items of .build/ (not the compile records)
    wrappers: list[Path] = field(default_factory=list)    # leftover _slidemage_*.tex wrappers in decks/
    scratch: list[Path] = field(default_factory=list)     # items of .temp/

    def __bool__(self) -> bool:
        return bool(self.build or self.wrappers or self.scratch)

    @property
    def count(self) -> int:
        return len(self.build) + len(self.wrappers) + len(self.scratch)


def pdf_files(ctx: ProjectContext) -> list[Path]:
    """The files directly in pdf/."""
    return [p for p in ctx.pdf_dir.iterdir() if p.is_file()] if ctx.pdf_dir.is_dir() else []


def delete_files(files: list[Path], on_progress: Callable[[Progress], None] | None = None) -> None:
    for n, path in enumerate(files, 1):
        path.unlink(missing_ok=True)
        if on_progress:
            on_progress(Progress.step(n, len(files), "Deleting"))


def find_temp_files(ctx: ProjectContext) -> TempFiles:
    wrappers = list(ctx.decks_dir.rglob("_slidemage_*.tex"))
    if not project.is_snapshot(ctx.root):
        # left behind by an interrupted snapshot; in a snapshot they're its own
        wrappers += ctx.decks_dir.rglob(f"{deck_snapshot.WRAPPER_PREFIX}*.tex")
    scratch = list(ctx.temp_dir.iterdir()) if ctx.temp_dir.exists() else []
    return TempFiles(compiler.removable_build_entries(ctx), [p for p in wrappers if not preview_build.is_active(p)], scratch)


def remove_temp_files(ctx: ProjectContext, found: TempFiles,
                      on_progress: Callable[[Progress], None] | None = None) -> None:
    paths = found.build + found.scratch + found.wrappers
    # A preview can start after the sheet counts files. Both the reservation
    # check and deletion use the same guard, including a live CLI's OS lock.
    with preview_build.cleanup_guard(paths, ctx.root) as permitted:
        if not permitted:
            return
        for n, path in enumerate(paths, 1):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
            if on_progress:
                on_progress(Progress.step(n, len(paths), "Removing"))


def _newest_mtime(folder: Path) -> float:
    """The newest modification time of `folder` and everything in it; now when it cannot be read (so it stays)."""
    try:
        newest = folder.stat().st_mtime
        for base, dirs, files in os.walk(folder, onerror=_raise):
            for name in (*dirs, *files):
                newest = max(newest, os.stat(os.path.join(base, name), follow_symlinks=False).st_mtime)
        return newest
    except OSError:
        return time.time()


def _raise(error: OSError) -> None:
    raise error


def _kept_by_marker(store: Path) -> bool:
    """A render store's project.txt names a project folder that still exists."""
    marker = store / "project.txt"
    if not marker.exists():
        return False
    project_folder = marker.read_text(encoding="utf-8")
    return bool(project_folder) and Path(project_folder).is_dir()


def prune_render_stores(ctx: ProjectContext) -> None:
    """Remove the caches of other projects unused for CACHE_DAYS days; keep the open project's. A project's whole
    cache root goes (one rmtree). With a render store it is judged by the store's index and goes only when its project
    folder no longer exists; render stores that earlier versions left in `render-store/<id>/` are judged the same way.
    A cache root without a render store, and a project's folder in the old roots `preview-cache/` and `previews/`, go
    when nothing in them changed for CACHE_DAYS days (opening that project renders again)."""
    base = project.cache_dir()
    keep = {project.project_cache_dir(ctx.root), *project.legacy_cache_roots(ctx.root)}
    before = time.time() - CACHE_DAYS * 86400
    candidates: list[tuple[Path, Path | None]] = [
        (folder, folder / project.RENDER_STORE) for folder in (base / "projects").glob("*")]
    candidates += [(store, store) for store in (base / "render-store").glob("*")]
    candidates += [(folder, None) for name in ("preview-cache", "previews") for folder in (base / name).glob("*")]
    for folder, store in candidates:
        if folder in keep or not folder.is_dir() or folder.is_symlink():
            continue
        try:
            index = store / "index.sqlite" if store is not None else None
            if index is not None and index.is_file():
                if index.stat().st_mtime >= before or _kept_by_marker(store):
                    continue
            elif _newest_mtime(folder) >= before or (store is not None and _kept_by_marker(store)):
                continue
        except (OSError, UnicodeError):
            continue
        shutil.rmtree(folder, ignore_errors=True)
    for name in ("preview-cache", "previews"):      # the old roots themselves, once empty
        try:
            (base / name).rmdir()
        except OSError:
            pass


def _prune_unused_files(folder: Path, before: float) -> int:
    """Delete the files in `folder` (any depth) last modified before `before`, then the folders left empty below it."""
    removed = 0
    for base, dirs, files in os.walk(folder, topdown=False):
        for name in files:
            path = Path(base, name)
            try:
                if path.is_symlink() or path.stat().st_mtime < before:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
        if Path(base) != folder:
            try:
                Path(base).rmdir()
            except OSError:
                pass
    return removed


def prune_build(ctx: ProjectContext, now: float | None = None) -> int:
    """Remove the compile and snapshot folders in .build/ untouched for BUILD_LEFTOVER_DAYS days (failed or stopped
    builds, a failed page compile) and the thumbnails unused for THUMBNAIL_DAYS days; returns how many entries went.
    A folder a running build reserved is never touched; the compile records and the preview caches (swept by
    slide_preview) stay."""
    now = time.time() if now is None else now
    removed = 0
    for entry in compiler.removable_build_entries(ctx):
        if entry.is_symlink() or not entry.is_dir():
            continue
        if entry.name in THUMBNAIL_DIRS:
            removed += _prune_unused_files(entry, now - THUMBNAIL_DAYS * 86400)
        elif _LEFTOVER_RE.fullmatch(entry.name) and _newest_mtime(entry) < now - BUILD_LEFTOVER_DAYS * 86400:
            with preview_build.cleanup_guard([entry], ctx.root) as permitted:
                if permitted:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += not entry.exists()
    return removed


def prune_backups(ctx: ProjectContext, now: datetime | None = None) -> int:
    """Remove from .slidemage/backups/<time>/ the copies that updates replaced (framework, manual, extensions) once
    they are BACKUP_DAYS days old; returns how many went. compat/ holds the user's own files and always stays, and so
    does a folder whose name is not a time stamp. Not the slides' autosave history (slides/.backups, slide_history)."""
    root = ctx.root / bundled_copies.BACKUP_DIR
    if not root.is_dir():
        return 0
    before = (now or datetime.now()) - timedelta(days=BACKUP_DAYS)
    removed = 0
    for stamp in root.iterdir():
        if not stamp.is_dir() or stamp.is_symlink():
            continue
        try:
            if datetime.strptime(stamp.name, _STAMP_FORMAT) >= before:
                continue
        except ValueError:
            continue
        for part in stamp.iterdir():
            if part.name == KEPT_BACKUP:
                continue
            if part.is_dir() and not part.is_symlink():
                shutil.rmtree(part, ignore_errors=True)
            else:
                part.unlink(missing_ok=True)
            removed += not part.exists()
        try:
            stamp.rmdir()
        except OSError:
            pass
    return removed


def prune_previews(ctx: ProjectContext, now: float | None = None) -> int:
    """Remove the cached TikZ pictures and rendered PDF pages (the project's `previews/` cache) unused for UNUSED_DAYS
    days; a reused one is marked (fileio.mark_used), so only those no slide shows any more go. Returns how many."""
    now = time.time() if now is None else now
    return sum(_prune_unused_files(folder, now - UNUSED_DAYS * 86400)
               for folder in (ctx.tikz_previews_dir, ctx.pdf_render_cache_dir) if folder.is_dir() and not folder.is_symlink())


def prune_compile_records(ctx: ProjectContext, now: float | None = None) -> int:
    """Remove the compile records (.build/compile-records/<job>.json and the folder <job>/ beside it) whose deck is
    gone, neither in decks/ nor archived, once the record is UNUSED_DAYS days old; returns how many went. A record
    whose job name begins with an existing deck's name stays, so a deck whose name begins another's keeps its own."""
    folder = compile_records.records_dir(ctx.build_dir)
    if not folder.is_dir():
        return 0
    now = time.time() if now is None else now
    names = [deck.name for deck in deck_scan.scan_decks(ctx)]
    removed = 0
    for record in folder.glob("*.json"):
        job = record.stem
        if any(job == name or job.startswith(name + "-") for name in names):
            continue
        aux = compile_records.aux_dir(ctx.build_dir, job)
        try:
            if max(record.stat().st_mtime, _newest_mtime(aux) if aux.is_dir() else 0) >= now - UNUSED_DAYS * 86400:
                continue
        except OSError:
            continue
        if aux.is_dir() and not aux.is_symlink():
            shutil.rmtree(aux, ignore_errors=True)
        record.unlink(missing_ok=True)
        removed += not record.exists()
    return removed


def prune_partial_snapshots(ctx: ProjectContext, now: float | None = None) -> int:
    """Remove the unfinished snapshots (`snapshots/.partial-*`) a crash left, once nothing in them changed for
    DEAD_DAYS days; returns how many went."""
    folder = deck_snapshot.snapshots_dir(ctx.root)
    return _prune_dead(folder.glob(deck_snapshot.PARTIAL_PREFIX + "*") if folder.is_dir() else (), now)


def prune_swap_folders(temp_dir: Path | None = None, now: float | None = None) -> int:
    """Remove the update helper's folders (`slidemage-swap-*` in the temporary folder) once DEAD_DAYS days old: the
    helper ends as soon as the update is in place. Returns how many went."""
    base = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    return _prune_dead(base.glob(SWAP_PREFIX + "*"), now)


def _prune_dead(entries, now: float | None) -> int:
    before = (time.time() if now is None else now) - DEAD_DAYS * 86400
    removed = 0
    for entry in entries:
        if entry.is_dir() and not entry.is_symlink() and _newest_mtime(entry) < before:
            shutil.rmtree(entry, ignore_errors=True)
            removed += not entry.exists()
    return removed
