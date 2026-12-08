# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Single per-image store for everything the accessibility system knows
about an image: `media/alt-text.json`. Replaces two former stores --
alt_manifest.py's `media/alt-text.csv` (role/status/short_alt only) and the
per-slide `%%ALT` comment block alt_blocks.py used to read/write at the
bottom of every slide file (long/takeaway/review state) -- with one.

The original split existed because a CSV cell can't hold a 400-word
description with an embedded Markdown table. JSON has no such limit, and an
image used on more than one slide was always describing the same picture
twice over -- migrated 2026-08-14, checked directly first: of the images
used on more than one slide, only two had any drafted text at all, and in
both cases only one of the two slides had it. There was nothing to actually
merge.

Two things stay genuinely per-slide, because they are contextual in a way
the image itself is not:

- **takeaway** -- why *this* image is on *this* slide. `takeaway_default`
  lives on the image; a slide's own `SlideUse.takeaway` is empty unless it
  was deliberately overridden, in which case it lives independently from
  then on (Save promotes the very first takeaway entered for an image to
  become its default automatically; after that, "Set as default" is an
  explicit action).
- **reviewed** -- confirming an image's role/short/long happens once
  (`ImageEntry.status`), but confirming that a given slide's *use* of it
  (its context, its takeaway) is right is a separate, per-slide check
  (`SlideUse.reviewed`). A slide is only fully done when both are true.

On-disk shape, format version 3 (content languages plan, 2.4; sorted by image path, and by slide_id within
`used_on`, so diffs stay readable). The texts are per language; the role, the hint, `drafted_by` and the reviewed
stamp are shared:

    {
      "media/chart-index-scale-illusion-linear.png": {
        "role": "informative",
        "text": {
          "en": {"short": "Line chart of the S&P 500 index level, 1975-2025.", "long": "A line chart titled...",
                 "source": "Source: Own illustration of Yahoo Finance data.",
                 "takeaway_default": "On a linear vertical axis...", "status": "reviewed"},
          "de": {"short": "Liniendiagramm...", "long": "...", "source": "", "takeaway_default": "...",
                 "status": "auto", "translated_from": "en", "from_hash": "a1b2c3d4e5f6"}
        },
        "drafted_by": "qwen3-vl:32b",
        "used_on": {
          "3px": {"takeaway": {"en": "..."}, "reviewed": "2026-08-20", "hash": "3f9c21ea77b0"}
        }
      }
    }

Version 2 had the English text in plain fields (short, long, ...) and the German one in `_de` fields; it is read
as `en` and `de` (translated from `en`), and converted to version 3 when the project is opened (convert_store,
which keeps the old file as media/alt-text.v2.json). SlideMage before version 3 never overwrites a version-3 store
(NewerStoreError).

`used_on`'s *keys* (which slides reference this image) are a derived cache,
rebuilt additively on every `sync_store()` scan -- like the old CSV's
`sync_manifest()`, a slide reference disappearing is reported for a human to
confirm, never silently deleted. Each key's *values* (takeaway override,
reviewed date, hash) are real authored data, preserved across scans.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

from . import alt_blocks
from .fileio import JsonStore, UnreadableFileError, read_json_strict
from .project import ProjectContext
from .tex_source import COMMENT_RE

FORMAT_VERSION = 3
# The language of a version-2 store's plain fields, and the one vision models draft descriptions in.
DRAFT_LANGUAGE = "en"

NEWER_STORE_MESSAGE = ("This project's image descriptions were saved by a newer SlideMage. "
                       "Update SlideMage to change them.")


class NewerStoreError(Exception):
    """The store was written by a newer SlideMage. An older one would drop the fields it does not know,
    so it may read the store but never write it."""

    def __init__(self) -> None:
        super().__init__(NEWER_STORE_MESSAGE)


class UnreadableStoreError(NewerStoreError, ValueError):
    """The store file exists but is not valid JSON (a merge conflict, an interrupted sync). Like a newer store it
    may not be written: a save would replace every entry it could not read with only the part being saved. A
    NewerStoreError, so every caller that leaves a newer store alone leaves this one alone too, and a ValueError
    like the JSON error it replaces."""

    def __init__(self, error: UnreadableFileError) -> None:
        Exception.__init__(self, f"The image descriptions were not saved: {error}")
        self.path = error.path


def read_store_strict(path: Path) -> dict:
    """The JSON object in a store file that an update will write back; {} if the file does not exist.
    UnreadableStoreError when it cannot be parsed (shared with alt_archive)."""
    try:
        return read_json_strict(path)
    except UnreadableFileError as exc:
        raise UnreadableStoreError(exc) from None


def _store_path(ctx: ProjectContext) -> Path:
    return ctx.media_dir / "alt-text.json"


def _store(ctx: ProjectContext) -> JsonStore:
    """The store's file: a strict update refuses a newer or damaged one, holds the process-wide lock, and checks the
    file's text again right before the replacement (a second process may have written since)."""
    return JsonStore(_store_path(ctx), version=FORMAT_VERSION, lock=_store_lock, newer=NewerStoreError,
                     unreadable=UnreadableStoreError, sort_keys=False)


def _store(ctx: ProjectContext) -> JsonStore:
    """The store's file: a strict update refuses a newer or damaged one, holds the process-wide lock, and checks the
    file's text again right before the replacement (a second process may have written since)."""
    return JsonStore(_store_path(ctx), version=FORMAT_VERSION, lock=_store_lock, newer=NewerStoreError,
                     unreadable=UnreadableStoreError, sort_keys=False)


ROLE_DECORATIVE = "decorative"
ROLE_INFORMATIVE = "informative"

STATUS_AUTO = "auto"
STATUS_REVIEWED = "reviewed"

