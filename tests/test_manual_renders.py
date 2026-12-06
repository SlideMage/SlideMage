# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sample pictures of themes' and citation formats' manual slides (docs/plans/extension-manual-slides.md, 6):
rendered once per computer into a cache, copied into projects, gone with the extension."""
from __future__ import annotations

import json
import shutil

import pytest

from conftest import write_test_file as write

from slidemage import bundled_copies, citations, manual_renders, manual_slides
from slidemage.extension_sync import Extension
from slidemage.manual_slides import ManualSpec
from slidemage.version import VERSION_NUMBER

SPEC = ManualSpec("4c", ("4ca-EN-Theme-Sample",))


def theme(tmp_path, version="1.0.0", key="sample"):
    return Extension("theme", key, "Sample", version, tmp_path / "installed" / key, SPEC)


def finish(ext, files: dict[str, str]):
    """A finished render in the cache, as manual_renders.render() leaves it."""
    folder = manual_renders.cache_dir(ext)
    for name, text in files.items():
        write(folder / name, text)
    write(folder / manual_renders.DONE, json.dumps({"files": sorted(files)}))


def test_cache_state_and_what_is_needed(tmp_path):
    ext = theme(tmp_path)
    plugin = Extension("plugin", "ollama", "Ollama", "1.0.0", tmp_path, ManualSpec("3b", ("3ba-EN-X",)))
    assert manual_renders.cache_dir(ext).name == f"1.0.0+{VERSION_NUMBER}"
    assert manual_renders.state(ext) is None and manual_renders.needed([ext, plugin]) == [ext]
    write(manual_renders.cache_dir(ext) / manual_renders.FAILED, json.dumps({"reason": "no font"}))
    assert manual_renders.state(ext) == "failed" and manual_renders.failure_reason(ext) == "no font"
    assert manual_renders.needed([ext]) == []                     # not tried again by itself ...
    manual_renders.forget_failure(ext)
    assert manual_renders.needed([ext]) == [ext]                  # ... only after Try again
    finish(ext, {"frames-base.pdf": "pdf"})
    assert manual_renders.state(ext) == "done"
    # a new version of the extension (or of SlideMage) is rendered again
    assert manual_renders.needed([theme(tmp_path, "1.1.0")]) != []


def test_copies_follow_the_cache(tmp_path):
    root = tmp_path / "project"
    target = manual_renders.project_folder(root, "theme-sample")
    write(target / "logo.png", "the package's own picture")
    ext = theme(tmp_path)
    assert not manual_renders.copy_into_project(root, ext)        # pending: the slides show "being prepared"
    write(manual_renders.cache_dir(ext) / manual_renders.FAILED, json.dumps({"reason": "Missing {font} & 100%"}))
    assert manual_renders.copy_into_project(root, ext)
    failed = (target / "failed.tex").read_text(encoding="utf-8")
    assert "\\def\\SMSampleFailure{Missing \\{font\\} \\& 100\\%}" in failed
    assert not manual_renders.copy_into_project(root, ext)        # unchanged: nothing written

    newer = theme(tmp_path, "1.1.0")
    finish(newer, {"frames-base.pdf": "base", "frames-dark.pdf": "dark", "colors-base.tex": "c"})
    assert manual_renders.copy_into_project(root, newer)
    assert sorted(p.name for p in target.iterdir()) == ["colors-base.tex", "frames-base.pdf", "frames-dark.pdf",
                                                         "logo.png"]       # the failure is over
    newest = theme(tmp_path, "1.2.0")
    finish(newest, {"frames-base.pdf": "base 2", "colors-base.tex": "c"})
    assert manual_renders.copy_into_project(root, newest)
    assert not (target / "frames-dark.pdf").exists()               # a mode the theme dropped
    assert (target / "frames-base.pdf").read_text() == "base 2"

    manual_renders.remove_from_project(root, "theme-sample")
    assert [p.name for p in target.iterdir()] == ["logo.png"]     # the package's own files are the sync's business


def test_only_projects_with_the_extensions_slides_get_copies(tmp_path):
    root = tmp_path / "project"
    ext = theme(tmp_path)
    finish(ext, {"frames-base.pdf": "pdf"})
    assert manual_renders.sync_project(root, [ext]) == []
    bundled_copies.write_manifest(root, {ext.part_name: {"files": {}}})
    assert manual_renders.sync_project(root, [ext]) == ["theme-sample"]
    assert (manual_renders.project_folder(root, "theme-sample") / "frames-base.pdf").is_file()


def test_prune_keeps_the_installed_versions(tmp_path):
    old, current, gone = theme(tmp_path, "1.0.0"), theme(tmp_path, "1.1.0"), theme(tmp_path, key="gone")
    for ext in (old, current, gone):
        finish(ext, {"frames-base.pdf": "pdf"})
    manual_renders.prune([current])
    assert manual_renders.state(current) == "done"
    assert not manual_renders.cache_dir(old).exists() and not manual_renders.cache_dir(gone).parent.exists()


def test_colors_file_lists_roles_then_the_palette():
    text = manual_renders.colors_tex({"SMBlockBodyFill": "#ffffff", "c_custom_red": "#aa0000",
                                      "c_secondary_blue": "#0000aa", "c_primary_dark": "#1e3a5f",
                                      "c_canvas": "#ffffff", "c_text": "#222222"})
    lines = [line for line in text.splitlines() if not line.startswith("%")]
    assert lines == ["\\SMSwatch{c_text}{222222}", "\\SMSwatch{c_canvas}{FFFFFF}", "\\par\\smallskip",
                     "\\SMSwatch{c_primary_dark}{1E3A5F}", "\\SMSwatch{c_secondary_blue}{0000AA}",
                     "\\SMSwatch{c_custom_red}{AA0000}"]


def test_a_package_may_not_take_the_generated_names():
    spec = ManualSpec("3b", ("3ba-EN-X",))
    names = ["manual/", "manual/slides/", "manual/slides/3ba-EN-X-current.tex", "manual/media/", "manual/media/sample.pdf"]
    with pytest.raises(manual_slides.ManualError, match="SlideMage writes this name itself"):
        manual_slides.check_names(names, spec)
    manual_slides.check_names(names[:-1] + ["manual/media/sample-output.pdf"], spec)


@pytest.mark.skipif(shutil.which("latexmk") is None or shutil.which("lualatex") is None or shutil.which("biber") is None,
                    reason="needs a TeX installation")
def test_the_default_citation_format_renders(tmp_path, monkeypatch):
    """The sample deck compiles (latexmk, LuaLaTeX, biber) with a format package; here the built-in default
    format's file, packed as if it were a package."""
    from slidemage import project

    folder = tmp_path / "default-as-package"
    latex = project.template_dir("latex")
    folder.mkdir()
    shutil.copyfile(latex / citations.format_file("default"), folder / citations.format_file("default"))
    ext = Extension("citation", "default", "Default", "1.0.0", folder, ManualSpec("5a", ("5aa-EN-X",)))
    assert manual_renders.render(ext), manual_renders.failure_reason(ext)
    assert (manual_renders.cache_dir(ext) / manual_renders.SAMPLE_PDF).stat().st_size > 1000
    assert not (manual_renders.cache_dir(ext) / "work").exists()


