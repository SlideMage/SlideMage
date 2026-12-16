kind: fixed
reason: direct request: a stroke was erased at once at its ends but often not in its middle

`PresentationSession.erase_at` tested only a stroke's recorded mouse positions, not the lines painted between them,
which are far apart where the pen moved quickly (the ends, where it moves slowly, are dense). It now measures the
distance to every segment, and takes the eraser's way since its last position (`since`, kept by `SlideInput`), so a
quickly moved eraser does not jump over a line. Tests in tests/test_presentation_core.py.

NEW: The eraser catches a line wherever you touch it.
- In presenter mode, the eraser now removes a line when it touches any part of it, not just its ends or other spots you drew slowly, and no longer skips over lines when you move it quickly.