# Review state of the citation (the `source` of every language together), apart from the description's `status`:
# any change to either source puts it back to SOURCE_TO_REVIEW (flag_source_change(), the one place that
# decides it), and only a person marks it reviewed again (mark_source_reviewed()).
SOURCE_REVIEWED = "reviewed"
SOURCE_TO_REVIEW = "to_review"
SOURCE_LABELS = {SOURCE_TO_REVIEW: "To review", SOURCE_REVIEWED: "Reviewed"}

# Same scan targets/guesses as the old alt_manifest.py. The three scheme_*
# dirs moved under schemes/ 2026-09-18 (were project-root siblings of
# media/ before that).
IMAGE_DIRS = ("media",)         # plus every schemes/<scheme>/ folder (scheme_dirs())
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".pdf", ".eps")
_DECORATIVE_PREFIXES = ("midjourney-", "icon-", "chapter-logo-", "logo-", "logo_")


def scheme_dirs(root: Path) -> list[str]:
    """The template schemes' folders (schemes/<name>/, logos and backgrounds), root-relative."""
    folder = root / "schemes"
    return [f"schemes/{path.name}" for path in sorted(folder.iterdir()) if path.is_dir()] if folder.is_dir() else []


# Review states for one slide's *use* of one image, worst first -- same
# four-state shape the old per-slide %%ALT block state machine used, now
# computed per (image, slide) pair instead of once per slide file.
STATE_NONE = "none"          # image has no content at all yet
STATE_DRAFT = "draft"        # image has content, this slide's use unreviewed
STATE_STALE = "stale"        # was reviewed, but the image or this slide changed since
STATE_REVIEWED = "reviewed"  # reviewed and still current

STATE_LABELS = {
    STATE_NONE: "No description",
    STATE_DRAFT: "Draft, unreviewed",
    STATE_STALE: "Needs re-check",
    STATE_REVIEWED: "Reviewed",
}

@dataclass(init=False)
class SlideUse:
    """One slide's use of one image -- the per-slide half of the record.

    `takeaways` is {language: this slide's own takeaway}; a language without one follows the image's
    takeaway_default in that language. One `reviewed` stamp covers every language: reviewing a slide's takeaway
    means looking at its language versions in one sitting."""

    reviewed: str        # ISO date; "" = never reviewed
    stored_hash: str     # slide-context hash as of `reviewed`
    takeaways: dict[str, str]

    def __init__(self, takeaway: str = "", reviewed: str = "", stored_hash: str = "", takeaway_de: str = "",
                 takeaways: dict[str, str] | None = None) -> None:
        self.reviewed, self.stored_hash = reviewed, stored_hash
        self.takeaways = {code: text for code, text in (takeaways or {}).items() if text}
        if takeaway:
            self.takeaways["en"] = takeaway
        if takeaway_de:
            self.takeaways["de"] = takeaway_de

    def takeaway_in(self, language: str) -> str:
        return self.takeaways.get(language, "")

    def set_takeaway(self, language: str, text: str) -> None:
        if text:
            self.takeaways[language] = text
        else:
            self.takeaways.pop(language, None)

    takeaway = property(lambda self: self.takeaway_in("en"), lambda self, text: self.set_takeaway("en", text))
    takeaway_de = property(lambda self: self.takeaway_in("de"), lambda self, text: self.set_takeaway("de", text))

    @property
    def has_override(self) -> bool:
        return bool(self.takeaway)


@dataclass
class ImageText:
    """An image's description in one language."""

    short: str = ""
    long: str = ""
    takeaway_default: str = ""
    # In a translation, "" means the same citation as the language it falls back to (source_in): most citations
    # are proper nouns or publication names that need no translation.
    source: str = ""
    status: str = STATUS_AUTO
    translated_from: str = ""   # the language this text was translated from; "" for one written in its own
    from_hash: str = ""         # text_hash of that language's text when it was translated (translation_state)

    @property
    def is_blank(self) -> bool:
        return self == ImageText()


def _text_field(language: str, name: str) -> property:
    """A field of the entry's text in `language`, as the attribute the entry had before texts were per language
    (`short` is texts["en"].short, `short_de` texts["de"].short). The German attributes write a translation of the
    English text, as German always was then."""
    def write(self, value) -> None:
        text = self.text(language)
        setattr(text, name, value)
        if language == "de" and not text.translated_from:
            text.translated_from = "en"

    return property(lambda self: getattr(self.texts.get(language) or ImageText(), name), write)


