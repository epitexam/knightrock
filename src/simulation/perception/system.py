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
from typing import cast

import pygame

from src.simulation.perception.alerts import AlertBoard
from src.simulation.perception.awareness import AwarenessConfig, Phase, phase
from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.blackboard import WorldBlackboard
from src.simulation.perception.geometry import (
    BoxIndex,
    center,
    coffin_half_angle,
    eye_point,
    facing_of,
    in_cone,
    line_is_clear,
)
from src.simulation.perception.interests import InterestBoard
from src.simulation.perception.model import (
    Noise,
    Perceiver,
    PerceptionConfig,
    PerceptionState,
    SightResult,
    Stimulus,
    Target,
    mark_tier,
    remember_stimulus,
    step_perception,
)
from src.simulation.perception.senses import (
    HearingSense,
    Sense,
    SenseWorld,
    SightSense,
    collect_boxes,
)
from src.simulation.perception.signal import Modality, Signal, SignalBoard
from src.simulation.physics.spatial_hash import SpatialHash
from src.simulation.settings import Perception as PerceptionSettings


def _as_targets(value: Target | Iterable[Target] | None) -> tuple[Target, ...]:
    """Normalize the one-or-many target argument.

    A single target is the common case and stays accepted; a list or tuple is
    the multi-source form. No runtime protocol check -- a Target is never a
    list, so the shape is enough to tell them apart.
    """
    if value is None:
        return ()
    if isinstance(value, Iterable):
        return tuple(value)
    return (cast(Target, value),)


class NoiseQueue:
    """Sounds emitted during a tick, as signals on the hearing channel.

    Producers keep the ergonomic ``Noise`` API; from here on the queue speaks
    the world's one signal vocabulary, so hearing -- and any future sense --
    reads the same shape. Holding sounds until the next tick makes the cost of
    an action independent of where it happened in the system order.
    """

    def __init__(self, board: SignalBoard | None = None) -> None:
        self._board = board if board is not None else SignalBoard()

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
        return self._board.take(Modality.HEARING)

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
        #: What the AI side of the world remembers, saved and restored as one.
        self.blackboard = WorldBlackboard()
        self._noise_queue = NoiseQueue(self.blackboard.signals)
        #: The senses this pass runs, in order. Registering a new one here --
        #: or overriding this tuple -- is how a modality is added.
        self.senses: tuple[Sense, ...] = (SightSense(self.config), HearingSense(self.config))

    @property
    def noise_queue(self) -> NoiseQueue:
        """The queue producers use to announce gameplay sounds."""
        return self._noise_queue

    @property
    def alert_board(self) -> AlertBoard:
        """The encounter's mood and phase ladder."""
        return self.blackboard.alert

    @property
    def belief_map(self) -> BeliefMap:
        """Where the player probably is, shared by every guard."""
        return self.blackboard.belief

    @property
    def interest_board(self) -> InterestBoard:
        """Noticed things in the world each guard must see for itself."""
        return self.blackboard.interests

    def process(
        self,
        delta_time: float,
        perceivers: Iterable[Perceiver],
        target: Target | Iterable[Target] | None,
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
        targets = _as_targets(target)
        world = SenseWorld(
            targets=targets,
            spatial_hash=spatial_hash,
            obstacles=obstacles,
            noises=self._noise_queue.drain(),
            on_screen=on_screen,
            concealment=concealment,
            config=self.config,
        )
        self.interest_board.age(delta_time)
        watchers = list(perceivers)
        for perceiver in watchers:
            # A budget per enemy, not shared: with one pool the last guards of a
            # crowd silently lost their occlusion test and saw through walls.
            sight, noise = self._perceive(perceiver, world, self.config.max_raycasts_per_tick)
            if sight.visible:
                self._update_belief(perceiver, sight, spatial_hash, obstacles, targets)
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

    def _perceive(
        self, perceiver: Perceiver, world: SenseWorld, budget: int
    ) -> tuple[SightResult, Signal | None]:
        """Run every registered sense in order, sharing one occlusion budget."""
        sight = SightResult()
        noise: Signal | None = None
        for sense in self.senses:
            if sense.modality.value not in perceiver.senses:
                continue  # the type does not have this sense at all
            output = sense.perceive(perceiver, world, budget)
            budget -= output.rays
            if output.sight.visible or output.sight.blocked:
                sight = output.sight
            if output.noise is not None:
                noise = output.noise
        return sight, noise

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
                    modality=Modality.TEAM,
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
        boxes = collect_boxes(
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
        targets: tuple[Target, ...],
    ) -> None:
        """A guard that sees the target clears what it sees and re-seeds it.

        The whole vision circle is queried once for possible walls, so every
        candidate cell is tested against the same superset instead of a fresh
        search per cell.
        """
        if not PerceptionSettings.BELIEF_ENABLED:
            return
        eye = eye_point(perceiver.hitbox)
        facing = facing_of(perceiver.facing_right, perceiver.gaze_pitch)
        half = math.radians(perceiver.vision_fov_deg) / 2.0
        skip: tuple[object, ...] = (perceiver, *targets)
        boxes = collect_boxes(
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
        facing = facing_of(perceiver.facing_right, perceiver.gaze_pitch)
        half = math.radians(perceiver.vision_fov_deg) / 2.0
        index = BoxIndex(
            collect_boxes(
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
        hints.sight_origin = eye_point(perceiver.hitbox)
        hints.sight_point = (sight.target_x, sight.target_y) if sight.visible else sight.blocker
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
