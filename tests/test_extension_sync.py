# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed extensions' manual slides follow them into a project's manual (docs/plans/extension-manual-slides.md,
5.1-5.3): added on install, updated with the extension, removed with it, and listed in Part C of the manual deck."""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from functools import partial

import pytest

from conftest import write_test_file as write

from slidemage import alt_images, bundled_copies, extension_sync, slide_protection
from slidemage.bundled_copies import MANUAL
from slidemage.extension_sync import Extension
from slidemage.manual_slides import ManualSpec
from slidemage.project import ProjectContext

NOW = datetime(2026, 12, 6, 12, 0, 0)
write = partial(write, newline=None)

DECK = (
    "\\documentclass{beamer}\n"
    "\\newcommand{\\SMManualPartASections}{7}\n"
    f"{extension_sync.PREAMBLE_START}\n"
    f"{extension_sync.PREAMBLE_END}\n"
    "\\begin{document}\n"
    "\t\\section{Basics}\n"
    "\t\\slide{1aa-EN-One}\n"
    "\t% ---- Part C: Your extensions ----\n"
    f"\t{extension_sync.BODY_START}\n"
    f"\t{extension_sync.BODY_END}\n"
    "\t\\section{Appendix: Reference}\n"
    "\t\\slide{1bb-EN-Two}\n"
    "\\end{document}\n"
)
SLIDE = "%% Included in decks: slidemage-manual\n%%\n\\setSlideVersion{{1-0-0}}\n{body}\n"


@pytest.fixture(autouse=True)
def _no_dev_plugins(monkeypatch):
    monkeypatch.delenv("SLIDEMAGE_PLUGIN_PATH", raising=False)


@pytest.fixture
def example(tmp_path):
    example = tmp_path / "bundle" / "example"
    write(example / "decks" / "slidemage-manual.tex", DECK)
    write(example / "slides" / "1aa-EN-One-current.tex", SLIDE.format(body="one"))
    write(example / "slides" / "1bb-EN-Two-current.tex", SLIDE.format(body="two"))
    write(example / "slides" / "1cq-EN-Chapter-Your-Plugins-current.tex", SLIDE.format(body="plugins"))
    write(example / "slide_ids.csv", '"id"\r\n"1aa"\r\n"1bb"\r\n"1cq"\r\n')
    return example


@pytest.fixture
def root(tmp_path, example):
    root = tmp_path / "work" / "project"
    shutil.copytree(example, root)
    bundled_copies.record_copies(root, "v1.2.0", framework_dir=None, framework_source=None, example_source=example)
    return root


def make_extension(tmp_path, version="1.0.0", slides=("3ba-EN-Local-Models", "3bb-EN-Setup"), key="ollama",
                   block="3b", kind="plugin", body="v1", alt=None):
    folder = tmp_path / "installed" / f"{kind}-{key}-{version}"
    for slide in slides:
        write(folder / "manual" / "slides" / f"{slide}-current.tex", SLIDE.format(body=f"{slide} {body}"))
    write(folder / "manual" / "snippets" / f"{slides[0].split('-')[0]}-1.tex", f"code {body}\n")
    write(folder / "manual" / "media" / "shot.png", f"png {body}")
    if alt is not None:
        write(folder / "manual" / "media" / "alt-text.json", json.dumps({"version": 2, "images": alt}))
    return Extension(kind, key, key.capitalize(), version, folder, ManualSpec(block, tuple(slides)))


def sync(root, extensions):
    """Plan and apply as the app does at project start; returns the parts."""
    ctx = ProjectContext.at(root)
    parts = extension_sync.plan(root, extensions)
    for part in parts:
        bundled_copies.rescue_changed_manual(ctx, part)
        bundled_copies.apply_update(ctx, part, "v1.3.0", now=NOW)
    extension_sync.write_region(ctx)
    return parts


def deck(root):
    return (root / "decks" / "slidemage-manual.tex").read_text(encoding="utf-8")


def registry(root):
    return [line.strip('"') for line in (root / "slide_ids.csv").read_text().split()[1:]]


def test_the_region_is_left_out_of_the_deck_hash():
    region = f"\t{extension_sync.BODY_START}\n\t\\slide{{3ba-EN-X}}\n\t{extension_sync.BODY_END}\n"
    empty = f"\t{extension_sync.BODY_START}\n\t{extension_sync.BODY_END}\n"
    pre = f"{extension_sync.PREAMBLE_START}\n\\newcommand{{\\SMManualPartCSections}}{{1}}\n{extension_sync.PREAMBLE_END}\n"
    pre_empty = f"{extension_sync.PREAMBLE_START}\n{extension_sync.PREAMBLE_END}\n"
    assert extension_sync.normalized_deck((pre + region).encode()) == (pre_empty + empty).encode()
    assert extension_sync.normalized_deck(DECK.encode()) == DECK.encode()
    crlf = (pre + region).replace("\n", "\r\n").encode()
    assert extension_sync.normalized_deck(crlf) == (pre_empty + empty).replace("\n", "\r\n").encode()


def test_install_adds_the_slides_and_lists_them_in_part_c(tmp_path, root):
    ext = make_extension(tmp_path)
    part, = sync(root, [ext])
    assert part.name == "ext:plugin:ollama" and part.adopted
    assert sorted(part.add) == ["media/extensions/plugin-ollama/shot.png", "slides/3ba-EN-Local-Models-current.tex",
                                "slides/3bb-EN-Setup-current.tex", "snippets/3ba-1.tex"]
    assert extension_sync.summary_lines(part)[0] == "Manual: added 2 slide(s) of the Ollama plugin 1.0.0."
    assert (root / "media" / "extensions" / "plugin-ollama" / "shot.png").read_text() == "png v1"
    assert registry(root)[-2:] == ["3ba", "3bb"]
    entry = bundled_copies.read_manifest(root)["ext:plugin:ollama"]
    assert entry["version"] == "1.0.0" and entry["block"] == "3b"
    text = deck(root)
    assert ("\t% >>> SlideMage extensions: written by SlideMage, do not edit\n"
            "\t\\section{Your plugins}\n\t\\slide{1cq-EN-Chapter-Your-Plugins}\n\t% plugin ollama 1.0.0\n"
            "\t\\slide{3ba-EN-Local-Models}\n\t\\slide{3bb-EN-Setup}\n\t% <<< SlideMage extensions\n") in text
    assert "\\newcommand{\\SMManualPartCSections}{1}\n% <<< SlideMage extensions (preamble)" in text
    # nothing left to do, and the manual deck still counts as the manual's own (its update keeps coming)
    assert extension_sync.plan(root, [ext]) == [] and not extension_sync.region_stale(root)
    assert bundled_copies.plan_updates(root, latex_source=None, example_source=root.parent.parent / "bundle"
                                       / "example") == []
    # the extension's slides are part of the read-only manual
    ctx = ProjectContext.at(root)
    assert slide_protection.manual_reason(ctx, root / "slides" / "3ba-EN-Local-Models-current.tex")


def test_an_update_brings_that_versions_slides_and_a_removal_takes_them(tmp_path, root):
    sync(root, [make_extension(tmp_path)])
    newer = make_extension(tmp_path, "1.1.0", slides=("3ba-EN-Local-Models", "3bc-EN-Models"), body="v2")
    part, = sync(root, [newer])
    assert part.update and "slides/3bb-EN-Setup-current.tex" in part.remove
    assert not (root / "slides" / "3bb-EN-Setup-current.tex").exists()
    assert "3ba-EN-Local-Models v2" in (root / "slides" / "3ba-EN-Local-Models-current.tex").read_text()
    assert "3bb" not in registry(root) and "3bc" in registry(root)
    assert "% plugin ollama 1.1.0\n\t\\slide{3ba-EN-Local-Models}\n\t\\slide{3bc-EN-Models}\n" in deck(root)
    assert list((root / ".slidemage" / "backups").glob("*/ext-plugin-ollama/slides/3bb-EN-Setup-current.tex"))

    # a new version with the same files: only the version in the deck's comment follows
    same = make_extension(tmp_path, "1.1.1", slides=("3ba-EN-Local-Models", "3bc-EN-Models"), body="v2")
    part, = sync(root, [same])
    assert not (part.add or part.update or part.remove) and "% plugin ollama 1.1.1" in deck(root)

    part, = sync(root, [])
    assert part.gone and extension_sync.summary_lines(part)[0].startswith("Manual: removed 2 slide(s)")
    assert not list((root / "slides").glob("3b*")) and not (root / "snippets" / "3ba-1.tex").exists()
    assert "ext:plugin:ollama" not in bundled_copies.read_manifest(root)
    assert not any(i.startswith("3b") for i in registry(root))
    text = deck(root)
    assert "Your plugins" not in text and "SMManualPartCSections" not in text
    assert extension_sync.normalized_deck(text.encode()) == DECK.encode()


def test_a_slide_whose_id_the_project_uses_is_not_synced(tmp_path, root):
    write(root / "slides" / "3bb-EN-Mine-current.tex", "my own slide with an old digit-first id\n")
    part, = sync(root, [make_extension(tmp_path)])
    assert "slides/3bb-EN-Setup-current.tex" not in part.add
    assert any("3bb" in note for note in part.notes)
    assert "\\slide{3ba-EN-Local-Models}" in deck(root) and "3bb-EN-Setup" not in deck(root)
    assert (root / "slides" / "3bb-EN-Mine-current.tex").read_text().startswith("my own")
    # and it stays that way: the next plan has nothing to do
    assert extension_sync.plan(root, [make_extension(tmp_path)]) == []


@pytest.mark.parametrize("lost", ["emptied", "removed"])
def test_an_entry_that_lost_its_slides_takes_them_back(tmp_path, root, lost):
    """Seen in a real project (2026-12-08): every extension entry had lost its slides while the files stayed; the
    slides then counted as the user's own (their ids taken) and Part C of the manual stayed empty for good."""
    ext = make_extension(tmp_path)
    sync(root, [ext])
    manifest = bundled_copies.read_manifest(root)
    if lost == "emptied":       # what the project's manifest held: the entry, without slides or deck lines
        entry = manifest["ext:plugin:ollama"]
        entry["files"] = {rel: h for rel, h in entry["files"].items() if not rel.startswith("slides/")}
        entry["deck_lines"] = []
    else:
        del manifest["ext:plugin:ollama"]
    bundled_copies.write_manifest(root, manifest)
    extension_sync.write_region(ProjectContext.at(root))
    assert "3ba-EN-Local-Models" not in deck(root)
    older = root / "slides" / "3bb-EN-Setup-current.tex"        # an older version of the extension's slide
    older.write_text(older.read_text() + "\n")
    slides_before = sorted(p.name for p in (root / "slides").iterdir())

    part, = sync(root, [ext])
    assert not part.notes and not part.add and not part.kept      # the files are the extension's
    assert part.update == ["slides/3bb-EN-Setup-current.tex"]      # the older one replaced, not rescued as the user's
    assert sorted(p.name for p in (root / "slides").iterdir()) == slides_before
    assert older.read_text() == (ext.folder / "manual" / "slides" / "3bb-EN-Setup-current.tex").read_text()
    entry = bundled_copies.read_manifest(root)["ext:plugin:ollama"]
    assert entry["deck_lines"] == ["3ba-EN-Local-Models", "3bb-EN-Setup"]
    assert {"slides/3ba-EN-Local-Models-current.tex", "slides/3bb-EN-Setup-current.tex"} <= set(entry["files"])
    assert "\\slide{3ba-EN-Local-Models}" in deck(root) and "\\slide{3bb-EN-Setup}" in deck(root)
    assert extension_sync.plan(root, [ext]) == [] and not extension_sync.region_stale(root)


