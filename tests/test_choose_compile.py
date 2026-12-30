# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile -> "Choose what to compile…" (choose_compile.py): decks, their versions and chapters, transcripts."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox, QWidget

from slidemage.compiler import order_jobs
from slidemage.deck_scan import Chapter, Deck
from slidemage.ui.workspace import compile_actions, deck_actions, window as window_module
from slidemage.ui.workspace.choose_compile import ChooseCompileSheet, DeckChoice
from slidemage.ui.workspace.menus import deck_key

from conftest import build_window, qapp as qapp


def make_deck(name, *, versions=True, chapters=(), archived=False):
    return Deck(name=name, path=Path(f"decks/{name}.tex"), archived=archived, text="", supports_version=versions,
                uses_biblatex=False, preamble_end=0, output_folders={}, tags=["course"],
                chapters=[Chapter(i, title, f"C{i}", 0, 0) for i, title in enumerate(chapters, 1)])


COURSE = make_deck("course", chapters=["One", r"Risk \& Return", "Three"])
OTHER = make_deck("other", chapters=["Alpha", "Beta"])
TALK = make_deck("talk")
PLAIN = make_deck("plain", versions=False)
OLD = make_deck("old", archived=True)
DECKS = [COURSE, OTHER, TALK, PLAIN, OLD]


@pytest.fixture
def sheet(qapp):
    sheet = ChooseCompileSheet(None, DECKS[:4], COURSE)
    yield sheet
    sheet.deleteLater()


def tick_deck(sheet, deck, checked=True):
    sheet.rows[deck_key(deck)][0].setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)


def tick_chapter(sheet, kind, row, checked):
    sheet.panel.pickers[kind].list.item(row).setCheckState(
        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)


def job_names(sheet):
    return [job.jobname for choice in sheet.chosen() for job in choice.jobs()]


def test_it_opens_with_the_current_decks_instructor_pdf_and_offers_what_each_deck_can_make(sheet):
    assert job_names(sheet) == ["course-instructor"] and sheet.note.text() == "1 deck: 1 PDF"
    assert list(sheet.panel.whole_boxes) == ["instructor", "during-course", "after-course", "presenter"]
    assert list(sheet.panel.chapter_boxes) == list(sheet.panel.whole_boxes)
    assert list(sheet.panel.transcript_boxes) == ["during-course", "after-course"]
    tick_deck(sheet, TALK)                                           # shown at the right as it is ticked
    assert sheet.panel.choice.deck is TALK and not sheet.panel.chapter_boxes
    tick_deck(sheet, PLAIN)
    assert list(sheet.panel.whole_boxes) == ["instructor", "presenter"] and not sheet.panel.transcript_boxes
    assert job_names(sheet) == ["course-instructor", "talk-instructor", "plain"]


@pytest.mark.parametrize("kind, ending", [
    ("instructor", ""), ("during-course", ""), ("after-course", ""), ("presenter", "-presenter")])
def test_the_per_chapter_box_takes_every_chapter_and_follows_the_list(sheet, kind, ending):
    panel, version = sheet.panel, "instructor" if kind == "presenter" else kind
    panel.whole_boxes["instructor"].setChecked(False)
    assert not sheet.compile_button.isEnabled() and panel.pickers[kind].isHidden()
    panel.chapter_boxes[kind].setChecked(True)
    assert not panel.pickers[kind].isHidden() and panel.expanders[kind].text() == "All 3 chapters"
    assert [panel.pickers[kind].list.item(i).text() for i in range(3)] == ["1. One", "2. Risk & Return", "3. Three"]
    tick_chapter(sheet, kind, 0, False)
    assert panel.expanders[kind].text() == "2 of 3 chapters" and panel.chapter_boxes[kind].isChecked()
    assert job_names(sheet) == [f"course-{version}-02-C2{ending}", f"course-{version}-03-C3{ending}"]
    tick_chapter(sheet, kind, 1, False)
    tick_chapter(sheet, kind, 2, False)                              # the last one unticks the box, and so the deck
    assert not panel.chapter_boxes[kind].isChecked() and not panel.pickers[kind].isHidden()
    assert sheet.chosen() == [] and not sheet.compile_button.isEnabled()
    tick_chapter(sheet, kind, 2, True)
    assert panel.chapter_boxes[kind].isChecked() and job_names(sheet) == [f"course-{version}-03-C3{ending}"]
    panel.chapter_boxes[kind].setChecked(False)
    assert panel.pickers[kind].isHidden() and panel.expanders[kind].isHidden()
    panel.chapter_boxes[kind].setChecked(True)                       # ticked again: every chapter
    assert len(job_names(sheet)) == 3


