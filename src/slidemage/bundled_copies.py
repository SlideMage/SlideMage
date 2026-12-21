# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep a project's copies of the framework and of the SlideMage manual up to
date with the ones this SlideMage carries (2026-10-05, direct instruction: "can
SlideMage be made to show the user an info dialog when the manual has changed,
offering to update it? ... Do both framework and manual").

A new project gets copies of two bundled templates (project.init_project()):
the LaTeX framework (the sibling ``latex/`` folder) and the example project,
whose content is the SlideMage manual. App updates never touched those
copies, so a project kept an old framework and an old manual forever. Now:

- When the copies are made, ``.slidemage/bundled_copies.json`` records a
  SHA-256 per copied file -- the *baseline*.
- On every start, :func:`plan_updates` compares, file by file, the bundled
  version (what this app carries), the baseline and the file on disk:

  ============================  ==============================================
  on disk == baseline != bundle  ``update``: changed upstream only -> replaced
  not in baseline, in bundle     ``add``: new upstream -> added
  in baseline, not in bundle     ``remove``: dropped upstream -> removed (only
                                 if unchanged on disk; changed by the user ->
                                 ``kept``, e.g. a Gotham theme file after v10.1.0)
  on disk != baseline != bundle  ``kept``: changed by the user -> left alone
  in baseline, missing on disk   deleted by the user -> stays deleted
  ============================  ==============================================

- :func:`apply_update` backs up every file it replaces or removes under
  ``.slidemage/backups/<time>/<part>/`` first, then copies, and moves the
  baseline to the bundled version.

Projects without a baseline (made before v5.19.0, or never made by SlideMage):

- *Framework*: a sibling ``latex/`` folder that is not part of a git checkout
  is adopted -- its current files count as the baseline, so every file that
  differs from the bundle is replaced (after the backup). A git checkout (a
  developer's ``SlideMage/latex``) is never touched: git updates it.
- *Manual*: offered as an addition -- only files the project doesn't have are
  added; an existing file is never overwritten. This is also how a project of
  one's own gets the manual.

The manual's files are the example project's ``decks/slidemage-manual.tex``,
``slides/``, ``snippets/`` and ``media/`` (without the image-description store,
which is merged instead: descriptions of images the project doesn't describe
yet are added, unreviewed ones of updated images are replaced). New slide ids
are appended to the project's ``slide_ids.csv``.

Free of Qt; ui/workspace/maintenance.py shows the dialog.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .fileio import read_json, write_json, write_texts
from .progress import Progress
from .project import ProjectContext

MANIFEST_PATH = Path(".slidemage") / "bundled_copies.json"
BACKUP_DIR = Path(".slidemage") / "backups"

FRAMEWORK = "framework"
MANUAL = "manual"
PART_LABELS = {FRAMEWORK: "LaTeX framework", MANUAL: "SlideMage manual"}

MANUAL_DECK = Path("decks") / "slidemage-manual.tex"
MANUAL_DIRS = ("slides", "snippets", "media")
ALT_TEXT_FILES = {"media/alt-text.json", "media/alt-text.csv"}
# Never part of a copy: build output, caches, and hidden folders such as
# slides/.backups (the slide editor's own undo history of a project).
_SKIP_DIRS = {"__pycache__", "pdf"}


def _skipped(rel: Path) -> bool:
    return any(part in _SKIP_DIRS or part.startswith(".") for part in rel.parts)


# SlideMage itself keeps the "%% Included in decks: ..." block of every slide
# file (deck_headers.py), so it differs from project to project -- a project
# with a deck of its own that uses the manual's slides lists that deck too.
# That block is not the user's edit; ignoring it is what lets an untouched
# manual slide be updated (v5.26.1: 38 of 56 slides of a real project were
# "kept" only because of it). Nor are line endings, which git, editors and
# sync tools change: a text file counts with LF endings.
_HEADER_RE = re.compile(rb"^%% Included in decks:[^\r\n]*", re.MULTILINE)
_HEADER_BLOCK_RE = re.compile(rb"%% Included in decks: [^\r\n]*\r?\n%%\r?\n(?:\r?\n)?")    # deck_headers.HEADER_RE
_TEXT_SUFFIXES = (".tex", ".sty", ".cls", ".bib", ".cfg", ".txt", ".md", ".csv", ".json", ".py", ".lua")
# A hash of what counts (_content); a recorded hash without it is of the file's raw bytes (before v1.3.2).
HASH_PREFIX = "v2:"
# The decks the bundled manual's slide headers named before v1.3.2: a raw baseline hash of a slide is tried with
# each of their header blocks, since the project's own block differs (the manual-copy deck became the workshop).
_PAST_BUNDLED_DECKS = ("slidemage-manual", "slidemage-manual-copy", "slidemage-workshop")


def _is_slide_file(rel: str) -> bool:
    return rel.startswith("slides/") and rel.endswith(".tex")


def _content(data: bytes, rel: str) -> bytes:
    """What counts of a copied file's bytes: not a text file's line endings, not a slide's "Included in decks"
    block, and for the manual deck not what SlideMage writes between its extension markers (extension_sync.py),
    which differs from computer to computer. None of them is the user's edit."""
    if rel == MANUAL_DECK.as_posix():
        from .extension_sync import normalized_deck
        data = normalized_deck(data)
    if rel.endswith(_TEXT_SUFFIXES):
        data = data.replace(b"\r\n", b"\n")
    if _is_slide_file(rel):
        data = _HEADER_BLOCK_RE.sub(b"", data, count=1)
    return data


def _file_hash(path: Path, rel: str) -> str:
    return HASH_PREFIX + hashlib.sha256(_content(path.read_bytes(), rel)).hexdigest()


def _matches(path: Path, rel: str, known: str, current: str) -> bool:
    """Whether the file on disk (`current`: its _file_hash) is the one the recorded hash `known` stands for. A raw
    hash (recorded before v1.3.2) is tried against the file with either line ending and, for a slide, with each
    header block the bundled manual's slides had."""
    if known.startswith(HASH_PREFIX):
        return current == known
    data = path.read_bytes()
    if rel == MANUAL_DECK.as_posix():
        from .extension_sync import normalized_deck
        data = normalized_deck(data)
    variants = [data]
    if _is_slide_file(rel):
        from itertools import combinations
        from .deck_headers import _with_header
        text = data.decode("utf-8", errors="surrogateescape")
        variants += [_with_header(text, list(decks)).encode("utf-8", errors="surrogateescape")
                     for n in range(len(_PAST_BUNDLED_DECKS) + 1) for decks in combinations(_PAST_BUNDLED_DECKS, n)]
    lf = [v.replace(b"\r\n", b"\n") for v in variants]
    if _is_slide_file(rel):         # an older block had no blank line after it, which SlideMage now writes
        lf += [v.replace(b"\n%%\n\n", b"\n%%\n", 1) for v in lf]
    candidates = variants + lf + [v.replace(b"\n", b"\r\n") for v in lf]
    return any(hashlib.sha256(c).hexdigest() == known for c in candidates)


def _hashes(root: Path, relpaths: list[str]) -> dict[str, str]:
    return {rel: _file_hash(root / rel, rel) for rel in relpaths}


def framework_files(latex_dir: Path) -> list[str]:
    """Every file of a framework folder, as forward-slash relative paths."""
    out = []
    for path in sorted(latex_dir.rglob("*")):
        rel = path.relative_to(latex_dir)
        if path.is_file() and not _skipped(rel):
            out.append(rel.as_posix())
    return out


def manual_files(example_dir: Path) -> list[str]:
    """The SlideMage manual's files in the (bundled) example project."""
    out = [MANUAL_DECK.as_posix()] if (example_dir / MANUAL_DECK).is_file() else []
    for sub in MANUAL_DIRS:
        folder = example_dir / sub
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(example_dir)
            if (path.is_file() and not _skipped(rel)
                    and rel.as_posix() not in ALT_TEXT_FILES):
                out.append(rel.as_posix())
    return out


# -- the manifest ------------------------------------------------------------

def read_manifest(project_root: Path) -> dict:
    return read_json(project_root / MANIFEST_PATH)


def write_manifest(project_root: Path, data: dict) -> None:
    write_json(project_root / MANIFEST_PATH, data, ensure_ascii=True)


def record_copies(project_root: Path, app_version: str, *, framework_dir: Optional[Path],
                  framework_source: Optional[Path], example_source: Optional[Path]) -> None:
    """Called right after project.init_project() copied the templates: the
    baseline is what was just copied (the bundled files' hashes)."""
    data = read_manifest(project_root)
    if framework_dir is not None and framework_source is not None:
        data[FRAMEWORK] = {
            "dir": _relative_dir(project_root, framework_dir),
            "app_version": app_version,
            "files": _hashes(framework_source, framework_files(framework_source)),
        }
    if example_source is not None:
        data[MANUAL] = {
            "app_version": app_version,
            "files": _hashes(example_source, manual_files(example_source)),
        }
    write_manifest(project_root, data)


def _relative_dir(project_root: Path, folder: Path) -> str:
    try:
        return Path("..", folder.resolve().relative_to(project_root.resolve().parent)).as_posix()
    except ValueError:
        return folder.resolve().as_posix()


# -- planning ----------------------------------------------------------------

@dataclass
class Part:
    """One bundled copy (framework or manual) and what an update would do."""
    name: str
    source: Path            # the bundled folder (what this app carries)
    target: Path            # the project's copy
    adopted: bool           # no baseline: adopted (framework) / new install (manual)
    add: list[str] = field(default_factory=list)
    update: list[str] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    bundle_hashes: dict[str, str] = field(default_factory=dict)
    # An extension's manual slides (extension_sync.py): where each project file comes from (its media lie elsewhere
    # in the package than in the project), the label, what the manifest entry records besides the files, whether
    # that differs from the entry (a new version with the same files), and whether the extension is gone.
    sources: Optional[dict[str, Path]] = None
    title: str = ""
    info: dict = field(default_factory=dict)
    info_changed: bool = False
    gone: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.title or PART_LABELS[self.name]

    def source_of(self, rel: str) -> Path:
        return self.sources[rel] if self.sources is not None else self.source / rel

    @property
    def pending(self) -> bool:
        return bool(self.add or self.update or self.remove or self.info_changed or self.gone)

    @property
    def new_install(self) -> bool:
        """The manual isn't in the project at all yet."""
        return self.name == MANUAL and self.adopted and MANUAL_DECK.as_posix() in self.add


def _in_git_checkout(folder: Path) -> bool:
    folder = folder.resolve()
    return any((p / ".git").exists() for p in (folder, *folder.parents))


def _same_folder(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _plan_part(name: str, source: Path, target: Path, files: list[str],
               baseline: Optional[dict[str, str]], sources: Optional[dict[str, Path]] = None) -> Part:
    """`sources` (project path -> file) in place of `files` when the bundle's layout differs from the project's."""
    adopted = baseline is None
    if sources is not None:
        hashes = {rel: _file_hash(path, rel) for rel, path in sources.items()}
    else:
        hashes = _hashes(source, files)
    part = Part(name, source, target, adopted, bundle_hashes=hashes, sources=sources)
    if adopted and name == FRAMEWORK:
        # the files as they are count as the baseline: whatever differs is replaced
        baseline = {rel: _file_hash(target / rel, rel) for rel in files if (target / rel).is_file()}
    for rel, bundled in part.bundle_hashes.items():
        on_disk = target / rel
        known = (baseline or {}).get(rel)
        if not on_disk.is_file():
            if known is None:
                part.add.append(rel)            # new upstream (or a new install)
            continue                            # else deleted by the user: stays deleted
        current = _file_hash(on_disk, rel)
        if current == bundled:
            continue                            # at most SlideMage's own header block or line endings differ
        if known is not None and _matches(on_disk, rel, known, current):
            part.update.append(rel)             # changed upstream only
        else:
            part.kept.append(rel)               # changed by the user (or unknown)
    if baseline:
        for rel, known in baseline.items():
            if rel not in part.bundle_hashes and (target / rel).is_file():
                if _matches(target / rel, rel, known, _file_hash(target / rel, rel)):
                    part.remove.append(rel)     # dropped upstream, unchanged here
                else:
                    part.kept.append(rel)       # dropped upstream, changed here: left in place (v10.1.0)
    return part


def plan_updates(project_root: Path, *, latex_source: Optional[Path],
                 example_source: Optional[Path]) -> list[Part]:
    """The parts with something to do for `project_root`, given the bundled
    framework and example folders (project.template_dir()). Never plans
    against the bundle itself (a developer running on the repo's example/),
    and never against a deck snapshot, which keeps the framework and manual it
    was made with (v5.33.0)."""
    from .project import is_snapshot
    if is_snapshot(project_root):
        return []
    manifest = read_manifest(project_root)
    parts: list[Part] = []

    if latex_source is not None and latex_source.is_dir():
        entry = manifest.get(FRAMEWORK)
        if entry:
            target = (project_root / entry["dir"]).resolve()
            baseline = entry.get("files", {})
        else:
            target = (project_root.parent / "latex").resolve()
            baseline = None
            if (not (target / "SlideMage_base.tex").is_file()
                    or _in_git_checkout(target)):
                target = None
        if target is not None and target.is_dir() and not _same_folder(target, latex_source):
            parts.append(_plan_part(FRAMEWORK, latex_source, target,
                                    framework_files(latex_source), baseline))

    if (example_source is not None and example_source.is_dir()
            and not _same_folder(project_root, example_source)):
        entry = manifest.get(MANUAL)
        parts.append(_plan_part(MANUAL, example_source, project_root,
                                manual_files(example_source),
                                entry.get("files", {}) if entry else None))

    return [p for p in parts if p.pending]


def is_dismissed(project_root: Path, app_version: str) -> bool:
    return read_manifest(project_root).get("dismissed_app_version") == app_version


def dismiss(project_root: Path, app_version: str) -> None:
    data = read_manifest(project_root)
    data["dismissed_app_version"] = app_version
    write_manifest(project_root, data)


# -- applying ----------------------------------------------------------------

def apply_update(ctx: ProjectContext, part: Part, app_version: str,
                 now: Optional[datetime] = None, on_progress: Optional[Callable[[Progress], None]] = None) -> Path:
    """Carry out `part`; returns the backup folder (created only if anything
    was replaced or removed). `on_progress` gets one step per file backed up, copied and removed. Raises alt_images.NewerStoreError, before anything is changed, if the manual's
    image descriptions cannot be merged into the project's store."""
    from . import extension_sync
    is_extension = extension_sync.is_extension_part(part.name)
    if part.name == MANUAL or (is_extension and not part.gone):
        from . import alt_images
        alt_images.check_writable(ctx)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    backup = ctx.root / BACKUP_DIR / stamp / part.name.replace(":", "-")     # ext:plugin:x -> ext-plugin-x
    total, done = 2 * (len(part.update) + len(part.remove)) + len(part.add), 0

    def step(text: str) -> None:
        nonlocal done
        done += 1
        if on_progress:
            on_progress(Progress.step(done, total, text))

    for rel in part.update + part.remove:
        step("Backing up")
        dest = backup / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(part.target / rel, dest)
    for rel in part.add + part.update:
        step("Copying")
        dest = part.target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        own_header = None
        if rel in part.update and _is_slide_file(rel):
            own_header = _HEADER_RE.search(dest.read_bytes())
        shutil.copy2(part.source_of(rel), dest)
        if own_header:
            # keep the project's own "Included in decks" line; SlideMage keeps it
            dest.write_bytes(_HEADER_RE.sub(
                lambda _m: own_header.group(0), dest.read_bytes(), count=1))
    for rel in part.remove:
        step("Removing")
        (part.target / rel).unlink()

    data = read_manifest(ctx.root)
    entry = {"app_version": app_version, "files": dict(part.bundle_hashes), **part.info}
    if part.name == FRAMEWORK:
        entry["dir"] = _relative_dir(ctx.root, part.target)
    if part.gone:
        # the extension is gone: its files that were changed outside SlideMage (kept) are the user's from now on
        data.pop(part.name, None)
    else:
        data[part.name] = entry
    if not is_extension:
        data.pop("dismissed_app_version", None)
    write_manifest(ctx.root, data)

    if part.name == MANUAL:
        _merge_slide_ids(ctx.root, part)
        _merge_image_descriptions(ctx, part)
    elif is_extension:
        extension_sync.after_apply(ctx, part)
    if part.name == MANUAL or is_extension:
        # copying the bundled deck empties Part C; a removed or new extension changes it
        extension_sync.write_region(ctx)
    return backup


def _merge_slide_ids(project_root: Path, part: Part) -> None:
    """Append the manual's slide IDs missing from the captured project registry."""
    from . import slide_ids

    path = project_root / "slide_ids.csv"
    before = slide_ids.read_registry(path)
    have = {i.casefold() for i in slide_ids.ids_from_csv(before)}
    manual_ids = {Path(rel).name.split("-", 1)[0] for rel in part.bundle_hashes if rel.startswith("slides/")}
    bundled = slide_ids.read_registry(part.source / path.name)
    missing = [i for i in slide_ids.ids_from_csv(bundled) if i in manual_ids and i.casefold() not in have]
    if missing:
        write_texts({path: (before, slide_ids.append_ids(before, missing))})


def _merge_image_descriptions(ctx: ProjectContext, part: Part, store: Optional[Path] = None,
                              prefix: str = "") -> None:
    """Add the manual's image descriptions the project lacks; replace the
    unreviewed descriptions of images this update replaced. Goes through
    alt_images (the running app's project store, which regenerates the CSV). A new image keeps the
    citation it ships with; replacing an image's description with a different citation puts it to review.
    `store` and `prefix`: an extension's alt-text.json, of which only the images under `prefix` count."""
    from . import alt_images

    try:
        raw = json.loads((store or part.source / "media" / "alt-text.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    images = raw.get("images", raw) if isinstance(raw, dict) else {}
    bundled = {image: alt_images.entry_from_dict(image, d)
               for image, d in images.items() if isinstance(d, dict) and image.startswith(prefix)}
    if not bundled:
        return
    replaced = set(part.update) | set(part.add)

    def mutate(entries) -> bool:
        changed = False
        for image, entry in bundled.items():
            current = entries.get(image)
            # An extension's images are read-only in the project, so an extension update that changes only a
            # description (a fixed credit, the picture the same) replaces an unreviewed one too.
            follows = image in replaced or bool(prefix and current is not None
                                                and _described_differently(current, entry))
            if current is None or (follows and current.status != alt_images.STATUS_REVIEWED):
                entries[image] = entry
                if current is not None:   # a replaced entry whose citation differs is to review
                    alt_images.flag_source_change(entry, alt_images.sources(current))
                changed = True
        return changed

    alt_images.update_store(ctx, mutate)


def _described_differently(current, shipped) -> bool:
    """Whether the shipped description of an image (role, every language's texts and source) differs from the
    project's; where it is used, who drafted it and the review states do not count."""
    from . import alt_images

    def described(entry) -> dict:
        d = alt_images.entry_to_dict(entry)
        texts = {code: {k: v for k, v in text.items() if k != "status"} for code, text in d.get("text", {}).items()}
        return {"role": d.get("role"), "text": texts}
    return described(current) != described(shipped)


def summary_lines(part: Part) -> list[str]:
    """Human-readable lines for the dialog and the log."""
    from . import extension_sync
    if extension_sync.is_extension_part(part.name):
        return extension_sync.summary_lines(part)
    if part.new_install:
        lines = [f"{part.label}: not in this project yet -- adds "
                 f"{len(part.add)} files (the deck decks/slidemage-manual.tex, its "
                 "slides, code snippets and images); existing files are never overwritten."]
    else:
        counts = []
        if part.update:
            counts.append(f"{len(part.update)} changed")
        if part.add:
            counts.append(f"{len(part.add)} new")
        if part.remove:
            counts.append(f"{len(part.remove)} no longer used")
        where = f" ({part.target})" if part.name == FRAMEWORK else ""
        lines = [f"{part.label}{where}: {', '.join(counts)} file(s)."]
        if part.adopted and part.name == FRAMEWORK and part.update:
            lines.append("  (made before SlideMage tracked its copies: every file that "
                         "differs from this version is replaced)")
    if part.kept:
        shown = ", ".join(part.kept[:4]) + (" ..." if len(part.kept) > 4 else "")
        lines.append(f"  Kept as they are ({len(part.kept)}, changed in this project): {shown}")
    return lines


# -- the read-only manual: no offer, no "kept" (docs/plans/extension-manual-slides.md, 5.4; user 2026-12-06) -------

def rescue_changed_manual(ctx: ProjectContext, part: Part) -> list[str]:
    """Since the manual is read-only, a manual file that differs from its baseline was changed outside SlideMage or
    before the rule. Each such slide is copied first to a slide of the user's own (a new regular id, same language
    and slug, the changed content), and the user's decks other than the manual are pointed at the copy; then every
    changed file that the bundle still carries moves from `kept` to `update`, so apply_update() restores the
    manual's own version (after backing up the changed one). Returns one log line per copy. Runs before
    apply_update(); a part without a baseline (a new install) has nothing to rescue."""
    from . import deck_editor, deck_language, deck_scan, slide_add, slide_language
    from .slide_protection import is_manual_deck_text

    if part.name == FRAMEWORK or part.adopted:
        return []
    lines: list[str] = []
    for rel in [r for r in part.kept if r in part.bundle_hashes]:
        if _is_slide_file(rel) and rel.endswith(slide_language.CURRENT_SUFFIX):
            old = Path(rel).name.removesuffix(slide_language.CURRENT_SUFFIX)
            created = slide_add.create_copy(ctx, old, slide_add.slug_of(ctx, old))
            moved = _retarget_calls(ctx, old.split("-", 1)[0], created.id_slug, deck_editor, deck_language,
                                    deck_scan, is_manual_deck_text)
            lines.append(f"Your changed {old} is now your own slide {created.id_slug}"
                         + (f", used in {', '.join(moved)}" if moved else "")
                         + "; the manual has its own version again.")
        part.kept.remove(rel)
        part.update.append(rel)
    return lines


def _retarget_calls(ctx, old_id, new_id_slug, deck_editor, deck_language, deck_scan, is_manual_deck_text) -> list[str]:
    """Point every unpinned call of `old_id` in the user's decks and blocks (not the manual's) at `new_id_slug`."""
    edits, names = {}, []
    for path in deck_language.call_files(ctx):
        deck = deck_scan.read_deck(path)
        if is_manual_deck_text(deck.text):
            continue
        mask = deck_language.masked(deck.text)
        calls = [c for c in deck_editor.parse_slide_calls(deck)
                 if c.id == old_id and c.loaded_version is None and mask[c.call_start] == "\\" and c.editable]
        if not calls:
            continue
        text = deck.text
        for call in reversed(calls):
            token = deck_editor.format_call(call.macro, new_id_slug, call.version, call.conditions, call.steps)
            text = text[:call.call_start] + token + text[call.call_end:]
        edits[path] = (deck.text, text)
        names.append(path.name)
    if edits:
        write_texts(edits)
    return names


def silent_parts(parts: list[Part]) -> list[Part]:
    """The parts SlideMage applies without asking: every update of the manual (read-only, so nothing of the user's
    is replaced; changed copies are rescued first) and of a framework with a baseline (files the user changed stay
    `kept`). Not: adding the manual to a project without it (Help -> Add the manual), and a framework adopted without
    a baseline, whose every differing file would be replaced (still asked)."""
    return [p for p in parts if not p.new_install and not (p.name == FRAMEWORK and p.adopted)]
