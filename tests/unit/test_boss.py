"""The boss layer: phases on health, utility move choice and punish windows."""

from dataclasses import replace
from types import SimpleNamespace

import pygame
import pytest

from src.simulation.data.provider import shipped_gameplay_data
from src.simulation.entities.enemies.enemy import Enemy
from src.simulation.entities.enemies.factory import create_enemy
from src.simulation.entities.enemies.schema import BossConfig, BossPhase
from src.simulation.states.enemy_states import EnemyAttackState, EnemyIdleState, EnemyState


def _boss_config() -> BossConfig:
    return BossConfig(
        phases=(
            BossPhase(health_threshold=1.0, moves=("claw_swipe",), punish_window_s=0.5),
            BossPhase(
                health_threshold=0.5,
                moves=("claw_swipe", "claw_reach"),
                speed_mult=1.5,
                punish_window_s=1.25,
            ),
        ),
        transition_invuln_s=0.75,
    )


def _boss() -> Enemy:
    data = shipped_gameplay_data()
    config = replace(data.enemies["goblin"], boss=_boss_config())
    player = SimpleNamespace(
        hitbox=pygame.FRect(400.0, 150.0, 40.0, 48.0),
        facing_right=True,
        combat=SimpleNamespace(is_attacking=False, state=SimpleNamespace(sub_state=None)),
    )
    boss = create_enemy(
        "goblin",
        config=config,
        pos=(100.0, 100.0),
        groups=pygame.sprite.Group(),
        collision_sprites=pygame.sprite.Group(),
        player_reference=player,
    )
    boss.player = player  # type: ignore[assignment]
    return boss


def test_a_crossed_threshold_enters_its_phase_once_with_invulnerability() -> None:
    boss = _boss()
    boss.health = boss.max_health * 0.4
    boss._tick_boss(1 / 60)  # noqa: SLF001 - the phase rule under test
    assert boss.boss_phase == 1
    assert boss.vitals.invincibility_timer == 0.75
    assert boss.boss_speed_mult == 1.5

    boss.vitals.invincibility_timer = 0.0
    boss._tick_boss(1 / 60)  # noqa: SLF001
    assert boss.vitals.invincibility_timer == 0.0  # not re-announced


def test_an_ordinary_enemy_has_no_boss_phase() -> None:
    data = shipped_gameplay_data()
    enemy = create_enemy(
        "goblin",
        config=data.enemies["goblin"],
        pos=(0.0, 0.0),
        groups=pygame.sprite.Group(),
        collision_sprites=pygame.sprite.Group(),
        player_reference=None,
    )
    enemy.health = 1.0
    enemy._tick_boss(1 / 60)  # noqa: SLF001
    assert enemy.boss_phase == 0
    assert enemy.boss_speed_mult == 1.0


def test_the_move_choice_prefers_reach_and_never_repeats_three_times() -> None:
    boss = _boss()
    boss.boss_phase = 1
    boss.hitbox.centerx = 100.0
    boss.player.hitbox.centerx = 130.0  # type: ignore[union-attr]
    first = boss.plan_move()
    assert first in ("claw_swipe", "claw_reach")

    boss.remember_move(first)  # type: ignore[arg-type]
    boss.remember_move(first)  # type: ignore[arg-type]
    assert boss.plan_move() != first


def test_engaged_attackers_split_to_opposite_sides() -> None:
    first, second = _boss(), _boss()
    first.id = "a"
    second.id = "b"
    # In a level every enemy holds the same player reference; the rank split
    # is per shared target, so the test has to share it too.
    second.player = first.player
    first.roster = (first, second)
    second.roster = (first, second)
    for fighter in (first, second):
        fighter.state_machine.change_state(EnemyState.CHASE, force=True)
    assert first.engagement_side == -second.engagement_side


def test_a_lone_attacker_prefers_the_side_the_player_is_not_facing() -> None:
    boss = _boss()
    boss.roster = ()
    boss.player.facing_right = True  # type: ignore[union-attr]
    assert boss.engagement_side == -1.0
    boss.player.facing_right = False  # type: ignore[union-attr]
    assert boss.engagement_side == 1.0


def test_a_hot_fight_allows_one_more_attacker() -> None:
    from src.simulation.ai.director import CombatDirector

    fighters = [_boss(), _boss(), _boss()]
    player = fighters[0].player
    for fighter, role in zip(fighters, ("rusher", "skirmisher", "tank"), strict=False):
        fighter.player = player
        fighter.role = role
        fighter.roster = fighters
        fighter.state_machine = SimpleNamespace(current_state_name=EnemyState.ATTACK)

    director = CombatDirector()
    director.intensity = 1.0
    fighters[2].attack_director = director
    assert fighters[2].attack_slot_free() is True

    director.intensity = 0.0
    assert fighters[2].attack_slot_free() is False


