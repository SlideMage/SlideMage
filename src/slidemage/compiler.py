# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a compile job's wrapper .tex and run it through latexmk.

Reuses compile-all-versions.bat's own proven trick for picking a deck
version (a tiny wrapper file that \\def's \\deckversionoverride then
\\input{}s the real deck -- latexmk's own -usepretex strips braces/
backslashes from its argument, so a real wrapper *file* is used instead),
extended here to also let a wrapper restrict itself to one chapter's own
slides by copying the deck's preamble verbatim and swapping in just that
chapter's slice of the body.

latexmk is always invoked from the project root (cwd), with a path to the
wrapper relative to that root, so the one shared root .latexmkrc governs
$aux_dir/$do_cd consistently -- matching compile-all.bat/
compile-all-versions.bat's own invocation style. Pass/fail is decided by
scanning the current invocation's .build/<jobname>-<id>/<jobname>.log for
LaTeX errors plus checking that invocation's PDF, never by latexmk's exit code:
lualatex returns nonzero even on a fully clean compile, from harmless Fira
Sans font-substitution warnings (see README.md's "Compiling without
TeXstudio" section).
"""
from __future__ import annotations

import logging
import os
import queue
import re
import signal
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Collection, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import wraps
from pathlib import Path
from typing import Callable, Optional

# How often to try the PDF -> pdf/ relocation again, and for how long
# total, before giving up on it for good. Runs entirely on its own
# detached background thread (see _relocate_pdf_and_finish) -- nothing
# else in the app waits on this, so being generous here costs nothing but
# the small chance of leaving a job's compiled PDF in .build/ a while
# longer than ideal if the sync client is having a bad day.
PDF_MOVE_RETRY_INTERVAL_SECONDS = 10.0
PDF_MOVE_RETRY_TOTAL_SECONDS = 15 * 60.0

from . import app_settings, appendix_toc, compile_log, compile_passes, compile_records, languages, project, slide_templates
from . import auto_bibliography, citations, diagnostics, render_evidence, slide_versioning, themes, view_themes
from .deck_editor import VIEW_PRESENTER, VIEWS, content_view
from .deck_groups import DEFAULT_GROUPS, DeckGroup, switcher_order
from .deck_scan import DOCUMENT_END_RE, Chapter, Deck
from .processes import no_console_kwargs

_log = logging.getLogger("slidemage.compile")


_BUILD_STATE_LOCK = threading.Lock()
_ACTIVE_BUILD_DIRS: set[Path] = set()
_DESTINATION_STATE_LOCK = threading.Lock()
_DESTINATION_NEXT_GENERATION: dict[str, int] = {}
_DESTINATION_LATEST_SUCCESS: dict[str, int] = {}
_DESTINATION_PUBLISH_LOCKS: dict[str, threading.Lock] = {}


def _destination_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve(strict=False)))


def _register_output(path: Path) -> tuple[str, int]:
    key = _destination_key(path)
    with _DESTINATION_STATE_LOCK:
        generation = _DESTINATION_NEXT_GENERATION.get(key, 0) + 1
        _DESTINATION_NEXT_GENERATION[key] = generation
    return key, generation


def _mark_output_success(key: str, generation: int) -> bool:
    """Record a compiled invocation unless a later invocation already won."""
    with _DESTINATION_STATE_LOCK:
        latest = _DESTINATION_LATEST_SUCCESS.get(key, 0)
        if generation < latest:
            return False
        _DESTINATION_LATEST_SUCCESS[key] = generation
        return True


def _is_latest_output_success(key: str, generation: int) -> bool:
    with _DESTINATION_STATE_LOCK:
        return _DESTINATION_LATEST_SUCCESS.get(key, 0) == generation


def _destination_publish_lock(key: str) -> threading.Lock:
    with _DESTINATION_STATE_LOCK:
        return _DESTINATION_PUBLISH_LOCKS.setdefault(key, threading.Lock())


def set_build_dir_active(path: Path, active: bool) -> None:
    with _BUILD_STATE_LOCK:
        if active:
            _ACTIVE_BUILD_DIRS.add(path)
        else:
            _ACTIVE_BUILD_DIRS.discard(path)


def removable_build_entries(ctx: project.ProjectContext) -> list[Path]:
    """Immediate .build children safe for the GUI's temporary-file cleanup.

    Per-invocation directories remain excluded while latexmk or any PDF copy
    attempt can still read them. Root-level legacy build files are included
    for compatibility with older runs and slide previews. The compile
    records (.build/compile-records/, compile_records.py) always stay
    (2026-10-08, direct instruction: "They are small and would be good to
    keep even if the user generally wants to clean up").
    """
    from .preview_build import is_active
    with _BUILD_STATE_LOCK:
        if not ctx.build_dir.is_dir():
            return []
        return sorted(
            (entry for entry in ctx.build_dir.iterdir()
             if entry not in _ACTIVE_BUILD_DIRS and not is_active(entry)
             and entry.name != compile_records.RECORDS_DIRNAME),
            key=lambda entry: entry.name,
        )


def resolve_output_location(ctx: project.ProjectContext, job: "CompileJob") -> tuple[Path, str]:
    """Where this job's compiled PDF should actually land, and what its
    filename (without ".pdf") should be: a deck-declared \\deckoutputfolder
    (deck_scan.py's OUTPUT_FOLDER_RE) directory plus job.jobname by
    default, or ctx.pdf_dir plus job.jobname if the deck has none. A
    version-less deck (job.version is None) is treated as "instructor" for
    lookup purposes, so a bare `\\deckoutputfolder[instructor]{...}` line
    works the same whether or not the deck formally supports the
    During-course/After-course version system -- same normalization
    per-chapter jobs already get for free, since their own .version is
    already "instructor"/"after-course". A relative path resolves against
    ctx.root, the same base every relative \\includegraphics path in
    this project already resolves against (confirmed: real slides
    reference e.g. "media/icon-x.png" and compile correctly with latexmk
    invoked from ctx.root).

    A presenter job (job.presenter) checks `\\deckoutputfolder[presenter]{...}`
    first, before falling back to the same instructor/bare lookup any other
    job uses -- job.version is *already* "instructor" for a presenter job
    (build_jobs() below), so without this a
    presenter compile would otherwise silently share the plain instructor
    PDF's own folder/filename with no way to tell them apart (2026-09-17,
    found via direct question after a real deck used [presenter] and
    nothing distinguished its output from [instructor]'s).

    If the declared path itself names a full file (i.e. has a suffix --
    "D:/Teaching/IA2/Handout.pdf", not just "D:/Teaching/IA2") rather than
    a bare folder, that exact filename is used instead of job.jobname --
    2026-09-17, direct instruction: "if I specify a full file name (not
    just a folder) ... use that filename for the generated file". That
    literal filename can be the fallback for more than one distinct job in
    the same batch (a presenter
    job with no [presenter]-specific line of its own; every version
    sharing one bare, unqualified \\deckoutputfolder{...}) -- see
    run_jobs()'s own collision check for what happens then; this function
    always returns the literal name as declared, uninvolved in that. A per-chapter job is the exception: its chapter
    is added ("Handout-02-Risk.pdf"), since alone in a run it would replace the whole deck's PDF. A file name given for all outputs (no version
    key) is the exception to "literal": it gets each job's ending, so "Handout.pdf" becomes "Handout-instructor.pdf",
    "Handout-after-course.pdf" and so on (2026-11-26, direct instruction)."""
    if project.is_snapshot(ctx.root):
        # A deck snapshot's \deckoutputfolder paths belong to the project it
        # was taken from; its PDFs stay inside the snapshot.
        return ctx.pdf_dir, job.jobname
    version_key = job.version or "instructor"
    folders = job.deck.output_folders
    keys = ["presenter", version_key, None] if job.presenter else [version_key, None]
    key = next((k for k in keys if folders.get(k)), None)
    raw = folders.get(key)
    if raw is None:
        return ctx.pdf_dir, job.jobname
    path = Path(raw)
    resolved = path if path.is_absolute() else ctx.root / path
    if resolved.suffix:
        if key is None:
            # One file name for every output: each version, the presenter PDF, a chapter, a language and a color
            # mode keep their own ending (what follows the deck's name in the default file name).
            return resolved.parent, resolved.stem + job.jobname[len(job.deck.name):]
        # A chapter keeps its ending here too: under the bare name, one chapter would replace the whole deck's PDF.
        endings = [job.chapter_ending] if job.chapter is not None else []
        if endings and job.presenter and key != "presenter":
            endings.append("presenter")        # the instructor's file name: its chapters are not the presenter's
        endings += [job.mode] if job.mode else []
        return resolved.parent, "-".join([resolved.stem, *endings])
    return resolved, job.jobname


@dataclass
class DeckPdf:
    """One PDF of a deck on disk (deck_pdfs())."""
    label: str              # "Instructor", "Presenter", "After-course, 2: Title", ...
    path: Path
    mtime: float
    # the PDF "Open pdf" opens by default: the deck's own choice
    # (deck.open_pdf, "%% SlideMage open PDF: ..."), else the instructor PDF
    preferred: bool
    run_id: Optional[str] = None   # its /SlideMageRun (see CompileJob.run_id)


def job_label(job: CompileJob) -> str:
    label = "Presenter" if job.presenter else {
        "during-course": "During-course", "after-course": "After-course"}.get(
        job.version or "", "Instructor")
    if job.chapter is not None:
        label += f", chapter {job.chapter.order}: {job.chapter.title}"
    if job.language:
        label += f" · {job.language.upper()}"
    if job.mode:
        label += f" · {job.mode} colors"
    return label


def _is_preferred(job: CompileJob) -> bool:
    """Whether `job` makes the PDF its deck's "Open pdf" opens by default."""
    if job.chapter is not None:
        return False
    choice = job.deck.open_pdf or "instructor"
    if choice == "presenter":
        return job.presenter
    if job.presenter:
        return False
    if choice in ("during-course", "after-course") and job.deck.supports_version:
        return job.version == choice
    return job.version in (None, "instructor")


def deck_pdfs(ctx: project.ProjectContext, deck: Deck) -> list[DeckPdf]:
    """Every PDF SlideMage has produced for `deck` that is on disk, newest
    first. Checks every output this deck could have (each version, presenter
    and per-chapter variant) at both the destination its current
    \\deckoutputfolder declarations resolve to and the default pdf/ folder --
    so a PDF compiled before an output folder was declared (or after it was
    changed) still counts. Newest is by file modification time."""
    versions = list(VIEWS) if deck.supports_version else [None]
    jobs: list[CompileJob] = []
    for version in versions:
        jobs.append(CompileJob(deck, version, None))
        jobs += [CompileJob(deck, version, None, mode=mode_id) for mode_id, _ in other_modes(ctx, deck, version)]
    presenter_version = "instructor" if deck.supports_version else None
    jobs.append(CompileJob(deck, presenter_version, None, presenter=True))
    jobs += [CompileJob(deck, version, chapter) for version in versions for chapter in deck.chapters]
    jobs += [CompileJob(deck, presenter_version, chapter, presenter=True) for chapter in deck.chapters]

    from .deck_settings import read_settings
    own = read_settings(deck.text).language.upper()
    others = [code for code in languages.project_languages(ctx).codes if code != own]
    jobs += [replace(job, language=code) for code in others for job in jobs]

    found: dict[str, DeckPdf] = {}
    for job in jobs:
        output_dir, output_stem = resolve_output_location(ctx, job)
        for candidate in (output_dir / f"{output_stem}.pdf", ctx.pdf_dir / f"{job.jobname}.pdf"):
            key = _destination_key(candidate)
            if key in found or not candidate.is_file():
                continue
            found[key] = DeckPdf(
                job_label(job), candidate, candidate.stat().st_mtime,
                preferred=_is_preferred(job),
                run_id=compile_records.read_run_id(candidate))
    return sorted(found.values(), key=lambda pdf: pdf.mtime, reverse=True)


def pdf_to_open(pdfs: list[DeckPdf]) -> Optional[DeckPdf]:
    """Which of a deck's PDFs (deck_pdfs()) "Open pdf" opens without asking
    (2026-10-08, direct instructions): the deck's preferred PDF (its setting,
    else the instructor PDF), unless a newer PDF comes from another compile
    run (another /SlideMageRun, or none -- a PDF from before v5.34.0); the
    only PDF there is. None: ask which one."""
    if len(pdfs) == 1:
        return pdfs[0]
    preferred = next((pdf for pdf in pdfs if pdf.preferred), None)
    if preferred is None:
        return None
    for pdf in pdfs:
        if pdf is not preferred and pdf.mtime > preferred.mtime and (
                pdf.run_id is None or pdf.run_id != preferred.run_id):
            return None
    return preferred


def display_path(ctx: project.ProjectContext, path: Path) -> str:
    """A PDF's destination for the compile log -- relative to the project folder
    (e.g. "pdf/foo.pdf") when it's under there, same as the old hardcoded
    "pdf/{jobname}.pdf" text always showed; the full absolute path for a
    \\deckoutputfolder pointing outside the project tree entirely."""
    try:
        return path.relative_to(ctx.root).as_posix()
    except ValueError:
        return str(path)

# Matches either classic TeX-error style ("! message") or this project's
# actual style: .latexmkrc passes -file-line-error unconditionally, which
# reformats *every* TeX-level error (including ones that would otherwise
# start with "!") as "<file>:<line>: message" instead -- confirmed
# directly (a real compile with two genuine "Undefined control sequence"
# errors produced zero lines starting with "!", so the old pattern alone
# silently passed a broken compile as long as a PDF still got emitted,
# which nonstopmode mode almost always allows). Keeping the "^!"
# alternative too rather than replacing it: harmless belt-and-suspenders
# in case some other invocation path (e.g. a hand-run compile without
# -file-line-error) ever produces the classic format instead.
FATAL_ERROR_RE = re.compile(r"^!|^\S.*:[0-9]+: ", re.MULTILINE)
MISSING_INPUT_RE = re.compile(r"(?:LaTeX Error: |^)File [`']([^\n]+?)' not found", re.M)


def first_tex_error(log_text: str) -> str:
    """The first error of a TeX log as "! message" and its context up to the line after "l.N", or "". With
    -file-line-error the error line is "file:N: message" (its file name can wrap onto the line before)."""
    match = FATAL_ERROR_RE.search(log_text)
    if match is None:
        return ""
    lines = log_text[match.start():].splitlines()
    first = re.sub(r"^\S.*?:[0-9]+: ", "", lines[0]) if not lines[0].startswith("!") else lines[0][1:].strip()
    excerpt = ["! " + first]
    for line in lines[1:12]:
        excerpt.append(line)
        if re.match(r"l\.[0-9]+", line):
            break
    return "\n".join(excerpt)

LogCallback = Callable[[str], None]

# Called as listener(ctx, job, pdf) on a thread of its own after every successful whole-deck compile whose PDF is
# published and recorded (compile_records.py): the render store keeps the slides of it (background_renders.py).
COMPILE_LISTENERS: list[Callable] = []


def _notify_listener(listener: Callable, ctx, job, pdf: Path) -> None:
    try:
        listener(ctx, job, pdf)
    except Exception:  # noqa: BLE001 -- what a listener does with a compile never fails the compile
        _log.exception("A compile listener failed (%r); the compile itself is unaffected", listener)


def lower_priority(proc: subprocess.Popen) -> None:
    """Run `proc` (and what it launches from now on) below normal priority. Best-effort."""
    try:
        if os.name == "nt":
            import ctypes
            BELOW_NORMAL_PRIORITY_CLASS = 0x4000
            ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(int(proc._handle)), BELOW_NORMAL_PRIORITY_CLASS)
        else:
            os.setpriority(os.PRIO_PROCESS, proc.pid, 10)
    except (OSError, AttributeError, ValueError):
        pass


