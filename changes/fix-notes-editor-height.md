kind: fixed
reason: direct request: the speaker notes box was a fixed 76 px, also when the panels' card had room, and did not grow when the divider above the assistant was dragged down

A side panel can set `fills`: the host then gives it the card's spare height instead of the stretch under the panels.
Speaker notes does, and its note boxes share that height (76 px at least; the panel scrolls when the card is shorter).

NEW: The speaker notes boxes use the whole panel.
- The note boxes fill the Speaker notes panel instead of staying small.
- Dragging the divider above the assistant down makes them taller.
