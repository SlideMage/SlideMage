# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""needs_tex / needs_programs (tex_needs.py): reading them from manifests and the catalogue, the check, the way to
install, and the install itself."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from slidemage import citations, tex_needs, themes
from slidemage.plugins import catalogue
from slidemage.plugins.manifest import ManifestError, read_manifest
from slidemage.tex_needs import Manager, Needs, NeedsError, ProgramNeed, TexNeed

PLUGIN = """id = "my-plugin"
name = "My plugin"
version = "1.2.3"
api_version = 1
requires_slidemage = ">=1.0"
summary = "Does things."
author = "Me"
homepage = "https://example.org"
license = "MIT"
"""
CITATION = """id = "chicago"
name = "Chicago"
version = "1.0.0"
requires_slidemage = ">=1.0"
summary = "Author-date."
author = "Me"
homepage = "https://example.org"
license = "MIT"
"""
CHICAGO = 'needs_tex = [{file = "biblatex-chicago.sty", package = "biblatex-chicago"}]\n'


@pytest.fixture(autouse=True)
def fresh_cache():
    tex_needs.forget()
    yield
    tex_needs.forget()


def _plugin(tmp_path, extra: str = "", before: str = ""):
    (tmp_path / "plugin.toml").write_text(before + PLUGIN + extra, encoding="utf-8")
    return read_manifest(tmp_path)


# -- reading

def test_a_manifest_without_needs_has_none(tmp_path):
    assert _plugin(tmp_path).tex_needs == tex_needs.NO_NEEDS
    assert not _plugin(tmp_path).tex_needs


def test_plugin_needs_are_read(tmp_path):
    manifest = _plugin(tmp_path, CHICAGO + 'needs_programs = ["pandoc"]\n')
    assert manifest.tex_needs.tex == (TexNeed("biblatex-chicago.sty", "biblatex-chicago"),)
    assert manifest.tex_needs.programs == (ProgramNeed("pandoc"),)


def test_names_per_package_manager():
    need = TexNeed("x.sty", "x", miktex="x-mik", debian="texlive-x")
    assert need.name_for("miktex") == "x-mik"
    assert need.name_for("tlmgr") == "x"
    assert need.name_for("apt") == "texlive-x"
    assert need.name_for("dnf") == ""


@pytest.mark.parametrize("value, word", [
    ('"x.sty"', "must be a list"),
    ('[{file = "x.sty"}]', "package (the CTAN name) is missing"),
    ('[{file = "../x.sty", package = "x"}]', "file must be one TeX file"),
    ('[{file = "x", package = "x"}]', "file must be one TeX file"),
    ('[{file = "x.sty", package = "x; rm -rf ~"}]', "must be a package name"),
    ('[{file = "x.sty", package = "X"}]', "must be a package name"),
    ('[{file = "x.sty", package = "x", miktex = "--admin"}]', "must be a package name"),
    ('["x.sty"]', "each entry is a table"),
])
def test_bad_needs_tex_is_refused(tmp_path, value, word):
    with pytest.raises(ManifestError, match=word.replace("(", r"\(").replace(")", r"\)")):
        _plugin(tmp_path, f"needs_tex = {value}\n")


def test_bad_needs_programs_is_refused(tmp_path):
    with pytest.raises(ManifestError, match="list of program names"):
        _plugin(tmp_path, 'needs_programs = ["sh -c x"]\n')


def test_unknown_keys_of_an_entry_are_ignored(tmp_path):
    manifest = _plugin(tmp_path, 'needs_tex = [{file = "x.sty", package = "x", version = ">=2"}]\n')
    assert manifest.tex_needs.tex[0].file == "x.sty"


def test_a_key_swallowed_by_a_table_is_named(tmp_path):
    (tmp_path / "plugin.toml").write_text(
        PLUGIN.replace('license = "MIT"\n', "") + '[[needs_tex]]\nfile = "x.sty"\npackage = "x"\nlicense = "MIT"\n',
        encoding="utf-8")
    with pytest.raises(ManifestError, match=r"license sits inside \[needs_tex\]"):
        read_manifest(tmp_path)