@dataclass(init=False)
class ImageEntry:
    """Everything known about one image, shared across every slide using it. Its descriptions are per language
    (`texts`); the role, the hint, the model that drafted it and the slides it is used on are shared. The
    attributes `short`, `long`, `takeaway_default`, `source` and `status` are the English text's, and their `_de`
    forms the German one's, as before texts were per language; the readers that work in any language use
    text_for()/source_in()/takeaway_in()."""

    image: str  # forward-slash path relative to the project root
    role: str
    # Whether the citation (every language's source) was confirmed since it last changed. A store written before
    # this field existed loads as reviewed; it is written only when it is to_review.
    source_status: str
    # Which vision model produced the current short/long, when one did. Cleared on human review -- once checked,
    # the text is yours.
    drafted_by: str
    # A stored per-image correction from prompt-tuning ("the y-axis maximum is 6800, not 250"), reused by a later
    # redraft instead of the user rediscovering it.
    hint: str
    used_on: dict[str, SlideUse]
    texts: dict[str, ImageText]   # language code -> its text

    def __init__(self, image: str, role: str = ROLE_INFORMATIVE, status: str = STATUS_AUTO, short: str = "",
                 long: str = "", takeaway_default: str = "", source: str = "", source_status: str = SOURCE_REVIEWED,
                 drafted_by: str = "", hint: str = "", used_on: dict[str, SlideUse] | None = None,
                 short_de: str = "", long_de: str = "", source_de: str = "", takeaway_default_de: str = "",
                 status_de: str = STATUS_AUTO, translated_from_hash: str = "",
                 texts: dict[str, ImageText] | None = None) -> None:
        self.image, self.role, self.source_status = image, role, source_status
        self.drafted_by, self.hint = drafted_by, hint
        self.used_on = dict(used_on or {})
        self.texts = {code: replace(text) for code, text in (texts or {}).items()}     # copies: never shared
        # The fields of the English and German text by their former names, on top of `texts` (as
        # dataclasses.replace(entry, short_de=...) passes both); a default value leaves the text as it is.
        given = [(language, name, value) for language, name, value, default in (
            ("en", "short", short, ""), ("en", "long", long, ""), ("en", "takeaway_default", takeaway_default, ""),
            ("en", "source", source, ""), ("en", "status", status, STATUS_AUTO),
            ("de", "short", short_de, ""), ("de", "long", long_de, ""),
            ("de", "takeaway_default", takeaway_default_de, ""), ("de", "source", source_de, ""),
            ("de", "status", status_de, STATUS_AUTO), ("de", "from_hash", translated_from_hash, "")) if value != default]
        for language, name, value in given:
            setattr(self.text(language), name, value)
        german = self.texts.get("de")
        if german is not None and not german.translated_from and texts is None:
            german.translated_from = "en"            # a version-2 German text is a translation of the English one

    def text(self, language: str) -> ImageText:
        """The entry's own text in `language`, created empty if it has none yet: for writing."""
        return self.texts.setdefault(language, ImageText())

    short = _text_field("en", "short")
    long = _text_field("en", "long")
    takeaway_default = _text_field("en", "takeaway_default")
    source = _text_field("en", "source")
    status = _text_field("en", "status")
    short_de = _text_field("de", "short")
    long_de = _text_field("de", "long")
    takeaway_default_de = _text_field("de", "takeaway_default")
    source_de = _text_field("de", "source")
    status_de = _text_field("de", "status")
    translated_from_hash = _text_field("de", "from_hash")

    @property
    def is_decorative(self) -> bool:
        return self.role == ROLE_DECORATIVE

    @property
    def is_tikz(self) -> bool:
        """Whether this entry describes a hand-drawn tikz illustration
        (image == "tikz:ID", alt_blocks.TIKZ_PREFIX) rather than a real
        media/ file. No separate `kind` field: the prefix is already a
        stable, self-describing key, and every existing on-disk row (all of
        which are real paths) reads as False here for free, with no
        migration or FORMAT_VERSION bump needed."""
        return self.image.startswith(alt_blocks.TIKZ_PREFIX)

    @property
    def has_content(self) -> bool:
        """Whether someone has said anything deliberate about this image.

        Marking it decorative counts, same as the old AltImage.has_content:
        a real decision, not an absence of one.
        """
        return bool(self.short or self.long or self.is_decorative)

    def has_content_in(self, language: str) -> bool:
        """has_content in `language` -- decorative still counts (role has no language of its own), an
        untranslated informative image does not."""
        text = self.texts.get(language)
        return bool(text and (text.short or text.long)) or self.is_decorative

    def _chain(self, language: str, main: str) -> list[str]:
        """Where the text in `language` comes from when it has none of its own: the language it was translated
        from, then the main language, then English."""
        own = self.texts.get(language)
        return list(dict.fromkeys([language, *([own.translated_from] if own and own.translated_from else []),
                                   main, DRAFT_LANGUAGE]))

    def text_for(self, language: str, main: str = DRAFT_LANGUAGE) -> ImageText:
        """The text a reader in `language` sees: its own when it has a short or long text, else that of the first
        language in its chain (_chain) that has one; empty when none has."""
        for code in self._chain(language, main):
            text = self.texts.get(code)
            if text and (text.short or text.long):
                return text
        return ImageText()

    def source_in(self, language: str, main: str = DRAFT_LANGUAGE) -> str:
        """The citation in `language`: its own source, else the first one along its chain ("" means the same
        citation)."""
        return next((text.source for code in self._chain(language, main)
                     if (text := self.texts.get(code)) and text.source), "")

    def takeaway_for(self, slide_id: str) -> str:
        """The effective takeaway text a slide shows: its own override, or
        this image's current default."""
        use = self.used_on.get(slide_id)
        if use and use.has_override:
            return use.takeaway
        return self.takeaway_default

    def takeaway_in(self, slide_id: str, language: str) -> str:
        """The takeaway a slide shows in `language`: its own override in that language, or the image's default in
        it ("" when it has none: a takeaway does not fall back to another language)."""
        use = self.used_on.get(slide_id)
        if use and use.takeaway_in(language):
            return use.takeaway_in(language)
        text = self.texts.get(language)
        return text.takeaway_default if text else ""


# --------------------------------------------------------------------------
# Serialization
# --------------------------------------------------------------------------

def _text_to_dict(text: ImageText) -> dict:
    d = {"short": text.short, "long": text.long, "source": text.source, "takeaway_default": text.takeaway_default,
         "status": text.status}
    if text.translated_from:
        d["translated_from"] = text.translated_from
    if text.from_hash:
        d["from_hash"] = text.from_hash
    return d


def _entry_to_dict(entry: ImageEntry) -> dict:
    d = {
        "role": entry.role,
        "text": {language: _text_to_dict(text) for language, text in sorted(entry.texts.items())
                 if not text.is_blank},
    }
    if entry.source_status != SOURCE_REVIEWED:
        d["source_status"] = entry.source_status
    if entry.drafted_by:
        d["drafted_by"] = entry.drafted_by
    if entry.hint:
        d["hint"] = entry.hint
    d["used_on"] = {slide_id: use_to_dict(use) for slide_id, use in sorted(entry.used_on.items())}
    return d


def use_to_dict(use: SlideUse) -> dict:
    """One slide's use of an image as stored: only the parts that are set (takeaway per language, reviewed
    stamp, slide-context hash)."""
    return {k: v for k, v in (("takeaway", dict(sorted(use.takeaways.items()))), ("reviewed", use.reviewed),
                              ("hash", use.stored_hash)) if v}


