kind: fixed
reason: direct request: in presenter mode the Laser button did not turn the laser on; its box covered the toolbar and a click landed on Eraser

The Laser button only opened the laser's color and size box; the laser itself needed Ctrl + left button, which the
button did not say. Laser is now a tool like Pen and Eraser (`TOOL_LASER` in presentation/session.py, `L` key):
while it is on, the plain left button on the current slide shows the dot; Ctrl + left button still works with any
tool. The toolbar's menus (pen, laser, eraser, profile) were placed below their button; the toolbar sits at the
bottom of the screen, so Qt pushed the menu up over the buttons. `_popup` in ui/presentation/controller.py now
opens a menu above the button when it does not fit below. Tests in tests/test_presentation_gui.py.

NEW: The Laser button turns the laser pointer on.
- In presenter mode, click Laser (or press L) and hold the left mouse button on the current slide to point. Its color and size box no longer covers the toolbar.
