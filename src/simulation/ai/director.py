"""Pacing for a fight: how many enemies may pile on, from how it is going.

Not a spawner -- your levels are hand-placed -- but a hand on the scale. As a
fight heats up (the zone alert rises, more enemies engage) the director lets one
more attacker in, so a good fight escalates instead of flattening. When it cools
it takes one back, so the player gets room to breathe. It never touches an
enemy's stats, only the shared attack budget.

It serializes as a single float, so it rides the level snapshot.
"""

from __future__ import annotations

from src.simulation.settings import AI


class CombatDirector:
    """A bounded intensity that nudges the attack cap by one."""

    def __init__(self) -> None:
        self.intensity = 0.0

    def advance(self, delta_time: float, alert_level: float, engaged: int) -> None:
        """One tick toward the target intensity, at a bounded rate."""
        if delta_time <= 0.0:
            return
        pressure = min(1.0, max(0.0, alert_level)) * 0.6
        crowd = min(1.0, max(0, engaged) / 3.0) * 0.4
        target = pressure + crowd
        rate = AI.DIRECTOR_RISE_PER_S if target > self.intensity else AI.DIRECTOR_FALL_PER_S
        step = min(abs(target - self.intensity), rate * delta_time)
        self.intensity += step if target > self.intensity else -step

    @property
    def attacker_bonus(self) -> int:
        """+1 when the fight is hot, -1 when it is cooling, 0 in between."""
        if self.intensity >= AI.DIRECTOR_HIGH:
            return 1
        if self.intensity <= AI.DIRECTOR_LOW:
            return -1
        return 0

    def save_state(self) -> object:
        """A single float, plain enough for the dedup token."""
        return self.intensity

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape means calm."""
        self.intensity = float(state) if isinstance(state, (int, float)) else 0.0