def entry_to_dict(entry: ImageEntry) -> dict:
    """The stored form of one entry (what sits under its image path in media/alt-text.json)."""
    return _entry_to_dict(entry)


def use_from_dict(u: dict) -> SlideUse:
    """Inverse of use_to_dict()."""
    return _use_from_dict(u)


def _text_from_dict(d: dict) -> ImageText:
    return ImageText(short=d.get("short") or "", long=d.get("long") or "",
                     takeaway_default=d.get("takeaway_default") or "", source=d.get("source") or "",
                     status=d.get("status") or STATUS_AUTO, translated_from=d.get("translated_from") or "",
                     from_hash=d.get("from_hash") or "")


def _use_from_dict(u: dict) -> SlideUse:
    takeaway = u.get("takeaway")
    if isinstance(takeaway, dict):         # version 3
        return SlideUse(reviewed=u.get("reviewed") or "", stored_hash=u.get("hash") or "",
                        takeaways={code: text for code, text in takeaway.items() if isinstance(text, str)})
    return SlideUse(takeaway=takeaway or "", reviewed=u.get("reviewed") or "", stored_hash=u.get("hash") or "",
                    takeaway_de=u.get("takeaway_de") or "")


def entry_from_dict(image: str, d: dict) -> ImageEntry:
    """An entry of either format: version 3's "text" per language, or version 2's plain (English) and `_de`
    (German) fields."""
    used_on = {slide_id: _use_from_dict(u or {}) for slide_id, u in (d.get("used_on") or {}).items()}
    shared = dict(role=(d.get("role") or ROLE_INFORMATIVE),
                  source_status=SOURCE_TO_REVIEW if d.get("source_status") == SOURCE_TO_REVIEW else SOURCE_REVIEWED,
                  drafted_by=(d.get("drafted_by") or ""), hint=(d.get("hint") or ""), used_on=used_on)
    if isinstance(d.get("text"), dict):
        texts = {code: _text_from_dict(text) for code, text in d["text"].items() if isinstance(text, dict)}
        return ImageEntry(image=image, texts=texts, **shared)
    return ImageEntry(
        image=image,
        status=(d.get("status") or STATUS_AUTO),
        short=(d.get("short") or ""),
        long=(d.get("long") or ""),
        source=(d.get("source") or ""),
        takeaway_default=(d.get("takeaway_default") or ""),
        short_de=(d.get("short_de") or ""),
        long_de=(d.get("long_de") or ""),
        source_de=(d.get("source_de") or ""),
        takeaway_default_de=(d.get("takeaway_default_de") or ""),
        status_de=(d.get("status_de") or STATUS_AUTO),
        translated_from_hash=(d.get("translated_from_hash") or ""),
        **shared,
    )


def _entries_from_raw(raw: dict) -> dict[str, ImageEntry]:
    images = raw.get("images", {})
    if "version" not in raw and "images" not in raw:  # legacy {image: {...}} map
        images = raw
    return {image: entry_from_dict(image, d) for image, d in images.items()}


def load_store(ctx: ProjectContext) -> dict[str, ImageEntry]:
    """Read the store, keyed by root-relative image path. {} if absent."""
    return _entries_from_raw(read_store_strict(_store_path(ctx)))


@dataclass
class SlideNotes:
    """Free-text notes about a slide's *transcript entry* as a whole --
    not about any one image. Currently just a summary blurb, shown at the
    top of that slide's section (before its body text) so a reader gets
    oriented before the bullet points. Keyed by the same bare slide id
    used everywhere else (alt_blocks.scan_slides_raw()'s SlideRow.slide_id,
    slide_language.bare_id()) -- unlike ImageEntry, this has nothing to do
    with any particular image, so it lives in its own top-level "slides"
    section of the same JSON file rather than inside `used_on`.
    """

    summary: str = ""


def _read_raw(ctx: ProjectContext) -> dict:
    return _store(ctx).read()


def check_writable(ctx: ProjectContext) -> None:
    """Raise NewerStoreError (or UnreadableStoreError) if saving the store would be refused: for callers that ask
    before they start work."""
    _store(ctx).read_strict()


def load_slide_notes(ctx: ProjectContext) -> dict[str, SlideNotes]:
    raw = _read_raw(ctx)
    slides = raw.get("slides", {})
    return {
        slide_id: SlideNotes(summary=(d.get("summary") or ""))
        for slide_id, d in slides.items()
    }


# Every image used to have its own slide file to write to, so two writers
# could only ever collide on the one slide a background batch happened to
# be touching at the exact moment of a manual save -- closed by comparing a
# whole-file digest. Now every write (a batch draft, a review-tab save)
# goes through this one shared JSON file instead, which reopens the same
# class of lost-update race across *any* two images, not just a shared one.
# One process-wide lock around the whole load-mutate-save round trip closes it
# inside this process (re-entrant: sync_store() holds it around its scan and
# calls the updates below); the store's expected_text check catches a write by
# another process (a second window, a hook, a sync client) between the read
# and the replacement.
_store_lock = threading.RLock()


def _payload(entries: dict[str, ImageEntry], slides: dict) -> dict:
    return {
        "version": FORMAT_VERSION,
        "images": {image: _entry_to_dict(entries[image]) for image in sorted(entries)},
        "slides": slides,
    }


def _replace(raw: dict, payload: dict) -> None:
    raw.clear()
    raw.update(payload)


def update_store(ctx: ProjectContext, mutate) -> bool:
    """Atomically load, let `mutate(entries) -> bool` change it in place,
    and save only if it returned True. Single-entry edits use this path;
    sync_store() takes the same lock around its full scan and bulk update."""
    entries: dict[str, ImageEntry] = {}

    def change(raw: dict):
        entries.clear()
        entries.update(_entries_from_raw(raw))
        if not mutate(entries):
            return False
        _replace(raw, _payload(entries, raw.get("slides", {})))

    return _store(ctx).update(change, after=lambda _raw: _write_compile_csv(ctx, entries))


