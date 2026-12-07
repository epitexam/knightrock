"""The perception of one fighter, and the pure step that advances it.

Every field is a plain scalar so the whole state can travel through
``EntitySnapshot.extra`` and through the rollback dedup token without an adapter.
``step_perception`` never reads the world: sight and noise are handed to it by
the system, which is what makes the awareness rules testable with a fake world.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from src.simulation.perception.awareness import AwarenessConfig, Phase, phase, step
from src.simulation.settings import Perception as PerceptionSettings


@dataclass(frozen=True)
class Noise:
    """A gameplay sound, not an audio cue.

    ``source_id`` is only a label for diagnostics; the queue never keys state by
    it, because ``IdFactory`` is not rewound with the rest of the level.
    """

    x: float
    y: float
    loudness: float
    kind: str
    source_id: int | None = None
    #: Higher wins when several noises compete for one guard's attention;
    #: a gunshot should outrank a footstep.
    priority: int = 0
    #: How long the sound goes on. A walking fighter emits one event per
    #: stride, so a duration keeps a continuous sound audible between them.
    duration_s: float = 0.0


class NoiseSink(Protocol):
    """Where a gameplay action announces a sound without knowing the AI."""

    def emit(self, noise: Noise) -> None:
        """Record one sound for the next perception step."""


@dataclass(frozen=True)
class SightResult:
    """What one sight test found, with strength in [0, 1].

    ``zone`` is which cone the best point sat in (1 focused, less peripheral),
    and ``blocked``/``blocker`` say whether a wall stopped it and where, for the
    debug overlay. None of these three feeds a decision.
    """

    visible: bool = False
    strength: float = 0.0
    target_x: float = 0.0
    target_y: float = 0.0
    distance: float = 0.0
    zone: float = 0.0
    blocked: bool = False
    blocker: tuple[float, float] | None = None


@dataclass
class PerceptionState:
    """Everything a fighter remembers about the world, as scalars."""

    visible: bool = False
    awareness: float = 0.0
    phase: Phase = Phase.UNAWARE
    last_known_x: float = 0.0
    last_known_y: float = 0.0
    has_last_known: bool = False
    since_seen: float = -1.0
    heard_x: float = 0.0
    heard_y: float = 0.0
    heard_kind: str = ""
    heard_loudness: float = 0.0
    since_heard: float = -1.0
    #: Seconds left in which certainty is held above the caution floor.
    caution_timer: float = 0.0
    #: How much the memory of the last known position is still trusted, from
    #: 1 on the tick it was seen to 0 when it is forgotten.
    memory_confidence: float = 0.0
    #: Read-out of the last sight test, for the debug overlay only. A rule
    #: never branches on these; they explain the decision after the fact.
    last_distance: float = 0.0
    last_zone: float = 0.0
    last_blocked: bool = False
    blocker_x: float = 0.0
    blocker_y: float = 0.0


def _sight_step(
    state: PerceptionState,
    sight: SightResult,
    memory_duration_s: float,
    lose_grace_s: float,
    delta_time: float,
) -> tuple[PerceptionState, float]:
    """Apply one sight result: refresh, grace, or age the memory."""
    result = replace(state)
    if sight.visible:
        result.visible = True
        result.last_known_x = sight.target_x
        result.last_known_y = sight.target_y
        result.has_last_known = True
        result.memory_confidence = 1.0
        result.since_seen = 0.0
        return result, sight.strength

    aged = state.since_seen + delta_time if state.since_seen >= 0.0 else delta_time
    result.since_seen = aged
    # Grace: one occluded frame at a railing or a door frame must not flip a
    # chase into a search. The target stays "visible" for a moment, but feeds
    # no certainty, so the guard does not get wiser for it.
    result.visible = state.visible and aged <= lose_grace_s
    # The memory fades instead of vanishing: a position seen long ago is a weaker
    # reason to search than one seen a moment ago, and the field makes that
    # visible to the decision and to the overlay. A guard that never saw
    # anything has no memory to age.
    if state.has_last_known:
        confidence = 1.0 - aged / memory_duration_s if memory_duration_s > 0.0 else 0.0
        result.memory_confidence = max(0.0, confidence)
        result.has_last_known = result.memory_confidence > 0.0
    else:
        result.memory_confidence = 0.0
        result.has_last_known = False
    return result, 0.0


def step_perception(
    state: PerceptionState,
    sight: SightResult,
    noise: Noise | None,
    config: AwarenessConfig,
    delta_time: float,
    memory_duration_s: float = PerceptionSettings.MEMORY_DURATION_S,
    lose_grace_s: float = PerceptionSettings.LOSE_GRACE_S,
    caution_floor: float = PerceptionSettings.CAUTION_FLOOR,
    caution_duration_s: float = PerceptionSettings.CAUTION_DURATION_S,
) -> PerceptionState:
    """Fold one tick of sight and one optional noise into a new state.

    Seeing refreshes the last known position; losing sight ages it until the
    memory expires. A noise keeps its own age, so an enemy can investigate a
    sound without briefly knowing where the player is. The strength that drives
    awareness is the strongest of what was seen and what was heard, and an
    alert leaves a caution floor behind so certainty comes down in steps.
    """
    if delta_time <= 0.0:
        return state
    result, strength = _sight_step(state, sight, memory_duration_s, lose_grace_s, delta_time)

    if noise is not None:
        result.heard_x = noise.x
        result.heard_y = noise.y
        result.heard_kind = noise.kind
        result.heard_loudness = noise.loudness
        result.since_heard = 0.0
        strength = max(
            strength, min(1.0, noise.loudness * PerceptionSettings.NOISE_AWARENESS_SCALE)
        )
    elif state.since_heard >= 0.0:
        result.since_heard = state.since_heard + delta_time

    awareness = step(state.awareness, strength, config, delta_time)
    # Being at the peak (now or on the way down from it) re-arms the floor, so
    # the guard stays wary for a full window after the last alert instead of
    # forgetting the instant the gauge starts to fall.
    if state.awareness >= config.alert_at or awareness >= config.alert_at:
        result.caution_timer = caution_duration_s
    elif result.caution_timer > 0.0:
        result.caution_timer = max(0.0, result.caution_timer - delta_time)
        awareness = max(awareness, caution_floor)
    result.awareness = awareness
    result.phase = phase(result.awareness, config, state.phase)
    return result
