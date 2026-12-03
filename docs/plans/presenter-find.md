# Find in the Presenter

Requested by the user on 2026-12-03: a find function in SlideMage Presenter that searches the whole PDF's text and
shows the matching slides as previews (thumbnails, matches highlighted). Choosing a hit jumps straight to that slide,
for the audience too (user decision 2026-12-03). The audience never sees the search itself. Shortcut Ctrl+F.

**Status: plan only.** Nothing is built until the user agrees to it and answers the open questions at the end.

It applies to SlideMage's Present mode and the standalone SlideMage Presenter alike: both run the same
`PresentationController` (`src/slidemage/ui/presentation/controller.py`) and its two windows (`audience_window.py`).
Note: `presenter_window.py` is only the standalone Presenter's *start* window (open a PDF, recent files). The
presenter's screen during a talk is `PresenterWindow` in `audience_window.py`, so that is where Find goes.

## What exists today (and matters here)

- `PresentationDeck` (`presentation/pdf_source.py`) holds one PyMuPDF document and renders on the GUI thread
  ("keep MuPDF in one thread"), with a cache of 24 images. A presenter PDF has double-width pages: the slide in the
  left half, its notes in the right half (`slide_rect`, `notes_rect`). It already reads a slide's text
  (`slide_text`, `title`).
- `FrameMap` (`presentation/frame_map.py`) knows which pages are the reveal steps of one slide; it comes from the
  page labels (Presenter) or the deck's `.nav` file (Present mode, `presentation/frames.py`). It can be None
  (page numbers only), in which case every page is its own "slide".
- `PresentationSession.jump_to(page)` (`presentation/session.py`) goes to a page and remembers the origin, so
  Alt+Left (`back()`) returns. Any navigation ends a black screen but never a freeze.
- `PresentationController.key_press` maps keys. **`F` toggles Freeze without looking at Ctrl**, so Ctrl+F freezes
  the projector today. Find must take Ctrl+F before that branch.
- With **one screen** there is no presenter window: the audience window is the only one, full-screen.
- SlideMage already opens a second PyMuPDF document of a PDF in a worker thread (`background_renders.py`), so
  indexing with its own document off the GUI thread follows an existing pattern.

## Design

### 1. The text index (`presentation/find_index.py`, new, no Qt widgets)

- `build_index(path, frames, two_up) -> FindIndex`: opens its **own** `pymupdf.Document` of the PDF (never the
  deck's), and for every page reads the characters with their boxes (`page.get_text("rawdict")`) from the slide
  half, and from the notes half when the PDF has one. Each page becomes one searchable string per part, plus a list
  that maps each character of that string to its box (in slide fractions 0..1, like `Link.rect`).
- **Normalising** (both the text and the query): Unicode NFKD, combining marks dropped (accents), `casefold()`;
  ligatures (ﬁ, ﬂ) come apart through NFKD; any run of whitespace, and line ends, become one space. A word
  hyphenated at a line end (`exam-` / `ple`) is joined when the hyphen is the last character of its line (small
  heuristic, tested). The mapping keeps every normalised character pointing at the box of its source character.
- `FindIndex.search(query) -> list[Hit]`: plain substring search of the normalised query (no regular expressions,
  no whole-word option in the first version). Empty or one-character queries return nothing.
- **Grouping by slide:** with a `FrameMap`, the pages of one frame give **one** `Hit`: the slide number, the page to
  jump to, the boxes to highlight on that page, a line of context (about 60 characters around the first match) and
  whether the match is in the slide or only in its notes. Without a frame map each page is its own hit.
- **Which page of a slide to jump to:** the first reveal step on which the match is visible (overlays repeat earlier
  text on later steps, so a match on step 1 jumps to step 1, a match that only appears on step 3 jumps to step 3).
  See open question 3.
- Hits come in slide order. A count of matches per slide is kept for the label ("3 matches").

### 2. Building it in the background

- The index is built **once per presentation, when Find is first opened** (most talks never open it), with
  `ui.background.run_in_background` and a cancel event; the controller keeps it until the presentation ends and
  cancels it in `end()`. Opening Find while it builds shows "Reading the slides… 40 / 120" and searches once it is
  ready (typing is never blocked).
- Measured target (step 1 measures it on a 100-slide presenter PDF): well under a second for a typical deck.
  If it is fast enough, an alternative is to build it right after the presentation starts so Find opens ready.

### 3. The Find panel (`ui/presentation/find_panel.py`, new)

- A panel laid **over** the presenter window's body (a child of `PresenterWindow`, like its toast, dimming the
  layout behind it), so the layout profile and its widgets are untouched and nothing changes on the projector.
