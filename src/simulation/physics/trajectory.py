"""Predict a crossing with the same fixed-step collisions as a moving fighter."""

from collections.abc import Iterable
from dataclasses import dataclass

import pygame

from src.shared.debug_records import Projection
from src.simulation.physics.collisions import CollisionSprite, get_nearby_sprites
from src.simulation.physics.movement import MovableEntity, move_entity
from src.simulation.physics.spatial_hash import SpatialHash, collider_box
from src.simulation.settings import EnemyJump, Simulation


@dataclass(frozen=True, slots=True)
class Landing:
    x: float
    y: float
    ticks: int


class _Probe:
    def __init__(self, body: MovableEntity, vx: float, vy: float) -> None:
        self.hitbox = body.hitbox.copy()
        self.rect = self.hitbox
        self.old_hitbox = self.hitbox.copy()
        self.velocity = pygame.Vector2(vx, vy)
        self.on_surface = {
            side: body.on_surface.get(side, False) for side in ("left", "right", "floor")
        }
        self.move_axis = 1.0 if vx > 0 else -1.0 if vx < 0 else 0.0
        self.normal_gravity = body.normal_gravity
        self.fall_gravity = body.fall_gravity
        self.slide_gravity = body.slide_gravity
        self.max_slide_speed = body.max_slide_speed
        self.max_fall_speed = body.max_fall_speed
        self.gravity_scale = body.gravity_scale
        self.fast_fall = body.fast_fall
        self.drag_coefficient = body.drag_coefficient
        self.fall_drag_coefficient = body.fall_drag_coefficient
        self.collision_sprites: Iterable[CollisionSprite] = body.collision_sprites
        self.spatial_hash: SpatialHash | None = body.spatial_hash
        self.crushed = False
        self.carry_backup: tuple[float, float, float, float] | None = None

    def wall_bounce_factor(self) -> float:
        return 0.0

    def is_wall_sliding(self) -> bool:
        return False

    def sync_rects(self) -> None:
        pass

    def _on_floor_contact(self) -> None:
        pass

    def _on_wall_contact(self) -> None:
        pass

    def supported(self) -> bool:
        nearby = get_nearby_sprites(
            self, spatial_hash=self.spatial_hash, collision_sprites=self.collision_sprites
        )
        foot = self.hitbox
        margin = min(foot.width * 0.2, 6.0)
        tops = [
            box
            for tile in nearby
            if (box := collider_box(tile)) is not None and abs(box.top - foot.bottom) <= 2.0
        ]
        return all(
            any(box.left <= x <= box.right for box in tops)
            for x in (foot.centerx - margin, foot.centerx + margin)
        )


def danger_zones(hazards: Iterable[object]) -> list[pygame.Rect | pygame.FRect]:
    boxes = []
    for hazard in hazards:
        contact = getattr(hazard, "swept_contact_rect", None)
        box = contact() if callable(contact) else collider_box(hazard)
        if box is not None:
            boxes.append(box)
    return boxes


def _rejected(trace: Projection | None, reason: str) -> None:
    if trace is not None:
        trace.reject(reason)
    return None


def predict_landing(
    body: MovableEntity,
    vx: float,
    vy: float,
    dangers: list[pygame.Rect | pygame.FRect],
    death_border: float,
    trace: Projection | None = None,
) -> Landing | None:
    probe = _Probe(body, vx, vy)
    airborne = False
    for tick in range(1, EnemyJump.MAX_FLIGHT_TICKS + 1):
        previous = probe.hitbox.copy()
        rising = probe.velocity.y < 0.0
        probe.velocity.x = vx
        move_entity(probe, Simulation.TICK_DURATION)
        box = probe.hitbox
        if trace is not None:
            trace.path.append(box.midbottom)
        if probe.crushed or (rising and probe.velocity.y == 0.0 and box.top >= previous.top):
            _rejected(trace, "crushed" if probe.crushed else "ceiling")
            return None
        if death_border > 0 and box.top > death_border:
            _rejected(trace, "death border")
            return None
        if box.bottom - body.hitbox.bottom > EnemyJump.DROP_SEEK_PX:
            _rejected(trace, "excessive drop")
            return None
        if dangers and previous.union(box).collidelist(dangers) >= 0:
            _rejected(trace, "danger")
            return None
        if not probe.on_surface["floor"] or probe.velocity.y < 0:
            airborne = True
        elif airborne:
            return _touchdown(probe, dangers, tick, trace)
        elif vy < 0 or box.x == previous.x:
            _rejected(trace, "blocked")
            return None
    _rejected(trace, "flight limit")
    return None


def _touchdown(
    probe: _Probe, dangers: list[pygame.Rect | pygame.FRect], tick: int, trace: Projection | None
) -> Landing | None:
    box = probe.hitbox
    if not probe.supported():
        _rejected(trace, "no support")
        return None
    if box.move(0, 2).collidelist(dangers) >= 0:
        _rejected(trace, "unsafe landing")
        return None
    return Landing(box.centerx, box.bottom, tick)
