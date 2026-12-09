# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Entry point: settle which SlideMage project to open, then start the GUI."""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from . import diagnostics, project, splash, tex_paths, tls_trust

CLAUDE_HOOK_FLAG = "--claude-hook"   # first argument: run Claude Code's hook instead of the app (ai/claude_launch.py)
# First argument: import everything the window needs, then exit 0, with no window. The release workflow runs
# each build with it before uploading, so a build that stops at startup (a library missing from the bundle, as
# PyMuPDF 2.0's layout model in v8.33.0's Windows build) is never published.
SELF_TEST_FLAG = "--self-test"
PLUGIN_FLAG = "--plugin"     # first argument: <id>:<name> [args...], a plugin's entry point as a program (plugins/entry.py)
PLUGINS_FLAG = "--plugins"   # after SELF_TEST_FLAG: the plugin host's self-test instead (plugins/selftest.py)
# After SELF_TEST_FLAG: compile a deck per bundled layout and template with this computer's TeX (compile_selftest.py),
# the installers' last step. Optional after it: -v (the compile log) and --keep (keep the temporary project).
COMPILE_FLAG = "--compile"
# After COMPILE_FLAG: --package <folder> compiles a theme or citation format package instead (package_selftest.py).
PACKAGE_FLAG = "--package"


def _prepare_gui(project_root: Path | None) -> None:
    """The fonts and the kit stylesheet, for the sheets that run before the window (the project
    picker, the newer-project question). With a project, its settings decide light or dark; the
    picker has none."""
    from .ui.kit.fonts import load_fonts
    from .ui.kit.theme import ThemeManager

    load_fonts()
    ThemeManager(project=project.ProjectContext.at(project_root) if project_root is not None else None).apply()


def _ask_for_project() -> Path | None:
    from .ui.dialogs.open_project import OpenProjectSheet

    from .ui.presentation.standalone import present_pdf_file

    _prepare_gui(None)
    while True:
        sheet = OpenProjectSheet(first_run=True)
        sheet.exec()
        if sheet.pdf is None:
            return sheet.chosen
        present_pdf_file(sheet.pdf)      # no project needed; afterwards the start screen comes back


def _claim_project(root: Path) -> Path | None:
    """`root`, or the project the user picks instead when another SlideMage has it open: one SlideMage per project
    (instances.py). None when the user cancels; ends this process when they go to the other window instead."""
    from . import instances

    wait_for = instances.relaunch_wait()
    while not instances.claim(root, wait_for=wait_for):
        from .ui.dialogs.open_project import OpenProjectSheet

        logging.getLogger("slidemage.project").info("already open in another SlideMage: %s", root)
        splash.close()
        _prepare_gui(None)
        sheet = OpenProjectSheet(blocked=root)
        sheet.exec()
        if sheet.switch_requested:
            instances.bring_forward(root)
            sys.exit(0)
        if sheet.chosen is None:
            return None
        root, wait_for = sheet.chosen, None
    return root


def _confirm_newer_project(root: Path, info: dict) -> bool:
    """Open anyway (True) or Quit, for a project whose format is newer
    than this app's."""
    from .ui.dialogs.open_project import NewerProjectSheet
    from .version import VERSION_NUMBER

    _prepare_gui(root)
    sheet = NewerProjectSheet(None, root.name, info["last_app_version"], VERSION_NUMBER, opening=True)
    sheet.exec()
    return sheet.choice == NewerProjectSheet.OPEN


def check_project_format(root: Path, app_version: str) -> bool:
    """False if the user chose not to open a project from a newer
    SlideMage; otherwise records this open in project.json and, for a project from before the languages key,
    writes it (languages.migrate), removes flat slide snapshots once, and converts old image descriptions
    (alt_images.convert_store, which keeps the old file)."""
    info = project.read_project_info(root)
    if info["format"] > project.PROJECT_FORMAT:
        splash.close()
        if not _confirm_newer_project(root, info):
            return False
    if project.is_snapshot(root):
        return True  # a deck snapshot stays exactly as it was made
    try:
        project.record_project_open(root, app_version)
    except OSError:
        pass  # e.g. a read-only project folder -- nothing to record then
    if info["format"] <= project.PROJECT_FORMAT:
        from . import alt_images, languages
        ctx = project.ProjectContext.at(root)
        languages.migrate(ctx)            # first: it reads what the old store says about German
        alt_images.convert_store(ctx)
    return True


