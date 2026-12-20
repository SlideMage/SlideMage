kind: fixed
reason: found while repairing tools/manual/make_screenshots.py, which hung with the background previews switched off

`BackgroundRenderer.tick` (`background_renders.py`) returned early while `bg_previews_enabled` is off and left `_replan`
set, so the wait in `_plan_loop` came back at once every time: the planner looped without a pause and called `on_change`
thousands of times a second. The step now clears the request and counts the plan as never made, so the first step after
switching on makes it; `settings_changed` still wakes the planner at once. Tests: `test_background_renders.py`.

NEW: SlideMage stays responsive with background previews switched off.
- Switching background previews off no longer keeps the processor busy or makes the window sluggish.
