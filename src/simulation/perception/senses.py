"""The senses: one class per way of perceiving the world.

Sight and hearing are the two shipped senses. Each reads a fighter and a
:class:`SenseWorld` -- what the tick offers: the target, the walls, the noises
-- and reports what it found. Adding a sense is adding a class and registering
it, not editing the perception system.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import NamedTuple, Protocol, cast

import pygame

from src.simulation.perception.geometry import (
    coffin_half_angle,
    distance_falloff,
    eye_point,
    facing_of,
    in_cone,
    line_is_clear,
    sample_points,
    segment_first_hit,
)
from src.simulation.perception.model import (
    Perceiver,
    PerceptionConfig,
    SightResult,
    Target,
)
from src.simulation.perception.signal import Modality, Signal, outranks
from src.simulation.perception.sound_path import path_length
from src.simulation.physics.spatial_hash import SpatialHash, collider_box
from src.simulation.settings import AI
from src.simulation.settings import Perception as PerceptionSettings


class SenseOutput(NamedTuple):
    """What one sense found this tick, and what it cost in rays."""

    sight: SightResult = SightResult()
    noise: Signal | None = None
    rays: int = 0


@dataclass(frozen=True)
class SenseWorld:
    """The tick's inputs, shared by every sense of every perceiver."""

    targets: tuple[Target, ...] = ()
    spatial_hash: SpatialHash | None = None
    obstacles: Iterable[object] = ()
    noises: tuple[Signal, ...] = ()
    on_screen: Callable[[float, float], bool] | None = None
    concealment: float = 0.0
    config: PerceptionConfig = field(default_factory=PerceptionConfig)


class Sense(Protocol):
    """One way of perceiving: a modality and a function from world to percepts."""

    modality: Modality

    def perceive(self, perceiver: Perceiver, world: SenseWorld, budget: int) -> SenseOutput:
        """Look or listen once, spending at most ``budget`` occlusion rays."""


def collect_boxes(
    query: pygame.FRect,
    spatial_hash: SpatialHash | None,
    obstacles: Iterable[object],
    skip: tuple[object, ...],
) -> list[pygame.FRect]:
    """The colliders overlapping a world-space query box."""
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


