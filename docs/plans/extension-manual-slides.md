# Manual slides from plugins, themes and citation formats

Status: plan, 2026-12-06; decisions 9.1-9.6 taken the same day (user request: "Develop a way in which plugins can add slides to the manual deck ... Let's
also plan the same for themes and citation styles"). Nothing here is implemented yet. Open decisions are in section 9.

## 1. Goal

Every extension (plugin, theme, citation format) brings one or more slides for the SlideMage manual that say what it
does and how to use it:

- **Plugins:** what the plugin adds, how to set it up, how to use it.
- **Themes:** at least one slide that shows the theme's frames (title frame, title bar, blocks, code, highlight,
  standout, quote) and its colors.
- **Citation formats:** at least one slide per format that shows how to cite (the commands) and what the citations
  and the reference list look like in that format.

When the user installs an extension, its slides appear in the manual of their projects; when they remove it, the
slides go again. An update of the extension updates its slides.

## 2. What exists today (the facts the design rests on)

- **The manual lives in each project.** `project.init_project()` copies the example project (deck
  `decks/slidemage-manual.tex`, `slides/`, `snippets/`, `media/`) into a new project. `bundled_copies.py` keeps that
  copy current: `.slidemage/bundled_copies.json` holds a SHA-256 baseline per file, and each start compares bundle,
  baseline and disk (`update`, `add`, `remove`, `kept`), backs up what it replaces, appends new slide ids to
  `slide_ids.csv` and merges image descriptions. Help → SlideMage manual (F1) opens the project's manual deck
  (`actions._manual_deck`). So "the manual on their machine" is, concretely, the manual deck of each project.
- **Extensions are installed per computer**, never per project: plugins in `config_dir()/plugins/`, themes in
  `config_dir()/themes/<key>/`, citation formats in `config_dir()/citations/<key>/`. Themes and citation formats are
  on `TEXINPUTS` for every compile.
- **The deck scanner reads `\slide` lines from the deck file itself** (`deck_scan.py`); it does not follow
  `\input`. Deck editor, "Included in decks" headers, previews and partial compiles all rely on that. So contributed
  slides must be real `\slide{...}` lines in the deck and real files in `slides/`.
- **Slide ids are 3 characters.** Regular ids start with a letter; `1##` is the manual, `2##` the demo slides
  (`slide_ids.RESERVED_FIRST_DIGITS = "12"`). Digits `3`-`9` are unused. Several regexes (footer, compile progress)
  assume exactly 3 characters, so contributed slides keep that length.
- **A theme can already be rendered on its own:** `theme_sample.py` compiles the 7-page sample deck
  (`assets/theme_sample/theme-sample.tex`) with any template key, and `theme_colors.py` reads the colors (per color
  mode) a template gives the `c_*` names.
- **The core manual already has an Ollama slide** (`1hi-EN-Installing-Ollama`, chapter "Installing SlideMage").

## 3. Design in one paragraph

An extension package carries a `manual/` folder with ordinary slide files (plus their snippets and media), whose ids
come from a two-character **id block** reserved for that extension. On every project start, and at once for the open
project when an extension is installed, updated or removed, SlideMage syncs each installed extension's manual files
into the project exactly as it syncs the bundled manual: one more *part* per extension in `bundled_copies.json`, the
same update/add/remove/kept rules, the same backups. The `\slide` lines go into a **managed region** of the manual
deck, between two marker comments, grouped into a new Part C, "Your extensions", with one chapter per kind. Theme and
citation slides use three new framework macros that show pictures SlideMage renders locally from the installed
theme or format, so the slide always shows what this computer's framework makes of it.

## 4. The package side

### 4.1 Files

```
manual/                                   optional in every package kind
  slides/<id>-EN-<Title>-current.tex      one file per slide; DE partners (<id>-DE-...) allowed
  snippets/<id>-<n>.tex                   code panels (\SMCodeFile)
  media/<kind>-<key>/...                  pictures: .pdf .png .jpg .svg; the folder name keeps them apart
  media/alt-text.json                     optional: image descriptions, merged like the manual's
```