def update_slide_notes(ctx: ProjectContext, mutate) -> bool:
    """Same atomic load-mutate-save contract as update_store(), for the
    "slides" section instead of "images" -- same shared file, same lock,
    so a slide-notes save and an image save can never interleave and lose
    each other's change."""
    def change(raw: dict):
        notes = _notes_from_raw(raw)
        if not mutate(notes):
            return False
        _replace(raw, _payload(_entries_from_raw(raw), _slides_payload(notes)))
        # No _write_compile_csv() call: the compile-time CSV mirror only holds image role/short_alt columns
        # (SlideMage_alt.lua doesn't know slide summaries exist), so a slides-only change has nothing to regenerate.

    return _store(ctx).update(change)


def update_both(ctx: ProjectContext, mutate_entries, mutate_notes) -> bool:
    """update_store() and update_slide_notes() in one step: the store is read once under one lock, both
    mutations (`mutate_entries(entries) -> bool`, `mutate_notes(notes) -> bool`) are applied, and the file is
    written once when either changed -- a slide rename that moves a slide's uses and its summary, so a failure
    can never leave one moved and the other not."""
    entries: dict[str, ImageEntry] = {}
    entries_changed = False

    def change(raw: dict):
        nonlocal entries_changed
        entries.clear()
        entries.update(_entries_from_raw(raw))
        notes = _notes_from_raw(raw)
        entries_changed = bool(mutate_entries(entries))
        notes_changed = bool(mutate_notes(notes))
        if not (entries_changed or notes_changed):
            return False
        _replace(raw, _payload(entries, _slides_payload(notes)))

    return _store(ctx).update(change, after=lambda _raw: entries_changed and _write_compile_csv(ctx, entries))


def _notes_from_raw(raw: dict) -> dict[str, SlideNotes]:
    return {slide_id: SlideNotes(summary=(d.get("summary") or "")) for slide_id, d in (raw.get("slides") or {}).items()}


def _slides_payload(notes: dict[str, SlideNotes]) -> dict:
    # Empty summaries aren't worth a row -- keeps the file from accumulating dead entries for a slide someone typed
    # into and then cleared.
    return {slide_id: {"summary": n.summary} for slide_id, n in sorted(notes.items()) if n.summary}


def _save_slide_notes(ctx: ProjectContext, notes: dict[str, SlideNotes]) -> None:
    def change(raw: dict) -> None:
        _replace(raw, _payload(_entries_from_raw(raw), _slides_payload(notes)))
    _store(ctx).update(change)


def save_store(ctx: ProjectContext, entries: dict[str, ImageEntry]) -> None:
    """Replace the "images" half of the store. The file's current "slides" section is carried forward unchanged,
    which stops an image save from wiping slide summaries saved through update_slide_notes(), and vice versa."""
    _store(ctx).update(lambda raw: _replace(raw, _payload(entries, raw.get("slides", {}))),
                       after=lambda _raw: _write_compile_csv(ctx, entries))


# `media/alt-text.csv` used to be the store itself (alt_manifest.py); it is
# now a generated compile-time projection of it, in the same "derived,
# gitignored, regenerated on demand" category as transcripts/. Kept because
# SlideMage_alt.lua reads it directly at compile time with a hand-rolled
# CSV parser, and LuaTeX has no JSON library to switch it to one -- rewriting
# the compile-time side was a much larger change than just keeping the one
# file format it already reads working. The en and de columns stay where they always were; each further language
# appends status_xx, short_alt_xx and source_xx (content languages plan, 2.4), so an older framework copy that reads
# the columns by position keeps working, and SlideMage_alt.lua reads them by the header's names.


# Commands whose first braced argument is a key or a URL, not text: a citation key or label may hold `_`, and a URL
# may too (hyperref takes it as it is; only `#` and `%` need escaping there, inside another command's argument).
_KEY_ARGUMENT_RE = re.compile(r"\\(?P<name>[A-Za-z]*cite[A-Za-z]*\*?|ref|eqref|autoref|label|href|url)"
                              r"(?P<options>(?:\[[^\]]*\])*)\{")


def tex_safe_source(text: str) -> str:
    r"""`text`, a citation SlideMage_alt.lua puts into the frame's "Image source(s):" line as LaTeX, with the
    characters plain text often has but TeX cannot take bare escaped: `_`, `#`, `&` and `%` (a file name like
    `manual_images.py` otherwise stopped the slide with "Missing $ inserted"). The source stays LaTeX, so an
    escaped character (`\_`), math (`$x_1$`, where only `_` is left alone) and the key of a citation or
    reference are kept as they are; in the URL of `\href{...}`/`\url{...}` only `#` and `%` are escaped."""
    out: list[str] = []
    i, math = 0, False
    while i < len(text):
        char = text[i]
        if char == "\\":
            match = None if math else _KEY_ARGUMENT_RE.match(text, i)
            if match:
                out.append(match.group(0))
                i, depth, url = match.end(), 1, match.group("name") in ("href", "url")
                while i < len(text) and depth:
                    char = text[i]
                    depth += {"{": 1, "}": -1}.get(char, 0)
                    escape = url and char in "#%" and text[i - 1] != "\\"
                    out.append("\\" + char if escape else char)
                    i += 1
                continue
            out.append(text[i:i + 2])
            i += 2
            continue
        if char == "$":
            math = not math
            out.append(char)
        elif char in "_#&%" and not (math and char == "_"):
            out.append("\\" + char)
        else:
            out.append(char)
        i += 1
    return "".join(out)


