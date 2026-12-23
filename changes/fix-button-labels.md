kind: fixed
reason: direct request: rename the compile and render buttons to "Compile deck · Instructor" and "Render slide · Instructor · EN"

The top bar's compile button and its tooltip read "Compile deck · <view>" (was "Compile deck PDF · <view>",
`ui/workspace/topbar.py`), the Preview's render button "Render slide · <view> · <language>" (was "Render this slide",
`ui/workspace/preview_view.py`). The menu entries under "Compile PDF" keep their names. Tests, README, docs and eight manual
slides (1az, 1b6, 1gu, 1kg, 1n6, 1tb, 1ub, 1vd) name the buttons as they read now.

The manual also covers the other changes of this release: *Search anywhere*, *Include archived slides* and *Search deck*
(1fg, 1cx, 1ti, 1ub), holding the mouse button on the preview to zoom (1gu), a diagram's source line (1pn). Six
screenshots are new, with their descriptions; the palette's crop in `tools/manual/make_screenshots.py` fits the new checkbox.

NEW: Shorter names on the compile and render buttons.
- The top bar's button now reads "Compile deck · Instructor", the Preview's "Render slide · Instructor · EN".
- The manual describes the wider search, zooming in the Preview and the source line of diagrams, with new screenshots.
