kind: fixed
reason: direct report: Settings → Extensions was cut off at the right again in SlideMage 1.1.0 on Windows

The earlier fix (ModalSheet.fit_to_screen widens the sheet to the widest tab's minimum width) cannot help once the
rows are wider than the screen allows, which a GitHub theme's row (since "Revert to online version" with six
controls) is on a scaled laptop screen; the tabs never scroll sideways, so the rest was cut off, headings included.
The title lines of the Extensions rows and the section headings now use ui/kit/flow.TitleFlowLayout: the buttons
stay at the right of the title when they fit and otherwise wrap onto the lines below. The project theme's path and a
theme's source folder may break after each slash, backslash, _ and . (kit/widgets.breakable, formerly the chat
bubble's BREAK_AFTER): a Windows path without spaces was one word that widened the whole tab. Test in
test_settings_extensions_width_gui.py.

NEW: Settings → Extensions is no longer cut off at the right.
- Where a theme's or plugin's buttons do not fit beside its name, they now continue on the lines below.
- Long folder paths wrap instead of widening the page.
