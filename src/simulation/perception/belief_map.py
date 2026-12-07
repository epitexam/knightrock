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
from collections.abc import Iterable, Sequence

import pygame

from src.simulation.perception.geometry import in_cone, line_is_clear
from src.simulation.settings import Perception as PerceptionSettings

#: Neighbours a probability bleeds into: four, so the map spreads as a diamond
#: of steps rather than cutting corners through walls.
_NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1))


class BeliefMap:
    """Sparse probability grid over the level, in world units."""

    def __init__(self, cell_size: float = PerceptionSettings.BELIEF_CELL_SIZE_PX) -> None:
        self.cell_size = cell_size
        self.cells: dict[tuple[int, int], float] = {}

    def _key(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.cell_size), math.floor(y / self.cell_size))

    def center_of(self, key: tuple[int, int]) -> tuple[float, float]:
        return ((key[0] + 0.5) * self.cell_size, (key[1] + 0.5) * self.cell_size)

    def seed(self, x: float, y: float, amount: float = 1.0) -> None:
        """Raise the probability at one point to at least ``amount``."""
        key = self._key(x, y)
        self.cells[key] = max(self.cells.get(key, 0.0), amount)
        self._prune()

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
        if not self.cells:
            return None
        best_key = min(
            sorted(self.cells),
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
        """Sorted pairs of numbers, so two equal maps have equal ``repr``."""
        return tuple(sorted((key[0], key[1], value) for key, value in self.cells.items()))

    def load_state(self, state: object) -> None:
        """Restore from :meth:`save_state`; an unknown shape clears the map."""
        self.cells = {}
        if not isinstance(state, tuple):
            return
        for entry in state:
            if not isinstance(entry, tuple) or len(entry) != 3:
                continue
            cx, cy, value = entry
            self.cells[(int(cx), int(cy))] = float(value)

    def visible_from(
        self,
        eye: tuple[float, float],
        facing: tuple[float, float],
        half_angle: float,
        range_px: float,
        boxes: Sequence[pygame.Rect | pygame.FRect],
    ) -> list[tuple[int, int]]:
        """Cells of this map inside a cone with a clear line from ``eye``.

        Sorted, so a wipe does not depend on dictionary order.
        """
        seen: list[tuple[int, int]] = []
        for key in sorted(self.cells):
            point = self.center_of(key)
            if not in_cone(eye, facing, point, range_px, half_angle, 0.0):
                continue
            if line_is_clear(eye, point, boxes):
                seen.append(key)
        return seen
