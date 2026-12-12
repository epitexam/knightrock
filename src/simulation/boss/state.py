"""The boss mind's state and intents, as plain values.

Kept as scalars on purpose: the entity carries them in
``EntitySnapshot.extra``, where the rollback walker compares them and the dedup
token sees them. A live dataclass on the entity would be skipped silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple


class BossAction(StrEnum):
    """What the boss is doing between two decisions."""

    INTRO = "intro"
    ENGAGE = "engage"
    ATTACK = "attack"
    RECOVER = "recover"
    DEFEATED = "defeated"


@dataclass(frozen=True)
class BossMindState:
    """Everything the boss mind remembers between ticks."""

    phase: int = 0
    summon_timer: float = 0.0
    enraged: bool = False
    introduced: bool = False
    #: The current action and its timer (the recover opening, the intro pause).
    action: str = BossAction.ENGAGE.value
    timer: float = 0.0
    #: An action worth resuming after a reaction (the recover opening only).
    resume: str = ""


class BossContext(NamedTuple):
    """What the mind reads from the fight this tick."""

    health_fraction: float
    #: True while the body is in a reaction (hurt, stagger, dizzy, downed).
    busy: bool = False


@dataclass(frozen=True)
class BossIntent:
    """What the mind asks the body and the level to do this tick."""

    speed_mult: float = 1.0
    invulnerable_s: float = 0.0
    summon: bool = False
    #: True on the tick a new phase is entered, so the body announces it once.
    entered_phase: bool = False
    #: True on the tick the enrage starts, for the one-shot tell.
    enraged_now: bool = False
