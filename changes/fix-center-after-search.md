kind: fixed
reason: direct request: after emptying the slide list's search box the selected slide was usually out of sight

Emptying the slide list's Find box (the "x", Escape, deleting the text) scrolls the focused slide to the middle of the list
(`SlideList._on_find_changed`, `_center_current`) and opens its section if the user had closed it. Going to another slide
with Enter or from elsewhere in the window empties the box through `_clear_find`, which leaves the slide focused until then
alone. Test: `test_emptying_the_find_box_centers_the_selected_slide`.

NEW: After a search in the slide list, the selected slide stays in view.
- Emptying the search box above the slide list scrolls the list to the selected slide and opens its section if it was closed.
