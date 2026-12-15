kind: fixed
reason: direct request: SlideMage crashed when the puzzle in the Claude plugin was clicked to open its settings

Settings installed `kit.widgets._UnfocusedWheelGuard` (wheel changes a field only after a click) as an
application-wide event filter. While the sheet was open, every event of every object went through that Python
filter; on a window focus change Qt Quick sent a focus event to a web view's own internal object (the Claude
terminal, the preview), and PySide crashed in `__dynamic_cast` wrapping it (gdb trace on the 1.3.1 build, Linux,
Wayland). The guard now filters only the sheet and the widgets in it, and watches widgets added later through
ChildPolished. Tests in tests/test_unfocused_wheel.py.

NEW: Opening Settings no longer crashes the app.
- SlideMage no longer crashes when you open Settings, for example with the puzzle button in the Claude panel.
