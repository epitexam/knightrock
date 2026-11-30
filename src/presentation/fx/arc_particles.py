"""Arc, impact, body and corpse particles.

Extracted from ``particles.py``; re-exported there so the public API is intact.
"""

from __future__ import annotations

import math
from typing import ClassVar

import pygame
from pygame.math import Vector2

from src.presentation.fx.draw import (
    disc,
    disc_shape,
    draw_arc_stroke,
    ellipse_ring,
    ink_shape,
    life_alpha,
    life_level,
    snap,
    spread_step,
    star_shape,
)
from src.presentation.fx.frames import _shard_cache as _shard_cache
from src.presentation.fx.frames import shard_frames as shard_frames
from src.presentation.fx.particle_base import FxParticle
from src.presentation.fx.particle_frames import _shade, vortex_frames
from src.shared.colors import Color, Colors, FXColors
from src.simulation.fx_tuning import Corpse, FxDecal, FxDizzy, FxGuard, Sweat

_shield_arc_cache: dict[tuple[float, bool], list[pygame.Surface]] = {}


def clear_shield_cache() -> None:
    _shield_arc_cache.clear()


class OrbitParticle(FxParticle):
    family: ClassVar[str] = "dizzy_star"

    """A star circling a point, for as long as the stun lasts.

    It orbits rather than falls. The dizzy stars used to be ordinary sparks,
    so the gravity that reads well on a spark dragged the whole constellation
    through the floor over the course of a long stun. The position is a
    function of the elapsed time, which makes the movement exactly
    reproducible and costs no integration.
    """

    fade_in: ClassVar[float] = FxDizzy.STAR_FADE_IN

    def __init__(
        self,
        center: tuple[float, float] | Vector2,
        radius: float,
        phase: float,
        speed: float,
        color: Color,
        core: Color,
        ttl: float,
        size: float = 5.0,
        bob: float = 0.0,
    ) -> None:
        self.orbit_center = Vector2(center)
        self.radius = float(radius)
        self.phase = float(phase)
        self.speed = float(speed)
        self.color = color
        self.core = core
        self.size = float(size)
        self.bob = float(bob)
        super().__init__(self._place(0.0), ttl)

    def _place(self, age: float) -> Vector2:
        angle = self.phase + self.speed * age
        return (
            self.orbit_center
            + Vector2((self.radius * math.cos(angle), self.radius * math.sin(angle) * 0.45))
            + Vector2((0.0, self.bob * math.sin(angle * 2.0)))
        )

    def _paint(self) -> pygame.Surface:
        side = snap(self.size) * 2 + 6
        surface = pygame.Surface((side, side), pygame.SRCALPHA)
        middle = (side / 2.0, side / 2.0)
        ink_shape(
            surface,
            star_shape(middle, self.size, self.size * 0.34, 4, self.phase),
            self.color,
            FXColors.ink_warm,
            1,
        )
        ink_shape(
            surface,
            star_shape(middle, self.size * 0.45, self.size * 0.2, 4, self.phase),
            self.core,
            self.color,
            0,
        )
        return surface

    def _integrate(self, delta_time: float) -> None:
        self.pos = self._place(self.life * self.max_ttl)


class DizzyVortexParticle(FxParticle):
    family: ClassVar[str] = "dizzy_vortex"

    """A purple swirl at the feet of a dizzy entity.

    The swirl is a shared ladder of rotation steps: it used to redraw three
    arms of three polygons per particle per frame, and a stun puts up to four
    of them on screen at once.
    """

    fade_in: ClassVar[float] = FxDizzy.VORTEX_FADE_IN

    def __init__(self, pos: tuple[float, float] | Vector2, ttl: float = FxDizzy.VORTEX_TTL) -> None:
        super().__init__(pos, ttl)

    def _paint(self) -> pygame.Surface:
        return vortex_frames()[0]

    def _integrate(self, delta_time: float) -> None:
        self.image = vortex_frames()[life_level(self.life, 0.0, FxDizzy.VORTEX_FRAMES)]


