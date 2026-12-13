"""Perception cost: a tick of sight and hearing, a belief wipe and a debug cone.

Not a correctness test: `tests/unit/test_benchmarks_runnable.py` only checks that
the script runs and prints the keys a reader would grep for. Run it directly for
a number; the shape of each line is what makes the measurements comparable
between runs. The belief and cone lines are the two hotspots a past regression
came from (17 fps in the debug overlay), kept here so it is measured, not
remembered.
"""

from __future__ import annotations

import argparse
import math
import statistics
import time
from dataclasses import dataclass, field
from types import SimpleNamespace

import pygame

from src.shared.render_hints import RenderHints
from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.geometry import BoxIndex, ray_hit_distance
from src.simulation.perception.model import Noise, Perceiver, PerceptionConfig, PerceptionState
from src.simulation.perception.senses import Sense, SenseOutput, SenseWorld
from src.simulation.perception.signal import Modality
from src.simulation.perception.system import PerceptionSystem
from src.simulation.physics.platform_graph import PlatformGraph
from src.simulation.physics.spatial_hash import SpatialHash


@dataclass
class Guard:
    hitbox: pygame.FRect
    render_hints: RenderHints = field(default_factory=RenderHints)
    facing_right: bool = True
    gaze_pitch: float = 0.0
    low_stance: bool = False
    senses: frozenset[str] = frozenset({"sight", "hearing"})
    vision_range: float = 400.0
    vision_fov_deg: float = 110.0
    vision_close_radius: float = 40.0
    vision_occluded: bool = True
    hearing_range: float = 240.0
    perception: PerceptionState = field(default_factory=PerceptionState)


class Wall:
    def __init__(self, x: float) -> None:
        self.rect = pygame.FRect(x, -40.0, 20.0, 240.0)


def _median(runs: int, action: object) -> float:
    samples: list[float] = []
    for _ in range(runs):
        start = time.perf_counter()
        action()  # type: ignore[operator]
        samples.append((time.perf_counter() - start) * 1_000_000.0)
    return statistics.median(samples)


@dataclass
class CountingSense:
    sense: Sense
    rays: int = 0

    @property
    def modality(self) -> Modality:
        return self.sense.modality

    def perceive(self, perceiver: Perceiver, world: SenseWorld, budget: int) -> SenseOutput:
        result = self.sense.perceive(perceiver, world, budget)
        self.rays += result.rays
        return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=200)
    args = parser.parse_args()
    runs = max(1, args.iterations)

    grid = SpatialHash()
    for index in range(8):
        grid.add(Wall(160.0 + index * 70.0))
    guards = [Guard(hitbox=pygame.FRect(float(index * 60), 0.0, 20.0, 20.0)) for index in range(12)]
    target = type(
        "Target", (), {"hitbox": pygame.FRect(700.0, 0.0, 20.0, 20.0), "low_stance": False}
    )()
    system = PerceptionSystem(PerceptionConfig())

    def tick() -> None:
        system.noise_queue.emit(Noise(400.0, 10.0, 1.0, "footstep"))
        system.process(1 / 60, guards, target, grid, ())

    print(f"perception median_us={_median(runs, tick):.1f} guards={len(guards)}")
    counters = tuple(CountingSense(sense) for sense in system.senses)
    system.senses = counters
    tick()
    details = " ".join(f"{c.modality.value}={c.rays}" for c in counters)
    print(f"rays_per_tick={sum(c.rays for c in counters)} {details}")

    belief = BeliefMap(cell_size=64.0)
    for index in range(512):
        belief.seed(float((index % 32) * 64 + 32), float((index // 32) * 64 + 32))
    walls = [pygame.FRect(float(index * 8), -100.0, 16.0, 900.0) for index in range(400)]
    index = BoxIndex(walls)

    def wipe() -> None:
        belief.visible_from((300.0, 300.0), (1.0, 0.0), 0.9, 500.0, index)

    print(f"belief_wipe_us={_median(runs, wipe):.1f} cells=512 walls={len(walls)}")
    print(f"belief_diffuse_us={_median(runs, lambda: belief.diffuse(1 / 60)):.1f}")

    directions = [
        (math.cos(angle), math.sin(angle)) for angle in (i * math.pi / 160 for i in range(160))
    ]

    def cone() -> None:
        for direction in directions:
            tip = (300.0 + direction[0] * 500.0, 300.0 + direction[1] * 500.0)
            ray_hit_distance((300.0, 300.0), direction, 500.0, index.near((300.0, 300.0), tip))

    print(f"cone_rays_us={_median(runs, cone):.1f} rays={len(directions)}")

    # A realistic terrain: many short surfaces at distinct heights, which is
    # the worst case for the breadth-first route query the chase caches.
    graph = PlatformGraph.build(
        [
            SimpleNamespace(hitbox=pygame.FRect(col * 96.0, row * 64.0 + col * 8.0, 64.0, 16.0))
            for row in range(10)
            for col in range(12)
        ]
    )

    def route() -> object:
        return graph.route((0.0, 0.0), (1100.0, 700.0), 90.0, 60.0, 300.0)

    print(f"graph_route_us={_median(runs, route):.1f} surfaces={len(graph.surfaces)}")


if __name__ == "__main__":
    main()
