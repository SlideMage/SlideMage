# Image descriptions and Library as tabs

Requested by the user on 2026-11-30: the Image descriptions page had to be left with a back arrow at its top left; it
should be a regular tab like the others, and the Library, which worked the same way, with it.

## Before

The window's centre was a stack of three pages: the centre column (tab strip, then the slide views), the Images page
and the Library. Opening Images or the Library swapped the whole centre column for the page and hid the slide list and
the side panels; the page's back arrow (Images), its x or Esc (Library), the top bar's "Close images" or the same command
again swapped back. The tab strip was not visible on those pages.

## After

1. **A third kind of tab, `page`** (`centre_tabs.py`): `CentreTab(PAGE, page="images" | "library")`, no deck (no stripe,
   context None), always closable, at the end of the strip (with the other tabs of no deck). There is at most one tab
   per page. Close others / Close all to the right include page tabs; Duplicate and Show in Explorer are off for them.
2. **The pages live in the centre column's own stack** (`centre.py`, `add_page`), beside the Split view and Details, so
   the tab strip stays above them. Each page's left panel (the Image descriptions list, the Library's rail) is not in
   the centre: it takes the slide list's place in the window's left column (point 7). Showing a page tab shows its page and nothing else changes: the deck on show, its
   focused slide, the mode and the other tabs stay as they were, and the slide views are not refreshed while the page
   is shown. `page_changed(key)` tells the window ("" when a slide or file tab is shown again).
3. **The window** reacts to `page_changed` as it reacted to swapping pages: the left column shows the page's panel and
   the side panels hide while a page tab is shown (the user's column preferences are unchanged); leaving the Images tab
   saves its pending edits and refreshes the side panels (they share the descriptions store); the pages load on first
   show; with no decks the Library tab is still reachable.
4. **Opening and closing**: the command palette's "Image descriptions" and "Library", the top bar's Library button and
   the slide list's "Images" entry open the tab, or show it when it is open; on the tab shown they close it (as the
   commands toggled before). The tab's x, the middle button and Ctrl+W close it; Esc on the Library tab still closes it.
   The Images page's back arrow, the Library's own x and the top bar's "Close images" are gone.
5. **Leaving a page for the slides**: clicking a mode (Preview, Split, Source, Details) while a page tab is shown shows
   the deck's working tab in that mode; opening a slide or file, the chat and the AI hand-over do the same.
6. **Not remembered**: page tabs are not saved with the project's tabs (`save_tabs`); a project opens with its slide and
   file tabs as before. Older SlideMage versions therefore read the saved tabs unchanged.
7. **The page's panel in the left column** (user, 2026-11-30, after trying it): with the slide list hidden for a page,
   the centre grew to the left and the tabs jumped. A label reserving the room ("Open tabs:") looked wrong, so instead
   the window's left column is a small stack (`WorkspaceWindow.left_column`) of the slide list, the Images page's
   `nav` and the Library's `rail`; a page tab shows its own panel there, flat like the slide list and as wide as the
   column (the user's remembered width, 220 px at the least). The tabs then stay where they are, or move only when the
   user hides the left column, which applies to the pages' panels as to the slide list. The pages' other parts sit
   flat on the centre's card, like the slide views.
