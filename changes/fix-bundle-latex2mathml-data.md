kind: fixed
reason: the v1.2.0 release builds ended at start

packaging/slidemage.spec collects latex2mathml's data files (collect_data_files("latex2mathml")): the package reads
unimathsymbols.txt when transcript.py imports it, and the built app ended at start with FileNotFoundError, which the
release workflow's self-test caught. Test: tests/test_packaging.py.

NEW: The downloadable SlideMage starts again.
- Version 1.2.0's downloads closed right after starting; this version starts as usual.
