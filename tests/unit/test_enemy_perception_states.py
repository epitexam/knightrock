"""Suspicion and search: what an enemy does with what it perceived."""

from types import SimpleNamespace
from unittest.mock import Mock

import pygame
import pytest

from src.shared.render_hints import RenderHints
from src.simulation.perception.awareness import Phase
from src.simulation.perception.model import PerceptionState, Stimulus
from src.simulation.settings import Turn
from src.simulation.states.chase_navigation import Navigator
from src.simulation.states.enemy_states import (
    EnemyChaseState,
    EnemyHurtState,
    EnemyIdleState,
    EnemyPatrolState,
    EnemySearchState,
    EnemyState,
    EnemySuspiciousState,
)


def _stub(
    *,
    phase: Phase = Phase.UNAWARE,
    visible: bool = False,
    last_known_x: float = 0.0,
    suspicion: float = 1.0,
    search: float = 1.0,
) -> SimpleNamespace:
    return SimpleNamespace(
        navigation=Navigator(),
        on_surface={"floor": True},
        velocity=pygame.Vector2(),
        can_jump=False,
        render_hints=RenderHints(),
        id="enemy",
        hitbox=pygame.FRect(100.0, 150.0, 40.0, 48.0),
        perception=PerceptionState(
            visible=visible,
            phase=phase,
            has_last_known=last_known_x != 0.0,
            last_known_x=last_known_x,
        ),
        facing_right=True,
        move_axis=0.0,
        speed=60.0,
        patrol_speed=60.0,
        chase_speed=120.0,
        patrol_direction=1,
        patrol_interval=2.0,
        idle_duration=0.5,
        suspicion_duration=suspicion,
        search_duration=search,
        belief_map=None,
        alert_board=None,
        roster=(),
        role="rusher",
        preferred_range=None,
        aggression=1.0,
        boss_config=None,
        boss_start_attack=Mock(),
        boss_start_recover=Mock(),
        boss_phase=0,
        recent_moves=(),
        boss_action_timer=0.0,
        boss_speed_mult=1.0,
        engagement_side=1.0,
        thought="",
        tactical_x=float("inf"),
        zone_alert_mult=1.0,
        platform_graph=None,
        hide_zones=(),
        exit_points=(),
        jump_range=Mock(return_value=200.0),
        jump_apex=Mock(return_value=100.0),
        hazard_sprites=(),
        support_speed_mult=1.0,
        retreat_health=0.0,
        behavior_flags=frozenset(),
        health=10.0,
        max_health=10.0,
        last_hit_from_x=0.0,
        announce=Mock(),
        dismissed_timer=0.0,
        face_towards=Mock(),
        face_player=Mock(),
        plan_move=Mock(return_value="claw_swipe"),
        apply_horizontal_movement=Mock(),
        is_at_ledge=Mock(return_value=False),
        low_obstacle_ahead=Mock(return_value=False),
        turn_enabled=False,
        turn_delay_s=Turn.DELAY_S,
        turn_min_speed_px_s=Turn.MIN_SPEED_PX_S,
        state_machine=SimpleNamespace(change_state=Mock()),
    )


def test_patrol_turns_suspicious_on_a_glimpse() -> None:
    entity = _stub(phase=Phase.SUSPICIOUS)
    state = EnemyPatrolState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.SUSPICIOUS


def test_patrol_chases_on_full_certainty() -> None:
    entity = _stub(phase=Phase.ALERT, visible=True)
    state = EnemyPatrolState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.CHASE


def test_suspicious_turns_toward_the_heard_position() -> None:
    entity = _stub(phase=Phase.SUSPICIOUS)
    entity.perception.stimuli = (Stimulus("noise", 300.0, 0.0),)
    state = EnemySuspiciousState(entity)
    state.enter()
    state.update(1 / 60)
    entity.face_towards.assert_called_once_with(300.0)


def test_suspicious_steps_toward_the_source_then_scans() -> None:
    entity = _stub(last_known_x=400.0, suspicion=5.0)
    state = EnemySuspiciousState(entity)
    state.enter()
    state.update(1 / 60)
    assert entity.move_axis == 1.0
    assert entity.apply_horizontal_movement.called

    state.approached_px = 1e9  # budget spent
    state.update(1 / 60)
    assert entity.move_axis == 0.0


def test_a_moving_source_renews_the_suspicion() -> None:
    entity = _stub(last_known_x=400.0, suspicion=1.0)
    state = EnemySuspiciousState(entity)
    state.enter()
    state.timer = 0.5
    entity.perception.last_known_x = 500.0
    state.update(1 / 60)
    assert state.timer > 0.5


