"""End-to-end determinism tests for the local rollback core (Phase 3 #3).

These tests prove the real invariant: *capturing a Level at tick K,
advancing the same Level through scripted inputs up to tick N, and then
rolling back to K and re-running the same script* must produce an
end-of-run state that is bit-identical to the end-of-run state of the
first forward pass.

A second group of tests covers the side-effects that only matter on a
real ``Level``: resurrecting entities that have been ``kill()``-ed and
reaping entities that were spawned after the target tick.
"""

from __future__ import annotations

import os

import pygame
import pytest

from src.platform.input.input_provider import InputProvider
from src.shared.input_actions import InputAction
from src.shared.input_state import InputState
from src.simulation.entities.enemies.factory import create_enemy
from src.simulation.entities.entity import Entity
from src.simulation.entities.id_factory import IdFactory
from src.simulation.entities.projectile import FIREBOLT_CONFIG, STONE_CONFIG
from src.simulation.level.level import Level


@pytest.fixture(scope="module", autouse=True)
def _headless_display() -> None:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((640, 480))


@pytest.fixture()
def scripted_level(build_level):
    """Level with rollback enabled; no enemy yet (caller decides)."""
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    # Enlarge the buffer so a 30-tick run stays fully rewindable.
    level.rollback = type(level.rollback)(capacity=64)
    return level


def _extract_entity_state(entity: Entity) -> dict[str, object]:
    """Comparable view of one entity's simulation-visible state."""
    return {
        "hitbox": (entity.hitbox.x, entity.hitbox.y, entity.hitbox.width, entity.hitbox.height),
        "velocity": (entity.velocity.x, entity.velocity.y),
        "on_surface": dict(entity.on_surface),
        "health": entity.health,
        "is_dead": entity.is_dead,
        "facing_right": entity.facing_right,
        "move_axis": entity.move_axis,
        "state": getattr(entity.state_machine, "current_state_name", None),
    }


class _RemotePad(InputProvider):
    """The input of each tick, handed in from outside -- as netcode would.

    The level reads its provider on every simulated tick, so a state planted
    with ``apply_remote_state`` before ``level.update`` would be read over at
    once. A provider is the seam a network session plugs into.
    """

    def __init__(self) -> None:
        self.next = InputState()

    def poll(self) -> InputState:
        return self.next


def _pad(level: Level) -> _RemotePad:
    pad = _RemotePad()
    level.input_manager._provider = pad
    return pad


def _script_tick(level: Level, inputs: InputState) -> None:
    provider = level.input_manager._provider
    assert isinstance(provider, _RemotePad), "build the level with _pad(level) first"
    provider.next = inputs
    level.update(1 / 60)


def test_rollback_replays_identical_state_from_same_inputs(build_level) -> None:
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=64)

    script = [InputState() for _ in range(20)]
    for tick in range(3, 8):
        script[tick] = InputState(move_axis=1.0)
    for tick in range(10, 14):
        script[tick] = InputState(move_axis=-1.0)
    script[6] = InputState(held_actions=frozenset({InputAction.JUMP}))
    script[15] = InputState(held_actions=frozenset({InputAction.JUMP}))

    rollback_tick = 9

    # First forward pass — record state at `rollback_tick` and at the end.
    for _t, inputs in enumerate(script[: rollback_tick + 1]):
        _script_tick(level, inputs)
    state_at_rollback = {k: _extract_entity_state(level.player) for k in ("player",)}
    player_before = {k: dict(v) for k, v in state_at_rollback.items()}

    # Continue forward to the end of the script.
    for inputs in script[rollback_tick + 1 :]:
        _script_tick(level, inputs)
    end_state_first_pass = _extract_entity_state(level.player)

    # Roll back to `rollback_tick` and re-run the same remaining inputs.
    assert level.rollback.rollback_to(level, rollback_tick) is True
    assert _extract_entity_state(level.player) == player_before["player"]

    for inputs in script[rollback_tick + 1 :]:
        _script_tick(level, inputs)
    end_state_second_pass = _extract_entity_state(level.player)

    assert end_state_second_pass == end_state_first_pass
    # The script did something: a replay of a player who never moved proves nothing.
    assert end_state_first_pass["hitbox"] != player_before["player"]["hitbox"]


