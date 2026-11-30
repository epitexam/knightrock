# mypy: disable-error-code=attr-defined
"""Window, render-target and display transitions, extracted from ``Game``.

``Game`` keeps every public method and property as a delegating member: tests
patch ``Game._rebuild_display`` and ``Game.effective_fit`` and scenes read
``Game.stage``/``presentation``. The coordinator owns the cascade policy only.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING, cast

import pygame

from src.application.settings_store import UserSettings
from src.presentation.display import letterbox
from src.presentation.display.framing import DEFAULT_FRAMING
from src.presentation.display.letterbox import FitPolicy, density_for
from src.presentation.display.monitors import Monitor, Topology
from src.presentation.display.window_watch import DisplayChange

if TYPE_CHECKING:
    from src.application.game import Game
    from src.presentation.ui.ui_manager import UIManager

logger = logging.getLogger(__name__)


class DisplayCoordinator:
    """Own the display lifecycle and the render-target cascade."""

    def __init__(self, game: Game) -> None:
        self.game = game

    def effective_fit(self) -> FitPolicy:
        return letterbox.effective_fit(self.game.settings.fit, self.game.settings.pixel_perfect)

    def forget_the_window_preference(self) -> None:
        game = self.game
        if game.settings.window_size is None:
            return
        logger.info("The window was resized; the stored window size no longer applies")
        game.settings = game.settings.with_video(window_size=None)
        game._persist_settings()  # noqa: SLF001 - delegated persistence

    def asked_window_size(self) -> tuple[int, int] | None:
        return cast("tuple[int, int] | None", self.game.screen.asked_size(self.game.settings))

    def topology(self, *, refresh: bool = False) -> Topology:
        return cast("Topology", self.game.screen.topology(refresh=refresh))

    def monitor(self) -> Monitor:
        return cast("Monitor", self.game.screen.monitor())

    def initialize_display(self) -> None:
        game = self.game
        game.screen.open(
            game.screen.spec(game.settings),
            game.effective_fit(),
            game.settings.last_window_screen,
            game.settings.render_scale,
        )
        assert game.presentation is not None
        if game.presentation.render_scale != game.settings.render_scale:
            logger.warning(
                "Render scale %s was reduced to %s for this window",
                game.settings.render_scale,
                game.presentation.render_scale,
            )
            game.settings = replace(game.settings, render_scale=game.presentation.render_scale)

    def follow_the_target(self, *, invalidate: bool = True) -> None:
        game = self.game
        if invalidate:
            game._invalidate_assets()  # noqa: SLF001 - delegated policy
        game.scene_manager.set_surface(game.screen.target)
        game.scene_manager.set_ui_scale(game.ui_scale)

    def retarget(self) -> bool:
        changed = self.game.screen.refit()
        if changed:
            self.game._follow_the_target()  # noqa: SLF001 - overridable by tests
        return bool(changed)

    def rebuild_display(self) -> None:
        game = self.game
        game.screen.rebuild(game.screen.spec(game.settings))
        game._follow_the_target()  # noqa: SLF001

    def set_fullscreen(self, on: bool) -> None:
        self.game.screen.set_fullscreen(on)
        self.game._follow_the_target(invalidate=False)  # noqa: SLF001

    def follow_the_window(self) -> bool:
        game = self.game
        resize = game.screen.resized()
        if resize is None:
            return False
        logger.info("The window is now %sx%s", *resize.size)
        if resize.by_player:
            game._forget_the_window_preference()  # noqa: SLF001
        game._retarget()  # noqa: SLF001
        return True

    def check_render_scale(self, settings: UserSettings) -> None:
        game = self.game
        if game.stage is None or game.presentation is None:
            return
        wanted_window = settings.window_size or game.presentation.window_size
        if not game.presentation.can_use_render_scale(settings.render_scale, wanted_window):
            raise pygame.error(
                "That render scale is too small for this window: the interface "
                "would not be readable."
            )

    def apply_display_changes(self, previous: UserSettings, settings: UserSettings) -> bool:
        game = self.game
        signature = game._window_signature  # noqa: SLF001 - overridable by tests
        if signature(previous) != signature(settings):
            game._rebuild_display()  # noqa: SLF001 - overridable by tests
            return True
        if previous.fullscreen != settings.fullscreen:
            game._set_fullscreen(settings.fullscreen)  # noqa: SLF001
            return True
        if previous.pixel_perfect != settings.pixel_perfect or previous.fit != settings.fit:
            return game._retarget()  # noqa: SLF001
        return False

    def poll_displays(self, frame_delta: float) -> None:
        game = self.game
        change = game.screen.poll(frame_delta)
        if change is DisplayChange.WINDOW_SCREEN_GONE:
            logger.info("The window's display is gone; moving the window to the primary")
            game.notice("That screen is no longer connected.", "The game moved to the main one.")
            game._rebuild_display()  # noqa: SLF001
        elif change is DisplayChange.SCREEN_COUNT_CHANGED:
            game.notice(
                f"{len(game.topology().monitors)} screen(s) connected.",
                "The window stays where it is.",
            )

    def world_overlay(self, target: pygame.Surface) -> UIManager:
        game = self.game
        if game.ui is None:
            from src.presentation.ui.ui_manager import UIManager

            game.ui = UIManager(
                target,
                density_for(target.get_size(), DEFAULT_FRAMING),
                game.settings.panel_scale,
            )
        return cast("UIManager", game.ui)
