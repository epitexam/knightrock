"""Collision and damage geometry, backed by the dense row when bound."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pygame

from src.simulation.combat.shapes import SweptShape
from src.simulation.combat.sweep import swept_box

if TYPE_CHECKING:
    from src.simulation.entities.entity import Entity


class GeometryFacade:
    """The implementation behind ``Entity``'s geometry properties."""

    def __init__(self, owner: Entity) -> None:
        self.owner = owner

    @property
    def hitbox(self) -> pygame.FRect:
        owner = self.owner
        if owner.geometry_table is not None and owner.geometry_slot is not None:
            return owner.geometry_table.hitbox_of(owner.geometry_slot)
        return owner._pushbox  # noqa: SLF001 - component owned by Entity

    @hitbox.setter
    def hitbox(self, value: pygame.FRect) -> None:
        owner = self.owner
        if owner.geometry_table is not None and owner.geometry_slot is not None:
            owner.geometry_table.column("hitbox")[owner.geometry_slot] = value
        else:
            owner._pushbox = value  # noqa: SLF001

    @property
    def hurtbox(self) -> pygame.FRect:
        return self.owner._hurtbox_union  # noqa: SLF001

    @property
    def hurtboxes(self) -> tuple[pygame.FRect, ...]:
        return tuple(self.owner._hurtbox_rects)  # noqa: SLF001

    @property
    def hurtbox_tags(self) -> tuple[tuple[str, ...], ...]:
        owner = self.owner
        airborne = not owner.on_surface.get("floor", False)
        return tuple(
            zone.tags + (("airborne",) if airborne and "airborne" in zone.invuln_states else ())
            for zone in owner._zones  # noqa: SLF001
        )

    @property
    def hurtbox_mult(self) -> tuple[float, ...]:
        return tuple(zone.mult for zone in self.owner._zones)  # noqa: SLF001

    @property
    def hurtbox_zone_names(self) -> tuple[str, ...]:
        return tuple(zone.name for zone in self.owner._zones)  # noqa: SLF001

    def swept_pushbox(self) -> pygame.FRect:
        owner = self.owner
        return cast(pygame.FRect, swept_box(owner._prev_pushbox, owner._pushbox))  # noqa: SLF001

    def swept_contact_shapes(self) -> tuple[SweptShape, ...]:
        owner = self.owner
        return (SweptShape(owner._previous_contact_shape, owner.contact_shape),)  # noqa: SLF001

    def swept_hurtboxes(self) -> tuple[pygame.FRect, ...]:
        owner = self.owner
        return tuple(
            swept_box(
                owner._prev_hurtboxes[index] if index < len(owner._prev_hurtboxes) else None,
                rect,
            )
            for index, rect in enumerate(owner._hurtbox_rects)  # noqa: SLF001
        )
