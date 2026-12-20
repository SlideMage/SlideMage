# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The slide list's "Not updated" filter in the window: a slide is listed from its edit until its version is saved."""
from conftest import build_window, wait_until
from slidemage.project import ProjectContext


def test_an_edited_slide_is_listed_until_its_version_is_saved(root, monkeypatch, qapp, fake_routes):
    path = root / "slides/abc-EN-Hello-current.tex"
    text = "\\setSlideVersion{1-0-0}\n\\begin{standardframe}{Hello}\nText\n\\end{standardframe}\n"
    for file in (path, path.with_name("abc-EN-Hello-v1-0-0.tex")):
        file.write_text(text, encoding="utf-8")
    window = build_window(monkeypatch, ProjectContext.at(root))
    window.open_slide_editor(path)
    window.state.set_mode("source")
    slides = window.slide_list
    shown = lambda: [slides.tree.data_of(i).call.id for i in slides.tree.slide_items() if not i.isHidden()]  # noqa: E731
    assert window.commands.run("slides:not_updated", window)
    assert shown() == [] and slides.note.text() == "No slide has been edited since its last version."

    editor = window.center.source.current.editor
    editor.replace_all_text(editor.text() + "% a typo fixed\n")
    assert window.center.source.save()
    wait_until(lambda: shown() == ["abc"])
    assert window.center.revise("patch", [path])
    wait_until(lambda: shown() == [])
