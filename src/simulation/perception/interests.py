"""Things in the level worth noticing, other than the player.

A corpse, a broken crate, a dropped weapon: events that leave a mark and fade.
Guards do not share these in a map -- each one has to see the interest itself,
which is what makes them worth walking over to.

The board is a view over a signal board: an interest is a signal on the
interest channel with its own lifetime. One storage, one serialization, so the
two boards the blackboard holds cannot drift apart.
"""

from __future__ import annotations

from typing import NamedTuple

from src.simulation.perception.signal import Modality, Signal, SignalBoard
from src.simulation.settings import Perception as PerceptionSettings


class WorldInterest(NamedTuple):
    """One noticeable thing, as plain values -- a view over a signal."""

    kind: str
    x: float
    y: float
    priority: int = 1
    strength: float = PerceptionSettings.INTEREST_STRENGTH
    age: float = 0.0
    lifetime: float = PerceptionSettings.INTEREST_LIFETIME_S


class InterestBoard:
    """Bounded list of world interests, aged every tick."""

    def __init__(
        self,
        board: SignalBoard | None = None,
        limit: int = PerceptionSettings.INTEREST_MAX,
    ) -> None:
        self.limit = limit
        # Share the blackboard's one board when given, or own a small one.
        self._signals = board if board is not None else SignalBoard(limit=limit)

    def emit(
        self,
        kind: str,
        x: float,
        y: float,
        priority: int = 1,
        strength: float = PerceptionSettings.INTEREST_STRENGTH,
        lifetime: float = PerceptionSettings.INTEREST_LIFETIME_S,
    ) -> None:
        """Record an interest; the most pressing ones survive the bound."""
        self._signals.emit(
            Signal(Modality.INTEREST, kind, x, y, strength, priority, None, 0.0, lifetime)
        )
        # The shared board holds sounds too, so the interest bound is enforced
        # here rather than by the board's own limit.
        interests = [item for item in self._signals.signals if item.modality is Modality.INTEREST]
        if len(interests) > self.limit:
            victim = min(interests, key=lambda item: (item.priority, -item.age))
            for index, item in enumerate(self._signals.signals):
                if item is victim:
                    del self._signals.signals[index]
                    break

    def age(self, delta_time: float) -> None:
        """Grow every interest's age and drop the expired ones."""
        self._signals.age(delta_time)

    @property
    def interests(self) -> tuple[WorldInterest, ...]:
        """The live interests, in emission order."""
        return tuple(
            WorldInterest(
                signal.kind,
                signal.x,
                signal.y,
                signal.priority,
                signal.intensity,
                signal.age,
                signal.lifetime,
            )
            for signal in self._signals.signals
            # The board is shared with sounds: this view is one channel only.
            if signal.modality is Modality.INTEREST
        )

    def is_empty(self) -> bool:
        """Whether nothing is left to notice."""
        return self._signals.is_empty()

    def save_state(self) -> object:
        """The underlying signal board's plain state."""
        return self._signals.save_state()

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape empties the board."""
        self._signals.load_state(state)
