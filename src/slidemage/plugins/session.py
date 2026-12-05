# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugins loaded in this process.

ui/app.main loads them once, before the window exists; the window, the menus and the sheets read them from here
instead of being handed the list through every constructor. Empty (no plugins) until set_loaded() is called, which
is also how the tests install a fixture plugin. A plugin installed while SlideMage runs is loaded then and added
(add); on_change tells the parts that show contributions (the preview's tool row, the command palette).
"""
from __future__ import annotations

import logging
from typing import Callable

from .loader import LoadedPlugin

log = logging.getLogger(__name__)

_loaded: list[LoadedPlugin] = []
_listeners: list[Callable[[], None]] = []


def loaded() -> list[LoadedPlugin]:
    """Every discovered plugin with its state; only those in state "loaded" contribute anything."""
    return _loaded


def active() -> list[LoadedPlugin]:
    """The plugins that loaded and so contribute commands, tabs and boxes."""
    return [p for p in _loaded if p.state == "loaded"]


def set_loaded(plugins: list[LoadedPlugin]) -> None:
    global _loaded
    _loaded = list(plugins)
    _changed()


def add(plugin: LoadedPlugin) -> None:
    """A plugin loaded while SlideMage runs (one installed now): it joins the list, replacing an entry of the same id
    that did not load (a failed or disabled one), and the listeners are told."""
    global _loaded
    _loaded = [p for p in _loaded if p.id != plugin.id] + [plugin]
    _changed()


def on_change(callback: Callable[[], None]) -> Callable[[], None]:
    """Call `callback()` whenever the list changes; returns the function that stops it."""
    _listeners.append(callback)

    def stop() -> None:
        if callback in _listeners:
            _listeners.remove(callback)
    return stop


def _changed() -> None:
    for callback in list(_listeners):
        try:
            callback()
        except Exception:
            log.exception("a listener of the plugin list failed")
