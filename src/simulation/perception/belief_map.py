"""Where the player probably is, shared by every guard.

A guard that loses sight should not forget, and a guard that never saw the
player should still profit from one that did. This is the map that carries
that: a sparse grid of probabilities, seeded where the target was seen,
diffused outward while nobody looks, and wiped wherever any guard can see.

It is bounded on purpose -- ``MAX_CELLS`` cells, pruned to the most likely --
so a long chase cannot grow the rollback snapshot without limit. The whole map
is serialized by :meth:`BeliefMap.save_state` as a sorted tuple of plain
numbers, which keeps it visible to the rollback dedup token.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from src.simulation.perception.geometry import (
    BoxIndex,
    coffin_half_angle,
    in_cone,
    line_is_clear,
)
from src.simulation.settings import Perception as PerceptionSettings

#: Neighbours a probability bleeds into: four, so the map spreads as a diamond
#: of steps rather than cutting corners through walls.
_NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1))


class BeliefMap:
    """Sparse probability grid over the level, in world units."""

    def __init__(self, cell_size: float = PerceptionSettings.BELIEF_CELL_SIZE_PX) -> None:
        self.cell_size = cell_size
        self.cells: dict[tuple[int, int], float] = {}
        #: Time since the last diffusion. Diffusion is spread over time, so
        #: running it every few ticks costs nothing in behaviour and keeps the
        #: per-tick budget; the accumulator is part of the snapshot so a rewind
        #: resumes the same cadence.
        self.accumulator = 0.0
        #: Cells a searcher already checked, with their age. Kept out of the
        #: next choice so a squad sweeps the map instead of orbiting one point.
        self.searched: dict[tuple[int, int], float] = {}

    def advance(self, delta_time: float) -> None:
        """Accumulate time and diffuse once per configured interval."""
        if delta_time <= 0.0:
            return
        for key in list(self.searched):
            age = self.searched[key] + delta_time
            if age > PerceptionSettings.SEARCHED_MEMORY_S:
                del self.searched[key]
            else:
                self.searched[key] = age
        self.accumulator += delta_time
        interval = PerceptionSettings.BELIEF_INTERVAL_S
        if self.accumulator >= interval:
            self.diffuse(self.accumulator)
            self.accumulator = 0.0

    def _key(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.cell_size), math.floor(y / self.cell_size))

    def center_of(self, key: tuple[int, int]) -> tuple[float, float]:
        return ((key[0] + 0.5) * self.cell_size, (key[1] + 0.5) * self.cell_size)

    def seed(self, x: float, y: float, amount: float = 1.0) -> None:
        """Raise the probability at one point to at least ``amount``.

        Seeing the player again invalidates the search that was there: the
        cell stops being "already checked".
        """
        key = self._key(x, y)
        self.cells[key] = max(self.cells.get(key, 0.0), amount)
        self.searched.pop(key, None)
        self._prune()

    def mark_searched(self, key: tuple[int, int]) -> None:
        """Remember that a searcher has already checked this cell."""
        self.searched[key] = 0.0

    def mark_searched_at(self, x: float, y: float) -> None:
        """Same, from a world position."""
        self.mark_searched(self._key(x, y))

    def top_cells(self, limit: int = 8) -> tuple[tuple[int, int], ...]:
        """The likeliest cells, best first, ties by position.

        Sorted iteration makes the choice independent of dictionary insertion
        order, which a rollback would otherwise be free to reorder.
        """
        ordered = sorted(
            (key for key in self.cells if key not in self.searched),
            key=lambda key: (-self.cells[key], key),
        )
        return tuple(ordered[:limit])

    def wipe(self, visible: Iterable[tuple[int, int]]) -> None:
        """Forget cells a guard can see: a belief the eye contradicts is a lie."""
        for key in visible:
            self.cells.pop(key, None)

    def diffuse(self, delta_time: float) -> None:
        """Spread each cell into its neighbours, and let everything decay."""
        if not self.cells or delta_time <= 0.0:
            return
        spread = PerceptionSettings.BELIEF_SPREAD_PER_S * delta_time
        decay = PerceptionSettings.BELIEF_DECAY_PER_S * delta_time
        grown: dict[tuple[int, int], float] = {}
        for key, value in self.cells.items():
            left = value * (1.0 - min(1.0, decay))
            if left <= PerceptionSettings.BELIEF_MIN:
                continue
            share = left * min(1.0, spread)
            grown[key] = grown.get(key, 0.0) + left - share
            for dx, dy in _NEIGHBOURS:
                neighbour = (key[0] + dx, key[1] + dy)
                grown[neighbour] = grown.get(neighbour, 0.0) + share / len(_NEIGHBOURS)
        self.cells = {
            key: value for key, value in grown.items() if value > PerceptionSettings.BELIEF_MIN
        }
        self._prune()

    def best_point(self, x: float, y: float) -> tuple[float, float] | None:
        """The most likely cell, nearest first on ties, or ``None`` when empty.

        Sorted iteration makes the choice independent of dictionary insertion
        order, which a rollback would otherwise be free to reorder.
        """
        candidates = [key for key in sorted(self.cells) if key not in self.searched]
        if not candidates:
            return None
        best_key = min(
            candidates,
            key=lambda key: (-self.cells[key], math.dist(self.center_of(key), (x, y)), key),
        )
        return self.center_of(best_key)

    def _prune(self) -> None:
        """Keep the map bounded: the likeliest cells survive, the rest fade."""
        limit = PerceptionSettings.BELIEF_MAX_CELLS
        if len(self.cells) <= limit:
            return
        kept = sorted(self.cells.items(), key=lambda item: (-item[1], item[0]))[:limit]
        self.cells = dict(kept)

    def save_state(self) -> object:
        """Sorted pairs of numbers, so two equal maps have equal ``repr``.

        The diffusion accumulator travels with the cells: restoring the map
        but not the cadence would let a rewind diffuse at a different tick.
        """
        cells = tuple(sorted((key[0], key[1], value) for key, value in self.cells.items()))
        searched = tuple(sorted((key[0], key[1], age) for key, age in self.searched.items()))
        return (self.accumulator, cells, searched)

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape clears the map."""
        self.cells = {}
        self.searched = {}
        self.accumulator = 0.0
        if not isinstance(state, tuple) or len(state) not in (2, 3):
            return
        accumulator, cells = state[0], state[1]
        self.accumulator = float(accumulator)
        if not isinstance(cells, tuple):
            return
        for entry in cells:
            if not isinstance(entry, tuple) or len(entry) != 3:
                continue
            cx, cy, value = entry
            self.cells[(int(cx), int(cy))] = float(value)
        searched = state[2] if len(state) == 3 else ()
        if isinstance(searched, tuple):
            for entry in searched:
                if isinstance(entry, tuple) and len(entry) == 3:
                    self.searched[(int(entry[0]), int(entry[1]))] = float(entry[2])

    def visible_from(
        self,
        eye: tuple[float, float],
        facing: tuple[float, float],
        half_angle: float,
        range_px: float,
        index: BoxIndex,
    ) -> list[tuple[int, int]]:
        """Cells of this map inside a cone with a clear line from ``eye``.

        Sorted, so a wipe does not depend on dictionary order. The box index
        means each cell's segment is tested only against the walls it crosses,
        not against every wall in the vision circle.
        """
        seen: list[tuple[int, int]] = []
        for key in sorted(self.cells):
            point = self.center_of(key)
            distance = math.dist(eye, point)
            # The same narrowing shape the eye really has: a full cone here
            # wiped cells the guard could never see and lost the trail.
            effective = coffin_half_angle(
                distance,
                range_px,
                half_angle,
                PerceptionSettings.CONE_PEAK_RATIO,
                PerceptionSettings.FAR_CONE_RATIO,
            )
            if not in_cone(eye, facing, point, range_px, effective, 0.0):
                continue
            if line_is_clear(eye, point, index.near(eye, point)):
                seen.append(key)
        return seen
