# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""A render that succeeded must not die on a build file that is locked for a moment.

direct report 2026-10-11: compiling single slides several times in a row left the status bar
showing a render as running forever. The log ended with latexmk's last line, .build/ kept the
files of those jobs (.fls and others), and no PASS/FAIL line appeared: the cleanup after the
compile raised PermissionError (a locked file in the cloud-synced folder), which the render
thread did not catch.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from slidemage import compiler, slide_preview


def _fake_run_streamed(build_dir: Path):
    def run(cmd, *, cwd, env, log, on_line=None, **kwargs):
        jobname = next(a for a in cmd if a.startswith("-jobname=")).split("=", 1)[1]
        for suffix, text in ((".pdf", "%PDF-1.5 fake"), (".log", "no problems"),
                             (".fls", "x"), (".aux", "x"), (".synctex.gz", "x")):
            (build_dir / f"{jobname}{suffix}").write_text(text, encoding="utf-8")
        log("Latexmk: All targets are up-to-date")
        return 0
    return run


def _render(ctx, lines):
    # reuse_build=False is the fresh-job path with the .build/ cleanup
    return slide_preview.compile_and_extract(ctx, "x", "abc-EN-Test", lines.append, reuse_build=False)


@pytest.fixture
def project(monkeypatch, tmp_path):
    build = tmp_path / ".build"
    build.mkdir()
    (tmp_path / "decks").mkdir()
    monkeypatch.setattr(slide_preview, "build_env", lambda ctx: {})
    monkeypatch.setattr(slide_preview, "_LOCK_RETRY_DELAY", 0)
    # renders must never touch the real temp directory
    fake_temp = tmp_path / "temp"
    fake_temp.mkdir()
    monkeypatch.setattr(slide_preview.tempfile, "tempdir", str(fake_temp))
    monkeypatch.setattr(compiler, "run_streamed", _fake_run_streamed(build))
    return build


def test_locked_build_file_does_not_fail_a_finished_render(ctx, monkeypatch, project):
    real_unlink = Path.unlink

    def locked_unlink(self, *args, **kwargs):
        if self.suffix == ".fls":
            raise PermissionError(32, "The process cannot access the file")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked_unlink)
    lines: list[str] = []

    pdf = _render(ctx, lines)

    assert pdf.exists() and pdf.read_text(encoding="utf-8").startswith("%PDF")
    assert any(line.startswith("==== PASS: render of abc-EN-Test") for line in lines)
    assert any("could not be deleted" in line for line in lines)
    # everything that could be deleted was, the wrapper in .build/preview-wrappers/ too
    assert {p.suffix for p in project.iterdir() if p.is_file()} == {".fls"}
    assert not any((project / "preview-wrappers").iterdir())


def test_stale_preview_leftovers_are_swept_by_the_next_render(ctx, project):
    old = project / "preview-old-deadbeef.fls"
    old.write_text("x", encoding="utf-8")
    long_ago = time.time() - 2 * slide_preview._STALE_PREVIEW_AGE
    import os
    os.utime(old, (long_ago, long_ago))
    young = project / "preview-young-cafebabe.fls"
    young.write_text("x", encoding="utf-8")

    _render(ctx, [])

    assert not old.exists()
    assert young.exists()


def test_renders_older_than_24_hours_are_deleted(tmp_path):
    import os

    day = 24 * 3600

    def make(name: str, age: float, extra_dir: bool = False) -> Path:
        folder = tmp_path / name
        folder.mkdir()
        pdf = folder / "abc.pdf"
        pdf.write_text("%PDF", encoding="utf-8")
        if extra_dir:
            (folder / "sub").mkdir()
        then = time.time() - age
        os.utime(pdf, (then, then))
        os.utime(folder, (then, then))
        return folder

    old = make("slidemage_preview_old", day + 60)
    young = make("slidemage_preview_young", day - 3600)
    foreign = make("something_else", 10 * day)
    odd = make("slidemage_preview_odd", 10 * day, extra_dir=True)

    removed = slide_preview.sweep_old_renders(temp_dir=tmp_path)

    assert removed == 1
    assert not old.exists()
    assert young.exists() and foreign.exists() and odd.exists()


def _render_folder(temp: Path, name: str, age: float) -> Path:
    import os

    folder = temp / name
    folder.mkdir(parents=True)
    pdf = folder / "abc.pdf"
    pdf.write_text("%PDF", encoding="utf-8")
    then = time.time() - age
    os.utime(pdf, (then, then))
    os.utime(folder, (then, then))
    return folder


def test_the_cleanup_age_is_the_project_setting_and_never_keeps_every_render(tmp_path):
    # v8.21.0: Settings -> General, "Delete single-slide renders"
    from slidemage import app_settings
    from slidemage.project import ProjectContext

    ctx = ProjectContext.at(tmp_path / "project")
    temp = tmp_path / "temp"
    hour = 3600
    assert slide_preview.render_cleanup_hours(ctx) == 24          # out of the box
    two_hours = _render_folder(temp, "slidemage_preview_two_hours", 2 * hour)
    two_days = _render_folder(temp, "slidemage_preview_two_days", 48 * hour)

    assert slide_preview.sweep_renders(ctx, temp) == 1            # 24 hours: only the two-day-old one
    assert two_hours.exists() and not two_days.exists()

    app_settings.set(ctx, slide_preview.RENDER_CLEANUP_SETTING_KEY, slide_preview.RENDER_CLEANUP_NEVER)
    assert slide_preview.sweep_renders(ctx, temp) == 0
    assert two_hours.exists()

    app_settings.set(ctx, slide_preview.RENDER_CLEANUP_SETTING_KEY, 1)
    assert slide_preview.sweep_renders(ctx, temp) == 1
    assert not two_hours.exists()


def test_an_unreadable_cleanup_setting_means_24_hours(tmp_path):
    from slidemage import app_settings
    from slidemage.project import ProjectContext

    ctx = ProjectContext.at(tmp_path / "project")
    for value in ("soon", -5, None):
        app_settings.set(ctx, slide_preview.RENDER_CLEANUP_SETTING_KEY, value)
        assert slide_preview.render_cleanup_hours(ctx) == 24


def test_a_saved_thirty_days_now_means_forty(tmp_path):
    from slidemage import app_settings
    from slidemage.project import ProjectContext
    ctx = ProjectContext.at(tmp_path)
    app_settings.set(ctx, slide_preview.RENDER_CLEANUP_SETTING_KEY, 720)
    assert slide_preview.render_cleanup_hours(ctx) == 960 == 40 * 24
