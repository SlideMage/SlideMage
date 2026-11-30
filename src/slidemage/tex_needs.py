# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""TeX files and programs that SlideMage, a plugin, a theme or a citation format needs: read, check, install.

A package declares its needs with two optional top-level keys in its manifest (plugin.toml, theme.toml,
citation.toml; themes and citation formats take needs_tex only, since nothing they contain can call a program):

    needs_tex = [{file = "biblatex-chicago.sty", package = "biblatex-chicago"}]
    needs_programs = ["pandoc"]

`file` is one file of the TeX package, found with kpsewhich on every distribution; `package` is its CTAN name, which
MiKTeX and TeX Live's tlmgr use. Optional, where a name differs: `miktex`, `texlive` (tlmgr), `debian` (apt) and
`fedora` (dnf; without it, dnf finds the file itself through `tex(<file>)`). SlideMage's own needs use the same
entries (assets/tex-requirements.toml, which the installers read too). Versions are out of scope: kpsewhich proves
that a file exists, not which version it is.

Checking runs kpsewhich once for all files and caches the answer until an install, so call it off the GUI thread
the first time. Installing, after the user said yes: MiKTeX through `miktex packages require`, TeX Live through
`tlmgr install` when its tree is writable; otherwise (a distribution's TeX Live, a root-owned /usr/local/texlive)
SlideMage shows the command to run. Programs are only named. Package names come from manifests, so only names
matching PACKAGE_RE reach the package manager, as separate arguments: no commands, URLs or sudo from a manifest.

No Qt, standard library only.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from .processes import command_output, no_console_kwargs

OWN_LIST = Path(__file__).resolve().parent / "assets" / "tex-requirements.toml"

# A TeX file's name: no folder, an extension (kpsewhich finds .sty, .cls, .tex, .lua, .otf, .tfm, ... by name).
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,99}\.[A-Za-z0-9]{1,10}$")
# A package name for MiKTeX, tlmgr, apt or dnf: what CTAN and the distributions use, and safe as one argument.
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9.+_-]{0,79}$")
PROGRAM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
MAX_ENTRIES = 64
NAME_KEYS = ("package", "miktex", "texlive", "debian", "fedora")

# The manifest keys every kind of package knows at its top level: a [table] header above one of them would swallow
# it, and the manifest would lose it in every SlideMage version (see swallowed_key).
TEX_KEY = "needs_tex"
PROGRAMS_KEY = "needs_programs"


class NeedsError(ValueError):
    """needs_tex or needs_programs breaks a rule; the message says which, for the manifest's author."""


@dataclass(frozen=True)
class TexNeed:
    file: str
    package: str
    miktex: str = ""
    texlive: str = ""
    debian: str = ""
    fedora: str = ""
    optional: bool = False

    def name_for(self, manager: str) -> str:
        """The package's name for `manager` (miktex, tlmgr, apt, dnf); "" when the entry names none for apt."""
        if manager == "miktex":
            return self.miktex or self.package
        if manager == "tlmgr":
            return self.texlive or self.package
        if manager == "apt":
            return self.debian
        if manager == "dnf":
            return self.fedora
        return self.package


@dataclass(frozen=True)
class ProgramNeed:
    """A program found on PATH. SlideMage's own (latexmk, biber, ...) name the TeX package that brings them; a
    package's needs_programs name only the program, which SlideMage never installs."""
    name: str
    package: str = ""
    miktex: str = ""
    debian: str = ""
    fedora: str = ""

    def as_tex(self) -> TexNeed | None:
        """The program as a TeX package to install, when it comes with one."""
        if not self.package:
            return None
        return TexNeed(file=self.name, package=self.package, miktex=self.miktex, debian=self.debian,
                       fedora=self.fedora)


@dataclass(frozen=True)
class Needs:
    tex: tuple[TexNeed, ...] = ()
    programs: tuple[ProgramNeed, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.tex or self.programs)

    def __add__(self, other: "Needs") -> "Needs":
        tex = {need.file: need for need in (*self.tex, *other.tex)}
        programs = {need.name: need for need in (*self.programs, *other.programs)}
        return Needs(tuple(tex.values()), tuple(programs.values()))


NO_NEEDS = Needs()


# -- reading

