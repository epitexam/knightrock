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
    if dist_sq <= close_radius_px * close_radius_px:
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


def eye_point(box: pygame.Rect | pygame.FRect) -> tuple[float, float]:
    """Where a fighter looks from: high on its body, not its feet."""
    return (box.centerx, box.top + box.height * 0.2)


def sample_points(box: pygame.Rect | pygame.FRect) -> tuple[tuple[float, float], ...]:
    """Points of a body a sight ray may aim at: head and torso.

    One visible point is enough to be seen, so low cover that hides the feet
    but leaves the head exposed no longer makes a standing fighter invisible.
    """
    return (
        (box.centerx, box.top + box.height * 0.25),
        (box.centerx, box.top + box.height * 0.55),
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
