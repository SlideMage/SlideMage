# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The list of slide versions a deck keeps, in its preamble (archive.py writes it).

    % SlideMage: archived 2026-12-21. The slide versions this deck keeps (written by SlideMage):
    \makeatletter
    \declare@file@substitution{slides/abc-EN-Title-current.tex}{slides/abc-EN-Title-v1-2-0.tex}
    \makeatother
    % SlideMage: end of the slide versions

The deck's calls stay as they are written: LaTeX's file substitution (LaTeX 2020-10) loads the frozen version
wherever a call names a listed slide, whatever the call (\slide, \slidestep, \slidefinal, \conditionalslide, ...)
and also inside a topic block. A slide that is not listed follows its current file. A pinned call
(\slideversion{ID}{1-0-0}) names its own version and ignores the list. The deck compiles the same outside SlideMage.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import Optional

from .slide_language import current_name, frozen_name
from .tex_source import is_commented

_HEAD_RE = re.compile(r"^% SlideMage: (?:archived (\d{4}-\d{2}-\d{2})\. )?The slide versions this deck keeps[^\r\n]*\r?\n",
                      re.MULTILINE)
_END = "% SlideMage: end of the slide versions"
_BLOCK_RE = re.compile(_HEAD_RE.pattern + r".*?^" + re.escape(_END) + r"[^\r\n]*(?:\r?\n|\Z)", re.MULTILINE | re.DOTALL)
_ENTRY_RE = re.compile(r"^[ \t]*\\declare@file@substitution\{slides/(?P<slug>[^{}]+)-current\.tex\}"
                       r"\{slides/(?P=slug)-v(?P<version>\d+-\d+-\d+)\.tex\}", re.MULTILINE)
_BEGIN_RE = re.compile(r"\\begin\{document\}")


def read(text: str) -> dict[str, str]:
    """{id-slug: version ("1-2-0")} of the deck text's list, empty without one. Read from the lines LaTeX acts on,
    so a text whose comments were taken out has its list too."""
    if "\\declare@file@substitution" not in text:
        return {}
    return {m.group("slug"): m.group("version") for m in _ENTRY_RE.finditer(text)}


def has_list(text: str) -> bool:
    return _BLOCK_RE.search(text) is not None


def archived_on(text: str) -> Optional[date]:
    """The day the deck was archived, as its list records it."""
    head = _HEAD_RE.search(text)
    try:
        return date.fromisoformat(head.group(1)) if head and head.group(1) else None
    except ValueError:
        return None


def write(text: str, versions: Mapping[str, str], archived: Optional[date] = None) -> str:
    """`text` with exactly this list, in place of the one it has. Without versions and date the list goes. A new
    list stands right before \\begin{document}. ValueError for a text that has none."""
    eol = "\r\n" if "\r\n" in text else "\n"
    if not versions and archived is None:       # nothing kept, nothing to record
        return _BLOCK_RE.sub("", text, count=1)
    state = f"archived {archived.isoformat()}. " if archived else ""
    block = eol.join([
        f"% SlideMage: {state}The slide versions this deck keeps (written by SlideMage):",
        "\\makeatletter",
        *(f"\\declare@file@substitution{{slides/{current_name(slug)}}}{{slides/{frozen_name(slug, version)}}}"
          for slug, version in sorted(versions.items())),
        "\\makeatother", _END]) + eol
    found = _BLOCK_RE.search(text)
    if found:
        return text[:found.start()] + block + text[found.end():]
    begin = next((m for m in _BEGIN_RE.finditer(text) if not is_commented(text, m.start())), None)
    if begin is None:
        raise ValueError("The deck has no \\begin{document}.")
    at = text.rfind("\n", 0, begin.start()) + 1
    if text[at:begin.start()].strip():       # \begin{document} shares its line: the list goes between
        return text[:begin.start()] + "%" + eol + block + text[begin.start():]
    return text[:at] + block + text[at:]


def change(text: str, changes: Mapping[str, Optional[str]]) -> str:
    """`text` with these slides of its list on another version, or (None) taken off it: they follow again."""
    versions = read(text)
    versions.update({slug: version for slug, version in changes.items() if version is not None})
    for slug, version in changes.items():
        if version is None:
            versions.pop(slug, None)
    return write(text, versions, archived_on(text)) if has_list(text) or versions else text


def rename(text: str, mapping: Mapping[str, str]) -> str:
    """`text` with the listed slides of `mapping` (id-slug -> new id-slug) under their new names."""
    versions = read(text)
    if not any(slug in mapping for slug in versions):
        return text
    return write(text, {mapping.get(slug, slug): version for slug, version in versions.items()}, archived_on(text))
