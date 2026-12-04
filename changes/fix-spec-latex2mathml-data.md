kind: fixed
reason: a release-workflow test run failed its self-test: FileNotFoundError for latex2mathml/unimathsymbols.txt

latex2mathml (new with the MathML transcripts) reads its symbol table unimathsymbols.txt at import, and
packaging/slidemage.spec did not bundle that data file, so the frozen builds' self-test failed on Linux and Windows.
The spec now adds collect_data_files("latex2mathml"). Checked in a release.yml workflow_dispatch run on the fork:
folder and single-file self-tests pass on Linux and Windows.

NEW:
- The release builds start again: a missing data file of the maths converter made them fail their self-test.