def test_leaving_for_patrol_sets_a_dismissal_cooldown() -> None:
    entity = _stub(phase=Phase.UNAWARE)
    state = EnemySuspiciousState(entity)
    state.enter()
    state.exit(EnemyState.PATROL)
    assert entity.dismissed_timer > 0.0


def test_a_dismissed_doubt_does_not_reopen_the_patrol_right_away() -> None:
    entity = _stub(phase=Phase.SUSPICIOUS)
    entity.dismissed_timer = 1.0
    state = EnemyPatrolState(entity)
    state.enter()
    assert state.update(1 / 60) is None


def test_suspicious_chases_once_certainty_is_full() -> None:
    entity = _stub(phase=Phase.ALERT, visible=True)
    state = EnemySuspiciousState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.CHASE


def test_suspicious_returns_to_patrol_when_nothing_was_confirmed() -> None:
    entity = _stub(phase=Phase.UNAWARE)
    state = EnemySuspiciousState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.PATROL


def test_suspicious_searches_the_remembered_position_after_its_hold() -> None:
    entity = _stub(phase=Phase.SUSPICIOUS, last_known_x=250.0, suspicion=0.01)
    state = EnemySuspiciousState(entity)
    state.enter()
    assert state.update(0.1) == EnemyState.SEARCH


def test_search_walks_toward_the_last_known_position() -> None:
    entity = _stub(last_known_x=300.0, search=5.0)
    state = EnemySearchState(entity)
    state.enter()
    state.update(1 / 60)
    assert entity.move_axis == 1.0
    assert entity.facing_right is True
    entity.apply_horizontal_movement.assert_called_once()


def test_search_sweeps_the_next_point_once_it_reaches_the_first() -> None:
    entity = _stub(last_known_x=100.0, search=5.0)
    entity.hitbox.centerx = 100.0  # already on the remembered spot
    state = EnemySearchState(entity)
    state.enter()
    assert state.point_index == 0
    state.update(1 / 60)
    assert state.point_index == 1


def _searcher(name: str = "searcher") -> SimpleNamespace:
    return SimpleNamespace(
        id=name,
        state_machine=SimpleNamespace(current_state_name=EnemyState.SEARCH),
    )


def test_a_third_searcher_stays_on_patrol_and_the_second_takes_the_next_point() -> None:
    first = _stub(last_known_x=100.0)
    first.roster = (_searcher(),)
    second = EnemySearchState(first)
    second.enter()
    assert second.stalled is False
    assert second.point_index == 0

    third = _stub(last_known_x=100.0)
    third.roster = (_searcher(), _searcher())
    capped = EnemySearchState(third)
    capped.enter()
    assert capped.stalled is True
    assert capped.update(1 / 60) == EnemyState.PATROL


def test_idle_investigates_a_stimulus_without_a_memory() -> None:
    entity = _stub()
    entity.perception.stimuli = (Stimulus("corpse", 200.0, 0.0),)
    state = EnemyIdleState(entity)
    state.enter()
    state.timer = 0.0
    assert state.update(1 / 60) == EnemyState.SEARCH


def test_search_picks_the_likeliest_reachable_belief_cell() -> None:
    from src.simulation.perception.belief_map import BeliefMap
    from src.simulation.physics.platform_graph import RouteStep, Step

    entity = _stub(last_known_x=304.0, search=5.0)
    belief = BeliefMap(cell_size=32.0)
    belief.seed(100.0, 0.0, 0.5)
    belief.seed(300.0, 0.0, 0.9)
    entity.belief_map = belief
    entity.platform_graph = SimpleNamespace(
        route=lambda *args, **kwargs: (RouteStep(Step.WALK, 304.0, 198.0),)
    )
    state = EnemySearchState(entity)
    state.enter()

    assert state.search_target_x == pytest.approx(304.0)
    assert (9, 0) not in belief.searched
    entity.hitbox.centerx = 304.0
    state.update(1 / 60)
    assert (9, 0) in belief.searched


def test_search_refuses_an_unreachable_belief_and_falls_back_to_the_sweep() -> None:
    from src.simulation.perception.belief_map import BeliefMap

    entity = _stub(last_known_x=100.0, search=5.0)
    belief = BeliefMap(cell_size=32.0)
    belief.seed(300.0, 0.0, 0.9)
    entity.belief_map = belief
    entity.platform_graph = SimpleNamespace(route=lambda *args, **kwargs: None)
    state = EnemySearchState(entity)
    state.enter()

    assert state.search_target_x is None
    assert state._target_x() == pytest.approx(100.0)  # noqa: SLF001


def test_search_checks_a_hiding_spot_when_the_belief_is_empty() -> None:
    entity = _stub(last_known_x=100.0, search=5.0)
    entity.hide_zones = (pygame.FRect(180.0, 0.0, 40.0, 50.0),)
    state = EnemySearchState(entity)
    state.enter()

    assert state.search_target_x == pytest.approx(200.0)


