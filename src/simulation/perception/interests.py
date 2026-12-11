"""Things in the level worth noticing, other than the player.

A corpse, a broken crate, a dropped weapon: events that leave a mark and fade.
Guards do not share these in a map -- each one has to see the interest itself,
which is what makes them worth walking over to. The board is bounded and
serializes as a tuple of plain numbers, so it survives a rollback and stays
visible to the dedup token.

This is Mark of the Ninja's *interest source*: the world object knows it is
interesting, the guard only decides whether it can perceive it.
"""

from __future__ import annotations

from typing import NamedTuple

from src.simulation.settings import Perception as PerceptionSettings


class WorldInterest(NamedTuple):
    """One noticeable thing, as plain values."""

    kind: str
    x: float
    y: float
    priority: int = 1
    strength: float = PerceptionSettings.INTEREST_STRENGTH
    age: float = 0.0
    lifetime: float = PerceptionSettings.INTEREST_LIFETIME_S


class InterestBoard:
    """Bounded list of world interests, aged every tick."""

    def __init__(self, limit: int = PerceptionSettings.INTEREST_MAX) -> None:
        self.limit = limit
        self.interests: list[WorldInterest] = []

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
        self.interests.append(WorldInterest(kind, x, y, priority, strength, 0.0, lifetime))
        if len(self.interests) > self.limit:
            self.interests.sort(key=lambda item: (-item.priority, item.age))
            del self.interests[self.limit :]

    def age(self, delta_time: float) -> None:
        """Grow every interest's age and drop the expired ones."""
        if delta_time <= 0.0 or not self.interests:
            return
        aged = [item._replace(age=item.age + delta_time) for item in self.interests]
        self.interests = [item for item in aged if item.age <= item.lifetime]

    def is_empty(self) -> bool:
        """Whether nothing is left to notice."""
        return not self.interests

    def save_state(self) -> object:
        """A tuple of tuples, so two equal boards have equal ``repr``."""
        return tuple(
            (item.kind, item.x, item.y, item.priority, item.strength, item.age, item.lifetime)
            for item in self.interests
        )

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape empties the board."""
        self.interests = []
        if not isinstance(state, tuple):
            return
        for entry in state:
            if isinstance(entry, tuple) and len(entry) == 7:
                self.interests.append(WorldInterest(*entry))
