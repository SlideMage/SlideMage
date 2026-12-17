kind: fixed
reason: direct request: a citation in the text showed an initial, as in "S. Ross"

The house citation format loads biblatex with uniquename=false instead of uniquename=init (latex/SlideMage_citation_default.tex, mirrored in bibliography_house.FULL_TEXT). With init, biblatex added initials to a citation in the text wherever the deck cited two authors with one surname, also when they were one person written two ways in the .bib file. Works with the same surnames and year are still told apart by a/b after the year, and \fullcite and the bibliography keep every author's initials. Checked by tests/test_bibliography_template.py.

NEW: Citations in the text show surnames only.
- A citation no longer gains an author's initial because the deck also cites someone else with that surname: "Chen, Roll, Ross (1986)", not "Chen, Roll, S. Ross (1986)". The full references keep the initials.