def boxes_along_segment(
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
    return collect_boxes(query, spatial_hash, obstacles, skip)


class SightSense:
    """The vision cone: range, angle, occlusion and how much of the body shows."""

    modality = Modality.SIGHT

    def __init__(self, config: PerceptionConfig) -> None:
        self.config = config
        #: Rays cast so far, read by the budget test: the pass must stay bounded.
        self.rays = 0

    def perceive(self, perceiver: Perceiver, world: SenseWorld, budget: int) -> SenseOutput:
        """Find the best visible sample point."""
        sight, used = self._sight(perceiver, world, budget)
        self.rays += used
        return SenseOutput(sight=sight, rays=used)

    def _sight(
        self, perceiver: Perceiver, world: SenseWorld, budget: int
    ) -> tuple[SightResult, int]:
        """The best sample point over every target this eye can see."""
        if perceiver.vision_range <= 0.0 or world.concealment >= 1.0:
            return SightResult(), 0
        best = SightResult()
        blocked: SightResult | None = None
        used = 0
        for target in world.targets:
            result, cost = self._sight_one(perceiver, target, world, budget - used)
            used += cost
            if result.visible and result.strength > best.strength:
                best = result
            elif result.blocked and blocked is None:
                blocked = result
        if best.visible:
            return best, used
        return (blocked if blocked is not None else best), used

    def _sight_one(
        self, perceiver: Perceiver, target: Target, world: SenseWorld, budget: int
    ) -> tuple[SightResult, int]:
        """The best sample point this eye can see of one target, or nothing.

        Range and angle reject a point before any occlusion test, and the
        strength carries two zones and a distance slope, so a sighting at the
        very edge of the cone is a slow suspicion rather than a full alert.
        Concealment dims what is found and hides it entirely when complete.
        """
        concealment = world.concealment
        eye = eye_point(perceiver.hitbox)
        facing = facing_of(perceiver.facing_right, perceiver.gaze_pitch)
        half_angle = math.radians(perceiver.vision_fov_deg) / 2.0
        reach = self._reach(perceiver)
        points = sample_points(target.hitbox, target.low_stance)
        seen: list[tuple[float, float, float, float]] = []
        blocked = False
        blocker: tuple[float, float] | None = None
        used = 0
        for point in points:
            distance = math.hypot(point[0] - eye[0], point[1] - eye[1])
            if distance > reach:
                continue
            zone = self._zone_strength(perceiver, eye, facing, point, half_angle, distance, reach)
            if zone <= 0.0:
                continue
            clear, cost, hit = self._clear(
                eye,
                point,
                perceiver,
                target,
                world.spatial_hash,
                world.obstacles,
                budget - used,
            )
            used += cost
            if clear:
                seen.append((point[0], point[1], distance, zone))
                # Detail follows need: two clear points, or one at long range,
                # already settle it, and the third ray is not cast.
                if len(seen) >= 2 or distance > AI.DETAIL_DISTANCE_PX:
                    break
            else:
                blocked = True
                blocker = hit if blocker is None else hit
        best = self._best_seen(seen, len(points), reach, eye, concealment)
        if best.visible:
            return best, used
        if blocked:
            return SightResult(blocked=True, blocker=blocker), used
        return best, used

    @staticmethod
    def _reach(perceiver: Perceiver) -> float:
        """Sight reach, longer for a target already seen (Unreal's lose radius).

        Without the extra reach a target at the boundary alternates between seen
        and unseen every frame, which reads as a flickering, broken guard.
        """
        if perceiver.perception.visible:
            return perceiver.vision_range * PerceptionSettings.LOSE_RANGE_MULT
        return perceiver.vision_range

    def _best_seen(
        self,
        seen: list[tuple[float, float, float, float]],
        total_points: int,
        reach: float,
        eye: tuple[float, float],
        concealment: float = 0.0,
    ) -> SightResult:
        """Strongest visible point, weighted by the share of the body exposed.

        Only a point in the focused zone counts as confirmation; a peripheral
        or partly covered glimpse raises suspicion but cannot raise the alarm.
        Concealment scales the whole result down: half hidden is half seen.
        """
        fraction = len(seen) / total_points if total_points else 0.0
        exposure = (0.5 + 0.5 * fraction) * (1.0 - concealment)
        best = SightResult()
        for x, y, distance, zone in seen:
            strength = (
                zone
                * distance_falloff(distance, reach, PerceptionSettings.EDGE_STRENGTH_FACTOR)
                * exposure
            )
            if strength > best.strength:
                best = SightResult(
                    True,
                    strength,
                    x,
                    y,
                    distance,
                    zone,
                    direction=1.0 if x >= eye[0] else -1.0,
                    confirm=zone >= 1.0,
                )
        return best

    def _zone_strength(
        self,
        perceiver: Perceiver,
        eye: tuple[float, float],
        facing: tuple[float, float],
        point: tuple[float, float],
        half_angle: float,
        distance: float,
        reach: float,
    ) -> float:
        """1 in the focused cone, a glance in the peripheral one, 0 outside.

        The cone narrows with distance: a cone's lateral width grows as it
        extends, which would make a far-off target in the corner of the eye as
        visible as one straight ahead at arm's length.
        """
        effective = coffin_half_angle(
            distance,
            reach,
            half_angle,
            PerceptionSettings.CONE_PEAK_RATIO,
            PerceptionSettings.FAR_CONE_RATIO,
        )
        if in_cone(
            eye,
            facing,
            point,
            reach,
            effective * PerceptionSettings.FOCUS_RATIO,
            perceiver.vision_close_radius,
        ):
            return 1.0
        if in_cone(eye, facing, point, reach, effective, perceiver.vision_close_radius):
            return self.config.peripheral_strength
        return 0.0

    def _clear(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        perceiver: Perceiver,
        target: Target,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        budget: int,
    ) -> tuple[bool, int, tuple[float, float] | None]:
        """Whether the segment is unobstructed, its ray cost, and where it hit.

        Past the ray budget the check is skipped rather than refused: a crowded
        frame loses precision, never sight altogether.
        """
        if not perceiver.vision_occluded or budget <= 0:
            return True, 0, None
        boxes = boxes_along_segment(start, end, spatial_hash, obstacles, (perceiver, target))
        fraction = segment_first_hit(start, end, boxes)
        if fraction is None:
            return True, 1, None
        return (
            False,
            1,
            (start[0] + (end[0] - start[0]) * fraction, start[1] + (end[1] - start[1]) * fraction),
        )


class HearingSense:
    """The ear: range, wall attenuation, walkable pathing, off-screen damping."""

    modality = Modality.HEARING

    def __init__(self, config: PerceptionConfig) -> None:
        self.config = config

    def perceive(self, perceiver: Perceiver, world: SenseWorld, budget: int) -> SenseOutput:
        """Pick the most pressing sound this ear can hear."""
        noise, used = self._heard(perceiver, world, budget)
        return SenseOutput(noise=noise, rays=used)

    def _heard(
        self, perceiver: Perceiver, world: SenseWorld, budget: int
    ) -> tuple[Signal | None, int]:
        noises = world.noises
        if perceiver.hearing_range <= 0.0 or not noises:
            return None, 0
        ear = (perceiver.hitbox.centerx, perceiver.hitbox.centery)
        on_screen = world.on_screen
        off_screen = on_screen is not None and not on_screen(ear[0], ear[1])
        best: Signal | None = None
        best_distance = math.inf
        used = 0
        for noise in noises:
            reach = perceiver.hearing_range * max(0.0, noise.intensity)
            if off_screen and noise.priority == 0:
                reach *= AI.OFF_SCREEN_HEARING_FACTOR
            if reach <= 0.0:
                continue
            distance = math.hypot(noise.x - ear[0], noise.y - ear[1])
            if distance > reach:
                continue
            if budget - used > 0 and distance > 0.0:
                used += 1
                boxes = boxes_along_segment(
                    ear, (noise.x, noise.y), world.spatial_hash, world.obstacles, (perceiver,)
                )
                reach = self._after_walls(reach, ear, noise, distance, boxes)
            if distance <= reach and outranks(noise, distance, best, best_distance):
                best, best_distance = noise, distance
        return best, used

    def _after_walls(
        self,
        reach: float,
        ear: tuple[float, float],
        noise: Signal,
        distance: float,
        boxes: list[pygame.FRect],
    ) -> float:
        """What is left of a sound's reach once the walls between are counted.

        An unblocked sound is untouched. A blocked one is at least attenuated,
        and when the walkable path around the walls can be measured, it is
        scored by how much longer that path is than the straight line -- a
        sound round a thin corner stays loud, one at the end of a corridor
        fades. A sealed-off sound keeps the plain attenuation rather than
        going silent, so a closed door is muffled, not deaf.
        """
        if line_is_clear(ear, (noise.x, noise.y), boxes):
            return reach
        factor = self.config.wall_attenuation
        if self.config.path_hearing:
            path = path_length(ear, (noise.x, noise.y), boxes, PerceptionSettings.PATH_CELL_SIZE_PX)
            if path is not None and path > 0.0:
                factor = max(factor, min(1.0, distance / path))
        return reach * factor
