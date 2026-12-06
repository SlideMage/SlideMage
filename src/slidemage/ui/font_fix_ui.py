# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix fonts…: a compile stopped because a font was not found (font_fix.py has the rules). Refresh LuaLaTeX's
font index in a busy sheet, offer to install the TeX package of a known free font (tex_needs_ui's question and
install, then the index again), and name the fonts SlideMage cannot get. `then` runs when something changed, so the
caller can render again."""
from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtWidgets import QMessageBox, QWidget

from .. import font_fix, tex_needs
from ..progress import Progress
from . import tex_needs_ui
from .kit.widgets import BusySheet

log = logging.getLogger(__name__)


def _names(names) -> str:
    return ", ".join(f'"{name}"' for name in names)


def unknown_text(report: font_fix.FontReport) -> str:
    """What the user does about fonts SlideMage cannot install."""
    if report.no_tool:
        return ("LuaLaTeX's font tool (luaotfload-tool) was not found, so SlideMage cannot look fonts up. Check that "
                "your TeX distribution is installed completely.")
    return (f"SlideMage cannot install {_names(report.unknown)}. Install the font on this computer (on Windows: "
            "right-click the font file, Install for all users), or change the font name in the deck to one that is "
            "installed. Then use Fix fonts… again, so LuaLaTeX lists it.")


def fix(parent: QWidget | None, names: list[str], say: Callable[[str, bool], None],
        then: Callable[[], None] | None = None) -> None:
    """The whole fix for the missing fonts `names` (see the module)."""
    names = list(dict.fromkeys(names))
    if not names:
        return

    def work(report):
        report(Progress("Updating LuaLaTeX's font list (this can take a few minutes)…"))
        found = font_fix.diagnose(names)
        manager = tex_needs.manager_for(found.needs) if found.needs else None
        return found, manager

    def done(result, error) -> None:
        if error is not None:
            log.error("Font check failed", exc_info=error)
            say(f"The fonts could not be checked: {error}", True)
            return
        report, manager = result
        _answer(parent, report, manager, say, then)

    BusySheet.run(parent, "Checking fonts", work, done)


def _answer(parent, report: font_fix.FontReport, manager, say, then) -> None:
    if report.found:
        say(f"LuaLaTeX finds {_names(report.found)} now.", False)
    if report.unknown:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Font not installed")
        box.setText(f"The font{'s' if len(report.unknown) > 1 else ''} {_names(report.unknown)} "
                    f"{'are' if len(report.unknown) > 1 else 'is'} not installed, or LuaLaTeX knows "
                    f"{'them' if len(report.unknown) > 1 else 'it'} by another name.")
        box.setInformativeText(unknown_text(report))
        box.exec()
    if report.installable:
        owner = f"the deck's font{'s' if len(report.installable) > 1 else ''} {_names(report.installable)}"
        tex_needs_ui.offer(parent, tex_needs_ui.Report(((owner, report.needs),), manager), say,
                           then=lambda: _after_install(parent, report.installable, say, then))
    elif report.found and then is not None:
        then()


def _after_install(parent, names, say, then) -> None:
    """The index again after an install, so the new fonts are listed; then render again."""
    def work(report):
        report(Progress("Adding the new fonts to LuaLaTeX's font list…"))
        return font_fix.diagnose(names)

    def done(result, error) -> None:
        if error is None and result.found and then is not None:
            then()
        elif error is None and not result.found:
            say(f"LuaLaTeX still does not find {_names(names)}.", True)

    BusySheet.run(parent, "Checking fonts", work, done)