def test_themes_and_citation_formats_take_needs_tex_only():
    manifest = citations.parse_manifest(CITATION + CHICAGO)
    assert [n.package for n in manifest.tex_needs.tex] == ["biblatex-chicago"]
    with pytest.raises(citations.CitationError, match="needs_programs belongs to plugin.toml"):
        citations.parse_manifest(CITATION + 'needs_programs = ["pandoc"]\n')
    theme = CITATION.replace('id = "chicago"', 'id = "my-theme"') + 'layout = "fira"\n'
    assert themes.parse_manifest(theme + CHICAGO).tex_needs.tex[0].file == "biblatex-chicago.sty"
    with pytest.raises(themes.ThemeError, match="needs_programs"):
        themes.parse_manifest(theme + 'needs_programs = ["pandoc"]\n')


def test_slidemages_own_list_reads_as_needs():
    own = tex_needs.own_needs()
    assert {"beamer.cls", "biblatex.sty", "fontspec.sty"} <= {n.file for n in own.tex}
    assert {p.name for p in own.programs} == {"lualatex", "latexmk", "biber", "kpsewhich"}
    biber = next(p for p in own.programs if p.name == "biber")
    assert biber.as_tex().name_for("miktex") == "biber-windows-x64"


def test_needs_add_up_without_duplicates():
    a = Needs((TexNeed("x.sty", "x"),), (ProgramNeed("pandoc"),))
    b = Needs((TexNeed("x.sty", "x"), TexNeed("y.sty", "y")), ())
    assert [n.file for n in (a + b).tex] == ["x.sty", "y.sty"]
    assert tex_needs.describe(a + b) == "TeX packages x, y; program pandoc"


# -- the catalogue

def _entry(**extra):
    return {"id": "my-plugin", "name": "My plugin", "summary": "Does things.", "homepage": "https://example.org",
            "source": "https://github.com/a/b", "license": "MIT", "maintainer": "Me", "recommended": False,
            "needs": [], "network": [], **extra,
            "releases": [{"version": "1.0.0", "api_version": 1, "requires_slidemage": ">=1.0",
                          "url": "https://github.com/a/b/releases/download/v1.0.0/x.smplugin",
                          "sha256": "a" * 64, "size": 10, "published": "2026-11-30"}]}


def _catalogue(plugin):
    return {"schema": 1, "generated": "2026-11-30T00:00:00Z", "plugins_page": "https://slidemage.org/plugins/",
            "plugins": [plugin]}


def test_the_catalogue_carries_the_needs():
    parsed = catalogue.parse(_catalogue(_entry(needs_tex=[{"file": "x.sty", "package": "x"}],
                                               needs_programs=["pandoc"])))
    assert parsed.plugins[0].tex_needs == Needs((TexNeed("x.sty", "x"),), (ProgramNeed("pandoc"),))
    assert catalogue.parse(_catalogue(_entry())).plugins[0].tex_needs == tex_needs.NO_NEEDS


def test_a_catalogue_entry_with_bad_needs_is_left_out():
    assert catalogue.parse(_catalogue(_entry(needs_tex=[{"file": "x.sty", "package": "rm -rf"}]))).plugins == []


def test_the_fixture_schema_accepts_the_needs():
    jsonschema = pytest.importorskip("jsonschema")
    import json
    schema = json.loads((Path(__file__).parent / "fixtures" / "catalogue" / "plugins-index.schema.json")
                        .read_text(encoding="utf-8"))
    jsonschema.validate(_catalogue(_entry(needs_tex=[{"file": "x.sty", "package": "x"}], needs_programs=["pandoc"])),
                        schema)


# -- checking

