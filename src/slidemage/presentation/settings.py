# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The presentation options (plan 4.11), kept per user and machine (ui/layout_settings.py, outside the project)
under one key: the layout and the screens depend on the presenter's computer, not on the deck. Every field has
a default, so presenting works with the settings page never opened."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

from ..ui import layout_settings

SETTINGS_KEY = "presentation"
TIMER_END, TIMER_DURATION = "end", "duration"
# The colors that were the defaults until v0.14.21. save() writes every field, so anyone who saved any setting has
# them in layout.json as if chosen; load() reads exactly these values as the current defaults.
OLD_DEFAULTS = {"laser_color": "#ff2020", "pen_color": "#c0ffd400"}


@dataclass
class PresentationSettings:
    profile: str = "Current large"     # layout.profile_named also accepts "Next large, clock", its name in v0.14.16-v0.14.20
    laser_color: str = "#ff0000"
    laser_size: float = 0.02           # the dot's radius, as a fraction of the slide height
    pen_color: str = "#ff0055ff"       # opaque blue (ARGB, as QColor.name(HexArgb) writes it)
    pen_width: float = 0.012           # fraction of the slide height
    eraser_size: float = 0.02          # the eraser circle's radius, as a fraction of the slide height
    confirm_links: bool = True
    offer_resume: bool = True          # ask to continue where the last talk on this deck stopped
    audience_screen: str = ""          # ScreenInfo.key; "" is automatic
    timer_mode: str = TIMER_END
    timer_duration_minutes: int = 45
    timer_start_on_navigation: bool = True
    timer_flash: bool = True
    timer_warn: bool = True
    clock_format: str = "system"       # "system", "12" or "24"
    find_in_notes: bool = True         # Find (Ctrl+F) also searches the notes of a presenter PDF

    @classmethod
    def load(cls) -> "PresentationSettings":
        stored = layout_settings.get(SETTINGS_KEY, {})
        stored = stored if isinstance(stored, dict) else {}
        settings = cls()
        for field in fields(cls):
            value = stored.get(field.name)
            if isinstance(value, type(getattr(settings, field.name))) and value != OLD_DEFAULTS.get(field.name):
                setattr(settings, field.name, value)
        return settings

    def save(self) -> None:
        layout_settings.set(SETTINGS_KEY, asdict(self))
