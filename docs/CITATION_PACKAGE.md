# Citation format packages

A **citation format** is how references look: the biblatex options and the bibliography drivers a deck's
`\SMUseBibliography` applies. Since v0.13.0 (step 18c of `docs/plans/template-owned-layout-and-own-theme.md`, user
decision 2026-10-31) it is a third category beside plugins and themes (`docs/THEME_PACKAGE.md`): a format can be
packaged on its own and installed on a computer, instead of being copied into every project. The code is
`src/slidemage/citations.py` (check, install, remove, TeX path), `src/slidemage/citation_sources.py` (GitHub
repositories and update offers) and `tools/make_citation_package.py` (packs one).

## How a format is chosen

- A format is the file `SlideMage_citation_<key>.tex`. It only redefines the two macros `\SMBiblatexOptions` and
  `\SMBibliographyStyle` (the biblatex options, and the code that runs after biblatex is loaded: name formats and
  `\DeclareBibliographyDriver`s). `latex/SlideMage_citation_default.tex` is the house format and the model; its key is
  `default`.
- The catalog (`SlideMage_setup.tex`) has the setting `\SMCitationFormat`, default `default`. A **template** sets
  another one between `\input{SlideMage_setup}` and `\input{SlideMage_base}`:

  ```tex
  \renewcommand{\SMCitationFormat}{apa}
  ```

  The base loads `SlideMage_citation_apa` at its very end, where templates used to `\input` the house format, so a
  template needs no line for the format at all.
- A **deck** may override the choice before `\SMUseBibliography`: set `\SMCitationFormat` (the call then loads that
  file), or redefine `\SMBiblatexOptions` / `\SMBibliographyStyle` (these win over the template's format, as before).
- A format that cannot be found is a TeX error naming the key (`The citation format "apa" is not available`), not a
  silent fall-back to another look.
- **Old names keep working.** `latex/SlideMage_bibliography_default.tex` stays as a one-line file that loads
  `SlideMage_citation_default`, so a template or a theme package with `\input{SlideMage_bibliography_default}`
  (such as the private Graz theme) renders as before; the format is then read twice, which only repeats two
  `\renewcommand`s of the same text. The compatibility entry `citation-format-by-the-framework` (optional) removes
  that line from a project's templates when their format is the default.

## Files

```
slidemage-citation-<key>/                 its own repository (or any folder)
  citation.toml                           the manifest (below)
  SlideMage_citation_<key>.tex            the format; the file name carries the key
  SlideMage_citation_<key>_<name>.tex     optional extra files (also .bbx .cbx .dbx .lbx): biblatex styles it loads,
                                          named after the format so they never shadow a stock style
  preview.png                             optional: the picture the catalogue shows
  LICENSE, README.md, CHANGELOG.md        required
  LICENSES/                               optional: licence texts (REUSE style)
```

Nothing else. In particular:

- TeX code is only the format file and files named `SlideMage_citation_<key>_*`. An installed package sits on TeX's
  search path, so any other `.sty`, `.bbx`, `.cbx`, `.bst` or `.lua` could replace a stock file for every deck.
- No file named like one of SlideMage's own framework files (anything in `latex/`, `SlideMage_citation_default.tex`
  included): installed packages sit on TEXINPUTS ahead of the framework and would replace it for every deck.
- No compiled files (`.pyc .pyo .so .pyd .dll .dylib .exe`), no symbolic links, no paths outside the package
  (absolute paths, drive letters, `..`, backslashes), no other folder than `LICENSES/`.
- Files and folders starting with a dot (`.git/`, `.github/`, `.gitignore`) are not packed.

## citation.toml

```toml
id = "apa"                                # the format key: 2-32 characters, a lowercase letter, then a-z 0-9 -
name = "APA 7"                            # 1-40 characters
version = "1.0.0"                         # MAJOR.MINOR.PATCH; equals the release tag without its "v"
requires_slidemage = ">=0.13.0"           # comparisons joined by commas: ">=0.13.0, <0.15"
summary = "Author-year citations and a reference list after APA 7."   # 1-120 characters
author = "Jane Doe"
homepage = "https://github.com/jdoe/slidemage-citation-apa"           # http(s)
license = "LPPL-1.3c-or-later"            # what LICENSE says
needs_tex = [                             # optional: TeX packages beyond what SlideMage needs itself
    {file = "biblatex-chicago.sty", package = "biblatex-chicago"},
]
```

Rules (the app and the packing tool apply the same ones; a broken rule is refused with a sentence saying which):

- Every field but `needs_tex` is required and text. `api_version`, `needs`, `network` and `layout` are refused: a citation format
  runs no Python and has no layout profile.
- The `id` may not be the key of a format SlideMage ships (today `default`): a package cannot replace it.
- `requires_slidemage` must accept the running SlideMage, or the package is not installed.
- `SlideMage_citation_<id>.tex`, `README.md`, `CHANGELOG.md` and `LICENSE` must be there.
- `needs_tex` (optional) lists TeX packages the citation format needs beyond SlideMage's own
  (`src/slidemage/assets/tex-requirements.toml`). Each entry names one `file` of the package, which kpsewhich finds on
  every distribution, and its CTAN name `package`; add `miktex`, `texlive`, `debian` or `fedora` only where that
  distribution's name differs (Debian's packages are rarely the CTAN name: `texlive-bibtex-extra`, say). SlideMage
  checks the files when the citation format is installed or updated, at every start and in Settings → Extensions, and offers to
  install what is missing (MiKTeX, or a TeX Live the user can write to; otherwise it shows the command). It checks that a
  file exists, not its version. Use the inline form shown: a `[[needs_tex]]` table would swallow every key written below
  it, and a manifest with a top-level key inside a table is refused. `needs_programs` is refused here: TeX code cannot
  start a program.