def test_missing_asks_kpsewhich_once_and_caches(monkeypatch):
    calls = []

    def fake(cmd, **_kw):
        calls.append(cmd)
        if "--version" in cmd:
            return "kpathsea version 6.4.0"
        return "/usr/share/texmf/tex/latex/a/a.sty\n"

    monkeypatch.setattr(tex_needs, "command_output", fake)
    monkeypatch.setattr(tex_needs.shutil, "which", lambda name: "/bin/" + name if name != "pandoc" else None)
    needs = Needs((TexNeed("a.sty", "a"), TexNeed("b.sty", "b")), (ProgramNeed("pandoc"), ProgramNeed("perl")))
    gap = tex_needs.missing(needs)
    assert [n.file for n in gap.tex] == ["b.sty"]
    assert [p.name for p in gap.programs] == ["pandoc"]
    tex_needs.missing(needs)
    assert sum(1 for c in calls if "--version" not in c) == 1


@pytest.mark.parametrize("version, option", [
    ("MiKTeX-kpsewhich 4.13 (MiKTeX 24.1)", True),
    ("kpathsea version 6.4.0", False),
])
def test_the_lookup_never_installs_on_miktex(monkeypatch, version, option):
    """MiKTeX's kpsewhich installs a missing package by itself when automatic installation is on: the check must
    not, so it passes --miktex-disable-installer there (and only there: TeX Live's kpsewhich does not know it)."""
    calls = []

    def fake(cmd, **_kw):
        calls.append(cmd)
        return version if "--version" in cmd else ""

    monkeypatch.setattr(tex_needs, "command_output", fake)
    monkeypatch.setattr(tex_needs.shutil, "which", lambda name: "/bin/" + name)
    tex_needs.missing(Needs((TexNeed("a.sty", "a"),), ()))
    lookup = [c for c in calls if "a.sty" in c][0]
    assert (tex_needs.MIKTEX_NO_INSTALL in lookup) is option


def test_optional_needs_are_never_missing(monkeypatch):
    monkeypatch.setattr(tex_needs, "tex_found", lambda: True)
    monkeypatch.setattr(tex_needs, "command_output", lambda cmd, **_kw: "")      # kpsewhich finds nothing
    needs = Needs((TexNeed("a.sty", "a"), TexNeed("sansmathaccent.sty", "sansmathaccent", optional=True)), ())
    assert [n.file for n in tex_needs.missing(needs).tex] == ["a.sty"]
    assert tex_needs.missing(Needs((TexNeed("s.sty", "s", optional=True),), ())) == tex_needs.NO_NEEDS
    own_optional = [n.file for n in tex_needs.own_needs().tex if n.optional]
    assert own_optional and not set(own_optional) & {n.file for n in tex_needs.missing(tex_needs.own_needs()).tex}


def test_without_tex_everything_is_missing(monkeypatch):
    monkeypatch.setattr(tex_needs.shutil, "which", lambda name: None)
    needs = Needs((TexNeed("a.sty", "a"),), ())
    assert tex_needs.missing(needs) == needs
    assert tex_needs.manager_for(needs).kind == "none"


# -- how to install

def _system(monkeypatch, *, version: str, programs: set[str], root: Path | None = None):
    def fake(cmd, **_kw):
        if "--version" in cmd:
            return version
        if any(a.startswith("--var-value") for a in cmd):
            return f"{root}\n" if root else ""
        return ""

    monkeypatch.setattr(tex_needs, "command_output", fake)
    monkeypatch.setattr(tex_needs.shutil, "which", lambda name: f"/bin/{name}" if name in programs else None)


NEED = Needs((TexNeed("biblatex-chicago.sty", "biblatex-chicago"), TexNeed("y.sty", "y", debian="texlive-y")),
             (ProgramNeed("pandoc"),))


def test_miktex_installs_through_its_package_manager(monkeypatch):
    _system(monkeypatch, version="MiKTeX-kpsewhich 4.13 (MiKTeX 24.1)", programs={"kpsewhich", "miktex"})
    manager = tex_needs.manager_for(NEED)
    assert manager.kind == "miktex" and manager.can_install
    assert manager.argv == ("/bin/miktex", "packages", "require", "biblatex-chicago", "y")   # never pandoc


