# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Application start, called by cli.main() (`slidemage`) once the project is chosen: the
QApplication, the bundled fonts, the theme and the main window (workspace/window.py)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .. import diagnostics, instances, preview_raster_client, splash
from ..plugins import installer, loader, session
from ..plugins.host import PluginHost
from ..project import ProjectContext
from . import background
from .plugin_ui import HOST_UI
from .kit.fonts import load_fonts
from .kit.theme import ThemeManager
from .workspace import maintenance
from .workspace.window import WorkspaceWindow

ICON_PATH = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
_startup = logging.getLogger("slidemage.startup")
# A thread in a stuck raster request would otherwise hold the quit for minutes
background.before_quit_wait(preview_raster_client.quit)


def load_plugins(project_context: ProjectContext) -> None:
    """Load the plugins before the window exists; a failure of the machinery itself is logged and the app starts
    without plugins (a failing plugin is already contained by the loader)."""
    try:
        installer.cleanup()
        session.set_loaded(loader.load_all(lambda manifest: PluginHost(manifest, project_context, ui=HOST_UI)))
    except Exception:
        logging.getLogger(__name__).exception("loading the plugins failed; starting without them")
        session.set_loaded([])


def start_installed_plugin(project_context: ProjectContext, plugin_id: str):
    """Load the plugin `plugin_id`, installed just now, without a restart: only one that was not there at start (an
    update or a reinstall is staged until the restart, and Python cannot unload the running one). Returns the
    LoadedPlugin (state "loaded", or why not), or None when it waits for the restart. Its preview tools, commands,
    settings and deck settings take part at once (session.on_change); its menu entries and side panel boxes, which
    the window lays out once, after the next start (RESTART_PARTS)."""
    if any(p.id == plugin_id for p in session.loaded()):
        return None
    try:
        plugin = loader.load_one(plugin_id, lambda manifest: PluginHost(manifest, project_context, ui=HOST_UI))
    except Exception:
        logging.getLogger(__name__).exception("loading the plugin %s failed", plugin_id)
        return None
    if plugin is None:
        return None
    session.add(plugin)
    if plugin.state == "loaded":
        installer.mark_started(plugin_id)
    return plugin


RESTART_PARTS = (("menu_entries", "menu entries"), ("sidebar_boxes", "side panel"))


def parts_after_restart(plugin) -> list[str]:
    """What of a plugin started by start_installed_plugin shows only after a restart ("menu entries", ...)."""
    contributions = getattr(plugin, "contributions", None)
    return [label for name, label in RESTART_PARTS if getattr(contributions, name, None)]


def main(project_context: ProjectContext) -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with diagnostics.timed(_startup, "fonts"):
        load_fonts()
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    with diagnostics.timed(_startup, "theme"):
        theme = ThemeManager(project=project_context)
        theme.apply()
    with diagnostics.timed(_startup, "plugins"):
        load_plugins(project_context)
    with diagnostics.timed(_startup, "window"):
        window = WorkspaceWindow(theme, project_context)
        window.show()
    instances.serve(window.bring_to_front, parent=window)   # another SlideMage started on this project asks
    splash.close()
    maintenance.schedule_startup_update_check(window)
    maintenance.schedule_plugin_update_check(window)
    maintenance.schedule_theme_update_check(window)
    maintenance.schedule_citation_update_check(window)
    maintenance.schedule_plugin_offer(window)
    maintenance.schedule_course_hint(window)
    maintenance.schedule_access_check(window)
    maintenance.schedule_version_lock_offer(window)
    maintenance.schedule_compat_check(window)
    maintenance.schedule_slide_id_check(window)
    maintenance.schedule_bundled_copies_check(window)
    maintenance.schedule_tex_needs_check(window)
    sys.exit(app.exec())