class ImpactDecalParticle(FxParticle):
    family: ClassVar[str] = "impact_decal"

    """The mark a hard landing leaves on the ground.

    Still, short-lived, and behind the moving plane: the puffs say how hard
    the landing was, this says where.

    It used to be three thick tongues at 0, 120 and 240 degrees, which came
    out as a lopsided comma rather than a mark on a floor -- asymmetric
    about a vertical that means nothing here, and five pixels thick against a
    fighter forty wide. It is a flat ring now, opening outward over its first
    moments: a squashed circle reads as the floor being struck, and it opens
    the way a real mark does instead of sitting there at one size.

    The ladder is built per spawn rather than shared, because it is scaled by
    the fall speed and a landing is rare. Sharing it would mean snapping the
    width to a bucket, and a decal whose width jumped between neighbouring
    falls would say less than one that is smoothly wrong.
    """

    behind: ClassVar[bool] = True
    fade_in: ClassVar[float] = FxDecal.FADE_IN

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        ttl: float = FxDecal.TTL,
        width: float = FxDecal.RADIUS,
    ) -> None:
        self.width = float(width)
        self.steps = [self._mark(step) for step in range(FxDecal.RING_STEPS)]
        super().__init__(pos, ttl)
        self.image = self.steps[0]
        self.rect = self.image.get_frect(center=self.pos)

    def _mark(self, step: int) -> pygame.Surface:
        """The mark at one moment of opening, ``step`` of ``RING_STEPS``."""
        reach = self.width * (1.0 + FxDecal.RING_GROWTH * step)
        # Radius plus the widest it gets, or the last ring is drawn off the
        # edge of its own surface.
        span = 2 * (snap(reach) + FxDecal.MARGIN)
        surface = pygame.Surface((span, span), pygame.SRCALPHA)
        middle = span / 2.0
        ellipse_ring(
            surface,
            FXColors.decal,
            (middle, middle),
            reach,
            reach * FxDecal.RING_SQUASH,
            FxDecal.RING_THICKNESS - step,
        )
        return surface

    def _paint(self) -> pygame.Surface:
        return self.steps[0]

    def _integrate(self, delta_time: float) -> None:
        self.image = self.steps[spread_step(self.life, len(self.steps), FxDecal.RING_STEP_OPENS)]


#: The block crescent used to repaint ~458 trig-sampled points *every tick*.
#: Like ShatterArcParticle it is a pure function of quantized age, so a ladder
#: of 24 steps (finer than the ~16 frames of its lifetime) bounds the work to
#: one paint per variation instead of one per frame.
_SHIELD_ARC_STEPS = 24


def shield_arc_frames(side: float, parried: bool) -> list[pygame.Surface]:
    """The shared crescent ladder for one side and one parry colour."""
    key = (1 if side >= 0.0 else -1, parried)
    cached = _shield_arc_cache.get(key)
    if cached is None:
        cached = [
            ShieldArcParticle._paint_step(  # noqa: SLF001 - the ladder's own step
                index / (_SHIELD_ARC_STEPS - 1), key[0], key[1]
            )
            for index in range(_SHIELD_ARC_STEPS)
        ]
        _shield_arc_cache[key] = cached
    return cached


