# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The right column: the panel picker and the eight panels (Used in decks, Slide versions, Visibility,
Citations, Language, Image descriptions, Transcript entry, Speaker notes)."""
from __future__ import annotations

import weakref
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QToolButton, QWidget

from conftest import build_window, make_project, wait_until, pause
from slidemage import app_settings, deck_scan, languages, slide_templates
from slidemage.fileio import read_text_exact as read
from slidemage.slide_source import read_slide_source
from slidemage.ui import plugin_ui
from slidemage.ui.kit.theme import ThemeManager
from slidemage.ui.kit.widgets import SegmentedControl, Toast
from slidemage.ui.workspace import slide_list as slide_list_module
from slidemage.ui.workspace.panels import PANELS
from slidemage.project import ProjectContext
from slidemage.ui.workspace.panels.base import Row
from slidemage.ui.workspace.panels.used import UsedInDecks
from slidemage.ui.workspace.preview_view import PreviewPane
from slidemage.ui.workspace.side_panels import PANEL_MIN_HEIGHT, SETTING, SidePanels
from slidemage.ui.workspace.panels.base import PanelActions
from slidemage.ui.workspace.slide_list import SlideList
from slidemage.ui.workspace.state import WorkspaceState


HEAD = "\\documentclass{beamer}\n\\deckversion[\\deckversionoverride]\n\\begin{document}\n"
FRAME = "\\begin{standardframe}{Demo}\nText\n\\end{standardframe}\n"


class FakeCenter:
    """What the panels ask of the center column: versions, the Source view's buffers and its Save."""

    def __init__(self):
        self.path = None
        self.restored, self.frozen, self.saved, self.references = [], [], [], []
        self.buffers: dict = {}
        self.unsaved: set = set()
        self.source = SimpleNamespace(save=lambda: self.saved.append(True) or True, add_reference=self.references.append,
                                      selection=lambda: None)     # the assistant header's poll asks it

    def slide_text(self, path):
        return self.buffers[path] if path in self.buffers else read_slide_source(path)[0]

    def is_dirty(self, path):
        return path in self.unsaved

    def edit_slide_text(self, path, change, show=False):
        self.shown_for_edit = show
        self.buffers[path] = change(self.slide_text(path))
        return True

    def restore_version(self, path):
        self.restored.append(path)

    def freeze_version(self, id_slug, level):
        self.frozen.append((id_slug, level))


