# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The center column: which view shows what for the focused slide, the Preview's
states and renders (the renderer is faked), and unsaved edits across slides."""
from __future__ import annotations

from conftest import pause

import time
from types import SimpleNamespace

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from slidemage import alt_images, app_settings, deck_outline, open_path, preview_target, slide_snapshot, slide_templates
from slidemage.deck_scan import Deck, parse_chapters
from slidemage.ui.dialogs import transcript_preview
from slidemage.ui import layout_settings
from slidemage.ui.kit.theme import ThemeManager
from slidemage.ui.workspace import preview_view, render_check, source_file
from slidemage.ui.workspace.center import CENTER_TABS_SETTING, CenterColumn
from slidemage.ui.workspace.state import SETTINGS_KEY, WorkspaceState


FRAME = "\\begin{standardframe}{%s}\nText\n\\end{standardframe}\n"
DECK = (
    "\\documentclass{beamer}\n\\input{SlideMage_template_acme-two}\n\\begin{document}\n"
    "\\section{Part}\n\\slide{aaa-EN-One}\n\\slideversion{bbb-EN-Two}{1-0-0}\n"
    "\\conditionalslide[instructor]{ccc-DE-Drei}\n\\end{document}\n")


class FakeApp:
    """What the center needs of the window."""

    def __init__(self, project):
        self.project = project
        self.theme = ThemeManager()
        self.logged = []

    def log(self, line):
        self.logged.append(line)

    def open_slide_editor(self, path, on_saved=None, line=None, **kwargs):
        self.center.open_file(path, on_saved, line, **kwargs)

    def after_version_updates(self, _paths):
        self.center.refresh()

    def refresh_open_deck_editors(self):
        pass


@pytest.fixture
def project(tmp_path, monkeypatch):
    slides = tmp_path / "slides"
    slides.mkdir()
    (slides / "aaa-EN-One-current.tex").write_text("\\setSlideVersion{1-1-0}\n" + FRAME % "First", encoding="utf-8")
    (slides / "bbb-EN-Two-current.tex").write_text(FRAME % "Second now", encoding="utf-8")
    (slides / "bbb-EN-Two-v1-0-0.tex").write_text("\\setSlideVersion{1-0-0}\n" + FRAME % "Second then", encoding="utf-8")
    (slides / "ccc-DE-Drei-current.tex").write_text(FRAME % "Dritte", encoding="utf-8")
    monkeypatch.setattr(alt_images, "load_slide_notes", lambda _ctx: {})
    monkeypatch.setattr(slide_templates, "render_template", lambda root=None: "acme")
    return slides


@pytest.fixture
def deck(tmp_path):
    return Deck(name="course", path=tmp_path / "course.tex", archived=False, text=DECK, supports_version=True,
                uses_biblatex=False, preamble_end=DECK.index("\\begin{document}") + len("\\begin{document}"),
                chapters=parse_chapters(DECK), output_folders={})


@pytest.fixture
def renders(tmp_path, monkeypatch):
    """preview_target's two renderers, replaced by recorders that write a small 16:9 PDF."""
    pdf = tmp_path / ".temp" / "render.pdf"
    pdf.parent.mkdir(exist_ok=True)
    doc = pymupdf.open()
    doc.new_page(width=320, height=180)
    doc.save(pdf)
    doc.close()
    calls = []

    def fake(kind):
        def render(target, *args, **kwargs):
            calls.append((kind, target.id_slug, args, kwargs))
            if calls[-1][3].get("fail"):
                raise RuntimeError("boom")
            return pdf
        return render

    # Exercise preview rasterization; GUI state tests do not need full-HD rasterization.
    monkeypatch.setattr(slide_snapshot, "FULL_SIZE", (160, 90))
    monkeypatch.setattr(preview_target, "render", fake("saved"))
    monkeypatch.setattr(preview_target, "render_text", fake("buffer"))
    monkeypatch.setattr(preview_view.slide_preview, "open_pdf", lambda path: calls.append(("open", path)))
    return calls


@pytest.fixture
def center(qapp, project, deck, monkeypatch, ctx):
    monkeypatch.setattr(render_check, "confirm_render", lambda *a, **k: True)
    app = FakeApp(ctx)
    state = WorkspaceState(ctx)
    center = CenterColumn(app, state)
    app.center = center
    state.set_deck(deck)
    yield center
    center.preview._dispose()
    center.preview._display_executor.shutdown(wait=True, cancel_futures=True)
    center.preview._prefetch_executor.shutdown(wait=True, cancel_futures=True)


@pytest.fixture
def held_autosave(monkeypatch):
    """An unsaved buffer must not autosave (1.5 s) while wait_idle() runs. List it before `center`: the delay is read when a source file is made."""
    monkeypatch.setattr(source_file, "AUTOSAVE_DELAY_MS", 10 * 60 * 1000)


def wait_idle(center):
    """Until the Preview has rendered, its render's record is written and the check after it has run."""
    preview = center.preview

    def recording():
        done = getattr(preview._last_request, "done", None)
        return done is not None and not done.is_set()

    deadline = time.monotonic() + 5
    recorded = False
    idle_since = None                    # a render starts on a later turn of the event loop: idle must last a moment
    while time.monotonic() < deadline:
        pause(10)
        recorded = recorded or recording()
        if preview._busy or bool(preview.model.lookups.slots) or recording():
            idle_since = None
        else:
            idle_since = idle_since or time.monotonic()
            if time.monotonic() - idle_since >= 0.06:
                break
        QApplication.processEvents()
        time.sleep(0.01)
    if recorded:                         # the check runs on the next poll of _check_when_recorded (every 50 ms)
        end = time.monotonic() + 0.15
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
    assert not preview._busy and not recording()


def link_german(project):
    english = project / "aaa-EN-One-current.tex"
    english.write_text("%% DE translation: ddd-DE-Eins\n" + english.read_text())
    german = project / "ddd-DE-Eins-current.tex"
    german.write_text("%% Translation of: aaa-EN-One\n\\setSlideVersion{7-0-2}\n" + FRAME % "Erste")
    return english, german


def test_language_switch_changes_editor_preview_details_and_keeps_both_buffers(center, project):
    english, german = link_german(project)
    state = center.state
    state.set_mode("split")
    state.set_focused_slide("aaa")
    center.source.current.editor.insertPlainText("% English draft\n")
    state.set_language("DE")
    assert center.source.current.path == german and center.path == german
    assert center.preview._target.id_slug == "ddd-DE-Eins"
    assert center.preview._row.title == "Erste"
    center.source.current.editor.insertPlainText("% Deutscher Entwurf\n")
    state.set_mode("details")
    assert center.details._id_slug == "ddd-DE-Eins" and center.details.current_path == german
    state.set_language("EN")
    state.set_mode("source")
    assert center.source.current.path == english
    assert "% English draft" in center.source.current.editor.text()
    state.set_language("DE")
    assert "% Deutscher Entwurf" in center.source.current.editor.text()
    # Each was saved when the other language was shown.
    assert "% English draft" in english.read_text() and "% Deutscher Entwurf" in german.read_text()
    assert not center.is_dirty(english) and not center.is_dirty(german)


def test_saving_renders_only_the_active_language_when_the_page_is_visible_and_a_source_render_shows_it(center, project, renders):
    english, german = link_german(project)
    before = english.read_bytes()
    center.state.set_focused_slide("aaa")
    center.state.set_mode("split")
    center.state.set_language("DE")
    center.source.current.editor.insertPlainText("% German saved edit\n")
    assert center.source.save()
    wait_idle(center)
    assert "% German saved edit" in german.read_text() and english.read_bytes() == before
    assert [c[0:2] for c in renders] == [("buffer", "ddd-DE-Eins")] and page(center).pixmap is not None
    center.state.set_mode("source")  # no page to show: no render
    center.source.current.editor.insertPlainText("% again ")
    assert center.source.save()
    wait_idle(center)
    assert len(renders) == 1
    center.source.render_requested.emit()          # a render asked from the Source view shows the page, in this language
    wait_idle(center)
    assert center.state.mode == "split" and renders[1][0:2] == ("buffer", "ddd-DE-Eins") and "% again" in renders[1][2][0]


def page(center):
    return center.preview._page


def chip_texts(center):
    layout = center.preview._chips
    return [layout.itemAt(i).widget()._label.text() for i in range(layout.count()) if layout.itemAt(i).widget()]


def test_an_outdated_translation_shows_a_chip(center, project, monkeypatch):
    from slidemage import slide_language

    state = center.state
    state.set_focused_slide("bbb")
    link = slide_language.TranslationLink("bbb-DE-Zwei", "DE", project / "bbb-DE-Zwei-current.tex", False, True)
    monkeypatch.setattr(preview_view, "translation_group", lambda _ctx, id_slug, **_kw: [link])
    center.preview._refresh()
    assert chip_texts(center) == ["Deck stays on v1.0.0", "Translation outdated", "EN + DE"]
    monkeypatch.setattr(preview_view, "translation_group", lambda _ctx, id_slug, **_kw: [])
    center.preview._refresh()
    assert "Translation outdated" not in chip_texts(center)


# -- modes and what each view shows ------------------------------------------------

def test_opening_the_focused_slide_keeps_the_occurrence_the_list_focused(center, project, tmp_path):
    from dataclasses import replace
    from slidemage import deck_outline
    state = center.state
    text = DECK.replace("\\slide{aaa-EN-One}\n", "\\slide{aaa-EN-One}\n\\slide{aaa-EN-One}\n")
    state.set_deck(replace(state.deck, text=text, chapters=parse_chapters(text)))
    slots = [r for r in deck_outline.resolve_slots(state.project, state.deck, state.view, state.language)
             if r.slot.matches("aaa")]
    assert len(slots) == 2 and slots[0].frame_number != slots[1].frame_number
    state.set_mode("preview")
    shown, emitted = [], []
    real = center.preview.show_slide
    center.preview.show_slide = lambda target, *args: (shown.append(target), real(target, *args))[1]
    state.focused_slide_changed.connect(emitted.append)
    state.set_focused_slide("aaa", occurrence_key=slots[1].key)      # the press
    center.open_file(project / "aaa-EN-One-current.tex", keep_mode=True)      # the release
    assert state.focused_occurrence == slots[1].key and state.mode == "preview"
    assert emitted == ["aaa"]
    assert {t.frame_number for t in shown} == {slots[1].frame_number}
    assert center._focused_row().frame_number == slots[1].frame_number
    center.open_file(project / "aaa-EN-One-current.tex")                      # Enter: Source of that occurrence
    assert state.mode == "source" and state.focused_occurrence == slots[1].key and emitted == ["aaa"]
    center.open_file(project / "ccc-DE-Drei-current.tex")                     # another slide is focused as before
    assert state.focused_slide == "ccc" and state.focused_occurrence is None


