kind: new
reason: direct request: a find function in SlideMage Presenter, docs/plans/presenter-find.md

Find (Ctrl+F, and a Find button in the presenter toolbar) in Present mode and SlideMage Presenter. The PDF's text is
indexed in a worker thread from a PyMuPDF document of its own (`presentation/find_index.py`), two seconds after the
talk starts, pausing 1 ms after each page so the GUI thread waits at most a few milliseconds; opening Find earlier
starts it at once at full speed. Search is case-, accent- and ligature-insensitive, joins words hyphenated at a line
end, and groups the reveal steps of a slide (the frame map) into one hit that jumps to the first step showing the
match. The panel (`ui/presentation/find_panel.py`) lies over the presenter window (with one screen, over the only
window), shows the hits as thumbnails from a cache of their own (`PresentationDeck.render_thumbnail`), 374 px wide,
with the matches highlighted, grouped under the sections of the PDF's outline (its top level, beamer's sections),
each labelled "Slide n · title" (the slide's first text line), "in notes" at the right of that line for a hit found
only in the notes, and two lines of context; while it is open no key or wheel turn reaches the presentation. A jump
uses `PresentationSession.jump_to` (Alt+Left returns; a frozen projector stays frozen). Ctrl+F no longer freezes the
projector (the F key ignored Ctrl). New setting `find_in_notes` (default on), also on the Presentation settings page.
Tests: tests/test_presentation_find.py, tests/test_presentation_find_gui.py.

NEW: Find text in a presentation.
- Press Ctrl+F (or click Find) while presenting to search the whole PDF. The matching slides show as thumbnails with the text highlighted, grouped by section, with each slide's number and title, on your screen only.
- Choose a slide with the arrow keys and press Enter (or double-click it) to show it, on the projector too; Alt+Left goes back.
- Case and accents do not matter; the notes are searched too, unless you switch that off in the panel or the presentation settings.
