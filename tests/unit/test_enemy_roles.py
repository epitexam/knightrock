"""Archetypes: preferred range, per-role attack caps, ambush, flee and support."""

from types import SimpleNamespace
from unittest.mock import Mock

import pygame
import pytest

from src.shared.render_hints import RenderHints
from src.simulation.perception.awareness import Phase
from src.simulation.perception.model import PerceptionState
from src.simulation.settings import Turn
from src.simulation.states.enemy_states import (
    EnemyAmbushState,
    EnemyChaseState,
    EnemyFleeState,
    EnemyState,
)
from tests.unit.helpers import navigation_body


def _player(x: float) -> SimpleNamespace:
    """The fields a fighter really exposes, not just the one a test happens to read."""
    return SimpleNamespace(
        render_hints=RenderHints(),
        hitbox=pygame.FRect(x, 150.0, 40.0, 48.0),
        facing_right=True,
        combat=SimpleNamespace(
            is_attacking=False,
            state=SimpleNamespace(
                sub_state=None, attack_name=None, phase_index=0, current_phase_def=None
            ),
        ),
        faction="player",
        is_dead=False,
        health=10.0,
        max_health=10.0,
    )


def _stub(
    *,
    player_x: float = 300.0,
    enemy_x: float = 100.0,
    role: str = "rusher",
    preferred_range: tuple[float, float] | None = None,
    retreat_health: float = 0.0,
    health: float = 10.0,
    max_health: float = 10.0,
    behavior_flags: frozenset[str] = frozenset(),
    phase: Phase = Phase.ALERT,
    visible: bool = True,
) -> SimpleNamespace:
    return SimpleNamespace(
        **navigation_body(198.0),
        hitbox=pygame.FRect(enemy_x, 150.0, 40.0, 48.0),
        player=_player(player_x),
        perception=PerceptionState(visible=visible, phase=phase),
        role=role,
        preferred_range=preferred_range,
        aggression=1.0,
        boss_config=None,
        boss_start_attack=Mock(),
        boss_start_recover=Mock(),
        boss_phase=0,
        recent_moves=(),
        chains=(),
        boss_action_timer=0.0,
        boss_speed_mult=1.0,
        engagement_side=1.0,
        thought="",
        render_hints=RenderHints(),
        tactical_x=float("inf"),
        zone_alert_mult=1.0,
        platform_graph=None,
        hazard_sprites=(),
        jump_range=Mock(return_value=200.0),
        jump_apex=Mock(return_value=100.0),
        find_landing_ahead=Mock(return_value=None),
        leap_speed_mult=1.0,
        leap_air_time=Mock(return_value=0.5),
        jump_cooldown=1.0,
        support_boost_timer=0.0,
        support_speed_mult=1.0,
        chase_speed=120.0,
        vision_range=300.0,
        speed=120.0,
        patrol_speed=60.0,
        patrol_direction=1,
        retreat_health=retreat_health,
        health=health,
        max_health=max_health,
        behavior_flags=behavior_flags,
        roster=(),
        faction="enemy",
        facing_right=True,
        move_axis=0.0,
        can_jump=False,
        jump_height=0.0,
        on_surface={"floor": True, "left": False, "right": False},
        velocity=pygame.math.Vector2(),
        is_at_ledge=Mock(return_value=False),
        low_obstacle_ahead=Mock(return_value=False),
        apply_horizontal_movement=Mock(),
        face_player=Mock(),
        face_towards=Mock(),
        is_player_in_range=Mock(return_value=False),
        plan_move=Mock(return_value="claw_swipe"),
        move_range=Mock(return_value=60.0),
        attack_slot_free=Mock(return_value=True),
        turn_enabled=False,
        turn_delay_s=Turn.DELAY_S,
        turn_min_speed_px_s=Turn.MIN_SPEED_PX_S,
        state_machine=SimpleNamespace(change_state=Mock(), current_state_name=EnemyState.IDLE),
    )


def _chase(entity: SimpleNamespace) -> EnemyChaseState:
    state = EnemyChaseState(entity)
    state.enter()
    return state


def test_a_kiter_backs_off_inside_its_band_while_still_watching() -> None:
    entity = _stub(player_x=130.0, role="artillery", preferred_range=(100.0, 200.0))
    _chase(entity).update(1 / 60)
    assert entity.move_axis == -1.0
    assert entity.facing_right is True


