kind: fixed
reason: the v1.2.0 release builds ended at start

packaging/slidemage.spec collects latex2mathml's data files (collect_data_files("latex2mathml")): the package reads
unimathsymbols.txt when transcript.py imports it, and the built app ended at start with FileNotFoundError, which the
release workflow's self-test caught. Test: tests/test_packaging.py. packaging/make_release.py --publish now refuses
to start while code signing is on and no self-hosted runner labelled certum is online
(make_release.signing_runner_problem): v1.2.0's Windows jobs sat queued because none had been started. Test:
tests/test_make_release.py. v1.2.0 is withdrawn (its GitHub release marked a pre-release):
packaging/withdrawn_tags.txt lists it, and presenter_changed.previous_tag (also release.yml's presenter-check, via
--previous) skips the tags listed there, so this release compares with v1.1.0 and carries the Presenter that v1.2.0
attached. Test: tests/test_presenter_paths.py.

NEW: The downloadable SlideMage starts again.
- Version 1.2.0's downloads closed right after starting; this version starts as usual.
