"""Which platforms connect to which, and how.

Walkable surfaces are the merged top edges of the level's solid tiles. A route
query answers the only question an enemy at a ledge really has: *can I get from
here to the target, and is the first step a walk, a jump or a drop?*

Built once per level from static geometry, so it is derived state like the
spatial hash: nothing to snapshot, nothing to roll back. Moving platforms are
deliberately absent -- the graph is the terrain, not the traffic.

This is the platformer version of off-mesh links: a jump or a fall is an edge
with a cost, not a special case in the chase state.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum

from src.simulation.physics.spatial_hash import collider_box, is_one_way

#: Horizontal sampling of a surface when looking for what lies below it.
SAMPLE_STEP_PX = 16.0
#: How far below the feet a surface still counts as "the one I am on".
STAND_TOLERANCE_PX = 8.0


class Step(StrEnum):
    """What the first move of a route is."""

    WALK = "walk"
    JUMP = "jump"
    DROP = "drop"


@dataclass(frozen=True)
class Surface:
    """A horizontal walkable span at one height."""

    y: float
    left: float
    right: float
    #: A one-way platform can be dropped through anywhere along it; a solid
    #: floor only at its ends. Conservative when a merge mixes both: solid.
    one_way: bool = False

    def contains(self, x: float) -> bool:
        """Whether ``x`` is over this surface."""
        return self.left <= x <= self.right


@dataclass(frozen=True)
class RouteStep:
    """One step of a route: what to do, where to take off, where it lands."""

    kind: Step
    x: float
    landing_y: float
    landing_x: float | None = None


@dataclass(frozen=True)
class _Edge:
    """One link of the graph, kept internal: only the first step escapes."""

    target: int
    kind: Step
    x: float


class PlatformGraph:
    """Surfaces and their connections, queried per agent movement limits."""

    def __init__(self, surfaces: tuple[Surface, ...]) -> None:
        self.surfaces = surfaces

    @classmethod
    def build(cls, colliders: Iterable[object]) -> PlatformGraph:
        """Merge every collider's top edge into walkable surfaces."""
        raw: list[tuple[float, float, float, bool]] = []
        for collider in colliders:
            box = collider_box(collider)
            if box is not None and box.width > 0.0:
                raw.append(
                    (float(box.top), float(box.left), float(box.right), is_one_way(collider))
                )
        raw.sort()
        surfaces: list[Surface] = []
        for y, left, right, one_way in raw:
            if surfaces and surfaces[-1].y == y and left <= surfaces[-1].right + 1e-6:
                last = surfaces[-1]
                surfaces[-1] = Surface(
                    y, last.left, max(last.right, right), last.one_way and one_way
                )
            else:
                surfaces.append(Surface(y, left, right, one_way))
        return cls(tuple(surfaces))

    def surface_at(self, x: float, y: float, max_drop: float) -> int | None:
        """The surface a point at (x, y) stands on, or the next one below.

        ``y`` is the feet height. A tolerance above it keeps a fighter that is
        one pixel into the floor on the surface it is walking on; the drop bound
        keeps an airborne one from claiming a floor it could never reach.
        """
        best: int | None = None
        best_y = float("inf")
        for index, surface in enumerate(self.surfaces):
            if not surface.contains(x):
                continue
            if surface.y < y - STAND_TOLERANCE_PX or surface.y > y + max_drop:
                continue
            if surface.y < best_y:
                best, best_y = index, surface.y
        return best

    def route(
        self,
        start: tuple[float, float],
        target: tuple[float, float],
        jump_range: float,
        jump_apex: float,
        max_drop: float,
    ) -> tuple[RouteStep, ...] | None:
        """The steps from ``start`` to ``target``, or None if unreachable.

        Edges are generated for the query's own movement limits, so the same
        graph answers for a slow heavy enemy and an agile one.
        """
        origin = self.surface_at(start[0], start[1], max_drop)
        goal = self.surface_at(target[0], target[1], max_drop)
        if origin is None or goal is None:
            return None
        if origin == goal:
            return (RouteStep(Step.WALK, target[0], self.surfaces[origin].y),)
        parents = self._search(origin, goal, jump_range, jump_apex, max_drop, target[0])
        if parents is None:
            return None
        return self._steps(parents, origin, goal)

    def _search(
        self,
        origin: int,
        goal: int,
        jump_range: float,
        jump_apex: float,
        max_drop: float,
        target_x: float,
    ) -> dict[int, tuple[int, _Edge]] | None:
        """Breadth-first over surfaces; None when the goal is never reached."""
        parents: dict[int, tuple[int, _Edge]] = {}
        seen = {origin}
        frontier: deque[int] = deque([origin])
        while frontier:
            current = frontier.popleft()
            if current == goal:
                return parents
            for edge in self._edges(current, jump_range, jump_apex, max_drop, target_x):
                if edge.target in seen:
                    continue
                seen.add(edge.target)
                parents[edge.target] = (current, edge)
                frontier.append(edge.target)
        return None

    def _steps(
        self, parents: dict[int, tuple[int, _Edge]], origin: int, goal: int
    ) -> tuple[RouteStep, ...]:
        """Walk the parent chain back to origin, in travel order."""
        chain: list[RouteStep] = []
        node = goal
        while node != origin:
            parent, edge = parents[node]
            landing = self.surfaces[node]
            landing_x = min(max(edge.x, landing.left), landing.right)
            chain.append(RouteStep(edge.kind, edge.x, landing.y, landing_x))
            node = parent
        chain.reverse()
        return tuple(chain)

    def _edges(
        self,
        index: int,
        jump_range: float,
        jump_apex: float,
        max_drop: float,
        target_x: float | None = None,
    ) -> Iterator[_Edge]:
        """Every connection out of one surface for these movement limits."""
        surface = self.surfaces[index]
        # A solid floor can only be left at its ends; a one-way platform can be
        # dropped through anywhere. Emitting a drop at every sample of a solid
        # floor was a lie: there is nothing to fall through in the middle.
        drop_points = self._samples(surface) if surface.one_way else (surface.left, surface.right)
        if target_x is not None and abs(surface.right - target_x) < abs(surface.left - target_x):
            drop_points = drop_points[::-1]
        for x in drop_points:
            below = self._first_below(x, surface.y + 1.0, max_drop)
            if below is not None:
                yield _Edge(below, Step.DROP, x)
        if jump_range <= 0 or jump_apex <= 0:
            return
        for target, other in enumerate(self.surfaces):
            if not other.one_way or not 0 < surface.y - other.y <= jump_apex:
                continue
            left, right = max(surface.left, other.left), min(surface.right, other.right)
            if left < right:
                yield _Edge(target, Step.JUMP, (left + right) * 0.5)
        for edge_x in (surface.left, surface.right):
            yield from self._jumps(index, edge_x, jump_range, jump_apex, max_drop)

    def _jumps(
        self,
        index: int,
        edge_x: float,
        jump_range: float,
        jump_apex: float,
        max_drop: float,
    ) -> Iterator[_Edge]:
        """Surfaces a jump from one edge could reach.

        Distance is measured from the edge to the nearest point of the other
        surface, so a platform directly overhead or underfoot is reachable
        too, not only one across a gap.
        """
        origin = self.surfaces[index]
        for other_index, other in enumerate(self.surfaces):
            if other_index == index:
                continue
            if other.left <= edge_x <= other.right:
                distance = 0.0
            else:
                distance = min(abs(other.left - edge_x), abs(other.right - edge_x))
            if distance > jump_range:
                continue
            rise = origin.y - other.y
            if rise > jump_apex or -rise > max_drop:
                continue
            yield _Edge(other_index, Step.JUMP, edge_x)

    def _first_below(self, x: float, y: float, max_drop: float) -> int | None:
        """Nearest surface under ``x`` starting just below ``y``."""
        best: int | None = None
        best_y = float("inf")
        for index, surface in enumerate(self.surfaces):
            if not surface.contains(x) or surface.y < y or surface.y > y + max_drop:
                continue
            if surface.y < best_y:
                best, best_y = index, surface.y
        return best

    @staticmethod
    def _samples(surface: Surface) -> tuple[float, ...]:
        """The two edges and a regular step between them, sorted."""
        count = int((surface.right - surface.left) / SAMPLE_STEP_PX)
        points = {surface.left, surface.right}
        points.update(surface.left + index * SAMPLE_STEP_PX for index in range(1, count + 1))
        return tuple(sorted(points))
