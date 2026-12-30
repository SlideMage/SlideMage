# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import io
import threading
from pathlib import Path

import pytest
from slidemage.project import ProjectContext


def _configure_compiler(monkeypatch, tmp_path):
    from slidemage import compiler
    from slidemage.deck_scan import Deck

    project_root = tmp_path / "project"
    deck_dir = project_root / "decks"
    deck_dir.mkdir(parents=True)
    deck_path = deck_dir / "demo.tex"
    deck_path.write_text("\\documentclass{beamer}\n", encoding="utf-8")
    build_dir = project_root / ".build"
    build_dir.mkdir()
    pdf_dir = project_root / "pdf"
    deck = Deck(
        name="demo",
        path=deck_path,
        archived=False,
        text="",
        supports_version=True,
        uses_biblatex=False,
        preamble_end=0,
        chapters=[],
        output_folders={},
        tags=[],
    )
    monkeypatch.setattr(compiler, "build_env", lambda ctx: {})
    return compiler, deck, build_dir, pdf_dir, deck_path


def _fake_latexmk(monkeypatch, ctx, outputs, commands, log_text="No errors found.\n", wrappers=None):
    from slidemage import compiler

    class FakeProcess:
        def __init__(self, command, **_kwargs):
            self.command = list(command)
            commands.append(self.command)
            if wrappers is not None:
                wrappers.append((ctx.root / self.command[-1]).read_bytes())
            self.stdout = io.StringIO("")
            self.output = outputs.pop(0)

        def wait(self):
            output_dir = Path(next(
                item.split("=", 1)[1] for item in self.command
                if item.startswith("-outdir=")
            ))
            jobname = next(
                item.split("=", 1)[1] for item in self.command
                if item.startswith("-jobname=")
            )
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / f"{jobname}.pdf").write_bytes(self.output)
            (output_dir / f"{jobname}.log").write_text(
                log_text, encoding="utf-8"
            )
            return 0

    monkeypatch.setattr(compiler.subprocess, "Popen", FakeProcess)


@pytest.mark.parametrize("biber_needed", [False, True], ids=["clean", "failed-bibliography"])
def test_run_job_uses_only_its_fresh_configured_pdf(ctx, tmp_path, monkeypatch, biber_needed):
    from slidemage.compiler import CompileJob

    compiler, deck, build_dir, pdf_dir, deck_path = _configure_compiler(
        monkeypatch, tmp_path
    )
    job = CompileJob(deck, "after-course", None)
    stale_deck_pdf = deck_path.parent / f"{job.jobname}.pdf"
    stale_build_pdf = build_dir / f"{job.jobname}.pdf"
    stale_deck_pdf.write_bytes(b"OLD_DECK_PDF")
    stale_build_pdf.write_bytes(b"OLD_BUILD_PDF")
    commands = []
    log_text = "No errors found.\n"
    if biber_needed:
        log_text += "Package biblatex Warning: Please (re)run Biber on the file:\n"
    # Regression: default newline translation used to double literal CRLF
    # on Windows. Exercise run_job's own wrapper write, before it is removed.
    content = "line one\r\nline two\r\n"
    real_wrapper_text = compiler.wrapper_text
    expected_wrapper = real_wrapper_text(ctx, job) + content
    monkeypatch.setattr(compiler, "wrapper_text", lambda _ctx, _job, **kwargs: expected_wrapper)
    wrappers, lines = [], []
    _fake_latexmk(monkeypatch, ctx, [b"NEW_PDF"], commands, log_text=log_text, wrappers=wrappers)
    relocated = threading.Event()
    outcome = {}

    def on_relocated(ok, path):
        outcome.update(ok=ok, path=path)
        relocated.set()

    assert compiler.run_job(ctx, job, lines.append, on_relocated=on_relocated)
    assert relocated.wait(5)

    expected_pdf = pdf_dir / f"{job.jobname}.pdf"
    assert outcome == {"ok": True, "path": expected_pdf}
    assert expected_pdf.read_bytes() == b"NEW_PDF"
    assert stale_deck_pdf.read_bytes() == b"OLD_DECK_PDF"
    assert stale_build_pdf.read_bytes() == b"OLD_BUILD_PDF"
    aux_dir = next(
        Path(item.split("=", 1)[1]) for item in commands[0]
        if item.startswith("-auxdir=")
    )
    out_dir = next(
        Path(item.split("=", 1)[1]) for item in commands[0]
        if item.startswith("-outdir=")
    )
    assert aux_dir == out_dir
    assert aux_dir.parent == build_dir
    assert aux_dir != build_dir
    assert wrappers == [expected_wrapper.encode("utf-8")]
    log_path = out_dir / f"{job.jobname}.log"
    warnings = [line for line in lines if line.startswith("Warning:")]
    assert warnings == ([
        f"Warning: {job.jobname} -- the bibliography could not be built "
        f"(biber failed); citations show as keys. See {log_path}"
    ] if biber_needed else [])
    assert any(line.startswith(f"==== PASS: {job.jobname}") for line in lines)


@pytest.fixture
def ctx(tmp_path):
    return ProjectContext.at(tmp_path / "project")


