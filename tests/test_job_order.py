# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from pathlib import Path

import pytest

from slidemage import compile_passes, compiler
from slidemage.compiler import CompileJob, build_jobs, order_jobs
from slidemage.deck_scan import Chapter, Deck
from slidemage.presentation.locate import find_presenter_pdf
from slidemage.project import ProjectContext


def deck(name: str, tag: str, chapters: int = 0) -> Deck:
    return Deck(
        name=name, path=Path(f"{name}.tex"), archived=False, text="", supports_version=True,
        uses_biblatex=False, preamble_end=0,
        chapters=[Chapter(i + 1, f"C{i + 1}", f"C{i + 1}", 0, 0) for i in range(chapters)],
        output_folders={}, tags=[tag])


WORK = deck("#workdeck", "work")
IA2 = deck("IA2", "course", chapters=2)
FM2 = deck("FM2", "course")
TALK = deck("talk", "research")
TEST = deck("test", "test")


def label(job: CompileJob) -> str:
    kind = "presenter" if job.presenter else f"chap{job.chapter.order}" if job.chapter else job.version
    return f"{job.deck.name}:{kind}"


@pytest.mark.parametrize("jobs, expected", [
    ([job for d in (TEST, TALK, FM2, WORK)
      for job in (CompileJob(d, "after-course", None), CompileJob(d, "instructor", None))]
     + [CompileJob(IA2, "after-course", c) for c in IA2.chapters]
     + [CompileJob(IA2, "instructor", None, presenter=True), CompileJob(IA2, "during-course", None)],
     ["IA2:presenter", "#workdeck:instructor", "FM2:instructor", "talk:instructor", "test:instructor",
      "IA2:during-course", "#workdeck:after-course", "FM2:after-course", "talk:after-course",
      "test:after-course", "IA2:chap1", "IA2:chap2"]),
    ([CompileJob(FM2, "instructor", None), CompileJob(IA2, "instructor", None)],
     ["FM2:instructor", "IA2:instructor"]),
    ([CompileJob(IA2, "after-course", c) for c in reversed(IA2.chapters)],
     ["IA2:chap2", "IA2:chap1"]),
    ([CompileJob(FM2, "during-course", None), CompileJob(FM2, None, None)],
     ["FM2:None", "FM2:during-course"]),
], ids=["stages-and-groups", "stable-decks", "stable-chapters", "unversioned"])
def test_job_order(jobs, expected):
    assert [label(j) for j in order_jobs(jobs)] == expected


def test_chapters_come_after_the_whole_decks_in_the_same_order_of_versions():
    kinds = ("chapters", "chapters:during-course", "chapters:presenter", "chapters:instructor", "after-course")
    jobs = [job for kind in kinds for job in build_jobs(IA2, kind, chapters={2})]
    assert [job.jobname for job in order_jobs(jobs)] == [
        "IA2-after-course", "IA2-instructor-02-C2-presenter", "IA2-instructor-02-C2", "IA2-during-course-02-C2",
        "IA2-after-course-02-C2"]
    assert [job.chapter.order for job in build_jobs(IA2, "chapters:instructor")] == [1, 2]


def test_a_decks_pdfs_include_the_chapters_of_every_version(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    ctx.pdf_dir.mkdir(parents=True)
    for kind in ("instructor", "during-course", "after-course", "presenter"):
        [job] = build_jobs(IA2, f"chapters:{kind}", chapters={1})
        (ctx.pdf_dir / f"{job.jobname}.pdf").write_bytes(b"")
    found = compiler.deck_pdfs(ctx, IA2)
    assert {pdf.label for pdf in found} == {
        f"{name}, chapter 1: C1" for name in ("Instructor", "During-course", "After-course", "Presenter")}
    assert not any(pdf.preferred for pdf in found)
    assert find_presenter_pdf(ctx, IA2).presenter is None            # "Present" wants the whole deck


def test_a_presenter_chapter_counts_its_passes_apart_from_the_whole_deck(tmp_path):
    ctx = ProjectContext.at(tmp_path)
    [whole], [chapter] = build_jobs(IA2, "presenter"), build_jobs(IA2, "chapters:presenter", chapters={1})
    compile_passes.remember(ctx, whole, 4)
    assert compile_passes.predict(ctx, chapter) == (4, False)
    compile_passes.remember(ctx, chapter, 2)
    assert (compile_passes.predict(ctx, chapter), compile_passes.predict(ctx, whole)) == ((2, True), (4, True))
