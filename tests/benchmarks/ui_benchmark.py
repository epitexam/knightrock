"""Frame cost of the debug panels and of every menu screen.

Run it from the repo root::

    uv run python tests/benchmarks/ui_benchmark.py

The dummy SDL driver has no fast renderer, so the absolute numbers are
CPU-only and not representative of a real window; the per-scene ratios are
the actionable part. The ``menu/*`` keys cover the menu screens, whose
frames are redrawn 60 times a second while nothing moves.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

if __package__ in {None, ""}:
    # Support ``python tests/benchmarks/ui_benchmark.py`` from the repo root:
    # the ``src`` imports below need the repo root on the path first. The SDL
    # drivers must also be chosen before pygame is imported.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from src.application.scene import Scene
from src.application.scenes.controls_category_scene import ControlsCategoryScene
from src.application.scenes.controls_scene import ControlsScene
from src.application.scenes.gameover_scene import GameOverScene
from src.application.scenes.level_select_scene import LevelSelectScene
from src.application.scenes.menu_scene import MenuScene
from src.application.scenes.options_scene import OptionsScene
from src.application.scenes.pause_scene import PauseScene
from src.application.scenes.victory_scene import VictoryScene
from src.application.scenes.video_scene import VideoScene
from src.presentation.display.framing import Framing
from src.presentation.rendering.camera import Camera
from src.presentation.rendering.renderer import Renderer
from src.presentation.ui.ui_manager import UIManager
from tests.fakes import player_shape


def _player() -> SimpleNamespace:
    return player_shape(
        state_machine=SimpleNamespace(
            current_state_name="idle", previous_state_name=None, history=[]
        ),
        velocity=pygame.math.Vector2(0.0, 0.0),
        on_surface={"floor": True, "left": False, "right": False},
        move_axis=0.0,
        jump_buffer_timer=0.0,
        coyote_timer=0.0,
        midair_jumps_left=1,
        wall_jumps_left=1,
        dash=SimpleNamespace(requested=False, duration_timer=0.0),
        combat=None,
        stagger_timer=0.0,
        invincibility_timer=0.0,
        health=100.0,
        max_health=100.0,
        guard_recovery_timer=0.0,
        guard_riposte_timer=0.0,
        dash_charges=2,
        max_dash_charges=2,
        dash_penalty_timer=0.0,
        dash_recharge_timer=0.0,
        speed=350.0,
        floor_control=25.0,
        air_control=12.0,
        jump_height=750.0,
        wall_jump_height=600.0,
        dash_speed=800.0,
        dash_duration=0.12,
        gravity_scale=1.0,
        otg_timer=0.0,
    )


def _game() -> SimpleNamespace:
    level = SimpleNamespace(
        deaths=0,
        groups=SimpleNamespace(
            entity_sprites=[],
            hazard_sprites=[],
            projectile_sprites=[],
        ),
    )
    return SimpleNamespace(
        scene_manager=SimpleNamespace(
            current=SimpleNamespace(level_id=0, level=level),
        )
    )


def _percentile(samples: list[float], value: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, int(len(ordered) * value))]


def run(size: tuple[int, int], iterations: int) -> dict[str, float]:
    pygame.init()
    pygame.display.set_mode(size)
    surface = pygame.Surface(size)
    # The renderer no longer builds the interface -- it is handed one, which is
    # the whole point of the injected overlay. So the manager is held here to
    # read the text cache off, instead of being reached back through the
    # renderer as `renderer.ui_manager`, which stopped existing when the
    # dependency was inverted.
    ui = UIManager(surface)
    renderer = Renderer(
        surface,
        Camera(Framing(float(size[0]), float(size[1]))),
        overlay=ui,
    )
    panel_samples: list[float] = []
    player = _player()
    game = _game()
    for _ in range(iterations):
        started = perf_counter()
        renderer.draw_debug_panels(
            player=player,
            fps=60.0,
            sprite_count=0,
            combat_count=0,
            entity_count=0,
            collision_count=0,
            hit_stop=0.0,
            spawn_cooldown=0.0,
            scene_host=game,
            frame_time=16.0,
        )
        panel_samples.append((perf_counter() - started) * 1000.0)
    result = {
        "p50": _percentile(panel_samples, 0.50),
        "p95": _percentile(panel_samples, 0.95),
        "p99": _percentile(panel_samples, 0.99),
        "max": max(panel_samples),
        "cache_entries": float(ui.renderer.text_cache_stats["entries"]),
    }
    result.update(_menu_samples(size, iterations))
    return result


def _menu_scenes(game) -> dict[str, Scene]:
    """One instance of every full-screen menu, keyed by display name."""
    return {
        "MenuScene": MenuScene(game),
        "OptionsScene": OptionsScene(game),
        "VideoScene": VideoScene(game),
        "ControlsCategoryScene": ControlsCategoryScene(game),
        "ControlsScene": ControlsScene(game, ControlsScene.MENU_SECTION),
        "ControlsGameplayScene": ControlsScene(game, ControlsScene.GAMEPLAY_SECTION),
        "LevelSelectScene": LevelSelectScene(game),
        "PauseScene": PauseScene(game, level_id=0),
        "GameOverScene": GameOverScene(game, level_id=0),
        "VictoryScene": VictoryScene(game, level_id=0),
    }


def _menu_samples(size: tuple[int, int], iterations: int) -> dict[str, float]:
    """Per-frame draw cost of each menu screen.

    The menu frames are the ones a player stares at while nothing moves, so a
    dropped cache there is pure waste. Reported as ``menu/<name>`` keys; the
    dummy SDL driver has no fast renderer, so these are CPU-only figures and
    the absolute values are not representative of a real window.
    """
    from src.application.game import Game

    game = Game()
    game.initialize_display()
    game.clock = pygame.time.Clock()
    results: dict[str, float] = {}
    for name, scene in _menu_scenes(game).items():
        game.scene_manager.switch(scene)
        for _ in range(20):
            game.scene_manager.draw(pygame.display.get_surface())
        samples: list[float] = []
        for _ in range(iterations):
            started = perf_counter()
            game.scene_manager.draw(pygame.display.get_surface())
            samples.append((perf_counter() - started) * 1000.0)
        results[f"menu/{name}/p50"] = _percentile(samples, 0.50)
        results[f"menu/{name}/p95"] = _percentile(samples, 0.95)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=300)
    args = parser.parse_args()
    for size in ((640, 480), (1024, 768), (1440, 900)):
        result = run(size, args.iterations)
        rendered = " ".join(f"{key}={value:.3f}" for key, value in result.items())
        print(f"{size[0]}x{size[1]} {rendered}")


if __name__ == "__main__":
    main()


def measure_annotations(count: int = 8, iterations: int = 200) -> dict[str, float]:
    from src.presentation.ui.panel_renderer import PanelRenderer
    from src.presentation.ui.world_ui import WorldUI
    from tests.headless.arena import arena, foe

    pygame.init()
    surface = pygame.display.set_mode((1152, 648))
    camera = Camera(Framing(1152.0, 648.0))
    level, _, player = arena()
    player.hitbox.midbottom = (548, 400)
    for i in range(count):
        enemy = foe(level, "goblin", 110.0 + i * 130.0)
        enemy.hitbox.midbottom = (110.0 + i * 130.0, 400)
    sprites = tuple(level.groups.entity_sprites) + tuple(level.groups.collision_sprites)
    results = {}
    for mode in ("default", "perception", "labels", "selected"):
        ui = WorldUI(PanelRenderer(surface))
        if mode in {"perception", "labels"}:
            ui.toggle(mode)
        group = sprites if mode != "selected" else sprites[:2] + sprites[-1:]
        samples = []
        for i in range(iterations + 20):
            surface.fill((0, 0, 0))
            started = perf_counter()
            ui.draw_debug_overlays(group, camera, 0.0)
            if i >= 20:
                samples.append((perf_counter() - started) * 1000)
        for q in (50, 95, 99):
            results[f"{mode}/p{q}"] = round(_percentile(samples, q / 100), 3)
    return results
