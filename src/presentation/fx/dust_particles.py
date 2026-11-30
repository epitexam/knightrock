"""Landing dust, dash trails and footstep puffs.

Extracted from ``particles.py``; re-exported there so the public API is intact.
"""

from __future__ import annotations

from typing import ClassVar, cast

import pygame
from pygame.math import Vector2

from src.presentation.fx import dash_frames as dash_frame_lib
from src.presentation.fx import particle_frames
from src.presentation.fx.draw import spread_step
from src.presentation.fx.particle_base import FxParticle
from src.presentation.fx.particle_frames import puff_frames
from src.simulation.fx_tuning import DashDust, Dust, DustGrain, FootstepDust


class DustParticle(FxParticle):
    family: ClassVar[str] = "landing_dust"

    """A sheet of dust, kicked out of the feet and spreading as it dies.

    The puff used to be a single disc that faded, which read as a ball being
    switched off, and its size was ignored outright: the shipped debris frames
    are a fixed 30px scaled by a constant, so a soft landing and a hard one
    produced byte-identical pixels and only the velocity told them apart.

    It then became four large overlapping discs with a disc of highlight set
    into the top left of the lot, which read as a bubble instead: the union of
    four comparable discs is one smooth convex ellipse whatever you do with
    them, and a round patch of light inside a round mass is the drawing
    convention for a shiny cartoon thing. So it is a band of many small lobes
    with a notched top, one pixel of rim light along the top of all of them
    and a pixel of shadow underneath.

    It animates by stepping a ladder shared by every puff of the same size,
    tone and silhouette, so four puffs on a landing are four references into a
    table rather than four painted surfaces.
    """

    gravity: ClassVar[float] = Dust.RISE
    drag: ClassVar[float] = Dust.DRAG
    fade_in: ClassVar[float] = Dust.FADE_IN
    behind: ClassVar[bool] = True

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        ttl: float = Dust.TTL,
        radius: float = Dust.PUFF_RADIUS,
        tint: float = 0.0,
        variant: int = 0,
    ) -> None:
        self.radius = float(radius)
        self.tint = float(tint)
        self.variant = int(variant)
        self.ladder = puff_frames(self.radius, self.tint, self.variant)
        # No image or rect after the super().__init__: ``_paint`` returns
        # ``ladder[0]``, which is what the base put on the sprite and sized the
        # rect from. Setting it again re-fetched the same surface and built a
        # second rect off it, per puff, on the hottest emitter in the plane.
        super().__init__(pos, ttl)
        self.velocity = Vector2(velocity)

    def _paint(self) -> pygame.Surface:
        return cast(pygame.Surface, self.ladder[0])

    def _integrate(self, delta_time: float) -> None:
        super()._integrate(delta_time)
        self.image = self.ladder[spread_step(self.life, len(self.ladder), Dust.PUFF_STEP_OPENS)]


class DashDustParticle(FxParticle):
    family: ClassVar[str] = "dash_dust"

    """A sheet of dust a dash leaves behind it.

    The dash is the fastest thing in the game -- 1100 px/s for 0.08s -- and
    until now the only thing marking it was the renderer's afterimages, which
    photograph the fighter and draw nothing beside it. Nothing in the plane
    said the fighter had displaced anything.

    So this is the mark the dash was missing, and it is deliberately one
    thing. The dash once had five systems on the same 80ms event and the frame
    they produced was a white cloud under a stretched rectangle with a hoop
    around it; a trail and nothing else is the part of that worth keeping.

    Drawn without an ink rim and without a shadow, in two tones. The block's
    ring gave up its rim for the same reason this does: a mid-grey outline at
    one pixel per world unit turns a mark into a drawn shape with nothing
    light about it, and a single flat tone is a blob. So the separation is
    carried by a lit edge along the top of the cloud, the way the block carries
    it on the side that was struck.

    Animates by stepping a ladder shared with every puff of the same size, tone
    and silhouette, for the same reason the landing dust does and for the same
    cost: a dash lays a ribbon of these at once, so they have to be references
    into a table rather than surfaces allocated on the tick.
    """

    gravity: ClassVar[float] = DashDust.GRAVITY
    drag: ClassVar[float] = Dust.DRAG
    fade_in: ClassVar[float] = DashDust.FADE_IN
    behind: ClassVar[bool] = True

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        ttl: float = DashDust.TICK_TTL,
        radius: float = DashDust.TICK_RADIUS,
        tint: float = 0.0,
        variant: int = 0,
    ) -> None:
        self.radius = float(radius)
        self.tint = float(tint)
        self.variant = int(variant)
        self.ladder = dash_frame_lib.dash_frames(self.radius, self.tint, self.variant)
        # As with the landing sheet: the base paints ``ladder[0]`` and sizes the
        # rect from it, so there is nothing to set afterwards.
        super().__init__(pos, ttl)
        self.velocity = Vector2(velocity)

    def _paint(self) -> pygame.Surface:
        return self.ladder[0]

    def _integrate(self, delta_time: float) -> None:
        super()._integrate(delta_time)
        self.image = self.ladder[spread_step(self.life, len(self.ladder), DashDust.STEP_OPENS)]