- Top: a search field (placeholder "Find in the slides"), the hit count ("12 slides"), a close button (x).
- Below: a grid of thumbnails (`QListView` in icon mode with a small model and a delegate), one per hit, in slide
  order. Each shows the slide image with the matched words **highlighted** (translucent accent boxes painted over
  the image from the hit's boxes), its slide number and step ("Slide 14 · step 2"), and the context line with the
  match in bold. A hit only in the notes shows the slide with a small "in notes" tag and the context from the notes.
  The slide being shown now is marked.
- Thumbnails are rendered lazily for the visible cells, on the GUI thread, through a **separate small cache** (a
  `render_thumbnail(page, width)` on `PresentationDeck` with its own LRU), so they never push the current, next and
  notes images out of the main 24-image cache. At roughly 240 px wide a render is a few milliseconds.
- Search runs as the user types (debounced about 150 ms). The first hit is selected.

### 4. Keys and mouse

- **Ctrl+F** (presenter window) opens the panel, or focuses and selects its field when it is open. A **Find** button
  in the toolbar does the same ("Find in the slides (Ctrl+F)").
- In the panel: typing edits the query; **Up/Down** and **Page Up/Down** move through the hits while the text
  cursor stays in the field (Left/Right/Home/End edit the query); **Enter** or a double-click (or a single click, see open question 5) jumps to
  the selected hit and closes the panel; **Esc** closes the panel without moving.
- While the panel is open **no key reaches the presentation controls**: Space, digits, B, F, Esc and the wheel act
  on the panel, so typing "Black" never blacks out the projector. Only Ctrl+F and the panel's own keys work.
- The jump uses `session.jump_to(page)`, so **Alt+Left** returns to where the search started, and black ends as with
  any navigation. A frozen projector stays frozen (as with any navigation), see open question 4.
- The panel remembers the last query for the presentation: Ctrl+F again shows it selected with its hits, so
  "next match" is Ctrl+F, Down, Enter. (A separate F3 / "find next without the panel" is not in the first version.)

### 5. Where Find is offered

- **Two screens:** in the presenter window, as above. The audience window ignores Ctrl+F.
- **One screen:** there is no presenter window, so whatever Find shows the audience sees. See open question 1.

## Steps

1. **Measure** index building and thumbnail rendering on a large presenter PDF and a plain PDF (time per page,
   memory). Decide: build on first Ctrl+F (default) or at the start.
2. **`find_index.py`** with normalising, the character-to-box mapping, the search and the grouping by frame;
   unit tests (below). No Qt.
3. **`PresentationDeck.render_thumbnail`** with its own small cache.
4. **Controller:** Ctrl+F before the `F` branch in `key_press`; the background build with cancel on `end()`;
   `open_find()`, `jump_to_hit(hit)`; the Find button in `_toolbar`.
5. **`find_panel.py`:** the overlay, field, grid, delegate with highlights and context, keys, debounce, the
   "Reading the slides…" state, "No slide contains “…”" when nothing is found.
6. **One-screen behaviour** as the user decides (open question 1).
7. **Docs and changelog:** the Presenter's key list (wherever the shortcuts are documented, e.g. the help or
   README section on presenting), a `changes/` fragment (kind `new`).
8. **Try it by hand** in both builds (Present mode in SlideMage and the standalone Presenter), with two screens and
   with one, on a presenter PDF with overlays and on a plain PDF.

## Tests

- `tests/test_presentation_find.py` (no GUI for the index; built from small PDFs made with PyMuPDF in the test, as
  `presentation_fixtures.py` does):
  - case- and accent-insensitive: "Ubersicht" finds "Übersicht", "resume" finds "Résumé"; ligatures; a word broken
    over two lines; a hyphenated word at a line end.
  - grouping: a frame of three reveal steps whose text appears on step 1 gives one hit jumping to step 1; text that
    appears only on step 3 jumps to step 3; without a frame map each page is a hit.
  - slide vs notes: a match only in the notes half gives a hit marked "in notes"; a plain PDF has no notes part.
  - boxes: the highlight boxes of a match lie inside the slide half and in 0..1.
  - empty, one-character and not-found queries.
- GUI tests (`tests/test_presentation_gui.py` style, offscreen):
  - Ctrl+F opens the panel and does **not** freeze the projector; plain F still freezes.
  - with the panel open, Space / digits / B / Esc do not change the session; Esc closes the panel and the page is
    unchanged.
  - Enter on a hit moves `session.page` (and so the audience view's page) to the hit's page; Alt+Left returns.
  - the audience window shows no panel and ignores Ctrl+F.
  - the background build is cancelled when the presentation ends during it.
  - thumbnails do not evict the main render cache.

## Open questions for the user

1. **One screen** (laptop only, the slide full-screen): there is no separate presenter view, so a search would be
   seen by everyone. Offer Find there anyway (the audience sees the search), or say "Find needs a second screen",
   as Freeze does today? *Suggested: offer it anyway; with one screen the presenter usually is the audience (rehearsal).*
2. **Search the notes too?** In a presenter PDF the notes half has text as well. *Suggested: yes, hits only in the
   notes are marked "in notes" and jump to their slide.*
3. **Which reveal step to jump to** for a slide with overlays: the first step on which the match is visible
   (*suggested*), the slide's first step, or its last (complete) step?
4. **Frozen projector:** a jump while the projector is frozen changes only the presenter's view, as all navigation
   does today. Keep that (*suggested*), or should a Find jump also unfreeze the projector?
5. **Single click on a thumbnail:** jump at once (fast, but a misclick shows the audience the wrong slide), or only
   select it and jump on Enter / double-click (*suggested*)?
6. **Build the index** when Find is first opened (*suggested*; a short "Reading the slides…" the first time) or right
   when the presentation starts (Find always opens ready, a little work at the start of every talk)?