def test_two_extensions_with_one_block(tmp_path, root):
    first = make_extension(tmp_path, key="alpha", slides=("3ba-EN-Alpha",))
    second = make_extension(tmp_path, key="beta", slides=("3ba-EN-Beta",))
    parts = sync(root, [second, first])
    assert [p.name for p in parts] == ["ext:plugin:alpha"]
    clash, = extension_sync.block_clashes(root, [first, second])
    assert clash.startswith("The Beta plugin 1.0.0: its manual slides are not added")
    # the one in the project keeps the block, whatever the order
    assert extension_sync.plan(root, [second, first]) == []


def test_kinds_get_their_own_chapters_in_name_order(tmp_path, root):
    theme = make_extension(tmp_path, key="uni-graz", kind="theme", block="4c", slides=("4ca-EN-Theme-Uni-Graz",))
    zeta = make_extension(tmp_path, key="zeta", slides=("3za-EN-Zeta",), block="3z")
    sync(root, [zeta, theme, make_extension(tmp_path)])
    text = deck(root)
    assert text.index("% plugin ollama") < text.index("% plugin zeta") < text.index("\\section{Your themes}")
    # no divider file for themes in this bundle: the chapter has its heading but no divider slide
    assert "1ii-EN-Chapter-Your-Themes" not in text
    assert "\\newcommand{\\SMManualPartCSections}{2}" in text