class FakeWindow:
    project = property(lambda self: self.state.project)
    """What the panels need of the window: the slide list's edits, the rescan after one, the editor."""

    def __init__(self, state):
        self.state = state
        self.decks = deck_scan.scan_decks(state.project)     # kept current by the window's reload_decks
        self.theme = ThemeManager()
        self.slide_list = None
        self.panels = None
        self.center = FakeCenter()
        self.opened = []
        self.translated = []
        self.logged = []
        self.busy = None
        self.actions = PanelActions(
            slide_text=self.center.slide_text, is_dirty=self.center.is_dirty,
            edit_slide_text=self.center.edit_slide_text, save_source=self.center.source.save,
            restore_version=self.center.restore_version, freeze_version=self.center.freeze_version,
            edit_deck=lambda *a, **k: self.slide_list.edit(*a, **k),
            add_slide=lambda *a, **k: self.slide_list.add_slide(*a, **k), translate=lambda language=None: self.translated.append(language),
            add_reference=self.center.source.add_reference)

    def acquire_route_task(self, route_id, label):
        from slidemage.plugins.host import _RouteTaskLease
        self.busy = label
        return _RouteTaskLease(lambda: setattr(self, "busy", None))

    def refresh_open_deck_editors(self):
        self.refreshed = getattr(self, "refreshed", 0) + 1

    def after_deck_edit(self, path, summary, previous_text=None):
        self.state.set_deck(next(d for d in deck_scan.scan_decks(self.state.project) if d.path == path))
        self.slide_list.rebuild()
        self.slide_list.deck_edited(path, summary, previous_text)
        self.panels.refresh()

    def open_slide_editor(self, path, **kwargs):
        self.opened.append((path, kwargs) if kwargs else path)

    def log(self, line):
        self.logged.append(line)

    def open_add_slide_dialog(self, deck, insert_at, indent, **start):
        self.started = getattr(self, "started", []) + [start]


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Two decks and a few slides in a throwaway project; `open_deck(name)` opens one."""
    decks, slides = tmp_path / "decks", tmp_path / "slides"
    (decks / "archive").mkdir(parents=True)
    slides.mkdir()
    for name in ("abc-EN-Demo", "xyz-EN-Other"):
        (slides / f"{name}-current.tex").write_text(FRAME, encoding="utf-8")
    for deck, body in {
        "course": "\\slide{xyz-EN-Other}\n\\slide{abc-EN-Demo}\n\\slidestep{abc-EN-Demo}[instructor]{2}\n",
        "talk": "\\conditionalslide[instructor,during-course]{abc-EN-Demo}\n\\slideversion{abc-EN-Demo}{1-0-0}\n",
    }.items():
        (decks / f"{deck}.tex").write_text(HEAD + body + "\\end{document}\n", encoding="utf-8", newline="")
    (slides / "abc-EN-Demo-v1-0-0.tex").write_text(FRAME, encoding="utf-8")
    monkeypatch.setattr(slide_list_module.QMessageBox, "critical", lambda *args: project.errors.append(args[2]))
    project.errors = []
    project.decks = decks
    return project


@pytest.fixture
def column(project, qapp, ctx, fake_routes, monkeypatch):
    """The right column over the "course" deck, with the slide list that applies its edits."""
    state = WorkspaceState(ctx)
    window = FakeWindow(state)
    monkeypatch.setattr(plugin_ui.HOST_UI, "_window", weakref.ref(window))     # the assistant's terminal asks it for the theme
    holder = QWidget()
    window.slide_list = SlideList(window, state, ThemeManager(), Toast(holder))
    window.panels = SidePanels(window, state, window.actions)
    window.panels._defer = window.panels.refresh     # these tests are about what a panel shows; `debounced` undoes this
    state.set_deck(next(d for d in deck_scan.scan_decks(ctx) if d.name == "course"))
    yield window.panels, state, window
    # The panels hold a real assistant header whose timers poll this fake center: they must not outlive the test
    # (they fired in later tests of the same worker on CI, 2026-11-30).
    window.panels.close()
    window.panels.deleteLater()
    holder.deleteLater()
    window.slide_list.deleteLater()
    window.panels.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def texts(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def test_de_panels_use_german_content_but_visibility_uses_the_original_call(column, project):
    panels, state, window = column
    slides = project.decks.parent / "slides"
    english = slides / "abc-EN-Demo-current.tex"
    german = slides / "ddd-DE-Beispiel-current.tex"
    english.write_text("%% DE translation: ddd-DE-Beispiel\n" + FRAME)
    german.write_text("%% Translation of: abc-EN-Demo\n" + FRAME.replace("Demo", "Beispiel"))
    state.set_focused_slide("abc")
    panels.set_panel("notes")
    notes = panels.panels["notes"]
    notes._new.setPlainText("English pending note")
    state.set_language("DE")
    assert "English pending note" in window.center.buffers[english]
    assert german not in window.center.buffers
    assert notes.id_slug() == "ddd-DE-Beispiel" and notes.slide_path() == german
    notes._new.setPlainText("German pending note")
    notes.flush()
    assert "German pending note" in window.center.buffers[german]
    panels.set_panel("language")
    assert panels.panels["language"].id_slug() == "ddd-DE-Beispiel"
    assert "A translation of abc-EN-Demo." in texts(panels.panels["language"])
    visibility = panels.panels["visibility"]
    assert [call.id for _, call in visibility.deck_calls()] == ["abc", "abc"]
    visibility._set(visibility.deck_calls()[0][1], "after-course", False)
    assert "\\conditionalslide[instructor,during-course]{abc-EN-Demo}" in state.deck.text
    assert not project.errors


def rows(panel):
    return panel.findChildren(Row)


# -- the host ---------------------------------------------------------------------------------

def card_heights(panels):
    return panels.card.height(), panels.assistant.height()


def test_a_short_column_gives_way_in_the_side_panels_first(column, qapp):
    panels, state, _window = column
    state.set_focused_slide("abc")
    panels.resize(360, 540)
    panels.show()
    qapp.processEvents()
    top, bottom = card_heights(panels)
    assert top >= PANEL_MIN_HEIGHT and bottom == pytest.approx(panels.assistant.minimumHeight(), abs=2) == pytest.approx(380, abs=2)
    assert panels.picker.isVisible() and panels.card.rect().contains(panels.picker.geometry())
    chat = panels.assistant.chat
    for control in (chat.composer, chat.mode_picker, chat.send_button):
        assert control.isVisible() and chat.rect().contains(control.geometry())


def test_focus_assistant_hides_the_side_panels_and_brings_them_back(column, qapp):
    panels, _state, _window = column
    panels.resize(360, 800)
    panels.show()
    qapp.processEvents()
    header = panels.assistant.header
    assert panels.card.isVisible() and header.focus_button.text() == "open_in_full"
    header.focus_button.click()
    qapp.processEvents()
    assert not panels.card.isVisible() and header.focus_button.text() == "close_fullscreen"
    assert panels.assistant.height() == 800
    header.focus_button.click()
    qapp.processEvents()
    assert panels.card.isVisible() and header.focus_button.text() == "open_in_full"


def test_the_picker_lists_the_panels_and_the_chosen_one_is_remembered(ctx, column):
    panels, state, window = column
    assert [p.key for p in PANELS] == list(panels.panels)
    assert panels.picker.text() == "Used in decks"
    panels._open_menu()
    menu = next(m for m in QApplication.topLevelWidgets() if type(m).__name__ == "PopoverMenu" and m.isVisible())
    assert [e[2] for e in menu._entries if e[0] == "item"] == [
        "Used in decks", "Slide versions", "Visibility", "Citations", "Language", "Image descriptions",
        "Transcript entry", "Speaker notes"]
    menu.triggered.emit("visibility")
    menu.close()
    assert panels.picker.text() == "Visibility" and app_settings.get(ctx, SETTING) == "visibility"
    again = SidePanels(window, state, window.actions)
    assert again.current == "visibility"
    assert [key for key, p in again.panels.items() if not p.isHidden()] == ["visibility"]
    app_settings.set(ctx, SETTING, "gone")
    assert SidePanels(window, state, window.actions).current == "used"        # an unknown value falls back to the first
    again.deleteLater()


# -- Used in decks -------------------------------------------------------------------------------

def test_used_in_decks_lists_every_call_with_how_and_where(column, project):
    panels, state, _window = column
    assert texts(panels.panels["used"]) == ["Select a slide in the list."]
    state.set_focused_slide("abc")
    lines = texts(panels.panels["used"])
    assert lines[:6] == [
        "course", "\\slide, follows the current version · slide 2 of 3",
        "course", "\\slidestep, steps 2 · slide 3 of 3 · hidden in During course, After course",
        "talk", "\\conditionalslide, always the current version · slide 1 of 2 · hidden in After course"]
    assert "talk" in lines and "\\slideversion, frozen v1.0.0 · slide 2 of 2" in lines
    (project.decks.parent / "slides" / "new-EN-Fresh-current.tex").write_text(FRAME, encoding="utf-8")
    state.set_focused_slide("new")
    assert "No deck calls this slide." in texts(panels.panels["used"])
    state.set_focused_slide(None)
    assert texts(panels.panels["used"]) == ["Select a slide in the list."]


# -- Visibility ----------------------------------------------------------------------------------

def cells(panel):
    return [b for b in panel.findChildren(QPushButton) if b.objectName() == "kitMatrixCell"]


def test_a_cell_writes_the_deck_and_the_list_follows_and_hiding_from_every_view_is_refused(column, project):
    panels, state, window = column
    panels.set_panel("visibility")
    state.set_focused_slide("abc")
    assert [b.isChecked() for b in cells(panels.panels["visibility"])] == [True] * 3 + [True, False, False]   # \\slide, then \\slidestep [instructor]
    assert panels.suffix.text() == "Instructor highlighted"
    before = read(project.decks / "course.tex")
    cells(panels.panels["visibility"])[3].click()              # \\slidestep [instructor] -> hidden from all: refused
    assert "at least one view" in project.errors[-1] and read(project.decks / "course.tex") == before
    assert cells(panels.panels["visibility"])[3].isChecked()   # the cell snaps back
    cells(panels.panels["visibility"])[2].click()             # \\slide: hide in After course
    assert "\\conditionalslide[instructor,during-course]{abc-EN-Demo}" in read(project.decks / "course.tex")
    assert [b.isChecked() for b in cells(panels.panels["visibility"])][:3] == [True, True, False]
    state.set_view("after-course")                             # the slide list shows it hidden in that view
    assert window.slide_list.tree.data_of(window.slide_list.tree.currentItem()).hidden
    cells(panels.panels["visibility"])[4].click()              # \\slidestep [instructor]: also show it to During
    assert "\\slidestep{abc-EN-Demo}[instructor,during-course]{2}" in read(project.decks / "course.tex")
    assert window.slide_list.toast.isHidden() is False         # an edit like any other: with Undo


def test_a_pinned_call_cannot_be_changed_and_a_panel_says_when_the_open_deck_does_not_use_the_slide(ctx, column):
    panels, state, _window = column
    state.set_deck(next(d for d in deck_scan.scan_decks(ctx) if d.name == "talk"))
    panels.set_panel("visibility")
    state.set_focused_slide("abc")
    cells_of = cells(panels.panels["visibility"])
    assert [b.isEnabled() for b in cells_of] == [True] * 3 + [False] * 3
    for key in ("visibility", "versions"):
        panels.set_panel(key)
        state.set_focused_slide("xyz")
        assert "talk does not call this slide." in texts(panels.panels[key])


# -- Slide versions ------------------------------------------------------------------------------

def buttons(widget, text):
    return [b for b in widget.findChildren(QPushButton) if b.text() == text]


def test_the_versions_panel_lists_versions_opens_restores_pins_and_freezes(column, project, monkeypatch):
    panels, state, window = column
    panels.set_panel("versions")
    state.set_focused_slide("abc")
    panel = panels.panels["versions"]
    lines = texts(panel)
    assert lines[:3] == ["untracked", "current, the live text · used by course, talk", "v1.0.0"]
    assert lines[3].startswith("frozen ") and lines[3].endswith("used by talk")
    assert panel.meta() == "1 frozen"
    assert len(buttons(panel, "Open")) == 2 and len(buttons(panel, "Make current")) == 1
    buttons(panel, "Open")[1].click()
    buttons(panel, "Make current")[0].click()
    slides = project.decks.parent / "slides"
    assert window.opened == [(slides / "abc-EN-Demo-v1-0-0.tex", {"tab": True})]     # a tab of its own (D10)
    assert window.center.restored == [slides / "abc-EN-Demo-v1-0-0.tex"]
    assert buttons(panel, "current ▾")
    panel._set_pin("abc-EN-Demo", "1-0-0")                  # the open deck's calls move to the frozen version
    deck = read(project.decks / "course.tex")
    assert "\\slideversion{abc-EN-Demo}{1-0-0}" in deck
    assert "\\slidestep{abc-EN-Demo}[instructor]{2}" in deck       # a call with no pinned form stays
    assert buttons(panel, "v1.0.0 ▾")
    panel._set_pin("abc-EN-Demo", None)
    assert "\\slide{abc-EN-Demo}" in read(project.decks / "course.tex")
    assert "slideversion" not in read(project.decks / "course.tex")
    current = state.project.slides_dir / "abc-EN-Demo-current.tex"        # changed since v1.0.0: freezing asks the center
    current.write_text(current.read_text(encoding="utf-8") + "% changed\n", encoding="utf-8")
    panels.refresh()
    assert buttons(panel, "Update version to v1.1.0")
    panel.findChildren(SegmentedControl)[0]._buttons["patch"].click()
    buttons(panel, "Update version to v1.0.1")[0].click()
    assert window.center.frozen == [(current, "patch")]
    told = []                                                          # a frozen version that vanished is reported and dropped
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: told.append(args[2]))
    open_frozen = buttons(panel, "Open")[1]
    (project.decks.parent / "slides" / "abc-EN-Demo-v1-0-0.tex").unlink()
    open_frozen.click()
    assert told and "no longer exists" in told[0] and len(window.opened) == 1
    assert len(buttons(panels.panels["versions"], "Open")) == 1


# -- the panels about one slide's content ------------------------------------------------------------------

CITED = ("\\begin{standardframe}{Cited}\n\t\\footnote{\\fullcite{smith2020}} \\textcite{ghost1999}\n"
         "\t\\includegraphics{media/pic.png}\n\t\\note{First note}\n\t\\note<2>{Second note}\n\\end{standardframe}\n")


@pytest.fixture
def paths(tmp_path):
    return SimpleNamespace(path=tmp_path / "slides" / "cit-EN-Cited-current.tex", bib=tmp_path / "SlideMage.bib")


@pytest.fixture
def content(project, column, paths, tmp_path, monkeypatch):
    """The slide `cit` (citations, an image, two notes), a SlideMage.bib and an alt-text store of its own."""

    panels, state, window = column
    paths.path.write_text(CITED, encoding="utf-8")
    bib = paths.bib
    bib.write_text("@article{smith2020,\n\tauthor = {Smith, Jane},\n\ttitle = {Findings},\n\tyear = {2020},\n"
                   "\tjournaltitle = {Journal},\n}\n", encoding="utf-8")
    state.set_focused_slide("cit")
    return panels, state, window


def shown(panels, key):
    panels.set_panel(key)
    return panels.panels[key]


def test_citations_resolve_the_keys_and_mark_the_missing_ones(content, paths):
    panels, _state, window = content
    panel = shown(panels, "citations")
    lines = texts(panel)
    assert lines[:2] == ["smith2020", "Smith (2020), “Findings”, Journal"]
    assert lines[2:4] == ["ghost1999", "Not in SlideMage.bib"]
    assert panel.meta() == "2"
    next(r for r in rows(panel) if r.findChildren(QLabel)[0].text() == "smith2020").clicked.emit()
    assert window.opened[-1] == (paths.bib, {"line": 1})
    buttons(panel, "Add to .bib…")[0].click()
    assert window.center.references == ["ghost1999"]
    window.center.buffers[paths.path] = "\\begin{standardframe}{T}\n\\end{standardframe}\n"
    panels.refresh()
    assert "No citations on this slide." in texts(panel)


def test_language_shows_the_translation_whether_it_is_outdated_and_opens_it(ctx, content, tmp_path):
    from slidemage import slide_source

    panels, state, window = content
    slides = tmp_path / "slides"
    (slides / "cit-EN-Cited-current.tex").write_text("%% DE translation: ciu-DE-Zitiert\n" + CITED, encoding="utf-8")
    (slides / "ciu-DE-Zitiert-current.tex").write_text(
        "%% Translation of: cit-EN-Cited\n" + CITED.replace("Cited", "Zitiert"), encoding="utf-8")
    panel = shown(panels, "language")
    lines = texts(panel)
    assert lines[:2] == ["EN", "Cited"] and "The original." in lines and "Zitiert" in lines
    assert "Translation up to date." in lines and panel.meta() == "EN · DE"
    slide_source.save_slide_source(ctx, slides / "cit-EN-Cited-current.tex", "%% DE translation: ciu-DE-Zitiert\n" + CITED,
                                   "\n")                                              # the original is saved again
    import os
    old = 1_600_000_000
    os.utime(slides / "ciu-DE-Zitiert-current.tex", (old, old))
    state.set_focused_slide("ciu")
    state.set_focused_slide("cit")
    assert "Translation outdated: the original was saved after the translation was written." in texts(panel)
    assert panel.meta() == "EN · DE outdated"
    german = slides / "ciu-DE-Zitiert-current.tex"
    buttons(panel, "Open")[0].click()
    assert window.opened == [german]                                           # the slide tab: as before
    panel.actions = panel.actions._replace(tab_slide=lambda: (slides / "cit-EN-Cited-current.tex", None, state.deck))
    panel.refresh()
    buttons(panel, "Open")[0].click()                                          # a slide file tab: a tab of its own
    assert window.opened[1] == (german, {"tab": True, "occurrence": None})


def test_every_language_without_a_translation_has_its_own_translate(content):
    panels, state, window = content
    languages.set_project_languages(state.project, "en", ["de", "fr"])
    panel = shown(panels, "language")
    assert texts(panel).count("No translation yet") == 2
    buttons(panel, "Translate to German")[0].click()
    buttons(panel, "Translate to French")[0].click()
    assert window.translated == ["DE", "FR"] and not hasattr(window, "started")


def test_make_the_original_and_set_language_go_through_the_slide_files(content, paths, monkeypatch):
    from slidemage import slide_rename

    panels, state, window = content
    german = paths.path.with_name("trn-DE-Zitiert-current.tex")
    german.write_text("%% Translation of: cit-EN-Cited\n%%\n" + FRAME, encoding="utf-8")
    assert not buttons(shown(panels, "language"), "Make this the original")       # the original has none
    state.set_focused_slide("trn")
    buttons(shown(panels, "language"), "Make this the original")[0].click()
    assert "%% Translation of: trn-DE-Zitiert" in read(paths.path) and "Translation of:" not in read(german)
    assert "%% EN translation: cit-EN-Cited" in read(german) and window.refreshed == 1
    panel = panels.panels["language"]
    calls = []
    monkeypatch.setattr(slide_rename, "count_references", lambda _ctx, id_slug: 2)
    monkeypatch.setattr(slide_rename, "set_slide_language", lambda _ctx, old, lang, _warnings=None: calls.append((old, lang)) or "cit-DE-Cited")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    panel._set_language("cit-EN-Cited", "EN")              # already English: nothing to do
    panel._set_language("cit-EN-Cited", "DE")
    assert calls == [("cit-EN-Cited", "DE")] and window.refreshed == 2
    assert any(l.startswith("Set language of cit-EN-Cited -> cit-DE-Cited") for l in window.logged)


def test_images_refuse_review_without_a_long_description_then_save_drafts_and_reviews_through_the_store(ctx, content, monkeypatch):
    from slidemage import alt_images

    panels, _state, window = content
    panel = shown(panels, "images")
    form = panel._forms[0]
    assert form.reference == "media/pic.png" and form.state_chip.text() == "No description"
    assert panel.meta() == "1 image"
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warned.append(args[2]))
    form.short_edit.setPlainText("A chart")
    form.review_button.click()                               # an informative image needs a long description
    assert len(warned) == 1 and "media/pic.png" in warned[0] and "long description" in warned[0]
    assert not alt_images.load_store(ctx) and panel.dirty and panel._forms[0] is form   # nothing stored, edit kept
    form.long_edit.setPlainText("A long chart description.")
    form.save_button.click()
    entry = alt_images.load_store(ctx)["media/pic.png"]
    assert (entry.short, entry.long, entry.used_on["cit"].reviewed) == ("A chart", "A long chart description.", "")
    assert panel._forms[0].state_chip.text() == "Draft, unreviewed" and not panel.dirty
    panel._forms[0].review_button.click()
    assert panel._forms[0].state_chip.text() == "Reviewed" and len(warned) == 1
    assert alt_images.load_store(ctx)["media/pic.png"].status == "reviewed"


@pytest.mark.parametrize("save", ["draft", "review"])
def test_image_save_preserves_a_field_updated_by_a_worker(ctx, content, paths, save):
    from slidemage import alt_images

    panels, _state, _window = content
    reference = "media/pic.png"
    alt_images.save_slide_image(ctx, reference, "cit", paths.path, role="informative", short="Old short",
                                long="Old long", reviewed=True)
    panel = shown(panels, "images")
    form = panel._forms[0]
    alt_images.update_store(ctx, lambda entries: setattr(entries[reference], "long", "Worker long") or True)
    alt_images.save_source(ctx, reference, source="Elsewhere")      # another view or an agent changed it
    form.short_edit.setPlainText("Edited short")
    (form.review_button if save == "review" else form.save_button).click()
    entry = alt_images.load_store(ctx)[reference]
    assert (entry.short, entry.long, entry.status, entry.source) == ("Edited short", "Worker long", "reviewed", "Elsewhere")
    assert bool(entry.used_on["cit"].reviewed) == (save == "review")
    assert entry.used_on["cit"].stored_hash == alt_images.slide_context_hash(paths.path)
    assert panel._forms[0].baseline == panel._forms[0].values() and not panel.dirty


def test_a_pending_image_edit_is_saved_as_a_draft_when_the_slide_is_left(ctx, content):
    from slidemage import alt_images

    panels, state, _window = content
    panel = shown(panels, "images")
    panel._forms[0].long_edit.setPlainText("Typed, never saved.")
    assert state.dirty
    state.set_focused_slide(None)
    entry = alt_images.load_store(ctx)["media/pic.png"]
    assert entry.long == "Typed, never saved." and entry.used_on["cit"].reviewed == "" and not state.dirty


@pytest.fixture
def redraft(content, monkeypatch, paths):
    """The images panel with one draftable image on the Local route; `backend(draft)` makes `draft` the model's answer."""
    from slidemage import alt_draft
    from slidemage.ai import resolver
    from slidemage.ai.ai_profile import IMAGE_DESCRIPTION, Route
    from slidemage.ui.workspace.panels import images

    panels, state, window = content
    provider = SimpleNamespace(label="qwen3 · local", is_local=True)
    monkeypatch.setattr(images, "task_route", lambda *args: Route("fake_local", IMAGE_DESCRIPTION, "fake-1"))
    monkeypatch.setattr(resolver, "provider_for", lambda _ctx, _route: provider)
    monkeypatch.setattr(alt_draft, "draftable_images", lambda _ctx, row, entries: [(row.images[0], paths.path)])

    def backend(draft):
        monkeypatch.setattr(alt_draft, "ModelBackend", lambda _ctx, given: SimpleNamespace(
            provider=given, label=given.label, draft=draft))

    return SimpleNamespace(panel=shown(panels, "images"), state=state, window=window, backend=backend, images=images)


