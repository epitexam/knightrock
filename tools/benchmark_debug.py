"""Compare the same lab simulation and draw with four instrumentation settings."""

from __future__ import annotations

import argparse
import gc
import os
import tracemalloc
from pathlib import Path
from statistics import pstdev
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import pygame

from src.application.debug.export import fingerprint
from src.application.debug.profiling import Profiler, distribution
from src.application.debug.scenarios import LAB_ID, LabControls, Scenario, build_scenario
from src.application.game import Game
from src.application.scenes.gameplay_scene import GameplayScene
from src.simulation.settings import Debug, Simulation

MODES = ("off", "default", "selected", "all")


def setup(game: Game, spec: Scenario, mode: str) -> GameplayScene:
    Debug.set_enabled(mode != "off")
    surface = game.render_target
    ui = game.world_overlay(surface)
    level = build_scenario(spec, game.gameplay_data, LabControls(), surface, ui)
    scene = GameplayScene(game, LAB_ID, level)
    if game.ui:
        game.ui.world_ui.layers["statics"] = mode == "all"
    if mode in ("selected", "all"):
        scene.debug.active = True
        scene.debug.sync(level)
        scene.debug.page = "Nav"
        scene.debug.focus = mode == "selected"
        scene.debug.profiler = Profiler()
    return scene


def measure(game: Game, spec: Scenario, mode: str, ticks: int, warmup: int) -> list[str]:
    scene = setup(game, spec, mode)
    assert scene.level is not None
    samples = []
    hashes = []
    profiler = scene.debug.measuring
    gc.collect()
    for i in range(warmup + ticks):
        start = perf_counter_ns()
        if profiler:
            profiler.begin_frame(1)
        scene.update(Simulation.TIMESTEP)
        scene.finish_frame()
        scene.draw(game.render_target)
        if profiler:
            profiler.end_frame()
        elapsed = (perf_counter_ns() - start) / 1e6
        if i >= warmup:
            samples.append(elapsed)
        hashes.append(fingerprint(scene.level))
    stats = (*distribution(samples), pstdev(samples))
    over = sum(value > Simulation.TIMESTEP * 1000 for value in samples)
    print(f"{spec.count:2} {mode:9} " + " ".join(f"{value:7.3f}" for value in stats) + f" {over:5}")
    return hashes


def memory(game: Game) -> None:
    scene = setup(game, Scenario(layout="flat"), "selected")
    tracemalloc.start()
    for turn in range(1, 6):
        for _ in range(300):
            scene.update(Simulation.TIMESTEP)
            scene.finish_frame()
        history = scene.debug.history
        gc.collect()
        used, peak = tracemalloc.get_traced_memory()
        print(
            f"{turn * 300:4} ticks   retained={len(history.records)}  discarded={history.dropped}   live={used // 1024} KiB   peak={peak // 1024} KiB"
        )
    tracemalloc.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticks", type=int, default=120)
    parser.add_argument("--warmup", type=int, default=30)
    parser.add_argument("--seed", type=int, default=67)
    parser.add_argument("--layout", choices=("flat", "search", "spikes"), default="flat")
    parser.add_argument("--memory", action="store_true")
    args = parser.parse_args()
    if args.ticks < 1 or args.warmup < 0:
        parser.error("Expected positive ticks and nonnegative warmup")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        game = Game(save_path=root / "save.json", bindings_path=root / "settings.json")
        game.initialize_display()
        print(pygame.display.get_driver(), game.render_target.get_size(), args)
        print(" N mode          p50     p95     p99    peak   stdev  over")
        for count in (3, 8, 24) if args.layout == "search" else (1, 8, 24):
            reference = None
            spec = Scenario(layout=args.layout, count=count, seed=args.seed)
            for mode in MODES:
                observed = measure(game, spec, mode, args.ticks, args.warmup)
                if reference is not None and reference != observed:
                    tick = next(i for i, value in enumerate(observed) if value != reference[i])
                    raise RuntimeError(f"Simulation diverged for {count} {mode} at tick {tick}")
                reference = observed
        if args.memory:
            memory(game)


if __name__ == "__main__":
    main()
