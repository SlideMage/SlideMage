kind: fixed
reason: direct request: compiling the manual said that slide 1tb has unsaved changes, though the manual's slides cannot be edited

The 41 manual slides of example/slides that still had a "+" after their version (changed since the last version, left by earlier edits of the manual) are versions now: each has a new frozen file (v1-0-1 and up) with the content of its current file. slide_versioning._live_slides, which changed_slides, saved_versions and saved_version_lines use, leaves out slides slide_protection.manual_reason refuses (the manual's and an extension's), so a deck compile neither asks about them nor typesets them from an older version; in the manual's own source project they still count. Test in tests/test_deck_versions.py.

NEW: Compiling the SlideMage manual no longer asks about changes to its slides.
- The manual's slides no longer carry a leftover "changed since the last version" mark, and a deck compile does not ask about, or typeset from an older version of, slides you cannot edit (the manual's and extensions').