def test_rollback_restores_input_edges_for_replayed_actions(build_level) -> None:
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=8)
    held_jump = InputState(held_actions=frozenset({InputAction.JUMP}))

    _script_tick(level, InputState())
    _script_tick(level, held_jump)
    assert level.rollback.rollback_to(level, 0) is True

    level.input_manager._provider.next = held_jump  # type: ignore[attr-defined]
    level.input_manager.update()

    assert level.input_manager.just_pressed(InputAction.JUMP) is True


def test_rollback_resurrects_killed_enemy(build_level) -> None:
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=64)

    enemy = create_enemy(
        name="goblin",
        pos=(300.0, 100.0),
        groups=(level.groups.all_sprites,),
        collision_sprites=level.groups.collision_sprites,
        player_reference=level.player,
    )
    level.groups.add_fighter(enemy)
    enemy.spatial_hash = level.spatial_hash

    # Tick 0: enemy alive, captured.
    level.update(1 / 60)
    assert level.rollback.latest_tick == 0
    assert enemy in level.groups.fighters

    # Tick 1: kill the enemy; a near-expired linger lets the reaper take it
    # in the same tick, which is what this test needs to rewind.
    enemy.health = 0.0
    enemy.corpse_timer = 0.01
    level.update(1 / 60)
    assert enemy not in level.groups.fighters
    assert enemy.is_dead

    # Roll back to tick 0: enemy must reappear and be alive.
    assert level.rollback.rollback_to(level, 0) is True
    assert enemy in level.groups.fighters
    assert enemy.is_dead is False
    assert enemy.health == pytest.approx(enemy.max_health)


def test_rollback_reaps_entity_spawned_after_snapshot(build_level) -> None:
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=64)

    # Tick 0: no enemy yet.
    level.update(1 / 60)

    # Tick 1: spawn an enemy "at runtime" and tick once more.
    enemy = create_enemy(
        name="goblin",
        pos=(300.0, 100.0),
        groups=(level.groups.all_sprites,),
        collision_sprites=level.groups.collision_sprites,
        player_reference=level.player,
    )
    level.groups.add_fighter(enemy)
    enemy.spatial_hash = level.spatial_hash
    level.update(1 / 60)
    assert enemy in level.groups.fighters

    # Roll back to tick 0 — the spawn happened AFTER, so it must be reaped.
    assert level.rollback.rollback_to(level, 0) is True
    assert enemy not in level.groups.fighters
    assert enemy.is_dead is False  # not killed, just removed from groups


def test_rollback_reaps_a_projectile_spawned_after_the_snapshot(build_level) -> None:
    """A shot from the discarded future must not survive a rewind."""
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=64)

    # Tick 0: the captured state has no projectile in flight.
    level.update(1 / 60)
    assert not list(level.groups.projectile_sprites)

    # Tick 1: a shot is launched and flies for one tick.
    shot = level.projectile_system.spawn(
        FIREBOLT_CONFIG,
        pos=(200.0, 100.0),
        velocity=(300.0, 0.0),
        faction="player",
    )
    level.update(1 / 60)
    assert shot in level.groups.projectile_sprites

    # Rewind to tick 0: that shot did not exist yet.
    assert level.rollback.rollback_to(level, 0) is True
    assert shot not in level.groups.projectile_sprites
    assert shot not in level.groups.all_sprites


