"""Look catalogue shared by the strike renderer and its tests.

Extracted from ``strike_trails.py``: the visual policy for each blow family is
independent of the sampling and painting machinery that consumes it.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.shared.colors import Color
from src.simulation.combat.shapes import ShapeKind, ShapePose


@dataclass(frozen=True)
class Look:
    """How one family of strike is drawn."""

    core: Color
    """The body of the swath."""
    edge: Color
    """Its leading edge, and the blade or the tip."""
    ttl: float
    """How long a sample stays, in seconds: how long the swath lingers."""
    alpha: int
    """Opacity of the newest part of the swath."""
    rim: int
    """Width of the leading edge, in screen px."""
    live: str
    """What marks the live shape: ``"blade"`` a bright edge along it, ``"limb"`` a
    short streak and a tip, ``"ring"`` a widening shock."""
    glow: int = 0
    """A soft halo this wide around the edge, in screen px."""
    samples: int = 10
    """How many samples the swath keeps: more is a longer wake."""
    impact: str = "cut"
    """What a landed blow leaves at the tip: ``"cut"`` a sharp slash mark,
    ``"burst"`` a shock of lines, ``"flash"`` a cut with a white flash."""


BLADE = Look((180, 220, 255), (250, 252, 255), 0.09, 150, 2, "blade")
HEAVY_BLADE = Look((165, 205, 255), (255, 255, 255), 0.14, 175, 3, "blade", glow=4)
CHARGED = Look(
    (255, 205, 110), (255, 248, 215), 0.18, 185, 3, "blade", glow=6, samples=12, impact="flash"
)
CHARGED_FULL = Look(
    (255, 236, 170), (255, 255, 255), 0.26, 215, 4, "blade", glow=10, samples=16, impact="flash"
)
DEATH = Look((70, 0, 18), (255, 50, 70), 0.32, 220, 3, "blade", glow=8, samples=16, impact="flash")
BODY = Look((255, 170, 90), (255, 235, 200), 0.10, 150, 3, "limb", impact="burst")
CHARGED_BODY = Look(
    (255, 140, 50), (255, 235, 190), 0.16, 185, 4, "limb", glow=6, samples=12, impact="burst"
)
THROW = Look((255, 225, 190), (255, 255, 255), 0.22, 160, 3, "ring", impact="burst")
ENEMY = Look((255, 95, 75), (255, 205, 180), 0.10, 160, 2, "limb", impact="burst")
ENEMY_BLADE = Look((255, 95, 75), (255, 205, 180), 0.10, 160, 2, "blade")
ENEMY_UNBLOCKABLE = Look(
    (190, 110, 255), (240, 215, 255), 0.14, 180, 3, "limb", glow=5, impact="burst"
)
ENEMY_RING = Look((255, 95, 75), (255, 205, 180), 0.14, 150, 3, "ring", impact="burst")

#: Charge colours: gathering, then full.
CHARGE_COLORS: dict[str, tuple[Color, Color]] = {
    "slash": ((150, 210, 255), (255, 225, 130)),
    "kick": ((255, 170, 90), (255, 225, 150)),
    "shot": ((110, 230, 255), (220, 255, 255)),
}
#: The warning's colours: a guard stops it, nothing does.
WARN_COLOR: Color = (255, 70, 60)
WARN_UNBLOCKABLE: Color = (200, 120, 255)
#: How many frames before the blow the warning shows.
WARN_FRAMES = 14
#: The shots' colours: body, core.
SHOT_COLORS: dict[str, tuple[Color, Color]] = {
    "bolt": ((100, 215, 255), (240, 255, 255)),
    "charged_bolt": ((140, 235, 255), (255, 255, 255)),
    "crescent": ((255, 225, 150), (255, 255, 240)),
    "glob": ((110, 200, 80), (190, 245, 150)),
}
#: How long a shot's trail lingers, in seconds.
SHOT_TTL = 0.12
#: How long an impact shows, in seconds.
IMPACT_TTL = 0.16
#: Speed lines behind a dashing fighter: their heights on the body (from the
#: hitbox centre, y down), and their colour.
SPEED_LINE_ROWS = (-12.0, -4.0, 4.0, 12.0)
SPEED_LINE_COLOR: Color = (215, 240, 255)
#: How long the speed lines outlast the dash, fading, in seconds.
DASH_LINGER = 0.14
#: The dark step: the ring it throws out, and the world's tint while it lasts.
RUSH_RING_TTL = 0.45
RUSH_COLOR: Color = (170, 110, 255)
RUSH_TINT: tuple[int, int, int, int] = (60, 20, 110, 55)
#: How long the tint takes to come in and go out, in seconds of the rush.
RUSH_FADE = 0.2

#: A 0.2s fade at 60fps visits ~12 distinct alphas; 16 leaves headroom without
#: pinning a full-screen surface per possible alpha (56 of them at 1080p).
_RUSH_TINT_CACHE_MAX = 16


#: The player's moves drawn their own way; the rest follow their shape.
NAMED_LOOKS: dict[str, Look] = {
    "death_blow": DEATH,
    "charged_slash_full": CHARGED_FULL,
    "crescent_wave": CHARGED_FULL,
    "charged_slash": CHARGED,
    "charged_kick": CHARGED_BODY,
    "stab": HEAVY_BLADE,
    "slash_high_4": HEAVY_BLADE,
    "slash_low_4": HEAVY_BLADE,
}


def _enemy_look(shape: ShapePose, unblockable: bool) -> Look:
    if shape.kind is ShapeKind.CIRCLE:
        return ENEMY_RING
    if unblockable:
        return ENEMY_UNBLOCKABLE
    return ENEMY_BLADE if shape.kind is ShapeKind.OBB else ENEMY


def look_for(enemy: bool, move: str, shape: ShapePose, unblockable: bool) -> Look:
    """The look of a live strike: who throws it, which move, what shape."""
    if enemy:
        return _enemy_look(shape, unblockable)
    named = NAMED_LOOKS.get(move)
    if named is not None:
        return named
    if shape.kind is ShapeKind.CIRCLE:
        return THROW
    return BODY if shape.kind is ShapeKind.CAPSULE else BLADE
