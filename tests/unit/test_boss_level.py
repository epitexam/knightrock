"""The local boss test level builds with its zones and its boss.

``assets/data`` is git-ignored, so this is skipped in CI exactly like the
shipped-level enemy test: without the map there is nothing to check against.
"""

import os
from pathlib import Path

import pygame
import pytest

LEVEL = Path(__file__).resolve().parents[2] / "assets" / "data" / "levels" / "boss.tmx"


@pytest.fixture(scope="module", autouse=True)
def _headless_display() -> None:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((320, 240))


@pytest.mark.skipif(not LEVEL.is_file(), reason="the boss test level is a local Tiled asset")
def test_the_boss_test_level_builds_with_its_zones_and_boss() -> None:
    from src.platform.input.input_manager import InputManager
    from src.simulation.entities.enemies.enemy import Enemy
    from src.simulation.level.level import Level
    from src.simulation.level.level_data import LevelData
    from src.simulation.level.tmx_adapter import TmxAdapter

    data = LevelData.from_tmx(TmxAdapter.load(LEVEL))
    level = Level(pygame.Surface((1280, 720)), data, InputManager())

    assert len(level.hide_zones) == 2
    assert len(level.boss_zones) == 1
    bosses = [
        fighter
        for fighter in level.groups.fighters
        if isinstance(fighter, Enemy) and fighter.boss_config is not None
    ]
    assert bosses, "the level places no boss"
    assert level.boss_zones[0].colliderect(bosses[0].hitbox)
    assert level.player.hitbox.right < level.boss_zones[0].left
