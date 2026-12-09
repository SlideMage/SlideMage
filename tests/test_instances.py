# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""One SlideMage per project (instances.py): the claim, seen from another process, the wait of a restart, the
"raise" request, the project picker that refuses a project open elsewhere, and the update helper that waits for
every window of the installation."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QPushButton

from slidemage import instances, project, updater
from slidemage.ui.dialogs.open_project import OpenProjectSheet

HOLDER = """
import sys
from pathlib import Path
from slidemage import instances, project
project.config_dir = lambda: Path(sys.argv[1])
assert instances.claim(Path(sys.argv[2]))
print("ready", flush=True)
sys.stdin.readline()
"""


@pytest.fixture(autouse=True)
def config(monkeypatch, tmp_path):
    folder = tmp_path / "config"
    monkeypatch.setattr(project, "config_dir", lambda: folder)
    yield folder
    instances._release_all()


@pytest.fixture
def holder(config):
    """Start another process that claims a project and holds it until its input closes."""
    started = []

    def start(root: Path) -> subprocess.Popen:
        proc = subprocess.Popen([sys.executable, "-c", HOLDER, str(config), str(root)], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, text=True)
        assert proc.stdout.readline().strip() == "ready"
        started.append(proc)
        return proc

    yield start
    for proc in started:
        if proc.poll() is None:
            proc.stdin.close()
            proc.wait(timeout=30)


def make_project(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / project.MARKER).write_text('"id"\r\n', encoding="utf-8")
    return root


def end(proc: subprocess.Popen) -> None:
    proc.stdin.close()
    proc.wait(timeout=30)


def test_a_project_no_other_slidemage_has_is_claimed(tmp_path):
    root = make_project(tmp_path / "talk")
    assert not instances.open_elsewhere(root)
    assert instances.claim(root)
    assert instances.claim(root)                      # its own claim again: still this process's
    assert not instances.open_elsewhere(root)         # this process is no "elsewhere"
    assert instances.others() == []


def test_a_project_another_slidemage_has_is_refused_until_it_ends(tmp_path, holder):
    root = make_project(tmp_path / "talk")
    proc = holder(root)
    assert instances.open_elsewhere(root)
    assert not instances.claim(root)
    other = instances.holder(root)
    assert other is not None and other.pid == proc.pid and other.root == root.resolve()
    assert other.executable == sys.executable and other.server == instances.server_name(proc.pid)
    assert [i.pid for i in instances.others()] == [proc.pid]
    assert [i.pid for i in instances.others(sys.executable)] == [proc.pid]
    assert instances.others("elsewhere/SlideMage.exe") == []     # another installation's windows are not waited for
    assert instances.claim(make_project(tmp_path / "other"))     # a different project opens beside it
    end(proc)                                                    # the OS lock goes with the process
    assert not instances.open_elsewhere(root)
    assert instances.claim(root)


def test_a_restart_waits_for_the_process_it_restarts_from_and_no_other(tmp_path, holder):
    root = make_project(tmp_path / "talk")
    proc = holder(root)
    started = time.monotonic()
    assert not instances.claim(root, wait_for=proc.pid + 1)      # someone else's window: ask at once
    assert time.monotonic() - started < 5
    threading.Timer(1.0, end, (proc,)).start()
    assert instances.claim(root, wait_for=proc.pid)              # the restarting window: wait for it to go


def test_the_restart_variable_is_read_once(monkeypatch):
    monkeypatch.setenv(instances.RELAUNCH_ENV, "4242")
    assert instances.relaunch_wait() == 4242
    assert instances.RELAUNCH_ENV not in os.environ
    assert instances.relaunch_wait() is None