def test_a_rusher_ignores_the_band_and_closes_in() -> None:
    entity = _stub(player_x=130.0, role="rusher", preferred_range=(100.0, 200.0))
    _chase(entity).update(1 / 60)
    assert entity.move_axis == 1.0


def test_a_hurt_fleer_leaves_the_chase() -> None:
    entity = _stub(retreat_health=0.5, health=2.0, behavior_flags=frozenset({"flee"}))
    assert _chase(entity).update(1 / 60) == EnemyState.FLEE


def test_flee_runs_away_then_gives_up_at_the_timer() -> None:
    entity = _stub()
    state = EnemyFleeState(entity)
    state.enter()
    state.update(1 / 60)
    assert entity.move_axis == -1.0
    assert entity.facing_right is False
    assert state.update(10.0) == EnemyState.IDLE


def test_flee_stops_at_a_ledge_instead_of_running_off() -> None:
    entity = _stub()
    entity.is_at_ledge.return_value = True
    state = EnemyFleeState(entity)
    state.enter()
    state.update(1 / 60)
    assert entity.move_axis == 0.0


def test_ambush_commits_when_the_player_comes_close() -> None:
    entity = _stub(player_x=160.0, behavior_flags=frozenset({"ambush"}))
    state = EnemyAmbushState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.CHASE


def test_ambush_strikes_a_player_who_turns_away_from_a_distance() -> None:
    entity = _stub(player_x=300.0, behavior_flags=frozenset({"ambush"}))
    entity.player.facing_right = True  # player on the right, looking right: away
    state = EnemyAmbushState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.CHASE


def test_ambush_waits_while_a_watched_player_stands_far() -> None:
    entity = _stub(
        player_x=300.0,
        behavior_flags=frozenset({"ambush"}),
        phase=Phase.UNAWARE,
        visible=False,
    )
    entity.player.facing_right = False  # looking back at the enemy
    state = EnemyAmbushState(entity)
    state.enter()
    assert state.update(1 / 60) is None


def test_ambush_ignores_a_far_player_and_expires_to_patrol() -> None:
    entity = _stub(
        player_x=900.0,
        behavior_flags=frozenset({"ambush"}),
        phase=Phase.UNAWARE,
        visible=False,
    )
    state = EnemyAmbushState(entity)
    state.enter()
    assert state.update(1 / 60) is None
    assert state.update(10.0) == EnemyState.PATROL


def test_ambush_reacts_to_a_suspicion_before_the_player_is_close() -> None:
    entity = _stub(
        player_x=900.0,
        behavior_flags=frozenset({"ambush"}),
        phase=Phase.SUSPICIOUS,
        visible=False,
    )
    state = EnemyAmbushState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.SUSPICIOUS


def test_a_support_type_heals_a_nearby_ally() -> None:
    ally = SimpleNamespace(
        hitbox=pygame.FRect(120.0, 150.0, 40.0, 48.0),
        faction="enemy",
        is_dead=False,
        health=5.0,
        max_health=10.0,
        support_boost_timer=0.0,
        receive_support=lambda heal, boost_s: (
            setattr(ally, "health", min(ally.max_health, ally.health + heal)),
            setattr(ally, "support_boost_timer", max(ally.support_boost_timer, boost_s)),
        ),
    )
    entity = _stub(role="support", behavior_flags=frozenset({"support"}))
    entity.roster = (ally, _player(0.0))
    state = _chase(entity)
    state.update(1 / 60)
    state.support_timer = 0.0
    state.update(1 / 60)
    assert ally.health == 10.0
    assert ally.support_boost_timer > 0.0


def test_striking_does_not_pop_a_mark() -> None:
    """The mark reads what the guard believes, not that it happens to swing."""
    from src.shared.render_hints import RenderHints
    from src.simulation.states.enemy_states import EnemyAttackState

    entity = _stub()
    entity.attack_name = "claw_swipe"
    entity.combat = SimpleNamespace(start_attack=Mock(return_value=True))
    entity.render_hints = RenderHints()
    entity.remember_move = Mock()

    EnemyAttackState(entity).enter()

    assert entity.render_hints.perception_mark == ""
    assert entity.render_hints.perception_mark_timer == 0.0


def _real_enemy(enemy_type: str = "goblin") -> object:
    from src.simulation.data.provider import shipped_gameplay_data
    from src.simulation.entities.enemies.factory import create_enemy

    data = shipped_gameplay_data()
    return create_enemy(
        enemy_type,
        config=data.enemies[enemy_type],
        pos=(100.0, 100.0),
        groups=pygame.sprite.Group(),
        collision_sprites=pygame.sprite.Group(),
        player_reference=None,
    )


