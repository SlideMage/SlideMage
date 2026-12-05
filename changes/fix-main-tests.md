kind: fixed
reason: direct request: six tests failed on main and in every PR's CI

theme_export.manifest_text writes the release a beta belongs to as requires_slidemage (">=1.2.2" on v1.2.2-beta.1,
through version.base_version): a requirement has no beta form, so exporting a theme on a beta failed with
"requires_slidemage must look like ...". The requirement still admits the beta. Test:
tests/test_theme_export.py::test_a_beta_requires_its_release.

NEW:
- Exporting a theme works on a beta version of SlideMage too; before, it stopped with an error about requires_slidemage.
