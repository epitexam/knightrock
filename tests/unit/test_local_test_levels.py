"""The local test levels build with a player and enemies.

``assets/data`` is git-ignored, so each case is skipped in CI, exactly like the
shipped-level enemy test. They exist to exercise the AI features by hand, and
this keeps them from silently rotting into unparseable maps.
"""

import os
from pathlib import Path

import pygame
import pytest

LEVELS_DIR = Path(__file__).resolve().parents[2] / "assets" / "data" / "levels"


@pytest.fixture(scope="module", autouse=True)
def _headless_display() -> None:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((320, 240))


@pytest.mark.parametrize("name", ["stealth.tmx", "gauntlet.tmx", "boss_arena.tmx"])
def test_a_local_test_level_builds(name: str) -> None:
    path = LEVELS_DIR / name
    if not path.is_file():
        pytest.skip(f"{name} is a local Tiled asset")

    from src.application.level_factory import build_level
    from src.platform.input.input_manager import InputManager
    from src.simulation.entities.enemies.enemy import Enemy
    from src.simulation.level.level_data import LevelData
    from src.simulation.level.tmx_adapter import TmxAdapter

    data = LevelData.from_tmx(TmxAdapter.load(path))
    level = build_level(pygame.Surface((1280, 720)), data, InputManager())

    assert level.player is not None
    enemies = [fighter for fighter in level.groups.fighters if isinstance(fighter, Enemy)]
    assert enemies, f"{name} places no enemy to test against"


def test_the_boss_arena_holds_its_boss_and_its_exit() -> None:
    path = LEVELS_DIR / "boss_arena.tmx"
    if not path.is_file():
        pytest.skip("boss_arena.tmx is a local Tiled asset")

    from src.application.level_factory import build_level
    from src.platform.input.input_manager import InputManager
    from src.simulation.entities.enemies.enemy import Enemy
    from src.simulation.level.level_data import LevelData
    from src.simulation.level.tmx_adapter import TmxAdapter

    data = LevelData.from_tmx(TmxAdapter.load(path))
    level = build_level(pygame.Surface((1280, 720)), data, InputManager())

    assert level.boss_zones
    bosses = [
        fighter
        for fighter in level.groups.fighters
        if isinstance(fighter, Enemy) and fighter.boss_config is not None
    ]
    assert bosses
    assert level.boss_zones[0].colliderect(bosses[0].hitbox)