Rules (installer and packing tools apply the same ones; a broken rule refuses the package with a sentence saying
which, as today):

- Only these three folders; `.tex` only in `slides/` and `snippets/`. A slide file name carries an id of the
  package's block (4.2) and ends in `-current.tex`; no frozen versions (`-v1-0-0.tex`) in a package.
- A slide uses only the framework's commands (and, for a theme, nothing of its own template: the manual is typeset
  in the project's manual template, not in the theme). No `\input` of files outside `manual/`.
- The first two lines are the usual `%% Included in decks: slidemage-manual` / `%%`; `\setSlideVersion{1-0-0+}`.
- Media paths are written from the project root (`media/theme-uni-graz/...`), as the manual's are.

### 4.2 Manifest keys

Added to `plugin.toml`, `theme.toml` and `citation.toml` (top level, above any table):

```toml
manual_block = "3b"                                  # the reserved id block, see 4.3
manual_slides = ["3ba-EN-Ollama-Local-AI-Models",    # deck order; file stems without "-current.tex"
                 "3bb-EN-Ollama-Setup",
                 "3bc-EN-Ollama-Managing-Models"]
```

Optional in the format; required by the tools from each extension's next release (4.4). Every slide in `manual/slides/` must be listed (a DE partner is found through its EN slide's
translation back-reference and not listed), and every listed slide must exist.

### 4.3 Slide ids: one block per extension

Ids stay 3 characters. An extension slide id is a digit `3`-`9`, a letter, and one more character (the id alphabet);
the first two characters are the extension's **block**, so one block holds 32 slides and there are 7 x 24 = 168 blocks.

- `slide_ids.py`: `EXTENSION_FIRST_DIGITS = "3456789"`; `reserved_id_reason()` and `slide_edit` accept them;
  `mint_slide_id()` never hands them out for project slides.
- **Allocation:** the website repository keeps `catalogue/manual-id-blocks.toml` (`"3b" = "plugin:ollama"`). A
  block is reserved there before a release, also for a private extension (the Uni Graz theme) without listing it.
  The catalog's checks refuse an entry whose manifest block is not its own.
- **In a project:** an extension slide whose id the project already uses for a slide of its own (an old
  digit-first id) is not synced; the log and the extension's row say which.
- **On a computer:** if two installed extensions claim the same block, both install, but only one's manual slides
  are synced: the one the project already has, else the first by kind and key (`extension_sync.block_clashes`, a log
  line at project start); Settings → Extensions says so on the row left out (`block_clash_notes`, 2026-12-07).

### 4.4 Tools

- Plugin template `build.py`, `tools/make_theme_package.py`, `tools/make_citation_package.py`: check 4.1-4.3 and pack
  `manual/`. A `--scaffold-manual <block>` option writes a first slide from a template: for a plugin a
  standardframe with "What it adds / Setting up / Using it"; for a theme and a citation format the showcase slides of
  section 6, ready to compile.
- **Required from each extension's next release (decision 9.4, user 2026-12-06):** once SlideMage supports manual
  slides, the packing tools and the catalog's checks refuse a release of a plugin, theme or citation format without
  them: a new extension needs them from its first release, an existing one from the next version it ships. Releases
  already published stay valid and installable as they are.

## 5. The project side: syncing

### 5.1 One part per extension in `bundled_copies.json`

```json
"ext:plugin:ollama": {"version": "1.1.0", "block": "3b", "files": {"slides/3ba-EN-...-current.tex": "<sha256>", ...},
                      "deck_lines": ["3ba-EN-Ollama-Local-AI-Models", ...]}
```

`plan_updates()` builds, besides `framework` and `manual`, one `Part` per installed extension with manual files
(bundle = the installed package's `manual/`), and one per part in the manifest whose extension is gone (bundle =
nothing, so every unchanged file is `remove`, every changed one `kept`). `apply_update()` is unchanged: backups under
`.slidemage/backups/<time>/<part>/` (`ext-plugin-ollama`: no colon in a Windows folder name), ids appended to
`slide_ids.csv` (removed again when no slide file of the id is left), image descriptions merged (the package's
`alt-text.json` keys are project paths, `media/extensions/<kind>-<key>/...`; only those count).

