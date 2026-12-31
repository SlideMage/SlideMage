# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Parse and edit a single deck file's own \\slide{}-family call list.

Pure parsing/editing on top of deck_scan.Deck/Chapter -- no GUI code here,
so this can be unit-tested and reused independently of it. The slide list
(ui/workspace/slide_list.py) and the add-slide dialog are the callers;
everything here just reads/writes deck *.tex text.

Six call variants exist (see SlideMage_base.tex): \\slide{},
\\slidefinal{} (renders fully revealed), \\slideversion{}{}/
\\omitslideversion{}{} (pin a frozen version), \\omitslide{} (excluded from
the student handout), \\conditionalslide[versions]{} (included only in the
listed deck versions). Each alternative in SLIDE_CALL_RE below gets its own
named groups (Python's re disallows reusing a group name across
alternatives in one pattern), listed longest-macro-name-first purely for
readability -- backtracking would resolve the shared-prefix cases (e.g.
"slide" vs "slideversion") correctly either way, since a short match that
can't complete the rest of its own alternative (no immediate "{" after
plain "slide" when the source text is really "slideversion{...}") forces
the engine to try the next alternative at the same position.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import version_list
from .project import ProjectContext
from .fileio import Edits, StaleFileError as StaleFileError, read_text_exact, write_texts
from .deck_scan import DOCUMENT_BEGIN_LINE_RE, DOCUMENT_END_RE, Chapter, Deck, parse_chapters, SECTION_RE, find_decktags
from .slide_language import FROZEN_RE, current_name, frozen_name
from .tex_source import COMMENT_RE, INPUT_RE, is_commented


@dataclass
class DeckUndo:
    """A reversible edit of existing project files. New library files stay on disk."""
    label: str
    edits: Edits


# Macros that take a pinned version as a second brace argument.
VERSIONED_MACROS = {"slideversion", "omitslideversion"}
# The one macro that takes an optional leading [conditions] list.
# \slidestep{id-slug}[conditions]{steps} is a \conditionalslide that also restricts the
# typeset reveal steps (2026-09-20); since 2026-09-26 it is offered in the variant
# pickers too (BASE_MACROS), with a "Steps" field next to the version checkboxes.
CONDITIONAL_MACROS = {"conditionalslide", "slidestep"}
OMIT_MACROS = {"omitslide", "omitslideversion"}
# The calls whose views can be set (set_calls_visibility); pinned versions and \slidefinal have no conditional form.
VISIBILITY_MACROS = {"slide", "omitslide", "conditionalslide", "slidestep"}
ALL_MACROS = {
    "slide", "slidefinal", "slideversion", "omitslide",
    "omitslideversion", "conditionalslide", "slidestep",
}
# The one table of the pinned-version macros (the call that pins a version <-> the plain call it pins). Everything that
# needs to tell the slide-call macros apart reads this module (ALL_MACROS, these two, SLIDE_CALL_RE, DECK_CALL_RE):
# slide_usage.PINNED/PINNABLE, deck_language.PARTNER_MACROS, latex_edit and prose_spans are views of it.
PINNED_TO_PLAIN = {"slideversion": "slide", "omitslideversion": "omitslide"}
PLAIN_TO_PINNED = {plain: pinned for pinned, plain in PINNED_TO_PLAIN.items()}
DEFAULT_STEPS = "1"
VIEW_INSTRUCTOR = "instructor"
VIEW_DURING = "during-course"
VIEW_AFTER = "after-course"
VIEWS = (VIEW_INSTRUCTOR, VIEW_DURING, VIEW_AFTER)
DEFAULT_CONDITIONS = list(VIEWS)
# The presenter version shows the instructor's slides with their speaker notes beside them. VIEWS are the versions a deck
# decides about (which slides and steps are in); SHOWN_VIEWS are those one can look at, render and compile.
VIEW_PRESENTER = "presenter"
SHOWN_VIEWS = (*VIEWS, VIEW_PRESENTER)


def content_view(view: Optional[str]) -> Optional[str]:
    """The one of VIEWS whose slides and steps `view` has: the instructor's for the presenter version."""
    return VIEW_INSTRUCTOR if view == VIEW_PRESENTER else view


def shown_views(deck) -> tuple[str, ...]:
    """The versions `deck` can be looked at in; without \\deckversionoverride it has one content, with or without notes."""
    return SHOWN_VIEWS if deck is None or deck.supports_version else (VIEW_INSTRUCTOR, VIEW_PRESENTER)


# Display order for the GUI's variant pickers (slide_list.py,
# add_slide_dialog.py) -- the four macros with no separate version file.
BASE_MACROS = ["slide", "slidefinal", "omitslide", "conditionalslide", "slidestep"]

BLOCK_KEY_RE = re.compile(r"[A-Za-z0-9_-]+")   # a topic block's file stem and its \slideblock key
SLIDE_CALL_RE = re.compile(
    r"\\slideversion\s*\{(?P<sv_idslug>[^}]+)\}\s*\{(?P<sv_version>[^}]+)\}"
    r"|\\omitslideversion\s*\{(?P<osv_idslug>[^}]+)\}\s*\{(?P<osv_version>[^}]+)\}"
    r"|\\slidefinal\s*\{(?P<sf_idslug>[^}]+)\}"
    r"|\\slide\s*\{(?P<s_idslug>[^}]+)\}"
    r"|\\omitslide\s*\{(?P<os_idslug>[^}]+)\}"
    r"|\\conditionalslide\s*(?:\[(?P<cs_conditions>[^\]]*)\]\s*)?\{(?P<cs_idslug>[^}]+)\}"
    r"|\\slidestep\s*\{(?P<ss_idslug>[^}]+)\}\s*(?:\[(?P<ss_conditions>[^\]]*)\]\s*)?\{(?P<ss_steps>[^}]*)\}"
)

# A line that starts with a slide call (or its \SMReview wrapper); the macro name ends there, so \slidefoo is no call.
DECK_CALL_RE = re.compile(r"^\\(?:SMReview|" + "|".join(sorted(ALL_MACROS, key=len, reverse=True)) + r")(?![a-zA-Z@])")

_LEADING_BLANK_RE = re.compile(r"^[ \t]*$")
# \SMReview[note]{<call>}: the deck-side mark "this slide is under review in this deck" (SlideMage_base.tex). The
# wrapper and its call share one line, so every line edit below moves and removes them together, and an edit of the
# call's own token leaves the wrapper in place. For LaTeX it is a no-op; the app draws the watermark.
REVIEW_MACRO = "SMReview"
REVIEW_OPEN_RE = re.compile(r"\\SMReview[ \t]*(?:\[(?P<note>[^\]\r\n]*)\])?[ \t]*\{[ \t]*$")
_REVIEW_CLOSE_RE = re.compile(r"[ \t]*\}")
_REVIEW_NOTE_BAD_RE = re.compile(r"[\\{}\[\]%#&$^_~\r\n]")
_TRAILING_OK_RE = re.compile(r"^[ \t]*(%.*)?$")


