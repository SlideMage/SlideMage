# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The images on a rendered slide page and which command of the slide's source placed each one, for a preview tool that
pins things to images (plugin_api.PageImage, PreviewPage.images).

The PDF does not name an image's file, but it holds the file's own size (a bitmap's pixels, an included PDF's page), so
an image on the page is the one of the source's files with that size. Files of the same size are told apart by their
order, and only where the page shows as many of them as the source names; otherwise (the same picture on several
reveal steps, a logo of the theme with the size of the slide's picture) they get no source range.

Pure Python; the PDF and the image files are read in the raster child (page_images_pdf).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

from .plugin_api import PageImage

RawImage = tuple[float, float, float, float, float, float]   # x0, y0, x1, y1 (points, top-left), the file's own size
Sizes = Mapping[str, Sequence[Sequence[float]]]              # {path as the source writes it: its pages' own sizes}

# The commands that load an image file themselves: their optional argument, then the file.
_COMMAND = re.compile(r"\\(?:(includegraphics)\*?|(cornerfigure|fitfigure)|begin\s*\{(besidefigure)\})(?![A-Za-z])")
_SIZED = re.compile(r"(?:^|,)\s*(?:width|height)\s*=")      # \cornerfigure takes a file only with one of these keys
_PAGE = re.compile(r"(?:^|,)\s*page\s*=\s*(\d+)")
_COMMENT = re.compile(r"(?<!\\)%[^\n]*")
EXTENSIONS = ("", ".pdf", ".png", ".jpg", ".jpeg")
TOLERANCE = 0.02            # points or pixels: TeX writes an included PDF's size to about three decimals


@dataclass(frozen=True)
class SourceImage:
    """A command of the slide's source that places an image file: text[start:end], optional argument and file name
    included; `page` is the page it takes of a PDF."""

    path: str
    start: int
    end: int
    page: int = 1


def _argument(text: str, at: int, opening: str, closing: str) -> Optional[tuple[int, int]]:
    """[start, end) of the content of the argument that opens at or after `at` (spaces before it skipped), braces in it
    balanced; None when there is none."""
    while at < len(text) and text[at].isspace():
        at += 1
    if text[at:at + 1] != opening:
        return None
    depth, i = 0, at + 1
    while i < len(text):
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char == closing and depth == 0:
            return at + 1, i
        depth += (char == "{") - (char == "}")
        if depth < 0:
            return None
        i += 1
    return None


def source_images(text: str) -> list[SourceImage]:
    """The commands of `text` that place an image file, in order; not in comments, and not where the file name comes
    from a macro."""
    masked = _COMMENT.sub(lambda match: " " * len(match.group(0)), text)
    found = []
    for match in _COMMAND.finditer(masked):
        optional = _argument(masked, match.end(), "[", "]")
        file = _argument(masked, optional[1] + 1 if optional else match.end(), "{", "}")
        if file is None:
            continue
        options = masked[slice(*optional)] if optional else ""
        path = masked[slice(*file)].strip()
        if not path or "\\" in path or "#" in path:
            continue
        if (match.group(2) == "cornerfigure" or match.group(3)) and not _SIZED.search(options):
            continue
        page = _PAGE.search(options)
        found.append(SourceImage(path, match.start(), file[1] + 1, int(page.group(1)) if page else 1))
    return found


def file_of(root: Path, path: str) -> Optional[Path]:
    """The file `path` (as a slide names it, from the project folder; the extension may be left out); None without."""
    for extension in EXTENSIONS:
        file = root / (path + extension)
        if file.is_file():
            return file
    return None


def match(raw: Sequence[RawImage], text: Optional[str], sizes: Sizes) -> tuple[PageImage, ...]:
    """The page's images (`raw`, in content order) with the command in `text` (the source the page was rendered from)
    that placed each; every source None when `text` is None. `sizes`: the own sizes of the files `text` names."""
    sources: list[Optional[SourceImage]] = [None] * len(raw)
    by_size: dict[tuple, list[SourceImage]] = defaultdict(list)
    for image in source_images(text) if text is not None else ():
        pages = sizes.get(image.path) or ()
        if image.page <= len(pages):
            size = tuple(float(v) for v in pages[image.page - 1])
            known = next((k for k in by_size if _same(k, size)), size)
            by_size[known].append(image)
    for size, images in by_size.items():
        shown = [k for k, image in enumerate(raw) if _same(image[4:6], size)]
        if len(shown) == len(images):
            for k, image in zip(shown, images):
                sources[k] = image
    return tuple(PageImage(source.path if source else "", tuple(float(v) for v in image[:4]),
                           (source.start, source.end) if source else None) for image, source in zip(raw, sources))


def _same(one: Sequence[float], other: Sequence[float]) -> bool:
    return abs(one[0] - other[0]) <= TOLERANCE and abs(one[1] - other[1]) <= TOLERANCE
