# SPDX-FileCopyrightText: 2026 Stefan Palan
# SPDX-License-Identifier: GPL-3.0-or-later
"""SlideMage's projects are written in American English (user, 2026-12-06). This finds British spellings in the
repository's tracked text files, inside identifiers too (CentreColumn, centre_tabs, \\SMColour), and can rewrite them.

    python tools/check_american_english.py          # report; exit status 1 when anything is found
    python tools/check_american_english.py --fix    # rewrite in place (then review the diff: contracts need care)

What may stay British is listed in `.american-english-allow` at the repository's root, one entry per line:
  path/glob           a whole file (third-party text, a British test dictionary)
  path/glob:word      one word in the files matching the glob (a stable id in users' files, a quoted name)
  :word               one word anywhere
A word is a run of letters: "colour-roles-in-slides" is allowed by "colour". A word in double quotes in the
allow file ("colour") is allowed only where the text quotes it, between double quotes or backticks: a changelog
that says the template "greyscale" is now "grayscale". A single line can carry the marker
"american-english: allow" (in a comment, with its reason) instead: a deprecated alias such as SUMMARISE = SUMMARIZE.
Lines starting with # are comments;
give every entry its reason in a comment above it. The same file is kept in every SlideMage repository; the master
copy is D:\\Dropbox\\repos\\_claude-user\\american_english\\ (see its README).
"""
from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path

# -- British spelling -> American, each stem with its usual endings ------------------------------------------------

_OUR = ("arbour behaviour clamour colour demeanour endeavour favour flavour harbour honour humour labour "
        "misbehaviour neighbour odour parlour rancour rigour rumour savour splendour succour tumour valour vapour "
        "vigour").split()
_OUR_ENDINGS = ("", "s", "ed", "ing", "ings", "ful", "fully", "less", "able", "ably", "ite", "ites", "er", "ers",
                "hood", "hoods", "ise", "ised", "ises", "ising", "isation", "y", "ly")
_RE = ("calibre centre fibre litre lustre manoeuvre meagre metre centimetre kilometre millimetre micrometre "
       "nanometre sabre sceptre sombre spectre theatre").split()
_ISE = ("agonis alphabetis amortis anonymis apologis authoris brutalis capitalis carbonis categoris centralis "
        "characteris civilis colonis commercialis computeris containeris criticis crystallis customis decentralis "
        "deserialis destabilis digitalis digitis dramatis economis emphasis energis equalis externalis familiaris "
        "fantasis fertilis finalis formalis fossilis generalis globalis harmonis hospitalis humanis hybridis "
        "hypnotis idealis immunis individualis industrialis initialis institutionalis internalis "
        "internationalis italicis itemis jeopardis legalis legitimis liberalis localis magnetis marginalis "
        "maximis mechanis memorialis memoris minimis mobilis modernis monetis monopolis moralis nationalis "
        "naturalis neutralis normalis optimis organis ostracis oxidis parameteris parenthesis particularis "
        "patronis penalis personalis polaris polymeris popularis prioritis privatis publicis pulveris quantis "
        "randomis rasteris rationalis realis recognis regularis reorganis revolutionis sanitis satiris "
        "scrutinis secularis sensitis serialis signalis socialis specialis stabilis standardis sterilis "
        "subsidis summaris symbolis sympathis synchronis synthesis systematis temporis theoris tokenis totalis "
        "traumatis trivialis unionis urbanis utilis vandalis vaporis verbalis victimis virtualis visualis "
        "vocalis").split()
_ISE_ENDINGS = ("e", "ed", "es", "ing", "er", "ers", "ation", "ations", "able")
_LL = ("barrel bevel cancel channel chisel counsel dial duel enamel equal fuel funnel gravel grovel jewel label "
       "level libel marshal marvel model panel parcel pedal pencil quarrel revel rival shovel shrivel signal "
       "snorkel swivel total towel travel tunnel unravel").split()
