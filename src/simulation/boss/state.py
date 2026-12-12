"""The boss mind's state and intents, as plain values.

Kept as scalars and tuples on purpose: the entity carries them in
``EntitySnapshot.extra``, where the rollback walker compares them and the dedup
token sees them. A live dataclass on the entity would be skipped silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple


class BossAction(StrEnum):
    """What the mind wants the body to do next."""

    INTRO = "intro"
    ENGAGE = "engage"
    ATTACK = "attack"
    SUMMON = "summon"
    RECOVER = "recover"
    ENRAGE = "enrage"
    DEFEATED = "defeated"


@dataclass(frozen=True)
class BossMindState:
    """Everything the boss mind remembers between ticks."""

    phase: int = 0
    summon_timer: float = 0.0
    enraged: bool = False
    introduced: bool = False

    def to_tuple(self) -> tuple[object, ...]:
        """A flat record, the shape the snapshot stores."""
        return (self.phase, self.summon_timer, self.enraged, self.introduced)

    @classmethod
    def from_tuple(cls, raw: object) -> BossMindState:
        """Rebuild from :meth:`to_tuple`; a bad shape is the default mind."""
        if not isinstance(raw, tuple) or len(raw) != 4:
            return cls()
        phase, summon_timer, enraged, introduced = raw
        return cls(int(phase), float(summon_timer), bool(enraged), bool(introduced))


class BossContext(NamedTuple):
    """What the mind reads from the fight this tick."""

    health_fraction: float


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
