"""How hot the whole encounter is, shared by every fighter.

One number from 0 to 1: it rises while any guard has the player in sight and
falls slowly when nobody does. It is the level's mood, not any one guard's
knowledge -- nobody learns where the player is from it. What reads it is
pacing: a hot zone makes guards faster and keeps an alert from collapsing the
instant the player breaks one line of sight.

It serializes as a single float, so it rides the level snapshot like any
other scalar.
"""

from __future__ import annotations

from src.simulation.settings import Perception as PerceptionSettings


class AlertBoard:
    """A bounded alert level with a slow release."""

    def __init__(self) -> None:
        self.level = 0.0

    def arm(self) -> None:
        """One tick with the player in sight."""
        self.level = min(1.0, self.level + PerceptionSettings.ALERT_RISE_PER_S)

    def decay(self, delta_time: float) -> None:
        """One tick without contact: the zone cools, slowly."""
        if delta_time <= 0.0:
            return
        self.level = max(0.0, self.level - PerceptionSettings.ALERT_DECAY_PER_S * delta_time)

    def save_state(self) -> object:
        """A single float, plain enough for the dedup token."""
        return self.level

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape means calm."""
        self.level = float(state) if isinstance(state, (int, float)) else 0.0
