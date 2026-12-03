# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Find in a presented PDF (docs/plans/presenter-find.md): the text of every page, searchable without regard to
case or accents, and the hits grouped by slide (frame), with the boxes of the matched text for highlighting.

No Qt: the index is built in a worker thread from a PyMuPDF document of its own, so the deck's document stays on
the GUI thread. Reading a page holds Python's lock for its duration (about 1.5 ms, measured on the 100-page manual),
so the worker pauses PAUSE seconds after every page unless it is told to hurry: with the pause the GUI thread waited
at most about 4 ms, without it up to about 16 ms.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pymupdf

from .frame_map import FrameMap

PAUSE = 0.001             # seconds after each page while the index is built in the background
MIN_QUERY = 2             # shorter queries find nothing (one letter would list every slide)
CONTEXT = 80              # characters of context on each side of a match (the panel shows two lines of it)
HYPHENS = "-­‐"   # a line ending in one of these continues the word on the next line
Box = tuple[float, float, float, float]
# SlideMage prints a slide's id in its corner in some versions: it is never the slide's title.
SLIDE_ID_RE = re.compile(r"^\(slide id:.*\)$")


def first_line(text: str) -> str:
    """A slide's title: its first line of text (beamer's frame title comes first), the slide id skipped."""
    for line in text.splitlines():
        line = " ".join(line.split())
        if line and not SLIDE_ID_RE.match(line):
            return line
    return ""


def section_starts(toc: list) -> list[tuple[int, str]]:
    """(first page, 0-based, title) of every section: the PDF outline's top level (beamer's \\section)."""
    if not toc:
        return []
    top = min(entry[0] for entry in toc)
    return sorted((entry[2] - 1, " ".join(str(entry[1]).split())) for entry in toc if entry[0] == top and entry[2] >= 1)


def section_of(starts: list[tuple[int, str]], page: int) -> str:
    found = ""
    for first, title in starts:
        if first <= page:
            found = title
    return found


def normalise_char(char: str) -> str:
    """What a character is searched as: decomposed (ligatures come apart), accents dropped, case folded."""
    decomposed = unicodedata.normalize("NFKD", char)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def normalise(text: str) -> str:
    """A query as it is searched for: each character normalised, any run of whitespace one space, trimmed."""
    return " ".join("".join(normalise_char(c) for c in text).split())


@dataclass
class PartText:
    """The text of the slide or the notes half of one page. `text` is the original text (for context), `norm` the
    searchable one; for every character of `norm`, `source` is its index in `text` and `boxes` its box (slide
    fractions, None for an inserted space) with the line it belongs to."""
    text: str = ""
    norm: str = ""
    source: list[int] = field(default_factory=list)
    boxes: list[Optional[tuple[int, Box]]] = field(default_factory=list)

    def find(self, query: str) -> list[int]:
        """Where `query` (normalised) starts in `norm`, without overlaps."""
        found, start = [], self.norm.find(query)
        while start >= 0:
            found.append(start)
            start = self.norm.find(query, start + len(query))
        return found

    def match_boxes(self, start: int, length: int) -> list[Box]:
        """The boxes of a match, one per line it touches."""
        merged: dict[int, list[float]] = {}
        for item in self.boxes[start:start + length]:
            if item is None:
                continue
            line, (x0, y0, x1, y1) = item
            box = merged.setdefault(line, [x0, y0, x1, y1])
            box[0], box[1], box[2], box[3] = min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)
        return [tuple(box) for box in merged.values()]

    def context(self, start: int, length: int) -> tuple[str, str, str]:
        """(before, match, after) in the original text around a match, on one line."""
        first, last = self.source[start], self.source[start + length - 1] + 1
        before = " ".join(self.text[max(0, first - CONTEXT):first].split())
        after = " ".join(self.text[last:last + CONTEXT].split())
        if first > CONTEXT:
            before = "…" + before
        if last + CONTEXT < len(self.text):
            after += "…"
        if self.text[first - 1:first].isspace() and before:
            before += " "
        if self.text[last:last + 1].isspace() and after:
            after = " " + after
        return before, " ".join(self.text[first:last].split()), after


def read_part(page: pymupdf.Page, clip: pymupdf.Rect) -> PartText:
    """The text inside `clip` with each character's box in fractions of `clip`."""
    part = PartText()
    text: list[str] = []
    width, height = clip.width or 1.0, clip.height or 1.0
    line_id = 0

    def add(char: str, box: Optional[tuple[int, Box]]) -> None:
        index = len(text)
        text.append(char)
        norm = " " if char.isspace() else normalise_char(char)
        for out in norm:
            if out == " " and (not part.norm or part.norm[-1] == " "):
                continue                    # one space between words, none at the start
            part.norm += out
            part.source.append(index)
            part.boxes.append(None if out == " " else box)

    def end_line(last_char: str) -> None:
        """A line break: a space, unless the line ended in a hyphen (the word goes on, and the hyphen is not
        searched)."""
        if last_char and last_char in HYPHENS and part.norm.endswith(normalise_char(last_char)):
            part.norm = part.norm[:-1]
            part.source.pop()
            part.boxes.pop()
            text.append("\n")
            return
        add("\n", None)

    data = page.get_text("rawdict", clip=clip, flags=pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_MEDIABOX_CLIP)
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            last = ""
            for span in line.get("spans", []):
                for char in span.get("chars", []):
                    x0, y0, x1, y1 = char["bbox"]
                    box = (max(0.0, (x0 - clip.x0) / width), max(0.0, (y0 - clip.y0) / height),
                           min(1.0, (x1 - clip.x0) / width), min(1.0, (y1 - clip.y0) / height))
                    add(char["c"], (line_id, box))
                    last = char["c"]
            line_id += 1
            end_line(last)
        add("\n", None)
    part.text = "".join(text)
    part.norm = part.norm.rstrip(" ")
    del part.source[len(part.norm):], part.boxes[len(part.norm):]
    return part


