# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The manual slides a plugin, theme or citation package brings: the manifest keys and the manual/ folder
(docs/plans/extension-manual-slides.md, section 4)."""
from __future__ import annotations

import pytest

from slidemage import citations, manual_slides, themes
from slidemage.manual_slides import ManualError, ManualSpec
from slidemage.plugins.manifest import ManifestError, parse_manifest

SPEC = ManualSpec("3b", ("3ba-EN-What-It-Does", "3bb-EN-Setup"))
GOOD = ["manual/", "manual/slides/", "manual/slides/3ba-EN-What-It-Does-current.tex",
        "manual/slides/3ba-DE-Was-Es-Tut-current.tex", "manual/slides/3bb-EN-Setup-current.tex",
        "manual/snippets/3ba-1.tex", "manual/media/", "manual/media/shots/", "manual/media/shots/a.png",
        "manual/media/alt-text.json"]


def test_read_spec():
    assert manual_slides.read_spec({}) is None
    spec = manual_slides.read_spec({"manual_block": "3b", "manual_slides": list(SPEC.slides)})
    assert spec == SPEC and spec.ids == {"3ba", "3bb"}
    for data, message in (
            ({"manual_block": "3b"}, "together"),
            ({"manual_block": "1b", "manual_slides": ["1ba-EN-X"]}, "manual_block"),
            ({"manual_block": "3b", "manual_slides": []}, "list"),
            ({"manual_block": "3b", "manual_slides": ["3ca-EN-X"]}, "block"),
            ({"manual_block": "3b", "manual_slides": ["3ba-EN-X-current.tex"]}, "not a slide name"),
            ({"manual_block": "3b", "manual_slides": ["3ba-EN-X", "3ba-EN-Y"]}, "twice")):
        with pytest.raises(ManualError, match=message):
            manual_slides.read_spec(data)


def test_check_names():
    manual_slides.check_names(GOOD + ["plugin.toml", "other/thing.py"], SPEC)
    manual_slides.check_names(["plugin.toml"], None)
    for extra, message in (
            ("manual/slides/3bc-EN-Other-current.tex", "not one of"),
            ("manual/slides/3ba-EN-What-It-Does-v1-0-0.tex", "frozen"),
            ("manual/snippets/3ca-1.tex", "code panel"),
            ("manual/media/run.exe", "pictures"),
            ("manual/macros/x.tex", "only"),
            ("manual/slides/sub/", "subfolders")):
        with pytest.raises(ManualError, match=message):
            manual_slides.check_names(GOOD + [extra], SPEC)
    with pytest.raises(ManualError, match="not in the package"):
        manual_slides.check_names([n for n in GOOD if "3bb" not in n], SPEC)
    with pytest.raises(ManualError, match="names no manual_slides"):
        manual_slides.check_names(GOOD, None)


def test_project_paths():
    assert manual_slides.project_path("manual/slides/3ba-EN-X-current.tex", "plugin-ollama") == \
        "slides/3ba-EN-X-current.tex"
    assert manual_slides.project_path("manual/snippets/3ba-1.tex", "plugin-ollama") == "snippets/3ba-1.tex"
    assert manual_slides.project_path("manual/media/shots/a.png", "theme-uni-graz") == \
        "media/extensions/theme-uni-graz/shots/a.png"
    assert manual_slides.project_path("manual/media/alt-text.json", "plugin-ollama") is None
    assert manual_slides.project_path("ollama/__init__.py", "plugin-ollama") is None


PLUGIN_TOML = """id = "ollama"
name = "Ollama"
version = "1.1.0"
api_version = 1
requires_slidemage = ">=1.3"
summary = "Local models."
author = "A"
homepage = "https://example.org"
license = "GPL-3.0-or-later"
manual_block = "3b"
manual_slides = ["3ba-EN-What-It-Does", "3bb-EN-Setup"]
"""


def test_every_manifest_kind_reads_the_keys():
    assert parse_manifest(PLUGIN_TOML).manual == SPEC
    assert parse_manifest(PLUGIN_TOML.split("manual_block")[0]).manual is None
    with pytest.raises(ManifestError, match="together"):
        parse_manifest(PLUGIN_TOML.replace('manual_block = "3b"\n', ""))
    theme = themes.parse_manifest(PLUGIN_TOML.replace("api_version = 1\n", "") + 'layout = "fira"\n')
    assert theme.manual == SPEC
    citation = citations.parse_manifest(PLUGIN_TOML.replace("api_version = 1\n", ""))
    assert citation.manual == SPEC


def test_theme_and_citation_names_accept_the_manual_folder():
    theme = themes.parse_manifest(PLUGIN_TOML.replace("api_version = 1\n", "") + 'layout = "fira"\n')
    names = ["theme.toml", theme.template_file, "README.md", "CHANGELOG.md", "LICENSE", *GOOD]
    themes.check_names(names, theme)
    with pytest.raises(themes.ThemeError, match="pictures"):
        themes.check_names(names + ["manual/media/x.sty"], theme)
    citation = citations.parse_manifest(PLUGIN_TOML.replace("api_version = 1\n", ""))
    names = ["citation.toml", citation.format_file, "README.md", "CHANGELOG.md", "LICENSE", *GOOD]
    citations.check_names(names, citation)
    with pytest.raises(citations.CitationError, match="not in the package"):
        citations.check_names([n for n in names if "3bb" not in n], citation)


def test_a_release_needs_manual_slides(tmp_path, capsys):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import make_citation_package

    folder = tmp_path / "slidemage-citation-sample"
    folder.mkdir()
    toml = PLUGIN_TOML.replace("api_version = 1\n", "").replace('"ollama"', '"sample"').replace(">=1.3", ">=0.1")
    (folder / "citation.toml").write_text(toml.split("manual_block")[0], encoding="utf-8")
    for name in ("SlideMage_citation_sample.tex", "README.md", "CHANGELOG.md", "LICENSE"):
        (folder / name).write_text("x\n", encoding="utf-8")
    out = tmp_path / "dist"
    assert make_citation_package.main([str(folder), "--out", str(out)]) == 1
    assert "manual slides" in capsys.readouterr().err
    (folder / "citation.toml").write_text(toml, encoding="utf-8")
    for slide in SPEC.slides:
        (folder / "manual" / "slides").mkdir(parents=True, exist_ok=True)
        (folder / "manual" / "slides" / f"{slide}-current.tex").write_text("%%\n", encoding="utf-8")
    assert make_citation_package.main([str(folder), "--out", str(out)]) == 0
    assert make_citation_package.pack(folder, tmp_path / "again").is_file()      # the packer itself does not ask


@pytest.mark.parametrize("kind, block, count", [("plugin", "3b", 1), ("theme", "4c", 3), ("citation", "5a", 2)])
def test_scaffold_writes_slides_the_package_rules_accept(tmp_path, kind, block, count):
    import tomllib

    written, lines = manual_slides.scaffold(tmp_path, kind, "uni-graz", "Uni Graz {&} 100%", block)
    assert len(written) == count
    spec = manual_slides.read_spec(tomllib.loads(lines))
    assert spec.block == block and len(spec.slides) == count
    manual_slides.check_names(manual_slides.folder_names(tmp_path), spec)
    first = written[0].read_text(encoding="utf-8")
    assert first.startswith("%% Included in decks: slidemage-manual\n%%\n\\setSlideVersion{1-0-0}\n")
    assert "Uni Graz \\{\\&\\} 100\\%" in first                 # the name typesets
    if kind != "plugin":
        assert "{uni-graz}" in first
    written[0].write_text("my words", encoding="utf-8")
    assert manual_slides.scaffold(tmp_path, kind, "uni-graz", "Uni Graz", block)[0] == []   # never overwrites
    assert written[0].read_text(encoding="utf-8") == "my words"
    with pytest.raises(ManualError):
        manual_slides.scaffold(tmp_path, kind, "uni-graz", "Uni Graz", "1a")
