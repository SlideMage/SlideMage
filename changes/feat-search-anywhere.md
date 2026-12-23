kind: fixed
reason: direct request: archived slides in the search behind a checkbox, a "Search anywhere" box on the menu bar, a clearer label for the deck list's search box

The command palette (`ui/workspace/palette.py`) has "Include archived slides", off at the start: the slides that are only
in `slides/archive/` (`slide_search.archived_slides`) join "Go to slide" and the text search, and open read-only.
`ui/workspace/menu_search.py` puts "Search anywhere" at the right end of the menu bar (on macOS in the top bar); it opens
the palette. The slide list's search box reads "Search deck (slide ID or title)". README and tests follow.

NEW: The search finds archived slides too, and has its own box at the top right.
- Tick "Include archived slides" in the Ctrl+K search to find slides you have archived; they open read-only.
- "Search anywhere" at the right of the menu bar opens the search.
- The search box above the slide list now says that it searches the deck.
