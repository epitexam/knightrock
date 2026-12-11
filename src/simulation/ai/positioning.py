"""Where around the target to stand.

The engagement ring: a handful of candidate positions either side of the
player, each scored for how well it flanks, how little it crowds an ally and
how far it is from where the fighter already is. Pure functions, so the choice
is tested without a level and recomputed without any shared state.
"""

from __future__ import annotations

from collections.abc import Sequence

#: Ring steps, in units of the ideal offset. Zero is on the player, which
#: scores badly on purpose: standing inside them is not a position.
DEFAULT_STEPS: tuple[int, ...] = (-2, -1, 0, 1, 2)


def choose_engagement_point(
    player_x: float,
    enemy_x: float,
    facing_right: bool,
    ally_xs: Sequence[float],
    ideal_offset: float,
    steps: Sequence[int] = DEFAULT_STEPS,
) -> float:
    """The x this fighter should head for, scored against the whole ring."""
    best_x = player_x
    best_score = float("-inf")
    for step in steps:
        x = player_x + step * ideal_offset
        score = engagement_score(x, player_x, enemy_x, facing_right, ally_xs, ideal_offset)
        if score > best_score or (score == best_score and x < best_x):
            best_score, best_x = score, x
    return best_x


def engagement_score(
    x: float,
    player_x: float,
    enemy_x: float,
    facing_right: bool,
    ally_xs: Sequence[float],
    ideal_offset: float,
) -> float:
    """How good a spot ``x`` is: behind the player, uncrowded, close, on ring.

    A weighted sum rather than a product, so one bad term does not erase the
    others: a slightly crowded but flanking spot still beats a plain approach.
    """
    if ideal_offset <= 0.0:
        return 0.0
    behind = 1.0 if (x < player_x) == facing_right and x != player_x else 0.0
    crowded = any(abs(x - ally) < ideal_offset for ally in ally_xs)
    separation = 0.0 if crowded else 1.0
    on_ring = 1.0 - min(1.0, abs(abs(x - player_x) - ideal_offset) / ideal_offset)
    travel = 1.0 - min(1.0, abs(x - enemy_x) / (ideal_offset * 3.0))
    return behind * 2.0 + separation * 2.0 + on_ring + travel
