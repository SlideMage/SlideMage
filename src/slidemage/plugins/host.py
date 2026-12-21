# SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
# SPDX-License-Identifier: GPL-3.0-or-later
"""The real Host: the services behind slidemage.plugin_api.Host, one object per plugin.

PluginHost is a Registrar (it records the add_* calls) plus everything a plugin calls: its own cache folder and
settings, background work, the deck edits, reading slides, opening URLs, logging. The calls that need a window
(Page, Field, caption, open_deck_settings, open_slide, show_message) go to a HostUi; step 6 implements it on the main window. Without a
HostUi they raise RuntimeError("no window").
"""
from __future__ import annotations

import json
import logging
import threading
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, Protocol, TypeVar
from urllib.parse import urlparse

from .. import (alt_images, app_settings, deck_editor, deck_scan, diagnostics, languages, open_path, plugin_api, project,
               slide_ids, slide_language, slide_source, slide_versioning, transcript)
from ..deck_scan import Deck as CoreDeck
from ..fileio import StaleFileError as CoreStaleFileError
from ..fileio import Edits, JsonStore, PartialWriteError, read_text_exact, write_texts
from ..project import ProjectContext
from ..slide_protection import manual_reason, protected_problem, slide_kind
from .credentials import PluginCredentials
from .manifest import Manifest
from . import slide_reader
from .registry import Registrar