def test_relaunch_names_this_process_to_the_new_one(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(project.subprocess, "Popen", lambda argv, env: calls.append(env))
    monkeypatch.setattr(project, "save_last_project", lambda root: None)
    project.relaunch_with_project(tmp_path)
    assert calls[0][instances.RELAUNCH_ENV] == str(os.getpid())


def test_a_raise_request_reaches_the_window(qapp):
    raised = []
    server = instances.serve(lambda: raised.append(True))
    assert server is not None
    try:
        socket = QLocalSocket()
        socket.connectToServer(instances.server_name())
        assert socket.waitForConnected(2000)
        socket.write(instances.RAISE)       # both ends in this process: the event loop carries it
        deadline = time.monotonic() + 5
        while not raised and time.monotonic() < deadline:
            qapp.processEvents()
        assert raised == [True]
        socket.disconnectFromServer()
    finally:
        server.close()


SERVING_HOLDER = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QTimer
from slidemage import instances, project
project.config_dir = lambda: Path(sys.argv[1])
app = QCoreApplication([])
assert instances.claim(Path(sys.argv[2]))
server = instances.serve(lambda: (print("raised", flush=True), app.quit()))
print("ready", flush=True)
QTimer.singleShot(30000, app.quit)
app.exec()
"""


def test_go_to_that_window_raises_the_other_slidemage(tmp_path, config, qapp):
    root = make_project(tmp_path / "talk")
    proc = subprocess.Popen([sys.executable, "-c", SERVING_HOLDER, str(config), str(root)], stdout=subprocess.PIPE,
                            text=True)
    try:
        assert proc.stdout.readline().strip() == "ready"
        assert instances.bring_forward(root)
        assert proc.stdout.readline().strip() == "raised"
    finally:
        proc.wait(timeout=30)


def test_raising_a_project_nobody_has_open_does_nothing(tmp_path, qapp):
    assert not instances.bring_forward(make_project(tmp_path / "talk"))


# -- the project picker ----------------------------------------------------------------------------

def button(sheet, text):
    return next(b for b in sheet.findChildren(QPushButton) if b.text() == text)


def test_the_picker_refuses_a_project_open_in_another_window(tmp_path, holder, qapp):
    taken, free = make_project(tmp_path / "taken"), make_project(tmp_path / "free")
    for folder in (free, taken):
        project.save_last_project(folder)
    holder(taken)
    sheet = OpenProjectSheet(blocked=taken)
    rows = {row.status.name: row for row in sheet.rows}
    assert rows["taken"].chip.text() == "open in another window" and not rows["taken"].isEnabled()
    assert rows["free"].isEnabled()
    sheet.choose(taken)                                   # e.g. through "Open folder…"
    assert sheet.chosen is None and not sheet.notice.isHidden()
    assert "already open in another SlideMage window" in sheet.notice.text()
    sheet.choose(free)
    assert sheet.chosen == free.resolve()


def test_go_to_that_window(tmp_path, qapp):
    sheet = OpenProjectSheet(blocked=make_project(tmp_path / "taken"))
    button(sheet, "Go to that window").click()
    assert sheet.switch_requested and sheet.chosen is None


def test_the_window_picker_keeps_its_own_project_choosable(tmp_path, qapp):
    current = make_project(tmp_path / "current")
    project.save_last_project(current)
    assert instances.claim(current)
    sheet = OpenProjectSheet(current=current)
    assert sheet.rows[0].chip.text() == "open now"
    assert not any(b.text() == "Go to that window" for b in sheet.findChildren(QPushButton))


# -- the update helper -----------------------------------------------------------------------------

def test_the_update_helper_waits_for_every_window(tmp_path):
    install, staging = tmp_path / "SlideMage-folder", tmp_path / "SlideMage-folder.update"
    _name, text = updater.swap_script(install, staging, "SlideMage.exe", (4242, 4343), None, windows=True)
    assert "PID eq 4242" in text and "PID eq 4343" in text and text.index("4242") < text.index("4343")
    assert "goto wait0" in text and "goto wait1" in text
    _name, text = updater.swap_script(install, staging, "SlideMage", (4242, 4343), None, windows=False)
    assert "kill -0 4242" in text and "kill -0 4343" in text


@pytest.mark.skipif(os.name != "nt", reason="runs the Windows helper")
def test_the_windows_helper_with_several_windows_really_swaps(tmp_path):
    install, staging = tmp_path / "SlideMage-folder", tmp_path / "SlideMage-folder.update"
    for folder, content in ((install, b"old"), (staging, b"new")):
        folder.mkdir()
        (folder / "SlideMage.exe").write_bytes(content)
    name, text = updater.swap_script(install, staging, "SlideMage.exe", (2_999_999, 2_999_998), None,
                                     windows=True)    # no such processes
    script = tmp_path / name
    script.write_text(text, encoding="utf-8", newline="")
    assert updater.start_helper(script).wait(timeout=60) == 0
    assert (install / "SlideMage.exe").read_bytes() == b"new"
