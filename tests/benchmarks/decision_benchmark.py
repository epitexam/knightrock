from __future__ import annotations

import argparse
import os
import random
import statistics
import timeit

import pygame

from src.simulation.perception.awareness import Phase
from src.simulation.states.enemy_states import EnemyState
from tests.headless.arena import DT, arena, foe


def measure(iterations: int) -> float:
    level, _, player = arena()
    player.facing_right = True
    squad = []
    for index in range(12):
        guard = foe(level, "goblin", 1100 + 26 * index, reverse=True)
        guard.rng = random.Random(67 + index)
        guard.perception.phase = Phase.ALERT
        guard.perception.visible = True
        guard.state_machine.change_state(EnemyState.CHASE)
        squad.append(guard)

    def decide() -> None:
        for guard in squad:
            guard.think_timer = guard.think_commit = guard.think_reaction = 0.0
            guard.thought = guard.think_pending = ""
            guard._think(DT)

    for _ in range(80):
        decide()
    samples = timeit.repeat(decide, number=iterations, repeat=11)
    return statistics.median(samples) * 1_000_000 / iterations


def main() -> None:
    parser = argparse.ArgumentParser(description="Time a simultaneous decision by twelve guards")
    parser.add_argument("--iterations", type=int, default=90)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    if pygame.display.get_surface() is None:
        pygame.init()
        pygame.display.set_mode((64, 64))
    print(f"guards=12 median_us={measure(args.iterations):.2f}")


if __name__ == "__main__":
    main()
