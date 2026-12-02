kind: new
reason: direct request: the AutoSave switch should show by its color whether AutoSave is on

The selected segment of the AutoSave switch (`ui/workspace/autosave_switch.py`) looks like the Cloud segment of the AI switch: a solid fill with `on_solid` text and an icon, `ok_solid` (a new core token, in the design handbook too) for On and `warning_solid` for Off, in a frame with the matching tint and border, through two new tones of `SegmentedControl` in `ui/kit/kit_qss.py`. Other switches look as before. Test: test_menu_bar_gui.py (the fill of the selected segment).

NEW: The AutoSave switch shows its state in color.
- The AutoSave switch is green when AutoSave is on and amber when it is off.
