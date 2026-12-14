# mypy: disable-error-code=attr-defined
"""Fatal-error recovery, extracted from ``Game``.

``Game`` keeps ``_recover_from`` and the screen hooks as delegating members so
tests can patch them. This coordinator owns the policy: one interactive screen
per session, an asset-free fallback for crashes before the UI exists, and a
decision returned to :meth:`Game.run` instead of a nested loop.
"""

from __future__ import annotations

import logging
import traceback
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pygame

    from src.application.game import Game

logger = logging.getLogger(__name__)


class FatalCoordinator:
    """Own the crash-recovery policy and the error screens."""

    def __init__(self, game: Game) -> None:
        self.game = game

    def recover(self, error: Exception) -> str:
        game = self.game
        if game._enter_fatal_screen(error):  # noqa: SLF001 - patchable hook
            game.running = True
            game._accumulator = 0.0  # noqa: SLF001
            game.scene_manager.clear_transition()
            return "menu"

        game._handle_fatal_error(error)  # noqa: SLF001 - patchable hook
        choice = game._show_fatal_error(error)  # noqa: SLF001 - patchable hook
        if choice == "retry":
            try:
                game.bootstrap()
            except Exception as retry_error:  # noqa: BLE001 - last retry attempt
                logger.critical("Fatal error; the game cannot continue", exc_info=retry_error)
                game._show_fatal_error(retry_error)  # noqa: SLF001
            else:
                game._fatal_exit_code = 0  # noqa: SLF001
                game.running = True
                game._accumulator = 0.0  # noqa: SLF001
                return "retry"
        game._fatal_exit_code = 1  # noqa: SLF001
        game.running = False
        return "quit"

    def enter_screen(self, error: Exception) -> bool:
        from src.application.debug.export import export_message
        from src.application.scenes.fatal_error_scene import FatalErrorScene
        from src.application.scenes.gameplay_scene import GameplayScene
        from src.application.scenes.menu_scene import MenuScene
        from src.simulation.settings import Debug

        game = self.game
        if game._fatal_screen_shown or game.presentation is None:  # noqa: SLF001
            return False
        game._fatal_screen_shown = True  # noqa: SLF001
        logger.critical("Fatal error; the game cannot continue", exc_info=error)

        def quit_from_error() -> None:
            game._fatal_exit_code = 1  # noqa: SLF001
            game.running = False

        def menu_from_error() -> None:
            try:
                game.scene_manager.switch(MenuScene(game))
            except Exception:  # noqa: BLE001 - the crashed state may be broken
                logger.exception("Could not return to the main menu after a fatal error")
                game.notice("Could not open the main menu.", "The error screen stays up.")
                return
            game._fatal_exit_code = None  # noqa: SLF001
            game._fatal_screen_shown = False  # noqa: SLF001
            game.running = True
            game._accumulator = 0.0  # noqa: SLF001
            game.scene_manager.clear_transition()

        try:
            text = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            if game.ui is None:
                game.world_overlay(game.presentation.surface)
            current = game.scene_manager.current
            export = None
            if (
                Debug.is_enabled()
                and isinstance(current, GameplayScene)
                and current.level is not None
            ):
                from functools import partial

                export = partial(
                    export_message, current.debug, current.level, error=type(error).__name__
                )
            pygame_event_clear()
            game.scene_manager.switch(
                FatalErrorScene(
                    game,
                    text,
                    on_quit=quit_from_error,
                    on_menu=menu_from_error,
                    grace=0.35,
                    on_export=export,
                )
            )
            game.scene_manager.clear_transition()
            game.scene_manager.draw(game.presentation.surface)
            game.presentation.present()
        except Exception:  # noqa: BLE001 - last line of defence
            logger.exception("Could not show the interactive fatal error screen")
            return False
        return True

    def handle_fatal_error(self, error: Exception) -> None:
        logger.critical("Fatal error; the game cannot continue", exc_info=error)
        try:
            self.game._paint_fatal_error(error)  # noqa: SLF001 - patchable hook
        except Exception:  # noqa: BLE001 - last line of defence
            logger.exception("Could not paint the fatal error screen")

    def paint_fatal_error(self, error: Exception) -> None:
        import pygame

        game = self.game
        message = error_report_summary(error)
        if game.presentation is not None:
            target = game.presentation.surface
            game._paint_error_panel(target, message)  # noqa: SLF001 - patchable hook
            game.presentation.present()
            return
        surface = game.surface
        if surface is not None:
            surface.fill((0, 0, 0))
            text = pygame.font.Font(None, 24).render(message, True, (255, 0, 0))
            surface.blit(text, (10, 10))
            pygame.display.update()

    def paint_error_panel(self, target: pygame.Surface, message: str) -> None:
        import pygame

        game = self.game
        target.fill((12, 8, 10))
        if game.ui is None:
            font = pygame.font.Font(None, 24)
            target.blit(font.render(message, True, (255, 0, 0)), (10, 10))
            return
        game.ui.renderer.draw_panel(10, 10, [message], title="FATAL ERROR")


def pygame_event_clear() -> None:
    """Clear the queued event that caused the crash (kept out of the hot path)."""
    import pygame

    pygame.event.clear()


def error_report_summary(error: Exception) -> str:
    from src.application.error_report import ErrorReport

    return ErrorReport.from_exception(error).summary
