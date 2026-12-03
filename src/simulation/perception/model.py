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


class NoiseSink(Protocol):
    """Where a gameplay action announces a sound without knowing the AI."""

    def emit(self, noise: Noise) -> None:
        """Record one sound for the next perception step."""


@dataclass(frozen=True)
class SightResult:
    """What one sight test found, with strength in [0, 1]."""

    visible: bool = False
    strength: float = 0.0
    target_x: float = 0.0
    target_y: float = 0.0
    distance: float = 0.0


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


def step_perception(
    state: PerceptionState,
    sight: SightResult,
    noise: Noise | None,
    config: AwarenessConfig,
    delta_time: float,
    memory_duration_s: float = PerceptionSettings.MEMORY_DURATION_S,
) -> PerceptionState:
    """Fold one tick of sight and one optional noise into a new state.

    Seeing refreshes the last known position; losing sight ages it until the
    memory expires. A noise keeps its own age, so an enemy can investigate a
    sound without briefly knowing where the player is. The strength that drives
    awareness is the strongest of what was seen and what was heard.
    """
    if delta_time <= 0.0:
        return state
    result = replace(state)
    strength = 0.0

    if sight.visible:
        result.visible = True
        result.last_known_x = sight.target_x
        result.last_known_y = sight.target_y
        result.has_last_known = True
        result.since_seen = 0.0
        strength = sight.strength
    else:
        result.visible = False
        result.since_seen = state.since_seen + delta_time if state.since_seen >= 0.0 else delta_time
        if result.since_seen > memory_duration_s:
            result.has_last_known = False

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

    result.awareness = step(state.awareness, strength, config, delta_time)
    result.phase = phase(result.awareness, config, state.phase)
    return result
