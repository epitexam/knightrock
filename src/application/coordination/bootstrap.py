# mypy: disable-error-code=attr-defined
"""Startup and gameplay notifications, extracted from ``Game``.

``Game`` keeps thin delegating methods: tests patch ``bootstrap`` and the
notification callbacks on the composition root, so the coordinator calls back
through those members instead of shadowing them.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pygame

from src.application.runtime_clock import FrameClock, PygameFrameClock
from src.application.runtime_config import RuntimeConfig
from src.application.save_game import SaveGame
from src.application.scene_manager import SceneManager
from src.application.screen import Screen
from src.application.settings_store import SettingsStore
from src.platform.assets import AssetLibrary
from src.platform.audio import AudioBus
from src.platform.input.event_router import EventRouter
from src.platform.input.input_manager import InputManager
from src.platform.input.input_provider import LocalInputProvider
from src.platform.resource_coordinator import ResourceCoordinator
from src.presentation import fx
from src.presentation.rendering.renderer import clear_shear_cache
from src.shared.events import AppExitRequested, EventBus, LevelCompleted, LevelStarted, PlayerDied
from src.simulation.data.provider import load_gameplay_data
from src.simulation.level.level_manager import LEVEL_PATHS, LevelManager
from src.simulation.settings import Debug, Tuning

if TYPE_CHECKING:
    from src.application.game import Game

logger = logging.getLogger(__name__)


def build_game_state(
    game: Game,
    save_path: Path | None,
    bindings_path: Path | None,
    frame_clock: FrameClock | None,
    config: RuntimeConfig,
) -> None:
    """Populate the composition root; kept out of ``Game.__init__`` for size."""
    from src.application.coordination.display import DisplayCoordinator
    from src.application.coordination.fatal import FatalCoordinator
    from src.application.coordination.input import InputCoordinator
    from src.application.coordination.loop import LoopCoordinator
    from src.application.coordination.runtime import RuntimeCoordinator
    from src.application.coordination.settings import SettingsCoordinator

    game.config = config
    game.screen = Screen()
    game.settings_store = SettingsStore(
        bindings_path if bindings_path is not None else game.config.settings_path
    )
    game.settings = game.settings_store.load()
    game.input_bindings = game.settings.bindings
    game.input_provider = LocalInputProvider(game.input_bindings)
    game._loop = LoopCoordinator(game, frame_clock or PygameFrameClock())  # noqa: SLF001
    for name, coordinator in (
        ("_input_coordinator", InputCoordinator),
        ("_settings_coordinator", SettingsCoordinator),
        ("_display_coordinator", DisplayCoordinator),
        ("_fatal_coordinator", FatalCoordinator),
        ("_bootstrap_coordinator", BootstrapCoordinator),
        ("_runtime_coordinator", RuntimeCoordinator),
    ):
        setattr(game, name, coordinator(game))
    game.input_router = EventRouter(
        game.input_bindings,
        clock=lambda: game._elapsed,  # noqa: SLF001
        joystick_reader=lambda: game.joysticks,
        devices=game.input_provider.devices,
    )
    game.input_manager = InputManager(game.input_provider)
    game.gameplay_data = load_gameplay_data()
    game.tuning = Tuning()
    game.audio = AudioBus()
    game.level_manager = LevelManager(
        game.gameplay_data.levels if game.gameplay_data.levels else LEVEL_PATHS
    )
    # Debug sees every map on disk, including the ones levels.json does not
    # know; the shipped progression stays exactly what levels.json says.
    if Debug.is_enabled():
        game.level_manager.register_discovered_levels()
    game.assets = AssetLibrary()
    game.resources = ResourceCoordinator(
        game.assets.clear,
        game.level_manager.invalidate,
        fx=fx.clear_frame_cache,
        renderer=clear_shear_cache,
        baked=lambda: game.scene_manager.invalidate_baked_layers(),
    )
    game._save_path = save_path or game.config.save_path  # noqa: SLF001
    game.save_game = SaveGame.load(game._save_path)  # noqa: SLF001
    game.events = EventBus()
    game.audio.attach(game.events)
    game._subscribe_notifications()  # noqa: SLF001
    game.scene_manager = SceneManager(game)
    game.ui = None
    game.running = True
    game._settings_dirty = False  # noqa: SLF001
    game._notice = ()  # noqa: SLF001
    game._notice_ttl = 0.0  # noqa: SLF001
    game._fatal_screen_shown = False  # noqa: SLF001
    game._fatal_exit_code = None  # noqa: SLF001


class BootstrapCoordinator:
    """Own the boot sequence and the gameplay notifications."""

    def __init__(self, game: Game) -> None:
        self.game = game

    def bootstrap(self) -> None:
        from src.application.scenes.menu_scene import MenuScene
        from src.simulation.settings import Display

        game = self.game
        game.config.apply_sdl_hints()
        pygame.init()
        pygame.joystick.init()
        game.audio.initialize()
        game.initialize_display()
        pygame.display.set_caption(Display.TITLE)
        game._accumulator = 0.0  # noqa: SLF001
        game.clock.tick(0)
        game.scene_manager.switch(MenuScene(game))

    def subscribe(self) -> None:
        game = self.game
        game.events.subscribe(LevelStarted, game._on_level_started)  # noqa: SLF001
        game.events.subscribe(PlayerDied, game._on_player_died)  # noqa: SLF001
        game.events.subscribe(LevelCompleted, game._on_level_completed)  # noqa: SLF001
        game.events.subscribe(AppExitRequested, game._on_app_exit_requested)  # noqa: SLF001

    def app_exit(self, event: AppExitRequested) -> None:
        del event
        self.game.quit()

    @staticmethod
    def level_started(event: LevelStarted) -> None:
        logger.info("Level %s started", event.level_id)

    @staticmethod
    def player_died(event: PlayerDied) -> None:
        logger.info("Player died (death #%s)", event.deaths + 1)

    def level_completed(self, event: LevelCompleted) -> None:
        game = self.game
        logger.info("Level %s completed", event.level_id)
        if Debug.is_enabled():
            # A debug run may be an arbitrary discovered map; it must not
            # overwrite the player's real progression.
            return
        game.save_game.last_level_id = event.level_id
        if event.unlock_level_id is not None and game.save_game.unlock(event.unlock_level_id):
            logger.info("Level %s unlocked", event.unlock_level_id)
        try:
            game.save_game.save(game._save_path)  # noqa: SLF001
        except OSError:
            logger.exception("Unable to persist the save at %s", game._save_path)  # noqa: SLF001

    def remember_window(self) -> None:
        game = self.game
        if game.presentation is None:
            return
        changes: dict[str, object] = {}
        size = game._asked_window_size() if game.settings.window_size is None else None  # noqa: SLF001
        if size is not None and size != game.settings.last_window_size:
            changes["last_window_size"] = size
        screen = game.screen.screen_name()
        if screen is not None and screen != game.settings.last_window_screen:
            changes["last_window_screen"] = screen
        if changes:
            game.settings = game.settings.with_video(**changes)
            game._persist_settings()  # noqa: SLF001

    def shutdown(self) -> None:
        self.game._remember_the_window()  # noqa: SLF001
        self.game.flush_settings()
        pygame.quit()
