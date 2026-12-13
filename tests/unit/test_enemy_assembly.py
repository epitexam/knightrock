from dataclasses import replace

import pygame
import pytest

from src.application.level_factory import build_level
from src.platform.input.input_manager import InputManager
from tests.headless.conftest import make_programmatic_level_data


@pytest.fixture
def world():
    pygame.init()
    pygame.display.set_mode((640, 480))
    data = make_programmatic_level_data()
    actors = data.object_layers["Entities"].objects
    actors.append(replace(actors[0], name="goblin", x=400.0, properties={"reverse": True}))
    actors.append(replace(actors[0], name="goblin", x=600.0, properties={"reserve": True}))
    return build_level(pygame.Surface((1152, 648)), data, InputManager())


def test_placed_reinforced_and_debug_guards_share_one_world(world):
    world._release_reserve()
    world.spawn_system._spawn_enemy("goblin", world.player)
    player, placed, reserve, debug = world.groups.fighters
    assert (placed.patrol_direction, reserve.hitbox.x != debug.hitbox.x) == (-1, True)
    assert [f.id for f in world.groups.fighters] == ["e0", "e1", "e2", "e3"]
    for table in world.movement_table, world.vitals_table, world.geometry_table, world.combat_table:
        assert len(table) == 4
    for guard in (placed, reserve, debug):
        assert guard.alert_board is world.perception_system.alert_board
        assert guard.role_coordinator is world.role_coordinator
        assert guard.attack_director is world.combat_director
        assert guard.platform_graph is world.platform_graph
        assert guard.combat.noise_sink is world.perception_system.noise_queue
    dummy = world.spawn_system.spawn_juggle_dummy(player)
    assert dummy.role_coordinator is None
    assert dummy.velocity.y < 0


def test_debug_guard_ticks_immediately_but_radio_guard_waits(world, monkeypatch):
    spawned = []

    def debug_spawn(*args):
        if not spawned:
            world.spawn_system._spawn_enemy("goblin", world.player)
            spawned.append(world.groups.fighters[-1])

    monkeypatch.setattr(world.spawn_system, "process", debug_spawn)
    monkeypatch.setattr(type(world.perception_system.alert_board), "take_radio", lambda board: True)
    world.update(1 / 60)
    radio = world.groups.fighters[-1]
    assert radio is not spawned[0]
    assert spawned[0].velocity.y > 0
    assert radio.velocity.y == 0
    world.update(1 / 60)
    assert radio.velocity.y > 0
