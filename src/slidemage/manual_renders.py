# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The pictures the manual slides of themes and citation formats show (docs/plans/extension-manual-slides.md, 6;
user 2026-12-06: "render them locally ... Ideally I'd like that to happen in the background so typically when a user
opens the manual, it is ready").

A deck has one template and one citation format, so a theme's look and a format's output cannot be typeset inside the
manual: SlideMage compiles them on their own, outside any project, with its own framework and the installed package:

- a theme: the theme sample deck (theme_sample.py) once per color mode -> ``frames-<mode>.pdf`` ("base" for the
  theme's base mode), and its colors -> ``colors-<mode>.tex``, one ``\SMSwatch{<name>}{<RRGGBB>}`` per role color,
  then the palette;
- a citation format: assets/citation_sample/citation-sample.tex with its .bib -> ``sample.pdf``.

**Once per computer.** The results go to ``config_dir()/manual-renders/<kind>-<key>/<version>+<SlideMage version>/``
with ``done.json`` (the files) or ``failed.json`` (the reason): they depend on those two versions alone. A project only
gets a copy, in ``media/extensions/<kind>-<key>/`` (copy_into_project), where the framework's \SMThemeFrames,
\SMThemeColors and \SMCitationSample read them; after a failure, ``failed.tex`` defines \SMSampleFailure, which those
draw in their gray box. The copies are not part of the extension's baseline: they go when the extension goes.

Free of Qt; ui/workspace/maintenance.py runs render() on a worker, one at a time.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import compiler, project
from .extension_sync import Extension
from .version import VERSION_NUMBER

CACHE_DIR = "manual-renders"
RENDERED_KINDS = ("theme", "citation")
DONE, FAILED = "done.json", "failed.json"
FAILED_TEX = "failed.tex"
CITATION_DIR = Path(__file__).resolve().parent / "assets" / "citation_sample"
CITATION_DECK = "citation-sample"
SAMPLE_PDF = "sample.pdf"
BASE_MODE = "base"
# The names a render writes into media/extensions/<kind>-<key>/: a package's own media may not take them
# (manual_slides.check_names).
_GENERATED_RE = re.compile(r"^(frames-[a-z0-9_]+\.pdf|colors-[a-z0-9_]+\.tex|sample\.pdf|failed\.tex)$")
_PALETTE_ORDER = {"primary": 0, "secondary": 1, "tertiary": 2, "custom": 3}


def is_generated_name(name: str) -> bool:
    return bool(_GENERATED_RE.match(name))


def cache_root() -> Path:
    return project.config_dir() / CACHE_DIR


def cache_dir(ext: Extension) -> Path:
    return cache_root() / ext.owner / f"{ext.version}+{VERSION_NUMBER}"


def state(ext: Extension) -> Optional[str]:
    """"done", "failed", or None when it was not rendered (yet) for this version of the extension and of SlideMage."""
    folder = cache_dir(ext)
    if (folder / DONE).is_file():
        return "done"
    if (folder / FAILED).is_file():
        return "failed"
    return None


def needed(extensions: Iterable[Extension]) -> list[Extension]:
    """The extensions whose pictures are still to be rendered on this computer."""
    return [e for e in extensions if e.kind in RENDERED_KINDS and state(e) is None]


def failure_reason(ext: Extension) -> str:
    try:
        return str(json.loads((cache_dir(ext) / FAILED).read_text(encoding="utf-8")).get("reason", ""))
    except (OSError, ValueError):
        return ""


def forget_failure(ext: Extension) -> None:
    """Try again: the next render() starts afresh."""
    (cache_dir(ext) / FAILED).unlink(missing_ok=True)


def forget_failures(extensions: Iterable[Extension]) -> list[Extension]:
    """After a TeX package install: every failed render is tried again (it may have failed for the missing
    package). Returns the extensions whose failure was forgotten."""
    failed = [e for e in extensions if e.kind in RENDERED_KINDS and state(e) == "failed"]
    for ext in failed:
        forget_failure(ext)
    return failed


# -- rendering ---------------------------------------------------------------

def render(ext: Extension, cancel: Optional[compiler.CancelToken] = None,
           log: Callable[[str], None] = lambda _line: None) -> bool:
    """Render `ext`'s pictures into its cache folder; True when they are there. A failure is recorded (failed.json)
    so it is not tried again for these versions; a stopped render records nothing."""
    out = cache_dir(ext)
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    try:
        if ext.kind == "theme":
            files, reason = _render_theme(ext, out, cancel, log)
        elif ext.kind == "citation":
            files, reason = _render_citation(ext, out, cancel, log)
        else:
            return False
    except OSError as exc:
        files, reason = [], f"could not be compiled: {exc}"
    if cancel is not None and cancel.is_set():
        shutil.rmtree(out, ignore_errors=True)
        return False
    shutil.rmtree(out / "work", ignore_errors=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    if reason:
        (out / FAILED).write_text(json.dumps({"reason": reason, "time": stamp}, indent=1), encoding="utf-8")
        return False
    (out / DONE).write_text(json.dumps({"files": files, "time": stamp}, indent=1), encoding="utf-8")
    return True


def _context(out: Path) -> project.ProjectContext:
    """An empty folder as the project: nothing of a project's own (a copy of a template or format) can win."""
    root = out / "work" / "project"
    root.mkdir(parents=True, exist_ok=True)
    return project.ProjectContext.at(root)


def _first_error(build) -> str:
    """The TeX error that stopped a compile, in one line."""
    for line in build.log_text.splitlines():
        if line.startswith("!"):
            return line.lstrip("! ").strip()[:160]
    return f"LaTeX stopped with exit code {build.returncode}"


def _render_theme(ext: Extension, out: Path, cancel, log) -> tuple[list[str], str]:
    from . import slide_templates, theme_colors, theme_sample

    ctx = _context(out)
    template = ext.folder / f"{slide_templates.TEMPLATE_PREFIX}{ext.key}.tex"
    theme_text = template.read_text(encoding="utf-8")
    modes = [mode for mode, _derive in theme_colors._load(ext.key, ctx.root).modes]
    files = []
    # the base mode first ("" renders it), then every other declared mode
    for mode in ["", *modes[1:]]:
        name = mode or BASE_MODE
        result = theme_sample.render(ctx, theme_text, ext.key, mode, cancel=cancel, log=log, home=ext.folder)
        if cancel is not None and cancel.is_set():
            return [], ""
        if result.pdf is None or not result.pdf.is_file():
            first = next((line for line in result.log.splitlines() if line.strip()), "")
            return [], f"the theme sample deck did not compile ({name} mode): {first[:160] or 'no PDF'}"
        shutil.copyfile(result.pdf, out / f"frames-{name}.pdf")
        (out / f"colors-{name}.tex").write_text(colors_tex(theme_colors.theme_colors(ext.key, ctx.root, mode)),
                                                encoding="utf-8")
        files += [f"frames-{name}.pdf", f"colors-{name}.tex"]
    return files, ""


def colors_tex(colors: dict[str, str]) -> str:
    r"""The \SMSwatch lines: the role colors (c_text, c_canvas, ...) in their order, a paragraph break, then the
    palette by category (primary, secondary, tertiary, custom) and name; the framework's own SM* names are left out."""
    from .theme_colors import ROLES

    roles = [f"c_{role}" for role in ROLES if f"c_{role}" in colors]
    palette = sorted((n for n in colors if n.startswith("c_") and n not in roles),
                     key=lambda n: (_PALETTE_ORDER.get(n.split("_")[1] if n.count("_") else "", 9), n))

    def line(name: str) -> str:
        return f"\\SMSwatch{{{name}}}{{{colors[name].lstrip('#').upper()}}}\n"

    return ("% Written by SlideMage (manual_renders.py): the theme's colors, for \\SMThemeColors.\n"
            + "".join(line(n) for n in roles) + "\\par\\smallskip\n" + "".join(line(n) for n in palette))


def _render_citation(ext: Extension, out: Path, cancel, log) -> tuple[list[str], str]:
    import os

    from .citations import format_file

    ctx = _context(out)
    work = out / "work" / "build"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CITATION_DIR / f"{CITATION_DECK}.bib", work / f"{CITATION_DECK}.bib")
    text = (CITATION_DIR / f"{CITATION_DECK}.tex").read_text(encoding="utf-8")
    text = text.replace("%FORMAT%", f"\\def\\SMCitationFormat{{{ext.key}}}", 1)
    text = text.replace("%NAME%", tex_text(ext.name), 1)
    deck = work / f"{CITATION_DECK}.tex"
    deck.write_text(text, encoding="utf-8")
    if not (ext.folder / format_file(ext.key)).is_file():
        return [], f"the package has no {format_file(ext.key)}"
    env = compiler.build_env(ctx)
    from . import slide_templates
    folders = [work, ext.folder, *slide_templates.framework_dirs(ctx.root)]
    env["TEXINPUTS"] = os.pathsep.join([str(f) for f in folders] + [env.get("TEXINPUTS", "")])
    cmd = compiler.latexmk_command(deck, CITATION_DECK, work, "-lualatex", "-interaction=nonstopmode",
                                   "-halt-on-error", cwd=work)
    build = compiler.run_latexmk(cmd, jobname=CITATION_DECK, outdir=work, cwd=work, env=env, log=log, cancel=cancel)
    if build.stopped:
        return [], ""
    if build.returncode != 0 or not build.pdf.is_file():
        return [], f"the citation sample deck did not compile: {_first_error(build)}"
    shutil.copyfile(build.pdf, out / SAMPLE_PDF)
    return [SAMPLE_PDF], ""


def tex_text(text: str) -> str:
    """`text` safe to typeset: TeX's special characters escaped, control characters dropped."""
    special = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&", "#": r"\#", "%": r"\%",
               "_": r"\_", "^": r"\^{}", "~": r"\~{}"}
    return "".join(special.get(c, c) for c in text if c.isprintable())