def test_a_tex_install_forgets_the_failed_renders(tmp_path):
    failed, fine = theme(tmp_path, key="failed"), theme(tmp_path, key="fine")
    plugin = Extension("plugin", "ollama", "Ollama", "1.0.0", tmp_path, ManualSpec("3b", ("3ba-EN-X",)))
    write(manual_renders.cache_dir(failed) / manual_renders.FAILED, json.dumps({"reason": "no package"}))
    finish(fine, {"frames-base.pdf": "pdf"})
    assert manual_renders.forget_failures([failed, fine, plugin]) == [failed]
    assert manual_renders.state(failed) is None and manual_renders.state(fine) == "done"
    assert manual_renders.forget_failures([failed, fine]) == []


def test_render_samples_again_after_a_tex_install(tmp_path, monkeypatch, qapp):
    from slidemage import extension_sync
    from slidemage.ui import tex_needs_ui
    from slidemage.ui.workspace import maintenance

    ext = theme(tmp_path)
    monkeypatch.setattr(extension_sync, "installed_extensions", lambda: [ext])
    scheduled = []
    monkeypatch.setattr(maintenance, "schedule_manual_renders", lambda window, delay_ms=0: scheduled.append(window))
    window = type("Window", (), {"project": None, "extensions_changed": lambda self: None,
                                 "window": lambda self: self})()
    tex_needs_ui.render_samples_again(window)                      # nothing failed: nothing to do
    assert scheduled == []
    write(manual_renders.cache_dir(ext) / manual_renders.FAILED, json.dumps({"reason": "no package"}))
    tex_needs_ui.render_samples_again(window)
    assert scheduled == [window] and manual_renders.state(ext) is None
