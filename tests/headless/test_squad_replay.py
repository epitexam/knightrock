import random

import pygame

from src.application.scenes.gameplay_scene import GameplayScene
from src.application.scenes.pause_scene import PauseScene
from src.shared.input_actions import InputAction
from src.simulation.entities.projectile import FIREBOLT_CONFIG
from src.simulation.level.level_data import TileLayerData
from src.simulation.perception.awareness import Phase
from src.simulation.settings import Debug
from tests.headless.arena import DT, arena, foe
from tests.headless.conftest import make_programmatic_level_data


def squad_run():
    level, pad, player = arena()
    guard = foe(level, "goblin", 1140.0, reverse=True)
    assert guard.role_coordinator is level.role_coordinator
    assert guard.attack_director is level.combat_director
    assert guard.belief_map is level.perception_system.belief_map
    assert guard.combat.noise_sink is level.perception_system.noise_queue
    for i, fighter in enumerate(level.groups.fighters):
        fighter.rng = random.Random(901 + i)
    history = []
    for tick in range(160):
        pad.axis = 1.0 if 25 <= tick < 36 else 0.0
        pad.held = frozenset({InputAction.ATTACK_1}) if tick == 70 else frozenset()
        level.update(DT)
        history.append(
            (
                guard.perception.phase,
                guard.perception.last_known_x,
                guard.state_machine.current_state_name,
                guard.hitbox.center,
                guard.facing_right,
                guard.health,
                player.health,
                level.role_coordinator.save_state(),
                guard.rng.getstate(),
            )
        )
    return history


def test_squad_decisions_repeat_at_the_same_tick():
    first = squad_run()
    assert first == squad_run()
    assert {row[0] for row in first} >= {Phase.SUSPICIOUS, Phase.ALERT}


def test_gameplay_scene_preserves_short_tap_across_hit_stop_and_pause(game_runtime):
    game = game_runtime
    data = make_programmatic_level_data()
    tile = pygame.Surface((64, 64))
    data.tile_layers["Terrain"] = TileLayerData("Terrain", [(i, 5, tile) for i in range(20)])
    game.level_manager._cache[0] = data
    scene = GameplayScene(game)
    manager = game.scene_manager
    manager.switch(scene)
    level = scene.level
    manager.push(PauseScene(game))
    manager.update(DT)
    assert level.tick == 0
    manager.pop()
    level.gameplay_loop.combat_system.hit_stop_timer = DT
    key = game.input_provider._bindings.gameplay.keyboard[InputAction.JUMP]
    for event in (pygame.KEYDOWN, pygame.KEYUP):
        game.input_provider.note_event(pygame.event.Event(event, key=key))
    manager.update(DT)
    assert not level.input_manager.just_pressed(InputAction.JUMP)
    manager.update(DT)
    assert level.input_manager.just_pressed(InputAction.JUMP)
    manager.update(DT)
    assert not level.input_manager.just_pressed(InputAction.JUMP)


def test_reserve_appears_then_leaves_a_single_interest():
    level, _, _ = arena()
    level.spawn_system.reserve_enemies.append(("goblin", (830.0, 340.0)))
    level._release_reserve()
    guard = level.groups.fighters[-1]
    assert guard.role_coordinator is level.role_coordinator
    guard.die()
    for _ in range(3):
        level.update(DT)
    assert guard in level.groups.fighters
    assert [i.kind for i in level.perception_system.interest_board.interests] == ["corpse"]


def test_seeded_reinforcement_replays_from_before_creation():
    from src.application.level_factory import build_level
    from src.platform.input.input_manager import InputManager

    level = build_level(
        pygame.Surface((1152, 648)), make_programmatic_level_data(), InputManager(), replay_seed=503
    )
    level.spawn_system.reserve_enemies.append(("goblin", (300.0, 100.0)))
    state = level.save_state()

    def replay():
        level._release_reserve()
        guard = level.groups.fighters[-1]
        history = []
        for _ in range(90):
            level.update(DT)
            history.append(
                (
                    guard.patrol_direction,
                    guard.thought,
                    guard.state_machine.current_state_name,
                    guard.save_state().extra,
                    guard.rng.getstate(),
                    level.role_coordinator.save_state(),
                )
            )
        return history

    baseline = replay()
    level.load_state(state)
    assert replay() == baseline


