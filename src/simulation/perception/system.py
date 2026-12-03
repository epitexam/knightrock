"""The per-tick perception pass and the queue of gameplay noises.

One system writes every fighter's :class:`~src.simulation.perception.model.PerceptionState`
before the AI reads it, the same shape as an engine's ``PreUpdate``. It owns no
randomness and no clock: sight, hearing and awareness all come from the tick's
``delta_time`` and the geometry handed in here.

Line-of-sight uses the level's spatial hash when one was injected and a linear
scan of ``obstacles`` otherwise. Occlusion rays are budgeted per tick so a crowd
of guards cannot turn one frame into a long chain of segment tests.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Protocol, cast

import pygame

from src.simulation.perception.awareness import AwarenessConfig
from src.simulation.perception.geometry import in_cone, line_is_clear
from src.simulation.perception.model import (
    Noise,
    PerceptionState,
    SightResult,
    step_perception,
)
from src.simulation.physics.spatial_hash import SpatialHash, collider_box
from src.simulation.settings import Perception as PerceptionSettings


class Perceiver(Protocol):
    """The slice of a fighter the perception pass reads."""

    hitbox: pygame.FRect
    facing_right: bool
    vision_range: float
    vision_fov_deg: float
    vision_close_radius: float
    vision_occluded: bool
    hearing_range: float
    perception: PerceptionState


class Target(Protocol):
    """A sight target: any fighter with a hitbox."""

    hitbox: pygame.FRect


@dataclass(frozen=True)
class PerceptionConfig:
    """Global rules of the pass; per-type range and angle live on the perceiver."""

    awareness: AwarenessConfig = field(default_factory=AwarenessConfig)
    peripheral_strength: float = PerceptionSettings.PERIPHERAL_STRENGTH
    wall_attenuation: float = PerceptionSettings.WALL_ATTENUATION
    max_raycasts_per_tick: int = PerceptionSettings.MAX_RAYCASTS_PER_TICK
    memory_duration_s: float = PerceptionSettings.MEMORY_DURATION_S


class NoiseQueue:
    """FIFO of sounds emitted during a tick, drained at the start of the next.

    Holding sounds until the next tick makes the cost of an action independent
    of where the action happened in the system order: an attack always makes the
    same noise whether it resolves before or after the perception stage.
    """

    def __init__(self) -> None:
        self._pending: list[Noise] = []

    def emit(self, noise: Noise) -> None:
        """Record a noise for the next perception step."""
        self._pending.append(noise)

    def drain(self) -> tuple[Noise, ...]:
        """Take all pending noises, leaving the queue empty."""
        pending = tuple(self._pending)
        self._pending.clear()
        return pending

    def save_state(self) -> object:
        """A plain tuple, so a pending sound survives a rollback."""
        return tuple(self._pending)

    def load_state(self, state: object) -> None:
        """Restore pending sounds; an unknown shape means an empty queue."""
        if isinstance(state, tuple):
            self._pending = [cast(Noise, noise) for noise in state]
        else:
            self._pending = []


class PerceptionSystem:
    """Write a fresh perception state on every fighter, once per tick."""

    def __init__(self, config: PerceptionConfig | None = None) -> None:
        self.config = config if config is not None else PerceptionConfig()
        self._noise_queue = NoiseQueue()

    @property
    def noise_queue(self) -> NoiseQueue:
        """The queue producers use to announce gameplay sounds."""
        return self._noise_queue

    def process(
        self,
        delta_time: float,
        perceivers: Iterable[Perceiver],
        target: Target | None,
        spatial_hash: SpatialHash | None = None,
        obstacles: Iterable[object] = (),
    ) -> None:
        """Step every perceiver's perception. A frozen tick changes nothing."""
        if delta_time <= 0.0:
            return
        noises = self._noise_queue.drain()
        budget = self.config.max_raycasts_per_tick
        for perceiver in perceivers:
            sight, used = self._sight(perceiver, target, spatial_hash, obstacles, budget)
            budget -= used
            noise, used = self._heard(perceiver, noises, spatial_hash, obstacles, budget)
            budget -= used
            perceiver.perception = step_perception(
                perceiver.perception,
                sight,
                noise,
                self.config.awareness,
                delta_time,
                self.config.memory_duration_s,
            )

    def _sight(
        self,
        perceiver: Perceiver,
        target: Target | None,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        budget: int,
    ) -> tuple[SightResult, int]:
        if target is None or perceiver.vision_range <= 0.0:
            return SightResult(), 0
        eye = center(perceiver.hitbox)
        seen = center(target.hitbox)
        distance = math.hypot(seen[0] - eye[0], seen[1] - eye[1])
        if distance > perceiver.vision_range:
            return SightResult(), 0
        facing = (1.0, 0.0) if perceiver.facing_right else (-1.0, 0.0)
        half_angle = math.radians(perceiver.vision_fov_deg) / 2.0
        in_front = in_cone(
            eye,
            facing,
            seen,
            perceiver.vision_range,
            half_angle,
            perceiver.vision_close_radius,
        )
        strength = 1.0 if in_front else self.config.peripheral_strength
        if not perceiver.vision_occluded:
            return SightResult(True, strength, seen[0], seen[1], distance), 0
        if budget <= 0:
            return SightResult(True, strength, seen[0], seen[1], distance), 0
        boxes = self._boxes(eye, seen, spatial_hash, obstacles, (perceiver, target))
        if not line_is_clear(eye, seen, boxes):
            return SightResult(), 1
        return SightResult(True, strength, seen[0], seen[1], distance), 1

    def _heard(
        self,
        perceiver: Perceiver,
        noises: tuple[Noise, ...],
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        budget: int,
    ) -> tuple[Noise | None, int]:
        if perceiver.hearing_range <= 0.0 or not noises:
            return None, 0
        ear = center(perceiver.hitbox)
        best: Noise | None = None
        best_distance = math.inf
        used = 0
        for noise in noises:
            reach = perceiver.hearing_range * max(0.0, noise.loudness)
            if reach <= 0.0:
                continue
            distance = math.hypot(noise.x - ear[0], noise.y - ear[1])
            if distance > reach:
                continue
            if budget - used > 0 and distance > 0.0:
                used += 1
                boxes = self._boxes(ear, (noise.x, noise.y), spatial_hash, obstacles, (perceiver,))
                if not line_is_clear(ear, (noise.x, noise.y), boxes):
                    reach *= self.config.wall_attenuation
            if distance <= reach and distance < best_distance:
                best, best_distance = noise, distance
        return best, used

    def _boxes(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        skip: tuple[object, ...],
    ) -> list[pygame.FRect]:
        """Possible blocking boxes along a segment, from grid or linear scan."""
        query = pygame.FRect(
            min(start[0], end[0]),
            min(start[1], end[1]),
            abs(end[0] - start[0]),
            abs(end[1] - start[1]),
        )
        if spatial_hash is not None:
            sprites: Iterable[object] = spatial_hash.get_nearby(query)
        else:
            margin = PerceptionSettings.OCCLUDER_QUERY_MARGIN_PX
            grown = query.inflate(margin * 2.0, margin * 2.0)
            sprites = [
                sprite
                for sprite in obstacles
                if (box := collider_box(sprite)) is not None and grown.colliderect(box)
            ]
        ignored = {id(sprite) for sprite in skip}
        boxes: list[pygame.FRect] = []
        for sprite in sprites:
            if id(sprite) in ignored:
                continue
            box = collider_box(sprite)
            if box is not None:
                boxes.append(cast(pygame.FRect, box))
        return boxes


class NullNoiseQueue:
    """A queue that accepts sounds and keeps none, for loops without AI."""

    def emit(self, noise: Noise) -> None:
        """Drop a noise: there is no perceiver to hear it."""

    def drain(self) -> tuple[Noise, ...]:
        """Nothing was kept."""
        return ()

    def save_state(self) -> object:
        """Nothing to restore."""
        return ()

    def load_state(self, state: object) -> None:
        """Ignored."""


class NullPerceptionSystem:
    """The stage a headless or combat-only loop uses when it has no enemies."""

    def __init__(self) -> None:
        self.noise_queue: NoiseQueue | NullNoiseQueue = NullNoiseQueue()

    def process(
        self,
        delta_time: float,
        perceivers: Iterable[Perceiver],
        target: Target | None,
        spatial_hash: SpatialHash | None = None,
        obstacles: Iterable[object] = (),
    ) -> None:
        """No-op with the same shape as the real stage."""


def center(box: pygame.Rect | pygame.FRect) -> tuple[float, float]:
    """The eye/ear point of a fighter: the centre of its hitbox."""
    return (box.centerx, box.centery)