def test_a_writable_tex_live_installs_through_tlmgr(monkeypatch, tmp_path):
    (tmp_path / "tlpkg").mkdir()
    (tmp_path / "tlpkg" / "texlive.tlpdb").write_text("", encoding="utf-8")
    (tmp_path / "texmf-dist").mkdir()
    _system(monkeypatch, version="kpathsea version 6.4.0", programs={"kpsewhich", "tlmgr"}, root=tmp_path)
    manager = tex_needs.manager_for(NEED)
    assert manager.argv == ("/bin/tlmgr", "install", "biblatex-chicago", "y")


def test_a_root_owned_tex_live_shows_the_command(monkeypatch, tmp_path):
    (tmp_path / "tlpkg").mkdir()
    (tmp_path / "tlpkg" / "texlive.tlpdb").write_text("", encoding="utf-8")
    _system(monkeypatch, version="kpathsea version 6.4.0", programs={"kpsewhich", "tlmgr"}, root=tmp_path)
    monkeypatch.setattr(tex_needs.os, "access", lambda path, mode: False)
    manager = tex_needs.manager_for(NEED)
    assert not manager.can_install
    assert manager.command == "sudo tlmgr install biblatex-chicago y"


def test_fedora_finds_the_package_by_file(monkeypatch):
    _system(monkeypatch, version="kpathsea version 6.3.5", programs={"kpsewhich", "dnf"})
    manager = tex_needs.manager_for(NEED)
    assert manager.kind == "dnf" and not manager.can_install
    assert manager.command == "sudo dnf install 'tex(biblatex-chicago.sty)' 'tex(y.sty)'"


def test_debian_needs_the_name_or_apt_file(monkeypatch):
    _system(monkeypatch, version="kpathsea version 6.3.5", programs={"kpsewhich", "apt-get"})
    manager = tex_needs.manager_for(NEED)
    assert manager.command == "sudo apt install texlive-y"
    assert "apt-file search biblatex-chicago.sty" in manager.note


# -- installing

def test_install_runs_the_package_manager_and_forgets_the_cache(monkeypatch, tmp_path):
    script = tmp_path / "fake_manager.py"
    script.write_text("import sys\nprint('installing', *sys.argv[1:])\nprint('done')\n", encoding="utf-8")
    tex_needs._found_files["x.sty"] = False
    lines = []
    ok, output = tex_needs.install(Manager("tlmgr", argv=(sys.executable, str(script), "pkg-a", "pkg-b")),
                                   on_line=lines.append)
    assert ok and lines == ["installing pkg-a pkg-b", "done"]
    assert "done" in output
    assert tex_needs._found_files == {}


@pytest.mark.parametrize("output, failed", [
    ('FATAL miktex - Timeout was reached\nFATAL miktex - Info: code="28", url="https://mirror.x/chemfig.tar.lzma"', True),
    ("miktex: Could not resolve host: mirror.example.org", True),
    ("tlmgr: could not download https://mirror.ctan.org/...", True),
    ("miktex: package chemfig: unknown package", False),
    ("", False),
])
def test_download_failures_are_told_apart(output, failed):
    assert tex_needs.download_failed(output) is failed


def test_install_refuses_a_name_that_is_not_a_package(tmp_path):
    ok, why = tex_needs.install(Manager("tlmgr", argv=(sys.executable, "-c", "print(1)")))
    assert not ok and "not allowed" in why


def test_install_without_argv_does_nothing():
    ok, why = tex_needs.install(Manager("apt", command="sudo apt install x"))
    assert not ok


def test_install_can_be_cancelled(tmp_path):
    script = tmp_path / "slow.py"
    script.write_text("import time\nfor i in range(100):\n    print(i, flush=True)\n    time.sleep(0.05)\n",
                      encoding="utf-8")
    ok, why = tex_needs.install(Manager("tlmgr", argv=(sys.executable, str(script), "pkg")), cancelled=lambda: True)
    assert not ok and why == "Cancelled."


def test_needs_error_is_a_value_error():
    with pytest.raises(NeedsError):
        tex_needs.parse_tex("x")
