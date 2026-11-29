"""Velocity and contact flags, backed by the dense row when one is bound."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from pygame.math import Vector2

if TYPE_CHECKING:
    from src.simulation.entities.entity import Entity


class KinematicsFacade:
    """The implementation behind ``Entity``'s movement properties."""

    def __init__(self, owner: Entity) -> None:
        self.owner = owner

    @property
    def velocity(self) -> Vector2:
        owner = self.owner
        if owner.movement_table is not None and owner.movement_slot is not None:
            view, _ = owner.movement_table.views_for(owner.movement_slot)
            return cast(Vector2, view)
        return owner._movement.velocity  # noqa: SLF001 - component owned by Entity

    @velocity.setter
    def velocity(self, value: Vector2) -> None:
        owner = self.owner
        if owner.movement_table is not None and owner.movement_slot is not None:
            view, _ = owner.movement_table.views_for(owner.movement_slot)
            view.update(value.x, value.y)
            return
        owner._movement.velocity = value  # noqa: SLF001

    @property
    def on_surface(self) -> dict[str, bool]:
        owner = self.owner
        if owner.movement_table is not None and owner.movement_slot is not None:
            _, view = owner.movement_table.views_for(owner.movement_slot)
            return cast(dict[str, bool], view)
        return owner._movement.on_surface  # noqa: SLF001

    @on_surface.setter
    def on_surface(self, value: dict[str, bool]) -> None:
        owner = self.owner
        if owner.movement_table is not None and owner.movement_slot is not None:
            _, view = owner.movement_table.views_for(owner.movement_slot)
            for flag in ("floor", "left", "right"):
                view[flag] = value.get(flag, False)
            return
        owner._movement.on_surface = value  # noqa: SLF001
