from collections.abc import Iterable
from typing import Any

from src.simulation.entities.entity import Entity
from src.simulation.physics.entity_grid import EntityGrid, overlapping_pairs
from src.simulation.settings import Separation as Sep


class SeparationSystem:
    def process(
        self,
        entity_sprites: Iterable[Entity],
        entity_grid: EntityGrid | None = None,
    ) -> list[Entity]:
        """Push overlapping entities apart on the dominant overlap axis.

        Pair candidates come from the per-tick :class:`EntityGrid` when one
        is provided (O(n · k) instead of the legacy exhaustive O(n²)); pair
        order is preserved, so behaviour is unchanged (see
        :func:`overlapping_pairs`).  Without a grid the pairs are tested
        exhaustively — still correct, just slower.

        Returns the entities whose hitbox this call actually displaced, so the
        caller can repair whatever it derived from that position.  Attack boxes
        are positioned from the hitbox, and :meth:`Entity.sync_rects` does not
        know about them -- so a fighter pushed apart here used to need its
        attack box re-synced afterwards, which is why the loop did it for
        *every* combatant every tick to cover the handful that moved.

        The list is usually empty.  Overlapping is the rare case, and the
        alternative -- re-syncing all of them unconditionally -- charged every
        fighter for the ones that happened to be standing near someone.
        """
        entities = list(entity_sprites)
        moved: list[Entity] = []

        if entity_grid is not None:
            pairs = overlapping_pairs(entities, entity_grid)
        else:
            pairs = (
                (ent_a, entities[j])
                for i, ent_a in enumerate(entities)
                for j in range(i + 1, len(entities))
            )

        for ent_a, ent_b in pairs:
            # Bind the ECS-backed views once per pair: each property read here
            # resolves a dense column and a slot on every access.
            box_a, box_b = ent_a.hitbox, ent_b.hitbox
            if ent_a.is_invincible or ent_b.is_invincible:
                continue
            if not (ent_a.pushable or ent_b.pushable):
                continue

            overlap_x = min(box_a.right, box_b.right) - max(box_a.left, box_b.left)
            overlap_y = min(box_a.bottom, box_b.bottom) - max(box_a.top, box_b.top)

            if overlap_x <= 0 or overlap_y <= 0:
                continue

            surface_a, surface_b = ent_a.on_surface, ent_b.on_surface
            a_grounded = surface_a.get("floor", False)
            b_grounded = surface_b.get("floor", False)
            both_airborne = not a_grounded and not b_grounded
            clearly_stacked = overlap_y < overlap_x * Sep.VERTICAL_STACK_RATIO

            before = ((box_a.x, box_a.y), (box_b.x, box_b.y))

            if clearly_stacked and both_airborne:
                push = overlap_y * Sep.STRENGTH
                dir_a = -1.0 if box_a.centery <= box_b.centery else 1.0
                self._push(ent_a, ent_b, push * dir_a, push * -dir_a, axis="y")
            else:
                push = overlap_x * Sep.STRENGTH
                dir_a = -1.0 if box_a.centerx <= box_b.centerx else 1.0
                self._push(ent_a, ent_b, push * dir_a, push * -dir_a, axis="x")

            ent_a.sync_rects()
            ent_b.sync_rects()

            # Measured rather than assumed: a pair can reach here with a push
            # that rounds to nothing, and an entity pushed twice in one tick is
            # worth re-syncing once.
            for entity, previous in ((ent_a, before[0]), (ent_b, before[1])):
                box = entity.hitbox
                if (box.x, box.y) != previous and entity not in moved:
                    moved.append(entity)

        return moved

    @staticmethod
    def _push(ent_a: Any, ent_b: Any, delta_a: float, delta_b: float, axis: str) -> None:
        if ent_a.pushable and ent_b.pushable:
            setattr(ent_a.hitbox, axis, getattr(ent_a.hitbox, axis) + delta_a)
            setattr(ent_b.hitbox, axis, getattr(ent_b.hitbox, axis) + delta_b)
            if axis == "x":
                ent_a.velocity.x = 0
                ent_b.velocity.x = 0
            else:
                ent_a.velocity.y = 0
                ent_b.velocity.y = 0

        elif ent_a.pushable:
            setattr(ent_a.hitbox, axis, getattr(ent_a.hitbox, axis) + delta_a * 2)
            if axis == "x":
                ent_a.velocity.x = 0
            else:
                ent_a.velocity.y = 0

        elif ent_b.pushable:
            setattr(ent_b.hitbox, axis, getattr(ent_b.hitbox, axis) + delta_b * 2)
            if axis == "x":
                ent_b.velocity.x = 0
            else:
                ent_b.velocity.y = 0
