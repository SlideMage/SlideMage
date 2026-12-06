# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""font_fix: the fonts a compile did not find, the TeX package of a known free font, and the sorting after the
font index is refreshed (luaotfload-tool and kpsewhich are faked)."""
from __future__ import annotations

import pytest

from slidemage import font_fix, tex_needs

# The Waseda deck's preview log, 2026-12-03 (fontspec wraps its message on "(fontspec)" lines).
LOG = r"""! Package fontspec Error:
(fontspec)                The font "TeX Gyre Termes" cannot be found; this
(fontspec)                may be but usually is not a fontspec bug. Either
(fontspec)                there is a typo in the font name/file, the font is
(fontspec)                not installed (correctly), or there is a bug in

l.30 \newfontfamily
"""


def test_the_missing_font_is_read_from_the_log():
    assert font_fix.missing_fonts(LOG) == ["TeX Gyre Termes"]


def test_a_file_line_error_message_and_repeats():
    line = 'deck.tex:30: Package fontspec Error: The font "Open Sans" cannot be found.'
    assert font_fix.missing_fonts(line + "\n" + line) == ["Open Sans"]


def test_a_name_wrapped_onto_a_continuation_line():
    assert font_fix.missing_fonts('The font "Segoe UI Symbol"\n(fontspec)    cannot be found') == ["Segoe UI Symbol"]


@pytest.mark.parametrize("text", ["", "! Undefined control sequence.", "File `x.sty' not found."])
def test_other_errors_name_no_font(text):
    assert font_fix.missing_fonts(text) == []


@pytest.mark.parametrize(("name", "package", "file"), [
    ("TeX Gyre Termes", "tex-gyre", "texgyretermes-regular.otf"),
    ("tex gyre  heros", "tex-gyre", "texgyreheros-regular.otf"),
    ("TeX Gyre Termes Math", "tex-gyre-math", "texgyretermes-math.otf"),   # the longest start wins
    ("Open Sans", "opensans", "OpenSans-Regular.ttf"),
    ("Fira Sans Condensed", "fira", "FiraSans-Regular.otf"),
    ("Latin Modern Roman", "lm", "lmroman10-regular.otf"),
])
def test_known_free_fonts_name_their_package(name, package, file):
    need = font_fix.package_for(name)
    assert need is not None and need.package == package and need.file == file


@pytest.mark.parametrize("name", ["Segoe UI Symbol", "Times New Roman", "Firago", "Notorious"])
def test_other_fonts_have_no_package(name):
    assert font_fix.package_for(name) is None


def test_every_known_entry_is_a_valid_need():
    for _start, need in font_fix.KNOWN:
        assert tex_needs.FILE_RE.match(need.file)
        assert all(tex_needs.PACKAGE_RE.match(n) for n in (need.package, need.debian, need.fedora) if n)


@pytest.fixture
def fake(monkeypatch):
    state = {"listed": set(), "files": set(), "refreshed": 0}
    monkeypatch.setattr(font_fix, "tool_found", lambda: True)
    monkeypatch.setattr(font_fix, "listed", lambda name: name in state["listed"])

    def refresh():
        state["refreshed"] += 1
        return True
    monkeypatch.setattr(font_fix, "refresh_index", refresh)
    monkeypatch.setattr(tex_needs, "find_files", lambda files: {f for f in files if f in state["files"]})
    return state


def test_a_font_the_refreshed_index_lists_is_found(fake):
    fake["listed"] = {"TeX Gyre Termes"}
    report = font_fix.diagnose(["TeX Gyre Termes"])
    assert fake["refreshed"] == 1 and report.found == ("TeX Gyre Termes",) and not report.needs


def test_missing_known_fonts_become_needs_and_others_unknown(fake):
    report = font_fix.diagnose(["Open Sans", "TeX Gyre Heros", "Segoe UI Symbol", "Open Sans"])
    assert report.installable == ("Open Sans", "TeX Gyre Heros")
    assert [need.package for need in report.needs.tex] == ["opensans", "tex-gyre"]
    assert report.unknown == ("Segoe UI Symbol",) and report.found == ()


def test_an_installed_package_that_still_misses_the_name_is_not_offered_again(fake):
    fake["files"] = {"texgyretermes-regular.otf"}
    report = font_fix.diagnose(["TeX Gyre Termes Light"])
    assert report.installable == () and report.unknown == ("TeX Gyre Termes Light",)


def test_without_luaotfload_tool_nothing_runs(monkeypatch):
    monkeypatch.setattr(font_fix, "tool_found", lambda: False)
    monkeypatch.setattr(font_fix, "refresh_index", lambda: pytest.fail("ran"))
    report = font_fix.diagnose(["Open Sans"])
    assert report.no_tool and report.unknown == ("Open Sans",)
