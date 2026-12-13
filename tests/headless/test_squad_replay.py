import random

import pygame

from src.application.scenes.gameplay_scene import GameplayScene
from src.application.scenes.pause_scene import PauseScene
from src.shared.input_actions import InputAction
from src.simulation.level.level_data import TileLayerData
from src.simulation.perception.awareness import Phase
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
