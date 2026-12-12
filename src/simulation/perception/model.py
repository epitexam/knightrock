"""The perception of one fighter, and the pure step that advances it.

Every field is a plain scalar so the whole state can travel through
``EntitySnapshot.extra`` and through the rollback dedup token without an adapter.
``step_perception`` never reads the world: sight and noise are handed to it by
the system, which is what makes the awareness rules testable with a fake world.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import NamedTuple, Protocol

import pygame

from src.shared.render_hints import RenderHints
from src.simulation.perception.awareness import AwarenessConfig, Phase, phase, step
from src.simulation.perception.signal import Modality, Signal
from src.simulation.settings import Perception as PerceptionSettings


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


class NoiseSink(Protocol):
    """Where a gameplay action announces a sound without knowing the AI."""

    def emit(self, noise: Noise) -> None:
        """Record one sound for the next perception step."""


class Stimulus(NamedTuple):
    """One perceived thing, as plain values.

    A NamedTuple and not a dataclass on purpose: the rollback walker reduces
    tuples of primitives to comparable values, so a stimulus survives a rewind
    and shows up in the dedup token without an adapter.
    """

    kind: str
    x: float
    y: float
    priority: int = 0
    strength: float = 0.0
    age: float = 0.0
    #: Which channel it came from, and which thing produced it. The source is
    #: what lets a memory say "the same guard again" instead of "a noise".
    modality: Modality = Modality.INTEREST
    source_id: int | None = None


def mark_tier(awareness: float, config: AwarenessConfig) -> str:
    """The comic tier of a certainty: ?, ??, ??? then !.

    A ladder rather than one icon per phase, because the interesting part of a
    guard is the second between "something moved" and "there he is". Empty
    below the first threshold: a calm guard says nothing.
    """
    if awareness >= config.alert_at:
        return "!"
    if awareness < config.suspicious_at:
        return ""
    span = config.alert_at - config.suspicious_at
    if span <= 0.0:
        return "?"
    share = (awareness - config.suspicious_at) / span
    if share >= 0.75:
        return "???"
    if share >= 0.4:
        return "??"
    return "?"


def best_stimulus(
    stimuli: tuple[Stimulus, ...], kinds: tuple[str, ...] | None = None
) -> Stimulus | None:
    """The most pressing stimulus, optionally only of some kinds.

    Priority first, then the freshest -- the same order the noise queue uses.
    """
    best: Stimulus | None = None
    for stimulus in stimuli:
        if kinds is not None and stimulus.kind not in kinds:
            continue
        if best is None or (stimulus.priority, -stimulus.age) > (best.priority, -best.age):
            best = stimulus
    return best


def remember_stimulus(
    stimuli: tuple[Stimulus, ...], stimulus: Stimulus, limit: int = 3
) -> tuple[Stimulus, ...]:
    """Add a stimulus, replacing an older one of the same source, keep the top few.

    One per source when the source is known -- a second footstep from the same
    guard updates the first rather than pushing a gunshot out of the list --
    and one per kind otherwise, which is what anonymous world interests have.
    """
    if stimulus.source_id is not None:
        kept = [
            old
            for old in stimuli
            if not (old.source_id == stimulus.source_id and old.modality is stimulus.modality)
        ]
    else:
        kept = [old for old in stimuli if old.kind != stimulus.kind]
    kept.append(stimulus)
    kept.sort(key=lambda old: (-old.priority, old.age))
    return tuple(kept[:limit])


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
    #: Which way the target was, for a search that heads the same way.
    direction: float = 0.0
    #: Whether this was a clear look, not a peripheral or partial glimpse:
    #: only a confirmed look may raise certainty to ALERT.
    confirm: bool = False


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
    #: Which way the target went when last seen: -1 left, +1 right, 0 unknown.
    last_known_dir: float = 0.0
    #: What was heard or glimpsed, most pressing first, at most three.
    stimuli: tuple[Stimulus, ...] = ()
    #: Seconds left in which certainty is held above the caution floor.
    caution_timer: float = 0.0
    #: How much the memory of the last known position is still trusted, from
    #: 1 on the tick it was seen to 0 when it is forgotten.
    memory_confidence: float = 0.0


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
        result.last_known_dir = sight.direction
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
    noise: Signal | None,
    config: AwarenessConfig,
    delta_time: float,
    memory_duration_s: float = PerceptionSettings.MEMORY_DURATION_S,
    lose_grace_s: float = PerceptionSettings.LOSE_GRACE_S,
    caution_floor: float = PerceptionSettings.CAUTION_FLOOR,
    caution_duration_s: float = PerceptionSettings.CAUTION_DURATION_S,
    extra_stimuli: tuple[Stimulus, ...] = (),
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

    aged = tuple(stimulus._replace(age=stimulus.age + delta_time) for stimulus in state.stimuli)
    stimuli = tuple(
        stimulus for stimulus in aged if stimulus.age <= PerceptionSettings.STIMULUS_LIFETIME_S
    )
    if noise is not None:
        heard = Stimulus(
            noise.kind,
            noise.x,
            noise.y,
            noise.priority,
            min(1.0, noise.intensity),
            modality=noise.modality,
            source_id=noise.source_id,
        )
        stimuli = remember_stimulus(stimuli, heard)
        strength = max(
            strength, min(1.0, noise.intensity * PerceptionSettings.NOISE_AWARENESS_SCALE)
        )
    # World interests -- a corpse, a broken thing -- are seen, not heard, so
    # they carry their own strength. They can still only confirm through sight.
    for stimulus in extra_stimuli:
        stimuli = remember_stimulus(stimuli, stimulus)
        strength = max(strength, min(1.0, stimulus.strength))
    result.stimuli = stimuli

    awareness = step(state.awareness, strength, config, delta_time)
    # A glimpse -- peripheral, partial or merely heard -- can grow suspicion but
    # never confirms a target. Without this cap, a footstep was as good as a look.
    if not sight.confirm and state.awareness < config.alert_at:
        awareness = min(awareness, config.alert_at - 1e-6)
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
    #: Which senses this fighter has, by modality name. Empty means none.
    senses: frozenset[str]
    perception: PerceptionState


class Target(Protocol):
    """A sight target: any fighter with a hitbox and a posture."""

    hitbox: pygame.FRect

    @property
    def low_stance(self) -> bool:
        """Ducking shrinks the effective profile the sight samples."""
        ...
