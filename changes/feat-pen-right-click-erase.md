kind: new
reason: direct request: the right mouse button did nothing on the slide while drawing

In presenter mode the right button now erases while it is held and the pen is on (`SlideInput.press_right`), with the
eraser's size and circle; the pen stays the tool. It does nothing with the other tools. Tests in
tests/test_presentation_gui.py.

NEW: Right-click erases while you draw.
- In presenter mode, with the pen on, hold the right mouse button on the current slide to erase. Release it to draw again.