@dataclass
class SlideCall:
    macro: str                    # one of ALL_MACROS
    id: str                       # e.g. "qxr"
    slug: str                     # e.g. "Introduction-to-R-Assignments"
    version: Optional[str]        # e.g. "1-0-0", only for VERSIONED_MACROS
    conditions: Optional[list]    # e.g. ["instructor"], only for \conditionalslide/\slidestep
    steps: Optional[str]          # e.g. "1,2", only for \slidestep (beamer overlay spec)
    call_start: int               # char offset of the "\macro..." token itself
    call_end: int
    line_start: int               # char offset of the whole line, including
    line_end: int                 # indent and the line's own terminator
    indent: str
    editable: bool
    readonly_reason: Optional[str]
    chapter: Optional[Chapter]
    review: bool = False          # wrapped in \SMReview{...}: under review in this deck
    review_note: str = ""         # the wrapper's optional [note]
    outer_start: Optional[int] = None   # the wrapper's own span, when there is one
    outer_end: Optional[int] = None
    source: Optional[Path] = None   # the file physically holding the call, for a call a block put in the deck
    block: Optional[str] = None     # the topic block's name, when that file is one
    index: Optional[int] = None     # the call's number within its block's occurrence
    kept: Mapping[str, str] = field(default_factory=dict, compare=False, repr=False)   # its deck's version_list

    @property
    def identity(self) -> tuple[int, int | None]:
        return self.call_start, self.index

    @property
    def id_slug(self) -> str:
        return f"{self.id}-{self.slug}"

    @property
    def kept_version(self) -> Optional[str]:
        """The version the deck's list (version_list.py) gives this call, which names none itself."""
        return self.kept.get(self.id_slug) if self.version is None else None

    @property
    def loaded_version(self) -> Optional[str]:
        """The frozen version this call loads, pinned or from the deck's list; None: the current file."""
        return self.version if self.version is not None else self.kept_version

    @property
    def source_filename(self) -> str:
        """The exact slides/ file this call loads."""
        version = self.loaded_version
        return current_name(self.id_slug) if version is None else frozen_name(self.id_slug, version)

    def included_in(self, version: Optional[str]) -> bool:
        """Whether the deck version `version` (one of DEFAULT_CONDITIONS) typesets
        this slide: \\omitslide is instructor-only, the conditional macros
        follow their list, everything else is always in."""
        version = content_view(version) or VIEW_INSTRUCTOR
        if self.macro in OMIT_MACROS:
            return version == DEFAULT_CONDITIONS[0]
        if self.macro in CONDITIONAL_MACROS:
            return version in (self.conditions if self.conditions is not None else DEFAULT_CONDITIONS)
        return True


def _find_chapter(chapters: list[Chapter], offset: int) -> Optional[Chapter]:
    for chapter in chapters:
        if chapter.start <= offset < chapter.end:
            return chapter
    return None


def line_span(text: str, call_start: int, call_end: int) -> tuple[int, int]:
    nl_before = text.rfind("\n", 0, call_start)
    line_start = nl_before + 1  # 0 if not found, i.e. first line of file
    nl_after = text.find("\n", call_end)
    line_end = len(text) if nl_after == -1 else nl_after + 1
    return line_start, line_end


def review_wrapper(text: str, line_start: int, call_start: int, call_end: int, line_end: int) -> Optional[tuple[int, int, str]]:
    """The \\SMReview[note]{...} around the call at call_start:call_end, as (start, end, note), or None."""
    opened = REVIEW_OPEN_RE.search(text[line_start:call_start])
    closed = _REVIEW_CLOSE_RE.match(text, call_end, line_end)
    if opened is None or closed is None or is_commented(text, line_start + opened.start()):
        return None
    return line_start + opened.start(), closed.end(), (opened.group("note") or "").strip()


def _editability(text: str, line_start: int, call_start: int, call_end: int, line_end: int) -> tuple[bool, Optional[str]]:
    wrapper = review_wrapper(text, line_start, call_start, call_end, line_end)
    if wrapper is not None:
        call_start, call_end = wrapper[0], wrapper[1]
    leading = text[line_start:call_start]
    trailing_raw = text[call_end:line_end]
    # Strip the line's own terminator (bare \n, or \r\n for this project's
    # usual CRLF files) before checking what's left on the line.
    trailing = trailing_raw
    if trailing.endswith("\r\n"):
        trailing = trailing[:-2]
    elif trailing.endswith("\n"):
        trailing = trailing[:-1]

    if not _LEADING_BLANK_RE.match(leading):
        return False, "shares its line with other content before the call"
    if not _TRAILING_OK_RE.match(trailing):
        return False, "shares its line with other content after the call"
    return True, None


def parse_slide_calls(deck: Deck, *, match_text: str | None = None) -> list[SlideCall]:
    """Every \\slide{}-family call in this deck's file, in file order."""
    calls: list[SlideCall] = []
    kept = version_list.read(deck.text)
    for m in SLIDE_CALL_RE.finditer(deck.text if match_text is None else match_text):
        if m.group("sv_idslug") is not None:
            macro, idslug, version, conditions = "slideversion", m.group("sv_idslug"), m.group("sv_version"), None
        elif m.group("osv_idslug") is not None:
            macro, idslug, version, conditions = "omitslideversion", m.group("osv_idslug"), m.group("osv_version"), None
        elif m.group("sf_idslug") is not None:
            macro, idslug, version, conditions = "slidefinal", m.group("sf_idslug"), None, None
        elif m.group("s_idslug") is not None:
            macro, idslug, version, conditions = "slide", m.group("s_idslug"), None, None
        elif m.group("os_idslug") is not None:
            macro, idslug, version, conditions = "omitslide", m.group("os_idslug"), None, None
        elif m.group("ss_idslug") is not None:
            macro, idslug, version = "slidestep", m.group("ss_idslug"), None
            raw_conditions = m.group("ss_conditions")
            conditions = (
                [c.strip() for c in raw_conditions.split(",") if c.strip()]
                if raw_conditions is not None
                else list(DEFAULT_CONDITIONS)
            )
        else:
            macro, idslug, version = "conditionalslide", m.group("cs_idslug"), None
            raw_conditions = m.group("cs_conditions")
            conditions = (
                [c.strip() for c in raw_conditions.split(",") if c.strip()]
                if raw_conditions is not None
                else list(DEFAULT_CONDITIONS)
            )

        steps = m.group("ss_steps").strip() if macro == "slidestep" else None
        slide_id, _, slug = idslug.partition("-")
        line_start, line_end = line_span(deck.text, m.start(), m.end())
        editable, readonly_reason = _editability(deck.text, line_start, m.start(), m.end(), line_end)
        wrapper = review_wrapper(deck.text, line_start, m.start(), m.end(), line_end)
        outer_start = wrapper[0] if wrapper else m.start()

        calls.append(SlideCall(
            macro=macro,
            id=slide_id,
            slug=slug,
            version=version,
            conditions=conditions,
            steps=steps,
            call_start=m.start(),
            call_end=m.end(),
            line_start=line_start,
            line_end=line_end,
            indent=deck.text[line_start:outer_start] if editable else "",
            editable=editable,
            readonly_reason=readonly_reason,
            chapter=_find_chapter(deck.chapters, m.start()),
            review=wrapper is not None,
            review_note=wrapper[2] if wrapper else "",
            outer_start=wrapper[0] if wrapper else None,
            outer_end=wrapper[1] if wrapper else None,
            kept=kept,
        ))
    return calls


