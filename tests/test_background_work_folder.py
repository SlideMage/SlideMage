# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The disk limit holds for the stored renders and the work folder of the background previews together."""
import os
import time
from types import SimpleNamespace

import pytest

from slidemage import background_renders, preview_build
from slidemage.background_renders import BackgroundRenderer
from slidemage.render_store import RenderStore
from test_render_key import ctx, store, store_render      # noqa: F401 -- ctx and store are fixtures

DECKS = ["open", "second", "third", "other"]


class Renderer(BackgroundRenderer):
    """Only what the disk limit needs: no scheduler, no planner thread."""

    def __init__(self, store: RenderStore, limit: int) -> None:      # noqa: F811
        self.store, self.limit, self.now = store, limit, 0.0
        self._clock = lambda: self.now
        self._tidied_at, self.work_bytes = None, None
        self._decks = lambda: [SimpleNamespace(name=name, archived=False) for name in DECKS]
        self._open_deck = lambda: SimpleNamespace(name="open")

    def limit_bytes(self) -> int:
        return self.limit


def fill(store, renders: dict, work: int) -> None:      # noqa: F811
    """`renders`: number per deck, 100 bytes each; `work`: number of caches, 100 bytes each."""
    for name in reversed(DECKS[1:3]):
        store.touch_deck(name)
    for deck, count in renders.items():
        for n in range(count):
            store_render(store, f"{deck}{n}", dict(unit=f"{deck}{n}", rendered_at=time.time()), decks=(deck,))
    store.db.execute("UPDATE renders SET bytes=100")
    for n in range(work):
        cache = store.work_dir / "build" / "preview-cache" / f"c{n}"
        cache.mkdir(parents=True)
        (cache / "p.pdf").write_bytes(b"x" * 99)
        (cache / "build.lock").write_bytes(b"\0")
        os.utime(cache / "build.lock", (time.time() - n * 60,) * 2)


@pytest.mark.parametrize("renders, work, kept, work_left", [
    ({"open": 2, "other": 3}, 5, 5, 500),           # all fits
    ({"open": 2, "other": 3}, 9, 5, 500),           # the folder gets what the renders leave
    ({"open": 2, "other": 9}, 9, 7, 300),           # and a quarter in any case
    ({"open": 2, "other": 9}, 1, 9, 100),           # which the renders use while the folder does not
    ({"open": 9, "second": 9}, 9, 7, 300)])         # the decks used last are no exception
def test_renders_and_work_folder_stay_within_the_limit_together(store, renders, work, kept, work_left):      # noqa: F811
    fill(store, renders, work)
    renderer = Renderer(store, 1000)
    renderer._evict()
    assert (store.count(), renderer.work_bytes) == (kept, work_left)
    assert store.total_bytes() + preview_build.work_size(store.work_dir, store.work_dir / "build") <= 1000


def test_the_work_folder_size_is_unknown_until_it_was_measured(store):      # noqa: F811
    renderer = Renderer(store, 1000)
    assert renderer.work_bytes is None and renderer._store_limit() == 1000
    renderer._evict()
    assert renderer.work_bytes == 0          # measured, and empty


def test_the_open_deck_goes_last(store):      # noqa: F811
    fill(store, {"open": 6, "second": 6, "other": 6}, 0)
    Renderer(store, 1000)._evict()
    left = [row[0] for row in store.db.execute("SELECT decks FROM renders")]
    assert sum("open" in decks for decks in left) == 6 and len(left) == 10


def test_a_full_store_renders_only_for_decks_that_fit(store):      # noqa: F811
    fill(store, {"open": 5, "second": 4, "third": 1}, 0)
    renderer = Renderer(store, 1000)
    assert renderer._store_full() and renderer._protected_decks() == {"open", "second"}
    fill_more = Renderer(store, 400)                # the open deck alone is too large: nothing is rendered in circles
    assert fill_more._store_full() and fill_more._protected_decks() == set()


def test_the_work_folder_is_looked_at_every_ten_minutes(store, monkeypatch):      # noqa: F811
    calls = []
    monkeypatch.setattr(preview_build, "prune_unused", lambda root, build, days: calls.append(days))
    renderer = Renderer(store, 1000)
    for now, looks in ((0, 1), (background_renders.TIDY_SECONDS - 1, 1), (background_renders.TIDY_SECONDS, 2)):
        renderer.now = now
        renderer._evict()
        assert calls == [preview_build.WORK_DAYS] * looks
