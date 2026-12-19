# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""Serialize preview raster requests through reusable child processes.

The module-level functions use a small pool of children (the Preview's, the chat's, the batches'): a request takes
a free one, a second child starts only when every one is busy, up to POOL_SIZE, so renders that run several at once
(parallel_runs) do not queue for one child. `_shared` is the first. A `RasterClient` of its own is a child with a lock
of its own: background rendering (background_renders.py) uses one so that it never makes a foreground raster wait.
"""

from __future__ import annotations

import atexit
import base64
import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager

from .processes import no_console_kwargs

REQUEST_TIMEOUT = 15.0
LAYOUT_TIMEOUT = 300.0      # reading the text and drawings of every page of a deck
CLOSE_GRACE = 2.0           # how long closing lets a pending request or the child end by itself

_clients: list[RasterClient] = []     # every client of this process (atexit keeps them alive anyway)
_quitting = threading.Event()


class RasterClient:
    """One raster child process and the lock that serializes requests to it."""

    subprocess = subprocess     # the module, patched by tests through the instance
    REQUEST_TIMEOUT = REQUEST_TIMEOUT

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._process = None
        self._expire = None     # ends the pending request as timed out
        _clients.append(self)
        atexit.register(self.close)

    def hurry(self) -> None:
        """Give the pending request, if any, CLOSE_GRACE more before its child is killed. Does not block."""
        expire = self._expire
        if expire is None:
            return

        def end():
            if self._expire is expire:      # still the same request
                expire()

        timer = threading.Timer(CLOSE_GRACE, end)
        timer.daemon = True
        timer.start()

    def close(self) -> None:
        """End the child. A pending request is not waited for beyond CLOSE_GRACE: its child is killed, which
        ends it with a RuntimeError."""
        while not self._lock.acquire(timeout=CLOSE_GRACE):
            process = self._process
            if process is not None:
                try:
                    process.kill()
                except OSError:
                    pass
        try:
            process, self._process = self._process, None
            if process is None:
                return
            try:
                process.stdin.close()
                process.wait(timeout=CLOSE_GRACE)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait()
            finally:
                process.stdout.close()
        finally:
            self._lock.release()

    def render(self, data, sizes, full_size, raw=None):
        request = dict(pdf=base64.b64encode(data).decode("ascii"), sizes=sizes, full_size=full_size)
        if raw is not None:
            request["raw"] = str(raw)
        response = self.ask(request, "Cannot prepare preview images", 0 if raw is not None else len(sizes))
        return response["raw"] if raw is not None else tuple(response["images"])

    def read_document(self, path, op, start=1, count=1, dpi=110, width=None, out=None):
        """Ask the child to read a file for the chat (ops of preview_raster.document): the response with
        "count", and "texts" (str) or "images" (PNG bytes). `width` (op "pdf_images" only) sets the pixel
        width of every page instead of `dpi`; op "extract_pages" writes the pages to the PDF `out`.
        RuntimeError when it cannot."""
        request = dict(op=op, path=str(path), start=start, count=count, dpi=dpi)
        if width is not None:
            request["width"] = width
        if out is not None:
            request["out"] = str(out)
        return self.ask(request, "Cannot read the file")

    def read_layout(self, path) -> list[dict]:
        """Ask the child for the text lines, images, fills and figures of every page of a PDF
        (readability_pdf.read_pages): the data of readability.Page.from_dict. RuntimeError when it cannot."""
        return self.ask(dict(op="layout", path=str(path)), "Cannot read the PDF", timeout=LAYOUT_TIMEOUT)["pages"]

    def ask(self, request, failure, expected_images=None, timeout=None):
        """Send one JSON request to the child (started or restarted as needed) and return its checked response."""
        if timeout is None:
            timeout = self.REQUEST_TIMEOUT
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self.close()
                frozen = getattr(sys, "frozen", False)
                command = (
                    [sys.executable, "--preview-raster"]
                    if frozen
                    else [sys.executable, "-m", "slidemage.preview_raster"]
                )
                env = dict(os.environ)
                env["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] = "1"
                env.pop("PYINSTALLER_RESET_ENVIRONMENT", None)
                kwargs = no_console_kwargs()
                self._process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    env=env,
                    **kwargs,
                )
            expired = threading.Event()
            process = self._process

            def expire():
                expired.set()
                try:
                    process.kill()
                except OSError:
                    pass

            # Killing the child unblocks both a full stdin pipe and a stalled read.
            # The timer captures this process, never a later replacement.
            self._expire = expire       # published before _quitting is read: quit() misses no request
            if _quitting.is_set():
                timeout = min(timeout, CLOSE_GRACE)
            deadline = threading.Timer(timeout, expire)
            deadline.daemon = True
            deadline.start()
            try:
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
                line = process.stdout.readline()
                if expired.is_set():
                    raise RuntimeError("Preview image request timed out")
                if not line:
                    raise RuntimeError("Preview image process exited unexpectedly")
                response = json.loads(line)
                if not isinstance(response, dict) or not isinstance(response.get("ok"), bool):
                    raise ValueError("Invalid preview image response")
                if not response["ok"]:
                    raise RuntimeError(str(response.get("error", "Rasterization failed")))
                encoded = response.get("images")
                if not isinstance(encoded, list) or not all(isinstance(item, str) for item in encoded):
                    raise ValueError("Invalid preview image payload")
                images = [base64.b64decode(image, validate=True) for image in encoded]
                if any(not item.startswith(b'\x89PNG\r\n\x1a\n') for item in images):
                    raise ValueError("Invalid preview PNG payload")
                if expected_images is not None and len(images) != expected_images:
                    raise RuntimeError("Incomplete preview image response")
                response["images"] = images
                return response
            except (OSError, ValueError, KeyError, RuntimeError, TypeError) as exc:  # noqa: F841 -- original error is used when not timed out
                self.close()
                if expired.is_set():
                    exc = RuntimeError("Preview image request timed out")
                raise RuntimeError(f"{failure}: {exc}") from exc
            finally:
                self._expire = None
                deadline.cancel()


_shared = RasterClient()
POOL_SIZE = max(1, min(4, (os.cpu_count() or 2) // 6))     # 4 on 24 cores: PDF to PNG is quick beside LaTeX


class RasterPool:
    """Up to `size` raster children: a request takes a free one, starts another while all are busy, else waits."""

    def __init__(self, first: RasterClient, size: int) -> None:
        self._clients, self._busy, self.size = [first], set(), max(1, size)
        self._cond = threading.Condition()

    @contextmanager
    def lease(self):
        with self._cond:
            while True:
                free = next((c for c in self._clients if c not in self._busy), None)
                if free is None and len(self._clients) < self.size:
                    free = RasterClient()
                    self._clients.append(free)
                if free is not None:
                    break
                self._cond.wait()
            self._busy.add(free)
        try:
            yield free
        finally:
            with self._cond:
                self._busy.discard(free)
                self._cond.notify()

    def close(self) -> None:
        with self._cond:
            clients = list(self._clients)
        for client in clients:
            client.close()


_pool = RasterPool(_shared, POOL_SIZE)


def close():
    _pool.close()


def quit():
    """The application is quitting and will wait for its threads: from now on no raster request, pending or new,
    takes longer than CLOSE_GRACE. Quick ones still succeed. Does not block."""
    _quitting.set()
    for client in list(_clients):
        client.hurry()


def render(data, sizes, full_size, raw=None):
    with _pool.lease() as client:
        return client.render(data, sizes, full_size, raw)


def read_document(path, op, start=1, count=1, dpi=110, width=None, out=None):
    with _pool.lease() as client:
        return client.read_document(path, op, start, count, dpi, width, out)


def read_layout(path) -> list[dict]:
    with _pool.lease() as client:
        return client.read_layout(path)


def page_sizes(path) -> list[tuple[float, float]]:
    """Every page's (width, height) of the PDF at `path`, in PDF points (1/72 in), read in the raster child.
    RuntimeError when it cannot. Blocks: call it from a worker."""
    with _pool.lease() as client:
        sizes = client.ask(dict(op="page_sizes", path=str(path)), "Cannot read the PDF")["sizes"]
    return [(float(width), float(height)) for width, height in sizes]


def page_layout(path) -> list[tuple[tuple[float, float], tuple, tuple]]:
    """Every page's ((width, height), words, images) of the PDF at `path`: its size in PDF points, its words as
    (x0, y0, x1, y1, text) from the top-left (page_words.RawWord) and its images as (x0, y0, x1, y1, width, height), the
    last two the image file's own size (page_images.RawImage), both in the order they were typeset. Read in the raster
    child. RuntimeError when it cannot. Blocks: call it from a worker."""
    with _pool.lease() as client:
        found = client.ask(dict(op="page_layout", path=str(path)), "Cannot read the PDF")
    return [((float(width), float(height)),
             tuple((float(a), float(b), float(c), float(d), str(text)) for a, b, c, d, text in words),
             tuple(tuple(float(value) for value in image) for image in images))
            for (width, height), words, images in zip(found["sizes"], found["words"], found["pictures"])]


def media_sizes(paths) -> list[list[list[float]]]:
    """For each image file of `paths` its pages' own (width, height): a bitmap's pixels, a PDF's points; [] for one that
    cannot be read. Read in the raster child. RuntimeError when that fails. Blocks: call it from a worker."""
    with _pool.lease() as client:
        return client.ask(dict(op="media_sizes", path="", paths=[str(path) for path in paths]),
                          "Cannot read the image files")["sizes"]


def _ask(request, failure, expected_images=None, timeout=None):
    with _pool.lease() as client:
        return client.ask(request, failure, expected_images, timeout)
