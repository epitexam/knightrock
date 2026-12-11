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
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol, cast

import pygame

from src.shared.render_hints import RenderHints
from src.simulation.perception.alerts import AlertBoard
from src.simulation.perception.awareness import AwarenessConfig, Phase, phase
from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.geometry import (
    BoxIndex,
    coffin_half_angle,
    distance_falloff,
    eye_point,
    in_cone,
    line_is_clear,
    sample_points,
    segment_first_hit,
)
from src.simulation.perception.interests import InterestBoard
from src.simulation.perception.model import (
    Noise,
    PerceptionState,
    SightResult,
    Stimulus,
    mark_tier,
    remember_stimulus,
    step_perception,
)
from src.simulation.perception.signal import Modality, Signal, SignalBoard
from src.simulation.perception.sound_path import path_length
from src.simulation.physics.spatial_hash import SpatialHash, collider_box
from src.simulation.settings import AI
from src.simulation.settings import Perception as PerceptionSettings


class Perceiver(Protocol):
    """The slice of a fighter the perception pass reads."""

    hitbox: pygame.FRect
    render_hints: RenderHints
    facing_right: bool
    #: Up is positive, in radians; 0 is level. Only sight uses it.
    gaze_pitch: float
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
    """The few rules a caller may override at runtime.

    Everything else is read straight from :class:`settings.Perception`, the one
    tuning table: a mirrored field here would agree with it only until someone
    edited one of the two.
    """

    awareness: AwarenessConfig = field(default_factory=AwarenessConfig)
    peripheral_strength: float = PerceptionSettings.PERIPHERAL_STRENGTH
    wall_attenuation: float = PerceptionSettings.WALL_ATTENUATION
    max_raycasts_per_tick: int = PerceptionSettings.MAX_RAYCASTS_PER_TICK
    #: Measure hearing around walls instead of just attenuating across them.
    path_hearing: bool = True


class NoiseQueue:
    """Sounds emitted during a tick, as signals on the hearing channel.

    Producers keep the ergonomic ``Noise`` API; from here on the queue speaks
    the world's one signal vocabulary, so hearing -- and any future sense --
    reads the same shape. Holding sounds until the next tick makes the cost of
    an action independent of where it happened in the system order.
    """

    def __init__(self) -> None:
        self._board = SignalBoard()

    def emit(self, noise: Noise) -> None:
        """Record a noise for the next perception step."""
        self._board.emit(
            Signal(
                Modality.HEARING,
                noise.kind,
                noise.x,
                noise.y,
                noise.loudness,
                noise.priority,
                noise.source_id,
            )
        )

    def drain(self) -> tuple[Signal, ...]:
        """Take all pending sounds, leaving the queue empty."""
        return self._board.drain()

    def save_state(self) -> object:
        """Plain tuples, so a pending sound survives a rollback."""
        return self._board.save_state()

    def load_state(self, state: object) -> None:
        """Restore pending sounds; an unknown shape means an empty queue."""
        self._board.load_state(state)


