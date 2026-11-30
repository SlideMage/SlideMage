kind: fixed
reason: direct request: investigate the failing popup test and fix it and the two side findings, user 2026-11-30

The AI tool create_slide no longer takes a title argument: it was required but never read, since body is the complete frame with its own title (add_slide keeps its title, which it uses). Ruff's fatal-error set passes again: unused imports and variables removed in ai/tools/slidemage.py, ui/dialogs/deck_settings.py, ui/workspace/slide_tree.py, tools/preview_bench.py and two tests; the design handbook's snippets are excluded, and F811 is off for tests/, where an imported pytest fixture is a redefinition by design.

tests/test_ui_kit_gui.py::test_clicking_outside_closes_both_popups failed because of its own setup: showing a top-level window closes an open popup in Qt 6.11 and later, so the menu was closed before the click, and the offscreen platform hands a click on another window straight to that window. The test now shows the other window first and sends the press to the flyout at a point outside both popups, as a real platform does. CI (.github/workflows/ci.yml) runs the Python tests and ruff on every pull request and push to main again, with -n auto and --timeout=180; the LaTeX jobs stay on request. pyproject's dev extra gains pytest-timeout; uv.lock is regenerated (it also lacked jsonschema, pyspellchecker and spylls).

NEW: Internal clean-up; nothing changes in how SlideMage looks or works.
- The AI assistant's create_slide tool no longer asks for a separate slide title; the drafted slide carries it.