def test_redraft_fills_the_fields_from_the_model_and_stores_nothing(ctx, redraft, paths):
    from slidemage import alt_draft, alt_images

    panel, window, drafted = redraft.panel, redraft.window, []
    redraft.backend(lambda resolved, context: drafted.append((resolved, context.image)) or alt_draft.DraftResult(
        short="Drafted short", long="Drafted long", model="qwen3 · local"))
    panel._forms[0].redraft_button.click()
    wait_until(lambda: window.busy is None)
    assert drafted[0] == (paths.path, "media/pic.png")
    form = panel._forms[0]
    assert (form.short_edit.toPlainText(), form.long_edit.toPlainText()) == ("Drafted short", "Drafted long")
    assert "Drafted by qwen3 · local" in form.note.text() and window.busy is None
    assert panel.dirty and not alt_images.load_store(ctx)


def test_redraft_is_ignored_after_switching_to_a_slide_with_the_same_image(ctx, redraft, monkeypatch, paths):
    from slidemage import alt_draft, alt_images

    panel, window = redraft.panel, redraft.window
    (paths.path.parent / "abc-EN-Demo-current.tex").write_text(CITED, encoding="utf-8")
    redraft.backend(lambda *args: alt_draft.DraftResult(short="Slide A short", long="Slide A long", model="qwen3 · local"))
    pending = []
    monkeypatch.setattr(redraft.images.background, "start_detached",
                        lambda worker, on_done: pending.append(lambda: (worker.run(), on_done())))
    panel._forms[0].redraft_button.click()
    assert window.busy == "drafting a description"
    redraft.state.set_focused_slide("abc")
    form = panel._forms[0]
    assert form.reference == "media/pic.png" and panel._slide[0] == "abc"
    before = form.values(), form.note.text()
    pending[0]()
    assert (form.values(), form.note.text()) == before
    assert form.redraft_button.isEnabled() and not panel.dirty
    assert window.busy is None and not alt_images.load_store(ctx)


