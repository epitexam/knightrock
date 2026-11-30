"""One cooldown policy for every pair that may contact again.

Contact damage and hazard damage used to carry the same dict, the same arming
set and the same decrement loop. Keeping the policy in one component means a
fix (notably the "arm only after a real contact" rule) cannot be applied to one
producer and forgotten in the other.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import cast

type Pair = tuple[int, str]


@dataclass
class PairCooldown:
    """Ticks a pair must wait after a landed contact."""

    ticks: int
    cooldowns: dict[Pair, int] = field(default_factory=dict)
    armed: set[Pair] = field(default_factory=set)

    def begin_tick(self) -> None:
        """Forget last tick's landed pairs before a new resolution."""
        self.armed = set()

    def can(self, producer_key: int, target_id: str) -> bool:
        """Whether this pair may deal damage now. Read-only."""
        return self.cooldowns.get((producer_key, target_id), 0) <= 0

    def record(self, producer_key: int, target_id: str) -> None:
        """Arm a pair whose contact actually landed."""
        self.armed.add((producer_key, target_id))

    def commit(self) -> None:
        """Arm landed pairs, expire elapsed ones, then advance every wait."""
        for pair in self.armed:
            self.cooldowns[pair] = self.ticks
        for pair in [pair for pair, left in self.cooldowns.items() if left <= 1]:
            del self.cooldowns[pair]
        for pair in self.cooldowns:
            self.cooldowns[pair] -= 1

    def prune(self, keep: Callable[[int], bool]) -> None:
        """Drop pairs whose producer is no longer in the world."""
        for pair in [pair for pair in self.cooldowns if not keep(pair[0])]:
            del self.cooldowns[pair]

    def save_state(self) -> tuple[tuple[Pair, int], ...]:
        """Snapshot the waits so a rewind cannot replay a different cooldown."""
        return tuple(self.cooldowns.items())

    def load_state(self, state: object) -> None:
        """Restore a snapshot captured by :meth:`save_state`."""
        self.cooldowns = dict(cast("tuple[tuple[Pair, int], ...]", state))
        self.armed = set()