- **Checking the declaration:** `slidemage --self-test --compile --package <folder>` (from a checkout:
  `python -m slidemage.package_selftest <folder>`) installs the citation format into a temporary folder and compiles it as the
  manual does (its sample deck, with biber), then its manual slides; a TeX file it lacks is named, with the advice to declare its package
  here. The repositories run it in CI on a minimal TeX Live (only SlideMage's own list and this `needs_tex`), through
  SlideMage's reusable workflow: `.github/workflows/compile.yml` with
  `jobs: compile: uses: SlideMage/SlideMage/.github/workflows/package-compile.yml@main` (the full caller is in that
  workflow's header).

## The release asset

A release is a zip named `<key>-<version>.smcite` with `citation.toml` at its top level (not inside a folder), plus
`<key>-<version>.smcite.sha256` in the `sha256sum` format: `<64 lowercase hex>  <file name>` and a newline. It is
attached to the repository's GitHub release for tag `v<version>`, which carries `README.md` and `CHANGELOG.md` at
that tag.

```bash
python tools/make_citation_package.py path/to/slidemage-citation-apa --out dist
```

checks the folder with the installer's rules and writes both files; the same folder always gives the same bytes
(files in name order, a fixed date), so the checksum is reproducible. It refuses a format without manual slides
(below).

## Manual slides

A release brings at least one slide for the SlideMage manual (Part C, "Your citation formats") that shows how to cite
with the format and what the citations look like. The files, manifest keys, id blocks and what SlideMage does with
them are in [PLUGIN_GUIDE.md](PLUGIN_GUIDE.md#manual-slides).

```bash
python tools/make_citation_package.py path/to/slidemage-citation-apa --scaffold-manual 5a
```

writes two slides to fill in (`Citation format: <name>` with `\SMCitationSample{<key>}[1]`, `<name>: the reference
list` with `[2]`) and prints the `manual_block` / `manual_slides` lines for `citation.toml`. The picture is the citation
sample deck (`src/slidemage/assets/citation_sample/`), which SlideMage compiles on each computer with the installed
format: page 1 puts each command as typed (`\cite`, `\parencite`, `\textcite`, a page range, several sources, four
authors, `\citeauthor`, `\citeyear`, `\footcite`) beside its result, page 2 is the reference list of the same five
invented sources. Add a slide of your own for what the format needs explained (notes, ibid., a house rule).

## Installing, and where TeX finds it

- **Add from file…** (Settings → Extensions → Citation formats) takes a `.smcite`: its
  `citation.toml` is shown first, a `.sha256` next to it is checked, then the archive passes the plugin installer's
  zip checks and the unpacked folder every rule above. It is unpacked in `config_dir()/citations/<key>/` (Windows
  `%APPDATA%\SlideMage\citations\<key>\`), replacing an installed version of the key; it takes effect at once.
- **Removing:** Settings → Extensions → Citation formats → Remove. Decks that choose the key then need a copy of the file
  in their project.
- **From the catalogue:** Settings → Extensions → Citation formats lists the website's `"citations"` (the optional list
  beside `"plugins"` in `https://slidemage.org/plugins/index.json`, schema 1) under "Available", after **Check for
  plugins** has loaded it. **Install** downloads the newest release whose `requires_slidemage` accepts this SlideMage and
  installs it when its SHA-256 is the catalogue's; the house format's key is never offered. Such a format has no
  `source.json`, so it is not updated from GitHub.
- **From GitHub:** Settings → Extensions → Citation formats → **Add from GitHub…** takes
  `owner/name`, reads the repository's releases with the GitHub token of Settings → General and installs the newest
  eligible one: published, with `<key>-<version>.smcite` and its `.sha256`, a matching download, a `citation.toml`
  whose version equals the tag and whose `requires_slidemage` accepts this SlideMage (the same rules and failure
  messages as for themes, `docs/THEME_PACKAGE.md`, "From a (private) GitHub repository"). `source.json` in the
  package's folder records where it came from. At every start (unless the update setting is "Don't check") each
  GitHub-installed format is checked and a newer release is **offered**, never installed silently: Install now / Not
  now / Skip this version; **Check for update** on the row asks at once. A format installed from a file is never
  updated.
- **Search order**, as for themes: `compiler.build_env` puts every installed format folder on `TEXINPUTS` (with a
  trailing separator, in front of the installed themes), after the project root and the framework that the project's
  `.latexmkrc` puts first. So TeX finds **(1)** the project's own copy of `SlideMage_citation_<key>.tex`, which wins and
  lets a project freeze a version, **(2)** the framework's (`latex/`, the bundled `default`), **(3)** the installed
  packages.
- **Previews, snapshots, export:** previews use the same `TEXINPUTS`; a deck snapshot copies the files a compile read from
  an installed format into its project root; Export LaTeX brings them into the exported folder's root.

## For the website side

The handover note for the website repository (`Handover_2026-10-31-Citation-Formats-For-Website.md`) was removed from
`docs/` on 2026-11-21; it is in git history (`git log --diff-filter=D -- docs/Handover_2026-10-31-Citation-Formats-For-Website.md`).