def test_redraft_stops_without_a_model_and_a_failing_one_still_ends_with_an_error_and_gives_back_its_slot(redraft, monkeypatch):
    from slidemage import alt_draft

    panel, window = redraft.panel, redraft.window
    route = redraft.images.task_route
    monkeypatch.setattr(redraft.images, "task_route", lambda *args: None)         # declined, or no model
    panel._forms[0].redraft_button.click()
    assert window.busy is None
    panel._on_drafted("cit", "media/pic.png", None, alt_draft.DraftResult(error="timed out"))
    assert "The draft failed: timed out" in panel._forms[0].note.text()
    panel._on_drafted("cit", "media/gone.png", None, alt_draft.DraftResult(short="x", long="y"))   # the slide changed meanwhile
    monkeypatch.setattr(redraft.images, "task_route", route)

    def boom(resolved, context):
        raise ValueError("boom")

    redraft.backend(boom)
    panel._forms[0].redraft_button.click()
    wait_until(lambda: window.busy is None)
    assert "The draft failed: boom" in panel._forms[0].note.text()


def test_transcript_entry_renders_student_versions_only(content):
    panels, state, _window = content
    panel = shown(panels, "transcript")
    assert any("Transcripts are made for During course and After course only" in t for t in texts(panel))
    assert panels.suffix.text() == "in Instructor"
    state.set_view("during-course")
    lines = texts(panel)
    assert "Slide cit · During course · EN" in lines and "Cited" in lines
    assert any(line.startswith("Image media/pic.png: no description") for line in lines)
    assert any("Some images have no description yet" in line for line in texts(panels))
    assert panels.suffix.text() == "in During course"


@pytest.fixture
def saved_summaries(monkeypatch):
    from slidemage import alt_images

    saved = {}
    monkeypatch.setattr(alt_images, "update_slide_notes",
                        lambda _ctx, mutate: mutate(notes := {}) and saved.update({k: v.summary for k, v in notes.items()}))
    monkeypatch.setattr(alt_images, "load_slide_notes", lambda _ctx: {})
    return saved


def test_a_pending_summary_counts_as_unsaved_until_saved_and_is_saved_when_left(content, saved_summaries):
    panels, state, _window = content
    panel = shown(panels, "transcript")
    states = []
    state.dirty_changed.connect(states.append)
    panel._summary.setPlainText("A note.")
    assert state.dirty and panel.dirty and states == [True]
    panel._save.click()
    assert saved_summaries == {"cit": "A note."} and not state.dirty and states == [True, False]
    panel._summary.setPlainText("  First.  ")
    state.set_focused_slide("abc")                           # the slide is left
    assert saved_summaries == {"cit": "First."} and not state.dirty
    panel._summary.setPlainText("Second.")
    panels.set_panel("used")                                 # another panel is picked
    assert saved_summaries == {"cit": "First.", "abc": "Second."}
    shown(panels, "transcript")._summary.setPlainText("Third.")
    state.set_deck(None)
    assert saved_summaries["abc"] == "Third." and not state.dirty


def test_speaker_notes_are_listed_and_edited_in_the_source_buffer(content, paths):
    panels, state, window = content
    panel = shown(panels, "notes")
    assert texts(panel)[:3] == ["Note 1", "Note 2 · <2>", "New note"] and panels.suffix.text() == "instructor only"
    assert [e.toPlainText() for e in panel._edits] == ["First note", "Second note"] and panel.meta() == "2"
    panel._edits[0].setPlainText("First, revised")
    panel._edits[1].setPlainText("")
    panel._new.setPlainText("A third")
    assert panel.dirty and state.dirty
    buttons(panel, "Save notes")[0].click()
    assert read_slide_source(paths.path)[0] == CITED.replace("\n", "\n")     # the file itself is not written here
    buffer = window.center.buffers[paths.path]
    assert "\\note{First, revised}" in buffer and "Second note" not in buffer and "\t\\note{A third}\n\\end" in buffer
    assert window.center.saved == [True] and not state.dirty
    assert [e.toPlainText() for e in panel._edits] == ["First, revised", "A third"]


