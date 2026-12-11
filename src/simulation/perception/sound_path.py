"""How far a sound has to travel to get around a wall.

Straight-line distance is the wrong measure for hearing: a player behind a
closed door would be as audible as one in the open. This module floods a coarse
grid of the free space between two points and returns the length of the
shortest walkable path, or ``None`` when the sound is sealed off entirely.

The grid is built on demand over the segment's bounding box and thrown away, so
nothing is cached and nothing has to be invalidated when a platform moves. The
cost is bounded by ``max_cells``: past it the caller keeps its simpler
attenuation rather than paying for a flood of a whole level.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Sequence

import pygame

#: Eight neighbours with unit or diagonal cost, so a clear diagonal path is
#: about as long as the straight line instead of the Manhattan detour.
_STEPS = (
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 1, math.sqrt(2.0)),
    (1, -1, math.sqrt(2.0)),
    (-1, 1, math.sqrt(2.0)),
    (-1, -1, math.sqrt(2.0)),
)


def path_length(
    start: tuple[float, float],
    end: tuple[float, float],
    boxes: Sequence[pygame.Rect | pygame.FRect],
    cell_size: float,
    max_cells: int = 4096,
) -> float | None:
    """Shortest walkable distance from ``start`` to ``end`` around ``boxes``.

    Returns ``None`` when no free path exists, or when the grid would be larger
    than ``max_cells`` (the caller then keeps its simpler rule). The start and
    end cells are forced free: a fighter may be standing inside a wall's cell at
    the moment it shouts.
    """
    if cell_size <= 0.0:
        return None
    # Four cells of margin, so a wall on the direct line always has room to be
    # walked around inside the window even with a fine grid.
    margin = cell_size * 4.0
    x0 = math.floor((min(start[0], end[0]) - margin) / cell_size)
    x1 = math.floor((max(start[0], end[0]) + margin) / cell_size)
    y0 = math.floor((min(start[1], end[1]) - margin) / cell_size)
    y1 = math.floor((max(start[1], end[1]) + margin) / cell_size)
    if (x1 - x0 + 1) * (y1 - y0 + 1) > max_cells:
        return None
    blocked = _blocked_cells(boxes, x0, x1, y0, y1, cell_size)
    source = (math.floor(start[0] / cell_size), math.floor(start[1] / cell_size))
    goal = (math.floor(end[0] / cell_size), math.floor(end[1] / cell_size))
    blocked.discard(source)
    blocked.discard(goal)
    steps = _dijkstra(source, goal, blocked, (x0, x1, y0, y1))
    return None if steps is None else steps * cell_size


def _blocked_cells(
    boxes: Sequence[pygame.Rect | pygame.FRect],
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    cell_size: float,
) -> set[tuple[int, int]]:
    """Every cell of the window a collider overlaps."""
    blocked: set[tuple[int, int]] = set()
    for box in boxes:
        left = max(x0, math.floor(box.left / cell_size))
        right = min(x1, math.floor((box.right - 1e-6) / cell_size))
        top = max(y0, math.floor(box.top / cell_size))
        bottom = min(y1, math.floor((box.bottom - 1e-6) / cell_size))
        for cx in range(left, right + 1):
            for cy in range(top, bottom + 1):
                blocked.add((cx, cy))
    return blocked


def _dijkstra(
    source: tuple[int, int],
    goal: tuple[int, int],
    blocked: set[tuple[int, int]],
    window: tuple[int, int, int, int],
) -> float | None:
    """Shortest weighted path in cells, bounded to the window; ``None`` if sealed."""
    x0, x1, y0, y1 = window
    best: dict[tuple[int, int], float] = {source: 0.0}
    queue: list[tuple[float, tuple[int, int]]] = [(0.0, source)]
    while queue:
        cost, cell = heapq.heappop(queue)
        if cell == goal:
            return cost
        if cost > best.get(cell, math.inf):
            continue
        for dx, dy, weight in _STEPS:
            nxt = (cell[0] + dx, cell[1] + dy)
            if not (x0 <= nxt[0] <= x1 and y0 <= nxt[1] <= y1) or nxt in blocked:
                continue
            candidate = cost + weight
            if candidate < best.get(nxt, math.inf):
                best[nxt] = candidate
                heapq.heappush(queue, (candidate, nxt))
    return None
