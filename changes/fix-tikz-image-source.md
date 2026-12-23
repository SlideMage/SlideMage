kind: fixed
reason: direct request: a source moved into the source field of a TikZ illustration did not appear on the slide

The tikzillustration environment (latex/SlideMage_base.tex) looked up only the role of its drawing
(slidemage_alt.mark); the \includegraphics wrapper also calls slidemage_alt.recordSource, which feeds
\SMEmitImageSourceFootnote. A drawing's source was therefore stored in media/alt-text.json and alt-text.csv but never
printed. The environment now records it too, whatever the role.

Stored previews: a render's manifest holds the alt-text rows of the picture files the render read, and a drawing has a
row (tikz:ID) but no file, so a changed source or role left its preview current. render_key.build_manifest now adds one
entry per drawing (KIND_DRAWING), taken from the slide's text as rendered. Tests in test_revealed_footnotes.py (new
slide ZG5 in the geometry deck) and test_render_key.py; README, "Describing tikz illustrations".

NEW: The source of a TikZ illustration now appears on its slide.
- A source entered for a TikZ illustration is printed in the slide's "Image source(s):" footnote, as for image files. Slides whose drawing already has a source gain this line the next time they are compiled.
- Changing the source or the role of a TikZ illustration now refreshes the slide's preview.