def test_the_note_boxes_grow_with_the_card(content):
    panels, _state, _window = content
    panel = shown(panels, "notes")
    panels.resize(360, 1400)
    panels.show()
    panels._split.setSizes([300, 1100])
    QApplication.processEvents()
    short = panel._new.height()
    panels._split.setSizes([1000, 400])                     # the divider above the assistant dragged down
    QApplication.processEvents()
    assert short == 76 and panel._new.height() > short and panel._edits[0].height() > 76
    shown(panels, "used")                                   # a panel that does not fill keeps its content at the top
    QApplication.processEvents()
    assert panels.panels["used"].height() < panels.card.height() / 2


def test_pending_notes_go_to_the_buffer_unsaved_when_the_slide_is_left(content, paths):
    panels, state, window = content
    panel = shown(panels, "notes")
    panel._edits[0].setPlainText("Changed")
    state.set_focused_slide("abc")
    assert "\\note{Changed}" in window.center.buffers[paths.path] and window.center.saved == []
    assert not panel.dirty


def test_notes_edited_in_the_source_view_meanwhile_are_not_overwritten(content, paths):
    panels, _state, window = content
    panel = shown(panels, "notes")
    panel._edits[0].setPlainText("Changed")
    window.center.buffers[paths.path] = CITED.replace("First note", "Edited in the Source view")
    buttons(panel, "Save notes")[0].click()
    assert "Edited in the Source view" in window.center.buffers[paths.path]
    assert window.center.saved == [] and any("changed in the Source view" in line for line in window.logged)


def test_a_frozen_versions_notes_are_read_only(ctx, content, project, paths):
    panels, state, _window = content
    frozen = paths.path.parent / "cit-EN-Cited-v1-0-0.tex"
    frozen.write_text(CITED, encoding="utf-8")
    (project.decks / "course.tex").write_text(
        HEAD + "\\slideversion{cit-EN-Cited}{1-0-0}\n\\end{document}\n", encoding="utf-8")
    state.set_deck(next(d for d in deck_scan.scan_decks(ctx) if d.name == "course"))
    state.set_focused_slide("cit")
    panel = shown(panels, "notes")
    assert all(e.isReadOnly() for e in panel._edits) and not buttons(panel, "Save notes")
    assert "This is a frozen version: its notes are read-only." in texts(panel)


def test_the_reference_form_can_start_from_a_missing_key(ctx, qapp, project, monkeypatch):
    from slidemage.ui.dialogs.citation import CitationDialog
    parent = QWidget()
    parent.project = ctx
    dialog = CitationDialog(parent, "ghost1999")
    dialog.author_entry.setText("Smith, Jane")
    dialog.year_entry.setText("2020")
    assert dialog.key_entry.text() == "ghost1999"                  # not replaced by the suggestion smith2020
    dialog.deleteLater()
    parent.deleteLater()


# -- the Reference / citation of an image ------------------------------------------------------------------


def test_the_images_panel_edits_the_source_like_the_full_editor(ctx, content):
    from slidemage import alt_images

    panels, _state, _window = content
    panel = shown(panels, "images")
    form = panel._forms[0]
    assert form.source_status.isHidden()                                  # no source: nothing to review
    form.source_edit.setPlainText("Photo: Smith")
    assert panel.dirty and form.source_status.chip.text() == "To review" and not form.source_status.button.isEnabled()
    form.save_button.click()                                              # saved with the description, as a draft
    entry = alt_images.load_store(ctx)["media/pic.png"]
    assert (entry.source, entry.source_de, entry.source_status) == ("Photo: Smith", "", alt_images.SOURCE_TO_REVIEW)
    form = panel._forms[0]
    assert form.source_edit.toPlainText() == "Photo: Smith" and not panel.dirty
    assert form.source_status.chip.text() == "To review" and form.source_status.button.isEnabled()
    form.source_status.button.click()                                     # stored at once, apart from Save
    assert alt_images.load_store(ctx)["media/pic.png"].source_status == alt_images.SOURCE_REVIEWED
    assert form.source_status.chip.text() == "Reviewed" and not form.source_status.button.isVisible()
    assert alt_images.load_store(ctx)["media/pic.png"].status == alt_images.STATUS_AUTO   # the description is untouched


def test_an_edited_source_is_to_review_even_when_the_description_is_reviewed_and_the_panels_language_has_its_own(ctx, content):
    from slidemage import alt_images

    panels, state, _window = content
    alt_images.update_store(ctx, lambda entries: entries.update({"media/pic.png": alt_images.ImageEntry(
        image="media/pic.png", source="Own illustration", source_de="Eigene Grafik", short="s", long="l")}) or True)
    panel = shown(panels, "images")
    form = panel._forms[0]
    assert form.source_status.chip.text() == "Reviewed"                   # an existing citation is not flooded
    form.source_edit.setPlainText("Own illustration, 2026")
    form.long_edit.setPlainText("A longer description.")
    form.review_button.click()                                            # the description reviewed, the source changed
    entry = alt_images.load_store(ctx)["media/pic.png"]
    assert (entry.status, entry.source_status) == ("reviewed", alt_images.SOURCE_TO_REVIEW)
    assert panel._forms[0].state_chip.text() == "Reviewed" and panel._forms[0].source_status.chip.text() == "To review"
    state.set_language("DE")
    form = panel._forms[0]
    assert form.source_edit.toPlainText() == "Eigene Grafik"
    form.source_edit.setPlainText("Foto: Smith")
    panel.flush()                                                         # a pending edit is saved as a draft
    entry = alt_images.load_store(ctx)["media/pic.png"]
    assert (entry.source, entry.source_de) == ("Own illustration, 2026", "Foto: Smith") and not panel.dirty


# -- a panel shows the focused occurrence, resolved once per refresh (v8.39.6) -------------------------------

@pytest.fixture
def twice(project, column):
    """The deck "pins" calls abc as the current file and again as the frozen v1.0.0."""
    (project.decks / "pins.tex").write_text(
        HEAD + "\\slide{abc-EN-Demo}\n\\slide{xyz-EN-Other}\n\\slideversion{abc-EN-Demo}{1-0-0}\n\\end{document}\n",
        encoding="utf-8", newline="")
    panels, state, window = column
    state.set_deck(next(d for d in deck_scan.scan_decks(state.project) if d.name == "pins"))
    first, second = [r for r in state.outline.rows if r.call.id == "abc"]
    return panels, state, first, second


def test_a_panel_shows_the_focused_occurrence_not_the_first(twice, project):
    panels, state, first, second = twice
    slides = project.decks.parent / "slides"
    panels.set_panel("notes")
    notes = panels.panels["notes"]
    state.set_focused_slide("abc", occurrence_key=first.key)
    assert notes.slide_path() == slides / "abc-EN-Demo-current.tex" and notes._path == notes.slide_path()
    state.set_focused_slide("abc", occurrence_key=second.key)
    assert notes.slide_path() == slides / "abc-EN-Demo-v1-0-0.tex" and notes._path == notes.slide_path()
    assert notes.id_slug() == "abc-EN-Demo"
    panels.set_panel("visibility")
    assert [position for position, _call in panels.panels["visibility"].deck_calls()] == [1, 3]   # every call of the slide


# -- the rebuild waits for the selection to rest (v8.39.9) ---------------------------------------------------

@pytest.fixture
def debounced(column, project):
    """The column as the window has it: a change of slide, view or language rebuilds the shown panel after a pause."""
    panels, state, window = column
    del panels._defer
    (project.decks.parent / "slides" / "new-EN-Fresh-current.tex").write_text(FRAME, encoding="utf-8")
    builds = []
    real = UsedInDecks.build
    UsedInDecks.build = lambda self, id_slug: (builds.append(id_slug), real(self, id_slug))[1]
    yield panels, state, window, builds
    UsedInDecks.build = real


def rested(panels):
    wait_until(lambda: not panels._rebuild.isActive())


