# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""A plugin's preview tool (Host.add_preview_tool): its button above the Preview's page, its widget over the page
while it is on, what it is told about the page (PreviewPage), and Esc."""
from __future__ import annotations

import gc
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt
from PySide6.QtTest import QTest
from shiboken6 import isValid

from conftest import pause, qapp as qapp
from slidemage import background_renders, preview_target
from slidemage.plugin_api import PageWord, PreviewPage
from slidemage.plugins import loader, session
from slidemage.plugins.manifest import read_manifest
from slidemage.plugins.registry import Registrar
from slidemage.project import ProjectContext
from slidemage.ui import app as app_module
from slidemage.ui.kit.theme import ThemeManager
from slidemage.ui.workspace import preview_tools, preview_view
from slidemage.ui.workspace.preview_view import ShownPage
from slidemage.ui.workspace.state import WorkspaceState

PLUGIN_TOML = """\
id = "drawtool"
name = "Draw fixture"
version = "0.1.0"
api_version = 1
requires_slidemage = ">=0.8.0"
summary = "Fixture plugin with a preview tool."
author = "Test"
homepage = "https://example.org/drawtool"
license = "GPL-3.0-or-later"
needs = []
network = []
"""

PLUGIN_CODE = '''\
"""Fixture: a preview tool whose widget records what it is told."""
from PySide6.QtWidgets import QWidget

STATE = {"pages": [], "contexts": [], "widgets": []}


def activate(host):
    def build(context):
        STATE["contexts"].append(context)
        context.on_page_changed(STATE["pages"].append)
        widget = QWidget()
        widget.setFocusPolicy(widget.focusPolicy().StrongFocus)
        STATE["widgets"].append(widget)
        return widget

    host.add_preview_tool("draw", "Draw on the slide", "draw", build)
'''

KEY = ("drawtool", "draw")


def wait_for(done, timeout=10.0):
    import time
    deadline = time.monotonic() + timeout
    while not done() and time.monotonic() < deadline:
        pause(10)
    assert done()


@pytest.fixture
def tool(qapp, tmp_path, monkeypatch, request):
    ctx = ProjectContext.at(tmp_path)
    folder = tmp_path / "plugins" / "drawtool"
    (folder / "drawtool").mkdir(parents=True)
    (folder / "plugin.toml").write_text(PLUGIN_TOML, encoding="utf-8")
    (folder / "drawtool" / "__init__.py").write_text(PLUGIN_CODE, encoding="utf-8")
    monkeypatch.setattr(loader.project, "config_dir", lambda: tmp_path / "config")
    monkeypatch.setenv(loader.PATH_ENV, str(folder))

    def reset_plugins():
        session.set_loaded([])
        sys.modules.pop("drawtool", None)

    request.addfinalizer(reset_plugins)
    app_module.load_plugins(ctx)
    launched = []
    monkeypatch.setattr(preview_view, "Thread",
                        lambda **kw: SimpleNamespace(start=lambda: launched.append(kw["args"])))
    app = SimpleNamespace(theme=ThemeManager(), log=lambda *_: None, project=ctx)
    buffer = ["BODY"]
    view = preview_view.PreviewPane(app, WorkspaceState(ctx), lambda: buffer[0])
    view.resize(900, 700)
    view.show()
    path = tmp_path / "slides" / "abc-EN-One-current.tex"
    path.parent.mkdir()
    path.write_text("BODY")
    target = preview_target.for_path(ctx, path)
    view.show_slide(target, None, "One", "")
    view.launched, view.buffer = launched, buffer
    yield view, path, sys.modules["drawtool"].STATE
    view._dispose()
    view.model.pixmaps.clear()
    view.model.adhoc.value = None
    view._page.pixmap = None
    if isValid(view):
        view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


def render(view, tmp_path, monkeypatch):
    folder = tmp_path / ".temp"
    folder.mkdir(exist_ok=True)
    pdf = folder / "slide.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=320, height=180).insert_text((30, 30), "hello")
        doc.save(pdf)
    pdf.with_suffix(".inputs.json").write_text("[]")
    monkeypatch.setattr(preview_target, "render_text", lambda *a, **kw: pdf)
    monkeypatch.setattr(background_renders, "RENDER_OTHER_VIEWS", False)
    view._renders.renderer(view.preview_target().context).gate.force()
    view.render_after_save()
    pause(20)
    view._run(*view.launched[-1])
    assert view._last_request.done.wait(10)


def test_the_tool_lies_over_the_page_and_is_told_about_it(tool, tmp_path, monkeypatch):
    view, path, state = tool
    button = view.tools.buttons[KEY]
    assert not view.tools.isHidden() and button.toolTip() == "Draw on the slide"

    button.click()
    widget, context = state["widgets"][-1], state["contexts"][-1]
    page_view = view.page_view
    assert widget.parent() is page_view and widget.geometry() == page_view.rect() and widget.isVisible()
    assert not page_view._zoom_enabled      # holding the mouse button is the tool's, not the page's zoom
    assert view._measure_pages and view._renders.measure_pages
    rect = page_view.page_rect()
    assert context.page_rect() == (rect.x(), rect.y(), rect.width(), rect.height())
    assert context.page() is None       # nothing rendered yet

    render(view, tmp_path, monkeypatch)
    wait_for(lambda: state["pages"] and state["pages"][-1] is not None)
    page = state["pages"][-1]
    assert page == context.page()
    assert (page.slide, page.editable, page.reason, page.size_pt, page.step) == (path, True, "", (320.0, 180.0), None)
    assert page.rendered_text.endswith("BODY")
    # The page's words came with its size; "hello" is not in the slide's text, so it has no place there.
    assert [(w.text, w.source) for w in page.words] == [("hello", None)]
    assert page.images == ()
    x0, y0, x1, y1 = page.words[0].box
    assert context.word_at((x0 + x1) / 2, (y0 + y1) / 2) == page.words[0] and context.word_at(1, 1) is None

    told = len(state["pages"])
    view.resize(view.size() + QSize(120, 0))
    pause(50)
    assert widget.geometry() == page_view.rect() and len(state["pages"]) > told

    QTest.keyClick(widget, Qt.Key.Key_Escape)
    pause(20)
    assert view.tools.active is None and not view._measure_pages and context.page() is None
    told = len(state["pages"])
    view.resize(view.size() - QSize(120, 0))
    pause(50)
    assert len(state["pages"]) == told      # its callbacks ended with it


def test_the_button_turns_it_off_and_close_too(tool):
    view, _, state = tool
    button = view.tools.buttons[KEY]
    button.click()
    assert view.tools.active == KEY
    button.click()
    assert view.tools.active is None and not view._measure_pages
    button.click()
    state["contexts"][-1].close()
    assert view.tools.active is None


def test_render_asks_the_pane_for_a_render_while_the_tool_is_on(tool, monkeypatch):
    view, _, state = tool
    asked = []
    monkeypatch.setattr(view, "render_after_save", lambda: asked.append(True))
    view.tools.buttons[KEY].click()
    context = state["contexts"][-1]
    context.render()
    assert asked == [True]
    context.close()
    context.render()                        # a closed tool's context does nothing
    assert asked == [True]


def fake_pane(tmp_path, source: Path, *, partner=False, needs_context=(), size=None, pdf=None, count=1, index=0):
    ctx = ProjectContext.at(tmp_path)
    ctx.slides_dir.mkdir(exist_ok=True)
    shown = ShownPage(source, "instructor", "EN", index, count, "TEXT", pdf, size)
    target = SimpleNamespace(context=ctx, needs_context=needs_context)
    return SimpleNamespace(shown_page=lambda: shown, preview_target=lambda: target, shows_partner=lambda: partner)


def test_the_page_says_when_it_cannot_be_drawn_on(tmp_path):
    slides = tmp_path / "slides"
    live, frozen = slides / "abc-EN-One-current.tex", slides / "abc-EN-One-v1-0-0.tex"
    pane = fake_pane(tmp_path, live, size=(320.0, 180.0), count=3, index=1)
    views = []
    page = preview_tools.page_of(pane, {}, lambda view: views.append(view) or {"c_text": "#1e1e1e"})
    assert page == PreviewPage(live, True, "", (320.0, 180.0), "TEXT", 2, {"c_text": "#1e1e1e"}, 3)
    assert views == ["instructor"]                       # the colors of the view the page was rendered as
    assert preview_tools.page_of(pane, {}).colors == {}  # a pane whose colors cannot be read: none, no error
    assert preview_tools.page_of(fake_pane(tmp_path, frozen), {}).reason == preview_tools.PINNED
    assert preview_tools.page_of(fake_pane(tmp_path, live, partner=True), {}).reason == preview_tools.PARTNER
    deck_page = preview_tools.page_of(fake_pane(tmp_path, live, needs_context=("contents",)), {})
    assert not deck_page.editable and deck_page.reason == preview_tools.DECK_PAGE
    notes = fake_pane(tmp_path, live)
    notes.shown_page = lambda: ShownPage(live, "presenter", "EN", 0, 1, "TEXT", None, None)
    assert preview_tools.page_of(notes, {}).reason == preview_tools.NOTES_PAGE
    # Not measured: SlideMage's page size; a stored PDF measured since: its size.
    assert preview_tools.page_of(fake_pane(tmp_path, live), {}).size_pt == preview_tools.DEFAULT_SIZE_PT
    pdf = tmp_path / "slide.pdf"
    measured = {pdf: [((100.0, 50.0), ((1.0, 2.0, 3.0, 4.0, "TEXT"),), ())]}
    page = preview_tools.page_of(fake_pane(tmp_path, live, pdf=pdf), measured)
    assert page.size_pt == (100.0, 50.0)
    assert page.words == (PageWord("TEXT", (1.0, 2.0, 3.0, 4.0), (0, 4)),)    # matched with the text, "TEXT"
    assert preview_tools.page_of(fake_pane(tmp_path, live), {}).words is None    # not read yet


def test_the_page_s_images_are_known_once_the_files_they_name_were_read(tool, tmp_path):
    """The images come with the page; which command placed each needs the files' sizes, read by a worker."""
    view, _, _ = tool
    (tmp_path / "media").mkdir()
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 30, 20), False)
    pixmap.clear_with(120)
    pixmap.save(tmp_path / "media" / "a.png")
    raw, text = ((1.0, 2.0, 31.0, 22.0, 30.0, 20.0),), "\\includegraphics{media/a.png}"
    assert view.tools._place(raw, text, tmp_path) is None
    wait_for(lambda: view.tools._media)
    image, = view.tools._place(raw, text, tmp_path)
    assert (image.path, image.box, image.source) == ("media/a.png", (1.0, 2.0, 31.0, 22.0), (0, len(text)))
    assert view.tools._place(raw, None, tmp_path)[0].source is None     # a page whose text is not known


