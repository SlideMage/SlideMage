# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""One SlideMage per project: which projects are open in a SlideMage on this computer, and by which process.

A process holds one project (switching projects restarts it), so two SlideMages side by side are how two projects
are open at once, and that stays possible. The same project twice is not: each window's autosave raised the other's
"changed on disk" bar, both rendered the same decks into the same .build/, and the project's settings went to the
last writer (2026-12-09). So a process claims its project before its window opens (claim()); when another holds it,
cli.py shows the project picker instead, which refuses every project open elsewhere and offers to bring that window
to the front (bring_forward()).

The claim is an OS lock (filelock.build_lock) on <config>/instances/<project id>.lock, held for the life of the
process, so a crash releases it as well. Beside it, <project id>.json says which process holds it and the name of
the local server it listens on for "raise" (serve()); it is only believed while the lock is held. A restart on the
same project (relaunch_with_project: an update, new plugins) starts the new process before the old one has ended;
RELAUNCH_ENV names the old one, and the new one waits for its claim to go (RELAUNCH_WAIT_S) instead of
asking.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import project
from .filelock import build_lock

RELAUNCH_ENV = project.RELAUNCH_ENV
RELAUNCH_WAIT_S = 60.0
RAISE = b"raise\n"
_POLL_S = 0.2
_CONNECT_MS = 1000

_log = logging.getLogger("slidemage.instances")
_held: dict[str, ExitStack] = {}     # project id -> the open lock of a project this process holds


@dataclass(frozen=True)
class Instance:
    """Another SlideMage on this computer: its project, process id, local server and program (sys.executable)."""
    root: Path
    pid: int
    server: str
    executable: str = ""


def _folder() -> Path:
    return project.config_dir() / "instances"


def _lock_path(key: str) -> Path:
    return _folder() / f"{key}.lock"


def _info_path(key: str) -> Path:
    return _folder() / f"{key}.json"


def server_name(pid: Optional[int] = None) -> str:
    return f"slidemage-{os.getpid() if pid is None else pid}"


def claim(root: Path, *, wait_for: Optional[int] = None) -> bool:
    """Make `root` this process's project: True when no other SlideMage has it open (this one then holds it until it
    ends), False when one has. While the one that has it is process `wait_for` (the SlideMage that restarted into
    this one, see relaunch_wait()), waits up to RELAUNCH_WAIT_S for it to end. A config folder SlideMage cannot write
    to does not stop it: True, unclaimed."""
    key = project.project_id(root)
    if key in _held:
        return True
    stack = ExitStack()
    deadline = time.monotonic() + RELAUNCH_WAIT_S
    try:
        while not stack.enter_context(build_lock(_lock_path(key), blocking=False)):
            stack.close()
            other = _read_info(key)
            if wait_for is None or other is None or other.pid != wait_for or time.monotonic() >= deadline:
                return False
            time.sleep(_POLL_S)
    except OSError as exc:
        stack.close()
        _log.warning("could not claim %s (%s); opening it without the one-window check", root, exc)
        return True
    _held[key] = stack
    try:
        _info_path(key).write_text(json.dumps({"root": str(Path(root).resolve()), "pid": os.getpid(),
                                               "server": server_name(), "executable": sys.executable}),
                                   encoding="utf-8")
    except OSError as exc:
        _log.warning("could not record the claim of %s: %s", root, exc)
    return True


def release(root: Path) -> None:
    """Give up the claim of `root` (a process that ends releases it anyway, see _release_all)."""
    _release(project.project_id(root))


def _release(key: str) -> None:
    stack = _held.pop(key, None)
    if stack is not None:
        try:
            _info_path(key).unlink()
        except OSError:
            pass
        stack.close()


@atexit.register
def _release_all() -> None:
    """While Python still can: the OS would drop the lock anyway, but unlocking from the lock's generator during
    interpreter shutdown fails with an ImportError on stderr."""
    for key in list(_held):
        _release(key)


def relaunch_wait() -> Optional[int]:
    """The process that restarted into this one (relaunch_with_project), for claim(wait_for=...); None when this one
    was started otherwise. The variable is taken out, so programs this one starts do not inherit it."""
    value = os.environ.pop(RELAUNCH_ENV, "")
    return int(value) if value.isdigit() else None


def _is_held_elsewhere(key: str) -> bool:
    if key in _held:
        return False
    path = _lock_path(key)
    if not path.exists():
        return False
    try:
        with build_lock(path, blocking=False) as acquired:
            return not acquired
    except OSError:
        return False


def open_elsewhere(root: Path) -> bool:
    """Whether another SlideMage on this computer has the project at `root` open."""
    return _is_held_elsewhere(project.project_id(root))


def _read_info(key: str) -> Optional[Instance]:
    try:
        data = json.loads(_info_path(key).read_text(encoding="utf-8"))
        return Instance(Path(data["root"]), int(data["pid"]), str(data["server"]), str(data.get("executable", "")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def holder(root: Path) -> Optional[Instance]:
    """The other SlideMage that has `root` open, if one does and it says so."""
    key = project.project_id(root)
    return _read_info(key) if _is_held_elsewhere(key) else None


def others(executable: Optional[str] = None) -> list[Instance]:
    """Every other SlideMage running on this computer with a project, as far as their claims say; with
    `executable`, only those running that program (the same installation)."""
    found = []
    try:
        locks = sorted(_folder().glob("*.lock"))
    except OSError:
        return found
    for lock in locks:
        if _is_held_elsewhere(lock.stem):
            info = _read_info(lock.stem)
            if info is not None and info.pid != os.getpid() and executable in (None, info.executable):
                found.append(info)
    return found


def bring_forward(root: Path) -> bool:
    """Ask the SlideMage that has `root` open to bring its window to the front: True when it took the request."""
    from PySide6.QtNetwork import QLocalSocket

    other = holder(root)
    if other is None:
        return False
    if os.name == "nt":
        try:    # this process has the foreground (the user just started it): let the other take it
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(other.pid)
        except (OSError, AttributeError):
            pass
    socket = QLocalSocket()
    socket.connectToServer(other.server)
    if not socket.waitForConnected(_CONNECT_MS):
        return False
    socket.write(RAISE)
    sent = socket.waitForBytesWritten(_CONNECT_MS)
    socket.disconnectFromServer()
    return sent


def serve(on_raise: Callable[[], None], parent=None):
    """Listen for bring_forward() of other SlideMages and call `on_raise` for each; the QLocalServer (keep it alive,
    e.g. by `parent`), or None when it could not listen."""
    from PySide6.QtNetwork import QLocalServer

    server = QLocalServer(parent)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    name = server_name()
    QLocalServer.removeServer(name)     # a socket file left by a crashed process of the same id (not Windows)
    if not server.listen(name):
        _log.warning("could not listen as %s: %s", name, server.errorString())
        return None

    def connected():
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            socket.setParent(server)

            def read(socket=socket):
                if RAISE.strip() in bytes(socket.readAll()):
                    on_raise()
                socket.disconnectFromServer()
            socket.readyRead.connect(read)
            socket.disconnected.connect(socket.deleteLater)

    server.newConnection.connect(connected)
    return server
