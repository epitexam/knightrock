"""Awareness: rise, decay, clamping and the ALERT hysteresis."""

from src.simulation.perception.awareness import AwarenessConfig, Phase, phase, step
from src.simulation.settings import Awareness as AwarenessSettings


def test_a_perceived_stimulus_raises_certainty_proportionally_to_time() -> None:
    config = AwarenessConfig(rise_per_s=2.0, decay_per_s=1.0)
    assert step(0.0, 1.0, config, 0.25) == 0.5
    assert step(0.5, 0.5, config, 0.25) == 0.75


def test_no_stimulus_decays_but_never_below_zero() -> None:
    config = AwarenessConfig(rise_per_s=2.0, decay_per_s=1.0)
    assert step(0.8, 0.0, config, 0.25) == 0.55
    assert step(0.1, 0.0, config, 1.0) == 0.0


def test_certainty_is_clamped_to_one() -> None:
    config = AwarenessConfig(rise_per_s=2.0)
    assert step(0.9, 5.0, config, 1.0) == 1.0
    assert step(0.2, -5.0, config, 1.0) == 0.0


def test_a_frozen_tick_does_not_change_certainty() -> None:
    assert step(0.4, 1.0, AwarenessConfig(), 0.0) == 0.4
    assert step(0.4, 1.0, AwarenessConfig(), -0.1) == 0.4


def test_phases_follow_the_thresholds_in_order() -> None:
    config = AwarenessConfig(suspicious_at=0.3, alert_at=0.9)
    assert phase(0.1, config) is Phase.UNAWARE
    assert phase(0.4, config) is Phase.SUSPICIOUS
    assert phase(1.0, config) is Phase.ALERT


def test_an_alert_guard_stays_alert_until_certainty_falls_past_the_exit() -> None:
    config = AwarenessConfig(suspicious_at=0.3, alert_at=0.9, alert_exit_at=0.6)
    assert phase(0.7, config, Phase.ALERT) is Phase.ALERT
    assert phase(0.5, config, Phase.ALERT) is Phase.SUSPICIOUS
    assert phase(0.2, config, Phase.ALERT) is Phase.UNAWARE


def test_the_defaults_come_from_the_one_tuning_table() -> None:
    config = AwarenessConfig()
    assert config.rise_per_s == AwarenessSettings.RISE_PER_SEC
    assert config.decay_per_s == AwarenessSettings.DECAY_PER_SEC
    assert config.suspicious_at == AwarenessSettings.SUSPICIOUS_AT
    assert config.alert_at == AwarenessSettings.ALERT_AT
    assert config.alert_exit_at == AwarenessSettings.ALERT_EXIT_AT
