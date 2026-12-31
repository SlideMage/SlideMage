# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
import atexit
import faulthandler
import importlib.util
import os
import sys
import zipfile
import shutil
import tempfile
import time
from pathlib import Path

from slidemage.project import ProjectContext, _ignore_template_build_output

# A time allowance for slow machines: every wait with a limit (wait_until, wait_for and the test files' own wait
# helpers) multiplies its limit by this. CI sets it (ci.yml); 1 locally. It only lengthens a limit: a wait still
# returns as soon as its condition holds, so a passing test is not slower. `pause` is a fixed delay, not a limit.
TIME_FACTOR = max(1.0, float(os.environ.get("SLIDEMAGE_TEST_TIME_FACTOR") or 1))


_REPO_ROOT = Path(__file__).resolve().parent.parent
_SESSION_DIR = Path(tempfile.mkdtemp(prefix="slidemage-tests-"))
atexit.register(shutil.rmtree, _SESSION_DIR, ignore_errors=True)
EXAMPLE = _SESSION_DIR / "example"
shutil.copytree(_REPO_ROOT / "example", EXAMPLE, ignore=_ignore_template_build_output)
EXAMPLE_PROJECT = ProjectContext.at(EXAMPLE)
# Both .latexmkrc files and preview discovery honor this; no framework copy or
# symlink is needed, including on Windows where symlinks may need privileges.
os.environ["SLIDEMAGE_LATEX"] = str(_REPO_ROOT / "latex")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("SLIDEMAGE_NO_STALL_MONITOR", "1")        # the stall monitor logs from a thread of its own
os.environ.setdefault("SLIDEMAGE_NO_BACKGROUND_PREVIEWS", "1")      # a window under test renders nothing by itself


import pymupdf  # noqa: E402
import pytest  # noqa: E402 -- after the environment setup above
from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

# Qt WebEngine (the Claude Code terminal) needs this before any QApplication exists, as the real app sets it.
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)


@pytest.fixture(scope="session")
def qapp():
    """The application, styled as ui/app.main() styles it (the bundled fonts, the kit's light stylesheet)
    before any widget exists: the stylesheet sizes every button, and unstyled the platform style would --
    Windows gives each text button a minimum width of about 80 px that SlideMage never shows."""
    from PySide6.QtWidgets import QApplication

    from slidemage.ui.kit.fonts import load_fonts
    from slidemage.ui.kit.theme import ThemeManager

    app = QApplication.instance() or QApplication([])
    load_fonts()
    if not _KIT_QSS:
        _KIT_QSS.append(ThemeManager()._build_qss())
    app.setStyleSheet(_KIT_QSS[0])
    return app


_KIT_QSS: list[str] = []       # the light stylesheet every test starts with (qapp)


@pytest.fixture(autouse=True)
def _no_idle_step_renders(monkeypatch):
    """The Preview counts a slide's reveal steps in the background after 1.5 s of idle time; a test that
    counts renders must not be surprised by one. Tests of the step bar set preview_view.PROBE_MS themselves."""
    from slidemage.ui.workspace import preview_view

    monkeypatch.setattr(preview_view, "PROBE_MS", 3_600_000)


@pytest.fixture(autouse=True)
def _no_cloud_credentials(monkeypatch):
    """No test may find a real Anthropic key (environment or keychain), so
    none can reach the network by accident; tests that need a key set one
    explicitly."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from slidemage.plugins import migrate

    monkeypatch.setattr(migrate, "_keyring", lambda: None)


@pytest.fixture(autouse=True)
def _no_scrolling(monkeypatch):
    """Tests change slides faster than anyone scrolls: the Preview would take that as scrolling and hold its checks
    back (preview_view.SCROLLING_MS). The tests of scrolling set it themselves."""
    from slidemage.ui.workspace import preview_view
    monkeypatch.setattr(preview_view, "SCROLLING_MS", 0)


@pytest.fixture(autouse=True)
def _fresh_tool_lookups():
    """The preview remembers where `which` found the TeX tools; a test that patches `which` or PATH starts and leaves it empty."""
    from slidemage import render_evidence

    render_evidence._TOOLS.clear()
    yield
    render_evidence._TOOLS.clear()


@pytest.fixture(autouse=True)
def _isolated_config_dir(monkeypatch, tmp_path):
    """Machine preferences belong to this test, including modules that imported config_dir directly."""
    from slidemage import project, updater

    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("APPDATA", str(config))
    monkeypatch.setattr(project, "config_dir", lambda: config / "slidemage")
    # Follow test-specific overrides of project.config_dir as well.
    monkeypatch.setattr(updater, "config_dir", lambda: project.config_dir())


@pytest.fixture(scope="module")
def _module_config_home(tmp_path_factory):
    return tmp_path_factory.mktemp("tex-config")


@pytest.fixture
def same_tex_configuration(monkeypatch, _isolated_config_dir, _module_config_home):
    """XDG_CONFIG_HOME for every test of a module of real TeX: one empty folder of the module's own.

    latexmk reads an rc file under XDG_CONFIG_HOME, so that path is part of the key of the precompiled preamble and of
    a preview's build folder (preview_build.configuration_key). _isolated_config_dir gives each test a new folder,
    so each test built the format again (about 3 s) and started every view's build from scratch. The machine
    preferences stay the test's own: project.config_dir and APPDATA are left as _isolated_config_dir set them."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(_module_config_home))


