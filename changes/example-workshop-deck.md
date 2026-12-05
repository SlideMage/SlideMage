kind: fixed
reason: direct request: a new user's first start opened a deck named "slidemage-manual-copy"

The example project's second deck, example/decks/slidemage-manual-copy.tex, is now example/decks/slidemage-workshop.tex.
It is not a copy of the manual: it is tagged `course`, has the example's German slides and the Linux and macOS
"Installing LaTeX" slides, and shares the rest with the manual. Its header comment and footer text say so, the
"Included in decks" headers of the example's slides name it, and the tests and tools that named it
(test_background_renders.py, test_deck_in_several_groups.py, test_latex_export_gui.py, test_manual_fits_templates.py,
framework_regression_repo.json, make_screenshots.py, streamlining_fixtures.py and its manifest key) use the new name.
The name sorts after "slidemage-manual", so the manual is still the deck that opens first. Projects that already hold
a copy of the example keep their deck file as it is. example/.scripts/add_deck_headers.py, which failed because
regenerate_headers() now needs a project context, passes it.

NEW: The example project's second deck is called "slidemage-workshop" instead of "slidemage-manual-copy".
- A new example project no longer shows a deck that looks like a copy by mistake.
