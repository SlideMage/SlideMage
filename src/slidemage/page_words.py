# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The words on a rendered slide page and where each one is in the slide's source text, for a preview tool that pins
things to words (plugin_api.PageWord, PreviewPage.words).

SyncTeX cannot say it: beamer reads a whole frame as one macro argument, so every word of a frame carries the line of
its \\end{frame}. Instead the page's words, in the order TeX typeset them (the PDF's content order), are aligned with
the words of the source text in reading order, the way a diff aligns two texts: a word is matched only where both
sides agree on a run around it, so a word repeated on the slide still gets its own occurrence. A page word with no
counterpart (the footer, a hyphenated word split over two lines, text from a macro) gets no source range.

Pure Python apart from reading the PDF, which the raster child does (preview_raster "page_words").
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Iterable, Optional, Sequence

from .plugin_api import PageWord

RawWord = tuple[float, float, float, float, str]     # (x0, y0, x1, y1, text) in PDF points from the top-left

# What is not text in a slide's source: a comment, \begin{...} and \end{...} with their environment's name, a control
# word or symbol. Everything else between whitespace, braces, brackets and ~ is a candidate word.
_NOT_TEXT = re.compile(r"(?<!\\)%[^\n]*|\\(?:begin|end)\s*\{[^{}]*\}|\\[A-Za-z@]+\*?|\\.")
_WORD = re.compile(r"[^\s{}\[\]~]+")
_CORE = re.compile(r"\w(?:.*\w)?", re.S)       # a word without the punctuation around it


def normalized(text: str) -> str:
    """A word as the matching compares it: ligatures and accents composed (NFKC), case folded, punctuation and
    symbols dropped ("Flat." -> "flat", "ﬁrst" -> "first", "it’s" -> "its")."""
    return "".join(char for char in unicodedata.normalize("NFKC", text).casefold() if char.isalnum())


def source_words(text: str) -> list[tuple[str, int, int]]:
    """The candidate words of a slide's source in order: (normalized word, start, end) with [start, end) the word in
    `text` without punctuation around it. Commands, environment names and comments are left out; arguments stay
    (\\textbf{bold} gives "bold")."""
    masked = _NOT_TEXT.sub(lambda match: " " * len(match.group(0)), text)
    found = []
    for found_word in _WORD.finditer(masked):
        core = _CORE.search(found_word.group(0))
        if core is None:
            continue
        start, end = found_word.start() + core.start(), found_word.start() + core.end()
        key = normalized(text[start:end])
        if key:
            found.append((key, start, end))
    return found


def match(raw: Sequence[RawWord], text: Optional[str]) -> tuple[PageWord, ...]:
    """The page's words (`raw`, in content order) with where each is in `text` (the source the page was rendered
    from); every source range None when `text` is None."""
    pdf = [normalized(word[4]) for word in raw]
    ranges: list[Optional[tuple[int, int]]] = [None] * len(raw)
    if text is not None:
        source = source_words(text)
        matcher = difflib.SequenceMatcher(None, pdf, [key for key, _, _ in source], autojunk=False)
        for block in matcher.get_matching_blocks():
            for k in range(block.size):
                if pdf[block.a + k]:
                    _, start, end = source[block.b + k]
                    ranges[block.a + k] = (start, end)
    return tuple(PageWord(word[4], (float(word[0]), float(word[1]), float(word[2]), float(word[3])), span)
                 for word, span in zip(raw, ranges))


def word_at(words: Iterable[PageWord], x_pt: float, y_pt: float) -> Optional[PageWord]:
    """The word whose box holds the point (PDF points from the page's top-left), the nearest center if boxes overlap;
    None when no box holds it."""
    hits = [word for word in words
            if word.box[0] <= x_pt <= word.box[2] and word.box[1] <= y_pt <= word.box[3]]
    if not hits:
        return None
    return min(hits, key=lambda w: abs((w.box[0] + w.box[2]) / 2 - x_pt) + abs((w.box[1] + w.box[3]) / 2 - y_pt))