def test_delayed_old_relocation_cannot_replace_newer_compile(ctx, tmp_path, monkeypatch):
    from slidemage.compiler import CompileJob

    compiler, deck, build_dir, pdf_dir, deck_path = _configure_compiler(
        monkeypatch, tmp_path
    )
    job = CompileJob(deck, "after-course", None)
    commands = []
    _fake_latexmk(monkeypatch, ctx, [b"OLD_PDF", b"NEW_PDF"], commands)

    old_copy_started = threading.Event()
    release_old_copy = threading.Event()
    old_callback_done = threading.Event()
    new_callback_done = threading.Event()
    old_outcome = {}
    new_outcome = {}
    source_snapshots = {}
    real_relocate = compiler._relocate_pdf

    def delay_old_relocation(source, destination, destination_key, generation):
        source_snapshots[source] = source.read_bytes()
        if source_snapshots[source] == b"OLD_PDF":
            old_copy_started.set()
            if not release_old_copy.wait(5):
                raise AssertionError("test did not release old PDF relocation")
        return real_relocate(source, destination, destination_key, generation)

    monkeypatch.setattr(compiler, "_relocate_pdf", delay_old_relocation)

    def old_callback(ok, path):
        old_outcome.update(ok=ok, path=path)
        old_callback_done.set()

    def new_callback(ok, path):
        new_outcome.update(ok=ok, path=path)
        new_callback_done.set()

    assert compiler.run_job(ctx, job, lambda _line: None, on_relocated=old_callback)
    assert old_copy_started.wait(5)
    old_out_dir = next(
        Path(item.split("=", 1)[1]) for item in commands[0]
        if item.startswith("-outdir=")
    )
    old_source = old_out_dir / f"{job.jobname}.pdf"
    assert old_source.read_bytes() == b"OLD_PDF"
    assert old_out_dir not in compiler.removable_build_entries(ctx)

    assert compiler.run_job(ctx, job, lambda _line: None, on_relocated=new_callback)
    assert new_callback_done.wait(5)
    new_out_dir = next(
        Path(item.split("=", 1)[1]) for item in commands[1]
        if item.startswith("-outdir=")
    )
    new_source = new_out_dir / f"{job.jobname}.pdf"
    assert old_out_dir != new_out_dir
    assert source_snapshots[old_source] == b"OLD_PDF"
    assert source_snapshots[new_source] == b"NEW_PDF"

    release_old_copy.set()
    assert old_callback_done.wait(5)

    expected_pdf = pdf_dir / f"{job.jobname}.pdf"
    assert expected_pdf.read_bytes() == b"NEW_PDF"
    assert old_outcome == {"ok": False, "path": expected_pdf}
    assert new_outcome == {"ok": True, "path": expected_pdf}
    assert not list(deck_path.parent.glob(f"_slidemage_{job.jobname}_*.tex"))


@pytest.mark.parametrize("kind, version", [
    ("chapters", "after-course"), ("presenter", "instructor"), ("solo", None),
])
def test_output_destinations_prevent_collisions_and_keep_literal_names(ctx, tmp_path, kind, version):
    from slidemage.compiler import CompileJob, _disambiguated_destinations
    from slidemage.deck_scan import Chapter, Deck

    deck = Deck(name="solo" if kind == "solo" else "course", path=tmp_path / "deck.tex",
                archived=False, text="", supports_version=kind != "solo", uses_biblatex=False,
                preamble_end=0, chapters=[Chapter(1, "A", "A", 0, 0), Chapter(2, "B", "B", 0, 0)],
                output_folders={version: str(tmp_path / "Handout.pdf")})
    if kind == "chapters":
        jobs = [CompileJob(deck, version, c) for c in deck.chapters]
    else:
        jobs = [CompileJob(deck, version, None)]
        if kind == "presenter":
            jobs.append(CompileJob(deck, version, None, presenter=True))
    logged = []
    dests = _disambiguated_destinations(ctx, jobs, logged.append)
    if kind == "solo":
        _, stem = dests[id(jobs[0])]
        assert stem == "Handout"
        assert not logged
    else:
        assert len({dests[id(job)] for job in jobs}) == 2
        if kind == "chapters":
            assert [dests[id(job)][1] for job in jobs] == ["Handout-01-A", "Handout-02-B"]
            assert not logged


@pytest.mark.parametrize("key", ["after-course", None])
def test_a_chapter_never_takes_the_whole_decks_file_name(ctx, tmp_path, key):
    from slidemage.compiler import CompileJob, _disambiguated_destinations
    from slidemage.compiler import build_jobs as _build_jobs
    from slidemage.deck_scan import Chapter, Deck

    chapter = Chapter(1, "A", "A", 0, 0)
    deck = Deck(name="course", path=tmp_path / "deck.tex", archived=False, text="", supports_version=True,
                uses_biblatex=False, preamble_end=0, chapters=[chapter],
                output_folders={key: str(tmp_path / "Handout.pdf")})
    whole, one = CompileJob(deck, "after-course", None), CompileJob(deck, "after-course", chapter)
    name = "Handout" if key else "Handout-after-course"
    alone = _disambiguated_destinations(ctx, [one], lambda _line: None)[id(one)]
    both = _disambiguated_destinations(ctx, [whole, one], lambda _line: None)
    assert alone == both[id(one)] == (tmp_path, f"{name}-01-A")
    assert both[id(whole)] == (tmp_path, name)                       # the whole deck keeps the declared name
    [presenter] = _build_jobs(deck, "chapters:presenter")
    [instructor] = _build_jobs(deck, "chapters:instructor")
    deck.output_folders = {"instructor": str(tmp_path / "Teach.pdf")}
    names = [_disambiguated_destinations(ctx, [job], lambda _line: None)[id(job)][1] for job in (presenter, instructor)]
    assert names == ["Teach-01-A-presenter", "Teach-01-A"]
    deck.output_folders["presenter"] = str(tmp_path / "Present.pdf")
    assert _disambiguated_destinations(ctx, [presenter], lambda _line: None)[id(presenter)][1] == "Present-01-A"
    deck.output_folders = {key: str(tmp_path / "Handout.pdf")}
    one.mode = "dark"
    assert _disambiguated_destinations(ctx, [one], lambda _line: None)[id(one)][1] == f"{name}-01-A-dark"