def _tex_entry(item: object, where: str) -> TexNeed:
    if not isinstance(item, dict):
        raise NeedsError(f'{where}: each entry is a table like {{file = "x.sty", package = "x"}}')
    file = item.get("file")
    if not isinstance(file, str) or not FILE_RE.match(file):
        raise NeedsError(f"{where}: file must be one TeX file's name, such as biblatex-chicago.sty")
    names = {}
    for key in NAME_KEYS:
        value = item.get(key, "")
        if not isinstance(value, str) or (value and not PACKAGE_RE.match(value)):
            raise NeedsError(f"{where} ({file}): {key} must be a package name: lowercase letters, digits, . + _ -")
        names[key] = value
    if not names["package"]:
        raise NeedsError(f"{where} ({file}): package (the CTAN name) is missing")
    optional = item.get("optional", False)
    if not isinstance(optional, bool):
        raise NeedsError(f"{where} ({file}): optional must be true or false")
    # Other keys are ignored: a later SlideMage may add some, and an older one should still read the entry.
    return TexNeed(file=file, optional=optional, **names)


def parse_tex(value: object, key: str = TEX_KEY) -> tuple[TexNeed, ...]:
    if not isinstance(value, list):
        raise NeedsError(f'{key} must be a list: {key} = [{{file = "x.sty", package = "x"}}]')
    if len(value) > MAX_ENTRIES:
        raise NeedsError(f"{key} has more than {MAX_ENTRIES} entries")
    return tuple(_tex_entry(item, key) for item in value)


def parse_programs(value: object, key: str = PROGRAMS_KEY) -> tuple[ProgramNeed, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and PROGRAM_RE.match(v) for v in value):
        raise NeedsError(f'{key} must be a list of program names, such as {key} = ["pandoc"]')
    if len(value) > MAX_ENTRIES:
        raise NeedsError(f"{key} has more than {MAX_ENTRIES} entries")
    return tuple(ProgramNeed(name) for name in value)


def from_manifest(data: dict, programs: bool = True) -> Needs:
    """The needs a decoded manifest declares. `programs` False (themes, citation formats) refuses needs_programs.
    Raises NeedsError."""
    if not programs and PROGRAMS_KEY in data:
        raise NeedsError(f"{PROGRAMS_KEY} belongs to plugin.toml: TeX code cannot start a program")
    tex = parse_tex(data[TEX_KEY]) if TEX_KEY in data else ()
    found = parse_programs(data[PROGRAMS_KEY]) if PROGRAMS_KEY in data else ()
    return Needs(tex, found)


_HEADER_RE = re.compile(r"^[ \t]*\[\[?[ \t]*([A-Za-z0-9_-]+)[^\]\n]*\]\]?[ \t]*(?:#.*)?$", re.MULTILINE)


def swallowed_key(data: dict, top_keys: Iterable[str], text: str) -> str:
    """A sentence when one of `top_keys` sits inside a [table] (or [[table]]) header's table instead of at the top
    level, "" otherwise. TOML puts every key written below such a header into that table, so a manifest with
    `requires_slidemage` below one has lost it. Only tables made by a header in `text` count: an inline entry such as
    {file = "x.sty", package = "x", version = "2"} may use any key."""
    top = set(top_keys)
    for name in dict.fromkeys(_HEADER_RE.findall(text)):
        value = data.get(name)
        for table in (value if isinstance(value, list) else [value]):
            inside = sorted(top & set(table)) if isinstance(table, dict) else []
            if inside:
                return (f"{inside[0]} sits inside [{name}]: TOML puts every key below a [table] header into that "
                        f"table, so write top-level keys above it, or the inline form {name} = [{{...}}]")
    return ""


def read_manifest_needs(data: dict, top_keys: Iterable[str], text: str, programs: bool = True) -> Needs:
    """from_manifest(), after checking that no top-level key of the manifest (`text`, decoded as `data`) sits
    inside a table. Raises NeedsError."""
    problem = swallowed_key(data, {*top_keys, TEX_KEY, PROGRAMS_KEY}, text)
    if problem:
        raise NeedsError(problem)
    return from_manifest(data, programs)


_own: Needs | None = None


def own_needs() -> Needs:
    """SlideMage's own needs (assets/tex-requirements.toml): the framework's TeX files and the programs."""
    global _own
    if _own is None:
        data = tomllib.loads(OWN_LIST.read_text(encoding="utf-8"))
        tex = parse_tex(data.get("tex", []), "tex")
        programs = []
        for item in data.get("programs", []):
            names = {key: item.get(key, "") for key in ("package", "miktex", "debian", "fedora")}
            programs.append(ProgramNeed(item["name"], **names))
        _own = Needs(tex, tuple(programs))
    return _own