def test_the_page_colors_follow_the_deck_s_theme():
    """A deck on another theme gets that theme's colors (the highlight of the grayscale template, not SlideMage's
    blue), as the Source view's Color menu shows them."""
    from conftest import EXAMPLE_PROJECT
    from slidemage import theme_colors

    gray = theme_colors.deck_swatches(EXAMPLE_PROJECT, "\\input{SlideMage_template_grayscale}\n", "instructor")
    assert gray["c_primary_highlight"] == "#555555" and next(iter(gray)) == "c_text"   # roles first
    default = theme_colors.deck_swatches(EXAMPLE_PROJECT, None, None)
    assert default["c_primary_highlight"] != gray["c_primary_highlight"]


def test_a_plugin_installed_while_slidemage_runs_gets_its_button_at_once(tool, tmp_path, monkeypatch):
    """app.start_installed_plugin loads a plugin that was not there at start; the preview's tool row and the
    session's listeners follow (no restart). One that was there at start waits for the restart."""
    view, _, _ = tool
    folder = tmp_path / "plugins" / "secondtool"
    (folder / "secondtool").mkdir(parents=True)
    (folder / "plugin.toml").write_text(PLUGIN_TOML.replace('"drawtool"', '"secondtool"'), encoding="utf-8")
    (folder / "secondtool" / "__init__.py").write_text(PLUGIN_CODE.replace('"draw", "Draw on the slide"',
                                                                           '"mark", "Mark the slide"'),
                                                       encoding="utf-8")
    monkeypatch.setenv(loader.PATH_ENV, f"{tmp_path / 'plugins' / 'drawtool'}{os.pathsep}{folder}")
    monkeypatch.setattr(sys, "modules", {**sys.modules})          # secondtool's module goes with the test
    told = []
    stop = session.on_change(lambda: told.append(len(session.active())))
    try:
        ctx = view.app.project
        assert app_module.start_installed_plugin(ctx, "drawtool") is None          # there at start: a restart
        plugin = app_module.start_installed_plugin(ctx, "secondtool")
        assert plugin is not None and plugin.state == "loaded" and told == [2]
        assert list(view.tools.buttons) == [KEY, ("secondtool", "mark")]
        assert view.tools.buttons[("secondtool", "mark")].toolTip() == "Mark the slide"
        assert app_module.parts_after_restart(plugin) == []
    finally:
        stop()


def test_a_tool_key_is_registered_once():
    registrar = Registrar(read_manifest(Path(__file__).parent / "fixtures" / "plugins" / "hello"))
    with registrar.activation():
        registrar.add_preview_tool("draw", "Draw", "draw", lambda context: None)
        with pytest.raises(ValueError):
            registrar.add_preview_tool("draw", "Again", "draw", lambda context: None)
    with pytest.raises(RuntimeError):
        registrar.add_preview_tool("other", "Late", "draw", lambda context: None)