def test_each_version_has_chapters_of_its_own_and_a_deck_keeps_its_choice_while_another_is_shown(sheet):
    panel = sheet.panel
    panel.chapter_boxes["during-course"].setChecked(True)
    panel.chapter_boxes["after-course"].setChecked(True)
    tick_chapter(sheet, "after-course", 0, False)
    panel.expanders["after-course"].click()
    assert panel.pickers["after-course"].isHidden() and not panel.expanders["after-course"].isHidden()
    tick_deck(sheet, OTHER)
    sheet.list.setCurrentItem(sheet.rows[deck_key(COURSE)][0])
    assert sheet.panel is not panel and sheet.panel.expanders["after-course"].text() == "2 of 3 chapters"
    assert sheet.choices[deck_key(COURSE)].chapters == {"during-course": {1, 2, 3}, "after-course": {2, 3}}
    assert sheet.note.text() == "2 decks: 7 PDFs"


def test_the_versions_shown_can_be_used_for_every_ticked_deck(sheet):
    assert sheet.panel.copy_button.isHidden()                        # no other deck ticked
    sheet.select_all.click()
    sheet.list.setCurrentItem(sheet.rows[deck_key(COURSE)][0])
    sheet.panel.whole_boxes["instructor"].setChecked(False)
    assert sheet.ticked == {deck_key(d) for d in (OTHER, TALK, PLAIN)}
    sheet.panel.whole_boxes["after-course"].setChecked(True)
    sheet.panel.chapter_boxes["presenter"].setChecked(True)
    tick_chapter(sheet, "presenter", 0, False)
    sheet.panel.transcript_boxes["after-course"].setChecked(True)
    sheet.panel.copy_button.click()
    got = {choice.deck.name: choice.kinds() for choice in sheet.chosen()}
    versions = ["after-course", "chapters:presenter", "transcript:after-course"]
    assert got == {"course": [*versions[:2], "without:presenter:1:One", versions[2]], "other": versions,
                   "talk": ["after-course", "transcript:after-course"],
                   "plain": ["instructor"]}                          # its one PDF stands for every version
    assert sheet.choices[deck_key(OTHER)].chapters == {"presenter": {1, 2}}
    assert sheet.choices[deck_key(COURSE)].chapters == {"presenter": {2, 3}}
    sheet.select_none.click()
    assert sheet.chosen() == [] and sheet.note.text() == "Nothing selected"


def test_a_deck_that_can_make_nothing_of_the_versions_shown_keeps_its_own(sheet):
    tick_deck(sheet, PLAIN)
    choice = sheet.choices[deck_key(PLAIN)]
    choice.adopt(DeckChoice(COURSE, transcripts={"after-course"}))
    assert choice.kinds() == ["instructor"]
    choice.adopt(DeckChoice(COURSE, chapters={"after-course": {1}}))
    assert choice.kinds() == ["instructor"]


@pytest.mark.parametrize("deck, stored, kinds", [
    (COURSE, None, ["instructor"]), (COURSE, [], ["instructor"]), (COURSE, ["gone", "chapters:gone"], ["instructor"]),
    (COURSE, ["presenter", "chapters", "transcript:after-course"],
     ["presenter", "chapters:after-course", "transcript:after-course"]),
    (TALK, ["during-course", "chapters:presenter"], ["during-course"]),
    (PLAIN, ["presenter", "after-course", "transcript:after-course"], ["presenter"]),
])
def test_what_is_remembered_is_read_as_far_as_the_deck_still_offers_it(deck, stored, kinds):
    assert DeckChoice.remembered(deck, stored).kinds() == kinds


def test_the_chapters_left_out_are_remembered_by_title():
    choice = DeckChoice(make_deck("d", chapters=["One", "Two", "Two", "Four"]),
                        chapters={"presenter": {1, 3}, "after-course": {1, 2, 3, 4}})
    stored = choice.kinds()
    assert DeckChoice.remembered(choice.deck, stored).chapters == choice.chapters
    changed = make_deck("d", chapters=["New", "Four", "One", "Two", "Two"])        # moved, and one added: it is in
    assert DeckChoice.remembered(changed, stored).chapters == {"presenter": {1, 3, 5}, "after-course": {1, 2, 3, 4, 5}}
    left = make_deck("d", chapters=["Four"])                                        # nothing taken is left
    assert DeckChoice.remembered(left, [k for k in stored if "after-course" not in k]).kinds() == ["instructor"]


def test_enter_compiles_and_ticks_nothing_else(sheet, qapp):
    accepted = []
    sheet.accepted.connect(lambda: accepted.append(sorted(c.deck.name for c in sheet.chosen())))
    for target in (lambda: sheet.list, lambda: sheet.panel.whole_boxes["presenter"],
                   lambda: sheet.panel.pickers["presenter"].list):
        sheet.show()
        sheet.panel.chapter_boxes["presenter"].setChecked(True)
        target().setFocus()
        QTest.keyClick(target(), Qt.Key.Key_Return)
    assert accepted == [["course"]] * 3