# -- checking

_lock = threading.Lock()
_found_files: dict[str, bool] = {}
_kpsewhich_ok: bool | None = None
_kpsewhich_version = ""
# MiKTeX's kpsewhich installs a missing package by itself when automatic package installation is on (seen
# 2026-11-30: the check downloaded nicematrix without asking). This MiKTeX option keeps the lookup a lookup.
MIKTEX_NO_INSTALL = "--miktex-disable-installer"


def forget() -> None:
    """Drop the cached kpsewhich answers: after an install, or when the user asks to check again."""
    global _kpsewhich_ok, _kpsewhich_version
    with _lock:
        _found_files.clear()
        _kpsewhich_ok = None
        _kpsewhich_version = ""


def tex_found() -> bool:
    """Whether a TeX distribution is there at all (kpsewhich runs)."""
    global _kpsewhich_ok, _kpsewhich_version
    with _lock:
        if _kpsewhich_ok is None:
            version = command_output(["kpsewhich", "--version"], timeout=20) \
                if shutil.which("kpsewhich") is not None else None
            _kpsewhich_ok = version is not None
            _kpsewhich_version = version or ""
        return _kpsewhich_ok


def _is_miktex() -> bool:
    return tex_found() and "miktex" in _kpsewhich_version.lower()


def find_files(files: Iterable[str]) -> set[str]:
    """The `files` kpsewhich finds, in one call for all those not asked before. kpsewhich prints the path of each
    file it finds and exits 1 as soon as one is missing, so the answer is matched by file name. Never installs:
    on MiKTeX the lookup runs with MIKTEX_NO_INSTALL."""
    wanted = list(dict.fromkeys(f for f in files if FILE_RE.match(f)))
    with _lock:
        unknown = [f for f in wanted if f not in _found_files]
    if unknown and tex_found():
        options = [MIKTEX_NO_INSTALL] if _is_miktex() else []
        output = command_output(["kpsewhich", *options, *unknown], timeout=60, any_exit_code=True) or ""
        found = {_fold(Path(line.strip()).name) for line in output.splitlines() if line.strip()}
        with _lock:
            for file in unknown:
                _found_files[file] = _fold(file) in found
    with _lock:
        return {f for f in wanted if _found_files.get(f)}


def _fold(name: str) -> str:
    return name.casefold() if sys.platform == "win32" else name


def missing(needs: Needs) -> Needs:
    """The part of `needs` this computer lacks: files kpsewhich does not find, programs not on PATH. Optional
    entries never count as missing (SlideMage's sansmathaccent: Debian has it only in the 1 GB fonts-extra, and
    beamer works without it), so they never cause a question."""
    tex = tuple(need for need in needs.tex if not need.optional)
    if not (tex or needs.programs):
        return NO_NEEDS
    found = find_files(need.file for need in tex)
    return Needs(tuple(need for need in tex if need.file not in found),
                 tuple(need for need in needs.programs if shutil.which(need.name) is None))


def describe(needs: Needs) -> str:
    """"TeX packages biblatex-chicago, fontawesome5; programs pandoc" for a row note or a question."""
    parts = []
    packages = list(dict.fromkeys(need.package for need in needs.tex))
    if packages:
        parts.append(("TeX package " if len(packages) == 1 else "TeX packages ") + ", ".join(packages))
    if needs.programs:
        names = [need.name for need in needs.programs]
        parts.append(("program " if len(names) == 1 else "programs ") + ", ".join(names))
    return "; ".join(parts)


# -- installing

@dataclass(frozen=True)
class Manager:
    """How missing TeX packages get onto this computer. `argv` set: SlideMage can run it (after asking); otherwise
    `command` is the text the user runs (a distribution's TeX Live, a tree only root can write), or empty when there
    is no TeX at all."""
    kind: str                       # miktex, tlmgr, apt, dnf, none
    argv: tuple[str, ...] = ()
    command: str = ""
    note: str = ""

    @property
    def can_install(self) -> bool:
        return bool(self.argv)


def _tex_root() -> Path | None:
    value = (command_output(["kpsewhich", "--var-value=SELFAUTOPARENT"], timeout=20) or "").strip()
    return Path(value) if value else None