def test_the_rebuild_waits_for_the_selection_to_rest_and_is_skipped_for_a_hidden_panel_or_card(debounced):
    panels, state, _window, builds = debounced
    for slide in ("abc", "xyz", "new"):
        state.set_focused_slide(slide)
    assert builds == [] and panels._rebuild.isActive()                   # nothing is rebuilt per row
    rested(panels)
    assert builds == ["new-EN-Fresh"] and "No deck calls this slide." in texts(panels.panels["used"])
    state.set_focused_slide("abc")
    rested(panels)
    state.set_focused_slide("xyz")
    state.set_focused_slide("abc")                                       # back on the shown slide before the pause
    rested(panels)
    assert builds == ["new-EN-Fresh", "abc-EN-Demo"] and panels._shield.isHidden()
    state.set_deck(next(d for d in deck_scan.scan_decks(state.project) if d.name == "talk"))
    assert texts(panels.panels["used"]) == ["Select a slide in the list."]       # a deck change rebuilds at once
    assert panels._shield.isHidden() and not panels._rebuild.isActive()          # the focus it resets asks for no second rebuild
    builds.clear()                                                       # a panel that is not shown and a hidden card do no rebuild
    panels.set_panel("visibility")
    state.set_focused_slide("abc")
    rested(panels)
    assert builds == []                                                  # Used in decks is not shown
    panels.set_panel("used")
    assert builds == ["abc-EN-Demo"]                                     # choosing a panel rebuilds at once
    panels.assistant.header.toggle_focus()                               # Focus assistant: the panels' card is hidden
    state.set_focused_slide("xyz")
    rested(panels)
    assert builds == ["abc-EN-Demo"]
    panels.assistant.header.toggle_focus()                               # ... and comes back up to date
    assert builds == ["abc-EN-Demo", "xyz-EN-Other"]


def test_the_old_contents_stop_answering_at_once_and_the_new_ones_follow(debounced):
    panels, state, _window, builds = debounced
    panels.show()                                                        # hit-testing needs widgets on show
    state.set_focused_slide("abc")
    rested(panels)
    used = panels.panels["used"]
    talk = next(r for r in rows(used) if r.findChildren(QLabel)[0].text() == "talk")
    state.set_focused_slide("xyz")
    hit = used.childAt(talk.mapTo(used, talk.rect().center()))           # what a click there reaches
    assert hit is panels._shield and used.isEnabled()                    # covered, not grayed out
    QTest.mouseClick(hit, Qt.MouseButton.LeftButton)                     # on the row of the slide that was left
    assert state.deck.name == "course"                                   # opened no deck
    rested(panels)
    assert panels._shield.isHidden() and builds == ["abc-EN-Demo", "xyz-EN-Other"]
    assert all(r.findChildren(QLabel)[0].text() == "course" for r in rows(used))


def test_a_pending_edit_is_saved_against_the_old_slide_at_once(debounced, paths):
    panels, state, window, _builds = debounced
    paths.path.write_text(CITED, encoding="utf-8")
    state.set_focused_slide("cit")
    rested(panels)
    panels.set_panel("notes")
    notes = panels.panels["notes"]
    notes._edits[0].setPlainText("Changed")
    state.set_focused_slide("abc")
    assert "\\note{Changed}" in window.center.buffers[paths.path] and not notes.dirty and not state.dirty
    assert notes._path == paths.path                                # the panel itself still shows the old slide
    rested(panels)
    assert notes._path.name == "abc-EN-Demo-current.tex"


# -- Used in decks: the decks the window knows, the occurrence that was clicked ---------------------------------

def test_clicking_the_second_use_of_a_slide_in_another_deck_focuses_that_occurrence(twice, project):
    panels, state, first, second = twice
    used = panels.panels["used"]
    used.app.decks = deck_scan.scan_decks(state.project)                 # the window rescans after a new deck, too
    state.set_deck(next(d for d in used.app.decks if d.name == "course"))
    state.set_focused_slide("abc")
    panels.set_panel("used")
    pins = [r for r in rows(panels.panels["used"]) if r.findChildren(QLabel)[0].text() == "pins"]
    assert len(pins) == 2
    pins[1].clicked.emit()
    assert state.deck.name == "pins" and state.focused_slide == "abc" and state.focused_occurrence == second.key
    state.set_deck(next(d for d in deck_scan.scan_decks(state.project) if d.name == "course"))
    state.set_focused_slide("abc")
    next(r for r in rows(panels.panels["used"]) if r.findChildren(QLabel)[0].text() == "pins").clicked.emit()
    assert state.focused_occurrence == first.key


# -- a pending notes edit with the Preview on show (a real window) -----------------------------------------------

@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    root = make_project(monkeypatch, tmp_path / "project")
    monkeypatch.setattr(slide_templates, "render_template", lambda root=None: "acme")
    monkeypatch.setattr(PreviewPane, "render_after_save", lambda self: None)
    window = build_window(monkeypatch, ProjectContext.at(root))
    window.show()
    window.state.set_mode("preview")
    window.state.set_deck(next(d for d in deck_scan.scan_decks(window.project) if d.name == "test"))
    window.state.set_focused_slide("abc")
    window.side_panels.set_panel("notes")
    window.root = root
    return window


def click_slide(window, slide, name):
    """The slide list's click: the press focuses the row, the release opens its file (keeping the mode)."""
    window.state.set_focused_slide(slide)
    window.center.open_file(window.root / "slides" / name, keep_mode=True)


def test_a_pending_note_of_a_file_in_conflict_is_not_lost(window):
    abc = window.root / "slides" / "abc-EN-Hello-current.tex"
    window.state.set_mode("source")
    window.center.source.current.editor.insertPlainText("typed ")
    abc.write_bytes(abc.read_bytes() + b"% elsewhere\r\n")                # a change on disk: the buffer is in conflict
    window.state.set_mode("preview")
    notes = window.side_panels.panels["notes"]
    wait_until(lambda: not window.side_panels._rebuild.isActive())
    notes._new.setPlainText("Panel note")
    click_slide(window, "abd", "abd-EN-Second-current.tex")
    file = window.center.source.file_for(abc)
    assert file is not None and file.conflicted and "\\note{Panel note}" in file.editor.text()
    assert "Panel note" not in abc.read_text(encoding="utf-8") and window.state.dirty    # kept, and reported


# -- the panels follow the slide file tab on show (docs/plans/center-tabs.md, step 2b) ---------------------------------

def settle(window):
    wait_until(lambda: not window.side_panels._rebuild.isActive())


def open_tab(window, name):
    window.open_slide_editor(window.root / "slides" / name, keep_mode=True, tab=True)
    settle(window)


def test_the_panels_follow_a_slide_file_tab_and_leave_the_focus_alone(window, monkeypatch):
    abc, abd = (window.root / "slides" / f"{n}-current.tex" for n in ("abc-EN-Hello", "abd-EN-Second"))
    panels = window.side_panels
    assert panels.panels["notes"]._path == abc
    open_tab(window, "abd-EN-Second-current.tex")
    assert window.state.focused_slide == "abc" and window.center.tab_slide()[0] == abd
    assert panels.panels["notes"]._path == abd
    panels.set_panel("versions")
    versions = panels.panels["versions"]
    assert versions.id_slug() == "abd-EN-Second" and versions.meta() == "none frozen"      # abc has one
    panels.set_panel("visibility")
    assert [c.id_slug for _, c in panels.panels["visibility"].deck_calls()] == ["abd-EN-Second"]
    window.center.show_slide_tab()                              # back on the slide tab: the focused slide again
    settle(window)
    assert panels.panels["visibility"].id_slug() == "abc-EN-Hello"
    built, rebuilt = panels._built_for, []                       # a bibliography tab changes nothing
    with monkeypatch.context() as patch:
        patch.setattr(panels.panels["visibility"], "build", lambda id_slug: rebuilt.append(id_slug))
        window.open_slide_editor(window.project.bibliography_path, tab=True)
        assert window.center.tab_slide() is None and panels._panel_state() == built
        assert not panels._rebuild.isActive() and not panels._shield.isVisible()
        pause(50)
    assert rebuilt == []
    window.center.show_slide_tab()
    settle(window)
    frozen = window.root / "slides" / "abc-EN-Hello-v1-0-0.tex"
    panels.set_panel("versions")
    buttons(panels.panels["versions"], "Open")[1].click()        # a frozen version always gets a tab, from the slide tab too (D10)
    tab = window.center.tabs.active
    assert tab.kind == "file" and tab.path == frozen and window.state.focused_slide == "abc"
    notes = shown(panels, "notes")
    settle(window)
    assert window.center.tab_slide() == (frozen, None, window.state.deck)
    assert notes.slide_path() == frozen and notes.id_slug() == "abc-EN-Hello" and notes._path == frozen