T = TypeVar("T")
# Host.log's levels, by name, as plugins pass them.
_LOG_LEVELS = {"debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}


class HostUi(Protocol):
    """What the main window offers a plugin host (step 6)."""

    def try_start_route_task(self, route_id: str, label: str, owner: object) -> bool: ...
    def end_route_task(self, route_id: str, owner: object) -> None: ...
    def open_deck_settings(self, deck: plugin_api.Deck, tab: str | None = None) -> None: ...
    def open_slide(self, path: Path) -> None:
        """Show the slide file at `path` in the editor (the Source view)."""
    def Page(self) -> Any: ...
    def Field(self, label: str, widget: Any) -> Any: ...
    def caption(self, text: str, tone: str = "") -> Any: ...
    def show_message(self, text: str, error: bool = False) -> None: ...
    def deck_edit_blocker(self, path: Path) -> str | None:
        """Why a plugin may not edit the deck at `path` now (a Deck settings sheet of it has unsaved changes), or
        None."""
    def after_deck_edit(self, path: Path, summary: str, entry: deck_editor.DeckUndo) -> None:
        """Refresh the deck after a plugin edit and record its committed text for Undo."""

    def track_plugin_window(self, window: Any) -> None:
        """A plugin's Window: to be asked to close before SlideMage closes."""
    def add_theme_listener(self, listener: Callable[[bool], None]) -> Callable[[], None]:
        """Call listener(dark) after a theme switch; returns the function that removes it."""

    # Optional (the host asks with getattr): the terminal's colors, what the user is looking at, the theme, and the
    # editor buffers a slide edit goes through (an ai.workspace.Workspace, None without a window of the project).
    # def terminal_tokens(self) -> Tokens
    # def focus(self) -> plugin_api.Focus
    # def dark(self) -> bool | None
    # def edit_workspace(self, ctx: ProjectContext) -> Workspace | None


# -- deck snapshot ---------------------------------------------------------------------------------------------

class DeckSnapshot:
    """A plugin_api.Deck: the deck as SlideMage last read it."""

    def __init__(self, name: str, path: Path, text: str, groups: tuple[str, ...]) -> None:
        self.name, self.path, self.text, self.groups = name, path, text, tuple(groups)

    def __repr__(self) -> str:
        return f"DeckSnapshot({self.name!r})"


def deck_snapshot(deck: CoreDeck, ctx: ProjectContext | None = None) -> plugin_api.Deck:
    """The plugin's read-only view of a scanned deck. ctx is accepted for symmetry with the host; unused."""
    return DeckSnapshot(deck.name, deck.path, deck.text, tuple(deck.groups or ()))


# -- settings --------------------------------------------------------------------------------------------------

class PluginSettings:
    """A plugin's key-value store: JSON at config_dir()/plugins/settings/<id>.json, in memory until save()."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._store = JsonStore(path, sort_keys=False)
        self._data: dict[str, Any] = self._store.read()

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        json.dumps(value)               # refuse what JSON cannot hold now, not at save()
        self._data[key] = value

    def save(self) -> None:
        self._store.write(self._data)


# -- the host --------------------------------------------------------------------------------------------------

class _RouteTaskLease:
    def __init__(self, release: Callable[[], None]) -> None:
        self._release = release

    def release(self) -> None:
        release, self._release = self._release, lambda: None
        release()

    def __enter__(self) -> _RouteTaskLease:
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.release()


def acquire_route_task(ui: HostUi, route_id: str, label: str) -> plugin_api.RouteTaskLease | None:
    """Use the same ownership and lease semantics for core and plugin work."""
    owner = object()
    if not ui.try_start_route_task(route_id, label, owner):
        return None
    return _RouteTaskLease(lambda: ui.end_route_task(route_id, owner))


class PluginHost(Registrar):
    def __init__(self, manifest: Manifest, ctx: ProjectContext, ui: HostUi | None = None) -> None:
        super().__init__(manifest)
        self.ctx = ctx
        self.ui = ui
        self._settings: PluginSettings | None = None
        self._logger = logging.getLogger(f"slidemage.plugins.{manifest.id}")

    # -- what it is given

    def cache_dir(self) -> Path:
        path = project.cache_dir() / "plugins" / self.manifest.id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def legacy_cache_dir(self) -> Path | None:
        path = project.cache_dir()
        return path if path.is_dir() else None

    def settings(self) -> PluginSettings:
        if self._settings is None:
            self._settings = PluginSettings(
                project.config_dir() / "plugins" / "settings" / f"{self.manifest.id}.json")
        return self._settings

    # -- what it calls

    def run_in_background(
        self, work: Callable[[], T], done: Callable[[T | None, BaseException | None], None],
    ) -> None:
        from ..ui.background import run_in_background
        run_in_background(lambda: work(), done, logger=self._logger)

    def insert_positions(self, deck: plugin_api.Deck) -> list[plugin_api.InsertPosition]:
        view = types.SimpleNamespace(text=deck.text, chapters=deck_scan.parse_chapters(deck.text))
        return [plugin_api.InsertPosition(p.label, p.insert_at, p.indent)
                for p in deck_editor.slide_insert_positions(view)]     # type: ignore[arg-type]

    def insert_slides(
        self, deck: plugin_api.Deck, position: plugin_api.InsertPosition, slides: list[tuple[str, str]],
        language: str,
    ) -> list[Path]:
        ctx = self.ctx
        codes = languages.project_languages(ctx).codes
        if language.upper() not in codes:
            raise ValueError(f"unknown language {language!r}: one of {', '.join(code.lower() for code in codes)}")
        self._check_editable(deck)
        if not slides:
            return []
        csv = ctx.slide_ids_csv
        before = slide_ids.read_registry(csv)
        occupied, id_length = slide_ids.occupied_ids(ctx, before), slide_ids.id_length(ctx)
        edits: Edits = {}
        ids, lines = [], []
        for id_suffix, frame in slides:
            slide_id = slide_ids.draw_slide_id(occupied, id_length)
            ids.append(slide_id)
            id_slug = f"{slide_id}-{language.upper()}-{id_suffix}"
            path = ctx.slides_dir / slide_language.current_name(id_slug)
            edits[path] = (None, _slide_source(frame))
            lines.append(position.indent + deck_editor.format_call("slide", id_slug))
        created = list(edits)
        updated = deck_editor.splice_lines(deck.text, position.insert_at, lines)
        edits[deck.path] = (deck.text, updated)
        edits[csv] = (before, slide_ids.append_ids(before, ids))
        self._check_editable(deck)
        try:
            write_texts(edits, unused_slide_ids=(ctx.slides_dir, set(ids)))
        except CoreStaleFileError as exc:
            raise plugin_api.StaleFileError(str(exc)) from exc
        except PartialWriteError as exc:
            if len(exc.written) == len(exc.restored) and isinstance(exc.__cause__, CoreStaleFileError):
                raise plugin_api.StaleFileError(str(exc)) from exc
            raise
        self._edited(deck, updated, f"Inserted {len(created)} slide(s) into {deck.name}. "
                                    f"Undo keeps the library slides and their IDs ({self.manifest.name}).")
        return created

    def edit_deck_text(self, deck: plugin_api.Deck, change: Callable[[str], str]) -> str:
        self._check_editable(deck)
        try:
            new = deck_editor.apply(deck.path, deck.text, change)
        except CoreStaleFileError as e:
            raise plugin_api.StaleFileError(str(e)) from e
        if new != deck.text:
            self._edited(deck, new, f"Edited {deck.name} ({self.manifest.name})")
        return new

    def deck_language(self, deck: plugin_api.Deck) -> str:
        return transcript.deck_language_of(deck.text).lower()

    def project_languages(self) -> list[str]:
        return list(languages.project_languages(self.ctx).lower)

    def project_root(self) -> Path:
        return self.ctx.root

    def deck_output_folder(self, deck: plugin_api.Deck, view: str = "instructor") -> Path:
        return slide_reader.output_folder(self.ctx, deck, view)

    def deck_slides(self, deck: plugin_api.Deck, view: str, language: str) -> list[plugin_api.SlideRef]:
        return slide_reader.deck_slides(self.ctx, deck, view, language)

    def slide_source(self, ref: plugin_api.SlideRef) -> plugin_api.SlideSource:
        return slide_reader.slide_source(self.ctx, ref)

    def open_slide(self, ref: plugin_api.SlideRef) -> None:
        self._window().open_slide(slide_reader.check_slide_path(self.ctx, ref))

    def slide_text(self, path: Path) -> str:
        path = self._slide_file(path)
        workspace = self._edit_workspace()
        if workspace.is_open(path):
            return workspace.buffer_snapshot(path)[0]
        return read_text_exact(path).replace("\r\n", "\n")

    def edit_slide_text(self, path: Path, change: Callable[[str], str]) -> str:
        path = self._slide_file(path)
        if slide_kind(self.ctx, path) != "current":
            raise plugin_api.EditRefusedError(
                f"{path.name} is a frozen version of a slide, a record that is not edited: edit its -current.tex file.")
        if reason := manual_reason(self.ctx, path):
            raise plugin_api.EditRefusedError(reason)
        workspace = self._edit_workspace()
        via_buffer = workspace.is_open(path)
        raw = workspace.buffer_snapshot(path)[0] if via_buffer else read_text_exact(path)
        before = raw.replace("\r\n", "\n")
        after = change(before)
        if not isinstance(after, str):
            raise TypeError(f"change must return the new text (str), not {type(after).__name__}")
        after = after.replace("\r\n", "\n")
        if after == before:
            return before
        if problem := protected_problem(before, after):
            raise plugin_api.EditRefusedError(problem)
        if via_buffer:
            if problem := workspace.apply_to_buffer(path, before, after):
                raise plugin_api.EditRefusedError(f"{path.name} was not changed: {problem}")
            return workspace.buffer_snapshot(path)[0]
        _, eol = slide_source.editor_text(raw)
        try:
            written = slide_versioning.save_slide(self.ctx, path, after, eol, raw)[0]
        except slide_source.StaleFileError as exc:
            raise plugin_api.StaleFileError(f"{path.name} changed on disk while it was written; nothing was written.") from exc
        alt_images.flag_edited_sources(self.ctx, path, before)     # a changed picture citation is to be reviewed
        try:
            workspace.file_changed(path, before)
        except Exception:
            self._logger.exception("the window's refresh after a slide edit raised")
        return written

    def open_url(self, url: str) -> None:
        if urlparse(url).scheme.lower() not in ("http", "https"):
            raise ValueError(f"only http and https links can be opened, not {url!r}")
        open_path.open_in_default_app(url)

    def log(self, message: str, level: str = "info") -> None:
        number = _LOG_LEVELS.get(level)
        if number is None:
            raise ValueError(f"level must be one of {', '.join(_LOG_LEVELS)}, not {level!r}")
        self._logger.log(number, "%s", message)

    def debug_enabled(self) -> bool:
        return diagnostics.debug_enabled()

    def show_message(self, text: str, error: bool = False) -> None:
        if self.ui is not None:
            self.ui.show_message(text, error)
        else:
            self._logger.log(logging.ERROR if error else logging.INFO, "%s", text)

    def ai_chat(self) -> plugin_api.AiChat:
        from ..ai.chat import ChatService

        return ChatService(self.ctx)

    # -- services of the AI host API

    def terminal(self) -> plugin_api.TerminalService:
        from ..ui.workspace.terminal.service import TerminalService

        ui = self._window()
        tokens = getattr(ui, "terminal_tokens", None)
        return TerminalService(self.ctx.root, tokens)       # type: ignore[return-value]

    def watch_external_edits(self, on_change: Callable[[plugin_api.ExternalEdits], None]) -> plugin_api.EditWatch:
        from ..ui.workspace.terminal.sync import ExternalEditWatch

        return ExternalEditWatch(self.ctx.root, on_change)      # type: ignore[return-value]

    def credentials(self, env_var: str | None = None) -> PluginCredentials:
        return PluginCredentials(self.manifest.id, env_var)

    def acquire_route_task(self, route_id: str, label: str) -> plugin_api.RouteTaskLease | None:
        return acquire_route_task(self._window(), route_id, label)

    def model_choices_changed(self, route_id: str) -> None:
        notify = getattr(self.ui, "model_choices_changed", None)
        if notify is not None:
            notify(route_id)

    def legacy_secret(self, name: Literal["anthropic_api_key"]) -> str | None:
        if name != "anthropic_api_key":
            raise ValueError(f"unknown legacy secret: {name}")
        from .migrate import legacy_anthropic_key

        return legacy_anthropic_key(self.ctx)

    def legacy_ollama_host(self) -> str:
        from ..app_settings import peek_ollama_host

        return peek_ollama_host(self.ctx)

    def run_in_background_with_progress(self, work, progress, done) -> None:
        from ..ui.background import run_in_background_with_progress
        run_in_background_with_progress(work, progress, done, logger=self._logger)

    def ai_tools(
        self, scope: Literal["slide", "deck"] = "slide", *, focus_slide: Path | None = None,
        mode: Literal["ask", "auto"] = "auto", cancel: Any = None, workspace: Any = None,
    ) -> Any:
        if scope not in ("slide", "deck"):
            raise ValueError(f"scope must be 'slide' or 'deck', not {scope!r}")
        if mode not in ("ask", "auto"):
            raise ValueError(f"mode must be 'ask' or 'auto', not {mode!r}")
        from ..ai.agent_toolbox import agent_toolbox
        from ..ai.workspace import Workspace
        
        if workspace is not None:
            from ..ui.workspace.chat.plugin_surface import ToolWorkspace
            if isinstance(workspace, ToolWorkspace):
                workspace = workspace._workspace
        if workspace is None:
            workspace = Workspace(self.ctx)
            window = getattr(self.ui, "window", None)
            if window is not None and window.project.root.resolve() == self.ctx.root.resolve():
                workspace._preview_service = window.center.preview._renders
        return agent_toolbox(workspace, scope, focus_slide, cancel, mode)

    def focus(self) -> plugin_api.Focus:
        read = getattr(self.ui, "focus", None)
        return read() if read is not None else plugin_api.Focus(None, None, "slide")

    # -- the window

    def _window(self) -> HostUi:
        if self.ui is None:
            raise RuntimeError("no window")
        return self.ui

    def open_deck_settings(self, deck: plugin_api.Deck, tab: str | None = None) -> None:
        self._window().open_deck_settings(deck, tab)

    def Page(self) -> Any:
        return self._window().Page()

    def Field(self, label: str, widget: Any) -> Any:
        return self._window().Field(label, widget)

    def caption(self, text: str, tone: Literal["", "error"] = "") -> Any:
        return self._window().caption(text, tone)

    def Surface(self):
        from ..ui.kit.widgets import Surface
        return Surface()

    def Button(self, text, kind="secondary", *, compact=False):
        from ..ui.kit.widgets import Button
        return Button(text, kind, compact=compact)

    def Chip(self, text, tone="neutral", *, icon=None, elide=False, pressable=False, mono=False):
        from ..ui.kit.widgets import Chip
        return Chip(text, tone, icon, pressable=pressable, elide=elide, mono=mono)

    def Window(self, title):
        from ..ui.kit.widgets import ToolWindow
        window = ToolWindow(title)
        self._window().track_plugin_window(window)
        return window

    def Card(self, raised=False):
        from ..ui.kit.widgets import Card
        return Card(raised=raised)

    def SegmentedControl(self, items, current=None):
        from ..ui.kit.widgets import SegmentedControl
        return SegmentedControl(items, current=current, roving=True)

    def Badge(self, text, tone="neutral"):
        from ..ui.kit.widgets import Badge
        return Badge(text, tone)

    def ElidedLabel(self, text):
        from ..ui.kit.widgets import ElidedLabel
        return ElidedLabel(text)

    def RowButton(self, title, sub="", *, icon=None, chip=("", ""), selectable=False):
        from ..ui.kit.widgets import RowButton
        return RowButton(icon, title, sub, chip=chip, selectable=selectable, elide_title=True)

    def PlainList(self):
        from ..ui.kit.widgets import PlainList
        return PlainList()

    def Label(self, text, role="body"):
        from ..ui.kit.widgets import text_label
        return text_label(text, role)

    def ModalSheet(self, title, parent=None):
        from ..ui.kit.widgets import ModalSheet
        return ModalSheet(title, parent)

    def toast(self, parent, text):
        from ..ui.kit.widgets import Toast
        toast = next((c for c in parent.findChildren(Toast)), None) or Toast(parent)
        toast.show_message(text)

    def IconButton(self, icon, tooltip, *, faint=False):
        from ..ui.kit.widgets import IconButton
        return IconButton(icon, tooltip, faint=faint)

    def icon(self, name, color, px=16):
        """A Material Icons ligature as a QIcon with 1x and 2x pixmaps (SlideMage v0.14.36)."""
        from ..ui.kit.widgets import glyph_icon
        return glyph_icon(name, color, px)

    def IconLabel(self, icon, size):
        from ..ui.kit.widgets import IconLabel
        return IconLabel(icon, size)

    def style_chat_widget(self, widget, role):
        from ..ui.kit import kit_qss as q
        widget.setObjectName({"surface": q.SURFACE, "cloud_card": q.CLOUD_CARD, "title": q.ASSISTANT_TITLE}[role])

    def theme_color(self, role):
        """Deprecated: use theme().info instead. Kept as a quiet compatibility wrapper."""
        if role != "info":
            raise ValueError(role)
        return self.theme().info

    def theme(self) -> plugin_api.ThemeTokens:
        read = getattr(self.ui, "dark", None)
        dark = read() if read is not None else None
        return _theme_tokens(bool(app_settings.get(self.ctx, "dark_mode", True)) if dark is None else dark)

    def on_theme_changed(self, callback: Callable[[plugin_api.ThemeTokens], None]) -> Callable[[], None]:
        def changed(dark: bool) -> None:
            try:
                callback(_theme_tokens(dark))
            except Exception as exc:        # a plugin's bug is a message, not a crash
                self._logger.exception("a theme listener raised")
                self.show_message(f"{self.manifest.name}: a theme listener failed: {exc}", error=True)

        return self._window().add_theme_listener(changed)

    # -- helpers

    def _slide_file(self, path: Path) -> Path:
        """path, resolved, if it is a .tex file straight inside the project's slides folder."""
        path = Path(path).resolve()
        if path.suffix != ".tex" or path.parent != self.ctx.slides_dir.resolve():
            raise ValueError(f"{path} is not a slide file of this project")
        return path

    def _edit_workspace(self) -> Any:
        """The window's editor buffers when there is a window of this project, else the files on disk."""
        make = getattr(self.ui, "edit_workspace", None)
        workspace = make(self.ctx) if make is not None else None
        if workspace is None:
            from ..ai.workspace import Workspace
            workspace = Workspace(self.ctx)
        return workspace

    def _check_editable(self, deck: plugin_api.Deck) -> None:
        """Refuse a plugin edit while the deck has unsaved changes."""
        blocker = getattr(self.ui, "deck_edit_blocker", None)
        reason = blocker(deck.path) if blocker is not None else None
        if reason:
            raise plugin_api.EditRefusedError(reason)

    def _edited(self, deck: plugin_api.Deck, updated: str, summary: str) -> None:
        """The edit is on disk: let the window run what a core deck edit runs. A failure here is the window's
        problem and is logged; the plugin's edit did succeed."""
        after = getattr(self.ui, "after_deck_edit", None)
        if after is None:
            return
        try:
            after(deck.path, summary, deck_editor.DeckUndo("Undo", {deck.path: (deck.text, updated)}))
        except Exception:
            self._logger.exception("the window's refresh after a deck edit raised")
            try:
                self.show_message(f"{summary.rstrip('.')}. The edit was saved. Refresh failed.", error=True)
            except Exception:
                self._logger.exception("could not report the refresh failure")



def _theme_tokens(dark: bool) -> plugin_api.ThemeTokens:
    """The plugin's view of the design tokens (tokens.py): a chosen subset, so that the others can still change."""
    import dataclasses

    from ..ui.kit import tokens

    t = tokens.tokens_for(dark)
    scales = {
        "dark": dark, "font_sans": tokens.FONT_SANS, "font_mono": tokens.FONT_MONO,
        "accents": tokens.ACCENTS["dark" if dark else "light"],
        **{f"radius_{n}": getattr(tokens, f"RADIUS_{n.upper()}") for n in ("xs", "sm", "md")},
        **{f"font_{n}": v for n, v in dataclasses.asdict(tokens.TYPE).items()},
        **{f"space_{n.removeprefix('s_')}": v for n, v in dataclasses.asdict(tokens.SPACE).items()},
    }
    # Every other field is a color of the same name in Tokens; a missing one raises here rather than fall back to
    # the field's default.
    return plugin_api.ThemeTokens(**{
        f.name: scales[f.name] if f.name in scales else getattr(t, f.name)
        for f in dataclasses.fields(plugin_api.ThemeTokens)})


def _slide_source(frame: str) -> str:
    """A generated LaTeX frame in the normal editable slide format: file header, version, the frame (CRLF)."""
    frame = frame.strip().replace("\r\n", "\n").replace("\r", "\n")
    return slide_ids.build_new_slide_header() + "\r\n".join([r"\setSlideVersion{1-0-0}", frame, ""])


# -- slide references ------------------------------------------------------------------------------------------

REFERENCE_CHECK_TIMEOUT_S = 30.0


def _run_reference_check(check: Callable[[frozenset[str]], list[str]], ids: frozenset[str]) -> list[str]:
    """check(ids), given REFERENCE_CHECK_TIMEOUT_S to answer: a check stuck on an offline share must not hang the
    worker that replaces the slide. A late answer is dropped (its thread is a daemon and ends with the program)."""
    outcome: dict = {}

    def run() -> None:
        try:
            outcome["lines"] = check(ids)
        except BaseException as exc:        # handed to the caller, which reports it
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True, name="slide-reference-check")
    thread.start()
    thread.join(REFERENCE_CHECK_TIMEOUT_S)
    if thread.is_alive():
        raise plugin_api.ReferenceCheckUnavailable(f"it did not answer within {REFERENCE_CHECK_TIMEOUT_S:.0f} seconds")
    if "error" in outcome:
        raise outcome["error"]
    return outcome["lines"]