@pytest.fixture(autouse=True)
def _diagnostics_reset():
    """A test that runs cli.main() sets up the error log and the exception hooks; the next test starts without."""
    yield
    from slidemage import diagnostics

    diagnostics.reset()


@pytest.fixture(autouse=True)
def _isolated_cache_dir(monkeypatch, tmp_path_factory):
    """The render store's index lives in the user's cache folder; a test gets one of its own."""
    from slidemage import project

    monkeypatch.setattr(project, "cache_dir", lambda path=tmp_path_factory.mktemp("cache"): path)


@pytest.fixture(autouse=True)
def _isolated_temp_dir(monkeypatch, tmp_path_factory):
    """Renders leave their PDF folder (slidemage_preview_*) under the temp directory and sweep
    old ones after every render; a test must neither litter nor sweep the real one."""
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path_factory.mktemp("temp")))


@pytest.fixture(autouse=True)
def _fresh_example_state():
    """Every test starts with what the app keeps inside the example project (settings, prompts,
    project.json) empty, so a test neither changes the example's own state nor depends on it."""
    _remove_tree(EXAMPLE_PROJECT.settings_dir)


def _remove_tree(path: Path, seconds: float = 10) -> None:
    """Delete `path` and make sure it is gone. A plain rmtree(ignore_errors=True) left app_settings.json or
    project.json behind under -n auto (5 times in 3 runs): on Windows a file another thread has open cannot be
    deleted, and an earlier test's thumbnail worker was still reading the example's settings. The next test then
    started from that state, e.g. on Cloud (test_accessibility_gui, test_ai_switch_gui). Retry until the reader has
    let go; a folder that stays is an error, not a silent leak."""
    deadline = time.monotonic() + seconds
    while True:
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        if time.monotonic() > deadline:
            left = sorted(str(p.relative_to(path)) for p in path.rglob("*"))
            raise RuntimeError(f"could not empty {path} before the test: {left}")
        time.sleep(0.05)


@pytest.fixture(autouse=True)
def _english_and_german_by_default(request, monkeypatch):
    """A test project that states no languages is English + German, the project the tests were written for: a real
    project gets its languages when SlideMage opens it (languages.migrate). Tests of what a project without the key
    infers are marked `infer_languages`."""
    from slidemage import languages

    languages._cache.clear()
    if request.node.get_closest_marker("infer_languages") is None:
        monkeypatch.setattr(languages, "infer", lambda ctx, *, reader=None: languages.Languages("en", ("de",)))
    yield
    languages._cache.clear()


@pytest.fixture(autouse=True)
def _fresh_ai_session():
    """Every test starts with no AI mode chosen in this session (it then starts from the project's policy)."""
    from slidemage.ai import ai_profile

    ai_profile._modes.clear()
    from slidemage.ai import routes

    routes.clear()
    yield
    routes.clear()


@pytest.fixture(autouse=True)
def _isolated_layout_settings(monkeypatch, tmp_path_factory):
    """Window layout belongs to this machine; tests must not read or change the user's layout."""
    from slidemage.ui import layout_settings

    store = tmp_path_factory.mktemp("layout") / "layout.json"
    monkeypatch.setattr(layout_settings, "store_path", lambda: store)
    # The spell check is off in tests: on, every slide opened in the Source view would download a dictionary
    # (tests/test_spell_check_gui.py switches it on, with a checker that needs none). The key is
    # spell_check.SPELL_CHECK_KEY, written out so that this does not load Qt for every test.
    layout_settings.set("spell_check", False)


