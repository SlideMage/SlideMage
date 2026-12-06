# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The shared store must preserve the previous package when publishing a checked update fails."""
import os
from pathlib import Path
import zipfile

import pytest

from slidemage import citations, packages, themes


FIXTURES = Path(__file__).parent / "fixtures"


def fail_replace(monkeypatch, call):
    replace = os.replace
    calls = []

    def replace_or_fail(source, target):
        calls.append((source, target))
        if len(calls) == call:
            raise OSError("swap failed")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", replace_or_fail)
    return calls


@pytest.mark.parametrize("module, fixture, failed_call", [
    (themes, "theme_package/sample-theme", 2),
    (citations, "citation_package/sample-format", 1),
])
def test_failed_package_update_keeps_the_installed_files_and_cleans_staging(
        module, fixture, failed_call, tmp_path, monkeypatch):
    kind = module.KIND
    source = FIXTURES / fixture
    archive = tmp_path / ("package" + kind.suffix)

    def pack(version):
        with zipfile.ZipFile(archive, "w") as zf:
            for path in source.rglob("*"):
                if path.is_file():
                    data = path.read_bytes()
                    if path.name == kind.manifest_name:
                        data = data.replace(b'"1.0.0"', f'"{version}"'.encode())
                    zf.writestr(path.relative_to(source).as_posix(), data)

    pack("1.0.0")
    manifest = module.install_file(archive)
    final = kind.folder() / manifest.id
    before = {p.relative_to(final): p.read_bytes() for p in final.rglob("*") if p.is_file()}
    pack("1.1.0")
    calls = fail_replace(monkeypatch, failed_call)

    with pytest.raises(kind.error) as caught:
        module.install_file(archive)

    assert str(caught.value) == f"The {kind.name} could not be put in place (is a compile using it?): swap failed"
    if failed_call == 2:
        move_old, publish, restore = calls
        assert move_old[0] == final and restore == (move_old[1], final)
        assert publish[1] == final
    else:
        assert len(calls) == 1 and calls[0][0] == final
    assert {p.relative_to(final): p.read_bytes() for p in final.rglob("*") if p.is_file()} == before
    assert module.read_manifest(final).version == "1.0.0"
    assert sorted(p.name for p in kind.folder().iterdir()) == [manifest.id]
    installed = module.installed()[0]
    assert isinstance(installed, packages.InstalledPackage) and installed.manifest == manifest


def test_github_sources_with_the_same_key_stay_separate_between_kinds():
    from slidemage import citation_sources, theme_sources

    key = "shared-key"
    for module, sources, fixture, repository in [
        (themes, theme_sources, "theme_package/sample-theme", "owner/theme"),
        (citations, citation_sources, "citation_package/sample-format", "owner/citation"),
    ]:
        kind = module.KIND
        folder = kind.folder() / key
        folder.mkdir(parents=True)
        text = (FIXTURES / fixture / kind.manifest_name).read_text(encoding="utf-8")
        manifest = module.parse_manifest(text)
        (folder / kind.manifest_name).write_text(text.replace(f'id = "{manifest.id}"', f'id = "{key}"'),
                                                encoding="utf-8")
        assert sources.read_source(key) is None
        sources.write_source(key, sources.Source(repository, "1.0.0", 1, "installed"))
        assert sources.source_path(key) == folder / "source.json"

    theme_sources.record_check(key, "no access")
    citation_sources.skip_version(key, "2.0.0")
    theme = theme_sources.read_source(key)
    citation = citation_sources.read_source(key)
    assert (theme.repository, theme.check_error, theme.skipped_version) == ("owner/theme", "no access", "")
    assert (citation.repository, citation.check_error, citation.skipped_version) == ("owner/citation", "", "2.0.0")
    assert theme.checked_at and not citation.checked_at
    assert theme_sources.github_themes()[0][0].manifest.id == key
    assert citation_sources.github_citations()[0][0].manifest.id == key
    themes.remove(key)
    assert theme_sources.github_themes() == []
    assert citation_sources.read_source(key) == citation


def test_the_package_tools_leave_out_what_git_ignores(tmp_path):
    import shutil
    import subprocess

    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    folder = tmp_path / "theme"
    (folder / "dist").mkdir(parents=True)
    (folder / "dist" / "old-1.0.0.smtheme").write_bytes(b"zip")
    (folder / "notes.tmp").write_text("x", encoding="utf-8")
    (folder / "README.md").write_text("x", encoding="utf-8")
    (folder / ".gitignore").write_text("dist/\n*.tmp\n", encoding="utf-8")
    names = packages.folder_names(themes.KIND, folder, skip_hidden=True)
    assert "dist/old-1.0.0.smtheme" in names            # no git checkout: everything but dot files
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    names = packages.folder_names(themes.KIND, folder, skip_hidden=True)
    assert names == ["README.md"]
    assert "dist/" in packages.folder_names(themes.KIND, folder)         # installing (no skip_hidden) checks all
