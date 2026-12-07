kind: fixed
reason: direct request: the manual's title slide said "SlideMage 5.27", and its contents page ran past the footer once extensions were installed

The framework (latex/SlideMage_base.tex) defines \SMAppVersion, the app version without its "v"; packaging/make_release.py sets it with VERSION_NUMBER (tests/test_make_release.py checks the script and that the file matches version.py). The manual's title slides (1jh, tnb) and the source snippet of slide 1y3 use it in place of the typed "5.27" (a \providecommand in the slide keeps an older framework from failing). Slide 1r2 (Contents) sets its text in \footnotesize when Part C has entries (\SMManualPartCSections > 0), so Parts B and C and the appendix entry fit above the footer with up to three extension chapters; 1jh and 1r2 are new versions.

NEW: The manual's title slide shows the SlideMage version you run, and its contents page fits the page when extensions are installed.
- The title slide of the manual says which SlideMage version it belongs to, instead of an outdated number.
- The contents page of the manual no longer runs past the footer when you have plugins, themes or citation formats installed.