def test_only_the_last_two_moves_are_remembered() -> None:
    boss = _boss()
    boss.remember_move("a")
    boss.remember_move("b")
    boss.remember_move("c")
    assert boss.recent_moves == ("b", "c")


def test_a_finished_attack_leaves_a_punish_window_the_idle_state_honours() -> None:
    boss = _boss()
    boss.boss_phase = 1
    from src.simulation.boss.state import BossAction

    attack = EnemyAttackState(boss)
    assert attack.update(1 / 60) == EnemyState.IDLE
    assert boss.boss_action == BossAction.RECOVER.value
    assert boss.boss_action_timer == 1.25

    idle = EnemyIdleState(boss)
    idle.enter()
    assert idle.timer == 1.25
    # The mind owns the timer now: the idle state holds it, it does not eat it.
    assert boss.boss_action_timer == 1.25


def test_a_reaction_holds_the_recover_opening() -> None:
    from src.simulation.boss.mind import BossMind
    from src.simulation.boss.state import BossAction, BossContext, BossMindState

    mind = BossMind(BossConfig(phases=(BossPhase(1.0),)))
    recover = BossMindState(action=BossAction.RECOVER.value, timer=0.5)
    state, _ = mind.tick(recover, BossContext(1.0, busy=True), 0.5)
    assert state.action == BossAction.ENGAGE.value
    assert state.resume == BossAction.RECOVER.value

    state, _ = mind.tick(state, BossContext(1.0, busy=False), 0.1)
    assert state.action == BossAction.RECOVER.value
    assert state.timer == pytest.approx(0.4)


def test_the_intro_and_recovery_actions_run_out_into_engagement() -> None:
    from src.simulation.boss.mind import BossMind
    from src.simulation.boss.state import BossAction, BossContext, BossMindState

    mind = BossMind(BossConfig(phases=(BossPhase(1.0),), transition_invuln_s=1.0))
    intro = BossMindState(action=BossAction.INTRO.value, timer=0.5)
    state, _ = mind.tick(intro, BossContext(1.0), 0.6)
    assert state.action == BossAction.ENGAGE.value

    recover = BossMindState(action=BossAction.RECOVER.value, timer=0.5)
    state, _ = mind.tick(recover, BossContext(1.0), 0.6)
    assert state.action == BossAction.ENGAGE.value


def test_the_intro_sets_the_action_and_an_interrupt_clears_it() -> None:
    from src.simulation.boss.state import BossAction

    boss = _boss()
    boss.boss_introduce()
    assert boss.boss_action == BossAction.INTRO.value
    assert boss.boss_action_timer == pytest.approx(0.75)

    boss.boss_start_recover()
    assert boss.boss_action == BossAction.RECOVER.value


def test_a_second_boss_type_uses_the_same_layer() -> None:
    """The layer must not branch on boss identity: another type just works."""
    from src.simulation.data.provider import shipped_gameplay_data
    from src.simulation.entities.enemies.factory import create_enemy

    config = shipped_gameplay_data().enemies["seer"]
    assert config.boss is not None
    enemy = create_enemy(
        "seer",
        config=config,
        pos=(0.0, 0.0),
        groups=pygame.sprite.Group(),
        collision_sprites=pygame.sprite.Group(),
        player_reference=None,
    )
    assert enemy.boss_mind is not None
    assert enemy.boss_mind.moves(enemy.boss_state()) == config.boss.phases[0].moves


def test_the_mind_owns_the_punish_window_and_the_moveset() -> None:
    from src.simulation.boss.mind import BossMind
    from src.simulation.boss.state import BossMindState

    config = BossConfig(
        phases=(
            BossPhase(1.0, moves=("claw_swipe",), punish_window_s=0.7, speed_mult=1.0),
            BossPhase(0.5, moves=("claw_reach",), punish_window_s=1.4, speed_mult=1.2),
        ),
        enrage_at=0.4,
        enrage_speed_mult=1.5,
    )
    mind = BossMind(config)
    first = BossMindState(0)
    assert mind.punish_window(first) == 0.7
    assert mind.moves(first) == ("claw_swipe",)
    assert mind.speed_mult(first) == 1.0

    enraged = BossMindState(1, enraged=True)
    assert mind.punish_window(enraged) == 1.4
    assert mind.moves(enraged) == ("claw_reach",)
    assert mind.speed_mult(enraged) == pytest.approx(1.2 * 1.5)


def test_introducing_the_boss_is_idempotent() -> None:
    from src.simulation.boss.mind import BossMind
    from src.simulation.boss.state import BossMindState

    mind = BossMind(BossConfig(phases=(BossPhase(1.0),), transition_invuln_s=0.75))
    state, intent = mind.introduce(BossMindState())
    assert state.introduced is True
    assert intent.invulnerable_s == 0.75
    again, second = mind.introduce(state)
    assert again == state
    assert second.invulnerable_s == 0.0


