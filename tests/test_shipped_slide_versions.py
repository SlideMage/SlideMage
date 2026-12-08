# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""SlideMage never ships a slide with unsaved changes (user 2026-12-08): every slide it copies into projects (the
manual and the workshop deck, example/slides) is a version, so its \\setSlideVersion line has no "+". A "+" shows the
read-only manual's slide as edited in the user's project, with an Update version offer no one can act on (1.3.0
shipped 41 such slides). Before a release, make each changed slide a version (Update version in the app)."""
from __future__ import annotations

import re
from pathlib import Path

SLIDES = Path(__file__).resolve().parents[1] / "example" / "slides"
CHANGED_RE = re.compile(r"\\setSlideVersion\{\d+-\d+-\d+\+\}")


def test_every_shipped_slide_is_a_version_without_unsaved_changes():
    current = sorted(SLIDES.glob("*-current.tex"))
    assert current, f"no slides found in {SLIDES}"
    changed = [path.name for path in current if CHANGED_RE.search(path.read_text(encoding="utf-8"))]
    assert not changed, ("These shipped slides have changes since their last version (a \"+\" on the "
                         "\\setSlideVersion line); make each a version before shipping:\n  " + "\n  ".join(changed))
