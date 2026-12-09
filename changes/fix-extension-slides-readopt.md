kind: fixed
reason: direct request: the plugin manual slides were missing from the manual after updating to 1.3.1

In a real project every extension entry of `.slidemage/bundled_copies.json` had lost its slides (files and deck
lines) while the slide files stayed in `slides/`. extension_sync._taken_ids then counted them as slides of the user's
own with the extension's ids, so the extensions were left out of Part C of the manual deck for good (the run that
lost them could not be found in the logs; 1.3.0 and 1.3.1 both plan the intact state correctly). A slide file named
exactly as one of the extension's own is now the extension's even when its entry does not list it, so such a
project repairs itself at the next start; one that differs from the package (an older version) is replaced, with a
backup, instead of being copied to a slide of the user's own (rescue_changed_manual). Tests in
tests/test_extension_sync.py.

NEW: The manual gets its plugin and theme slides back.
- When the manual had lost the slides of your plugins and themes, SlideMage puts them back at the next start.
