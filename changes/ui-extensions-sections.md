kind: fixed
reason: direct request: separate the Extensions page's sections more clearly, and scrolling through Settings must not change a dropdown by accident

Settings > Extensions: the three sections (Themes, Citation formats, Plugins) get larger headings (`major` property
on `SHEET_SECTION`), a rule between them (`kit.widgets.section_rule`, `SECTION_RULE` in `kit_qss`) and more space;
their parts ("In this project's folder", "Available", "Installed") are small field-label subheadings
(`settings_plugins._section_break`, `_subheading`).

Settings sheet: `kit.widgets.ignore_unfocused_wheel(window)` turns wheel focus off for every dropdown and number
field in the window (also those built later, on their Polish event) and passes a wheel turn over one without focus
on to its parents, so the page scrolls; after a click into the field the wheel changes it as before.
`SettingsSheet` calls it at the end of `__init__`. Tests: `tests/test_unfocused_wheel.py`.

NEW: Settings are easier to scroll through.
- Settings > Extensions shows Themes, Citation formats and Plugins as clearly separate sections.
- Scrolling through Settings no longer changes a dropdown or number field that passes under the pointer; click into it first to change it with the wheel.