class ShieldArcParticle(FxParticle):
    family: ClassVar[str] = "shield_arc"

    """The block: a shield of light thrown up where the hit landed.

    Animated rather than stamped, because a block is an event and not a
    state: in its first instant a faint bubble closes round the contact, a
    thick crescent faces the blow and pushes outward, and sparks are thrown
    off its face -- then all of it fades. The crescent is the shield, the
    bubble says the whole guard took it, the sparks say it was turned away;
    everything bright is on the side the blow came from.

    The sparks are painted in the ring's own surface, not thrown as particles:
    they live and die with it and spend nothing from the particle budget.
    """

    fade_in: ClassVar[float] = FxGuard.ARC_FADE_IN

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        side: float,
        parried: bool = False,
        ttl: float = FxGuard.ARC_TTL,
    ) -> None:
        self.side = 1.0 if side >= 0.0 else -1.0
        self.body = FXColors.parry_spark if parried else FXColors.shield_arc
        self.kick = FXColors.parry_core if parried else Colors.off_white
        self.parried = parried
        self.age = 0.0
        super().__init__(pos, ttl)

    def _paint(self) -> pygame.Surface:
        """The ladder's first frame, used by ``FxParticle.__init__``."""
        return shield_arc_frames(self.side, self.parried)[0]

    @staticmethod
    def _paint_step(t: float, side_sign: int, parried: bool) -> pygame.Surface:
        """Paint one frame of the ladder, from a quantized age and fixed style."""
        grow = 1.0 - (1.0 - t) ** 2
        reach = FxGuard.ARC_RADIUS + FxGuard.ARC_PUSH + FxGuard.SPARK_REACH
        side_px = 2 * snap(reach) + FxGuard.ARC_MARGIN
        surface = pygame.Surface((side_px, side_px), pygame.SRCALPHA)
        middle = (snap(side_px / 2.0), snap(side_px / 2.0))
        radius = FxGuard.ARC_RADIUS * 0.7 + FxGuard.ARC_PUSH * grow
        facing = 0.0 if side_sign >= 0 else 180.0
        body = FXColors.parry_spark if parried else FXColors.shield_arc
        kick = FXColors.parry_core if parried else Colors.off_white
        # The bubble: a faint full ring, only at the start.
        if t < 0.45:
            pygame.draw.circle(surface, body, middle, snap(radius * 0.9), 1)
        # The shield: a thick crescent facing the blow, white along its face.
        half = FxGuard.ARC_FLASH + 30.0
        draw_arc_stroke(
            surface, middle, radius, facing - half, facing + half, body, FxGuard.ARC_BAND
        )
        draw_arc_stroke(
            surface,
            middle,
            radius + FxGuard.ARC_BAND / 2.0,
            facing - FxGuard.ARC_FLASH,
            facing + FxGuard.ARC_FLASH,
            kick,
            FxGuard.ARC_KICK_WIDTH,
        )
        # The sparks: thrown off the shield's face, outward and fading.
        for index in range(FxGuard.SPARKS):
            share = index / max(1, FxGuard.SPARKS - 1)
            angle = math.radians(facing - FxGuard.SPARK_FAN + 2 * FxGuard.SPARK_FAN * share)
            start = radius + 2.0 + FxGuard.SPARK_REACH * grow * (0.6 + 0.4 * (index % 2))
            length = max(1.0, FxGuard.SPARK_LENGTH * (1.0 - t))
            a = (middle[0] + math.cos(angle) * start, middle[1] + math.sin(angle) * start)
            b = (
                middle[0] + math.cos(angle) * (start + length),
                middle[1] + math.sin(angle) * (start + length),
            )
            pygame.draw.line(surface, kick, a, b, 1)
        return surface

    def update(self, delta_time: float) -> None:
        self.ttl -= delta_time
        if self.ttl <= 0.0:
            self.kill()
            return
        self.age += delta_time
        span = self.max_ttl if self.max_ttl > 0.0 else 1.0
        t = min(1.0, max(0.0, self.age / span))
        step = min(_SHIELD_ARC_STEPS - 1, round(t * (_SHIELD_ARC_STEPS - 1)))
        self.image = shield_arc_frames(self.side, self.parried)[step]
        self._integrate(delta_time)
        self._fade()
        self.rect = self.image.get_frect(center=self.pos)


class ShatterArcParticle(FxParticle):
    family: ClassVar[str] = "shatter_arc"

    """The block's ring, coming apart into its own pieces.

    Both halves of the blocked-hit silhouette are the same thing failing: the
    ring is cut into fragments that drift apart, and the bright kick on the hit
    side is cut into finer ones that travel furthest, because that is the side
    that gave way. At the first step the circle is whole, so the effect reads
    as one object breaking rather than as debris that happened to be round.

    Painted per *layout* rather than per break, in steps, out of a table keyed
    on the seed and the side. The geometry is 81 arc strokes across three steps
    and it used to be rebuilt for every single break, off a seed drawn per
    spawn from 65 536 values -- which measured at 1.14 ms of painting on a frame
    with a 16.7 ms budget, which is the single largest frame operation in the
    project and the only one close to a limit. Six times a second in a long
    parry chain, it was a hitch and not a cost.

    Nothing here is redrawn per tick, and the ladder is shared the way the dust
    ladders are: the first break of each layout pays, the rest are references.
    """

    fade_in: ClassVar[float] = 0.0

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        side: float,
        ttl: float = FxGuard.SHARD_TTL,
        seed: int = 0,
    ) -> None:
        self.side = 1.0 if side >= 0.0 else -1.0
        # Which layout, not which draw. The modulo is what bounds the session's
        # table, and it is why a caller may hand this any integer at all: the
        # spawner draws a fresh one from the FX stream on every break and gets
        # one of SHARD_SEEDS layouts back, so the variety a player sees is
        # unchanged and the geometry is not rebuilt.
        self.seed = int(seed) % max(1, FxGuard.SHARD_SEEDS)
        self.steps = shard_frames(self.side, self.seed)
        super().__init__(pos, ttl)
        self.image = self.steps[0]

    def _paint(self) -> pygame.Surface:
        return self.steps[0]

    def _integrate(self, delta_time: float) -> None:
        self.image = self.steps[spread_step(self.life, len(self.steps), FxGuard.SHARD_STEP_OPENS)]