def _role(first: list[str]) -> str:
    """What this process is, for every line it logs (diagnostics.setup)."""
    return {"--preview-raster": "raster", CLAUDE_HOOK_FLAG: "hook", PLUGIN_FLAG: "plugin",
            SELF_TEST_FLAG: "selftest"}.get(first[0] if first else "", "app")


def main(argv: list[str] | None = None) -> None:
    splash.release_topmost()  # the splash must not cover other windows while the app loads
    given = sys.argv[1:] if argv is None else argv
    diagnostics.setup(_role(given[:1]), debug=True if diagnostics.DEBUG_FLAG in given else None)
    tls_trust.inject()  # before any network code, plugin processes and the self-tests included
    # TeX and Perl folders a fresh installation left off this process's PATH (tex_paths.py), before anything looks
    # for lualatex, latexmk or perl. Child processes (compiles, plugins, the terminal) inherit it.
    tex_paths.extend_path()
    if (sys.argv[1:] if argv is None else argv)[:1] == ['--preview-raster']:
        # A frozen executable has no python -m; dispatch before project/GUI setup.
        from .preview_raster import serve
        serve()
        return
    if (sys.argv[1:] if argv is None else argv)[:1] == [CLAUDE_HOOK_FLAG]:
        splash.close()
        from .plugins import entry

        rest = (sys.argv[1:] if argv is None else argv)[1:]
        sys.exit(entry.run("claude:hook", rest))
    if (sys.argv[1:] if argv is None else argv)[:1] == [PLUGIN_FLAG]:
        # A plugin's entry point (Host.add_entry_point), run as this program: no window, only that plugin loaded.
        splash.close()
        from .plugins import entry

        rest = (sys.argv[1:] if argv is None else argv)[1:]
        if not rest:
            print("SlideMage: --plugin wants <plugin id>:<entry point>", file=sys.stderr)
            sys.exit(entry.NOT_FOUND)
        sys.exit(entry.run(rest[0], rest[1:]))
    if (sys.argv[1:] if argv is None else argv)[:2] == [SELF_TEST_FLAG, PLUGINS_FLAG]:
        # The plugin host's check (plugins/selftest.py): every standard-library module a plugin may import, then a
        # plugin loaded through the loader. No window; before the window's imports, so it is checked on its own.
        splash.close()
        from .plugins import selftest

        sys.exit(selftest.run())
    if (sys.argv[1:] if argv is None else argv)[:2] == [SELF_TEST_FLAG, COMPILE_FLAG]:
        splash.close()
        rest = (sys.argv[1:] if argv is None else argv)[2:]
        if PACKAGE_FLAG in rest:
            # A theme or citation format package folder instead (package_selftest.py; the package repositories' CI)
            from . import package_selftest

            folder = rest[rest.index(PACKAGE_FLAG) + 1:rest.index(PACKAGE_FLAG) + 2]
            if not folder:
                print("SlideMage: --package wants a package folder", file=sys.stderr)
                sys.exit(package_selftest.EXIT_NOT_A_PACKAGE)
            sys.exit(package_selftest.run(Path(folder[0]), verbose="-v" in rest, keep="--keep" in rest))
        from . import compile_selftest

        sys.exit(compile_selftest.run(verbose="-v" in rest, keep="--keep" in rest))
    if (sys.argv[1:] if argv is None else argv)[:1] == [SELF_TEST_FLAG]:
        splash.close()
        try:
            from .ui import app  # noqa: F401 -- the import is the test: the window's modules and their libraries
            if not tls_trust.injected():
                raise RuntimeError("HTTPS certificates are not checked through the operating system (tls_trust)")
        except BaseException:
            # Exit 1 here: an exception left to a windowed build opens a message box, which no one clicks in CI.
            import traceback

            traceback.print_exc()
            sys.exit(1)
        print("SlideMage self-test: ok")
        return
    parser = argparse.ArgumentParser(
        prog="slidemage",
        description="Build, compile and manage SlideMage slide decks.",
        epilog="Commands: rename-slide-id OLD NEW [--reserved] (no window; accepts --project).",
    )
    parser.add_argument(
        "--project", type=Path,
        help=f"SlideMage project folder (the one containing {project.MARKER}). "
             f"Default: ${project.ENV_VAR}, else searched upward from the current "
             "directory, else the last project opened.",
    )
    parser.add_argument(
        "--check-project", action="store_true",
        help="no window: print what a newer SlideMage changed that may affect the project "
             "(and write .slidemage/compat-report.md/.json); exit code 1 if something "
             "may break. With --fix the automatic updates run first (backed up).")
    parser.add_argument("--fix", action="store_true", help="with --check-project: run the automatic updates")
    parser.add_argument("--json", action="store_true", help="with --check-project: print JSON")
    parser.add_argument(
        diagnostics.DEBUG_FLAG, action="store_true",
        help="write the detailed debug log for this run and what it starts (logs/debug in SlideMage's cache "
             f"folder), whatever the setting says; ${diagnostics.DEBUG_ENV}=1 does the same")
    args, qt_args = parser.parse_known_args(argv)
    project.warn_legacy_env_vars()

    if qt_args[:1] == ["rename-slide-id"]:
        # Parse the command separately so the GUI still receives arbitrary Qt arguments.
        from . import slide_rename

        splash.close()
        rename_parser = argparse.ArgumentParser(prog="slidemage rename-slide-id")
        rename_parser.add_argument("old", metavar="OLD")
        rename_parser.add_argument("new", metavar="NEW")
        rename_parser.add_argument("--reserved", action="store_true",
                                   help="allow a SlideMage manual or demo slide id")
        rename_args = rename_parser.parse_args(qt_args[1:])
        root = args.project or project.discover()
        if root is None:
            rename_parser.error("No project found; give one with --project.")
        root = root.resolve()
        if not project.is_project(root):
            rename_parser.error(f"{root} has no {project.MARKER}.")
        try:
            mapping = slide_rename.rename_slide_id(project.ProjectContext.at(root), rename_args.old,
                                                  rename_args.new, reserved=rename_args.reserved)
        except (OSError, ValueError) as exc:
            rename_parser.error(str(exc))
        for old, new in mapping.items():
            print(f"{old} -> {new}")
        return

    if args.check_project:
        from . import compat

        root = args.project or project.find_upward(Path.cwd()) or project.load_last_project()
        if root is None:
            print("No project found; give one with --project.", file=sys.stderr)
            sys.exit(2)
        sys.exit(compat.main([str(root)] + (["--fix"] if args.fix else []) + (["--json"] if args.json else [])))

    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    # Qt WebEngine (the Claude Code terminal) needs this before the QApplication exists.
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication([sys.argv[0], *qt_args])  # noqa: F841 -- keep QApplication alive
    diagnostics.install_qt_message_handler()

    if args.project is not None:
        root = args.project.resolve()
        if not project.is_project(root):
            splash.close()
            QMessageBox.critical(
                None, "Not a SlideMage project", f"{root} has no {project.MARKER}."
            )
            sys.exit(2)
    else:
        root = project.discover()
        if root is None:
            splash.close()  # the folder picker would open underneath it
            root = _ask_for_project()
        if root is None:
            sys.exit(1)
    root = _claim_project(root)
    if root is None:
        sys.exit(1)

    from .version import VERSION_NUMBER

    os.environ[project.ENV_VAR] = str(root)   # before the first sheet: its theme reads the project's settings
    if not check_project_format(root, VERSION_NUMBER):
        sys.exit(1)

    project.save_last_project(root)
    logging.getLogger("slidemage.project").info("project opened: %s", root)

    with diagnostics.timed(logging.getLogger("slidemage.startup"), "imports"):
        from .ui.app import main as gui_main

    gui_main(project.ProjectContext.at(root))


if __name__ == "__main__":
    main()