def test_an_unnoticed_blow_from_behind_is_a_takedown() -> None:
    enemy = _real_enemy()
    enemy.facing_right = True
    enemy.receive_damage(1.0, source_center_x=0.0)  # struck from the left, facing right
    assert enemy.is_dead is True


def test_a_blow_from_the_front_or_while_alerted_is_not_a_takedown() -> None:
    front = _real_enemy()
    front.facing_right = True
    front.receive_damage(1.0, source_center_x=500.0)  # in front
    assert front.is_dead is False

    alerted = _real_enemy()
    alerted.facing_right = True
    alerted.perception.phase = Phase.ALERT
    alerted.receive_damage(1.0, source_center_x=0.0)
    assert alerted.is_dead is False


def test_an_armored_type_refuses_the_takedown() -> None:
    warden = _real_enemy("warden")
    warden.facing_right = True
    warden.receive_damage(1.0, source_center_x=0.0)
    assert warden.is_dead is False


def test_a_waiting_attacker_steps_back_instead_of_standing_still() -> None:
    entity = _stub(player_x=130.0)
    entity.is_player_in_range.return_value = True
    entity.attack_slot_free.return_value = False
    state = _chase(entity)
    state.update(1 / 60)
    assert entity.move_axis == -1.0  # away from a player on the right


def test_a_chase_waits_at_an_uncrossable_ledge_before_turning() -> None:
    entity = _stub(player_x=500.0)
    entity.is_at_ledge.return_value = True
    entity.can_jump = False
    state = _chase(entity)

    assert state.update(1 / 60) is None
    assert entity.move_axis == 0.0  # holds the edge instead of walking into it
    outcome = None
    for _ in range(120):
        outcome = state.update(1 / 60)
        if outcome == EnemyState.LEDGE:
            break
    assert outcome == EnemyState.LEDGE  # the wait expires into the old turn


def test_a_distant_drop_point_does_not_authorize_walking_into_a_void() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=500.0)
    entity.is_at_ledge.return_value = True
    entity.can_jump = False
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.DROP, 700.0, 200.0),)
    )
    state = _chase(entity)

    assert state.update(1 / 60) == EnemyState.LEDGE
    assert entity.move_axis == 0.0


def test_a_drop_onto_a_hazard_is_refused() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=500.0)
    entity.is_at_ledge.return_value = True
    entity.can_jump = False
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.DROP, 700.0, 200.0),)
    )
    entity.hazard_sprites = (SimpleNamespace(rect=pygame.FRect(690.0, 200.0, 20.0, 20.0)),)
    state = _chase(entity)

    assert state.update(1 / 60) == EnemyState.LEDGE
    assert entity.move_axis == 0.0


def test_a_waiting_attacker_does_not_step_off_a_ledge() -> None:
    entity = _stub(player_x=130.0)
    entity.is_player_in_range.return_value = True
    entity.attack_slot_free.return_value = False
    entity.is_at_ledge.return_value = True
    state = _chase(entity)

    state.update(1 / 60)

    assert entity.move_axis == 0.0


def test_a_jump_route_walks_to_the_takeoff_first() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=900.0)
    entity.is_at_ledge.return_value = False
    entity.player.hitbox.bottom = 280.0
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.JUMP, 400.0, 280.0),)
    )
    state = _chase(entity)

    state.update(1 / 60)

    assert entity.move_axis == 1.0  # toward the takeoff point
    entity.apply_horizontal_movement.assert_called()


def test_a_jump_route_leaps_once_aligned() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=900.0)
    entity.is_at_ledge.return_value = True
    entity.can_jump = True
    entity.jump_height = 500.0
    entity.on_surface = {"floor": True, "left": False, "right": False}
    entity.velocity = pygame.math.Vector2()
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.JUMP, entity.hitbox.centerx, 200.0),)
    )
    state = _chase(entity)

    state.update(1 / 60)

    assert entity.velocity.y == -500.0


def test_a_jump_route_does_not_leap_twice() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=900.0)
    entity.is_at_ledge.return_value = True
    entity.can_jump = True
    entity.jump_height = 500.0
    entity.on_surface = {"floor": True, "left": False, "right": False}
    entity.velocity = pygame.math.Vector2()
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.JUMP, entity.hitbox.centerx, 200.0),)
    )
    state = _chase(entity)

    state.update(1 / 60)
    assert entity.velocity.y == -500.0
    entity.velocity.y = 0.0
    state.update(1 / 60)
    assert entity.velocity.y == 0.0  # the cooldown holds


