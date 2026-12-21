# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The setting for the length of new slide ids, and the sheets that say that ids run out."""
from types import SimpleNamespace

import pytest

from slidemage import slide_ids
from slidemage.ui.dialogs.slide_id_length import SlideIdNoticeSheet, SlideIdSection
from slidemage.ui.workspace import maintenance
from conftest import wait_until
from test_slide_id_length import SWITCH_AT, WARN_AT, project, register  # noqa: F401  (project: a fixture)


@pytest.fixture
def app(project, qapp):  # noqa: F811
    logged = []
    return SimpleNamespace(project=project, log=logged.append, logged=logged)


def test_the_setting_shows_the_usage_and_saves_the_choice(app):
    register(app.project, 10)
    section = SlideIdSection(app)
    assert section.combo.currentData() == 3 and "10 of 24,558" in section.usage.text()
    section._on_chosen(section.combo.findData(4))
    assert slide_ids.id_length(app.project) == 4 and section.combo.currentData() == 4
    assert "With 4 characters: 0 of" in section.usage.text() and app.logged


def test_a_used_up_length_cannot_be_chosen(app):
    register(app.project, SWITCH_AT)
    section = SlideIdSection(app)
    assert section.combo.currentData() == 4
    assert not section.combo.model().item(0).isEnabled() and section.combo.model().item(1).isEnabled()


def run_check(check):
    check.run()
    wait_until(lambda: not check.busy)


@pytest.mark.parametrize("longer", [True, False])
def test_the_warning_is_shown_once_and_can_switch_now(app, monkeypatch, longer):
    shown = []

    def exec_(sheet):
        shown.append(sheet)
        if longer:
            sheet.longer_button.click()

    monkeypatch.setattr(SlideIdNoticeSheet, "exec", exec_)
    monkeypatch.setattr(maintenance, "SlideIdNoticeSheet", lambda _window, notice: SlideIdNoticeSheet(None, notice))
    register(app.project, WARN_AT)
    check = maintenance.SlideIdCheck(app)
    run_check(check)
    assert len(shown) == 1 and slide_ids.id_length(app.project) == (4 if longer else 3)
    register(app.project, WARN_AT + 1)           # one more slide: told already
    run_check(check)
    assert len(shown) == 1
    if not longer:
        register(app.project, SWITCH_AT)
        monkeypatch.setattr(SlideIdNoticeSheet, "exec", lambda sheet: shown.append(sheet))
        run_check(check)
        assert len(shown) == 2 and not hasattr(shown[1], "longer_button")


def test_nothing_is_counted_again_while_the_id_list_is_unchanged(app, monkeypatch):
    counted = []
    monkeypatch.setattr(slide_ids, "length_notice", lambda _ctx: counted.append(1))
    check = maintenance.SlideIdCheck(app)
    run_check(check)
    run_check(check)
    assert counted == [1]