def test_rollback_restores_an_in_flight_projectile(build_level) -> None:
    """A shot that existed at the captured tick comes back where it was."""
    level = build_level()
    _pad(level)
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=64)

    shot = level.projectile_system.spawn(
        FIREBOLT_CONFIG,
        pos=(200.0, 100.0),
        velocity=(300.0, 0.0),
        faction="player",
    )
    level.update(1 / 60)
    captured_pos = (shot.hitbox.x, shot.hitbox.y)
    captured_life = shot.life

    level.update(1 / 60)
    assert (shot.hitbox.x, shot.hitbox.y) != captured_pos

    assert level.rollback.rollback_to(level, 0) is True
    assert shot in level.groups.projectile_sprites
    assert (shot.hitbox.x, shot.hitbox.y) == captured_pos
    assert shot.life == pytest.approx(captured_life)


@pytest.fixture(autouse=True)
def _programmatic_levels_for_scene_tests(monkeypatch) -> None:
    """These tests exercise orchestration, not the git-ignored TMX files."""
    from src.simulation.level.level_manager import LevelManager
    from tests.headless.conftest import make_programmatic_level_data

    monkeypatch.setattr(LevelManager, "get", lambda self, _level_id: make_programmatic_level_data())


def test_rollback_restores_contact_and_hazard_cooldowns(build_level) -> None:
    """A rewind must replay the same damage gates, not just the same positions."""
    level = build_level()
    level.rollback_enabled = True
    level.rollback = type(level.rollback)(capacity=64)

    contact = level.contact_damage_system._pair_cooldown  # noqa: SLF001 - under test
    hazard = level.hazard_damage_system._pair_cooldown  # noqa: SLF001
    contact.record(7, "player")
    hazard.record(11, "player")
    contact.commit()
    hazard.commit()
    before_contact = dict(contact.cooldowns)
    before_hazard = dict(hazard.cooldowns)

    snapshot = level.save_state()
    contact.record(99, "player")
    contact.commit()
    hazard.cooldowns.clear()

    level.load_state(snapshot)

    assert contact.cooldowns == before_contact
    assert hazard.cooldowns == before_hazard


def test_aliased_rewind_restores_logical_tick_and_discards_the_future(scripted_level):
    level = scripted_level
    for tick in range(3):
        level.tick = tick
        level.rollback.record(level)
    assert level.rollback._find(1) is level.rollback._find(0)
    assert level.rollback.rollback_to(level, 1)
    assert level.tick == level.rollback.latest_tick == 1
    assert not level.rollback.can_rollback_to(2)
    assert level.rollback.rollback_to(level, 0)
    assert level.tick == 0


def test_replaying_discarded_state_does_not_alias_its_parent(scripted_level):
    level = scripted_level
    level.rollback.record(level)
    for _ in range(2):
        level.deaths = 1
        level.tick = 1
        level.rollback.record(level)
        if _ == 0:
            assert level.rollback.rollback_to(level, 0)
    assert level.rollback.rollback_to(level, 1)
    assert (level.tick, level.deaths) == (1, 1)


def test_restored_reserve_has_same_identity_and_releases_dead_roles(scripted_level):
    level = scripted_level
    queue = level.spawn_system.reserve_enemies
    queue.extend([("goblin", (300.0, 300.0)), ("slime", (500.0, 300.0))])
    state = level.save_state()
    level._release_reserve()
    original = level.groups.fighters[-1]
    level.load_state(state)
    assert [name for name, _ in queue] == ["goblin", "slime"]
    level._release_reserve()
    guard = level.groups.fighters[-1]
    assert guard.id == original.id and guard is not original
    assert len(queue) == 1
    level.role_coordinator.claim("flank", guard.id)
    guard.die()
    level.update(1 / 60)
    assert level.rollback.rollback_to(level, 0)
    assert level.role_coordinator.holder("flank") is None


def test_replay_preserves_free_and_flying_projectile_generations(scripted_level):
    level = scripted_level
    shots = level.projectile_system

    def spawn():
        return shots.spawn(FIREBOLT_CONFIG, (200.0, 200.0), (1.0, 0.0), "player")

    live = spawn()
    free = spawn()
    shots._release(free)
    state = level.save_state()
    expected = [shots.handle_for(spawn()) for _ in range(2)]
    shots._release(live)
    level.load_state(state)
    assert shots.handle_for(live) == (live.id, 0)
    replayed = [spawn(), spawn()]
    assert live not in replayed
    assert [shots.handle_for(s) for s in replayed] == expected
    assert len({s.id for s in [live, *replayed]}) == 3