def test_last_dead_observer_leaves_a_body_and_alarm_but_no_spotted_icon():
    level, _, player = arena()
    guard = foe(level, "goblin", 1140.0, reverse=True)
    guard.perception.phase = Phase.ALERT
    level.perception_system.alert_board.advance(DT, True)
    guard.die()
    level.update(DT)
    assert guard in level.groups.fighters
    assert [i.kind for i in level.perception_system.interest_board.interests] == ["corpse"]
    assert player.render_hints.alert_phase == "alert"
    assert player.render_hints.stealth_state == "exposed"
    level.gameplay_loop.hide_zones = (player.hitbox.copy(),)
    level.update(DT)
    assert player.render_hints.stealth_state == "hidden"


def test_another_living_observer_still_spots_the_player():
    level, _, player = arena()
    fallen = foe(level, "goblin", 1140.0, reverse=True)
    living = foe(level, "goblin", 1060.0, reverse=True)
    fallen.die()
    living.perception.phase = Phase.ALERT
    living.perception.awareness = 1.0
    level.update(DT)
    assert player.render_hints.stealth_state == "spotted"


def test_restoring_a_guard_preserves_simultaneous_contact_priority():
    level, _, player = arena()
    first = foe(level, "goblin", 1300, reverse=False)
    second = foe(level, "goblin", 1300, reverse=False)
    fighters = [player, first, second]
    saved = level.save_state()

    def contact():
        level.projectile_system.spawn(FIREBOLT_CONFIG, first.hitbox.center, (1, 0), "player")
        level.update(DT)
        return first.health, second.health

    expected = contact()
    assert expected[0] < expected[1]
    first.kill()
    level.load_state(saved)
    assert contact() == expected
    assert level.groups.fighters == fighters
    for table in (
        level.movement_table,
        level.geometry_table,
        level.combat_table,
        level.vitals_table,
    ):
        owners = [table.column("owner")[slot] for slot in table.alive]
        assert owners == ([f.vitals for f in fighters] if table is level.vitals_table else fighters)
    proxies = [fighter.presentation for fighter in fighters]
    for group in (
        level.groups.entity_sprites,
        level.groups.combat_sprites,
        level.groups.presentation_sprites,
        level.groups.all_sprites,
    ):
        assert [sprite for sprite in group if sprite in proxies] == proxies


def test_rewind_replays_each_patrol_step_after_turning_around():
    level, _, _ = arena()
    guard = foe(level, "goblin", 2000, reverse=False)
    saved = level.save_state()

    def path():
        history = []
        for _ in range(120):
            level.update(DT)
            history.append((guard.hitbox.center, guard.patrol_direction, guard.facing_right))
        return history

    expected = path()
    assert expected[-1][0][0] > expected[0][0][0]
    guard.turn_around()
    level.load_state(saved)
    assert path() == expected


def test_debug_spawn_replays_the_same_held_key_and_cooldown(monkeypatch):
    monkeypatch.setattr(Debug, "_override", True)
    level, _, _ = arena()
    keys = [False] * 256
    keys[pygame.K_g] = True
    level.gameplay_loop._held_keys = lambda: keys
    before = level.save_state()
    level.update(DT)
    expected = [f.id for f in level.groups.fighters]
    assert expected == ["e0", "e1"]
    cooldown = level.spawn_system.spawn_cooldowns["goblin"]
    assert cooldown > 0
    level.spawn_system.debug_cooldowns["juggle"] = 0.3
    during = level.save_state()
    level.load_state(before)
    assert "juggle" not in level.spawn_system.debug_cooldowns
    level.update(DT)
    assert [f.id for f in level.groups.fighters] == expected
    assert level.spawn_system.spawn_cooldowns["goblin"] == cooldown
    level.spawn_system.spawn_cooldowns["goblin"] = 0.0
    level.load_state(during)
    assert level.spawn_system.debug_cooldowns["juggle"] == 0.3
    level.update(DT)
    assert [f.id for f in level.groups.fighters] == expected
    assert level.spawn_system.spawn_cooldowns["goblin"] == cooldown - DT
