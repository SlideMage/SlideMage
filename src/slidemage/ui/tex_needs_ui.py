# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The TeX packages and programs that SlideMage and its installed plugins, themes and citation formats need, as the
user sees them (tex_needs.py has the rules): a check off the GUI thread, one question that lists what is missing and
who needs it, and the install, with its progress and a Cancel.

When: at every start (SlideMage's own needs and everything installed; after a SlideMage update that is what finds
a need the new version brought), after installing or updating a plugin, theme or citation format (its own needs),
and in Settings > Extensions, whose rows say what is missing. A "Don't ask again" at the start is kept for exactly
the packages it was asked about: a new need asks again.
"""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from .. import project, tex_needs
from ..fileio import atomic_write
from ..progress import Progress
from ..tex_needs import Manager, Needs
from .background import run_in_background
from .kit.widgets import BusySheet

log = logging.getLogger(__name__)

DECLINED_FILE = "tex-needs-declined.json"
SLIDEMAGE = "SlideMage"


@dataclass(frozen=True)
class Report:
    """What a check found: per owner ("SlideMage", "the theme Uni Graz", ...) the needs that are missing, and how
    to install the TeX packages among them."""
    missing: tuple[tuple[str, Needs], ...]
    manager: Manager | None

    @property
    def combined(self) -> Needs:
        total = tex_needs.NO_NEEDS
        for _owner, needs in self.missing:
            total = total + needs
        return total

    @property
    def installable(self) -> bool:
        """Whether some missing TeX package can be installed (programs of a package's needs_programs never are)."""
        combined = self.combined
        return bool(combined.tex or any(p.package for p in combined.programs))


def owners() -> list[tuple[str, Needs]]:
    """SlideMage's own needs and those of every installed plugin, theme and citation format that declares some."""
    from .. import citations, themes
    from ..plugins import loader

    found: list[tuple[str, Needs]] = [(SLIDEMAGE, tex_needs.own_needs())]
    for plugin in loader.discover():
        manifest = getattr(plugin, "manifest", None)
        if manifest is not None and manifest.tex_needs:
            found.append((f"the plugin {manifest.name}", manifest.tex_needs))
    for kind, items in (("theme", themes.installed()), ("citation format", citations.installed())):
        for item in items:
            if item.manifest is not None and not item.problem and item.manifest.tex_needs:
                found.append((f"the {kind} {item.manifest.name}", item.manifest.tex_needs))
    return found


def check(items: Iterable[tuple[str, Needs]]) -> Report:
    """The missing part of each owner's needs (a worker's job: it runs kpsewhich and asks the package manager)."""
    missing = tuple((owner, gap) for owner, needs in items if (gap := tex_needs.missing(needs)))
    if not missing:
        return Report((), None)
    report = Report(missing, None)
    return Report(missing, tex_needs.manager_for(report.combined))


def _lines(report: Report) -> str:
    return "\n".join(f"• {owner[:1].upper()}{owner[1:]}: {tex_needs.describe(needs)}" for owner, needs in report.missing)


def _signature(report: Report) -> list[str]:
    combined = report.combined
    return sorted({n.file for n in combined.tex} | {p.name for p in combined.programs})


def _declined_path():
    return project.config_dir() / DECLINED_FILE


def declined() -> list[str]:
    try:
        value = json.loads(_declined_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _decline(report: Report) -> None:
    try:
        atomic_write(_declined_path(), json.dumps(_signature(report)))
    except OSError as exc:
        log.warning("Couldn't save the declined TeX packages: %s", exc)


def offer(parent: QWidget | None, report: Report, say: Callable[[str, bool], None], *, startup: bool = False,
          then: Callable[[], None] | None = None) -> None:
    """The one question about `report` (nothing when nothing is missing), then the install on a yes. `say(text,
    error)` tells the outcome; `then` runs after an install (to refresh a list)."""
    if not report.missing:
        return
    if startup and declined() == _signature(report):
        return
    manager = report.manager
    combined = report.combined
    programs_only = [p.name for p in combined.programs if not p.package]
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question if manager is not None and manager.can_install else
                QMessageBox.Icon.Information)
    box.setWindowTitle("TeX packages missing")
    box.setText("Some TeX packages that slides need are missing on this computer:" if report.installable else
                "A program that a plugin needs is missing on this computer:")
    details = [_lines(report)]
    if programs_only:
        details.append("SlideMage does not install programs: install "
                       + ", ".join(programs_only) + " yourself, then restart SlideMage.")
    if manager is not None and report.installable:
        if manager.can_install:
            via = {"miktex": "MiKTeX's package manager", "tlmgr": "TeX Live's tlmgr"}.get(manager.kind, manager.kind)
            details.append(f"SlideMage can install them now through {via}. Large packages can take a few minutes.")
        else:
            if manager.command:
                details.append(f"Install them with:\n\n{manager.command}")
        if manager.note:
            details.append(manager.note)
    box.setInformativeText("\n\n".join(details))
    install = copy = never = None
    if manager is not None and manager.can_install and report.installable:
        install = box.addButton("Install", QMessageBox.ButtonRole.AcceptRole)
        later = box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(install)
    else:
        if manager is not None and manager.command and report.installable:
            copy = box.addButton("Copy the command", QMessageBox.ButtonRole.ActionRole)
        later = box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
    if startup:
        never = box.addButton("Don't ask again for these", QMessageBox.ButtonRole.DestructiveRole)
    box.setEscapeButton(later)
    box.exec()
    clicked = box.clickedButton()
    if clicked is install and install is not None:
        run_install(parent, manager, say, then)
    elif clicked is copy and copy is not None:
        QApplication.clipboard().setText(manager.command)
        say("The command is copied. Run it in a terminal, then restart SlideMage.", False)
    elif clicked is never and never is not None:
        _decline(report)
        say("SlideMage won't ask about these packages again; Settings → Extensions still lists them.", False)


def run_install(parent: QWidget | None, manager: Manager, say: Callable[[str, bool], None],
                then: Callable[[], None] | None = None) -> None:
    """manager.argv in a busy sheet with a Cancel; the outcome goes to `say`, the full output to the log."""
    cancel = threading.Event()

    def work(report):
        return tex_needs.install(manager, on_line=lambda line: report(Progress(line[:120])), canceled=cancel.is_set)

    def done(result, error) -> None:
        if error is not None:
            log.error("TeX package install failed", exc_info=error)
            say(f"The TeX packages could not be installed: {error}", True)
        else:
            ok, output = result
            log.info("TeX package install (%s): %s\n%s", manager.kind, "done" if ok else "failed", output)
            if ok:
                say("The TeX packages are installed.", False)
            elif cancel.is_set():
                say("The install was canceled; what was installed so far stays.", False)
            elif tex_needs.download_failed(output):
                if ask_retry(parent, manager):
                    run_install(parent, manager, say, then)
                    return
                say("The TeX packages could not be installed: the download server did not answer.", True)
            else:
                last = output.strip().splitlines()[-1] if output.strip() else "no output"
                say(f"The TeX packages could not be installed ({last}). The log has the package manager's output.",
                    True)
            if ok or cancel.is_set():
                render_samples_again(parent)
        if then is not None:
            then()

    BusySheet.run(parent, "Installing TeX packages", work, done, cancel=cancel)


def render_samples_again(parent: QWidget | None) -> None:
    """After a TeX package install: the manual's sample pictures that could not be made (a theme or citation format
    may have needed the package) are made again, in the background (manual_renders, maintenance)."""
    from .. import extension_sync, manual_renders
    try:
        failed = manual_renders.forget_failures(extension_sync.installed_extensions())
    except OSError as exc:
        log.warning("Manual samples after a TeX install: %s", exc)
        return
    if not failed:
        return
    window = _main_window(parent)
    if window is not None:
        from .workspace import maintenance
        maintenance.schedule_manual_renders(window, 0)


def _main_window(parent: QWidget | None):
    """The SlideMage window (the one with extensions_changed), from `parent` or else the application's windows."""
    candidates = [parent.window()] if parent is not None else []
    candidates += QApplication.topLevelWidgets()
    for widget in candidates:
        if hasattr(widget, "extensions_changed") and hasattr(widget, "project"):
            return widget
    return None


RETRY_HINTS = {
    "miktex": "MiKTeX picks a download server by itself, so trying again often works. If one keeps failing, choose "
              "a server in MiKTeX Console: Settings → Package installation.",
    "tlmgr": "If it keeps failing, choose another server: tlmgr option repository https://mirror.ctan.org/systems/"
             "texlive/tlnet",
}


def ask_retry(parent: QWidget | None, manager: Manager) -> bool:
    """After a download that timed out or found no server: Try again or Close (2026-11-30: a MiKTeX mirror timed
    out twice in a row while others worked)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("TeX packages not installed")
    via = "MiKTeX's" if manager.kind == "miktex" else "TeX Live's"
    box.setText(f"{via} download server did not answer, so the TeX packages were not installed.")
    box.setInformativeText(RETRY_HINTS.get(manager.kind, "Try again later."))
    again = box.addButton("Try again", QMessageBox.ButtonRole.AcceptRole)
    close = box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(again)
    box.setEscapeButton(close)
    box.exec()
    return box.clickedButton() is again


def check_and_offer(parent: QWidget | None, items: list[tuple[str, Needs]], say: Callable[[str, bool], None], *,
                    startup: bool = False, then: Callable[[], None] | None = None) -> None:
    """check(items) off the GUI thread, then offer() what it found."""
    items = [(owner, needs) for owner, needs in items if needs]
    if not items:
        return

    def done(report, error) -> None:
        if error is not None:
            log.warning("TeX needs check failed: %s", error)
            return
        offer(parent, report, say, startup=startup, then=then)

    run_in_background(lambda: check(items), done, parent=parent, logger=log)


def after_install(parent: QWidget | None, manifest, say: Callable[[str, bool], None], kind: str = "plugin",
                  then: Callable[[], None] | None = None) -> None:
    """After `manifest`'s package (a plugin, theme or citation format) was installed or updated: its own needs."""
    needs = getattr(manifest, "tex_needs", None)
    if needs:
        check_and_offer(parent, [(f"the {kind} {manifest.name}", needs)], say, then=then)