def test_a_deck_without_markers_gets_them(tmp_path, root):
    path = root / "decks" / "slidemage-manual.tex"
    old = DECK
    for marker in (extension_sync.BODY_START, extension_sync.BODY_END):
        old = old.replace(f"\t{marker}\n", "")
    for marker in (extension_sync.PREAMBLE_START, extension_sync.PREAMBLE_END):
        old = old.replace(f"{marker}\n", "")
    write(path, old.replace("\n", "\r\n"))
    sync(root, [make_extension(tmp_path)])
    text = path.read_bytes().decode()
    assert "\n" not in text.replace("\r\n", "")              # the deck's own line ends
    assert text.index(extension_sync.BODY_END) < text.index("\\section{Appendix: Reference}")
    assert text.index(extension_sync.PREAMBLE_END) < text.index("\\begin{document}")
    assert "\t\\slide{3ba-EN-Local-Models}\r\n" in text


def test_a_manual_update_keeps_part_c(tmp_path, root, example):
    ext = make_extension(tmp_path)
    sync(root, [ext])
    write(example / "decks" / "slidemage-manual.tex", DECK.replace("\\section{Basics}", "\\section{Basics, new}"))
    ctx = ProjectContext.at(root)
    manual, = bundled_copies.plan_updates(root, latex_source=None, example_source=example)
    assert manual.name == MANUAL and manual.update == ["decks/slidemage-manual.tex"]
    bundled_copies.apply_update(ctx, manual, "v1.3.1", now=NOW)
    text = deck(root)
    assert "Basics, new" in text and "\\slide{3ba-EN-Local-Models}" in text
    assert extension_sync.plan(root, [ext]) == []


