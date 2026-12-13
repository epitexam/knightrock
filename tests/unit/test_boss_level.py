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


def test_a_reserve_guard_waits_off_stage_then_answers_the_radio() -> None:
    from src.application.level_factory import build_level
    from src.platform.input.input_manager import InputManager
    from src.simulation.entities.enemies.enemy import Enemy
    from src.simulation.level.level_data import (
        LevelConfig,
        LevelData,
        ObjectData,
        ObjectLayerData,
    )

    def obj(name: str, x: float, reserve: bool = False) -> ObjectData:
        return ObjectData(
            name=name,
            x=x,
            y=100.0,
            width=0.0,
            height=0.0,
            gid=None,
            image=None,
            points=None,
            properties={"reserve": reserve} if reserve else {},
        )

    data = LevelData(
        width=20,
        height=10,
        tile_size=64,
        object_layers={
            "Objects": ObjectLayerData(name="Objects", objects=[obj("player", 100.0)]),
            "Enemies": ObjectLayerData(
                name="Enemies",
                objects=[obj("tooth", 300.0), obj("warden", 400.0, reserve=True)],
            ),
        },
        config=LevelConfig(),
    )
    level = build_level(pygame.Surface((1280, 720)), data, InputManager())

    placed = [f for f in level.groups.fighters if isinstance(f, Enemy)]
    assert [enemy.enemy_type for enemy in placed] == ["tooth"]
    assert level.spawn_system.reserve_enemies == [("warden", (400.0, 100.0))]

    level._release_reserve()  # noqa: SLF001 - the radio seam under test

    types = [f.enemy_type for f in level.groups.fighters if isinstance(f, Enemy)]
    assert "warden" in types
    assert level.spawn_system.reserve_enemies == []


@pytest.mark.skipif(not LEVEL.is_file(), reason="the boss test level is a local Tiled asset")
def test_the_boss_test_level_builds_with_its_zones_and_boss() -> None:
    from src.application.level_factory import build_level
    from src.platform.input.input_manager import InputManager
    from src.simulation.entities.enemies.enemy import Enemy
    from src.simulation.level.level_data import LevelData
    from src.simulation.level.tmx_adapter import TmxAdapter

    data = LevelData.from_tmx(TmxAdapter.load(LEVEL))
    level = build_level(pygame.Surface((1280, 720)), data, InputManager())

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


def test_entering_the_arena_introduces_the_boss() -> None:
    path = LEVEL.parent / "boss_arena.tmx"
    if not path.is_file():
        pytest.skip("boss_arena.tmx is a local Tiled asset")

    from src.application.level_factory import build_level
    from src.platform.input.input_manager import InputManager
    from src.simulation.entities.enemies.enemy import Enemy
    from src.simulation.level.level_data import LevelData
    from src.simulation.level.tmx_adapter import TmxAdapter

    data = LevelData.from_tmx(TmxAdapter.load(path))
    level = build_level(pygame.Surface((1280, 720)), data, InputManager())
    boss = next(
        fighter
        for fighter in level.groups.fighters
        if isinstance(fighter, Enemy) and fighter.boss_config is not None
    )
    assert boss.boss_introduced is False
    zone = level.boss_zones[0]
    level.player.hitbox.centerx = zone.centerx
    level.player.hitbox.bottom = 832.0
    level.player.sync_rects()

    level.update(1 / 60)

    assert boss.boss_introduced is True
    assert boss.vitals.invincibility_timer > 0.0
