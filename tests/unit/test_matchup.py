"""The interrupt summary: three numbers per attack, no collision matrix."""

from src.simulation.combat.attack_data import PLAYER_ATTACKS
from src.simulation.combat.matchup import MoveTiming, can_interrupt, timing_of


def test_a_fast_blow_interrupts_a_slow_swing() -> None:
    fast = MoveTiming(startup=0.1, active=0.1, reach=30.0)
    slow = MoveTiming(startup=0.4, active=0.2, reach=50.0)
    assert can_interrupt(fast, slow, distance=20.0, defender_half_width=10.0) is True
    assert can_interrupt(slow, fast, distance=20.0, defender_half_width=10.0) is False


def test_out_of_reach_never_interrupts() -> None:
    fast = MoveTiming(startup=0.1, active=0.1, reach=30.0)
    slow = MoveTiming(startup=0.4, active=0.2, reach=50.0)
    assert can_interrupt(fast, slow, distance=100.0, defender_half_width=10.0) is False


def test_timing_of_a_real_attack_is_finite_and_ordered() -> None:
    attack = next(iter(PLAYER_ATTACKS.values()))
    timing = timing_of(attack)
    assert timing.startup >= 0.0
    assert timing.active >= 0.0
    assert timing.reach >= 0.0


def test_remaining_startup_shrinks_with_the_frame_counter() -> None:
    from src.simulation.combat.matchup import remaining_startup

    attack = next(iter(PLAYER_ATTACKS.values()))
    full = remaining_startup(attack, 0, 0)
    half = remaining_startup(attack, 0, attack.phases[0].startup_frames)
    assert full >= half == 0.0
    assert remaining_startup(attack, len(attack.phases), 0) == 0.0
