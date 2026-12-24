kind: fixed
reason: direct request: the status text should speak of a theme, not of a template

The status text and the deck's row in the Background previews window read "Theme <key> not found" and "theme not
found" (`ui/workspace/background_previews.py`), the word the settings and the longer explanation already use. README;
`tests/test_background_previews_gui.py`.

NEW: A missing theme is now called a theme.
- The message reads "Theme … not found" instead of "Template … not found".
