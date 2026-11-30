# mypy: disable-error-code=attr-defined
"""The outer run loop, extracted from ``Game``.

Every crash returns a decision instead of restarting a loop from inside an
exception handler; ``Game.run`` stays a single delegating call so the loop is
testable through the patchable members on the composition root.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.application.game import Game


class RuntimeCoordinator:
    """Drive bootstrap and frames until the player asks to quit."""

    def __init__(self, game: Game) -> None:
        self.game = game

    def run(self) -> None:
        game = self.game
        booted = False
        try:
            while True:
                if not booted:
                    try:
                        game.bootstrap()
                    except Exception as error:  # noqa: BLE001 - bootstrap boundary
                        decision = game._recover_from(error)  # noqa: SLF001
                        if decision == "quit":
                            break
                        if decision == "retry":
                            booted = True
                        continue
                    booted = True

                try:
                    game._run_loop()  # noqa: SLF001 - patchable in tests
                except Exception as error:  # noqa: BLE001 - frame boundary
                    decision = game._recover_from(error)  # noqa: SLF001
                    if decision == "quit":
                        break
                    if decision == "retry":
                        booted = False
                    continue
                break
        finally:
            game.shutdown()
        if game._fatal_exit_code is not None:  # noqa: SLF001
            raise SystemExit(game._fatal_exit_code)  # noqa: SLF001