@dataclass
class _Text:
    """What parse_slide_calls() reads of a Deck, for a file that is not one (a fragment, a topic block)."""
    text: str
    chapters: list = field(default_factory=list)


def calls_in_text(text: str) -> list[SlideCall]:
    """parse_slide_calls() for any text that holds \\slide-family calls; the calls carry no chapter."""
    return parse_slide_calls(_Text(text))   # type: ignore[arg-type]


def _id_argument(text: str, call: SlideCall) -> tuple[int, int]:
    """Span inside the ID braces, after any leading conditions."""
    if call.macro == "conditionalslide":
        end = call.call_end - 1
        return end - len(call.id_slug), end
    open_brace = text.index("{", call.call_start, call.call_end) + 1
    return open_brace, text.index("}", open_brace, call.call_end)


def rewrite_call_references(text: str, mapping: dict[str, str]) -> tuple[str, int]:
    """`text` with every \\slide-family call of an id-slug in `mapping` pointed at its new id-slug, in whatever
    form the deck parser reads (spaces before a brace, an \\SMReview wrapper, a call sharing its line), and the
    number of calls changed. Commented-out calls change too: uncommenting one later must still find the slide."""
    edits = []
    for call in calls_in_text(text):
        new = mapping.get(call.id_slug)
        if new is not None and new != call.id_slug:
            start, end = _id_argument(text, call)
            edits.append((start, end, new))
    for start, end, new in reversed(edits):
        text = text[:start] + new + text[end:]
    return version_list.rename(text, mapping), len(edits)


def remove_call_references(text: str, id_slug: str) -> tuple[str, int]:
    """`text` without its \\slide-family calls of `id_slug`, and how many were removed. A call alone on its line
    (with its \\SMReview wrapper and a trailing comment, if any) takes the whole line with it; a call that shares
    its line with other content is removed with its wrapper and the rest of the line is kept. Commented-out calls
    stay: they load nothing."""
    edits = []
    for call in calls_in_text(text):
        if call.id_slug != id_slug or is_commented(text, call.call_start):
            continue
        if call.editable:
            edits.append((call.line_start, call.line_end))
        elif call.review:
            edits.append((call.outer_start, call.outer_end))
        else:
            edits.append((call.call_start, call.call_end))
    for start, end in reversed(edits):
        text = text[:start] + text[end:]
    return version_list.change(text, {id_slug: None}) if id_slug in version_list.read(text) else text, len(edits)


def is_commented_out(deck_text: str, call: SlideCall) -> bool:
    """Whether `call`'s own "\\macro{...}" token sits inside a "%"-started
    LaTeX comment -- distinct from call.editable, which is False for *any*
    reason the call shares its line with other content, comment or not.
    appendix_toc.py's own TOC/appendix listing needs specifically this:
    "commented out, so doesn't really exist for the appendix" rather than
    "shares a line with something else, but still compiles for real"
    (2026-09-28, porting SlideMage upstream commit 34cdbd7 -- a
    commented-out \\section{}/\\slide{}-family call used to still show up in
    the generated appendix, since parse_slide_calls()'s own SLIDE_CALL_RE
    match has no notion of comments at all)."""
    return is_commented(deck_text, call.call_start)


def available_versions(ctx: ProjectContext, id_slug: str) -> list[str]:
    """Every already-frozen slides/<id_slug>-vX-Y-Z.tex version, sorted
    numerically (not lexically -- "1-9-0" must sort before "1-10-0")."""
    if not ctx.slides_dir.is_dir():
        return []
    versions = []
    for path in ctx.slides_dir.glob(f"{id_slug}-v*.tex"):
        m = FROZEN_RE.search(path.name)
        if m:
            versions.append(m.group(1))
    return sorted(versions, key=lambda v: tuple(int(part) for part in v.split("-")))


# A beamer overlay specification without the angle brackets, as \slidestep takes it:
# "1", "1,2", "2-", "1-2,4".
_STEPS_RE = re.compile(r"^\d+(?:-\d*)?(?:,\d+(?:-\d*)?)*$")


def normalize_steps(steps: str) -> str:
    """Whitespace-stripped `steps`, or ValueError when it is not a plain overlay
    specification (digits, commas and ranges such as "2-" or "1-2,4")."""
    cleaned = re.sub(r"\s+", "", steps or "")
    if not _STEPS_RE.match(cleaned):
        raise ValueError(
            f"{steps!r} is not a valid step list -- use numbers, commas and ranges, "
            "e.g. 1,2 or 2- or 1-2,4"
        )
    return cleaned


def expand_steps(spec: Optional[str], n: int) -> frozenset[int]:
    """The overlay numbers in 1..n that the overlay specification `spec` selects: `a`, `a-b`, `a-`
    (to n), `-b`, joined by commas. None or an empty spec selects all of 1..n. ValueError on
    anything else, so a spec the editor cannot read is never guessed at."""
    if spec is None or not spec.strip():
        return frozenset(range(1, n + 1))
    chosen: set[int] = set()
    for part in re.sub(r"\s+", "", spec).split(","):
        match = re.fullmatch(r"(\d*)(-?)(\d*)", part)
        if not part or match is None or not (match.group(1) or match.group(3)):
            raise ValueError(f"{spec!r} is not an overlay specification")
        first, dash, last = match.groups()
        if not dash:
            chosen.add(int(first))
        else:
            chosen.update(range(int(first) if first else 1, (int(last) if last else n) + 1))
    return frozenset(step for step in chosen if 1 <= step <= n)


def format_steps(steps, n: int, like: Optional[str] = None) -> str:
    """The shortest overlay specification for the step numbers `steps` (1..n): runs as `a-b`, a run
    that reaches n as the open `a-` when `like` (the spec being replaced) was open-ended too."""
    numbers = sorted(set(steps))
    if not numbers:
        raise ValueError("a version must keep at least one step")
    open_ended = like is not None and re.search(r"\d-(?:,|$)", re.sub(r"\s+", "", like)) is not None
    parts: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:] + [None]:
        if number is not None and number == previous + 1:
            previous = number
            continue
        if open_ended and previous == n and start < n:
            parts.append(f"{start}-")
        elif start == previous:
            parts.append(str(start))
        elif previous == start + 1:
            parts.extend((str(start), str(previous)))
        else:
            parts.append(f"{start}-{previous}")
        if number is not None:
            start = previous = number
    return ",".join(parts)


# Matches a bare `\end{document}` at the start of its own line (any leading
# whitespace) -- used only by empty_deck_insert_point() below.
_END_DOCUMENT_RE = re.compile(r"^[ \t]*\\end\{document\}", re.MULTILINE)


