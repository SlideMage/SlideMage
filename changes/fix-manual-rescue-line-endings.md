kind: fixed
reason: direct request: opening a project with 1.3.1 copied 52 untouched manual slides to slides of the user's own

bundled_copies compared a project's manual files with their recorded baseline by the hash of the raw bytes (a
slide's file also with the bundled "Included in decks" line in place of its own). In a real project the copies had
CRLF endings and SlideMage's own header blocks, while the baseline's header named the old slidemage-manual-copy
deck; the bundle now names slidemage-workshop. So none of them matched, all 52 counted as changed by the user, and
rescue_changed_manual copied each one. New baselines are hashed without line endings and without the header block
(prefix `v2:`); a baseline recorded before keeps working: it is tried against the file with either line ending and
with the header blocks the bundled slides had (all 52 slides of that project match). The notice that lists rescued
slides now gives their number and keeps the list in its scrolling details. Tests in tests/test_bundled_copies.py.

NEW: Manual updates no longer take untouched slides for your edits.
- A manual slide that only differs in line endings or in its "Included in decks" line is updated, not copied to a slide of your own.
- When manual slides you changed are copied, the notice says how many; Show Details lists them.
