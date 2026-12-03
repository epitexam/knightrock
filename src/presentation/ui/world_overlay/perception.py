"""Debug drawing of what enemies perceive.

The simulation never imports this module. It only exposes plain perception
scalars on its fighters; the layer turns those into a cone fan, a ring at the
last known position and a certainty bar. The fan casts rays against the static
rectangles already handed to the overlay, so the drawing shows the same kind of
occlusion the AI uses without giving the renderer a copy of the physics world.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import pygame

from src.presentation.rendering.camera import Camera
from src.presentation.ui.panel_renderer import PanelRenderer
from src.presentation.ui.world_overlay.metrics import (
    CONE_RAY_COUNT,
    MetricsCache,
    WorldOverlayMetrics,
)
from src.shared.colors import Color, Colors
from src.simulation.perception.awareness import Phase
from src.simulation.perception.geometry import ray_hit_distance
from src.simulation.perception.model import PerceptionState

__all__ = ["PerceptionLayer"]

#: Cone and bar colours by certainty. Calm is deliberately dim: the interesting
#: states are the ones where the enemy is reacting to something.
_PHASE_COLORS: dict[Phase, Color] = {
    Phase.UNAWARE: Colors.debug_cone,
    Phase.SUSPICIOUS: Colors.debug_lkp,
    Phase.ALERT: Colors.debug_awareness,
}


class PerceptionLayer:
    """Draw cones, last-known positions and awareness for visible fighters."""

    def __init__(self, renderer: PanelRenderer, metrics: MetricsCache) -> None:
        self.renderer = renderer
        self.metrics_cache = metrics

    def draw(self, sprites: Iterable[pygame.sprite.Sprite], camera: Camera) -> None:
        """Draw one frame of perception hints into the renderer's surface."""
        metrics = self.metrics_cache.current
        walls: list[pygame.Rect | pygame.FRect] = []
        for sprite in sprites:
            if getattr(sprite, "hitbox", None) is not None:
                continue
            rect = getattr(sprite, "rect", None)
            if isinstance(rect, (pygame.Rect, pygame.FRect)):
                walls.append(rect)
        for sprite in sprites:
            perception: PerceptionState | None = getattr(sprite, "perception", None)
            hitbox = getattr(sprite, "hitbox", None)
            if perception is None or hitbox is None:
                continue
            eye = (hitbox.centerx, hitbox.centery)
            self._cone(perception, sprite, eye, walls, camera, metrics.cone_line_width)
            self._last_known(perception, camera, metrics.lkp_ring_radius, metrics.lkp_ring_width)
            self._awareness(perception, hitbox, camera, metrics)

    def _cone(
        self,
        perception: PerceptionState,
        sprite: pygame.sprite.Sprite,
        eye: tuple[float, float],
        walls: list[pygame.Rect | pygame.FRect],
        camera: Camera,
        width: int,
    ) -> None:
        vision_range = float(getattr(sprite, "vision_range", 0.0))
        if vision_range <= 0.0:
            return
        fov = float(getattr(sprite, "vision_fov_deg", 360.0))
        facing = 0.0 if getattr(sprite, "facing_right", True) else math.pi
        half = min(math.pi, math.radians(fov) / 2.0)
        color = _PHASE_COLORS.get(perception.phase, Colors.debug_cone)
        origin = self._screen_point(eye, camera)
        for step in range(CONE_RAY_COUNT + 1):
            angle = facing - half + 2.0 * half * step / CONE_RAY_COUNT
            direction = (math.cos(angle), math.sin(angle))
            distance = vision_range
            if getattr(sprite, "vision_occluded", True):
                distance = ray_hit_distance(eye, direction, vision_range, walls)
            tip = (
                eye[0] + direction[0] * distance,
                eye[1] + direction[1] * distance,
            )
            pygame.draw.line(
                self.renderer.surface,
                color,
                origin,
                self._screen_point(tip, camera),
                width,
            )

    def _last_known(
        self,
        perception: PerceptionState,
        camera: Camera,
        radius: int,
        width: int,
    ) -> None:
        if not perception.has_last_known:
            return
        point = self._screen_point((perception.last_known_x, perception.last_known_y), camera)
        pygame.draw.circle(self.renderer.surface, Colors.debug_lkp, point, radius, width)

    def _awareness(
        self,
        perception: PerceptionState,
        hitbox: pygame.FRect,
        camera: Camera,
        metrics: WorldOverlayMetrics,
    ) -> None:
        if not perception.visible and not perception.has_last_known and perception.awareness <= 0.0:
            return
        top = camera.apply(pygame.FRect(hitbox.left, hitbox.top, hitbox.width, 1.0))
        bar_width = float(metrics.awareness_bar_width)
        bar_height = float(metrics.awareness_bar_height)
        gap = float(metrics.awareness_bar_gap)
        x = top.centerx - bar_width / 2.0
        y = top.top - gap - bar_height
        pygame.draw.rect(
            self.renderer.surface,
            Colors.panel_border,
            pygame.FRect(x, y, bar_width, bar_height),
            width=1,
        )
        filled = bar_width * max(0.0, min(1.0, perception.awareness))
        if filled > 0.0:
            pygame.draw.rect(
                self.renderer.surface,
                Colors.debug_awareness,
                pygame.FRect(x, y, filled, bar_height),
            )

    @staticmethod
    def _screen_point(point: tuple[float, float], camera: Camera) -> tuple[float, float]:
        """Camera-applied screen position of one world point."""
        box = camera.apply(pygame.FRect(point[0], point[1], 1.0, 1.0))
        return (box.x, box.y)