def test_a_jump_onto_a_hazard_is_refused() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=900.0)
    entity.is_at_ledge.return_value = True
    entity.can_jump = True
    entity.jump_height = 500.0
    entity.on_surface = {"floor": True, "left": False, "right": False}
    entity.velocity = pygame.math.Vector2()
    entity.hazard_sprites = (SimpleNamespace(rect=pygame.FRect(100.0, 150.0, 20.0, 60.0)),)
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.JUMP, entity.hitbox.centerx, 200.0),)
    )
    state = _chase(entity)

    state.update(1 / 60)

    assert entity.velocity.y == 0.0  # no leap into the spikes


def test_the_route_is_cached_between_ticks() -> None:
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(player_x=900.0)
    entity.is_at_ledge.return_value = True
    route = Mock(return_value=(RouteStep(Step.WALK, 400.0, 200.0),))
    entity.platform_graph = SimpleNamespace(route=route)
    state = _chase(entity)

    state.update(1 / 60)
    state.update(1 / 60)

    assert route.call_count == 1  # one query, then the cache answers


def test_respect_backs_off_and_throws_nothing() -> None:
    entity = _stub(player_x=130.0)
    entity.thought = "respect"
    state = _chase(entity)
    state.update(1 / 60)
    assert entity.move_axis == -1.0  # away from a player on the right
    entity.state_machine.change_state.assert_not_called()


def test_a_type_weight_scales_its_input() -> None:
    enemy = _real_enemy()
    enemy.think_weights = {"player_attacking": 0.5}
    enemy.player = _player(enemy.hitbox.centerx + 30.0)
    enemy.player.combat.is_attacking = True
    assert enemy._think_inputs()["player_attacking"] == pytest.approx(0.5)


def test_a_thought_waits_for_its_reaction_time_then_commits() -> None:
    enemy = _real_enemy()
    enemy.player = _player(enemy.hitbox.centerx + 30.0)
    enemy.perception.visible = True

    enemy._think(0.01)  # noqa: SLF001
    assert enemy.thought == ""
    assert enemy.think_pending != ""

    enemy._think(0.25)  # noqa: SLF001 - the reaction elapses
    assert enemy.thought == "engage"
    assert enemy.think_commit > 0.0


def test_a_thought_holds_while_it_is_committed() -> None:
    enemy = _real_enemy()
    enemy.thought = "hold"
    enemy.think_commit = 0.4
    enemy.think_timer = 0.0
    enemy._think(0.1)  # noqa: SLF001
    assert enemy.thought == "hold"
    assert enemy.think_pending == ""  # no challenger is even considered


def test_the_thought_survives_a_snapshot_round_trip() -> None:
    enemy = _real_enemy()
    enemy.thought = "flank"
    enemy.think_pending = "engage"
    enemy.think_reaction = 0.1
    snapshot = enemy.save_state()
    enemy.thought = ""
    enemy.think_pending = ""
    enemy.think_reaction = 0.0
    enemy.load_state(snapshot)
    assert (enemy.thought, enemy.think_pending) == ("flank", "engage")
    assert enemy.think_reaction == 0.1


def test_stimuli_with_a_source_survive_a_snapshot() -> None:
    from src.simulation.perception.model import Stimulus
    from src.simulation.perception.signal import Modality

    enemy = _real_enemy()
    enemy.perception.stimuli = (Stimulus("footstep", 10.0, 20.0, 0, 0.5, 0.0, Modality.HEARING, 7),)
    snapshot = enemy.save_state()
    enemy.perception.stimuli = ()
    enemy.load_state(snapshot)
    restored = enemy.perception.stimuli[0]
    assert restored.source_id == 7
    assert restored.modality is Modality.HEARING


def test_a_suspicious_enemy_keeps_its_guard() -> None:
    enemy = _real_enemy()
    enemy.state_machine.change_state(EnemyState.SUSPICIOUS, force=True)
    enemy.guard = None
    enemy.guard_timer = 0.0
    enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is not None


