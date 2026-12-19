# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The images on a rendered page and which command of the slide's source placed each (page_images, page_images_pdf,
PreviewPage.images): the source's image commands, their place on the page with clips, the files' own sizes, and a real
LuaLaTeX page."""
from __future__ import annotations

import shutil

import pymupdf
import pytest

from slidemage import page_images, page_images_pdf, preview_raster_client


def picture(path, width, height):
    """A bitmap or (by its extension) a one-page PDF of that size."""
    if path.suffix == ".pdf":
        with pymupdf.open() as doc:
            doc.new_page(width=width, height=height).draw_rect((1, 1, width - 1, height - 1), fill=(1, 0, 0))
            doc.save(path)
    else:
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
        pixmap.clear_with(120)
        pixmap.save(path)
    return path


def test_the_source_s_image_commands_with_their_options_and_not_those_in_comments():
    text = ("\\includegraphics[height=2cm, alt={a ] b}]{media/a.png} % \\includegraphics{media/no.png}\n"
            "\\cornerfigure[corner=se, width=3cm]{media/b} \\cornerfigure[corner=se]{just text}\n"
            "\\cornerfigure{\\includegraphics[page=3]{media/c.pdf}}\n"
            "\\begin{besidefigure}[height=2cm]{media/d.jpg}text\\end{besidefigure}\n"
            "\\fitfigure{media/e.png} \\includegraphics{\\mypath} \\includegraphicsx{media/no.png}\n")
    found = page_images.source_images(text)
    assert [(i.path, i.page) for i in found] == [("media/a.png", 1), ("media/b", 1), ("media/c.pdf", 3),
                                                 ("media/d.jpg", 1), ("media/e.png", 1)]
    assert text[found[0].start:found[0].end] == "\\includegraphics[height=2cm, alt={a ] b}]{media/a.png}"
    assert text[found[3].start:found[3].end] == "\\begin{besidefigure}[height=2cm]{media/d.jpg}"


def test_images_are_matched_by_their_file_s_size_and_only_for_certain():
    text = "\\includegraphics{a} \\includegraphics{b} \\includegraphics{c} \\includegraphics{d}"
    sizes = {"a": [[10, 20]], "b": [[30, 40]], "c": [[30, 40]], "d": []}
    raw = [(0, 0, 1, 1, 30, 40), (2, 0, 3, 1, 10, 20), (4, 0, 5, 1, 30.004, 40), (6, 0, 7, 1, 9, 9)]
    found = page_images.match(raw, text, sizes)
    assert [i.path for i in found] == ["b", "a", "c", ""]               # same size: in order; an unknown one: none
    assert text[slice(*found[0].source)] == "\\includegraphics{b}" and found[3].source is None
    # The page shows one of the two files of one size: which one is not certain.
    assert [i.path for i in page_images.match(raw[:2], text, sizes)] == ["", "a"]
    assert all(i.source is None for i in page_images.match(raw, None, {}))


def test_images_are_followed_through_matrices_clips_strings_and_inline_images():
    content = (b"q 100 0 0 50 10 20 cm /Im1 Do Q\n"
               b"BT (a \\) /Im1 Do (nested) ) Tj ET\n"                     # in a string: nothing is drawn
               b"BI /W 1 /H 1 ID \x00/Im1 Do\x01 EI\n"                    # in an inline image's data
               b"q 0 0 40 30 re W n 100 0 0 100 0 0 cm /Im1 Do Q\n"       # clipped
               b"q 0 10 -20 0 60 5 cm /Im1 Do Q /Fm9 Do\n")               # turned by 90 degrees; not asked for
    assert page_images_pdf.placed(content, {"Im1"}) == [
        ("Im1", (100, 0, 0, 50, 10, 20), None), ("Im1", (100, 0, 0, 100, 0, 0), (0, 0, 40, 30)),
        ("Im1", (0, 10, -20, 0, 60, 5), None)]


def test_the_raster_child_reads_the_sizes_of_image_files(tmp_path):
    files = [picture(tmp_path / "a.png", 30, 20), picture(tmp_path / "b.jpg", 31, 21), picture(tmp_path / "c.pdf", 90, 60)]
    broken = tmp_path / "d.png"
    broken.write_bytes(b"no picture")
    assert preview_raster_client.media_sizes([*files, broken, tmp_path / "missing.pdf"]) == \
        [[[30, 20]], [[31, 21]], [[90, 60]], [], []]


@pytest.mark.skipif(shutil.which("latexmk") is None or shutil.which("lualatex") is None,
                    reason="needs a TeX installation")
@pytest.mark.usefixtures("same_tex_configuration")
def test_a_real_slide_s_images_are_found_in_its_source(tmp_path):
    from conftest import EXAMPLE_PROJECT
    from slidemage import preview_target, project

    root = tmp_path / "example"
    shutil.copytree(EXAMPLE_PROJECT.root, root, ignore=project._ignore_template_build_output)
    ctx = project.ProjectContext.at(root)
    picture(root / "media" / "zz-a.png", 300, 200)
    picture(root / "media" / "zz-b.jpg", 400, 200)
    picture(root / "media" / "zz-c.pdf", 120, 60)
    path = ctx.slides_dir / "zz8-EN-Images-current.tex"
    text = ("\\setSlideVersion{1-0-0}\n\\begin{standardframe}{Images}\n"
            "\t\\includegraphics[width=30mm]{media/zz-a.png}\n"
            "\t\\includegraphics[trim=0 0 60bp 0, clip, height=15mm]{media/zz-c}\n"
            "\t\\cornerfigure[corner=se, width=40mm]{media/zz-b.jpg}\n"
            "\\end{standardframe}\n")
    path.write_text(text, encoding="utf-8")
    pdf = preview_target.render_text(preview_target.for_path(ctx, path), text, "instructor", "EN", log=lambda _: None)
    (_, _, raw), = preview_raster_client.page_layout(pdf)
    names = ["media/zz-a.png", "media/zz-c", "media/zz-b.jpg"]
    sizes = dict(zip(names, preview_raster_client.media_sizes([page_images.file_of(root, name) for name in names])))
    images = {i.path: i for i in page_images.match(raw, text, sizes) if i.source is not None}
    assert set(images) == set(names)
    assert text[slice(*images["media/zz-b.jpg"].source)].startswith("\\cornerfigure[")
    mm = 72 / 25.4

    def size(name):
        x0, y0, x1, y1 = images[name].box
        return (x1 - x0) / mm, (y1 - y0) / mm
    assert size("media/zz-a.png") == pytest.approx((30, 20), abs=0.1)
    assert size("media/zz-c") == pytest.approx((15, 15), abs=0.1)       # half of the page is cut off
    assert size("media/zz-b.jpg") == pytest.approx((40, 20), abs=0.1)
