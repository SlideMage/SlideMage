kind: fixed
reason: direct request: after the TikZ drawing plugin's 0.8.1 update, which fixed its pictures' credit, its manual slides 3hd and 3he still failed to render

An extension's image descriptions were replaced on its update only when the image file itself changed, so an update that changed only a description (TikZ drawing 0.8.1: a credit without the underscore that stopped the render) left the project's old one. bundled_copies._merge_image_descriptions now also replaces an unreviewed description of an extension's image (the images under media/extensions/<owner>/, read-only in the project) when the shipped one differs in role, texts or source (_described_differently); a reviewed one stays, and a changed citation goes to review as before. Test in tests/test_image_source.py.

NEW: Plugin updates now bring corrected picture credits along.
- A plugin or theme update that corrects the description or credit of one of its manual pictures now brings the correction into your project.