def test_search_walks_to_a_stimulus_when_nothing_was_seen() -> None:
    entity = _stub(search=5.0)
    entity.perception.stimuli = (Stimulus("corpse", 300.0, 0.0),)
    state = EnemySearchState(entity)
    state.enter()
    state.update(1 / 60)
    assert entity.move_axis == 1.0


def test_search_heads_the_way_the_target_went() -> None:
    entity = _stub(last_known_x=100.0, search=5.0)
    entity.hitbox.centerx = 100.0
    entity.perception.last_known_dir = -1.0
    state = EnemySearchState(entity)
    state.enter()
    state.update(1 / 60)  # reaches the remembered spot, advances to the next point
    state.update(1 / 60)
    assert entity.move_axis == -1.0


def test_a_blow_puts_the_enemy_on_alert_at_the_attackers_position() -> None:
    entity = _stub()
    entity.last_hit_from_x = 260.0  # the attacker was on the right
    state = EnemyHurtState(entity)
    state.enter()
    assert entity.perception.phase is Phase.ALERT
    assert entity.perception.awareness == 1.0
    assert entity.perception.last_known_x == 260.0
    assert entity.perception.last_known_dir == 1.0


def test_a_blow_without_a_source_falls_back_to_the_push_direction() -> None:
    entity = _stub()
    entity.velocity = pygame.math.Vector2(200.0, 0.0)  # pushed right: blow came from the left
    state = EnemyHurtState(entity)
    state.enter()
    assert entity.perception.last_known_x < entity.hitbox.centerx
    assert entity.perception.last_known_dir == -1.0


def test_two_searchers_hold_different_points_of_the_sweep() -> None:
    first = _stub(last_known_x=100.0, search=5.0)
    second = _stub(last_known_x=100.0, search=5.0)
    first.id = "a"
    second.id = "b"
    first.state_machine.current_state_name = EnemyState.SEARCH
    second.state_machine.current_state_name = EnemyState.SEARCH
    first.roster = (first, second)
    second.roster = (first, second)

    first_state = EnemySearchState(first)
    second_state = EnemySearchState(second)
    first_state.enter()
    second_state.enter()

    assert first_state._slot() == 0  # noqa: SLF001
    assert second_state._slot() == 1  # noqa: SLF001
    assert first_state._target_x() != second_state._target_x()  # noqa: SLF001


def test_search_gives_up_without_a_memory_or_after_its_timer() -> None:
    entity = _stub(last_known_x=300.0, search=0.01)
    state = EnemySearchState(entity)
    state.enter()
    assert state.update(0.1) == EnemyState.PATROL
    empty = _stub()
    empty_state = EnemySearchState(empty)
    empty_state.enter()
    assert empty_state.update(1 / 60) == EnemyState.PATROL


def test_search_reacquires_the_target_and_refuses_to_walk_off_a_ledge() -> None:
    entity = _stub(last_known_x=300.0, phase=Phase.ALERT, visible=True)
    assert EnemySearchState(entity).update(1 / 60) == EnemyState.CHASE
    walker = _stub(last_known_x=300.0, search=5.0)
    walker.is_at_ledge.return_value = True
    state = EnemySearchState(walker)
    state.enter()
    state.update(1 / 60)
    assert walker.move_axis == 0.0
    walker.is_at_ledge.return_value = False
    state.update(1 / 60)
    assert walker.move_axis == -1.0


def test_chase_gives_way_to_a_search_when_sight_is_lost() -> None:
    entity = _stub()
    entity.player = SimpleNamespace(hitbox=pygame.FRect(400.0, 150.0, 40.0, 48.0))
    entity.combat = SimpleNamespace(is_attacking=False)
    entity.is_player_in_range = Mock(return_value=False)
    entity.move_range = Mock(return_value=60.0)
    entity.plan_move = Mock(return_value="claw_swipe")
    entity.attack_slot_free = Mock(return_value=True)
    entity.face_player = Mock()
    entity.can_jump = False
    entity.jump_height = 0.0
    entity.on_surface = {"floor": True, "left": False, "right": False}
    entity.velocity = pygame.math.Vector2()
    state = EnemyChaseState(entity)
    state.enter()
    assert state.update(1 / 60) == EnemyState.SEARCH


