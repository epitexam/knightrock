from __future__ import annotations

import math
import random

import pygame
import pytest

from src.simulation.combat.frame_data import PhaseState
from src.simulation.combat.knockback import KnockbackConfig
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.player import Player
from src.simulation.level.level import Level
from src.simulation.perception.awareness import Phase
from src.simulation.sprites import Sprite
from src.simulation.states.enemy_states import EnemyState
from tests.headless.arena import DATA, DT, FLOOR_Y, arena, foe, settle

MOVES = [
    (owner, move.name)
    for owner, config in DATA.enemies.items()
    if config.has_ai
    for move in config.moves
]


def _duel(owner: str) -> tuple[Level, Player, Enemy]:
    level, _, player = arena()
    enemy = foe(level, owner, 1800.0, reverse=True)
    player.rng = random.Random(67)
    enemy.rng = random.Random(68)
    settle(level, 20)
    enemy.boss_introduced = True
    enemy.velocity.update(0, 0)
    enemy.perception.visible = True
    enemy.perception.phase = Phase.ALERT
    enemy.perception.awareness = 1.0
    return level, player, enemy


def _strike(owner: str, move: str, offset: float) -> tuple[Level, Player, Enemy]:
    level, player, enemy = _duel(owner)
    enemy.hitbox.centerx = player.hitbox.centerx + offset
    enemy.state_machine.change_state(EnemyState.ATTACK, move=move, force=True)
    assert enemy.combat.state.attack_name == move
    return level, player, enemy


def _first_hit(level: Level, player: Player, enemy: Enemy) -> int:
    health = player.health
    for tick in range(1, 100):
        level.update(DT)
        assert enemy.combat.attacks_started == 1
        if player.health < health:
            return tick
    pytest.fail("the opening attack missed a stationary player")


@pytest.mark.parametrize(("owner", "move"), MOVES)
@pytest.mark.parametrize("side", [-1, 1])
def test_each_move_connects_at_its_advertised_limit(owner: str, move: str, side: int) -> None:
    level, player, enemy = _duel(owner)
    dy = player.hitbox.centery - enemy.hitbox.centery
    reach = enemy.move_range(move)
    dx = math.sqrt((reach - 0.1) ** 2 - dy**2)
    enemy.hitbox.centerx = player.hitbox.centerx + side * dx
    assert enemy.is_player_in_range(reach)
    enemy.state_machine.change_state(EnemyState.ATTACK, move=move, force=True)
    hit_tick = _first_hit(level, player, enemy)
    assert hit_tick >= enemy.config.attacks[move].phases[0].startup_frames


@pytest.mark.parametrize("owner", ["slime", "seer"])
@pytest.mark.parametrize("distance", [48, 65, 80, 95, 120, 145])
def test_lob_has_no_blind_spot_in_the_approach(owner: str, distance: int) -> None:
    level, player, enemy = _strike(owner, "slime_spit", distance)
    assert _first_hit(level, player, enemy) > 24


@pytest.mark.parametrize("owner", ["shell", "warden"])
def test_roll_stops_at_a_wall(owner: str) -> None:
    level, player, enemy = _strike(owner, "shell_roll", 135)
    wall = Sprite(
        (player.hitbox.centerx + 56, FLOOR_Y - 95),
        surf=pygame.Surface((12, 95)),
        groups=(level.groups.collision_sprites,),
    )
    level.spatial_hash.add(wall)
    settle(level, 58)
    assert enemy.hitbox.left == pytest.approx(wall.rect.right)
    assert player.health == player.max_health


def test_roll_brakes_at_a_drop() -> None:
    level, player, enemy = _strike("shell", "shell_roll", 140)
    start = enemy.hitbox.centerx
    floor = next(iter(level.groups.collision_sprites))
    floor.rect.left = player.hitbox.centerx + 70
    level.spatial_hash.update(floor)
    settle(level, 58)
    assert floor.rect.left < enemy.hitbox.centerx < start
    assert enemy.on_surface["floor"]


def test_roll_checks_the_new_side_if_the_player_crosses_during_startup() -> None:
    level, player, enemy = _strike("shell", "shell_roll", 140)
    start = enemy.hitbox.centerx
    player.hitbox.centerx = start + 140
    floor = next(iter(level.groups.collision_sprites))
    floor.rect.width = start + 70 - floor.rect.left
    level.spatial_hash.update(floor)
    settle(level, 54)
    assert start < enemy.hitbox.centerx < floor.rect.right
    assert enemy.on_surface["floor"]


