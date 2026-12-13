import random
from collections.abc import Mapping

import pytest

from src.simulation.ai.thinker import DEFAULT_DECISIONS, Decision
from src.simulation.combat.frame_data import move_id
from src.simulation.combat.refusal import Refusal
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.player import Player
from src.simulation.level.level import Level
from src.simulation.perception.awareness import Phase
from src.simulation.settings import AI
from src.simulation.states.chase_navigation import approach_offset
from src.simulation.states.enemy_states import EnemyChaseState, EnemyState
from tests.headless.arena import DT, arena, foe


def test_a_guard_scores_each_option_once_for_choice_and_inspection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    level, _, _ = arena()
    guard = foe(level, "goblin", 1140.0, reverse=True)
    guard.perception.phase = Phase.ALERT
    guard.perception.visible = True
    seen: list[str] = []
    original = Decision.score

    def counted(self: Decision, inputs: Mapping[str, float]) -> float:
        seen.append(self.action)
        return original(self, inputs)

    monkeypatch.setattr(Decision, "score", counted)
    guard._think(DT)
    assert seen
    assert len(set(seen)) == len(seen) <= len(DEFAULT_DECISIONS)
    assert guard.render_hints.ai_scores[0][0] == guard.think_pending


def _encounter(dx: float = 120.0, name: str = "goblin") -> tuple[Level, Enemy, Player]:
    level, _, player = arena()
    enemy = foe(level, name, 1100.0, reverse=True)
    enemy.hitbox.center = (player.hitbox.centerx + dx, player.hitbox.centery)
    enemy.on_surface["floor"] = True
    enemy.perception.visible = True
    enemy.perception.phase = Phase.ALERT
    enemy.perception.has_last_known = True
    enemy.perception.last_known_x = player.hitbox.centerx
    enemy.perception.last_known_y = player.hitbox.centery
    return level, enemy, player


@pytest.mark.parametrize("dx", [-90.0, 90.0])
def test_guard_reads_the_players_back_on_either_side(dx: float) -> None:
    _, guard, player = _encounter(dx)
    player.facing_right = dx > 0
    assert guard._think_inputs()["player_facing_away"] == 0.0
    player.facing_right = not player.facing_right
    assert guard._think_inputs()["player_facing_away"] == 1.0


def test_regroup_needs_a_living_ally_and_distance_increases_the_score() -> None:
    level, guard, _ = _encounter(220)
    guard.health = 1
    assert guard._think_inputs()["ally_far"] == 0
    guard._think(DT)
    assert guard.think_pending != "regroup"
    ally = foe(level, "goblin", 1500.0)
    ally.hitbox.centerx = guard.hitbox.centerx + 10
    near = guard._think_inputs()["ally_far"]
    ally.hitbox.centerx = guard.hitbox.centerx + 300
    assert 0 < near < guard._think_inputs()["ally_far"] < 1
    guard.think_timer = guard.think_reaction = 0.0
    guard._think(DT)
    assert guard.think_pending == "regroup"
    ally.die()
    guard._think(AI.THINK_REACTION_S)
    assert guard.thought != "regroup"


def test_lost_sight_precedes_attack_and_retains_the_search_anchor() -> None:
    _, guard, player = _encounter(25)
    chase = EnemyChaseState(guard)
    chase.enter()
    anchor = guard.perception.last_known_x
    guard.perception.visible = False
    player.hitbox.centerx = guard.hitbox.centerx + 20
    assert chase.update(DT) == EnemyState.SEARCH
    assert guard.perception.last_known_x == anchor
    assert not guard.combat.is_attacking


def test_an_alert_guard_does_not_turn_toward_a_hidden_player() -> None:
    _, guard, _ = _encounter()
    guard.facing_right = True
    guard.perception.visible = False
    guard._pre_update(DT)
    assert guard.facing_right
    guard.perception.visible = True
    guard._pre_update(DT)
    assert not guard.facing_right


def test_respect_still_prevents_an_attack_when_cornered() -> None:
    _, guard, _ = _encounter(25)
    chase = EnemyChaseState(guard)
    chase.enter()
    guard.thought = "respect"
    assert chase._at_unreachable_ledge(DT, guard.attack_range) in (None, EnemyState.LEDGE)


@pytest.mark.parametrize("action", ["respect", "hop", "punish", "hold"])
def test_a_reaction_cannot_commit_to_an_expired_opportunity(action: str) -> None:
    _, guard, _ = _encounter()
    guard.think_pending = action
    guard.think_reaction = DT
    guard._think(DT)
    assert guard.thought != action
    assert guard.think_commit == 0
    assert guard.think_pending != action


def test_an_invalid_commitment_ends_before_its_timer() -> None:
    level, guard, _ = _encounter()
    guard.thought = "hold"
    guard.think_commit = AI.THINK_COMMIT_S
    assert guard._claim_role("blocker")
    guard._think(DT)
    assert guard.thought == ""
    assert guard.think_commit == 0.0
    assert guard.think_pending == "engage"
    assert level.role_coordinator.holder("blocker") is None


def test_a_reserved_role_leaves_the_best_available_alternative() -> None:
    level, guard, player = _encounter(30)
    player.facing_right = True
    ally = foe(level, "goblin", 1620)
    guard.health = guard.max_health * 0.1
    assert level.role_coordinator.claim("blocker", ally.id)
    guard._think(DT)
    assert guard.think_pending == "regroup"
    assert guard.render_hints.ai_scores[0][0] == "regroup"
    assert "hold" not in dict(guard.render_hints.ai_scores)
    assert level.role_coordinator.holder("blocker") == ally.id