class PerceptionSystem:
    """Write a fresh perception state on every fighter, once per tick."""

    def __init__(self, config: PerceptionConfig | None = None) -> None:
        self.config = config if config is not None else PerceptionConfig()
        self._noise_queue = NoiseQueue()
        #: The encounter's heat: armed by any guard in sight, released slowly.
        self.alert_board = AlertBoard()
        #: Where the player probably is, shared by every guard; a level state
        #: restored by a rollback like the noise queue.
        self.belief_map = BeliefMap()
        #: Noticed things in the world -- corpses, broken objects -- that each
        #: guard has to see for itself before it cares.
        self.interest_board = InterestBoard()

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
        on_screen: Callable[[float, float], bool] | None = None,
        concealment: float = 0.0,
    ) -> None:
        """Step every perceiver's perception. A frozen tick changes nothing.

        ``on_screen`` answers whether a world point is inside the view; it is
        optional because a headless tick has no view, and the rule it enables
        only ever lowers what a guard hears. ``concealment`` is how much of the
        target is inside a hiding zone: it dims sight, never hearing.
        """
        if delta_time <= 0.0:
            return
        noises = self._noise_queue.drain()
        self.interest_board.age(delta_time)
        watchers = list(perceivers)
        for perceiver in watchers:
            # A budget per enemy, not shared: with one pool the last guards of a
            # crowd silently lost their occlusion test and saw through walls.
            budget = self.config.max_raycasts_per_tick
            sight, used = self._sight(
                perceiver, target, spatial_hash, obstacles, budget, concealment
            )
            budget -= used
            if sight.visible:
                self._update_belief(perceiver, sight, spatial_hash, obstacles, target)
            noise, _ = self._heard(perceiver, noises, spatial_hash, obstacles, budget, on_screen)
            perceiver.perception = self._with_readout(
                perceiver,
                sight,
                noise,
                self.config.awareness,
                delta_time,
                PerceptionSettings.MEMORY_DURATION_S,
                PerceptionSettings.LOSE_GRACE_S,
                PerceptionSettings.CAUTION_FLOOR,
                PerceptionSettings.CAUTION_DURATION_S,
                self._interests(perceiver, spatial_hash, obstacles),
            )
        if PerceptionSettings.BELIEF_ENABLED:
            self.belief_map.advance(delta_time)
        self._share_alerts(watchers, spatial_hash, obstacles)
        self.alert_board.advance(
            delta_time,
            any(watcher.perception.phase is Phase.ALERT for watcher in watchers),
        )

    def _share_alerts(
        self,
        watchers: list[Perceiver],
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
    ) -> None:
        """An alerted guard raises its neighbours' suspicion, never their sight.

        One pass reads who is alerted, a second writes, so the result does not
        depend on the order the roster happens to be in. The ally gets a capped
        awareness and a team stimulus at the remembered position: it turns and
        looks, but it has not seen the player. A wall stops the shout.
        """
        alerted = [
            watcher
            for watcher in watchers
            if watcher.perception.phase is Phase.ALERT and watcher.perception.visible
        ]
        if not alerted:
            return
        for watcher in watchers:
            if watcher.perception.phase is Phase.ALERT:
                continue
            source = next(
                (
                    other
                    for other in alerted
                    if other is not watcher
                    and self._can_alert(other, watcher, spatial_hash, obstacles)
                ),
                None,
            )
            if source is None:
                continue
            perception = watcher.perception
            perception.awareness = max(perception.awareness, PerceptionSettings.TEAM_ALERT_FLOOR)
            perception.phase = phase(perception.awareness, self.config.awareness, perception.phase)
            perception.stimuli = remember_stimulus(
                perception.stimuli,
                Stimulus(
                    "team",
                    source.perception.last_known_x,
                    source.perception.last_known_y,
                    1,
                    PerceptionSettings.TEAM_ALERT_FLOOR,
                ),
            )

    def _can_alert(
        self,
        source: Perceiver,
        target: Perceiver,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
    ) -> bool:
        """Whether the alert can travel: near enough, and not through a wall."""
        start = center(source.hitbox)
        end = center(target.hitbox)
        if math.dist(start, end) > PerceptionSettings.TEAM_ALERT_RADIUS_PX:
            return False
        if spatial_hash is None and not obstacles:
            return True
        boxes = self._collect(
            pygame.FRect(
                min(start[0], end[0]),
                min(start[1], end[1]),
                abs(end[0] - start[0]),
                abs(end[1] - start[1]),
            ),
            spatial_hash,
            obstacles,
            (source, target),
        )
        return line_is_clear(start, end, boxes)

    def _update_belief(
        self,
        perceiver: Perceiver,
        sight: SightResult,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        target: Target | None,
    ) -> None:
        """A guard that sees the target clears what it sees and re-seeds it.

        The whole vision circle is queried once for possible walls, so every
        candidate cell is tested against the same superset instead of a fresh
        search per cell.
        """
        if not PerceptionSettings.BELIEF_ENABLED:
            return
        eye = eye_point(perceiver.hitbox)
        facing = _facing(perceiver)
        half = math.radians(perceiver.vision_fov_deg) / 2.0
        skip: tuple[object, ...] = (perceiver,) if target is None else (perceiver, target)
        boxes = self._collect(
            pygame.FRect(
                eye[0] - perceiver.vision_range,
                eye[1] - perceiver.vision_range,
                perceiver.vision_range * 2.0,
                perceiver.vision_range * 2.0,
            ),
            spatial_hash,
            obstacles,
            skip,
        )
        self.belief_map.wipe(
            self.belief_map.visible_from(eye, facing, half, perceiver.vision_range, BoxIndex(boxes))
        )
        self.belief_map.seed(sight.target_x, sight.target_y)

    def _interests(
        self,
        perceiver: Perceiver,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
    ) -> tuple[Stimulus, ...]:
        """World interests this guard can actually see, as stimuli.

        Empty most of the time, and when not, the whole vision circle is
        indexed once so each interest costs a handful of slab tests.
        """
        board = self.interest_board
        if board.is_empty() or perceiver.vision_range <= 0.0:
            return ()
        eye = eye_point(perceiver.hitbox)
        facing = _facing(perceiver)
        half = math.radians(perceiver.vision_fov_deg) / 2.0
        index = BoxIndex(
            self._collect(
                pygame.FRect(
                    eye[0] - perceiver.vision_range,
                    eye[1] - perceiver.vision_range,
                    perceiver.vision_range * 2.0,
                    perceiver.vision_range * 2.0,
                ),
                spatial_hash,
                obstacles,
                (perceiver,),
            )
        )
        found: list[Stimulus] = []
        for item in board.interests:
            point = (item.x, item.y)
            distance = math.dist(eye, point)
            effective = coffin_half_angle(
                distance,
                perceiver.vision_range,
                half,
                PerceptionSettings.CONE_PEAK_RATIO,
                PerceptionSettings.FAR_CONE_RATIO,
            )
            if not in_cone(
                eye,
                facing,
                point,
                perceiver.vision_range,
                effective,
                perceiver.vision_close_radius,
            ):
                continue
            if not line_is_clear(eye, point, index.near(eye, point)):
                continue
            found.append(Stimulus(item.kind, item.x, item.y, item.priority, item.strength))
        return tuple(found)

    @staticmethod
    def _with_readout(
        perceiver: Perceiver,
        sight: SightResult,
        noise: Signal | None,
        config: AwarenessConfig,
        delta_time: float,
        memory_duration_s: float,
        lose_grace_s: float,
        caution_floor: float,
        caution_duration_s: float,
        extra_stimuli: tuple[Stimulus, ...] = (),
    ) -> PerceptionState:
        """Advance the state, then record what the eye reported for the overlay.

        The read-out goes to ``RenderHints``, which is presentation-only and
        outside the rollback snapshot: a debug number is not simulation state.
        """
        updated = step_perception(
            perceiver.perception,
            sight,
            noise,
            config,
            delta_time,
            memory_duration_s,
            lose_grace_s,
            caution_floor,
            caution_duration_s,
            extra_stimuli,
        )
        hints = perceiver.render_hints
        hints.perception_distance = sight.distance
        hints.perception_zone = sight.zone
        hints.perception_blocked = sight.blocked
        hints.perception_blocker = sight.blocker
        # Only a *rising* tier pops a mark: a guard that stays suspicious does
        # not keep a ? over its head, and a guard calming down says nothing.
        old_tier = mark_tier(perceiver.perception.awareness, config)
        new_tier = mark_tier(updated.awareness, config)
        if updated.awareness > perceiver.perception.awareness and new_tier != old_tier and new_tier:
            hints.pop_mark(new_tier, PerceptionSettings.MARK_DURATION_S)
        return updated

    def _sight(
        self,
        perceiver: Perceiver,
        target: Target | None,
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        budget: int,
        concealment: float = 0.0,
    ) -> tuple[SightResult, int]:
        """The best sample point this eye can see, or nothing.

        Range and angle reject a point before any occlusion test, and the
        strength carries two zones and a distance slope, so a sighting at the
        very edge of the cone is a slow suspicion rather than a full alert.
        Concealment dims what is found and hides it entirely when complete.
        """
        if target is None or perceiver.vision_range <= 0.0 or concealment >= 1.0:
            return SightResult(), 0
        eye = eye_point(perceiver.hitbox)
        facing = _facing(perceiver)
        half_angle = math.radians(perceiver.vision_fov_deg) / 2.0
        reach = self._reach(perceiver)
        points = sample_points(target.hitbox)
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
                eye, point, perceiver, target, spatial_hash, obstacles, budget - used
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
        boxes = self._boxes(start, end, spatial_hash, obstacles, (perceiver, target))
        fraction = segment_first_hit(start, end, boxes)
        if fraction is None:
            return True, 1, None
        return (
            False,
            1,
            (start[0] + (end[0] - start[0]) * fraction, start[1] + (end[1] - start[1]) * fraction),
        )

    def _heard(
        self,
        perceiver: Perceiver,
        noises: tuple[Signal, ...],
        spatial_hash: SpatialHash | None,
        obstacles: Iterable[object],
        budget: int,
        on_screen: Callable[[float, float], bool] | None = None,
    ) -> tuple[Signal | None, int]:
        if perceiver.hearing_range <= 0.0 or not noises:
            return None, 0
        ear = center(perceiver.hitbox)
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
                boxes = self._boxes(ear, (noise.x, noise.y), spatial_hash, obstacles, (perceiver,))
                reach = self._after_walls(reach, ear, noise, distance, boxes)
            if distance <= reach and _outranks(noise, distance, best, best_distance):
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
        return self._collect(query, spatial_hash, obstacles, skip)

    def _collect(
        self,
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
        # Present so the level can register and wire them without a special case.
        self.interest_board = InterestBoard()
        self.alert_board = AlertBoard()

    def process(
        self,
        delta_time: float,
        perceivers: Iterable[Perceiver],
        target: Target | None,
        spatial_hash: SpatialHash | None = None,
        obstacles: Iterable[object] = (),
        on_screen: Callable[[float, float], bool] | None = None,
        concealment: float = 0.0,
    ) -> None:
        """No-op with the same shape as the real stage."""


def _facing(perceiver: Perceiver) -> tuple[float, float]:
    """Unit gaze direction: the facing, tilted by the pitch.

    Screen y grows downward, so a positive pitch (looking up) is a negative y.
    """
    side = 1.0 if perceiver.facing_right else -1.0
    pitch = perceiver.gaze_pitch
    return (side * math.cos(pitch), -math.sin(pitch))


def _outranks(
    noise: Signal,
    distance: float,
    best: Signal | None,
    best_distance: float,
) -> bool:
    """Whether a heard sound is a better candidate than the one held.

    Priority first -- a gunshot beats a footstep however close the footstep is
    -- then the nearest of equal priority.
    """
    if best is None:
        return True
    if noise.priority != best.priority:
        return noise.priority > best.priority
    return distance < best_distance


def center(box: pygame.Rect | pygame.FRect) -> tuple[float, float]:
    """The eye/ear point of a fighter: the centre of its hitbox."""
    return (box.centerx, box.centery)
