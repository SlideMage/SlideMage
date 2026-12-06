# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""`slidemage --self-test --compile --package <folder>`: does a theme or citation format package compile with this
computer's TeX installation?

The theme and citation repositories run it in CI (.github/workflows/package-compile.yml, a reusable workflow) on a
minimal TeX Live that holds only SlideMage's own needs (assets/tex-requirements.toml) and the package's needs_tex, so a
TeX package the package uses but does not declare fails there instead of on a user's computer.

It checks the folder as an install would (manifest, file names; repository files such as .git/ are skipped), installs
it into a temporary configuration folder, renders it as the manual does (manual_renders.py: a theme's sample deck in
every color mode, a citation format's sample deck with biber), then, if the package has manual slides, copies them
into a fresh project the way the app does (extension_sync.py) and compiles a deck of just those slides. No window;
prints one line per step and exits 0 only when every step passed.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

EXIT_TEX_MISSING = 2                # no latexmk on PATH: nothing was compiled
EXIT_NOT_A_PACKAGE = 3              # no theme.toml or citation.toml, or the package breaks a rule
_MISSING_FILE_RE = re.compile(r"File `([^']+)' not found")
_MISSING_STYLE_RE = re.compile(r"biblatex Error: (?:Bibliography |Citation )?[Ss]tyle '([^']+)' not found")
_REQUIRES_MIN_RE = re.compile(r">=\s*v?([0-9][^,\s]*)")
PREFIX = "SlideMage package self-test:"


def _say(text: str) -> None:
    print(f"{PREFIX} {text}", flush=True)


def _isolate_config(folder: Path) -> None:
    """Point project.config_dir() at `folder`: nothing of this computer's own themes, citation formats or settings
    takes part, and nothing is installed into them."""
    if sys.platform == "win32":
        os.environ["APPDATA"] = str(folder)
    elif sys.platform == "darwin":
        os.environ["HOME"] = str(folder)
    else:
        os.environ["XDG_CONFIG_HOME"] = str(folder)


def _kind_of(folder: Path):
    """(kind name, module) for the package in `folder`, or None."""
    from . import citations, themes

    for name, module in (("theme", themes), ("citation", citations)):
        if (folder / module.KIND.manifest_name).is_file():
            return name, module
    return None


def _without_ignored(folder: Path, work: Path) -> Path:
    """A git checkout's files that git keeps (tracked, or new and not ignored), copied into `work`: a local build's
    dist/ is not part of the package. `folder` itself when it is no checkout or git is missing."""
    import subprocess

    if not (folder / ".git").exists() or shutil.which("git") is None:
        return folder
    try:
        listed = subprocess.run(["git", "-C", str(folder), "ls-files", "-z", "-co", "--exclude-standard"],
                                capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    except (OSError, subprocess.CalledProcessError):
        return folder
    out = work / "source"
    for rel in filter(None, listed):
        if (folder / rel).is_file():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / rel, out / rel)
    return out


def _check(module, folder: Path):
    """The checked manifest. A requires_slidemage this SlideMage does not meet yet (a package for the next release,
    checked with SlideMage's main branch) is only a note: the check then runs as the version it asks for."""
    from . import packages, themes
    from .version import VERSION_NUMBER

    def check(app_version: str):
        if module is themes:
            return themes.check_folder(folder, app_version, skip_hidden=True)
        return packages.check_folder(module.KIND, folder, app_version, skip_hidden=True)

    try:
        return check(VERSION_NUMBER)
    except module.KIND.error as exc:
        text = (folder / module.KIND.manifest_name).read_text(encoding="utf-8")
        found = re.search(r'^\s*requires_slidemage\s*=\s*"([^"]*)"', text, re.MULTILINE)
        least = _REQUIRES_MIN_RE.search(found.group(1)) if found else None
        if least is None:
            raise
        manifest = check(least.group(1))       # still refused: the rule it breaks is not the version
        _say(f"note: {exc} Checked as SlideMage {least.group(1)} instead.")
        return manifest


def _install(module, source: Path, key: str) -> Path:
    """Copy the package's own files (what check_folder looked at) into the configuration's package folder."""
    from . import packages

    target = module.KIND.folder() / key
    target.mkdir(parents=True)
    for name in packages.folder_names(module.KIND, source, skip_hidden=True):
        if name.endswith("/"):
            (target / name).mkdir(parents=True, exist_ok=True)
        else:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target / name)
    return target


def hint(reason: str, manifest_name: str) -> str:
    """`reason`, with what to do when TeX missed a file: declare its package in needs_tex."""
    found = _MISSING_FILE_RE.search(reason)
    style = _MISSING_STYLE_RE.search(reason)
    if found:
        missing = found.group(1)
    elif style:
        missing = f"the biblatex style {style.group(1)} ({style.group(1)}.bbx)"
    else:
        return reason
    return (f"{reason} -- TeX has no {missing}: if the package uses it, declare it in needs_tex of "
            f"{manifest_name} (docs/THEME_PACKAGE.md, docs/CITATION_PACKAGE.md)")


