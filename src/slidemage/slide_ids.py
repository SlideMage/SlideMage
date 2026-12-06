# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Mint slide IDs and scaffold new slide files -- Python port of
.scripts/R_Slidemaster/R/{slide.new.id,SPslide,slide.new}.R for the GUI's
own "create new slide" path, so it doesn't need R/RStudio installed.
Mirrors those files' exact behavior (alphabet, collision-avoidance, CSV
format, template) rather than reimplementing it independently, so an ID
minted from either side can never collide with the other.
"""
from __future__ import annotations

import random
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Optional

from .fileio import read_text_exact, write_texts
from . import project, slide_language
from .project import ProjectContext

TEMPLATE_RELATIVE = Path(".scripts") / "R_Slidemaster" / "inst" / "templates" / "slide-template.tex"

# Matches the *unadorned* two-line "Included in decks" block only -- unlike
# deck_headers.HEADER_RE, deliberately does NOT also consume a trailing
# blank line, so with_translation_backreference() can insert its own
# line immediately after this block's closing "%%" and before that blank
# line, keeping both comment blocks stacked tightly rather than splitting
# them apart.
_INCLUDED_IN_DECKS_RE = re.compile(r"%% Included in decks: [^\r\n]*\r?\n%%\r?\n")

# Matches .scripts/R_Slidemaster/R/slide.new.id.R's legal.lowercase/legal.numeric
# exactly (SPslide()'s own defaults: id.n=3, use_lowercase=TRUE,
# use_uppercase=FALSE, use_numeric=TRUE) -- avoids confusable characters
# (no l/1, o/0).
ID_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
ID_LENGTH = 3
# A regular slide id starts with a letter (2026-10-04, direct instruction):
# ids starting with a digit are reserved for the SlideMage manual (1##) and
# the demo slides (2##), so the first character alone tells them apart.
ID_FIRST_ALPHABET = "".join(c for c in ID_ALPHABET if c.isalpha())
# First digits of the reserved ids: 1 = SlideMage manual, 2 = demo slides.
RESERVED_FIRST_DIGITS = "12"
# First digits of extension manual slides (2026-12-06, docs/plans/extension-manual-slides.md, 4.3): a plugin, theme
# or citation format ships its manual slides with ids from its own block, the digit and a letter ("3b" -> 3ba, 3bb,
# ...). SlideMage never mints these; the block is reserved in the website's catalogue.
EXTENSION_FIRST_DIGITS = "3456789"
# Every id starting with one of these belongs to the SlideMage manual (core, demo or extension slides): read-only in
# a project (slide_protection.manual_reason).
MANUAL_FIRST_DIGITS = RESERVED_FIRST_DIGITS + EXTENSION_FIRST_DIGITS

ALL_NUMERIC_RE = re.compile(r"^[0-9]+$")
# An id must never be readable as a number or another special value by any tool that
# touches the id lists (CSV/JSON readers, R, pandas, spreadsheets, PowerShell): all digits
# ("838"), scientific notation ("8e6" = 8,000,000), the float spellings "inf"/"nan", and
# the Windows device names (an id is the start of a file name). (2026-09-21, direct
# instruction after "838" and "538" turned up; the check found "258", "858", "2e6" and "8e6" too.)
SCIENTIFIC_NOTATION_RE = re.compile(r"^[0-9]+[eE][+-]?[0-9]+$")
FLOAT_WORDS = {"inf", "nan"}
WINDOWS_DEVICE_NAMES = {"aux", "con", "nul", "prn"}
# Real (or widely recognized) 3-character words/abbreviations that happen to
# be legal ids but read badly, vulgar, or offensive on a slide's own
# footer/in conversation (2026-09-27, direct instruction, after "pee" turned
# up as slide id_slug; expanded 2026-09-28 by direct request to a broader
# vulgarity/slur/slang denylist). Add to this set by hand as more turn up --
# there's no automated word-list check, just this explicit denylist. Mirrored
# in .scripts/R_Slidemaster/R/slide.new.id.R.
BANNED_WORDS = {
    "pee", "sex", "wtf", "ass", "cum", "tit", "fag", "cnt", "kkk",
    "fap", "ffs", "poo", "hos", "gun", "gay", "rip",
}


def illegal_id_reason(slide_id: str) -> Optional[str]:
    """Why `slide_id` must not be used as a slide id, or None if it is fine."""
    if ALL_NUMERIC_RE.match(slide_id):
        return "all digits (reads as a number)"
    if SCIENTIFIC_NOTATION_RE.match(slide_id):
        return "reads as a number in scientific notation"
    if slide_id.lower() in FLOAT_WORDS:
        return "reads as a floating-point special value"
    if slide_id.lower() in WINDOWS_DEVICE_NAMES:
        return "is a reserved Windows device name"
    if slide_id.lower() in BANNED_WORDS:
        return "is a banned word"
    return None


def regular_id_reason(slide_id: str) -> Optional[str]:
    """illegal_id_reason() plus the letter-first rule for regular slides:
    why `slide_id` must not be given to a regular (non-manual, non-demo)
    slide, or None if it is fine."""
    reason = illegal_id_reason(slide_id)
    if reason:
        return reason
    if not slide_id[:1].isalpha():
        return "starts with a digit (reserved for the SlideMage manual and demo slides)"
    return None


def reserved_id_reason(slide_id: str) -> Optional[str]:
    """Why `slide_id` must not be given to a SlideMage manual or demo slide
    (form: a digit from RESERVED_FIRST_DIGITS, then a letter other than
    "e"), or None."""
    reason = illegal_id_reason(slide_id)
    if reason:
        return reason
    if slide_id[:1] not in RESERVED_FIRST_DIGITS:
        return f"a manual/demo slide id starts with one of {RESERVED_FIRST_DIGITS!r}"
    return _second_place_reason(slide_id, "a manual/demo slide id")


def _second_place_reason(slide_id: str, what: str) -> Optional[str]:
    if not slide_id[1:2].isalpha() or slide_id[1:2] == "e":
        # never "e": "1e5" would read as scientific notation
        return f"{what} has a letter other than 'e' in second place"
    return None


def extension_id_reason(slide_id: str, block: Optional[str] = None) -> Optional[str]:
    """Why `slide_id` must not be given to an extension's manual slide (form: a digit from EXTENSION_FIRST_DIGITS,
    a letter other than "e", one more id character), or None. With `block` (the extension's two characters, see
    block_reason()) the id must also start with it."""
    reason = illegal_id_reason(slide_id)
    if reason:
        return reason
    if len(slide_id) != ID_LENGTH or not all(c in ID_ALPHABET for c in slide_id[1:]):
        return f"must be {ID_LENGTH} characters from {ID_ALPHABET!r}"
    if slide_id[:1] not in EXTENSION_FIRST_DIGITS:
        return f"an extension slide id starts with one of {EXTENSION_FIRST_DIGITS!r}"
    reason = _second_place_reason(slide_id, "an extension slide id")
    if reason:
        return reason
    if block is not None and not slide_id.startswith(block):
        return f"is not in the extension's id block {block!r}"
    return None


def block_reason(block: str) -> Optional[str]:
    """Why `block` is not an extension id block (a digit from EXTENSION_FIRST_DIGITS and a letter other than "e"),
    or None."""
    if not isinstance(block, str) or len(block) != 2 or block[:1] not in EXTENSION_FIRST_DIGITS:
        return f"an id block is two characters: one of {EXTENSION_FIRST_DIGITS!r}, then a letter"
    return _second_place_reason(block + "a", "an id block")


def is_manual_id(slide_id: str) -> bool:
    """Whether `slide_id` is the id of a SlideMage manual slide (core, demo or extension): starts with a digit."""
    return slide_id[:1] in MANUAL_FIRST_DIGITS
# Matches SPslide(refresh=TRUE)'s own "^([^-]+)-.*\\.tex$": the ID is
# everything before the first hyphen, for both ID-slug-current.tex and
# ID-slug-vX-Y-Z.tex.
ID_FROM_FILENAME_RE = re.compile(r"^([^-]+)-.*\.tex$")


def existing_ids_from_csv(ctx: ProjectContext) -> set[str]:
    return set(ids_from_csv(read_registry(ctx.slide_ids_csv)))


def read_registry(path: Path) -> str | None:
    try:
        return read_text_exact(path)
    except FileNotFoundError:
        return None


def ids_from_csv(text: str | None) -> list[str]:
    return [slide_id for line in (text or "").splitlines()[1:] if (slide_id := line.strip().strip('"'))]


def existing_ids_from_disk(ctx: ProjectContext) -> set[str]:
    return ids_on_disk(ctx.slides_dir)


def ids_on_disk(directory: Path) -> set[str]:
    try:
        return {match[1] for path in directory.iterdir() if (match := ID_FROM_FILENAME_RE.fullmatch(path.name))}
    except FileNotFoundError:
        return set()


def occupied_ids(ctx: ProjectContext, csv: str | None) -> set[str]:
    return {i.casefold() for i in set(ids_from_csv(csv)) | existing_ids_from_disk(ctx)}


def list_id_slugs(ctx: ProjectContext) -> list[str]:
    """Every id-slug with a slides/<id-slug>-current.tex file, sorted --
    the Add slide sheet's slide picker."""
    if not ctx.slides_dir.is_dir():
        return []
    suffix = slide_language.CURRENT_SUFFIX
    return sorted(
        p.name[: -len(suffix)]
        for p in ctx.slides_dir.glob(f"*{suffix}")
    )