def _install_needs(needs: Needs) -> list[TexNeed]:
    """The TeX packages to install: the files, then the programs that come with one."""
    tex = list(needs.tex)
    tex += [t for t in (p.as_tex() for p in needs.programs) if t is not None]
    return tex


def _names(tex: list[TexNeed], manager: str) -> list[str]:
    names = [need.name_for(manager) for need in tex]
    return [n for n in dict.fromkeys(names) if n and PACKAGE_RE.match(n)]


def manager_for(needs: Needs) -> Manager:
    """The way to install `needs` (see Manager). Runs a few quick commands: call it off the GUI thread."""
    tex = _install_needs(needs)
    if not tex_found():
        return Manager("none", note="No TeX distribution was found. Install MiKTeX (Windows) or TeX Live, then start "
                                    "SlideMage again.")
    if _is_miktex():
        miktex = shutil.which("miktex")
        if miktex:
            return Manager("miktex", argv=(miktex, "packages", "require", *_names(tex, "miktex")))
        return Manager("miktex", command="miktex packages require " + " ".join(_names(tex, "miktex")),
                       note="MiKTeX's miktex program was not found.")
    tlmgr = shutil.which("tlmgr")
    root = _tex_root()
    upstream = root is not None and (root / "tlpkg" / "texlive.tlpdb").is_file()
    if tlmgr and upstream:
        names = _names(tex, "tlmgr")
        if os.access(root / "tlpkg", os.W_OK) and os.access(root / "texmf-dist", os.W_OK):
            return Manager("tlmgr", argv=(tlmgr, "install", *names))
        return Manager("tlmgr", command="sudo tlmgr install " + " ".join(names),
                       note=f"Only an administrator can change the TeX Live installation in {root}.")
    if shutil.which("dnf"):
        words = [need.fedora or f"tex({need.file})" for need in tex]
        return Manager("dnf", command="sudo dnf install " + " ".join(shlex.quote(w) for w in dict.fromkeys(words)))
    if shutil.which("apt-get"):
        named = _names(tex, "apt")
        unnamed = [need.file for need in tex if not need.debian]
        command = "sudo apt install " + " ".join(named) if named else ""
        note = ("apt-file search " + " ".join(unnamed) + " names the Debian packages of " + ", ".join(unnamed) + "."
                if unnamed else "")
        return Manager("apt", command=command, note=note)
    names = _names(tex, "tlmgr")
    return Manager("none", command="tlmgr install " + " ".join(names) if names else "",
                   note="Install these packages with your TeX distribution's package manager.")


# What MiKTeX (curl) and tlmgr print when a download server does not answer or cannot be reached.
_DOWNLOAD_FAILED_RE = re.compile(
    r"Timeout was reached|code=\"(?:6|7|28|35|56)\"|Could not resolve host|Couldn't connect to server|"
    r"connection timed out|could not download|unable to download|Operation timed out", re.IGNORECASE)


def download_failed(output: str) -> bool:
    """Whether a failed install's output says the download server did not answer (worth trying again)."""
    return bool(_DOWNLOAD_FAILED_RE.search(output))


def install(manager: Manager, on_line: Callable[[str], None] | None = None,
            cancelled: Callable[[], bool] | None = None, timeout: float = 3600) -> tuple[bool, str]:
    """Run manager.argv; (succeeded, its last lines). `on_line` gets each line of output as it comes; `cancelled`
    is asked between lines and stops the process when it answers True. Clears the cache in any case."""
    if not manager.can_install:
        return False, "SlideMage cannot install these packages itself."
    # The names were checked when the manifest was read; check again, as this is where they reach a program.
    if not all(PACKAGE_RE.match(arg) for arg in manager.argv[3 if manager.kind == "miktex" else 2:]):
        return False, "A package name is not allowed."
    tail: list[str] = []
    try:
        process = subprocess.Popen(list(manager.argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, errors="replace", **no_console_kwargs())
    except OSError as e:
        forget()
        return False, str(e)
    timer = threading.Timer(timeout, process.kill)
    timer.start()
    try:
        assert process.stdout is not None
        for line in process.stdout:
            line = line.rstrip()
            tail = (tail + [line])[-20:]
            if on_line is not None and line:
                on_line(line)
            if cancelled is not None and cancelled():
                process.kill()
                break
        code = process.wait()
    finally:
        timer.cancel()
        forget()
    if cancelled is not None and cancelled():
        return False, "Cancelled."
    return code == 0, "\n".join(tail)