def test_without_the_manual_nothing_is_synced(tmp_path, root):
    (root / "decks" / "slidemage-manual.tex").unlink()
    assert extension_sync.plan(root, [make_extension(tmp_path)]) == []


def test_image_descriptions_of_the_extension_are_merged(tmp_path, root):
    image = "media/extensions/plugin-ollama/shot.png"
    alt = {image: {"role": "informative", "status": "auto", "short": "The model list"},
           "media/elsewhere.png": {"role": "informative", "status": "auto", "short": "not the extension's"}}
    sync(root, [make_extension(tmp_path, alt=alt)])
    store = alt_images.load_store(ProjectContext.at(root))
    assert store[image].short == "The model list" and "media/elsewhere.png" not in store


def test_project_start_adds_them_without_asking(tmp_path, root, example, monkeypatch, qapp):
    from conftest import wait_until
    from PySide6.QtWidgets import QMessageBox, QWidget

    from slidemage import project
    from slidemage.ui.workspace import maintenance

    monkeypatch.setattr(project, "template_dir", lambda name: {"latex": None, "example": example}[name])
    monkeypatch.setattr(extension_sync, "installed_extensions", lambda: [make_extension(tmp_path)])
    boxes = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: boxes.append(box.windowTitle()) or 0)
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, *a: boxes.append(title))

    class Toast:
        shown: list = []

        def show_message(self, text, error=False, timeout_ms=0):
            self.shown.append(text)

    class Window(QWidget):
        project = ProjectContext.at(root)
        reloaded = 0
        lines: list = []
        toast = Toast()

        def log(self, line):
            self.lines.append(line)

        def reload_decks(self):
            self.reloaded += 1

    window = Window()
    maintenance.check_bundled_copies(window)
    wait_until(lambda: window.reloaded)
    assert boxes == []
    assert window.toast.shown == ["Manual: added 2 slide(s) of the Ollama plugin 1.0.0."]
    assert "\\slide{3bb-EN-Setup}" in deck(root)


def test_the_extensions_row_says_which_block_clash_left_it_out(tmp_path, root):
    first = make_extension(tmp_path, key="alpha", slides=("3ba-EN-Alpha",))
    second = make_extension(tmp_path, key="beta", slides=("3ba-EN-Beta",))
    other = make_extension(tmp_path, key="gamma", slides=("3ca-EN-Gamma",), block="3c")
    # no project: the order alone decides
    assert extension_sync.block_clash_notes(None, [second, first, other]) == {
        "plugin-beta": "Its manual slides are not added to the manual: the Alpha plugin 1.0.0 uses the same slide ids "
                       "(3b..)."}
    # in a project, the one the project has keeps the block
    sync(root, [second])
    notes = extension_sync.block_clash_notes(root, [first, second, other])
    assert notes == {"plugin-alpha": "Its manual slides are not added to this project's manual: the Beta plugin "
                                     "1.0.0 uses the same slide ids (3b..)."}
    assert extension_sync.block_clash_notes(root, [first, other]) == {}
