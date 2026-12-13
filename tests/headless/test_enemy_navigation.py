import random

import pygame
import pytest

from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.perception.awareness import Phase
from src.simulation.physics.platform_graph import PlatformGraph
from src.simulation.settings import Perception
from src.simulation.sprites import Sprite
from src.simulation.states.enemy_states import EnemyState
from tests.headless.arena import DT, FLOOR_Y, arena, foe


def _traveller(
    state: EnemyState,
    *,
    name: str = "goblin",
    start: float = 120.0,
    target: float = 350.0,
    gap: float | None = None,
    drop: int = 0,
    wall: int = 0,
    hazard: tuple[int, int, int, int] | None = None,
    ceiling: bool = False,
) -> Enemy:
    level, _, player = arena()
    floors = level.groups.collision_sprites
    floor = next(iter(floors))

    def solid(x: float, y: float, width: int, height: int) -> None:
        tile = Sprite((x, y), surf=pygame.Surface((width, height)), groups=(floors,))
        level.spatial_hash.add(tile)

    if gap is not None:
        floor.rect.width = 200
        level.spatial_hash.update(floor)
        solid(200 + gap, FLOOR_Y + drop, 700, 64)
    if wall:
        solid(200, FLOOR_Y - wall, 32, wall)
    if ceiling:
        solid(100, FLOOR_Y - 95, 200, 16)
    if hazard is not None:
        x, y, w, h = hazard
        Sprite((x, y), surf=pygame.Surface((w, h)), groups=(level.groups.hazard_sprites,))
    level.platform_graph = PlatformGraph.build(floors)
    enemy = foe(level, name, start)
    enemy.belief_map = None
    enemy.alert_board = None
    enemy.hitbox.midbottom = (start, FLOOR_Y)
    enemy.on_surface["floor"] = True
    enemy.velocity.update(0, 0)
    enemy.facing_right = True
    enemy.patrol_direction = 1
    enemy.rng = random.Random(67)
    player.hitbox.midbottom = (40 if state == EnemyState.FLEE else target, FLOOR_Y + drop)
    enemy.perception.visible = state == EnemyState.CHASE
    if enemy.perception.visible:
        enemy.perception.phase = Phase.ALERT
    enemy.perception.has_last_known = True
    enemy.perception.last_known_x = target
    enemy.perception.last_known_y = player.hitbox.centery
    enemy.state_machine.change_state(state, force=True)
    return enemy


def _run(enemy: Enemy, ticks: int) -> list[tuple[float, float, str | None]]:
    path = []
    for _ in range(ticks):
        enemy.update(DT)
        path.append((*enemy.hitbox.midbottom, enemy.state_machine.current_state_name))
    return path


@pytest.mark.parametrize(
    "state", [EnemyState.SEARCH, EnemyState.PATROL, EnemyState.FLEE, EnemyState.CHASE]
)
@pytest.mark.parametrize("name", ["goblin", "tooth"])
def test_a_jumper_can_clear_the_same_wall_in_each_state(state: EnemyState, name: str) -> None:
    enemy = _traveller(state, wall=40, name=name, start=160)
    path = _run(enemy, 120)
    assert min(y for _, y, _ in path) < FLOOR_Y - 40
    assert any(x > 240 and y == FLOOR_Y for x, y, _ in path)


@pytest.mark.parametrize("name", ["slime", "shell", "warden", "seer"])
def test_ground_bound_profiles_never_plan_a_jump(name: str) -> None:
    enemy = _traveller(EnemyState.SEARCH, name=name, gap=40)
    assert enemy.jump_range() == enemy.jump_apex() == 0.0
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in _run(enemy, 240))


def test_search_can_cross_a_gap_and_replay_from_mid_flight() -> None:
    enemy = _traveller(EnemyState.SEARCH, gap=40)
    for _ in range(120):
        enemy.update(DT)
        if enemy.hitbox.bottom < FLOOR_Y - 20:
            break
    assert enemy.hitbox.bottom < FLOOR_Y - 20
    saved = enemy.save_state()
    path = _run(enemy, 160)
    assert any(x > 320 and y == FLOOR_Y for x, y, _ in path)
    enemy.load_state(saved)
    assert _run(enemy, 160) == path


@pytest.mark.parametrize("hazard", [(240, 380, 160, 28), (210, 220, 100, 105)])
def test_a_chaser_refuses_a_hazard_in_flight_or_at_touchdown(
    hazard: tuple[int, int, int, int],
) -> None:
    enemy = _traveller(EnemyState.CHASE, gap=40, hazard=hazard)
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in _run(enemy, 240))


def test_a_low_ceiling_rules_out_the_gap_jump() -> None:
    enemy = _traveller(EnemyState.CHASE, gap=40, ceiling=True)
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in _run(enemy, 240))


