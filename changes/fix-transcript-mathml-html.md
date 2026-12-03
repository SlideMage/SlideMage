kind: fixed
reason: handover task sm-textbox-followups item 2: a screen reader read the HTML transcript's maths as dollar signs and backslashes

The HTML transcript (transcript.py) wrote each formula's LaTeX as it stands, delimiters included, so a screen reader read
`$...$`, `$$...$$`, `\(...\)` and `\[...\]` character by character. Each maths span is now converted to MathML with
latex2mathml (MIT, a new dependency in pyproject.toml, uv.lock and THIRD_PARTY_NOTICES.md); display maths becomes a
block. Dollars inside code spans and currency amounts ("costs $5 and $10") stay as written, and a formula the converter
rejects keeps its LaTeX text without the delimiters. The Markdown transcript keeps its plain-text reading. Tests:
test_transcript_maths.py.

NEW:
- Formulas in the HTML transcript are written as MathML, so screen readers read them as maths instead of as LaTeX code.
