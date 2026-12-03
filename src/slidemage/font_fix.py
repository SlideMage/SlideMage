# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fonts a compile asked for by name and LuaLaTeX did not find: which ones, and how to get them.

fontspec's \\setmainfont{TeX Gyre Termes} or \\newfontfamily\\X{Open Sans} asks luaotfload for a font by its name.
luaotfload looks the name up in its own font-name index, built from the TeX tree and the system's fonts. A compile
then stops with "The font "TeX Gyre Termes" cannot be found" for two different reasons (seen 2026-12-03 with the
Waseda deck):

- the font is installed, but the index was built before it came (MiKTeX installed the package later, or on demand):
  rebuilding the index (luaotfload-tool --update) is the whole fix;
- the font is not installed at all: for the free fonts TeX distributions carry (KNOWN), the TeX package to install
  is named here and installed through tex_needs; any other font (a commercial or system font) the user installs.

No Qt, standard library only. The luaotfload-tool runs take seconds to minutes: call them off the GUI thread.
"""
from __future__ import annotations

import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass

from . import tex_needs
from .processes import command_output
from .tex_needs import Needs, TexNeed

# fontspec's error, in a log (its continuation lines start with "(fontspec)") or in a -file-line-error line.
MISSING_FONT_RE = re.compile(r'The font "([^"\n]{1,100})"\s+cannot\s+be\s+found')
_CONTINUATION_RE = re.compile(r"\n\(fontspec\)\s+")

# Free fonts that TeX distributions carry: a font family's name (as fontspec is given it, compared without case;
# the longest matching start wins), one file of the package (for kpsewhich) and the package's names.
_GYRE = dict(package="tex-gyre", debian="tex-gyre", fedora="texlive-tex-gyre")
_GYRE_MATH = dict(package="tex-gyre-math", debian="texlive-fonts-extra", fedora="texlive-tex-gyre-math")
_EXTRA = "texlive-fonts-extra"
KNOWN: tuple[tuple[str, TexNeed], ...] = (
    *((f"tex gyre {name} math", TexNeed(file=f"texgyre{name}-math.otf", **_GYRE_MATH))
      for name in ("bonum", "dejavu", "pagella", "schola", "termes")),
    *((f"tex gyre {name}", TexNeed(file=f"texgyre{name}-regular.otf", **_GYRE))
      for name in ("adventor", "bonum", "chorus", "cursor", "heros", "pagella", "schola", "termes")),
    ("latin modern", TexNeed(file="lmroman10-regular.otf", package="lm", debian="lmodern", fedora="texlive-lm")),
    ("open sans", TexNeed(file="OpenSans-Regular.ttf", package="opensans", debian=_EXTRA,
                          fedora="texlive-opensans")),
    ("carlito", TexNeed(file="Carlito-Regular.ttf", package="carlito", debian=_EXTRA, fedora="texlive-carlito")),
    ("fira", TexNeed(file="FiraSans-Regular.otf", package="fira", debian=_EXTRA, fedora="texlive-fira")),
    ("libertinus", TexNeed(file="LibertinusSerif-Regular.otf", package="libertinus-fonts", debian=_EXTRA,
                           fedora="texlive-libertinus-fonts")),
    ("source sans pro", TexNeed(file="SourceSansPro-Regular.otf", package="sourcesanspro", debian=_EXTRA,
                                fedora="texlive-sourcesanspro")),
    ("noto", TexNeed(file="NotoSans-Regular.ttf", package="noto", debian=_EXTRA, fedora="texlive-noto")),
    ("roboto", TexNeed(file="Roboto-Regular.otf", package="roboto", debian=_EXTRA, fedora="texlive-roboto")),
    ("lato", TexNeed(file="Lato-Regular.ttf", package="lato", debian=_EXTRA, fedora="texlive-lato")),
)

TOOL = "luaotfload-tool"
INDEX_TIMEOUT_S = 900        # a first index of a large font folder takes minutes


def missing_fonts(text: str) -> list[str]:
    """The font names fontspec could not find in a compile's log or error message, each once, in order."""
    joined = _CONTINUATION_RE.sub(" ", text or "")
    return list(dict.fromkeys(name.strip() for name in MISSING_FONT_RE.findall(joined) if name.strip()))


def package_for(name: str) -> TexNeed | None:
    """The TeX package that brings the font `name`, when it is one of KNOWN."""
    folded = " ".join(name.casefold().split())
    matches = [(start, need) for start, need in KNOWN if folded == start or folded.startswith(start + " ")]
    return max(matches, key=lambda match: len(match[0]))[1] if matches else None


def tool_found() -> bool:
    return shutil.which(TOOL) is not None


def listed(name: str) -> bool:
    """Whether luaotfload's index has the font `name` (it prints 'Font "..." found!'; it exits 0 either way)."""
    output = command_output([TOOL, f"--find={name}"], timeout=INDEX_TIMEOUT_S, any_exit_code=True) or ""
    return f'"{name}" found!' in output


def refresh_index() -> bool:
    """Rebuild luaotfload's font-name index with the fonts installed since it was made."""
    return command_output([TOOL, "--update"], timeout=INDEX_TIMEOUT_S) is not None


@dataclass(frozen=True)
class FontReport:
    """After refreshing the index: the fonts that are found now, those a TeX package brings (with that package
    as needs), and those SlideMage cannot get (the user installs them)."""
    found: tuple[str, ...] = ()
    installable: tuple[str, ...] = ()
    needs: Needs = tex_needs.NO_NEEDS
    unknown: tuple[str, ...] = ()
    no_tool: bool = False


def diagnose(names: Iterable[str], *, refresh: bool = True) -> FontReport:
    """Refresh the index, then sort `names` into found, installable and unknown (a worker's job)."""
    names = list(dict.fromkeys(names))
    if not tool_found():
        return FontReport(unknown=tuple(names), no_tool=True)
    if refresh:
        refresh_index()
    found, unknown, candidates = [], [], []
    for name in names:
        if listed(name):
            found.append(name)
        elif (need := package_for(name)) is not None:
            candidates.append((name, need))
        else:
            unknown.append(name)
    # A package that is installed already and still leaves the name unlisted won't help again (a misspelt style,
    # say "TeX Gyre Termes Light"): the user sorts that out.
    present = tex_needs.find_files(need.file for _name, need in candidates)
    installable = [(name, need) for name, need in candidates if need.file not in present]
    unknown += [name for name, need in candidates if need.file in present]
    return FontReport(tuple(found), tuple(name for name, _need in installable),
                      Needs(tuple(dict.fromkeys(need for _name, need in installable))), tuple(unknown))