@pytest.fixture(autouse=True)
def _isolated_machine_ai_settings(monkeypatch, tmp_path_factory):
    """The AI settings of this machine (app_settings.MACHINE_KEYS, v8.58.0): tests must not read or change the
    user's own."""
    from slidemage import app_settings

    store = tmp_path_factory.mktemp("machine") / "ai_settings.json"
    monkeypatch.setattr(app_settings, "machine_store_path", lambda: store)


def command_context(deck=None, *, compiling=False, selected=(), decks=()):
    """Stands in for the window as the context of the command registry, for the menus and
    predicates that only read the deck, the selection and whether a compile run is going."""
    from types import SimpleNamespace

    from slidemage.ui.workspace.actions import build_registry

    state = SimpleNamespace(deck=deck, focused_slide=None, selected_or_focused=lambda: tuple(selected),
                            languages=lambda: ("EN", "DE"), language="EN")
    return SimpleNamespace(commands=build_registry(), state=state, compiling=compiling, decks=list(decks),
                           left_column_hidden=False, right_column_hidden=False)


def menu_bar_ids(ctx=None) -> list[str]:
    """Every command id the menu bar can show, submenus included (DECKS is not a command)."""
    from slidemage.ui.workspace.menus import DECKS, Item, Submenu, expand, menu_bar

    if ctx is None:
        ctx = command_context()
    ids = []
    for _title, sections in menu_bar(ctx):
        for _header, entries in sections:
            for entry in expand(ctx, entries):
                if isinstance(entry, Submenu):
                    ids += expand(ctx, entry.ids)
                elif entry != DECKS:
                    ids.append(entry.id if isinstance(entry, Item) else entry)
    return ids


def preview_png(pdf, width=1920):
    """PNG fixture from the same final-page renderer the preview uses."""
    from slidemage.slide_snapshot import prepare_preview_images

    images, _ = prepare_preview_images(pdf, False, (width,))
    return images[0]


_FILLED_MENUS: list = []     # kept, so the actions a test holds on to outlive the expression that built their menu


def filled_menu(ctx, title: str):
    """The menu bar's menu `title` ("Deck"), filled for `ctx` as when it opens."""
    from PySide6.QtWidgets import QMenu

    from slidemage.ui.workspace.menus import fill_menu, menu_bar

    menu = QMenu()
    _FILLED_MENUS.append(menu)
    fill_menu(menu, ctx, {t.replace("&", ""): sections for t, sections in menu_bar(ctx)}[title])
    return menu


def menu_actions(menu) -> dict:
    """A filled menu's actions by name: command ids, "submenu:<title>" for a submenu's row, submenus included."""
    found = {}
    for action in menu.actions():
        sub = action.menu()
        if sub is not None:
            found[sub.objectName()] = action
            found.update(menu_actions(sub))
        elif action.objectName():
            found[action.objectName()] = action
    return found


@pytest.fixture(autouse=True)
def _restore_app_stylesheet():
    """`ThemeManager.apply()` sets the stylesheet of the whole application, and a test that calls it would leave
    it on for every later one: with it, building a window takes several times as long. Put back what was there."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    before = app.styleSheet() if app is not None else ""
    yield
    app = QApplication.instance()
    if app is not None and app.styleSheet() != before:
        app.setStyleSheet(before)


_windows = []


def build_window(monkeypatch, context=EXAMPLE_PROJECT):
    """The main window on the example project (or on `context`). Every window built is freed
    after its test (_free_windows), not whenever the garbage collector gets to
    it: a late teardown of its widget tree crashed the interpreter at exit."""
    from PySide6.QtWidgets import QApplication

    from slidemage.ui.kit.theme import ThemeManager
    from slidemage.ui.workspace.window import WorkspaceWindow

    QApplication.instance() or QApplication([])
    window = WorkspaceWindow(ThemeManager(project=context), context)
    _windows.append(window)
    return window


def _parentless_windows(app):
    return {} if app is None else {id(w): w for w in app.topLevelWidgets() if w.parent() is None}


@pytest.fixture(autouse=True)
def _free_windows():
    """Free the windows a test built (build_window) and every other parentless top-level widget it left behind
    (sheets, menus, panes built on their own). Kept until the session's end, they added up to tens of thousands
    of widgets and about 1 GB per test worker, and the CI runner lost contact with GitHub (2026-12-08)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    before = _parentless_windows(QApplication.instance())
    yield
    app = QApplication.instance()
    left = [w for key, w in _parentless_windows(app).items() if key not in before]
    while _windows:
        left.append(_windows.pop())
    for window in left:
        try:
            window.hide()   # not close(): that asks about unsaved edits
            window.deleteLater()
        except RuntimeError:    # already deleted on the C++ side
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if app is not None and _KIT_QSS and app.styleSheet() != _KIT_QSS[0]:
        app.setStyleSheet(_KIT_QSS[0])    # a test that switched the theme: the next one starts as the app does