**Implemented (2026-12-06):** `src/slidemage/extension_sync.py` (`plan`, `after_apply`, `write_region`,
`region_stale`, `normalized_deck`, `block_clashes`); `bundled_copies.Part` got per-file `sources`; tests
`tests/test_extension_sync.py`.

Only projects whose manual is there (`decks/slidemage-manual.tex` exists and is not archived) get extension slides.
A user who deleted the manual gets nothing back.

### 5.2 The managed region in the manual deck

The bundled `slidemage-manual.tex` gets two marker pairs:

```tex
% in the preamble, after \newcommand{\SMManualPartASections}{7}:
% >>> SlideMage extensions (preamble): written by SlideMage, do not edit
% <<< SlideMage extensions (preamble)

% in the body, after Part B's last chapter and before "Appendix: Reference":
	% ---- Part C: Your extensions ----
	% >>> SlideMage extensions: written by SlideMage, do not edit
	% <<< SlideMage extensions
```

SlideMage rewrites what lies between the markers from the installed extensions, for example:

```tex
	% >>> SlideMage extensions: written by SlideMage, do not edit
	\section{Your plugins}
	\slide{1cq-EN-Chapter-Your-Plugins}
	% plugin ollama 1.1.0
	\slide{3ba-EN-Ollama-Local-AI-Models}
	\slide{3bb-EN-Ollama-Setup}
	\slide{3bc-EN-Ollama-Managing-Models}
	\section{Your themes}
	\slide{1ii-EN-Chapter-Your-Themes}
	% theme uni-graz 1.2.0
	\slide{4ca-EN-Theme-Uni-Graz}
	\section{Your citation formats}
	\slide{1me-EN-Chapter-Your-Citation-Formats}
	% citation apa 1.0.0
	\slide{5aa-EN-Citation-Format-APA}
	% <<< SlideMage extensions
```

- A chapter appears only when at least one extension of its kind has slides; extensions in name order inside it.
- The three chapter dividers (`sectionframe` with `\SMChapterAgenda`) are ordinary core-manual slides with new `1##`
  ids, shipped with the bundled manual. The preamble region sets `\SMManualPartCSections` (number of chapters in Part
  C); the contents slide `1r2` shows a third heading, "Part C: Your extensions", when it is above zero.
- **Hashing:** like the "Included in decks" header, the region's content is left out of the manual deck's hash
  (normalized to empty), so an untouched deck still counts as unchanged and keeps getting manual updates.
- **A deck without markers** (an older manual, or one the user changed so it is `kept`): SlideMage inserts the body
  markers before `\section{Appendix: Reference}`, else before `\end{document}`, and the preamble markers before
  `\begin{document}`, and says so once.
- A `\slide` line the user moved out of the region is theirs: SlideMage no longer writes or removes it.
- Writing the deck goes through the usual deck-saving path (backup, "Included in decks" headers refreshed).

### 5.3 When it runs

- **Project start:** in `maintenance.check_bundled_copies()`, the existing check, so one dialog lists the manual's,
  the framework's and the extensions' changes.
- **Install, update, removal** of an extension while a project is open: right after it, for that project.
- Other projects catch up when they are next opened.

