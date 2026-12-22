# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Age rules for files that would otherwise grow without limit (user, 2026-12-21): .build leftovers and thumbnails,
cache folders without a render store and the old cache roots, update backups, a stopped page compile's folder."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from slidemage import compile_records, compiler, deck_snapshot, fileio, housekeeping, media_render, partial_compile, project, render_store
from slidemage.project import ProjectContext

DAY = 86400
UUID = "0123456789abcdef0123456789abcdef"


def _age(path: Path, days: float) -> None:
    """Set `path` and everything in it `days` days old."""
    when = time.time() - days * DAY
    for item in [*path.rglob("*"), path] if path.is_dir() else [path]:
        os.utime(item, (when, when))


def _folder(path: Path, days: float) -> Path:
    path.mkdir(parents=True)
    (path / "deck.log").write_text("log", encoding="utf-8")
    _age(path, days)
    return path


# --- .build ------------------------------------------------------------------------------------------------------

def test_build_leftovers_go_after_fourteen_days(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    build = ctx.build_dir
    old = [_folder(build / f"t-Deck-instructor-{UUID}", 15), _folder(build / f"pages-t-Deck-{UUID}", 15),
           _folder(build / f"snapshot-{UUID}", 15), _folder(build / f"snapshot-deck-{UUID}", 15)]
    recent = _folder(build / f"t-Deck-student-{UUID}", 13)
    touched = _folder(build / f"t-Other-{UUID}", 20)
    (touched / "fresh.aux").write_text("x", encoding="utf-8")       # one recent file keeps the whole folder
    other = [_folder(build / "preview-cache", 40), _folder(build / "theme-sample", 40),
             _folder(build / "compile-records", 40), _folder(build / "no-uuid-here", 40)]
    removed = housekeeping.prune_build(ctx)
    assert removed == 4 and not any(p.exists() for p in old)
    assert recent.is_dir() and touched.is_dir() and all(p.is_dir() for p in other)


def test_a_reserved_build_folder_stays(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    running = _folder(ctx.build_dir / f"t-Deck-{UUID}", 30)
    compiler.set_build_dir_active(running, True)
    try:
        assert housekeeping.prune_build(ctx) == 0 and running.is_dir()
    finally:
        compiler.set_build_dir_active(running, False)
    assert housekeeping.prune_build(ctx) == 1 and not running.exists()


def test_thumbnails_go_forty_days_after_their_last_use(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    thumbs = ctx.build_dir / "appendix-thumbs" / "gotham"
    thumbs.mkdir(parents=True)
    steps = ctx.build_dir / "step-thumbnails"
    steps.mkdir()
    old, used, recent, step_old = thumbs / "a.png", thumbs / "b.png", thumbs / "c.png", steps / "k-001.webp"
    for path, days in ((old, 41), (used, 41), (recent, 39), (step_old, 41)):
        path.write_bytes(b"png")
        _age(path, days)
    fileio.mark_used(used)
    assert used.stat().st_mtime > time.time() - DAY
    assert housekeeping.prune_build(ctx) == 2
    assert not old.exists() and not step_old.exists() and used.is_file() and recent.is_file()
    for path in (used, recent):
        path.unlink()
    housekeeping.prune_build(ctx)
    assert not thumbs.exists() and (ctx.build_dir / "appendix-thumbs").is_dir()  # emptied subfolders go, not the root


def test_mark_used_leaves_a_recent_file_alone(tmp_path):
    path = tmp_path / "t.png"
    path.write_bytes(b"x")
    _age(path, 3)
    before = path.stat().st_mtime
    fileio.mark_used(path)                  # younger than a week: no write, so a synced folder does not upload it
    assert path.stat().st_mtime == before
    fileio.mark_used(tmp_path / "missing.png")


# --- page compile --------------------------------------------------------------------------------------------------

@pytest.fixture
def page_plan(tmp_path, monkeypatch):
    ctx = ProjectContext.at(tmp_path)
    ctx.decks_dir.mkdir(parents=True, exist_ok=True)
    job = SimpleNamespace(jobname="t-Deck", deck=SimpleNamespace(path=ctx.decks_dir / "deck.tex"))
    monkeypatch.setattr(partial_compile, "wrapper_text", lambda plan: "x")
    monkeypatch.setattr(partial_compile, "_restore_full_aux", lambda *a: None)
    monkeypatch.setattr(compiler, "latexmk_command", lambda *a, **k: ["latexmk"])
    monkeypatch.setattr(compiler, "build_env", lambda ctx: {})
    return SimpleNamespace(context=ctx, job=job)


def _build_dirs(ctx):
    return [p for p in ctx.build_dir.iterdir() if p.name.startswith("pages-")]


def test_a_stopped_page_compile_leaves_no_folder(page_plan, monkeypatch):
    def stopped(cmd, *, outdir, **_):
        (outdir / "t-Deck.log").write_text("log", encoding="utf-8")
        return compiler.Build(1, outdir / "t-Deck.pdf", outdir / "t-Deck.log", "log", True)
    monkeypatch.setattr(compiler, "run_latexmk", stopped)
    with pytest.raises(partial_compile.PartialError, match="stopped"):
        partial_compile.run(page_plan, lambda _line: None)
    assert _build_dirs(page_plan.context) == []
    monkeypatch.setattr(compiler, "run_latexmk", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(partial_compile.PartialError, match="latexmk not found"):
        partial_compile.run(page_plan, lambda _line: None)
    assert _build_dirs(page_plan.context) == []


def test_a_failed_page_compile_keeps_its_log_for_the_age_rule(page_plan, monkeypatch):
    def failed(cmd, *, outdir, **_):
        (outdir / "t-Deck.log").write_text("! Undefined control sequence.", encoding="utf-8")
        return compiler.Build(1, outdir / "t-Deck.pdf", outdir / "t-Deck.log", "", False)
    monkeypatch.setattr(compiler, "run_latexmk", failed)
    with pytest.raises(partial_compile.PartialError, match="did not compile") as error:
        partial_compile.run(page_plan, lambda _line: None)
    [folder] = _build_dirs(page_plan.context)
    assert str(folder / "t-Deck.log") in str(error.value) and (folder / "t-Deck.log").is_file()
    _age(folder, 15)
    assert housekeeping.prune_build(page_plan.context) == 1 and not folder.exists()


# --- caches ---------------------------------------------------------------------------------------------------------

def test_cache_folders_without_a_render_store_and_old_roots_go_after_forty_days(tmp_path):
    ctx = ProjectContext.at(tmp_path / "Proj")
    base = project.cache_dir()
    current = project.project_cache_dir(ctx.root)
    current.mkdir(parents=True, exist_ok=True)
    own_old_pages, own_old_previews, _ = project.legacy_cache_roots(ctx.root)
    empty_old = base / "projects" / "emptyold"
    (empty_old / "previews").mkdir(parents=True)
    (empty_old / "previews" / "preview-maintenance.lock").touch()
    empty_recent = base / "projects" / "emptyrecent"
    (empty_recent / "previews").mkdir(parents=True)
    legacy_old = [_folder(base / "preview-cache" / "gone1", 41), _folder(base / "previews" / "gone2", 41)]
    legacy_recent = _folder(base / "previews" / "recent", 35)
    own = [_folder(own_old_pages, 60), _folder(own_old_previews, 60)]
    _age(empty_old, 41)
    _age(current, 60)
    housekeeping.prune_render_stores(ctx)
    assert not empty_old.exists() and not any(p.exists() for p in legacy_old)
    assert empty_recent.is_dir() and legacy_recent.is_dir() and current.is_dir() and all(p.is_dir() for p in own)
    for path in (legacy_recent, *own):
        _age(path, 41)
    other = ProjectContext.at(tmp_path / "Other")
    housekeeping.prune_render_stores(other)      # now judged from another project: all old, the old roots go too
    assert not (base / "preview-cache").exists() and not (base / "previews").exists()


def test_a_store_less_cache_whose_marker_names_an_existing_project_stays(tmp_path):
    ctx = ProjectContext.at(tmp_path / "Proj")
    marked = project.cache_dir() / "projects" / "marked"
    (marked / project.RENDER_STORE).mkdir(parents=True)
    (marked / project.RENDER_STORE / "project.txt").write_text(str(tmp_path), encoding="utf-8")
    _age(marked, 40)
    housekeeping.prune_render_stores(ctx)
    assert marked.is_dir()


# --- update backups ---------------------------------------------------------------------------------------------------

def _backup(ctx: ProjectContext, when: datetime, *parts: str) -> Path:
    folder = ctx.root / ".slidemage" / "backups" / when.strftime("%Y-%m-%d_%H%M%S")
    for part in parts:
        (folder / part).mkdir(parents=True)
        (folder / part / "file.tex").write_text("x", encoding="utf-8")
    return folder


def test_update_backups_go_after_ninety_days_but_compat_stays(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    now = datetime(2026, 12, 21, 12)
    old = _backup(ctx, now - timedelta(days=91), "framework", "manual", "ext-plugin-x")
    mixed = _backup(ctx, now - timedelta(days=200), "framework", "compat")
    recent = _backup(ctx, now - timedelta(days=89), "framework")
    odd = ctx.root / ".slidemage" / "backups" / "by-hand"
    (odd / "framework").mkdir(parents=True)
    assert housekeeping.prune_backups(ctx, now) == 4
    assert not old.exists()
    assert [p.name for p in mixed.iterdir()] == ["compat"] and (mixed / "compat" / "file.tex").is_file()
    assert (recent / "framework").is_dir() and (odd / "framework").is_dir()
    assert housekeeping.prune_backups(ProjectContext.at(tmp_path / "none"), now) == 0


def test_backups_leave_the_slide_autosave_history_alone(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    history = ctx.slide_backups_dir / "abc-EN-Gone"
    history.mkdir(parents=True)
    (history / "state.tex").write_text("x", encoding="utf-8")
    _age(history, 400)
    _backup(ctx, datetime.now() - timedelta(days=400), "manual")
    housekeeping.prune_backups(ctx)
    housekeeping.prune_build(ctx)
    assert (history / "state.tex").is_file()


# --- the small leftovers (user, 2026-12-22) ----------------------------------------------------------------------

def test_tikz_and_pdf_pictures_go_forty_days_after_their_last_use(tmp_path):
    ctx = ProjectContext.at(tmp_path / "Proj")
    tikz, pdfs = ctx.tikz_previews_dir, ctx.pdf_render_cache_dir
    for folder in (tikz, pdfs):
        folder.mkdir(parents=True)
    old, failed, recent, old_page = tikz / "a-1.png", tikz / "a-1.failed", tikz / "b-2.png", pdfs / "chart.png"
    for path, days in ((old, 41), (failed, 41), (recent, 39), (old_page, 41)):
        path.write_bytes(b"png")
        _age(path, days)
    lock = ctx.previews_dir / "preview-maintenance.lock"
    lock.write_bytes(b"")
    _age(lock, 400)
    assert housekeeping.prune_previews(ctx) == 3
    assert recent.is_file() and lock.is_file() and not any(p.exists() for p in (old, failed, old_page))


def test_a_cached_pdf_page_in_use_is_marked(tmp_path):
    ctx = ProjectContext.at(tmp_path / "Proj")
    pdf = tmp_path / "chart.pdf"
    pdf.write_bytes(b"%PDF")
    _age(pdf, 60)
    png = media_render.rendered_png_path(ctx, pdf)
    png.parent.mkdir(parents=True)
    png.write_bytes(b"png")
    _age(png, 41)
    assert media_render.ensure_rendered(ctx, pdf) == png and png.stat().st_mtime > time.time() - DAY
    assert housekeeping.prune_previews(ctx) == 0


def _record(ctx: ProjectContext, job: str, days: float) -> Path:
    folder = compile_records.records_dir(ctx.build_dir)
    folder.mkdir(parents=True, exist_ok=True)
    record = compile_records.record_path(ctx.build_dir, job)
    record.write_text("{}", encoding="utf-8")
    aux = _folder(compile_records.aux_dir(ctx.build_dir, job), days)
    _age(record, days)
    return aux


def test_compile_records_of_decks_that_are_gone_go_after_forty_days(tmp_path):
    ctx = ProjectContext.at(tmp_path / "Proj")
    for folder, name in ((ctx.decks_dir, "t-Talk"), (ctx.archive_dir, "t-Old")):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.tex").write_text("\\documentclass{beamer}\n", encoding="utf-8")
    kept = [_record(ctx, "t-Talk-instructor", 100), _record(ctx, "t-Talk-instructor-presenter", 100),
            _record(ctx, "t-Old-during-course", 100), _record(ctx, "t-Talk-extra-instructor", 100),
            _record(ctx, "t-Gone-instructor", 39)]
    gone = _record(ctx, "t-Gone-after-course", 41)
    assert housekeeping.prune_compile_records(ctx) == 1
    assert not gone.exists() and not compile_records.record_path(ctx.build_dir, "t-Gone-after-course").exists()
    assert all(aux.is_dir() for aux in kept)


def test_unfinished_snapshots_and_update_helper_folders_go_after_two_days(tmp_path):
    ctx = ProjectContext.at(tmp_path / "Proj")
    snapshots = deck_snapshot.snapshots_dir(ctx.root)
    dead = _folder(snapshots / f"{deck_snapshot.PARTIAL_PREFIX}talk_2026-12-01_10-00", 3)
    running = _folder(snapshots / f"{deck_snapshot.PARTIAL_PREFIX}talk_2026-12-22_10-00", 1)
    finished = _folder(snapshots / "talk_2026-12-01_10-00", 300)
    assert housekeeping.prune_partial_snapshots(ctx) == 1
    assert not dead.exists() and running.is_dir() and finished.is_dir()
    temp = tmp_path / "temp"
    swap_old, swap_new = _folder(temp / "slidemage-swap-abc", 3), _folder(temp / "slidemage-swap-def", 1)
    other = _folder(temp / "something-else", 300)
    assert housekeeping.prune_swap_folders(temp) == 1
    assert not swap_old.exists() and swap_new.is_dir() and other.is_dir()


def test_the_render_index_is_compacted_once_a_quarter_of_it_is_free(tmp_path, monkeypatch):
    import sqlite3
    root = tmp_path / "store"
    root.mkdir()
    index = root / "index.sqlite"
    db = sqlite3.connect(str(index))
    db.execute("CREATE TABLE t (x BLOB)")
    db.executemany("INSERT INTO t VALUES (?)", [(b"x" * 4000,) for _ in range(300)])
    db.commit()
    ctx = ProjectContext.at(tmp_path / "Proj")
    assert not render_store.compact_index(ctx, root)                # nothing free
    db.execute("DELETE FROM t")
    db.commit()
    db.close()
    full = index.stat().st_size
    assert not render_store.compact_index(ctx, root)                # free, but less than 8 MB
    monkeypatch.setattr(render_store, "COMPACT_MIN_BYTES", 1)
    assert render_store.compact_index(ctx, root) and index.stat().st_size < full / 4
    assert not render_store.compact_index(ctx, tmp_path / "none")