def _manual_deck(root: Path) -> str:
    """The manual deck's preamble (its extension region already written) with only Part C as the body."""
    from .bundled_copies import MANUAL_DECK
    from .extension_sync import region_body

    text = (root / MANUAL_DECK).read_text(encoding="utf-8")
    preamble = text[:text.index("\\begin{document}")]
    preamble = re.sub(r"^[ \t]*\\deckappendixtoc[ \t]*\n", "", preamble, flags=re.MULTILINE)   # no preview appendix
    body, _chapters = region_body(root)
    return preamble + "\\begin{document}\n" + body + "\\end{document}\n"


def _manual_slides(ext, root: Path, log) -> tuple[bool, str]:
    """Copy the package's manual slides into a fresh project as the app does, and compile a deck of them."""
    from . import bundled_copies, deck_scan, extension_sync, manual_renders, project
    from .compile_selftest import compile_deck
    from .version import VERSION_NUMBER

    project.init_project(root, copy_example=True)
    ctx = project.ProjectContext.at(root)
    for part in extension_sync.plan(root, [ext]):
        bundled_copies.apply_update(ctx, part, VERSION_NUMBER)
    manual_renders.copy_into_project(root, ext)
    name = f"selftest-{ext.owner}"
    (root / "decks" / f"{name}.tex").write_text(_manual_deck(root), encoding="utf-8", newline="\n")
    decks = {d.name: d for d in deck_scan.scan_dir(root / "decks", False)}
    passed, reason, pdf = compile_deck(ctx, decks[name], log)
    return passed, reason if not passed else str(pdf)


def tlmgr_packages(folder: Path) -> list[str]:
    """The TeX Live (tlmgr) names of what a minimal TeX Live needs for the package in `folder`: SlideMage's own list
    (programs included, optional entries too) and the package's needs_tex. The CI workflow installs exactly these."""
    import tomllib

    from . import tex_needs

    needs = tex_needs.own_needs()
    found = _kind_of(Path(folder))
    if found is not None:
        manifest = found[1].KIND.manifest_name
        data = tomllib.loads((Path(folder) / manifest).read_text(encoding="utf-8"))
        needs = needs + tex_needs.from_manifest(data, programs=False)
    return tex_needs._names(tex_needs._install_needs(needs), "tlmgr")


def run(folder: Path, verbose: bool = False, keep: bool = False) -> int:
    """Check, install, render and compile the package in `folder`; print the result; the exit status."""
    from . import manual_renders, project, tex_paths
    from .extension_sync import Extension

    tex_paths.extend_path()
    folder = Path(folder).resolve()
    found = _kind_of(folder)
    if found is None:
        _say(f"{folder} has no theme.toml or citation.toml")
        return EXIT_NOT_A_PACKAGE
    kind, module = found
    if shutil.which("latexmk") is None:
        _say("latexmk was not found (no TeX installation, or not on PATH)")
        return EXIT_TEX_MISSING
    work = Path(tempfile.mkdtemp(prefix="slidemage-package-selftest-"))
    saved = {k: os.environ.get(k) for k in ("APPDATA", "HOME", "XDG_CONFIG_HOME", project.LATEX_ENV_VAR)}
    os.environ.pop(project.LATEX_ENV_VAR, None)     # the framework under test is this SlideMage's own
    _isolate_config(work / "config")
    log = (lambda line: print("   ", line)) if verbose else (lambda line: None)
    failures = 0
    try:
        folder = _without_ignored(folder, work)
        try:
            manifest = _check(module, folder)
        except module.KIND.error as exc:
            _say(f"the {kind} package breaks a rule: {exc}")
            return EXIT_NOT_A_PACKAGE
        installed = _install(module, folder, manifest.id)
        _say(f"{kind} {manifest.id} {manifest.version}, needs_tex: "
             + (", ".join(n.package or n.file for n in manifest.tex_needs.tex) or "none"))
        ext = Extension(kind, manifest.id, manifest.name, manifest.version, installed, manifest.manual)
        what = "theme sample deck, every color mode" if kind == "theme" else "citation sample deck"
        _say(f"{what} ...")
        if manual_renders.render(ext, log=log):
            _say(f"{what} ok")
        else:
            failures += 1
            _say(f"{what} FAILED: {hint(manual_renders.failure_reason(ext), module.KIND.manifest_name)}")
        if manifest.manual is not None:
            _say(f"manual slides ({len(manifest.manual.slides)}) ...")
            passed, detail = _manual_slides(ext, work / "SelfTest", log)
            _say("manual slides " + ("ok" if passed else "FAILED: " + hint(detail, module.KIND.manifest_name)))
            failures += not passed
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if keep:
            _say(f"the work folder is kept at {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    _say("ok" if not failures else f"{failures} step(s) failed")
    return 1 if failures else 0


TLMGR_FLAG = "--tlmgr-packages"   # print the tlmgr names (tlmgr_packages) instead of running the self-test


def main(argv: list[str]) -> int:
    """python -m slidemage.package_selftest <folder> [-v] [--keep] | --tlmgr-packages <folder>"""
    args = [a for a in argv if not a.startswith("-")]
    folder = Path(args[0]) if args else Path.cwd()
    if TLMGR_FLAG in argv:
        print(" ".join(tlmgr_packages(folder)))
        return 0
    return run(folder, verbose="-v" in argv, keep="--keep" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
