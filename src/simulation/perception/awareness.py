"""How sure a fighter is that something is there.

A single number in [0, 1] replaces the old seen/not-seen switch. It rises while
a stimulus is perceived and falls through the same phases when it is not, which
is what makes a guard hesitate before it attacks and linger after it loses sight.
The previous phase is passed in so leaving ALERT needs a real drop in certainty
(hysteresis) instead of one quiet tick.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from src.simulation.settings import Awareness as AwarenessSettings


class Phase(StrEnum):
    """The three degrees of certainty, in order."""

    UNAWARE = "unaware"
    SUSPICIOUS = "suspicious"
    ALERT = "alert"


@dataclass(frozen=True)
class AwarenessConfig:
    """Rates and thresholds. Defaults come from the one tuning table."""

    rise_per_s: float = AwarenessSettings.RISE_PER_SEC
    decay_per_s: float = AwarenessSettings.DECAY_PER_SEC
    suspicious_at: float = AwarenessSettings.SUSPICIOUS_AT
    alert_at: float = AwarenessSettings.ALERT_AT
    alert_exit_at: float = AwarenessSettings.ALERT_EXIT_AT


def step(value: float, perceived: float, config: AwarenessConfig, delta_time: float) -> float:
    """Advance certainty by ``delta_time`` with a strength in [0, 1].

    ``perceived`` of zero decays; anything above zero rises proportionally to
    its strength. A frozen tick (``delta_time <= 0``) changes nothing.
    """
    if delta_time <= 0.0:
        return value
    strength = min(1.0, max(0.0, perceived))
    rate = config.rise_per_s * strength if strength > 0.0 else -config.decay_per_s
    return min(1.0, max(0.0, value + rate * delta_time))


def phase(value: float, config: AwarenessConfig, previous: Phase = Phase.UNAWARE) -> Phase:
    """Resolve the phase, keeping ALERT until certainty falls below its exit.

    Without ``previous``, a certainty of 1.0 reached exactly would leave ALERT
    on the very next quiet tick, which reads as a guard that spots and forgets
    the player in the same frame.
    """
    if previous is Phase.ALERT:
        if value > config.alert_exit_at:
            return Phase.ALERT
        return Phase.SUSPICIOUS if value >= config.suspicious_at else Phase.UNAWARE
    if value >= config.alert_at:
        return Phase.ALERT
    if value >= config.suspicious_at:
        return Phase.SUSPICIOUS
    return Phase.UNAWARE
