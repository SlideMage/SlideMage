# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The planner tidies the work folder of the background previews: by age, and by the disk limit."""
from types import SimpleNamespace

import pytest

from slidemage import background_renders, preview_build
from slidemage.background_renders import BackgroundRenderer


@pytest.mark.parametrize("stored, allowed", [(0, 1000), (600, 400), (1000, 250), (5000, 250)])
def test_the_work_folder_gets_what_the_renders_leave_and_a_quarter_at_least(tmp_path, monkeypatch, stored, allowed):
    calls, now = [], [0.0]
    monkeypatch.setattr(preview_build, "prune_unused", lambda root, build, days: calls.append((root, build, days)))
    monkeypatch.setattr(preview_build, "trim", lambda root, build, limit: calls.append(limit))
    renderer = SimpleNamespace(_clock=lambda: now[0], _tidied_at=None, limit_bytes=lambda: 1000,
                               store=SimpleNamespace(work_dir=tmp_path, total_bytes=lambda: stored))
    BackgroundRenderer._tidy_work_folder(renderer)
    assert calls == [(tmp_path, tmp_path / "build", 40), allowed]
    now[0] = background_renders.TIDY_SECONDS - 1
    BackgroundRenderer._tidy_work_folder(renderer)
    assert len(calls) == 2
    now[0] += 1
    BackgroundRenderer._tidy_work_folder(renderer)
    assert len(calls) == 4
