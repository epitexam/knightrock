"""How hot the whole encounter is, shared by every fighter.

One board with two readings: a level from 0 to 1 that rises while any guard has
the player in sight and falls slowly, and a phase ladder borrowed from Metal
Gear Solid -- infiltration, alert, evasion, caution -- that gives the fight its
rhythm. Nobody learns *where* the player is from it; it is pacing, not
knowledge.

It serializes as a tuple of plain values, so it rides the level snapshot and
stays visible to the rollback dedup token.
"""

from __future__ import annotations

from enum import StrEnum

from src.simulation.settings import Perception as PerceptionSettings


class AlertPhase(StrEnum):
    """The encounter's mood, from calm to a full alert and back."""

    INFILTRATION = "infiltration"
    ALERT = "alert"
    EVASION = "evasion"
    CAUTION = "caution"


class AlertBoard:
    """A bounded alert level, a phase ladder and the timer of the current phase."""

    def __init__(self) -> None:
        self.level = 0.0
        self.phase = AlertPhase.INFILTRATION
        self.timer = 0.0
        #: Unserved radio calls: one is queued each time the zone goes from not
        #: alerted to alerted. The level's reserves answer them.
        self.radio_calls = 0

    def advance(self, delta_time: float, any_alerted: bool) -> None:
        """One tick: an alert holds and refreshes, otherwise the ladder descends.

        Each phase runs its full timer before the next one starts, so the
        encounter never snaps back to calm: alert, then a search, then caution.
        """
        if delta_time <= 0.0:
            return
        if any_alerted:
            if self.phase is not AlertPhase.ALERT:
                self.radio_calls += 1  # a guard calls it in, once per escalation
            self.phase = AlertPhase.ALERT
            self.timer = PerceptionSettings.ALERT_HOLD_S
            self.level = min(1.0, self.level + PerceptionSettings.ALERT_RISE_PER_S * delta_time)
            return
        self.level = max(0.0, self.level - PerceptionSettings.ALERT_DECAY_PER_S * delta_time)
        if self.phase is AlertPhase.INFILTRATION:
            return
        self.timer = max(0.0, self.timer - delta_time)
        if self.timer > 0.0:
            return
        self._descend()

    def _descend(self) -> None:
        """Step one rung down the ladder."""
        if self.phase is AlertPhase.ALERT:
            self.phase = AlertPhase.EVASION
            self.timer = PerceptionSettings.EVASION_S
        elif self.phase is AlertPhase.EVASION:
            self.phase = AlertPhase.CAUTION
            self.timer = PerceptionSettings.CAUTION_S
        else:
            self.phase = AlertPhase.INFILTRATION
            self.timer = 0.0

    def take_radio(self) -> bool:
        """Consume one pending radio call, if any."""
        if self.radio_calls <= 0:
            return False
        self.radio_calls -= 1
        return True

    def save_state(self) -> object:
        """Phase, timer, level and pending calls, as plain values."""
        return (self.phase.value, self.timer, self.level, self.radio_calls)

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`, an older 3-tuple, or a bare level."""
        self.phase = AlertPhase.INFILTRATION
        self.timer = 0.0
        self.level = 0.0
        self.radio_calls = 0
        if isinstance(state, (int, float)):
            self.level = float(state)
            return
        if not isinstance(state, tuple) or len(state) not in (3, 4):
            return
        phase, timer, level = state[:3]
        try:
            self.phase = AlertPhase(str(phase))
        except ValueError:
            self.phase = AlertPhase.INFILTRATION
        self.timer = float(timer)
        self.level = float(level)
        if len(state) == 4:
            self.radio_calls = int(state[3])
