# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
r"""\SMUseBibliography for a deck that cites but loads no bibliography (2026-12-08).

A deck made by File > New deck... has no \SMUseBibliography line, and it gets none: the command loads biblatex with
backend=biber, which makes latexmk run biber and one more LuaLaTeX pass on every compile (each SlideMage compile
starts in a fresh build folder), whether the deck cites anything or not. So a compile adds the line to its own
wrapper's preamble instead, and only when the deck body, or one of the slides it typesets, cites something. The
deck file on disk never changes.

The line goes right before the preamble's \begin{document}, after the template, and is guarded in TeX: when
biblatex is already loaded (a template, or a package the deck loads, did it) it does nothing.

The second half is about where the call finds its file. \SMUseBibliography[x.bib] looks for x.bib and then
../x.bib from the folder the deck compiles in (SlideMage.bib without an argument), which is right in decks/ and one
level short in decks/archive/. one_level_down() gives a call the argument that finds the same file from there, and
one_level_up() takes it back exactly as it was.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from .tex_source import blanked_verbatim, masked_same_length

# Any citation command: \cite, \textcite, \parencite, \footcite, \fullcite, \autocite, \citeauthor, \nocite, the
# citation formats' own \fullcitenodoi, \parenciteplusjournal, \textciteplusjournal, the capitalized \Textcite...;
# \printbibliography needs biblatex as well.
CITATION_RE = re.compile(r"\\(?:[A-Za-z]*(?i:cite)[A-Za-z]*|printbibliography)(?![A-Za-z])")
# A preamble that already sets up a bibliography of its own: SlideMage's command, biblatex or natbib loaded
# directly, or a .bib file registered.
BIBLIOGRAPHY_SETUP_RE = re.compile(
    r"\\SMUseBibliography(?![A-Za-z])|\\addbibresource(?![A-Za-z])"
    r"|\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\])?\s*\{[^}]*\b(?:biblatex|natbib)\b")
BEGIN_DOCUMENT_RE = re.compile(r"\\begin\s*\{document\}")
# What the compile adds; \addbibresource is defined once biblatex is loaded.
LINE = ("% Added by SlideMage for this compile: the deck cites, and its preamble loads no bibliography.\n"
        "\\ifdefined\\addbibresource\\else\\SMUseBibliography\\fi\n")


DEFAULT_FILE = "SlideMage.bib"
# A call, not a definition or test of the command. Matched on the _live text, where a comment is spaces: LaTeX, too,
# looks past both for the "[".
_CALL_RE = re.compile(
    r"(?<!\\ifdefined)(?<!\\ifx)(?<!\\let)(?<!\\def)(?<!command\{)(?<!command\*\{)"
    r"\\SMUseBibliography(?![A-Za-z])(?:(?P<gap>\s*)\[(?P<file>[^\]]*)\])?")
_ABSOLUTE_RE = re.compile(r"[A-Za-z]:|[/~]")


def _live(text: str) -> str:
    """`text` without comments, verbatim bodies, \\verb and \\iffalse blocks."""
    return masked_same_length(blanked_verbatim(text))


def cites(text: str) -> bool:
    """Whether `text` has a citation command outside comments and verbatim."""
    return CITATION_RE.search(_live(text)) is not None


def sets_up_bibliography(preamble: str) -> bool:
    """Whether `preamble` loads a bibliography itself (\\SMUseBibliography, biblatex, natbib, \\addbibresource)."""
    return BIBLIOGRAPHY_SETUP_RE.search(_live(preamble)) is not None


def needed(preamble: str, texts: Iterable[str]) -> bool:
    """Whether a compile of `preamble` with `texts` (the body, the slides it typesets) needs the line added."""
    if not preamble or sets_up_bibliography(preamble):
        return False
    return any(cites(text) for text in texts)


def with_line(preamble: str) -> str:
    """`preamble` with LINE right before its (last live) \\begin{document}, or at its end when it has none."""
    live = _live(preamble)
    match = None
    for match in BEGIN_DOCUMENT_RE.finditer(live):
        pass
    if match is None:
        return preamble + ("" if preamble.endswith("\n") else "\n") + LINE
    start = match.start()
    before = preamble[:start]
    return before + ("" if not before or before.endswith("\n") else "\n") + LINE + preamble[start:]


def ensure(preamble: str, texts: Iterable[str]) -> str:
    """`preamble`, with LINE when `needed`."""
    return with_line(preamble) if needed(preamble, texts) else preamble


def read_texts(paths: Iterable[Path]) -> list[str]:
    """The text of each file of `paths` that exists (a missing slide is TeX's error to report, not this one's)."""
    out = []
    for path in dict.fromkeys(paths):
        try:
            out.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return out


def called_files(text: str) -> list[str]:
    """The .bib file each live \\SMUseBibliography call of `text` names, as written (DEFAULT_FILE without argument)."""
    return [DEFAULT_FILE if m["file"] is None else m["file"].strip(" \t\r\n{}") for m in _CALL_RE.finditer(_live(text))]


def _rewrite(text: str, change: Callable[[re.Match, str], str]) -> str:
    """`text` with `change(match, its source text)` in place of each live call."""
    out, pos = [], 0
    for match in _CALL_RE.finditer(_live(text)):
        out += [text[pos:match.start()], change(match, text[match.start():match.end()])]
        pos = match.end()
    return "".join([*out, text[pos:]])


def one_level_down(text: str, wanted: Callable[[str], bool] = lambda _name: True) -> str:
    r"""`text` for a folder one level deeper: "../" before the file of each call whose file name is `wanted`.
    \SMUseBibliography and \SMUseBibliography[SlideMage.bib] mean the same; a space before the "[" marks the second,
    so that one_level_up() can tell them apart."""
    def change(match: re.Match, source: str) -> str:
        if match["file"] is None:
            return f"{source}[../{DEFAULT_FILE}]" if wanted(DEFAULT_FILE) else source
        name = match["file"].lstrip(" \t\r\n{")
        if not name.strip(" \t\r\n}") or _ABSOLUTE_RE.match(name) or not wanted(name.strip(" \t\r\n}")):
            return source
        at = match.end("file") - len(name) - match.start()
        moved = f"{source[:at]}../{source[at:]}"
        if match["file"] == DEFAULT_FILE:
            gap = match.start("gap") - match.start()
            moved = f"{moved[:gap]} {moved[gap:]}"
        return moved
    return _rewrite(text, change)


def one_level_up(text: str) -> str:
    """The way back from one_level_down(). A call without "../" stays as it is."""
    def change(match: re.Match, source: str) -> str:
        name = (match["file"] or "").lstrip(" \t\r\n{")
        if not name.startswith("../"):
            return source
        gap = match.start("gap") - match.start()
        default = match["file"] == f"../{DEFAULT_FILE}"
        if default and not match["gap"]:
            return source[:gap]
        at = match.end("file") - len(name) - match.start()
        moved = source[:at] + source[at + 3:]
        return moved[:gap] + moved[gap + 1:] if default and source[gap] == " " else moved
    return _rewrite(text, change)


def found_from(text: str, folder: Path) -> str:
    """`text` with "../" added to each call that finds no file from `folder` and does with it: a deck archived before
    archive.py moved the calls, or one whose line this compile added. Every other call stays."""
    def wanted(name: str) -> bool:
        def exists(relative: str) -> bool:
            try:
                return (folder / relative).is_file()
            except (OSError, ValueError):
                return False
        return not exists(name) and not exists(f"../{name}") and exists(f"../../{name}")
    return one_level_down(text, wanted)
