# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The manual slides of installed plugins, themes and citation formats in a project's manual
(docs/plans/extension-manual-slides.md, 5.1-5.3; user 2026-12-06: "When a user installs a plugin, these slides should
be added to the manual on their machine or in their project, and when they uninstall, the slides should be removed
again").

The project side of manual_slides.py. Each installed extension with manual slides is one part of
``.slidemage/bundled_copies.json``, ``ext:<kind>:<key>``, planned and applied by bundled_copies like the manual itself
(same rules, same backups): its files are the package's ``manual/`` files at their project paths
(manual_slides.project_path); the entry also records the version, block, name and deck order. An extension that is
gone leaves a part whose bundle is empty, so its unchanged files are removed.

The slides reach the deck through a region of ``decks/slidemage-manual.tex`` that SlideMage writes (write_region)::

    % >>> SlideMage extensions (preamble): written by SlideMage, do not edit
    \newcommand{\SMManualPartCSections}{1}
    % <<< SlideMage extensions (preamble)
    ...
    % >>> SlideMage extensions: written by SlideMage, do not edit
    \section{Your plugins}
    \slide{1cq-EN-Chapter-Your-Plugins}
    % plugin ollama 1.1.0
    \slide{3ba-EN-Ollama-Local-AI-Models}
    % <<< SlideMage extensions

A chapter only for a kind with slides, extensions in name order. What lies between the markers is left out of the
deck's hash (normalized_deck), so the manual deck keeps getting the manual's updates. Only projects whose manual is
there get extension slides; an extension slide whose id the project already uses for a slide of its own is not synced,
and of two extensions that claim one id block, the one already in the project (else the first by kind and key) wins.

Free of Qt; ui/workspace/maintenance.py runs it at project start and after an install, update or removal.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import bundled_copies, manual_slides
from .bundled_copies import MANUAL_DECK, Part
from .fileio import read_text_exact, write_texts
from .project import ProjectContext

PREFIX = "ext:"
# kind -> (chapter title, divider slide of the core manual, how a sentence names the kind)
KINDS = {
    "plugin": ("Your plugins", "1cq-EN-Chapter-Your-Plugins", "plugin"),
    "theme": ("Your themes", "1ii-EN-Chapter-Your-Themes", "theme"),
    "citation": ("Your citation formats", "1me-EN-Chapter-Your-Citation-Formats", "citation format"),
}

BODY_START = "% >>> SlideMage extensions: written by SlideMage, do not edit"
BODY_END = "% <<< SlideMage extensions"
PREAMBLE_START = "% >>> SlideMage extensions (preamble): written by SlideMage, do not edit"
PREAMBLE_END = "% <<< SlideMage extensions (preamble)"
PART_C_COMMAND = "SMManualPartCSections"


def _region_re(start: str, end: str, flags: int = 0) -> re.Pattern:
    """Group 1: the start marker's line (with its indentation and line break); 2: what lies between; 3: the end
    marker (its indentation included)."""
    return re.compile(rf"(^[ \t]*{re.escape(start)}[ \t]*\r?\n)(.*?)(^[ \t]*{re.escape(end)}[ \t]*(?=\r?$))",
                      re.MULTILINE | re.DOTALL | flags)


_BODY_RE = _region_re(BODY_START, BODY_END)
_PREAMBLE_RE = _region_re(PREAMBLE_START, PREAMBLE_END)
_BODY_RE_B = re.compile(_BODY_RE.pattern.encode(), _BODY_RE.flags & ~re.UNICODE)
_PREAMBLE_RE_B = re.compile(_PREAMBLE_RE.pattern.encode(), _PREAMBLE_RE.flags & ~re.UNICODE)


def normalized_deck(data: bytes) -> bytes:
    """The manual deck without what SlideMage wrote between its extension markers (the markers stay), for hashing:
    the bundled deck, whose regions are empty, hashes as it always did."""
    for pattern in (_PREAMBLE_RE_B, _BODY_RE_B):
        data = pattern.sub(lambda m: m.group(1) + m.group(3), data, count=1)
    return data


def is_extension_part(name: str) -> bool:
    return name.startswith(PREFIX)


# -- the installed extensions ------------------------------------------------

@dataclass(frozen=True)
class Extension:
    kind: str                       # plugin / theme / citation
    key: str
    name: str
    version: str
    folder: Path                    # the installed package folder (manual/ inside)
    spec: manual_slides.ManualSpec

    @property
    def part_name(self) -> str:
        return f"{PREFIX}{self.kind}:{self.key}"

    @property
    def owner(self) -> str:
        return f"{self.kind}-{self.key}"

    @property
    def label(self) -> str:
        return f"the {self.name} {KINDS[self.kind][2]} {self.version}"


def installed_extensions() -> list[Extension]:
    """Every installed plugin (enabled or not; a development folder on SLIDEMAGE_PLUGIN_PATH too), theme and citation
    format whose manifest names manual slides. A package that cannot be read or is broken brings none."""
    from . import citations, packages, themes
    from .plugins import loader

    out = []
    for found in loader.discover():
        m = found.manifest
        if m is not None and m.manual is not None:
            out.append(Extension("plugin", m.id, m.name, m.version, found.folder, m.manual))
    for kind, module in (("theme", themes), ("citation", citations)):
        for item in packages.installed(module.KIND):
            m = item.manifest
            if m is not None and not item.problem and m.manual is not None:
                out.append(Extension(kind, m.id, m.name, m.version, item.folder, m.manual))
    return out


def _id_of(rel: str) -> Optional[str]:
    """The slide id a project file belongs to (slides/ and snippets/), else None."""
    folder, _, leaf = rel.partition("/")
    return leaf.split("-", 1)[0].casefold() if folder in ("slides", "snippets") else None


def package_files(ext: Extension) -> dict[str, Path]:
    """The project path of every file of the package's manual/ that is copied in (manual_slides.project_path)."""
    root = ext.folder / manual_slides.MANUAL_DIR
    out: dict[str, Path] = {}
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if path.is_file():
                target = manual_slides.project_path(path.relative_to(ext.folder).as_posix(), ext.owner)
                if target is not None:
                    out[target] = path
    return out


def _taken_ids(project_root: Path, ids: frozenset[str], baseline: dict, own: frozenset[str] = frozenset()) -> set[str]:
    """The extension's ids (case-folded) that a slide of the project's own already has: a slide file of that id that
    the extension's part did not bring. A file named exactly as one of the extension's own (`own`, project paths) is
    the extension's even when its entry does not list it: an entry that lost its slides (seen 2026-12-08, every
    extension of a project at once) otherwise counted them as the user's for good, and Part C stayed empty."""
    slides = project_root / "slides"
    taken = set()
    if slides.is_dir():
        for path in slides.iterdir():
            slide_id = path.name.split("-", 1)[0].casefold()
            rel = f"slides/{path.name}"
            if slide_id in ids and rel not in baseline and rel not in own:
                taken.add(slide_id)
    return taken


# -- planning ----------------------------------------------------------------

def has_manual(project_root: Path) -> bool:
    """Extension slides go only into a project whose manual is there (a user who deleted it gets nothing back)."""
    return (project_root / MANUAL_DECK).is_file()


def plan(project_root: Path, extensions: Optional[list[Extension]] = None) -> list[Part]:
    """The extension parts with something to do: one per installed extension whose slides are new, changed or of
    another version than the project's, and one per extension in the manifest that is gone (or lost its block)."""
    from .project import is_snapshot
    if is_snapshot(project_root) or not has_manual(project_root):
        return []
    if extensions is None:
        extensions = installed_extensions()
    manifest = bundled_copies.read_manifest(project_root)
    recorded = {name: entry for name, entry in manifest.items()
                if is_extension_part(name) and isinstance(entry, dict)}

    parts: list[Part] = []
    live = set()
    for ext in _block_winners(extensions, recorded)[0]:
        live.add(ext.part_name)
        entry = recorded.get(ext.part_name)
        baseline = entry.get("files", {}) if entry else None
        files = package_files(ext)
        taken = _taken_ids(project_root, ext.spec.ids, baseline or {}, frozenset(files))
        sources = {rel: path for rel, path in files.items() if _id_of(rel) not in taken}
        part = bundled_copies._plan_part(ext.part_name, ext.folder / manual_slides.MANUAL_DIR, project_root, [],
                                         baseline, sources=sources)
        # A file taken back by its name (_taken_ids) that differs has no recorded history: an older version of the
        # extension's, not an edit of the user's to rescue (rescue_changed_manual). Replaced, with a backup.
        for rel in [r for r in part.kept if r not in (baseline or {})]:
            part.kept.remove(rel)
            part.update.append(rel)
        part.title = ext.label[0].upper() + ext.label[1:]
        part.info = {"kind": ext.kind, "key": ext.key, "name": ext.name, "version": ext.version,
                     "block": ext.spec.block,
                     "deck_lines": [s for s in ext.spec.slides if s.split("-", 1)[0].casefold() not in taken]}
        part.info_changed = entry is None or any(entry.get(k) != v for k, v in part.info.items())
        for slide_id in sorted(taken):
            part.notes.append(f"{ext.label}: its manual slide {slide_id} is not added, because a slide of this "
                              "project has that id.")
        parts.append(part)

    for name, entry in recorded.items():
        if name in live:
            continue
        part = bundled_copies._plan_part(name, project_root, project_root, [], entry.get("files", {}), sources={})
        part.gone = True
        part.title = f"{entry.get('name') or name} {KINDS.get(entry.get('kind'), ('', '', 'extension'))[2]}".strip()
        part.info = {k: entry[k] for k in ("kind", "key", "name", "version") if k in entry}
        parts.append(part)
    return [p for p in parts if p.pending]


def _block_owners(extensions: list[Extension], recorded: dict) -> tuple[list[Extension], list[tuple[Extension,
                                                                                                    Extension]]]:
    """One block, one extension: the one the project already has, else the first by kind and key. Returns the
    extensions whose slides are synced and, for each one left out, (it, the extension that holds its block)."""
    owners: dict[str, Extension] = {}
    left_out = []
    for ext in sorted(extensions, key=lambda e: (e.part_name not in recorded, e.kind, e.key)):
        holder = owners.get(ext.spec.block)
        if holder is None:
            owners[ext.spec.block] = ext
        else:
            left_out.append((ext, holder))
    return list(owners.values()), left_out


def _block_winners(extensions: list[Extension], recorded: dict) -> tuple[list[Extension], list[str]]:
    """_block_owners with one sentence per extension left out."""
    winners, left_out = _block_owners(extensions, recorded)
    return winners, [f"{ext.label[0].upper()}{ext.label[1:]}: its manual slides are not added, because "
                     f"{holder.label} uses the same slide ids ({ext.spec.block}..)." for ext, holder in left_out]


def _recorded_parts(project_root: Optional[Path]) -> dict:
    if project_root is None:
        return {}
    return dict.fromkeys(n for n in bundled_copies.read_manifest(project_root) if is_extension_part(n))


def block_clashes(project_root: Path, extensions: Optional[list[Extension]] = None) -> list[str]:
    """Why an installed extension's manual slides are left out of this project (another took its id block)."""
    if extensions is None:
        extensions = installed_extensions()
    return _block_winners(extensions, _recorded_parts(project_root))[1]


def block_clash_notes(project_root: Optional[Path], extensions: Optional[list[Extension]] = None) -> dict[str, str]:
    """For the rows of Settings -> Extensions: per extension left out (by Extension.owner, "plugin-ollama"), the
    sentence that says why its manual slides are not in the manual. With no project open, the order alone decides,
    as in a project that has none of them yet."""
    if extensions is None:
        extensions = installed_extensions()
    where = "this project's manual" if project_root is not None else "the manual"
    return {ext.owner: f"Its manual slides are not added to {where}: {holder.label} uses the same slide ids "
                       f"({ext.spec.block}..)."
            for ext, holder in _block_owners(extensions, _recorded_parts(project_root))[1]}


# -- after a part was applied ------------------------------------------------

def after_apply(ctx: ProjectContext, part: Part) -> None:
    """The slide ids registry and the image descriptions follow the part's files."""
    from . import slide_ids

    path = ctx.root / "slide_ids.csv"
    before = slide_ids.read_registry(path)
    have = slide_ids.ids_from_csv(before)
    have_folded = {i.casefold() for i in have}
    on_disk = {p.name.split("-", 1)[0].casefold() for p in (ctx.root / "slides").glob("*.tex")} \
        if (ctx.root / "slides").is_dir() else set()
    brought = sorted({Path(rel).name.split("-", 1)[0] for rel in part.bundle_hashes if rel.startswith("slides/")})
    after = slide_ids.append_ids(before, [i for i in brought if i.casefold() not in have_folded]) \
        if any(i.casefold() not in have_folded for i in brought) else before
    removed = {Path(rel).name.split("-", 1)[0].casefold() for rel in part.remove if rel.startswith("slides/")}
    dropped = {i for i in removed if i not in on_disk}
    if dropped and after:
        lines = after.splitlines(keepends=True)
        after = "".join(lines[:1] + [ln for ln in lines[1:] if ln.strip().strip('"').casefold() not in dropped])
    if after != before:
        write_texts({path: (before, after)})

    if part.gone:
        from . import manual_renders
        if part.info.get("kind") and part.info.get("key"):
            manual_renders.remove_from_project(ctx.root, f"{part.info['kind']}-{part.info['key']}")
    else:
        store = part.source / "media" / manual_slides.ALT_TEXT          # part.source: the package's manual/
        if store.is_file():
            owner = f"{part.info.get('kind')}-{part.info.get('key')}"
            bundled_copies._merge_image_descriptions(ctx, part, store=store, prefix=f"media/extensions/{owner}/")


# -- the region in the manual deck -------------------------------------------

def region_body(project_root: Path, indent: str = "\t", newline: str = "\n") -> tuple[str, int]:
    """What goes between the body markers, and the number of Part C chapters, from the manifest's extension entries
    and the slide files that are there."""
    manifest = bundled_copies.read_manifest(project_root)
    slides = project_root / "slides"
    by_kind: dict[str, list[dict]] = {}
    for name, entry in manifest.items():
        if is_extension_part(name) and isinstance(entry, dict) and entry.get("kind") in KINDS:
            by_kind.setdefault(entry["kind"], []).append(entry)
    lines: list[str] = []
    chapters = 0
    for kind, (title, divider, _noun) in KINDS.items():
        blocks = []
        for entry in sorted(by_kind.get(kind, []), key=lambda e: (str(e.get("name", "")).casefold(),
                                                                   str(e.get("key", "")))):
            present = [s for s in entry.get("deck_lines", []) if isinstance(s, str)
                       and (slides / f"{s}{manual_slides.CURRENT_SUFFIX}").is_file()]
            if present:
                blocks.append([f"% {kind} {entry.get('key')} {entry.get('version')}"]
                              + [rf"\slide{{{s}}}" for s in present])
        if not blocks:
            continue
        chapters += 1
        lines.append(rf"\section{{{title}}}")
        if (slides / f"{divider}{manual_slides.CURRENT_SUFFIX}").is_file():
            lines.append(rf"\slide{{{divider}}}")
        for block in blocks:
            lines.extend(block)
    return "".join(f"{indent}{line}{newline}" for line in lines), chapters


def _with_markers(text: str, newline: str) -> tuple[str, bool]:
    r"""The deck with both marker pairs, inserted where the bundled deck has them when they are missing (an older
    manual): the body pair before the reference appendix, else before \end{document}; the preamble pair before
    \begin{document}."""
    inserted = False
    if not _BODY_RE.search(text):
        anchor = re.search(r"^([ \t]*)\\section\{Appendix: Reference\}", text, re.MULTILINE) \
            or re.search(r"^([ \t]*)\\end\{document\}", text, re.MULTILINE)
        if anchor:
            indent = anchor.group(1) or "\t"
            pair = f"{indent}{BODY_START}{newline}{indent}{BODY_END}{newline}"
            text = text[:anchor.start()] + pair + text[anchor.start():]
            inserted = True
    if not _PREAMBLE_RE.search(text):
        anchor = re.search(r"^[ \t]*\\begin\{document\}", text, re.MULTILINE)
        if anchor:
            pair = f"{PREAMBLE_START}{newline}{PREAMBLE_END}{newline}"
            text = text[:anchor.start()] + pair + text[anchor.start():]
            inserted = True
    return text, inserted


def region_text(project_root: Path, text: str) -> tuple[str, bool]:
    """The deck text with both regions as they should be; whether markers had to be inserted."""
    newline = "\r\n" if "\r\n" in text else "\n"
    text, inserted = _with_markers(text, newline)
    body = _BODY_RE.search(text)
    if body is None:            # no \end{document}: not a deck SlideMage can write into
        return text, inserted
    indent = re.match(r"[ \t]*", body.group(1)).group(0)
    content, chapters = region_body(project_root, indent, newline)
    text = text[:body.start(2)] + content + text[body.end(2):]
    preamble = _PREAMBLE_RE.search(text)
    if preamble is not None:
        p_indent = re.match(r"[ \t]*", preamble.group(1)).group(0)
        p_content = f"{p_indent}\\newcommand{{\\{PART_C_COMMAND}}}{{{chapters}}}{newline}" if chapters else ""
        text = text[:preamble.start(2)] + p_content + text[preamble.end(2):]
    return text, inserted


def region_stale(project_root: Path) -> bool:
    """Whether write_region() would change the manual deck."""
    deck = project_root / MANUAL_DECK
    try:
        text = read_text_exact(deck)
    except OSError:
        return False
    return region_text(project_root, text)[0] != text


def write_region(ctx: ProjectContext) -> list[str]:
    """Rewrite the manual deck's extension regions from the project's extension entries. Returns log lines (none
    when nothing changed)."""
    deck = ctx.root / MANUAL_DECK
    try:
        before = read_text_exact(deck)
    except OSError:
        return []
    after, inserted = region_text(ctx.root, before)
    if after == before:
        return []
    write_texts({deck: (before, after)})
    lines = ["Manual: Part C (your extensions) brought up to date."]
    if inserted:
        lines.append("  The manual deck had no place for extension slides yet; SlideMage added one before the "
                     "reference appendix.")
    return lines


# -- words -------------------------------------------------------------------

def _slide_count(rels: list[str]) -> int:
    return len({_id_of(rel) for rel in rels if rel.startswith("slides/")})


def summary_lines(part: Part) -> list[str]:
    """One line per part for the log: "Manual: added 3 slides of the Ollama plugin 1.1.0"."""
    label = part.title[0].lower() + part.title[1:] if part.title else part.name
    if not label.startswith("the "):
        label = f"the {label}"
    if part.gone:
        lines = [f"Manual: removed {_slide_count(part.remove)} slide(s) of {label}, which is no longer installed."]
    elif part.adopted:
        lines = [f"Manual: added {_slide_count(part.add)} slide(s) of {label}."]
    elif part.add or part.update or part.remove:
        counts = [f"{n} {what}" for n, what in ((_slide_count(part.add), "added"),
                                               (_slide_count(part.update), "updated"),
                                               (_slide_count(part.remove), "removed")) if n]
        lines = [f"Manual: slides of {label}: " + (", ".join(counts) or "pictures and code panels updated") + "."]
    elif part.pending:
        lines = [f"Manual: now follows {label}."]
    else:
        lines = []
    if part.kept:
        lines.append(f"  Left as they are ({len(part.kept)}, changed outside SlideMage): {', '.join(part.kept[:4])}"
                     + (" ..." if len(part.kept) > 4 else ""))
    return lines + [f"  {note}" for note in part.notes]
