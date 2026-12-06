kind: fixed
reason: direct request, handover task plugin-requirements, user 2026-12-06: a compile check in the theme and citation repositories' CI on a minimal TeX, so a TeX package a package uses but does not declare in needs_tex fails there

New `package_selftest.py`: `slidemage --self-test --compile --package <folder>` (also `python -m
slidemage.package_selftest <folder>`) checks a theme or citation format folder as an install does (in a git checkout
only the files git keeps, so a local dist/ is left out; a requires_slidemage above this version is a note and the
check runs as that version), installs it into a temporary configuration folder, renders it through
`manual_renders.render` (theme: every color mode; citation format: the sample deck with biber), and, with manual
slides, copies them into a fresh project through `extension_sync.plan` / `bundled_copies.apply_update` and compiles a
deck of the manual's preamble and Part C alone. A missing TeX file is reported with the advice to declare it in
needs_tex. `--tlmgr-packages <folder>` prints the TeX Live names of SlideMage's own list plus the package's needs.
`compile_selftest.compile_deck` is the compile step of the existing self-test, factored out for this. New reusable
workflow `.github/workflows/package-compile.yml` (TeX Live scheme-basic plus exactly those names, through
setup-texlive-action), which the package repositories call. Tests in tests/test_package_selftest.py.

NEW: Theme and citation format authors can check that their package compiles.
- `slidemage --self-test --compile --package <folder>` compiles a theme or citation format package and its manual slides, and names any TeX package it uses without declaring it.