# A last-resort watchdog for CI (ci.yml sets SLIDEMAGE_TEST_HANG_LIMIT): a test, or a worker's exit, that runs past
# this many seconds dumps every thread's stack and ends the process. pytest-timeout (--timeout) cannot always do that:
# its signal or thread needs the GIL, and a hang inside Qt can keep it from ever running (two CI jobs hung for six
# hours, 2026-11-30). faulthandler's watchdog is a C thread. xdist then reports the worker as crashed and goes on.
_HANG_LIMIT = float(os.environ.get("SLIDEMAGE_TEST_HANG_LIMIT") or 0)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    if not _HANG_LIMIT:
        return (yield)
    faulthandler.dump_traceback_later(_HANG_LIMIT, exit=True)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()


def pytest_sessionfinish(session):
    """Delete the widgets the tests left behind (dialogs, menus, tabs) while
    their Python wrappers are still alive. Left to the interpreter's exit,
    PySide destroys them in no particular order and the process sometimes
    aborts with "pure virtual method called"."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    if _HANG_LIMIT:
        faulthandler.dump_traceback_later(_HANG_LIMIT, exit=True)    # not canceled: it also covers the exit
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.topLevelWidgets():
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


TEMPLATE = "\\begin{standardframe}{Title}\r\n\t\\begin{itemize}\r\n\t\t\\item\r\n\t\\end{itemize}\r\n\\end{standardframe}\r\n"


def use_new_slide_files(monkeypatch, root):
    """Make `root` the project that new slides (slide_add) are written to: its slides/ folder, a
    slide_ids.csv, and a starter slide. Translation links are not regenerated; the ids of the
    calls are in the returned list."""
    from slidemage import slide_rename

    context = ProjectContext.at(root)
    context.slides_dir.mkdir(exist_ok=True)
    context.slide_ids_csv.write_bytes(b'"id"\r\n')
    template = context.slide_template_path
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_bytes(TEMPLATE.encode("utf-8"))
    relinked = []
    monkeypatch.setattr(slide_rename, "regenerate_translation_links", lambda _ctx: relinked.append(True))
    return relinked


SLIDE_TEXT = (
    "%% Included in decks: test\r\n%%\r\n\r\n% A note on this slide\r\n\\setSlideVersion{1-0-0}\r\n"
    "\\begin{standardframe}{Hello}\r\n\t\\begin{itemize}\r\n\t\t\\item First point\r\n"
    "\t\t\\item Second point\r\n\t\\end{itemize}\r\n\t\\vbox to 0pt{\\vss\\hbox{overlay}}\r\n"
    "\\end{standardframe}\r\n")
DECK_TEXT = (
    "\\documentclass{beamer}\r\n\\deckversion[\\deckversionoverride]\r\n\\begin{document}\r\n"
    "\\section{Intro}\r\n\\slide{abc-EN-Hello}\r\n"
    "\\section{Main}\r\n\\slide{abd-EN-Second}\r\n\\end{document}\r\n")
BIB_TEXT = "@book{old2000,\n\tauthor = {Old, Ann},\n\ttitle = {Older},\n\tyear = {2000},\n}\n"


def make_project(monkeypatch, root):
    """A small throwaway project at `root` (two slides, one with a frozen version, one deck, a
    .bib) that every module looks up its files in, for tests that change files (the real
    example/ must never be written). The text of the slides is SLIDE_TEXT (CRLF, as in real
    projects); returns `root` resolved."""
    root.mkdir(parents=True, exist_ok=True)
    relinked = use_new_slide_files(monkeypatch, root)    # slides/, slide_ids.csv, slide-template.tex
    assert relinked == []
    slides = root / "slides"
    for name, text in (("abc-EN-Hello-current.tex", SLIDE_TEXT), ("abc-EN-Hello-v1-0-0.tex", SLIDE_TEXT),
                       ("abd-EN-Second-current.tex", SLIDE_TEXT.replace("Hello", "Second"))):
        (slides / name).write_bytes(text.encode())
    (root / "decks").mkdir()
    (root / "decks" / "test.tex").write_bytes(DECK_TEXT.encode())
    (root / "SlideMage.bib").write_text(BIB_TEXT, encoding="utf-8", newline="\n")
    (root / ".slidemage").mkdir()
    (root / ".slidemage" / "app_settings.json").write_text('{"anthropic_api_key": "sk-secret"}')
    return root.resolve()


class Resolutions:
    """What resolving a deck has cost since `reset()`: slots resolved (deck_outline.resolve_slots, also inside the
    outline builders), outlines built (build_outline) and scans of the slides folder (TranslationLinks)."""

    slots = outlines = scans = 0

    def reset(self):
        self.slots = self.outlines = self.scans = 0

    def __repr__(self):
        return f"Resolutions(slots={self.slots}, outlines={self.outlines}, scans={self.scans})"


@pytest.fixture
def resolutions(monkeypatch):
    from slidemage import deck_outline, slide_language

    count = Resolutions()

    def counting(module, name, field):
        real = getattr(module, name)

        def wrapper(*args, **kwargs):
            setattr(count, field, getattr(count, field) + 1)
            return real(*args, **kwargs)
        monkeypatch.setattr(module, name, wrapper)

    counting(deck_outline, "resolve_slots", "slots")
    counting(deck_outline, "build_outline", "outlines")

    class CountingLinks(slide_language.TranslationLinks):
        def __init__(self, *args, **kwargs):
            count.scans += 1
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(slide_language, "TranslationLinks", CountingLinks)
    return count


@pytest.fixture
def root(tmp_path, monkeypatch):
    """The shared throwaway project for agent tools, MCP and the Claude hook."""
    return make_project(monkeypatch, tmp_path / "project")


@pytest.fixture
def ctx(tmp_path):
    """The project that tests build their files in directly under tmp_path."""
    return ProjectContext.at(tmp_path)


@pytest.fixture
def server():
    """A local provider API; streaming tests override its content type."""
    from fake_http import Server

    srv = Server()
    yield srv
    srv.close()


def pause(milliseconds):
    """Wait a fixed time while Qt events and background threads keep running.

    Use this instead of QTest.qWait(): qWait holds the GIL while it waits, so a worker thread the test waits for
    gets it only between two waits and can take seconds under load (the cause of several load-flaky tests).
    """
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + milliseconds / 1000
    while True:
        QApplication.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


def wait_until(condition, seconds=5.0):
    """Wait for background work while keeping Qt signals and events moving."""
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + seconds * TIME_FACTOR
    while not condition():
        QApplication.processEvents()
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)
    QApplication.processEvents()


def write_test_file(path: Path, text: str | bytes, *, newline: str | None = "") -> Path:
    """Create a fixture file and its parents, preserving bytes and the requested newlines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8", newline=newline)
    return path


