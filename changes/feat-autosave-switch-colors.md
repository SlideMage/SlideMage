kind: new
reason: direct request: the AutoSave switch should show by its color whether AutoSave is on

The selected segment of the AutoSave switch (`ui/workspace/autosave_switch.py`) has the status tints of the design handbook, `ok_bg` with `ok_fg` text for On and `warning_bg` with `warning_fg` text for Off, through two new tones of `SegmentedControl` in `ui/kit/kit_qss.py`. Other switches look as before. Test: test_menu_bar_gui.py (the fill of the selected segment).

NEW: The AutoSave switch shows its state in color.
- The AutoSave switch is green when AutoSave is on and amber when it is off.
