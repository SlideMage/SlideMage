kind: new
reason: direct request: "Develop a way in which plugins can add slides to the manual deck ... When a user installs a plugin, these slides should be added to the manual ... and when they uninstall, the slides should be removed again", one slide per citation style and showcase slides for themes; "Can we make all manual slides non-editable?"; "If the user cannot touch the manual, they should be updated without notice"; plan docs/plans/extension-manual-slides.md

Package side (manual_slides.py): plugin.toml, theme.toml and citation.toml take `manual_block` (a two-character id
block: a digit 3-9 and a letter, slide_ids.EXTENSION_FIRST_DIGITS, extension_id_reason, block_reason) and
`manual_slides` (deck order); a package's manual/ folder holds slides/, snippets/ and media/, checked by the
installer and the packing tools. tools/make_theme_package.py and make_citation_package.py refuse a release without
manual slides (the in-app theme export does not) and take `--scaffold-manual BLOCK` (manual_slides.scaffold: one
plugin slide, three theme slides, two citation slides).

Project side (extension_sync.py): one part `ext:<kind>:<key>` per installed extension in
.slidemage/bundled_copies.json, planned and applied by bundled_copies (Part got per-file `sources`; backups under
`ext-<kind>-<key>`); slide ids added to and removed from slide_ids.csv; image descriptions merged; the manual deck's
Part C written between `% >>> SlideMage extensions` markers (and `\SMManualPartCSections` in the preamble), left out
of the deck's hash, markers inserted into older decks. Runs at project start (maintenance.check_bundled_copies) and
after every change in Settings > Extensions (window.extensions_changed). New dividers 1cq, 1ii, 1me; the contents
slide 1r2 shows "Part C: Your extensions".

Read-only manual (slide_protection.manual_reason): every file SlideMage copied in as the manual or an extension's
slides, and the deck tagged manual, refuse edits in the Source view, the slide list (Duplicate makes an own copy),
plugin edits, the AI tools, rename and delete; off in a SlideMage checkout's example/ and with
SLIDEMAGE_EDIT_MANUAL=1. Plugin API addition: HookContext.read_only_reason (since 1.3). Manual and framework updates
are applied without asking (bundled_copies.silent_parts, rescue_changed_manual copies a manual slide changed outside
SlideMage to a slide of the user's own first); only a framework adopted without a baseline is still asked about.
Help > Add the SlideMage manual replaces the start-up offer.

Samples (manual_renders.py): \SMThemeFrames, \SMThemeColors, \SMSwatch and \SMCitationSample in SlideMage_base.tex
show pictures rendered once per computer into config_dir()/manual-renders/ (the theme sample deck per color mode, the
theme's colors, the new assets/citation_sample deck with an invented .bib) and copied into media/extensions/; a grey
box until then, the reason after a failure, Try again on the row. render_evidence.PROBES covers media/extensions/*.
Docs: PLUGIN_GUIDE "Manual slides", THEME_PACKAGE and CITATION_PACKAGE. Tests: test_extension_sync.py,
test_manual_renders.py, test_manual_slides.py, test_manual_read_only.py, test_bundled_copies.py.

NEW: Plugins, themes and citation formats explain themselves in the SlideMage manual.
- Installing a plugin, theme or citation format that brings manual slides adds them to your manual, in a new part "Your extensions"; an update brings its new slides and removing it takes them away.
- A theme's slides show its frames and colors, and a citation format's slides show what you type and what the citations and the reference list look like; SlideMage prepares these pictures in the background.
- The manual can no longer be changed by accident: its slides are read-only, and "Duplicate slide" gives you your own copy to change.
- Manual updates no longer ask: they arrive by themselves. To add the manual to a project, use Help > Add the SlideMage manual.