def test_the_last_searcher_watches_an_exit() -> None:
    entity = _stub(search=5.0)
    mate = _stub(search=5.0)
    entity.id = "b"  # the last ranked searcher is the watcher
    mate.id = "a"
    entity.state_machine.current_state_name = EnemyState.SEARCH
    mate.state_machine.current_state_name = EnemyState.SEARCH
    entity.roster = (entity, mate)
    mate.roster = (entity, mate)
    entity.exit_points = ((500.0, 0.0),)
    state = EnemySearchState(entity)
    state.enter()
    assert state.search_target_x == 500.0
    assert state.stalled is False

    alone = _stub(search=5.0)
    alone.state_machine.current_state_name = EnemyState.SEARCH
    alone.roster = (alone,)
    alone.exit_points = ((500.0, 0.0),)
    solo = EnemySearchState(alone)
    solo.enter()
    assert solo.search_target_x != 500.0  # a lone searcher sweeps instead


def test_the_search_follows_the_alert_phase() -> None:
    from src.simulation.perception.alerts import AlertBoard, AlertPhase

    entity = _stub(search=10.0)
    board = AlertBoard()
    board.phase = AlertPhase.EVASION
    entity.alert_board = board
    hunted = EnemySearchState(entity)
    hunted.enter()
    assert hunted.timer == 15.0

    board.phase = AlertPhase.CAUTION
    cautious = EnemySearchState(entity)
    cautious.enter()
    assert cautious.timer == 5.0

    entity.alert_board = None
    plain = EnemySearchState(entity)
    plain.enter()
    assert plain.timer == 10.0


def test_an_exit_beyond_the_search_radius_is_not_watched() -> None:
    entity = _stub(last_known_x=100.0, search=5.0)
    mate = _stub(search=5.0)
    entity.id = "b"
    mate.id = "a"
    entity.state_machine.current_state_name = EnemyState.SEARCH
    mate.state_machine.current_state_name = EnemyState.SEARCH
    entity.roster = (entity, mate)
    mate.roster = (entity, mate)
    entity.exit_points = ((5000.0, 0.0),)
    state = EnemySearchState(entity)
    state.enter()
    assert state.search_target_x != 5000.0


def test_the_timer_rescales_when_the_phase_changes() -> None:
    from src.simulation.perception.alerts import AlertBoard, AlertPhase

    entity = _stub(search=10.0)
    board = AlertBoard()
    board.phase = AlertPhase.ALERT
    entity.alert_board = board
    state = EnemySearchState(entity)
    state.enter()
    assert state.timer == 10.0

    board.phase = AlertPhase.CAUTION
    state.update(0.0)
    assert state.timer == pytest.approx(5.0)


def test_evasion_lifts_the_cap_even_after_enter() -> None:
    from src.simulation.perception.alerts import AlertBoard, AlertPhase

    entity = _stub(search=5.0)
    board = AlertBoard()
    board.phase = AlertPhase.EVASION
    entity.alert_board = board
    state = EnemySearchState(entity)
    entity.roster = (_searcher("a"), _searcher("b"))
    assert state._stalled_now() is False  # noqa: SLF001
    board.phase = AlertPhase.ALERT
    assert state._stalled_now() is True  # noqa: SLF001


def test_the_watcher_looks_either_side_of_its_exit() -> None:
    from src.simulation.settings import Perception as PerceptionSettings

    entity = _stub(search=5.0)
    mate = _stub(search=5.0)
    entity.id = "b"
    mate.id = "a"
    entity.state_machine.current_state_name = EnemyState.SEARCH
    mate.state_machine.current_state_name = EnemyState.SEARCH
    entity.roster = (entity, mate)
    mate.roster = (entity, mate)
    entity.exit_points = ((500.0, 0.0),)
    state = EnemySearchState(entity)
    state.enter()
    entity.hitbox.centerx = 500.0
    entity.face_towards.reset_mock()

    state.update(1 / 60)

    looked_at = entity.face_towards.call_args[0][0]
    assert abs(looked_at - 500.0) == pytest.approx(PerceptionSettings.SUSPICION_SCAN_RANGE_PX)


def test_a_suspicious_enemy_shouts_its_doubt() -> None:
    from src.shared.render_hints import RenderHints

    entity = _stub()
    entity.render_hints = RenderHints()
    state = EnemySuspiciousState(entity)
    state.enter()
    assert entity.render_hints.bark_key == "bark.suspicious"
    assert entity.render_hints.bark_timer > 0.0


def test_a_chasing_enemy_shouts() -> None:
    from src.shared.render_hints import RenderHints

    entity = _stub(phase=Phase.ALERT, visible=True)
    entity.render_hints = RenderHints()
    state = EnemyChaseState(entity)
    state.enter()
    assert entity.render_hints.bark_key == "bark.alert"


def test_the_alert_bark_wins_over_the_thought_bark() -> None:
    from src.shared.render_hints import RenderHints

    entity = _stub(phase=Phase.ALERT, visible=True)
    entity.render_hints = RenderHints()
    entity.render_hints.pop_bark("bark.flank", 1.0)

    EnemyChaseState(entity).enter()

    assert entity.render_hints.bark_key == "bark.alert"
