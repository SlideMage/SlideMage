# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The TeX needs as the user sees them (ui/tex_needs_ui.py): the row note in Settings → Extensions, the install
confirmation naming the needs, the question and its "Don't ask again"."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox, QWidget

from conftest import answer, qapp as qapp, wait_until
from slidemage import citations, tex_needs
from slidemage.plugins import installer, session
from slidemage.tex_needs import Manager, Needs, TexNeed
from slidemage.ui import tex_needs_ui
from slidemage.ui.dialogs import settings_plugins
from slidemage.ui.dialogs.settings_plugins import PluginsTab
from slidemage.ui.kit.theme import ThemeManager

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "tests" / "fixtures" / "citation_package" / "sample-format"
NEEDS = 'needs_tex = [{file = "sm-test-missing.sty", package = "sm-test-missing"}]\n'


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    installer._changed.clear()
    session.set_loaded([])
    tex_needs.forget()
    found: set[str] = set()
    monkeypatch.setattr(tex_needs, "tex_found", lambda: True)
    monkeypatch.setattr(tex_needs, "find_files", lambda files: {f for f in files if f in found})
    monkeypatch.setattr(tex_needs, "manager_for", lambda needs: Manager(
        "miktex", argv=("miktex", "packages", "require", *(n.package for n in needs.tex))))
    yield found
    installer._changed.clear()
    tex_needs.forget()


class FakeApp(QWidget):
    def __init__(self, root):
        super().__init__()
        self.project = SimpleNamespace(root=root)
        self.theme = ThemeManager()


def _install_sample(with_needs: bool = True) -> None:
    folder = citations.citations_dir() / "sample"
    shutil.copytree(SAMPLE, folder)
    if with_needs:
        manifest = folder / "citation.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + NEEDS, encoding="utf-8")


def test_a_row_says_what_is_missing_and_offers_the_install(qapp, tmp_path):
    _install_sample()
    tab = PluginsTab(FakeApp(tmp_path))
    row = tab.citation_rows["sample"]
    wait_until(lambda: row.tex_label is not None)
    assert "sm-test-missing" in row.tex_label.text() and row.tex_button.text() == "Install…"


def test_a_row_without_a_gap_has_no_note(qapp, tmp_path, isolated):
    isolated.add("sm-test-missing.sty")
    _install_sample()
    tab = PluginsTab(FakeApp(tmp_path))
    qapp.processEvents()
    wait_until(lambda: tab._job is None)
    assert tab.citation_rows["sample"].tex_label is None


def test_the_install_confirmation_names_the_needs(qapp, monkeypatch):
    asked = answer(monkeypatch, False)
    manifest = citations.parse_manifest((SAMPLE / "citation.toml").read_text(encoding="utf-8") + NEEDS)
    settings_plugins._confirm_citation(None, manifest)
    assert "Needs TeX package sm-test-missing" in asked[0]


def test_owners_lists_slidemage_and_what_is_installed():
    _install_sample()
    owners = dict(tex_needs_ui.owners())
    assert tex_needs_ui.SLIDEMAGE in owners
    assert owners["the citation format Sample Format"].tex[0].file == "sm-test-missing.sty"


def test_dont_ask_again_holds_for_the_same_packages_only(qapp, monkeypatch):
    report = tex_needs_ui.check([("the plugin X", Needs((TexNeed("a.sty", "a"),), ()))])
    assert report.missing and report.manager.can_install
    tex_needs_ui._decline(report)

    def no_dialog(self):
        raise AssertionError("asked although declined")

    monkeypatch.setattr(QMessageBox, "exec", no_dialog)
    tex_needs_ui.offer(None, report, lambda text, error: None, startup=True)       # not asked
    other = tex_needs_ui.check([("the plugin X", Needs((TexNeed("a.sty", "a"), TexNeed("b.sty", "b")), ()))])
    with pytest.raises(AssertionError, match="asked"):
        tex_needs_ui.offer(None, other, lambda text, error: None, startup=True)


def _fake_manager(tmp_path, output: str, code: int) -> Manager:
    script = tmp_path / "fake_miktex.py"
    script.write_text(f"import sys\nprint({output!r})\nsys.exit({code})\n", encoding="utf-8")
    return Manager("miktex", argv=(sys.executable, str(script), "packages", "chemfig"))


def test_a_download_timeout_offers_to_try_again(qapp, tmp_path, monkeypatch):
    manager = _fake_manager(tmp_path, 'FATAL miktex - Timeout was reached code="28"', 1)
    answers = [True, False]                 # Try again once, then Close
    asked = []
    monkeypatch.setattr(tex_needs_ui, "ask_retry", lambda parent, m: asked.append(m.kind) or answers.pop(0))
    said = []
    refreshed = []
    tex_needs_ui.run_install(None, manager, lambda text, error: said.append((text, error)),
                             then=lambda: refreshed.append(1))
    wait_until(lambda: said)
    assert asked == ["miktex", "miktex"]
    assert said == [("The TeX packages could not be installed: the download server did not answer.", True)]
    assert refreshed == [1]                 # once, after the last attempt


def test_another_failure_names_the_last_line(qapp, tmp_path, monkeypatch):
    manager = _fake_manager(tmp_path, "miktex: package chemfig: unknown package", 1)
    monkeypatch.setattr(tex_needs_ui, "ask_retry", lambda parent, m: pytest.fail("asked to retry"))
    said = []
    tex_needs_ui.run_install(None, manager, lambda text, error: said.append((text, error)))
    wait_until(lambda: said)
    assert "unknown package" in said[0][0] and said[0][1]


def test_nothing_missing_asks_nothing(qapp, monkeypatch, isolated):
    isolated.add("a.sty")
    monkeypatch.setattr(QMessageBox, "exec", lambda self: (_ for _ in ()).throw(AssertionError("asked")))
    report = tex_needs_ui.check([("the plugin X", Needs((TexNeed("a.sty", "a"),), ()))])
    tex_needs_ui.offer(None, report, lambda text, error: None)
    assert report.missing == ()