def test_first_replayed_tick_keeps_the_rewind_point(scripted_level):
    level = scripted_level
    for _ in range(2):
        level.update(1 / 60)
    before = _extract_entity_state(level.player)
    level.update(1 / 60)
    after = _extract_entity_state(level.player)
    assert before != after
    for _ in range(2):
        assert level.rollback.rollback_to(level, 1)
        assert level.tick == 1
        assert _extract_entity_state(level.player) == before
        saved = level.save_state()
        level.load_state(saved)
        level.update(1 / 60)
        assert _extract_entity_state(level.player) == after
        assert level.rollback.latest_tick == 2
        assert level.tick == 3


def test_restoring_alternate_reinforcements_keeps_a_single_row_per_fighter(scripted_level):
    level = scripted_level
    level.spawn_system.reserve_enemies.append(("goblin", (330.0, 100.0)))
    start = level.save_state()
    level._release_reserve()
    original = level.groups.fighters[-1]
    first = level.save_state()
    level.load_state(start)
    level._release_reserve()
    other = level.groups.fighters[-1]
    second = level.save_state()
    assert original is not other and original.id == other.id
    for state, guard in ((first, original), (second, other)):
        level.load_state(state)
        assert level.groups.fighters == [level.player, guard]
        assert list(level.movement_table.iter_entities()) == level.groups.fighters
        for table in (
            level.movement_table,
            level.vitals_table,
            level.geometry_table,
            level.combat_table,
        ):
            assert len(table) == 2
        assert len(level.groups.entity_sprites) == len(level.groups.combat_sprites) == 2
        assert guard.presentation in level.groups.all_sprites
        assert guard.vitals._table is level.vitals_table
        assert guard.geometry_slot is not None
        assert guard.combat_slot is not None
        level.update(1 / 60)
        assert guard.velocity.y > 0


def test_recycled_shots_recover_geometry_and_contact_order(scripted_level):
    level = scripted_level
    shots = level.projectile_system
    original = shots.spawn(FIREBOLT_CONFIG, (320.5, 96.0), (12.0, 0.0), "player")
    second = shots.spawn(FIREBOLT_CONFIG, (340.0, 96.0), (15.0, 0.0), "player")
    original.targets_hit.add("already_hit")
    saved = level.save_state()
    shots._release(original)
    recycled = shots.spawn(STONE_CONFIG, (200.0, 40.0), (-10.0, 20.0), "player")
    assert recycled is original
    assert recycled.hitbox.size != FIREBOLT_CONFIG.size
    level.load_state(saved)
    for _ in range(2):
        assert original.hitbox.size == FIREBOLT_CONFIG.size
        assert original.rect.size == original.image.get_size() == (12, 12)
        assert original.contact_shape.size == FIREBOLT_CONFIG.size
        assert original.targets_hit == {"already_hit"}
        assert list(level.groups.projectile_sprites) == [original, second]
        assert [p for p in level.groups.all_sprites if p in level.groups.projectile_sprites] == [
            original,
            second,
        ]
        assert shots.handle_for(original) == (original.id, 0)
        level.update(1 / 60)


def test_standalone_fighter_with_the_same_id_cannot_replace_the_player(scripted_level):
    level = scripted_level
    guard = create_enemy(
        "goblin",
        (300.0, 100.0),
        (level.groups.all_sprites,),
        level.groups.collision_sprites,
        player_reference=level.player,
        id_factory=IdFactory(),
    )
    level.groups.add_fighter(guard)
    assert guard.id == level.player.id
    saved = level.save_state()
    guard.kill()
    level.player.health = 1
    level.load_state(saved)
    assert level.groups.fighters == [level.player, guard]
    assert saved.entities[level.player.id].entity is level.player
    assert level.player.health == level.player.max_health
    assert len(level.movement_table) == 2
