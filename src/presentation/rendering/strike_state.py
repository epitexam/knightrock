"""Small state records and helpers shared by strike sampling and painting."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from src.presentation.rendering.strike_look import IMPACT_TTL, RUSH_RING_TTL, Look
from src.shared.colors import Color
from src.simulation.combat.frame_data import Height
from src.simulation.combat.shapes import ShapePose

Point = tuple[float, float]
Screen = Callable[[Point], Point]

MIN_STEP = 1.0


@dataclass
class _Sample:
    inner: Point
    outer: Point
    radius: float
    age: float = 0.0


@dataclass
class _Trail:
    look: Look
    strength: float = 1.0
    """A charged cut's opacity grows with the charge it was thrown at."""
    samples: list[_Sample] = field(default_factory=list)
    live: ShapePose | None = None
    hits: int = 0
    """Targets the strike had hit when last sampled: a new one is an impact."""


@dataclass
class _Impact:
    point: Point
    angle: float
    kind: str
    color: Color
    size: float
    """1 for a plain blow; a charged one is bigger."""
    age: float = 0.0


@dataclass
class _Charge:
    hand: Point
    ratio: float
    family: str
    full_for: float = 0.0
    """How long the charge has been full: a flash on the first instant."""


@dataclass
class _Dash:
    back: Point
    """The middle of the fighter's trailing edge."""
    direction: float
    """+1 moving right, -1 moving left."""
    speed: float
    age: float = 0.0
    """Time since the dash was last seen: the lines fade out over ``DASH_LINGER``."""


@dataclass
class _Warning:
    point: Point
    facing: float
    progress: float
    unblockable: bool


@dataclass
class _Shot:
    look: str
    trail: list[tuple[Point, float]] = field(default_factory=list)
    head: Point = (0.0, 0.0)
    heading: Point = (1.0, 0.0)
    size: tuple[float, float] = (8.0, 8.0)
    live: bool = False


def _impact_ttl(impact: _Impact) -> float:
    return RUSH_RING_TTL if impact.kind == "rush" else IMPACT_TTL


def _segment(shape: ShapePose) -> tuple[Point, Point]:
    """The inner end and the tip of a box's or a capsule's long axis."""
    half = shape.size[0] / 2.0
    radians = math.radians(shape.angle)
    dx, dy = half * math.cos(radians), half * math.sin(radians)
    x, y = shape.position
    return (x - dx, y - dy), (x + dx, y + dy)


def _charge_family(move: str | None) -> str:
    if move is None:
        return "slash"
    if "kick" in move:
        return "kick"
    if "shot" in move:
        return "shot"
    return "slash"


#: Where a warning sits on the attacker's front, by the height of the blow
#: (from the hitbox centre, y down).
_WARN_HEIGHT: dict[Height, float] = {
    Height.HIGH: -14.0,
    Height.OVERHEAD: -14.0,
    Height.MID: 0.0,
    Height.LOW: 18.0,
}
