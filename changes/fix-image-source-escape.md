kind: fixed
reason: direct request: the TikZ drawing plugin's manual slides 3hd and 3he failed to render

An image's source (media/alt-text.json) goes into the frame's "Image source(s):" line as LaTeX, through the compile CSV that SlideMage_alt.lua reads. A source with a bare underscore (the TikZ drawing plugin's credit named tools/manual_images.py) stopped the slide with "Missing $ inserted" at \end{standardframe}. alt_images.tex_safe_source escapes bare _, #, & and % when the CSV is written; escaped characters, math ($x_1$), citation and reference keys (\fullcite{key_2024}, \ref, \label) and the URL of \href/\url stay as they are (in a URL only # and % are escaped). The store keeps the typed text. Tests in tests/test_image_source.py.

NEW: Image sources with special characters render.
- An image source with an underscore, #, & or % (a file name, "R&D", "50%") no longer stops the slide from rendering.