# -- into a project ----------------------------------------------------------

def project_folder(root: Path, owner: str) -> Path:
    return root / "media" / "extensions" / owner


def copy_into_project(root: Path, ext: Extension) -> bool:
    """Bring the project's copy of `ext`'s pictures in line with this computer's cache (or its failure); True when a
    file changed. Nothing while the render is pending: the slides show "being prepared"."""
    status = state(ext)
    if status is None:
        return False
    target = project_folder(root, ext.owner)
    changed = False
    if status == "failed":
        text = f"% Written by SlideMage (manual_renders.py).\n\\def\\SMSampleFailure{{{tex_text(failure_reason(ext))}}}\n"
        path = target / FAILED_TEX
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            target.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            changed = True
        return changed
    try:
        files = json.loads((cache_dir(ext) / DONE).read_text(encoding="utf-8")).get("files", [])
    except (OSError, ValueError):
        return False
    wanted = {name for name in files if isinstance(name, str) and is_generated_name(name)}
    for name in sorted(wanted):
        source, dest = cache_dir(ext) / name, target / name
        if source.is_file() and (not dest.is_file() or dest.read_bytes() != source.read_bytes()):
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
            changed = True
    if target.is_dir():
        for path in target.iterdir():           # an older version's modes, a failure that is over
            if path.is_file() and is_generated_name(path.name) and path.name not in wanted:
                path.unlink()
                changed = True
    return changed


