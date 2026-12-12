"""Which attack beats which, from frame data rather than a hand-written table.

A full collision matrix would simulate every pair at every distance and frame
offset. For an AI that only needs "can I hit it before its swing lands", the
three numbers that decide it are enough: when each attack's hitbox goes live,
how long it stays live, and how far it reaches.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.simulation.combat.frame_data import AttackDefinition
from src.simulation.settings import Simulation


@dataclass(frozen=True)
class MoveTiming:
    """The three numbers of one attack that decide an exchange."""

    startup: float
    active: float
    reach: float


def timing_of(attack: AttackDefinition) -> MoveTiming:
    """Summarize an attack: first wind-up, total active time, farthest reach."""
    startup = attack.phases[0].startup_frames / Simulation.TICK_RATE
    active = sum(phase.active_frames for phase in attack.phases) / Simulation.TICK_RATE
    reach = 0.0
    for phase in attack.phases:
        if phase.launches is not None:
            continue
        width = float(phase.hitbox_size[0])
        if width > 0.0:
            reach = max(reach, abs(float(phase.hitbox_offset[0])) + width / 2.0)
    return MoveTiming(startup, active, reach)


def can_interrupt(
    attacker: MoveTiming,
    defender: MoveTiming,
    distance: float,
    defender_half_width: float,
) -> bool:
    """Whether ``attacker``'s blow lands before ``defender``'s swing resolves.

    Within reach of the defender's body, and fast enough to connect before the
    defender's active window would have done its work. An approximation on
    purpose: it ignores the exact frame offset at which each one started.
    """
    if distance > attacker.reach + defender_half_width:
        return False
    return attacker.startup < defender.startup + defender.active