def test_the_gaze_lifts_toward_a_stimulus_above_and_returns_level() -> None:
    from src.simulation.perception.model import Stimulus

    enemy = _real_enemy()
    enemy.perception = PerceptionState(
        stimuli=(Stimulus("noise", enemy.hitbox.centerx + 10.0, enemy.hitbox.top - 100.0),)
    )
    enemy._update_gaze(0.5)  # noqa: SLF001
    assert enemy.gaze_pitch > 0.0  # up is positive

    enemy.perception = PerceptionState()
    enemy._update_gaze(5.0)  # noqa: SLF001
    assert enemy.gaze_pitch == pytest.approx(0.0)


def test_the_gaze_is_clamped_to_its_limit() -> None:
    import math

    from src.simulation.perception.model import Stimulus
    from src.simulation.settings import Perception as PerceptionSettings

    enemy = _real_enemy()
    enemy.perception = PerceptionState(
        stimuli=(Stimulus("noise", enemy.hitbox.centerx + 1.0, enemy.hitbox.top - 5000.0),)
    )
    enemy._update_gaze(5.0)  # noqa: SLF001
    assert enemy.gaze_pitch == pytest.approx(math.radians(PerceptionSettings.GAZE_MAX_PITCH_DEG))


def test_the_gaze_survives_a_snapshot_round_trip() -> None:
    enemy = _real_enemy()
    enemy.gaze_pitch = 0.25
    snapshot = enemy.save_state()
    enemy.gaze_pitch = 0.0
    enemy.load_state(snapshot)
    assert enemy.gaze_pitch == 0.25


def test_move_diagnostics_reports_range_reach_target_and_lunge() -> None:
    enemy = _real_enemy()
    enemy.player = _player(enemy.hitbox.centerx + 90.0)
    name = enemy.moves[0].name
    authored, reach, target_half, lunge = enemy.move_diagnostics(name)
    assert authored == enemy.move_range(name)
    assert reach > 0.0
    assert target_half == pytest.approx(enemy.player.hitbox.width / 2.0)
    assert lunge >= 0.0


def test_the_interrupting_move_is_chosen_against_a_slow_swing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.simulation.entities.enemies.enemy as enemy_module
    from src.simulation.combat import matchup
    from src.simulation.combat.attack_data import PLAYER_ATTACKS

    enemy = _real_enemy()
    slow = max(PLAYER_ATTACKS.values(), key=lambda attack: attack.phases[0].startup_frames)
    player = _player(enemy.hitbox.centerx + 20.0)
    player.combat.is_attacking = True
    player.combat.state.current_attack_def = slow
    enemy.player = player

    # Give the player's swing a deliberately long wind-up: the point is the
    # wiring (read the live definition, compare, pick), not today's numbers.
    real = matchup.timing_of
    monkeypatch.setattr(
        enemy_module,
        "timing_of",
        lambda attack: matchup.MoveTiming(10.0, 1.0, 50.0) if attack is slow else real(attack),
    )

    chosen = enemy.interrupting_move(20.0)
    assert chosen in {move.name for move in enemy.moves}
    assert enemy.interrupting_move(1000.0) is None  # out of reach


def test_the_interrupt_bonus_wins_the_choice() -> None:
    from src.simulation.entities.enemies.schema import EnemyMove

    enemy = _real_enemy()
    enemy.interrupting_move = Mock(return_value="b")
    pick = enemy._plan_scored_move([EnemyMove("a", 60.0), EnemyMove("b", 60.0)])  # noqa: SLF001
    assert pick == "b"
    assert enemy.render_hints.interrupt_move == "b"


def test_tracking_has_a_deadband() -> None:
    enemy = _real_enemy()
    # ``_player(x)`` puts the player's *centre* at x + its half width.
    enemy.player = _player(enemy.hitbox.centerx - 20.0 + 4.0)
    assert enemy.attack_track_target_x() is None  # too close to matter
    enemy.player = _player(enemy.hitbox.centerx - 20.0 + 200.0)
    assert enemy.attack_track_target_x() == enemy.player.hitbox.centerx
    enemy.player = None
    assert enemy.attack_track_target_x() is None


def test_move_report_has_a_line_per_move() -> None:
    enemy = _real_enemy()
    report = enemy.move_report()
    assert len(report) == len(enemy.moves)
    assert any(line.startswith(enemy.moves[0].name) for line in report)
    assert all("reachable=" in line for line in report)