def test_a_file_that_is_renamed_meanwhile_is_forgotten(center, project):
    center.state.set_mode("source")
    center.state.set_focused_slide("aaa")
    (project / "aaa-EN-One-current.tex").rename(project / "aaa-EN-Uno-current.tex")
    center.refresh()
    assert center.source.current is None


# -- the preview ----------------------------------------------------------------------

def test_the_chips_say_what_the_page_is_not_showing(center, renders):
    state = center.state
    state.set_focused_slide("bbb")
    assert chip_texts(center) == ["Deck stays on v1.0.0", "EN"]
    state.set_focused_slide("ccc")
    assert chip_texts(center) == ["No EN version", "DE"]       # a German slide while editing English
    state.set_language("DE")
    assert chip_texts(center) == ["DE"]
    state.set_view("during-course")
    assert chip_texts(center) == ["Hidden in During course", "DE"]
    state.set_view("after-course")                    # a slide the view does not typeset says so and offers no render
    assert "not typeset in the After course view" in page(center).message
    assert not page(center).render_button.isVisibleTo(center) and renders == []


def test_a_failed_render_is_reported_and_can_be_repeated(center, renders, monkeypatch):
    center.state.set_focused_slide("aaa")
    original = preview_target.render_text
    monkeypatch.setattr(preview_target, "render_text", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom: no PDF")))
    center.preview.render_now()
    wait_idle(center)
    assert center.preview._status_chip.text() == "Render failed" and "boom" in center.preview._error_label.text()
    center.state.set_view("during-course")                  # the failure belongs to the view it happened in
    assert not center.preview._error
    center.state.set_view("instructor")
    monkeypatch.setattr(preview_target, "render_text", original)
    center.preview.render_now()
    wait_idle(center)
    assert not center.preview._error and page(center).pixmap is not None


FONT_ERROR = ('! Package fontspec Error:\n(fontspec)                The font "TeX Gyre Termes" cannot be found; this\n'
              '(fontspec)                may be but usually is not a fontspec bug.')


def test_a_render_that_lacks_a_font_offers_to_fix_it(center, renders, monkeypatch):
    from slidemage.ui import font_fix_ui
    center.state.set_focused_slide("aaa")
    monkeypatch.setattr(preview_target, "render_text", lambda *a, **k: (_ for _ in ()).throw(RuntimeError(FONT_ERROR)))
    center.preview.render_now()
    wait_idle(center)
    assert center.preview._status_chip.text() == "Font missing"
    assert center.preview._fix_fonts.isVisibleTo(center)
    asked = []
    monkeypatch.setattr(font_fix_ui, "fix", lambda parent, names, say, then=None: asked.append((names, then)))
    center.preview._fix_fonts.click()
    assert asked and asked[0][0] == ["TeX Gyre Termes"] and asked[0][1] == center.preview.render_now
    center.state.set_view("during-course")                  # no error in this view: no button
    assert not center.preview._fix_fonts.isVisibleTo(center)


@pytest.mark.parametrize("button", ["page", "status", "footer"])
def test_the_syntax_check_can_stop_a_render_whichever_button_starts_it(center, renders, monkeypatch, button):
    center.state.set_focused_slide("aaa")
    asked = []
    monkeypatch.setattr(render_check, "confirm_render", lambda *args, **kw: asked.append(args[3]) or False)
    preview = center.preview
    if button == "status":                          # shown for a picture older than its source
        preview._status_button.setVisible(True)
    {"page": page(center).render_button, "status": preview._status_button,
     "footer": preview._render._main}[button].click()
    assert asked == ["aaa-EN-One-current.tex (saved file)"] and renders == [] and not preview._busy


def test_the_render_menu_offers_open_and_render_entries_and_the_last_pdf(center, renders):
    center.state.set_focused_slide("aaa")
    entries = {e[1]: e for e in center.preview._menu._entries if e[0] == "item"}
    assert list(entries) == ["open_pdf", "presenter", "buffer", "all_buffer", "all_saved", "transcript", "force"]
    assert [e[1] for e in center.preview._menu._entries if e[0] == "header"] == ["Open", "Render"]
    assert not entries["open_pdf"][6]                        # nothing rendered yet
    center.preview.render_now()
    wait_idle(center)
    assert [e for e in center.preview._menu._entries if e[0] == "item" and e[1] == "open_pdf"][0][6]
    center.preview._on_menu("open_pdf")
    wait_idle(center)
    assert renders[-1][0] == "open"


def test_a_presenter_render_opens_the_viewer_instead_of_the_page(center, renders):
    center.state.set_focused_slide("aaa")
    center.preview.render_buffer(presenter=True)
    wait_idle(center)
    assert renders[0][3]["presenter"] and renders[1][0] == "open"
    assert page(center).pixmap is None


def test_the_preview_never_renders_the_buffer_of_another_slide(center, renders):
    """Source view on slide aaa, then Preview mode on another slide: Render must use that slide's file."""
    state = center.state
    state.set_mode("split")
    state.set_focused_slide("aaa")
    state.set_mode("preview")
    state.set_focused_slide("ddd")
    assert center.source.current is not None                     # still the earlier slide
    assert center._preview_buffer() is None
    assert not center.preview._status_draft


def test_a_source_with_errors_is_not_rendered_after_a_save(center, renders, monkeypatch, project):
    center.state.set_mode("split")
    center.state.set_focused_slide("aaa")
    center.source.current.editor.insertPlainText("\\begin{standardframe}{x}{oops")
    assert center.source.save()
    wait_idle(center)
    assert renders == []


def test_the_transcript_of_the_buffer_opens_in_a_preview_sheet(center, monkeypatch):
    center.state.set_focused_slide("aaa")
    asked = []

    def generate(ctx, text, bare, view, language):
        asked.append((bare, view, language))
        return SimpleNamespace(undescribed=True)

    monkeypatch.setattr(transcript_preview.transcript, "generate_single_slide", generate)
    monkeypatch.setattr(transcript_preview.transcript, "to_html", lambda result, title: f"<h1>{title}</h1>")
    shown = []

    class Sheet:
        def __init__(self, parent, title, html):
            shown.append((title, html))

        def exec(self):
            shown.append("exec")

    monkeypatch.setattr(transcript_preview, "TranscriptPreviewSheet", Sheet)
    center.preview.render_transcript()
    assert asked == [("aaa", center.state.view, "en")]
    assert shown == [("Transcript: aaa-EN-One", "<h1>Transcript preview: aaa-EN-One</h1>"), "exec"]
    assert any("undescribed image" in line for line in center.app.logged)


# -- details ----------------------------------------------------------------------------

def test_details_follow_the_focused_slide(center):
    from PySide6.QtWidgets import QLabel

    state = center.state
    state.set_mode("details")
    state.set_focused_slide("ccc")
    texts = [label.text() for label in center.details.findChildren(QLabel)]
    assert "Dritte" in texts and "ccc-DE-Drei-current.tex" in texts and "standardframe" in texts
    assert "Visibility in this deck" not in texts and "Versions" not in texts   # side panels now
    state.set_focused_slide(None)
    assert [label.text() for label in center.details.findChildren(QLabel)] == [
        "Select a slide in the list. Click it to open its source."]


def test_moving_a_slide_with_edits_that_cannot_be_saved_is_refused(center, project, monkeypatch):
    state = center.state
    state.set_mode("source")
    state.set_focused_slide("ccc")
    center.source.current.editor.insertPlainText("edit ")
    path = project / "ccc-DE-Drei-current.tex"
    path.write_text(path.read_text(encoding="utf-8") + "% elsewhere\n", encoding="utf-8")   # so the edit is in conflict
    state.set_mode("details")
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: told.append(args[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: pytest.fail("must not ask"))
    details = center.details
    details._rename()
    details._delete()
    assert len(told) == 2 and (project / "ccc-DE-Drei-current.tex").exists()


def test_duplicate_rename_and_delete_go_through_the_slide_sheets_and_slide_rename(center, project, monkeypatch):
    from slidemage import slide_rename
    from slidemage.ui.workspace import details_view

    calls = []
    monkeypatch.setattr(slide_rename, "count_references", lambda _ctx, id_slug: 2)
    monkeypatch.setattr(slide_rename, "deck_names_referencing", lambda _ctx, id_slug: ["course"])
    monkeypatch.setattr(slide_rename, "rename_slide_slug", lambda _ctx, old, slug, _warnings=None: calls.append(("slug", old, slug)) or "ccc-DE-Drie")
    monkeypatch.setattr(slide_rename, "delete_slide_id",
                        lambda _ctx, id_slug, warnings=None: calls.append(("delete", id_slug)) or {"files_removed": 1, "deck_references_removed": 2})
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(details_view.QInputDialog, "getText", lambda *a, **k: ("Drie", True))
    refreshed = []
    center.app.refresh_open_deck_editors = lambda: refreshed.append(True)
    center.state.set_mode("details")
    center.state.set_focused_slide("ccc")
    details = center.details
    requested = []
    center.duplicate_requested.connect(requested.append)
    details._duplicate()                                        # opens the add-slide sheet on the slide
    assert requested == ["ccc-DE-Drei"]
    details._rename()
    details._delete()
    assert calls == [("slug", "ccc-DE-Drei", "Drie"), ("delete", "ccc-DE-Drei")]
    assert refreshed == [True] * 2 and center.state.focused_slide is None


def test_a_lint_issue_opens_its_file_at_its_line(center, project):
    from slidemage import latex_lint

    issue = latex_lint.LintIssue(latex_lint.CHECKS[0][0], "m", 3, "ccc-DE-Drei-current.tex", project / "ccc-DE-Drei-current.tex")
    render_check.open_issue_in_editor(center.app, issue)
    assert center.source.current.path == issue.path
    assert center.source.current.editor.textCursor().blockNumber() == 2


def test_an_unsaved_draft_offers_to_render_the_buffer_not_the_saved_file(held_autosave, center, renders):
    """Regression: a further edit to an already dirty rendered draft must mark its preview stale."""
    center.state.set_focused_slide('aaa')
    center.state.set_mode('split')
    center.source.current.editor.insertPlainText('% a draft, never saved\n')
    pause(300)
    wait_idle(center)
    preview = center.preview
    assert 'Unsaved edits' in preview._status_chip.text()
    assert preview._status_button.text().startswith('Render draft')
    assert not preview._status_button.isHidden()
    assert not renders  # noticing a draft never compiles
    preview._status_button.click()
    wait_idle(center)
    assert preview._record is not None and not preview._status_draft
    assert len(renders) == 1 and 'a draft, never saved' in str(renders[0])
    assert center.source.current.dirty
    center.source.current.editor.insertPlainText('% a second edit while still dirty\n')
    pause(200)
    wait_idle(center)
    assert preview._status_draft
    assert len(renders) == 1  # status refresh never compiles on a keystroke


def test_split_divider_share_is_remembered_and_double_click_resets_it(center):
    from slidemage.ui import layout_settings
    from slidemage.ui.workspace import center as center_mod

    center.resize(1600, 700)
    center.show()
    center.state.set_mode("split")
    split = center._split
    split.setSizes([900, 600])
    split.splitterMoved.emit(900, 1)
    assert layout_settings.get(center_mod.SPLIT_SETTING) == pytest.approx(0.6, abs=0.02)

    center.state.set_mode("preview")
    center.state.set_mode("split")   # entering Split again keeps the dragged share
    source, preview = split.sizes()
    assert source / (source + preview) == pytest.approx(0.6, abs=0.02)

    split.reset_requested.emit()
    source, preview = split.sizes()
    assert source / (source + preview) < 0.59   # back towards half (the views' minimum widths may hold it a little)
    assert layout_settings.get(center_mod.SPLIT_SETTING) == 0.5


# -- the language chip jumps to the translation partner ------------------------------

def language_chip(center):
    layout = center.preview._chips
    return next(w for w in (layout.itemAt(i).widget() for i in range(layout.count()))
                if w is not None and w._icon.text() == "language")


def test_the_language_chip_shows_the_german_version_and_back_without_touching_the_top_bar(center, project, renders):
    english, german = link_german(project)
    state = center.state
    state.set_mode("preview")
    state.set_focused_slide("aaa")
    chip = language_chip(center)
    assert chip.text() == "EN + DE" and chip.focusPolicy() == Qt.FocusPolicy.TabFocus
    center.preview.show()
    chip.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(chip, Qt.Key.Key_Return)                         # a keyboard button
    assert state.language == "EN" and state.mode == "preview"       # one slide: the top bar and the mode stay
    assert center.path == german and state.focused_slide == "ddd"
    assert center.preview._target.id_slug == "ddd-DE-Eins" and center.preview._target.frame_number == 1
    assert center.preview.language == "DE" and center.preview._row.call.id_slug == "aaa-EN-One"
    assert center.preview._target.preamble_text == center.state.deck.preamble_text      # in the deck's theme, not alone
    back = language_chip(center)
    assert back.text() == "DE + EN"
    center.preview.render_now()
    wait_idle(center)
    assert renders[-1][1] == "ddd-DE-Eins" and renders[-1][2][1:3] == ("instructor", "DE")
    back.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(back, Qt.Key.Key_Space)
    assert center.path == english and state.focused_slide == "aaa" and state.language == "EN"
    assert center.preview._target.id_slug == "aaa-EN-One" and center.preview.language == "EN"


def test_the_language_chip_works_for_a_slide_outside_the_deck(center, project):
    english, german = link_german(project)
    deck = center.state.deck
    center.state.set_deck(None)
    center.open_file(english, keep_mode=True)
    assert language_chip(center).text() == "EN + DE"
    language_chip(center).clicked.emit()
    assert center.path == german and center.preview._row is None and center.preview._target.id_slug == "ddd-DE-Eins"
    assert language_chip(center).text() == "DE + EN"
    center.state.set_deck(deck)


def test_a_partner_that_is_gone_is_said_so(center, project):
    english, german = link_german(project)
    center.state.set_focused_slide("aaa")
    messages = []
    center.app.toast = SimpleNamespace(show_message=messages.append)
    german.unlink()
    center.preview._show_partner(german)
    assert len(messages) == 1 and "ddd-DE-Eins-current.tex is missing" in messages[0]
    assert center.path == english


@pytest.fixture
def asked(center, monkeypatch):
    """The questions asked when leaving a changed slide; `answer` is what each one returns."""
    from slidemage.ui.workspace import center as center_module

    calls, updated = [], []
    answer = {"update": False, "stop": False}

    def ask(_parent, slide_id, version):
        calls.append((slide_id, version))
        return answer["update"], answer["stop"]

    monkeypatch.setattr(center_module, "ask_update_on_leave", ask)
    monkeypatch.setattr(center, "revise", lambda action, paths: updated.extend(paths))
    return SimpleNamespace(calls=calls, updated=updated, answer=answer)


def leave_after_editing(center, slide="aaa", to="ccc", edit=True):
    state = center.state
    state.set_mode("source")
    state.set_focused_slide(slide)
    if edit:
        center.source.current.editor.insertPlainText("edit ")
    state.set_focused_slide(to)
    QApplication.processEvents()


def ask_on_leave(center, on=True):
    from slidemage import app_settings, slide_versioning
    app_settings.set(center.state.project, slide_versioning.ASK_ON_LEAVE_SETTING_KEY, on)


def test_leaving_an_edited_slide_asks_about_update_version_before_the_new_slide_is_shown(center, project, asked, monkeypatch):
    from slidemage.ui.workspace import center as center_module

    ask_on_leave(center)
    seen = []

    def ask(_parent, slide_id, version):
        seen.append((slide_id, version, center.state.focused_slide, center.path))   # what is on show while the question is up
        return True, False

    monkeypatch.setattr(center_module, "ask_update_on_leave", ask)
    leave_after_editing(center)
    assert "1-1-0+" in (project / "aaa-EN-One-current.tex").read_text()
    assert seen == [("aaa", (1, 1, 0), "aaa", project / "aaa-EN-One-current.tex")]    # still the slide being left
    assert center.state.focused_slide == "ccc"                         # shown after the answer
    assert asked.updated == [project / "aaa-EN-One-current.tex"]       # the version itself follows the switch


def test_leaving_asks_only_after_edits_with_the_setting_on_and_dont_ask_again_turns_it_off(center, asked):
    from slidemage import app_settings, slide_versioning

    leave_after_editing(center)                            # off by default
    assert asked.calls == []
    ask_on_leave(center)
    leave_after_editing(center, edit=False)                # only looked at: its "+" is from before
    assert asked.calls == []
    leave_after_editing(center)                            # edited: asked, "Not now"
    leave_after_editing(center, edit=False)                # not asked again for that visit's edits
    assert len(asked.calls) == 1 and asked.updated == []
    asked.answer["stop"] = True                            # "Don't ask again" turns the setting off
    leave_after_editing(center)
    assert len(asked.calls) == 2
    assert app_settings.get(center.state.project, slide_versioning.ASK_ON_LEAVE_SETTING_KEY) is False
    leave_after_editing(center)
    assert len(asked.calls) == 2


def test_closing_asks_about_the_slide_still_on_show_and_those_left_before_only_with_the_setting(center, project, asked):
    state = center.state
    state.set_mode("source")
    state.set_focused_slide("aaa")
    center.source.current.editor.insertPlainText("edit ")
    center.source.flush_all()                              # the close saves first
    center.offer_versions_on_close()                       # off by default: nothing asked
    assert asked.calls == []
    ask_on_leave(center)
    center.source.current.editor.insertPlainText("more ")
    center.source.flush_all()
    asked.answer["update"] = True
    center.offer_versions_on_close()                       # aaa is still on show, and is asked about
    assert asked.calls == [("aaa", (1, 1, 0))] and asked.updated == [project / "aaa-EN-One-current.tex"]
    center.offer_versions_on_close()                       # once per visit
    assert len(asked.calls) == 1


def click(center, project, slide, name, **kwargs):
    """The slide list's click: the press focuses the row, the release opens its file (keeping the mode)."""
    center.state.set_focused_slide(slide)
    center.open_file(project / name, keep_mode=True, **kwargs)


def count_shows(center):
    shown = []
    real = center.preview.show_slide
    center.preview.show_slide = lambda *args: (shown.append(args[0]), real(*args))[1]
    return shown


def test_opening_in_preview_with_a_line_or_a_callback_still_builds_the_editor(center, project, tmp_path):
    center.state.set_mode("preview")
    center.open_file(project / "ccc-DE-Drei-current.tex", keep_mode=True, line=2)
    file = center.source.file_for(project / "ccc-DE-Drei-current.tex")
    assert file is not None and file.editor.textCursor().blockNumber() == 1 and center.state.mode == "preview"
    saved = []
    center.open_file(project / "aaa-EN-One-current.tex", saved.append, keep_mode=True)
    file = center.source.file_for(project / "aaa-EN-One-current.tex")
    assert file is not None and file.on_saved == saved.append and center.state.mode == "preview"
    file.editor.insertPlainText("x ")
    assert file.write_now()
    assert len(saved) == 1 and saved[0][0].startswith("\\setSlideVersion")      # the previous text


def test_edits_pending_in_the_source_view_are_written_to_their_slide_by_a_preview_click(center, project, asked):
    ask_on_leave(center)
    center.state.set_mode("source")
    center.state.set_focused_slide("aaa")
    center.source.current.editor.insertPlainText("edit ")           # waiting for its autosave
    center.state.set_mode("preview")
    ccc_before = (project / "ccc-DE-Drei-current.tex").read_text()
    shown = count_shows(center)
    click(center, project, "ccc", "ccc-DE-Drei-current.tex")
    assert len(shown) == 1 and shown[0].id_slug == "ccc-DE-Drei" and center.state.mode == "preview"   # shown once
    assert "edit " in (project / "aaa-EN-One-current.tex").read_text()      # written, not lost
    assert (project / "ccc-DE-Drei-current.tex").read_text() == ccc_before   # and not to the new slide
    assert center.source.file_for(project / "ccc-DE-Drei-current.tex") is None
    QApplication.processEvents()
    assert asked.calls == [("aaa", (1, 1, 0))]                      # the Update Version offer still runs
    center.state.set_mode("source")
    center.state.set_focused_slide("aaa")
    assert "edit " in center.source.current.editor.text() and not center.source.current.dirty


def resolved(center):
    """What the slide list does after a rebuild: publish the deck's resolved outline on the state."""
    state = center.state
    state.outline = deck_outline.resolve_outline(state.project, state.deck, state.view, state.language)
    return state.outline


def test_selection_in_the_center_reuses_the_resolved_outline(center, resolutions):
    state = center.state
    state.set_mode("preview")
    outline = resolved(center)
    state.set_focused_slide("aaa", occurrence_key=outline.rows[0].key)
    resolutions.reset()
    for row in outline.rows[1:]:
        state.set_focused_slide(row.call.id, occurrence_key=row.key)
        assert center._focused_row() is row and center.preview._row is row
        assert center.preview._target.occurrence_key == row.key
        assert center.preview._target.presenter_frame_number == outline.instructor_frames[row.key]
    assert center._neighbor_targets()
    assert (resolutions.slots, resolutions.outlines, resolutions.scans) == (0, 0, 0)


def test_the_neighbors_of_a_german_slide_resolve_the_deck_once_not_on_every_refresh(center, resolutions):
    # Profiled in the app (v8.52.0): in German every Preview refresh resolved every slot of the deck six times on
    # the GUI thread, for the Instructor frame numbers of the neighbors.
    state = center.state
    state.set_mode("preview")
    state.set_language("DE")
    outline = resolved(center)
    state.set_focused_slide(outline.rows[0].call.id, occurrence_key=outline.rows[0].key)
    resolutions.reset()
    first = center._neighbor_targets()
    assert first and resolutions.slots <= 1
    for _ in range(5):
        assert center._neighbor_targets() is first
    state.set_focused_slide(outline.rows[1].call.id, occurrence_key=outline.rows[1].key)
    assert center._neighbor_targets() and resolutions.slots <= 1      # another slide: the English frames are kept


def test_a_deck_edit_is_seen_by_the_center(center, deck):
    from dataclasses import replace

    state = center.state
    state.set_mode("preview")
    resolved(center)
    state.set_focused_slide("aaa")
    assert center.preview._target.position == 1
    text = deck.text.replace("\\section{Part}\n", "\\section{Part}\n\\slide{ccc-DE-Drei}\n")
    state.set_deck(replace(deck, text=text, chapters=parse_chapters(text)))      # a rescan of the open deck: no signal
    assert state.current_outline() is None
    center.refresh()
    assert center.preview._target.position == 2


def test_a_saved_title_or_translation_header_is_seen_by_the_center_at_once(center, project):
    state = center.state
    state.set_mode("split")
    state.set_focused_slide("aaa")
    resolved(center)
    assert center.preview._row.title == "First" and state.current_outline() is not None
    editor = center.source.current.editor
    editor.replace_all_text(editor.text().replace("First", "Retitled"))
    assert center.source.current.write_now()                      # the autosave: the list's rebuild comes later
    assert state.current_outline() is None
    center.refresh()
    assert center.preview._row.title == "Retitled"
    resolved(center)
    german = project / "ddd-DE-Eins-current.tex"
    german.write_text("%% Translation of: aaa-EN-One\n" + FRAME % "Erste")
    editor.replace_all_text("%% DE translation: ddd-DE-Eins\n" + editor.text())
    assert center.source.current.write_now()
    state.set_language("DE")
    assert center.preview._target.id_slug == "ddd-DE-Eins" and center.preview._row.title == "Erste"


def panel_edit(text):
    return text + "% from a panel\n"


def test_a_panel_edit_of_the_slide_left_is_written_and_the_source_view_stays_on_the_new_slide(center, project):
    aaa, ccc = project / "aaa-EN-One-current.tex", project / "ccc-DE-Drei-current.tex"
    center.state.set_mode("preview")
    center.state.set_focused_slide("aaa")
    ccc_before = ccc.read_text()
    center.state.set_focused_slide("ccc")                                # the focus has left aaa already
    assert center.edit_slide_text(aaa, panel_edit)
    assert "% from a panel" in aaa.read_text() and ccc.read_text() == ccc_before   # aaa is written, ccc is not
    assert center.source.file_for(aaa) is None and center.source.file_for(ccc) is None   # no editor stays behind
    assert center.source.current is None and not center.state.dirty
    center.state.set_mode("source")
    shown = center.source.current
    assert shown.path == ccc and "Dritte" in shown.editor.text()
    assert center.edit_slide_text(aaa, panel_edit)                      # again, with the new slide's editor on show
    assert center.source.current is shown


def test_a_panel_edit_stays_in_its_buffer_when_the_file_cannot_be_written(center, project):
    aaa = project / "aaa-EN-One-current.tex"
    center.state.set_mode("source")
    center.state.set_focused_slide("aaa")
    center.source.current.editor.insertPlainText("typed ")
    aaa.write_text(aaa.read_text(encoding="utf-8") + "% elsewhere\n", encoding="utf-8")      # a change on disk: a conflict
    center.state.set_focused_slide("ccc")                                # aaa stays open: its edit cannot be written
    center.state.set_mode("preview")
    center.state.set_focused_slide("bbb")
    assert center.edit_slide_text(aaa, panel_edit)
    file = center.source.file_for(aaa)
    assert file is not None and file.conflicted and "% from a panel" in file.editor.text()   # kept, not lost
    assert "% from a panel" not in aaa.read_text() and center.is_blocked(aaa) and center.state.dirty
    assert center.source.current.path == project / "ccc-DE-Drei-current.tex"


def test_a_panel_edit_of_a_frozen_version_is_refused_and_leaves_nothing_open(center, project):
    frozen = project / "bbb-EN-Two-v1-0-0.tex"
    before = frozen.read_text()
    center.state.set_mode("preview")
    center.state.set_focused_slide("ccc")
    assert not center.edit_slide_text(frozen, panel_edit)
    assert frozen.read_text() == before and center.source.file_for(frozen) is None


def test_a_panel_edit_of_the_slide_in_the_source_view_is_left_to_its_autosave(center, project):
    aaa = project / "aaa-EN-One-current.tex"
    center.state.set_mode("source")
    center.state.set_focused_slide("aaa")
    assert center.edit_slide_text(aaa, panel_edit)
    file = center.source.current
    assert file.path == aaa and file.dirty and "% from a panel" in file.editor.text()
    assert "% from a panel" not in aaa.read_text()                      # as before: the autosave writes it
    assert file.write_now() and "% from a panel" in aaa.read_text()


def test_a_deck_source_has_a_save_button_while_autosave_is_off(center, project, deck):
    deck.path.write_text(DECK, encoding="utf-8")
    center.state.set_focused_slide("aaa")
    center.open_file(deck.path)
    save = center.source._save_button
    assert save.isHidden()                                              # AutoSave on: it saves by itself
    layout_settings.set(source_file.AUTOSAVE_KEY, False)
    center.source.autosave_changed()
    assert not save.isHidden() and not save.isEnabled()                 # nothing to save yet
    center.source.current.editor.insertPlainText("% mine\n")
    assert save.isEnabled()
    save.click()
    assert "% mine" in deck.path.read_text(encoding="utf-8") and not save.isEnabled()
    center.open_file(project / "aaa-EN-One-current.tex")
    assert save.isHidden()                                              # a slide: its own toolbar, Ctrl+S


def test_with_autosave_on_closing_saves_without_asking(center, project, deck, monkeypatch):
    deck.path.write_text(DECK, encoding="utf-8")
    center.state.set_focused_slide("aaa")
    center.open_file(deck.path)
    center.source.current.editor.insertPlainText("% quick\n")       # its autosave has not run yet
    monkeypatch.setattr(center, "_ask_save", lambda _name: pytest.fail("asked"))
    assert center.close_tab(center.tabs.active) and "% quick" in deck.path.read_text(encoding="utf-8")


@pytest.fixture
def files(center, deck, project):
    """A deck's source and the .bib on disk; the slide `aaa` focused, the Preview on show."""
    deck.path.write_text(DECK, encoding="utf-8")
    bib = center.state.project.bibliography_path
    bib.write_text("@book{a, title={A}}\n", encoding="utf-8")
    center.state.set_focused_slide("aaa")
    center.resize(900, 600)
    center.show()
    return SimpleNamespace(deck=deck.path, bib=bib, aaa=project / "aaa-EN-One-current.tex",
                           ccc=project / "ccc-DE-Drei-current.tex")


def test_a_file_opens_in_a_tab_of_its_own_and_opening_it_again_shows_that_tab(center, files):
    center.open_file(files.deck)
    center.open_file(files.bib)
    assert [t.path for t in center.tabs.tabs] == [None, files.deck, files.bib] and center.tabs.active.path == files.bib
    center.open_file(files.deck)
    assert len(center.tabs.tabs) == 3 and center.tabs.active.path == files.deck and center.path == files.deck
    buttons = center.tab_strip.tab_buttons()
    assert [b.label.full_text() for b in buttons[1:]] == ["course.tex", "SlideMage.bib"]
    assert not buttons[0].close_button.isVisibleTo(buttons[0]) and buttons[1].close_button.isVisibleTo(buttons[1])   # the last working tab has no "x"
    assert [b.property("active") for b in buttons] == [False, True, False]


def test_clicking_a_tab_shows_it_and_the_x_and_the_middle_button_close_it(center, files):
    center.open_file(files.deck)
    center.open_file(files.bib)
    deck_button, bib_button = center.tab_strip.tab_buttons()[1:]
    QTest.mouseClick(deck_button, Qt.MouseButton.LeftButton)
    assert center.path == files.deck
    QTest.mouseClick(center.tab_strip.tab_buttons()[0], Qt.MouseButton.LeftButton)
    assert center.tabs.active is center.tabs.slide_tab and center.state.mode == "preview"
    QTest.mouseClick(bib_button, Qt.MouseButton.MiddleButton)                    # middle button: closes
    assert center.tabs.tab_for(files.bib) is None and len(center.tab_strip.tab_buttons()) == 2
    QTest.mouseClick(center.tab_strip.tab_buttons()[0], Qt.MouseButton.MiddleButton)     # the slide tab has no close
    assert len(center.tabs.tabs) == 2
    QTest.mouseClick(center.tab_strip.tab_buttons()[1].close_button, Qt.MouseButton.LeftButton)
    assert [t.kind for t in center.tabs.tabs] == ["deck"] and center.source.file_for(files.deck) is None


def test_a_slide_focused_from_a_file_tab_shows_the_slide_tab_and_leaves_the_file_open(center, files):
    state = center.state
    state.set_mode("split")
    center.open_file(files.deck)
    state.set_focused_slide("ccc")                      # the slide list's press ...
    assert center.tabs.active is center.tabs.slide_tab and state.mode == "split"
    center.open_file(files.ccc, keep_mode=True)         # ... and its release
    assert center.path == files.ccc and center.tabs.tab_for(files.deck) is not None
    assert center.source.file_for(files.deck) is not None       # held: its buffer is still there
    center.open_file(files.deck)
    center.open_file(files.ccc, keep_mode=True)         # a click on the slide that is focused already
    assert center.tabs.active is center.tabs.slide_tab and center.path == files.ccc and state.mode == "split"


def test_a_slide_the_focus_leaves_from_a_file_tab_is_dropped_as_usual(center, files):
    center.state.set_mode("source")
    center.open_file(files.bib)
    assert center.source.is_held(files.aaa)
    center.state.set_focused_slide("bbb")
    assert center.tabs.active is center.tabs.slide_tab
    assert not center.source.is_held(files.aaa) and center.source.file_for(files.aaa) is None


def test_closing_a_tab_of_the_file_the_slide_tab_shows_asks_nothing_and_keeps_the_edits(center, files, monkeypatch):
    layout_settings.set(source_file.AUTOSAVE_KEY, False)
    monkeypatch.setattr(center, "_ask_save", lambda name: pytest.fail("the slide tab still shows the edits"))
    center.state.set_mode("source")
    center.open_file(files.aaa, tab=True)
    file = center.source.current
    file.editor.insertPlainText("% kept" + chr(10))
    assert center.close_tab(center.tabs.active)
    assert center.tabs.active is center.tabs.slide_tab and center.source.current is file
    assert "% kept" in file.editor.text() and file.dirty


def test_the_chip_of_edits_elsewhere_selects_the_tab_of_a_slide_that_has_one(center, files):
    center.open_file(files.ccc, tab=True)
    tab = center.tabs.active
    center.tabs.activate(center.tabs.slide_tab)
    focused = center.state.focused_slide
    center.source.file_requested.emit(files.ccc)
    assert center.tabs.active is tab and center.state.focused_slide == focused


@pytest.mark.parametrize("answer, kept, on_disk", [
    ("save", False, True), ("discard", False, False), (None, True, False)])
def test_closing_a_tab_with_edits_that_were_not_saved_asks_save_discard_or_cancel(
        center, files, monkeypatch, answer, kept, on_disk):
    layout_settings.set(source_file.AUTOSAVE_KEY, False)
    center.open_file(files.deck)
    tab = center.tabs.active
    center.source.current.editor.insertPlainText("% mine\n")
    asked = []
    monkeypatch.setattr(center, "_ask_save", lambda name: asked.append(name) or answer)
    assert center.close_tab(tab) is not kept
    assert asked == ["course.tex"] and (center.tabs.tab_for(files.deck) is tab) is kept
    assert ("% mine" in files.deck.read_text(encoding="utf-8")) is on_disk
    assert (center.source.file_for(files.deck) is not None) is kept
    if kept:
        assert center.path == files.deck and center.state.mode == "source"
    else:
        assert center.path == files.aaa


def test_closing_returns_to_the_most_recently_used_tab_in_the_mode_it_was_shown_in(center, files):
    state = center.state
    state.set_mode("split")
    center.open_file(files.deck)
    center.open_file(files.bib)
    deck_tab, bib_tab = center.tabs.tab_for(files.deck), center.tabs.tab_for(files.bib)
    center.tabs.activate(deck_tab)                                          # used last: deck, bib, slide
    center.close_tab(deck_tab)
    assert center.tabs.active is bib_tab and center.path == files.bib and state.mode == "source"
    center.close_tab(bib_tab)
    assert center.tabs.active is center.tabs.slide_tab and state.mode == "split" and center.path == files.aaa


def test_a_file_changed_on_disk_in_the_background_is_read_when_its_tab_comes_back_unless_it_has_edits(center, files):
    center.open_file(files.bib)
    bib_file = center.source.current
    center.show_slide_tab()
    files.bib.write_text("@book{a, title={Changed}}\n", encoding="utf-8")
    center.tabs.activate(center.tabs.tab_for(files.bib))
    assert "Changed" in center.source.current.editor.text() and center.source.current is bib_file
    layout_settings.set(source_file.AUTOSAVE_KEY, False)
    center.source.current.editor.insertPlainText("% mine\n")
    center.show_slide_tab()
    files.bib.write_text("@book{a, title={Elsewhere}}\n", encoding="utf-8")
    center.tabs.activate(center.tabs.tab_for(files.bib))
    file = center.source.current
    assert file.dirty and "% mine" in file.editor.text()                # coming back never reloads over edits
    assert not file.write_now(force=True) and file.conflicted           # the save finds the change: the notice asks
    assert "Elsewhere" in files.bib.read_text(encoding="utf-8")


def test_the_save_hook_of_a_deck_source_survives_switching_tabs(center, files):
    before = files.deck.read_bytes().decode()
    seen = []
    center.open_file(files.deck, seen.append)
    file = center.source.current
    center.show_slide_tab()
    center.open_file(files.bib)
    center.open_file(files.deck)                                       # shown again without a hook
    file.editor.insertPlainText("% hand edit\n")
    assert file.write_now() and seen == [(before, files.deck.read_bytes().decode())]
    later = []
    center.open_file(files.deck, later.append)                         # a newer hook replaces it
    file.editor.insertPlainText("% another\n")
    assert file.write_now() and len(later) == 1 and len(seen) == 1


def test_a_file_that_is_no_slide_has_the_source_view_alone_and_stays_open_when_another_slide_is_focused(center, files, monkeypatch):
    state = center.state
    only = []
    center.source_only_changed.connect(only.append)
    rendered = []
    monkeypatch.setattr(center.preview, "render_buffer", lambda: rendered.append(True))
    center.open_file(files.deck)
    assert center.source_only and only == [True]
    for mode in ("preview", "split", "details"):
        state.set_mode(mode)
        assert state.mode == "source" and center.source.isVisibleTo(center) and not center.preview.isVisibleTo(center)
    center.render_buffer()
    assert rendered == []
    assert not center.source.current.is_slide and center.source.file_for(files.deck) is not None
    state.set_focused_slide("ccc")                      # the slide tab comes back, in the mode it had; the deck's tab stays
    assert center.path == files.ccc and state.mode == "preview" and center.tabs.active is center.tabs.slide_tab
    assert only == [True, False] and not center.source_only and center.tabs.tab_for(files.deck) is not None
    center.render_buffer()
    assert rendered == [True]


def test_a_tab_whose_file_is_gone_is_closed_without_asking(center, files, monkeypatch):
    monkeypatch.setattr(center, "_ask_save", lambda _name: pytest.fail("asked"))
    center.open_file(files.deck)
    center.open_file(files.bib)
    center.open_file(files.ccc, tab=True)
    files.bib.unlink()
    files.ccc.unlink()
    center.refresh()
    assert center.tabs.tab_for(files.bib) is None and center.tabs.tab_for(files.ccc) is None
    assert center.tabs.active.path == files.deck
    files.deck.unlink()
    center.refresh()
    assert center.tabs.active is center.tabs.slide_tab and center.path == files.aaa


def test_another_deck_gets_a_working_tab_of_its_own_and_the_first_decks_tabs_stay(center, files, deck):
    from dataclasses import replace
    center.open_file(files.deck)
    first = center.tabs.slide_tab
    other = replace(deck, name="other", path=deck.path.with_name("other.tex"))
    center.app.decks = [deck, other]
    center.state.set_deck(other)                                    # O1: opened from anywhere, its working tab is shown
    second = center.tabs.working_tab(other.path)
    assert center.tabs.active is second and center.tabs.working_tabs == [first, second]
    assert center.tabs.tab_for(files.deck) is not None and center.source.file_for(files.deck) is not None
    assert [t.context for t in center.tabs.tabs] == [deck.path, deck.path, other.path]   # a deck's tabs stay together
    assert center.path is None and center.tabs.slide_tab.closable and second.closable
    center.tabs.activate(first)                                     # back to the first deck: it is the one on show again
    assert center.state.deck.path == deck.path


def test_the_slide_tab_is_named_after_the_slide_and_follows_the_focus(center, files):
    first = center.tab_strip.tab_buttons()[0]
    center.state.set_focused_slide("ccc")
    assert "Dritte" in first.label.full_text()
    center.state.set_focused_slide(None)
    assert first.label.full_text() == "course"          # no slide chosen: the deck's name


def test_showing_a_file_tab_and_coming_back_is_not_leaving_the_slide(center, files, asked):
    ask_on_leave(center)
    center.state.set_mode("source")
    center.source.current.editor.insertPlainText("edit ")
    center.open_file(files.deck)
    center.show_slide_tab()
    QApplication.processEvents()
    assert asked.calls == []                                   # only a change of the slide asks
    center.state.set_focused_slide("ccc")
    QApplication.processEvents()
    assert asked.calls == [("aaa", (1, 1, 0))]


def test_unsaved_edits_of_a_tab_out_of_view_are_counted_and_its_tab_is_shown_for_them(center, files):
    layout_settings.set(source_file.AUTOSAVE_KEY, False)
    center.open_file(files.bib)
    center.source.current.editor.insertPlainText("% mine\n")
    center.show_slide_tab()
    center.open_file(files.deck)
    assert center.state.dirty and [f.path for f in center.source.blocked_files()] == [files.bib]
    center.source._show_other_dirty()                          # the "1 more not saved" chip
    assert center.path == files.bib
    center.source.current.write_now(explicit=True)
    assert not center.state.dirty


def test_releasing_ctrl_ends_the_tab_series(center, files):
    center.open_file(files.deck)
    center.show()
    center.cycle_tabs(1)
    assert center.tabs.cycling
    QTest.keyRelease(center.windowHandle(), Qt.Key.Key_Control)       # as the keyboard does: to the native window
    assert not center.tabs.cycling
    center.hide()


def test_ctrl_tab_cycles_in_most_recently_used_order_and_ctrl_pgdown_in_strip_order(center, files):
    center.open_file(files.deck)
    center.open_file(files.bib)                              # bib, deck, slide
    slide, deck_tab, bib_tab = center.tabs.slide_tab, center.tabs.tab_for(files.deck), center.tabs.tab_for(files.bib)
    center.cycle_tabs(1)
    assert center.tabs.active is deck_tab and center.path == files.deck
    center.cycle_tabs(1)
    assert center.tabs.active is slide and center.state.mode == "preview"
    center.cycle_tabs(-1)
    assert center.tabs.active is deck_tab
    center.end_tab_cycle()
    assert center.tabs.mru[0] is deck_tab
    center.cycle_tabs(1)
    center.end_tab_cycle()
    assert center.tabs.active is bib_tab
    center.step_tab(1)                                       # Ctrl+PgDown and PgUp: strip order, wrapping
    assert center.tabs.active is slide and center.state.mode == "preview"      # past the end of the strip
    center.step_tab(-1)
    assert center.tabs.active is bib_tab                                       # past the start
    center.step_tab(-1)
    assert center.tabs.active is deck_tab


def _row_key(center, slide_id):
    return deck_outline.slide_row(center.state.project, center.state.deck, slide_id, center.state.view,
                                  center.state.language).key


def test_a_slide_opened_in_a_tab_is_a_tab_of_its_own_and_the_focus_stays(center, files, project):
    state = center.state
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    tab = center.tabs.active
    assert tab.kind == "file" and tab.slide and not tab.source_only and not center.source_only
    assert center.path == files.ccc and state.focused_slide == "aaa"          # the focused slide stays
    assert center.tabs.slide_tab.path is None and center._slide_path == files.aaa
    button = center.tab_strip.tab_buttons()[1]
    assert button.label.full_text() == "ccc · Dritte" and button.label.toolTip() == str(files.ccc)
    assert state.mode == "preview"                                           # the mode of the tab it came from
    center.open_file(files.ccc, tab=True)
    assert len(center.tabs.tabs) == 2                                        # never doubled
    center.open_file(files.ccc, line=1, tab=True)
    assert state.mode == "source" and tab.mode == "source"                   # a line to go to needs the Source view


def test_a_hit_in_a_file_that_has_a_tab_selects_it_and_goes_to_the_line(center, files):
    center.open_file(files.ccc, tab=True)
    center.show_slide_tab()
    center.state.set_mode("details")
    center.open_file(files.ccc, line=3, tab=True)
    assert center.tabs.active.path == files.ccc and len(center.tabs.tabs) == 2
    assert center.state.mode == "source" and center.source.current.editor.textCursor().blockNumber() == 2
    files.bib.write_text("@book{a, title={A}}\n@book{b, title={B}}\n@book{c, title={C}}\n", encoding="utf-8")
    center.open_file(files.bib)
    center.show_slide_tab()
    center.open_file(files.bib, line=2)
    assert center.tabs.active.path == files.bib and len(center.tabs.tabs) == 3
    assert center.source.current.editor.textCursor().blockNumber() == 1


def test_two_slide_tabs_preview_each_their_own_slide_as_the_deck_calls_it_or_alone(center, files, project):
    state = center.state
    frozen = project / "bbb-EN-Two-v1-0-0.tex"
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    center.open_file(frozen, tab=True)
    assert state.mode == "source"                                            # a frozen version starts in the Source view
    state.set_mode("preview")
    target, row, _title, _language = center._preview_context()
    assert center.preview.target_path == frozen and row is None and target.source_path == frozen      # alone
    center.tabs.activate(center.tabs.tab_for(files.ccc))
    assert center.preview.target_path == files.ccc
    _target, row, title, _language = center._preview_context()
    assert row is not None and row.call.id == "ccc" and title                  # as the deck calls it
    center.tabs.activate(center.tabs.slide_tab)
    assert center.preview.target_path == files.aaa and state.focused_slide == "aaa"
    center.tabs.activate(center.tabs.tab_for(frozen))
    assert center.preview.target_path == frozen
    assert [b.label.full_text() for b in center.tab_strip.tab_buttons()[1:]] == ["ccc · Dritte", "bbb v1.0.0"]


def test_a_slide_tab_previews_the_occurrence_it_was_opened_from_and_alone_when_the_deck_stops_using_it(center, files, deck):
    from dataclasses import replace
    twice = DECK.replace("\\end{document}", "\\slide{ccc-DE-Drei}\n\\end{document}")
    center.state.set_deck(replace(deck, text=twice, chapters=parse_chapters(twice)))
    rows = [r for r in deck_outline.outline_rows(center.state.project, center.state.deck, center.state.view,
                                                  center.state.language) if r.call.id == "ccc"]
    assert len(rows) == 2 and rows[0].key != rows[1].key
    center.open_file(files.ccc, tab=True, occurrence=rows[1].key)
    assert center._shown_row().key == rows[1].key and center.shown_slide == ("ccc", rows[1].key)
    text = DECK.replace("\\conditionalslide[instructor]{ccc-DE-Drei}\n", "")
    center.state.set_deck(replace(deck, text=text, chapters=parse_chapters(text)))
    assert center.tabs.tab_for(files.ccc) in center.tabs.tabs               # the tab stays
    center.tabs.activate(center.tabs.tab_for(files.ccc))
    target, row, _title, _language = center._preview_context()
    assert row is None and target.source_path == files.ccc and center.preview.target_path == files.ccc
    assert center.shown_slide == ("ccc", None)


def test_each_slide_tab_remembers_its_mode_and_showing_it_does_not_focus_its_slide(center, files):
    state = center.state
    focused = []
    state.focused_slide_changed.connect(focused.append)
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    state.set_mode("split")
    assert center.preview.isVisibleTo(center) and center.source.isVisibleTo(center)
    state.set_mode("details")
    assert center.details._id_slug == "ccc-DE-Drei" and state.focused_slide == "aaa"     # Details follows the tab
    center.tabs.activate(center.tabs.slide_tab)
    assert state.mode == "preview" and center.preview.target_path == files.aaa
    center.tabs.activate(center.tabs.tab_for(files.ccc))
    assert state.mode == "details" and focused == [] and state.focused_slide == "aaa"
    state.set_focused_slide("bbb")                                           # a click in the slide list
    assert center.tabs.active is center.tabs.slide_tab and center.tabs.tab_for(files.ccc) is not None
    center.tabs.activate(center.tabs.tab_for(files.ccc))
    bbb = files.aaa.parent / "bbb-EN-Two-current.tex"
    center.open_file(bbb, keep_mode=True)                                    # the click's release: the slide tab
    assert center.tabs.active is center.tabs.slide_tab and center.path == bbb
    assert center.tabs.tab_for(files.ccc) is not None


def test_the_neighbors_and_the_wheel_are_those_of_the_slide_on_show_and_do_not_move_the_focus_from_a_slide_tab(center, files):
    state = center.state
    on_slide_tab = [row.call.id for _target, row in center._neighbor_targets()]
    assert on_slide_tab[0] == "bbb"                                          # after aaa
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    tab = center.tabs.active
    shown = [row.call.id for _target, row in center._neighbor_targets()]
    assert shown[0] == "bbb" and "aaa" in shown and shown != on_slide_tab    # before ccc, then aaa
    center._go_adjacent(-1)
    center._go_adjacent(1)
    assert center.tabs.active is tab and state.focused_slide == "aaa"
    frozen = files.aaa.parent / "bbb-EN-Two-v1-0-0.tex"
    center.open_file(frozen, tab=True)
    assert center._neighbor_targets() == []                                 # alone: no deck neighbors
    center.tabs.activate(center.tabs.slide_tab)
    center._go_adjacent(1)                                                   # the slide tab does move the focus
    assert state.focused_slide == "bbb"


def test_the_language_chip_of_a_slide_tab_opens_the_partner_in_a_tab_of_its_own(center, files, project):
    partner = project / "ccc-EN-Three-current.tex"
    partner.write_text(FRAME % "Third", encoding="utf-8")
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    center.preview.partner_requested.emit(partner)
    assert center.tabs.active.path == partner and center.tabs.tab_for(files.ccc) is not None
    assert center._slide_path == files.aaa and center.state.focused_slide == "aaa"
    center.tabs.activate(center.tabs.slide_tab)
    other = project / "aaa-DE-Eins-current.tex"
    other.write_text(FRAME % "Eins", encoding="utf-8")
    center.preview.partner_requested.emit(other)                             # the slide tab swaps its file, as before
    assert len(center.tabs.tabs) == 3 and center._slide_path == other


def test_the_slide_tab_and_a_file_tab_of_the_same_file_share_one_editor(center, files):
    center.state.set_mode("source")
    shared = center.source.current
    assert shared.path == files.aaa
    shared.editor.insertPlainText("% shared\n")
    center.open_file(files.aaa, tab=True)
    tab = center.tabs.active
    assert tab.kind == "file" and center.source.current is shared and "% shared" in shared.editor.text()
    shared.editor.undo()
    assert "% shared" not in shared.editor.text()                           # the undo history is the same one
    center.open_file(files.aaa, tab=True)
    assert len(center.tabs.tabs) == 2
    assert center.close_tab(tab)
    assert center.source.file_for(files.aaa) is shared and center.source.current is shared
    assert center.source.is_held(files.aaa)                                  # the slide tab's hold remains


def test_a_covering_tab_and_another_tab_of_the_same_path_hold_the_file_twice(center, files):
    center.state.set_mode("source")
    shared = center.source.current
    center.open_file(files.aaa, tab=True)
    center.open_file(files.bib)                                              # a file tab covers the slide tab
    tab = center.tabs.tab_for(files.aaa)
    assert center.close_tab(tab)
    assert center.source.file_for(files.aaa) is shared                       # the slide tab still has it
    center.tabs.activate(center.tabs.slide_tab)
    assert center.source.current is shared


def test_closing_a_changed_slide_tab_asks_unless_the_slide_tab_shows_that_file(center, files, asked):
    ask_on_leave(center)
    center.state.set_mode("source")
    center.open_file(files.aaa, tab=True)                                    # the slide tab shows aaa too
    center.source.current.editor.insertPlainText("edit ")
    assert center.close_tab(center.tabs.active)
    QApplication.processEvents()
    assert asked.calls == []
    center.open_file(files.aaa, tab=True)
    center.state.set_focused_slide("bbb")                                    # now aaa is only in the file tab
    QApplication.processEvents()
    assert asked.calls == []                                                 # switching away is not leaving
    center.tabs.activate(center.tabs.tab_for(files.aaa))
    center.source.current.editor.insertPlainText("again ")
    center.source.current.write_now()
    assert center.close_tab(center.tabs.active)
    QApplication.processEvents()
    assert asked.calls == [("aaa", (1, 1, 0))]


def test_a_frozen_version_from_details_gets_a_read_only_tab_and_restoring_shows_the_slide_tab(
        center, files, project, monkeypatch):
    frozen = project / "bbb-EN-Two-v1-0-0.tex"
    current = project / "bbb-EN-Two-current.tex"
    center.details.open_requested.emit(frozen)
    tab = center.tabs.active
    assert tab.slide and tab.path == frozen and center.state.mode == "source"
    assert center.source.current.editor.is_read_only() and center.source._frozen_bar.isVisibleTo(center)
    assert center.state.focused_slide == "aaa"
    center.source._unlock_button.click()                                     # Unlock editing works in the tab
    assert not center.source.current.editor.is_read_only()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    current.write_text(r"\setSlideVersion{1-1-0}" + "\n" + FRAME % "Second now")
    center.source.restore_requested.emit(frozen)                             # "Make this the current version"
    assert center.tabs.active is center.tabs.slide_tab and center.path == current
    assert tab in center.tabs.tabs and center.tabs.tab_for(frozen) is tab    # the version's tab stays
    other = project / "aaa-DE-Eins-current.tex"                              # the other language from Details: no tab
    other.write_text(FRAME % "Eins", encoding="utf-8")
    count = len(center.tabs.tabs)
    center.details.open_requested.emit(other)
    assert len(center.tabs.tabs) == count and center.path == other


def test_save_and_render_work_on_a_slide_tab(center, files, renders):
    state = center.state
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    state.set_mode("source")
    center.source.current.editor.insertPlainText("% mine\n")
    assert center.save() and "% mine" in files.ccc.read_text(encoding="utf-8")
    center.render_buffer()                                                   # Ctrl+R: source becomes split
    assert state.mode == "split"
    wait_idle(center)
    assert [c for c in renders if c[0] == "buffer" and c[1] == "ccc-DE-Drei"]
    state.set_mode("preview")
    center.source.current.editor.insertPlainText("% more\n")                 # the editor is still there, hidden
    assert center.save() and "% more" in files.ccc.read_text(encoding="utf-8")     # Ctrl+S needs no Source view on show


def test_a_save_in_a_background_tab_renders_only_the_slide_on_show(center, files, monkeypatch):
    done = []
    monkeypatch.setattr(center.preview, "render_after_save", lambda: done.append(center.preview.target_path))
    center.open_file(files.ccc, tab=True)
    center._on_saved(files.aaa)                                              # aaa is not on show
    assert done == []
    center._on_saved(files.ccc)
    assert done == [files.ccc]
    files.aaa.write_text(FRAME % "Changed", encoding="utf-8")
    center.file_written(files.aaa)                                           # the chat wrote the slide of the slide tab
    assert done == [files.ccc]


def test_the_chat_the_tasks_and_the_panels_act_on_the_slide_file_tab_on_show_and_on_the_focus_elsewhere(center, files):
    assert center.tab_slide() is None and center.shown_slide[0] == "aaa" and not center.slide_file_shown   # the slide tab
    center.open_file(files.ccc, tab=True, occurrence=_row_key(center, "ccc"))
    path, row, deck = center.tab_slide()
    assert deck is center.state.deck
    assert path == files.ccc and row is not None and row.call.id_slug == "ccc-DE-Drei"
    assert center.slide_file_shown and center.shown_slide == ("ccc", _row_key(center, "ccc"))
    assert center.shown_occurrence == _row_key(center, "ccc")
    center.open_file(files.bib)
    assert center.tab_slide() is None and center.shown_slide[0] == "aaa" and not center.slide_file_shown   # no slide
    center.show_slide_tab()
    frozen = files.aaa.with_name("bbb-EN-Two-v1-0-0.tex")
    center.open_file(frozen, tab=True)
    assert center.tab_slide() == (frozen, None, center.state.deck)                               # a frozen version previews alone


def test_save_notes_on_a_slide_file_tab_stays_on_that_tab(center, files):
    center.open_file(files.ccc, tab=True)
    tab = center.tabs.active
    assert center.edit_slide_text(files.ccc, lambda text: text + "% from a panel\n", show=True)
    assert center.tabs.active is tab and center.source.current.path == files.ccc
    assert center._slide_path == files.aaa                                    # the slide tab keeps its slide
    assert "% from a panel" in center.source.current.editor.text()
    assert center.edit_slide_text(files.aaa, lambda text: text + "% other\n", show=True)
    assert center.tabs.active is center.tabs.slide_tab                         # another file: the slide tab's, as before


def test_restoring_a_version_from_a_slide_file_tab_shows_that_files_tab(center, files, project, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    current, frozen = project / "bbb-EN-Two-current.tex", project / "bbb-EN-Two-v1-0-0.tex"
    current.write_text("\\setSlideVersion{1-1-0}\n" + FRAME % "Second now", encoding="utf-8")
    center.open_file(current, tab=True)
    tab = center.tabs.active
    center.open_file(files.bib)
    center.tabs.activate(tab)
    center.revise("restore", [frozen])                                             # the Versions panel's Make current
    assert center.tabs.active is tab and center.state.focused_slide == "aaa"
    assert "Second then" in current.read_text(encoding="utf-8")


def test_a_renamed_slide_keeps_its_tab_and_its_hold(center, files, project):
    center.open_file(files.ccc, tab=True)
    tab = center.tabs.active
    new = project / "ccc-DE-Vier-current.tex"
    files.ccc.rename(new)
    center.retarget_slide("ccc-DE-Drei", "ccc-DE-Vier")
    center.refresh()                                                           # would close a tab whose file is gone
    assert tab in center.tabs.tabs and center.tabs.active is tab and tab.path == new and center.path == new
    assert center.source.is_held(new) and not center.source.is_held(files.ccc)
    assert center.tab_strip.tab_buttons()[1].label.toolTip() == str(new)


def test_rename_in_details_on_a_slide_file_tab_keeps_the_tab(center, files, project, monkeypatch):
    from slidemage import slide_rename
    from slidemage.ui.workspace import details_view

    frozen = project / "ccc-DE-Drei-v1-0-0.tex"
    frozen.write_text(FRAME % "Dritte damals", encoding="utf-8")

    def rename(_ctx, old, slug, _warnings=None):
        for path in (files.ccc, frozen):
            path.rename(path.with_name(path.name.replace("Drei", slug)))
        return f"ccc-DE-{slug}"

    monkeypatch.setattr(slide_rename, "count_references", lambda _ctx, id_slug: 1)
    monkeypatch.setattr(slide_rename, "rename_slide_slug", rename)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(details_view.QInputDialog, "getText", lambda *a, **k: ("Vier", True))
    center.open_file(frozen, tab=True)
    frozen_tab = center.tabs.active
    center.open_file(files.ccc, tab=True)
    tab = center.tabs.active
    center.app.refresh_open_deck_editors = center.refresh
    center.state.set_mode("details")
    center.details._rename()
    assert center.tabs.tabs == [center.tabs.slide_tab, frozen_tab, tab] and center.tabs.active is tab
    assert tab.path == project / "ccc-DE-Vier-current.tex" and frozen_tab.path == project / "ccc-DE-Vier-v1-0-0.tex"
    assert center.state.focused_slide == "aaa"


def _entry(menu, key):
    return next(e for e in menu._entries if e[0] == "item" and e[1] == key)


def test_the_context_menu_closes_the_other_tabs_or_those_to_the_right(center, files):
    center.open_file(files.deck)
    center.open_file(files.bib)
    deck_tab = center.tabs.tab_for(files.deck)
    center.tab_strip.tab_buttons()[1]._menu().triggered.emit("close_others")
    assert center.tabs.tabs == [center.tabs.slide_tab, deck_tab] and center.tabs.active is deck_tab
    center.open_file(files.bib)
    center.tab_strip.tab_buttons()[0]._menu().triggered.emit("close_right")
    assert center.tabs.tabs == [center.tabs.slide_tab]                  # the slide tab is always first in the strip


def test_reveal_in_explorer_opens_the_folder_of_the_tabs_file_and_reports_a_failure(center, files, monkeypatch):
    opened, told = [], []
    monkeypatch.setattr(open_path, "open_in_default_app", lambda path: opened.append(path))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: told.append(args[2]))
    center.open_file(files.deck)
    buttons = center.tab_strip.tab_buttons()
    buttons[1]._menu().triggered.emit("reveal")
    buttons[0]._menu().triggered.emit("reveal")                        # the slide tab: the focused slide's folder
    assert opened == [files.deck.parent, files.aaa.parent] and not told
    monkeypatch.setattr(open_path, "open_in_default_app", lambda path: (_ for _ in ()).throw(OSError("nope")))
    buttons[1]._menu().triggered.emit("reveal")
    assert told and "nope" in told[0]


def test_showing_a_file_tab_does_not_clobber_the_decks_remembered_mode(center, files, deck):
    state = center.state
    state.set_mode("split")                                     # the slide tab's own mode, remembered for the deck
    center.open_file(files.ccc, line=2, tab=True)                # a slide file tab opened at a line starts in Source
    assert state.mode == "source" and center.tabs.active.slide
    assert app_settings.get(state.project, SETTINGS_KEY)[str(deck.path)]["mode"] == "split"
    center.show_slide_tab()
    assert state.mode == "split"                                 # the slide tab's own mode is unaffected


def _reopened(ctx, deck, monkeypatch):
    """A fresh CenterColumn over the same project, as if the project were opened again."""
    monkeypatch.setattr(render_check, "confirm_render", lambda *a, **k: True)
    app = FakeApp(ctx)
    state = WorkspaceState(ctx)
    other = CenterColumn(app, state)
    app.center = other
    state.set_deck(deck)
    return other


def test_file_tabs_are_saved_and_restored_per_project_in_their_own_mode(center, files, ctx, deck, monkeypatch):
    center.open_file(files.deck)
    center.open_file(files.ccc, tab=True)
    center.state.set_mode("preview")                          # the slide file tab's own mode (D2)
    center.tabs.activate(center.tabs.tab_for(files.deck))     # the deck source tab is active when the project closes
    center.save_tabs()
    saved = app_settings.get(ctx, CENTER_TABS_SETTING)
    deck_rel = deck.path.relative_to(ctx.root).as_posix()
    working = saved["tabs"][0]
    assert {k: working[k] for k in ("kind", "deck", "mode")} == {"kind": "deck", "deck": deck_rel, "mode": center.tabs.slide_tab.mode}
    assert "color" not in working                             # a deck's stripe is given anew when the project opens
    saved["tabs"][0] = {"kind": "deck", "deck": deck_rel, "mode": working["mode"]}
    assert saved == {"v": 2, "active": 1,
                     "tabs": [{"kind": "deck", "deck": deck_rel, "mode": center.tabs.slide_tab.mode},
                              {"kind": "file", "deck": deck_rel, "mode": "source", "path": "course.tex"},
                              {"kind": "file", "deck": deck_rel, "mode": "preview", "path": "slides/ccc-DE-Drei-current.tex"}]}

    reopened = _reopened(ctx, deck, monkeypatch)
    reopened.restore_tabs()
    assert [t.path for t in reopened.tabs.tabs if t.kind == "file"] == [files.deck, files.ccc]
    assert reopened.tabs.tab_for(files.deck).mode == "source"            # a deck source stays Source-only
    assert reopened.tabs.tab_for(files.ccc).mode == "preview"
    assert reopened.tabs.active is reopened.tabs.tab_for(files.deck)


def test_restoring_tabs_skips_a_file_that_no_longer_exists(center, files, ctx, deck, monkeypatch):
    center.open_file(files.bib)
    center.open_file(files.deck)                              # the active tab when the project closes
    center.save_tabs()
    files.deck.unlink()                                       # gone since this project was last open

    reopened = _reopened(ctx, deck, monkeypatch)
    reopened.restore_tabs()
    assert [t.path for t in reopened.tabs.tabs if t.kind == "file"] == [files.bib]
    assert reopened.tabs.active is reopened.tabs.slide_tab    # the remembered active tab's file was gone too


def test_a_frozen_tabs_details_show_the_frozen_file_with_its_chip_and_no_changing_actions(center, project):
    from PySide6.QtWidgets import QLabel

    from slidemage.ui.kit.widgets import Button, Chip
    frozen, current = project / "bbb-EN-Two-v1-0-0.tex", project / "bbb-EN-Two-current.tex"
    current.write_text("\\setSlideVersion{1-0-1}\n" + FRAME % "Second now", encoding="utf-8")
    details = center.details

    def facts():
        texts = [label.text() for label in details.findChildren(QLabel)]
        buttons = [b.text() for b in details.findChildren(Button)]
        return texts, buttons, [c.text() for c in details.findChildren(Chip)]

    center.open_file(current, tab=True)                                       # the live slide's own Details
    center.state.set_mode("details")
    texts, buttons, chips = facts()
    assert "bbb-EN-Two-current.tex" in texts and "v1.0.1" in texts and chips == []
    assert {"Rename…", "Duplicate slide…", "Delete slide…"} <= set(buttons)
    center.open_file(frozen, tab=True)                                        # the frozen version's
    center.state.set_mode("details")
    texts, buttons, chips = facts()
    assert "bbb-EN-Two-v1-0-0.tex" in texts and "v1.0.0" in texts and "v1.0.1" not in texts
    assert "EN" in texts and "Two" in texts and chips == ["Frozen v1.0.0"]
    assert "Current" in texts and "bbb-EN-Two-current.tex" in texts          # the live version is one to open
    assert not {"Rename…", "Duplicate slide…", "Delete slide…"} & set(buttons) and "Open" in buttons
    center.details.open_requested.emit(current)                               # opening the live one: the slide's tab
    assert center.path == current and center.tabs.tab_for(frozen) is not None    # the frozen tab stays


def test_a_file_that_is_no_slide_and_no_deck_has_no_context_and_the_list_shows_a_placeholder(center, files):
    seen = []
    center.context_changed.connect(seen.append)
    center.open_file(files.bib)
    bib = center.tabs.tab_for(files.bib)
    assert bib.context is None
    assert center.tab_deck(bib) is None
    placeholder = center.list_placeholder()
    assert "SlideMage.bib" in placeholder.text and placeholder.back == "Back to course"
    assert seen[-1] is bib
    center.open_file(files.deck)                                # a deck's source belongs to its deck (O7)
    assert center.tabs.tab_for(files.deck).context == center.state.deck.path and center.list_placeholder() is None
    center.open_file(files.ccc, tab=True)                       # so does a slide
    assert center.tabs.tab_for(files.ccc).context == center.state.deck.path and center.list_placeholder() is None
    center.show_slide_tab()
    assert center.list_placeholder() is None


def _other_deck(center, tmp_path, name, body):
    text = DECK.replace("\\slide{aaa-EN-One}", body)
    return Deck(name=name, path=tmp_path / f"{name}.tex", archived=False, text=text, supports_version=True,
                uses_biblatex=False, preamble_end=text.index("\\begin{document}") + len("\\begin{document}"),
                chapters=parse_chapters(text), output_folders={})


def test_a_slide_outside_the_deck_has_no_context_its_placeholder_offers_the_decks_that_use_it_and_open_in_deck_adopts_one(
        center, files, project, tmp_path):
    ddd = project / "ddd-EN-Four-current.tex"
    ddd.write_text(FRAME % "Four", encoding="utf-8")
    other = _other_deck(center, tmp_path, "lecture", "\\slide{ddd-EN-Four}")
    other.path.write_text(other.text, encoding="utf-8")
    center.app.decks = [center.state.deck, other]
    center.open_file(files.ccc, tab=True)                    # the deck uses it
    assert center.tabs.tab_for(files.ccc).context == center.state.deck.path and center.list_placeholder() is None
    center.open_file(ddd, tab=True)                          # it does not
    tab = center.tabs.tab_for(ddd)
    assert tab.context is None and center.tab_slide()[2] is None
    placeholder = center.list_placeholder()
    assert "ddd" in placeholder.text and "not in an open deck" in placeholder.text
    assert [d.name for d in placeholder.decks] == ["lecture"] and placeholder.note == ""
    center.app.decks = [center.state.deck]
    assert center.list_placeholder().note == "No deck uses this slide yet."
    center.open_file(files.bib)                              # a frozen version has its opener's context
    frozen = files.aaa.with_name("bbb-EN-Two-v1-0-0.tex")
    center.open_file(frozen, tab=True)
    assert center.tabs.tab_for(frozen).context is None
    center.app.decks = [center.state.deck, other]            # "Open in deck": the tab gets that deck and stays
    center.tabs.activate(tab)
    seen = []
    center.context_changed.connect(seen.append)
    center.adopt_deck(other)
    assert center.state.deck.path == other.path
    assert tab.context == other.path and center.tabs.active is tab           # the tab stays on show, with its file
    assert center.tab_deck(tab) is center.state.deck and center.list_placeholder() is None
    assert seen and seen[-1] is tab
    assert center.tab_slide()[1] is not None                                 # it previews as the deck calls the slide


def test_a_bib_tab_and_a_slide_tab_with_no_deck_are_restored_with_none(center, files, project, ctx, deck, monkeypatch):
    ddd = project / "ddd-EN-Four-current.tex"
    ddd.write_text(FRAME % "Four", encoding="utf-8")
    center.open_file(files.bib)
    center.open_file(ddd, tab=True)
    center.save_tabs()
    assert app_settings.get(ctx, CENTER_TABS_SETTING)["tabs"][1]["deck"] is None
    reopened = _reopened(ctx, deck, monkeypatch)
    reopened.restore_tabs()
    assert reopened.tabs.tab_for(files.bib).context is None and reopened.tabs.tab_for(ddd).context is None

