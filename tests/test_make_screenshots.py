# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/manual/make_screenshots.py fits the app: what it uses of the widgets still exists (a run takes minutes and needs
LaTeX, so a rename would otherwise show only when somebody makes new pictures), and it leaves this computer's settings
alone."""
import ast
import importlib.util
import inspect
import textwrap
from pathlib import Path

from slidemage import project
from slidemage.ui.workspace.background_previews import BackgroundPreviews
from slidemage.ui.workspace.center import CenterColumn
from slidemage.ui.workspace.preview_view import PreviewPane
from slidemage.ui.workspace.window import WorkspaceWindow

TOOL = Path(__file__).resolve().parents[1] / "tools" / "manual" / "make_screenshots.py"
SPEC = importlib.util.spec_from_file_location("make_screenshots", TOOL)
shots = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(shots)

CONFIG_DIR = project.config_dir     # the app's own: conftest replaces it while a test runs

# How the tool writes a widget -> its class.
WIDGETS = {"preview": PreviewPane, "window": WorkspaceWindow, "window.center": CenterColumn,
           "window.center.preview": PreviewPane, "window.background": BackgroundPreviews}


def used_names() -> set[tuple[str, str]]:
    """(widget, attribute) for every attribute the tool takes from a widget in WIDGETS."""
    used = set()
    for node in ast.walk(ast.parse(TOOL.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Attribute):
            owner = ast.unparse(node.value).removeprefix("shooter.").removeprefix("self.")
            if owner in WIDGETS:
                used.add((owner, node.attr))
    return used


def has(cls: type, name: str) -> bool:
    """Whether instances of `cls` have `name`: on the class, or assigned to self in one of its methods."""
    if hasattr(cls, name):
        return True
    tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    return any(isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.ctx, ast.Store)
               and ast.unparse(node.value) == "self" for node in ast.walk(tree))


def test_the_widgets_have_what_the_tool_uses():
    used = used_names()
    assert {owner for owner, _ in used} == set(WIDGETS)
    missing = sorted(f"{owner}.{name}" for owner, name in used if not has(WIDGETS[owner], name))
    assert not missing, f"tools/manual/make_screenshots.py uses what is gone: {', '.join(missing)}"


def test_a_removed_name_is_noticed():
    assert not has(PreviewPane, "_image")


def test_the_manual_images_come_from_known_shots():
    """Every crop lies inside its picture."""
    for name, (_shot, crop) in shots.MANUAL_IMAGES.items():
        if crop is not None:
            left, top, right, bottom = crop
            assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1, name


def test_the_run_keeps_away_from_this_computers_settings(tmp_path, monkeypatch):
    for name in ("APPDATA", "HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "own"))
    monkeypatch.setattr(project, "config_dir", CONFIG_DIR)
    shots.isolate_config(tmp_path / "run")
    assert project.config_dir().is_relative_to(tmp_path / "run")