def test_a_high_guard_stops_everything_but_low() -> None:
    from src.simulation.combat.frame_data import Height

    for height in (Height.MID, Height.HIGH, Height.OVERHEAD):
        enemy = _real_enemy()
        enemy.guard = Height.HIGH
        enemy.guard_timer = 60.0
        enemy.facing_right = True
        assert enemy.guards_against(height, False, enemy.hitbox.centerx + 10.0) is True

    low = _real_enemy()
    low.guard = Height.HIGH
    low.facing_right = True
    assert low.guards_against(Height.LOW, False, low.hitbox.centerx + 10.0) is False
    assert low.hit_streak == 1  # the miss is remembered for the brace


def test_a_low_guard_stops_only_a_low_blow() -> None:
    from src.simulation.combat.frame_data import Height

    enemy = _real_enemy()
    enemy.guard = Height.LOW
    enemy.facing_right = True
    assert enemy.guards_against(Height.LOW, False, enemy.hitbox.centerx + 10.0) is True

    other = _real_enemy()
    other.guard = Height.LOW
    other.facing_right = True
    assert other.guards_against(Height.OVERHEAD, False, other.hitbox.centerx + 10.0) is False
    assert other.hit_streak == 1


def test_a_repeated_height_is_read_more_reliably(monkeypatch: pytest.MonkeyPatch) -> None:
    import random

    from src.simulation.combat.frame_data import Height
    from src.simulation.settings import GuardReaction

    monkeypatch.setattr(GuardReaction, "MISTAKE_CHANCE", 1.0)
    enemy = _real_enemy()
    enemy.rng = random.Random(3)
    enemy.last_heights = ("low", "low", "low", "low")
    enemy.player = _threatening_player(enemy.hitbox.centerx + 40.0, Height.LOW)
    for _ in range(30):
        enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is Height.LOW  # repetition cancels the mistake


def test_a_mixed_player_is_harder_to_read(monkeypatch: pytest.MonkeyPatch) -> None:
    import random

    from src.simulation.combat.frame_data import Height
    from src.simulation.settings import GuardReaction

    monkeypatch.setattr(GuardReaction, "MISTAKE_CHANCE", 1.0)
    enemy = _real_enemy()
    enemy.rng = random.Random(3)
    enemy.last_heights = ("high", "high", "high")
    enemy.player = _threatening_player(enemy.hitbox.centerx + 40.0, Height.LOW)
    for _ in range(30):
        enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is Height.HIGH  # an unfamiliar height is misread


def test_the_dominant_height_is_anticipated(monkeypatch: pytest.MonkeyPatch) -> None:
    import random

    from src.simulation.combat.frame_data import Height
    from src.simulation.settings import GuardReaction

    monkeypatch.setattr(GuardReaction, "MISTAKE_CHANCE", 1.0)
    enemy = _real_enemy()
    enemy.rng = random.Random(3)
    enemy.last_heights = ("high", "high", "high")
    enemy.player = _threatening_player(enemy.hitbox.centerx + 40.0, Height.HIGH)
    for _ in range(30):
        enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is Height.HIGH  # the dominant height, read correctly


def test_the_combat_memory_survives_a_snapshot_round_trip() -> None:
    enemy = _real_enemy()
    enemy.last_heights = ("high", "low", "high")
    enemy.blocked_moves = ("claw_swipe",)
    snapshot = enemy.save_state()
    enemy.last_heights = ()
    enemy.blocked_moves = ()
    enemy.load_state(snapshot)
    assert enemy.last_heights == ("high", "low", "high")
    assert enemy.blocked_moves == ("claw_swipe",)


def test_a_blocked_move_loses_priority() -> None:
    enemy = _real_enemy()
    enemy.player = _player(enemy.hitbox.centerx + 500.0)  # nothing in reach
    enemy.blocked_moves = (enemy.moves[0].name,)
    assert enemy.plan_move() != enemy.moves[0].name


def test_pressure_rises_on_a_landed_blow_and_falls_on_a_block() -> None:
    from src.simulation.combat.combatant_protocol import DamageResult

    enemy = _real_enemy()
    enemy.pressure = 0.5
    enemy.on_hit_confirmed(SimpleNamespace(), False, DamageResult())
    assert enemy.pressure > 0.5
    enemy.on_deflected(0.0)
    enemy.on_deflected(0.0)
    assert enemy.pressure < 0.5


def _threatening_player(x: float, height: object, *, phase_index: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        hitbox=pygame.FRect(x, 150.0, 40.0, 48.0),
        facing_right=True,
        faction="player",
        is_dead=False,
        health=10.0,
        max_health=10.0,
        combat=SimpleNamespace(
            is_attacking=True,
            state=SimpleNamespace(
                attack_name="slash_high",
                phase_index=phase_index,
                sub_state=SimpleNamespace(value="startup"),
                current_phase_def=SimpleNamespace(hit=SimpleNamespace(height=height)),
            ),
        ),
    )


