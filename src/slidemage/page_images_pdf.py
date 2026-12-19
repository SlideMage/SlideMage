# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the images on a PDF page are, read in the raster child (preview_raster "page_layout", "media_sizes").

PyMuPDF lists a page's bitmaps with their boxes, but not the included PDFs (form XObjects), and it ignores clipping, so
a figure included with trim and clip would be as large as the whole file. So the page's content is read here: its
matrices and rectangular clips are followed to each "/Name Do", also inside the forms TeX and TikZ make themselves (a
clipped figure, a transparency group).
"""
from __future__ import annotations

import re

_TOKEN = re.compile(rb"""
    (?P<skip>[\x00\t\n\f\r ]+|%[^\r\n]*)
  | (?P<dict><<|>>)
  | (?P<hex><[0-9A-Fa-f\x00\t\n\f\r ]*>)
  | (?P<string>\()
  | (?P<name>/[^\x00\t\n\f\r ()<>\[\]{}/%]*)
  | (?P<number>[+-]?(?:\d+\.?\d*|\.\d+)(?=[\x00\t\n\f\r ()<>\[\]{}/%]|\Z))
  | (?P<word>[^\x00\t\n\f\r ()<>\[\]{}/%]+)
  | (?P<other>.)
""", re.X | re.S)
_STRING_PART = re.compile(rb"\\.|[()]", re.S)
_INLINE_IMAGE_END = re.compile(rb"[\x00\t\n\f\r ]EI(?=[\x00\t\n\f\r ]|\Z)")
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
MAX_DEPTH = 8       # forms within forms


def _string_end(content: bytes, start: int) -> int:
    """The offset after the "(...)" string that opens at `start`, its own parentheses balanced."""
    depth = 0
    for match in _STRING_PART.finditer(content, start):
        if match.group() == b"(":
            depth += 1
        elif match.group() == b")":
            depth -= 1
            if depth == 0:
                return match.end()
    return len(content)


def _times(m, n):
    """The matrix that applies `m` first, then `n` (PDF's order for cm)."""
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2],
            m[2] * n[1] + m[3] * n[3], m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


def _box(rect, matrix):
    """The upright box around `rect` (x0, y0, x1, y1) after `matrix`."""
    corners = [(x * matrix[0] + y * matrix[2] + matrix[4], x * matrix[1] + y * matrix[3] + matrix[5])
               for x in (rect[0], rect[2]) for y in (rect[1], rect[3])]
    xs, ys = zip(*corners)
    return min(xs), min(ys), max(xs), max(ys)


def _cut(box, clip):
    if clip is None:
        return box
    return max(box[0], clip[0]), max(box[1], clip[1]), min(box[2], clip[2]), min(box[3], clip[3])


def placed(content: bytes, names, matrix=IDENTITY, clip=None) -> list[tuple[str, tuple, tuple | None]]:
    """(name, matrix, clip) of every drawing ("/Name Do") of the objects `names` in the `content` of a page or form, in
    order: the matrix from the object's coordinates to the boxes', and the box the rectangular clips around it leave
    visible (None: all). `matrix` and `clip` are those the content starts with."""
    found: list[tuple[str, tuple, tuple | None]] = []
    stack, operands = [], []
    path: list = []             # the rectangles of the current path; None in it: something that is no rectangle
    clipping = False            # a W since the path began: it becomes a clip where the path ends
    position = 0
    while position < len(content):
        match = _TOKEN.match(content, position)
        position = match.end()
        kind = match.lastgroup
        if kind == "string":
            position = _string_end(content, match.start())
            continue
        if kind == "number":
            operands.append(float(match.group()))
            continue
        if kind == "name":
            operands.append(match.group()[1:].decode("latin-1"))
            continue
        if kind != "word":
            continue
        word = match.group()
        if word == b"q":
            stack.append((matrix, clip))
        elif word == b"Q":
            if stack:
                matrix, clip = stack.pop()
        elif word == b"cm" and len(operands) >= 6:
            matrix = _times(operands[-6:], matrix)
        elif word == b"re" and len(operands) >= 4:
            x, y, width, height = operands[-4:]
            path.append(_box((x, y, x + width, y + height), matrix))
        elif word in (b"m", b"l", b"c", b"v", b"y"):
            path.append(None)
        elif word in (b"W", b"W*"):
            clipping = True
        elif word in (b"n", b"f", b"F", b"f*", b"S", b"s", b"B", b"B*", b"b", b"b*"):
            if clipping and len(path) == 1 and path[0] is not None:
                clip = _cut(path[0], clip)
            path, clipping = [], False
        elif word == b"Do" and operands and operands[-1] in names:
            found.append((operands[-1], matrix, clip))
        elif word == b"ID":
            end = _INLINE_IMAGE_END.search(content, position)
            position = end.end() if end is not None else len(content)
        operands = []
    return found


def _numbers(doc, xref: int, key: str) -> list[float]:
    kind, value = doc.xref_get_key(xref, key)
    return [float(v) for v in value.strip("[] ").split()] if kind == "array" else []


def read_images(doc, page) -> list[list]:
    """The bitmaps and included PDFs of the page, in content order: [x0, y0, x1, y1, width, height], the box in points
    from the top-left, cut to what its clips leave visible (an image clipped away altogether is left out), then the
    file's own size: a bitmap's pixels, an included PDF's page in points."""
    bitmaps: dict[int, dict[str, tuple]] = {}       # {xref of the form that draws it, 0 the page: {name: pixels}}
    forms: dict[int, dict[str, int]] = {}           # likewise {name: xref}
    for image in page.get_images(full=True):
        bitmaps.setdefault(image[9], {})[image[7]] = (image[2], image[3])
    for xref, name, parent, _ in page.get_xobjects():
        forms.setdefault(parent, {})[name] = xref
    found = []

    def read(content: bytes, parent: int, matrix, clip, depth: int) -> None:
        here, inside = bitmaps.get(parent, {}), forms.get(parent, {})
        if not here and not inside:
            return
        for name, at, visible in placed(content, {*here, *inside}, matrix, clip):
            if name in here:
                rect, size = (0, 0, 1, 1), here[name]
            else:
                xref = inside[name]
                rect, own = _numbers(doc, xref, "BBox"), _numbers(doc, xref, "Matrix")
                if len(rect) != 4:
                    continue
                at = _times(own, at) if len(own) == 6 else at
                size = (abs(rect[2] - rect[0]), abs(rect[3] - rect[1]))
            box = _cut(_box(rect, at), visible)
            if not (box[0] < box[2] and box[1] < box[3]):
                continue
            # TeX marks an included PDF's page; any other form is a piece of the page itself.
            if name in here or doc.xref_get_key(inside[name], "PTEX.PageNumber")[0] != "null":
                found.append([*box, *size])
            elif depth < MAX_DEPTH:
                read(doc.xref_stream(inside[name]) or b"", inside[name], at, box, depth + 1)

    read(page.read_contents(), 0, tuple(page.transformation_matrix), None, 0)
    return found


def _bitmap_size(file) -> tuple[int, int] | None:
    """(width, height) in pixels of the PNG or JPEG open in `file`, from its header; None for another kind."""
    head = file.read(24)
    if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) == 24:
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    if not head.startswith(b"\xff\xd8"):
        return None
    file.seek(2)
    while (byte := file.read(1)) == b"\xff":
        while (kind := file.read(1)) == b"\xff":       # fill bytes
            pass
        if not kind or kind in (b"\xd9", b"\xda"):      # the end, or the picture's data, before its size
            return None
        length = int.from_bytes(file.read(2), "big")
        if 0xC0 <= kind[0] <= 0xCF and kind[0] not in (0xC4, 0xC8, 0xCC):       # a frame header: depth, height, width
            frame = file.read(5)
            return int.from_bytes(frame[3:5], "big"), int.from_bytes(frame[1:3], "big")
        file.seek(length - 2, 1)
    return None


def file_sizes(path: str) -> list[list[float]]:
    """The size of an image file as read_images gives it for that file: [[pixels, pixels]] of a bitmap, each page's
    [width, height] in points of a PDF; [] when it cannot be read (a damaged or missing file, another format)."""
    import pymupdf

    try:
        if path.lower().endswith(".pdf"):
            with pymupdf.open(path) as doc:
                return [[page.cropbox.width, page.cropbox.height] for page in doc]
        with open(path, "rb") as file:
            size = _bitmap_size(file)
        return [list(size)] if size else []
    except (OSError, ValueError, RuntimeError):     # PyMuPDF's errors are RuntimeErrors
        return []