def empty_deck_insert_point(text: str) -> tuple[int, str]:
    """Where to insert a deck's very first \\slide{}-family call: right
    before \\end{document}, indented the same one tab every other deck's
    own \\slide{} calls use. For the slide list's "+ Slide" button while
    a deck has no calls of its own -- the same insert_at/indent shape its
    "+ before"/"+ after" entries hand to open_add_slide_dialog(), just with
    nothing to anchor "before"/"after" against. Raises ValueError if the
    deck has no \\end{document} at all (a malformed file, since
    deck_scan.py already requires one to even recognize it as a deck)."""
    match = _END_DOCUMENT_RE.search(text)
    if match is None:
        raise ValueError("no \\end{document} found in this deck")
    return match.start(), "\t"


def format_call(macro: str, id_slug: str, version: Optional[str] = None, conditions: Optional[list] = None,
                steps: Optional[str] = None) -> str:
    """Render one \\macro{...} token (no indent, no trailing newline) --
    the exact text spliced in for an insert, or over an existing call's own
    call_start:call_end span for a variant change."""
    if macro not in ALL_MACROS:
        raise ValueError(f"unknown slide-call macro: {macro!r}")
    if macro in VERSIONED_MACROS:
        if not version:
            raise ValueError(f"\\{macro} requires a version")
        return f"\\{macro}{{{id_slug}}}{{{version}}}"
    if macro == "slidestep":
        cond_list = conditions if conditions else DEFAULT_CONDITIONS
        return f"\\slidestep{{{id_slug}}}[{','.join(cond_list)}]{{{steps or DEFAULT_STEPS}}}"
    if macro in CONDITIONAL_MACROS:
        cond_list = conditions if conditions else DEFAULT_CONDITIONS
        return f"\\{macro}[{','.join(cond_list)}]{{{id_slug}}}"
    return f"\\{macro}{{{id_slug}}}"


def apply(deck_path: Path, expected_text: str, mutate) -> str:
    """Commit a rewrite based on the caller's exact snapshot. A deck changed since then is refused before
    `mutate` runs, so its offsets are never applied to other text."""
    if read_text_exact(deck_path) != expected_text:
        raise StaleFileError(f"{deck_path.name} changed on disk since it was last loaded -- reload the deck and retry.")
    new_text = mutate(expected_text)
    write_texts({deck_path: (expected_text, new_text)})
    return new_text


def remove_slide_calls(deck_path: Path, expected_text: str, calls: list[SlideCall],
                       chapters: Sequence[Chapter] = ()) -> str:
    """Remove slide calls: every call's line is cut in one
    stale-check-then-write, so it is a single file write and a single
    undo step. Cut from the last line to the first so each earlier call's
    offsets are still valid when its turn comes. Refuses the whole batch,
    changing nothing, if any one call isn't editable. `chapters`: section
    markers that go in the same write."""
    _refuse_blocked(calls)

    def mutate(text: str) -> str:
        return _cut(text, [(c.line_start, c.line_end) for c in calls]
                    + [_chapter_marker(text, chapter)[2:] for chapter in chapters])

    return apply(deck_path, expected_text, mutate)


def _block_marker(path: Path, text: str, call: SlideCall) -> tuple[int, int]:
    """Check the deck's block marker, rather than the expanded slide's editability."""
    marker = INPUT_RE.fullmatch(text[call.call_start:call.call_end])
    if not call.block or marker is None or Path(marker.group(1)).stem != call.block:
        raise ValueError("This block marker changed; reload the deck and retry.")
    start, end = line_span(text, call.call_start, call.call_end)
    editable, reason = _editability(text, start, call.call_start, call.call_end, end)
    if not editable:
        raise ValueError(f"can't edit this block marker -- {reason}")
    return start, end


def unlink_block(path: Path, text: str, call: SlideCall, block_text: str) -> str:
    """Replace one block marker with its body, leaving the section heading in place."""
    start, end = _block_marker(path, text, call)
    newline = eol(text)
    indent = text[start:call.call_start]
    body = "".join((indent + line if line else "") + newline for line in block_text.splitlines()
                   if not line.startswith("%%"))   # the block's own metadata stays in the block
    replacement = f"{indent}% from block {call.block}{newline}{body}"
    return apply(path, text, lambda current: current[:start] + replacement + current[end:])


def remove_block(path: Path, text: str, call: SlideCall, chapters: Sequence[Chapter] = ()) -> str:
    """Remove one block marker, and the section markers `chapters` in the same write; the block file stays."""
    marker = _block_marker(path, text, call)
    return apply(path, text, lambda current: _cut(
        current, [marker] + [_chapter_marker(current, chapter)[2:] for chapter in chapters]))


def _refuse_blocked(calls: list[SlideCall]) -> None:
    blocked = [c for c in calls if not c.editable]
    if blocked:
        raise ValueError(
            "can't remove " + ", ".join(c.id_slug for c in blocked)
            + f" -- {blocked[0].readonly_reason}"
        )


