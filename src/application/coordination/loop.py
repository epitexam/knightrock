"""Fixed-step frame coordination, extracted from ``Game``.

``Game`` keeps the public API (``step``, ``clock``, ``_accumulator``,
``render_alpha``) as delegating properties and methods. The pacer and the
catch-up policy live here so the composition root no longer owns the loop's
state. Frame delta itself stays on ``Game`` because it reads the module-level
frame ceiling that the pacing tests monkeypatch.
"""

from __future__ import annotations

from time import perf_counter
from typing import TYPE_CHECKING

from src.application.runtime_clock import FrameClock
from src.simulation.settings import Debug, Simulation

if TYPE_CHECKING:
    from src.application.game import Game
    from src.application.scene import Scene


class LoopCoordinator:
    """Own the clock, the accumulator and the order of one frame."""

    def __init__(self, game: Game, clock: FrameClock) -> None:
        self.game = game
        self.clock = clock
        self._accumulator = 0.0
        self._elapsed = 0.0
        self._frame = 0
        self._updated_scenes: list[Scene] = []

    def frame_delta(self) -> float:
        """Seconds since the previous frame; the ceiling stays patchable in Game."""
        from src.application import game as game_module

        game = self.game
        if not game.settings.vsync:
            return self.clock.tick(game._frame_target())  # noqa: SLF001
        return self.clock.tick(
            max(game_module.DISPLAY_SAFETY_CEILING_FPS, game._frame_target())  # noqa: SLF001
        )

    def frame_target(self) -> int:
        return 0 if self.game.settings.frame_limit is None else self.game.settings.frame_limit

    def alpha(self) -> float:
        game = self.game
        if game.scene_manager.halts_simulation:
            return 1.0
        return self._accumulator / Simulation.TIMESTEP

    def run_loop(self) -> None:
        while self.game.running:
            self.game.step()

    def step(self) -> None:
        """One frame: events, fixed ticks, one draw, one present."""
        started = perf_counter()
        game = self.game
        frame_delta = game._frame_delta()  # noqa: SLF001 - the pacer is a Game port
        clamped = min(frame_delta, Simulation.MAX_FRAME_TIME)
        # One monotonic time base: input repeats and the accumulator both read
        # the time this coordinator owns, never a second wall clock.
        self._elapsed += clamped
        self._accumulator += clamped
        profiler = None
        self._frame += 1
        if Debug.is_enabled():
            debug = getattr(game.scene_manager.current, "debug", None)
            if debug is not None and hasattr(debug, "history"):
                debug.history.frame = self._frame - 1
            profiler = getattr(debug, "measuring", None)
            if profiler:
                profiler.begin_frame(int(self._accumulator / Simulation.TIMESTEP))

        # The window before the input: hit-testing uses the rectangles the
        # previous draw produced, so a resized window must be laid out first.
        if game._follow_the_window():  # noqa: SLF001 - internal stage
            game.scene_manager.draw(game._draw_target())
        game._handle_events()
        game._poll_displays(frame_delta)
        game.scene_manager.poll_held_repeats()
        game.flush_settings()

        self.run_ticks()

        game.scene_manager.draw(game._draw_target())
        game._present()
        if profiler:
            profiler.end_frame()
        if game._notice_ttl > 0.0:  # noqa: SLF001
            game._notice_ttl = max(  # noqa: SLF001
                0.0,
                game._notice_ttl - game._elapsed_ms(started) / 1000.0,  # noqa: SLF001
            )
            if game._notice_ttl == 0.0:  # noqa: SLF001
                game._notice = ()  # noqa: SLF001

    def run_ticks(self) -> None:
        """Drain the accumulator, capped so sustained overload cannot compound."""
        affordable = min(
            int(self._accumulator / Simulation.TIMESTEP), Simulation.MAX_TICKS_PER_FRAME
        )
        if affordable >= Simulation.MAX_TICKS_PER_FRAME:
            # Time already lost; carrying it forward turns a hitch into a stall.
            self._accumulator = 0.0
        for _ in range(affordable):
            scene = self.game.scene_manager.current
            if scene is not None and scene not in self._updated_scenes:
                self._updated_scenes.append(scene)
            self.game.scene_manager.update(Simulation.TIMESTEP)
            self._accumulator -= Simulation.TIMESTEP
        # Floating-point subtraction leaves a negative residue, which would
        # make render_alpha negative for one frame.
        self._accumulator = max(0.0, self._accumulator)
        for scene in self._updated_scenes:
            scene.finish_frame()
        self._updated_scenes.clear()
