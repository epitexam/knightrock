"""Ring buffer of level tick snapshots with deterministic restore.

This is the *local* half of the netcode-ready rollback machinery whose
snapshot primitives the codebase already carried (``CombatSnapshot``,
``AttackStateSnapshot``, ``ChargeSnapshot`` — audit F2.5 / Phase 3 #3).
A ``RollbackSystem`` records a ``LevelSnapshot`` at the end of every fixed
tick into a bounded ``deque`` and can rewind the level to any still-buffered
tick.

Resurrection and reaping
------------------------
Restoring a snapshot also repairs the live sprite groups:

- an entity that has since been ``kill()``-ed is re-added to the groups it
  belonged to at capture time (recorded on :class:`EntitySnapshot.groups`);
- an entity spawned *after* the target tick (e.g. debug spawn) is reaped,
  because it must not exist in the restored simulation.

The transport layer (network, input replay, remote reconciliation) is out of
scope here — this module only makes the simulation rewinding real and testable.
"""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING

from src.simulation.rollback.snapshots import LevelSnapshot, SnapshotCapable
from src.simulation.settings import Simulation

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle
    from src.simulation.level.level import Level

__all__ = ["RollbackSystem"]


class RollbackSystem:
    """Record per-tick snapshots and rewind the owning level on demand.

    Parameters
    ----------
    capacity : int
        Number of ticks kept in the ring buffer.  Defaults to
        ``Simulation.MAX_PREDICTION_FRAMES`` — the deepest rollback a
        prediction window can ever require.
    """

    def __init__(self, capacity: int = Simulation.MAX_PREDICTION_FRAMES) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._buffer: deque[LevelSnapshot] = deque()
        self._by_tick: dict[int, LevelSnapshot] = {}
        self._aliases: dict[int, int] = {}
        self._last_token: object = None
        self._last_marker: object = None

    def __len__(self) -> int:
        """Number of buffered snapshots."""
        return len(self._buffer)

    @property
    def oldest_tick(self) -> int | None:
        """Oldest bufferable tick, or ``None`` when empty."""
        return self._buffer[0].tick if self._buffer else None

    @property
    def latest_tick(self) -> int | None:
        """Most recent bufferable tick, or ``None`` when empty."""
        return self._buffer[-1].tick if self._buffer else None

    def record(self, level: SnapshotCapable) -> None:
        """Capture the level's current state and push it onto the buffer."""
        marker_factory = getattr(level, "state_marker", None)
        marker = marker_factory() if marker_factory is not None else None
        if marker is not None and marker == self._last_marker and self._buffer:
            self._aliases[getattr(level, "tick", self._buffer[-1].tick + 1)] = self._buffer[-1].tick
            return
        self._last_marker = marker
        snapshot = level.save_state()
        token = _state_token(snapshot)
        if token == self._last_token and self._buffer:
            # Nothing observable changed: alias this tick to the last real
            # snapshot so rollback to it still works, without storing a copy.
            self._aliases[snapshot.tick] = self._buffer[-1].tick
            return
        self._last_token = token
        self._buffer.append(snapshot)
        self._by_tick[snapshot.tick] = snapshot
        if len(self._buffer) > self.capacity:
            evicted = self._buffer.popleft()
            self._by_tick.pop(evicted.tick, None)
            self._aliases = {
                tick: target for tick, target in self._aliases.items() if target != evicted.tick
            }
            if self._buffer:
                for tick, target in list(self._aliases.items()):
                    if target not in self._by_tick:
                        self._aliases[tick] = self._buffer[0].tick

    def can_rollback_to(self, tick: int) -> bool:
        """Whether ``tick`` has a snapshot (real or aliased to an unchanged one)."""
        return self._find(tick) is not None

    def rollback_to(self, level: Level, tick: int) -> bool:
        """Rewind the level to ``tick``; returns ``False`` if it is evicted.

        On success, snapshots newer than ``tick`` are dropped — the future is
        being re-simulated, so those frames are stale.
        """
        snapshot = self._find(tick)
        if snapshot is None:
            return False

        level.load_state(snapshot)

        while self._buffer and self._buffer[-1].tick > tick:
            dropped = self._buffer.pop()
            self._by_tick.pop(dropped.tick, None)
            self._aliases = {
                tick: target for tick, target in self._aliases.items() if target <= tick
            }
        return True

    def clear(self) -> None:
        """Empty the buffer (level teardown)."""
        self._buffer.clear()
        self._by_tick.clear()
        self._aliases.clear()
        self._last_token = None
        self._last_marker = None

    def _find(self, tick: int) -> LevelSnapshot | None:
        """O(1) lookup by tick, resolving unchanged ticks to their last snapshot."""
        resolved = self._aliases.get(tick, tick)
        return self._by_tick.get(resolved)


def _state_token(snapshot: LevelSnapshot) -> object:
    """Everything observable in a snapshot except the tick counter itself."""
    return (
        getattr(snapshot, "hit_stop_timer", None),
        getattr(snapshot, "respawn_timer", None),
        getattr(snapshot, "deaths", None),
        getattr(snapshot, "exit_reached", None),
        getattr(snapshot, "player_dead_emitted", None),
        getattr(snapshot, "completed_emitted", None),
        getattr(snapshot, "input_current", None),
        getattr(snapshot, "input_previous", None),
        tuple(
            (key, repr(value)) for key, value in sorted(getattr(snapshot, "entities", {}).items())
        ),
        tuple(repr(platform) for platform in getattr(snapshot, "platforms", ())),
        tuple(repr(projectile) for projectile in getattr(snapshot, "projectiles", ())),
        tuple((key, repr(value)) for key, value in sorted(getattr(snapshot, "parts", {}).items())),
    )