def sync_project(root: Path, extensions: Iterable[Extension]) -> list[str]:
    """Copy the pictures of every rendered extension whose manual slides the project has (its part in
    bundled_copies.json) into the project; returns the owners whose files changed."""
    from . import bundled_copies

    recorded = bundled_copies.read_manifest(root)
    changed = []
    for ext in extensions:
        if ext.kind in RENDERED_KINDS and ext.part_name in recorded and copy_into_project(root, ext):
            changed.append(ext.owner)
    return changed


def remove_from_project(root: Path, owner: str) -> None:
    """The extension is gone: its pictures go too (the folder as well, once nothing else is in it)."""
    target = project_folder(root, owner)
    if not target.is_dir():
        return
    for path in target.iterdir():
        if path.is_file() and is_generated_name(path.name):
            path.unlink()
    try:
        target.rmdir()
    except OSError:
        pass


def prune(extensions: Iterable[Extension]) -> None:
    """Remove cache folders of versions that are no longer installed (or of an older SlideMage)."""
    keep = {cache_dir(e) for e in extensions}
    root = cache_root()
    if not root.is_dir():
        return
    for owner in root.iterdir():
        if not owner.is_dir():
            continue
        for folder in owner.iterdir():
            if folder.is_dir() and folder not in keep:
                shutil.rmtree(folder, ignore_errors=True)
        try:
            owner.rmdir()
        except OSError:
            pass