def mint_slide_id(ctx: ProjectContext, reserved: Optional[str] = None) -> str:
    """Draw a random 3-char ID, avoiding collisions with both
    slide_ids.csv *and* every ID actually present under slides/ (a
    superset check -- this can only avoid more collisions than the R
    side's CSV-only check, never fewer, so the two mints can never
    collide with each other), and rejecting any draw illegal_id_reason()
    names (so an ID is never mistaken for a number or a special value
    elsewhere in the toolchain). The first character is always a letter
    (ID_FIRST_ALPHABET), and the collision check ignores case, since
    Windows can't tell "zzh-..." from "ZZH-..." apart.

    `reserved` (one of RESERVED_FIRST_DIGITS) mints a SlideMage manual or
    demo slide id instead: that digit, a letter, then any character."""
    return draw_slide_id(occupied_ids(ctx, read_registry(ctx.slide_ids_csv)), reserved)


def draw_slide_id(occupied: set[str], reserved: str | None = None) -> str:
    """Draw an unused ID and reserve it in the captured, case-folded set."""
    if reserved is not None and reserved not in RESERVED_FIRST_DIGITS:
        raise ValueError(f"reserved must be one of {RESERVED_FIRST_DIGITS!r}, got {reserved!r}")
    while True:
        if reserved is None:
            candidate = random.choice(ID_FIRST_ALPHABET) + "".join(
                random.choice(ID_ALPHABET) for _ in range(ID_LENGTH - 1)
            )
            reason = regular_id_reason(candidate)
        else:
            candidate = reserved + random.choice(ID_FIRST_ALPHABET) + "".join(
                random.choice(ID_ALPHABET) for _ in range(ID_LENGTH - 2)
            )
            reason = reserved_id_reason(candidate)
        if candidate.casefold() in occupied or reason:
            continue
        occupied.add(candidate.casefold())
        return candidate