class SweatParticle(FxParticle):
    family: ClassVar[str] = "sweat"

    """A comic teardrop popped off the head of an exhausted dasher.

    Heavier than dust, so the pop is immediately fought by gravity and the
    drop traces a short nervous fountain before winking out. Fat, inked and
    glossed: it has to read as a bead of liquid at gameplay distance.
    """

    gravity: ClassVar[float] = Sweat.GRAVITY
    fade_in: ClassVar[float] = Sweat.FADE_IN

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        ttl: float = Sweat.TTL,
        radius: float = Sweat.RADIUS,
        tint: float = 0.0,
    ) -> None:
        self.radius = float(radius)
        self.tint = float(tint)
        super().__init__(pos, ttl)
        self.velocity = Vector2(velocity)

    def _paint(self) -> pygame.Surface:
        radius = int(self.radius)
        outline = Sweat.OUTLINE_WIDTH
        margin = Sweat.MARGIN
        width = 2 * (radius + outline + margin)
        height = radius + 2 * radius + 2 * outline + 2 * margin
        surface = pygame.Surface((width, height), pygame.SRCALPHA)
        cx = width // 2
        bulb = height - margin - outline - radius
        body = _shade(FXColors.sweat, self.tint)
        ink_shape(
            surface,
            disc_shape((cx, bulb), float(radius)),
            body,
            FXColors.sweat_ink,
            outline,
        )
        pygame.draw.polygon(
            surface,
            FXColors.sweat_ink,
            [
                (cx, margin - outline),
                (cx + radius + outline, bulb - radius // 2),
                (cx - radius - outline, bulb - radius // 2),
            ],
        )
        pygame.draw.polygon(
            surface,
            body,
            [
                (cx, margin + outline),
                (cx + radius - outline // 2, bulb - radius // 2),
                (cx - radius + outline // 2, bulb - radius // 2),
            ],
        )
        disc(
            surface,
            _shade(FXColors.sweat_shine, self.tint),
            (cx - radius // 2, bulb - radius // 3),
            max(1.0, radius / 3.0),
        )
        return surface


class CorpseParticle(FxParticle):
    family: ClassVar[str] = "corpse"

    """The body of a fighter killed this tick, thrown by the hit that did it.

    The one particle that is handed its pixels instead of painting them: it is
    the fighter's own last frame, so what flies off is recognisably what was
    standing there. See :class:`Corpse` for the motion.

    The tumble is a ladder of rotations built on demand and kept, one per
    notch, because a body visits a dozen notches at most and most of them
    twice.
    """

    gravity: ClassVar[float] = Corpse.GRAVITY
    drag: ClassVar[float] = Corpse.DRAG
    alpha_steps: ClassVar[int] = Corpse.ALPHA_STEPS

    def __init__(
        self,
        image: pygame.Surface,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        ground_y: float | None = None,
    ) -> None:
        self._body = image.copy()
        self._turns: dict[int, pygame.Surface] = {0: self._body}
        self._angle = 0.0
        self._half_height = image.get_height() / 2.0
        self.ground_y = ground_y
        super().__init__(pos, Corpse.TTL)
        self.velocity = Vector2(velocity)
        self._spin = math.copysign(Corpse.SPIN, self.velocity.x) if self.velocity.x else 0.0

    def _paint(self) -> pygame.Surface:
        return self._body

    def _integrate(self, delta_time: float) -> None:
        super()._integrate(delta_time)
        feet = self.pos.y + self._half_height
        if self.ground_y is not None and feet >= self.ground_y and self.velocity.y > 0.0:
            self.pos.y = self.ground_y - self._half_height
            self.velocity.y = -self.velocity.y * Corpse.BOUNCE
            self.velocity.x *= Corpse.GROUND_KEEP
            self._spin *= Corpse.GROUND_KEEP
        self._angle += self._spin * delta_time
        notch = int(self._angle // Corpse.SPIN_STEP) * Corpse.SPIN_STEP % 360
        turned = self._turns.get(notch)
        if turned is None:
            # Clockwise for a body thrown to the right: pygame turns the other way.
            turned = pygame.transform.rotate(self._body, -notch)
            self._turns[notch] = turned
        self.image = turned

    def _fade(self) -> None:
        if self.life <= Corpse.FADE_FROM:
            self.image.set_alpha(255)
            return
        gone = (self.life - Corpse.FADE_FROM) / (1.0 - Corpse.FADE_FROM)
        self.image.set_alpha(life_alpha(gone, 0.0, self.alpha_steps))
