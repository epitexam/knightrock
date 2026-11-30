# mypy: disable-error-code=attr-defined
"""Settings application and persistence, extracted from ``Game``.

``Game`` keeps its public methods and ``_settings_dirty`` as delegating
members, so screens, tools and tests do not change. The coordinator owns the
rollback-on-failure policy and the rule that a write is coalesced per frame.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pygame

from src.application.settings_store import UserSettings
from src.platform.input.input_bindings import InputBindings

if TYPE_CHECKING:
    from src.application.game import Game

logger = logging.getLogger(__name__)


class SettingsCoordinator:
    """Apply, roll back and persist interface preferences."""

    def __init__(self, game: Game) -> None:
        self.game = game
        self.dirty = False

    def apply(self, settings: UserSettings) -> None:
        game = self.game
        game._check_render_scale(settings)  # noqa: SLF001 - unchanged validation
        previous = game.settings
        game.settings = settings
        game.input_bindings = settings.bindings
        game.input_router.set_bindings(game.input_bindings)
        game.input_provider.set_bindings(game.input_bindings)
        self.apply_panel_scale(settings)
        if game.stage is None or game.presentation is None:
            self.persist()
            return

        previous_fit = game.presentation.fit
        previous_scale = game.presentation.render_scale
        game.presentation.fit = game.effective_fit()
        scale_target_changed = False
        try:
            if previous.render_scale != settings.render_scale:
                scale_target_changed = game.presentation.set_render_scale(settings.render_scale)
                if not scale_target_changed:
                    raise pygame.error("The render scale could not be applied")
            followed = game._apply_display_changes(previous, settings)  # noqa: SLF001
            if scale_target_changed and not followed:
                game._follow_the_target()  # noqa: SLF001
            game.scene_manager.set_ui_scale(game.ui_scale)
        except Exception:
            game.settings = previous
            self.apply_panel_scale(previous)
            game.presentation.fit = previous_fit
            game.presentation.set_render_scale(previous_scale)
            if game.screen.is_open and game.screen.refit():
                game._follow_the_target()  # noqa: SLF001
            game.input_bindings = previous.bindings
            game.input_router.set_bindings(previous.bindings)
            game.input_provider.set_bindings(previous.bindings)
            raise
        self.persist()

    def apply_panel_scale(self, settings: UserSettings) -> None:
        if self.game.ui is not None:
            self.game.ui.set_panel_scale(settings.panel_scale)

    def invalidate_assets(self) -> None:
        self.game.resources.invalidate_display_format()

    @staticmethod
    def window_signature(settings: UserSettings) -> tuple[object, ...]:
        return (settings.vsync, settings.window_size)

    def persist(self) -> None:
        """Queue one write; the loop flushes it at most once per frame."""
        self.dirty = True

    def flush(self) -> None:
        if not self.dirty:
            return
        self.dirty = False
        try:
            self.game.settings_store.save(self.game.settings)
        except OSError:
            logger.exception("Unable to persist the settings")

    def apply_bindings(self, bindings: InputBindings) -> None:
        game = self.game
        game.settings = game.settings.with_bindings(bindings)
        game.input_bindings = game.settings.bindings
        game.input_router.set_bindings(game.input_bindings)
        game.input_provider.set_bindings(game.input_bindings)
        self.persist()