def test_lost_sight_cancels_the_reserved_role_before_commit() -> None:
    level, guard, _ = _encounter()
    assert guard._claim_role("flank")
    guard.think_pending = "flank"
    guard.think_reaction = AI.THINK_REACTION_S
    guard.perception.visible = False
    guard._think(DT)
    assert guard.think_pending == ""
    assert level.role_coordinator.holder("flank") is None
    other = foe(level, "goblin", 1300)
    assert other._claim_role("flank")


def test_a_passive_dummy_cannot_reserve_a_squad_role() -> None:
    _, dummy, _ = _encounter(20, "dummy")
    dummy._think(DT)
    assert dummy.think_pending == ""
    assert dummy.render_hints.ai_scores == ()


@pytest.mark.parametrize(
    ("name", "distance", "long_move"),
    [("slime", 108.0, "slime_spit"), ("tooth", 58.0, "bite")],
)
def test_only_move_in_reach_beats_repetition(name: str, distance: float, long_move: str) -> None:
    _, guard, player = _encounter(distance, name)
    guard.recent_moves = (long_move, long_move)
    assert guard.plan_move() == long_move
    guard.hitbox.centerx = player.hitbox.centerx + 25
    assert guard.plan_move() != long_move


def test_a_chaser_reconsiders_an_unreachable_move_after_the_player_moves() -> None:
    _, guard, player = _encounter(240, "slime")
    guard.recent_moves = ("slime_spit", "slime_spit")
    chase = EnemyChaseState(guard)
    chase.enter()
    assert chase.planned_move == "body_slam"
    guard.hitbox.centerx = player.hitbox.centerx + 108
    assert chase.update(AI.THINK_INTERVAL_S) == (EnemyState.ATTACK, {"move": "slime_spit"})


def test_close_range_plan_is_not_held_outside_its_own_range() -> None:
    _, guard, _ = _encounter(88, "slime")
    chase = EnemyChaseState(guard)
    chase.enter()
    chase.planned_move = "body_slam"
    guard.tactical_x = guard.hitbox.centerx - 70
    chase._steer(guard.move_range(chase.planned_move))
    assert guard.move_axis < 0


def test_generic_chains_require_a_visible_target_in_reach() -> None:
    _, guard, player = _encounter(300)
    assert guard.plan_chain(guard.moves) is None
    guard.hitbox.centerx = player.hitbox.centerx + 70
    assert guard.plan_chain(guard.moves) == "claw_reach"
    guard.perception.visible = False
    assert guard.plan_chain(guard.moves) is None


def test_only_reachable_move_is_chosen_using_both_axes() -> None:
    _, guard, player = _encounter(40)
    guard.hitbox.centery = player.hitbox.centery + 55
    guard.recent_moves = ("claw_reach", "claw_reach")
    assert guard.plan_move() == "claw_reach"


def test_airborne_guard_waits_for_landing_before_a_ground_move() -> None:
    _, guard, _ = _encounter(35)
    chase = EnemyChaseState(guard)
    chase.enter()
    guard.on_surface["floor"] = False
    assert chase.update(DT) is None
    assert guard.combat.attacks_started == 0
    guard.on_surface["floor"] = True
    assert chase.update(DT) == (EnemyState.ATTACK, {"move": chase.planned_move})


def test_attack_check_is_read_only_and_respects_cooldowns() -> None:
    _, guard, _ = _encounter(30)
    first = move_id("claw_swipe")
    before = guard.combat.save_state()
    assert guard.combat.attack_refusal(first) is Refusal.NONE
    assert guard.combat.save_state() == before
    assert guard.combat.start_attack(first)
    guard.combat.cancel_attack()
    assert guard.combat.attack_refusal(first) is Refusal.COOLDOWN
    assert guard.ready_move("claw_swipe") == "claw_reach"
    assert guard.combat.attacks_started == 1


def _team() -> tuple[Level, list[Enemy], Player]:
    level, _, player = arena()
    player.facing_right = True
    team = [foe(level, "goblin", x, reverse=False) for x in (840, 790, 740)]
    for i, guard in enumerate(team):
        guard.rng = random.Random(67 + i)
        guard.perception.phase = Phase.ALERT
        guard.perception.visible = True
        guard.state_machine.change_state(EnemyState.CHASE)
    for guard in team:
        guard._think(DT)
    return level, team, player


def test_squad_reserves_distinct_destinations_and_one_rear_flank() -> None:
    level, team, player = _team()
    assert len({g.tactical_x for g in team}) == len(team)
    assert level.role_coordinator.holder("flank") == team[0].id
    assert team[0].tactical_x < player.hitbox.centerx
    for guard in team:
        guard._think(AI.THINK_REACTION_S)
        offset = approach_offset(guard, player.hitbox.centerx)
        assert offset == pytest.approx(guard.tactical_x - guard.hitbox.centerx)
    assert [g.thought for g in team] == ["flank", "engage", "engage"]


def test_squad_replays_pending_decisions_and_move_clocks() -> None:
    level, team, _ = _team()
    saved = level.save_state()

    def run() -> list[tuple]:
        history = []
        for _ in range(120):
            level.update(DT)
            members = tuple(
                (
                    g.thought,
                    g.think_pending,
                    g.tactical_x,
                    g.hitbox.center,
                    g.state_machine.current_state_name,
                    g.state_machine.states[EnemyState.CHASE].plan_timer,
                    g.state_machine.states[EnemyState.CHASE].planned_move,
                    g.combat.state.attack_name,
                )
                for g in team
            )
            history.append((members, level.role_coordinator.save_state()))
        return history

    expected = run()
    level.load_state(saved)
    assert run() == expected