def test_the_guard_reads_an_incoming_low_and_raises_low(monkeypatch) -> None:
    from src.simulation.combat.frame_data import Height
    from src.simulation.settings import GuardReaction

    monkeypatch.setattr(GuardReaction, "MISTAKE_CHANCE", 0.0)

    enemy = _real_enemy()
    enemy.guard = Height.HIGH
    enemy.player = _threatening_player(enemy.hitbox.centerx + 40.0, Height.LOW)
    for _ in range(30):  # past the reaction delay
        enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is Height.LOW


def test_the_guard_reads_an_incoming_high_and_raises_high(monkeypatch) -> None:
    from src.simulation.combat.frame_data import Height
    from src.simulation.settings import GuardReaction

    monkeypatch.setattr(GuardReaction, "MISTAKE_CHANCE", 0.0)

    enemy = _real_enemy()
    enemy.guard = Height.LOW
    enemy.player = _threatening_player(enemy.hitbox.centerx + 40.0, Height.HIGH)
    for _ in range(30):
        enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is Height.HIGH


def test_a_mistaken_read_is_possible(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.simulation.combat.frame_data import Height
    from src.simulation.settings import GuardReaction

    monkeypatch.setattr(GuardReaction, "MISTAKE_CHANCE", 1.0)
    enemy = _real_enemy()
    enemy.guard = Height.HIGH
    enemy.player = _threatening_player(enemy.hitbox.centerx + 40.0, Height.LOW)
    for _ in range(30):
        enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard is Height.HIGH  # read the low, got it wrong


def test_an_attack_out_of_read_range_is_not_read() -> None:
    from src.simulation.combat.frame_data import Height

    enemy = _real_enemy()
    enemy.player = _threatening_player(enemy.hitbox.centerx + 500.0, Height.LOW)
    enemy._tick_guard(1 / 60)  # noqa: SLF001
    assert enemy.guard_read == ""


def test_a_connecting_attack_chains_into_another() -> None:
    from src.simulation.combat.attack_state import AttackStateMachine
    from src.simulation.entities.enemies.schema import EnemyMove
    from src.simulation.states.enemy_states import EnemyAttackState

    class _Chainable(AttackStateMachine):
        def __init__(self) -> None:
            super().__init__({})
            self.attack_name = "claw_swipe"

        def can_cancel_into(self, attack_name: object) -> bool:
            return True

    entity = _stub()
    entity.combat = SimpleNamespace(
        is_attacking=True, state=_Chainable(), start_attack=Mock(return_value=True)
    )
    entity.moves = (EnemyMove("claw_swipe", 60.0), EnemyMove("claw_reach", 80.0))
    entity.plan_chain = Mock(return_value="claw_reach")
    entity.remember_move = Mock()
    attack = EnemyAttackState(entity)
    attack.chain_left = 2

    attack.update(1 / 60)

    entity.combat.start_attack.assert_called_once()
    assert attack.chain_left == 1
    entity.remember_move.assert_called_once_with("claw_reach")


def test_a_low_incoming_attack_makes_it_hop() -> None:
    from src.simulation.ai.thinker import DEFAULT_DECISIONS, choose

    inputs = {"visible": 1.0, "incoming_low": 1.0, "in_reach": 1.0}
    assert choose(inputs, DEFAULT_DECISIONS, "", 0.0) == "hop"


def test_hop_leaves_the_ground() -> None:
    entity = _stub(player_x=130.0)
    entity.thought = "hop"
    entity.can_jump = True
    entity.jump_height = 500.0
    entity.on_surface = {"floor": True, "left": False, "right": False}
    entity.velocity = pygame.math.Vector2()
    state = _chase(entity)
    state.update(1 / 60)
    assert entity.velocity.y == -500.0


def test_an_authored_chain_wins_over_the_generic_choice() -> None:
    from src.simulation.combat.attack_state import AttackStateMachine
    from src.simulation.entities.enemies.schema import EnemyMove
    from src.simulation.states.enemy_states import EnemyAttackState

    class _Chainable(AttackStateMachine):
        def __init__(self) -> None:
            super().__init__({})
            self.attack_name = "claw_swipe"

        def can_cancel_into(self, attack_name: object) -> bool:
            return True

    entity = _stub()
    entity.combat = SimpleNamespace(
        is_attacking=True, state=_Chainable(), start_attack=Mock(return_value=True)
    )
    entity.moves = (EnemyMove("claw_swipe", 60.0), EnemyMove("claw_reach", 80.0))
    entity.chains = (("claw_swipe", "claw_reach"),)
    entity.plan_chain = Mock()
    entity.remember_move = Mock()
    attack = EnemyAttackState(entity)
    attack.chain_left = 2

    attack.update(1 / 60)

    entity.combat.start_attack.assert_called_once()
    entity.plan_chain.assert_not_called()  # the authored string decided
    entity.remember_move.assert_called_once_with("claw_reach")


def test_an_authored_chain_is_followed_link_by_link() -> None:
    from src.simulation.combat.attack_state import AttackStateMachine
    from src.simulation.entities.enemies.schema import EnemyMove
    from src.simulation.states.enemy_states import EnemyAttackState

    class _Chainable(AttackStateMachine):
        def __init__(self) -> None:
            super().__init__({})
            self.attack_name = "a"

        def can_cancel_into(self, attack_name: object) -> bool:
            return True

    entity = _stub()
    entity.combat = SimpleNamespace(
        is_attacking=True, state=_Chainable(), start_attack=Mock(return_value=True)
    )
    entity.moves = (EnemyMove("a", 60.0),)
    entity.chains = (("a", "b", "c"),)
    entity.remember_move = Mock()
    attack = EnemyAttackState(entity)
    attack.chain_left = 3

    attack.update(1 / 60)
    entity.combat.state.attack_name = "b"
    attack.update(1 / 60)

    thrown = [call.args[0] for call in entity.combat.start_attack.call_args_list]
    assert [str(name) for name in thrown] == ["b", "c"]


def test_a_chain_prefers_a_move_that_interrupts() -> None:
    from src.simulation.entities.enemies.schema import EnemyMove

    enemy = _real_enemy()
    enemy.interrupting_move = Mock(return_value="b")
    pick = enemy.plan_chain([EnemyMove("a", 60.0), EnemyMove("b", 60.0)])
    assert pick == "b"


def test_an_enemy_claims_the_flank_role_exclusively() -> None:
    from src.simulation.ai.roles import RoleCoordinator

    first, second = _real_enemy(), _real_enemy()
    coordinator = RoleCoordinator()
    first.role_coordinator = coordinator
    second.role_coordinator = coordinator

    assert first._claim_role("flank") is True  # noqa: SLF001
    assert second._claim_role("flank") is False  # noqa: SLF001
    first._release_role("flank")  # noqa: SLF001
    assert second._claim_role("flank") is True  # noqa: SLF001


def test_regroup_walks_toward_the_nearest_ally() -> None:
    entity = _stub(player_x=130.0)
    entity.thought = "regroup"
    entity.nearest_ally = Mock(
        return_value=SimpleNamespace(hitbox=pygame.FRect(400.0, 150.0, 40.0, 48.0))
    )
    state = _chase(entity)

    state.update(1 / 60)

    assert entity.move_axis == 1.0


def test_the_nearest_ally_is_the_closest_living_enemy() -> None:
    enemy = _real_enemy()
    close = _real_enemy()
    far = _real_enemy()
    close.hitbox.centerx = enemy.hitbox.centerx + 40.0
    far.hitbox.centerx = enemy.hitbox.centerx + 400.0
    enemy.roster = (enemy, far, close)
    assert enemy.nearest_ally() is close


def test_a_second_tank_may_not_attack_while_the_first_does() -> None:
    from src.simulation.data.provider import shipped_gameplay_data
    from src.simulation.entities.enemies.factory import create_enemy

    data = shipped_gameplay_data()
    config = data.enemies["shell"]
    player = _player(100.0)
    tanks = [
        create_enemy(
            "shell",
            config=config,
            pos=(float(100 + index * 40), 100.0),
            groups=pygame.sprite.Group(),
            collision_sprites=pygame.sprite.Group(),
            player_reference=player,
        )
        for index in range(2)
    ]
    for tank in tanks:
        tank.player = player
        tank.role = "tank"
        tank.roster = tanks
    tanks[0].state_machine = SimpleNamespace(current_state_name=EnemyState.ATTACK)
    assert tanks[1].attack_slot_free() is False
    tanks[0].state_machine = SimpleNamespace(current_state_name=EnemyState.CHASE)
    assert tanks[1].attack_slot_free() is True
