# SlideMage

LaTeX/beamer setup for research and teaching slides, built on its own beamer theme (a modified fork of
Romain Noël's [Gotham theme](https://gitlab.com/RomainNOEL/beamertheme-gotham)) with institution color/logo
customization layers, plus SlideMage, a PySide6 desktop app (one workspace per deck, and an AI
assistant from the Claude and Ollama plugins) for compiling decks and managing slide IDs, image descriptions, and
accessible transcripts.

> **This repository is self-contained**: the framework, the app and a small
> demo project (`example/`: the SlideMage manual,
> `decks/slidemage-manual.tex`, which explains SlideMage and shows every
> feature working) -- everything needed to compile slides and to start a
> project of your own. Real course content lives in separate project
> folders (any folder with a `slide_ids.csv`), which SlideMage opens. Read
> [PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) first -- it covers the core
> concepts (slide IDs, deck versions, accessibility, Ollama) at a higher
> level than this file, plus what to install before compiling anything.
> This file (README.md) is the detailed day-to-day reference; a few
> passages illustrate a point with a file that isn't part of the demo
> (another institution's preamble, a real course deck, a working-log file
> like `CONVERSION_NOTES.md`) -- the mechanism being explained still
> applies regardless.

`SlideMage/SlideMage` is the authoritative repository (`stpalan/SlideMage` until
2026-10-28, when it moved to the SlideMage organization; it was a flat copy of
the app folder before v4.0.0, when it took over the `latex/`/`example/`/
`src/` structure from Jürgen Fleiß's fork, `JuergenFleiss/slidemage`,
merged with that fork's history).

## Repository layout

| Path | Contents |
| --- | --- |
| `latex/` | The framework: the SlideMage beamer theme (`beamerthemeSlideMage.sty`), `SlideMage_setup.tex` (the setup layer and catalog of template settings), the layout profiles `SlideMage_layout_fira.tex`, `SlideMage_layout_lmsans.tex` and `SlideMage_layout_lmroman.tex`, `SlideMage_base.tex`, the SlideMage template `SlideMage_template_slidemage.tex` with its logo, the grayscale template `SlideMage_template_grayscale.tex`, the house citation format `SlideMage_citation_default.tex` (and `SlideMage_bibliography_default.tex`, its old name, a one-line loader), `SlideMage_alt.lua`, `SlideMage_measure.lua`. Institution-independent. |
| `example/` | A complete SlideMage project: `slides/`, `decks/`, `media/`, `SlideMage.bib`, `.latexmkrc`, and `slide_ids.csv`, which marks a project's root. Also the template for a new project created from SlideMage. |
| `src/slidemage/` | SlideMage, the PySide6 app, an installable Python package (`pyproject.toml`): the workspace window, its dialogs and pages under `ui/` (`ui/kit/` is the widget kit), the AI layer (providers, agent, tools, MCP server) under `ai/`, and the backend modules beside them. |
| `packaging/` | The PyInstaller spec for the one-file executable, and a Linux `.desktop` template. |
| `.github/workflows/` | `release.yml` builds the Windows and Linux executables for every version tag; `ci.yml` (run by hand) runs the tests and compiles the demo decks. |
| `docs/` | Project overview, deck-version manual, SlideMage internals. |
| `tests/` | Smoke tests, run in CI together with a compile of the demo decks. |

**Paths in the rest of this file (`decks/…`, `slides/…`, `media/…`,
`.latexmkrc`) are relative to the project folder** — `example/` in this
repo.

## Installing

The installers set up SlideMage for the current user (no administrator rights for SlideMage itself) together with
what it needs to compile: LuaLaTeX, latexmk, biber and the TeX packages of
[src/slidemage/assets/tex-requirements.toml](src/slidemage/assets/tex-requirements.toml). They list everything first and ask, leave a TeX
installation that already has what is needed alone, never touch projects or settings, and end with
`SlideMage --self-test --compile`, which compiles a deck per bundled layout with a citation. Running one again repairs
or updates the installation.

- **Windows:** `SlideMage-Setup.exe` from the [latest release](https://github.com/SlideMage/SlideMage/releases/latest)
  ([packaging/slidemage.iss](packaging/slidemage.iss)). Installs to `%LOCALAPPDATA%\Programs\SlideMage`; without TeX,
  MiKTeX through winget (automatic package installation on); without Perl (on PATH, in Git for Windows or a
  Strawberry Perl), portable Strawberry Perl for latexmk. Uninstall from "Installed apps".
- **Linux** (x86_64, glibc 2.39 or newer: Ubuntu 24.04, Debian 13, Fedora 40 and later; apt or dnf):

  ```bash
  curl -fsSL https://github.com/SlideMage/SlideMage/releases/latest/download/install-slidemage.sh | bash
  ```

  or download [install-slidemage.sh](packaging/install-slidemage.sh) from the release and run `bash
  install-slidemage.sh` (`--help` lists the options, `--uninstall` removes SlideMage again). Installs to
  `~/.local/share/SlideMage`, the command `~/.local/bin/slidemage` and a menu entry; the system and TeX packages
  through sudo (only that step). It checks the release's signature before unpacking anything. An upstream TeX Live
  (tlmgr) is not mixed with the distribution's TeX: the script prints the `tlmgr install` command for what it lacks.
- **macOS**, or by hand: the zips of the release, as in "Releases and updates" below.

`tests/installer/` tests the Linux script in clean Docker containers ([its README](tests/installer/README.md)).

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
slidemage --project example          # the app
cd example/decks && latexmk test.tex # or compile directly
```

For your own project, copy `example/` anywhere; if it doesn't sit next to
`latex/`, point `SLIDEMAGE_LATEX` at this repo's `latex/` folder. See
[docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) for prerequisites
(LuaLaTeX, biber, optional Ollama).

No Python install needed: build a stand-alone executable once
(`pip install -e ".[build]"; pyinstaller packaging/slidemage.spec` — see
[docs/SlideMage.md](docs/SlideMage.md)) and start it directly:

```bash
./dist/SlideMage --project example       # Linux/macOS
dist\SlideMage.exe --project example     # Windows
```

The one-file build is about 300 MB: besides Qt it carries QtWebEngine (the Claude Code
tab's terminal is xterm.js in a web view), the bundled fonts and the Anthropic API client (standard library, no SDK).
It was built and started on Linux (Python 3.14); Windows and macOS builds are untested. On
a bare Linux QtWebEngine needs more system libraries than Qt's base set (for instance
`libnss3`, `libxcomposite1`, `libxdamage1`, `libxrandr2`, `libxtst6` and an ALSA
library); install them with the package manager. Since v9.1 AI comes from plugins (**Settings → Extensions**,
see "Plugins" below): the **Claude** plugin supplies the Claude Code route and the Anthropic API, the **Ollama**
plugin the local models; without them SlideMage is a complete editor with no assistant, AI menu or AI commands.
The **Claude Code** route is optional: it
runs the user's own `claude` command (installed and logged in); without it the assistant
says so and nothing is sent, and everything else works. A cloud model in the chat needs an
Anthropic API key (`ANTHROPIC_API_KEY`, else the system keychain through the optional
`keyring` package, else the settings file); local models need Ollama.

## The workspace

SlideMage (6.0) opens one deck at a time in a single workspace window; the full reference
is [docs/SlideMage.md](docs/SlideMage.md), the SlideMage manual (`example/`) shows it with
screenshots.

- **Top bar:** deck switcher (decks grouped by their tag), *View as* Instructor / During
  course / After course / Presenter and EN / DE (what the Preview shows and the slide list marks as
  hidden; Presenter is the instructor's slides with your speaker notes beside them), the save state, **Preview | Split | Source | Details**, **Compile deck** (the arrow
  offers every view, chapters, presenter, pages, several decks, transcripts, Stop and Build
  options). The **Local | Cloud** AI switch is at the top of the assistant (see below).
- **Menu bar** above it: File, Edit, View, Project, Deck, Slide, Present, Build, AI and Help hold the commands people reach for (the palette, Ctrl+K, finds all of them), each
  with its shortcut (Help → *Keyboard shortcuts…* lists them all; on a Mac some differ, e.g. ⌘, for Settings and
  ⌥⌘P to present). New in v8.57: `Ctrl+1/2/3` switch the view (`Ctrl+4`: Presenter), `Ctrl+Shift+B` compiles the view shown, `F1`
  opens the SlideMage manual. Snapshot, previews, slide versions, the .bib file, project compatibility, version
  history and the update check are also in Deck settings → General → Maintenance and Settings → Project / About.
- **Left:** the slide list in sections (find, drag and drop, multi-select, *Call as*
  variants, undo); **center:** the focused slide as a page, as source (with lint, Insert,
  Cite, QR, Ask AI to fix), side by side, or as facts (rename, duplicate, delete);
  hold the mouse button on the page to zoom in, move the mouse to pan and turn the wheel to
  change the zoom level;
  **right:** one side panel for the slide (used in decks, versions, visibility,
  citations, language, image descriptions, transcript entry, speaker notes) above the AI
  assistant.
- **Ctrl+K** (or Ctrl+Shift+F) opens the command palette: every command, every slide, and
  full-text search over slides, deck files and the bibliography.
  **Include archived slides** (off at the start) adds the slides in `slides/archive/`; they open
  read-only. **Search anywhere** at the right of the menu bar opens it too.
- **Compile card and log:** a compile run shows as a card at the bottom of the window (one
  line per job, Stop, Retry failed, Open PDFs); **Ctrl+L** opens the log drawer, which
  opens by itself on a failure.
- **Images page:** a full-window page for describing, drafting, translating and reviewing
  image descriptions (see "Describing images").
- **AI assistant** (supplied by the Claude and Ollama plugins since v9.1: without one, the card, the AI menu and the
  AI commands are hidden; one card under the side panels, 360 px column; *Focus assistant* hides the
  panels). Its header names the route (Local · Ollama, Cloud · Claude Code, Cloud ·
  Anthropic API) and what the conversation runs on, has a scope (*This slide* | *Whole deck*)
  with its target (in *This slide* the assistant asks to switch to *Whole deck* before it touches other slides or
  the deck), the two most relevant tasks the route can run (Translate, Fix LaTeX
  errors, Make more concise, ...; the others are in Ctrl+K) and *New conversation*, which
  clears this route's conversation only. A task on one slide (also the Language panel's
  Translate) opens a **task card** in place of the conversation: Generate, then Review
  (the proposed change as a diff, nothing written yet; **Apply** writes it, or it is
  written at once in *Edit automatically* mode), Apply and Check preview (the slide is
  rendered again); it ends done (with **Undo** where the change can be taken back),
  as a conflict (the slide changed meanwhile: the proposal is kept, not applied),
  with a failed preview, stopped, or asking for setup (the route cannot run it: nothing
  is sent). In Review, Conflict and Done the card, and every edit card of the chat, has
  **Compare rendered**: the slide typeset before and after the change, side by side, in the
  view and language of the top bar (‹ › or the arrow keys step through the reveal steps of
  both, *Text diff* shows the source diff, Esc closes it; nothing is written). A slide
  Claude Code changed in the terminal is marked *Not reviewed*; Ctrl+K → **Compare rendered
  with last AI edit** (and the button in the slide's Details) shows it against the text it
  had before, which SlideMage keeps for every slide's last AI edit in `.slidemage/ai-before/`.
  **Check readability** (Ctrl+K → *Check readability of this slide* / *of this deck*, and a header
  button when no AI task is on show) asks whether an audience can read the slides, on every route, with no
  AI: it measures the rendered pages and lists the findings per slide in the assistant (measured value,
  threshold, the text or image concerned and a suggestion; a click takes you to the slide; *Check
  again*). A slide is typeset as a draft; a deck is read from its compiled PDF, only while nothing it was
  made from has changed (otherwise *Compile the deck first*, and the check runs when the compile ends).
  Sizes are judged against the slide height, so projected slides count, not LaTeX points: body text
  ≥ 3.3 % (about 18 pt on a 7.5 in slide; an error below, a warning within 5 %), headings not smaller than
  that or than the slide's body, sources and footnotes ≥ 2.2 %, text in figures ≥ 2.6 %; an image under 25 %
  of the slide area (or 35 % of its width) "may be too small to read"; contrast under 4.5:1 (3:1 for
  headings); text cut off by the page or running into the footer, overlapping lines; more than 90 words or
  14 lines of body text, or lines set closer than the font size (warnings). The assistant has the same check
  as the tool `check_readability`. Small print whose size the slide does not choose (the footnote and source font,
  set once in the template's preamble) is marked *set by the template*, with a hint where to change it, and is
  left alone by the fix below.
  **Make readable** (a button per slide in the findings, a task button in the assistant header once the slide in
  view has been checked and has errors, Ctrl+K → *Make this slide readable*, which checks the slide first if it
  has not been) asks the AI to enlarge the text and images of one slide and lay it out again until the findings
  are met, still on one page: larger sizes through the template's own commands, wider images, other column
  widths, spacing and list nesting, wording trimmed only where the room is needed, nothing else changed. It runs
  as a task card on every route (Claude Code, Local, Cloud · API; the route you chose, no fallback). Before you
  decide, Review measures the proposal and says *After the change: 0 errors, 1 warning (was 4 errors)*; Compare
  rendered shows it against the slide. If the slide cannot be made readable without losing content, the card says
  so and how to split it. After Apply the slide is rendered as usual and Done says what is readable now and what
  is still below the floor (with *Run again*, which sends what remains); text cut off or overlapping after the
  change counts as failed: the card offers *Undo* and *Run again*. A chat or terminal agent can do the same by
  hand: `check_readability`, then `modify_slide`, then `check_readability` again.
  *Back to conversation* leaves a pill in the header while it runs. On Local and Cloud · API the body is the chat: the
  chat is an agent that works on the focused
  slide or the whole deck with tools (read, search, edit, lint, render a preview, add a
  slide or a bibliography entry, compile, refresh cached previews). Edits wait for **Apply** / **Reject** in
  *Ask before edits* mode, or apply at once with **Undo** in *Edit automatically* mode; a
  slide's `%%` header lines (such as `%% Included in decks:`), its `\setSlideVersion` line and frozen
  versions can never be edited; the ordinary `%` notes at the top of a slide can. The model is a local Ollama model that can call tools or,
  with an Anthropic API key, a Claude model. Every AI request goes through one setting,
  the **Local | Cloud** switch at the top of the assistant, with every other AI control
  (in the top bar until v8.61.0; it asks before it
  stops running AI work, ends a live Claude Code terminal or sends a Local project to the
  cloud; its ▾ opens **AI setup**: the default model of every task for each side, "Cloud
  means" Claude Code or the Anthropic API, and the project's setting, where the switch
  starts when the project opens; the Settings and Deck settings dialogs and the other
  AI dialogs show the route read-only as a small badge under their title); each route keeps its own models and its own chat draft
  and conversation, a task a route cannot do is
  refused instead of using another route, and the first cloud request in a project says
  what will be sent. AI requests honor the proxy settings of the network, and **Stop** ends a connection
  that is stuck. On Cloud · Claude Code the body is a terminal running the user's own installed `claude`
  in the project folder (permissions are Claude Code's). In **AI setup → Chat**, choose a
  saved model and effort for new sessions. While Claude Code is running, a changed default asks
  what to do with it: **Switch now** restarts Claude Code on it in the same conversation (SlideMage
  starts each one with `--session-id` and resumes it with `--resume`; text not yet sent is put into
  Claude Code's input history first, so Up brings it back, and a reply being written stops),
  **New conversation** restarts it afresh, **Later** leaves it. Claude Code's own default model is
  never changed (`/model` would change it).
  **Claude Code default** keeps Claude Code's own model setting. SlideMage serves it
  the focused slide over a local MCP server and blocks edits to protected parts with a hook.
  If `claude` is missing or signed out, an amber card says so and offers to sign in.
- **Settings** (File → Settings…): General, AI, Presentation, Project, Extensions and About; each tab scrolls when
  it does not fit the screen. Since v8.72 the **AI** tab (there only when an AI plugin is installed) is one
  tab with a section per service: Claude's API key, Ollama's models
  (updating, deleting), Prompts (image-description and translation prompts), and sections that plugins add. The
  model of each task is in AI setup, not here. **Extensions** (also Help → Extensions…) is described below.

## Releases and updates

Pushing a tag `vX.Y.Z` to `SlideMage/SlideMage` makes GitHub build the
Windows and Linux executables (`.github/workflows/release.yml`) and attach
them, zipped, to that tag's release page. The workflow refuses a tag that
doesn't equal `VERSION_NUMBER` in `src/slidemage/version.py`, so a release
always says which code it was built from. With the repository variable
`SLIDEMAGE_CODE_SIGNING` set to `on`, the Windows programs and the setup are
also signed with SlideMage's Certum certificate, on a self-hosted runner where
SimplySign Desktop is logged in ([docs/CODE_SIGNING.md](docs/CODE_SIGNING.md),
including what to do before pushing the tag):

1. Every PR that changes the app adds a fragment to `changes/` (format in
   `changes/README.md`): its kind (`fixed`, `new` or `breaking`), its reason,
   the technical text, and a paragraph starting `NEW:` -- an optional
   one-sentence summary, then one `- ` bullet per change users notice, in
   plain words:
   ```
   NEW: Faster compiles for small edits.
   - Compile only some pages of a deck: type them into the Pages field.
   ```
   A PR leaves `VERSION_NUMBER` and `CHANGELOG.md` alone, so PRs open at the
   same time do not conflict (issue #247). The PR check
   (`.github/workflows/changelog-check.yml`) enforces both.
2. On an up-to-date default branch (`develop`; `main` from 1.0 on): `python packaging/make_release.py --dry-run`
   shows the version (the last release raised by the biggest kind among the
   fragments), the CHANGELOG entry and the release notes. Add
   `--summary "..."` for a one-sentence summary of a release of several
   changes.
3. `python packaging/make_release.py --publish` writes the entry, sets
   `VERSION_NUMBER`, fills in `since="NEXT"` in `compat`, deletes the
   fragments, commits on `release/vX.Y.Z`, merges that PR with `--admin`,
   tags the merge commit and pushes the tag.
4. A few minutes later the release has `SlideMage-Setup.exe` and
   `SlideMage-windows-folder.zip`, `install-slidemage.sh`, `SlideMage-linux.zip`
   and `SlideMage-linux-folder.zip` (each zip with its `.sig`), and its release notes
   (`packaging/release_notes.py`) give the release's summary, its `NEW:`
   bullets, any breaking changes and a link to the full changelog. The
   workflow refuses a tag with fragments or `NEXT` left over.

`--version v1.0.0` names the version instead of computing it (refused unless
it comes after `VERSION_NUMBER`; 0.x to exactly 1.0.0 needs no `BREAKING:`
paragraph).

**Betas.** `make_release.py --beta` makes `vX.Y.Z-beta.1` of the version the
release would get, or the next beta after a beta. The workflow publishes it
as a GitHub pre-release, which only installations with **Settings → General →
Offer beta versions** are offered (off by default; `releases/latest`, the
installers and the website skip it). A beta uses up its fragments like a
release; the release after betas (`make_release.py` without `--beta`) keeps
their number (`v1.1.0-beta.2` → `v1.1.0`), gathers their `NEW:` bullets when no
fragments are left, and its notes cover everything since the last release.

**Breaking releases.** A release that breaks with the past -- a project,
deck, setting or workflow that worked before no longer does, or now
behaves differently -- raises the minor number while SlideMage is in 0.x
(`v0.18.0`; the major from v1.0.0 on). Its fragment has `kind: breaking`, a
paragraph starting `BREAKING:` that says what changes and what to do about
it, and a `compat:` line naming its `slidemage.compat.CHANGES` entries, which
use `since="NEXT"`. The release script then raises the version accordingly, and
the release workflow refuses such a bump without the `BREAKING:` paragraph.

A downloaded executable can update itself. **File → Settings… → General →
Updates** chooses what happens when SlideMage starts (per user and
machine, stored next to the token, not in the project):

- **Don't check for updates.**
- **Check for updates and ask before installing** (the default): a newer
  release offers *Install now*, *Not now*, *Always install automatically*
  or *Stop checking for updates*.
- **Check for updates and install them automatically**: downloads and
  installs, then asks before restarting.

A failed check (offline, say) or an up-to-date copy only writes a line to
the log. A breaking release -- a `BREAKING:` paragraph in its notes, or a
higher major number -- is **always asked about, even in automatic mode**:
the dialog shows the `BREAKING:` paragraphs and offers *Install anyway*,
*Stay on vN.x* (installs the newest non-breaking release instead, if there
is one) or *Not now*. **Check for updates…** (Settings → About) works in every mode.
The repository (`github.com/SlideMage/SlideMage`) is public, so none of this needs a token. The GitHub token of
Settings → General (or `$SLIDEMAGE_GITHUB_TOKEN`) is for themes, citation formats and plugins from private repositories; when GitHub refuses it
(expired, revoked), SlideMage's own update check repeats the request without it and logs that. Closing SlideMage asks about Update version too, when that setting is on (see below). A source checkout is updated with `git pull`
instead and never checks on start.

**Signed releases.** Every zip a release carries has a signature file next to it, `<zip name>.sig`, made by
`release.yml` with an Ed25519 private key that only the repository secret `SLIDEMAGE_RELEASE_SIGNING_KEY` holds. The
signature covers the asset's name and its SHA-256 (`src/slidemage/release_signing.py`). An installation checks it
against the public keys built into the app (`TRUSTED_PUBLIC_KEYS`), and the download against the checksum GitHub
reports, before it installs anything; a release without a valid checksum, signature or key is refused with a pointer to
its release page. The release job fails when the secret is missing, so no unsigned release goes out.

- **Setting up (once):** `python packaging/make_signing_key.py` makes a key pair on your computer and prints the
  steps: the private key becomes the repository secret (and goes into your password manager), the public key replaces
  the placeholder in `TRUSTED_PUBLIC_KEYS`. Never put the private key in a file of the repository or in a chat. Until
  the public key is in a release, no update installs.
- **Rotating the key** (suspected leak, or a new maintainer): (1) make a new pair; (2) release a version whose
  `TRUSTED_PUBLIC_KEYS` lists the old and the new public key, **signed with the old key** (the secret still holds it),
  so installations in the field accept it; (3) replace the secret with the new private key; (4) the next releases are
  signed with the new key; (5) once the installations have moved on, drop the old public key in a later release.
  If the old key leaked, step 2 cannot be trusted for installations that have not updated yet: they must reinstall
  from the release page.


**Project format.** Opening a project writes
`<project>/.slidemage/project.json` (`{"format": 1, "last_app_version":
"vX.Y.Z"}`) -- commit it with the project. If a project was last used
with a SlideMage whose project format is newer than this one's, SlideMage
warns before opening it (*Open anyway* / *Quit*) and leaves the file as it
is. Raising the format is always a breaking release; a future release that
migrates an older project backs up every file it rewrites first.

The executable does not contain LaTeX: a project's decks still compile
with the machine's own LuaLaTeX/biber, against the framework in this
repository's `latex/` folder (see "Quick start" above) -- keep that
checkout updated alongside the executable.

**The project's copies of the framework and the manual** (since v5.19.0,
`src/slidemage/bundled_copies.py`). A project created by SlideMage gets
copies of the framework (the `latex/` folder beside it) and of the example
project, i.e. the SlideMage manual; `.slidemage/bundled_copies.json` records
a hash of every copied file (commit it with the project). When a later
SlideMage carries newer versions, it asks on start -- *Update*, *Not now* or
*Don't ask again for this version* -- and then updates the files changed
only upstream, adds new ones and removes the ones it no longer ships, after
copying everything it replaces or removes to
`.slidemage/backups/<time>/` (deleted after 90 days; the `compat/` backups below are never deleted). Files changed in the project are kept (and
listed), files deleted in the project stay deleted; new slide ids go into
`slide_ids.csv`, image descriptions the project doesn't have yet into its
`media/alt-text.json` (unreviewed ones of replaced images are refreshed). A
project made before v5.19.0: a sibling `latex/` that is not part of a git
checkout is adopted (whatever differs from this version is replaced, backed
up first); a git checkout -- a developer's `SlideMage/latex` -- is never
touched. A project without the manual is offered to add it (only missing
files are added, nothing is overwritten): the way to get the manual into a
project of your own.

## Logs and problem reports

SlideMage keeps two logs, in `logs` in its cache folder (`%LOCALAPPDATA%\SlideMage` on Windows,
`~/Library/Caches/SlideMage` on macOS, `~/.cache/slidemage` on Linux; `SLIDEMAGE_LOG_DIR` names another
folder). It sends neither anywhere.

- **The error log**, `slidemage.log`, is always on: warnings, errors and uncaught exceptions of every SlideMage
  process, and Qt's own warnings. It is created when there is something to write, and stays below 4 MB
  (four files of 1 MB).
- **The debug log**, in `logs/debug`, is off until you turn it on. It says what SlideMage does.

Turn the debug log on under Settings → About → Troubleshooting or with Help → Turn debug log on. It starts at
once and stays on until you turn it off, also across restarts; a **Debug log on** chip after the AutoSave switch
shows it and opens the log folder. `slidemage --debug` turns it on for one run and for what that run starts.
`SLIDEMAGE_DEBUG=1` or `0` overrides the setting; the older `SLIDEMAGE_TIMING=1` also turns it on, when
`SLIDEMAGE_DEBUG` is not set.

The app writes one file per session, `app_<date>_<time>_<pid>.log`, starting with what produced it: the version,
Python, Qt, the system, the TeX programs found and the `SLIDEMAGE_` environment variables. Claude Code hooks, plugin
entry points and the preview rasterizer share one file per kind (`hook.log`, `plugin.log`, `raster.log`). When a session
starts, the oldest files go beyond 20 sessions or 100 MB in all, and a file moves to `.1` at 10 MB.

Each line has the time, the seconds since the process started, the level, the area, the process, the thread and
the message, with any traceback indented below:

```
2026-11-01 19:54:10.128 +4.899s DEBUG    compile            app:57336 MainThread  process ended program=latexmk exit=12 seconds=4.375
```

| Area | What it says |
|---|---|
| `startup` | the header; the seconds of the imports, fonts, theme, plugins and window |
| `project`, `ui`, `settings` | the project opened; changes of deck, view, language, mode and slide; the key of a changed setting |
| `compile` | runs and jobs with their results; every TeX call's command line, folder, exit code and seconds |
| `preview`, `background` | preview requests and results with their stages; what background rendering decided |
| `status` | what the progress card showed, and when |
| `ai`, `timing` | AI tool calls by name and argument names; prompt-to-preview events |
| `terminal` | the embedded program's name, stop and exit code |
| `plugins`, `plugins.<id>` | each plugin's version, state and load time, entry points; what a plugin logs |
| `update`, `themes` | each request's URL, HTTP status or error, and seconds |
| `maintenance` | each check at startup |
| `qt` | Qt's warnings |

API keys and tokens are masked before a line is written. Slide text, prompts, setting values and a terminal
program's arguments are left out on purpose. File names and paths are in the log, and they can tell what a
talk is about, so look through a log before you share it.

**To report a problem**, turn the debug log on, make the problem happen, and choose Help → Save debug report…. That
writes one zip file where you choose: a summary, the error log, the three newest sessions, the other processes'
files and the project's compatibility report.

To read the logs, `tools/debug_log.py` merges the files by time and filters them:

```bash
python tools/debug_log.py --area compile --level warning
```

`--grep TEXT` keeps the records with that text, and `--timeline` prints the latest AI request's events since its
prompt, as seconds after it, with the process that wrote each. Without a file or folder it reads `logs/debug`.

## Plugins

A plugin adds a feature to SlideMage from outside its core: a command, a Deck
menu entry, a settings tab or a side-panel box. SlideMage works without any
plugin, and none is installed by default. Three plugins carry features that used to be built in:
**Claude** and **Ollama** (the AI: the assistant, the AI menu and AI commands, drafted image descriptions and machine
translation; since v9.1, needing SlideMage 9.1 or newer) and **CampusOnline** (the course link of a deck, the Admin
slides and rendering ahead of a course session; since v9.0). Without them SlideMage is a complete editor; manual
image descriptions and translation stay. Decks keep their course link whether or not the plugin is installed.

### Installing and removing

On the first start, SlideMage offers the plugins of its list in a sheet (*Plugins for SlideMage*), shown
only when the list has something in it and once per computer. The recommended plugins, Claude and Ollama, are
marked and come first. Nothing is ticked, except a plugin for a feature you used before (an API key, a model,
a project with course links), which is ticked with the reason; a copy that had those features before offers
them once as *These features are now plugins*. **Install selected** installs the ticked ones (then **Restart
now**), **Install from file…** a plugin file, **Explore plugins on SlideMage.org** opens
https://slidemage.org/plugins/, **Not now** closes the sheet. A project with course links opened without the
CampusOnline plugin shows a hint once, with **Open Extensions** and **Don't show again**.

Everything else is in **File → Settings… → Extensions** (also **Help → Extensions…**), with what everyone needs
first and the plugins below:

- **Themes**: the theme packages installed on this computer (a slide template
  packaged on its own, `docs/THEME_PACKAGE.md`), each with **Remove**; no restart
  needed. **Add from file…** takes a `.smtheme`. **Add from GitHub…** takes
  `owner/name` and installs the newest release of a (private) theme repository with
  the GitHub token of Settings → General; such a theme's updates are offered at start
  (*Install now*, *Not now*, *Skip this version*, under the update setting), or installed
  without asking when its row's **Update automatically** is on (asked when you add it); its
  row has **Check for update** and says why the last check failed.
- **Editing themes**: **Project → Edit themes…** (also in the command palette, Ctrl+K)
  opens a window with the themes of the project folder (**Edit**), the downloaded ones
  (**Copy and edit**; **Edit copy** once the project has its copy, which its decks then use
  instead of the downloaded theme) and **New theme…**. The same actions are under
  Extensions → Themes (**Edit**, **Copy to my project and edit**, **New theme…**).
- **Citation formats**: the citation format packages installed on this computer (the
  way references look, packaged on its own: `SlideMage_citation_<key>.tex` with a
  `citation.toml`, `docs/CITATION_PACKAGE.md`), with the same buttons as the themes:
  **Remove**, **Add from file…** (a `.smcite`), **Add from GitHub…**, update offers at
  start, **Update automatically**, **Check for update**. A template or deck chooses one with `\SMCitationFormat`.
- **Plugins**, installed: each plugin with its version and state (*Loaded*, *Disabled*,
  *Failed to load* with **Details…**, or *Incompatible*). The **Enabled** switch
  turns it on or off; **Update automatically**, **Update to …** and **Remove** are on the
  same row. **Install** (and **Install from file…**) asks whether the plugin should update
  automatically.
- **Add from GitHub…** (Plugins): takes `owner/name` and installs the newest release of a
  (private) plugin repository, read with the GitHub token of Settings → General, after a
  sheet that shows its name, version and network lines. The release carries
  `<id>-<version>.smplugin` and its `.sha256`, tagged `v<version>`. Such a plugin is updated
  from its repository only (with the same daily check, **Update automatically** and *Install
  now*, *Not now*, *Skip this version*, and **Check for updates**); its row names the
  repository and says why the last check failed.
- **Plugins**, available: the plugins of the list at https://slidemage.org/plugins/, each
  with its summary, what it needs and what it contacts on the network. **Install**
  installs it. **Check for updates** on the Plugins heading fetches the list again and asks
  the repositories of plugins from GitHub; a plugin with a newer release gets **Update to …**.
  It says what it found under the heading, without scrolling the tab.
- **Install from file…**: a `.smplugin` file that is not from the list. A sheet
  warns that it is not from the SlideMage plugin list and runs with your rights,
  and shows its name, version and network lines. Nothing is installed until you
  confirm. A `.sha256` file named after the plugin (`name.smplugin.sha256`) beside
  it must match.

Changes take effect after a restart: plugins load once, before the window opens. A plugin can add Settings
tabs; AI services add sections to the AI tab.

### Safety

A plugin runs inside SlideMage with your rights. Plugins from the SlideMage list
are reviewed, and each download is checked against its SHA-256 from the list before
anything is installed. A plugin installed with **Install from file…** or **Add from GitHub…** is not
reviewed by SlideMage, so install only what you trust. Every archive is refused if
it has paths outside the plugin's folder, symbolic links or compiled files
(`.pyc`, `.so`, `.dll` and similar).

### Updates

The start-up update check also looks for newer releases of installed plugins from
the list, at most once a day, in the app's update mode (**File → Settings… →
General → Updates**, see [Releases and updates](#releases-and-updates)): *don't
check* means no plugin check; *ask* (the default) names the plugins with a newer
release in a dialog that stays until you answer (*Install now*, *Not now*, *Skip this
version*; *Not now* asks again the next day, a skipped version is not offered again);
*install automatically* installs them. A plugin's own **Update automatically** switch
on its row overrides the mode for that plugin. While the plugin behind the AI
assistant's route has an update waiting, the assistant says so under its switch, with
**Update…**. Updates take effect after a restart. A plugin run from a checkout is not
updated.

### Where plugins live

Installed plugins are in `plugins/<id>/` inside SlideMage's settings folder:
`~/.config/slidemage/` on Linux (or `$XDG_CONFIG_HOME`),
`~/Library/Application Support/SlideMage/` on macOS, `%APPDATA%\SlideMage\` on
Windows. The same folder holds `plugins/state.json` (the plugins switched off),
`plugins/catalog.json` (the last list, for offline use) and
`plugins/settings/<id>.json` (each plugin's settings). Caches go to the per-user
cache folder, not the project. Removing a plugin moves its folder to `plugins/.old/`,
which is deleted at the next start.

### For plugin authors

A plugin is a folder with a `plugin.toml` and a Python package named after its id,
hyphens replaced by underscores. Start from
https://github.com/stpalan/slidemage-plugin-template.

`plugin.toml` gives `id` (lower-case letters, digits and hyphens, 2 to 32
characters), `name`, `version` (x.y.z), `api_version = 1`, `requires_slidemage` (such
as `>=1.0`; see the Versioning section of `docs/PLUGIN_GUIDE.md`), `summary` (at most 120 characters), `author`, `homepage`, `license`,
and the lists `needs` and `network`, which the user reads before installing.
`activate(host)` receives the `Host` of `slidemage.plugin_api` (`API_VERSION = 1`)
and may register:

- `add_command(id, title, run, enabled)`: a palette command; `id` starts with the
  plugin's id.
- `add_menu_entry("deck", command_id)`: a Deck menu entry, the only menu open to
  plugins for now.
- `add_deck_settings_tab(...)`, `add_settings_tab(title, build)`: tabs in the Deck
  settings and Settings sheets.
- `add_sidebar_box(key, title, build, size="compact", when)`: a side-panel box. Only
  `"compact"` works for now.
- `add_render_priority(soon)`: renders a deck earlier in the background while
  `soon(deck)` is true.
- `add_slide_reference_check(check)`: tells SlideMage which of the plugin's data still uses a slide ID before
  SlideMage retires it (see the plugin guide).

The `add_*` calls work only inside `activate()`. The other services are
`cache_dir()`, `legacy_cache_dir()`, `settings()`, `run_in_background(work, done)`,
`insert_positions`, `insert_slides`, `edit_deck_text`, `deck_language`, `open_url`,
`open_deck_settings`, `log`, `debug_enabled`, `show_message`, and the widgets `Page()`, `Field()` and
`caption()`. The docstrings in `plugin_api.py` say what each does.

`log(message, level="info")` writes to SlideMage's log under the area `plugins.<id>`; `level` is `"debug"`,
`"info"`, `"warning"` or `"error"`. Warnings and errors always reach the error log, and debug and info lines only the
debug log while it is on (see [Logs and problem reports](#logs-and-problem-reports)). Check `debug_enabled()` before
building an expensive debug line. Keep user content and secrets out of your lines: only keys and tokens of known
shapes are masked.

The rules: import only `slidemage.plugin_api`, the standard library, PySide6 and
your own package; pure Python (compiled files are refused). `activate()` runs at
every start, so keep it quick and off the network: network work goes through
`run_in_background`. Callbacks run on the UI thread, and a `Deck` is a snapshot.

To run a checkout, set `SLIDEMAGE_PLUGIN_PATH` to the folder holding its
`plugin.toml` (several folders are separated by `:` on Linux and macOS, `;` on
Windows) and start SlideMage. It replaces an installed plugin with the same id.

`slidemage --self-test --plugins` checks the standard-library modules a plugin may
import and loads a minimal test plugin through the loader; the release build runs
it on every platform. It does not load your plugin: use the checkout method for
that. To list a plugin, submit it at https://slidemage.org/plugins/submit/.

## Project compatibility (since v5.29.0)

A newer SlideMage can change something a project depends on: a LaTeX command
is renamed, a file layout moves, a design is calculated differently. Every such
change is registered in `src/slidemage/compat.py` (one `Change` per change, added in
the same commit; a test fails a release with a `BREAKING:` paragraph in
`version.py` and no entry). When a project is opened, SlideMage compares the
registry with the version whose changes you have dealt with (kept in
`.slidemage/project.json`, key `compat`, so it follows the project to other PCs):

- Changes that **may stop the project compiling** or change a **file layout** open a
  dialog: **Update project** (runs the automatic fixes, after backing up every file it
  changes to `.slidemage/backups/<time>/compat/`; `decks/#workdeck.tex` included),
  **Show report**, **Not now** (nothing is recorded, so the dialog is back the next time
  the project is opened) and **Don't ask again** (remembered per change).
- Changes that only make slides **look different** never open a dialog; they are
  listed under Settings → Project → Project compatibility (**Mark all as read** stops listing them).
- A change with a detector is pending only while the detector finds something in the
  project, so fixing it by hand makes it disappear. Where no automatic fix exists, the
  report says what to do.
- If the project was last used by a **newer** SlideMage than the one running (a second
  PC with an older exe), a notice says so (**Not now** / **Don't ask again**);
  `highest_app_version` in `project.json` never goes down.

The **report** (`.slidemage/compat-report.md` and `.json`) lists every pending change
with file and line, what changed, how to fix it, and a ready-made prompt for an AI tool.
From the command line, without a window:

    slidemage --check-project --project <folder> [--fix] [--json]

prints the report, exits with 1 if something may break, and with `--fix` runs the
automatic updates first. A migration is plain planning (`migrate(root)` returns the new
bytes of each file to rewrite, or `None` for a file to remove, so a rename is both),
idempotent, and written all or nothing, with line endings kept.

The framework's old name was "Slidemaster". The change `slidemage-names-and-setup-layer`
(`src/slidemage/compat_names.py`) renames the project's `Slidemaster_preamble_<key>.tex`
to `SlideMage_template_<key>.tex`, `Slidemaster_project_macros.tex` to
`SlideMage_project_macros.tex` and `Slidemaster.bib` to `SlideMage.bib`, and rewrites the
names inside decks, templates and `.latexmkrc` files. The environment variables are now
`$SLIDEMAGE_LATEX` and `$SLIDEMAGE_PROJECT`; the old names are no longer read, and a
variable still set under its old name is reported once in the log and in this sheet.

The first registered change is not a breaking one but the worked example of a
migration (`src/slidemage/compat_bibliography.py`, v5.32.0): course decks that carry
their own copy of the house citation format get it replaced by `\SMUseBibliography`,
and the format is written into the deck's template file. It only touches decks whose
copy is the house format line for line, leaves variants alone, and waits until the
framework next to the project has the new command.

## Deck snapshots (since v5.33.0)

A snapshot is a self-contained copy of a deck that compiles exactly as the deck
compiles today, whatever later happens to the project, the framework or SlideMage.
**Deck settings → General → Maintenance → Create snapshot…** (also `Ctrl+K`) takes one or more decks (each gets its own
snapshot; they are made one after the other), **Folder** or **.zip file**, and whether
to **include the LaTeX package files** and **the SlideMage app**. Archiving a deck asks
first: **Snapshot, then archive** / **Archive only** / Cancel (the snapshot uses the
dialog's last settings and is taken before the deck moves).

An archived deck keeps the last saved version of each of its slides, in every language, so later edits do not reach
it, and the slides of the topic blocks it links are written into it (its images, theme and macros are not kept: only a snapshot does that). A version an archived deck uses cannot be
overwritten. **Deck → Archived decks…** lists the archived decks, each with its archive date (estimated for a deck
archived before SlideMage recorded it), its slides and their versions, and its snapshots, and filters them by tag; from there you open or
unarchive a deck or create a snapshot of it. While decks archived by an older SlideMage still change with their slides, **Keep slide versions…** there
(also **Deck → Keep slide versions in archived decks…**) keeps the current saved versions in all of them. **Deck → Unarchive deck…** moves the deck back and asks for each slide whether the deck keeps the archived
version or uses the latest one, and for each block whether it is linked again.

Snapshots go to `<project>/snapshots/`, named `<deck>_<YYYY-MM-DD>_<HH-MM>` (folder) or
`….zip`; a deck can have any number of them. When the selected decks already have
snapshots, SlideMage asks once per run whether to delete them: they go to the Recycle
Bin, and only after the deck's new snapshot has been made and checked. `snapshots/` is
added to the project's `.gitignore` (binary copies of files git already has).

What a snapshot holds:

    render.bat, render.sh, README.txt
    snapshot.json        manifest: every file with its hash, the TeX and SlideMage versions
    reference-pdf/       the PDFs compiled when the snapshot was taken
    SlideMage/latex/     the framework, copied whole
    <project>/           the files the deck uses, at their usual paths
    texmf/, app/         optional (see above)

Which files a deck uses is decided by compiling it: every version (and the presenter
PDF) is compiled with latexmk's `-recorder`, and everything the compile read is copied
-- project files and the framework; the TeX distribution's files (and the fonts the
PDFs embed) are recorded with version and hash, and copied only with "Include LaTeX
package files". `SOURCE_DATE_EPOCH` fixes the PDF dates, so rendering the snapshot later reproduces
the reference PDFs. Then the snapshot is rendered from its own folder: every file that
compile reads must lie inside the snapshot (or the TeX distribution), and every page
must equal the reference PDF -- otherwise the snapshot is discarded and the log says
why. That doubles the compile time; a large deck takes a while, on the compile slot.

Versions that are already current aren't compiled again (since v5.34.0). After every
successful whole-deck compile SlideMage records, in `.build/compile-records/<jobname>.json`,
the SHA-256 of every file the compile read (latexmk's `.fls`, plus the `.bib` files from
biber's `.blg`), of its settings (the wrapper: version, presenter,
appendix), the TeX engine version, and the published PDF's path
and hash. A snapshot checks each version against its record: if nothing changed and the
PDF is still the one published, that PDF is the snapshot's reference; otherwise the
version is compiled, and the log says why ("1aa-EN-...-current.tex changed", "no compile
on record", ...). Only the verification render then runs. A compile during which one
of its files changed, or whose bibliography failed, is not recorded; "Remove temp files"
keeps the records. `--recompile` ignores them.

The same records spare needless compiles from **Compile deck**: when a version
hasn't changed since its last compile, and that PDF is still where this compile would
put it, SlideMage asks first -- **Compile anyway**, **Skip unchanged** (the default) or
Cancel.

A snapshot's `<project>/` folder can be opened in SlideMage as a project: a line above
the workspace says it is a snapshot, SlideMage never changes it by itself (no compatibility
migrations, no framework or manual updates, no `project.json` bookkeeping), and compiles
use the snapshot's framework and PDF dates, with PDFs in its own
`pdf/` (its `\deckoutputfolder` paths belong to the original project). Edits made there
do change the snapshot. From the command line:

    python -m slidemage.deck_snapshot create <deck> [<deck> ...] [--zip] [--texmf] [--with-app] [--delete-old]
    python -m slidemage.deck_snapshot verify <snapshot folder or .zip>
    python -m slidemage.deck_snapshot list

The TeX distribution itself (engine, format, packages) is the one thing a snapshot
cannot freeze: a much newer MiKTeX may render it differently. The reference PDFs keep
the deck as it was in any case, `verify` lists which TeX versions differ, and the
copied package files in `texmf/` record the exact originals.

## Directory layout

**What a compile reads, in order** (since v10.14.0; the manual's slide 1im draws it). A deck
`\input`s one template, `SlideMage_template_<key>.tex`, and nothing else of the framework. The
template `\input`s `SlideMage_setup.tex`, which loads the layout profile
`SlideMage_layout_<profile>.tex` (fonts and their metrics; `fira` unless the template says
`\newcommand{\SMLayoutProfile}{...}` before the setup layer), then the beamer theme
`beamerthemeSlideMage.sty` (the look), then defines the **catalog**: every setting a template may
change, with its default. The template then changes what it wants (colors, logo, any catalog
length or macro with `\setlength`/`\renewcommand`) and `\input`s `SlideMage_base.tex`, which
derives every computed value from those settings, defines the frames, the slide commands and the
layout rules, and loads `SlideMage_alt.lua` (image descriptions) and `SlideMage_measure.lua` (the
automatic Top Margin, `\SMFit`), then loads the project's own `SlideMage_project_macros.tex` when the project has one (a template
needs no line for it; since v0.12.0 an old `\input{SlideMage_project_macros}` in a template is skipped, the
file is read once). The base then loads the citation format the catalog's `\SMCitationFormat` names (since v0.13.0;
`default`, the house format, unless a template sets another), so a template needs no line for it; an old
`\input{SlideMage_bibliography_default}` in a template still works. Back in the deck come its own settings (`\FooterText`, the deck
version block, `\SMUseBibliography`) and, after `\begin{document}`, the slides, each `\slide{}`
reading `slides/<id-slug>-current.tex` (or a frozen version). A file of the project with a
framework file's name wins over the framework's (the project folder comes first on the TeX
search path): a project can ship its own template, layout profile or even its own copy of the
SlideMage template. **To make a template**, copy `latex/SlideMage_template_grayscale.tex` (a
template that sets many catalog settings, each with a comment) or `latex/SlideMage_template_slidemage.tex`
(which sets almost none) into the project as `SlideMage_template_<key>.tex`, add a `% SlideMage template name: ...` line, and
set between `\input{SlideMage_setup}` and `\input{SlideMage_base}` what you change from the
catalog (read `SlideMage_setup.tex`: each setting has a one-line comment). Pick a layout profile
or ship your own, but never set one of a profile's values in a template; for a new font, see the
recipe under `SlideMage_layout_lmsans.tex` below. The optional theme features (mini frames,
progress bar, divider frames, watermark) are switched on in the template too; the end of
`SlideMage_setup.tex` lists their commands, and `tests/fixtures/template_stress/decks/stress.tex`
shows them all on.

- `beamerthemeSlideMage.sty` — the beamer theme (since v10.1.0): a pruned and
  renamed fork of Romain Noël's Gotham theme v1.2.5.a (LPPL 1.3c; the file's header
  states the changes and points to the unmodified original). `SlideMage_setup.tex`
  loads it, decks never name it. It holds the color roles,
  the frame title and footline templates, since v10.2.0 also the logo macro and frame
  title hook, the footnote template, the block templates and the itemize bullets
  (`SlideMage_base.tex` no longer replaces them), and four optional features that are off
  until a template switches them on (mini frames, progress bars, automatic
  divider frames, a watermark — see the end of `SlideMage_setup.tex`). Since v10.3.0
  it sets font *sizes* only; the font files come from the layout profile below.
- `SlideMage_layout_fira.tex` — a **layout profile** (since v10.3.0): everything that
  depends on the font. It loads Fira Sans Light (with its weight mapping: Regular
  is the bold) and Fira Mono, defines `\SMCodeFont`, `\SMInlineCodeFont` and
  `\SMCardHeadingFont`, keeps the math in Computer Modern, and gives the metrics
  the framework measures against: `\SMFontAscender` (0.935 em; used only where
  the loaded font gives none: SlideMage reads it from the font and hands it, with
  the Top Margin, to `SlideMage_measure.lua`), `\SMLinespread` and `\SMParskip`.
  Besides the fonts and their metrics it holds three numbers measured against this font, the
  pull-ups of the frames the automatic Top Margin does not manage (`\SMContentTopShift`,
  `\SMColumnsTopCorrection`, `\SMColumnsTTopCompensation`). Everything else it held until v10.7.0 is
  read from the font where it is used, or is a hook of the catalog, since v10.8.0: the footer text's drop
  (the frame number's ink centered in the footer box, from the digits' glyph boxes), the box of the label
  of the lettered and numbered lists (`\SMLabelItemWidth`, the widest of a) to c) and 1) to 9) in the list's
  font, with the gap `\SMLabelItemGap`), the numeral column of a nested enumerate (the widest numeral plus
  `\SMEnumerateNestedSlotExtra`, then `\SMEnumerateNestedLabelGap`), the footnotes' offset
  `\SMFootlineVOffset` (their descenders `\SMFootnoteFooterGap` above the footer box) and the section
  frame's four corrections (the frame places its title by the title's own box, with
  `\SMSectionframeTitleGap`). A template does not change a profile; it picks one or ships its own.
  A template picks its profile before it loads the setup layer,
  `\newcommand{\SMLayoutProfile}{name}` (`fira` if it says nothing), and
  `SlideMage_setup.tex` inputs `SlideMage_layout_<name>.tex`. A project can keep a
  profile of its own next to its templates; the TeX search path finds it, and
  Export LaTeX takes it along.