def test_a_platform_beyond_the_death_border_is_not_a_landing() -> None:
    enemy = _traveller(EnemyState.CHASE, gap=40, drop=180)
    enemy.death_border_bottom = FLOOR_Y + 60
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in _run(enemy, 240))


def test_an_unreachable_visible_target_cannot_trap_the_guard_at_a_ledge() -> None:
    enemy = _traveller(EnemyState.CHASE, gap=240, target=500)
    path = _run(enemy, 240)
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in path)
    assert 0 < sum(state == EnemyState.LEDGE for _, _, state in path) < 30
    assert enemy.player is not None
    enemy.player.hitbox.centerx = 40
    assert _run(enemy, 45)[-1][0] < 150


def test_a_searcher_sweeps_past_the_second_point_without_exceeding_the_radius() -> None:
    enemy = _traveller(EnemyState.SEARCH, start=900, target=900)
    path = _run(enemy, 710)
    assert all(state == EnemyState.SEARCH for _, _, state in path)
    assert 300 < max(abs(x - 900) for x, _, _ in path) <= Perception.SEARCH_RADIUS_PX
    assert _run(enemy, 15)[-1][2] == EnemyState.PATROL


def test_suspicion_measures_actual_travel_and_brakes_at_the_budget() -> None:
    enemy = _traveller(EnemyState.SUSPICIOUS)
    path = _run(enemy, 180)
    assert max(x for x, _, _ in path) - 120 == pytest.approx(
        Perception.SUSPICION_APPROACH_PX, abs=1.0
    )
    assert enemy.velocity.x == 0.0


def test_full_level_keeps_sweeping_after_memory_expires_without_tracking_the_player() -> None:
    level, _, player = arena()
    player.hitbox.midbottom = (3800, FLOOR_Y)
    floors = level.groups.collision_sprites
    wall = Sprite((1020, 360), surf=pygame.Surface((32, 40)), groups=(floors,))
    level.spatial_hash.add(wall)
    level.platform_graph = PlatformGraph.build(floors)
    enemy = foe(level, "goblin", 910)
    enemy.hitbox.midbottom = (900, FLOOR_Y)
    enemy.on_surface["floor"] = True
    enemy.perception.has_last_known = True
    enemy.perception.last_known_x = 1170
    enemy.perception.last_known_y = 370
    enemy.perception.since_seen = 0.0
    enemy.state_machine.change_state(EnemyState.SEARCH, force=True)
    for _ in range(300):
        level.update(DT)
    assert not enemy.perception.has_last_known
    assert not enemy.perception.visible
    assert enemy.hitbox.centerx > 1170
    player.hitbox.midbottom = (30, FLOOR_Y)
    for _ in range(360):
        level.update(DT)
    assert enemy.state_machine.current_state_name == EnemyState.SEARCH
    assert 1600 < enemy.hitbox.centerx <= 1170 + Perception.SEARCH_RADIUS_PX


def test_suspicion_can_clear_a_wall_within_the_investigation_budget() -> None:
    enemy = _traveller(EnemyState.SUSPICIOUS, start=180, wall=40)
    path = _run(enemy, 150)
    assert min(y for _, y, _ in path) < FLOOR_Y - 40
    assert 205 < max(x for x, _, _ in path) <= 180 + Perception.SUSPICION_APPROACH_PX


def test_a_searcher_never_checks_the_floor_above_from_below() -> None:
    level, _, _ = arena()
    floors = level.groups.collision_sprites
    upper = Sprite((800, 320), surf=pygame.Surface((200, 16)), groups=(floors,))
    upper.one_way = True
    level.spatial_hash.add(upper)
    level.platform_graph = PlatformGraph.build(floors)
    enemy = foe(level, "goblin", 900)
    enemy.hitbox.midbottom = (900, FLOOR_Y)
    enemy.on_surface["floor"] = True
    enemy.perception.has_last_known = True
    enemy.perception.last_known_x = 900
    enemy.perception.last_known_y = 300
    enemy.hide_zones = (pygame.FRect(880, 280, 40, 40),)
    enemy.state_machine.change_state(EnemyState.SEARCH, force=True)
    assert enemy.belief_map is not None
    enemy.update(DT)
    assert not enemy.belief_map.searched
    path = _run(enemy, 90)
    assert any(y == 320 and abs(x - 900) < 10 for x, y, _ in path)
    assert enemy.belief_map.searched


def test_a_cooldown_never_becomes_a_step_into_the_void() -> None:
    enemy = _traveller(EnemyState.SEARCH, start=183, gap=40)
    enemy.navigation.cooldown = 0.5
    enemy.velocity.x = 100.0
    path = _run(enemy, 25)
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in path)
    assert _run(enemy, 100)[-1][0] > 240


def test_a_ground_bound_guard_can_take_a_safe_drop() -> None:
    enemy = _traveller(EnemyState.SEARCH, name="shell", gap=0, drop=100)
    path = _run(enemy, 300)
    assert min(y for _, y, _ in path) >= FLOOR_Y
    assert any(x > 240 and y == FLOOR_Y + 100 for x, y, _ in path)


