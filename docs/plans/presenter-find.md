# Find in the Presenter

Requested by the user on 2026-12-03: a find function in SlideMage Presenter that searches the whole PDF's text and
shows the matching slides as previews (thumbnails, matches highlighted). Choosing a hit jumps straight to that slide,
for the audience too (user decision 2026-12-03). The audience never sees the search itself. Shortcut Ctrl+F.

**Status: built** (user agreed 2026-12-03). The user answered the open questions on 2026-12-03 (see "Decisions" at
the end); the design below follows those answers.

**Measured (step 1, 2026-12-03)** on the 87-page manual and a 102-page instructor PDF: reading a page's characters
with boxes takes about 1.5 ms (the worst page 12 ms), so a whole deck about 0.15 s. Reading holds Python's lock:
with no pause between pages the GUI thread waited up to about 16 ms at a time, with `time.sleep(0)` even worse (56
ms), with a 1 ms pause at most about 4 ms (the build then takes about 0.25 s). So the background build pauses 1 ms
after each page (`find_index.PAUSE`), and Find opened early reads on without pauses.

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
- `FindIndex.search(query, notes=True) -> list[Hit]`: the notes are always indexed (cheap); `notes=False` leaves
  them out of the search, so the switch (section 3) needs no rebuild. Plain substring search of the normalised query (no regular expressions,
  no whole-word option in the first version). Empty or one-character queries return nothing.
- **Grouping by slide:** with a `FrameMap`, the pages of one frame give **one** `Hit`: the slide number, the page to
  jump to, the boxes to highlight on that page, a line of context (about 60 characters around the first match) and
  whether the match is in the slide or only in its notes. Without a frame map each page is its own hit.
- **Which page of a slide to jump to:** the first reveal step on which the match is visible (overlays repeat earlier
  text on later steps, so a match on step 1 jumps to step 1, a match that only appears on step 3 jumps to step 3).
  (Decided by the user 2026-12-03.)
- Hits come in slide order. A count of matches per slide is kept for the label ("3 matches").

### 2. Building it in the background

- The index is built **once per presentation, in the background right after the talk has started** (user,
  2026-12-03), so Find usually opens ready. The controller starts it with `ui.background.run_in_background` and a
  cancel event a moment after both windows are shown (a `QTimer.singleShot` of about 2 s, so the first slide and
  the windows come up first), keeps the result until the presentation ends, and cancels the build in `end()`.
- The worker opens **its own** PyMuPDF document of the PDF, so the deck's document stays on the GUI thread. It reads
  one page at a time and yields between pages (`time.sleep(0)`), so even if MuPDF holds Python's lock while it
  reads a page, the GUI thread waits at most one page's reading (a few milliseconds) and a key press never feels
  slow. Step 1 measures this; if one page ever takes long enough to be felt, the build reads the slide half and the
  notes half as separate calls.
- Opening Find before the index is ready **switches the build to full speed** (user, 2026-12-03): the controller
  sets a `hurry` event that the worker checks between pages, and from then on it no longer pauses between pages
  (nor waits out the start delay, if it had not started yet). The worker pauses with `time.sleep(0.001)`, not
  `sleep(0)`, which measured worse (see "Measured"). The panel shows "Reading the slides… 40 / 120" and
  searches as soon as the index is ready (typing is never blocked). Closing Find again does not slow it back down. A failed build (the file vanished, a damaged page) is logged; Find then says "Find is
  not available for this PDF" and the talk goes on.

### 3. The Find panel (`ui/presentation/find_panel.py`, new)

- A panel laid **over** the presenter window's body (a child of `PresenterWindow`, like its toast, dimming the
  layout behind it), so the layout profile and its widgets are untouched and nothing changes on the projector.
- Top: a search field (placeholder "Find in the slides"), a **"Search notes too"** switch (a checkbox, on by
  default; shown only when the PDF has notes), the hit count ("12 slides"), a close button (x). The switch is
  remembered as a new presentation setting `find_in_notes: bool = True` in `PresentationSettings`
  (`presentation/settings.py`), saved like the layout profile is (`_stored` and `save_settings`), and also offered
  on the Presentation settings page (`settings_page.py`).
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
  cursor stays in the field (Left/Right/Home/End edit the query); **Enter** or a double-click jumps to
  the selected hit and closes the panel; a single click only selects (user, 2026-12-03); **Esc** closes the panel
  without moving.
