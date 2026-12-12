"""Pure 2D visibility primitives.

A cone test and a segment/box occlusion test, both without state, randomness or
wall-clock time. The boxes handed to :func:`line_is_clear` come from the level's
spatial hash by the system layer; this module only knows geometry.

The cone test compares squared distances and one dot product, so it needs no
``sqrt`` beyond the normalisation of the direction and no ``acos`` at all.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import pygame


def in_cone(
    eye: tuple[float, float],
    facing: tuple[float, float],
    target: tuple[float, float],
    range_px: float,
    half_angle_rad: float,
    close_radius_px: float = 0.0,
) -> bool:
    """Whether ``target`` lies within range and angle of this eye.

    ``facing`` need not be normalised. A zero-length facing sees only the
    close-radius bubble; a half-angle of 180 degrees or more sees every direction
    inside the range. ``close_radius_px`` is a 360-degree bubble for contact:
    a fighter that close is felt even behind the enemy.
    """
    if range_px <= 0.0:
        return False
    dx = target[0] - eye[0]
    dy = target[1] - eye[1]
    dist_sq = dx * dx + dy * dy
    # The epsilon keeps the contact bubble's edge from flickering: at exactly
    # the radius, floating point puts some directions just inside and others
    # just outside, which reads as a ragged hole in the circle.
    if dist_sq <= close_radius_px * close_radius_px + 1e-6:
        return True
    if dist_sq > range_px * range_px:
        return False
    if dist_sq <= 1e-12 or half_angle_rad >= math.pi:
        return True
    if half_angle_rad <= 0.0:
        return False
    fx, fy = facing
    facing_len = math.hypot(fx, fy)
    if facing_len <= 1e-12:
        return False
    dot = (dx * fx + dy * fy) / (math.sqrt(dist_sq) * facing_len)
    return dot >= math.cos(half_angle_rad)


class BoxIndex:
    """Coarse bucket of rectangles, so a query tests only its own neighbourhood.

    A ray or a sight segment crosses a handful of cells; without this every one
    of them paid for a slab test against every wall in the level. Bucketing once
    turns that ``O(segments × walls)`` into ``O(segments × walls per cell)``.
    """

    def __init__(
        self,
        boxes: Sequence[pygame.Rect | pygame.FRect],
        cell_size: float = 64.0,
    ) -> None:
        self.cell_size = cell_size
        self._buckets: dict[tuple[int, int], list[pygame.Rect | pygame.FRect]] = {}
        for box in boxes:
            for key in self._keys(box):
                self._buckets.setdefault(key, []).append(box)

    def _keys(self, box: pygame.Rect | pygame.FRect) -> tuple[tuple[int, int], ...]:
        x0 = math.floor(box.left / self.cell_size)
        x1 = math.floor((box.right - 1e-6) / self.cell_size)
        y0 = math.floor(box.top / self.cell_size)
        y1 = math.floor((box.bottom - 1e-6) / self.cell_size)
        return tuple((cx, cy) for cy in range(y0, y1 + 1) for cx in range(x0, x1 + 1))

    def near(
        self, start: tuple[float, float], end: tuple[float, float]
    ) -> list[pygame.Rect | pygame.FRect]:
        """Every box in a cell the segment crosses, each returned once.

        Walks the cells exactly (Amanatides-Woo) instead of sampling points
        along the segment: a sampled point can step over a corner cell, and a
        thin wall in it was then invisible to that ray -- a leak through a wall.
        """
        found: dict[int, pygame.Rect | pygame.FRect] = {}
        for cell in self._cells(start, end):
            for box in self._buckets.get(cell, ()):
                found[id(box)] = box
        return list(found.values())

    def _cells(
        self, start: tuple[float, float], end: tuple[float, float]
    ) -> tuple[tuple[int, int], ...]:
        """Every cell the segment touches, in order, corners included.

        On an exact corner crossing the two side cells are emitted as well as
        the diagonal one: a box that only touches the segment at that corner is
        still a box the ray grazes.
        """
        cell = (math.floor(start[0] / self.cell_size), math.floor(start[1] / self.cell_size))
        last = (math.floor(end[0] / self.cell_size), math.floor(end[1] / self.cell_size))
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        step_x = (dx > 0.0) - (dx < 0.0)
        step_y = (dy > 0.0) - (dy < 0.0)
        max_x, delta_x = self._axis(cell[0], start[0], dx)
        max_y, delta_y = self._axis(cell[1], start[1], dy)
        cells = [cell]
        while cell != last:
            if abs(max_x - max_y) < 1e-9:
                cells.append((cell[0] + step_x, cell[1]))
                cells.append((cell[0], cell[1] + step_y))
                cell = (cell[0] + step_x, cell[1] + step_y)
                max_x += delta_x
                max_y += delta_y
            elif max_x < max_y:
                cell = (cell[0] + step_x, cell[1])
                max_x += delta_x
            else:
                cell = (cell[0], cell[1] + step_y)
                max_y += delta_y
            cells.append(cell)
        return tuple(cells)

    def _axis(self, cell: int, origin: float, delta: float) -> tuple[float, float]:
        """Distance parameter to the next boundary on one axis, and its stride."""
        if delta == 0.0:
            return math.inf, math.inf
        boundary = (cell + (1 if delta > 0.0 else 0)) * self.cell_size
        return (boundary - origin) / delta, self.cell_size / abs(delta)


def coffin_half_angle(
    distance: float,
    range_px: float,
    half_angle: float,
    peak_ratio: float,
    far_ratio: float,
) -> float:
    """Half-angle of the vision shape at a distance: the "coffin".

    A plain cone widens forever, so a far target in the corner of the eye is as
    visible as a near one straight ahead. Here the lateral width grows like a
    cone up to the sweet spot, then narrows -- wide where it matters, tight far
    away. Very wide openings (a 360-degree sense) are left alone: their edge is
    not where the problem is.
    """
    if range_px <= 0.0 or distance <= 0.0 or half_angle >= math.pi / 2.0:
        return half_angle
    peak_distance = range_px * peak_ratio
    if distance <= peak_distance:
        return half_angle
    peak_lateral = peak_distance * math.tan(half_angle)
    t = min(1.0, (distance - peak_distance) / (range_px - peak_distance))
    lateral = peak_lateral * (1.0 - (1.0 - far_ratio) * t)
    return math.atan2(lateral, distance)


def distance_falloff(distance: float, range_px: float, edge_factor: float) -> float:
    """Attention left at ``distance``: 1 at the eye, ``edge_factor`` at the edge.

    Linear on purpose. A hard cut-off at the range boundary is a cliff the
    player cannot read; a slope lets them notice they are being watched and
    back out before certainty fills.
    """
    if range_px <= 0.0:
        return 0.0
    ratio = min(1.0, max(0.0, distance / range_px))
    return 1.0 + (edge_factor - 1.0) * ratio


def center(box: pygame.Rect | pygame.FRect) -> tuple[float, float]:
    """The eye/ear point of a fighter: the centre of its hitbox."""
    return (box.centerx, box.centery)


def facing_of(facing_right: bool, pitch: float) -> tuple[float, float]:
    """Unit gaze direction: the facing, tilted by the pitch.

    Screen y grows downward, so a positive pitch (looking up) is a negative y.
    """
    side = 1.0 if facing_right else -1.0
    return (side * math.cos(pitch), -math.sin(pitch))


def eye_point(box: pygame.Rect | pygame.FRect) -> tuple[float, float]:
    """Where a fighter looks from: high on its body, not its feet."""
    return (box.centerx, box.top + box.height * 0.2)


def sample_points(
    box: pygame.Rect | pygame.FRect, low_stance: bool = False
) -> tuple[tuple[float, float], ...]:
    """Points of a body a sight ray may aim at, most telling first.

    Five, not three: a narrow railing can block the torso, the head and the feet
    while the chest is visible, and one missed point is a guard that cannot see
    a player standing in the open. The order is what most often settles it --
    chest, belly, head, feet -- then the centre as a last resort, and the share
    of visible points stands for how exposed the body is.
    """
    # A ducking target is lower: the top two samples come down with it, so
    # cover that a standing body clears still hides a crouched one.
    lift = 0.0 if not low_stance else box.height * 0.20
    return (
        (box.centerx, box.top + box.height * 0.40 + lift),
        (box.centerx, box.top + box.height * 0.65 + lift),
        (box.centerx, box.top + box.height * 0.20 + lift),
        (box.centerx, box.top + box.height * 0.85),
        (box.centerx, box.top + box.height * 0.50 + lift),
    )


def _box_span(
    start: tuple[float, float],
    delta: tuple[float, float],
    box: pygame.Rect | pygame.FRect,
) -> tuple[float, float] | None:
    """Liang-Barsky interval of the segment inside one box, or ``None``.

    The parameter starts bounded to [0, 1], so boxes wholly behind the eye or
    past the target are rejected here. A box containing ``start`` yields a
    lower bound of zero, which is the right answer for an eye inside a wall.
    """
    t0, t1 = 0.0, 1.0
    dx, dy = delta
    for p, q in (
        (-dx, start[0] - box.left),
        (dx, box.right - start[0]),
        (-dy, start[1] - box.top),
        (dy, box.bottom - start[1]),
    ):
        if p == 0.0:
            if q < 0.0:
                return None
            continue
        ratio = q / p
        if p < 0.0:
            if ratio > t0:
                t0 = ratio
        elif ratio < t1:
            t1 = ratio
        if t0 > t1:
            return None
    if t0 > 1.0 or t1 < 0.0:
        return None
    return t0, t1


def segment_first_hit(
    start: tuple[float, float],
    end: tuple[float, float],
    boxes: Sequence[pygame.Rect | pygame.FRect],
) -> float | None:
    """Fraction of the segment where the first box is crossed, or ``None``.

    Callers are responsible for leaving the observer's and the target's own
    bodies out of ``boxes``; the nearest crossing wins.
    """
    delta = (end[0] - start[0], end[1] - start[1])
    first: float | None = None
    for box in boxes:
        span = _box_span(start, delta, box)
        if span is None:
            continue
        hit = max(0.0, span[0])
        if first is None or hit < first:
            first = hit
    return first


def line_is_clear(
    start: tuple[float, float],
    end: tuple[float, float],
    boxes: Sequence[pygame.Rect | pygame.FRect],
) -> bool:
    """Whether nothing in ``boxes`` blocks the segment from ``start`` to ``end``."""
    return segment_first_hit(start, end, boxes) is None


def ray_hit_distance(
    origin: tuple[float, float],
    direction: tuple[float, float],
    max_distance_px: float,
    boxes: Sequence[pygame.Rect | pygame.FRect],
) -> float:
    """Distance to the first box along a direction, or ``max_distance_px``.

    ``direction`` is treated as a unit vector. A debug cone fan casts these rays;
    the decision path only needs :func:`line_is_clear`.
    """
    if max_distance_px <= 0.0:
        return 0.0
    end = (
        origin[0] + direction[0] * max_distance_px,
        origin[1] + direction[1] * max_distance_px,
    )
    hit = segment_first_hit(origin, end, boxes)
    return max_distance_px if hit is None else hit * max_distance_px
