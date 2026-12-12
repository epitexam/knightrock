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
        #: Time until the next reserve release while the fight is hot.
        self.release_timer = AI.DIRECTOR_RELEASE_S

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

    def tick_release(self, delta_time: float) -> bool:
        """Whether a reserve should come in now.

        A hot fight pulls its reserves in over time, not all at the first
        shout: the timer is the wave pacing. It only runs above the high mark,
        and it lives in the snapshot like the intensity.
        """
        if self.intensity < AI.DIRECTOR_HIGH:
            self.release_timer = max(self.release_timer, AI.DIRECTOR_RELEASE_S)
            return False
        self.release_timer -= delta_time
        if self.release_timer > 0.0:
            return False
        self.release_timer = AI.DIRECTOR_RELEASE_S
        return True

    @property
    def attacker_bonus(self) -> int:
        """+1 when the fight is hot, -1 when it is cooling, 0 in between."""
        if self.intensity >= AI.DIRECTOR_HIGH:
            return 1
        if self.intensity <= AI.DIRECTOR_LOW:
            return -1
        return 0

    def save_state(self) -> object:
        """Intensity and release timer, plain enough for the dedup token."""
        return (self.intensity, self.release_timer)

    def load_state(self, state: object) -> None:
        """Restore; a bare float is an older save, and an unknown shape is calm."""
        self.intensity = 0.0
        self.release_timer = AI.DIRECTOR_RELEASE_S
        if isinstance(state, (int, float)):
            self.intensity = float(state)
        elif isinstance(state, tuple) and len(state) == 2:
            self.intensity = float(state[0])
            self.release_timer = float(state[1])