_WORDS = {
    "acknowledgement": "acknowledgment", "acknowledgements": "acknowledgments", "ageing": "aging",
    "aluminium": "aluminum", "analyse": "analyze", "analysed": "analyzed", "analyser": "analyzer",
    "analysers": "analyzers", "analysing": "analyzing", "analogue": "analog", "analogues": "analogs",
    "artefact": "artifact", "artefacts": "artifacts", "catalogue": "catalog", "catalogues": "catalogs",
    "catalogued": "cataloged", "cataloguing": "cataloging", "catalyse": "catalyze", "catalysed": "catalyzed",
    "centring": "centering", "cheque": "check", "cheques": "checks", "defence": "defense", "defences": "defenses",
    "enrolment": "enrollment", "enrolments": "enrollments", "fulfil": "fulfill", "fulfils": "fulfills",
    "fulfilment": "fulfillment", "grey": "gray", "greys": "grays", "greyed": "grayed", "greying": "graying",
    "greyish": "grayish", "greyscale": "grayscale", "greyness": "grayness", "instalment": "installment",
    "instalments": "installments", "jewellery": "jewelry", "judgement": "judgment", "judgements": "judgments",
    "learnt": "learned", "licence": "license", "licences": "licenses", "maths": "math", "mould": "mold",
    "moulds": "molds", "neighbourhood": "neighborhood", "offence": "offense", "offences": "offenses",
    "paralyse": "paralyze", "paralysed": "paralyzed", "plough": "plow", "practise": "practice",
    "practised": "practiced", "practises": "practices", "practising": "practicing", "pretence": "pretense",
    "programme": "program", "programmes": "programs", "sceptic": "skeptic", "sceptical": "skeptical",
    "skilful": "skillful", "storey": "story", "storeys": "stories", "tyre": "tire", "tyres": "tires",
    "whilst": "while", "wilful": "willful",
}


def _build() -> dict[str, str]:
    words = dict(_WORDS)
    for stem in _OUR:
        for end in _OUR_ENDINGS:
            words.setdefault(stem + end, stem[:-2] + "r" + end)
    for stem in _RE:
        us = stem[:-2] + "er"
        for end, us_end in (("", ""), ("s", "s"), ("d", "ed")):
            words[stem + end] = us + us_end
    for stem in _ISE:
        for end in _ISE_ENDINGS:
            words[stem + end] = stem[:-1] + "z" + end
    for stem in _LL:
        for end in ("led", "ling", "ler", "lers"):
            words[stem + end] = stem + end[1:]
    return words


WORDS = _build()

TEXT_SUFFIXES = {".py", ".md", ".txt", ".tex", ".sty", ".cls", ".bib", ".bst", ".cbx", ".bbx", ".json", ".toml",
                 ".yml", ".yaml", ".cfg", ".ini", ".html", ".htm", ".css", ".js", ".ts", ".svg", ".xml", ".csv",
                 ".sh", ".ps1", ".bat", ".cmd", ".iss", ".spec", ".in", ".rst", ".lua", ".dtx", ".ins", ".def",
                 ".tpl", ".template", ".csl", ".qss", ""}
PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")
RUN_RE = re.compile(r"[A-Za-z]+")
ALLOW_FILE = ".american-english-allow"
LINE_MARK = "american-english: allow"


