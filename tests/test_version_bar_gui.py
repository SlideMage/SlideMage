# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Preview's version buttons: the version each makes, the signals, the hints."""

from slidemage.ui.kit.tokens import LIGHT
from slidemage.ui.workspace.version_bar import ARROW, SAVED, VersionBar, VersionState


def test_the_buttons_show_versions_emit_requests_and_follow_state(qapp):
    bar = VersionBar(lambda: LIGHT)
    got = []
    bar.revert_requested.connect(lambda s: got.append(("revert", s)))
    bar.overwrite_requested.connect(lambda s: got.append(("overwrite", s)))
    bar.level_requested.connect(lambda s, level: got.append((level, s)))
    bar.new_slide_requested.connect(lambda s: got.append(("new", s)))
    bar.set_state(VersionState("aaa-EN-x", "1.2.3", True))
    buttons = bar._revert, bar._overwrite, *bar._levels.values(), bar._new
    for button in buttons:
        assert button.toolTip()
        button.click()
    assert got == [("revert", "aaa-EN-x"), ("overwrite", "aaa-EN-x"), ("patch", "aaa-EN-x"),
                   ("minor", "aaa-EN-x"), ("major", "aaa-EN-x"), ("new", "aaa-EN-x")]
    for (level, button), (version, digit) in zip(bar._levels.items(),
                                                 [("1.2.4", "4"), ("1.3.0", "3"), ("2.0.0", "2")], strict=True):
        assert f"v{version}" in button.toolTip(), level
        assert f'<span style="color:{LIGHT.info}">{digit}{ARROW}</span>' in button._label.text()
    bar.set_state(VersionState("aaa-EN-x", "1.0.0", False, "No changes since v1.0.0."))
    assert all(not button.isEnabled() for button in buttons)
    assert bar._overwrite.toolTip() == "No changes since v1.0.0."
    bar.list_requested.connect(lambda s: got.append(("list", s)))
    bar._list.click()                                               # the Versions window needs no changes
    assert got[-1] == ("list", "aaa-EN-x")
    bar.set_state(None)
    assert bar.isHidden()


def test_the_button_of_a_finished_save_shows_a_green_tick_for_a_moment(qapp):
    bar = VersionBar(lambda: LIGHT)
    saved = VersionState("aaa-EN-x", "1.2.4", False, "No changes since v1.2.4.")
    patch = bar._levels["patch"]
    bar.show_saved("aaa-EN-x", "patch", "1.2.4")                    # buttons hidden: nothing to show it on
    bar.set_state(VersionState("aaa-EN-x", "1.2.3", True))
    bar.show_saved("bbb-EN-y", "patch", "1.2.4")                    # another slide's save
    assert SAVED not in patch._label.text()

    bar.show_saved("aaa-EN-x", "patch", "1.2.4")
    bar.set_state(saved)                                            # the slide's new state keeps the tick
    assert SAVED in patch._label.text() and LIGHT.ok in patch._label.text() and "1.2.4" not in patch._label.text()
    assert patch.toolTip() == "Saved as v1.2.4" and SAVED not in bar._overwrite._label.text()
    bar._saved_timer.timeout.emit()
    assert SAVED not in patch._label.text() and patch.toolTip() == saved.why_not

    bar.show_saved("aaa-EN-x", "overwrite", "1.2.4")
    assert SAVED in bar._overwrite._label.text()
    bar.set_state(VersionState("aaa-EN-x", "1.2.4", True))          # edited again: the button is needed
    assert SAVED not in bar._overwrite._label.text() and bar._overwrite.isEnabled()
