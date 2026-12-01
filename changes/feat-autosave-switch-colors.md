kind: new
reason: direct request: the AutoSave switch should show by its color whether AutoSave is on

The selected segment of the AutoSave switch (`ui/workspace/autosave_switch.py`) is filled with the theme's `ok` color for On and its `warning` color for Off, with `on_inverse` text, through two new tones of `SegmentedControl` in `ui/kit/kit_qss.py`. Other switches look as before. Test: test_menu_bar_gui.py (the fill of the selected segment).

NEW: The AutoSave switch shows its state in color.
- The AutoSave switch is green when AutoSave is on and orange when it is off.