def plugin_slide_references(loaded: list, ids: frozenset[str]) -> list[str]:
    """What the loaded plugins say still refers to these slide IDs, one line each, led by the plugin's name. A
    check that cannot tell, or raises, refuses with ReferenceCheckUnavailable naming the plugin."""
    lines = []
    for p in loaded:
        if p.state != "loaded":
            continue
        name = p.manifest.name if p.manifest else p.id
        for check in p.contributions.slide_reference_checks:
            try:
                lines.extend(f"{name}: {line}" for line in _run_reference_check(check, ids))
            except plugin_api.ReferenceCheckUnavailable as e:
                raise plugin_api.ReferenceCheckUnavailable(f"{name} cannot tell whether it uses these slides: {e}") from e
            except Exception as e:
                logging.getLogger(f"slidemage.plugins.{p.id}").exception("slide reference check raised")
                raise plugin_api.ReferenceCheckUnavailable(
                    f"{name} cannot tell whether it uses these slides ({type(e).__name__}: {e})") from e
    return lines


# -- render priority -------------------------------------------------------------------------------------------

def plugin_render_priority(loaded: list, ctx: ProjectContext | None = None) -> Callable[[CoreDeck], bool]:
    """One soon(core deck) over every loaded plugin's render priorities: true if any says true. An exception
    counts as False and is logged once per plugin."""
    entries = [(p.id, soon) for p in loaded if p.state == "loaded" for soon in p.contributions.render_priorities]
    failed: set[str] = set()

    def soon(deck: CoreDeck) -> bool:
        if not entries:
            return False
        snapshot = deck_snapshot(deck, ctx)
        for plugin_id, check in entries:
            try:
                if check(snapshot):
                    return True
            except Exception:
                if plugin_id not in failed:
                    failed.add(plugin_id)
                    logging.getLogger(f"slidemage.plugins.{plugin_id}").exception(
                        "render priority raised; counted as False")
        return False

    return soon