@dataclass(frozen=True)
class Hit:
    """One slide that contains the query. `page` is where to jump: the first reveal step that shows it."""
    slide: int                    # 1-based slide number (the page number without frame data)
    page: int                     # 0-based page to jump to
    step: int                     # 1-based reveal step of `page`
    steps: int                    # reveal steps of the slide
    in_notes: bool                # found only in the notes
    count: int                    # matches on `page` (in the notes, if in_notes)
    boxes: tuple[Box, ...]        # the matches on the slide of `page`, slide fractions (none if in_notes)
    context: tuple[str, str, str]  # (before, match, after) of the first match
    title: str = ""               # the slide's title (its first line of text)
    section: str = ""             # the section it belongs to ("" without one)


@dataclass
class FindIndex:
    slides: list[PartText]
    notes: list[Optional[PartText]]
    frames: tuple[tuple[int, int], ...]      # (first page, last page) of every slide
    titles: list[str] = field(default_factory=list)      # per slide
    sections: list[str] = field(default_factory=list)    # per slide, "" before the first section or without any

    @property
    def has_notes(self) -> bool:
        return any(part is not None and part.norm for part in self.notes)

    def search(self, query: str, notes: bool = True) -> list[Hit]:
        """The slides that contain `query`, in order; `notes` also searches the notes."""
        query = normalise(query)
        if len(query) < MIN_QUERY:
            return []
        hits = []
        for number, (first, last) in enumerate(self.frames, start=1):
            hit = self._hit(query, number, first, last, notes)
            if hit is not None:
                hits.append(hit)
        return hits

    def _hit(self, query: str, number: int, first: int, last: int, notes: bool) -> Optional[Hit]:
        about = {"title": self.titles[number - 1] if number <= len(self.titles) else "",
                 "section": self.sections[number - 1] if number <= len(self.sections) else ""}
        for page in range(first, last + 1):
            part = self.slides[page]
            starts = part.find(query)
            if starts:
                boxes = tuple(box for start in starts for box in part.match_boxes(start, len(query)))
                return Hit(number, page, page - first + 1, last - first + 1, False, len(starts), boxes,
                           part.context(starts[0], len(query)), **about)
        if not notes:
            return None
        for page in range(first, last + 1):
            part = self.notes[page]
            starts = part.find(query) if part is not None else []
            if starts:
                return Hit(number, page, page - first + 1, last - first + 1, True, len(starts), (),
                           part.context(starts[0], len(query)), **about)
        return None


class Cancelled(Exception):
    pass


def build_index(path: Path | str, frames: Optional[FrameMap], two_up: bool, *,
                cancel: Optional[threading.Event] = None, hurry: Optional[threading.Event] = None,
                report: Optional[Callable[[tuple[int, int]], None]] = None, pause: float = PAUSE) -> FindIndex:
    """Read every page of the PDF at `path` (a document of its own). `two_up`: the right half of every page is its
    notes (PresentationDeck.two_up). Pauses `pause` seconds after each page until `hurry` is set; raises Cancelled
    when `cancel` is set; `report((done, total))` after each page."""
    slides: list[PartText] = []
    notes: list[Optional[PartText]] = []
    with pymupdf.open(str(path)) as doc:
        total = doc.page_count
        starts = section_starts(doc.get_toc())
        for number in range(total):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            page = doc[number]
            rect = page.rect
            if two_up:
                half = rect.width / 2
                slides.append(read_part(page, pymupdf.Rect(rect.x0, rect.y0, rect.x0 + half, rect.y1)))
                notes.append(read_part(page, pymupdf.Rect(rect.x0 + half, rect.y0, rect.x1, rect.y1)))
            else:
                slides.append(read_part(page, rect))
                notes.append(None)
            if report is not None:
                report((number + 1, total))
            if pause > 0 and not (hurry is not None and hurry.is_set()):
                time.sleep(pause)
    if frames is not None and frames.frames and frames.frames[-1][1] == total - 1:
        grouped = frames.frames
    else:
        grouped = tuple((page, page) for page in range(total))
    return FindIndex(slides, notes, grouped, titles=[first_line(slides[first].text) for first, _last in grouped],
                     sections=[section_of(starts, first) for first, _last in grouped])
