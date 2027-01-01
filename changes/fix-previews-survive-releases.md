kind: fixed
reason: direct request: every update of SlideMage made all previews render again

The release script writes the version into `\SMAppVersion` in latex/SlideMage_base.tex, a file every render reads and
`render_key.Resolver.manifest_current` compares by content. The manifest now hashes that file with a fixed version in that
line (the one of v1.5.0-beta.2, so renders made with it stay current), unless the slide or a project file it reads names
`\SMAppVersion`; a deck preamble that names it puts the version in the key. Tests: test_render_key.py.

NEW: Updating SlideMage no longer renders every preview again when only the version number changed.
- After an update that does not change how slides look, your previews stay up to date. Only slides that print SlideMage's version, like the manual's title slide, are rendered again.
