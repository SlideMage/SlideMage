# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The tasks SlideMage hands to a one-shot `claude -p` (Claude Code tasks plan, step 1): the rules the model
gets, the request text, the shape of the answer, and the check of an answer before anything is written.

A task has no tools; the model answers with JSON that SlideMage validates and applies itself. Five answer
shapes: a new text (`{"body": ...}`; READABLE's also carries an optional `"note"`), the replacement for a selection
(`{"text": ...}`), an edit list (`{"edits": [{"before", "after"}]}`, each `before` a piece
of the captured text that occurs exactly once), a new frame title (`{"title": ...}`) and a speaker note
(`{"note": ...}`); the summary of a deck (`{"summary": ...}`) is read, never written. check() turns the answer into the new text and accepts it only if it is well formed, the
protected parts of the slide are unchanged and the text has no lint error the captured text did not have.
The tasks on a selection (REWRITE, PROOFREAD_SELECTION) get the whole file as `captured` and the selected range as
`span`: the model answers for the range, the result is the file with only the range replaced.
Pure: no Qt, no process (ai/claude_runner.py runs the task).
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass

from .. import languages, latex_lint, prose_spans, slide_source
from ..project import ProjectContext
from ..selection import CONTEXT_CHARS
from .tools.edits import protected_problem
from .translation_style import glossary_for

SLIDE_CHARS, DECK_CHARS = 1500, 60000      # what a summary request carries: per slide, and in all


@dataclass(frozen=True)
class Task:
    name: str
    rules: str                  # the system prompt
    schema: dict                # of the answer: one property, "body", "text", "edits", "title" or "note"
    keeps_structure: bool = False   # the new text has the same environments, overlay specifications and citations
    prose_only: bool = False        # only the regular text may change (prose_spans.outside_prose)

    @property
    def answer(self) -> str:
        return next(iter(self.schema["properties"]))


def _schema(field: str, item: dict) -> dict:
    return {"type": "object", "properties": {field: item}, "required": [field], "additionalProperties": False}


_BODY = _schema("body", {"type": "string"})
_TEXT_ANSWER = _schema("text", {"type": "string"})
_TITLE = _schema("title", {"type": "string"})
_NOTE = _schema("note", {"type": "string"})
_SUMMARY = _schema("summary", {"type": "string"})
_READABLE = {"type": "object", "properties": {"body": {"type": "string"}, "note": {"type": "string"}},
             "required": ["body"], "additionalProperties": False}
_EDITS = _schema("edits", {"type": "array", "items": {
    "type": "object", "properties": {"before": {"type": "string"}, "after": {"type": "string"}},
    "required": ["before", "after"], "additionalProperties": False}})

_PROTECT = (
    "Never change a comment line (starting with %), or a \\setSlideVersion line. "
    "Keep the file's line breaks, tabs and indentation. Answer with the JSON result only.")
_KEEP = "The request puts the source between <slide> tags; the tags are not part of it. " + _PROTECT
# What no task may change: everything of a slide that is not text the audience reads.
_MARKUP = (
    "LaTeX commands and their options, braces, environments, math, overlay specifications such as <2->, labels, "
    "citation keys, file names, slide ids, URLs, and the code shown in \\SMCode{...} and \\SMCmd{...}. ")
_TRANSLATION = (
    "The text is typeset with LuaLaTeX: write umlauts directly. Use the glossary's translations where it has "
    "the term. ")

TRANSLATE = Task("translate", (
    "You translate the LaTeX source of one beamer slide of a university course. Return the whole translated "
    "source. Translate every piece of text the audience reads: frame titles, list items, table cells, "
    "footnotes, notes, source lines, and the text arguments of macros such as \\emph{...}, \\textbf{...}, "
    "\\SMLink{id}{text}. Leave nothing in the source language and add nothing. Keep everything else exactly as "
    "it is: " + _MARKUP + _TRANSLATION + _KEEP), _BODY)

_EDIT_LIST = (
    "Answer with an edit list. `before` is a piece of the source copied character for character, tabs and "
    "spaces included, that occurs exactly once in it (add neighboring text to make it unique); the pieces of "
    "different edits must not overlap; `after` replaces it. ")
_TEXT = (
    "Change only the text the audience reads (frame titles, list items, table cells, footnotes, source "
    "lines, the text arguments of macros such as \\emph{...} and \\textbf{...}); never " + _MARKUP)

FIX_LATEX = Task("fix_latex", (
    "You fix LaTeX errors in the source of one beamer slide. You get the source and the errors a checker "
    "found in it. Remove each listed error with the smallest change that makes the source correct; change "
    "nothing else: no rewording, no reformatting, nothing the checker did not list. " + _EDIT_LIST + _KEEP),
    _EDITS)

UPDATE_TRANSLATION = Task("update_translation", (
    "You update the translation of one beamer slide of a university course after its source changed. The "
    "request has the current source between <source> tags and the existing translation between <slide> tags; "
    "the tags are not part of either. Return the whole updated translation: change only what the source's "
    "changes require, and keep the translation's wording, line breaks, tabs and indentation wherever the "
    "source did not change. Translate every new or changed piece of text the audience reads and leave nothing "
    "in the source language. Keep everything else exactly as it is in the translation: " + _MARKUP + _TRANSLATION
    + _PROTECT), _BODY)

PROOFREAD = Task("proofread", (
    "You proofread the LaTeX source of one beamer slide of a university course. Fix spelling, grammar, "
    "punctuation and capitalization mistakes, and nothing else: no rewording, no restyling, no shortening, "
    "the meaning stays. " + _TEXT + "Where there is nothing to fix, answer with an empty edit list. " +
    _EDIT_LIST + _KEEP), _EDITS, prose_only=True)

CONCISE = Task("concise", (
    "You make the text of one beamer slide of a university course more concise: shorter wording, no filler, "
    "the same statements. " + _TEXT + "Keep the language of the text and the slide's structure: every "
    "environment, overlay specification and citation stays, in the same order. Return the whole shortened "
    "source. " + _KEEP), _BODY, keeps_structure=True)

TITLE = Task("title", (
    "You write a better title for one beamer slide of a university course: shorter and more informative, in "
    "the language of the slide, no longer than the slide's text supports. The request has the current title "
    "and the slide's source between <slide> tags. Answer with the new title text only, a single line, without "
    "the frame command around it and without line breaks. Keep a \\footnote{...} of the current title "
    "unchanged."), _TITLE)

NOTE = Task("note", (
    "You write the speaker note of one beamer slide of a university course: what the instructor says to "
    "present it, in two to four plain sentences, in the language of the slide, the slide's own terms. The "
    "request has the slide's source between <slide> tags. Answer with the note text only, without the "
    "\\note command around it."), _NOTE)

SUMMARIZE = Task("summarize", (
    "You summarize a deck of beamer slides of a university course for its instructor. The request has the "
    "slides' LaTeX source, each between <slide> tags. Write a short summary in the language of the slides: "
    "what the deck covers, in the order of the slides, in a few short paragraphs or bullet points, without "
    "LaTeX. Answer with the summary text only."), _SUMMARY)


READABLE = Task("readable", (
    "You make one beamer slide of a university course readable for an audience in a lecture hall. The request has "
    "the slide's source between <slide> tags (the tags are not part of it) and what a measurement of the typeset "
    "slide found, as JSON: every finding gives a measured value and its threshold, and the sizes are shares of the "
    "slide height (the request says what they come to in points). Rewrite the source so that every finding meets its threshold and the slide "
    "still fits on one page, with nothing cut off or overlapping. Enlarge text with the template's size commands "
    "(\\normalsize, \\small, \\footnotesize) rather than \\fontsize; make images larger (the width of "
    "\\includegraphics, as a fraction of \\textwidth or \\linewidth); re-lay out the slide by changing columns "
    "and their widths, spacing and the nesting of itemize; trim wording only where the larger text needs the room, "
    "and never change what a statement says. Do not touch the preamble, the template or the frame's options. Keep "
    "exactly: math, overlay specifications such as <2->, labels, citation keys, image file names, slide ids, URLs "
    "and the code shown in \\SMCode{...} and \\SMCmd{...}. "
    "If the slide cannot be made readable without losing content, answer with the best layout that keeps all of "
    "it (or the source as it is, if nothing helps) and say in `note`, in one or two sentences in the slide's "
    "language, how to split the slide: what goes onto a second slide. Otherwise leave `note` out. " + _PROTECT),
    _READABLE)

# The tasks on a selection: the request has the text before and after the selection as context (never returned) and
# the selection between <selection> tags; the answer is for the selection only.
REWRITE_PRESETS = {
    "Simplify": "Simplify the wording: shorter sentences, plainer words, the same statements.",
    "Shorten": "Shorten the text: cut filler and repetition, keep every statement.",
}
_SELECTION = (
    "The request has the slide's text before and after the selection as context, only for reading, and the selection "
    "between <selection> tags (the tags are not part of it). ")
REWRITE = Task("rewrite", (
    "You rewrite a selected passage of the LaTeX source of one beamer slide of a university course, as the request's "
    "instruction says. " + _SELECTION + "Answer with the replacement for the selection only, as `text`: nothing "
    "of the context, no tags. Keep the language of the passage and its line breaks, tabs and indentation. Keep the "
    "markup as it is, unless the instruction is about it: " + _MARKUP + "Braces and environments stay balanced. "
    "Answer with the JSON result only."), _TEXT_ANSWER)

PROOFREAD_SELECTION = Task("proofread_selection", (
    "You proofread a selected passage of the LaTeX source of one beamer slide of a university course. Fix spelling, "
    "grammar, punctuation and capitalization mistakes in the selection, and nothing else: no rewording, no "
    "restyling, the meaning stays. " + _SELECTION + _TEXT + "Where there is nothing to fix, answer with an empty "
    "edit list. Answer with an edit list. `before` is a piece of the selection copied character for character, tabs "
    "and spaces included, that occurs exactly once in the selection (add neighboring text to make it unique; "
    "the context is not part of it); the pieces of different edits must not overlap; `after` replaces it. "
    "Answer with the JSON result only."), _EDITS, prose_only=True)


def _manner(address: str) -> str:
    """"formally" or "informally"; "Sie" and "du" (plugin API version 1) are the German words for them."""
    return "informally" if address in ("informal", "du") else "formally"


def translate_request(text: str, source: str, target: str, address: str = "formal", glossary: str = "") -> str:
    """Translate `text` from `source` to `target` (language codes). `address` ("formal" or "informal") is told
    to the model for every target, never left to it; what it means in the language is the model's to know.
    `glossary` is the project's glossary file, of which the request carries the part for the pair."""
    lines = [f"Translate this slide from {languages.name(source)} to {languages.name(target)}.",
             *_style(source, target, address, glossary)]
    return "\n".join([*lines, "<slide>", text, "</slide>"])


def _style(source: str, target: str, address: str, glossary: str) -> list[str]:
    """The request lines on the form of address and the glossary."""
    terms = glossary_for(glossary, source, target)
    return [f"Address the audience {_manner(address)}."] + (["Glossary, one term per line:", terms] if terms else [])


def update_request(source: str, translation: str, source_language: str, target: str, address: str = "formal",
                   glossary: str = "") -> str:
    """Bring `translation` (into `target`) up to date with `source` (in `source_language`); `address` and
    `glossary` as in translate_request."""
    lines = [f"Update this {languages.name(target)} translation to match the current {languages.name(source_language)} "
             "source.", *_style(source_language, target, address, glossary)]
    return "\n".join([*lines, "<source>", source, "</source>", "<slide>", translation, "</slide>"])


def proofread_request(text: str, language: str, address: str = "formal") -> str:
    """Proofread `text`, a slide in `language` (a language code); its form of address stays."""
    lines = [f"Proofread this {languages.name(language)} slide with the spelling rules of its language; keep the "
             "variant of the language that it uses.", f"The audience is addressed {_manner(address)}: keep it."]
    return "\n".join([*lines, "<slide>", text, "</slide>"])


def concise_request(text: str) -> str:
    return "\n".join(["Make the text of this slide more concise.", "<slide>", text, "</slide>"])


def title_request(text: str) -> str:
    """A better title for the slide `text`, which has a frame title (slide_source.title_span)."""
    start, end = slide_source.title_span(text)
    return "\n".join(["Write a better title for this slide.", f"Current title: {text[start:end]}",
                      "<slide>", text, "</slide>"])


def _selection_request(lines: list[str], text: str, start: int, end: int) -> str:
    """`lines`, then `text` with the range `start`..`end` as the selection and CONTEXT_CHARS of it on either side."""
    return "\n".join([*lines, "<before>", text[max(0, start - CONTEXT_CHARS):start], "</before>",
                      "<selection>", text[start:end], "</selection>", "<after>", text[end:end + CONTEXT_CHARS], "</after>"])


def rewrite_request(text: str, start: int, end: int, instruction: str) -> str:
    """Rewrite the range `start`..`end` of the slide `text` as `instruction` says."""
    return _selection_request(["Rewrite the selection of this slide. Instruction: " + instruction.strip()], text, start, end)


def proofread_selection_request(text: str, start: int, end: int, language: str, address: str = "formal") -> str:
    """Proofread the range `start`..`end` of the slide `text`, written in `language` (a language code)."""
    lines = [f"Proofread the selection of this {languages.name(language)} slide with the spelling rules of its "
             "language; keep the variant of the language that it uses.",
             f"The audience is addressed {_manner(address)}: keep it."]
    return _selection_request(lines, text, start, end)


def note_request(text: str) -> str:
    return "\n".join(["Write the speaker note for this slide.", "<slide>", text, "</slide>"])


def summarize_request(bodies: list[str]) -> str:
    """Summarize the deck whose slides have the sources `bodies`: each is cut after SLIDE_CHARS characters, and
    slides that would take the request past DECK_CHARS are left out (the request says how many)."""
    parts, size = ["Summarize this deck."], 0
    for number, body in enumerate(bodies):
        slide = f"<slide>\n{body[:SLIDE_CHARS]}\n</slide>"
        size += len(slide)
        if size > DECK_CHARS:
            parts.append(f"({len(bodies) - number} more slides are not shown.)")
            break
        parts.append(slide)
    return "\n".join(parts)


def fix_request(text: str, issues: list[latex_lint.LintIssue]) -> str:
    """Fix the errors `issues` (lint_text of `text`) report in `text`."""
    errors = [latex_lint.format_issue(i) for i in issues if i.severity == latex_lint.ERROR]
    return "\n".join(["Fix these errors:", *errors, "<slide>", text, "</slide>"])


def readable_request(text: str, report: dict) -> str:
    """Make the slide `text` readable: `report` is the readability Report.to_dict(fixable_only=True) of this slide
    alone (its findings are in the units of the thresholds: shares of the slide height, of the slide area or width)."""
    slide, thresholds = report["slides"][0], report["thresholds"]
    keys = ("body_pct", "citation_pct", "figure_text_pct", "image_min_area_pct", "image_min_width_pct", "contrast",
            "contrast_large", "max_words", "max_lines", "min_line_spacing")
    findings = {"thresholds": {key: thresholds[key] for key in keys},
                "findings": [{key: value for key, value in finding.items() if key not in ("slide_id", "file", "template_level")}
                             for finding in slide["findings"]]}

    def points(share: str) -> str:
        return f"{thresholds[share] / 100 * slide['height_pt']:.1f} pt"

    return "\n".join([
        "Make this slide readable.",
        f"The typeset page is {slide['height_pt']:.0f} pt high. In points on this page the floors are: body text and "
        f"headings {points('body_pct')} ({thresholds['body_pct']:g} %), sources and footnotes {points('citation_pct')}, "
        f"text in figures {points('figure_text_pct')}.",
        "Findings (JSON):", json.dumps(findings, ensure_ascii=False), "<slide>", text, "</slide>"])


def answer_note(task: Task, answer: dict | None) -> str:
    """The model's remark on its answer: READABLE's `note` (why the slide cannot be made readable as it is, and how
    to split it), else ''."""
    note = answer.get("note") if task is READABLE and isinstance(answer, dict) else None
    return note.strip() if isinstance(note, str) else ""


def repair_request(request: str, answer: dict | None, problems: list[str]) -> str:
    """The request again, with the answer that was refused and why."""
    return "\n".join([request, "", "Your previous answer was refused:", json.dumps(answer, ensure_ascii=False),
                      *(f"- {problem}" for problem in problems), "Answer again, correcting this."])


def _once(text: str, piece: str) -> int:
    """Where `piece` occurs in `text` exactly once (overlapping occurrences count), else -1."""
    first = text.find(piece)
    return first if first >= 0 and text.find(piece, first + 1) < 0 else -1


def _apply_edits(text: str, edits: list[dict]) -> tuple[str, list[str]]:
    spans, problems = [], []
    for number, edit in enumerate(edits, 1):
        before = edit["before"]
        start = _once(text, before) if before else -1
        if start < 0:
            seen = "is empty" if not before else \
                "does not occur in the source" if before not in text else "occurs more than once in the source"
            problems.append(f'edit {number}: "before" {seen}; copy a piece that occurs exactly once: {before[:60]!r}')
        else:
            spans.append((start, start + len(before), edit["after"]))
    spans.sort()
    if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
        problems.append("two edits overlap")
    if problems:
        return text, problems
    out, end = [], 0
    for start, stop, after in spans:
        out += [text[end:start], after]
        end = stop
    return "".join(out) + text[end:], []


def _errors(ctx: ProjectContext, text: str) -> Counter:
    return Counter((i.code, i.message) for i in latex_lint.lint_text(ctx, text) if i.severity == latex_lint.ERROR)


_STRUCTURE_RE = re.compile(
    r"\\(?:begin|end)\{[^}]*\}|<[-+\d,|:]+>|\\[A-Za-z]*[cC]ite[A-Za-z]*\*?(?:\[[^\]]*\])*\{[^}]*\}")


def _structure_problem(captured: str, new: str) -> str | None:
    """The message to give the model when `new` has other environments, overlay specifications or citations
    than `captured`."""
    before, after = Counter(_STRUCTURE_RE.findall(captured)), Counter(_STRUCTURE_RE.findall(new))
    changed = list((before - after) | (after - before))
    return None if not changed else ("the new text must keep every environment, overlay specification and "
                                     f"citation; these differ: {', '.join(sorted(changed)[:5])}")


def _new_text(task: Task, captured: str, value) -> tuple[str, list[str]]:
    """(the text `value` makes of `captured`, problems) for the answer's one property."""
    if task.answer == "edits":
        if not isinstance(value, list) or not all(
                isinstance(e, dict) and isinstance(e.get("before"), str) and isinstance(e.get("after"), str)
                for e in value):
            return captured, ['the answer must be {"edits": [{"before": ..., "after": ...}]}']
        return _apply_edits(captured, value)
    if not isinstance(value, str) or not value.strip() or (task.answer == "title" and "\n" in value.strip()):
        return captured, [f'the answer must be {{"{task.answer}": "..."}} with the '
                          f'{"title in one line" if task.answer == "title" else "text"}']
    if task.answer == "title":
        if slide_source.title_span(captured) is None:
            return captured, ["the slide has no frame title to replace"]
        return slide_source.set_title(captured, value.strip()), []
    if task.answer == "note":
        return slide_source.add_note(captured, value.strip()), []
    if task.answer == "text":      # a selection often ends at a line break: it stays
        return captured[:len(captured) - len(captured.lstrip())] + value.strip() + captured[len(captured.rstrip()):], []
    return value, []


def check(ctx: ProjectContext, task: Task, captured: str, answer: dict | None,
          span: tuple[int, int] | None = None) -> tuple[str, list[str]]:
    """(new text, problems) for the model's `answer` to `task` on `captured`. With problems the text is
    `captured` and the problems are what to tell the model; without, the text is the result, equal to
    `captured` when there is nothing to change. With a `span` (start, end) the answer is for that range of
    `captured` only: the result is `captured` with the range replaced, every character outside it untouched, and the
    protected parts and the lint errors are those of the whole text."""
    start, end = span or (0, len(captured))
    piece, problems = _new_text(task, captured[start:end], answer.get(task.answer) if isinstance(answer, dict) else None)
    if problems:
        return captured, problems
    new = captured[:start] + piece + captured[end:]
    if new == captured or task.answer == "summary":     # a summary is no edit of `captured`: nothing to protect
        return new, []
    if problem := (protected_problem(captured, new) or (task.keeps_structure and _structure_problem(captured, new))
                   or (task.prose_only and prose_spans.outside_prose(captured, new))):
        return captured, [problem]
    added = _errors(ctx, new) - _errors(ctx, captured)
    if added:
        return captured, [f"the new text has a LaTeX error ({code}): {message}" for code, message in added]
    return new, []

SUMMARISE, summarise_request = SUMMARIZE, summarize_request     # american-english: allow (old plugin API names)
