"""The perception state: what is remembered, and how it ages."""

from src.simulation.perception.awareness import AwarenessConfig, Phase
from src.simulation.perception.model import Noise, PerceptionState, SightResult, step_perception


def test_seeing_refreshes_the_last_known_position() -> None:
    state = step_perception(
        PerceptionState(),
        SightResult(True, 1.0, 120.0, 40.0, 120.0),
        None,
        AwarenessConfig(),
        1 / 60,
    )
    assert state.visible is True
    assert state.has_last_known is True
    assert (state.last_known_x, state.last_known_y) == (120.0, 40.0)
    assert state.since_seen == 0.0
    assert state.awareness > 0.0


def test_losing_sight_ages_the_memory_until_it_expires() -> None:
    seen = step_perception(
        PerceptionState(),
        SightResult(True, 1.0, 10.0, 20.0, 10.0),
        None,
        AwarenessConfig(),
        1 / 60,
    )
    forgotten = step_perception(seen, SightResult(), None, AwarenessConfig(), 5.0, 4.0)
    assert forgotten.visible is False
    assert forgotten.has_last_known is False
    assert forgotten.since_seen == 5.0


def test_a_noise_is_remembered_without_revealing_the_target() -> None:
    state = step_perception(
        PerceptionState(),
        SightResult(),
        Noise(300.0, 22.0, 1.0, "footstep"),
        AwarenessConfig(),
        0.5,
    )
    assert state.visible is False
    assert (state.heard_x, state.heard_y) == (300.0, 22.0)
    assert state.heard_kind == "footstep"
    assert state.since_heard == 0.0
    assert state.awareness > 0.0


def test_the_age_of_a_heard_noise_grows_until_another_one_arrives() -> None:
    config = AwarenessConfig()
    heard = step_perception(
        PerceptionState(), SightResult(), Noise(1.0, 2.0, 1.0, "hit"), config, 0.1
    )
    aged = step_perception(heard, SightResult(), None, config, 0.2)
    assert aged.since_heard == 0.2
    assert (aged.heard_x, aged.heard_y) == (1.0, 2.0)
    assert aged.since_heard == 0.2
    assert aged.awareness == step_perception(heard, SightResult(), None, config, 0.2).awareness


def test_peripheral_sight_adds_less_certainty_than_full_sight() -> None:
    config = AwarenessConfig()
    full = step_perception(
        PerceptionState(), SightResult(True, 1.0, 50.0, 0.0, 50.0), None, config, 0.25
    )
    edge = step_perception(
        PerceptionState(), SightResult(True, 0.4, 50.0, 0.0, 50.0), None, config, 0.25
    )
    assert edge.awareness < full.awareness


def test_sustained_sight_reaches_alert_and_silence_returns_to_unaware() -> None:
    config = AwarenessConfig()
    state = PerceptionState()
    for _ in range(60):
        state = step_perception(state, SightResult(True, 1.0, 5.0, 5.0, 5.0), None, config, 1 / 60)
    assert state.phase is Phase.ALERT
    for _ in range(300):
        state = step_perception(state, SightResult(), None, config, 1 / 60)
    assert state.phase is Phase.UNAWARE


def test_a_frozen_tick_returns_the_same_state_object() -> None:
    state = PerceptionState()
    assert (
        step_perception(state, SightResult(True, 1.0, 1.0, 1.0, 1.0), None, AwarenessConfig(), 0)
        is state
    )
