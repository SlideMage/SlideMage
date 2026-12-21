# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Versions window: what it lists and renders, and the ways back to an earlier text."""
import pytest
from PySide6.QtWidgets import QMessageBox
from test_compare_rendered_gui import FakeRenders
from test_tasks_gui import ctx, fake, pump, wait_until  # noqa: F401 -- fixtures

from slidemage import slide_history
from slidemage.ui.workspace import compare_rendered, versions_dialog
from slidemage.ui.workspace.versions_dialog import NOW, STATE, VERSION


@pytest.fixture
def env(fake, monkeypatch):  # noqa: F811
    env = fake.env
    env.renders = FakeRenders()
    monkeypatch.setattr(env.window.center.preview, "_renders", env.renders)
    monkeypatch.setattr(compare_rendered.preview_pages, "read_document", env.renders.read_pages)
    monkeypatch.setattr(versions_dialog, "RENDER_DELAY_MS", 0)
    env.center = env.window.center
    return env


def edit(env, text):
    env.center.edit_slide_text(env.path, lambda _old: text)
    file = env.center.source.file_for(env.path)
    assert file.write_now(explicit=True)
    return file.text


def opened(env):
    env.center.open_versions(env.path)
    dialog, = [d for d in env.window.findChildren(versions_dialog.VersionsDialog) if not d.closed]
    return dialog


def kinds(dialog):
    items = [dialog.list.item(i).data(0x0100) for i in range(dialog.list.count())]
    return [item.kind if item else "-" for item in items]


def choose(dialog, kind, number=0):
    rows = [i for i, found in enumerate(kinds(dialog)) if found == kind]
    dialog.list.setCurrentRow(rows[number])


def shown(dialog):
    wait_until(lambda: dialog._wanted in dialog._pages or dialog._wanted in dialog._problems)


def test_it_lists_now_versions_and_states_and_renders_the_chosen_one(env):
    before = env.path.read_text(encoding="utf-8")
    now = edit(env, before + "% more\n")
    dialog = opened(env)
    assert kinds(dialog) == [NOW, "-", VERSION, "-", STATE]
    assert not dialog.back_button.isEnabled() and not dialog.compare_button.isEnabled()
    shown(dialog)
    assert env.renders.requests[-1][2] == now
    env.renders.plan(before, pages=3)
    choose(dialog, STATE)
    assert dialog.back_button.isEnabled() and dialog.entry().label.startswith("Until 2")
    shown(dialog)
    assert env.renders.requests[-1][2] == before and dialog._position.text() == "Page 3 of 3"
    dialog.step(-1)
    assert dialog._position.text() == "Page 2 of 3"
    count = len(env.renders.requests)
    choose(dialog, NOW)
    choose(dialog, STATE)
    pump()
    assert len(env.renders.requests) == count                  # rendered once
    env.center.open_versions(dialog_version := next(env.path.parent.glob("abc-EN-Hello-v*.tex")))      # a version's file
    assert dialog_version.is_file() and len([d for d in env.window.findChildren(versions_dialog.VersionsDialog) if not d.closed]) == 1
    dialog.reject()
    pump()


def test_going_back_to_a_state_keeps_the_present_text_and_can_be_undone(env):
    before = env.path.read_text(encoding="utf-8")
    edit(env, before + "% one\n")
    present = edit(env, before + "% two\n")                     # within a minute: no state of its own yet
    dialog = opened(env)
    choose(dialog, STATE)
    dialog.back_button.click()
    text = env.path.read_text(encoding="utf-8")
    assert "% two" not in text and text.rstrip().endswith(before.rstrip().splitlines()[-1])
    states = [s.path.read_text(encoding="utf-8") for s in slide_history.states(env.window.project, env.path)]
    assert states[0] == present
    assert kinds(dialog).count(STATE) == 2 and dialog.entry().kind == NOW
    env.center.source.file_for(env.path).editor.undo()
    assert "% two" in env.center.slide_text(env.path)
    dialog.reject()
    pump()


def test_going_back_to_the_same_text_changes_nothing(env, monkeypatch):
    before = env.path.read_text(encoding="utf-8")
    edit(env, before + "% one\n")
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: told.append(args[2]))
    now = env.path.read_bytes()
    assert not env.center.go_back_to(env.path, env.center.slide_text(env.path))
    assert told == ["The slide has exactly this text now."] and env.path.read_bytes() == now


def test_going_back_to_a_version_is_the_restore_of_the_versions_panel(env, monkeypatch):
    edit(env, env.path.read_text(encoding="utf-8") + "% one\n")
    asked = []
    monkeypatch.setattr(env.center, "revise", lambda action, paths: asked.append((action, paths)) or False)
    dialog = opened(env)
    choose(dialog, VERSION)
    chosen = dialog.entry().path
    dialog.back_button.click()
    assert asked == [("restore", [chosen])] and dialog.entry().path == chosen
    dialog.reject()
    pump()


def test_a_text_that_does_not_compile_says_why(env):
    text = edit(env, env.path.read_text(encoding="utf-8") + "\\broken\n")
    env.renders.plan(text, error="! Undefined control sequence.")
    dialog = opened(env)
    shown(dialog)
    assert "Could not be rendered" in dialog.view.message and "Undefined control sequence" in dialog.view.message
    dialog.reject()
    pump()


def test_compare_shows_the_chosen_text_beside_the_present_one(env, monkeypatch):
    before = env.path.read_text(encoding="utf-8")
    now = edit(env, before + "% one\n")
    dialog = opened(env)
    choose(dialog, STATE)
    seen = []
    monkeypatch.setattr(compare_rendered, "open_compare", lambda *args, names: seen.append((args[2:], names)))
    dialog.compare_button.click()
    assert seen == [((before, now), (dialog.entry().label, "Now"))]
    dialog.reject()
    pump()
