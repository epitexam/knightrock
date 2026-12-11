"""The perception state: what is remembered, and how it ages."""

import pytest

from src.simulation.perception.awareness import AwarenessConfig, Phase
from src.simulation.perception.model import (
    PerceptionState,
    SightResult,
    best_stimulus,
    step_perception,
)
from src.simulation.perception.signal import Modality, Signal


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
        Signal(Modality.HEARING, "footstep", 300.0, 22.0, 1.0),
        AwarenessConfig(),
        0.5,
    )
    assert state.visible is False
    stimulus = best_stimulus(state.stimuli)
    assert stimulus is not None
    assert (stimulus.x, stimulus.y) == (300.0, 22.0)
    assert stimulus.kind == "footstep"
    assert stimulus.age == 0.0
    assert state.awareness > 0.0


def test_the_age_of_a_heard_noise_grows_until_another_one_arrives() -> None:
    config = AwarenessConfig()
    heard = step_perception(
        PerceptionState(),
        SightResult(),
        Signal(Modality.HEARING, "hit", 1.0, 2.0, 1.0),
        config,
        0.1,
    )
    aged = step_perception(heard, SightResult(), None, config, 0.2)
    stimulus = best_stimulus(aged.stimuli)
    assert stimulus is not None
    assert stimulus.age == pytest.approx(0.2)
    assert (stimulus.x, stimulus.y) == (1.0, 2.0)


def test_one_stimulus_per_source_but_several_sources() -> None:
    from src.simulation.perception.model import Stimulus, remember_stimulus
    from src.simulation.perception.signal import Modality

    first = remember_stimulus(
        (), Stimulus("footstep", 1.0, 0.0, source_id=7, modality=Modality.HEARING)
    )
    again = remember_stimulus(
        first, Stimulus("footstep", 2.0, 0.0, source_id=7, modality=Modality.HEARING)
    )
    assert len(again) == 1
    assert again[0].x == 2.0

    other = remember_stimulus(
        again, Stimulus("footstep", 3.0, 0.0, source_id=9, modality=Modality.HEARING)
    )
    assert {stimulus.source_id for stimulus in other} == {7, 9}


def test_no_stimulus_survives_longer_than_its_lifetime() -> None:
    config = AwarenessConfig()
    heard = step_perception(
        PerceptionState(),
        SightResult(),
        Signal(Modality.HEARING, "hit", 1.0, 2.0, 1.0),
        config,
        0.1,
    )
    gone = step_perception(heard, SightResult(), None, config, 10.0)
    assert gone.stimuli == ()


def test_only_three_stimuli_are_kept_and_a_repeat_replaces_its_kind() -> None:
    config = AwarenessConfig()
    state = PerceptionState()
    for kind in ("footstep", "hit", "guard", "slam"):
        state = step_perception(
            state,
            SightResult(),
            Signal(Modality.HEARING, kind, 0.0, 0.0, 1.0, _priority(kind)),
            config,
            0.1,
        )
    assert len(state.stimuli) == 3
    kinds = [stimulus.kind for stimulus in state.stimuli]
    assert "slam" in kinds
    assert len(kinds) == len(set(kinds))


def _priority(kind: str) -> int:
    return {"footstep": 0, "hit": 2, "guard": 2, "slam": 3}[kind]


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
        state = step_perception(
            state, SightResult(True, 1.0, 5.0, 5.0, 5.0, confirm=True), None, config, 1 / 60
        )
    assert state.phase is Phase.ALERT
    for _ in range(300):
        state = step_perception(state, SightResult(), None, config, 1 / 60)
    assert state.phase is Phase.UNAWARE


def test_the_memory_confidence_fades_until_the_position_is_forgotten() -> None:
    config = AwarenessConfig()
    seen = step_perception(
        PerceptionState(), SightResult(True, 1.0, 10.0, 10.0, 10.0), None, config, 1 / 60
    )
    assert seen.memory_confidence == 1.0
    half = step_perception(seen, SightResult(), None, config, 2.0, memory_duration_s=4.0)
    assert half.memory_confidence == pytest.approx(0.5)
    assert half.has_last_known is True
    gone = step_perception(half, SightResult(), None, config, 2.5, memory_duration_s=4.0)
    assert gone.memory_confidence == 0.0
    assert gone.has_last_known is False


def test_one_occluded_frame_keeps_the_target_visible_without_adding_certainty() -> None:
    config = AwarenessConfig()
    seen = step_perception(
        PerceptionState(), SightResult(True, 1.0, 10.0, 10.0, 10.0), None, config, 1 / 60
    )
    in_grace = step_perception(seen, SightResult(), None, config, 1 / 60, lose_grace_s=0.25)
    assert in_grace.visible is True
    assert in_grace.awareness < seen.awareness  # decays, is not refreshed
    past_grace = step_perception(in_grace, SightResult(), None, config, 0.5, lose_grace_s=0.25)
    assert past_grace.visible is False


def test_an_alert_leaves_a_caution_floor_that_decays_in_steps() -> None:
    config = AwarenessConfig()
    state = PerceptionState(awareness=1.0, phase=Phase.ALERT)
    held = step_perception(
        state, SightResult(), None, config, 0.1, caution_floor=0.5, caution_duration_s=1.0
    )
    assert held.caution_timer == pytest.approx(1.0)
    assert held.awareness >= 0.5
    released = step_perception(
        PerceptionState(awareness=0.4, caution_timer=0.05),
        SightResult(),
        None,
        config,
        0.1,
        caution_floor=0.5,
    )
    assert released.caution_timer == 0.0
    assert released.awareness == pytest.approx(0.5)


def test_a_glimpse_raises_suspicion_but_never_the_alarm() -> None:
    config = AwarenessConfig()
    state = PerceptionState()
    for _ in range(120):
        state = step_perception(
            state,
            SightResult(True, 0.4, 5.0, 5.0, 5.0, zone=0.4, confirm=False),
            None,
            config,
            1 / 60,
        )
    assert state.phase is Phase.SUSPICIOUS


def test_a_frozen_tick_returns_the_same_state_object() -> None:
    state = PerceptionState()
    assert (
        step_perception(state, SightResult(True, 1.0, 1.0, 1.0, 1.0), None, AwarenessConfig(), 0)
        is state
    )
