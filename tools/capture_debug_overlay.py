"""Render an actual laboratory frame, including the chosen inspector page."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from src.application.debug.scenarios import LAB_ID, LAYOUTS, Scenario
from src.application.game import Game
from src.application.scenes.gameplay_scene import GameplayScene
from src.shared.input_actions import InputAction
from src.shared.input_state import InputState
from src.simulation.settings import Debug, Simulation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", nargs="?", type=Path, default=Path("/tmp/opencode/debug-overlay.png")
    )
    parser.add_argument("--layout", choices=LAYOUTS, default="range")
    parser.add_argument("--profile", default="goblin")
    parser.add_argument(
        "--page",
        choices=("Info", "AI", "Nav", "Time", "Fight", "Body", "Lab", "File", "Perf"),
        default="Fight",
    )
    parser.add_argument("--ticks", type=int, default=5)
    parser.add_argument("--seed", type=int, default=67)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument(
        "--clean", action="store_true", help="Hide cards, base panels and estimated vision cones"
    )
    args = parser.parse_args()
    pygame.init()
    Debug.set_enabled(True)
    with TemporaryDirectory() as tmp:
        game = Game(save_path=Path(tmp) / "save.json", bindings_path=Path(tmp) / "settings.json")
        game.initialize_display()
        scene = GameplayScene(game, LAB_ID)
        scene.load_scenario(
            Scenario(layout=args.layout, profile=args.profile, seed=args.seed, reverse=args.reverse)
        )
        controls = scene.lab_controls
        assert controls is not None and scene.level is not None
        controls.source = controls.keyboard = None
        scene.debug.page = args.page
        if args.clean and game.ui is not None:
            game.ui.world_ui.layers.update(labels=False, panels=False, perception=False)
        if args.page == "Fight":
            scene.debug.select(scene.level.player.id)
            controls.input = InputState(held_actions=frozenset({InputAction.ATTACK_1}))
        if args.page == "Perf":
            scene.debug.action("profile")
        scene.frozen = False
        for _ in range(args.ticks):
            profiler = scene.debug.measuring
            if profiler:
                profiler.begin_frame(1)
            scene.update(Simulation.TIMESTEP)
            scene.finish_frame()
            if profiler:
                scene.draw(game.render_target)
                profiler.end_frame()
        scene.draw(game.render_target)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        pygame.image.save(game.render_target, args.output)
        print(args.output)


if __name__ == "__main__":
    main()
