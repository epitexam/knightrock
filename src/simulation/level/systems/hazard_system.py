"""HazardSystem: hazard sprite stage of the level tick.

Extracted from ``Level.update``.

Damage application is deliberately *not* part of this stage:
:class:`~src.simulation.level.systems.hazard_damage.HazardDamageSystem` runs later
in the pipeline, once the entities have moved.
"""

from typing import cast

from src.simulation.level.systems.hazard_damage import Hazard
from src.simulation.sprite_groups import SpriteGroups

__all__ = ["HazardSystem"]


class HazardSystem:
    """Tick the hazard sprites (saws, spikes, orbiting hazards) once per step."""

    def __init__(self, groups: SpriteGroups) -> None:
        self.groups = groups

    def process(self, delta_time: float) -> None:
        """Advance every hazard sprite."""
        for hazard in self.groups.hazard_sprites:
            cast(Hazard, hazard).capture_contact_origin()
        self.groups.hazard_sprites.update(delta_time)
