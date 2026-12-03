"""Perception cost: one tick of sight and hearing for a crowd of guards.

Not a correctness test: `tests/unit/test_benchmarks_runnable.py` only checks that
the script runs and prints the keys a reader would grep for. Run it directly for
a number; the shape of the line (N perceivers, one wall each) is what makes the
measurement comparable between runs.
"""

from __future__ import annotations

import argparse
import statistics
import time
from dataclasses import dataclass, field

import pygame

from src.simulation.perception.model import Noise, PerceptionState
from src.simulation.perception.system import PerceptionConfig, PerceptionSystem
from src.simulation.physics.spatial_hash import SpatialHash


@dataclass
class Guard:
    hitbox: pygame.FRect
    facing_right: bool = True
    vision_range: float = 400.0
    vision_fov_deg: float = 110.0
    vision_close_radius: float = 40.0
    vision_occluded: bool = True
    hearing_range: float = 240.0
    perception: PerceptionState = field(default_factory=PerceptionState)


class Wall:
    def __init__(self, x: float) -> None:
        self.rect = pygame.FRect(x, -40.0, 20.0, 240.0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=2000)
    args = parser.parse_args()

    grid = SpatialHash()
    for index in range(8):
        grid.add(Wall(160.0 + index * 70.0))
    guards = [
        Guard(
            hitbox=pygame.FRect(float(index * 60), 0.0, 20.0, 20.0),
            perception=PerceptionState(),
        )
        for index in range(12)
    ]
    target = type("Target", (), {"hitbox": pygame.FRect(700.0, 0.0, 20.0, 20.0)})()
    system = PerceptionSystem(PerceptionConfig())
    samples: list[float] = []
    for _ in range(args.iterations):
        system.noise_queue.emit(Noise(400.0, 10.0, 1.0, "footstep"))
        start = time.perf_counter()
        system.process(1 / 60, guards, target, grid, ())
        samples.append((time.perf_counter() - start) * 1_000_000.0)

    print(f"perception median_us={statistics.median(samples):.1f} guards={len(guards)}")
    print(f"rays_per_tick={len(guards) + 1}")


if __name__ == "__main__":
    main()