def test_separate_guards_claim_different_clues_without_erasing_them() -> None:
    level, _, _ = arena()
    level.platform_graph = PlatformGraph.build(level.groups.collision_sprites)
    guards = [foe(level, "goblin", x) for x in (900, 920)]
    belief = level.perception_system.belief_map
    belief.seed(1100, 370, 0.9)
    belief.seed(1300, 370, 0.8)
    for guard in guards:
        guard.hitbox.bottom = FLOOR_Y
        guard.on_surface["floor"] = True
        guard.roster = tuple(guards)
        guard.perception.has_last_known = True
        guard.perception.last_known_x = 1150
        guard.perception.last_known_y = 370
        guard.state_machine.change_state(EnemyState.SEARCH, force=True)
    goals = {guard.state_machine.current_state.search_target_x for guard in guards}
    assert None not in goals and len(goals) == 2
    assert not belief.searched


def test_a_searcher_crosses_a_chain_of_islands_in_both_directions() -> None:
    level, _, _ = arena()
    floors = level.groups.collision_sprites
    floor = next(iter(floors))
    floor.rect.width = 200
    level.spatial_hash.update(floor)
    for x, width in ((240, 110), (390, 350)):
        tile = Sprite((x, FLOOR_Y), surf=pygame.Surface((width, 60)), groups=(floors,))
        level.spatial_hash.add(tile)
    level.platform_graph = PlatformGraph.build(floors)
    for start, target in ((120, 500), (500, 120)):
        enemy = foe(level, "goblin", start)
        enemy.hitbox.midbottom = (start, FLOOR_Y)
        enemy.on_surface["floor"] = True
        enemy.perception.has_last_known = True
        enemy.perception.last_known_x = target
        enemy.perception.last_known_y = 375
        enemy.state_machine.change_state(EnemyState.SEARCH, force=True)
        path = _run(enemy, 360)
        assert all(y <= FLOOR_Y for _, y, _ in path)
        assert any(240 < x < 350 and y == FLOOR_Y for x, y, _ in path)
        assert any(abs(x - target) < 10 and y == FLOOR_Y for x, y, _ in path)
        enemy.kill()


def test_a_searcher_leaves_the_unreachable_edge_to_check_its_own_side() -> None:
    enemy = _traveller(EnemyState.SEARCH, gap=240, target=500)
    path = _run(enemy, 240)
    assert max(x for x, _, _ in path) < 200
    assert min(x for x, _, _ in path[100:]) < 100
    assert all(state == EnemyState.SEARCH for _, _, state in path)


def test_an_enemy_never_commits_to_a_drop_onto_spikes() -> None:
    enemy = _traveller(EnemyState.SEARCH, name="shell", gap=0, drop=100, hazard=(200, 475, 150, 25))
    path = _run(enemy, 300)
    assert all(x < 200 and y == FLOOR_Y for x, y, _ in path)


@pytest.mark.parametrize("name", ["goblin", "shell"])
def test_a_ground_hazard_requires_a_safe_crossing(name: str) -> None:
    enemy = _traveller(EnemyState.SEARCH, name=name, hazard=(200, 380, 40, 20))
    path = _run(enemy, 240)
    assert all(
        y <= 380 or x + enemy.hitbox.width / 2 <= 200 or x - enemy.hitbox.width / 2 >= 240
        for x, y, _ in path
    )
    assert any(x > 240 for x, _, _ in path) == enemy.can_jump


@pytest.mark.parametrize("height", [6, 10, 120])
@pytest.mark.parametrize("direction", [-1, 1])
def test_a_guard_crosses_steps_and_blocks_in_either_direction(height: int, direction: int) -> None:
    start = 216.0 - direction * 105
    target = 216.0 + direction * 120
    enemy = _traveller(EnemyState.SEARCH, start=start, target=target, wall=height)
    path = _run(enemy, 325)
    assert any(direction * (x - target) >= -10 and y == FLOOR_Y for x, y, _ in path)
    peak = FLOOR_Y - min(y for _, y, _ in path)
    if height == 6:
        assert peak == 6
    else:
        assert peak > height


@pytest.mark.parametrize("name", ["shell", "goblin"])
def test_a_drop_route_cannot_bypass_hazards_on_the_approach(name: str) -> None:
    enemy = _traveller(
        EnemyState.SEARCH,
        name=name,
        start=50,
        target=500,
        gap=0,
        drop=100,
        hazard=(120, 380, 15, 20),
    )
    path = _run(enemy, 180)
    half = enemy.hitbox.width / 2
    assert all(y <= 380 or x + half <= 120 or x - half >= 135 for x, y, _ in path)
    assert any(x > 240 and y == 500 for x, y, _ in path) == enemy.can_jump
