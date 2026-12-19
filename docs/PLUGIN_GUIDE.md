# Plugin guide

Plugins use the public `slidemage.plugin_api` contract and the host passed to `activate(host)`.
How the contract changes between releases is in [Versioning](#versioning).

## Telling SlideMage which slides you use

If your plugin stores slide IDs outside the project's `.slidemage/` folder (questions that cite a slide, say),
register `host.add_slide_reference_check(check)` in `activate()`. Before SlideMage retires a slide ID (replacing an
exact copy by its original), it calls `check(ids)` on a worker thread with a `frozenset` of bare IDs. Return one
readable line per reference found, or `[]`. Raise `plugin_api.ReferenceCheckUnavailable` with a message for the
user when you cannot tell (an offline folder); any other exception counts the same. SlideMage then refuses the
action. `host.settings().get()` and `host.project_root()` may be called from the check.

## Reading and editing a slide

`host.slide_text(path)` gives a slide file's text as the user sees it: the Source view's buffer, unsaved edits
included, when the slide is open there, else the file. `host.edit_slide_text(path, change)` replaces that text by
`change(text)` in one edit and returns the new text (SlideMage 1.2 and later: `requires_slidemage = ">=1.2"`). Both use
`"\n"` line endings. The edit is the user's own, like typing, for something the user did in your plugin's UI; it is not
marked as an AI change. An open slide is changed in its buffer as one undo step (Ctrl+Z there takes it back) and saved
as typing is; a slide that is not open is saved at once, as the Source view saves (its line endings, a backup, the `+`
on its version line).

Only a slide's `-current.tex` file can be edited. A frozen version and a change to the protected parts (the header's
`%%` lines, `\setSlideVersion`) raise `plugin_api.EditRefusedError`, a file another program changed meanwhile raises
`plugin_api.StaleFileError`; nothing is written then. Keep `change` pure, and call it once per finished user action (a
mouse release, a button), not for every mouse move.

## Drawing on the preview

`host.add_preview_tool(key, title, icon, build)` (SlideMage 1.2 and later) puts a toggle button above the Preview's
page; `icon` is a Material Icons ligature and `title` its tooltip. While the tool is on, the widget `build(context)`
returns lies over the whole page area, on top of the slide, and gets the mouse and the keyboard. A wheel event it
ignores still steps through the reveals. Esc, the button again or `context.close()` turn the tool off and destroy the
widget; one tool is on at a time, and it stays on when the user picks another slide.

After your tool changed the slide (`host.edit_slide_text`), `context.render()` (SlideMage 1.2.2 and later) renders the
slide on show again from the Source view's text, as a pause in typing does, also when the user turned rendering after
each save off. Renders asked for in quick succession run once; a text with syntax errors is not rendered. Check for it
with `getattr(context, "render", None)` if your plugin also runs on SlideMage 1.2.

`context.page()` is a `plugin_api.PreviewPage`, or None while no rendered page is on show:

- `slide`: the file the page was typeset from; `editable` and `reason` say whether you may change it (not for a
  pinned version, the translation partner the language chip shows, or a slide typeset from the deck's contents) and
  why not, ready to show.
- `size_pt`: the page in PDF points. `context.page_rect()` is the page's `(x, y, width, height)` in your widget's
  pixels, so a point maps as `x_pt = (px - x) / width * size_pt[0]`, `y_pt = (py - y) / height * size_pt[1]`, from the
  top left. While a tool is on, the Preview measures each render's page; until then `size_pt` is SlideMage's page,
  160 x 90 mm.
- `rendered_text`: the source text the page was rendered from, so you can tell what the picture already shows.
- `step`: the reveal step on show, from 1, or None for a one-page render; `steps` (SlideMage 1.2.2): how many steps the
  render has, or None when that is not known.
- `colors` (SlideMage 1.2.2): `{name: "#rrggbb"}` of the LaTeX colors the page is typeset with, in the Source view's
  Color menu order (role colors such as `c_text` first, then the palette such as `c_primary_highlight`), as the deck's
  theme and color mode in the view on show give them. Paint `c_primary_highlight` in this color, not in SlideMage's
  default, so what you draw looks like what LaTeX will make of it. Read it with `getattr(page, "colors", {})` if your
  plugin still runs on 1.2.
- `words` (SlideMage 1.2.2): the words on the page in the order they were typeset, each a `plugin_api.PageWord` with
  its `text` as the PDF has it, its `box` `(x0, y0, x1, y1)` in points from the page's top left, and `source`, the
  `[start, end)` of the word in `rendered_text` without the punctuation around it. `source` is None where the word
  could not be found there for certain: the footer, a word from a macro, a word hyphenated over two lines. `words` is
  None until the page was read, a moment after it is shown; your `on_page_changed` callback is called again then.
  `context.word_at(x_pt, y_pt)` gives the word under a point. With these a tool can pin something to a word: wrap
  `rendered_text[start:end]` (in the slide's current text, `host.slide_text`) in a macro of your own.
- `images` (SlideMage 1.3.7): the bitmaps and included PDFs on the page in the order they were typeset, each a
  `plugin_api.PageImage` with its `box` (what is seen of it, without what a clip cuts off), its `path` as the slide
  names the file, and `source`, the `[start, end)` in `rendered_text` of the command that places it, options and file
  name included: `\includegraphics`, `\cornerfigure`, `\fitfigure` or `\begin{besidefigure}`. `source` is None for a
  logo, for an image another command places (`\sectionfigure`, `sideimageframe`), and where several images have the
  same size and the page does not show them all. `images` is None until they were read, as `words` is; read it with
  `getattr(page, "images", None)` if your plugin also runs on an older SlideMage.

A plugin installed while SlideMage runs (one that was not there at start) is loaded at once since SlideMage 1.2.2: its
preview tool's button, its commands, settings and deck settings are there without a restart; its menu entries and
side panel boxes appear after the next start. An update still waits for the restart.

`context.on_page_changed(callback)` calls `callback(page)` when any of that changes or the page moves (another slide,
a render arrived, a resize) and returns a function that stops it. To change the slide, use `host.edit_slide_text`.

## Looking like SlideMage

The [design handbook deck](design-handbook/decks/design-handbook.tex) shows the
color roles, scales and widgets in both themes. See its [compile instructions](design-handbook/README.md)
for the local PDF at `design-handbook/build/design-handbook.pdf`; compiled decks are not committed.

Build your UI with the host's themed widgets, such as `host.Card`, `host.Chip`, `host.Label` and
`host.IconButton`. They follow the app theme automatically. Use `host.Chip("1-0-0", mono=True)`
for micro-size monospace metadata. `host.IconButton("more_vert", "More", faint=True)` dims a glyph;
call its public `set_faint(bool)` when your row's hover or keyboard focus changes. The plugin owns
that interaction logic. Existing calls keep their look when you leave these options off.

Use `host.icon("check", host.theme().ok, px=16)` for a `QIcon` on a text button or other Qt control.
Names are Material Icons ligatures, just like `host.IconLabel` and
`host.IconButton`; the returned icon includes 1x and 2x pixmaps. Rebuild icons whose colors come
from the theme in your `on_theme_changed` callback.

For your own widgets, read sizes and colors from `host.theme()` (colors, radii, the type and spacing scales):
`font_body` and the other `font_*` sizes are pixels; `font_sans` and `font_mono` are font families.
Spacing steps are `space_2xs`, `space_xs`, `space_sm`, `space_md`, `space_lg`, `space_xl` and
`space_2xl` (2, 4, 6, 8, 10, 12 and 16 px); use literal zero for no gap.
Use `radius_xs`, `radius_sm` and `radius_md` for corners, and `theme.pill(height)` for round shapes.
Use semantic colors such as `text`, `surface`, `ok` and `warning`, with their matching tint
backgrounds and foregrounds. `accents["teal"]` and the other named accents are categorical colors;
red and amber are reserved for errors and warnings. `link`, `selection` and the `syntax_*` colors
are also available.

Register `host.on_theme_changed(callback)` to refresh your own QSS and redraw painted parts with
the callback's new tokens. Call the returned unsubscribe function when your widget closes.
Target only your own object names in QSS; the kit's internal object names and selectors are not
public API. `host.theme_color("info")` is deprecated: use `host.theme().info` instead. The old call
continues to work quietly.

## Manual slides

Every plugin, theme and citation format explains itself in the SlideMage manual: a few slides of its own that
SlideMage adds to the user's manual when the extension is installed, updates with it and removes with it. They appear in
Part C, "Your extensions", one chapter per kind ("Your plugins", "Your themes", "Your citation formats"), extensions
in name order. **A release needs them** (from SlideMage 1.3): the packing tools and the catalog refuse a new release
without manual slides; releases already published stay installable as they are.

**Files.** Next to `plugin.toml` (or `theme.toml`, `citation.toml`):

```
manual/
  slides/<id>-EN-<Title>-current.tex    one file per slide; a German partner <id>-DE-<Title>-current.tex may join it
  snippets/<id>-<n>.tex                 code panels (\SMCodeFile), if a slide shows code
  media/<picture>                       .pdf .png .jpg .jpeg .svg; copied to media/extensions/<kind>-<key>/
  media/alt-text.json                   optional image descriptions, keyed by the project path
                                        ("media/extensions/plugin-ollama/models.png")
```

and in the manifest, above any `[table]` header:

```toml
manual_block = "3b"                                  # your id block
manual_slides = ["3ba-EN-Ollama-Local-AI-Models",    # deck order; file names without -current.tex
                 "3bb-EN-Ollama-Setup"]
```

- **Ids.** An extension's slide ids are a digit 3 to 9, a letter, then one more id character; the first two are your
  **block** (32 slides). Reserve a block in the website repository's `catalogue/manual-id-blocks.toml` before the first
  release, also for a private extension that is not in the catalog. Never reuse an id for a different slide.
- **Rules** (checked when packing and installing; a broken one refuses the package and says which): only the three
  folders; every slide in `manual/slides/` listed in `manual_slides` and every listed one present; no frozen versions
  (`-v1-0-0.tex`); a slide uses only the framework's commands (it is typeset in the manual's template, not in yours) and
  no `\input` of files outside `manual/`; it starts with `%% Included in decks: slidemage-manual` / `%%` and
  `\setSlideVersion{1-0-0}`. Pictures are written from the project root: `\includegraphics{media/extensions/plugin-ollama/models.png}`.
  `frames-*.pdf`, `colors-*.tex`, `sample.pdf` and `failed.tex` at the top of `media/` are SlideMage's own names.
- **Starting.** `python tools/make_theme_package.py <folder> --scaffold-manual 4c` (and `make_citation_package.py`, and
  the plugin template's `build.py`) writes first slides to fill in and prints the two manifest lines.
- **Themes and citation formats** do not describe their look in words: the framework's `\SMThemeFrames{<key>}[1,2,3]`,
  `\SMThemeColors{<key>}` and `\SMCitationSample{<key>}[1]` show pictures that SlideMage renders on each computer, in the
  background, from the installed package (the theme sample deck in each color mode, the theme's colors, and a citation
  sample deck: what you type and what you get for `\cite`, `\parencite`, `\textcite`, `\footcite` and the rest, page 2
  the reference list). Until a picture is there, a gray box says it is being prepared; the slide fills in by itself.
  See [THEME_PACKAGE.md](THEME_PACKAGE.md#manual-slides) and [CITATION_PACKAGE.md](CITATION_PACKAGE.md#manual-slides).

**What SlideMage does with them.** Each project whose manual is there (`decks/slidemage-manual.tex`) gets the slides of
the version that is installed: at project start, and at once after an install, update or removal in Settings →
Extensions. The files go to the project's `slides/`, `snippets/` and `media/extensions/<kind>-<key>/`; the ids go into
`slide_ids.csv`; the manual deck lists them between the lines `% >>> SlideMage extensions` and
`% <<< SlideMage extensions`, which SlideMage rewrites. Replaced and removed files are backed up to
`.slidemage/backups/`. A slide whose id the project already uses for a slide of its own is left out, and of two
extensions with the same block only the one the project already has (else the first by kind and key) gets its slides
in. No dialog: one status line says what happened.

**They are read-only for the user**, like every manual slide: the Source view, your plugin's edits
(`host.edit_slide_text` raises `EditRefusedError`), the AI chat and rename all refuse; **Duplicate slide** makes the
user's own copy. A plugin with its own edit path asks `HookContext.read_only_reason(path)` (SlideMage 1.3 and later),
which gives the sentence to show, or `None`.

**Writing them.** Work in a project of your own with the slides in its `slides/` and a deck that lists them; to edit
manual slides there, start SlideMage with the environment variable `SLIDEMAGE_EDIT_MANUAL=1` (in the SlideMage
repository's `example/` folder the manual is editable anyway). Copy the finished files into your package's `manual/`.

## TeX packages and programs your plugin needs

A plugin's Python can import only the standard library, PySide6 and `slidemage.plugin_api`, all inside the app, so
there are no Python packages to install. What can be missing on a user's computer are TeX packages (a plugin that
writes TeX code using one) and external programs. Declare them in `plugin.toml` with two optional top-level keys:

```toml
needs_tex = [{file = "biblatex-chicago.sty", package = "biblatex-chicago"}]
needs_programs = ["pandoc"]
```

- `needs_tex`: each entry names one `file` of the TeX package, which kpsewhich finds on every distribution, and its
  CTAN name `package`. Add `miktex`, `texlive`, `debian` or `fedora` only where that distribution's name differs.
  List only what SlideMage does not need itself (`src/slidemage/assets/tex-requirements.toml`).
- `needs_programs`: programs your plugin starts, found on PATH. SlideMage never installs a program; it tells the user
  which one is missing.
- SlideMage checks both when the plugin is installed or updated, at every start and in Settings → Extensions, shows
  them in the install confirmation and on the plugin's catalog entry, and offers to install missing TeX packages
  after one confirmation: through MiKTeX, or tlmgr when the user can write to their TeX Live; otherwise it shows the
  `tlmgr`, `apt` or `dnf` command to run. It checks that a file exists, not its version.
- Write the keys above any `[table]` header, or inline as shown: TOML puts every key below a header into that table,
  and a `plugin.toml` with a top-level key inside a table is refused. `needs` stays the free text for people.
- Package names must be lowercase letters, digits and `. + _ -`; they reach the package manager as arguments, never
  through a shell.

## Versioning

**API 1 is what SlideMage 1.0 ships.** `plugin_api.API_VERSION` is 1, and a plugin whose `plugin.toml` says
`api_version = 1` and `requires_slidemage = ">=1.0"` can rely on every name, parameter and behavior the module
documents; nothing in it needs probing at run time (no `getattr(plugin_api, ...)`, no `hasattr(host, ...)`). The
docstrings do not repeat per name which release introduced it, except for additions made after 1.0 (below).
Until SlideMage 1.0 is released, a plugin that targets it cannot install yet, because `">=1.0"` does not match a
0.x version: develop against the current 0.x release with `requires_slidemage = ">=0.17"` or whichever release you
test with, and change it to `">=1.0"` when 1.0 is out.

**What is an addition** (API stays 1): a new function, class, constant, `Host` method or dataclass field with a
default; a new optional parameter (with a default that keeps the old behavior); a wider set of accepted values.

**What is breaking** (API goes up): removing or renaming a public name; changing a signature incompatibly (a new
required parameter, a removed or reordered parameter, a different return type); changing documented behavior, such as
a default, a threading rule or what an error is raised for. A breaking change raises `API_VERSION` to the next whole
number. For a transition period `SUPPORTED_API_VERSIONS` lists both (`{1, 2}`) and the host keeps API 1 working next
to API 2; a later release drops the old one, and a plugin that still declares it is then listed as "written for
plugin API 1" and not loaded.

**Marking and requiring an addition.** A name, parameter or field added after 1.0 ends its docstring with a line
`Since SlideMage 1.x.` (the release that first has it; for a parameter, say which: "Since SlideMage 1.x:
parameter foo."). A plugin that uses it declares `requires_slidemage = ">=1.x"`. Do not probe for it.

**How a too-old SlideMage reacts.** The same check runs when a plugin is loaded, installed and chosen from the
catalog, and it is by `requires_slidemage` and `api_version` only:

- loading: the plugin is listed but not run, with the reason "needs SlideMage >=1.x" (or "written for plugin API 2");
- installing from a file or from the catalog: refused with "The plugin needs SlideMage >=1.x; this is 1.0.3." (or
  "The plugin uses plugin interface 2, which this SlideMage does not support.");
- the catalog offers the newest release this SlideMage can run and skips the rest.

`requires_slidemage` takes comparisons joined by commas, such as `">=1.2"` or `">=1.0, <2"`. Write it in the
current numbering (SlideMage 1.0 and later: `>=1.0`); the old `>=9.0` style is read as 0.9 for plugins that still have it.