def test_an_interrupted_advance_yields_to_knockback() -> None:
    level, player, enemy = _strike("goblin", "claw_reach", 120)
    settle(level, 23)
    assert enemy.velocity.x < 0.0
    impact = enemy.hitbox.centerx
    reaction = enemy.receive_damage(
        1, player.hitbox.centerx, KnockbackConfig(power=(800.0, -180.0))
    )
    assert reaction.heavy_knockback
    level.update(DT)
    assert not enemy.combat.is_attacking
    assert enemy.hitbox.centerx > impact


def test_restore_in_the_middle_of_a_roll_replays_contact_and_braking() -> None:
    level, player, enemy = _strike("warden", "shell_roll", -160)
    settle(level, 32)
    assert enemy.combat.state.is_active
    assert 0 < player.hitbox.centerx - enemy.hitbox.centerx < 160
    saved = level.save_state()

    def run() -> list[tuple[float, float, float, PhaseState]]:
        trace = []
        for _ in range(55):
            level.update(DT)
            trace.append(
                (
                    enemy.hitbox.centerx,
                    enemy.velocity.x,
                    player.health,
                    enemy.combat.state.sub_state,
                )
            )
        return trace

    expected = run()
    assert player.health < player.max_health
    assert enemy.velocity.x == 0
    level.load_state(saved)
    assert run() == expected


@pytest.mark.parametrize(("owner", "move"), MOVES)
def test_ground_attack_travels_only_on_active_frames(owner: str, move: str) -> None:
    level, _, enemy = _strike(owner, move, 390)
    enemy.velocity.x = 120
    origin = enemy.hitbox.centerx
    definition = enemy.config.attacks[move]
    active = 0
    for _ in range(definition.total_frames):
        level.update(DT)
        if enemy.combat.state.is_active:
            active += 1
        expected = active * enemy.chase_speed * definition.attack_move_multiplier * DT
        assert origin - enemy.hitbox.centerx == pytest.approx(expected, abs=0.005)
    assert active == sum(p.active_frames for p in definition.phases)
    assert enemy.velocity.x == 0


@pytest.mark.parametrize(
    ("owner", "phase", "near_move", "far_move"),
    [
        ("goblin", 0, "claw_swipe", "claw_reach"),
        ("slime", 0, "body_slam", "slime_spit"),
        ("tooth", 0, "snap", "bite"),
        ("shell", 0, "shell_bash", "shell_roll"),
        ("warden", 0, "shell_bash", "shell_bash"),
        ("warden", 1, "shell_bash", "shell_roll"),
        ("warden", 2, "shell_bash", "shell_roll"),
        ("seer", 0, "slime_spit", "slime_spit"),
        ("seer", 1, "body_slam", "slime_spit"),
        ("seer", 2, "body_slam", "slime_spit"),
    ],
)
def test_fresh_move_choice_by_role_and_phase(
    owner: str, phase: int, near_move: str, far_move: str
) -> None:
    _, player, enemy = _duel(owner)
    enemy.boss_phase = phase
    enemy.hitbox.centerx = player.hitbox.centerx + (enemy.hitbox.w + player.hitbox.w) / 2
    assert enemy.plan_move() == near_move
    enemy.hitbox.centerx = player.hitbox.centerx + enemy.move_range(far_move) - 2
    assert enemy.plan_move() == far_move


def test_the_training_dummy_stays_passive() -> None:
    level, player, dummy = _duel("dummy")
    dummy.hitbox.centerx = player.hitbox.centerx + 42
    settle(level, 90)
    assert not dummy.config.has_ai
    assert dummy.combat.attacks_started == 0


@pytest.mark.parametrize(("owner", "move"), MOVES)
def test_range_report_matches_the_farthest_active_pose_or_shot(owner: str, move: str) -> None:
    level, player, enemy = _strike(owner, move, -400)
    origin = enemy.hitbox.centerx
    advertised, reach, half_width, advance = enemy.move_diagnostics(move)
    farthest = 0.0
    for _ in range(90):
        level.update(DT)
        state = enemy.combat.state
        phase = state.current_phase_def
        if state.is_active and phase and not phase.launches:
            for box in enemy.combat.attack_boxes:
                farthest = max(farthest, box.right - origin)
        for shot in level.groups.projectile_sprites:
            farthest = max(farthest, shot.hitbox.right - origin)
    assert half_width == player.hitbox.w / 2
    assert reach + advance == pytest.approx(farthest, abs=0.005)
    assert advertised <= farthest + half_width
    assert enemy.move_diagnostics(move) == (advertised, reach, half_width, advance)
