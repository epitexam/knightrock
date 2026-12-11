"""CameraSystem: camera-follow tail of the level pipeline.

Runs after the simulation stages, once every entity has integrated: the
camera follows the living player's final position for the tick.  A dead
player freezes the framing, exactly like the pre-facade ``Level.update``
-- but holding is not the same as skipping, so the work a tick owes the
camera is delegated to :meth:`Camera.hold` rather than dropped: the impact
shake keeps decaying, and the pending-tick interpolation the last
``follow`` left behind is settled instead of left standing.
"""

import pygame

from src.shared.contracts import CameraPort
from src.simulation.entities.player import Player

__all__ = ["CameraSystem"]


class CameraSystem:
    """Follow the living player with the level camera."""

    def __init__(self, camera: CameraPort) -> None:
        self.camera = camera

    def process(self, delta_time: float, player: Player, arena: pygame.FRect | None = None) -> None:
        """Track the player when alive; hold the framing still when dead.

        Holding is deliberate and only about the framing: a dead body does not
        move, so there is nothing to follow. Everything else a tick owes the
        camera still has to happen, which is what makes the dead branch a
        :meth:`Camera.hold` rather than an early return -- see that method for
        what dropping the tick used to cost.

        An ``arena`` keeps the view inside a boss room: the followed point is
        clamped, not the camera itself, so the existing follow smoothing, world
        clamp and shake keep working untouched.
        """
        if player.is_dead:
            self.camera.hold(delta_time)
        elif arena is None:
            self.camera.follow(player.hitbox, delta_time)
        else:
            self.camera.follow(self._inside(player.hitbox, arena), delta_time)

    def _inside(self, box: pygame.FRect, arena: pygame.FRect) -> pygame.FRect:
        """The follow target moved so the view stays within ``arena``.

        When the room is smaller than the view, it is centred instead: there is
        no position that shows only the room.
        """
        target = box.copy()
        width = self.camera.viewport_width
        height = self.camera.viewport_height
        target.centerx = (
            min(max(box.centerx, arena.left + width / 2.0), arena.right - width / 2.0)
            if width > 0.0 and arena.width > width
            else arena.centerx
        )
        target.centery = (
            min(max(box.centery, arena.top + height / 2.0), arena.bottom - height / 2.0)
            if height > 0.0 and arena.height > height
            else arena.centery
        )
        return target

    def add_trauma(self, amount: float) -> None:
        """Feed impact shake to the camera (heavy launches shake the most)."""
        self.camera.add_trauma(amount)
