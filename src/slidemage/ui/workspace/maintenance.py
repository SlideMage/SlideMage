# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Project and application maintenance of the main window:

* checks that run shortly after start -- project compatibility (compat.py),
  the project's copies of the framework and the manual (bundled_copies.py)
  and the update checks (updater.py; plugins; themes from GitHub, theme_sources.py);
* the Info menu actions that repeat them on demand;
* the Housekeeping actions (empty pdf/, remove temp files, archive unused
  content, reestablish translation links), which the Housekeeping sheet
  (ui/dialogs/housekeeping.py) offers in one place.

On start, when a change of this SlideMage that may break the project is
pending: Update project / Show report / Not now (asks again next time) /
Don't ask again (per change). Appearance-only changes never pop up; they are
listed under ⋮ → Project compatibility. Changes SlideMage made itself when it
opened the project get a one-time notice with an OK instead (ProjectUpdatedSheet).

Plain functions of the window: each takes the WorkspaceWindow (window.py) first, which
provides `project`, `log`, `update_check_done`, `compiling` and `relaunch_with_project()`.
"""
from __future__ import annotations

import logging
import sys
import tempfile
import threading
from functools import partial
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ... import alt_images, app_settings, bundled_copies, compat, extension_sync, housekeeping, open_path, project
from ... import busy, instances, manual_renders, project_access
from ... import slide_history, slide_ids, slide_preview, slide_rename, timing, updater
from ... import citation_sources, diagnostics, render_store, theme_sources, view_themes
from ... import version as version_mod
from ...progress import Progress
from ...plugins import catalog as plugin_catalog
from ...plugins import session as plugin_session
from ...plugins import sources as plugin_sources
from ...plugins import updates as plugin_updates
from ...plugins import upgrade as plugin_upgrade
from ..background import run_in_background
from ..polling import PollTimer
from ..dialogs.about import AboutSheet
from ..dialogs.housekeeping import ARCHIVE_PAGE, LIST_PAGE, HousekeepingJobs, HousekeepingSheet
from ..dialogs.open_project import NewerProjectSheet
from ..dialogs.plugin_offer import PluginOfferSheet
from ..dialogs.project_compat import DONT_ASK, MARK_READ, UPDATE, CompatSheet, ProjectUpdatedSheet
from ..dialogs.settings_plugins import (ask_citation_update, ask_plugin_update, ask_restart, ask_theme_update,
                                        download_release,
                                        install_downloaded)
from ..dialogs.slide_id_length import SlideIdNoticeSheet
from ..kit.widgets import BusySheet
from . import compile_actions

STARTUP_UPDATE_CHECK_DELAY_MS = 3000
# The framework/manual copy check (bundled_copies.py) runs once, shortly after
# the window is up -- a local comparison, no network.
BUNDLED_COPIES_CHECK_DELAY_MS = 1500
RENDER_SWEEP_DELAY_MS = 8000
# The pictures of the themes' and citation formats' manual slides (manual_renders.py): first look a little after the
# start, so the window is up and the start-up checks are done; while a compile, an export, an AI job or a presentation
# runs, look again after MANUAL_RENDER_RETRY_MS.
MANUAL_RENDER_DELAY_MS = 12000
MANUAL_RENDER_RETRY_MS = 30000
# After the update offers and the project checks, so its question does not come first on a fresh computer.
TEX_NEEDS_CHECK_DELAY_MS = 7000
# The first-start plugin sheet opens once the window has settled, after the checks that may ask something.
PLUGIN_OFFER_DELAY_MS = 4000
RESTART_NOW = "restart-now"        # the toast action after plugins were updated without asking
RESTART_NOTICE_RETRY_MS = 2000     # the restart question waits while another dialog is open
OPEN_PLUGINS = "open-plugins"      # the key of the toast action that opens Settings → Extensions at its plugins
# The project hint for decks with a course link while the CampusOnline plugin is not loaded (v9.0.0 moved the feature
# into the plugin). Dismissed per project: app_settings key (a project one), set by "Don't show again" or by opening Plugins.
COURSE_HINT_DELAY_MS = 6000
COURSE_HINT_DISMISSED_KEY = "campusonline_hint_dismissed"
COURSE_HINT_DISMISS = "dismiss-campusonline-hint"
COURSE_HINT_TEXT = ("This project uses CampusOnline course links. Install or enable the plugin to open them, "
                    "insert admin slides and render ahead of a session.")
# The project compatibility check (compat.py): static scans of the project, a
# local comparison -- shown before the framework/manual update offer.
COMPAT_CHECK_DELAY_MS = 1000
# Whether the project's own folders take new files (project_access.py): soon after start, then this often, so a sync
# client that stops (or starts again) while the window is open is noticed too.
ACCESS_CHECK_DELAY_MS = 500
ACCESS_CHECK_INTERVAL_MS = 60_000
# Whether the project's slide ids run out (slide_ids.length_notice): after the other questions of a start, then this
# often, but only when slide_ids.csv changed: slides are created in many places, also by plugins, AI tools and co-authors.
SLIDE_ID_CHECK_DELAY_MS = 9000
SLIDE_ID_CHECK_INTERVAL_MS = 60_000
_logged = diagnostics.logged("maintenance")     # a debug line when a check at startup has run
_log = logging.getLogger(__name__)


def _deliver(window, signal, work, what: str, *, failed=None) -> None:
    """Run `work()` off the GUI thread and emit its result through `signal` there. Any exception reaches `done`:
    it is logged and handed on as the result (or as `failed(exc)`), so the signal always comes."""
    def done(result, error) -> None:
        if error is not None:
            _log.error("%s failed", what, exc_info=error)
            result = failed(error) if failed is not None else error
        signal.emit(result)

    run_in_background(work, done, parent=window if isinstance(window, QObject) else None, logger=_log)


def _fire(work, what: str, *args) -> None:
    """Run `work(*args)` off the GUI thread, with no result: an error is logged."""
    def done(_result, error) -> None:
        if error is not None:
            _log.error("%s failed", what, exc_info=error)

    run_in_background(lambda: work(*args), done, logger=_log)


def schedule_access_check(window) -> None:
    window.project_access_checked.connect(partial(on_access_checked, window))
    timer = PollTimer(window, ACCESS_CHECK_INTERVAL_MS, battery_factor=1)   # an outage is told on return at the latest
    timer.timeout.connect(partial(check_project_access, window))
    timer.start()
    QTimer.singleShot(ACCESS_CHECK_DELAY_MS, partial(check_project_access, window))


def check_project_access(window) -> None:
    if project.is_snapshot(window.project.root):
        return  # opened read-only: nothing is written there anyway
    ctx = window.project

    _deliver(window, window.project_access_checked, lambda: project_access.problems(ctx), "Project access check",
             failed=lambda exc: [(ctx.root, str(exc))])     # a broken probe must not stop the app


def on_access_checked(window, found) -> None:
    """Tell once per outage: when folders start refusing new files, and when they take them again."""
    was = window.project_access_problems
    window.project_access_problems = found
    if found and not was:
        text = project_access.message(window.project, found)
        window.log(f"*** {text} ***")
        window.toast.show_message(text, error=True, timeout_ms=20_000)
    elif was and not found:
        window.log("The project folder can be written to again.")
        window.toast.show_message("The project folder can be written to again.")


def schedule_slide_id_check(window) -> None:
    if project.is_snapshot(window.project.root):
        return
    check = SlideIdCheck(window)
    timer = PollTimer(window, SLIDE_ID_CHECK_INTERVAL_MS)
    timer.timeout.connect(check.run)
    timer.start()
    QTimer.singleShot(SLIDE_ID_CHECK_DELAY_MS, check.run)


class SlideIdCheck:
    """Tells once per project and length that the slide ids run out (SlideIdNoticeSheet)."""

    def __init__(self, window) -> None:
        self.window = window
        self.seen: object = None         # slide_ids.csv's modification time and size at the last finished check
        self.busy = False

    def run(self) -> None:
        if self.busy or QApplication.activeModalWidget() is not None:       # another question is open: next time
            return
        ctx = self.window.project
        try:
            info = ctx.slide_ids_csv.stat()
        except OSError:
            return
        stamp = (info.st_mtime_ns, info.st_size)
        if stamp == self.seen:
            return
        self.busy = True

        def done(notice, error) -> None:
            self.busy = False
            if error is not None:
                _log.error("Slide id check failed", exc_info=error)
            elif notice is not None:
                if QApplication.activeModalWidget() is not None:
                    return                        # opened meanwhile: ask at the next check
                self.tell(notice)
            self.seen = stamp

        run_in_background(lambda: slide_ids.length_notice(ctx), done,
                          parent=self.window if isinstance(self.window, QObject) else None, logger=_log)

    def tell(self, notice: slide_ids.LengthNotice) -> None:
        window, ctx = self.window, self.window.project
        self.busy = True                          # the timer goes on while the sheet is open
        try:
            slide_ids.mark_told(ctx, notice)      # first: a project that cannot be written must not be asked again and again
            sheet = SlideIdNoticeSheet(window, notice)
            sheet.exec()
            if sheet.use_longer:
                slide_ids.set_id_length(ctx, notice.length + 1)
                window.log(f"New slides get ids of {notice.length + 1} characters")
        except OSError as exc:
            window.log(f"*** Couldn't save the length of new slide ids: {exc} ***")
        finally:
            self.busy = False


def schedule_compat_check(window) -> None:
    QTimer.singleShot(COMPAT_CHECK_DELAY_MS, partial(check_project_compat, window))


@_logged
def check_project_compat(window) -> None:
    if project.is_snapshot(window.project.root):
        return  # a deck snapshot is frozen: nothing to migrate
    if project_access.problems(window.project):
        # Without .slidemage/ its project.json reads as empty: the project would look new to every check, and
        # nothing it decides could be saved. Checked again at the next start.
        window.log("Project compatibility not checked: the project folder can't be written to.")
        return
    app_version = version_mod.VERSION_NUMBER
    try:
        with timing.span("compat.evaluate", when="startup"):
            evaluation = compat.evaluate(window.project.root, app_version)
    except Exception as exc:  # noqa: BLE001 -- a broken detector must not stop the app
        window.log(f"Couldn't check the project's compatibility: {exc}")
        return
    for note in evaluation.environment_notes:
        window.log(note)
    if evaluation.newer_notice:
        compat_newer_notice(window, evaluation.newer_notice, app_version)
    if evaluation.applied:
        compat_applied_notice(window, evaluation, app_version)
    if evaluation.loud:
        show_compat(window, evaluation, review=False)


def project_needs_check(root: Path) -> bool:
    """Whether a change of compat.py is pending for another project (the picker's chip)."""
    if project.is_snapshot(root):
        return False
    try:
        return bool(compat.evaluate(root, version_mod.VERSION_NUMBER).loud)
    except Exception:  # noqa: BLE001 -- a broken detector must not stop the picker
        return False


def compat_newer_notice(window, highest: str, app_version: str) -> None:
    sheet = NewerProjectSheet(window, window.project.root.name, highest, app_version, opening=False,
                              on_update=partial(on_check_for_updates, window))
    sheet.exec()
    if sheet.choice == NewerProjectSheet.NEVER:
        compat.ignore_newer(window.project.root, highest)


def compat_applied_notice(window, evaluation, app_version: str) -> None:
    """Tell once what SlideMage updated by itself; however the notice is closed, it is not shown again."""
    ProjectUpdatedSheet(window, evaluation, app_version, window.project.root.name).exec()
    compat.dismiss(window.project.root, [p.change.id for p in evaluation.applied])
    window.log("Project updated by SlideMage: " + "; ".join(p.change.title for p in evaluation.applied) + ".")


def compat_report(window, evaluation) -> None:
    path = compat.write_report(window.project.root, evaluation, version_mod.VERSION_NUMBER)
    window.log(f"Wrote {path.relative_to(window.project.root).as_posix()}")
    try:
        open_path.open_in_default_app(path)
    except OSError as exc:
        window.log(f"*** couldn't open {path.name}: {exc} ***")


def show_compat(window, evaluation, *, review: bool) -> None:
    sheet = CompatSheet(window, evaluation, version_mod.VERSION_NUMBER, window.project.root.name, review=review,
                        on_report=lambda: compat_report(window, evaluation))
    sheet.exec()
    if sheet.choice == DONT_ASK:
        compat.dismiss(window.project.root, [p.change.id for p in evaluation.loud])
        window.log("Compatibility notice dismissed for these changes "
                 "(⋮ → Project compatibility still lists them).")
    elif sheet.choice == MARK_READ:
        compat.dismiss(window.project.root, [p.change.id for p in evaluation.everything])
    elif sheet.choice == UPDATE:
        compat_update(window, evaluation)


def compat_update(window, evaluation) -> None:
    app_version = version_mod.VERSION_NUMBER
    window.center.source.flush_all()      # saved as you type: only what could not be written is left
    if window.center.source.dirty_files():
        QMessageBox.information(
            window, "Update project",
            "Some edits in the Source view could not be saved. Resolve that first, so the update and "
            "an editor can't overwrite each other.")
        return
    root = window.project.root

    def work(report):
        return compat.run_update(root, evaluation.loud, on_progress=report), compat.evaluate(root, app_version)

    def done(outcome, error) -> None:
        if error is not None:
            window.log(f"*** update failed: {error} ***")
            QMessageBox.warning(window, "Update project", f"The update failed: {error}")
            return
        result, remaining = outcome
        for rel in result.changed:
            window.log(f"Updated {rel}")
        if result.backup:
            window.log(f"  backup: {result.backup}")
        for problem in result.errors:
            window.log(f"*** update failed: {problem} ***")
        window.refresh_open_deck_editors()
        if remaining.loud or result.errors:
            compat_report(window, remaining)
            QMessageBox.warning(
                window, "Update project",
                f"{len(result.changed)} file(s) updated. Some changes need work by hand; the "
                "report lists where, and has a prompt for an AI tool.")
        else:
            compat.acknowledge(root, app_version)
            QMessageBox.information(window, "Update project",
                                    f"{len(result.changed)} file(s) updated. Backups are in "
                                    ".slidemage/backups/.")

    BusySheet.run(window, "Updating the project…", work, done, busy_reason="updating the project")


def on_project_compat(window) -> None:
    with timing.span("compat.evaluate", when="menu"):
        evaluation = compat.evaluate(window.project.root, version_mod.VERSION_NUMBER)
    show_compat(window, evaluation, review=True)


def on_open_version_history(window) -> None:
    AboutSheet(window).exec()


def check_extension_updates(window) -> None:
    """Help → Check for updates also looks for updates of the installed themes, citation formats and plugins: now, not once a day, and
    whatever the update mode (a click asks). What is found is offered as at the start of the app; when there is nothing,
    a notice says so. Only what is installed from GitHub (themes, citation formats) or through SlideMage (plugins) is looked at."""
    mode = updater.get_update_mode()
    if theme_sources.github_themes():
        def themes_done(result, error: Exception | None) -> None:
            on_theme_updates_done(window, error if error is not None else result, manual=True)

        run_in_background(theme_sources.check_updates, themes_done)
    if citation_sources.github_citations():
        def citations_done(result, error: Exception | None) -> None:
            on_citation_updates_done(window, error if error is not None else result, manual=True)

        run_in_background(citation_sources.check_updates, citations_done)
    if plugin_updates.installed_plugins(plugin_session.loaded()):
        # Off: a click may look and offer, but nothing is installed by itself.
        work_mode = updater.UPDATE_MODE_ASK if mode == updater.UPDATE_MODE_OFF else mode

        def plugins_done(result, error: Exception | None) -> None:
            on_plugin_updates_done(window, error if error is not None else result, manual=True)

        run_in_background(partial(plugin_update_work, work_mode), plugins_done)


def on_check_for_updates(window) -> None:
    check_extension_updates(window)

    def done(releases, error) -> None:
        if error is not None:
            QMessageBox.warning(window, "Check for updates", str(error))
            return
        current = version_mod.VERSION_NUMBER
        plan = updater.plan_update(releases, current, need_asset=updater.can_self_update())
        if plan.latest is None:
            QMessageBox.information(
                window, "Check for updates", f"SlideMage {current} is up to date.")
            return
        if not updater.can_self_update():
            QMessageBox.information(
                window, "Update available",
                f"SlideMage {plan.latest.tag} is available (you have {current}).\n\n"
                "This copy runs from source, so it can't replace itself -- "
                f"update it with git pull, or download the release from:\n{plan.latest.page_url}",
            )
            return
        offer_update(window, plan, updater.get_update_mode(), manual=True)

    BusySheet.run(window, "Checking for updates…", lambda _report: updater.fetch_releases(), done)


def say_to_window(window, text: str, error: bool = False) -> None:
    """A `say(text, error)` for the window: the log and a notice."""
    if text:
        window.log(text)
        window.toast.show_message(text, error=error, timeout_ms=10000 if error else 6000)


def schedule_tex_needs_check(window) -> None:
    """SlideMage's own TeX needs and those of everything installed, checked at every start (tex_needs_ui.py)."""
    QTimer.singleShot(TEX_NEEDS_CHECK_DELAY_MS, partial(tex_needs_check, window))


@_logged
def tex_needs_check(window) -> None:
    from .. import tex_needs_ui

    tex_needs_ui.check_and_offer(window, tex_needs_ui.owners(), partial(say_to_window, window), startup=True)


def schedule_bundled_copies_check(window) -> None:
    QTimer.singleShot(BUNDLED_COPIES_CHECK_DELAY_MS, partial(check_bundled_copies, window))
    # Single-slide renders older than the cleanup setting (Settings -> General,
    # 24 hours by default, or Never) are deleted from the temp directory
    # (slide_preview.sweep_renders), off the GUI thread; the preview's render
    # worker sweeps again after every render.
    QTimer.singleShot(RENDER_SWEEP_DELAY_MS, partial(sweep_old_renders, window))
    schedule_manual_renders(window, MANUAL_RENDER_DELAY_MS, prune=True)


def schedule_manual_renders(window, delay_ms: int = 0, prune: bool = False) -> None:
    """Render the pictures of installed themes' and citation formats' manual slides that this computer has not made
    yet (manual_renders.py; decision 9.3 of docs/plans/extension-manual-slides.md: in the background, so the manual
    is normally ready when it is opened). One at a time; each finished one is copied into the open project at once.
    `prune` also removes cache folders of versions no longer installed (once, at start)."""
    if prune:
        window._manual_render_prune = True
    if getattr(window, "_manual_render_queued", False):
        return
    window._manual_render_queued = True
    QTimer.singleShot(delay_ms, partial(_next_manual_render, window))


def _next_manual_render(window) -> None:
    window._manual_render_queued = False
    if getattr(window, "_manual_render_running", False):
        return
    if busy.is_busy() or getattr(window, "presentation", None) is not None:
        schedule_manual_renders(window, MANUAL_RENDER_RETRY_MS)
        return
    window._manual_render_running = True
    prune = getattr(window, "_manual_render_prune", False)
    window._manual_render_prune = False

    def work() -> tuple:
        extensions = extension_sync.installed_extensions()
        if prune:
            manual_renders.prune(extensions)
        todo = manual_renders.needed(extensions)
        rendered = None
        if todo:
            rendered = todo[0]
            manual_renders.render(rendered)
        project_ctx = getattr(window, "project", None)
        changed = manual_renders.sync_project(project_ctx.root, extensions) if project_ctx is not None else []
        return rendered, len(todo) > 1, changed

    def done(result, error) -> None:
        window._manual_render_running = False
        if error is not None:
            window.log(f"*** Manual samples: {error} ***")
            return
        rendered, more, changed = result
        if rendered is not None:
            if manual_renders.state(rendered) == "failed":
                window.log(f"Manual: the sample of {rendered.label} could not be made: "
                           f"{manual_renders.failure_reason(rendered)}")
            else:
                window.log(f"Manual: made the sample pictures of {rendered.label}.")
        if changed:
            window.reload_decks()
        if more:
            schedule_manual_renders(window, 0)

    run_in_background(work, done, parent=window)


@_logged
def sweep_old_renders(window) -> None:
    _fire(slide_preview.sweep_renders, "Sweeping old renders", window.project)
    _fire(housekeeping.prune_render_stores, "Pruning render stores", window.project)
    _fire(housekeeping.prune_build, "Pruning old build folders", window.project)
    _fire(housekeeping.prune_backups, "Pruning old update backups", window.project)
    _fire(slide_history.prune, "Cleaning up the autosave history", window.project)
    _fire(housekeeping.prune_previews, "Pruning unused TikZ and PDF pictures", window.project)
    _fire(housekeeping.prune_compile_records, "Pruning compile records of decks that are gone", window.project)
    _fire(housekeeping.prune_partial_snapshots, "Pruning unfinished snapshots", window.project)
    _fire(housekeeping.prune_swap_folders, "Pruning the update helper's folders")
    _fire(render_store.compact_index, "Compacting the render index", window.project)


def bundled_parts(window) -> list:
    """What the framework / manual copies of this project would get (bundled_copies.plan_updates)."""
    return bundled_copies.plan_updates(
        window.project.root, latex_source=project.template_dir("latex"),
        example_source=project.template_dir("example"))


@_logged
def check_bundled_copies(window) -> None:
    """Compares the copies on a worker (it hashes every file; nobody waits, so no indicator), then asks."""
    app_version = version_mod.VERSION_NUMBER

    def work() -> tuple:
        root = window.project.root
        parts = [] if bundled_copies.is_dismissed(root, app_version) else bundled_parts(window)
        # The manual slides of installed extensions follow them (extension_sync.py); never dismissed. Planned after
        # the manual, so the manual's own update is applied first.
        extensions = extension_sync.installed_extensions()
        parts += extension_sync.plan(root, extensions)
        stale = extension_sync.region_stale(root)
        return parts, stale, extension_sync.block_clashes(root, extensions) if extension_sync.has_manual(root) else []

    def done(result, error) -> None:
        if error is not None:
            window.log(f"Couldn't compare the project's framework/manual copies: {error}")
            return
        parts, stale, clashes = result
        for line in clashes:
            window.log(f"Manual: {line}")
        quiet = bundled_copies.silent_parts(parts or [])
        if quiet or stale:
            apply_bundled_parts_quietly(window, quiet)
        # Only a framework adopted without a baseline is still asked about; adding the manual to a project without
        # it is Help -> Add the manual (no offer at start since the manual became read-only, user 2026-12-06).
        asked = [p for p in parts or [] if p not in quiet and not p.new_install]
        if asked:
            offer_bundled_parts(window, asked, app_version)

    run_in_background(work, done, parent=window)


def sync_extension_slides(window) -> None:
    """After a plugin, theme or citation format was installed, updated or removed: its manual slides follow at once
    in the open project (other projects when they are next opened). Asks nothing; does nothing without a manual."""
    if getattr(window, "project", None) is None:
        return

    def work() -> tuple:
        root = window.project.root
        return extension_sync.plan(root), extension_sync.region_stale(root)

    def done(result, error) -> None:
        if error is not None:
            window.log(f"Couldn't bring the manual's extension slides up to date: {error}")
            return
        parts, stale = result
        if parts or stale:
            apply_bundled_parts_quietly(window, parts)

    run_in_background(work, done, parent=window)


def apply_bundled_parts_quietly(window, parts: list) -> None:
    """Update the manual and the framework copies without asking (the manual is read-only, user 2026-12-06):
    manual slides changed outside SlideMage are first copied to slides of the user's own, every replaced file is
    backed up, and the log gets what happened. Only a failure is shown."""
    def work() -> tuple:
        outcomes = []
        for part in parts:
            try:
                rescued = bundled_copies.rescue_changed_manual(window.project, part)
                backup = bundled_copies.apply_update(window.project, part, version_mod.VERSION_NUMBER)
                outcomes.append((part, backup, rescued, None))
            except (OSError, ValueError, alt_images.NewerStoreError) as exc:
                outcomes.append((part, None, [], exc))
        try:        # Part C of the manual deck, also when no part changed (a deck without its markers yet)
            region = extension_sync.write_region(window.project)
            # the pictures this computer already rendered (another project, an earlier start) come along at once
            manual_renders.sync_project(window.project.root, extension_sync.installed_extensions())
        except (OSError, ValueError) as exc:
            region = [f"*** Manual: Part C (your extensions) could not be written: {exc} ***"]
        return outcomes, region

    def done(result, error) -> None:
        if error is not None:
            window.log(f"*** framework/manual update failed: {error} ***")
            return
        outcomes, region = result
        for line in region:
            window.log(line)
        rescued_any = []
        for part, backup, rescued, exc in outcomes or []:
            if isinstance(exc, alt_images.NewerStoreError):
                QMessageBox.warning(window, "Manual not updated", f"{part.label}: {exc}")
                continue
            if exc is not None:
                window.log(f"*** {part.label} update failed: {exc} ***")
                QMessageBox.warning(window, "Update failed", f"{part.label}: {exc}")
                continue
            lines = bundled_copies.summary_lines(part)
            for line in lines + rescued:
                window.log(f"Updated -- {line}")
            if part.update or part.remove:
                window.log(f"  backup: {backup}")
            rescued_any += rescued
            if extension_sync.is_extension_part(part.name) and lines and (part.add or part.remove):
                # "Manual: added 3 slides of the Ollama plugin 1.1.0": one line, no dialog (plan 5.3)
                window.toast.show_message(lines[0], error=False, timeout_ms=6000)
        if rescued_any:
            # The one case worth telling: an edit of a manual slide now lives in a slide of the user's own.
            show_rescued_manual_slides(window, rescued_any)
        window.reload_decks()

    run_in_background(work, done, parent=window, busy_reason="updating the manual")


def show_rescued_manual_slides(window, rescued: list[str]) -> None:
    """One line per copied slide can be dozens: the box says how many and keeps the list in its scrolling details."""
    box = QMessageBox(QMessageBox.Icon.Information, "Your changes to manual slides",
                      "The SlideMage manual can no longer be changed; SlideMage keeps it up to date.\n\n"
                      + (rescued[0] if len(rescued) == 1 else
                         f"{len(rescued)} manual slides changed in this project are now slides of your own, and the "
                         "manual has its own versions again. Show Details lists them."), parent=window)
    if len(rescued) > 1:
        box.setDetailedText("\n\n".join(rescued))
    box.exec()


def offer_bundled_parts(window, parts: list, app_version: str) -> None:
    lines = [line for part in parts for line in bundled_copies.summary_lines(part)]
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("Newer framework / manual")
    if all(part.new_install for part in parts):
        box.setText("SlideMage comes with its own manual, a deck that explains "
                    "and demonstrates everything. Add it to this project?")
    else:
        box.setText(f"SlideMage {app_version} comes with newer files than this "
                    "project's copies. Update them?")
    box.setInformativeText(
        "\n".join(lines) + "\n\nEvery file that is replaced or removed is backed up "
        "first, to .slidemage/backups/. Files changed in this project are kept.")
    update_button = box.addButton("Update", QMessageBox.ButtonRole.AcceptRole)
    if all(part.new_install for part in parts):
        update_button.setText("Add the manual")
    box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
    never_button = box.addButton(
        "Don't ask again for this version", QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(update_button)
    box.exec()
    clicked = box.clickedButton()
    if clicked is never_button:
        bundled_copies.dismiss(window.project.root, app_version)
        window.log(f"Framework/manual update for {app_version} declined; "
                 "not asking again until the next SlideMage version.")
        return
    if clicked is update_button:
        apply_bundled_parts(window, parts)


def apply_bundled_parts(window, parts: list) -> None:
    """Copies every part in one worker, behind a BusySheet; the boxes, log lines and the reload are in `done`."""
    def work(report) -> list:
        outcomes = []
        for part in parts:
            try:
                outcomes.append((part, bundled_copies.apply_update(
                    window.project, part, version_mod.VERSION_NUMBER, on_progress=report), None))
            except (OSError, alt_images.NewerStoreError) as exc:
                outcomes.append((part, None, exc))
        return outcomes

    def done(outcomes, error) -> None:
        if error is not None:
            window.log(f"*** framework/manual update failed: {error} ***")
            QMessageBox.critical(window, "Update failed", str(error))
        for part, backup, exc in outcomes or []:
            if isinstance(exc, alt_images.NewerStoreError):
                QMessageBox.warning(window, "Update not applied", f"{part.label}: {exc}")
            elif exc is not None:
                QMessageBox.critical(window, "Update failed", f"{part.label}: {exc}")
            else:
                for line in bundled_copies.summary_lines(part):
                    window.log(f"Updated -- {line}")
                if part.update or part.remove:
                    window.log(f"  backup: {backup}")
        window.reload_decks()

    title = "Adding the manual…" if all(part.new_install for part in parts) else "Updating the framework and manual…"
    BusySheet.run(window, title, work, done, busy_reason="copying the framework")


def can_add_manual(window) -> bool:
    """Whether the SlideMage manual is not in this project and this copy carries it."""
    try:
        return any(part.new_install for part in bundled_parts(window))
    except OSError:
        return False


def on_add_manual(window) -> None:
    """Adds the SlideMage manual (bundled_copies, as the start-up offer does): its deck, slides,
    snippets and images; files that exist are never overwritten."""
    apply_bundled_parts(window, [part for part in bundled_parts(window) if part.new_install])


def schedule_startup_update_check(window) -> None:
    if not updater.can_self_update():
        return  # a copy run from source is updated with git
    if updater.get_update_mode() == updater.UPDATE_MODE_OFF:
        return
    QTimer.singleShot(STARTUP_UPDATE_CHECK_DELAY_MS, partial(startup_update_check, window))


@_logged
def startup_update_check(window) -> None:
    _deliver(window, window.update_check_done,
             lambda: updater.plan_update(updater.fetch_releases(), version_mod.VERSION_NUMBER, need_asset=True),
             "Startup update check")


def on_startup_update_check_done(window, result) -> None:
    """Never a popup for a failed check or an up-to-date copy -- only
    the log, so an offline start stays quiet."""
    if isinstance(result, Exception):
        window.log(f"Update check failed: {result}")
        return
    if result.latest is None:
        window.log(f"SlideMage {version_mod.VERSION_NUMBER} is up to date.")
        return
    mode = updater.get_update_mode()
    if mode == updater.UPDATE_MODE_OFF:
        return  # switched off while the check was running
    offer_update(window, result, mode, manual=False)


def offer_update(window, plan: updater.UpdatePlan, mode: str, manual: bool) -> None:
    """Offer (or, in "auto" mode, install) `plan.latest`. `manual` is
    Info → Check for updates…, which always asks with a plain Yes/No."""
    latest = plan.latest
    if latest is None:
        return
    if plan.breaking:
        choice = ask_breaking_update(window, plan)
        if choice == "install":
            download_and_install_update(window, latest)
        elif choice == "stay" and plan.safe is not None:
            if mode == updater.UPDATE_MODE_AUTO or confirm_safe_update(window, plan.safe):
                download_and_install_update(window, plan.safe)
        return
    if manual:
        reply = QMessageBox.question(
            window, "Update available",
            f"SlideMage {latest.tag} is available (you have "
            f"{version_mod.VERSION_NUMBER}).\n\nDownload it and replace this copy now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            download_and_install_update(window, latest)
        return
    if mode == updater.UPDATE_MODE_AUTO:
        window.log(f"Installing SlideMage {latest.tag} (updates install automatically)")
        download_and_install_update(window, latest)
        return
    apply_update_choice(window, ask_update_choice(window, latest), latest)


def ask_update_choice(window, release: updater.Release) -> str:
    """"install", "later", "auto" or "off"."""
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Update available")
    box.setText(
        f"SlideMage {release.tag} is available (you have {version_mod.VERSION_NUMBER}).")
    box.setInformativeText(
        "Install it now? You can also change how SlideMage handles updates "
        "(Settings → General).")
    install = box.addButton("Install now", QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
    auto = box.addButton("Always install automatically", QMessageBox.ButtonRole.ActionRole)
    off = box.addButton("Stop checking for updates", QMessageBox.ButtonRole.ActionRole)
    box.setDefaultButton(install)
    box.setEscapeButton(later)
    box.exec()
    return {install: "install", auto: "auto", off: "off"}.get(box.clickedButton(), "later")


def apply_update_choice(window, choice: str, release: updater.Release) -> None:
    if choice in ("auto", "off"):
        mode = updater.UPDATE_MODE_AUTO if choice == "auto" else updater.UPDATE_MODE_OFF
        try:
            updater.set_update_mode(mode)
        except OSError as exc:
            window.log(f"Couldn't save the update setting: {exc}")
        else:
            window.log(
                "Updates will be installed automatically (Settings → General)"
                if choice == "auto" else
                "SlideMage will no longer check for updates on start "
                "(Settings → General; Help → Check for updates… still works)")
    if choice in ("install", "auto"):
        download_and_install_update(window, release)
    elif choice == "later":
        window.log(f"SlideMage {release.tag} is available; not installed for now")


def ask_breaking_update(window, plan: updater.UpdatePlan) -> str:
    """"install", "stay" or "later" -- asked whatever the update mode."""
    latest = plan.latest
    current = version_mod.VERSION_NUMBER
    notes = [note for release in plan.breaking for note in updater.breaking_notes(release)]
    if not notes:
        notes = [
            f"The major version number changes ({current} → {latest.tag}); "
            f"see the release notes: {latest.page_url}"
        ]
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("This update changes how SlideMage works")
    box.setText(
        f"SlideMage {latest.tag} is available (you have {current}). It breaks "
        "with the past -- some things may no longer work the way they did:")
    box.setInformativeText("\n\n".join(notes))
    install = box.addButton(f"Install {latest.tag} anyway", QMessageBox.ButtonRole.AcceptRole)
    stay = None
    if plan.safe is not None:
        line = ".".join(str(n) for n in updater.major_key(updater.parse_version(current) or (0,)))
        stay = box.addButton(f"Stay on v{line}.x", QMessageBox.ButtonRole.ActionRole)
    later = box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(later)
    box.setEscapeButton(later)
    box.exec()
    clicked = box.clickedButton()
    if clicked is install:
        return "install"
    if stay is not None and clicked is stay:
        return "stay"
    return "later"


def confirm_safe_update(window, release: updater.Release) -> bool:
    reply = QMessageBox.question(
        window, "Update available",
        f"Install SlideMage {release.tag} instead? It has no breaking changes.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    return reply == QMessageBox.StandardButton.Yes


def download_and_install_update(window, release: updater.Release) -> None:
    """Downloads and installs on a worker behind a BusySheet; Cancel ends the download, not the install."""
    executable = Path(sys.executable)
    binary_name = updater.asset_names()[1]
    folder_build = updater.install_flavor() == updater.FOLDER
    cancel = threading.Event()
    canceled = object()                  # work's result when Cancel ended the download (None: installed, no staging)

    def work(report):
        def on_progress(done: int, total: int) -> bool:
            sizes = f" ({done / 1e6:.1f} of {total / 1e6:.1f} MB)" if total else ""
            report(Progress(f"Downloading SlideMage {release.tag}…{sizes}", done / total if total else None))
            return not cancel.is_set()

        with tempfile.TemporaryDirectory(prefix="slidemage-update-") as tmp:
            zip_path = Path(tmp) / "update.zip"
            try:
                updater.download(release, zip_path, on_progress)
            except updater.UpdateError:
                if cancel.is_set():
                    return canceled
                raise
            report(Progress("Installing…"))
            if folder_build:
                return updater.stage_folder_update(zip_path, executable.parent, binary_name)
            updater.install_zip(zip_path, executable, binary_name)

    def done(staging, error) -> None:
        if error is not None:
            QMessageBox.warning(window, "Update failed", str(error))
            return
        if staging is canceled:
            window.log(f"Update to {release.tag} canceled.")
            return
        restart_after_update(window, release, executable, binary_name, folder_build, staging)

    BusySheet.run(window, "Updating SlideMage", work, done, cancel=cancel)


def restart_after_update(window, release: updater.Release, executable: Path, binary_name: str,
                         folder_build: bool, staging: Optional[Path]) -> None:
    # Other SlideMage windows of this installation keep its folder in use: the swap waits for them too.
    others = instances.others(sys.executable) if folder_build else []
    also_open = (
        f"\n\nSlideMage is also open on {', '.join(other.root.name for other in others)}. The update is installed "
        "once those windows are closed as well." if others else "")
    reply = QMessageBox.question(
        window, "Update installed",
        f"SlideMage {release.tag} is {'ready to be installed in' if folder_build else 'installed in'} "
        f"{executable.parent}.\n\n"
        + ("Restart now to install and use it? (Otherwise it is installed when you close SlideMage.)"
           if folder_build else "Restart now to use it?") + also_open,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    restart = reply == QMessageBox.StandardButton.Yes
    if restart and window.compiling:
        QMessageBox.information(
            window, "Update installed",
            "A compile run is in progress -- restart SlideMage once it finishes.",
        )
        restart = False
    if folder_build and staging is not None:
        # The helper swaps the folders once this process has ended, and starts the new version when asked to.
        try:
            updater.spawn_folder_swap(executable.parent, staging, binary_name,
                                      ["--project", str(window.project.root)] if restart else None,
                                      also_wait_for=[other.pid for other in others])
        except updater.UpdateError as exc:
            QMessageBox.warning(window, "Update failed", str(exc))
            return
        if restart:
            window.restart_after_update()
        return
    if restart:
        window.relaunch_with_project(window.project.root)


def housekeeping_sheet(window, page: int = LIST_PAGE) -> HousekeepingSheet:
    return HousekeepingSheet(window, HousekeepingJobs(
        partial(empty_pdf_folder, window), partial(remove_temp_files, window),
        partial(on_sync_translation_links, window)), page)


def on_housekeeping(window) -> None:
    sheet = housekeeping_sheet(window)
    sheet.exec()
    if sheet.update_previews:
        compile_actions.update_previews(window)


def _failed(window, what: str, error) -> None:
    window.log(f"*** {what} failed: {error} ***")
    QMessageBox.warning(window, "Maintenance tasks", f"{what} failed: {error}")


def empty_pdf_folder(window, then=None) -> None:
    """Asks, then deletes on a worker behind a BusySheet; `then()` runs afterwards (the Housekeeping sheet's refresh)."""
    files = housekeeping.pdf_files(window.project)
    if not files:
        QMessageBox.information(window, "Nothing to do", "pdf/ is already empty (or doesn't exist yet).")
        return
    reply = QMessageBox.question(window, "Empty folder", f"Delete all {len(files)} file(s) in pdf/?")
    if reply != QMessageBox.StandardButton.Yes:
        return

    def done(_result, error) -> None:
        if error is not None:
            return _failed(window, "Emptying pdf/", error)
        window.log(f"Emptied pdf/ ({len(files)} file(s) deleted)")
        if then:
            then()

    BusySheet.run(window, "Emptying pdf/…", lambda report: housekeeping.delete_files(files, report), done,
                  busy_reason="housekeeping")


def remove_temp_files(window, then=None) -> None:
    """As empty_pdf_folder: the confirm question here, the removal on a worker."""
    if window.compiling:
        QMessageBox.information(
            window, "Busy", "Can't remove temp files while a compile run is in progress."
        )
        return
    found = housekeeping.find_temp_files(window.project)
    if not found:
        QMessageBox.information(window, "Nothing to do", "No temp files to remove.")
        return
    reply = QMessageBox.question(
        window,
        "Remove temp files",
        f"Delete {len(found.build)} build item(s) in .build/, "
        f"{len(found.wrappers)} leftover wrapper file(s) in decks/, and "
        f"{len(found.scratch)} item(s) in .temp/ (the workflow scratch "
        "folder -- e.g. a PPTX mid-conversion or an image waiting to "
        "be cropped -- not just build output)?",
    )
    if reply != QMessageBox.StandardButton.Yes:
        return

    def done(_result, error) -> None:
        if error is not None:
            return _failed(window, "Removing temp files", error)
        window.log(
            f"Removed {found.count - len(found.scratch)} temp item(s) "
            f"({len(found.build)} build item(s) in .build/, "
            f"{len(found.wrappers)} wrapper file(s) in decks/) "
            f"and {len(found.scratch)} item(s) in .temp/"
        )
        if then:
            then()

    BusySheet.run(window, "Removing temp files…",
                  lambda report: housekeeping.remove_temp_files(window.project, found, report), done,
                  busy_reason="housekeeping")


def on_archive_unused_content(window) -> None:
    """Opens the Housekeeping sheet on its archive review: it lists every file the scan
    found before anything is moved (2026-09-27, direct instruction, after a batch run
    archived far more than expected -- see unused_content.py)."""
    sheet = housekeeping_sheet(window, ARCHIVE_PAGE)
    sheet.exec()


def on_sync_translation_links(window, then=None) -> None:
    """Refreshes translation cross-reference comments from current disk state (it reads every slide, so on a
    worker behind a BusySheet); `then(files updated)` runs afterwards."""
    def done(result, error) -> None:
        if error is not None:
            return _failed(window, "Sync translation links", error)
        changed, missing = result
        window.log(f"Sync translation links: {changed} file(s) updated")
        for line in missing:
            window.log(f"    (unresolved: {line})")
        if missing:
            QMessageBox.warning(
                window, "Sync translation links",
                f"{changed} file(s) updated. {len(missing)} link(s) could "
                "not be resolved -- see the log pane for details.",
            )
        if then:
            then(changed)

    BusySheet.run(window, "Syncing translation links…",
                  lambda _report: slide_rename.regenerate_translation_links(window.project), done)


# -- plugins: the first-start sheet and the plugin updates ------------------------------------------

def schedule_plugin_offer(window) -> None:
    """The first-start sheet once per machine, and the notice of a feature that became a plugin, once per feature;
    after the window is up, never delaying the start."""
    if not plugin_upgrade.offer_seen() or plugin_upgrade.MIGRATIONS:
        QTimer.singleShot(PLUGIN_OFFER_DELAY_MS, partial(show_plugin_offer, window))


@_logged
def show_plugin_offer(window) -> None:
    """Fetch the catalog on a thread first; `window.plugin_offer_fetched` carries it to on_plugin_offer_fetched.
    The sheet is for a list with something in it: the public catalog may still be empty."""
    if plugin_upgrade.offer_seen() and not plugin_upgrade.migrations_due(window.project):
        return

    _deliver(window, window.plugin_offer_fetched, plugin_catalog.fetch, "Plugin catalog fetch")   # failures: only logged


def on_plugin_offer_fetched(window, result) -> None:
    """Open the sheet, with the fetched catalog, only when something is offerable: the onboarding (not seen yet)
    and/or the plugins of due migrations (preselected, with their reason). Both due: one onboarding sheet.
    Offline, too new, or nothing to offer: no sheet and no flag, so a later start tries again (Help → Extensions…
    is always there)."""
    pending = plugin_upgrade.migrations_due(window.project)
    if isinstance(result, Exception):
        window.log(f"Plugin list not loaded: {result}")
        if plugin_upgrade.CAMPUSONLINE in pending:
            schedule_course_hint(window, unavailable=True)
        return
    onboarding = not plugin_upgrade.offer_seen()
    offerable = {c.id for c in plugin_upgrade.offerable(result)}
    if plugin_upgrade.CAMPUSONLINE in pending and plugin_upgrade.CAMPUSONLINE not in offerable:
        schedule_course_hint(window, unavailable=True)
    if not offerable:
        return
    due = {i: why for i, why in pending.items() if i in offerable}
    if not onboarding and not due:
        return
    if QApplication.activeModalWidget() is not None:       # another question is open: try again later
        QTimer.singleShot(PLUGIN_OFFER_DELAY_MS, partial(on_plugin_offer_fetched, window, result))
        return
    sheet = PluginOfferSheet(window, preselected=due, catalog_data=result, onboarding=onboarding)
    if plugin_upgrade.CAMPUSONLINE in due:
        window._course_migration_shown = True
    sheet.exec()
    if sheet.restart_requested:
        window.relaunch_with_project(window.project.root)


def schedule_course_hint(window, *, unavailable: bool = False) -> None:
    """Show the project hint after a migration notice, or when the plugin cannot be offered."""
    installed = any(p.id == plugin_upgrade.CAMPUSONLINE for p in plugin_upgrade.discover())
    if (unavailable or installed or plugin_upgrade.CAMPUSONLINE in plugin_upgrade.migrations_seen()) and not getattr(
            window, "_course_hint_scheduled", False):
        window._course_hint_scheduled = True
        QTimer.singleShot(COURSE_HINT_DELAY_MS, partial(show_course_hint, window))


@_logged
def show_course_hint(window) -> None:
    if getattr(window, "_course_migration_shown", False):
        return
    if app_settings.get(window.project, COURSE_HINT_DISMISSED_KEY):
        return
    if plugin_upgrade.CAMPUSONLINE in {p.id for p in plugin_session.loaded()}:
        return
    if not plugin_upgrade.course_linked_decks(window.project):
        return
    window.toast.show_message(
        COURSE_HINT_TEXT, [(OPEN_PLUGINS, "Open Extensions"), (COURSE_HINT_DISMISS, "Don't show again")],
        timeout_ms=15000)


def schedule_version_lock_offer(window) -> None:
    """Once per project: lock the decks archived before SlideMage kept slide versions."""
    QTimer.singleShot(COURSE_HINT_DELAY_MS, partial(offer_version_lock, window))


@_logged
def offer_version_lock(window) -> None:
    from .deck_actions import lock_archived_decks
    lock_archived_decks(window, offer=True)


def schedule_plugin_update_check(window) -> None:
    """Plugin updates are looked for with the app's own update check and follow its mode; off checks nothing."""
    if updater.get_update_mode() != updater.UPDATE_MODE_OFF:
        QTimer.singleShot(STARTUP_UPDATE_CHECK_DELAY_MS, partial(plugin_update_check, window))


@_logged
def plugin_update_check(window) -> None:
    """At most once a day, and only when a plugin was installed through SlideMage. The catalog is fetched on
    a thread (and, in auto mode, the updates installed there); `window.plugin_updates_done` carries the outcome."""
    if not plugin_updates.installed_plugins(plugin_session.loaded()) or not plugin_updates.check_due():
        return
    mode = updater.get_update_mode()
    if mode == updater.UPDATE_MODE_OFF:
        return

    _deliver(window, window.plugin_updates_done, lambda: plugin_update_work(mode), "Plugin update check")


class PluginUpdates:
    """What one plugin update check or install found: (id, installed version, release) for each update to offer (not
    skipped, not installed automatically; a catalog Release or a plugin_sources.GitHubUpdate), the "name version"
    texts just installed, what failed, those still waiting for a restart (`waiting`), whether the user chose this
    install (`asked`), and the checks that could not be made (`unchecked`: the plugin list's or a repository's)."""

    def __init__(self, names: dict[str, str], updates: list, installed: list[str], failed: list[str],
                 waiting: list[str] | None = None, asked: bool = False, unchecked: list[str] | None = None) -> None:
        self.names, self.updates, self.installed, self.failed = names, updates, installed, failed
        self.waiting, self.asked, self.unchecked = waiting or [], asked, unchecked or []


def plugin_update_work(mode: str) -> PluginUpdates | Exception:
    """Fetch the catalog and compare, and ask the repository of each plugin installed from GitHub (a worker
    thread's job). A plugin that updates automatically (its own choice, else the app's update mode) is downloaded and
    installed here, hash checked; the others are returned to be offered, without the versions the user skipped.
    Failures are returned, not raised: they are only logged."""
    loaded = plugin_session.loaded()
    fresh, unchecked = None, []
    if plugin_updates.needs_catalog(loaded):
        try:
            fresh = plugin_catalog.fetch()
        except plugin_catalog.CatalogError as exc:
            if not plugin_updates.from_github(loaded):
                return exc
            unchecked.append(f"the plugin list: {exc}")
    names = {p.id: p.manifest.name for p in plugin_updates.installed_plugins(loaded)}
    found = [] if fresh is None else plugin_updates.offered_updates(plugin_updates.available_updates(loaded, fresh))
    offered, installed, failed = [], [], []

    def automatic(plugin_id: str, have: str, release, install) -> None:
        try:
            manifest = install()
        except Exception as exc:        # one plugin failing must not stop the others
            failed.append(f"{names[plugin_id]}: {exc}")
            offered.append((plugin_id, have, release))       # offered by hand instead
        else:
            installed.append(f"{manifest.name} {manifest.version}")

    for plugin_id, have, release in found:
        if plugin_updates.wants_auto_update(plugin_id, mode):
            automatic(plugin_id, have, release, partial(install_plugin_release, release))
        else:
            offered.append((plugin_id, have, release))
    offers, errors = plugin_updates.check_github(loaded)
    unchecked.extend(f"{names[plugin_id]}: {error}" for plugin_id, error in errors.items())
    for offer in offers:
        update = plugin_sources.GitHubUpdate(offer.fetched.release)
        if plugin_updates.wants_auto_update(offer.key, mode):       # install what the check downloaded
            automatic(offer.key, offer.installed_version, update, partial(plugin_sources.install, offer.fetched))
        else:
            offer.fetched.discard()
            offered.append((offer.key, offer.installed_version, update))
    return PluginUpdates(names, offered, installed, failed, plugin_updates.awaiting_restart(loaded),
                         unchecked=unchecked)


def install_plugin_release(release):
    """Download and install the offered `release` of a plugin (catalog or GitHub): a worker thread's job."""
    if isinstance(release, plugin_sources.GitHubUpdate):
        return release.install()
    return install_downloaded(download_release(release), release)


def on_plugin_updates_done(window, result, manual: bool = False) -> None:
    """A failed check is only logged and tried again at the next start. Updates start only with a restart: after an
    install the user chose, or on Help → Check for updates, a dialog says so and offers it; updates installed
    automatically at a start are said in a notice with "Restart now". Each other update is offered in a dialog that stays until answered (Install now / Not now / Skip this
    version), and is kept in `window.plugin_updates_pending` for the assistant's note until it is installed or
    skipped. The check runs at most once a day, so a "Not now" is asked again the next day. `manual`: Help → Check
    for updates asked, so an app update mode of off does not hide what is found, and "nothing new" is said."""
    if isinstance(result, Exception):
        window.log(f"Plugin update check failed: {result}")
        if manual:
            window.toast.show_message(f"The plugin update check failed: {result}", error=True, timeout_ms=8000)
        return
    if result.asked:
        window.plugin_installs_running = max(getattr(window, "plugin_installs_running", 1) - 1, 0)
    elif not result.unchecked:      # a check that failed is tried again at the next start
        plugin_updates.mark_checked()
    for line in result.unchecked:
        window.log(f"Plugin update check failed for {line}")
    for line in result.failed:
        window.log(f"Plugin update failed: {line}")
    if result.asked and result.failed:
        QMessageBox.warning(_dialog_parent(window), "Plugin update failed", "\n".join(result.failed))
    if result.installed:
        window.log("Plugin updates installed: " + ", ".join(result.installed))
    if result.asked or manual:
        restart_notice(window, result.installed + [t for t in result.waiting if t not in result.installed])
    elif result.installed:
        window.toast.show_message("Plugin updates installed: " + ", ".join(result.installed)
                                  + ". Restart SlideMage to use them.", [(RESTART_NOW, "Restart now")],
                                  timeout_ms=20000)
    if manual and not (result.updates or result.installed or result.failed or result.waiting):
        window.toast.show_message("A plugin update check failed; the log says why." if result.unchecked
                                  else "Your plugins are up to date.", timeout_ms=6000)
    if updater.get_update_mode() == updater.UPDATE_MODE_OFF and not manual:
        return
    pending = getattr(window, "plugin_updates_pending", None)
    if pending is None:
        pending = window.plugin_updates_pending = {}
    for plugin_id, have, release in result.updates:
        pending[plugin_id] = (result.names.get(plugin_id, plugin_id), have, release)
    plugin_updates_changed(window)
    for plugin_id, have, release in result.updates:
        offer_plugin_update(window, plugin_id, result.names.get(plugin_id, plugin_id), have, release)


def _dialog_parent(window):
    return window if isinstance(window, QWidget) else None


def restart_notice(window, installed: list[str] = ()) -> None:
    """Ask to restart for the plugins in `installed`, once for all of them: it waits while another install is still
    running or another dialog is open."""
    waiting = getattr(window, "plugin_restart_waiting", None)
    if waiting is None:
        waiting = window.plugin_restart_waiting = []
    waiting.extend(text for text in installed if text not in waiting)
    if not waiting or getattr(window, "plugin_installs_running", 0):
        return
    if QApplication.activeModalWidget() is not None:
        QTimer.singleShot(RESTART_NOTICE_RETRY_MS, partial(restart_notice, window))
        return
    texts = list(waiting)
    waiting.clear()
    if ask_restart(_dialog_parent(window), texts):
        restart_for_plugins(window)


def restart_for_plugins(window) -> None:
    window.relaunch_with_project(window.project.root)


def plugin_updates_changed(window) -> None:
    """The pending plugin updates changed: the assistant's note follows."""
    header = getattr(getattr(window, "assistant", None), "header", None)
    if header is not None and hasattr(header, "refresh_update_note"):
        header.refresh_update_note()


def offer_plugin_update(window, plugin_id: str, name: str, have: str, release) -> None:
    """Install now / Not now / Skip this version for one plugin update."""
    choice = ask_plugin_update(window, name, have, release)
    if choice == "install":
        install_plugin_update(window, plugin_id, release)
    elif choice == "skip":
        try:
            plugin_updates.skip_version(plugin_id, release.version)
        except OSError as exc:
            window.log(f"Couldn't save the skipped plugin version: {exc}")
        window.plugin_updates_pending.pop(plugin_id, None)
        plugin_updates_changed(window)
        window.log(f"Plugin {name} {release.version} skipped; a later version is offered")
    else:
        window.log(f"Plugin {name} {release.version} is available; not installed for now")


def install_plugin_update(window, plugin_id: str, release) -> None:
    """Download and install `release` on a thread (the window stays usable); the outcome comes back through
    `plugin_updates_done` as a PluginUpdates of what was installed or failed, and ends in the restart question."""
    name = getattr(window, "plugin_updates_pending", {}).get(plugin_id, (plugin_id,))[0]
    window.toast.show_message(f"Downloading {name} {release.version}…", timeout_ms=4000)

    def work() -> PluginUpdates:
        manifest = install_plugin_release(release)
        return PluginUpdates({plugin_id: name}, [], [f"{manifest.name} {manifest.version}"], [], asked=True)

    window.plugin_updates_pending.pop(plugin_id, None)
    plugin_updates_changed(window)
    window.plugin_installs_running = getattr(window, "plugin_installs_running", 0) + 1
    _deliver(window, window.plugin_updates_done, work, "Plugin update install",
             failed=lambda exc: PluginUpdates({plugin_id: name}, [], [], [f"{name}: {exc}"], asked=True))


def schedule_theme_update_check(window) -> None:
    """Themes installed from GitHub (theme_sources.py) are checked at every start, as the app is, and under its
    update setting: off checks nothing (no network)."""
    if updater.get_update_mode() != updater.UPDATE_MODE_OFF and theme_sources.github_themes():
        QTimer.singleShot(STARTUP_UPDATE_CHECK_DELAY_MS, partial(theme_update_check, window))


@_logged
def theme_update_check(window) -> None:
    if updater.get_update_mode() == updater.UPDATE_MODE_OFF:
        return

    _deliver(window, window.theme_updates_done, theme_sources.check_updates, "Theme update check")      # failures: only logged


def on_theme_updates_done(window, result, manual: bool = False) -> None:
    """A failed check is only logged (Settings → Extensions says why); a newer release is offered, or installed
    when the theme's own "Update automatically" is on (2026-11-16), whatever the app's update mode. `manual`: Help →
    Check for updates asked, so an update mode of off does not hide what is found (it is offered, never installed by
    itself), and "nothing new" is said."""
    off = updater.get_update_mode() == updater.UPDATE_MODE_OFF
    if isinstance(result, Exception):
        window.log(f"Theme update check failed: {result}")
        if manual:
            window.toast.show_message(f"The theme update check failed: {result}", error=True, timeout_ms=8000)
        return
    offers, errors = result
    for key, error in errors.items():
        window.log(f"Theme update check failed for {key}: {error}")
    if manual and not offers:
        window.toast.show_message("Your themes are up to date." if not errors else
                                  "A theme update check failed; the log says why.", timeout_ms=6000)
    if off and not manual:
        for offer in offers:
            offer.fetched.discard()
        return
    for offer in offers:
        if _auto(theme_sources, offer.key) and not off:
            install_theme_update(window, offer)
        else:
            offer_theme_update(window, offer)


def _auto(sources, key: str) -> bool:
    source = sources.read_source(key)
    return bool(source and source.auto_update)


def _install_update(window, install, offer: theme_sources.Offer, noun: str, installed, auto: bool) -> None:
    """Install the fetched update of a theme or citation format on a worker (it unpacks and checks the package):
    said in a notice when it was automatic, in the log when the user chose it."""
    def done(manifest, error: Exception | None) -> None:
        if error is not None:
            window.log(f"{noun.capitalize()} update failed: {error}")
            window.toast.show_message(f"The {noun} {offer.name} could not be updated: {error}", error=True,
                                      timeout_ms=10000)
            return
        by = " automatically" if auto else ""
        window.log(f"{noun.capitalize()} {manifest.name} updated to {manifest.version}{by} "
                   f"(from {offer.fetched.release.repository})")
        if auto:
            window.toast.show_message(f"The {noun} {manifest.name} was updated to {manifest.version}.", timeout_ms=8000)
        installed(manifest.id)
        from .. import tex_needs_ui

        tex_needs_ui.after_install(window, manifest, partial(say_to_window, window), noun)

    run_in_background(partial(install, offer.fetched), done)


def install_theme_update(window, offer: theme_sources.Offer, auto: bool = True) -> None:
    """The theme updates: automatically (a notice) or because the user chose Install now."""
    _install_update(window, theme_sources.install, offer, "theme", window.theme_installed, auto)


def offer_theme_update(window, offer: theme_sources.Offer) -> None:
    """Install now / Not now / Skip this version."""
    release = offer.fetched.release
    choice = ask_theme_update(window, offer)
    if choice == "install":
        return install_theme_update(window, offer, auto=False)
    offer.fetched.discard()
    if choice == "skip":
        try:
            theme_sources.skip_version(offer.key, release.version)
        except OSError as exc:
            window.log(f"Couldn't save the skipped theme version: {exc}")
        window.log(f"Theme {offer.name} {release.version} skipped; a later version is offered")
    else:
        window.log(f"Theme {offer.name} {release.version} is available; not installed for now")


def schedule_citation_update_check(window) -> None:
    """Citation formats installed from GitHub (citation_sources.py) are checked like the themes: at every start, under
    the update setting (off checks nothing)."""
    if updater.get_update_mode() != updater.UPDATE_MODE_OFF and citation_sources.github_citations():
        QTimer.singleShot(STARTUP_UPDATE_CHECK_DELAY_MS, partial(citation_update_check, window))


@_logged
def citation_update_check(window) -> None:
    if updater.get_update_mode() == updater.UPDATE_MODE_OFF:
        return

    _deliver(window, window.citation_updates_done, citation_sources.check_updates, "Citation update check")      # failures: only logged


def on_citation_updates_done(window, result, manual: bool = False) -> None:
    """A failed check is only logged (Settings → Extensions says why); a newer release is offered, or installed
    when the format's own "Update automatically" is on (2026-11-16), whatever the app's update mode. `manual`: Help →
    Check for updates asked, so an update mode of off does not hide what is found (it is offered, never installed by
    itself), and "nothing new" is said."""
    off = updater.get_update_mode() == updater.UPDATE_MODE_OFF
    if isinstance(result, Exception):
        window.log(f"Citation format update check failed: {result}")
        if manual:
            window.toast.show_message(f"The citation format update check failed: {result}", error=True, timeout_ms=8000)
        return
    offers, errors = result
    for key, error in errors.items():
        window.log(f"Citation format update check failed for {key}: {error}")
    if manual and not offers:
        window.toast.show_message("Your citation formats are up to date." if not errors else
                                  "A citation format update check failed; the log says why.", timeout_ms=6000)
    if off and not manual:
        for offer in offers:
            offer.fetched.discard()
        return
    for offer in offers:
        if _auto(citation_sources, offer.key) and not off:
            install_citation_update(window, offer)
        else:
            offer_citation_update(window, offer)


def install_citation_update(window, offer: theme_sources.Offer, auto: bool = True) -> None:
    """The citation format updates: automatically (a notice) or because the user chose Install now."""
    _install_update(window, citation_sources.install, offer, "citation format", window.citation_installed, auto)


def offer_citation_update(window, offer: theme_sources.Offer) -> None:
    """Install now / Not now / Skip this version."""
    release = offer.fetched.release
    choice = ask_citation_update(window, offer)
    if choice == "install":
        return install_citation_update(window, offer, auto=False)
    offer.fetched.discard()
    if choice == "skip":
        try:
            citation_sources.skip_version(offer.key, release.version)
        except OSError as exc:
            window.log(f"Couldn't save the skipped citation format version: {exc}")
        window.log(f"Citation format {offer.name} {release.version} skipped; a later version is offered")
    else:
        window.log(f"Citation format {offer.name} {release.version} is available; not installed for now")


def on_citation_installed(window, key: str) -> None:
    """A citation format changed: the previews are stale (their bibliographies read its file), so the background
    renderer plans them again and the open slide renders now."""
    background = getattr(window, "background", None)
    renderer = getattr(background, "renderer", None)
    if renderer is not None:
        renderer.replan()
    if window.state.deck is not None:
        window.center.preview.render_after_save()


def on_theme_installed(window, key: str) -> None:
    """Previews of the decks using `key`: their renders read the theme's files, which changed, so they are stale and
    the background renderer does them again; no other deck's are touched. The open deck's slide renders now."""
    background = getattr(window, "background", None)
    renderer = getattr(background, "renderer", None)
    if renderer is not None:
        renderer.replan()
    deck = window.state.deck
    if deck is not None and key in view_themes.templates_used(deck.preamble_text):
        window.center.preview.render_after_save()


def on_plugin_toast_action(window, key: str) -> None:
    if key == RESTART_NOW:
        restart_for_plugins(window)
    elif key == OPEN_PLUGINS:
        window.open_plugins()
    elif key == COURSE_HINT_DISMISS:
        app_settings.set(window.project, COURSE_HINT_DISMISSED_KEY, True)
