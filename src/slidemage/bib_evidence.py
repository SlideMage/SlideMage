# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which entries of a .bib file a slide's render depends on, and their hash (render_key.KIND_BIBLIOGRAPHY).

biber reads the whole file for every slide of a deck with a bibliography, cited or not, so a manifest that hashed the
file made every preview out of date with each new entry (2027-01-02). Only the cited entries reach the page.

Where that cannot be told, the whole file counts: a slide that prints a bibliography or cites everything, and a file
whose braces do not match (biber then drops entries this module would still find). Free of Qt.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .fileio import text_sha256

_WHOLE_FILE_RE = re.compile(r"\\(?:print[a-z]*bib[a-z]*|printshorthands|bibliography(?![A-Za-z])|nocite\s*\{[^}]*\*)", re.I)
_CITE_RE = re.compile(r"\\[A-Za-z]*(?i:cite)[A-Za-z]*\*?")
_ARGUMENT_RE = re.compile(r"\s*(?:\[[^\]]*\]|\([^)]*\)|\{([^{}]*)\})")
_COMMENT_RE = re.compile(r"(?<!\\)%.*")
_KEY = r"[^\s{}\[\]()\"',%#\\=~]+"
_KEY_RE = re.compile(_KEY)
_ENTRY_RE = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")
_ENTRY_KEY_RE = re.compile(rf"\s*({_KEY})\s*,")
# Fields through which an entry takes data from others, and the one that gives it more names.
_LINKS_RE = re.compile(r"\b(?:crossref|xref|xdata|related|entryset)\s*=\s*[{\"]([^}\"]*)", re.I)
_IDS_RE = re.compile(r"\bids\s*=\s*[{\"]([^}\"]*)", re.I)


@dataclass
class Bibliography:
    """A parsed .bib file: the texts of each key's entries, with runs of white space made one space."""
    entries: dict[str, list[str]] = field(default_factory=dict)
    shared: list[str] = field(default_factory=list)         # @string and @preamble: any entry can use them
    whole: Optional[str] = None                             # the hash of a file whose entries cannot be told apart

    def digest(self, keys: Iterable[str]) -> str:
        """The hash of the entries `keys` names and of those they refer to. A key without an entry counts as such, so
        adding its entry changes the hash."""
        keys = set(keys)
        if not keys:
            return text_sha256("")          # nothing cited: nothing in the file reaches the page
        if self.whole is not None:
            return self.whole
        found, pending = {}, sorted(keys)
        while pending:
            key = pending.pop()
            if key in found:
                continue
            found[key] = self.entries.get(key, [])
            for block in found[key]:
                for names in _LINKS_RE.findall(block):
                    pending += _KEY_RE.findall(names)
        return text_sha256(json.dumps([sorted(found.items()), self.shared]))


def parse(text: str) -> Bibliography:
    bib = Bibliography()
    position = 0
    while match := _ENTRY_RE.search(text, position):
        position = match.end()
        if "%" in text[text.rfind("\n", 0, match.start()) + 1:match.start()]:
            continue                                        # in a comment line
        kind = match[1].lower()
        if kind == "comment":
            continue
        end = _closing(text, match.end(), match[2])
        if end is None:
            return Bibliography(whole=text_sha256(text))
        block = " ".join(text[match.start():end].split())
        if kind in ("string", "preamble"):
            bib.shared.append(block)
        elif key := _ENTRY_KEY_RE.match(text, match.end()):
            names = [key[1], *(name for ids in _IDS_RE.findall(block) for name in _KEY_RE.findall(ids))]
            for name in dict.fromkeys(names):
                bib.entries.setdefault(name, []).append(block)
        position = end
    return bib


def _closing(text: str, position: int, opening: str) -> Optional[int]:
    """The offset after the entry that `opening` began before `position`, None when it never ends."""
    depth = 0
    for match in re.compile(r"[{}]" if opening == "{" else r"[{})]").finditer(text, position):
        if match[0] == "{":
            depth += 1
        elif depth == 0:
            return match.end()
        elif match[0] == "}":
            depth -= 1
    return None


def cited_keys(texts: Iterable[str], bib: Bibliography) -> Optional[list[str]]:
    """The keys `texts` cite, None for the whole file. Besides the arguments of every \\...cite... command, each key of
    `bib` that stands in a text counts, since a macro of the project can cite under any name."""
    keys: set[str] = set()
    for text in texts:
        if _WHOLE_FILE_RE.search(text):
            return None
        text = _COMMENT_RE.sub("", text)
        keys.update(bib.entries.keys() & set(_KEY_RE.findall(text)))
        for command in _CITE_RE.finditer(text):
            position = command.end()
            while argument := _ARGUMENT_RE.match(text, position):
                position = argument.end()
                keys.update(name.strip() for name in (argument[1] or "").split(",") if _KEY_RE.fullmatch(name.strip()))
    return sorted(keys)