def test_the_arena_intro_is_played_once() -> None:
    boss = _boss()
    boss.boss_introduce()
    assert boss.boss_introduced is True
    assert boss.vitals.invincibility_timer == pytest.approx(0.75)

    boss.vitals.invincibility_timer = 0.0
    boss.boss_introduce()
    assert boss.vitals.invincibility_timer == 0.0


def test_a_hurt_boss_enrages_and_speeds_up() -> None:
    boss = _boss()
    boss.boss_config = BossConfig(
        phases=(BossPhase(1.0, speed_mult=1.0), BossPhase(0.5, speed_mult=1.0)),
        enrage_at=0.4,
        enrage_speed_mult=1.5,
    )
    boss.health = boss.max_health * 0.3

    boss._tick_boss(1 / 60)  # noqa: SLF001

    assert boss.boss_enraged is True
    assert boss.boss_speed_mult == pytest.approx(1.5)


def test_a_summoning_phase_calls_the_reserve_on_its_interval() -> None:
    boss = _boss()
    calls: list[int] = []
    boss.summon_reserve = lambda: calls.append(1)
    boss.boss_config = BossConfig(phases=(BossPhase(1.0, summons=True),), summon_interval_s=1.0)
    boss.summon_timer = 0.5

    boss._tick_boss(0.4)  # noqa: SLF001
    assert calls == []
    boss._tick_boss(0.2)  # noqa: SLF001
    assert calls == [1]

    boss.summon_timer = 0.5
    boss.boss_config = BossConfig(phases=(BossPhase(1.0, summons=False),))
    boss._tick_boss(1.0)  # noqa: SLF001
    assert calls == [1]


def test_enrage_and_summon_timer_survive_a_snapshot() -> None:
    boss = _boss()
    boss.boss_enraged = True
    boss.summon_timer = 0.25
    snapshot = boss.save_state()
    boss.boss_enraged = False
    boss.summon_timer = 0.0
    boss.load_state(snapshot)
    assert boss.boss_enraged is True
    assert boss.summon_timer == 0.25


def test_the_arena_holds_until_its_boss_dies() -> None:
    from src.simulation.level.systems.gameplay_loop import boss_arena_active

    boss = _boss()
    zone = pygame.FRect(0.0, 0.0, 500.0, 500.0)
    player = pygame.FRect(10.0, 10.0, 10.0, 10.0)
    assert boss_arena_active(player, (zone,), (boss,)) is True

    # Outside the zone, or with the boss down, the exit is free again.
    assert boss_arena_active(pygame.FRect(900.0, 10.0, 10.0, 10.0), (zone,), (boss,)) is False
    boss.health = 0.0
    assert boss_arena_active(player, (zone,), (boss,)) is False

    # An ordinary enemy is not a boss and holds nothing.
    ordinary = _boss()
    ordinary.boss_config = None
    assert boss_arena_active(player, (zone,), (ordinary,)) is False


def test_the_boss_state_survives_a_snapshot_round_trip() -> None:
    boss = _boss()
    boss.boss_phase = 1
    boss.boss_introduced = True
    boss.recent_moves = ("claw_swipe", "claw_reach")
    boss.boss_action = "recover"
    boss.boss_action_timer = 0.4
    snapshot = boss.save_state()

    boss.boss_phase = 0
    boss.boss_introduced = False
    boss.recent_moves = ()
    boss.boss_action = "engage"
    boss.boss_action_timer = 0.0
    boss.load_state(snapshot)

    assert boss.boss_phase == 1
    assert boss.boss_introduced is True
    assert boss.recent_moves == ("claw_swipe", "claw_reach")
    assert boss.boss_action == "recover"
    assert boss.boss_action_timer == 0.4


def test_a_busy_boss_keeps_its_recover_window() -> None:
    from src.simulation.boss.state import BossAction

    boss = _boss()
    boss.boss_start_recover()
    timer = boss.boss_action_timer
    boss.state_machine = SimpleNamespace(current_state_name=EnemyState.HURT)

    boss._tick_boss(0.5)  # noqa: SLF001

    assert boss.boss_resume == BossAction.RECOVER.value
    assert boss.boss_action_timer == timer  # not spent while reacting


def test_a_real_hurt_boss_keeps_its_recover_window() -> None:
    boss = _boss()
    boss.boss_start_recover()
    timer = boss.boss_action_timer
    boss.state_machine.change_state(EnemyState.HURT, force=True)
    assert boss.state_machine.current_state_name == EnemyState.HURT

    boss._tick_boss(0.5)  # noqa: SLF001

    assert boss.boss_resume == "recover"
    assert boss.boss_action_timer == timer