def _cased(word: str, like: str) -> str:
    if like.isupper() and len(like) > 1:
        return word.upper()
    if like[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def american(word: str) -> str | None:
    """The American spelling of a British `word` (any case), None when it is not one."""
    us = WORDS.get(word.lower())
    return None if us is None else _cased(us, word)


# Distinctive British stems inside run-together lowercase identifiers (rolecolour, frametitlecentred, greyscale).
_INSIDE = {"colour": "color", "centred": "centered", "centre": "center", "catalogue": "catalog",
           "neighbour": "neighbor", "behaviour": "behavior", "flavour": "flavor", "favour": "favor",
           "honour": "honor", "humour": "humor", "licence": "license", "grey": "gray", "analyse": "analyze",
           "normalise": "normalize", "summarise": "summarize", "initialise": "initialize"}
_INSIDE_RE = re.compile("|".join(sorted(_INSIDE, key=len, reverse=True)), re.IGNORECASE)


def _fix_inside(part: str) -> tuple[str, list[str]]:
    found = []

    def sub(match):
        found.append(match.group())
        return _cased(_INSIDE[match.group().lower()], match.group())
    return _INSIDE_RE.sub(sub, part), found


def _fix_run(run: str) -> tuple[str, list[str]]:
    """A run of letters (maybe camelCase: CentreColumn) with its British parts made American; the parts found."""
    found, out, pos = [], [], 0
    for part in PART_RE.finditer(run):
        us = american(part.group())
        if us is None:
            us, inside = _fix_inside(part.group())
            if not inside:
                continue
            found.extend(inside)
            out.append(run[pos:part.start()])
            out.append(us)
            pos = part.end()
            continue
        found.append(part.group())
        out.append(run[pos:part.start()])
        out.append(us)
        pos = part.end()
    out.append(run[pos:])
    return "".join(out), found


QUOTED_RE = re.compile(r'"[^"\n]*"|“[^”\n]*”|`[^`\n]*`')


def scan_text(text: str, allowed: frozenset[str] = frozenset(),
              quoted: frozenset[str] = frozenset()) -> tuple[str, list[tuple[int, str]]]:
    """The text made American and the (line, British word) found; runs whose lower case is in `allowed` stay, and
    those in `quoted` where they stand between quotes or backticks."""
    hits: list[tuple[int, str]] = []
    lines = text.split("\n")
    for number, line in enumerate(lines, 1):
        if LINE_MARK in line:
            continue
        spans = [m.span() for m in QUOTED_RE.finditer(line)] if quoted else []

        def sub(match, number=number, spans=spans):
            run = match.group()
            if run.lower() in allowed:
                return run
            if run.lower() in quoted and any(a < match.start() and match.end() < b for a, b in spans):
                return run
            fixed, found = _fix_run(run)
            hits.extend((number, word) for word in found if word.lower() not in allowed)
            return fixed
        lines[number - 1] = RUN_RE.sub(sub, line)
    return "\n".join(lines), hits


def load_allow(root: Path) -> tuple[list[str], list[tuple[str, str]]]:
    files: list[str] = []
    words: list[tuple[str, str]] = []
    path = root / ALLOW_FILE
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                where, word = line.rsplit(":", 1)
                words.append((where.strip() or "*", word.strip().lower()))
            else:
                files.append(line)
    return files, words


def tracked(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def check(root: Path, fix: bool = False, paths: list[str] | None = None) -> list[str]:
    """The British spellings in the repository's tracked text files ("path:line: word -> american"); with `fix`,
    rewritten in place. A file's name counts too (rename it yourself: git mv)."""
    allow_files, allow_words = load_allow(root)
    problems = []
    for rel in paths if paths is not None else tracked(root):
        if rel == ALLOW_FILE or any(fnmatch.fnmatch(rel, pattern) for pattern in allow_files):
            continue
        matching = [word for where, word in allow_words if fnmatch.fnmatch(rel, where)]
        allowed = frozenset(w for w in matching if not w.startswith('"'))
        quoted = frozenset(w.strip('"') for w in matching if w.startswith('"'))
        _, name_hits = scan_text(rel, allowed)
        problems.extend(f"{rel}: file name: {word} -> {american(word)}" for _, word in name_hits)
        path = root / rel
        if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        fixed, hits = scan_text(text, allowed, quoted)
        problems.extend(f"{rel}:{line}: {word} -> {american(word)}" for line, word in hits)
        if fix and hits:
            path.write_bytes(fixed.encode("utf-8"))
    return problems


def main(argv: list[str]) -> int:
    fix = "--fix" in argv
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True).stdout.strip())
    problems = check(root, fix=fix)
    for line in problems:
        print(line)
    if problems and not fix:
        print(f"\n{len(problems)} British spelling(s): this project is written in American English. Fix them "
              f"(--fix rewrites them), or list a deliberate one in {ALLOW_FILE} with its reason.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
