# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The slides of shared blocks, written into a deck when it is archived (archive.py).

A deck that says \slideblock{topic} shows whatever blocks/topic.tex lists today, so an archived one would change with
the block. Archiving puts the block's text in place of the call, between two comment lines that say where it is from:

    % SlideMage: copied from slideblock{topic}
    \slide{abc-EN-Title}
    % SlideMage: end of the copy from slideblock{topic}

The call stands there without its backslash, so nothing that looks for calls finds it. link_again() puts the call back
exactly as it was. `\input{blocks/topic}` is treated the same way.
"""
from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

from .deck_language import masked
from .deck_scan import Deck
from .fileio import read_text_exact
from .project import ProjectContext
from .tex_source import INPUT_RE

_COPY_RE = re.compile(
    r"% SlideMage: copied from (?P<call>(?:slideblock|input|include)\s*\{(?P<name>[^{}]+)\})\r?\n"
    r"(?P<text>.*?)"
    r"% SlideMage: end of the copy from (?P=call)(?: \(the line goes on\)\r?\n)?", re.DOTALL)
_ENDINPUT_RE = re.compile(r"\\endinput(?![A-Za-z@])")


@dataclass(frozen=True)
class BlockCopy:
    """A block an archived deck holds a copy of."""
    key: str                # the block's file stem
    exists: bool            # the shared block is still there
    changed: bool           # and has another text by now


def _key(name: str) -> str:
    return name.strip().replace("\\", "/").removeprefix("blocks/").removesuffix(".tex")


def _content(path, eol: str) -> str:
    """The block's text as TeX reads it, on whole lines."""
    text = read_text_exact(path).replace("\r\n", "\n")
    if end := _ENDINPUT_RE.search(masked(text)):
        text = text[:end.start()]
    return (text if not text or text.endswith("\n") else text + "\n").replace("\n", eol)


def copy_blocks(ctx: ProjectContext, deck: Deck, text: str) -> str:
    """`text` (the deck's, with other paths perhaps) with every shared block it links written out."""
    eol = "\r\n" if "\r\n" in text else "\n"
    mask = masked(text)
    begin = mask.find("\\begin{document}")
    for match in reversed(list(INPUT_RE.finditer(mask, max(begin, 0)))):
        name = match.group(1)
        if not match.group().startswith("\\slideblock") and not name.strip().startswith("blocks/"):
            continue
        path = ctx.blocks_dir / f"{_key(name)}.tex"
        if not path.is_file():
            continue            # a missing block fails as before
        call = match.group()[1:]
        end = text.find("\n", match.end())
        rest = text[match.end():end if end >= 0 else len(text)].strip()
        copy = (f"% SlideMage: copied from {call}{eol}{_content(path, eol)}% SlideMage: end of the copy from {call}"
                + (f" (the line goes on){eol}" if rest else ""))
        text = text[:match.start()] + copy + text[match.end():]
    return text


def copies(ctx: ProjectContext, text: str) -> list[BlockCopy]:
    """The blocks `text` holds copies of, each once, in order."""
    found = {}
    for match in _COPY_RE.finditer(text):
        key = _key(match.group("name"))
        path = ctx.blocks_dir / f"{key}.tex"
        exists = path.is_file()
        found.setdefault(key, BlockCopy(key, exists, exists and _content(path, "\n") != match.group("text").replace("\r\n", "\n")))
    return list(found.values())


def link_again(text: str, keys: Collection[str]) -> str:
    """`text` with the copies of the blocks `keys` turned back into the calls they came from."""
    return _COPY_RE.sub(lambda m: "\\" + m.group("call") if _key(m.group("name")) in keys else m.group(), text)
