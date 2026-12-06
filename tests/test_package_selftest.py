# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""`slidemage --self-test --compile --package <folder>` (package_selftest.py): the package repositories' CI check."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from slidemage import cli, package_selftest, tex_needs

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CITATION = FIXTURES / "citation_package" / "sample-format"
THEME = FIXTURES / "theme_package" / "sample-theme"


def test_a_missing_file_says_to_declare_it():
    text = package_selftest.hint("! LaTeX Error: File `biblatex-apa.sty' not found.", "citation.toml")
    assert "biblatex-apa.sty" in text and "needs_tex of citation.toml" in text
    style = package_selftest.hint("Package biblatex Error: Style 'apa' not found.", "citation.toml")
    assert "biblatex style apa (apa.bbx)" in style and "needs_tex of citation.toml" in style
    assert package_selftest.hint("! Undefined control sequence.", "theme.toml") == "! Undefined control sequence."


def test_tlmgr_list_is_slidemages_own_plus_the_packages(tmp_path):
    folder = tmp_path / "pkg"
    shutil.copytree(CITATION, folder)
    with (folder / "citation.toml").open("a", encoding="utf-8") as fh:
        fh.write('\nneeds_tex = [{ file = "biblatex-apa.sty", package = "biblatex-apa" }]\n')
    names = package_selftest.tlmgr_packages(folder)
    own = [n.name_for("tlmgr") for n in tex_needs.own_needs().tex]
    assert set(own) <= set(names)
    assert {"biblatex-apa", "latexmk", "biber"} <= set(names)
    assert len(names) == len(set(names))


def test_not_a_package_exits_3(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("slidemage.tex_paths.extend_path", lambda: [])
    assert package_selftest.run(tmp_path) == package_selftest.EXIT_NOT_A_PACKAGE
    assert "no theme.toml or citation.toml" in capsys.readouterr().out


def test_no_latexmk_exits_2(monkeypatch, capsys):
    monkeypatch.setattr(package_selftest.shutil, "which", lambda name: None)
    monkeypatch.setattr("slidemage.tex_paths.extend_path", lambda: [])
    assert package_selftest.run(CITATION) == package_selftest.EXIT_TEX_MISSING
    assert "latexmk was not found" in capsys.readouterr().out


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_checkouts_ignored_files_are_left_out(tmp_path):
    folder = tmp_path / "repo"
    shutil.copytree(CITATION, folder)
    (folder / ".gitignore").write_text("dist/\n", encoding="utf-8")
    (folder / "dist").mkdir()
    (folder / "dist" / "sample-1.0.0.smcite").write_bytes(b"x")
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    source = package_selftest._without_ignored(folder, tmp_path / "work")
    assert (source / "citation.toml").is_file() and not (source / "dist").exists()
    assert package_selftest._without_ignored(CITATION, tmp_path / "work2") == CITATION   # no checkout: as it is


def test_cli_dispatches_the_package_folder(monkeypatch):
    calls = []
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    monkeypatch.setattr(package_selftest, "run",
                        lambda folder, verbose=False, keep=False: calls.append((folder, verbose, keep)) or 0)
    with pytest.raises(SystemExit) as stop:
        cli.main([cli.SELF_TEST_FLAG, cli.COMPILE_FLAG, cli.PACKAGE_FLAG, str(CITATION), "--keep"])
    assert stop.value.code == 0 and calls == [(CITATION, False, True)]


@pytest.mark.skipif(not os.environ.get("SLIDEMAGE_TEX_TESTS") or not shutil.which("latexmk"),
                    reason="real LaTeX compile; set SLIDEMAGE_TEX_TESTS=1")
@pytest.mark.parametrize("folder", [CITATION, THEME])
def test_real_run_on_the_fixture_packages(folder, capsys, monkeypatch):
    # conftest points config_dir into tmp_path, whose long name takes the theme's build paths past Windows' 260
    # characters; the self-test itself works in a short folder of its own.
    import tempfile

    from slidemage import project

    short = Path(tempfile.mkdtemp(prefix="smpst-"))
    monkeypatch.setattr(project, "config_dir", lambda: short)
    try:
        assert package_selftest.run(folder) == 0, capsys.readouterr().out
    finally:
        shutil.rmtree(short, ignore_errors=True)