- `SlideMage_layout_lmsans.tex` — the second **layout profile** (since v10.6.0): Latin
  Modern Sans and Latin Modern Mono, which every TeX distribution has, so decks set
  in it compile on a machine without the Fira fonts. A template uses it with
  `\newcommand{\SMLayoutProfile}{lmsans}` before `\input{SlideMage_setup}`. It defines
  everything the Fira profile defines, with numbers measured for Latin Modern Sans. Its
  ascender is read from the font (0.806 em). Where the title bar ends
  (`\SMTitleBarBottomAlign`, 22.17pt with this font against Fira's 25.32pt), the
  overlay coordinate `\SMContentTopAlign` and the right edges of the footer and the
  footnotes are derived by `SlideMage_base.tex` from the template's hooks and the font
  (since v10.7.0); a template or a profile that sets one of those four names gets an error, as it does for
  the names of v10.8.0 (\SMFooterTextDrop, \SMFootlineVOffset, the label and numeral boxes, the section
  frame's corrections).
  *Recipe for a new profile:* (1) run `python tools/calibrate_font_profile.py --profile <name>
  --new --text-regular <file> --text-italic <file> --text-bold <file> --text-bold-italic <file>`
  (and `--mono ...` for a code font other than Latin Modern Mono): it writes
  `latex/SlideMage_layout_<name>.tex` with those fonts and the ascender it reads from them
  (or copy `SlideMage_layout_fira.tex` by hand and change the fonts), (2) it then compiles the
  calibration deck of `tests/fixtures/template_stress/` with the profile under the SlideMage
  template, measures the PDF and checks each derived value against the geometry its hook asks
  for, and lists any text font on the pages that is not the profile's; run it again without
  `--new` after a change until every line says `ok`, (3) compile the calibration deck with a
  template that picks the profile (`--template <key>`) and run `tools/check_layout.py` on the PDF
  (it reads the margins, the ascender and the title bar's bottom edge from the PDF, so a template
  with other margins is checked against its own), adjust until the report is clean.
- `SlideMage_layout_lmroman.tex` — the third **layout profile** (since v10.18.0): Latin
  Modern Roman, LaTeX's own serif text face (Computer Modern in its OpenType form), with Latin
  Modern Mono for code. The first serif profile and the first written by the tool alone
  (`calibrate_font_profile.py --new`). Beamer sets a frame in its sans family, so a serif
  profile names its font as `\setsansfont` (and `\setmainfont`). The grayscale template uses it.
- `tests/fixtures/template_stress/` — a **test project**, never offered by the app (it
  is neither in `example/` nor in `latex/`): the template `SlideMage_template_stress-test.tex`,
  which picks `lmsans` and sets every hook of the catalog to a clearly different value,
  the calibration deck (`decks/calibration.tex`: every frame type, every list depth and
  kind, columns, blocks, footnotes) and a small deck with the optional theme features
  switched on. A test checks that the template sets every hook of the catalog, that every
  hook is read by the base or the theme, and that the shipped templates set catalog names
  only.
- `SlideMage_setup.tex` — the setup layer and hook catalog (since v10.0.0):
  loads the beamer theme (decks never name it) and defines every setting a
  template may change, each with its default and a comment — the `c_*`
  palette (SlideMage's own colors), the role colors (`\SMBulletColor`,
  `\SMTitleBoxColor`, ...), `\SMInstituteLogoPath`, `\SMLogoHeight`, the Top Margin
  (`\SMTopMargin`), the title-bar paddings (`\SMFrametitleRightPadding`, ...), and since v10.4.0 every
  other design value: text margins, footer and footnote sizes and spacing, block margins, title,
  section, quote and progress-strip frame sizes, list spacing ratios, image border width, code size.
  It also inputs the layout profile. The one file a template author reads.
- `SlideMage_base.tex` — the framework's shared layer, loaded by every
  template after its settings: it derives the computed values from the catalog
  (the title-frame box width, the logo width, the content bottom, ...; it never
  sets a catalog setting itself), and defines the footer (course name + slide ID + frame number), the
  `\slide{}`/`\slideversion{}` loading commands (and their student-version-
  excludable counterparts, `\omitslide{}`/`\omitslideversion{}`), the
  `standardframe` layout, and the special-purpose frame types built on
  top of it (title slide, section overview, quote, figure-only,
  presenter-attention — see "Special frame types" below). Institution-
  agnostic: everything here refers to colors, logos and layout values only
  through the catalog's names, which the template below may have changed.
- `SlideMage_citation_default.tex` — the house citation format (a file of its own since
  v10.14.0, renamed from `SlideMage_bibliography_default.tex` in v0.13.0): biblatex options
  and the bibliography's look. A citation format is a file `SlideMage_citation_<key>.tex`;
  the catalog's `\SMCitationFormat` (default `default`) names the one the base loads, a
  template or a deck may set another (an installed citation package,
  `docs/CITATION_PACKAGE.md`), and a deck turns citations on with `\SMUseBibliography`.
  `SlideMage_bibliography_default.tex` stays as a one-line file that loads it.
- `SlideMage_template_<name>.tex` — a template, a thin institution layer (SlideMage's own is
  `latex/SlideMage_template_slidemage.tex`, below):
  `\input{SlideMage_setup}`, then the settings it changes from the catalog
  (the `c_*` color palette, `\renewcommand{\SMInstituteLogoPath}{...}`, the
  logo height and title-bar paddings with `\setlength`), followed by
  `\input{SlideMage_base}` and its citation format. A template is colors, a logo, a
  layout profile (the default `fira` here) and whatever catalog settings it changes;
  nothing else. A deck picks its institution by `\input{}`ing
  this file (never the base file directly). A template for your own
  institution follows exactly this same pattern with its own colors/logo and
  nothing else different; the repository ships no institution's template, so add
  yours the same way: copy SlideMage's template, swap the `c_*` colors and
  `\SMInstituteLogoPath`, keep the leading `\input{SlideMage_setup}` and the
  trailing `\input{SlideMage_base}` line. A template only changes catalog
  settings (`\renewcommand`, `\setlength`, `\definecolor`), so a misspelt
  name is an error rather than a silent no-op.
- `latex/SlideMage_template_slidemage.tex` (with `latex/slidemage-logo.pdf`)
  — the generic **SlideMage template** (since v5.7.0; part of the framework
  since v5.9.0), for decks that don't belong to an institution: the
  SlideMage logo (a vector copy of the app icon), dark title and footer
  boxes with white text (the splash screen's `#1e1e1e`), the app's button
  blue `#0066cc` as highlight color (bullets, image borders, table rules)
  and the app's other colors as the `c_*` palette, each pair the framework
  combines checked against WCAG 2.1 (see the file's comments). Same
  structure as any institution's layer, but in `latex/` rather than in a project:
  every project finds it on the same search path as
  `SlideMage_base.tex`, so any deck can select it with
  `\input{SlideMage_template_slidemage}` without a copy of its own (a
  project's own copy would win). SlideMage keeps its previews apart from
  the institutions' (template name "SlideMage"); the manual,
  `decks/slidemage-manual.tex`, is the demo deck in it.
- `latex/SlideMage_template_grayscale.tex` — the **grayscale template** (since v10.18.0),
  a second look that ships with SlideMage and the starting point to copy for a template of your
  own: Latin Modern Roman (the `lmroman` profile), grays only, en dashes as bullets, numbered
  footnotes, a taller title bar and footer, more room around the SlideMage logo and wider
  margins, all of it through catalog settings with a comment each. The regression harness
  compiles the manual under it too (`tools/framework_regression_repo.json`).
  **Default render template** (since v5.8.0): a slide rendered outside a
  deck -- the Source view's Render menu and the Preview, tikz
  illustration renders -- uses the template chosen under Settings → General
  → Slide rendering, which lists every template a deck of the project can
  find: the project's own `SlideMage_template_<name>.tex` files plus the
  framework's SlideMage template. Out of the box that is the SlideMage
  template; if it can't be found, the first other template there is.
  A deck's own renders always use the deck's template.
- `slides/` — one set of files per slide, named by a permanent, opaque ID
  (see below). This is where actual slide content lives.
- `media/` — images referenced from `slides/` (charts, chapter logos,
  Midjourney illustrations, etc.), named `<type>-<slug>[-cropped].<ext>` so
  the kind of image is obvious from the filename alone — `chapter-logo-...`,
  `midjourney-...`, `chart-...`, `photo-...`, `screenshot-...`.
- `snippets/` — small LaTeX source files a slide shows as code with
  `\SMCodeFile{snippets/<slide id>-<n>.tex}` (the SlideMage manual's code
  panels; see "Layout helpers").
- `media/alt-text.json` — the store for everything about every image in the
  project: role (`decorative`/`informative`), confirmation status, short/long
  description, a default takeaway, and per-slide state (which slides use it,
  each with its own takeaway override and reviewed stamp). Edited through
  SlideMage's Images page. See "Screen-reader accessibility" below.
- `media/alt-text.csv` — a **generated** compile-time projection of the JSON
  store above (image, role, status, short alt only), rewritten automatically
  every time the store saves. Exists only because `SlideMage_alt.lua` reads
  it directly at compile time with a hand-rolled CSV parser and LuaTeX has no
  JSON library — never hand-edit it, and don't be surprised to see it change
  on every save; it is derived, the same as `transcripts/` below.
- `SlideMage_alt.lua` — the compile-time half of the alt-text system: parses
  `media/alt-text.csv` and tells the `\includegraphics` wrapper in
  `SlideMage_base.tex` what to do with each image. In its own file
  rather than inline in `\directlua{}` because TeX tokenizes that argument
  first, so a `%` in a Lua string pattern would silently truncate the line.
- `transcripts/` — generated accessible transcripts (Markdown + HTML), one per
  deck and student version. Gitignored: it is derived from the deck, the
  slide files and `media/alt-text.json`, and is regenerated on demand.
- `slide_previews/` (in this computer's SlideMage cache folder, `projects/<project id>/previews/`, not in the project) — two PNGs per slide per institution template
  (`<bare id>-<TemplateName>-<width>-<height>.png`, e.g.
  `22s-MyUniversity-1920-1080.png` and `22s-MyUniversity-304-171.png` — bare id
  first, to sort/glob-match by slide before institution), refreshed as
  a side effect of any compile that touches that slide, for one deck via
  **Deck settings → General → Maintenance → Rerender all**, or for the whole project via
  SlideMage's "Update slide previews" (Project → *Maintenance tasks…*). A best-effort cache for
  SlideMage's own Preview view and slide-list thumbnails, not a
  guaranteed-fresh one. Never synced with the project; an older `.previews/` is moved there when the project opens.
- `.previews/render-results/` — verified per-view/group preview artifacts, dependency
  evidence, small thumbnails and display history. The pane, list and deck refresh
  share these results.
- `projects/<project id>/page-images/` (cache folder, beside `previews/` and `render-store/`; earlier versions kept the three in `preview-cache/`, `previews/` and `render-store/`, moved once on first use) — bounded cache of additional PDF page ranges and
  resolutions used by comparisons and inspection tools.
- `slide_ids.csv` — registry of all slide IDs in use, so new IDs never collide.
- `.scripts/R_Slidemaster/inst/templates/slide-template.tex` — the starter
  template a brand-new slide is seeded from. The original project mints new
  IDs and scaffolds files from an R package at this same path
  (`RSlidemaster`, not included here); this copy doesn't need R at all —
  SlideMage's own `slide_ids.py` reimplements the same ID-minting logic in
  pure Python and reads this one template file directly, keeping only its
  path (not the rest of the R package) so neither side needs to change.
- `decks/` — one `.tex` file per real course/talk deck, each pulling in
  whichever slides it needs from `slides/`. This copy has only the demo
  deck below; a real project accumulates one file per course/talk here
  (e.g. `t-Uni-FM2-2027s.tex`), plus `decks/#workdeck.tex`, a single,
  reusable, throwaway scratch deck for quick iteration on whichever slides
  are currently being worked on, without recompiling a whole real deck.
- [SlideMageCommands.md](docs/SlideMageCommands.md) — concise reference for core
  functionality, including the deck version system for instructor/during-course/
  after-course decks.
- `src/slidemage/` — SlideMage, a PySide6 (Qt) app: one workspace per deck
  (slide list, Preview/Source/Split/Details, side panels, an AI assistant)
  for compiling decks (any combination of instructor/during-course/
  after-course, whole deck or one PDF per chapter), for archiving a finished
  deck's `.tex` file into `decks/archive/` while keeping it compilable, and
  for describing images and generating accessible transcripts. Install with
  `pip install -e .`, start with `slidemage`; see
  [docs/SlideMage.md](docs/SlideMage.md) for how it works.
- `decks/slidemage-manual.tex` — the SlideMage manual: how SlideMage
  works, and a working demo of every frame type and feature, compiled in
  every deck version (since v5.16.0; it replaced the `test.tex`/
  `test-student.tex` demo decks and the `ZZ*` demo slides). See "Getting
  started" in [PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md).

A deck for a specific course or talk is a `.tex` file in `decks/`, e.g.:

```latex
\documentclass[aspectratio=169]{beamer}
\input{SlideMage_template_slidemage}
\newcommand{\FooterText}{KS Financial Markets | Stefan Palan | 2027s}

\begin{document}
	\slide{k7f-EN-Standard-content}
	\slide{...}
\end{document}
```

Relative paths inside `SlideMage_template_slidemage.tex` (and `\slide{}`'s own
`\input{slides/...}`) assume the project root as the working directory. Every
deck lives one level down, in `decks/`, so needs two extra lines right after
`\documentclass` so it can *also* be compiled from inside `decks/` itself,
not just from the root:

```latex
\makeatletter
\def\input@path{{../}}
\makeatother
\graphicspath{{../}}
```

This adds the project root as a *fallback* search location — tried only if
the plain relative path isn't found relative to wherever the compiler was
actually invoked from — so every `\input`/`\slide{}`/`\includegraphics`
call throughout `SlideMage_template_slidemage.tex` and the slide files themselves
(not just the deck file's own `\input{SlideMage_template_slidemage}`) resolves
correctly either way, with no changes needed to any of those other files.
`decks/slidemage-manual.tex` has this already; copy it into any new deck under `decks/`.

Each `\slide{...}` call pulls in one slide file from `slides/`, so the same
slide can be reused across multiple decks (e.g. a definition slide used in
both a lecture and a research talk) without copy-pasting content.

## Compiling

Compile with `lualatex` — the SlideMage theme loads Fira Sans via `fontspec`,
which plain `pdflatex` can't handle. This fails *silently* under `pdflatex`:
instead of erroring, it falls back to Computer Modern, which can subtly
mis-render things (e.g. a literal `|` in `\FooterText` came out as an em
dash under the wrong engine, with no warning). Also compile twice — see
"Title bar and logo" below for why.

`xelatex` was previously listed here as a supported alternative, but never
actually was: slide content uses Unicode math comparison characters (e.g.
`≤`) directly, which plain `xelatex` doesn't handle out of the box (`! LaTeX
Error: Unicode character ≤ (U+2264) not set up for use with LaTeX`) --
discovered only once someone actually tried compiling with it, not caught by
anything before that. `lualatex` handles these natively, and the project has
settled on it as the one supported engine rather than chasing xelatex
compatibility for its own sake.

### Compiling without TeXstudio (SlideMage)

`slidemage` compiles any deck via `latexmk` directly, through the workspace's
**Compile deck** button and its menu rather than a hand-edited `DECKS=` line -- see
[docs/SlideMage.md](docs/SlideMage.md) for the full picture. It
exists specifically so compiling doesn't depend on TeXstudio's own local
settings at all (see "TeXstudio setup" below for how much those drift
between machines); its own correctness only depends on files committed to
this repo (`.latexmkrc`, the magic comments), plus whatever's on the
machine's normal PATH, so it behaves identically on any PC without
per-machine setup.

This project previously had a `compile-all.bat` for the same command-line
purpose (plus a `compile-all-versions.bat` for compiling all three deck
versions in one go) -- both retired once SlideMage covered the same
ground with an app on top, and neither is needed alongside it.

Two non-obvious things `src/slidemage/compiler.py` does, both confirmed
necessary by hitting the failure directly rather than assumed (carried over
from those retired scripts, which hit the same two problems first):

- **Windows/MiKTeX only:** prepends Git for Windows' `usr\bin\` (wherever
  `where git` says Git is installed) to `PATH` before running `latexmk`.
  MiKTeX's `latexmk.exe` is a thin launcher that shells out to a real Perl
  interpreter, which isn't bundled with MiKTeX itself; the only `perl.exe`
  this project has ever found on either Windows machine is the one bundled
  with Git for Windows, under a folder (`usr\bin\`) that Git's own
  installer does *not* add to the system PATH (only `cmd\` and
  `mingw64\bin\` are) -- so a plain `latexmk` call from a fresh
  `cmd.exe`/PowerShell process (unlike from TeXstudio or Git Bash, both of
  which have a working Perl some other way) fails outright with "MiKTeX
  could not find the script engine 'perl'". On Linux this code path is a
  harmless no-op: it looks specifically for a `perl.exe` file, which never
  exists there, so nothing is prepended -- fine, since TeX Live's own
  `latexmk`/`perl` are already on PATH regardless.
- Checks each deck's own `.build\<jobname>.log` for an actual fatal error
  (a line starting with `!`) rather than trusting `latexmk`'s own exit code.
  A genuinely from-scratch compile of a large deck (measured on the
  since-retired `t-Uni-FM2-2027s-preview.tex`, whose role `#workdeck.tex`
  now fills)
  (deleting every existing build output first, not just an incremental
  recompile) has `lualatex` return a nonzero exit code on *every* pass, from
  harmless Fira-Sans font-shape-substitution warnings unrelated to whether
  the compile actually converged (confirmed directly: the `.aux` file
  stabilizes byte-for-byte after enough passes, and the resulting PDF is
  correct and complete) -- so exit code alone can't distinguish a real
  problem from this deck's normal cosmetic warnings, but scanning the log
  for an actual `!`-prefixed error can, and is confirmed to read clean on
  this same compile.

### Compiling only some pages (since v5.34.0)

In the arrow menu of **Compile deck**, **Pages of the selected slides** takes the slides
selected in the slide list, and **Pages by number…** the numbers printed in the slide
footers, e.g. `4, 5, 7-10, 15`. The view being compiled (or the presenter PDF) then
compiles only those slides, each slide whole with all its reveal steps, numbered exactly
as in the whole deck. It builds on the version's last whole-deck compile (`src/slidemage/partial_compile.py`):

- that compile's PDF says which slide each number is, and its auxiliary files (kept in
  `.build/compile-records/<jobname>/`, see "Deck snapshots") supply the contents slide,
  chapter agendas, citations and links of the whole deck;
- the deck is compiled without the other slide calls, with the frame and page counters
  set before each kept slide, in two single passes;
- with **Pages replace theirs in the full PDF** (Build settings, on by default) the new pages
  are drawn onto the old ones in that PDF -- bookmarks and links into them keep working,
  links on them are re-targeted. Otherwise they go to `<pdf>-pages-<numbers>.pdf`.

A slide whose number of pages changed (an added `\pause`) can't be swapped in place: its
pages go to the separate file, and the log says to compile the whole deck. A page compile
is refused when there is no whole-deck compile on record (compile the whole deck once
with v5.34.0 or later), when the deck file changed in its preamble or before the end of the
last slide asked for since that compile (a slide added, moved or removed there shifts the
numbers after it; changes further down are fine -- the record keeps a copy of the deck file
as compiled, since v5.35.0), or when the PDF was changed. Each version gets the slides with
its own reveal steps. It doesn't update other pages
that show something of the changed slides (a new title in the contents slide, an
appendix thumbnail); the log lists slides that changed but weren't asked for.

Before an ordinary compile, SlideMage asks when a version hasn't changed since its
last compile (see "Deck snapshots").

Every PDF of one click on **Compile deck** carries the moment of that click in its PDF info
dictionary (`/SlideMageRun`; a page compile that swaps pages in stamps its own). **Open
latest PDF** (`Ctrl+K`) opens the deck's usual PDF -- the instructor version, or
another one chosen in the **Deck settings** ("Open pdf opens", stored as
`%% SlideMage open PDF: <version>` in the preamble) -- unless a newer PDF of the deck comes
from a later click (or carries no stamp, i.e. predates v5.34.0); then it asks which one to
open.

### Custom output folder (`\deckoutputfolder`)

Every compiled PDF lands in the shared `pdf/` folder by default, named
`<deck>-<version>.pdf`. A deck can redirect its own compiles elsewhere —
straight into a specific teaching folder, per semester or per course —
by declaring `\deckoutputfolder` near the top of its own preamble
(before `\begin{document}`; it's a real, inert macro SlideMage's own
`deck_scan.py` reads directly out of the source text, never expanded by
LaTeX itself, so it's harmless in a plain TeXstudio/`latexmk` compile
too):

```latex
\deckoutputfolder{D:/Teaching/IA2 2026w}                    % every version
\deckoutputfolder[instructor]{D:/Teaching/IA2 2026w/Instructor}
\deckoutputfolder[during-course]{D:/Teaching/IA2 2026w/Students}
\deckoutputfolder[presenter]{D:/Teaching/IA2 2026w/Instructor/Presenter.pdf}
\deckoutputfolder[transcript]{D:/Teaching/IA2 2026w/Transcripts}
```

- Forward slashes required, same reason every other path in this
  project's own `.tex` files already uses `/` (a LaTeX brace argument,
  and `\` has its own meaning there).
- The bare (no `[version]`) form is the fallback for any version with no
  more specific line of its own — write only that one line to send every
  version to the same folder.
- **`[presenter]`** — a presenter compile's own `.version` is already
  "instructor" (it always uses full, unrestricted content), so without
  its own key it would otherwise silently share the plain instructor
  PDF's own folder/filename with no way to tell them apart. Falls back to
  `[instructor]`, then the bare form, if not declared on its own.
- A relative path resolves against the project root
  (`D:\Cloud\Slides`), the same base every relative
  `\includegraphics` path in this project already resolves against.
- When configured, the compiled PDF goes **only** to that folder, not
  also to `pdf/` — auto-open and the compile log both follow the real
  destination.
- A commented-out `\deckoutputfolder` line (`% \deckoutputfolder{...}`) is
  correctly ignored — it doesn't apply just because the text is still
  present in the file.
- If the path itself names a full file rather than a folder (has a file
  extension, e.g. `D:/Teaching/IA2 2026w/Handout.pdf`), that exact
  filename is used for the generated output instead of the usual
  `<deck>-<version>` naming. A PDF of a single chapter adds the chapter
  (`Handout-02-Risk.pdf`), so it never replaces the whole deck's PDF.
- `[transcript]` is for **Generate transcript**'s own output (see
  "Accessible transcripts" below); with no `[transcript]` line of its
  own, a transcript falls back to the deck's bare `\deckoutputfolder{...}`
  (its "every output" fallback, same as any PDF version without a more
  specific line), not straight to `transcripts/` — declare `[transcript]`
  only if transcripts genuinely need to land somewhere else. A
  full-filename override here names one shared stem for both the `.md`
  and `.html` file it writes.

### Exporting to PowerPoint

**Export PPTX…** (Deck menu) compiles the open deck (instructor version)
and writes a real `.pptx` next to its PDF in `pdf/`. Every beamer overlay/reveal step belonging to one
`\slide{}` call is stacked full-page onto a *single* PowerPoint slide
(topmost = first reveal step) instead of getting its own slide, with each
image but the last given a click-triggered "Fade" ("Verblassen") exit
animation that peels it away to reveal the one underneath. This exists so
PowerPoint's own recording/presenter tools can be used with a SlideMage
deck, since PowerPoint can't open a compiled PDF directly -- and since
PowerPoint's ink annotations paint in a layer above everything on a slide,
an annotation drawn during a live recording stays visible across that
slide's own later reveal steps instead of disappearing when the deck
advances past it. Built via the `python-pptx` package
(`src/slidemage/pptx_export.py`) -- the one other deliberate exception to
this project's stdlib-first dependency policy, alongside PyMuPDF.
python-pptx itself has no animation API, so the click-triggered timing is
hand-assembled OOXML, verified directly against a real PowerPoint
installation (see the module's own docstring for how).

### Exporting as LaTeX

**Export LaTeX…** (Deck menu, under Export ▸) writes the open deck as a folder that
compiles on its own, on a machine that has only a TeX distribution: pick a folder, and SlideMage
creates `<deck name>-latex/` in it (asking before it replaces one that is already there). The folder
holds the deck at its top level, the slides it uses under `slides/`, only the images those slides use
under `media/`, and everything else the build reads: the institution template and
`SlideMage_base.tex` with the theme files, logos and schemes they name, the `.bib`, the
code files of `snippets/` and the image descriptions. Build it with `latexmk <deck name>.tex`; the
`.latexmkrc` in the folder selects LuaLaTeX. A file the deck names that the project does not have is
listed in the Log (and counted in the toast); the rest is exported anyway. It copies the sources, so
it needs no compile and no LaTeX on the machine that exports; a deck snapshot, by contrast, freezes
what a real compile read.

### Deck tags (`\decktags`)

SlideMage's deck switcher (top left) groups decks under headings -- by default the
workdeck on top, then "Course decks", "Research presentations", "SlideMage manual"
and "Test decks"; the archived decks are in **Deck → Archived decks…**. Which groups a deck is in is
decided by its own tags, never by its filename:

```latex
\decktags{test}
```

placed just before `\begin{document}` (after the preamble `\input{}`, which
defines it as an inert no-op like `\deckoutputfolder`). A deck may be in
several groups (`\decktags{course,workshops}`) and is then listed the same way
under each of them. Set the tags from SlideMage rather than by hand: **Tags…**
in `Ctrl+K`, or the group checkboxes in the **Duplicate deck…** and
**New deck…** sheets.

The groups belong to the project and are stored under `"deck_groups"` in
`.slidemage/project.json`, so collaborators see the same ones. A project starts
with `work` (pinned to the top, no heading), `course` (where decks without a
group go), `research` and `test` (no slide list, no background previews).
**Settings → Project → Deck groups** (also **Edit groups…** in the Tags sheet)
adds groups, renames their headings and labels, reorders the switcher's sections,
moves those roles between groups, and removes any group, built-in ones too.
Removing a group whose tag decks carry offers to move those decks to another
group, take the tag off them, or leave it in the files. A deck whose tags name
no group goes to the group marked for that, or to "Other decks" if there is
none; tags no group knows are listed under "Found in decks", where they can be
added as groups. Other tags are allowed and left alone.

The SlideMage manual (`decks/slidemage-manual.tex`) carries a fifth group
tag, `manual` (since v5.18.0): it always sits in its own "SlideMage manual"
section (above the test decks), wins over any other group tag, is never offered in
the Tags or Duplicate sheets, and **Tags…** is disabled for the manual -- the
manual can't be moved into another group by accident. A copy made with
**Duplicate deck…** starts out as a course deck.

### Deck settings and course links

**Deck settings…** (Deck menu; `Ctrl+,`) opens a sheet with the deck-wide settings
(General and PDF output tabs, and the CampusOnline plugin's Admin slides tab). They are written into the deck's own
.tex file, all in one go when you press **Save**, so they stay with the deck when
it is moved, copied or archived:

- **Template**: the institution template the deck loads
  (`\input{SlideMage_template_<name>}`), chosen from the templates the
  project can find.
- **Language**: `\decklanguage[..]`, one of the project's languages (see "Languages").
- **Colors**: the color modes the template declares (for example light and
  dark; enabled when it declares more than one). Saved in the deck as
  `\newcommand{\SMModeOverride}{<mode>}` before the template and applied to its
  previews and compiled PDFs. **Theme per view** can give a view its own theme
  and mode, for example dark for the instructor deck and light for print.
  For one PDF in another mode without changing the deck, **Compile → Current
  view in Dark slides** (or *in another color mode…* when the template has
  several) builds the view shown into its own file, `<deck>-<view>-<mode>.pdf`
  (a fixed `\deckoutputfolder` file name gets `-<mode>` too), so the view's
  usual PDF stays; Open PDF lists it as "· dark colors".
- **Footer text**: `\FooterText`, the left part of the footer.
- **Course link** (CampusOnline plugin): a full HTTP or HTTPS URL; **Open** saves the settings and
  opens the page in your default browser. Clear the field to remove the link.
- **Where the PDFs go**: the `\deckoutputfolder` of all outputs and of each
  version, the presenter PDF and the transcript (**Browse...** picks a folder; a
  name ending in `.pdf` fixes the file name).
- **Always add the slide-preview appendix**: `\deckappendixtoc`.

The group is still chosen with **Tags…**. **Deck settings…** is disabled for the
SlideMage manual: app updates replace the manual.

SlideMage stores the course URL just before \begin{document}, as a LaTeX
comment:

    %% SlideMage course URL: https://campus.example.edu/campus_online/...

The comment does not change the compiled slides. The link stays with the
deck when it is moved or archived.

With the **CampusOnline** plugin installed (Settings → Extensions), a linked CAMPUSonline course also has the
**Admin slides** tab in the Deck settings. Without the plugin the comment above stays in the deck, untouched, and
the deck compiles the same.
SlideMage reads the course's Abhaltungstermine page when the tab is first shown, asks
which group to use when several are listed (**Course sessions**), and previews the LaTeX
table. Choose a deck position and click **Insert slides** to create an editable schedule
slide.

The table follows the deck's `\decklanguage`: a German deck gets
"Abhaltungstermine" with Datum/Zeit/Ort/Termin, an English deck (also one
with no `\decklanguage`, which compiles in English) gets "Course sessions"
with Date/Time/Location/Session, and the new slide is named
`<id>-EN-Course-Sessions` instead of `<id>-DE-Course-Sessions`. For an
English deck, group names ("Standardgruppe"), session types ("Abhaltung",
"Prüfung", ...) and remarks are translated from a fixed word list in
the plugin; a remark with a word that isn't on the list stays
German rather than half-translated, and dates, times and rooms are kept as
the course system lists them.

### Decks with a bibliography (`\fullcite{}`/`SlideMage.bib`)

biblatex+biber is opt-in per deck (not loaded globally): a deck that wants
references puts **`\SMUseBibliography`** in its preamble, after the template
is `\input`. That one command loads biblatex with the template's options,
registers `SlideMage.bib` (or `\SMUseBibliography[other.bib]`) so that biber
finds it whether the compile starts in the project root or in `decks/`, and
applies the template's citation format. The format is the template's job:
the institution template redefines `\SMBiblatexOptions` (package options) and
`\SMBibliographyStyle` (name format, field formats, bibliography drivers) --
the SlideMage template
(`latex/SlideMage_template_slidemage.tex`) carries the author's house format,
`Markowitz, H., 1952. "Portfolio Selection", Journal of Finance 7(1), 77--91.`
(every author as "Family, Initials.", year unparenthesized, title in quotes,
type-specific tail for books, articles, online sources and reports). Since
v0.13.0 the format is the catalog's `\SMCitationFormat` (`default`: that house format, loaded
by the base, so the templates need no line for it); another one comes as an installed
citation package (Settings → Extensions → Citation formats). A template sets it before
`\input{SlideMage_base}`, a deck before `\SMUseBibliography`. A deck that wants a format of its
own can also redefine the two macros before `\SMUseBibliography`, or skip the command and
load biblatex itself.
`decks/slidemage-manual.tex` is this copy's own live example, enough to
resolve the manual's one `\fullcite{markowitz1952}` (slide `1nz`) against this
copy's trimmed `SlideMage.bib` (a single entry -- see that file's own header
comment).
This needs one extra step beyond the usual two `lualatex` passes above —
**`biber`, run in between them**:

```
cd decks
lualatex test.tex   # 1st pass -- also tells biber what to fetch
biber test           # resolves citations from SlideMage.bib into .bbl
lualatex test.tex   # 2nd pass -- typesets the resolved citations
lualatex test.tex   # 3rd pass -- for the tikz "remember picture" bits, as usual (not exercised by this deck's demo slides, but harmless to always run)
```

The same sequence for the original project's own real course deck looked
like this:

```
lualatex t-Uni-FM2-2027s.tex   # 1st pass -- also tells biber what to fetch
biber t-Uni-FM2-2027s          # resolves citations from SlideMage.bib into .bbl
lualatex t-Uni-FM2-2027s.tex   # 2nd pass -- typesets the resolved citations
lualatex t-Uni-FM2-2027s.tex   # 3rd pass -- for the tikz "remember picture" bits, as usual
```

Skipping the `biber` step (e.g. an editor's default "build" button often
only runs the LaTeX engine) doesn't error outright — it produces an *empty*
`.bbl`, so every `\fullcite{key}` silently falls back to printing the raw
citation key instead of a formatted reference, plus
`LaTeX Warning: Citation '...' undefined` and
`Package biblatex Warning: Please (re)run Biber` in the log. If you see
those, the fix is exactly the missing `biber` step above, not a code
problem — most editors (TeXstudio, VS Code's LaTeX Workshop, Overleaf, ...)
can be configured to run this sequence automatically as their default build
command; check that setting first so it isn't forgotten on every edit.

Since `biber` (unlike `lualatex`, which follows this deck's own
`\input@path`/`\graphicspath` fallback above) reads `SlideMage.bib`'s path
literally from wherever it was invoked, `\addbibresource{}` resolves it at
`lualatex`-compile time based on the *actual* working directory, so the
`biber` step above works whether the whole sequence runs from the project
root or from inside `decks/`.

### TeXstudio setup

> Optional. SlideMage compiles through `latexmk` directly and needs none
> of this; it only matters if you also want to edit/compile from
> TeXstudio itself, which -- like these specific menu paths -- is a
> Windows/cross-platform desktop app, not something this section assumes
> you're using.

[`.latexmkrc`](example/.latexmkrc) (also duplicated in `decks/`, for the same
compile-from-either-location reason as the `\input@path`/`\graphicspath`
fallback above) configures `latexmk` to use `lualatex`, and to handle the
whole lualatex/biber rerun loop above automatically and correctly per deck
(most decks don't use biblatex at all; `latexmk` detects that from the
`.bcf` file rather than always running `biber` regardless).

1. **Options → Configure TeXstudio → Commands**: set **both** the `LaTeX`
   *and* the `LuaLaTeX` command rows to `latexmk %.tex` (no `-pdf` flag —
   that flag forces `pdflatex` mode specifically, silently overriding
   `.latexmkrc`'s engine choice). Both rows, not just one: which row
   actually gets used depends on a given file's magic comment (see below),
   and this project's files now standardize on the `lualatex` keyword rather
   than `latex` — but keeping both rows correctly bound is cheap insurance
   against either keyword being used anywhere, and against whichever row a
   future TeXstudio default/Quick Build falls back to.
2. **Options → Configure TeXstudio → Build**: set "Default Compiler" to
   `LaTeX` — **not** `PdfLaTeX` (corrected 2026-07-07; this section
   previously, wrongly, said the opposite — see below for how that was
   actually caught). This is a *separate* setting from step 1's Commands
   entry, and it does exactly what its name says: it runs the literal
   command bound to whichever row it names (`PdfLaTeX` → bare
   `pdflatex.exe ...`, `LaTeX` → the `latexmk %.tex` from step 1,
   `XeLaTeX`/`LuaLaTeX` → their own bare, untouched commands) — there is no
   special "PdfLaTeX means generic/whatever-LaTeX-says" behavior. Left at
   `PdfLaTeX` (TeXstudio's own factory default), every compile silently runs
   bare `pdflatex.exe -synctex=1 -interaction=nonstopmode %.tex`, bypassing
   `latexmk`/`lualatex`/`biber` entirely — which, on this Fira Sans/fontspec
   theme, doesn't error, it just silently substitutes Computer Modern (see
   "Compiling" above) *and*, on a large multi-hundred-slide deck, has to
   METAFONT-generate every distinct legacy bitmap font size the deck
   happens to use, one at a time — slow enough on `t-Uni-FM2-2027s.tex`
   specifically to look exactly like "TeXstudio starts compiling and never
   finishes," rather than the fast, clean failure a smaller file would show.
   As documented below, every top-level file's own `% !TeX program = lualatex`
   magic comment *does* reliably override this setting as long as it names a
   keyword TeXstudio actually recognizes (confirmed directly: TeXstudio only
   falls back to this Build-panel setting when a file's magic comment is
   missing or unrecognized) — so this setting mainly matters as a sane
   default for any `.tex` file that doesn't carry that magic comment yet.
   Set it correctly anyway, both as that fallback and because **this exact
   setting is local to each TeXstudio installation, not saved anywhere in
   this repo** — it silently drifts out of sync between machines (e.g. a
   laptop vs. a desktop install) unless set the same way, deliberately, on
   each one.
3. **Options → Configure TeXstudio → Build**: set "Default Bibliography
   Tool" to `Biber`, not the default `BibTeX` — a separate setting from
   steps 1-2 again, and one `latexmk` itself has no say over. With "Check
   and update bibliography before compiling" switched on (also in this
   same Build panel), TeXstudio runs whatever this is set to *directly*
   against the `.aux` file as its own independent step, regardless of
   `latexmk` correctly auto-detecting and invoking `biber` on its own. Left
   at its default `BibTeX`, this fails outright on a `biblatex`-based deck
   like `t-Uni-FM2-2027s.tex` — plain `bibtex` expects `\citation`/
   `\bibdata`/`\bibstyle` commands in the `.aux` file, which a
   `biblatex`-produced `.aux` never contains (it uses its own
   `\abx@aux@...` commands instead) — producing exactly "I found no
   \citation commands" and a subsequent fallback to raw citation keys
   instead of formatted references, even though `Biber` itself is already
   available and correctly configured as its own separate command in the
   Commands panel from step 1.

Every top-level compilable file (`decks/slidemage-manual.tex`,
`decks/test.tex`, `decks/test-student.tex`, `decks/t-Uni-FM2-2027s.tex`,
`decks/t-Uni-IA2-2026w.tex`, `decks/#workdeck.tex`) also starts
with a `% !TeX program = lualatex` magic comment as a per-file safety net
independent of both settings above: most editors that recognize it
(TeXstudio included) use the named command for that specific file regardless
of the global "Default Compiler" setting. Keep this comment as the literal
first line of any new top-level deck file. This is also the one thing that
makes compiling reliable **across multiple machines**: everything else in
this section (the Commands-row bindings, Default Compiler, Default
Bibliography Tool) is local TeXstudio state, stored per-installation and
never synced by this repo, so it silently drifts out of step between e.g. a
work PC and a home PC unless set identically, by hand, on each one. This
magic comment, by contrast, *is* committed to the repo -- so as long as each
machine's `LuaLaTeX` Commands row (step 1 above) is bound to `latexmk %.tex`,
every file here compiles the same way on any machine regardless of whatever
else that machine's Default Compiler/Quick Build happens to be set to
(confirmed directly: TeXstudio only falls back to those settings when a
magic comment is missing or unrecognized, never when it names a valid
engine keyword).

**This must say `lualatex`, not `latex`** (corrected 2026-07-08, superseding
this section's two earlier, each-wrong-in-a-different-way write-ups below --
kept rather than deleted, since the same wrong turns are easy to re-take).

The *first* wrong write-up claimed the capitalized form `LaTeX` was
required -- caught only once a real TeXstudio instance actually hit it: the
log printed `%!TeX program not recognized! (LaTeX). Using default.`, then
ran bare `pdflatex.exe` directly. TeXstudio's magic-comment parser matches
against a small *fixed* set of lowercase engine keywords (`latex`,
`pdflatex`, `xelatex`, `lualatex`, ...) -- it is not matching against the
*display label* of whichever Commands-page row (`LaTeX`, `PdfLaTeX`,
`XeLaTeX`, `LuaLaTeX`, ...) happens to share that spelling, and it is not a
free-form reference to an arbitrary Commands-row name either -- only that
small fixed keyword set is ever recognized, no matter what rows exist or
what they're named. A custom/renamed row (e.g. a `LaTeXmk` row bound to
`latexmk %.tex`) can *only* be reached by binding one of the fixed
keywords' own rows to that same command, never by writing that row's own
name into the magic comment -- confirmed directly: writing
`% !TeX program = latexmk` produced `%!TeX program not recognized!
(latexmk). Using default.`, exactly the same failure as the capitalization
mistake, just with a different bad keyword.

The *second* wrong write-up (this section's previous version) got the
keyword casing right -- lowercase `latex` -- but not the choice of keyword:
it correctly maps to whichever command the row historically labeled "LaTeX"
is bound to (`latexmk %.tex`, correctly running `lualatex` under the hood),
and that command *does* run and succeed. But the `latex` keyword is also
what TeXstudio uses, independently of that row's actual bound command, to
choose which *viewer* to auto-launch afterward: TeXstudio classifies engine
keywords into internal "kind" buckets (visible in `texstudio.ini` as
`Tools\Kind\LaTeX` vs. `Tools\Kind\Pdf`), and `latex` is bucketed as a
legacy DVI-producing engine there regardless of what its row is actually
bound to. So even with the command itself fully correct, TeXstudio still
tries to auto-view a `<jobname>.dvi` that a `latexmk %.tex`/lualatex
pipeline never produces -- surfacing as a MiKTeX "Windows API error 2"
problem report unable to locate that nonexistent `.dvi`, *after* the actual
compile has already finished successfully (confirmed directly: the `.log`
this produced shows a clean, complete lualatex run with no errors, just the
usual harmless "rerun" warnings).

`lualatex` is the one keyword that is simultaneously (a) one of the small
fixed set TeXstudio's magic-comment parser actually recognizes, and (b)
already bucketed under `Tools\Kind\Pdf`, so the auto-view step correctly
expects a PDF instead of a DVI -- as long as its own Commands row is bound
to `latexmk %.tex` rather than TeXstudio's own factory-default bare
`lualatex.exe -synctex=1 -interaction=nonstopmode %.tex` (which would skip
latexmk's own biber-detection/rerun handling entirely, the same class of
bypass the wrong-Commands-row and wrong-Default-Compiler mistakes above both
warn about). The giveaway of a bypass either way, in the log: a real
`latexmk` run is full of `Latexmk: applying rule '...'`/`Run number N of
rule '...'` wrapper lines; a bypassed one is bare engine output with none of
those.

### Build output location (`.build/`)

Compiling through `latexmk` (the setup above, whether via TeXstudio or the
command line) writes every auxiliary file — `.aux`, `.log`, `.bbl`/`.bcf`/
`.blg`, `.nav`/`.snm`/`.toc`, `.fdb_latexmk` — into a single shared
`.build/` at the project root, regardless of whether you compile from the
project root or from inside `decks/`. Only the final `.pdf` and its
`.synctex.gz` stay next to the `.tex` source, so double-clicking a deck's
PDF still works the same way it always has.

This needs both `.latexmkrc` copies (root and `decks/`, same
compile-from-either-location reason as everywhere else in this section) to
set two things together — setting only one half reproduces one of the two
messes this is meant to fix:

- `$aux_dir`, set to an **absolute** path to the shared `.build/`. A plain
  relative `'.build'` is read relative to whatever directory is current at
  the moment `latexmk` applies it, which (see next point) is the *compiled
  file's own* directory — so a relative path here would silently create a
  second, empty `.build/` *inside* `decks/` when compiling a `decks/` file
  from the project root, instead of sharing the one at the project root.
  Built from `$abs_rc`, a variable `latexmk` itself sets to the current rc
  file's own absolute path before evaluating it — plain `__FILE__` does
  *not* work for this, since `latexmk` evaluates rc files as a string rather
  than loading them as a real Perl file, so `__FILE__` inside one just
  reads as `(eval N)`, not a real path.
- `$do_cd = 1`, which makes `latexmk` change into the compiled file's own
  directory before doing anything, rather than using whatever directory
  `latexmk` itself was invoked from. Without this, `latexmk decks/foo.tex`
  run from the project root puts the PDF in the *project root*, not next to
  `foo.tex` in `decks/` — the exact "build files show up in the wrong
  folder" problem this setup exists to fix in the first place.

Compiling directly with `lualatex` (bypassing `latexmk` entirely) does not
read `.latexmkrc` at all, so none of this applies — always compile through
`latexmk` (or TeXstudio's `LaTeX` command, which is configured to do the
same thing above) rather than invoking `lualatex`/`biber` by hand.

## Naming and versioning convention

Every slide has a permanent, opaque **ID** (3 characters by default, e.g. `k7f`, minted
by `slide.new.id()` — see below). The ID never changes, even if the slide's
description or content changes, so it's safe to reference in your own notes
("see slide `xyz`") or to cite across decks. IDs deliberately avoid
confusable characters (no `l`/`1`, `o`/`0`, etc.).

**Length of new IDs.** There are 24,558 regular IDs of 3 characters, and the IDs
of deleted slides are never reused. A project can use longer IDs for *new*
slides (**Settings → Project → Length of new slide ids**, 3 to 6 characters;
4 characters give about 786,000 IDs). Existing slides keep their IDs, and IDs
of different lengths work side by side. SlideMage warns once when 80% of the
IDs of the current length are used and switches new slides to one more
character by itself at 90%. Everyone who opens a project with longer IDs needs
a SlideMage version that knows them. Manual, demo and extension slides always
have 3 characters.

**Regular slide IDs start with a letter** (since v5.10.0; SlideMage and
`slide.new.id()` only mint such IDs). IDs **starting with a digit are
reserved**: `1` + a letter other than `e` + one more character for the
SlideMage manual, `2` + a letter other than `e` + one more character for
demo/test slides
(`slide_ids.mint_slide_id(reserved="1")` / `"2"`). This makes it obvious at
a glance, from the filename alone, whether a slide is manual/demo content
or actual course/research material. IDs are compared without regard to
case when minting or renaming, since Windows file names can't tell `zzh`
from `ZZH`. (The manual's slides carry `1..` IDs and the demo/reference
slides `2..`; the uppercase `ZZ*` demo slides were retired or renamed in
v5.16.0. Existing digit-first IDs keep working, they are just no longer
minted.)
To give an existing slide a new ID, use `slide_rename.rename_slide_id(old,
new)`: it moves the files, rewrites every deck reference and
`\hyperlink{old}`, and updates `slide_ids.csv`, `media/alt-text.json` and
the cached previews.

Each slide also has a short, human-readable **slug** (hyphenated, e.g.
`MM-Theorem`). The slide's live content lives directly in its
`-current.tex` file — that's what you actually edit day to day:

```
slides/<id>-<slug>-current.tex                    # the live content -- edit this
slides/<id>-<slug>-v<major>-<minor>-<patch>.tex    # a frozen snapshot of *outgoing* content, taken at a past revision
```

Content is versioned only at the moment it's about to be revised, not on
every edit: right before making a significant change to a slide, freeze the
outgoing content as a numbered version, then keep editing `current.tex` for
the revision itself. A version file is a point-in-time snapshot, never
touched again once written; `current.tex` is the only file that changes day
to day. This means old versions stay usable: you can pin a specific version
in one deck (e.g. an older lecture you don't want to silently change) while
another deck follows whatever is current. SlideMage's own **Update version** (in the Source view)
does this freeze-then-bump step automatically (see "Creating and revising a
slide" below) -- R's `slide.archive()` is still there for anyone editing
outside SlideMage.

When Update version creates a new version of a slide that is used in more than one
deck, is pinned somewhere, or has a translation, SlideMage first shows
"Where this slide is used": per deck, *Move to current* (the default: a pinned
`\slideversion` / `\omitslideversion` becomes `\slide` / `\omitslide`; a call
that follows `current.tex` already moves on) or *Keep vX-Y-Z* (the call is
pinned to the version just frozen). Decks that only use `\slidefinal`,
`\conditionalslide` or `\slidestep` always follow `current.tex` and have
nothing to choose. A translation is named, with its decks, as a reminder to
update it too (it can be opened right after the update). A frozen version opened
from *Previous versions* has *Make this the current version*: the current
content is archived as a version first, and the old content comes back under a
new, higher version number that follows how far back it goes: a patch when only the patch
number differs (1.2.3 back to 1.2.1 gives 1.2.4), a minor when the minor number differs (1.2.3 back to
1.1.0 gives 1.3.0), a major when the major number differs (2.0.1 back to 1.4.0 gives 3.0.0).

The tracked version, when there is one, shows in the compiled footer next to
the slide id -- `(slide id: xyz | v1.2.0 | instructor deck)` (the version's word can be changed in Deck settings) -- for both a
bare `\slide{}` (whatever `current.tex` is currently tracked as) and a
pinned `\slideversion{ID-slug}{X-Y-Z}` (always that call's own `X-Y-Z`,
regardless of what `current.tex` has moved on to since). A slide with no
tracked version yet just omits that segment.

In your deck file:

```latex
\slide{k7f-EN-Standard-content}              % loads current.tex, i.e. the live content
\slideversion{k7f-EN-Standard-content}{1-0-0} % loads a specific frozen version instead
```

(`\slide{ID-slug}` extracts the ID for the footer by taking everything before
the first hyphen, so the slug can itself contain hyphens freely.)

### Slides with a course-specific date

A slide whose content includes a concrete date functioning as a deadline,
class date, or event date (e.g. "The deadline is March 31, 2026") is
otherwise-identical, reusable content across courses -- exactly the kind of
slide this project's versioning exists to share -- except that each course
genuinely needs its *own* date shown, permanently, not as a temporary
before/after revision. Referencing such a slide via a bare `\slide{ID-slug}`
from more than one deck is a trap: whichever course last edits
`current.tex` for its own date silently changes what every *other* course's
still-active deck displays too, with no warning.

The rule: **a slide with a course-specific date is never referenced by a
bare `\slide{}`** -- every deck that uses it pins an explicit
`\slideversion{ID-slug}{X-Y-Z}` to its own course's edition, even the course
that happens to have most recently edited `current.tex`. `current.tex`
itself is then just scratch space for whichever course next needs its own
dated edition -- edit it, then immediately freeze it as a new version
before pointing that course's deck at it, per the normal archive-then-edit
workflow above. This way every deck's own display is pinned and immune to
any other course's later edit, while the ID/file-naming still makes clear
at a glance that they're all editions of the same underlying slide.

`slides/qxr-Introduction-to-R-Assignments-current.tex` is a worked example:
FM2 pins `\slideversion{qxr-Introduction-to-R-Assignments}{1-0-0}` (deadline
March 31, 2026), IA2 pins `\slideversion{qxr-Introduction-to-R-Assignments}{1-2-0}`
(deadline October 31, 2025) -- see that slide's own header comment for the
full story.

### Deck inclusion tracking

Each slide file in `slides/` includes a header comment listing which decks it is
included in (e.g. `%% Included in decks: t-Uni-FM2-2027s, slidemage-manual`). This is
automatically maintained by the project's tooling.

When adding a new slide to a deck:

1. **For converted slides**: Add the `\slide{ID-slug}` call to the appropriate
   deck file in `decks/`. The deck inclusion header will be updated automatically
   on the next run of `.scripts/add_deck_headers.py`.
2. **For new slides**: After creating the slide with `slide.new()`, add it to
   the relevant deck(s) by adding `\slide{ID-slug}` calls.

**Note about `decks/#workdeck.tex`**: this project's single, reusable
scratch deck (see the directory-layout section above) is temporary and
freely rewritten by hand as work moves between slides/batches/decks --
unlike the retired per-deck `<deck>-preview.tex` convention it replaced
(which was regenerated automatically from the main deck file, never
hand-edited), `#workdeck.tex`'s own slide list is meant to be edited
directly: add whichever slides are currently being fine-tuned so they can
be reviewed without recompiling a real course deck.

## Creating and revising a slide

From R (after installing/loading the `RSlidemaster` package):

```r
# Brand new slide, fresh ID: seeds slides/<id>-MM-Theorem-current.tex
# from the starter template. Then just edit that file directly.
slide.new("MM-Theorem")

# Before making a significant revision to an existing slide, freeze the
# outgoing content -- copies current.tex to ab3-MM-Theorem-v1-0-0.tex
# without touching current.tex itself:
slide.archive("MM-Theorem", version = "1-0-0", id = "ab3")
# ...then edit slides/ab3-MM-Theorem-current.tex for the revision.
```

Picking the version number -- in particular, whether a revision is a
major/minor/patch bump -- is a judgment call: e.g. a reveal/animation-only
edit is a patch bump, not a minor one.

`slide.new()` mints an ID via `SPslide()` (only when `id` isn't supplied);
`slide_ids.csv` is kept up to date automatically.

If `slide_ids.csv` and the files on disk ever drift apart, rebuild the
registry from whatever's actually in `slides/`:

```r
SPslide(refresh = TRUE)
```

From SlideMage (the normal day-to-day path): edits in the Source view are
**saved as you type** (a moment after you stop, and before you switch slides,
compile or close the window; **Ctrl+S** writes at once and renders). With
AutoSave on (the default) there is no unsaved state to lose. Switched off (the
**AutoSave On | Off** after the menu bar's Help, Settings → General, or File → *Turn AutoSave off*), only
Ctrl+S saves (a deck's source and `SlideMage.bib` then show a **Save** button next to the ×, which does the same), and SlideMage points out unsaved files before you leave them or
close the window. A slide changed since its last
version shows a **+** after its version number (`\setSlideVersion{1-2-0+}`,
footer `v1.2.0+`): the content is no longer exactly that version. The first
time a slide is edited, the content as it was is frozen as its version (a slide
with no version line counts as `1.0.0`), so no history is lost. A deck's PDF (a compile, a snapshot, a PowerPoint export) shows the last version
of a slide marked with a **+**, not its unversioned changes; **Settings → General → Compile decks with the
changes not yet made a version** (off by default) includes them instead.

While you type, a slide's earlier texts are kept in `slides/.backups/<file>/`, one a minute at most, named by time and
computer (not in git). They are deleted 40 days after the edits were saved as a version (**Settings → General → Delete
autosaved states after**); states of edits that are not a version yet stay. **Versions**, right of **Save as new** above
the Preview (also **Slide → Versions…**), lists the slide's saved versions and autosaved states, shows the chosen one
rendered, compares it with the slide as it is now, and goes back to it; the present text is kept first.

When the changes are worth a version, press **Update version**: it asks how
significant the change since the last version is -- **Major**, **Minor** or
**Patch**, each shown with the number it would bump to -- writes the line as
that version without the **+**, freezes the slide as it is now as
`<id>-<slug>-v<version>.tex` (byte-for-byte, same as the manual R workflow
above) and asks what each deck uses. Decks that follow `current.tex` see the
edits as they are saved; a deck that must stay fixed pins a version. A version
number is never reused. A typo fix needs no version at all: keep typing, the
**+** stays. `current.tex` itself is never renamed -- only the frozen snapshot
gets the `-v<version>.tex` suffix, exactly as in the manual workflow. The
**Slide versions** panel adds **Freeze as vX.Y.Z** (Major, Minor or Patch),
which does the same as Update version from there. With **Ask about Update version when leaving a changed
slide** on (Settings → General), closing SlideMage asks it for each slide you changed, the open one included.

**Settings → General → Render the Preview after each autosave** (off by
default) renders the slide again a moment after each autosave while the
Preview or Split view shows it. **Deck settings → General → Maintenance → Update changed…**
(or "Update version of all changed slides" in `Ctrl+K`)
asks major / minor / patch once and makes a version of every slide of
the deck that has a **+**; a snapshot or PowerPoint export warns when a deck
has such slides. An edit made outside the app (Claude Code in the terminal)
gets the **+** too, the next time the slide is shown. Select multiple slides and
right-click → **Update versions…** to update just those slides with one shared
Patch / Minor / Major choice; existing deck calls keep following current or their pinned version.

### Previews prepared in the background

When you switch to another window, or leave SlideMage untouched for a minute, it renders the
slides of your decks in the background (never during a presentation; coming back to SlideMage
stops it at once, so the app answers right away), with every reveal step, so they are ready when you open a deck. The
open deck goes first, then the decks a plugin says are needed soon (with the CampusOnline plugin, those whose course
session is coming up), the SlideMage manual, the decks opened on this computer (most recently opened first) and the rest
(most recently changed first). **Settings → Background rendering** lists these five kinds of decks: drag an entry to
change the order, or select it and use **Move up** and **Move down**. A deck that fits several entries counts under the
highest one. Within a deck the version you last looked at comes first, then Instructor, During course, After course and
Presenter, and within a version the slides start where you last looked. The same tab holds the other settings of
background rendering: on or off, only when plugged in, the project's other languages too, the speed, the disk limit, and
**Clear…** for the stored previews. **Show decks…** opens the *Background previews* window over Settings, and the bar
at the bottom shows how much of the disk limit is used. A deck whose files did not change is not rendered
again. Whatever you do stops it: a render you ask for, a compile or an AI task goes first, and
the slider's renders never wait for it. A small dial at the bottom of the center column shows how much of all your decks' previews is up to date (hover for
details); clicking it, or the status text next to it, opens the same *Background previews* window: a large dial, every deck
with its versions and what is outstanding, a bar that shows how much of the disk limit the stored previews and
the working files take, a tick per deck that turns
its background previews on or off, and **Pause**, **Render now** and **Try failed slides again**. **Render now** ignores the idle
rules for an hour; **Render indefinitely**, which appears once it is on, keeps it on until all previews have been rendered
or SlideMage is restarted. The status text
says how many are left (it can leave the open deck out), "Preview rendering paused" with the reason while paused,
and once every preview is rendered "All previews are up to date." as plain green text; on battery nothing runs.
If a deck's template is nowhere to be found (its theme is not installed on this computer and the project has no
copy of its `SlideMage_template_<key>.tex`), the status text turns red, "Theme <key> not found · previews can't
be rendered", and the window says which decks it holds back and how to fix it: install the theme under Settings →
Plugins → Themes (themes are installed per computer) or put the template file in the project folder. Those decks'
previews are rendered once the template is found.
Contents, agenda and section slides, which depend on the whole deck, get their preview when you select them and,
once the deck has been compiled, in the background too.

A prepared render is only used while everything it was made from is unchanged: the slide,
the deck's preamble, the template files, the images and the bibliography it reads, and the TeX
engine. An update of SlideMage that changes only the version number leaves it current, except for a slide that prints that
number (`\SMAppVersion`). It is never shown as current otherwise, and a slide that fails to render is tried again
only after you changed something, except that failed slides get one more try on their own once everything else is
rendered. A new alt text only makes the previews of the slides that show that picture out of date. The renders are kept on this computer, outside the project folder (your user cache folder, so a synced project
never carries them) up to
the disk limit in **Settings → Background rendering** (2 GB by default). What LaTeX leaves between two renders of a slide
counts toward it (it may use what the renders leave free, and a quarter of the limit in any case) and goes after 40 days
without use. Archiving a deck
removes the renders only it used. The cache of another project goes after 40 days without use (once its project folder
is gone, if it has renders), and so do the folders earlier versions kept in `preview-cache` and `previews` there. Set `SLIDEMAGE_NO_BACKGROUND_PREVIEWS=1` to keep SlideMage from
starting it.

If the file changes on disk while you have edits (Claude Code in the
terminal), saving pauses and the bar above the editor lets you choose; the top
bar says **Unsaved changes** only while edits cannot be saved. Going back is
the editor's undo, or restoring a version in the Versions panel.

## Preview views and reuse

The Preview's **Render** button renders the focused slide in the selected
**Instructor**, **During course**, **After course** or **Presenter** view. Its arrow menu adds
**Render all views** for the focused slide and a forced rerender for checking
changed dependencies or troubleshooting. Saved-file and editor-buffer renders
are separate actions that share work when their captured text and context match. All-view rendering currently supports full-slide previews;
region, element and explicit-overlay previews keep separate results.

Each view resolves its own slide call, pinned version, translation, visibility,
frame number and reveal steps. A hidden slide is reported as hidden. Rendering
all views captures the source once, compiles missing view groups sequentially and keeps
successful results if another view fails or the remaining work is stopped.
Switching views displays the matching valid result without another compile.

Completed previews persist under `.previews/`, with source and TeX dependency
validation. Editing a graphic, included file, external framework or the slide
(even while its version still carries the same **+**) invalidates affected
results. A cache hit retains its original compile timestamp; forced rerendering
uses a new timestamp. Missing or corrupt cache data causes a normal render.

Before compiling, supported view rules and the resolved deck context determine
which views can share a complete reveal sequence. Eligible all-view requests
compile once; partially equivalent views need two renders, and different or
uncertain views remain separate. Default deck labels usually distinguish the
views. A shared image does not authorize sharing a view-specific PDF; requesting
that PDF obtains the exact view when needed. Compare Rendered reuses validated
reveal images or cached page images at its requested resolution.

**Rerender all previews for this deck** uses the same resolver and cache, with
an explicit choice of the selected view or all views in the selected language.
It covers repeated calls, pinned versions, translations and reveal selections;
progress includes cached and hidden results, and failures retain other successes.
An unchanged refresh avoids compilation.

Claude Code and chat can call `render_preview(view="during-course")` or
`render_preview(view="all")` to inspect labeled images and per-view outcomes.
Omitting `view` uses the selected view. `refresh_preview` accepts the same
choices and defaults to **all views**, the presenter one included; it refreshes saved-source
artifacts rather than providing visual inspection. Tool renders update the
visible pane only while its slide, view, language and source still match;
otherwise the result is cached for its own view without changing your selection.

## Languages

Added 2026-08-24 for English and German, any languages since v0.13.25.

### The project's languages

A project has a **main language** and any number of **secondary languages**, set in **Settings → Project →
Languages** and stored in `.slidemage/project.json` (`"languages": {"main": "en", "secondary": ["de", "fr"]}`), so
everyone who opens the project sees the same ones. Codes are two-letter ISO 639-1 codes; about 40 languages are
offered. The main language is the default of a new slide and deck, the source a translation starts from, the first
entry of every language choice, and the fallback of `\multilingualtext` and of the automatic texts. Changing it
renames and moves nothing. A project from before v0.13.25 gets the key the first time it is opened: English, plus
German if it uses German anywhere. Removing a language that slides or decks still use is allowed, with a warning that
counts them. Adding one checks for old, untagged slides whose slug happens to start with that code
(`x7k-IT-Governance` when Italian is added) and offers to rename them with their real language.

The same page sets the **form of address** of translations (formal or informal, one for the whole project); the
model is told which to use and decides what it means in the target language.

### Slides, translations and decks

Every slide's id-slug carries its language as the second hyphen-delimited part:
`slides/<id>-<LANG>-<slug>-current.tex`, `LANG` a project language in capitals (`EN`, `DE`, `FR`, ...) or `mult`
(multilingual, see below). `SlideMage_base.tex`'s `\setSlideLanguageFromSlug` reads it at compile time (only the
project's codes count, which SlideMage tells LaTeX on a line it adds to every compile), and the footer shows it after
the tracked version: `v1.1.0` becomes `v1.1.0EN` (an untracked slide's footer still shows no `v...` segment).

A translation is a slide of its own, with its own ID, linked to its **original**: the translation's header says
`%% Translation of: <original id-slug>`, and the original has one `%% <LANG> translation: <id-slug>` line per
translation. An original and its translations are a **translation group**, every translation naming the original,
also one made from another translation. In SlideMage:

- The **Language** panel shows a row per project language: the slide itself, each translation (with its outdated
  mark), and **Translate to <language>** for a language the group lacks. On a translation, **Make this the original**
  turns the group around (the old original becomes a translation; right afterwards none is outdated), for when the
  author starts writing in another language. The panel's language choice renames a slide's files (and frozen
  versions) and rewrites every deck reference, after a confirmation that names how many change.
- **Translate slide…** in the slide list's right-click menu, or the **Add slide…** command with the source **Translate**, copies a
  slide into a language its group lacks, right after it in the open deck, and writes both header comments. If an AI
  route is set up, a model translates the body from one project language into another (a starting point: a model
  does not know LaTeX, so review it).
- **Reestablish broken translation links** (Project → *Maintenance tasks…*) rewrites every header comment from the
  files on disk, turns a chain of translations into a group around one original, and reports links that point at each
  other.

A deck has one language, set near its top next to `\deckversion` (the same override pattern, for SlideMage's own
previews):

```latex
\ifdefined\decklanguageoverride
	\decklanguage[\decklanguageoverride]
\else
	\decklanguage[en]
\fi
```

The deck settings sheet's **Language** offers the project's languages. A deck calls each group once: compiled in a
language, the call is resolved to the group's member in that language, or keeps the called file if there is none
(the preview then shows **No FR version**). The call that owns the place (the original's, else the first one into the
group) controls visibility and reveal steps; an older deck that calls several members of one group shows and
compiles one slot. Members have independent version histories: an English pin applies in English, the others use
their current file. SlideMage resolves calls in temporary compile wrappers; compiling the raw deck outside the app
keeps its literal calls. For a deck that deliberately typesets several languages separately, use independent copies
without translation links.

The language switch above the slide list lists the project's languages and **follows the open deck**: opening a deck
sets it to the deck's `\decklanguage`, and so does changing the deck's language. Picking another language there is a
look at the translations (slide list, preview, source, Details, side panels and Compile deck follow it) until the next
deck switch; edits are kept separately for each file. A PDF in a language other than the deck's own adds `-<code>`
to its usual name.

### What the deck's language sets

`\decklanguage[xx]` sets:

- the automatic texts (*Image source(s)*, the alt-text prefix), from a table per language in `SlideMage_base.tex`
  (English, German, French, Spanish, Italian); a project adds or changes entries in `SlideMage_project_macros.tex`
  with `\SMSetLanguageStrings{pt}{ImageSource={Fonte(s) da imagem}, ImagePrefix={Imagem: }}`, and a missing entry
  falls back to the main language, then English, with a warning in the log;
- the PDF's language tag (`fr-FR`, from the table in `languages.py`);
- the transcript's language (below);
- hyphenation. Each slide hyphenates in **its own** language (an English slide in a German deck stays English), a
  `mult` or untagged slide in the deck's, with the hyph-utf8 patterns SlideMage ships in `latex/hyphenation/` (33
  languages; a project's own `hyphenation/` folder comes first, the TeX installation's patterns last). A language
  without patterns anywhere hyphenates as English, with a warning in the log; one that hyph-utf8 has no patterns for
  (Arabic, Hebrew, Persian, Chinese, Japanese, Korean, Vietnamese, Maltese) is not hyphenated. Titles and quotes keep
  hyphenation off. `tools/fetch_hyphenation_patterns.py` fetches the patterns again; their licenses are in
  `latex/hyphenation/NOTICES.txt`.

`\ifSMGerman` is still true in a German deck, for templates and slides that test it.

### Light, multilingual slides (image-only/title-only)

A slide whose only per-language difference is a short title or caption (a figure-only slide, say) doesn't need a
file per language: give it the `mult` language segment and use
`\multilingualtext{EN={Hello}, DE={Hallo}, FR={Bonjour}}`. One `key={text}` pair per language, the key being a
`\decklanguage` code (`EN` and `en` are the same); the pair of the deck's language is typeset, else the main
language's, else the first. Text with a comma or `=` in it needs its braces, as shown. Pick **Multilingual** as the
language in the Add slide sheet to create one directly; the Source view's Insert, "All project languages", writes
one key per project language, the main one first. The older forms are gone (2026-11-24): the two-argument
`\multilingualtext{English text}{German text}` stops with an error, and Info -> Project compatibility, *Update
project*, rewrites it and the keyed form's former star (`\multilingualtext*{...}`) in slides, their frozen
versions, the archive, snippets and decks.

### Image descriptions and citations per language

Each image description has a text per language (short and long description, takeaway, source); the store is
`media/alt-text.json`, format version 3 since v0.13.30 (SlideMage v0.13.24 to v0.13.29 refuse to write it, so update
every machine before opening the project; the version-2 file it was converted from is kept as
`media/alt-text.v2.json`). The Images page's switch at the top right lists the
project's languages, and the per-image form shows English and the language on show, with a **Translate** button that
machine-translates the English text (off while there is none) — review and edit before saving, as for any drafted
description. A source citation in another language is optional: leave it blank to reuse the English one, or fill it
in only where it should read differently. A text written in another language for an image without English text is
that language's own, not a translation; such an image says **No English description**.

**Translate all…** translates every image whose English text is new or has changed since its last translation, into
the language on show, or into every other project language while the page shows English; the same
resumable/no-persisted-job-state design as **Draft all…**. The review filter **Missing a translation** looks at the
language on show, or at every other one while English is.

The page's **Translate with** picker takes any model the route offers — translation is text-only.

Exactly what gets sent to the model — the instruction text, and how many
blank lines separate it from the text to translate — is configurable per
model and per language pair from **File → Settings… → AI → Prompts**, since different models expect different prompt shapes (a
dedicated MT model wants a short bare instruction; a general
instruction-tuned model tolerates a longer one). A model/pair with no
specific entry there falls back to that same tab's single editable
**default prompt**. The same Settings sheet also holds the dark-mode
toggle (General) and an **Ollama** section in the AI tab (Ollama plugin) for
freeing disk space — lists every installed model with its on-disk size
and can delete one via Ollama's own reference-counted deletion, which
only removes files no other installed model still shares.

## Available layouts

Defined in `SlideMage_base.tex` (the shared layer — not in any
institution file, since none of this depends on the palette):

- `standardframe` — the default content slide (yellow dot bullets, matching PowerPoint):
  ```latex
  \begin{standardframe}{Title}
  	\begin{itemize}
  		\item ...
  	\end{itemize}
  \end{standardframe}
  ```
- Tall items for stacked fractions — a `\frac{...}{...}`/`\dfrac{...}{...}`
  bullet is visibly taller than a plain-text line (the fraction bar sits on
  the baseline with the numerator/denominator stacked around it), so it
  reads as cramped against plain-text neighbors without extra headroom.
  `\tallitem` (`SlideMage_base.tex`) is a drop-in `\item`
  replacement that adds that headroom — use it in place of `\item` both on
  the fraction's own line *and* on whichever item renders immediately after
  it (the fraction extends below its own line too, not just above), unless
  that next item is itself already a `\tallitem` for its own fraction, or
  there is no next item in the list:
  ```latex
  \begin{itemize}
  	\tallitem $\dfrac{a}{b} = c$
  	\tallitem Whatever comes right after it
  \end{itemize}
  ```
  Takes an optional leading multiplier, default `1` (0.3em of whatever font
  is active at the call site — 3pt at this deck's usual level-2 itemize
  font, scaling automatically at other levels/font sizes): `\tallitem[1.5]`
  for 1.5x that, for a formula tall enough that the default doesn't read as
  enough room. Only reach for it on a genuine stacked display fraction, not
  any small inline `\frac` embedded mid-sentence. If the optional argument is
  not a number it is taken as the bullet label instead (2026-09-26):
  `\tallitem[\SMBulletEllipsis]` is an `\item[\SMBulletEllipsis]` with
  the default extra headroom (`\tallitem[]` gives a label-less one) — a custom
  label cannot be combined with a custom multiplier. A line that needs an empty
  `\item[]` label *and* the extra
  spacing (e.g. a display equation continuing the previous `\item`'s own
  sentence rather than starting a new bulleted point) uses `\tallitemnobullet`
  instead — same drop-in replacement, same optional multiplier
  (`\tallitemnobullet[1.5]`), just ending `\item[]` rather than `\item`. See
  `slides/nub-Disposition-Effect-Evidence-current.tex` for a worked example.
- Two columns — nest beamer's own `columns` *inside* `standardframe` (don't
  wrap `columns` in its own custom environment; see the comment above the
  `standardframe` definition for why that breaks beamer's per-frame overlay
  collection):
  ```latex
  \begin{standardframe}{Title}
  	\begin{columns}[t,onlytextwidth]
  		\begin{column}{0.48\linewidth} ... \end{column}
  		\begin{column}{0.48\linewidth} ... \end{column}
  	\end{columns}
  \end{standardframe}
  ```
  Avoid `columns` when one side has `\pause`/overlay-revealed content *and*
  the other side holds something bulky (an image, a diagram): beamer
  reserves layout space for a `\pause`'d item's full eventual height on
  *every* overlay step, even the ones where it's not shown yet, so a
  same-column image ends up competing for space with the text's fully-
  revealed height, not just whatever's currently visible — this can silently
  push later bullets off the bottom of the slide even though the log clearly
  says `Overfull \vbox`. If that happens: place the bulky content via a
  zero-space absolute tikz overlay instead (the same `\vbox to 0pt{\vss
  ...}` technique the footer/logo/title bar use), and — if it would
  otherwise overlap wrapped text, since a zero-space overlay draws over the
  normal flow rather than reserving room in it — wrap the text itself in a
  width-limited `minipage` (not `columns`, which is what caused the
  problem) so it doesn't wrap underneath the overlay's position.
  `slides/igr-Budgeting-current.tex` and
  `slides/bdh-Working-Capital-Example-current.tex` are worked examples of
  this pattern.

  The same space-reservation problem isn't unique to `columns`: a `minipage`
  placed inline in the normal text flow, with `\pause`-revealed content
  inside it, reserves that minipage's *full* final height from the first
  overlay step onward too — visually, this can make an ordinary text line
  placed right before the minipage appear to split apart around a large
  invisible gap. Same fix as above: move the `\pause`-revealed pieces into
  the zero-space absolute tikz overlay instead, using `\only<N->{...}`
  (removes the node's content, and its reserved space, entirely below step
  `N`) rather than a bare `\pause` in normal flow.
  `slides/ha9-Monacorp-Truck-Lease-Breakeven-Rent-current.tex` is a worked
  example (two independent `\only<2->`/`\only<3->` reveal steps, both
  inside one overlay `tikzpicture`).

  **A zero-space absolute overlay placed *after* a `\pause`/
  `\conditionalpause` is invisible on every overlay step but the last —
  put `\onslide<1->\relax` right before it.** This has now been
  root-caused three separate times in this project (2026-07-06 on
  `p33-Just-in-Time-vs-Just-in-Sequence`, again on
  `6ux-Example-51-BMA-Payback-Table`, and again 2026-08-11 on
  `sas`/`66w`/`dsk`, where two earlier sessions burned substantial time on
  it), so it belongs here rather than only in slide comments. `\pause`
  expands to `\onslide<n->\relax`, and that no-argument form of `\onslide`
  closes whatever `onlyenv` is open and opens a new `onlyenv<n->` that
  stays open **until `\end{frame}`** — so everything lexically after the
  last pause is *covered* on the earlier steps, however it is written.
  Beamer renders covered material by shifting it 2000bp off the page
  (pgf's `\pgfsys@begininvisible`), not by omitting it, so the symptom is
  a picture that silently doesn't appear even though the PDF content
  stream still holds a plausible-looking `Do` for it. Lexical position,
  not visual position, drives this — which is easy to miss precisely
  because an absolute overlay's own code can sit anywhere in the frame
  body without moving what it draws.

  Two fixes that look right and are *not* (both confirmed failing, twice):
  moving the picture to before the pauses instead — that does fix
  visibility, but a leading `\vbox to 0pt{}` in the frame body triggers
  the same `\topskip`/leading-box vertical shift documented for a leading
  minipage, so the body text then sits measurably lower (and can shift
  *between* overlay steps); and wrapping it in the `\onslide<1->{content}`
  *argument* form, which layers on top of the ambient `onlyenv` and can
  therefore only ever narrow visibility further, never widen it back out.
  Only the no-argument declaration form `\onslide<1->\relax` closes the
  open region. `slides/p33-Just-in-Time-vs-Just-in-Sequence-current.tex`
  (original investigation) and
  `slides/sas-Reference-Point-Parable-Father-Doctor-Dialogue-current.tex`'s
  own v1-7-0 comment (content-stream evidence, and the project-wide scan
  for other instances) are the worked write-ups.

  The corollary is worth stating separately, since it cuts the other way:
  when an overlay *should* sync with the last reveal step, placing it
  after the pauses and writing no overlay spec at all is a legitimate,
  deliberate idiom — `slides/6ux-Example-51-BMA-Payback-Table-current.tex`
  uses exactly that for its summary chart. Don't "fix" those.
- Definitions/formulas/examples/caveats — plain beamer blocks, themed by
  the SlideMage theme: `block`, `exampleblock`, `alertblock`, plus three project-added
  ones — `referenceblock` for reference/citation-style callouts,
  `definitionblock` for a definition that should stand out from an
  ordinary `block` at a glance: same colors/margins/font as `block`, just
  with a `$\triangleq$` symbol flush right in its own title bar; and
  `infoblock` for a supplementary/informational aside, blue-themed
  (`bg=c_secondary_blue`) with a circled-i marker flush right in its own
  title bar. `slides/4uq-Definition-of-Capital-Market-Efficiency-current.tex`,
  `slides/dny-Leasing-Definition-current.tex`, and
  the manual's slide `1x6` (Blocks, all six side by side) are worked
  examples. All six span the full frame
  width like any other block; for one narrow enough to place freely (e.g.
  beside a table, inside a tikz overlay `\node`), use `SMFloatingBlock`
  instead — same title/body colors and font as `block`, just wrapped in an
  extra minipage of the caller's own chosen width:
  `\begin{SMFloatingBlock}{5cm}{Title} ... \end{SMFloatingBlock}`.
  `slides/ha9-Monacorp-Truck-Lease-Breakeven-Rent-current.tex` is a worked
  example. `infoblock`'s own floating counterpart is
  `SMFloatingInfoBlock` (same two-argument call shape), typically
  anchored top-right against the institute logo via the same absolute-tikz-
  overlay corner pattern the institute logo itself uses, with a fixed
  `-\SMContentTopAlign+6.02pt` intrinsic gap correction on the anchor
  node (confirmed empirically, not derived — see
  `\SMFloatingInfoblockRightAlign`'s own comment in
  `SlideMage_base.tex`) —
  `slides/k4p-Introductory-Question-Answer-current.tex` and
  `slides/2s4-EN-Groups-SE-COF-current.tex` are worked examples.
- Title slide: `\titleframe{Title}{Author\\Term}` — see "Special frame types"
  below (this replaces the older
  `\begin{frame}[plain,noframenumbering]\titlepage\end{frame}` convention).
- Section dividers: use `sectionframe` (see "Special frame types" below),
  loaded like any other slide via `\slide{}` — **not** the theme's own
  automatic section-divider frame (`\SMDividerFrames`). `\section{Title}` (placed right
  before that chapter's `sectionframe` `\slide{}` call, titled to match it
  exactly) is still worth adding on top, purely so the chapter feeds
  `\tableofcontents`/the outline (see `slides/nkj-Agenda-current.tex` for
  a slide built entirely from `\tableofcontents`) — the Gotham theme
  would *also* have auto-inserted its own plain, unstyled divider frame plus a
  mini current-section-highlighted outline frame there. The SlideMage theme
  keeps that feature but off (`\SMDividerFrames{none}`, see
  `SlideMage_setup.tex`), so `\section{}` only feeds the outline, without side
  effects on the frame sequence itself.
- Single key-statement slide: `\begin{frame}[standout]{...}\end{frame}`.

The manual's chapters "Frame types" and "Content and layout" demonstrate
all of the above, one layout per slide, each with its own source beside it
(`1y8` standardframe, `1wa` columns and tables, `1x6` blocks, `1xf`
standout) — copy from whichever's closest when starting a new slide.

`standardframe` content is top-aligned (not beamer's default vertical
centering) and its first itemize level sits flush with the frame title, with
each deeper level indented just enough for its dash to land under the text
of the level above. Pass `[c]` explicitly (`\begin{standardframe}[c]{Title}`)
if you want a particular slide vertically centered instead.

## Layout helpers (instead of per-slide adjustments)

**Names:** everything this framework adds is named `\SM...` (`\SMContentTopAlign`,
`\ifSMInstructorVersion`, TikZ style `SMImageBorder`, environment `SMTable`);
no `\gotham...` name is left: up to v5.2.0 the framework's own macros were
`\gotham...`, up to v8 so were its environments, counters, TikZ styles and beamer
templates (`gothamtable`, `gotham arrow`, ...), and up to v8 the vendored Gotham
theme's own names (`\gothamFootlineVOffset`, `\gothamInstituteLogoSquare`, ...), which are
`\SM...` since v10.1.0 (`\SMFootlineVOffset`, `\SMInstituteLogo`, ...).
Project compatibility migrates a project that still uses them when it is opened;
`python -m slidemage.sm_rename <project folder>` (`--dry-run` first to see the
counts) does the v5.2.0 part.

Added 2026-09-30, after an audit found the same hand-measured fixes repeated
across hundreds of slides (and silently going stale whenever a central value
changed). Existing slides were switched over where the result is
pixel-identical; everything below is what new slides should use.

- **Top Margin is automatic.** Every top-aligned `standardframe` (and
  `figureframe`, `highlightframe`, `sideimageframe`) measures where its first
  visible content landed -- a text line's top, an image's or a table rule's
  top edge -- and moves its body onto the Top Margin line on the next compile
  (recorded in `<jobname>.top`, the way `\SMFinalStateForStudents` uses
  `<jobname>.ovl`; latexmk reruns by itself). No more
  `\SMIncreaseContentTopShift`/`\SMReduceContentTopShift` values:
  they still compile but no longer matter. A slide that is full never gets
  pushed down into its footnotes/footer -- the correction stops 1pt above
  them. Absolute overlays (corner images) are not moved; they are placed on
  the margin by `\cornerfigure` already. Exceptions: `[c]` frames,
  `sectionframe`, a `\progressstrip` frame, and any frame preceded by
  `\SMManualTopMargin` (keeps the hand-placed position). A deck can
  switch the whole mechanism off with `\SMAutoTopMarginfalse`.
- **`\cornerfigure[height=5cm, border]{media/chart-x.png}`** -- an image in a
  corner of the content area as a zero-space overlay. Give `width=` or
  `height=` (the other follows from the aspect ratio) and the argument is the
  image file; `border` adds the yellow image border. Other keys:
  `corner=ne|nw|se|sw|e|w` (default `ne`; `e`/`w` = on the Right/Left Margin,
  centered between Top and Bottom Margin), `xshift=`, `yshift=`, `node={...}`.
  Without `width`/`height` the argument is arbitrary content; `block` for a
  `SMFloatingInfoBlock` (lifts it by its own top padding, aligns its
  visible right edge with the logo).
- **Borders position the figure:** a node with the `SMImageBorder` style has
  its anchors on the border's *outer* edge, so a bordered figure anchored at a
  margin has its border on the margin; without a border the image's own edge
  is on it.
- **`\begin{besidefigure}[height=5cm, border]{media/chart-x.png} ... \end{besidefigure}`**
  -- text next to a corner figure (same keys as `\cornerfigure`, plus
  `gap=`, default 12pt); the text column is exactly as wide as the room left
  of the figure, measured from the figure itself. The figure's top edge is
  lowered so that it meets the **cap height** of the column's first line (the
  capitals' tops, not the tallest glyph: parentheses, accents and ascenders
  reach higher), or the top of a rule or image that starts the column (a
  table's `\toprule`), instead of that line's box (which sits on the Top
  Margin and starts above the letters). With `border`, the border's outer edge
  meets it. `\SMBesideFigureTopGap` is `auto` by default; set it to a length
  (such as `0.2em`, the fixed amount before v0.14.24) for that amount instead;
  `yshift=0pt` among the keys puts the figure on the margin again.
- **`\fitfigure[top=here|margin, gap=6pt, valign=, halign=, bottom=, node=]{file}`**
  -- an image as large as it fits (aspect ratio kept) between the current
  position (or the Top Margin) and the Bottom Margin, Left to Right Margin.
- **Bottom Margin** is now a length, `\SMContentBottomAlign`: the footer
  box plus the same gap the Top Margin leaves below the title bar.
- **`\begin{SMTable}[gap=12pt]{lccc}`** -- flush table edges (rules end
  at the text) with the column gap built in; after a `p`/`m`/`b` column the
  gap is a real separator. Without the option a SMTable is unchanged.
  Inside any block the rules are dark automatically.
- **Floating blocks** (`SMFloatingBlock`/`...exampleblock`/`...infoblock`)
  pad their body themselves: `[top=2mm, bottom=1.2mm]` by default, `0pt`
  for none.
- **Reveals:** `\deckitem<3->` (an item revealed in the instructor deck, a
  plain `\item` in the student decks -- no more writing the item twice);
  `\deckreveal*`/`\deckrevealfinal*` keep the content's space on the earlier
  steps (nothing jumps when it appears); TikZ `visible on=<3->` does the same
  for a drawing element.
- **Small ones:** `\shrinklists{1|2|3}` (all list levels one/two/three sizes smaller; 3 is
  `\scriptsize` throughout, the floor),
  `\EUR` (euro sign in text and math), `\SMTikzmark{name}`, TikZ styles
  `SMHighlight`, `SMDottedHighlight`, `SMArrow`.
- **`\SMCodeFile[keys]{snippets/abc-1.tex}`** (since v5.11.0) -- LaTeX
  source on a slide, read from its own small file at the project root (the
  slide then needs no `[fragile]` frame, and the code is exactly the text
  in that file): Fira Mono on a light gray panel, every control sequence and
  every comment in its own color. The three colors are named colors a
  template sets before `\input{SlideMage_base}` (since v5.17.0):
  `SMCodeKeywordColor`, `SMCodeCommentColor`, `SMCodeBackgroundColor`; a
  template that doesn't set them gets the highlight color, `c_primary_gray`
  and `c_tertiary_gray`, which is unreadable with a yellow or orange
  highlight color -- so a template with such a highlight color sets a dark
  blue, a dark gray and a lighter panel, all at least 5:1
  contrast. The keys go to `\lstinputlisting`
  (`firstline=`, `lastline=`, `basicstyle=\SMCodeFont\tiny`, ...); the size
  is `\SMCodeSize`. Write the files in ASCII (umlauts, dashes, `·`, `…` and
  `→` are mapped). The transcript shows the file as a code block, and the
  pre-render check reports a missing file. Name them after the slide:
  `snippets/<slide id>-<n>.tex`. The panel is a box that holds everything it
  draws (since v5.14.1), so beside text in `columns[T]` both start on the
  Top Margin.
- **`\SMCode{text}`, `\SMCmd{name}`** (since v5.13.0) -- code in running
  text: Fira Mono Regular at 90% (`\texttt` is the theme's Fira Mono Bold,
  heavy and wide next to the Fira Sans Light body text). `\SMCmd{slide}`
  prints `\slide`; the argument is typeset, so write `\_`, `\{`, `\}` as in
  any text. The transcript shows both as `code`.
- **`\SMQRCode[height]{media/qr-x.pdf}{caption}`** (since v8.62.0) -- a QR
  code with an optional caption centered under it (`{}` for none): the link,
  or a text such as `QR 1` that the slide refers to. `[height]` defaults to
  `0.6\textheight`; the caption's look is `\SMQRCodeCaptionStyle`
  (`\scriptsize`). An inline box, so several codes go side by side, and
  `\cornerfigure{\SMQRCode{...}{...}}` puts one in a corner. The Source
  view's **Insert** menu, **QR…** under External elements, makes the file: a link (default), an email, a contact
  (vCard), a calendar event or a map location (an address, coordinates or a
  pasted map link; a Google Maps link, a `geo:` URI or OpenStreetMap), with
  a live preview, the recommended height for a seminar room and a lecture
  hall (a phone reads a module from about 500 times its size away; the
  farthest seat is about 4 or 8 screen heights away), PDF or PNG in
  `media/`, and a copy as PDF, PNG, SVG or EPS anywhere else. *On the slide* puts the call where the cursor is or in
  a corner (as `\cornerfigure[corner=se]{...}`, which the **Insert** menu has as well), and a new code has no
  caption unless you choose one; with the cursor on a code's line, **QR** changes that code. The assistant
  makes codes with its `make_qr_code` tool. What a code was made from is
  kept in `media/qr-codes.json`, its alt text in `media/alt-text.json`.
- **`\SMTikzword{name}{text}`** -- a word as a named TikZ node, so an
  overlay arrow can point at it (`(name.south)`, ...) and follows it when the
  layout moves; transcripts keep the word.
- **Text column beside a figure (two minipages):** align them at the top --
  `\begin{minipage}[t]{...}\vspace{0pt}` for both -- and start the text's first
  line with `\SMLineTop`; text and figure then both start on the Top Margin.
  Without `[t]` the minipages are vertically *centered* (LaTeX's default) and the
  shorter column starts lower.
- **`\sectionfigure[keys]{image}`** (in a `sectionframe`) -- the side image
  from the title bar to the footer, flush with the right edge; the frame's
  footnotes (image source included) go into the rotated strip beside it.
- **Footnotes inside a minipage/column** now join the frame's other footnotes
  at the bottom (beamer's `[frame]` footnotes are the default).

## Special frame types

Five more frame types, all converted from `ExampleSlides.pptx`. All five
deliberately reuse as much of `standardframe` — and of each other — as
possible: `sectionframe`,
`figureframe`, and `highlightframe` are literally thin wrappers around
`standardframe` itself (same title bar, logo, footer, bullet styling —
only what's documented below differs); `titleframe` and `quoteframe` can't
be `standardframe` wrappers (both are title-less, and `quoteframe` replaces
the whole body layout) but still reuse its palette, fonts, and margins.
The manual's slides `1jh`, `1y9`, `1i4`, `1rb` and `1mb` are working
demos of all five, one each, in that order (slide `1td` is a gallery of
every frame type).

### Title slide (`titleframe`)

The deck's own title slide — typically used exactly once, at the very start
of a course's first deck. One continuous yellow box — like standardframe's
own title bar — flush with the page's top and left edges and reaching down
far enough to hold both the title and a second line below it (author/term/
whatever), stopping short of the institute logo on the right (same margin as
elsewhere); black text, no footer or frame number:

```latex
\titleframe{Financial Markets}{Stefan Palan\\Summer term 2026}
```

`\titleframe` is a *command*, not an environment — its second argument
becomes the second line's content (plain text, `\\` for line breaks, not an
itemize). This has to be a command rather than an environment with the
content as its body: beamer's frame body is captured by a delimited-argument
macro (`\beamer@collect@@body`) hunting for a literal `\end{frame}`, and a
custom environment whose begin code opens something (a `beamercolorbox`, a
`vbox`, ...) that its end code closes confuses that hunt exactly like the
`columns` example above (same root cause, different environment): compiling
ends in "`! File ended while scanning use of \beamer@collect@@body.`" every
time, however short the body. Taking the content as a normal brace argument
sidesteps the issue entirely, since the whole construction is then
self-contained inside one macro invocation with no begin/end split for
beamer's collector to trip over. `quoteframe` below hits the same constraint
for the same reason.

The box's height (`\SMTitleframeBoxHeight`) is a fixed target for its
*bottom* edge, not for the blank space above the text — that space is
derived from it instead (box height minus the title+subtitle content's own
measured height), so the bottom edge stays put even if a longer title ever
wraps onto a second line; the blank space above just shrinks to compensate
(if a title were long enough to overflow the box entirely, the text would
start above the page's top edge — there's no fallback for that case, since
`titleframe` is normally used once with short, predictable copy). The text
itself doesn't sit flush with the box's bottom edge either — a further
length, `\SMTitleframeBottomPad`, is the space from the bottom of the
last subtitle line's box (its baseline and its depth, to the deepest glyph) to that edge, as it
reads (since v10.10.0; the text box is placed against the edge from the
page's corner, not through the frame's flow, and `tools/check_layout.py`'s
`titlepad` check measures it in the PDF). Until then the hook also held
beamer's offset at the top of a frame body and the 41pt it came to are
8.505pt now.

Two gotchas hit while building this, both fixed and left commented in the
source: `\\` inside the subtitle's text (for a line break) silently breaks,
since beamer redefines `\\` inside every frame to peek for an overlay spec
(`\\<2->`) and that redefinition doesn't expect to run outside its own
frame-body machinery — fixed by locally restoring plain LaTeX's `\\` just
for this construction. And a bare `tikzpicture` used as a page-corner
overlay (for the yellow box and the logo) behaves like an hbox and silently
opens an implicit paragraph, which broke the vertical spacing computed
just after it (glue meant to push the text down came out as *horizontal*
space instead) — fixed the same way the footer's own yellow box already
does, by wrapping each in `\vbox to 0pt{\vss ...}`.

### Section overview (`sectionframe`)

Same layout as `standardframe` — footer, logo, bullet styling all completely
unchanged — except the title bar is much taller (about a third of the page)
and set in a bigger font, and the body text is a step bigger too, so it
reads as "somewhat greater focus" and is unmistakable at a glance when
flipping through slides. Still the deck's usual yellow-background/black-text
look, not an inverted color scheme:

```latex
\begin{sectionframe}{Efficient Market Theory}
	\begin{itemize}
		\item Definition
		\begin{itemize}
			\item Implications
			\item Forms
		\end{itemize}
		\item Tests
		\item Evidence
	\end{itemize}
\end{sectionframe}
```

The taller bar isn't a second box drawn on top the way `titleframe`'s is —
it grows the SlideMage theme's *own* title box instead, by locally overriding
the length that theme already sizes it from
(`\SMFrametitleBottomPadding`) plus the title font size, calibrated
against the rendered PDF to land the bar at almost exactly a third of the
page. Growing the theme's own box like this (rather than fighting it with a
separately-drawn one) means the white-patch-behind-the-logo machinery keeps
working *mostly* unmodified — except for one part of it that had to be
switched off: alongside the small patch that clears the logo's own column,
that machinery also paints white, full page width, from the logo's bottom
edge down to the title box's true bottom edge, to trim away what's normally
just a ~1-2pt sliver of yellow poking out past the logo on an ordinary short
bar. On a bar this tall, that "sliver" is most of the box — silently wiping
out nearly all the yellow with white the first time this was built.
`\SMFrametitleFullHeightYellow` is `sectionframe`'s opt-out for that
specific patch (set the same way, and reset the same way, as
`\chapterlogo{}`'s path).

The title text is bottom-anchored within the bar — sitting about half a
line height above the bar's bottom edge, growing *upward* for a title long
enough to wrap onto a second line, rather than top-anchored the way
the theme's own template flows by default (which would instead leave a
growing gap *below* a wrapped title). the theme's template has no built-in way
to do this — its only two knobs are the top/bottom padding struts, both
anchored to one end of a single top-down flow — so
`\SMFrametitleTopPadding` is computed fresh for every `sectionframe`,
from a separate measurement of the title text's own rendered height
(`\SMSectionframeTitleBox`, built with the same font/approximate width
the theme gives it) rather than left at a fixed value:
`toppading = boxHeight - bottompading - measuredTitleHeight` (plus a small
empirically-measured correction — the theme's real leading strut doesn't
behave quite like a plain measured `\vbox`, see the comment above
`sectionframe`). A longer/wrapped title therefore shrinks toppading
automatically, pushing the whole title block up rather than changing the
gap below it.

**Since v10.8.0 the bar is placed by the title's own material, not by four numbers measured at Fira.**
`\SMSectionframeBoxHeight` is the bar's height (85.34pt = 85.02bp, what the bar measured since v5.28.0). The
bar's content (the strut, the title, the bottom strut) is typeset once into a box by the same
`beamercolorbox` the frame title template uses, with a top padding as large as the bar; the box is that
padding plus a constant high from there on, so the padding that gives the bar its height follows, for any
title and any number of lines. The last baseline lies the depth of a `\strut` of the title font plus
`\SMSectionframeTitleGap` (`0.5436em` of the title font, 11.27pt for Fira Sans) above the bar's bottom
edge, which is where the old `\SMSectionframeBottomGap+\SMSectionframeBottomPadCorrection` (19.90pt) put it.
`\SMSectionframeRefDepth`, `\SMSectionframeBottomGap`, `\SMSectionframeBottomPadCorrection` and
`\SMSectionframeHeightCorrection` are gone (a template or profile that still sets one gets an error);
`\sectionfigure` starts `\SMSectionframeBoxHeight + 0.12bp` below the page's top edge. The text that
follows describes the formula that version replaced.

**Since v5.28.0 every `sectionframe` bar is 85.04 bp tall, whatever the title.** The
title measurement now starts with a `\strut` (one line height for every title, so tall
letters like f/l/d no longer shift the bar) and the formula subtracts a fixed
reference depth, `\SMSectionframeRefDepth` (4.42pt), instead of the title's own depth;
`\SMSectionframeHeightCorrection` was recalibrated to 16.03pt for that. `\sectionfigure` and
`\SMSectionframeTrueBoxBottom` use the same constant. The body text starts 1.5pt lower than
before (`\SMSectionframeContentDrop` 11.5pt). Put the chapter intro in a top-aligned
`minipage[t]` and call `\sectionfigure` last in the body (it starts a paragraph line of its
own). The next paragraphs describe the behavior before v5.28.0, where this was
title-dependent.

**This toppading formula has a real, confirmed side effect: the bar's own
visible height depends on whether the title text has any descenders (`g j p
q y`), not just on `\SMSectionframeBoxHeight` (2026-07-25, direct
instruction: "the image extends into the title box" on
[neb](example/slides/neb-Market-Environment-Section-Overview-current.tex)/
[u97](example/slides/u97-Household-Finance-Section-Overview-current.tex) — root-caused
after their own images, placed flush against `\SMSectionframeBoxHeight`
directly, turned out to sit ~4.2pt too high; see those two files' own header
comments for the fix actually applied).** `\SMSectionframeBoxHeight`
(85.04pt) is only the *target* this formula solves for — by construction,
`toppading + measuredTitleHeight + measuredTitleDepth + bottompading` should
algebraically equal `\SMSectionframeBoxHeight + \SMSectionframeHeightCorrection`
regardless of title content, since the formula solves for toppading from the
other three. In practice it doesn't stay constant, because the theme's own
`\SM@frametitlestrut@start`/`@end` (Gotham's `\gotham@...`, kept from its code) don't actually implement
"toppading + title + bottompading" as three independently-stacked lengths the
way that algebra assumes:
- `@start` is a zero-depth `\rule` of height `toppading + \totalheightof{X}` —
  a *fixed reference glyph* ("X", no descender), not the real title text. Its
  height dominates the line, so the line's rendered height ends up
  `≈ toppading + capheight`, not `toppading + <real title's own ht>`.
- `@end` is a zero-height `\rule` of depth `bottompading` (19.90pt for
  `sectionframe`, `\SMSectionframeBottomGap+\SMSectionframeBottomPadCorrection`)
  — a *fixed* depth, not the real title's own depth.
- The real title text (`\insertframetitle`) sits between these two struts and
  contributes its own real height/depth to the same line — but a line's
  rendered depth is the *max* of every contributor's depth, not a sum. Since
  `bottompading` (19.90pt) is far bigger than any real title's own descender
  depth (measured directly: `0.25pt` for a title with none, e.g. "Market
  Environment"/"Household Finance"; `4.42pt` for one with any, e.g. "Capital
  asset pricing model"/"Measuring and managing risk" — the exact letter or
  count of descenders doesn't matter, only whether at least one is present),
  `bottompading` always wins there — so the real title's own depth is *never*
  actually given back anywhere in the rendered box.

Net effect: the toppading formula's own `- measuredTitleDepth` term shrinks
toppading (and therefore the strut's own height, and therefore the whole
box) by the title's real descender depth, but nothing anywhere else adds
that same amount back. A title with **no** descenders renders the bar at
its full, undiminished height (confirmed directly, PyMuPDF vector-fill
measurement: 89.19pt); a title with **any** descender renders it ~4.15pt
*shorter*, landing almost exactly on the 85.04pt target instead (confirmed
the same way, both
[tyn](example/slides/tyn-Capital-Asset-Pricing-Model-Section-Overview-current.tex)
("Capital asset pricing model") and
[vtm](example/slides/vtm-Measuring-and-Managing-Risk-Section-Overview-current.tex)
("Measuring and managing risk") land at 85.04pt too, both titles with a
descender). This is presumably a coincidence of whichever title was on
screen when `\SMSectionframeHeightCorrection` was originally calibrated
(a descender'd one), not a design choice — but it means
**`\SMSectionframeBoxHeight` was never actually a title-independent
constant**, and anything anchoring itself directly against it (as neb/u97's
own decorative-image overlay does, the `sideimageframe` technique from
"Side image" below applied to `sectionframe`'s own box) needs the bar's real,
per-title rendered height, not this target.
`\SMSectionframeTrueBoxBottom` (`SlideMage_base.tex`, right
after `\SMSectionframeBoxHeight`'s own definition) is that measured
value — but it's **only valid for a title with no descenders**, matching the
two slides (neb/u97) that currently use it; a *different* sectionframe with
a descender'd title (like tyn/vtm above) should keep anchoring against
`\SMSectionframeBoxHeight` directly instead (already correct for them,
confirmed the same way), and a sectionframe whose title text might change
in the future should re-measure (real vector fill, not a visual guess) as
part of that edit rather than assume either constant still applies.

The institute logo, though, stays exactly where it sits on every other
frame type — even though the theme normally vertically centers it against the
title's own baseline (which would otherwise drag it down along with a
bottom-anchored title). `\SMFrametitleLogoFixed` is `sectionframe`'s
opt-in for the frametitle hook to redraw the logo at a fixed page-corner
position instead of wherever the title line puts it (same
set-before/reset-after mechanism as `\SMChapterLogoPath`/
`\SMFrametitleFullHeightYellow` above) — the white patch behind it
already covers the logo's full column down to the bar's bottom edge
regardless of which position is used, so this doesn't need any patch
changes of its own. `\SMSectionframeContentDrop` adds a little extra
room below the bar before the body content starts, on top of
`standardframe`'s usual pull-up.

A long title (long enough to wrap onto a second line, which is common at
`\huge`) needed one more piece: the theme's own frametitle template puts the
institute logo directly after the title text on the *same paragraph line*,
with a forbidden break point between them, and `sectionframe` doesn't use
that inline logo at all (it draws its own, at a fixed position, as above) —
so `sectionframe` switches to its own frametitle template variant,
`SMNoInlineLogo`, that drops the inline logo entirely and instead
reserves the same horizontal margin for it via `rightskip` (kept ragged, not
justified, so a wrapped line doesn't stretch its word-gaps to fill that
reserved margin). Hyphenation is also switched off for the whole
environment, so a line break only ever lands between words.

### Quote (`quoteframe`)

No title (a quote doesn't need one), but the institute logo shows as usual,
and the usual footer still shows too (unlike `titleframe`, which drops it —
a title slide is a one-off outside any particular course content, while a
quote is still one slide *among* a deck's others, worth being able to
reference by its footer slide ID like any other). The quote itself is
large, italic, and black on a yellow full-bleed block — the same style as
`titleframe`/`sectionframe`'s own title boxes (flush top-left, stopping
short of the logo), reaching down to 80% of the page — with opening/closing
curly quotes added automatically; write the quote text with none of its own:

```latex
\quoteframe{One of the funny things about the stock market is that every
	time one person buys, another sells, and both think they are astute.}%
	{William Feather, 1889-1981}
```

The second argument is the person it's from, set smaller/plain/italic,
below the yellow block and right-aligned to *its* right edge (not the
page's usual text margin) — pass an empty second argument (`{}`) for an
unattributed quote.

Two rules for the rest of the slide:

- **Source line:** put `\quotesource{...}` *before* `\quoteframe`, as every
  quote slide does. A plain `\source{}` after it lands outside the frame
  and produces an extra, nearly empty page carrying only the footer.
- **Reveal steps:** the quote text may contain `\conditionalpause`,
  `\uncover` and the like, to reveal it sentence by sentence. It is set in
  a `\parbox` (rather than the node's own `text width`) precisely so that
  works, and so the reveal doesn't cover the source line and footer that
  follow it; see the comment above that node in
  `SlideMage_base.tex` for the two beamer/TikZ failures this
  avoids. Existing quote slides render pixel-identically.

Every piece of this — box, logo, quote text, attribution — is drawn as a
zero-space overlay anchored to absolute page coordinates, rather than any
of it flowing through the frame's normal vertical list (the same
`\vbox to 0pt{\vss ...}` pattern used elsewhere in this file). That
sidesteps needing to know or cancel out beamer's own default top-of-frame
spacing, since nothing here is positioned relative to the frame's own flow
at all. Like the other page-corner overlays in this file, this needs the
usual second compile pass (see "Title bar and logo" above).

### Figure only (`figureframe`)

Same `standardframe` layout (title, footer, `\source{}` for the usual
"Source: ..."/"Image source: ..." line), but meant for a slide that's just
a figure, with the figure positioned via `\figurecenter` (call inside the
frame body, right before the figure) rather than left-aligned, which is the
default:

```latex
\begin{figureframe}{Correlation between DJIA stock returns over 15 years}
	\includegraphics[height=0.7\textheight]{correlation-matrix}
	\source{Source: Own illustration, data from Yahoo! Finance, 24.02.2026.}
\end{figureframe}
```

```latex
\begin{figureframe}{Title}
	\figurecenter
	\includegraphics[width=0.6\linewidth]{diagram}
\end{figureframe}
```

`\figurecenter` is plain `\centering` under a more discoverable name,
nothing more — unlike `\chapterlogo{}`/`\sidefootnotes`, it isn't an opt-in
flag called *before* `\begin{figureframe}`, since there's nothing here for
the frame's own opening code to read: it just needs to take effect exactly
where it's called, like any other formatting declaration. Vertical
placement is `standardframe`'s own `[t]`/`[c]` (figureframe's optional
argument passes straight through), so `\begin{figureframe}[c]{Title}`
vertically centers exactly like `\begin{standardframe}[c]{Title}` already
does; `\figurecenter` only ever affects the horizontal axis.

### Full-bleed image (`fullbleedframe`)

For a slide that's *only* a full-screen image — no title, no footer, no
logo — unlike `figureframe`, which always keeps `standardframe`'s usual
chrome:

```latex
\fullbleedframe{media/photo-recruitment-flyer.png}
```

The image is scaled to fit the slide while keeping its own aspect ratio
(`\includegraphics`'s `keepaspectratio`, capped by width *and* height
together); whatever's left over on the binding axis is filled by a solid
black backdrop (`\SMFullBleedBlack`, a fixed HTML black — deliberately
*not* a `\colorlet` of `c_primary_dark`, so this stays neutral even if
that color is ever restyled) rather than showing the frame's usual white
canvas. A single command, not an environment — same reasoning as
`\titleframe`/`\quoteframe`.

### Side image (`sideimageframe`)

A `standardframe` that always carries one auto-placed image — formalizes
the ad-hoc "side filler image" technique used on e.g.
`slides/dfc-Angel-Investors-current.tex` into a reusable frame type,
rather than hand-repeating the same overlay/positioning math per slide:

```latex
\begin{sideimageframe}{Title}{media/photo-example}
	\begin{itemize}
		\item ...
	\end{itemize}
	\source{...}
\end{sideimageframe}
```

The image is positioned flush to three edges: top against the title bar's
own bottom edge, right against the page's own right edge, bottom against
the footer box's own top edge — scaled by *height* to exactly fill that
gap (`keepaspectratio`, so width follows from the image's own aspect ratio
rather than being forced to some separate target), anchored at the page's
north-east corner so the top/right touches come for free and the height
alone guarantees the bottom touch too.

Footnotes on a `sideimageframe` are automatically rotated along the page's
left-of-image margin (`\sidefootnotes` under the hood, switched on by the
frame type itself, not something the caller needs to opt into) — with the
strip's own horizontal position computed from the image's actual rendered
width, so it always sits immediately left of the image rather than at the
page's raw right edge (which would run underneath the image instead, the
same collision `sidefootnotes` has to actively avoid on
`slides/u29-Implications-of-Capital-Market-Efficiency-Prices-current.tex`).
`slides/xmp-Implications-of-Capital-Market-Efficiency-Considerations-current.tex`
is a worked example.

### Presenter-attention slide (`highlightframe`)

A `standardframe` with two things about it made unmistakably different — the
title bar's *and* the footer's background color, both together — so a
presenter can never flip to it without immediately noticing:

```latex
\begin{highlightframe}{Implications of Share Repurchases}
	\begin{itemize}
		\item Share repurchase is equivalent to dividend if there are no taxes
	\end{itemize}
\end{highlightframe}
```

Everything else — body, logo, bullet styling — is exactly `standardframe`'s
own. The accent color is the named color `SMHighlightColor`, set via
`\colorlet` rather than baked directly into the environment, so retargeting
every `highlightframe` in a deck to a different color — title bar and
footer both — is still a one-line change
(`\colorlet{SMHighlightColor}{...}`).

### Step strip (`\progressstrip`)

An edge-to-edge strip in the institution's tertiary yellow, flush below the
title bar, that lists a short chain of steps joined by arrows and underlines
the current one, for a run of slides that walk through the same chain
(written for the Publishing masterdeck's "Field > Topic > Question" slides).
Call it as the very first thing in a `standardframe`:

```latex
\begin{standardframe}{General research strategy}
	\progressstrip{Field,Topic,Question}{1}   % 1 = "Field" underlined
	\begin{itemize} ... \end{itemize}
\end{standardframe}
```

The strip is a zero-space absolute overlay (so it can span the whole page
width); the macro's trailing `\vspace` reserves its height, so no
`\SMIncreaseContentTopShift` is needed.

## Title bar and logo

The institution's logo (a copy of the logo image with its hidden transparent margin
trimmed off, so its margins are exact rather than inflated) sits vertically
centered in the title bar, with the same small margin on all sides. The bar is
made to visually stop short of the page's right edge by painting a white
patch (sized to the logo, spanning the full height of the bar) over that
corner and redrawing the logo on top of it, so the logo ends up on white
instead of on the bar color. A second white patch spans the *full width* of the bar
from the logo's bottom edge down to the bar's actual bottom edge, so the
bar appears to end flush with the logo's bottom rather than extending
further down under the title text too (width and top position unchanged).

**This requires compiling twice.** The white patch is positioned using a
tikz `remember picture` node that marks the bottom of the title bar; like any
`remember picture`, its coordinates are only available in the `.aux` file
written by the previous run, so the very first compile of a new/cleaned deck
will be missing the patch and logo on the title bar (compile it again and
they'll appear). This matches normal LaTeX practice for cross-references and
the table of contents, which also need a second pass.

### Chapter logo

Any `standardframe` can optionally show a second, topic-specific logo (e.g.
an icon for the current chapter/section) immediately to the left of the main
institute logo, on its own white patch. Opt one frame in by calling
`\chapterlogo{path/to/image.png}` *before* that frame's `\begin{standardframe}`
(it must come before, since the frame title — and the logo drawing it
triggers — is typeset as part of `\begin{frame}` itself, before any frame-body
content runs):

```latex
\chapterlogo{media/chapter-logo-sustainable-investment-cropped.png}
\begin{standardframe}{PAIs}
	...
\end{standardframe}
```

`standardframe` automatically resets this on `\end{frame}`, so it only
applies to the one frame that follows the `\chapterlogo{}` call — every other
slide is unaffected unless it opts in the same way. The chapter logo is drawn
at the same height as the main logo, with exactly one `\SMFrametitleRightPadding`
of margin on both sides (to the main logo, and to where the bar
resumes) — the same length already used around the main logo, not a new
constant.

**Crop the source image first**, the same way the main logo
is: `\chapterlogo{}`'s margins are measured against
the image file's own edges (via `\settowidth`), not against whatever icon is
visually drawn inside it. A source image with baked-in whitespace around the
icon (common — the sustainable-investment icon above had ~30% padding on each
side, asymmetric) makes the two margins visibly unequal despite the code
being exactly symmetric. Crop to the icon's tight bounding box before using
it (keep the original alongside it, as `media/` does here: the plain filename
is the untouched source, `-cropped` is what slides actually reference).

### Color palette

A template lists its color modes in its first 30 lines, `% SlideMage modes: light, dark`
(the first is the base mode), and declares them to the framework with
`\SMDeclareMode{light}{}` and `\SMDeclareMode{dark}{dark}`; `\SMSetRole` and `\SMSetColor`
lines set what a mode changes (`latex/SlideMage_setup.tex`, "Color modes and role colors").
The `dark` preset mixes the canvas from `c_primary_dark` with 17 % white and cards with 23 %,
with white text and links and black text on colored fills. Slides that should follow the
mode use the role colors `c_text`, `c_canvas`, `c_card`, `c_line`, `c_text_muted`,
`c_text_on_accent` and `c_link`; a palette name such as `c_primary_dark` is one color in
every mode. (The switch `\SMDarkMode` and the `% SlideMage dark mode: true` header were
removed in v0.16.0.)

Both shipped templates (SlideMage and Grayscale) offer light and dark. Their dark mode is the
preset plus lighter values for the palette colors slides write as text and lines and that are
too dark on the dark canvas (`\SMSetColor` lines: the highlight color and the `c_custom_*`
colors), each at least 4.4:1 there, so `\textcolor{c_custom_red}{...}` stays readable without
touching the slide; bullets, rules, image borders and markers follow. Grayscale's title bar turns
dark with white text. A theme makes its own dark mode readable the same way: give each accent
that slides use as text a dark-mode value, and keep white text off those colors (a node with
`fill=c_primary_highlight` writes `text=c_canvas`, white in light mode).

The source editor's **Color** menu lists the role colors first, each with what it is for, then the
palette. Its swatches show the colors of the deck's theme in the mode of the view shown (a
view's own `theme:mode` included), read from the template's lines the way the framework resolves
them, so switching a deck to dark turns the `c_text` swatch white and shows each palette color
with the value the theme gives it in dark mode.

The **Fontsize** menu next to it lists LaTeX's size commands from `\tiny` to `\Huge` and puts the
selection in a group with the one chosen: `{\small ...}`.

Every color the preamble defines follows a `c_<tier>_<hue>` naming scheme
(e.g. `c_secondary_blue`), usable anywhere a color name is expected
(`\textcolor{c_secondary_blue}{...}`, `fill=c_secondary_blue`
in tikz, etc. — see the manual's slide
[slides/1u5-EN-Color-and-Emphasis-current.tex](example/slides/1u5-EN-Color-and-Emphasis-current.tex)
for `\textcolor{}` in body text). These names are shared machinery, defined
once per institution in that institution's own `SlideMage_template_*.tex`
(see the directory layout above for the base/institution-layer split) with
different hex values — a slide
that uses `c_secondary_blue` renders in a different blue
depending only on which template the deck `\input{}`s, with
no change to the slide itself. For a visual reference of all of them under
whichever preamble is currently loaded — see the swatches on the manual's
slide [slides/1pf-EN-One-Look-Several-Institutions-current.tex](example/slides/1pf-EN-One-Look-Several-Institutions-current.tex)
(until v5.16.0 a demo slide, `ZZM`, showed a tikz `\foreach` grid of
colored boxes, one loop over all the color names). Watch for one gotcha if
extending that list: a multi-line `\foreach ... in {...}` list needs a
trailing `%` at the end of every line (including the last item before the
closing `}`) — without it, the newline before the closing brace becomes part
of the last item as a literal trailing space, breaking that one color's name
("Undefined color" from `xcolor`, easy to misdiagnose as a typo in the color
name itself rather than stray whitespace).

The list is sorted by relevance, not alphabetically or definition order: the
four primary colors first (`c_primary_dark`, `c_primary_highlight`,
`c_primary_gray`, `c_primary_white`), then the secondary colors (six hues,
each paired with its tertiary/lighter variant), and finally the three
`c_custom_*` colors last — unlike every other color here, not part of any
institution's official palette, just supporting colors this project defines
itself (see each one's own `\definecolor` comment in whichever
`SlideMage_template_*.tex` is current); the name flags that on sight, so
it doesn't get mistaken for an official palette color when picking one for
something new.

### Footnote markers

Footnotes use symbol markers — by default a currency-sign sequence, `£`, `¥`,
`₹`, `₽`, `₺`, `₴`, `₪`, `₫`, `₦`, `₡`, `₩`, `ƒ`, `¢`, `€` — rather than
numbers, restarting from the top of the sequence on every slide — unlike
plain LaTeX/beamer, where footnote numbering runs cumulatively across the
whole deck by default. `\source{}` counts as a footnote for this purpose but
never shows a marker of its own, so it doesn't take a slot in the sequence
for that slide's real footnotes.

The markers are plain Unicode characters typeset in the slide's own text font
(Fira Sans), not LaTeX's `\fnsymbol` (which renders in math mode, and this
theme deliberately leaves math on LaTeX's Computer Modern default — see
`beamerthemeSlideMage.sty`'s `no-math` option to fontspec — so `\fnsymbol`'s
markers would visibly mismatch the surrounding Fira Sans text, most obvious
as a marker that looks shifted out of alignment next to flush-left text like
a `\source{}` line with no marker of its own).

The sequence itself is a plain list, overridable with `\setfootnotesymbols{}`
(comma-separated, any length, any order):

```latex
\setfootnotesymbols{†,‡,§}     % from here to the end of the deck
```

Call it once per deck (e.g. right after `\input{SlideMage_template_slidemage}`) for a
project-wide style, or partway through to change the marker set from that
point on. If a slide has more footnotes than the list has entries, indexing
wraps back around to the start rather than erroring.

`\SMSetFootnoteMarkers{}` picks another style for the markers, `symbols` (the
sequence above, the default), `boxed` (the footnote's number in a thin rounded
box) or `dice` (die faces: 1 to 6 one die, above that the number in base 6
with the digits 1 to 6, so 7 is two dice, one-one, and 13 is two-one):

```latex
\SMSetFootnoteMarkers{dice}    % from here on; {boxed}, {symbols} likewise
```

A template says it once after `\input{SlideMage_setup}`; a deck or a slide can
say it from any point on, and inside a group `{...}` it holds to the group's
end. `\setfootnotesymbols` changes only the symbol list, never the style. In
running text the markers are scaled to 75%. The manual's appendix slide 2mk shows both
styles live.
[slides/2rg-EN-Footnote-symbol-options-current.tex](example/slides/2rg-EN-Footnote-symbol-options-current.tex)
(in the manual's appendix; `ZZU` until v5.16.0)
is a reference sheet of candidate symbols — every character on it was checked
to actually exist in Fira Sans (many "obvious" choices, like card suits or
star dingbats, silently render as a blank box in this font and were left
off); it also shows each candidate at actual footnote size, since a symbol
that reads fine at slide-title size can turn into an illegible smudge at
3.2pt. When adding to that list, check new candidates the same way: drop them
into a throwaway frame, compile, and grep the log for "Missing character".
`verify_footnotesymbols.tex` is a compilable regression deck for the override
mechanism itself (default sequence, a custom short list with wrap-around, and
an arbitrary custom list).

### Source citations

For a "Source: ..."/"Image source: ..."/etc. citation line — common at the
bottom/edge of a converted PowerPoint slide, but not anchored to one specific
word the way a real footnote is — use `\source{citation}` inside a
`standardframe`:

```latex
\source{Source: Regulation (EU) 2019/2088, \href{https://...}{https://...}, in the version of 09.01.2024.}
```

This renders exactly like the slide's other footnotes (same font, spacing,
right-alignment, and the same stretch-to-sit-just-above-the-footer behavior),
but with no marker — neither inline in the body text nor next to the note
itself. Unlike a real footnote, no label is added automatically — write
"Source:"/"Image source:"/whatever fits as part of the argument yourself, since
it varies. When converting a PowerPoint slide, any bottom/edge source or
citation text should use `\source{}` rather than plain body text.

### Side footnotes

Calling `\sidefootnotes` *before* a `standardframe` (same pattern as
`\chapterlogo{}`) moves that one frame's footnotes — including `\source{}`
lines, which are footnotes underneath — from their usual spot above the
footer to a vertical strip along the right edge of the page, rotated 90°
counter-clockwise: the text starts just above the footer's yellow box and
reads bottom-to-top (left-aligned in the rotated frame, so short footnotes
sit at the bottom of the strip rather than hanging from the title bar), and
the usual bottom footnote area stays empty for content.

```latex
\sidefootnotes
\begin{standardframe}{Title}
	Some claim\footnote{Now typeset along the right page edge.}
	\source{Source: also ends up in the rotated strip.}
\end{standardframe}
```

The switch resets automatically on `\end{standardframe}`, so it opts in only
the frame that follows, and any frame type derived from `standardframe`
inherits it. Two things to know: the strip is drawn as an overlay in the
page margin, so unlike bottom footnotes it doesn't reserve body space — a
frame with very many side footnotes can see the strip encroach on the body
text's right margin; and a footnote with an overlay spec (`\footnote<2->{}`)
shows on *every* overlay slide of its frame in side mode. Like the title-bar
patches, the strip is positioned via a remembered tikz coordinate, so it too
needs the usual second compile pass. The strip's geometry (its vertical run,
top gap, and inset from the page edge) is set by
`\SMSideFootnoteHsize`/`\SMSideFootnoteTitleBlockSep`/`\SMSideFootnoteRightInset`
in `SlideMage_base.tex`; the first is calibrated against the measured
title-bar position and needs re-measuring if the title bar ever changes.

`verify_sidefootnotes.tex` is a compilable demo/regression deck for this:
one frame with normal bottom footnotes, one with side footnotes, one
checking the switch resets.

## Student-version decks (the older two-way mechanism)

> **Which mechanism to use.** This section describes the original
> two-way instructor/handout split. Both real course decks
> (`t-Uni-FM2-2027s.tex`, `t-Uni-IA2-2026w.tex`) instead use the newer
> **three-way deck version system** — `\deckversion[...]` plus
> `\conditionalslide{}`/`\conditionalpause`/`\deckreveal{}` — described
> under "Deck version system" at the end of this file and in
> [SlideMageCommands.md](docs/SlideMageCommands.md). Reach for that one when
> setting up a new course deck. What's below is still live (the demo
> decks `test.tex`/`test-student.tex` that showed it in `example/` were
> retired in v5.16.0). The two do not interoperate:
> `\omitslide{}` is gated on `\ifSMStudentVersion`, which only
> `\studentversion` ever sets, so an `\omitslide{}` in a deck that uses
> `\deckversion[...]` silently does nothing at all — include such a slide
> with `\conditionalslide[versions]{}` instead.

For a course where some prepared slides (answer keys, solutions, internal
notes, ...) should stay out of the version handed to students: `\omitslide{}`
and `\omitslideversion{}` are drop-in replacements for
`\slide{}`/`\slideversion{}` that tag a slide as excludable —

```latex
\omitslide{xyz-Answer-key}                  % instead of \slide{...}
\omitslideversion{xyz-Answer-key}{1-0-0}    % instead of \slideversion{...}{...}
```

— and `\studentversion`, called anywhere in a deck (e.g. right after
`\input{SlideMage_template_slidemage}`), switches that one compile into the "handout"
variant: every tagged slide is skipped entirely (not blanked out or hidden,
but never `\input` at all, so it produces no frame and no blank page), *and*
it forces beamer's own `handout` mode (normally only reachable via the
`\documentclass[handout]{beamer}` class option, too early for a command
called later from a deck's own preamble to use directly -- `\studentversion`
instead late-redefines the same internal switch, `\beamer@currentmode`,
which beamer's overlay decoder reads at frame-processing time, not just once
at class-loading time, so this is safe rather than order-dependent luck).
That collapses every `\pause`/overlay-spec'd frame to a single page showing
the fully revealed state -- verified directly (isolated tests plus this
project's own `standardframe`/footnote machinery combined with `\pause`),
not assumed: no slide converted so far actually uses `\pause`, so until this
was checked, "the student deck has no reveal steps" was true only by
coincidence, not because anything enforced it.
The printed slide *number* still advances for it, though, so numbering stays
in sync between the two decks -- if instructor slide 12 is omitted, the
student deck jumps straight from 11 to 13 rather than renumbering everything
after it down by one. That way "see slide 12" points at the same physical
slide for both audiences, whichever deck someone has open. Without
`\studentversion` (the normal/instructor compile), a tagged slide loads
exactly like any other, with one difference: its footer's slide ID carries an
extra marker, e.g. `(slide id: q4m | omitted from student deck)`, as a
visible reminder while reviewing the instructor deck of what won't reach
students.

The tag lives at the call site in the *deck* file, not inside the slide's own
`slides/ID-slug-current.tex` — so the same slide can be tagged in one deck
and included normally in another, and, more usefully, the exact same slide
*list* can drive both variants of one course. Factor the `\slide{}`/
`\omitslide{}` calls into their own file and `\input` it from two thin
wrapper decks — one plain, one calling `\studentversion` first — so the two
variants can never drift apart on which slides they contain:

```latex
% course-content.tex -- shared by both decks below
\slide{k7f-EN-Standard-content}
\omitslide{xyz-Answer-key}
```

```latex
% course.tex (instructor)          % course-student.tex (handout)
\input{SlideMage_template_slidemage}        \input{SlideMage_template_slidemage}
...                                \studentversion
                                    ...
\begin{document}                   \begin{document}
  \input{course-content}             \input{course-content}
\end{document}                     \end{document}
```

Until v5.16.0 `example/`'s `test.tex`/`test-student.tex` (sharing
`test-slides.tex`) were a working example of exactly this pattern.

## Speaker notes

Plain beamer `\note{...}`, called anywhere inside a frame's body (or, for
`\titleframe`/`\quoteframe` — single commands with no body for it to sit
inside — right after the command itself; verified this still attaches to
the right frame, not assumed):

```latex
\begin{standardframe}{Title}
	...
	\note{Remind them the deadline moved to Friday.}
\end{standardframe}
```

Invisible by default in *every* compile, instructor or student — no deck's
own `.tex` sets `\setbeameroption{show notes}`/`{show notes on second
screen=...}` itself, so `\note{}` content sits harmlessly in the source
until a compile explicitly turns one of those on (see "Presenting live"
below for the one way that happens: SlideMage's own "Presenter"
entry, never a deck file's own hardcoded setting). That also means it
doesn't need any special handling to keep it out of the student deck — it's
already out of *every* deck by default; only that one specific, separate
compile output ever shows it.

When converting a PPTX slide with real speaker-note content (check
`ppt/notesSlides/notesSlideN.xml`, resolved per slide via that slide's own
`_rels/slideN.xml.rels`, *not* assumed to be `notesSlideN` for `slideN`),
carry it over via `\note{}` — but only the actual content, not PowerPoint's
own auto-generated page-number/date placeholder text every notes page gets
by default (skip slides where the notes are *only* that).

## Presenting live (dual-screen presenter mode)

For actually giving a lecture — projector on one screen, your own notes on
another — choose **Presenter** in the arrow menu of **Compile deck** (any
deck, independent of the view chosen at the top) and compile. It produces
a separate `<deck>-instructor-presenter.pdf` in `pdf/` alongside whatever
else you compiled in the same run; the plain Instructor PDF, if you also
compile it, is completely unaffected.

This turns on beamer's own built-in `\setbeameroption{show notes on second
screen=right}` — every real slide becomes one wide page, the slide itself
on the left and a notes panel on the right holding that slide's own
`\note{}` text (blank if it has none — see "Speaker notes" above), plus a
compact one-line breadcrumb above it (current section/subsection/frame
title, whichever apply) if this deck uses `\section{}`. The note-page
template is customized (`SlideMage_base.tex`'s own
`\SMPresenterModeOverride` block) to drop beamer's own default
thumbnail-of-the-current-slide and printed compile-date from that
panel — redundant since presenter software already shows the current
slide on its own — leaving the panel almost entirely for note text.
Always instructor-version content, regardless of the view chosen at the top
or other versions compiled in the same run: full `\pause` reveals
and every authored note only make sense against the instructor's own
content, so there's no During-course/After-course Presenter variant to
choose. Choose **Presenter** under *View as* to see each slide beside its notes page in the
Preview; which slides and steps it has always follows Instructor, so there is nothing to set
for it in a deck (its theme, Deck settings → Theme per view, is the instructor's unless you
choose another one).

A genuinely very long `\note{}` can still run past the bottom of its own
panel and get silently cut off (LaTeX doesn't reflow a note page onto a
second physical page) — if you're writing a long one, compile and check
its actual notes page rather than assuming it fits.

**Present it from SlideMage.** Press **F5** (or Ctrl+K, "Present deck") and SlideMage shows the presenter PDF itself: the projector (the second screen) gets only the current slide, full-screen; your own screen gets the current slide, the next slide and your notes, plus an optional clock and timer. With one screen, or with duplicated screens, only the full-screen slide appears. If the deck has no Presenter PDF yet, or an older one than the deck, SlideMage asks whether to compile it first; it can also present a normal PDF, without notes. The computer stays awake and the screensaver off while you present.

Controls: the mouse wheel, the arrow keys and a clicker's Page Up/Page Down move through the pages (each reveal step is a page); digits and Enter jump to the slide with that number (the one printed in the footer; the PDF page when SlideMage has no frame data for the PDF); `B` or `.` blacks out the projector, `F` freezes it on the slide it shows while you move ahead on your own screen (press again to catch up); hold **Ctrl** and the left mouse button on the small current slide for a laser pointer (or switch on **Laser** or `L` and hold just the left button); `D` draws (while drawing, hold the right mouse button to erase), `E` erases, `Delete` clears the page's drawings (Shift: all pages); links in the slide work (`Alt+Left` goes back from a jump); `T` starts or pauses the timer, `P` switches the presenter layout, `Esc` ends the presentation. `Ctrl+F` (or the **Find** button) finds text in the whole PDF, ignoring case and accents: the matching slides show as thumbnails with the match highlighted, grouped by section and labeled with their number and title, on your screen only (with one screen everyone sees it). Up/Down choose one, `Enter` or a double-click shows it (on the projector too; `Alt+Left` goes back), `Esc` closes. A switch in the panel (and in the presentation settings) decides whether the notes are searched too. The timer is optional: click it to set an end time of day or a duration; it flashes red when the time is up.

Other presenter software works with the same PDF, too: **[pympress](https://github.com/Cimbali/pympress)** and **pdfpc** understand this wide layout (a plain PDF viewer would show the combined page on both screens).

Not every slide needs a note — beamer's own layout handles a slide with no
`\note{}` call fine (an empty panel, nothing breaks), so write one only
where you actually want a reminder.

## Non-linear navigation and the generated appendix

**Every real slide is a jump target.** `\setSlideID` — the single choke
point every `\slide{}`/`\slidefinal{}`/`\slideversion{}`/`\omitslide{}`/
`\omitslideversion{}`/`\conditionalslide{}` call already passes through,
regardless of frame type — plants a `\hypertarget{<bare id>}{}` there, so
any slide can be linked to by its own id with no per-slide
authoring. Use this directly for an excursus/"jump to details and back"
pattern:

```latex
% On the origin slide:
\hyperlink{nai}{\beamergotobutton{Details}}

% On the excursus slide itself (slides/nai-...-current.tex):
\hyperlink{2fw}{\beamerreturnbutton{Back}}
```

**Link text in running text**: `\SMLink{<slide id>}{text}` (since v5.27.0) is a
`\hyperlink` whose text is underlined like an `\href`, so readers can see it is a
link; a bare `\hyperlink` has no underline (it is meant for buttons). One line only,
so keep the link text short.

There's no "back" stack — a slide reachable from multiple places needs its
own judgment call (or multiple return buttons) about where "back" means.
If the exact same slide id is genuinely `\slide{}`'d twice in one deck
(e.g. a recap via `\slidefinal{}`), hyperref just warns "multiply defined"
and a link lands on whichever occurrence is *last* in the document —
inherent to any permanent-id-based target scheme, not something to design
around.

**"Generate appendix TOC"** (SlideMage's Build settings) adds a clickable appendix to every whole-deck
compile — Presenter, Instructor, During-course and After-course (since
v5.5.0; before, the Instructor/version-less and Presenter compiles only) —
but not to a per-chapter compile, whose PDF holds one chapter only. Each
version's appendix lists the slides that version shows
(`\conditionalslide`/`\slidestep` conditions). The PDF keeps the name it has
without the appendix (the `-appendix` ending of earlier versions is gone: a
compile with the checkbox on replaces the one without). It comes after the
deck's last slide, so after the deck's own
appendix slides (a `\section{Appendix}`, say). It is an agenda slide —
one entry per chapter plus a leading "Front matter" entry for whatever
comes before the first `\section{}` — followed by a 4×5 thumbnail grid per
chapter (paginated "(2/3)"-style once a chapter exceeds 20 slides), using
the same cached preview PNGs the slide list's thumbnails already
rely on. Clicking a chapter on the agenda jumps to that chapter's own grid;
clicking a thumbnail jumps straight to the real slide. The institute logo
on every slide becomes an invisible link back to the appendix agenda, but
only on a compile that actually generated one.

**Visible navigation for readers** (since v5.12.0, opt-in per deck; written
for the SlideMage manual, whose readers can't know that the logo is a
link):

- **`\SMNavigationBar[Contents,Chapter contents,Slide previews]`** in the
  deck preamble turns the footer's left text into
  "`\FooterText` | Navigation: Contents · Chapter contents · Slide previews"
  -- three underlined links to the deck's contents slide, the current
  chapter's agenda and the generated appendix agenda (the labels are the
  optional argument, e.g. `\SMNavigationBar[Kapitel,Kapitelinhalt,Folienvorschau]`;
  the word before them is `\SMNavigationLead`). A link whose target isn't in
  the PDF is left out rather than dead: "Slide previews" exists only on a
  compile with the generated appendix; "Chapter contents" falls back to the
  contents slide before the first `\section` and in a chapter without an
  agenda. Frames without a footer (`\titleframe`, `\fullbleedframe`) have no
  bar; every other deck's footer is unchanged.
- **`\SMDeckAgenda`** marks the contents slide (put it next to its
  `\tableofcontents`) as the target of the first link.
- **`\SMChapterAgenda[width]`** (in a chapter's `sectionframe` body) lists
  the slides of the current `\section` in two columns, each entry a link to
  that slide -- its frame title, or the slug for a title-less frame unless
  the slide file sets `\SMAgendaTitle{text}` before its frame. Built from the
  `.aux` like a table of contents (latexmk's rerun fills it in), in
  `\normalsize`, else `\small`, else `\footnotesize`, the first that fits (`\SMChapterAgendaMaxHeight`,
  default: the room below a `sectionframe` title bar). A `\slidestep` slide
  is listed once; the agenda's own slide is not listed. `[width]` leaves
  room for a `\sectionfigure`. In the transcript it becomes the list of the
  chapter's slides with their numbers.
- **`\SMSubsectionAgenda[width]`** (since v5.36.0) is the same for a chapter
  that is divided into `\subsection`s: it lists their titles instead of every
  slide, each entry a link to the first slide of its subsection (in this deck
  version; a subsection with no slide there is left out, and so are slides
  before the chapter's first `\subsection`). Same columns, font steps and
  `[width]`, and the same "Chapter contents" target. Put it in the divider's
  body, after `\sectionfigure`, and give it the room the figure leaves:
  `\SMSubsectionAgenda[\dimexpr\linewidth-\SMSectionFigureWidth-12pt\relax]`.
  In the transcript: "This chapter's sections:" with the number of each
  subsection's first slide.
- **`\deckappendixtoc`** (deck preamble, inert for LaTeX like `\decktags`)
  makes SlideMage generate the appendix for that deck on every whole-deck
  compile, whatever the Build settings checkbox says -- so the "Slide previews"
  link always has a target.

The grid's own size isn't a fixed cm value — it's computed in LaTeX from
this project's real per-institution length registers (paper size, logo
padding, title-bar/footer height), left-aligned to the text margin and
scaled up until either the row height or the logo's own right edge binds,
so it looks right under every template alike without separate tuning.

## Screen-reader accessibility

> **Image descriptions and per-deck accessible transcripts were built on
> 2026-08-14** — see "Describing images" and "Accessible transcripts" below
> for how to use them.

**Status: partial**, scoped to the student/handout deck (see "Student-version
decks" above for why that's the meaningful target: `\studentversion` now
actually forces beamer's `handout` mode, so that compile has no multi-page
`\pause` builds to worry about re-reading). The footer, and
`titleframe`'s/`quoteframe`'s decorative background boxes, are marked as PDF
`/Artifact`s — a screen reader skips them — and every frame type's
content-stream order was verified (not just assumed) to read top-to-bottom
sensibly. This is *not* a fully tagged, PDF/UA-conformant document: there's
no structure tree, so no true semantic headings and no *enforced* reading
order — it relies on plain content-stream order, checked to already be
correct rather than fixed to be correct.

This is deliberately a low-level, package-free fix, not LaTeX's usual kernel
tagging (`\DocumentMetadata` + `tagpdf`): **beamer refuses to compile at all
under `\DocumentMetadata`** ("The beamer class is not compatible with
`\DocumentMetadata` ... switch to the new `ltx-talk` class if you require
tagged output" — beamer's own error message). `ltx-talk` is a from-scratch
class, not beamer-based, with no theme/template system — this framework
can't realistically migrate to it. Force-loading the underlying package
before `\documentclass` gets further (past hyperref) but then hits a genuine
internal error in `tagpdf`'s LuaTeX backend, from the non-standard load
order — not something to build real coursework on.

**LuaTeX-only**, same as the rest of this project (see "Compiling" above —
`lualatex` is the one supported engine). `\SMArtifactBegin`/
`\SMArtifactEnd` are `\ifluatex`-guarded and silently do nothing under
any other engine, a leftover safety net from when xelatex was still (nominally,
if not actually) supported: an unguarded first version hard-failed every
frame under xelatex with `! Undefined control sequence: \pdfextension`. Not
a real concern day-to-day now that xelatex isn't a target at all, but kept
rather than removed — cheap insurance against ever compiling this with the
wrong engine by accident.

What actually works: `/Artifact` is a standalone PDF
marked-content tag (PDF spec 14.8.2.2), valid in *any* PDF with or without a
structure tree — no `/Properties` resource entry or MCID needed.
`\SMArtifactBegin{dict}`/`\SMArtifactEnd` (in
`SlideMage_base.tex`, "PDF accessibility" comment) wrap a region in
`/Artifact <<dict>> BDC ... EMC` via LuaTeX's raw
`\pdfextension literal direct{...}` primitive, e.g.
`\SMArtifactBegin{/Type /Pagination /Subtype /Footer}` for the footer,
`\SMArtifactBegin{/Type /Background}` for a plain decorative fill (the
PDF spec's own two different standard artifact types — not hardcoded to one,
since a background color fill isn't a "Pagination" artifact).

Per frame type:
- **`standardframe`** (and its thin wrappers **`figureframe`**,
  **`highlightframe`**): footer marked, content-stream order verified as
  title → body → footnotes → footer.
- **`sectionframe`**: same, via `standardframe` underneath — its taller/
  differently-positioned title bar doesn't change *when* the title text
  itself enters the stream, only how it's laid out.
- **`titleframe`**: no footer to mark (it's a `[plain]` frame, no footline at
  all) — its own decorative yellow background box is marked instead; title/
  subtitle text stays unmarked and reads in order.
- **`quoteframe`**: decorative yellow background box marked, plus the usual
  footer (this frame type keeps one); quote text and attribution stay
  unmarked, confirmed to read in the right order (quote, then attribution).
- **`fullbleedframe`**: its black letterboxing backdrop is marked; the image
  itself (the slide's entire real content) stays unmarked, same reasoning
  as an informative image anywhere else.
- **`sideimageframe`**: footer marked as usual, plus its own auto-placed
  "side filler image" — unlike `fullbleedframe`'s or `figureframe`'s
  images, which *are* each slide's real content and so stay deliberately
  unmarked, this one is explicitly decorative filler, marked unconditionally
  regardless of which image file the slide happens to use.

**Verification.** In the SlideMage project, `decks/verify_accessibility.tex`
is a compilable regression deck exercising every frame type above, including
one real `sideimageframe` slide and one real `fullbleedframe` slide, on top of
that project's shared demo slide list `test-slides.tex` (`example/` had a copy
that never compiled there, removed 2026-10-05).
`.scripts/verify_accessibility_pikepdf.py` compiles that deck and
checks, directly against the compiled PDF's content streams via
[pikepdf](https://github.com/pikepdf/pikepdf): every `/Artifact` span is
balanced and contains only the kind of operator its own `/Type`/`/Subtype`
claims (no real text inside a `/Background` span, an image `Do` inside a
`/Pagination` one), plus the same text-matrix-Y-coordinate reading-order
check described above, reproduced programmatically rather than only by
one-off hand inspection:

```
latexmk -f -jobname=verify_accessibility -outdir=<absolute path to .build> decks/verify_accessibility.tex
python .scripts/verify_accessibility_pikepdf.py
```

Rerun both after any change to a frame type's own PDF-accessibility code.
`.scripts/check_color_contrast.py` is a separate audit: WCAG 2.1
contrast ratios for this project's actual color pairs (frame-title text on
the yellow title bar, footer text, hyperlink text, plus non-text UI
components like the bullet dot and hyperlink underline under WCAG 1.4.11).
Rerun after any palette change.

**Images** (since 2026-08-14): every image in the project has a row in
`media/alt-text.json` marking it `decorative` or `informative` (mirrored at
compile time into `media/alt-text.csv`, since that's what the LaTeX/Lua side
actually reads), and the `\includegraphics` wrapper in
`SlideMage_base.tex` ("Alt-text manifest" comment) wraps every
decorative one in `/Artifact <</Type /Layout>>` so screen readers skip it
instead of announcing a bare filename. An **informative** image with a short
alt also gets that text typeset beside it in PDF text rendering mode 3 — invisible on the page,
but returned by text extraction, which is how an untagged PDF reaches a
screen reader at all. Verified by extraction (`pdftotext`, PyMuPDF) and by
rendering the page with and without it and confirming the two are
pixel-identical; **not** yet verified against a real screen reader, so treat
the companion transcript as the route that is known to work. Side effect,
accepted deliberately: the alt text appears in copy-paste and Ctrl-F.
The institute logo — which appears on every frame type via the shared
frametitle hook, and which this section previously left as an open question
— is covered by that: **decided decorative, marked, no alt text.**

Verified directly against each compiled PDF's content stream (via
[pikepdf](https://github.com/pikepdf/pikepdf), not just visual inspection):
artifact-marked regions checked to contain exactly the intended decorative
box-fill/text operators (and nothing else), and text-matrix Y-coordinates
checked to confirm reading order on every frame type above.

## Describing images

Everything about an image — role, short/long description, source
citation, a default takeaway — lives in one place, `media/alt-text.json`,
shared across every slide that uses it: an image only needs describing
(or crediting) once, however many slides show it. Never hand-edit it —
SlideMage writes it.

**Source** is independent of role: a decorative illustration still needs
attribution even though it carries no alt text (Midjourney-generated
images are a real example). It's a plain free-text citation field in the
Images page, automatically pulled into a compiled slide's own footnote —
every distinct source among a frame's images, de-duplicated, prefixed
"Image source(s):" — so a hand-authored `\source{}` is no longer needed
for image attribution specifically (it still is for anything else, e.g.
a data source for a table).

The same **Source (citation or attribution)** field (**Quelle** on the DE
side) is the **Reference / citation** box of the *Image descriptions* side
panel, so a citation can be written next to the slide without opening the
Images page. The box follows the language in the top bar (EN: Source, DE:
Quelle, which falls back to the English one when blank), and is saved with
the description, like every other field of the panel. Both views edit the
same store entry: what one saved shows in the other the next time it is
shown (opening the Images page saves the panel's pending edit first, and
going back to the workspace shows what the page saved).

**A citation has its own review state**, apart from the description's:
*To review* (amber) or *Reviewed* (green), shown next to the field in both
views, with a **Mark reviewed** button under it (enabled once the change
is saved). Any change to either language's source puts it back to *To review*
and clears its reviewed state: typing in either view, but also the assistant
or Claude Code editing `media/alt-text.json` (including a bundled manual
update that brings a different credit). It is one state for the English and
German citation together. Marking the description reviewed does not mark the
citation reviewed, and the other way round. A store from before this existed
loads with its citations as *Reviewed*, and an image without a citation has
nothing to review. A slide's review state and the Images page's "Needs
attention" list are about the descriptions only; the filter **Source to
review** lists the slides with a citation still to review.

Two things stay per-slide rather than shared, because they're genuinely
contextual:

- **Takeaway** — why *this* image is on *this* slide. An image has a default
  takeaway (set automatically the first time you write one for it); a slide
  can override it independently, or a "Set as default" button pushes its
  current text up to become the new default for every slide that hasn't
  written its own.
- **Reviewed** — confirming an image's description happens once; confirming
  that a given slide's *use* of it (its context, its takeaway) is right is a
  separate, per-slide check. A slide is only fully done when both are true.

(Before 2026-08-14 this was split across `media/alt-text.csv`, role/status
only, and a `%%ALT` comment block at the bottom of each slide file for
everything else — a CSV cell can't hold a 400-word description with an
embedded Markdown table. JSON has no such limit, so the split no longer
earns its complexity. `media/alt-text.csv` still exists, but only as a
generated compile-time projection — see "Repository layout" above.)

**The workflow**, all on SlideMage's **Images** page (**Image descriptions** in the Project menu
and the palette; the list on its left is
slide-centric, filtered by state, and the top bar's **Close images** returns to the deck):

1. **Draft all…** (with the Ollama or Claude plugin) runs a vision model (a local Ollama model, or a Claude model
   when the AI switch is on Cloud) over every image that
   still needs a description — once per image, not once per slide it appears
   on. It writes each one as it finishes and derives its queue from the
   store, so it is resumable — stop it, close the app, come back tomorrow.
   The list updates as it goes, so you can review the early ones while the
   rest run. It asks first, naming the model and, on Cloud, what is sent
   ("sends each image and its slide text to the cloud"); on Cloud the buttons that send
   content say "· cloud", and a note under each picker names the route's model. A batch
   keeps the route it started on even if you move the switch meanwhile ("Image 2 of 4 ·
   chart.png · Claude Code · Haiku · effort medium"). When it ends, is stopped or
   is canceled by the switch, a results panel lists every image — drafted · needs
   review, "You edited it during the run · your text kept" (text you wrote or reviewed
   meanwhile is never overwritten), failed with the reason, or canceled · not sent —
   with **Retry failed (n)**, which runs only the failed ones as a new batch on the
   current route. The assistant's *Describe images* and *Translate image descriptions*
   tasks end in the same panel.
2. **Review each one against the image**, which the page shows at full size.
   This is not optional; see the warnings below.
3. **Save and mark reviewed** stamps the slide — both the image's
   description and this slide's own use of it (its takeaway). Editing the
   slide's own `.tex` afterwards moves it to "needs re-check" rather than
   silently keeping the old description; editing the description *itself*
   and clicking plain **Save draft** un-reviews this slide's use of it
   immediately (2026-08-25; leaving the slide, the filter or the page saves a pending edit as
   such a draft) — a hand-edited description shouldn't keep
   showing as reviewed against text nobody has actually re-checked. On a
   slide with more than one image the button itself relabels to **Save and
   mark all images reviewed** (underlined in the app, 2026-09-15) — a
   direct-report fix for how easy it is to confirm just the one image you
   were looking at and not notice the button quietly marked every other
   image on the slide reviewed too; the emphasis only appears when there's
   more than one image to miss, so it doesn't become background noise on
   every slide.

**Two failure modes to know about before trusting a draft:**

- On **faint scanned multi-bar charts** the model fabricates plausible-looking
  values — measured on slide 4r7, it got 26 country names in the right order
  and then invented every number as an evenly-spaced ramp. A detector strips
  tables whose numbers rise in near-equal steps and leaves a warning in place,
  but treat any scanned figure as needing manual description.
- On a linear-axis chart the **flat early region** is where readings are worst.
  Look hardest there.

**Tune prompt…** re-drafts a single image with an editable prompt and a
per-image hint, iterating without writing anything until you accept. The hint
is the reliable lever (it persists, and future redrafts reuse it); editing the
system prompt tends to make the model abandon the required output format.

## Describing tikz illustrations

A hand-drawn `tikz` diagram (a timeline, a payoff chart, a flowchart —
anything drawn directly in a slide's own `.tex` rather than an
`\includegraphics`-ed file) joins the exact same workflow above. Wrap it in
`\tikzillustration{ID}` (`SlideMage_base.tex`) instead of a bare
`tikzpicture`:

```latex
\begin{tikzillustration}{svp-Growth-Timeline}
	\draw[thick,->] (0,0) -- (4,0) node[right] {Time};
	...
\end{tikzillustration}
```

`ID` is a permanent, opaque, SlideMage-assigned identifier — the same
"never hand-invented" convention slide IDs themselves use — so the
illustration's own description survives edits to the drawing itself.

**Not every `tikzpicture` is a candidate.** Wrap a diagram that is real,
describable content — a timeline, a payoff chart, a flowchart, anything a
sighted reader learns something from. Leave a bare `tikzpicture` alone
when it's the `overlay`/absolute-page-position idiom (the footer/logo/
background pattern — wrapping one would try to typeset it in-flow instead,
breaking its own positioning), when it's nested inside *another*
tikzpicture's own node content (a `\scalebox{}{\begin{tikzpicture}...}`
used as one `\node`'s content), or when its only content is a single
`\node[SMImageBorder]{\includegraphics{...}}`/`\SMMugshot{}` call
— a decorative border around one real image, which already has its own
alt-text entry; wrapping the border too would just duplicate it.

It shows up on the Images page's per-slide list exactly like a real image (as
`tikz:ID`), with the same role choice, short/long/takeaway/source fields,
and **Draft…**/**Tune prompt…** buttons — none of that UI needed to change,
since the page already treats "which images does this slide reference" as
one flat list of opaque reference strings. Its **source** reaches the slide
the same way too: it joins the frame's automatic "Image source(s):" footnote
(see "Describing images" above), whatever the role, so it needs no
hand-authored `\source{}` either.

Two things work differently under the hood, both because there is no
file behind a tikz illustration for the rest of the system to read:

- **Role lookup, not a second place to author it.** Marking one
  **decorative** wraps its own drawing in the same `/Artifact` type
  `sideimageframe`'s filler image uses (see "Screen-reader accessibility"
  above), via the exact same `media/alt-text.csv` lookup
  `\includegraphics`'s own wrapper already makes — SlideMage writes this
  illustration's row keyed `tikz:ID` instead of a real path, nothing else
  about that mechanism needed to change. An **informative** one is left
  completely unmarked, same as real content in `figureframe`; unlike an
  informative *image*, it never gets the invisible-text alt layer (phase 5)
  — that layer's positioning math is built around `\includegraphics`'s own
  bounding box, which a freeform `tikzpicture` doesn't have. The per-deck
  accessible transcript is this illustration's own route to a screen reader
  instead.
- **Render, then draft.** A vision model needs pixels, not tikz source, to
  describe a diagram fairly. SlideMage compiles the illustration's own
  *current* body to a small standalone PDF, rasterizes it, and auto-crops
  it down to just the drawing (`tikz_render.py`) — cached by a hash of the
  tikz source itself, so re-opening or re-drafting an unchanged
  illustration is instant. This happens automatically the first time an
  illustration's preview is shown or it is queued for drafting; no separate
  "render" step to remember.

## Accessible transcripts

The transcript is the delivery route that is **known** to work — the
invisible-text layer above is likely but unverified against a real screen
reader. Generate a whole deck's transcript from the arrow menu of **Compile deck** (**Accessible
transcript → Write transcript · During course** or **After course**; **Choose what to
compile…** covers more than one deck) and
Markdown + HTML land in `transcripts/` (or the deck's own
`\deckoutputfolder[transcript]{...}`, see above).

- **Student versions only** (during-course, after-course). The instructor
  deck's multi-page `\pause` builds are a separate unsolved problem, and
  generating one would produce a transcript of a deck no student has.
- Deck versions resolve exactly as the PDF compile does (`\omitslide`,
  `\conditionalslide`, `\deckonly`/`\deckuncover`/`\deckvisible`), and slide
  numbering matches the PDF — so "slide 34" in the transcript is slide 34 in
  the deck.
- A deck in another language (`\decklanguage[de]`, see "Languages" above)
  produces a transcript in that language — UI strings (English, German, French,
  Spanish and Italian; others fall back to the main language, then English),
  image descriptions/takeaways (the language's own text), and the source
  citation (the language's if set, English otherwise) — driven by the deck's
  own fixed language, not a separate transcript-time choice.
- `\note{}` content never reaches it. Citations resolve against
  `SlideMage.bib`.
- Color is omitted: `\textcolor{...}{text}`, `\colorbox`, `\fcolorbox`,
  `\color{...}`, `\cellcolor`/`\rowcolor`/`\columncolor` keep only their
  text.
- Images with no description yet are flagged **in place** rather than silently
  omitted, so a half-described deck produces an honest transcript.
- A slide can also carry a free-text **summary**, independent of any image
  — shown at the top of that slide's transcript entry, before its own body.
  Set it in the **Transcript entry** panel ("Summary", its own **Save summary**
  button), not on the Images page: it needs to work for any
  slide, including ones with no images at all, which the Images page's own
  list never shows.
- **Previewing one slide's own entry** (no deck, no file written): the Images page's
  transcript button, or **Render → Render transcript** in the Preview, renders just the
  selected slide (from the text in the Source view) and opens it in a sheet of its
  own — nothing is saved to `transcripts/`, or anywhere else.

## Pre-render syntax check

Every path that starts a PDF render first runs a fast static check (`src/slidemage/latex_lint.py`,
GUI in `ui/workspace/render_check.py`) over exactly the LaTeX that render will read, and only asks
before rendering when it finds an **error**:

- **Render ▾ → Render the buffer** (Source view): the editor buffer (unsaved edits included).
- **Render** in the Preview: the saved slide file.
- **Compile deck** (any view, all views, chapters, presenter, pages, several decks) and **Export PPTX**:
  the deck file (for a per-chapter job only its preamble and that chapter) plus the slide
  files its `\slide`-family calls load in that version -- a `\conditionalslide` or
  `\slidestep` left out of the version is not checked -- plus any `\input`ed deck fragment
  such as `test-slides.tex`.
- **Update slide previews:** every slide any deck uses.
- **Rerender all previews for this deck:** every slide of the current deck.

No findings: the render simply starts (one log line). Warnings only: listed in the log, the
render starts. Errors: a sheet lists them; **Cancel** (the default), **Show in editor**
(opens the file at that line) or **Render anyway**. The Source view runs the same check on
its text as you type (a status line, a red badge on **Source**, and **Ask AI to fix**, which
hands the findings to the chat). It is lexical -- no macro is expanded --
so it only reports things that are wrong whatever the project's own macros do. Cost: about
0.1 ms per slide file (a 395-slide deck: ~300 ms cold including reading the files, ~65 ms
when nothing changed); it was run over all ~930 slide/deck files and tuned until it was quiet
on everything that compiles.

| Check | Level | What it finds |
|---|---|---|
| `encoding` | error | control characters (e.g. a stray backspace/form feed) or invalid UTF-8 -- LuaTeX: "Text line contains an invalid character" |
| `braces` | error | an opening `{` never closed, a closing `}` with nothing to close (`\{`, `\}` and comments ignored) |
| `environments` | error | `\begin{x}` without `\end{x}`, `\end{x}` without `\begin{x}`, wrong nesting order |
| `math-dollar` | error | odd number of `$` (math left open), or `$...$` still open at a blank line |
| `math-delims` | error | unpaired `\[ \]` or `\( \)`, different number of `\left` and `\right` |
| `ampersand` | error | unescaped `&` in running text (allowed in tabular/array/align/matrix/tikz and in URLs) |
| `hash` | error | unescaped `#` outside macro definitions and URLs |
| `citation` | error | `\fullcite`/`\cite`/`\textcite`/`\parencite`/... with a key that is not in `SlideMage.bib` |
| `image` | error | `\includegraphics`, `\chapterlogo`, `\fullbleedframe`, `sideimageframe`, `\cornerfigure`, `besidefigure`, `\fitfigure`, `\sectionfigure` pointing at a file that does not exist (extension optional) |
| `code-file` | error | `\SMCodeFile{path}` pointing at a file that does not exist (path relative to the project root) |
| `slide-file` | error | a deck call whose `slides/<id>-current.tex` / `-vX-Y-Z.tex` does not exist |
| `macro-color` | warning | `\colorlet` or `\definecolor` of a name that is a macro holding a color's name (`\SMTitleBoxColor`, `\SMBulletColor` ...): the macro keeps its value; use `\renewcommand` |
| `underscore` | warning | `_` in running text outside math, tikz and name/path arguments ("Missing $ inserted") |
| `caret` | warning | `^` in running text outside math (`10^6` typed without `$...$`) |
| `percent` | warning | `5% growth`: a `%` right after a digit followed by more text -- the rest of the line becomes a comment |
| `overlay` | warning | `\only<2-{...}` -- overlay specification without its closing `>` |
| `optional-arg` | warning | `\item[label` without `]` on that line |
| `heading-text` | warning | a content frame whose first line is a bare `\textbf{...}` directly above its list -- make it the list's first `\item` |
| `table-edges` | warning | `\begin{SMTable}{...}` with neither `[gap=...]` nor `@{}` edges: the rules run past the text on both sides (write `\begin{SMTable}[gap=12pt]{lcc}`) |

Inside `verbatim`/`lstlisting`, `\verb`, `\iffalse ... \fi`, `\ExplSyntaxOn`/`\makeatletter`
regions and macro-definition bodies the character checks are skipped. Not checked (needs a
real TeX run): undefined macros, wrong argument counts, missing packages, anything that
depends on macro expansion.

### Layout check after a compile

`tools/check_layout.py` measures a compiled PDF against the framework's margins
(since v5.14.1 in this repository; it lived in the Slidemaster project before):

```bash
python tools/check_layout.py [--project DIR] [--checks top,coltop,...] deck.pdf
```

Per page it reports content that misses the Top Margin (`top`), a text column
that starts below it beside a figure (`coltop`), content past the Left/Right
Margin or into the footer (`left`, `right`, `bottom`), table rules longer than
their text (`bleed`) and anything that moves between overlay steps (`jitter`).
Since v10.10.0 two more checks read the geometric hooks the base writes into the PDF's
info dictionary (one key per hook, in bp): `edge` (the frame number and the footnote
lines end on the logo's padding edge, the page's width less `\SMFrametitleRightPadding`)
and `titlepad` (on a title frame the last subtitle line stands `\SMTitleframeBottomPad`
above the box's bottom edge, from its descenders). `tests/test_hook_geometry.py` looks for
every other geometric hook of the catalog where its name says.
A slide exempts itself from a check with a comment line in its own file,
`%% layout-check: skip top -- why` (several checks comma-separated, or `all`);
the exemptions are read from the slide files of the PDF's project (`--project`,
else the folder with `slide_ids.csv` above the PDF, else
`$SLIDEMAGE_PROJECT`). Exit code 1 if anything is reported. The Right Margin
is the logo's visible right edge, measured on the rendered page (since
v5.15.1); in every template it coincides with the framework's own Right Margin,
`\SMFrametitleRightPadding` from the page edge. The Top and Left Margin are the
deck's own (since v10.5.0): `SlideMage_base.tex` writes them into the PDF's info
dictionary as `SMTopMargin` (`\SMTopMargin`) and `SMLeftMargin`
(`\SMFrametitleLeftPadding`, the title text's left edge), in PDF units, so a
template that changes them is checked against its own values. A PDF from before
v10.5.0 is checked against the SlideMage template's 41.58 and 12.55. Since v10.6.0 the PDF also
records the text font's ascender (`SMFontAscender`, how far a text line's top is above its baseline)
and where the title bar ends (`SMTitleBarBottom`), so a deck in another font or with another title
bar is checked against its own, and the last footnote line of a frame is compared with the highest
one in the deck rather than with a constant. The stress-test project (`tests/fixtures/template_stress/`)
is the first deck whose template has other margins, another font and another title bar, and comes out clean.

## Slide previews

Every compile that touches a slide — rendering it on its own, or compiling
a whole deck (instructor version) — refreshes a cached pair of PNGs of how
it last looked (full-size and thumbnail, see below), so you can glance at
a slide without paying a LaTeX compile to do it. Previews are specific to
the institution template that produced them: two decks with different
templates compiling the same slide keep separate caches, and each
deck's workspace always shows its own template's previews. Two ways to
see them, both reading the same cache:

- The **slide list** shows a thumbnail on every row; a row says "preview old" when the
  slide's source is newer than its preview.
- The **Preview** view (and the right half of **Split**) shows the cached page at once,
  with chips for what it is not showing (a pinned version, another language, a missing
  translation, a view that does not typeset the slide) and a **Render** button that makes
  a fresh one in the View as / language chosen at the top. (Every view has previews of its
  own.)

The old deck editor's hover tooltip, Thumbnail and Grid views, and chapter dropdown are
gone: the slide list's sections and its **Find slide** field replace the dropdown.

This is a best-effort cache, not a guaranteed-fresh one — it only updates
when something actually compiles that slide, so it can lag behind an
unsaved (or even a saved but never recompiled) edit. **Render ▾ → Render the buffer**
always compiles your current text directly and is unaffected by any of this.

To refresh every slide's preview in one pass (e.g. after a preamble/theme
change), choose **Update slide previews** (Project → *Maintenance tasks…*) and confirm — no
institution to pick any more: it scans every deck (active and archived)
for which slides it actually uses under which template, compiles one
throwaway deck per template containing exactly that template's own
needed slides, and deletes any cached preview no deck uses any more
(e.g. a slide removed from every deck, or moved to a different
institution). This is one long compile (well over an hour is plausible
for the whole project) that occupies the compile slot until it finishes,
so no other compile can start in the meantime.

To refresh only the current deck's previews, choose **Deck settings → General →
Maintenance → Rerender all** (also "Rerender all previews for this deck" in ⌘K / Ctrl+K). Choose the selected course view or
all views; it refreshes the exact occurrences in the selected language through
the shared preview cache and reports progress in the job panel and Log. It
deletes nothing. It is
distinct from **Render** in the Preview (one slide) and from **Update slide previews**
(every deck, with the clean-up). The agent has the same two jobs as tools:
`refresh_preview` (one slide, default the focused one) and `refresh_deck_previews` (one
deck, default the open one), which report what was refreshed and what failed.

## Deck version system

This project supports three deck versions for each course:

- **instructor** — all slides and all reveal steps (for the instructor)
- **during-course** — restricted content (given to students at start of term)
- **after-course** — intermediate content (given to students at end of term)

See `SlideMageCommands.md` for details on how to use the deck version system,
including how to mark slides/steps for specific versions and how to compile
each variant.

### `\slidestep` — one slide, several places, different reveal steps

`\slidestep{ID-slug}[versions]{steps}` is `\conditionalslide{}` plus a restriction of
which reveal (overlay) steps are typeset. The slide file is written once, with plain
overlay specifications (`\textcolor<2>{...}{...}`, `\only<3>{...}`, `\pause`), and the
deck decides where it appears and which steps show, per deck version:

```latex
\slidestep{egk-EN-Structure-of-a-Scientific-Paper-Overview}[instructor]{1,2}
\slidestep{egk-EN-Structure-of-a-Scientific-Paper-Overview}[during-course,after-course]{1}
...
\slidestep{egk-EN-Structure-of-a-Scientific-Paper-Overview}[instructor]{3}
\slidestep{egk-EN-Structure-of-a-Scientific-Paper-Overview}[during-course,after-course]{1}
```

- `steps` is a beamer overlay specification without the angle brackets (`1,2`, `3`,
  `2-`, `1-2,4`); it becomes the frame-level `\begin{frame}<steps>`, so only those
  overlay pages reach the PDF. `[versions]` defaults to all three. A presenter compile
  runs as version `instructor`.
- A call whose version list does not contain the current deck version does nothing,
  **not even a frame-counter step** (unlike `\conditionalslide`): two calls at one
  position are alternatives, so every version has exactly one frame there and the
  slide numbers after it agree across versions.
- The first `\slidestep` of an id defines its `\hypertarget` (`\hyperlink{egk}{...}`
  lands there); later ones do not, so there is no "multiply defined" warning.
- SlideMage: the slide list shows the calls (with their versions and steps as a chip),
  `Included in decks` headers count them, a transcript numbers them like
  `\conditionalslide`, the appendix TOC shows the slide once, and slide rename follows the
  id. Since 2026-09-26 the way a slide is called (a row's **Call as** menu and the **Add
  slide** sheet) offers `\slidestep`, with the version choice and a "steps" field
  (`1,2`, `2-`, `1-2,4`) next to it.

### List labels: where they start

A list label starts at the left edge of the bullet dot of its own level (12.76pt for level 1, then +8.84pt per
level), the way the source PowerPoint places it: enumerate numerals (level 1 additionally puts the item text at
27.9pt, nested bullets unchanged; `\SMEnumerateTextExtra`), ellipsis labels via `\item[\SMBulletEllipsis]`,
and a bullet template that is itself an ellipsis via `\setbeamertemplate{itemize subitem}{\SMBulletEllipsisScript}`.
Hand-tuned label environments (`SMNum*Itemize`/`SMAlpha*Itemize`, `\SMTocLabelFlushLeft`, ...) keep their own
measured geometry. `python .scripts/check_list_labels.py <compiled.pdf>` measures every label of a compiled deck
against this rule and lists the exceptions.

### `\SMFinalStateForStudents` — student decks show only the final state

Put `\SMFinalStateForStudents` in a slide file, right before its frame environment (after
`\setSlideVersion`): the instructor and presenter compiles are unchanged, every other deck version then
typesets only the frame's **last overlay page** -- the state that is left after all reveal steps, including
steps that hide things again. It needs no change to the slide body, so it covers `\pause`, `\only<n>`,
`\item<n->`, `\uncover`, `\textcolor<n>`, `\alt` alike, unlike `\conditionalpause`/`\deckrevealfinal`, which turn
one construct off. Mechanism: beamer's frame-level overlay restriction `\begin{frame}<N>` with N the frame's
overlay count; a student compile records N per frame in `<jobname>.ovl` (next to the `.aux`) and the next run
reads it, so the first run of a fresh job still shows all pages and latexmk's rerun restricts them.
A `\slidestep` call keeps priority over the flag. Finding candidates: compile the deck in a student version and
list slides with consecutive pages of the same id (`decks/zz-student.tex` = `\def\deckversionoverride{after-course}`
+ `\input` of the deck was used for that).

### Interactive preview builds

Single-slide previews retain a separate latexmk dependency graph and auxiliary
files under `.build/preview-cache/`, so subsequent edits can reuse resolved
references and bibliography work. Concurrent requests for the same slide and
preamble are serialized; each caller gets its own temporary PDF. Failed edits
never return a previously successful PDF. “Remove temp files” clears these
builds and their `_slidemage_preview-*` wrappers.

The folder of a failed whole-deck or page compile stays in `.build/` with its log (the message names it) and is removed
14 days later on the next start; a stopped page compile leaves none. The appendix and step thumbnails in `.build/` go
after 40 days without use, and so do the TikZ pictures and PDF pages the editor caches on this computer. The record
of a deck's last compile in `.build/compile-records/` goes 40 days after the deck itself is gone (deleted or renamed,
not archived). A snapshot that a crash left unfinished (`snapshots/.partial-*`) and the update helper's folders
(`slidemage-swap-*` in the temporary folder) go after two days; the render index is compacted once a quarter of it is
free space.

**Reveal steps in the Preview.** A slide with reveal steps (overlays) gets a step bar under its page: a slider
with one tick per step, ‹ › buttons, Alt+← / Alt+→ and, with the bar focused, the arrow keys, Home and End. A slide
opens on its last step. The ticks show what the selected deck call includes in the view being edited: filled for
a step the call typesets, hollow for one it leaves out (a `\slidestep` call's `steps`, or the last step only for a
student version of a slide with `\SMFinalStateForStudents`), crossed for one the slide's own `\begin{frame}<spec>`
drops. **Deck steps only** narrows the slider to the included steps. Ticks with dashed outlines come from the
editor buffer, not the saved file. The chevron at the right expands the bar into one timeline per deck version
(Instructor, During course, After course); a slide that uses `\conditionalpause` or the `\deck...` macros can have
a different number of steps in each version, so every timeline is numbered by its own version, exactly as a
`\slidestep` call's steps are. The steps come from one extra render that keeps every overlay; SlideMage makes it
in the background while the Preview is idle (also for the slides next to the selected one) and never while you
render yourself.

In the expanded bar a click on a tick of a version's timeline adds that step to, or takes it from, what that
version typesets at the selected place of the open deck. SlideMage rewrites the deck's `\slidestep` calls for
it: a call that served only that version gets its `steps` changed; a call shared with other versions is split
(the others keep their text, a new `\slidestep` for the version follows); a plain `\slide` becomes `\slidestep`
calls, one per different set of steps; calls that say the same merge; when every version typesets every step
again the place is a plain `\slide` once more. Each click is one Undo step of the slide list. A version must keep
at least one step (hide the slide in the Details' visibility matrix instead). Not editable, with the reason
shown: pinned versions, `\slidefinal` and `\omitslide`; a `\conditionalslide` that is not in every version
(use **Call as → Only some reveal steps…** first: a `\slidestep` does not step the frame counter in versions it does not
typeset, so converting it silently would renumber the others); slides whose own raw `\begin{frame}<spec>` decides
the steps; and renders of the editor buffer (save first). Slides that use `\conditionalpause` or the `\deck...`
macros are editable with a note that step numbers are per version. A student version of a slide with
`\SMFinalStateForStudents` starts with only its last step ticked; the first edit writes explicit `\slidestep`
calls, which override the flag. Once no deck needs the flag any longer (every call of the slide in every deck,
archived ones too, is a `\slidestep` for the student versions it typesets, is not typeset in them, or pins a frozen
file), SlideMage takes `\SMFinalStateForStudents` out of the slide file on its own, with no new version, no "+"
and no frozen file, and the same Undo puts it back.

**Slides that need the deck around them.** A slide whose own text shows something that only exists in a whole deck
(`\tableofcontents`, `\SMDeckAgenda`, `\SMChapterAgenda`, `\insertsection...`, `\secname`, `\insertframenumber` in its
body, `\ref`, `\pageref`, `\hyperlink`, a `sectionframe`) is typeset with its deck around it, and a chip above the
page says how. **In the deck's context**: SlideMage ran a page compile of that slide on top of the auxiliary files of
the last whole-deck compile of that version (the ones kept under `.build/compile-records/<deck>-<version>/`, which
*Remove temp files* leaves alone and which survive closing the app), so the contents, agendas, section, numbers and
links are the real ones; it needs that compile and a deck unchanged before the slide, as the page compile of the
Compile menu does. **Rendered without the deck**: with no usable compile, the slide is typeset with the deck's
`\section` and `\subsection` commands before it and after it (so a contents slide lists every section) and an
agenda record for every other slide of the version, with its title read from the slide file (for a title built from
a macro the slide defines itself, the one the last compile recorded). Section page numbers are not the real ones
then. The chip offers to compile the deck, and a render after that is in the deck's context. A render without the
deck never replaces the slide's cached picture; only one in the deck does.

The Source view's **Render** menu also offers **Selection as frame** (a complete
frame, or self-contained text wrapped in a frame) and **Selection as element**
(a cropped formula, graphic or text fragment using `preview.sty`). Select the
source before rendering. An overlay value of zero renders all overlays; a
positive value requests that overlay of each frame. Element and partial-frame
previews do not replace the full-slide snapshot.

For a saved source with automatic rebuilds:

```sh
SLIDEMAGE_PROJECT=/path/to/project python -m slidemage.preview_cli \
  /path/to/project/slides/abc-EN-Example-current.tex \
  --deck my-deck --watch --open
```

Use `--lines 12:30 --mode region` for a source region, `--mode element` for a
self-contained fragment, `--overlay 2` for one reveal state, or `--no-cache` to
use fresh build files. Watch mode follows the source, owning deck, project latexmk configuration and recorded
inputs such as included preambles, graphics and bibliography files. Use `--profile`
to print build-stage and TeX/bibliography-pass timings as JSON.
See `tools/preview_benchmark/README.md` for the reproducible manual benchmark.

The BIG CHANGE 2 comparison (2026-10-11) measured all 81 calls in the current manual with real visible edits and unchanged requests.
Unchanged previews improve from a median of 0.234 s to 0.138 s; interleaved controls
show essentially unchanged real-edit speed. The report retains the full-run timing variation
and the compatible combinations. Reusable builds plus
in-memory source rendering are the default editor path; choose an overlay when
only one reveal state is needed. The `.fmt` preamble-cache probes failed with
the tested LuaLaTeX installation, so no `.fmt` cache is enabled.

BIG CHANGE 2 queues the latest render while one is running and debounces automatic
renders after saving by 300 ms. Editor changes update an older-buffer notice after
typing pauses, without compiling on a keystroke. A superseded result cannot replace the page, open a
presenter PDF or publish a canonical snapshot. Image preparation is shared between
the display and snapshots, with a bounded cache keyed by PDF content. A reusable
child process rasterizes PDFs so MuPDF objects stay out of GUI/worker threads. Cached scratch
previews skip SyncTeX output. Cleanup and build reservations share locks that also protect previews
in other processes. Disk thumbnails request verification by rendering. Actual pane destruction discards late results safely. A stalled
raster helper is killed after 15 seconds and restarted by the next request.
The v6.1.1 review fixes passed 1,491 tests and the four-slide subset benchmark
completed 80 requests in 7 minutes 54 seconds without failures or PDF mismatches.
Saved unchanged median improved from 0.235 s to 0.138 s; visible-edit speed was
essentially unchanged.

## License

| Part | License |
|---|---|
| The SlideMage application (`src/`, `tools/`, `packaging/`, `tests/`) | GPL-3.0-or-later |
| The SlideMage LaTeX framework (`latex/`, except the theme) | LPPL 1.3c or later |
| The SlideMage beamer theme (`latex/beamerthemeSlideMage.sty`), a modified version of the Gotham theme v1.2.5.a | LPPL 1.3c, © Romain Noël (original) and © Stefan Palan, Jürgen Fleiß (modifications) |
| This documentation and the example project (`README.md`, `docs/`, `example/`) | CC BY-SA 4.0 |

The full texts are in `LICENSES/`, the overview in `LICENSE`, the licenses of the bundled third-party software in
`THIRD_PARTY_NOTICES.md` (also shown in SlideMage under Info → About → License). The executable bundles PyMuPDF
(AGPL-3.0) and Qt for Python (LGPL-3.0); the complete source of every release is attached to it as a source archive.
Slides and PDFs made with SlideMage are not covered by these licenses. Releases up to v8.30.0 were published under
CC BY-SA 4.0 and stay available under it.

SlideMage comes with no warranty: to the extent permitted by applicable law, it is provided "as is", without warranty
of any kind, and the copyright holders are not liable for any damage arising from its use (see `LICENSE` and the
license texts).
