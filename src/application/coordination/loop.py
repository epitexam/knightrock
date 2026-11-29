"""Fixed-step frame coordination, extracted from ``Game``.

``Game`` keeps the public API (``step``, ``clock``, ``_accumulator``,
``render_alpha``) as delegating properties and methods. The pacer and the
catch-up policy live here so the composition root no longer owns the loop's
state. Frame delta itself stays on ``Game`` because it reads the module-level
frame ceiling that the pacing tests monkeypatch.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.application.runtime_clock import FrameClock
from src.simulation.settings import Simulation

if TYPE_CHECKING:
    from src.application.game import Game


class LoopCoordinator:
    """Own the clock, the accumulator and the order of one frame."""

    def __init__(self, game: Game, clock: FrameClock) -> None:
        self.game = game
        self.clock = clock
        self._accumulator = 0.0
        self._elapsed = 0.0

    def step(self) -> None:
        """One frame: events, fixed ticks, one draw, one present."""
        game = self.game
        frame_delta = game._frame_delta()  # noqa: SLF001 - the pacer is a Game port
        clamped = min(frame_delta, Simulation.MAX_FRAME_TIME)
        # One monotonic time base: input repeats and the accumulator both read
        # the time this coordinator owns, never a second wall clock.
        self._elapsed += clamped
        self._accumulator += clamped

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

    def run_ticks(self) -> None:
        """Drain the accumulator, capped so sustained overload cannot compound."""
        affordable = min(
            int(self._accumulator / Simulation.TIMESTEP), Simulation.MAX_TICKS_PER_FRAME
        )
        if affordable >= Simulation.MAX_TICKS_PER_FRAME:
            # Time already lost; carrying it forward turns a hitch into a stall.
            self._accumulator = 0.0
        for _ in range(affordable):
            self.game.scene_manager.update(Simulation.TIMESTEP)
            self._accumulator -= Simulation.TIMESTEP
        # Floating-point subtraction leaves a negative residue, which would
        # make render_alpha negative for one frame.
        self._accumulator = max(0.0, self._accumulator)
