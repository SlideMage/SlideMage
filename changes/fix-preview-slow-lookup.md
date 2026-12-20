kind: fixed
reason: found while repairing the manual's screenshots: the preview stayed at "Temporary preview" for minutes under load

The Preview's 5 s poll (`preview_view.PreviewPane._poll_selection`) no longer replaces a page lookup that is still out. Under
load a lookup takes longer than 5 s, each poll dropped its answer and started another, and none ever counted. A render just
stored, another revision or another selection still replaces the lookup. Tests: `test_preview_queue.py`.

NEW: The preview shows the finished page also when the computer is busy.
- While many previews were rendering, the preview could stay at "Temporary preview" although the finished page was there.