def test_a_pending_note_is_written_to_its_own_slide_when_the_tab_changes(window):
    abc, abd = (window.root / "slides" / f"{n}-current.tex" for n in ("abc-EN-Hello", "abd-EN-Second"))
    abd_before = abd.read_bytes()
    window.side_panels.panels["notes"]._new.setPlainText("Typed for abc")
    open_tab(window, "abd-EN-Second-current.tex")
    assert "\\note{Typed for abc}" in abc.read_text(encoding="utf-8") and abd.read_bytes() == abd_before
    notes = window.side_panels.panels["notes"]
    notes._new.setPlainText("Typed for abd")
    window.center.close_active_tab()                            # closing the tab is leaving its slide too
    assert "\\note{Typed for abd}" in abd.read_text(encoding="utf-8")
    assert "Typed for abd" not in abc.read_text(encoding="utf-8") and not window.state.dirty


def test_save_notes_and_a_deck_edit_on_a_slide_file_tab_stay_on_the_tab(window):
    abd = window.root / "slides" / "abd-EN-Second-current.tex"
    open_tab(window, "abd-EN-Second-current.tex")
    tab = window.center.tabs.active
    notes = window.side_panels.panels["notes"]
    notes._new.setPlainText("Saved on the tab")
    notes._save.click()
    assert window.center.tabs.active is tab and window.center.path == abd
    assert "\\note{Saved on the tab}" in abd.read_text(encoding="utf-8")
    assert window.state.focused_slide == "abc" and window.center._slide_path.name == "abc-EN-Hello-current.tex"
    window.side_panels.set_panel("visibility")
    visibility = window.side_panels.panels["visibility"]
    ((_place, call),) = visibility.deck_calls()
    assert call.id_slug == "abd-EN-Second"
    visibility._set(call, "instructor", False)                 # Hide abd in the instructor view
    settle(window)
    deck = window.state.deck.path.read_text(encoding="utf-8")
    assert "{abd-EN-Second}" in deck and "\\slide{abc-EN-Hello}" in deck and "\\slide{abd-EN-Second}" not in deck
    assert window.state.focused_slide == "abc" and window.center.tab_slide()[0].name == "abd-EN-Second-current.tex"


def test_rename_and_set_language_keep_the_slide_file_tab(window, monkeypatch):
    from slidemage.ui.workspace import details_view

    slides = window.root / "slides"
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(details_view.QInputDialog, "getText", lambda *a, **k: ("Zweite", True))
    open_tab(window, "abd-EN-Second-current.tex")
    tab = window.center.tabs.active
    window.state.set_mode("details")
    window.center.details._rename()
    renamed = slides / "abd-EN-Zweite-current.tex"
    assert renamed.is_file() and tab in window.center.tabs.tabs and tab.path == renamed
    assert window.center.tabs.active is tab and window.center.path == renamed
    settle(window)
    language = window.side_panels.panels["language"]
    window.side_panels.set_panel("language")
    assert language.id_slug() == "abd-EN-Zweite"
    language._set_language("abd-EN-Zweite", "DE")
    settle(window)
    german = slides / "abd-DE-Zweite-current.tex"
    assert german.is_file() and tab in window.center.tabs.tabs and tab.path == german
    assert window.center.tabs.active is tab and language.id_slug() == "abd-DE-Zweite"
    assert window.state.focused_slide == "abc"


def test_a_slide_outside_every_deck_shows_a_placeholder_and_the_panels_say_so(window):
    slides = window.root / "slides"
    extra = slides / "abx-EN-Extra-current.tex"
    extra.write_text((slides / "abd-EN-Second-current.tex").read_text(encoding="utf-8"), encoding="utf-8")
    open_tab(window, "abx-EN-Extra-current.tex")
    assert window.center.tabs.active.context is None
    assert window.slide_list.stack.currentWidget() is window.slide_list.placeholder
    assert "not in an open deck" in window.slide_list.placeholder_text.text()
    panels = window.side_panels
    for key in ("visibility", "versions"):
        panels.set_panel(key)
        settle(window)
        assert "This slide is not in an open deck." in texts(panels.panels[key])
    window.center.show_slide_tab()
    settle(window)
    assert window.slide_list.stack.currentWidget() is window.slide_list.tree


def test_a_deck_shown_again_comes_back_with_its_list_work(window):
    first = next(d for d in deck_scan.scan_decks(window.project) if d.name == "test")
    (first.path.parent / "second.tex").write_text(first.text, encoding="utf-8")
    decks = {d.name: d for d in deck_scan.scan_decks(window.project)}
    other = decks["second"]
    window.slide_list.tree.collapsed.add("Part")
    window.slide_list.find.setText("a")
    work = window.slide_list.work()
    assert work.focused_slide == "abc" and work.collapsed == ("Part",) and work.list_filter == "a"
    window.slide_list.show_deck(other)
    assert window.state.deck.name == other.name and window.slide_list.tree.collapsed == set()
    window.slide_list.find.clear()
    assert window.slide_list.show_deck(decks["test"], work) is True
    assert window.state.deck.name == "test" and window.state.focused_slide == "abc"
    assert window.slide_list.tree.collapsed == {"Part"} and window.slide_list.find.text() == "a"
    assert window.slide_list.tree.data_of(window.slide_list.tree.currentItem()).call.id == "abc"


def test_the_find_boxs_x_comes_and_goes_with_the_find_text_of_the_deck_on_show(window):
    center, find = window.center, window.slide_list.find
    other = _second_deck(window)
    first = center.tabs.active
    button, = find.findChildren(QToolButton)
    find.setText("a")
    wait_until(lambda: button.isVisibleTo(find))
    window.state.set_deck(other)
    second = center.tabs.active
    find.clear()
    wait_until(lambda: not button.isVisibleTo(find))
    center.tabs.activate(first)                                     # its Find text comes back, and the "x" with it
    assert find.text() == "a"
    wait_until(lambda: button.isVisibleTo(find))
    center.tabs.activate(second)
    assert find.text() == ""
    wait_until(lambda: not button.isVisibleTo(find))


def test_about_to_change_context_saves_what_was_typed_in_the_old_context(window):
    abc = window.root / "slides" / "abc-EN-Hello-current.tex"
    window.side_panels.panels["notes"]._new.setPlainText("Typed before the switch")
    assert window.about_to_change_context() is True
    assert "\\note{Typed before the switch}" in abc.read_text(encoding="utf-8")


# -- working tabs: one per open deck (tab-contexts.md step 3b) ------------------------------------------------------------

def _second_deck(window, name="second"):
    """A second deck next to the first (a copy of its text), scanned in."""
    first = next(d for d in deck_scan.scan_decks(window.project) if d.name == "test")
    (first.path.parent / f"{name}.tex").write_text(first.text, encoding="utf-8")
    window.reload_decks()
    return next(d for d in window.decks if d.name == name)