@pytest.fixture
def fake_routes(_fresh_ai_session):
    """Register isolated local and cloud route doubles; modify them per test as needed."""
    from types import SimpleNamespace

    from fake_routes import FakeRoute
    from slidemage.ai import routes

    local = FakeRoute(is_local=True, id="fake_local")
    cloud = FakeRoute(id="fake_cloud")
    routes.register(local)
    routes.register(cloud)
    return SimpleNamespace(local=local, cloud=cloud)


# -- helpers shared by several test files --------------------------------------


def answer(monkeypatch, yes):
    asked = []

    def question(parent, title, text, *a, **k):
        asked.append(text)
        return QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    return asked


def sample_pdf(path: Path, pages: int = 3) -> Path:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=160, height=90)
    doc.save(path)
    doc.close()
    return path


def wait_for(qapp, condition, tries=300):
    for _ in range(int(tries * TIME_FACTOR)):
        qapp.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


def load_tool(name: str):
    path = _REPO_ROOT / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module          # a dataclass looks its module up
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


def pages_text(pdf):
    with pymupdf.open(pdf) as doc:
        return [page.get_text().replace("\n", " ") for page in doc]


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


def zip_members(path):
    """name -> content with line endings normalized to LF (the checkout's eol setting must not matter)."""
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        return {i.filename: zf.read(i).replace(b"\r\n", b"\n") for i in infos}, [i.filename for i in infos]


def focus_on(window, widget):
    window.activateWindow()
    QApplication.processEvents()
    widget.setFocus(Qt.FocusReason.TabFocusReason)
    assert QApplication.focusWidget() is widget
    return widget


@pytest.fixture
def project_dir(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return root