def _cut(text: str, spans: list[tuple[int, int]]) -> str:
    """`text` without the (start, end) spans, cut from the last to the first so the earlier offsets stay valid."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + text[end:]
    return text


def set_deck_tags(deck_path: Path, expected_text: str, tags: list[str]) -> str:
    """Writes `tags` as this deck's \\decktags{...} line (2026-09-19):
    replaces the deck's first live one in place, or inserts a new line just
    before \\begin{document} -- after the preamble \\input{}, which is what
    defines the inert \\decktags macro, so the deck keeps compiling. An
    empty list removes the directive. Refuses (changing nothing) for a deck
    that never loads a SlideMage template, where the macro would be
    undefined."""
    clean = [t.strip().lower() for t in tags if t.strip()]

    def mutate(text: str) -> str:
        existing = find_decktags(text)
        if existing is not None:
            if not clean:
                # Drop the whole line, like remove_slide_calls() does.
                line_start, line_end = line_span(text, existing.start(), existing.end())
                return text[:line_start] + text[line_end:]
            return text[: existing.start()] + f"\\decktags{{{','.join(clean)}}}" + text[existing.end():]
        if not clean:
            return text
        begin = DOCUMENT_BEGIN_LINE_RE.search(text)
        if begin is None:
            raise ValueError(f"{deck_path.name} has no \\begin{{document}} to tag before.")
        if "SlideMage_template" not in text[: begin.start()]:
            raise ValueError(
                f"{deck_path.name} doesn't load a SlideMage template, so "
                "\\decktags would not compile there."
            )
        newline = "\r\n" if "\r\n" in text else "\n"
        line = f"\\decktags{{{','.join(clean)}}}{newline}"
        return text[: begin.start()] + line + text[begin.start():]

    return apply(deck_path, expected_text, mutate)


def change_slide_call_variant(
    deck_path: Path,
    expected_text: str,
    call: SlideCall,
    new_macro: str,
    new_version: Optional[str] = None,
    new_conditions: Optional[list] = None,
    new_steps: Optional[str] = None,
) -> str:
    return apply(deck_path, expected_text, lambda text: replace_call_variant(
        text, call, new_macro, new_version, new_conditions, new_steps))


def replace_call_variant(text: str, call: SlideCall, new_macro: str, new_version: Optional[str] = None,
                         new_conditions: Optional[list] = None, new_steps: Optional[str] = None) -> str:
    if not call.editable:
        raise ValueError(f"can't change this call -- {call.readonly_reason}")
    if new_macro == "slidestep":
        new_steps = normalize_steps(new_steps or DEFAULT_STEPS)
    token = format_call(new_macro, call.id_slug, new_version, new_conditions, new_steps)
    return text[:call.call_start] + token + text[call.call_end:]


def _replace_spans(text: str, spans) -> str:
    for start, end, replacement in sorted(spans, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def retarget_slide_calls(text: str, calls: list[SlideCall], new_id_slug: str) -> str:
    """Switch just the ID argument of each physical call."""
    from .deck_language import masked

    executable = masked(text)
    return _replace_spans(text, [(*_id_argument(executable, call), new_id_slug) for call in calls])


def pinned_text(text: str, calls: list[SlideCall], version: str | None) -> str:
    """Pin, repin or unpin the selected physical calls that have a corresponding macro."""
    spans = []
    for call in calls:
        if version is None:
            macro = PINNED_TO_PLAIN.get(call.macro)
        elif call.macro in PINNED_TO_PLAIN:
            macro = call.macro
        else:
            macro = PLAIN_TO_PINNED.get(call.macro)
        if macro and version != call.version:
            token = format_call(macro, call.id_slug, version)
            prefix, _, suffix = token.partition("{" + call.id_slug + "}")
            # Preserve the original ID and inter-argument text, which can include comments.
            start = call.call_start + 1 + len(call.macro)
            end = call.call_end if call.version is None else call.call_end - len(call.version) - 2
            spans.append((call.call_start, call.call_end, prefix + text[start:end] + suffix))
    return _replace_spans(text, spans)


def set_calls_visibility(
    deck_path: Path, expected_text: str, calls: list[SlideCall], view: str, visible: bool,
) -> str:
    """Show or hide `calls` in the deck version `view` (one of
    DEFAULT_CONDITIONS), as one edit. A call that is not yet conditional
    becomes a \\conditionalslide listing the versions it stays in (and back
    to a plain \\slide when that is all of them); a \\slidestep keeps its
    steps. Pinned versions and \\slidefinal have no conditional form and are
    refused, as is hiding a slide from every version."""
    edits: list[tuple[SlideCall, str]] = []
    for call in calls:
        if not call.editable:
            raise ValueError(f"can't change {call.id_slug} -- {call.readonly_reason}")
        if call.macro not in VISIBILITY_MACROS:
            raise ValueError(f"\\{call.macro}{{{call.id_slug}}} can't be shown or hidden per view")
        if call.included_in(view) == visible:
            continue
        versions = [v for v in DEFAULT_CONDITIONS if call.included_in(v) != (v == view)]
        if not versions:
            raise ValueError(f"{call.id_slug} must stay in at least one view")
        macro = call.macro if call.macro in CONDITIONAL_MACROS else "conditionalslide"
        if macro == "conditionalslide" and versions == DEFAULT_CONDITIONS:
            macro = "slide"
        edits.append((call, format_call(macro, call.id_slug, None, versions, call.steps)))

    def mutate(text: str) -> str:
        for call, token in sorted(edits, key=lambda e: e[0].call_start, reverse=True):
            text = text[: call.call_start] + token + text[call.call_end :]
        return text

    return apply(deck_path, expected_text, mutate)


def review_open(note: str = "") -> str:
    """The wrapper's opening text, up to and including its brace."""
    note = " ".join((note or "").split())
    if _REVIEW_NOTE_BAD_RE.search(note):
        raise ValueError("A review note is plain text: it can't contain \\ { } [ ] % # & $ ^ _ or ~.")
    return f"\\{REVIEW_MACRO}[{note}]{{" if note else f"\\{REVIEW_MACRO}{{"


def set_calls_review(deck_path: Path, expected_text: str, calls: list[SlideCall], review: bool,
                     note: Optional[str] = None) -> str:
    """Mark `calls` as under review in this deck (\\SMReview[note]{call}) or clear the mark, as one edit. `note`
    None keeps the note of a call that is marked already; the slide files are not touched."""
    edits: list[tuple[int, int, str]] = []
    for call in calls:
        if not call.editable:
            raise ValueError(f"can't change {call.id_slug} -- {call.readonly_reason}")
        token = expected_text[call.call_start:call.call_end]
        if review:
            opening = review_open(call.review_note if note is None else note)
            start, end = (call.outer_start, call.outer_end) if call.review else (call.call_start, call.call_end)
            edits.append((start, end, opening + token + "}"))
        elif call.review:
            edits.append((call.outer_start, call.outer_end, token))

    def mutate(text: str) -> str:
        for start, end, new in sorted(edits, reverse=True):
            text = text[:start] + new + text[end:]
        return text

    return apply(deck_path, expected_text, mutate)


# -- reveal steps per deck version (docs/plans/reveal-step-slider.md, 4c) ---------------------------------

STEP_EDIT_MACROS = {"slide", "conditionalslide", "slidestep"}
FULL_STEPS = "1-"
_BLANK_OR_COMMENT_RE = re.compile(r"^[ \t]*(?:%.*)?\r?$")


def _full(n: int) -> frozenset[int]:
    return frozenset(range(1, n + 1))


def step_block(text: str, calls: list[SlideCall], call: SlideCall) -> list[SlideCall]:
    r"""The calls that together decide which versions typeset which steps at `call`'s place: for a \slidestep, the
    run of \slidestep calls of the same slide next to each other (alternatives: each version has one of them), with
    only blank or comment lines between; any other call stands alone."""
    if call.index is not None:
        raise ValueError("Edit reveal steps in the topic block's source file.")
    if call.macro != "slidestep":
        return [call]
    index = next(i for i, c in enumerate(calls) if c.call_start == call.call_start)

    def joined(first: SlideCall, second: SlideCall) -> bool:
        between = text[first.line_end:second.line_start]
        return (first.macro == second.macro == "slidestep" and first.id_slug == second.id_slug == call.id_slug
                and first.index is None and second.index is None
                and all(_BLANK_OR_COMMENT_RE.match(line) for line in between.split("\n")))

    low = index
    while low > 0 and joined(calls[low - 1], calls[low]):
        low -= 1
    high = index
    while high + 1 < len(calls) and joined(calls[high], calls[high + 1]):
        high += 1
    return calls[low:high + 1]