def test_a_second_deck_gets_a_working_tab_the_first_decks_list_comes_back_and_the_tabs_of_a_deck_stay_together(window):
    center, state, slide_list = window.center, window.state, window.slide_list
    other = _second_deck(window)
    first = center.tabs.working_tab(next(d.path for d in window.decks if d.name == "test"))
    state.set_focused_slide("abd")
    slide_list.tree.collapsed.add("Part")
    state.set_deck(other)                                           # O1: from the top bar, the palette, the menu
    second = center.tabs.working_tab(other.path)
    assert center.tabs.working_tabs == [first, second] and center.tabs.active is second
    assert state.deck.name == "second" and state.focused_slide is None and slide_list.tree.collapsed == set()
    assert first.work.focused_slide == "abd" and first.work.collapsed == ("Part",)      # kept when it was left
    center.tabs.activate(first)                                     # a click on its tab: the deck comes back under it
    assert state.deck.name == "test" and state.focused_slide == "abd" and slide_list.tree.collapsed == {"Part"}
    assert slide_list.stack.currentWidget() is slide_list.tree
    center.tabs.activate(second)
    assert state.deck.name == "second"
    center.open_file(window.root / "SlideMage.bib")                 # no deck: its tab comes last
    center.open_file(other.path)                                    # the source of the deck on show
    center.tabs.activate(center.tabs.slide_tab)
    center.open_file(window.root / "slides" / "abd-EN-Second-current.tex", tab=True)   # a slide of the first deck
    first_path = center.tabs.slide_tab.context
    assert [t.context for t in center.tabs.tabs] == [first_path, first_path, other.path, other.path, None]
    assert [b.deck_color for b in center.tab_strip.tab_buttons()] == [0, 0, 1, 1, None]


def test_one_bar_per_deck_names_it_above_its_tabs_and_a_click_shows_the_tab_below(window):
    from slidemage.ui.workspace.center_tabs import DECK_BAR_HEIGHT
    center, state, strip = window.center, window.state, window.center.tab_strip
    other = _second_deck(window)
    window.show()
    state.set_deck(other)
    center.open_file(other.path)
    center.open_file(window.root / "SlideMage.bib")                 # no deck: no bar above its tab
    QTest.qWait(50)
    bars, buttons = strip.deck_bars(), strip.tab_buttons()
    assert [bar.label.full_text() for bar in bars] == ["test", "second"]
    assert [bar.property("deckColor") for bar in bars] == ["0", "1"] and bars[1].toolTip() == "second"
    assert len(buttons) == 4
    for bar, first, last in ((bars[0], buttons[0], buttons[0]), (bars[1], buttons[1], buttons[2])):
        assert (bar.geometry().left(), bar.geometry().right()) == (first.geometry().left(), last.geometry().right())
        assert bar.height() == DECK_BAR_HEIGHT == first.geometry().top()       # right on top of the tabs
    QTest.mouseClick(bars[1], Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert center.tabs.active is buttons[1].tab
    QTest.mouseClick(bars[1], Qt.MouseButton.LeftButton, pos=QPoint(bars[1].width() - 5, 5))
    assert center.tabs.active is buttons[2].tab
    center.close_tab(buttons[2].tab)
    QTest.qWait(50)
    assert bars[1].geometry().right() == buttons[1].geometry().right()         # it shrinks with its tabs
    center.close_tab(buttons[1].tab)
    assert [bar.label.full_text() for bar in strip.deck_bars()] == ["test"]


@pytest.mark.parametrize("name", ["LIGHT", "DARK"])
def test_the_deck_bars_have_a_color_each_that_is_not_the_blue_of_the_tab_on_show(name):
    from slidemage.ui.kit import tokens
    from slidemage.ui.workspace.center_tabs import DECK_COLORS
    theme = getattr(tokens, name)
    assert len(set(theme.decks)) == DECK_COLORS
    assert not {theme.view_instructor, theme.info} & set(theme.decks)


def test_closing_a_deck_closes_its_tabs_and_cancel_keeps_the_whole_deck_while_a_tab_without_a_deck_stays(window, monkeypatch):
    from slidemage.ui.workspace import center as center_module
    center, state = window.center, window.state
    other = _second_deck(window)
    first = center.tabs.slide_tab
    state.set_deck(other)
    center.open_file(window.root / "SlideMage.bib")
    assert state.deck.name == "second"                              # E3: Compile and the top bar still name it
    center.open_file(other.path)                                    # the deck's source, with edits that are not saved
    center.source.current.editor.insertPlainText("% edit\n")
    monkeypatch.setattr(center_module, "autosave_on", lambda: False)
    second = center.tabs.working_tab(other.path)
    asked = []
    monkeypatch.setattr(center, "_ask_save", lambda name: asked.append(name))      # Cancel
    assert center.close_tab(second) is False
    assert asked == ["second.tex"] and len(center.tabs.working_tabs) == 2 and center.tabs.tab_for(other.path) is not None
    monkeypatch.setattr(center, "_ask_save", lambda name: "discard")
    assert center.close_tab(second) is True
    assert center.tabs.working_tabs == [first] and center.tabs.tab_for(other.path) is None
    assert state.deck.name == "test" and not first.closable
    assert center.tabs.tab_for(window.root / "SlideMage.bib") is not None


def test_a_rescan_follows_an_archived_deck_and_closes_the_working_tab_of_a_deleted_one(window):
    center, state = window.center, window.state
    other = _second_deck(window)
    gone = _second_deck(window, "gone")
    state.set_deck(other)
    center.open_file(other.path)
    state.set_deck(gone)
    center.open_file(gone.path)
    center.tabs.activate(center.tabs.slide_tab)
    window.project.archive_dir.mkdir(exist_ok=True)
    moved = other.path.replace(window.project.archive_dir / other.path.name)
    gone.path.unlink()
    window.reload_decks()
    moved_tab = center.tabs.working_tab(moved)
    assert moved_tab is not None and all(t.context != other.path for t in center.tabs.tabs)   # followed by name
    assert center.tabs.working_tab(gone.path) is None
    assert state.deck.name == "test" and len(center.tabs.working_tabs) == 2


# -- restore at start with contexts (tab-contexts.md step 4) -------------------------------------------------------------

def _reopen(window, monkeypatch):
    window.center.save_tabs()
    reopened = build_window(monkeypatch, ProjectContext.at(window.root))
    reopened.show()
    return reopened


def test_the_working_tabs_and_their_decks_come_back_as_they_were_left(window, monkeypatch):
    center, state = window.center, window.state
    other = _second_deck(window)
    state.set_focused_slide("abd")
    window.slide_list.tree.collapsed.add("Part")
    state.set_deck(other)
    center.open_file(window.root / "SlideMage.bib")
    center.open_file(other.path)
    reopened = _reopen(window, monkeypatch)
    tabs = reopened.center.tabs
    assert [t.kind for t in tabs.tabs] == ["deck", "deck", "file", "file"]
    assert [t.context.stem if t.context else None for t in tabs.tabs] == ["test", "second", "second", None]
    assert tabs.active.path == other.path and reopened.state.deck.name == "second"
    first = tabs.working_tab(next(d.path for d in reopened.decks if d.name == "test"))
    assert first.work.focused_slide == "abd" and first.work.collapsed == ("Part",)
    tabs.activate(first)
    assert reopened.state.deck.name == "test" and reopened.state.focused_slide == "abd"
    assert reopened.slide_list.tree.collapsed == {"Part"}


def test_a_deck_that_is_gone_drops_its_working_tab_on_restore(window, monkeypatch):
    center, state = window.center, window.state
    other = _second_deck(window)
    state.set_deck(other)
    center.open_file(other.path)
    center.save_tabs()
    other.path.unlink()
    reopened = build_window(monkeypatch, ProjectContext.at(window.root))
    reopened.show()
    assert [t.kind for t in reopened.center.tabs.tabs] == ["deck"] and reopened.state.deck.name == "test"


def test_the_save_format_of_the_steps_before_is_restored_with_contexts(window, monkeypatch):
    other = _second_deck(window)
    first = window.state.deck.path.relative_to(window.root).as_posix()
    app_settings.set(window.project, "center_tabs", {"v": 2, "active": 2, "tabs": [
        {"kind": "slide", "deck": first, "mode": "preview"},
        {"kind": "file", "deck": first, "mode": "preview", "path": "slides/abd-EN-Second-current.tex"},
        {"kind": "file", "deck": None, "mode": "source", "path": other.path.relative_to(window.root).as_posix()}]})
    reopened = build_window(monkeypatch, ProjectContext.at(window.root))
    reopened.show()
    tabs = reopened.center.tabs
    assert [t.kind for t in tabs.tabs] == ["deck", "file", "deck", "file"]       # a deck's source brings its working tab
    assert tabs.tab_for(other.path).context == other.path
