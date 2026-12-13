import logging
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, cast

import pygame

from src.application.coordination import input as input_policy
from src.application.coordination.bootstrap import BootstrapCoordinator, build_game_state
from src.application.coordination.settings import SettingsCoordinator
from src.application.fatal_screen import show_fatal_error
from src.application.runtime_clock import FrameClock
from src.application.runtime_config import RuntimeConfig
from src.application.settings_store import (
    MAX_FRAME_LIMIT,
    UserSettings,
)
from src.platform.input.input_bindings import InputBindings
from src.presentation.display.letterbox import FitPolicy
from src.presentation.display.monitors import Monitor, Topology
from src.presentation.ui.ui_manager import UIManager
from src.shared.events import AppExitRequested, LevelCompleted, LevelStarted, PlayerDied
from src.simulation.settings import Display

logger = logging.getLogger(__name__)

#: Ceiling a vsync frame may reach, as a runaway backstop only: a working vsync
#: paces below it. Never under ``MAX_FRAME_LIMIT``, so with vsync on the frame
#: limit is ignored (the menu says so) rather than becoming a second pacer.
DISPLAY_SAFETY_CEILING_FPS = max(Display.FPS * 4, MAX_FRAME_LIMIT)


class Game:
    """Application runtime: display, input, and the scene stack.

    The loop owns no gameplay state: :class:`SceneManager` holds the
    Menu/Play/Pause/GameOver scenes, and the loop feeds it fixed ticks, draws
    the stack into the render target and presents it once. Gameplay systems
    notify the app layer (UI, save, audio) through the synchronous
    :class:`EventBus`; subscribers must never mutate the simulation.
    """

    if TYPE_CHECKING:
        from typing import Any

        from src.application.coordination.bootstrap import BootstrapCoordinator
        from src.application.coordination.display import DisplayCoordinator
        from src.application.coordination.fatal import FatalCoordinator
        from src.application.coordination.input import InputCoordinator
        from src.application.coordination.loop import LoopCoordinator
        from src.application.coordination.runtime import RuntimeCoordinator
        from src.application.coordination.settings import SettingsCoordinator
        from src.platform.assets import AssetLibrary

        def __getattr__(self, name: str) -> Any:  # type: ignore[explicit-any]  # the dynamic back-compat surface tests use
            ...

        assets: AssetLibrary
        _loop: LoopCoordinator
        _input_coordinator: InputCoordinator
        _settings_coordinator: SettingsCoordinator
        _display_coordinator: DisplayCoordinator
        _fatal_coordinator: FatalCoordinator
        _bootstrap_coordinator: BootstrapCoordinator
        _runtime_coordinator: RuntimeCoordinator

    def __init__(
        self,
        save_path: Path | None = None,
        bindings_path: Path | None = None,
        frame_clock: FrameClock | None = None,
        config: RuntimeConfig | None = None,
    ) -> None:
        build_game_state(
            self,
            save_path,
            bindings_path,
            frame_clock,
            config if config is not None else RuntimeConfig.from_environment(),
        )

    # The loop's state is owned by LoopCoordinator; these delegating members
    # keep the composition root's public surface unchanged for scenes, tools
    # and tests that drive a frame or inspect the pacing.
    _settings_dirty = property(
        lambda s: s._settings_coordinator.dirty,
        lambda s, v: setattr(s._settings_coordinator, "dirty", v),
    )

    navigator = property(lambda s: s.scene_manager.navigator)

    clock = property(lambda s: s._loop.clock, lambda s, v: setattr(s._loop, "clock", v))

    _elapsed = property(lambda s: s._loop._elapsed, lambda s, v: setattr(s._loop, "_elapsed", v))

    _accumulator = property(
        lambda s: s._loop._accumulator, lambda s, v: setattr(s._loop, "_accumulator", v)
    )

    def quit(self) -> None:
        self.running = False

    joysticks = property(
        lambda s: s.input_provider.devices.as_dict(),
        lambda s, v: s.input_provider.devices.replace(v),
    )

    def _subscribe_notifications(self) -> None:
        self._bootstrap_coordinator.subscribe()

    def _on_app_exit_requested(self, event: AppExitRequested) -> None:
        self._bootstrap_coordinator.app_exit(event)

    @staticmethod
    def _on_level_started(event: LevelStarted) -> None:
        BootstrapCoordinator.level_started(event)

    def _on_player_died(self, event: PlayerDied) -> None:
        self._bootstrap_coordinator.player_died(event)

    def _on_level_completed(self, event: LevelCompleted) -> None:
        self._bootstrap_coordinator.level_completed(event)

    def bootstrap(self) -> None:
        self._bootstrap_coordinator.bootstrap()

    def _initialize(self) -> None:
        self.bootstrap()

    stage = property(lambda s: s.screen.stage, lambda s, v: setattr(s.screen, "stage", v))
    presentation = property(
        lambda s: s.screen.presentation, lambda s, v: setattr(s.screen, "presentation", v)
    )
    window = property(lambda s: s.screen.window)
    surface = property(lambda s: None if s.stage is None else s.stage.surface)
    ui_scale = property(
        lambda s: (
            s.settings.ui_scale
            if s.presentation is None
            else s.settings.ui_scale * s.presentation.density
        )
    )
    shown_area = property(
        lambda s: None if s.presentation is None else pygame.Rect(s.presentation.picture.source)
    )
    render_target = property(lambda s: cast(pygame.Surface, s.screen.target))

    def _draw_target(self) -> pygame.Surface:
        return cast(pygame.Surface, self.render_target)

    def world_overlay(self, target: pygame.Surface) -> UIManager:
        return self._display_coordinator.world_overlay(target)

    def _forget_the_window_preference(self) -> None:
        self._display_coordinator.forget_the_window_preference()

    def _asked_window_size(self) -> tuple[int, int] | None:
        return self._display_coordinator.asked_window_size()

    def topology(self, *, refresh: bool = False) -> Topology:
        return self._display_coordinator.topology(refresh=refresh)

    def monitor(self) -> Monitor:
        return self._display_coordinator.monitor()

    def effective_fit(self) -> FitPolicy:
        return self._display_coordinator.effective_fit()

    def initialize_display(self) -> None:
        self._display_coordinator.initialize_display()

    def _retarget(self) -> bool:
        return self._display_coordinator.retarget()

    def _rebuild_display(self) -> None:
        self._display_coordinator.rebuild_display()

    def _set_fullscreen(self, on: bool) -> None:
        self._display_coordinator.set_fullscreen(on)

    def _follow_the_target(self, *, invalidate: bool = True) -> None:
        self._display_coordinator.follow_the_target(invalidate=invalidate)

    def toggle_fullscreen(self) -> None:
        self.apply_settings(self.settings.with_video(fullscreen=not self.settings.fullscreen))

    def window_monitor(self) -> Monitor | None:
        return cast("Monitor | None", self.screen.window_monitor())

    def _check_render_scale(self, settings: UserSettings) -> None:
        self._display_coordinator.check_render_scale(settings)

    def _apply_display_changes(self, previous: UserSettings, settings: UserSettings) -> bool:
        return self._display_coordinator.apply_display_changes(previous, settings)

    def apply_settings(self, settings: UserSettings) -> None:
        """Apply new settings; the policy lives in :class:`SettingsCoordinator`."""
        self._settings_coordinator.apply(settings)

    def _invalidate_assets(self) -> None:
        self._settings_coordinator.invalidate_assets()

    @staticmethod
    def _window_signature(settings: UserSettings) -> tuple[object, ...]:
        return SettingsCoordinator.window_signature(settings)

    def _persist_settings(self) -> None:
        self._settings_coordinator.persist()

    def render_alpha(self) -> float:
        return self._loop.alpha()

    def _remember_the_window(self) -> None:
        self._bootstrap_coordinator.remember_window()

    def flush_settings(self) -> None:
        """Write the pending settings immediately, if any."""
        self._settings_coordinator.flush()

    def apply_bindings(self, bindings: InputBindings) -> None:
        """Persist bindings without rebuilding the window (in-game rebinding)."""
        self._settings_coordinator.apply_bindings(bindings)

    def _poll_displays(self, frame_delta: float) -> None:
        self._display_coordinator.poll_displays(frame_delta)

    def run(self) -> None:
        self._runtime_coordinator.run()

    def _recover_from(self, error: Exception) -> str:
        return self._fatal_coordinator.recover(error)

    def _enter_fatal_screen(self, error: Exception) -> bool:
        return self._fatal_coordinator.enter_screen(error)

    def shutdown(self) -> None:
        self._bootstrap_coordinator.shutdown()

    def _elapsed_ms(self, started: float) -> float:
        return _elapsed_ms(started)

    def _frame_delta(self) -> float:
        return self._loop.frame_delta()

    def _frame_target(self) -> int:
        return self._loop.frame_target()

    def _run_loop(self) -> None:
        self._loop.run_loop()

    def step(self) -> None:
        self._loop.step()

    def _follow_the_window(self) -> bool:
        return self._display_coordinator.follow_the_window()

    def _run_ticks(self) -> None:
        self._loop.run_ticks()

    def notice(self, *lines: str, seconds: float = 4.0) -> None:
        self._notice = tuple(lines)
        self._notice_ttl = max(0.0, seconds)

    notice_lines = property(lambda s: s._notice)

    def _present(self) -> None:
        self.screen.present()

    def _handle_events(self) -> None:
        self._input_coordinator.handle_events()

    def _is_window_business(self, event: pygame.event.Event) -> bool:
        return bool(self._input_coordinator._is_window_business(event))  # noqa: SLF001

    @staticmethod
    def _is_fullscreen_key(event: pygame.event.Event) -> bool:
        return input_policy.is_fullscreen_key(event)

    @staticmethod
    def _is_a_real_pointer_move(event: pygame.event.Event) -> bool:
        return input_policy.is_real_pointer_move(event)

    def _to_target_coordinates(self, event: pygame.event.Event) -> pygame.event.Event | None:
        return cast("pygame.event.Event | None", self.screen.to_target(event))

    def _show_fatal_error(self, error: Exception) -> str:
        return show_fatal_error(error, self.clock)

    def _handle_fatal_error(self, error: Exception) -> None:
        self._fatal_coordinator.handle_fatal_error(error)

    def _paint_fatal_error(self, error: Exception) -> None:
        self._fatal_coordinator.paint_fatal_error(error)

    def _paint_error_panel(self, target: pygame.Surface, message: str) -> None:
        self._fatal_coordinator.paint_error_panel(target, message)


def _elapsed_ms(started: float) -> float:
    return (perf_counter() - started) * 1000.0
