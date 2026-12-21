kind: fixed
reason: direct request: going back to an earlier slide version always made a new minor version, whatever was reverted

TODO(user): the kind above is only a placeholder that passes the check; decide fixed / new / breaking, then delete this line.

`slide_versioning.restore` raised the highest existing version by a minor in every case. It now compares the highest
existing version (the "+" content just archived counts) with the chosen one through `restore_level()`: a different major
number gives a major bump, else a different minor number a minor bump, else a patch bump. Missing intermediate files do not
matter, and the new number is still raised from the highest one, so it is free. Both ways back to a saved version use it
(Slide versions > Make current and the Versions window's "Go back to this"); Revert and going back to an autosaved state
make no new version and are unchanged. Tests: `test_restore_version.py`, `test_slide_versions_gui.py`.

NEW: Going back to an earlier version of a slide gives the new version a number that fits how far back you went.
- Going back within the same minor number makes a patch version (1.2.3 back to 1.2.1 gives 1.2.4).
- Going back across minor or major numbers makes a minor or major version (1.2.3 back to 1.1.0 gives 1.3.0; 2.0.1 back to 1.4.0 gives 3.0.0).
