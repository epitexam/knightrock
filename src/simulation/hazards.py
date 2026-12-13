import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

import pygame

from src.shared.contracts import AssetPort
from src.simulation.animation.animator import AnimationSpec, Animator
from src.simulation.combat.knockback import KnockbackConfig
from src.simulation.level.systems.hazard_damage import HazardDamageSystem
from src.simulation.sprites import Sprite


class AnimatedSprite(Protocol):
    """Minimal surface a sprite must expose to be animation-tickable."""

    animator: Animator | None
    rect: pygame.FRect
    image: pygame.Surface
    flip_x: bool
    flip_y: bool
    _mirrored: dict[int, tuple[pygame.Surface, pygame.Surface]]


#: Below this alpha a pixel is antialiasing or glow, not something that cuts.
ART_ALPHA = 64


def art_bounds(frames: Iterable[pygame.Surface], size: tuple[float, float]) -> pygame.FRect:
    """Where the art of ``frames`` is drawn in a sprite of ``size``: their opaque union.

    Measured on every frame, since an animation can reach further on some, and
    scaled to ``size`` because the animator stretches each frame to the sprite.
    The whole sprite when nothing is opaque, so a contact never vanishes.
    """
    union: pygame.FRect | None = None
    for frame in frames:
        width, height = frame.get_size()
        if width == 0 or height == 0:
            continue
        bounds = frame.get_bounding_rect(min_alpha=ART_ALPHA)
        if bounds.width == 0 or bounds.height == 0:
            continue
        scale_x, scale_y = size[0] / width, size[1] / height
        scaled = pygame.FRect(
            bounds.x * scale_x, bounds.y * scale_y, bounds.w * scale_x, bounds.h * scale_y
        )
        union = scaled if union is None else union.union(scaled)
    return union if union is not None else pygame.FRect(0.0, 0.0, size[0], size[1])


def mirrored(frames: Iterable[pygame.Surface], flip_x: bool, flip_y: bool) -> list[pygame.Surface]:
    """``frames`` as a sprite mirrored by ``flip_x`` / ``flip_y`` draws them."""
    if not (flip_x or flip_y):
        return list(frames)
    return [pygame.transform.flip(frame, flip_x, flip_y) for frame in frames]


def build_hazard_animator(
    animations: Mapping[str, str], default: str, asset_port: AssetPort | None = None
) -> Animator:
    """Create an Animator for hazard sprite sheets."""
    specs = {
        name: AnimationSpec(name, directory, frame_duration=0.12, loop=True)
        for name, directory in animations.items()
    }
    if asset_port is None:
        from src.platform.assets import shared_library

        asset_port = shared_library()
    return Animator(asset_port, specs, default=default)


def _tick_animation(sprite: AnimatedSprite, delta_time: float, facing_right: bool = True) -> None:
    """Advance a sprite's optional animator and publish its surface."""
    animator = sprite.animator
    if animator is None:
        return
    animator.update(delta_time)
    facing = facing_right != sprite.flip_x
    surface = animator.surface((round(sprite.rect.width), round(sprite.rect.height)), facing)
    if surface is None:
        return
    if sprite.flip_y:
        # Mirrored once per frame surface the animator hands back (it caches
        # those), keeping the source so a recycled id cannot match.
        entry = sprite._mirrored.get(id(surface))
        if entry is None or entry[0] is not surface:
            entry = (surface, pygame.transform.flip(surface, False, True))
            sprite._mirrored[id(surface)] = entry
        surface = entry[1]
    sprite.image = surface