def test_unticking_a_version_of_an_unticked_deck_leaves_the_deck_out(sheet):
    choice = sheet.choices[deck_key(OTHER)]
    choice.whole.update({"instructor", "presenter"})
    choice.set_chapters("after-course", {1, 2})
    sheet.list.setCurrentItem(sheet.rows[deck_key(OTHER)][0])
    sheet.panel.whole_boxes["presenter"].setChecked(False)
    tick_chapter(sheet, "after-course", 0, False)
    assert sheet.ticked == {deck_key(COURSE)}
    tick_chapter(sheet, "after-course", 0, True)
    assert sheet.ticked == {deck_key(COURSE), deck_key(OTHER)}


def test_showing_a_deck_with_chapters_opens_no_stray_windows(sheet, qapp):
    sheet.choices[deck_key(OTHER)].set_chapters("instructor", {1, 2})
    sheet.show()

    class Watch(QObject):
        shown: list = []

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                self.shown.append(obj)
            return False
    watch = Watch()
    qapp.installEventFilter(watch)
    try:
        sheet.list.setCurrentItem(sheet.rows[deck_key(OTHER)][0])
    finally:
        qapp.removeEventFilter(watch)
    assert watch.shown == [] and sheet.panel.expanders["instructor"].isVisible()


# -- in the window -----------------------------------------------------------------

@pytest.fixture
def run(qapp, monkeypatch):
    """run(change, accept=True): the command, with `change(sheet)` for the user; run.jobs, run.made."""
    monkeypatch.setattr(window_module, "scan_decks", lambda _ctx: DECKS)
    window = build_window(monkeypatch)
    stored: dict = {}
    monkeypatch.setattr(compile_actions.app_settings, "get", lambda _p, key, default=None: stored.get(key, default))
    monkeypatch.setattr(compile_actions.app_settings, "set", lambda _p, key, value: stored.update({key: value}))

    def run(change=lambda _sheet: None, accept=True):
        def fake_exec(sheet):
            change(sheet)
            return accept
        monkeypatch.setattr(ChooseCompileSheet, "exec", fake_exec)
        window.topbar.command.emit("compile:choose")

    run.window, run.jobs, run.made, run.stored, run.starts = window, [], [], stored, True
    monkeypatch.setattr(compile_actions, "compile_jobs", lambda _w, jobs: run.jobs.append(jobs) or run.starts)
    monkeypatch.setattr(deck_actions, "generate_deck_transcript",
                        lambda _w, deck, version, quiet=False: run.made.append((deck.name, version, quiet)) or True)
    window.state.set_deck(COURSE)
    return run


def test_one_run_for_all_decks_then_the_transcripts_and_the_versions_are_remembered(run):
    def change(sheet):
        assert "old" not in {choice.deck.name for choice in sheet.choices.values()}
        sheet.panel.chapter_boxes["during-course"].setChecked(True)
        tick_chapter(sheet, "during-course", 1, False)
        sheet.panel.transcript_boxes["during-course"].setChecked(True)
        tick_deck(sheet, TALK)
        sheet.panel.whole_boxes["presenter"].setChecked(True)
    run(change)
    assert [job.jobname for job in order_jobs(run.jobs[0])] == [
        "talk-instructor-presenter", "course-instructor", "talk-instructor", "course-during-course-01-C1",
        "course-during-course-03-C3"]
    assert len(run.jobs) == 1 and run.made == [("course", "during-course", True)]
    assert {job.language for job in run.jobs[0] if job.deck is COURSE} == {run.window.state.language}

    seen = []
    run(lambda sheet: seen.append((sorted(c.deck.name for c in sheet.chosen()), job_names(sheet),
                                   sheet.choices[deck_key(TALK)].kinds())), accept=False)
    assert seen == [(["course"], ["course-instructor", *(f"course-during-course-0{i}-C{i}" for i in (1, 3))],
                     ["instructor", "presenter"])]                   # chapter 2 stays left out, TALK is remembered
    assert len(run.jobs) == 1                                        # canceled


def test_transcripts_alone_start_no_run_and_a_run_that_does_not_start_writes_none(run):
    def transcripts_only(sheet):
        sheet.panel.whole_boxes["instructor"].setChecked(False)
        sheet.panel.transcript_boxes["after-course"].setChecked(True)
    run(transcripts_only)
    assert run.jobs == [] and run.made == [("course", "after-course", True)]
    run.starts = False
    run(lambda sheet: sheet.panel.whole_boxes["instructor"].setChecked(True))
    assert len(run.jobs) == 1 and len(run.made) == 1


def test_an_open_archived_deck_is_offered_and_a_running_compile_refuses_the_dialog(run, monkeypatch):
    run.window.state.set_deck(OLD)
    run()
    assert [job.jobname for job in run.jobs[0]] == ["old-instructor"]
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    monkeypatch.setattr(type(run.window.compile), "running", property(lambda _self: True))
    run(lambda _sheet: pytest.fail("opened"))
    assert len(told) == 1 and len(run.jobs) == 1