class FootstepDustParticle(DashDustParticle):
    family: ClassVar[str] = "footstep_dust"

    """A puff off one foot, for a fighter who is merely walking.

    The plane's third dust mark, and the only one that is neither an event nor a
    movement: the landing answers "how hard was that" and the trail answers
    "that was a shove". This one answers the question the other two leave open,
    which is whether the fighter is moving at all -- before it, a fighter at
    full run along a floor left nothing behind him, so the most continuous
    movement in the game was the one that displaced nothing on screen.

    It is the trail's particle, not a smaller one. Same ladder, same two tones,
    same absent rim, same downward gravity, and the rim is absent for the same
    reason the trail's is: this is dust hanging in the air being read as light,
    and a mid-grey outline at one pixel per world unit turns it into a drawn
    shape with nothing light about it. The landing sheet keeps its rim because
    it sits on the tiles, where the edge does the work; a footstep's puff does
    not sit on anything, it is thrown up off the floor and it is gone.

    What it borrows and what it does not is worth being explicit about, because
    the inheritance is the whole of the difference. Inherited: gravity, drag,
    the ladder and ``behind``. Not inherited: the family, which is why this
    exists as a class rather than a flag, and the fade-in, which is a shade
    quicker because a step is born behind a fighter who is already leaving it.

    A subclass rather than a second ladder on purpose. The sheet geometry is
    keyed on size, tone and silhouette, and a footstep's radius lands in the
    same bucket as a dash tick's -- in the first one, which is the smallest
    there is -- so the two share the frames the first one built. Painting a
    second set would double the table for a mark that is not merely similar to
    the trail's but is the same cloud, on a different schedule.

    That is also why there is no radius knob on ``FootstepDust``: the ladder is
    drawn at the nearest of its discrete sizes, so every request under the
    second bucket produces identical pixels and a mark scaled by ground speed
    would move a number and not the screen.
    """

    fade_in: ClassVar[float] = FootstepDust.FADE_IN
    gravity: ClassVar[float] = FootstepDust.GRAVITY
    drag: ClassVar[float] = FootstepDust.DRAG

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        ttl: float = FootstepDust.TTL,
        radius: float = FootstepDust.RADIUS,
        tint: float = 0.0,
        variant: int = 0,
    ) -> None:
        super().__init__(pos, velocity, ttl=ttl, radius=radius, tint=tint, variant=variant)


class GrainParticle(FxParticle):
    family: ClassVar[str] = "dust_grain"

    """One speck of the spray thrown around a landing or a dash.

    The family that makes the sheets read as dust. A kick off a floor does not
    throw a handful of clouds and nothing else: it throws a spray of small
    particles that travel further than the mass does, arrive first, and are
    gone long before it, and a mark with no spray around it is a puff of smoke
    however it is shaded.

    Three things separate a grain from a smaller puff, and all three are here.
    Its surface is a handful of pixels rather than a shape, so it carries no
    silhouette -- there is nothing at two pixels across for the eye to read as
    an outline, which is the point: a spray is judged by its distribution and
    not by any one of its members. It is never opaque, because its alpha
    ceiling sits well under 255 and dust in the air is a haze, not a chip of
    stone -- a ceiling rather than a shorter fade ladder, since the top of
    every ladder is full opacity. And it falls much faster than the mass it
    came from, having nothing holding it up.

    Painted in its own tiny surface at construction, with no ladder and no
    cache, which is what :class:`SweatParticle` does and for the same reason:
    at three pixels square a surface is nine pixels, so sharing one across the
    session would cost a dictionary lookup to save nothing.
    """

    gravity: ClassVar[float] = DustGrain.GRAVITY
    drag: ClassVar[float] = DustGrain.DRAG
    fade_in: ClassVar[float] = DustGrain.FADE_IN
    alpha_steps: ClassVar[int] = DustGrain.ALPHA_STEPS
    alpha_ceiling: ClassVar[int] = DustGrain.MAX_ALPHA
    behind: ClassVar[bool] = True

    def __init__(
        self,
        pos: tuple[float, float] | Vector2,
        velocity: tuple[float, float] | Vector2,
        size: int = 1,
        tint: float = 0.0,
    ) -> None:
        self.size = max(1, int(size))
        self.tint = float(tint)
        # No ``self.image = self._paint()`` here. `FxParticle.__init__` paints,
        # and it was painting a second time: this class set the image, then
        # handed the same arguments straight back and let the base do it again.
        # Two surfaces of one to three pixels, allocated and thrown away for
        # every grain, and the grains are the most numerous particle in the
        # plane -- a landing spends fourteen and a walk spends three every tenth
        # of a second. It was invisible from here, because the second surface is
        # byte-identical and nobody looks at which of the two they got.
        super().__init__(pos, DustGrain.TTL)
        self.velocity = Vector2(velocity)

    def _paint(self) -> pygame.Surface:
        return particle_frames._grain_surface(self.size, self.tint)