class CancelToken:
    """Cross-thread stop signal for a batch of jobs, created fresh per
    compile run. The GUI's "Stop creation" button calls request_stop();
    run_jobs() checks is_set() between jobs to skip whatever's still queued,
    and each run registers its live Popen here so request_stop() can kill
    every process immediately rather than waiting for running jobs to finish. Killing the registered process alone (proc.kill()) would only kill
    latexmk's own launcher -- it shells out to perl, which shells out to
    lualatex/biber in turn -- so request_stop() uses `taskkill /T` to kill
    the whole process tree instead, the same way CREATE_NO_WINDOW elsewhere
    in this module already treats latexmk as a Windows-only subprocess
    tree."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._processes: set[subprocess.Popen] = set()
        self._stopped: set[subprocess.Popen] = set()    # killed by stop_current(): run_streamed lets go of them too
        self._job_killed = False
        self._skipped: set[str] = set()
        # Background renders run their process at below-normal priority (set right after it starts, so
        # what it launches inherits it).
        self.low_priority = False
        self.preview_focus = None
        self.preview_evidence = None      # a spare replaces the request's start and input inventory

    def is_set(self) -> bool:
        return self._event.is_set()

    def _set_process(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._processes.add(proc)
            stopped = self._event.is_set()
        if self.low_priority:
            lower_priority(proc)
        if stopped:
            self._kill(proc)

    def _remove_process(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._processes.discard(proc)
            self._stopped.discard(proc)

    def stopping(self, proc: subprocess.Popen) -> bool:
        """Whether `proc` was told to stop: the whole run (request_stop) or its job alone (stop_current)."""
        if self._event.is_set():
            return True
        with self._lock:
            return proc in self._stopped

    def request_stop(self, *, wait: bool = True) -> None:
        """Stop the whole run: kill all running jobs, skip the rest. `wait=False` sets the stop at once and
        kills the process tree on a thread of its own: taskkill takes a few tenths of a second, and the GUI stopping
        ten background renders one after the other froze for seconds (v8.52.5)."""
        self._event.set()
        with self._lock:
            processes = tuple(self._processes)
        for proc in processes:
            if wait:
                self._kill(proc)
            elif proc.poll() is None:
                threading.Thread(target=self._kill, args=(proc,), daemon=True, name="stop-render").start()

    def stop_current(self) -> None:
        """Stop only the running jobs (job_stopped() tells their runner);
        the queue goes on with the next job. Nothing happens while no
        compile process runs."""
        with self._lock:
            processes = [proc for proc in self._processes if proc.poll() is None]
            if not processes:
                return
            self._job_killed = True
            self._stopped.update(processes)
        for proc in processes:
            self._kill(proc)

    def job_stopped(self) -> bool:
        """Whether the job that just ended was stopped, by stop_current() or
        by a stop of the whole run. Reads (and clears) the single-job flag."""
        with self._lock:
            killed, self._job_killed = self._job_killed, False
        return killed or self._event.is_set()

    def skip(self, jobname: str) -> None:
        """Take a queued job out of the run."""
        with self._lock:
            self._skipped.add(jobname)

    def is_skipped(self, jobname: str) -> bool:
        with self._lock:
            return jobname in self._skipped

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                proc.kill()


STOP_GRACE_SECONDS = 10.0       # how long run_streamed waits for a stopped process's output to end


def _pump_lines(stream, lines: "queue.Queue") -> None:
    """Put the lines of `stream` in `lines`, None at the end (also when reading fails)."""
    try:
        for line in stream:
            lines.put(line)
    except (OSError, ValueError):
        pass
    finally:
        lines.put(None)


def run_streamed(
    cmd: list[str] | str, *, cwd: Path, env: dict, log: LogCallback,
    cancel: Optional[CancelToken] = None, on_line: Optional[LogCallback] = None,
    errors: Optional[str] = None, bufsize: int = 1,
) -> int:
    """Stream process output to log, with an optional callback on each raw line.

    Keep the caller's decoding and buffering options; launch errors propagate.
    """
    if cancel is not None and cancel.is_set():
        return -1
    diagnostics.event(_log, "process started", cmd=cmd if isinstance(cmd, str) else " ".join(str(part) for part in cmd), cwd=cwd)
    started = time.monotonic()
    returncode = None
    proc = None
    try:
        proc = subprocess.Popen(
            cmd, shell=isinstance(cmd, str), cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors=errors, bufsize=bufsize,
            **no_console_kwargs(),
            **({"start_new_session": True} if cancel is not None and os.name != "nt" else {}),
        )
        if cancel is not None:
            cancel._set_process(proc)
        assert proc.stdout is not None
        # The output is read on a thread of its own, so that a stopped run can end although the pipe stays open: a
        # process the kill missed (a helper that MiKTeX started, say) keeps the pipe's write end, the read never
        # returns, and the render job hung for hours with "Render now" unable to do anything (2026-11-19).
        lines: queue.Queue = queue.Queue()
        threading.Thread(target=_pump_lines, args=(proc.stdout, lines), daemon=True, name="process-output").start()
        abandon_at = None
        while True:
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                # A stopped job's process the kill missed (a helper MiKTeX started) keeps the pipe open: let go of it
                # after the grace time, whether the whole run was stopped or this job alone (A6, 2026-11-24).
                if cancel is not None and cancel.stopping(proc):
                    if abandon_at is None:
                        abandon_at = time.monotonic() + STOP_GRACE_SECONDS
                    elif time.monotonic() >= abandon_at:
                        cancel._kill(proc)              # once more, then let go of whatever still holds the pipe
                        diagnostics.event(_log, "process output abandoned after a stop", pid=proc.pid)
                        break
                continue
            if line is None:
                break
            if on_line is not None:
                on_line(line)
            log(line.rstrip("\n"))
        if abandon_at is None:
            returncode = proc.wait()
        else:
            try:
                returncode = proc.wait(timeout=STOP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                returncode = -1
        return returncode
    finally:
        diagnostics.event(_log, "process ended", program=cmd if isinstance(cmd, str) else cmd[0], exit=returncode,
                          seconds=round(time.monotonic() - started, 3))
        if cancel is not None and proc is not None:
            cancel._remove_process(proc)


def latexmk_command(wrapper: Path, jobname: str, outdir: Path, *options: str, cwd: Path, aux: bool = True,
                    absolute: bool = False) -> list[str]:
    """latexmk on `wrapper` (given relative to `cwd`, the folder latexmk runs in), its output in
    `outdir` -- also its auxiliary files unless `aux` is False. -recorder (the .fls list of every file
    read, which compile_records keeps for deck snapshots) is among the `options` of the jobs that need it."""
    out = outdir.as_posix()
    return ["latexmk", *options, f"-jobname={jobname}", f"-outdir={out}", *([f"-auxdir={out}"] if aux else []),
            str(wrapper) if absolute else os.path.relpath(wrapper, cwd)]


@dataclass
class Build:
    """What a latexmk run left in its output folder."""
    returncode: int
    pdf: Path
    log_path: Path
    log_text: str
    stopped: bool       # the job was stopped by the user (or the whole run was)

    @property
    def ok(self) -> bool:
        """Pass/fail is the output, never latexmk's exit code (lualatex returns nonzero on a clean
        compile): a PDF, a TeX log, and no LaTeX error in that log. Only meaningful for an output
        folder the run owns, or one whose stale PDF the caller checks (the cached preview build)."""
        return (bool(self.log_text) and self.pdf.is_file() and self.pdf.stat().st_size > 0
                and not FATAL_ERROR_RE.search(self.log_text))


def run_latexmk(cmd: list[str] | str, *, jobname: str, outdir: Path, cwd: Path, env: dict, log: LogCallback,
                cancel: Optional[CancelToken] = None, on_line: Optional[LogCallback] = None,
                errors: Optional[str] = "replace", bufsize: int = 1) -> Build:
    """Stream a latexmk or direct TeX command, then read its outcome. Launch errors propagate."""
    returncode = run_streamed(cmd, cwd=cwd, env=env, log=log, cancel=cancel, on_line=on_line,
                              errors=errors, bufsize=bufsize)
    log_path = outdir / f"{jobname}.log"
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    return Build(returncode, outdir / f"{jobname}.pdf", log_path, log_text,
                 cancel is not None and cancel.job_stopped())


@contextmanager
def wrapper_file(path: Path, text: str, remove: Callable[[Path], object] = lambda p: p.unlink(missing_ok=True)):
    """Write a wrapper .tex for the duration of a build. newline="" keeps the text's own line endings:
    it mixes a deck's preamble (read with newline="", so it carries the file's literal "\r\n") with
    freshly generated "\n" lines, and write_text's default would double every "\r\n" into "\r\r\n" on
    Windows -- TeX takes each bare \r for an end of line, so a multi-line macro captured from that
    preamble (a bibliography driver, say) would gain blank lines."""
    path.write_text(text, encoding="utf-8", newline="")
    try:
        yield path
    finally:
        remove(path)


@dataclass
class CompileJob:
    deck: Deck
    version: Optional[str]     # "instructor" / "during-course" / "after-course",
                                # or None for a deck with no version support
    chapter: Optional[Chapter]  # None = whole deck
    # A separate "Presenter" output (never a toggle on the plain instructor
    # PDF) -- beamer's own \setbeameroption{show notes on second screen}
    # dual-screen mechanism, so \note{} content (already authored
    # throughout this project) reaches a presenter-view app like pympress
    # instead of sitting unused. Always paired with instructor-version
    # content by whoever builds this job (build_jobs()
    # below) regardless of self.version's own value --
    # never on its own a reason to change what version means here.
    presenter: bool = False
    # SlideMage's "Generate appendix TOC" checkbox -- set uniformly on
    # every job a compile batch builds (the window's _compile_jobs()), but wrapper_text() below only actually
    # generates the appendix for a whole-deck job (job.chapter is None) --
    # of any version since 2026-10-03 (direct instruction; it used to be
    # the instructor/presenter compiles only). A per-chapter job stays
    # without one, even with this set: its PDF holds one chapter, and an
    # appendix of the whole deck's slides would link to slides that aren't
    # in it.
    appendix_toc: bool = False
    # A page compile (partial_compile.py, v5.35.0): only these frame numbers
    # (the slide footers' numbers) of a whole-deck version, on top of its
    # last whole-deck compile; None = the whole deck. replace_pages: put the
    # new pages into that compile's PDF (else into a "<pdf>-pages-..." file).
    pages: Optional[list[int]] = None
    replace_pages: bool = True
    # "Compile PDF of selected slides": the pages always go to a PDF of their own, whatever the build setting says.
    separate_pages: bool = False
    # The click that started this compile (2026-10-08, direct instruction):
    # every PDF of one compile run carries it in its info dictionary
    # (/SlideMageRun), so "Open pdf" can tell PDFs of the same run, with no
    # change in between, from later ones. None: not stamped.
    run_id: Optional[str] = None
    language: Optional[str] = None   # EN/DE override; None uses the deck's setting
    # A one-off color mode for this build (v0.16.4, the Compile menu's "Current view in another color mode"):
    # a mode id of the view's template, written as \SMModeOverride instead of the deck's and the view's own (the
    # template's base mode removes it). The PDF gets the mode as a suffix, so the view's usual PDF stays. None: the
    # deck's and the view's mode.
    mode: Optional[str] = None
    resolve_translations: bool = True   # False for a maintenance deck rendering each file independently
    # This run typesets the slides with a "+" as they are now, whatever Settings -> General says (issue #97: the
    # notice before a deck compile offers it). False: the setting decides (saved_versions()).
    current_edits: bool = False

    @property
    def _appendix_applies(self) -> bool:
        """Whether appendix_toc actually generates content for *this* job
        -- a whole-deck compile (see appendix_toc field's own comment).
        Used by wrapper_text() below."""
        return self.appendix_toc and self.chapter is None

    @property
    def chapter_ending(self) -> str:
        """What tells a chapter's PDF from its deck's in a file name ("02-Risk")."""
        return f"{self.chapter.order:02d}-{self.chapter.slug}"

    @property
    def jobname(self) -> str:
        parts = [self.deck.name]
        if self.version:
            parts.append(self.version)
        if self.chapter is not None:
            parts.append(self.chapter_ending)
        if self.presenter:
            parts.append("presenter")
        if self.language:
            from .deck_settings import read_settings
            if self.language.lower() != read_settings(self.deck.text).language.lower():
                parts.append(self.language.lower())
        if self.mode:
            parts.append(self.mode)
        # No "-appendix" suffix (2026-10-03, direct instruction; it used to
        # mark a compile with the generated appendix): with or without the
        # appendix a job writes the same file.
        return "-".join(parts)


def _find_git_perl_bin() -> Optional[Path]:
    """Locate the usr\\bin\\ folder bundled with Git for Windows, which
    holds the only perl.exe MiKTeX's latexmk.exe has ever found on this
    project's machines (see README.md's "Compiling without TeXstudio"
    section) -- not on PATH by default, so latexmk fails with "MiKTeX
    could not find the script engine 'perl'" without this. Walks every
    ancestor of whichever git.exe is on PATH, since that ancestor's own
    depth varies (e.g. .../Git/cmd/git.exe vs .../Git/mingw64/bin/git.exe
    are a different number of levels above the shared .../Git/usr/bin/)."""
    git_exe = shutil.which("git")
    if not git_exe:
        return None
    git_path = Path(git_exe).resolve()
    for ancestor in git_path.parents:
        candidate = ancestor / "usr" / "bin"
        if (candidate / "perl.exe").exists():
            return candidate
    return None


def build_env(ctx: project.ProjectContext) -> dict:
    env = os.environ.copy()
    perl_bin = _find_git_perl_bin()
    if perl_bin is not None:
        env["PATH"] = str(perl_bin) + os.pathsep + env.get("PATH", "")
    # A project with no framework of its own to find (no $SLIDEMAGE_LATEX, nothing at ../latex or ../SlideMage/latex)
    # compiles against the one SlideMage bundles (v0.14.19): the project's .latexmkrc reads $SLIDEMAGE_LATEX first.
    fallback = project.fallback_framework_dir(ctx.root)
    if fallback is not None:
        env[project.LATEX_ENV_VAR] = str(fallback)
    # Installed theme packages (themes.py) go on TEXINPUTS, after the project root and the framework the project's
    # .latexmkrc puts in front: a project's own copy of a theme's template wins.
    theme_path = themes.texinputs(env)
    if theme_path is not None:
        env["TEXINPUTS"] = theme_path
    # Installed citation formats (citations.py) likewise, in front of the themes (their file names never collide).
    citation_path = citations.texinputs(env)
    if citation_path is not None:
        env["TEXINPUTS"] = citation_path
    # Inside a deck snapshot: its own framework copy and fixed PDF dates (and no theme folders: it carries copies).
    return project.snapshot_compile_env(ctx.root, env)


def override_lines(ctx: project.ProjectContext, job: CompileJob, *, appendix_link: bool,
                   saved_versions: bool = True) -> list[str]:
    """Keep full and page compiles on the same settings and frozen slide sources. Previews opt out of
    saved versions because they always show current edits, even when they use a page compile for context."""
    lines: list[str] = []
    if job.version:
        lines.append(f"\\def\\deckversionoverride{{{job.version}}}")
    if job.presenter:
        lines.append("\\def\\SMPresenterModeOverride{1}")
    if appendix_link:
        lines.append("\\def\\SMAppendixTocOverride{1}")
    if job.run_id:
        lines.append(compile_records.run_id_line(job.run_id))
    if job.language:
        lines.append(f"\\def\\decklanguageoverride{{{job.language.lower()}}}")

    if saved_versions and uses_saved_versions(ctx, job):
        from . import deck_language
        lines += slide_versioning.saved_version_lines(ctx, job.deck, deck_language.language_for_job(job))
    return lines


def uses_saved_versions(ctx: project.ProjectContext, job: CompileJob) -> bool:
    """Whether `job` typesets each slide with a "+" from its last version (slide_versioning.saved_versions): Settings
    -> General does not compile the changes, and this run was not asked to (job.current_edits)."""
    return not job.current_edits and not app_settings.get(ctx, slide_versioning.RENDER_CHANGES_SETTING_KEY, False)


def with_mode(ctx: project.ProjectContext, preamble: str, mode: str) -> str:
    """`preamble` in color mode `mode` of its template: \\SMModeOverride written, or removed for the template's base
    mode; unchanged when the preamble has no template line."""
    from . import deck_settings
    modes = deck_settings.template_modes(ctx.root, slide_templates.detect_template(preamble))
    try:
        return deck_settings.set_mode(preamble, deck_settings.mode_to_settings(modes, mode))
    except ValueError:
        return preamble


def other_modes(ctx: project.ProjectContext, deck: Deck, view: Optional[str]) -> list[tuple[str, str]]:
    """[(mode id, label)] of the template `view` uses, without the mode that view already compiles in."""
    from . import deck_settings
    modes = deck_settings.template_modes(ctx.root, view_themes.template_for(deck.text, view))
    current = deck_settings.settings_mode(modes, view_themes.mode_for(deck.text, view))
    return [(mode_id, label) for mode_id, label in modes if mode_id != current]


def job_for_view(deck: Deck, view: Optional[str], **fields) -> CompileJob:
    """The whole-deck job of one of deck_editor.SHOWN_VIEWS; a deck without versions has one content for all."""
    presenter = view == VIEW_PRESENTER
    return CompileJob(deck, content_view(view) if deck.supports_version else None, None,
                      **({"presenter": True} if presenter else {}), **fields)


def deck_texts(ctx: project.ProjectContext, deck: Deck, language: str) -> list[str]:
    """What a compile of `deck` in `language` typesets, for auto_bibliography: its body, with its local fragments
    inlined, and the slide file each of its calls loads in that language."""
    from . import deck_language
    if deck.preamble_end is None:
        return [deck.text]
    try:
        body = deck_language.resolve(deck).deck.text[deck.preamble_end:]
        slots = deck_language.deck_slots(ctx, deck, language)
    except (OSError, ValueError):
        return [deck.text[deck.preamble_end:]]
    return [body, *auto_bibliography.read_texts(ctx.slides_dir / slot.call.source_filename for slot in slots)]


def wrapper_text(ctx: project.ProjectContext, job: CompileJob, *, resolver=None) -> str:
    from . import deck_language
    lines = override_lines(ctx, job, appendix_link=job._appendix_applies)
    language = deck_language.language_for_job(job)
    resolved_deck, _dependencies = (deck_language.compile_deck(ctx, job.deck, language)
                                   if job.resolve_translations else (job.deck, []))
    resolved = resolved_deck.text
    preamble = job.deck.preamble_text if job.deck.preamble_end is not None else ""
    # Themes per view (view_themes): this view's template and mode, which need the inlined preamble.
    view_preamble = view_themes.preamble_for_view(
        preamble, VIEW_PRESENTER if job.presenter else job.version or "instructor")
    if job.mode is not None and view_preamble:
        view_preamble = with_mode(ctx, view_preamble, job.mode)
    themed = view_preamble != preamble
    preamble = view_preamble
    # A deck that cites but loads no bibliography (File > New deck... writes none): this compile adds it.
    cited = auto_bibliography.ensure(preamble, deck_texts(ctx, job.deck, language))
    if job.deck.archived:       # one archived before its call was moved along: only this compile's copy changes
        cited = auto_bibliography.found_from(cited, job.deck.path.parent)
    bibliography_changed = cited != preamble
    preamble = cited
    language_lines = deck_language.language_lines(ctx, language if job.language else None, deck=language)
    if language_lines and preamble:
        preamble += "\n" + language_lines

    if job.chapter is not None:
        lines.append(preamble)
        lines.append("")
        chapter = next(c for c in resolved_deck.chapters if c.order == job.chapter.order)
        lines.append(resolved_deck.chapter_text(chapter))
        lines.append("")
        lines.append("\\end{document}")
    elif job._appendix_applies:
        # Same "copy preamble, inline the body" trick as the per-chapter
        # branch above, needed here for a different reason: the generated
        # appendix has to land *before* the deck's own literal
        # \end{document} -- a plain \input{deck.tex} would hit that
        # \end{document} and stop before anything appended after the
        # \input{} line ever ran.
        body = resolved[job.deck.preamble_end :]
        end_match = DOCUMENT_END_RE.search(body)
        body_without_end = body[: end_match.start()] if end_match else body
        template = slide_templates.detect_template(preamble)
        lines.append(preamble)
        lines.append(body_without_end)
        lines.append(appendix_toc.generate_appendix_tex(
            ctx, resolved_deck, template, job.version or "instructor", resolver=resolver, language=language))
        lines.append("\\end{document}")
    elif language_lines or themed or bibliography_changed or resolved != job.deck.text:
        lines.append(preamble)
        lines.append(resolved[job.deck.preamble_end:])
    else:
        lines.append(f"\\input{{{job.deck.path.name}}}")

    return "\n".join(lines) + "\n"


def _relocate_pdf(
    pdf_source: Path, dest_pdf: Path, destination_key: str, generation: int,
) -> bool:
    """Stage a copy beside the output and publish only the latest compile."""
    staged_pdf = dest_pdf.with_name(
        f".{dest_pdf.name}.slidemage-{uuid.uuid4().hex}.tmp"
    )
    try:
        shutil.copy2(str(pdf_source), str(staged_pdf))
        source_size = pdf_source.stat().st_size
        if staged_pdf.stat().st_size != source_size:
            raise OSError(
                f"copied {staged_pdf.stat().st_size} of {source_size} bytes"
            )
        publish_lock = _destination_publish_lock(destination_key)
        with publish_lock:
            if not _is_latest_output_success(destination_key, generation):
                return False
            os.replace(staged_pdf, dest_pdf)
            if dest_pdf.stat().st_size != source_size:
                raise OSError(
                    f"published {dest_pdf.stat().st_size} of {source_size} bytes"
                )
        return True
    finally:
        staged_pdf.unlink(missing_ok=True)


def _release_build_dir_after_attempts(
    build_dir: Path, attempts_drained: threading.Event, remove: bool,
) -> None:
    """Keep a compile source immutable until every retry worker has stopped."""
    def release() -> None:
        attempts_drained.wait()
        if remove:
            shutil.rmtree(build_dir, ignore_errors=True)
        set_build_dir_active(build_dir, False)

    if attempts_drained.is_set():
        release()
    else:
        threading.Thread(target=release, daemon=True).start()


def label_presenter_pages(pdf: Path, nav: Path, log: LogCallback) -> bool:
    """Give a presenter PDF's pages their slide numbers as page labels, from beamer's .nav, before it is
    published. pgfpages puts the slide and its note page on one page, but hyperref labels both, so the PDF
    comes out of LaTeX with two label rules per page and every other label wrong; with the labels right, a
    presenter PDF shows slide numbers and reveal steps without its project (presentation/pdf_source.py,
    docs/plans/presenter-app.md step 5b). False, and the PDF as LaTeX made it, when the .nav is missing or
    does not fit; a presenter PDF without labels still presents, by page number."""
    import pymupdf as fitz

    from .presentation.frame_map import label_rules, parse_nav
    try:
        with fitz.open(pdf) as doc:
            frames = parse_nav(nav.read_text(encoding="utf-8", errors="replace"), doc.page_count)
            if frames is None:
                return False
            doc.set_page_labels(label_rules(frames))
            doc.saveIncr()
    except Exception as exc:  # noqa: BLE001 -- the labels are a convenience; the compile stands without them
        log(f"    (could not set the slide numbers in {pdf.name}: {exc})")
        return False
    return True


def _relocate_pdf_and_finish(
    ctx: project.ProjectContext, pdf_source: Path, dest_pdf: Path, jobname: str, job: CompileJob,
    log: LogCallback, cancel: Optional["CancelToken"] = None,
    on_relocated: Optional[Callable[[bool, Path], None]] = None,
    *, build_dir: Path, destination_key: str, generation: int,
    record: Optional[tuple[Path, str, float, dict, str]] = None,
) -> None:
    """Retry publication of one immutable invocation PDF in the background.
    `record` (wrapper path, wrapper text, compile start time, inventory, configuration digest): once published,
    the compile is recorded for deck snapshots (compile_records.py)."""
    started = time.monotonic()
    done = threading.Event()
    succeeded = threading.Event()
    superseded = threading.Event()
    attempts_drained = threading.Event()
    attempts_drained.set()
    attempts_lock = threading.Lock()
    pending_attempts = 0
    attempt_count = 0

    def _attempt() -> None:
        nonlocal pending_attempts
        try:
            if not _relocate_pdf(pdf_source, dest_pdf, destination_key, generation):
                superseded.set()
                done.set()
                return
            succeeded.set()
            done.set()
        except Exception:
            # Another retry may still land; keep the source immutable while
            # this attempt remains alive, even if it stalls inside the OS.
            return
        finally:
            with attempts_lock:
                pending_attempts -= 1
                if pending_attempts == 0:
                    attempts_drained.set()

    while not done.is_set():
        elapsed = time.monotonic() - started
        if elapsed >= PDF_MOVE_RETRY_TOTAL_SECONDS:
            break
        if cancel is not None and cancel.is_set():
            source_display = display_path(ctx, pdf_source)
            log(compile_log.failed(jobname, "stopped by user while relocating the "
               f"PDF; left at {source_display} for manual recovery"))
            if on_relocated is not None:
                on_relocated(False, dest_pdf)
            _release_build_dir_after_attempts(build_dir, attempts_drained, remove=False)
            return

        attempt_count += 1
        with attempts_lock:
            pending_attempts += 1
            attempts_drained.clear()
        worker = threading.Thread(target=_attempt, daemon=True)
        try:
            worker.start()
        except Exception:
            with attempts_lock:
                pending_attempts -= 1
                if pending_attempts == 0:
                    attempts_drained.set()
            raise
        if attempt_count == 1:
            log(f"    (moving {jobname}.pdf into {display_path(ctx, dest_pdf)} -- "
               "this can take a moment if a sync client is still indexing it)")
        elif attempt_count % 6 == 0:
            log(f"    (still trying to publish {jobname}.pdf, "
                f"{elapsed / 60:.0f} min so far -- retrying up to "
                f"{PDF_MOVE_RETRY_TOTAL_SECONDS / 60:.0f} min total)")
        done.wait(PDF_MOVE_RETRY_INTERVAL_SECONDS)

    if superseded.is_set() and not succeeded.is_set():
        log(compile_log.failed(jobname, "output superseded by a newer successful "
            "compile; this PDF was not published"))
        if on_relocated is not None:
            on_relocated(False, dest_pdf)
        _release_build_dir_after_attempts(build_dir, attempts_drained, remove=True)
        return

    if not succeeded.is_set():
        source_display = display_path(ctx, pdf_source)
        log(compile_log.failed(jobname, "couldn't publish PDF into "
            f"{display_path(ctx, dest_pdf)} after "
            f"{PDF_MOVE_RETRY_TOTAL_SECONDS / 60:.0f} min; left at "
            f"{source_display} for manual recovery"))
        if on_relocated is not None:
            on_relocated(False, dest_pdf)
        _release_build_dir_after_attempts(build_dir, attempts_drained, remove=False)
        return

    if record is not None and _is_latest_output_success(destination_key, generation):
        wrapper_path, wrapper_text, compile_started, inventory, configuration = record
        compile_records.write_record(ctx, jobname, build_dir, wrapper_path, wrapper_text,
                                     dest_pdf, compile_started, inventory, configuration, log, deck_path=job.deck.path)

    elapsed = time.monotonic() - started
    suffix = f" (after {elapsed:.0f}s)" if elapsed >= 5 else ""
    log(compile_log.passed(jobname, display_path(ctx, dest_pdf), suffix))
    if on_relocated is not None:
        on_relocated(True, dest_pdf)
    if record is not None and _is_latest_output_success(destination_key, generation):
        for listener in list(COMPILE_LISTENERS):
            threading.Thread(target=_notify_listener, args=(listener, ctx, job, dest_pdf), daemon=True,
                             name="compile-listener").start()
    _release_build_dir_after_attempts(build_dir, attempts_drained, remove=True)


def _logged_job(run):
    """Debug lines for a job (area compile): started, what its compile log's banners said (passed, failed, stopped,
    superseded), finished with its result and seconds."""
    @wraps(run)
    def logged(ctx, job, log, *args, **kwargs):
        if not _log.isEnabledFor(logging.DEBUG):
            return run(ctx, job, log, *args, **kwargs)

        def banners(line: str) -> None:
            if line.startswith(("====", "***")):
                diagnostics.event(_log, "job says", job=job.jobname, line=line)
            log(line)

        diagnostics.event(_log, "job started", deck=job.deck.name, job=job.jobname, pages=job.pages)
        with diagnostics.timed(_log, "job finished", job=job.jobname) as info:
            info["ok"] = done = run(ctx, job, banners, *args, **kwargs)
            return done
    return logged


@_logged_job
def run_job(
    ctx: project.ProjectContext, job: CompileJob, log: LogCallback, cancel: Optional[CancelToken] = None,
    dest_override: Optional[tuple[Path, str]] = None,
    on_relocated: Optional[Callable[[bool, Path], None]] = None,
    *, resolver=None,
) -> bool:
    """Compile one job and background publication of its invocation PDF.

    Job names and callbacks stay stable for the GUI. Each invocation gets a
    private wrapper and latexmk output directory so a retry worker from an
    older run can never read or clean files created by a newer one.
    A page compile (job.pages) goes to partial_compile.run_page_job().
    """
    if job.pages and job.chapter is None:
        from . import partial_compile   # imports this module
        return partial_compile.run_page_job(ctx, job, log, cancel)
    deck_dir = job.deck.path.parent
    jobname = job.jobname
    invocation_id = uuid.uuid4().hex
    wrapper_path = deck_dir / f"_slidemage_{jobname}_{invocation_id}.tex"
    build_dir = ctx.build_dir / f"{jobname}-{invocation_id}"
    output_dir, output_stem = (
        dest_override if dest_override is not None else resolve_output_location(ctx, job)
    )
    dest_pdf = output_dir / f"{output_stem}.pdf"
    destination_key, generation = _register_output(dest_pdf)
    set_build_dir_active(build_dir, True)
    relocation_started = False

    log(compile_log.compiling(job.deck.name, jobname))
    try:
        wrapper = wrapper_text(ctx, job, resolver=resolver)
        with wrapper_file(wrapper_path, wrapper):
            ctx.build_dir.mkdir(parents=True, exist_ok=True)
            build_dir.mkdir(parents=True, exist_ok=False)
            # The configured output path is private to this invocation; there is no deck-directory
            # or prior-build fallback that can pass as fresh.
            cmd = latexmk_command(wrapper_path, jobname, build_dir.resolve(), "-f", "-recorder", cwd=ctx.root)
            compile_started = time.time()
            env = build_env(ctx)
            try:
                inventory = render_evidence.search_inventory(ctx.root, env)
                configuration = render_evidence.digest(render_evidence.configuration_state(ctx.root, env))
            except (OSError, ValueError) as exc:
                log(f"    (compile cannot be recorded: {exc})")
                inventory = None
            passes = 0

            def count_passes(line: str) -> None:
                nonlocal passes
                run = compile_passes.RUN_RE.match(line)
                if run:
                    passes = max(passes, int(run.group(1)))

            try:
                build = run_latexmk(cmd, jobname=jobname, outdir=build_dir, cwd=ctx.root, env=env,
                                    log=log, cancel=cancel, on_line=count_passes)
            except FileNotFoundError:
                log("*** latexmk not found on PATH -- is a TeX distribution installed? ***")
                return False

        if build.stopped:
            log(compile_log.failed(jobname, "stopped by user"))
            return False
        pdf_source = build.pdf
        if build.ok and compile_records.BIBER_NEEDED_RE.search(build.log_text):
            log(f"Warning: {jobname} -- the bibliography could not be built "
                f"(biber failed); citations show as keys. See {build.log_path}")
        if not build.ok:
            log(compile_log.failed(jobname, f"see {build.log_path}"))
            if on_relocated is not None:
                on_relocated(False, pdf_source)
            return False
        compile_passes.remember(ctx, job, passes)   # the next progress estimate
        if job.presenter:
            label_presenter_pages(pdf_source, build_dir / f"{jobname}.nav", log)

        output_dir.mkdir(parents=True, exist_ok=True)
        if not _mark_output_success(destination_key, generation):
            log(compile_log.failed(jobname, "output superseded by a newer successful "
                "compile; this PDF was not published"))
            if on_relocated is not None:
                on_relocated(False, dest_pdf)
            return True

        dest_display = display_path(ctx, dest_pdf)
        log(compile_log.moving(jobname, dest_display,
            f" (now backgrounded -- retrying for up to "
            f"{PDF_MOVE_RETRY_TOTAL_SECONDS / 60:.0f} min if needed, "
            "no longer blocking the rest of the queue)"))
        relocation = threading.Thread(
            target=_relocate_pdf_and_finish,
            args=(ctx, pdf_source, dest_pdf, jobname, job, log, cancel, on_relocated),
            kwargs={
                "build_dir": build_dir,
                "destination_key": destination_key,
                "generation": generation,
                # whole-deck compiles only: those are what a snapshot reuses
                "record": ((wrapper_path, wrapper, compile_started, inventory, configuration)
                           if job.chapter is None and inventory is not None else None),
            },
            daemon=True,
        )
        relocation.start()
        relocation_started = True
        return True
    finally:
        if not relocation_started:
            set_build_dir_active(build_dir, False)


def _disambiguated_destinations(
    ctx: project.ProjectContext, jobs: list[CompileJob], log: LogCallback
) -> dict[int, tuple[Path, str]]:
    """resolve_output_location(job) for every job in this batch, except
    that when two or more jobs resolve to the exact same destination file
    (a literal \\deckoutputfolder filename shared by every chapter of a
    per-chapter compile, by a presenter job with no [presenter]-specific
    line of its own, or by every version sharing one bare, unqualified
    \\deckoutputfolder{...}), each of those jobs falls back to its own
    default pdf-folder-style job.jobname stem instead -- silently overwriting
    one job's PDF with another's is worse than not honoring the declared
    literal filename for jobs that turn out not to be unique. Keyed by
    id(job): CompileJob has no __eq__/__hash__ of its own, and two
    distinct jobs in the same batch can otherwise compare unequal only by
    identity anyway (e.g. two different chapters share every other field)."""
    dests = {id(job): resolve_output_location(ctx, job) for job in jobs}
    by_dest_pdf: dict[Path, list[CompileJob]] = {}
    for job in jobs:
        output_dir, output_stem = dests[id(job)]
        by_dest_pdf.setdefault(output_dir / f"{output_stem}.pdf", []).append(job)
    for dest_pdf, colliding in by_dest_pdf.items():
        if len(colliding) < 2:
            continue
        output_dir, _ = dests[id(colliding[0])]
        log(f"*** {dest_pdf.name}'s \\deckoutputfolder is shared by "
           f"{len(colliding)} jobs in this batch "
           f"({', '.join(j.jobname for j in colliding)}) -- "
           f"using each job's own default filename there instead of "
           f"letting them overwrite each other ***")
        for job in colliding:
            dests[id(job)] = (output_dir, job.jobname)
    return dests


def unchanged_jobs(
    ctx: project.ProjectContext, jobs: list[CompileJob], destinations: dict[str, Path], *, resolver=None
) -> list[tuple[CompileJob, str]]:
    """The whole-deck jobs whose last compile is still current
    (compile_records.py: nothing it read changed, same settings, the PDF
    unchanged) and was published where this compile would put its PDF
    (`destinations`: jobname -> PDF path), with that compile's ISO time.
    The GUI asks before compiling them again (2026-10-08, direct
    instruction)."""
    unchanged = []
    for job in jobs:
        if job.chapter is not None or job.pages or job.jobname not in destinations:
            continue
        fresh, _why = compile_records.fresh_output(ctx.build_dir, job.jobname, wrapper_text(ctx, job, resolver=resolver))
        if fresh is not None and (compile_records.norm(fresh.pdf)
                                  == compile_records.norm(destinations[job.jobname])):
            unchanged.append((job, fresh.created))
    return unchanged


def job_stage(job: CompileJob) -> int:
    """Where a job falls in a multi-job run: Presenter, Instructor,
    During-course, After-course (0..3), then the same versions per chapter (4..7)."""
    stage = 0 if job.presenter else {"during-course": 2, "after-course": 3}.get(job.version, 1)
    return stage + (4 if job.chapter is not None else 0)


def order_jobs(jobs: list[CompileJob], groups: Sequence[DeckGroup] = DEFAULT_GROUPS) -> list[CompileJob]:
    """The order a batch of jobs is compiled in (2026-10-03, direct
    instruction): version by version -- Presenter, Instructor, During-course,
    After-course, then the per-chapter PDFs in the same order of versions -- and within each version deck by
    deck, by the deck switcher's groups (`groups`, the project's list; by
    default work decks, course decks, research presentations, the manual,
    test decks), each deck under its first group. Decks of one group, and the chapters of one
    deck, stay in the order the jobs came in (the table's order): the sort is
    stable. Selecting During-course and Presenter for #workdeck and IA2
    compiles #workdeck Presenter, IA2 Presenter, #workdeck During-course,
    IA2 During-course."""
    group_rank = {tag: i for i, tag in enumerate(switcher_order(groups))}
    return sorted(jobs, key=lambda job: (
        job_stage(job), group_rank.get(job.deck.group, len(group_rank))))


def build_jobs(deck: Deck, kind: str, pages: Optional[list[int]] = None,
               chapters: Optional[Collection[int]] = None) -> list[CompileJob]:
    """The jobs behind one entry of the Compile menu: `kind` is a view
    ("instructor", "during-course", "after-course"), "all" (every view the deck has, the presenter one too), "presenter"
    (beamer's notes mode, always instructor content), "chapters:<view>" or "chapters:presenter" (that version split
    into one PDF per chapter; `chapters`: only those with these order numbers) or "chapters" (the after-course one). A deck without
    \\deckversionoverride has only its hardcoded content, so every view is
    the one job with no version. `pages` (partial_compile.py) restricts a
    view or the presenter PDF to those frames; chapters are always whole."""
    if kind == "all":
        views = VIEWS if deck.supports_version else (None,)
        return [*(CompileJob(deck, view, None, pages=pages) for view in views), *build_jobs(deck, "presenter", pages)]
    if kind == "chapters" or kind.startswith("chapters:"):
        [whole] = build_jobs(deck, kind.partition(":")[2] or "after-course")
        return [replace(whole, chapter=chapter) for chapter in deck.chapters
                if chapters is None or chapter.order in chapters]
    if kind == "presenter":
        version = "instructor" if deck.supports_version else None
        return [CompileJob(deck, version, None, presenter=True, pages=pages)]
    return [CompileJob(deck, kind if deck.supports_version else None, None, pages=pages)]


def run_jobs(
    ctx: project.ProjectContext, jobs: list[CompileJob], log: LogCallback, cancel: Optional[CancelToken] = None,
    *, resolver=None,
) -> dict[str, bool]:
    """Run every job in order; one failure doesn't stop the rest. Returns
    {jobname: success} for a summary. If `cancel` is set partway through
    (the GUI's "Stop creation" button), the job in progress is killed
    (see run_job) and whatever's still queued is skipped rather than
    started. Jobs the GUI took out of the queue (cancel.skip) are left out
    one by one."""
    destinations = _disambiguated_destinations(ctx, jobs, log)
    diagnostics.event(_log, "run started", jobs=",".join(job.jobname for job in jobs))
    results: dict[str, bool] = {}
    for position, job in enumerate(jobs):
        if cancel is not None and cancel.is_set():
            log(compile_log.stopped(len(jobs) - position))
            break
        if cancel is not None and cancel.is_skipped(job.jobname):
            log(compile_log.skipped(job.jobname))
            continue
        results[job.jobname] = run_job(
            ctx, job, log, cancel=cancel, dest_override=destinations[id(job)], resolver=resolver
        )
    return results
