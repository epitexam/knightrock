"""The combat director: intensity follows the fight, capped by both ends."""

import pytest

from src.simulation.ai.director import CombatDirector
from src.simulation.settings import AI


def test_intensity_rises_with_heat_and_crowd_then_falls() -> None:
    director = CombatDirector()
    for _ in range(100):
        director.advance(0.1, alert_level=1.0, engaged=3)
    assert director.intensity == pytest.approx(1.0, abs=0.05)
    assert director.attacker_bonus == 1

    for _ in range(100):
        director.advance(0.1, alert_level=0.0, engaged=0)
    assert director.intensity < AI.DIRECTOR_LOW
    assert director.attacker_bonus == -1


def test_a_moderate_fight_leaves_the_cap_alone() -> None:
    director = CombatDirector()
    director.intensity = 0.4
    assert director.attacker_bonus == 0


def test_a_frozen_tick_changes_nothing() -> None:
    director = CombatDirector()
    director.advance(0.0, alert_level=1.0, engaged=3)
    assert director.intensity == 0.0


def test_the_director_round_trips_and_rejects_bad_state() -> None:
    director = CombatDirector()
    director.intensity = 0.5
    saved = director.save_state()
    restored = CombatDirector()
    restored.load_state(saved)
    assert restored.intensity == 0.5
    restored.load_state("bad")
    assert restored.intensity == 0.0
