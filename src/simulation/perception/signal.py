"""One vocabulary for everything the world announces.

A noise, a corpse, a smell trail, a blow: today they are three different
objects handled in three places. A signal is the common shape -- a modality,
a source, a position, an intensity, a priority and an age -- so a new sense is
a new modality and a consumer, not a new pipeline.

The board keeps recent signals, ages them and drops the expired ones. It
serializes as a tuple of tuples of plain values, so it survives a rollback and
stays visible to the dedup token.
"""

from __future__ import annotations

from enum import StrEnum
from typing import NamedTuple

from src.simulation.settings import Perception as PerceptionSettings


class Modality(StrEnum):
    """The channel a signal travels on."""

    SIGHT = "sight"
    HEARING = "hearing"
    SMELL = "smell"
    DAMAGE = "damage"
    TEAM = "team"
    INTEREST = "interest"


class Signal(NamedTuple):
    """Something the world announced, as plain values.

    ``kind`` is the semantic label the old producers already used ("footstep",
    "attack", "corpse"), kept so consumers and tests read the same names.
    ``source_id`` is a diagnostic identity, never a key: ``IdFactory`` is not
    rewound with the rest of the level.
    """

    modality: Modality
    kind: str
    x: float
    y: float
    intensity: float
    priority: int = 0
    source_id: int | None = None
    age: float = 0.0
    #: How long it stays worth noticing; a corpse outlives a footstep.
    lifetime: float = PerceptionSettings.STIMULUS_LIFETIME_S


def outranks(
    candidate: Signal,
    distance: float,
    best: Signal | None,
    best_distance: float,
) -> bool:
    """Whether a heard signal is a better candidate than the one held.

    Priority first -- a gunshot beats a footstep however close the footstep is
    -- then the nearest of equal priority.
    """
    if best is None:
        return True
    if candidate.priority != best.priority:
        return candidate.priority > best.priority
    return distance < best_distance


class SignalBoard:
    """Recent signals, aged every tick and bounded."""

    def __init__(self, limit: int = PerceptionSettings.INTEREST_MAX) -> None:
        self.limit = limit
        self.signals: list[Signal] = []

    def emit(self, signal: Signal) -> None:
        """Record a signal; the most pressing ones survive the bound."""
        self.signals.append(signal)
        if len(self.signals) > self.limit:
            self.signals.sort(key=lambda item: (-item.priority, item.age))
            del self.signals[self.limit :]

    def limit_channel(self, modality: Modality, limit: int) -> None:
        items = [item for item in self.signals if item.modality is modality]
        if len(items) > limit:
            victim = min(items, key=lambda item: (item.priority, -item.age))
            for index, item in enumerate(self.signals):
                if item is victim:
                    del self.signals[index]
                    break

    def age(self, delta_time: float) -> None:
        """Grow every signal's age and drop the expired ones."""
        if delta_time <= 0.0 or not self.signals:
            return
        aged = [item._replace(age=item.age + delta_time) for item in self.signals]
        self.signals = [item for item in aged if item.age <= item.lifetime]

    def of(self, modality: Modality) -> tuple[Signal, ...]:
        """The live signals on one channel, in emission order."""
        return tuple(item for item in self.signals if item.modality is modality)

    def take(self, modality: Modality) -> tuple[Signal, ...]:
        """Remove and return the signals of one channel, leaving the others.

        The noise queue drains hearing every tick while interests must stay on
        the board for seconds; a plain drain would steal them.
        """
        taken = tuple(item for item in self.signals if item.modality is modality)
        self.signals = [item for item in self.signals if item.modality is not modality]
        return taken

    def is_empty(self) -> bool:
        """Whether nothing is pending."""
        return not self.signals

    def save_state(self) -> object:
        """A tuple of tuples, so two equal boards have equal ``repr``."""
        return tuple(
            (
                item.modality.value,
                item.kind,
                item.x,
                item.y,
                item.intensity,
                item.priority,
                item.source_id,
                item.age,
                item.lifetime,
            )
            for item in self.signals
        )

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape empties the board."""
        self.signals = []
        if not isinstance(state, tuple):
            return
        for entry in state:
            # Eight fields is the shape before a per-signal lifetime existed.
            if not isinstance(entry, tuple) or len(entry) not in (8, 9):
                continue
            lifetime = (
                float(entry[8]) if len(entry) == 9 else PerceptionSettings.STIMULUS_LIFETIME_S
            )
            self.signals.append(
                Signal(
                    Modality(entry[0]),
                    str(entry[1]),
                    float(entry[2]),
                    float(entry[3]),
                    float(entry[4]),
                    int(entry[5]),
                    None if entry[6] is None else int(entry[6]),
                    float(entry[7]),
                    lifetime,
                )
            )
