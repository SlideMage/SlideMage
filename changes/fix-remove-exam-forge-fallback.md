kind: fixed
reason: direct request: remove core's TODO(C1) Exam Forge fallback now that Exam Forge 0.14.0, which registers its own slide reference check, is released

slide_similarity._refuse_lost_links no longer searches the bank folders that an Exam Forge without add_slide_reference_check remembers in its settings (`_legacy_exam_forge_folders` and the TODO(C1) branch are gone, with their test). A loaded Exam Forge answers through its registered check; the search of the project's plugin data stays.

NEW: Replacing a duplicate slide asks Exam Forge, not its remembered folders, whether a question still uses the slide.
- Exam Forge 0.14.0 or newer answers for its question banks when a duplicate slide is replaced by its original.