def step_edit_problem(call: SlideCall, view: str) -> Optional[str]:
    r"""Why the steps of `call` cannot be changed for `view` from the step bar, or None when they can."""
    if call.index is not None:
        return "Edit reveal steps in the topic block's source file."
    if not call.editable:
        return call.readonly_reason or "This call cannot be edited."
    if call.macro not in STEP_EDIT_MACROS:
        return f"\\{call.macro} has no steps to choose (it loads a pinned version or is an instructor-only slide)."
    if not call.included_in(view):
        return "The deck does not typeset this call in this version (the visibility matrix changes that)."
    if call.macro == "conditionalslide" and any(not call.included_in(v) for v in VIEWS):
        return ("Changing steps of a \\conditionalslide that is not in every version would change the frame "
                "numbers of the others: use Call as \u2192 Only some reveal steps in the slide list first.")
    return None


def steps_edit(text: str, calls: list[SlideCall], call: SlideCall, view: str, steps, n_by_view: dict[str, int],
               final_flag: bool = False) -> str:
    r"""`text` (the deck) with the steps `view` typesets of `call`'s place set to `steps` (numbers in 1..n of that
    view's own numbering). Only the calls that must change are rewritten: a call that served only `view` gets its
    `{steps}`; one shared with other versions is split (the others keep their text, a new \slidestep for `view`
    follows); a plain \slide becomes \slidestep calls; calls with the same steps merge; when every version
    typesets every step again the place is a plain \slide. `n_by_view`: the number of steps of every version the
    place serves; `final_flag`: the slide has \SMFinalStateForStudents (students then see only the last step)."""
    block = step_block(text, calls, call)
    problem = step_edit_problem(next((c for c in block if c.included_in(view)), call), view)
    if problem is not None:
        raise ValueError(problem)
    versions = [v for v in VIEWS if any(c.included_in(v) for c in block)]
    uncounted = [v for v in versions if not n_by_view.get(v)]
    if uncounted:
        raise ValueError(f"The steps of {', '.join(uncounted)} are not counted yet.")
    owner = {v: next(c for c in block if c.included_in(v)) for v in versions}
    current: dict[str, frozenset[int]] = {}
    for v in versions:
        n = n_by_view[v]
        if owner[v].macro == "slidestep":
            current[v] = expand_steps(owner[v].steps, n)
        elif final_flag and v != VIEW_INSTRUCTOR:
            current[v] = frozenset({n})
        else:
            current[v] = _full(n)
    new = frozenset(step for step in steps if 1 <= step <= n_by_view[view])
    if not new:
        raise ValueError("A version must keep at least one step (hide the slide in the visibility matrix instead).")
    if new == current[view]:
        return text
    state = dict(current)
    state[view] = new

    def spec_of(v: str) -> str:
        n, c = n_by_view[v], owner[v]
        if v != view and c.macro == "slidestep":
            return re.sub(r"\s+", "", c.steps or DEFAULT_STEPS)            # untouched: its own text
        if state[v] == _full(n):
            return FULL_STEPS
        return format_steps(state[v], n, like=c.steps if c.macro == "slidestep" else None)

    groups: dict[str, list[str]] = {}
    for v in versions:
        groups.setdefault(spec_of(v), []).append(v)
    everything_full = all(state[v] == _full(n_by_view[v]) for v in versions)
    revert = len(groups) == 1 and everything_full and versions == list(VIEWS)
    tokens = ([format_call("slide", call.id_slug)] if revert else
              [format_call("slidestep", call.id_slug, None, vs, spec) for spec, vs in groups.items()])
    # Calls that already say exactly this stay as they are.
    kept: dict[int, str] = {}
    pending = list(tokens)
    if not revert:
        for c in block:
            for token in list(pending):
                if c.macro == "slidestep" and token == format_call("slidestep", c.id_slug, None, [
                        v for v in VIEWS if c.included_in(v)], re.sub(r"\s+", "", c.steps or DEFAULT_STEPS)):
                    kept[c.call_start] = token
                    pending.remove(token)
                    break
    newline = "\r\n" if "\r\n" in text else "\n"
    pieces: list[str] = [text[:block[0].line_start]]
    position = block[0].line_start
    placed = False
    for c in block:
        pieces.append(text[position:c.line_start])
        line = text[c.line_start:c.line_end]
        if c.call_start in kept:
            pieces.append(line)
        elif not placed:
            placed = True
            first, rest = (pending[0], pending[1:]) if pending else (None, [])
            if first is not None:                     # (else nothing is left to say here: the call goes)
                pieces.append(line[:c.call_start - c.line_start] + first + line[c.call_end - c.line_start:])
                if rest and not line.endswith("\n"):
                    pieces.append(newline)
                for token in rest:
                    pieces.append(c.indent + token + newline)
        position = c.line_end
    pieces.append(text[position:])
    if not placed:
        # every old call was kept: nothing to rewrite (the groups equal what is there)
        return text
    return "".join(pieces)


def set_steps_for_version(deck_path: Path, expected_text: str, calls: list[SlideCall], call: SlideCall, view: str,
                          steps, n_by_view: dict[str, int], final_flag: bool = False) -> str:
    r"""steps_edit() as one stale-checked edit of the deck file; returns the new deck text."""
    return apply(deck_path, expected_text,
                 lambda text: steps_edit(text, calls, call, view, steps, n_by_view, final_flag))


def _section_title(title: str) -> str:
    """Validate a title placed directly inside ``\\section{}``."""
    clean = title.strip()
    if not clean:
        raise ValueError("Section title must not be empty.")
    if any(char in clean for char in "{}%\r\n"):
        raise ValueError("Section title must not contain braces, percent signs, or line breaks.")
    return clean


def _chapter_marker(text: str, chapter: Chapter) -> tuple[int, int, int, int]:
    """Return a live chapter marker's token and line bounds."""
    chapters = parse_chapters(text)
    if chapter not in chapters:
        raise ValueError("This section is no longer at its scanned location; reload the deck and retry.")
    match = SECTION_RE.match(text, chapter.start)
    if match is None or match.group(1).strip() != chapter.title:
        raise ValueError("This section marker no longer matches its scanned location; reload the deck and retry.")
    token_end = match.end()
    line_start, line_end = line_span(text, chapter.start, token_end)
    editable, reason = _editability(text, line_start, chapter.start, token_end, line_end)
    if not editable:
        raise ValueError(f"can't edit this section marker -- {reason}")
    return chapter.start, token_end, line_start, line_end


def _slide_marker(text: str, call: SlideCall) -> tuple[int, int]:
    """Return a live slide call's line bounds for a marker-line swap."""
    if call.call_start < 0 or call.call_end > len(text) or call.call_start >= call.call_end:
        raise ValueError("This slide is no longer at its scanned location; reload the deck and retry.")
    token = text[call.call_start:call.call_end]
    if SLIDE_CALL_RE.fullmatch(token) is None or not re.match(rf"\\{re.escape(call.macro)}\s*(?:\{{|\[)", token):
        raise ValueError("This slide is no longer at its scanned location; reload the deck and retry.")
    line_start, line_end = line_span(text, call.call_start, call.call_end)
    if (line_start, line_end) != (call.line_start, call.line_end):
        raise ValueError("This slide is no longer at its scanned location; reload the deck and retry.")
    editable, reason = _editability(text, line_start, call.call_start, call.call_end, line_end)
    if not editable:
        raise ValueError(f"can't move {call.id_slug} -- {reason}")
    return line_start, line_end