- While the panel is open **no key reaches the presentation controls**: Space, digits, B, F, Esc and the wheel act
  on the panel, so typing "Black" never blacks out the projector. Only Ctrl+F and the panel's own keys work.
- The jump uses `session.jump_to(page)`, so **Alt+Left** returns to where the search started, and black ends as with
  any navigation. A frozen projector stays frozen, as with any navigation (user, 2026-12-03).
- The panel remembers the last query for the presentation: Ctrl+F again shows it selected with its hits, so
  "next match" is Ctrl+F, Down, Enter. (A separate F3 / "find next without the panel" is not in the first version.)

### 5. Where Find is offered

- **Two screens:** in the presenter window, as above. The audience window ignores Ctrl+F.
- **One screen:** there is no presenter window, so Find opens over the full-screen slide in the audience window
  (the only window) and everyone sees it (user, 2026-12-03: offer it anyway). Same panel, keys and jump; the panel
  is laid over the audience window there.

## Steps

1. **Measure** index building and thumbnail rendering on a large presenter PDF and a plain PDF (time per page,
   memory), and the longest single page read, i.e. the longest the GUI thread could wait while the background build
   runs during a talk.
2. **`find_index.py`** with normalising, the character-to-box mapping, the search and the grouping by frame;
   unit tests (below). No Qt.
3. **`PresentationDeck.render_thumbnail`** with its own small cache.
4. **Controller and settings:** Ctrl+F before the `F` branch in `key_press`; the background build started shortly
   after `start()`, cancelled in `end()`; `open_find()`, `jump_to_hit(hit)`; the Find button in `_toolbar`;
   `find_in_notes` in `PresentationSettings` and on the settings page.
5. **`find_panel.py`:** the overlay, field, notes switch, grid, delegate with highlights and context, keys,
   debounce, the "Reading the slides…" state, "No slide contains “…”" when nothing is found.
6. **One screen:** the same panel over the audience window (the only window there).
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
  - slide vs notes: a match only in the notes half gives a hit marked "in notes"; with `notes=False` it gives none;
    a plain PDF has no notes part.
  - boxes: the highlight boxes of a match lie inside the slide half and in 0..1.
  - empty, one-character and not-found queries.
- GUI tests (`tests/test_presentation_gui.py` style, offscreen):
  - Ctrl+F opens the panel and does **not** freeze the projector; plain F still freezes.
  - with the panel open, Space / digits / B / Esc do not change the session; Esc closes the panel and the page is
    unchanged.
  - Enter on a hit moves `session.page` (and so the audience view's page) to the hit's page; Alt+Left returns.
  - with two screens the audience window shows no panel and ignores Ctrl+F; with one screen Ctrl+F opens the panel
    over the audience window.
  - a single click selects a hit without moving; a double-click jumps.
  - a jump while the projector is frozen moves the presenter's page and leaves `frozen_page` as it was.
  - the notes switch changes the hits at once and is saved in the settings.
  - the background build starts after `start()` without blocking it, and is cancelled when the presentation ends
    during it; Find opened before it is ready sets the hurry event (the worker stops pausing between pages; Find
    opened before the start delay starts the build at once), shows the reading state, then the hits.
  - thumbnails do not evict the main render cache.

## Decisions (user, 2026-12-03)

1. **One screen** (no separate presenter view): offer Find anyway; the audience then sees the search.
2. **Notes:** searched too, hits only in the notes marked "in notes"; with a switch to turn it off (remembered).
3. **Reveal steps:** jump to the first step on which the match is visible.
4. **Frozen projector:** stays frozen; a Find jump moves only the presenter's view, like any navigation.
5. **Single click** on a thumbnail only selects it; Enter or a double-click jumps.
6. **The index** is built in the background right after the talk has started, so Find usually opens ready. If Find
   is opened before it is ready, the rest is read at full speed.

## Open questions

None left. Next: the user agrees to the plan, then step 1.