def _write_compile_csv(ctx: ProjectContext, entries: dict[str, ImageEntry]) -> None:
    import csv as _csv

    def _clean(text: str) -> str:
        # SlideMage_alt.lua reads one CSV row per handle:lines() call; an
        # embedded newline would split one logical row across two lines
        # its parser never rejoins. `short`/`short_de` are meant to be one
        # sentence anyway (see alt_draft.py's SYSTEM_PROMPT) -- this is
        # just the defensive backstop. `source`/`source_de` are free text
        # a human typed into the Images tab and could in principle contain
        # a pasted newline, so they get the same guard.
        return text.replace("\n", " ").replace("\r", " ")

    with (ctx.media_dir / "alt-text.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = _csv.writer(handle)
        # Widened 2026-08-24 (was image,role,status,short_alt,source) to
        # carry both languages in one file rather than a second CSV/second
        # Lua load() call -- SlideMage_alt.lua picks the *_en/*_de pair
        # to actually use per-image based on the compiling deck's own
        # \SMDeckLanguage. `role` stays a single shared column: it's
        # language-independent (decorative/informative is a property of
        # the picture, not of which language is being read).
        codes = csv_languages(ctx, entries)
        writer.writerow(["image", "role", *(f"{column}_{code}" for code in codes
                                             for column in ("status", "short_alt", "source"))])
        main = _main_language(ctx)
        for image in sorted(entries):
            entry = entries[image]
            row = [entry.image, entry.role]
            for code in codes:
                # The short alt text is the language's own (an untranslated one means no alt text in that
                # language); the source follows the chain (source_in), as most citations need no translation.
                text = entry.texts.get(code) or ImageText()
                row += [text.status, _clean(text.short), _clean(tex_safe_source(entry.source_in(code, main)))]
            writer.writerow(row)


def _main_language(ctx: ProjectContext) -> str:
    from . import languages
    return languages.project_languages(ctx).main


def csv_languages(ctx: ProjectContext, entries: dict[str, ImageEntry]) -> list[str]:
    """The languages of the compile CSV's columns: en and de first (where an older framework reads them), then
    the project's other languages and any other language the descriptions have."""
    from . import languages
    found = {code for entry in entries.values() for code in entry.texts}
    return list(dict.fromkeys(["en", "de", *languages.project_languages(ctx).lower, *sorted(found)]))


def convert_store(ctx: ProjectContext) -> bool:
    """Write the store in this version's format if an older SlideMage wrote it, keeping the old file next to it
    as media/alt-text.v<version>.json (not overwritten if it is there). Called when a project is opened; a store
    that cannot be written is left as it is (it reads the same). Whether it was converted."""
    path = _store_path(ctx)
    if not path.is_file():
        return False
    try:
        raw = read_store_strict(path)
    except (OSError, UnreadableStoreError):     # a damaged store is left for the person to repair
        return False
    version = raw.get("version", 0)
    if not isinstance(version, int) or version >= FORMAT_VERSION:
        return False
    backup = path.with_name(f"alt-text.v{version}.json")
    try:
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
        save_store(ctx, _entries_from_raw(raw))
    except OSError:
        return False
    return True


# --------------------------------------------------------------------------
# Scanning / sync
# --------------------------------------------------------------------------

def _guess_role(image: str) -> str:
    directory, _, name = image.rpartition("/")
    if directory.startswith("schemes/"):
        return ROLE_DECORATIVE
    lowered = name.lower()
    if any(lowered.startswith(p) for p in _DECORATIVE_PREFIXES):
        return ROLE_DECORATIVE
    return ROLE_INFORMATIVE


def scan_images(ctx: ProjectContext) -> list[str]:
    """Every includable image in the project, as root-relative posix paths."""
    found: list[str] = []
    for dirname in (*IMAGE_DIRS, *scheme_dirs(ctx.root)):
        directory = ctx.root / dirname
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                found.append(path.relative_to(ctx.root).as_posix())
    return found


@dataclass
class SyncReport:
    added: list[str] = field(default_factory=list)          # new image rows
    missing: list[str] = field(default_factory=list)        # in store, not on disk
    new_uses: list[tuple[str, str]] = field(default_factory=list)  # (image, slide_id)
    stale_uses: list[tuple[str, str]] = field(default_factory=list)  # (image, slide_id) no longer referenced

    @property
    def changed(self) -> bool:
        return bool(self.added or self.new_uses)


def sync_store(ctx: ProjectContext) -> SyncReport:
    """Add-only sync, serialized with every other store writer.

    Holding the shared lock across scanning prevents an older snapshot from
    replacing image drafts or slide notes saved while the scan runs.
    """
    with _store_lock:
        return _sync_store_locked(ctx)


def _sync_store_locked(ctx: ProjectContext) -> SyncReport:
    entries = load_store(ctx)
    report = SyncReport()

    on_disk = scan_images(ctx)
    for image in on_disk:
        if image not in entries:
            entries[image] = ImageEntry(image=image, role=_guess_role(image))
            report.added.append(image)

    rows = alt_blocks.scan_slides_raw(ctx)

    # Tikz illustrations have no file for scan_images() to find -- their own
    # \begin{tikzillustration}{ID} call, already surfaced in row.images by
    # alt_blocks.referenced_images() as a synthetic "tikz:ID" reference, is
    # the only place they exist at all. Discovered here from the same slide
    # scan sync_store() already runs below, rather than a second walk over
    # every slide file, since referenced_images() has already done the
    # parsing work once per slide by the time rows exists.
    tikz_keys: set[str] = {
        reference
        for row in rows
        for reference in row.images
        if reference.startswith(alt_blocks.TIKZ_PREFIX)
    }
    for key in sorted(tikz_keys):
        if key not in entries:
            entries[key] = ImageEntry(image=key, role=ROLE_INFORMATIVE)
            report.added.append(key)

    on_disk_set = set(on_disk) | tikz_keys
    report.missing = [image for image in sorted(entries) if image not in on_disk_set]

    referenced: dict[str, set[str]] = {}
    for row in rows:
        for reference in row.images:
            entry = lookup(entries, reference)
            if entry is None:
                continue
            referenced.setdefault(entry.image, set()).add(row.slide_id)

    for image, slide_ids in referenced.items():
        entry = entries[image]
        for slide_id in sorted(slide_ids):
            if slide_id not in entry.used_on:
                entry.used_on[slide_id] = SlideUse()
                report.new_uses.append((image, slide_id))
        for slide_id in sorted(entry.used_on):
            if slide_id not in slide_ids:
                report.stale_uses.append((image, slide_id))

    if report.changed:
        save_store(ctx, entries)
    return report


def lookup(entries: dict[str, ImageEntry], reference: str) -> ImageEntry | None:
    """Resolve a filename as written in a `.tex` file against the store --
    identical matching rules to the old alt_manifest.lookup()."""
    reference = reference.strip().replace("\\", "/")
    # A tikz reference is exact by construction -- both the reference
    # (alt_blocks.referenced_images()) and the store key
    # (ImageEntry.image, written by sync_store() above) are the same
    # "tikz:ID" string, no filename/stem fuzzy-matching involved, since
    # there is no filename at all to be fuzzy about.
    if reference.startswith(alt_blocks.TIKZ_PREFIX):
        return entries.get(reference)
    name = reference.rsplit("/", 1)[-1]

    by_name: dict[str, ImageEntry] = {}
    by_stem: dict[str, ImageEntry] = {}
    for entry in entries.values():
        entry_name = entry.image.rsplit("/", 1)[-1]
        by_name.setdefault(entry_name, entry)
        by_stem.setdefault(entry_name.rsplit(".", 1)[0], entry)

    if name in by_name:
        return by_name[name]
    return by_stem.get(name.rsplit(".", 1)[0] if "." in name else name)


# --------------------------------------------------------------------------
# Staleness
# --------------------------------------------------------------------------

def tikz_source_hash(source: str) -> str:
    """content_hash()'s counterpart for a tikz illustration, which has no
    file/bytes to hash -- its own tikz source (already comment-stripped by
    alt_blocks.referenced_tikz_illustrations()) stands in for "the picture's
    own bytes" instead. `source` is the illustration's own [options] and
    body concatenated (tikz_render.py's own call site) -- both matter: a
    style defined only in the options block (box/.style={...}) and never
    touched again still changes what the picture looks like if edited, even
    with the body itself untouched. Whitespace-normalized the same way
    slide_context_hash() is (a version-note-driven reformat of surrounding
    slide code shouldn't ever touch this hash, but a real edit to the
    drawing itself always does): used by tikz_render.py to name/invalidate
    its rendered-PNG cache, not currently wired into image_state()'s own
    reviewed/stale logic -- see that function's own docstring: today's
    staleness is driven by slide_context_hash() and a human-set `status`,
    the same as a real image's is, not by re-hashing the picture itself on
    every scan."""
    normalized = "\n".join(line.strip() for line in source.splitlines() if line.strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def slide_context_hash(slide_path: Path) -> str:
    """What invalidates a *SlideUse*'s reviewed status: this slide's own
    text (title, body -- whatever informs whether its takeaway still makes
    sense), comments and layout whitespace excluded for the same reason
    alt_blocks.compute_hash() excluded them -- these files accumulate
    version notes on every edit, and a flag that resets on every one of
    those gets ignored within a week. No %%ALT block to exclude any more:
    nothing describing an image lives in the slide file at all now.
    """
    text = slide_path.read_text(encoding="utf-8")
    stripped = COMMENT_RE.sub("", text)
    normalized = "\n".join(
        line.strip() for line in stripped.splitlines() if line.strip()
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def text_hash(entry: ImageEntry, language: str) -> str:
    """sha256 (12 hex chars, same truncation as content_hash()/slide_context_hash()) of the short+long+
    takeaway_default text in `language` -- what a translation's from_hash is compared against to tell whether it
    is still current."""
    text = entry.texts.get(language) or ImageText()
    combined = f"{text.short}\n{text.long}\n{text.takeaway_default}"
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:12]


def en_text_hash(entry: ImageEntry) -> str:
    return text_hash(entry, "en")


def translation_state(entry: ImageEntry, language: str = "de") -> str:
    """Reuses image_state()'s STATE_NONE/STATE_STALE/STATE_REVIEWED
    vocabulary for the same shape of problem (draft/stale/current), keyed
    off translated_from_hash instead of a human-review timestamp:
    STATE_NONE (no German text at all yet), STATE_STALE (German text
    exists but the English text has changed since it was translated), or
    STATE_REVIEWED (German text exists and matches the English text it
    was translated from -- "reviewed" here means "in sync with English",
    not necessarily human-proofread)."""
    if not entry.has_content_in(language):
        return STATE_NONE
    text = entry.texts.get(language) or ImageText()
    if not text.translated_from:          # written in its own language, no translation: nothing to fall behind
        return STATE_REVIEWED
    if text.from_hash != text_hash(entry, text.translated_from):
        return STATE_STALE
    return STATE_REVIEWED


def state_label(state: str, entries) -> str:
    """STATE_LABELS[state] for the images `entries` (ImageEntry or None); "No English description" for one without
    English text that has a description in another language (the state follows the English text)."""
    if state == STATE_NONE and any(entry is not None and any(
            code != DRAFT_LANGUAGE and (text.short or text.long) for code, text in entry.texts.items())
            for entry in entries):
        return "No English description"
    return STATE_LABELS[state]


def image_state(entry: ImageEntry) -> str:
    """Draft/reviewed state of the image's own content (role/short/long),
    independent of any one slide's use of it."""
    if not entry.has_content:
        return STATE_NONE
    if entry.status == STATUS_REVIEWED:
        return STATE_REVIEWED
    return STATE_DRAFT


def slide_use_state(entry: ImageEntry, slide_id: str, slide_hash: str) -> str:
    """State of one slide's use of one image -- the finer-grained
    replacement for the old single per-slide %%ALT block state.

    Reviewed here means both halves are current: the image's own content
    is reviewed, *and* this slide's own use of it (context, takeaway) was
    confirmed since this slide's text last changed.
    """
    if not entry.has_content:
        return STATE_NONE
    use = entry.used_on.get(slide_id)
    if entry.status != STATUS_REVIEWED:
        return STATE_DRAFT
    if use is None or not use.reviewed:
        return STATE_DRAFT
    if use.stored_hash != slide_hash:
        return STATE_STALE
    return STATE_REVIEWED


def stamp_review(entry: ImageEntry, use: SlideUse, reviewed: bool, slide_hash: str) -> None:
    """Review stamp of one slide's use of an image: `reviewed` confirms the image and this use of
    it, stamped with today and the slide's current text `slide_hash`; otherwise only this slide's
    use is un-reviewed, since another slide may have reviewed the same image."""
    if reviewed:
        entry.status = STATUS_REVIEWED
        use.reviewed, use.stored_hash = date.today().isoformat(), slide_hash
    else:
        use.reviewed = ""


def _update_entry(ctx: ProjectContext, image: str, change) -> ImageEntry | None:
    """Run `change(entry) -> bool` on the existing entry of `image` as one store update. Returns the
    updated entry, None if there is no such entry or `change` found nothing to do."""
    found: list[ImageEntry] = []

    def mutate(entries: dict[str, ImageEntry]) -> bool:
        entry = entries.get(image)
        if entry is None or not change(entry):
            return False
        found.append(entry)
        return True

    update_store(ctx, mutate)
    return found[0] if found else None


def set_takeaway_default(ctx: ProjectContext, image: str, slide_id: str, text: str) -> ImageEntry | None:
    """Make `text` the image's takeaway default; this slide then follows it instead of holding an
    override of its own. Returns the updated entry, None if the image has no entry."""
    def change(entry: ImageEntry) -> bool:
        entry.takeaway_default = text
        use = entry.used_on.get(slide_id)
        if use is not None:
            use.takeaway = ""
        return True

    return _update_entry(ctx, image, change)


# -- the source's review state -----------------------------------------------------------------------------


def sources(entry: ImageEntry | None) -> dict[str, str]:
    """{language: its own source} of every language that has one: what flag_source_change() compares."""
    return {code: text.source for code, text in (entry.texts.items() if entry else ()) if text.source}


def source_state(entry: ImageEntry) -> str:
    """SOURCE_TO_REVIEW or SOURCE_REVIEWED; "" when the image has no source in any language (nothing
    to review)."""
    return entry.source_status if sources(entry) else ""


def flag_source_change(entry: ImageEntry, before: dict[str, str]) -> bool:
    """The one rule: if the sources (sources()) differ from `before`, the citation is to review and its
    reviewed state is gone. Every writer of a source ends here (set_sources(), and the writes of a file
    that cannot go through it). Returns whether it changed."""
    if sources(entry) == before:
        return False
    entry.source_status = SOURCE_TO_REVIEW
    return True


def set_sources(entry: ImageEntry, changes: dict[str, str]) -> bool:
    """Set the source of each language in `changes` of `entry` in memory, with the consequence of
    flag_source_change(). Returns whether a source changed."""
    before = sources(entry)
    for language, text in changes.items():
        entry.text(language).source = text
    return flag_source_change(entry, before)


def save_source(ctx: ProjectContext, image: str, source: str | None = None, source_de: str | None = None, *,
                changes: dict[str, str] | None = None) -> ImageEntry | None:
    """Store a new English and/or German source of `image` (None leaves one as it is), or the sources of
    `changes` ({language: source}), as to review. Returns the updated entry, None if the image has no entry or
    nothing changed."""
    changes = {**{code: text for code, text in (("en", source), ("de", source_de)) if text is not None},
               **(changes or {})}
    return _update_entry(ctx, image, lambda entry: set_sources(entry, changes))


def mark_source_reviewed(ctx: ProjectContext, image: str) -> ImageEntry | None:
    """Confirm the citation of `image` as it stands. Returns the updated entry, None if there is none."""
    def change(entry: ImageEntry) -> bool:
        entry.source_status = SOURCE_REVIEWED
        return True

    return _update_entry(ctx, image, change)


def is_store(ctx: ProjectContext, path: Path) -> bool:
    """Whether `path` is the store file itself."""
    return path.resolve() == _store_path(ctx).resolve()


def flag_edited_sources(ctx: ProjectContext, path: Path, before: str) -> bool:
    """A chat tool or the embedded Claude Code wrote `path` as a file. If that is the store, every
    entry whose source or source_de differs from the file's text `before` the write ("" for a new
    file) goes to review, whatever status the written file claims. Returns whether any did."""
    if not is_store(ctx, path):
        return False
    try:
        previous = _entries_from_raw(json.loads(before)) if before.strip() else {}
    except (ValueError, AttributeError):
        previous = {}

    def mutate(entries: dict[str, ImageEntry]) -> bool:
        changed = False
        for image, entry in entries.items():
            old = previous.get(image)
            changed |= flag_source_change(entry, sources(old))
        return changed

    try:
        return update_store(ctx, mutate)
    except (ValueError, AttributeError):   # the written file is not a readable store: nothing to flag
        return False


def save_slide_image(
    ctx: ProjectContext, image: str, slide_id: str, slide_path: Path, *, role: str, short: str, long: str, reviewed: bool,
    baseline: tuple[str, str, str] | None = None,
) -> None:
    """Store what was written for one image on one slide: its role and English short and long
    description (an entry is made if the image has none yet), reviewed or as a draft as in
    stamp_review(). With a form baseline, only changed fields are copied, as in image_review.apply_form_edit().
    Everything else of the entry (takeaway, German text, source) is left as it is."""
    slide_hash = slide_context_hash(slide_path)

    def mutate(entries: dict[str, ImageEntry]) -> bool:
        entry = entries.setdefault(image, ImageEntry(image=image))
        for i, (name, value) in enumerate((("role", role), ("short", short), ("long", long))):
            if baseline is None or value != baseline[i]:
                setattr(entry, name, value)
        stamp_review(entry, entry.used_on.setdefault(slide_id, SlideUse()), reviewed, slide_hash)
        return True

    update_store(ctx, mutate)