**The slides belong to the extension's version (decision 9.1, user 2026-12-06).** A project gets the slides of the
version that is installed; they change only when the extension does: installing adds them, an update brings that
version's slides (a new version may add, change or drop slides), removing takes them away. There is no separate
"update the manual slides" offer and no dialog for it; one status-bar line says what happened ("Manual: added 3 slides
of the Ollama plugin 1.1.0"), backups as always. A slide changed outside SlideMage (5.4) is never touched and is listed in the
existing update dialog as `kept`. A project opened later catches up to the installed version the same way.

### 5.4 Manual slides are read-only (decision 9.6, user 2026-12-06)

Every slide of the manual, the core manual's and the extensions' alike, and the manual deck itself, can be read,
compiled, presented, previewed and included in the user's own decks, but not changed in SlideMage. Whoever wants a
changed version makes a copy.

- **Which files:** every slide file SlideMage copied into the project as part of the manual or of an extension's
  manual slides (`.slidemage/bundled_copies.json`, every part but the framework), in any language and version, and
  the deck tagged `manual` (`\decktags{manual}`). Not "every id that starts with a digit": older projects can still
  have slides of their own with such ids (`3vp-...`, `6qi-...`). One function decides,
  `slide_protection.manual_reason(ctx, path) -> str | None`, so every path asks the same question.
- **Where it is enforced** (each refuses with the same sentence: "Part of the SlideMage manual, which SlideMage keeps
  up to date. Duplicate the slide to make your own copy."):
  - the Source view: read-only like a frozen version, but without **Unlock**; the status line says why and offers
    **Duplicate slide**;
  - `host.edit_slide_text` and the plugin preview tools (`plugin_api.EditRefusedError`, `PreviewPage.editable` False);
  - the AI chat's edit tools and the Claude Code hook (`slide_protection`, beside the protected-parts check);
  - the batch paths: find and replace across slides, spelling fixes, AI review and readability fixes, rename, new
    slide version (freeze), branch, translation into a new language partner;
  - the deck editor on the manual deck: its calls get a `readonly_reason`, as calls in other read-only places do
    (no moves, no removals, no per-view changes); its settings and group already stay as shipped.
- **What stays allowed:** **Duplicate slide** (the copy gets a regular, letter-first id and is the user's own),
  including a manual slide in another deck (the workshop deck does), notes and bookmarks that live outside the slide
  file, image descriptions in the project's store.
- **SlideMage itself still writes them:** the bundled-copy sync, the extension sync and the "Included in decks" header
  are SlideMage's own writes, not edits.
- **Authors:** the manual is written in the SlideMage repository's `example/` project and extension slides in an
  author's project. There, the rule is off: when the project is the `example/` folder of a SlideMage git checkout, or
  when `SLIDEMAGE_EDIT_MANUAL=1` is set (an extension author's machine). Settings → About shows "Manual editable" then,
  so it is never on by accident.
- **What it changes in the sync:** a manual file can then only differ from its baseline when something outside
  SlideMage changed it (a text editor, an old project). The `kept` rule stays as the safety net. **Once**, when a
  project first opens under this rule, each manual slide that differs from its baseline (beyond the header) is copied to
  a new regular id ("Your changed copy of 1hi is now slide k7m") and the manual's own version restored, so no one loses
  an edit and the manual is the shipped one again. The user's decks that used the changed slide are pointed at the copy.

## 6. Theme and citation slides: rendered pictures

A theme's look and a citation format's output cannot be typeset inside the manual itself: a deck has one template and
one biblatex set-up. So SlideMage renders them separately and the slides show the pictures.

### 6.1 Framework macros (`SlideMage_base.tex`)

| Macro | Shows | Reads |
|---|---|---|
| `\SMThemeFrames{<key>}[<pages>][<mode>]` | a grid of pages of the theme sample deck, each with its caption (Title frame, Blocks, ...) | `media/extensions/theme-<key>/frames-<mode>.pdf` |
| `\SMThemeColors{<key>}[<mode>]` | the role colors and the palette as swatches with name and hex value | `media/extensions/theme-<key>/colors-<mode>.tex` |
| `\SMCitationSample{<key>}[<page>]` | page 1: a table "what you type / what you get" for `\cite`, `\parencite`, `\textcite`, `\footcite`, `\citeauthor`, `\citeyear`, several authors, a page range; page 2: the reference list of the same five sources | `media/extensions/citation-<key>/sample.pdf` |

Each macro draws a gray box "Sample is being prepared" when its file is missing, so the manual always compiles.

### 6.2 What SlideMage renders

- **Theme:** `theme_sample.py` already compiles the sample deck with a key: one PDF per color mode the theme
  declares, kept as `frames-<mode>.pdf`, and `colors-<mode>.tex` (one `\SMSwatch{c_primary}{1E3A5F}` line per color)
  from `theme_colors.py`.
- **Citation format:** a new asset deck `assets/citation_sample/citation-sample.tex` with its own small `.bib`
  (an article, a book, a chapter in an edited book, a web page, a work with four authors), compiled with
  `\renewcommand{\SMCitationFormat}{<key>}` (biber included). Because the sample deck is typeset in the format
  itself, its left column can show each command verbatim and its right column the real result, which a slide
  could not do.
- Both are compiled **outside any project**, with the app's own framework and the installed package only (no
  project copy of a template or format can win), so the result depends on two things alone: the extension's version
  and SlideMage's version.

**Implemented (2026-12-06):** `src/slidemage/manual_renders.py`, `assets/citation_sample/` (deck + invented `.bib`);
`maintenance.schedule_manual_renders` (12 s after start, and 2 s after a change in Settings -> Extensions; one render at
a time; waits while `busy.is_busy()` or a presentation runs, but not for the full idle gate, which could hold renders
back for a whole working session); Try again on the row (`_add_manual_sample_line`). A theme takes about 20 s, a
citation format about 20 s. Trigger 3 (2026-12-07): after a TeX package install, failed renders are forgotten and tried again (`manual_renders.forget_failures`, `tex_needs_ui.render_samples_again`). Not done: lower process priority.

### 6.3 When: in the background, once per computer (decision 9.3, user 2026-12-06)

The pictures are rendered locally, in the background, so that the manual is normally ready when it is opened.

- **One render per computer, not per project.** The output goes to a cache,
  `config_dir()/manual-renders/<kind>-<key>/<extension version>+<SlideMage version>/`, with a `done.json` (inputs,
  time) or a `failed.json` (the reason, the log's last lines). A project's sync only *copies* the finished files into
  `media/extensions/<kind>-<key>/`, which takes no time; 20 projects cost one render.
- **Triggers**, each queuing a render only when the cache has none for the current (extension version, SlideMage
  version):
  1. right after a theme or citation format is installed or updated (also from Add from file, the catalog, a
     GitHub update);
  2. at every app start, a few seconds after the window is up, for every installed one (this covers a SlideMage
     update, which changes the framework, and a cache someone deleted);
  3. after the TeX packages a failed render lacked have been installed (the `needs_tex` installer), again.
- **How it runs:** as a low-priority job of the existing background machinery (`render_scheduler`, under the
  `idle_gate`: not while presenting, CPU limit), one compile at a time. A theme takes one LuaLaTeX run per color
  mode, a citation format LuaLaTeX, biber, LuaLaTeX: seconds to half a minute each, typically finished minutes
  after an install or a start, long before the manual is opened.
- **When it finishes:** the files are copied into the open project's manual at once; the manual's background slide
  previews of the slides that show them become stale through their dependencies and are rendered again. Other
  projects get the copy at their next sync.
- **Opened too early:** the macros draw their gray "Sample is being prepared" box; the slide updates by itself when
  the render lands. After a failure the box says "Sample could not be made: <reason>" (the macros read
  `failed.json`'s reason, copied as a one-line `.tex`), and the extension's row in Settings → Extensions shows it with a
  **Try again** button.
- **Cleanup:** cache folders of versions no longer installed are removed at start; the project copies are generated
  files, not part of the extension's baseline, and go with the extension's part.
- The core manual's showcase slides for the bundled `slidemage` and `grayscale` templates and the `default` format use
  the same cache and triggers, keyed by SlideMage's version alone.

### 6.4 What a theme or citation package's slides look like

The scaffold (4.4) writes these; authors add text and may add slides.

As built (2026-12-06, `manual_slides.scaffold`, checked with the Uni Graz theme and APA: no overfull boxes). Page
lists are comma lists (`[1,2,3]`), not ranges.

- **Theme, slide 1, "Theme: <name>":** one sentence on whom the theme is for and how to choose it (deck settings →
  Template, or `\input{SlideMage_template_<key>}`); `\SMThemeFrames{<key>}[1,2,3]`.
- **Theme, slide 2, "<name>: more frames":** `\SMThemeFrames{<key>}[4,5,6,7]`.
- **Theme, slide 3, "<name>: colors":** `\SMThemeColors{<key>}` alone: 7 role colors and about 20 palette colors, four
  to a row, need the whole slide (beside frames they overflowed).
- **Citation format, slide 1, "Citation format: <name>":** how to choose it (`\renewcommand{\SMCitationFormat}{<key>}`
  in the deck or the template), then `\SMCitationSample{<key>}[1]`; slide 2: `[2]` (the reference list).
- `\SMShowcaseTileWidth` (0.31\linewidth) and `\SMSwatchWidth` (0.24\linewidth) are macros, worked out where they are
  used, so in a column they are parts of the column.

## 7. Content work that follows

- **Ollama plugin:** three slides drafted in `slidemage-plugin-ollama/manual/` (block `3b`, provisional). Once the
  plugin ships them, the core slide `1hi-EN-Installing-Ollama` shrinks to the install steps of Ollama itself and
  points to "Your plugins" for the rest.
- **Claude, CampusOnline, TikZ draw, Hello** (the hello plugin as the template's example).
- **Themes:** mci, stefanpalan-research, uni-graz, uni-innsbruck. **Citation formats:** apa, chicago, harvard.
- **The bundled `default` format and the `slidemage` and `grayscale` templates** get the same showcase slides in the
  core manual (`1##` ids), using the same macros with their keys, so Part B and Part C look alike.
- Docs: a "Manual slides" section in `docs/PLUGIN_GUIDE.md`, `docs/THEME_PACKAGE.md`, `docs/CITATION_PACKAGE.md`; the
  website's submission conventions; the plugin template repository (`manual/` with one example slide).

## 8. Implementation steps

1. **Ids:** `EXTENSION_FIRST_DIGITS`, checks in `slide_ids` and `slide_edit`; tests.
2. **Package format:** manifest keys and `manual/` rules in `plugins/manifest.py`, `themes.py`, `citations.py`; the
   three packing tools with `--scaffold-manual`; tests with good and broken packages.
3. **Manual deck:** markers, three chapter dividers, Part C on the contents slide, the three macros with their
   placeholders.
4. **Sync:** extension parts in `bundled_copies.py`, the managed region (write, hash normalization, marker
   insertion), ids and alt text, triggers in `maintenance.py` and in the install/remove paths; tests for add,
   update, removal, user-changed slide, moved line, missing markers, block clash.
4a. **Read-only manual:** `slide_protection.manual_reason`, every path of 5.4, the author switch, the one-time copy
   of changed manual slides; tests per path.
5. **Renders:** theme frames and colors, the citation sample deck and its `.bib`, the per-computer cache and its
   triggers (6.3), background scheduling, re-render on
   version change.
6. **Docs and catalog:** the guides, `manual-id-blocks.toml` and its check in the website repository, the plugin
   template.
7. **Content:** the slides of section 7, one release of each extension.

Steps 1-4 make plugin slides work; 5 adds what themes and citation formats need.

## 9. Decisions

1. **Asking (user 2026-12-06):** extension slides live in the version they are delivered with; they are added,
   updated or removed only when the extension is installed, updated or removed (5.3). No separate offer.
2. **Placement (user 2026-12-06):** Part C, "Your extensions".
3. **Pictures (user 2026-12-06):** rendered locally, in the background, so the manual is normally ready when opened
   (6.3).
4. **Required slides (user 2026-12-06):** from the next version each extension ships; new extensions from their first
   release; published releases stay as they are (4.4).
5. **Version bump (user 2026-12-06):** minor for SlideMage (confirm when the change fragment is written).
6. **Read-only manual (user 2026-12-06):** all manual slides and the manual deck cannot be changed in SlideMage;
   Duplicate makes an own copy (5.4).