def add_section(deck_path: Path, expected_text: str, title: str, insert_at: int) -> str:
    """Insert a standalone ``\\section{title}`` line at ``insert_at``."""
    clean_title = _section_title(title)
    def mutate(text: str) -> str:
        return _splice(text, insert_at, f"\\section{{{clean_title}}}{eol(text)}")

    return apply(deck_path, expected_text, mutate)


def rename_section(deck_path: Path, expected_text: str, chapter: Chapter, title: str) -> str:
    """Rename one live, standalone section marker."""
    clean_title = _section_title(title)

    def mutate(text: str) -> str:
        token_start, token_end, _line_start, _line_end = _chapter_marker(text, chapter)
        return text[:token_start] + f"\\section{{{clean_title}}}" + text[token_end:]

    return apply(deck_path, expected_text, mutate)


def _live_document_end(text: str) -> int:
    """The line start of the first live ``\\end{document}``, or EOF."""
    for match in DOCUMENT_END_RE.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        if not COMMENT_RE.search(text, line_start, match.start()):
            return line_start
    return len(text)


def section_editable(text: str, chapter: Chapter) -> bool:
    """Whether the section marker is a line of its own (a trailing comment is
    fine), so that it can be renamed, removed and moved."""
    match = SECTION_RE.match(text, chapter.start)
    if match is None:
        return False
    line_start, line_end = section_line_span(text, chapter)
    before = text[line_start:chapter.start]
    after = text[match.end():line_end].rstrip("\r\n")
    return not before.strip() and (not after.strip() or after.lstrip().startswith("%"))


def section_line_span(text: str, chapter: Chapter) -> tuple[int, int]:
    """Start and end (after its terminator) of the line holding the section marker."""
    return line_span(text, chapter.start, chapter.start)


def section_append_point(deck: Deck, chapter: Optional[Chapter]) -> int:
    """Where a slide goes to become the last one of a section (None: the slides
    before the first one): after its last call, or below its marker line
    when it has none."""
    last = next((p for p in reversed(_call_placements(deck)) if _find_chapter(deck.chapters, p[1] - 1) == chapter), None)
    if last is not None:
        return last[1]
    if chapter is None:
        raise ValueError("there are no slides before the first section")
    return section_line_span(deck.text, chapter)[1]


def remove_section(deck_path: Path, expected_text: str, chapter: Chapter) -> str:
    """Remove one section marker while retaining the slides it headed."""
    def mutate(text: str) -> str:
        _token_start, _token_end, line_start, line_end = _chapter_marker(text, chapter)
        return text[:line_start] + text[line_end:]

    return apply(deck_path, expected_text, mutate)


def remove_section_and_calls(deck_path: Path, expected_text: str, chapter: Chapter, calls: list[SlideCall]) -> str:
    """Remove a section marker and the slide calls it heads, in one write (the slide files stay). Other lines of the
    section stay. Refuses everything if the marker or one of the calls cannot be edited."""
    _refuse_blocked(calls)

    def mutate(text: str) -> str:
        _token_start, _token_end, line_start, line_end = _chapter_marker(text, chapter)
        return _cut(text, [(line_start, line_end)] + [(c.line_start, c.line_end) for c in calls])

    return apply(deck_path, expected_text, mutate)


def remove_all_sections(deck_path: Path, expected_text: str, chapters: list[Chapter]) -> str:
    """Remove every section marker of the deck in one write; all slides stay. Refuses everything if one of the
    markers cannot be edited (it shares its line with other text)."""
    def mutate(text: str) -> str:
        return _cut(text, [_chapter_marker(text, chapter)[2:] for chapter in chapters])

    return apply(deck_path, expected_text, mutate)


def _swap_sections(text: str, chapter: Chapter, neighbor: Chapter) -> str:
    """`text` with two adjacent section blocks (each marker and all following
    content) swapped."""
    _chapter_marker(text, chapter)
    _chapter_marker(text, neighbor)
    chapters = parse_chapters(text)
    chapter_index, neighbor_index = chapters.index(chapter), chapters.index(neighbor)
    if abs(chapter_index - neighbor_index) != 1:
        raise ValueError("Sections can only move past an adjacent section.")
    first, second = sorted((chapter, neighbor), key=lambda item: item.start)
    first_start = line_span(text, first.start, first.start)[0]
    second_start = line_span(text, second.start, second.start)[0]
    second_index = chapters.index(second)
    if second_index + 1 < len(chapters):
        next_chapter = chapters[second_index + 1]
        next_start = line_span(text, next_chapter.start, next_chapter.start)[0]
    else:
        next_start = _live_document_end(text)
    if not first_start < second_start < next_start:
        raise ValueError("Section block boundaries are invalid; reload the deck and retry.")
    return text[:first_start] + text[second_start:next_start] + text[first_start:second_start] + text[next_start:]


def move_section(deck_path: Path, expected_text: str, chapter: Chapter, neighbor: Chapter) -> str:
    """Swap two adjacent section blocks, each marker and all following content."""
    return apply(deck_path, expected_text, lambda text: _swap_sections(text, chapter, neighbor))


def move_section_to(deck_path: Path, expected_text: str, chapter: Chapter, index: int) -> str:
    """Move a section block so that it becomes the `index`-th section (0-based)
    of the deck, as one edit."""
    def mutate(text: str) -> str:
        chapters = parse_chapters(text)
        if chapter not in chapters or not 0 <= index < len(chapters):
            raise ValueError("This section is no longer at its scanned location; reload the deck and retry.")
        position = chapters.index(chapter)
        while position != index:
            step = 1 if index > position else -1
            text = _swap_sections(text, chapters[position], chapters[position + step])
            chapters, position = parse_chapters(text), position + step
        return text

    return apply(deck_path, expected_text, mutate)


def move_slide_past_section(deck_path: Path, expected_text: str, call: SlideCall, chapter: Chapter) -> str:
    """Swap a slide marker and an immediately adjacent section marker line."""
    def mutate(text: str) -> str:
        slide_start, slide_end = _slide_marker(text, call)
        _token_start, _token_end, section_start, section_end = _chapter_marker(text, chapter)
        if slide_end == section_start:
            first_start, first_end, second_start, second_end = slide_start, slide_end, section_start, section_end
        elif section_end == slide_start:
            first_start, first_end, second_start, second_end = section_start, section_end, slide_start, slide_end
        else:
            first_start, first_end, second_start, second_end = (
                (slide_start, slide_end, section_start, section_end)
                if slide_start < section_start
                else (section_start, section_end, slide_start, slide_end)
            )
        for marker in parse_chapters(text):
            if first_end <= marker.start < second_start:
                raise ValueError("A slide can cross only the neighboring section marker.")
        for match in SLIDE_CALL_RE.finditer(text, first_end, second_start):
            line_start = text.rfind("\n", 0, match.start()) + 1
            if not COMMENT_RE.search(text, line_start, match.start()):
                raise ValueError("A slide can cross only the neighboring section marker.")
        first_body = text[first_start:first_end].rstrip("\r\n")
        second_body = text[second_start:second_end].rstrip("\r\n")
        return (text[:first_start] + second_body + text[first_start + len(first_body):second_start]
                + first_body + text[second_start + len(second_body):])

    return apply(deck_path, expected_text, mutate)