def append_ids(text: str | None, ids: Iterable[str]) -> str:
    """Append quoted, CRLF-terminated rows to the captured registry."""
    text = text or '"id"\r\n'
    if not text.endswith(("\r", "\n")):
        text += "\r\n"
    return text + "".join(f'"{slide_id}"\r\n' for slide_id in ids)


def append_slide_id(ctx: ProjectContext, slide_id: str) -> None:
    path = ctx.slide_ids_csv
    before = read_registry(path)
    write_texts({path: (before, append_ids(before, [slide_id]))})


def build_new_slide_header(cross_ref_id_slug: Optional[str] = None) -> str:
    """The exact header block for a brand-new slide -- exposed on its own so that the files written elsewhere (the
    PPTX/ODP import, the admin slides) use the same literal string instead
    of a copy that could drift apart."""
    header = "%% Included in decks: (none)\r\n%%\r\n"
    if cross_ref_id_slug is not None:
        header += f"%% Translation of: {cross_ref_id_slug}\r\n%%\r\n"
    header += "\r\n"
    return header


def slide_body(path: Path) -> str:
    """The content of the slide file `path` without its header comments (see body_of)."""
    return body_of(read_text_exact(path))


_HEADER_RE = re.compile(r"\A(?:%%[^\r\n]*\r?\n)*(?:[ \t]*\r?\n)*")


def split_header(text: str) -> tuple[str, str]:
    """(header, rest) of a slide file's `text`: the leading "%%" comment lines of the blocks
    build_new_slide_header writes, and the blank lines after them, and everything else."""
    end = _HEADER_RE.match(text).end()
    return text[:end], text[end:]


def body_of(body_text: str) -> str:
    """The content of a slide file's `body_text` without its header comments -- its "Included in
    decks", "Translation of" and "<LANG> translation" blocks describe *that* file, not a copy
    of it. Each is its own two-line block (the comment line plus a bare "%%" closer): strip
    the whole block, or a dangling "%%" is left behind."""
    body_text = _INCLUDED_IN_DECKS_RE.sub("", body_text)
    body_text = re.sub(r"%% Translation of: [^\r\n]*\r?\n%%\r?\n", "", body_text)
    body_text = re.sub(r"%% (?:[A-Z]{2}|mult) translation: [^\r\n]*\r?\n%%\r?\n", "", body_text)
    # Collapse a run of now-orphaned blank lines at the very top down to none, so the new
    # file's own header sits flush against real content, exactly like a template-seeded file.
    return re.sub(r"^(?:[ \t]*\r?\n)+", "", body_text)


def read_template(ctx: ProjectContext) -> str:
    """The project's starter slide, or the bundled example's when absent."""
    if ctx.slide_template_path.is_file():
        return read_text_exact(ctx.slide_template_path)
    example = project.template_dir("example")
    if example is not None:
        template = example / TEMPLATE_RELATIVE
        if template.is_file():
            return read_text_exact(template)
    raise FileNotFoundError(
        f"No slide template found at {ctx.slide_template_path} or in the bundled example project."
    )


def with_translation_backreference(text: str, language: str, new_id_slug: str) -> str:
    """Add the source slide's backlink to a new translation."""
    eol = "\r\n" if "\r\n" in text else "\n"
    insert_at = header_insert_point(text)
    return text[:insert_at] + f"%% {language} translation: {new_id_slug}{eol}%%{eol}" + text[insert_at:]


def header_insert_point(text: str) -> int:
    """Where a new header block of `text` goes: right after the "Included in decks" block if there is one,
    else after the first blank line, else at the very top."""
    m = _INCLUDED_IN_DECKS_RE.search(text)
    if m:
        return m.end()
    m = re.search(r"\r?\n\r?\n", text)
    return m.end() if m else 0
