kind: fixed
reason: issue #108: long-term projects run out of slide ids

`slide_ids.py`: the length of new regular ids belongs to the project (`slide_id_length` in project.json, 3 by default, 3 to
6 in Settings → Project). Existing ids never change; ids of several lengths live side by side. `effective_length` adds
one character once 90% of a length's ids are used, worked out from the ids each time, so every computer agrees and an
import that crosses the limit goes on with longer ids. `draw_slide_id` therefore always ends; it looped forever when no
id was free. It now takes the project's length; manual and demo ids have `draw_reserved_id`, which says so when none is
free, and stay at 3 characters, as extensions' ids do. Longer ids must not contain a word of `BANNED_PARTS`.
`ui/dialogs/slide_id_length.py` holds the setting and the one-time sheets (warning at 80%, notice of the switch);
`maintenance.SlideIdCheck` looks when slide_ids.csv changed. The footer, compile progress, id rename and AI tool patterns
read longer ids; older SlideMage versions do not, so the setting and both sheets say that everyone needs this version.
Tests: `test_slide_id_length.py`, `test_slide_id_length_gui.py`, `test_partial_compile.py`.

NEW: Projects with very many slides no longer run out of slide ids.
- New slides can get longer ids: Settings → Project → Length of new slide ids, 3 characters by default. Existing slides keep their ids.
- SlideMage warns once when 80% of the ids of the current length are used, and gives new slides one more character by itself at 90%.
- Everyone who opens a project with longer ids needs this version of SlideMage or a newer one.
- Adding a slide no longer hangs when every id is used.