class OrbitingHazard(Sprite):
    #: Mirrored in the level editor: the art, its animation and its contact follow.
    flip_x: bool = False
    flip_y: bool = False
    #: The push of a contact; ``None`` is ``HazardDamageSystem.DEFAULT_KNOCKBACK``.
    knockback: KnockbackConfig | None = None

    def __init__(
        self,
        pos: tuple[float, float],
        surf: pygame.Surface,
        radius: float,
        start_angle: float,
        end_angle: float,
        speed: float,
        groups: pygame.sprite.AbstractGroup[pygame.sprite.Sprite] | None = None,
        damage: float = HazardDamageSystem.DEFAULT_DAMAGE,
        animator: Animator | None = None,
    ):
        super().__init__(pos, color=None, surf=surf, groups=groups)
        self.animator = animator
        self._mirrored: dict[int, tuple[pygame.Surface, pygame.Surface]] = {}
        self.center = pygame.math.Vector2(pos[0], pos[1])
        self.radius = radius
        self.start_angle = math.radians(start_angle)
        self.full_loop = end_angle < 0
        self.end_angle = self.start_angle if self.full_loop else math.radians(end_angle)
        self.speed = speed
        self.damage = damage
        self.angle = self.start_angle
        self.direction = 1
        self._place()

    def _place(self) -> None:
        x = self.center.x + math.cos(self.angle) * self.radius
        y = self.center.y + math.sin(self.angle) * self.radius
        self.rect.center = (x, y)
        self.sync_contact_shape()

    def update(self, delta_time: float) -> None:
        if delta_time == 0.0 or self.radius <= 0:
            return
        angular_speed = self.speed / self.radius
        self.angle += angular_speed * delta_time * self.direction
        if self.full_loop:
            self.angle %= 2 * math.pi
        else:
            low, high = min(self.start_angle, self.end_angle), max(self.start_angle, self.end_angle)
            if self.angle > high:
                self.angle, self.direction = high, -1
            elif self.angle < low:
                self.angle, self.direction = low, 1
        self._place()
        _tick_animation(self, delta_time)


class SpanHazard(Sprite):
    #: Mirrored in the level editor: the art, its animation and its contact follow.
    flip_x: bool = False
    flip_y: bool = False
    #: The push of a contact; ``None`` is ``HazardDamageSystem.DEFAULT_KNOCKBACK``.
    knockback: KnockbackConfig | None = None

    def __init__(
        self,
        pos: tuple[float, float],
        surf: pygame.Surface,
        speed: float,
        flip: bool,
        groups: pygame.sprite.AbstractGroup[pygame.sprite.Sprite] | None = None,
        damage: float = HazardDamageSystem.DEFAULT_DAMAGE,
        animator: Animator | None = None,
        span: Sequence[Sequence[float]] | None = None,
    ):
        super().__init__(pos, color=None, surf=surf, groups=groups)
        self.animator = animator
        self._mirrored: dict[int, tuple[pygame.Surface, pygame.Surface]] = {}
        if span is not None:
            point_a, point_b = (pygame.math.Vector2(p) for p in span)
        else:
            # No explicit path: the sprite's own rect *is* the span (legacy
            # placement, used by immobile hazards such as floor spikes).
            start = pygame.math.Vector2(self.rect.topleft)
            if self.rect.width >= self.rect.height:
                point_b = start + pygame.math.Vector2(self.rect.width, 0)
            else:
                point_b = start + pygame.math.Vector2(0, self.rect.height)
            point_a = start
        if flip:
            point_a, point_b = point_b, point_a
        self.point_a = point_a
        self.point_b = point_b
        self.speed = speed
        self.damage = damage
        # Span-driven hazards launch centred on their path; rect-derived
        # ones keep the position they were placed at.
        self.progress = 0.5 if span is not None else 0.0
        self.direction = 1
        if span is not None:
            self.rect.topleft = self.point_a.lerp(self.point_b, self.progress)
        self.sync_contact_shape()

    def update(self, delta_time: float) -> None:
        if delta_time == 0.0:
            return
        segment_length = self.point_a.distance_to(self.point_b)
        if segment_length == 0:
            return
        self.progress += (self.speed * delta_time / segment_length) * self.direction
        if self.progress >= 1.0:
            self.progress, self.direction = 1.0, -1
        elif self.progress <= 0.0:
            self.progress, self.direction = 0.0, 1
        self.rect.topleft = self.point_a.lerp(self.point_b, self.progress)
        self.sync_contact_shape()
        _tick_animation(self, delta_time)
