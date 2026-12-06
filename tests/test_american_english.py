# SPDX-FileCopyrightText: 2026 Stefan Palan
# SPDX-License-Identifier: GPL-3.0-or-later
"""The project is written in American English (user, 2026-12-06): no British spelling in tracked files."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_no_british_spelling():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "check_american_english.py")], cwd=ROOT,
                         capture_output=True, text=True)
    assert out.returncode == 0, "British spelling found (fix it, or allow it in .american-english-allow):\n" + out.stdout[-3000:]