def insert_slide_call(
    deck_path: Path,
    expected_text: str,
    insert_at: int,
    indent: str,
    macro: str,
    id_slug: str,
    version: Optional[str] = None,
    conditions: Optional[list] = None,
    steps: Optional[str] = None,
) -> str:
    """Insert a new call as its own line at char offset `insert_at`, which
    must fall exactly at the start of an existing line (the GUI always
    derives it from an existing call's own line_start/line_end, both of
    which satisfy this by construction)."""
    if macro == "slidestep":
        steps = normalize_steps(steps or DEFAULT_STEPS)
    token = format_call(macro, id_slug, version, conditions, steps)

    return apply(deck_path, expected_text, lambda text: splice_lines(text, insert_at, [indent + token]))


def block_insertion(text: str, insert_at: int, indent: str, key: str, title: str) -> str:
    """The deck text with a heading and its block call inserted together."""
    if not BLOCK_KEY_RE.fullmatch(key):
        raise ValueError("Invalid topic block key.")
    return splice_lines(text, insert_at, [f"{indent}\\section{{{_section_title(title)}}}",
                                         f"{indent}\\slideblock{{{key}}}"])


def insert_slide_calls(
    deck_path: Path, expected_text: str, insert_at: int, indent: str, id_slugs: list[str],
) -> str:
    """Insert one plain ``\\slide{}`` line per slug, consecutively and in
    order, at `insert_at` as a single edit -- so either all land or none."""

    lines = [indent + format_call("slide", slug) for slug in id_slugs]
    return apply(deck_path, expected_text, lambda text: splice_lines(text, insert_at, lines))


def splice_lines(text: str, insert_at: int, lines: Iterable[str]) -> str:
    """Insert formatted lines, using the captured text's line ending."""
    newline = eol(text)
    return _splice(text, insert_at, "".join(line + newline for line in lines))


def move_slide_call(deck_path: Path, expected_text: str, call: SlideCall, neighbor: SlideCall) -> str:
    """Swap `call`'s line with `neighbor`'s (the adjacent call above or
    below it) as one edit. Only the two call lines trade places -- anything
    between them (a \\section or a comment) stays put, so
    moving a slide past it moves the slide into that chapter.
    Each line keeps its own terminator, so a last line without one stays
    that way."""
    for c in (call, neighbor):
        if not c.editable:
            raise ValueError(f"can't move {c.id_slug} -- {c.readonly_reason}")
    first, second = sorted((call, neighbor), key=lambda c: c.line_start)

    def body(text: str, c: SlideCall) -> str:
        return text[c.line_start:c.line_end].rstrip("\r\n")

    def mutate(text: str) -> str:
        a, b = body(text, first), body(text, second)
        return (
            text[:first.line_start] + b
            + text[first.line_start + len(a):second.line_start] + a
            + text[second.line_start + len(b):]
        )

    return apply(deck_path, expected_text, mutate)


def move_slide_calls(deck_path: Path, expected_text: str, calls: list[SlideCall], insert_at: int) -> str:
    """Move the lines of `calls` (kept in their deck order, one after the
    other) to `insert_at`, a line start or the end of the file in the text
    they were scanned from -- into another section, to the end of one, or
    just up and down. Nothing but those lines changes place. One edit, so
    one undo step."""
    for c in calls:
        if not c.editable:
            raise ValueError(f"can't move {c.id_slug} -- {c.readonly_reason}")
    moved = sorted(calls, key=lambda c: c.line_start)

    def mutate(text: str) -> str:
        line_end = eol(text)
        lines = "".join(text[c.line_start:c.line_end].rstrip("\r\n") + line_end for c in moved)
        rest = text
        for c in reversed(moved):
            rest = rest[:c.line_start] + rest[c.line_end:]
        shift = sum(c.line_end - c.line_start for c in moved if c.line_end <= insert_at)
        return _splice(rest, insert_at - shift, lines)

    return apply(deck_path, expected_text, mutate)


def eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _splice(text: str, insert_at: int, new_text: str) -> str:
    """`new_text` (complete lines) inserted at `insert_at`, which must be a
    line start or the end of the file. At the end of a file whose last
    line has no terminator, one is added first -- otherwise the new line
    would be glued onto that last line."""
    if insert_at < 0 or insert_at > len(text):
        raise ValueError(f"insert_at {insert_at} out of range for a {len(text)}-char file")
    if insert_at not in (0, len(text)) and text[insert_at - 1] != "\n":
        raise ValueError("insert_at must fall at the start of a line")
    prefix = eol(text) if insert_at == len(text) and text and not text.endswith("\n") else ""
    return text[:insert_at] + prefix + new_text + text[insert_at:]


def end_insert_point(text: str) -> int:
    """Where a call goes in a file with no calls yet: the start of the
    \\end{document} line (it never shares its line with anything else), or
    the end of the file when there is no document-end marker."""
    match = DOCUMENT_END_RE.search(text)
    if match is None:
        return len(text)
    return text.rfind("\n", 0, match.start()) + 1


@dataclass
class InsertPosition:
    label: str
    insert_at: int
    indent: str


def _call_placements(deck: Deck) -> list[tuple[int, int, str, str]]:
    """Physical lines holding calls or includes, without reading any fragments."""
    from .deck_language import masked

    calls = parse_slide_calls(deck)
    places = [(c.line_start, c.line_end, c.indent, f"{i}. {c.id_slug}")
              for i, c in enumerate(calls, 1)]
    text = masked(deck.text)
    # Plugins pass their own deck objects (plugin_api.Deck), which need not carry preamble_end.
    begin = getattr(deck, "preamble_end", None) or 0
    for match in INPUT_RE.finditer(text, begin):
        start, end = line_span(deck.text, match.start(), match.end())
        indent = deck.text[start:match.start()]
        places.append((start, end, indent if not indent.strip() else "", match.group().strip()))
    return sorted(places)


def slide_insert_positions(deck: Deck) -> list[InsertPosition]:
    """Places for inserting a slide before the first or after each existing call."""
    places = _call_placements(deck)
    if not places:
        return [InsertPosition("At the end of the deck", end_insert_point(deck.text), "")]
    return [InsertPosition("At the beginning", places[0][0], places[0][2])] + [
        InsertPosition(f"After {label}", end, indent) for _, end, indent, label in places
    ]


def append_position(deck: Deck) -> tuple[int, str]:
    """(insert_at, indent) for a call appended after the last slide or include."""
    places = _call_placements(deck)
    return (places[-1][1], places[-1][2]) if places else (end_insert_point(deck.text), "")
