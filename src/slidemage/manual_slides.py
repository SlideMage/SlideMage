# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Manual slides that plugins, themes and citation formats bring (docs/plans/extension-manual-slides.md; user request
2026-12-06: "Develop a way in which plugins can add slides to the manual deck").

The package side. A package may carry a ``manual/`` folder and name its slides in its manifest:

    manual_block = "3b"                                   # the extension's id block (slide_ids.block_reason)
    manual_slides = ["3ba-EN-Ollama-Local-AI-Models", ...]  # deck order; file stems without "-current.tex"

    manual/slides/<id>-<LANG>-<slug>-current.tex          one per listed slide; language partners (same id) allowed
    manual/snippets/<id>-<n>.tex                          code panels (\SMCodeFile)
    manual/media/<file>                                   pictures; copied to media/extensions/<kind>-<key>/<file>
    manual/media/alt-text.json                            optional image descriptions

Both keys or neither. Free of Qt; the project side (copying into a project's manual) is extension_sync.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Optional

from . import slide_ids

MANUAL_DIR = "manual"
KEYS = ("manual_block", "manual_slides")
SUBDIRS = ("slides", "snippets", "media")
MEDIA_SUFFIXES = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".svg"})
ALT_TEXT = "alt-text.json"
CURRENT_SUFFIX = "-current.tex"
MAX_SLIDES = len(slide_ids.ID_ALPHABET)          # one block holds 32 ids
# An id-slug: the id, a hyphen, then letters, digits and single hyphens (the language segment included).
_ID_SLUG_RE = re.compile(r"^([0-9a-z]{3})-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
_SNIPPET_RE = re.compile(r"^([0-9a-z]{3})-[0-9]+\.tex$")


class ManualError(ValueError):
    """The manual keys or the manual/ folder break a rule; the message says which, for the user."""


@dataclass(frozen=True)
class ManualSpec:
    block: str
    slides: tuple[str, ...]         # id-slugs, in deck order

    @property
    def ids(self) -> frozenset[str]:
        return frozenset(s.split("-", 1)[0] for s in self.slides)


def read_spec(data: dict) -> Optional[ManualSpec]:
    """The checked manual keys of a parsed manifest, or None when it has neither. Raises ManualError."""
    block, slides = data.get("manual_block"), data.get("manual_slides")
    if block is None and slides is None:
        return None
    if block is None or slides is None:
        raise ManualError("manual_block and manual_slides go together: give both or neither")
    if not isinstance(block, str) or (reason := slide_ids.block_reason(block)):
        raise ManualError(f"manual_block: {reason or 'must be text'}")
    if not isinstance(slides, list) or not slides or not all(isinstance(s, str) for s in slides):
        raise ManualError("manual_slides must be a list of slide names, such as [\"3ba-EN-What-It-Does\"]")
    if len(slides) > MAX_SLIDES:
        raise ManualError(f"manual_slides: at most {MAX_SLIDES} slides (one id block)")
    seen: set[str] = set()
    for name in slides:
        match = _ID_SLUG_RE.match(name)
        if not match or name.endswith(".tex"):
            raise ManualError(f"manual_slides: {name!r} is not a slide name (<id>-<LANG>-<Title>, without "
                              f"{CURRENT_SUFFIX})")
        if reason := slide_ids.extension_id_reason(match.group(1), block):
            raise ManualError(f"manual_slides: {name!r}: the id {reason}")
        if match.group(1) in seen:
            raise ManualError(f"manual_slides: the id {match.group(1)} is listed twice")
        seen.add(match.group(1))
    return ManualSpec(block, tuple(slides))


def check_names(names: list[str], spec: Optional[ManualSpec]) -> None:
    """The package's file names under manual/ (POSIX, relative to the package's top, folders ending in /) follow the
    rules above, and every listed slide is there. Names outside manual/ are the package kind's business. Raises
    ManualError."""
    mine = [n for n in names if n.split("/", 1)[0] == MANUAL_DIR]
    files = {n for n in mine if not n.endswith("/")}
    if spec is None:
        if files:
            raise ManualError(f"The package has a {MANUAL_DIR}/ folder but its manifest names no manual_slides.")
        return
    for name in mine:
        path = PurePosixPath(name.rstrip("/"))
        if len(path.parts) < 2:
            continue
        sub = path.parts[1]
        if sub not in SUBDIRS:
            raise ManualError(f"{MANUAL_DIR}/ may hold only {', '.join(SUBDIRS)}/, not {sub}/.")
        if name.endswith("/"):
            if sub != "media" and len(path.parts) > 2:
                raise ManualError(f"{MANUAL_DIR}/{sub}/ has no subfolders: {name!r}.")
            continue
        leaf = path.name
        if sub == "slides":
            if len(path.parts) != 3 or not leaf.endswith(CURRENT_SUFFIX):
                raise ManualError(f"{name!r}: a manual slide is {MANUAL_DIR}/slides/<id>-<LANG>-<Title>{CURRENT_SUFFIX}"
                                  " (no frozen versions in a package).")
            if leaf.split("-", 1)[0] not in spec.ids:
                raise ManualError(f"{name!r}: its id is not one of manual_slides' ids.")
        elif sub == "snippets":
            match = _SNIPPET_RE.match(leaf)
            if len(path.parts) != 3 or not match or match.group(1) not in spec.ids:
                raise ManualError(f"{name!r}: a code panel is {MANUAL_DIR}/snippets/<id>-<n>.tex with the id of a "
                                  "listed slide.")
        elif not (path.suffix.lower() in MEDIA_SUFFIXES or (len(path.parts) == 3 and leaf == ALT_TEXT)):
            raise ManualError(f"{name!r}: {MANUAL_DIR}/media/ holds pictures ({', '.join(sorted(MEDIA_SUFFIXES))}) "
                              f"and {ALT_TEXT}.")
        elif len(path.parts) == 3 and _is_generated(leaf):
            raise ManualError(f"{name!r}: SlideMage writes this name itself (the rendered samples of "
                              "\\SMThemeFrames, \\SMThemeColors and \\SMCitationSample); give the picture another name.")
    for slide in spec.slides:
        if f"{MANUAL_DIR}/slides/{slide}{CURRENT_SUFFIX}" not in files:
            raise ManualError(f"manual_slides names {slide}, but {MANUAL_DIR}/slides/{slide}{CURRENT_SUFFIX} is "
                              "not in the package.")


def _is_generated(name: str) -> bool:
    from .manual_renders import is_generated_name      # here: manual_renders imports the package side's users
    return is_generated_name(name)


def folder_names(folder: Path) -> list[str]:
    """The manual/ names of an unpacked package folder, as check_names() takes them."""
    root = folder / MANUAL_DIR
    if not root.is_dir():
        return []
    names = [f"{MANUAL_DIR}/"]
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        names.append(rel + "/" if path.is_dir() else rel)
    return names


def project_path(rel: str, owner: str) -> Optional[str]:
    """Where the package file `rel` (manual/...) goes in a project, or None for a file that is not copied:
    slides/ and snippets/ as they are, media/ under media/extensions/<owner>/ (owner: "<kind>-<key>"), except the
    image descriptions, which are merged instead."""
    parts = PurePosixPath(rel).parts
    if len(parts) < 3 or parts[0] != MANUAL_DIR:
        return None
    if parts[1] in ("slides", "snippets"):
        return "/".join(parts[1:])
    if parts[1] == "media" and not (len(parts) == 3 and parts[2] == ALT_TEXT):
        return "/".join(("media", "extensions", owner, *parts[2:]))
    return None


# -- --scaffold-manual: first slides to start from (plan 4.4 and 6.4) -------------------------------------------------

_HEAD = "%% Included in decks: slidemage-manual\n%%\n\\setSlideVersion{1-0-0}\n"
_SCAFFOLDS: dict[str, list[tuple[str, str]]] = {
    "plugin": [("{Slug}", r"""\begin{{standardframe}}{{{Name}}}
	\small
	% Replace the bracketed text. Keep to one slide per topic; add slides with the next ids of the block.
	[One sentence: what the plugin does for the user.]\par\medskip
	\begin{{columns}}[T,onlytextwidth]
		\begin{{column}}{{0.48\linewidth}}
			\textbf{{What it adds}}
			\begin{{itemize}}
				\item [A command, a panel, a menu entry: where it is]
				\item [What it does with the user's slides]
			\end{{itemize}}
		\end{{column}}
		\begin{{column}}{{0.48\linewidth}}
			\textbf{{Setting it up}}
			\begin{{itemize}}
				\item [Its settings (\emph{{Settings}} $\rightarrow$ \emph{{...}}), an account or a program it needs]
			\end{{itemize}}
			\textbf{{Using it}}
			\begin{{itemize}}
				\item [The usual steps, in order]
			\end{{itemize}}
		\end{{column}}
	\end{{columns}}
\end{{standardframe}}
""")],
    "theme": [("Theme-{Slug}", r"""\begin{{standardframe}}{{Theme: {Name}}}
	\small
	% Replace the bracketed sentence. The pictures are rendered by SlideMage on each computer (\SMThemeFrames).
	[Whom the theme is for.] Choose it in the deck settings (Template \texttt{{{key}}}) or with
	\texttt{{\textbackslash input\{{SlideMage\_template\_{key_tex}\}}}}.\par\medskip
	\SMThemeFrames{{{key}}}[1,2,3]
\end{{standardframe}}
"""), ("{Slug}-More-Frames", r"""\begin{{standardframe}}{{{Name}: more frames}}
	\SMThemeFrames{{{key}}}[4,5,6,7]
\end{{standardframe}}
"""), ("{Slug}-Colors", r"""\begin{{standardframe}}{{{Name}: colors}}
	% The role colors (text, canvas, cards, lines, links), then the palette; \textcolor{{<name>}}{{...}} uses one.
	\SMThemeColors{{{key}}}
\end{{standardframe}}
""")],
    "citation": [("Citation-Format-{Slug}", r"""\begin{{standardframe}}{{Citation format: {Name}}}
	\small
	% Replace the bracketed sentence. The picture is rendered by SlideMage on each computer (\SMCitationSample).
	[Where the format is used.] Choose it with \texttt{{\textbackslash renewcommand\{{\textbackslash
	SMCitationFormat\}}\{{{key_tex}\}}}} in the deck or the template.\par\smallskip
	\SMCitationSample{{{key}}}[1]
\end{{standardframe}}
"""), ("{Slug}-Reference-List", r"""\begin{{standardframe}}{{{Name}: the reference list}}
	\SMCitationSample{{{key}}}[2]
\end{{standardframe}}
""")],
}


def _slug(name: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name)
    return "-".join(w[:1].upper() + w[1:] for w in words) or "Extension"


def scaffold(folder: Path, kind: str, key: str, name: str, block: str) -> tuple[list[Path], str]:
    """Write first manual slides for a package of `kind` (plugin, theme, citation) into folder/manual/slides/, with
    ids of `block`; never over an existing file. Returns the files written and the manifest lines to add."""
    from .manual_renders import tex_text

    if reason := slide_ids.block_reason(block):
        raise ManualError(f"--scaffold-manual: {reason}")
    slides_dir = folder / MANUAL_DIR / "slides"
    values = {"Name": tex_text(name), "Slug": _slug(name), "key": key, "key_tex": tex_text(key)}
    written, stems = [], []
    for index, (stem, body) in enumerate(_SCAFFOLDS[kind]):
        slide_id = block + slide_ids.ID_ALPHABET[index]
        id_slug = f"{slide_id}-EN-{stem.format(**values)}"
        stems.append(id_slug)
        path = slides_dir / f"{id_slug}{CURRENT_SUFFIX}"
        if path.exists() or any(slides_dir.glob(f"{slide_id}-*")):
            continue
        slides_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(_HEAD + body.format(**values), encoding="utf-8")
        written.append(path)
    listed = ",\n".join(f'                 "{s}"' for s in stems).lstrip()
    return written, f'manual_block = "{block}"\nmanual_slides = [{listed}]\n'


RELEASE_NEEDS_MANUAL = ("A release needs manual slides (decision of 2026-12-06): give {manifest} manual_block and "
                        "manual_slides and put the slides into manual/slides/ (docs/PLUGIN_GUIDE.md, \"Manual slides\"). "
                        "Make a first one with --scaffold-manual <block>.")


def release_problem(spec: Optional[ManualSpec], manifest_name: str) -> Optional[str]:
    """Why a package cannot be released: every new release of a plugin, theme or citation format brings manual
    slides (user 2026-12-06: "From the next version each ships"). Releases already published stay valid; SlideMage's
    own export of a personal theme does not need them."""
    return RELEASE_NEEDS_MANUAL.format(manifest=manifest_name) if spec is None else None
