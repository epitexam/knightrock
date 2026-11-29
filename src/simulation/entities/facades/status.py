"""Health, death and status timers, delegated to the vitals component."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pygame.math import Vector2

if TYPE_CHECKING:
    from src.simulation.entities.entity import Entity


class StatusFacade:
    """The implementation behind ``Entity``'s status properties."""

    def __init__(self, owner: Entity) -> None:
        self.owner = owner

    @property
    def health(self) -> float:
        return self.owner.vitals.health

    @health.setter
    def health(self, value: float) -> None:
        self.owner.vitals.health = value

    @property
    def max_health(self) -> float:
        return self.owner.vitals.max_health

    @max_health.setter
    def max_health(self, value: float) -> None:
        self.owner.vitals.max_health = value

    @property
    def is_dead(self) -> bool:
        return self.owner.vitals.is_dead

    @is_dead.setter
    def is_dead(self, value: bool) -> None:
        self.owner.vitals.is_dead = value

    @property
    def spawn_pos(self) -> Vector2:
        return self.owner.vitals.spawn_pos

    @spawn_pos.setter
    def spawn_pos(self, value: Vector2) -> None:
        self.owner.vitals.spawn_pos = value

    @property
    def invincibility_timer(self) -> float:
        return self.owner.vitals.invincibility_timer

    @invincibility_timer.setter
    def invincibility_timer(self, value: float) -> None:
        self.owner.vitals.invincibility_timer = value

    @property
    def invincibility_duration(self) -> float:
        return self.owner.vitals.invincibility_duration

    @invincibility_duration.setter
    def invincibility_duration(self, value: float) -> None:
        self.owner.vitals.invincibility_duration = value

    @property
    def stagger_timer(self) -> float:
        return self.owner.vitals.stagger_timer

    @stagger_timer.setter
    def stagger_timer(self, value: float) -> None:
        self.owner.vitals.stagger_timer = value

    @property
    def super_armor(self) -> bool:
        return self.owner.vitals.super_armor

    @super_armor.setter
    def super_armor(self, value: bool) -> None:
        self.owner.vitals.super_armor = value

    @property
    def super_armor_count(self) -> int:
        return self.owner.vitals.super_armor_count

    @super_armor_count.setter
    def super_armor_count(self, value: int) -> None:
        self.owner.vitals.super_armor_count = value
