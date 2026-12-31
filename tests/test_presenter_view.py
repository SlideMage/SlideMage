# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The presenter version as a version to look at: the instructor's slides, with their notes pages (deck_editor.SHOWN_VIEWS)."""
from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtGui import QPixmap

from slidemage import (batch_render, compiler, deck_context, deck_outline, deck_settings, preview_target, preview_thumbnails,
                       slide_preview, view_themes)
from slidemage.deck_editor import SHOWN_VIEWS, VIEWS, content_view, shown_views
from slidemage.ui.workspace import compile_actions
from slidemage.ui.workspace.preview_model import display_pixmap

from test_preview_target import make_deck as target_deck
from test_workspace_window import COURSE, MANUAL, WORK, qapp, topbar, window  # noqa: F401 -- fixtures

BODY = ("\\conditionalslide[during-course]{aaa-EN-One}\n\\slidestep{bbb-EN-Two}[instructor]{1,2}\n"
        "\\conditionalslide[instructor]{ccc-EN-Three}\n")


def test_presenter_is_shown_like_a_version_but_a_deck_never_decides_about_it():
    assert "presenter" not in VIEWS and SHOWN_VIEWS == (*VIEWS, "presenter")
    assert [content_view(view) for view in SHOWN_VIEWS] == [*VIEWS, "instructor"]
    assert shown_views(COURSE) == SHOWN_VIEWS and shown_views(WORK) == ("instructor", "presenter")


def test_the_presenter_version_has_the_instructors_slides_and_steps(ctx):
    deck = target_deck(BODY)

    def slots(view):
        return [(row.key[:3], row.hidden) for row in deck_outline.resolve_slots(ctx, deck, view, "EN")]

    assert slots("presenter") == slots("instructor") != slots("during-course")


@pytest.mark.parametrize("view, presenter", [("instructor", False), ("after-course", False), ("presenter", True)])
def test_only_a_presenter_render_turns_the_notes_pages_on(ctx, monkeypatch, view, presenter):
    seen = []
    monkeypatch.setattr(slide_preview, "render_slide_text_to_pdf", lambda *a, **kw: seen.append(kw))
    deck = target_deck("\\slide{aaa-EN-One}\n")
    [spec] = batch_render.plan_slide(ctx, deck, ctx.slides_dir / "aaa-EN-One-current.tex", view, "EN")
    preview_target.render_text(spec.target, "BODY", view, "EN", log=print)
    assert seen[0]["deck_version"] == content_view(view) and seen[0]["presenter"] is presenter


def test_a_deck_compiles_its_presenter_pdf_for_the_presenter_view():
    job = compiler.job_for_view(COURSE, "presenter")
    assert (job.version, job.presenter) == ("instructor", True)
    assert not compiler.job_for_view(COURSE, "after-course").presenter
    assert compiler.job_for_view(WORK, "presenter").version is None and compiler.job_for_view(WORK, "presenter").presenter
    assert [job.presenter for job in compiler.build_jobs(COURSE, "all")] == [False, False, False, True]
    assert deck_context.job_for_view is compiler.job_for_view


def test_the_presenter_version_looks_like_the_instructor_one_until_it_has_a_theme_of_its_own():
    deck = "\\documentclass{beamer}\n\\input{SlideMage_template_one}\n\\begin{document}\n"

    def template(entries, view):
        text = view_themes.preamble_for_view(view_themes.set_entries(deck, entries), view)
        return deck_settings.TEMPLATE_INPUT_RE.search(text).group(1)

    assert template({"instructor": ("two", "")}, "presenter") == "two"
    both = {"instructor": ("two", ""), "presenter": ("three", "")}
    assert (template(both, "presenter"), template(both, "instructor")) == ("three", "two")


def test_the_top_bar_offers_presenter_and_only_the_versions_a_deck_has(topbar, window, qapp):  # noqa: F811
    def offered():
        return [key for key, button in topbar._views._buttons.items() if not button.isHidden()]

    window.state.set_deck(MANUAL)
    assert offered() == list(SHOWN_VIEWS)
    window.state.set_view("presenter")
    assert window.state.view == "presenter" and compile_actions.shown_view(window) == "presenter"
    assert "Presenter" in topbar._compile.toolTip()
    window.state.set_deck(WORK)                       # no versions: its slides, with or without the notes
    assert offered() == ["instructor", "presenter"]
    window.state.set_view("after-course")
    assert window.state.view != "after-course"
    window.state.set_deck(MANUAL)
    assert window.state.view == "presenter"           # remembered for the deck


def test_the_top_bar_follows_the_open_deck_when_its_text_gains_or_loses_the_versions(topbar, window):  # noqa: F811
    def offered():
        return [key for key, button in topbar._views._buttons.items() if not button.isHidden()]

    window.state.set_deck(COURSE)
    window.state.set_view("after-course")
    window.state.set_deck(replace(COURSE, supports_version=False))
    assert offered() == ["instructor", "presenter"] and window.state.view == "instructor"
    window.state.set_deck(replace(COURSE, supports_version=True))
    assert offered() == list(SHOWN_VIEWS)


def test_a_presenter_page_is_held_twice_as_wide_as_a_slide(qapp):  # noqa: F811
    assert display_pixmap(QPixmap(3840, 1080)).width() == 3840
    assert display_pixmap(QPixmap(3840, 2160)).width() == 1920


def test_the_list_thumbnail_of_a_presenter_page_is_its_slide_half(ctx, tmp_path):
    page = Image.new("RGB", (400, 112), "white")
    page.paste("red", (0, 0, 200, 112))
    data = BytesIO()
    page.save(data, format="PNG")
    context = SimpleNamespace(build_dir=tmp_path)
    store = SimpleNamespace(page=lambda record, number: data.getvalue())
    path = preview_thumbnails.slide_half(context, store, {"key": "k", "pages": 1})
    with Image.open(path) as half:
        assert half.convert("RGB").getcolors() == [(half.width * half.height, (255, 0, 0))]
    gone = SimpleNamespace(page=lambda record, number: None)
    assert preview_thumbnails.slide_half(context, gone, {"key": "other", "pages": 1}) is None
