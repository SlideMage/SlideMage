kind: fixed
reason: direct request: v1.0.0 crashed on Linux when the AI assistant was switched to Claude Code

A Python event filter on the QApplication can crash in Shiboken (`findDerivedType`, a `__dynamic_cast` on an object without type information) when it wraps one of Qt WebEngine's private focus objects: a segmentation fault when the first terminal takes the focus. `background_previews` avoids this on Linux already; `ui/polling.py` (`_Monitor`) brought it back. The monitor now filters the events of top-level windows only: the main window hands itself over (`watch`), and every look at the windows adds the others. `centre.py`'s watch for the end of a Ctrl+Tab series, a filter on the application while the series ran, is now on the main window's native window, which gets the keys before the widget with the focus. Tests: test_polling.py (a terminal takes the focus while the windows are watched, in a process of its own; minimizing with and without a dialog) and test_centre_gui.py (releasing Ctrl ends the series).

NEW: SlideMage no longer crashes on Linux when the Claude Code terminal opens.
- Switching the AI assistant to Claude Code on Linux no longer closes SlideMage.
